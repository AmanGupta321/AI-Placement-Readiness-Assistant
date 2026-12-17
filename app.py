"""FastAPI entry point for the local placement preparation app."""
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator

import placement
import providers

load_dotenv(Path(__file__).with_name(".env"))
app = FastAPI(title="AI Placement Readiness Assistant")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type"])

PublicName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100,
                                               pattern=r"^[^\r\n@]+$")]
DocumentText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                 max_length=placement.MAX_TEXT)]
sessions = {}
progress = {}
session_lock = Lock()
SESSION_SECONDS = 3600


class DiscoveryInput(BaseModel):
    company: PublicName


class Candidate(BaseModel):
    name: str
    website: str
    source: str
    snippet: str
    industry: str | None = None
    location: str | None = None


class DiscoveryResult(BaseModel):
    candidates: list[Candidate]
    notice: str = ""


class AnalysisInput(DiscoveryInput):
    run_id: UUID | None = None
    role: PublicName
    website: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=250)]
    confirmed: Literal[True]
    mode: Literal["jd", "role"]
    resume: DocumentText
    jd: DocumentText | None = None
    days: int | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def check_documents(self):
        if self.mode == "jd" and not self.jd:
            raise ValueError("Supply a job description in JD mode.")
        placement.site(self.website)
        if self.mode == "jd":
            placement.check_jd_target(self.jd, self.company, self.role)
        return self


class Report(BaseModel):
    company: str
    role: str
    website: str
    basis: str
    days: int
    model: str | None
    sources: list[dict]
    facts: list[placement.Claim]
    notices: list[str]
    matched: list[dict[str, str]]
    related: list[dict[str, str]]
    gaps: list[str]
    coverage: dict
    sections: dict[str, bool]
    preview: str
    preparation: dict
    brief: dict
    pipeline: dict


class AnalysisResult(BaseModel):
    session_id: UUID
    report: Report


class TextResult(BaseModel):
    text: str


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=600)]


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    details = [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
               for item in error.errors()]
    return JSONResponse({"detail": details}, status_code=422)


@app.exception_handler(providers.ProviderError)
async def provider_error(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.middleware("http")
async def private_responses(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/status")
def status():
    return {"search": bool(providers.key_for("Tavily")), "cloud": bool(providers.key_for("NVIDIA"))}


@app.post("/api/discover", response_model=DiscoveryResult)
def find_company(inputs: DiscoveryInput):
    if re.search(r"(?:https?://|\S+@\S+|\b\d{8,}\b)", inputs.company, re.I):
        raise HTTPException(422, "Enter a public company name. Use the separate website field for a URL.")
    try:
        candidates = placement.discover(inputs.company)
    except providers.ProviderError as error:
        return {"candidates": [], "notice": str(error)}
    return {"candidates": candidates,
            "notice": "" if candidates else "No reliable match was found. Enter the company's official website."}


@app.post("/api/extract/{extension}", response_model=TextResult)
async def extract_upload(extension: Literal["pdf", "txt", "docx"], request: Request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > placement.MAX_UPLOAD:
            raise HTTPException(413, "Use a file of 2 MB or less.")
    try:
        text = await run_in_threadpool(placement.read_upload, "upload." + extension, bytes(data))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return {"text": text}


def prune_sessions():
    for key in list(sessions):
        if sessions[key]["expires"] <= monotonic():
            del sessions[key]


@app.get("/api/progress/{run_id}")
def current_step(run_id: UUID):
    return {"stage": progress.get(run_id, "")}


@app.post("/api/analyse", response_model=AnalysisResult)
def create_report(inputs: AnalysisInput):
    if any(re.search(r"(?:https?://|\S+@\S+|\b\d{8,}\b)", value, re.I)
           for value in (inputs.company, inputs.role)):
        raise HTTPException(422, "Use the public company name and job title without contact details or links.")
    # Public research runs with public fields before document processing.
    def update(stage):
        if inputs.run_id:
            progress[inputs.run_id] = stage

    cache = {}
    try:
        update("Researching public company pages and jobs…")
        sources, facts, notices = placement.research(inputs.company, inputs.role, inputs.website, inputs.mode)
        data = placement.analyse(inputs.model_dump(), sources, facts, notices, cache, update)
        report = Report.model_validate(data).model_dump()
    finally:
        progress.pop(inputs.run_id, None)
    session_id = uuid4()
    with session_lock:
        prune_sessions()
        if len(sessions) >= 20:
            del sessions[next(iter(sessions))]
        sessions[session_id] = {"report": report, **cache,
                                "expires": monotonic() + SESSION_SECONDS}
    return {"session_id": session_id, "report": report}


@app.post("/api/sessions/{session_id}/follow-up", response_model=placement.FollowUp)
def ask(session_id: UUID, inputs: Question):
    with session_lock:
        prune_sessions()
        session = sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "This session expired. Start a new preparation session.")
    return placement.follow_up(session["report"], inputs.question, session)


@app.delete("/api/sessions/{session_id}", status_code=204)
def reset(session_id: UUID):
    with session_lock:
        sessions.pop(session_id, None)
    return Response(status_code=204)

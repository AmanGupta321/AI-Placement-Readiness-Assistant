"""Small in-memory retrieval index for a single confirmed target."""
import logging
import re

import providers

log = logging.getLogger(__name__)
CHUNK_SIZE = 520


def chunk_text(text):
    """Keep bullets and sentences together, splitting long lines at word boundaries."""
    current = ""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?;])\s+", line.strip()):
            for part in re.findall(r"\S.{0,519}(?=\s|$)|\S{1,520}", sentence):
                if current and len(current) + len(part) + 1 > CHUNK_SIZE:
                    yield current
                    current = ""
                current = f"{current} {part}".strip()
        if current:
            yield current
            current = ""


def make_passages(sources, jd, resume=""):
    passages = []
    for source in sources:
        for index, text in enumerate(chunk_text(" ".join(source["excerpt"].splitlines())), 1):
            passages.append({"id": f'{source["id"]}.{index}', "reference": source["id"],
                             "title": source["title"], "kind": source["kind"], "text": text})
    if jd:
        for index, text in enumerate(chunk_text(jd), 1):
            passages.append({"id": f"JD{index}", "reference": "R1", "title": f"Supplied JD · part {index}",
                             "kind": "jd", "text": text})
    for number, text in enumerate(chunk_text(resume), 1):
        passages.append({"id": f"CV{number}", "reference": "R5", "kind": "resume",
                         "title": f"Resume · part {number}", "text": text})
    return passages


def rank(index, passages, query, cosine):
    """Cache document vectors per report. Embed only new passages and the query."""
    missing = [item for item in passages if item["id"] not in index]
    if missing:
        vectors = providers.embed([item["title"] + "\n" + item["text"] for item in missing])
        index.update(zip((item["id"] for item in missing), vectors))
    if not passages:
        return []
    vector = providers.embed([query], query=True)[0]
    return sorted(
        ({**item, "score": cosine(vector, index[item["id"]])} for item in passages),
        key=lambda item: item["score"], reverse=True,
    )


def retrieve(index, passages, role, cosine, notices):
    """Rank separate pools so resume language cannot decide the company's business."""
    groups = {"company": [], "resume": [], "interview": []}
    queries = [
        ("company", "Company origins founding history geographic locations business model culture", 8),
        ("company", "Named products services platforms industries customers problems solved", 10),
        ("company", "Client case studies project outcomes technical solutions announcements", 10),
        ("company", f"{role} technology stack production systems methods team values", 9),
        ("resume", f"{role} relevant projects implementation skills experience results coursework", 15),
        ("interview", f"{role} technical requirements qualifications responsibilities skills", 16),
    ]
    seen = {key: set() for key in groups}
    fallback = False
    for section, query, limit in queries:
        kinds = {"company": ["company"], "resume": ["resume"],
                 "interview": ["jd", "exact-role", "related-role", "company"]}[section]
        pool = [p for p in passages if p["kind"] in kinds and p["text"].casefold() not in seen[section]]
        if not pool:
            continue
        if not fallback:
            try:
                ranked = rank(index, pool, query, cosine)
            except providers.ProviderError:
                fallback = True
                notices.append("Vector retrieval failed for part of the report. Using document order where needed.")
        if fallback:
            ranked = [{**p, "score": None} for p in pool]
        # Give supplied requirements first choice, even if public text scores higher.
        ranked.sort(key=lambda p: kinds.index(p["kind"]))
        counts = {}
        start = len(groups[section])
        for item in ranked:
            source = item["reference"]
            if item["kind"] == "company" and counts.get(source, 0) >= (4 if section == "company" else 1):
                continue
            if section == "interview" and item["kind"] == "company" and len(groups[section]) >= 5:
                break
            key = item["text"].casefold()
            if key in seen[section]:
                continue
            seen[section].add(key)
            counts[source] = counts.get(source, 0) + 1
            groups[section].append({**item, "section": section})
            if len(groups[section]) - start == limit:
                break
    return groups


def execution_info(model, available, selected, public_model=None):
    return {
        "models": [name for name in (model, public_model) if name],
        "providers": [label for label, name in (("Ollama", model), ("NVIDIA", public_model)) if name],
        "embedding_model": providers.embedding_model() if any(item["score"] is not None for item in selected) else None,
        "available": len(available),
        "retrieved": [{
            "section": item["section"], "title": item["title"],
            "score": round(item["score"], 3) if item["score"] is not None else None,
            "source_id": item["reference"] if item["kind"] not in ("jd", "resume") else None,
        } for item in selected],
    }

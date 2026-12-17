"""Repeatable fixtures plus optional live checks using fictional inputs only."""
from io import BytesIO
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject as Dict, NameObject as Name

from app import app
import placement as p
import providers
import mentor
import rag

ROOT = Path(__file__).resolve().parent
RESUME = "Skills: JS, Java.\nProjects:\nBuilt a weather dashboard with JS."
JOB = "Requirements: JavaScript, Java, Python."
INPUT = {"company": "Example Robotics", "role": "Engineering Intern", "mode": "jd",
         "website": "https://example.com", "confirmed": True, "resume": RESUME, "jd": JOB, "days": 3}
SKILLS = p.SkillLists(resume_skills=["JS", "Java", "Kubernetes"], requirements=["JavaScript", "Java", "Python"])
EDITS = mentor.Edits(edits=[{"line": "L2", "focus": "Built a weather dashboard with JS"}])
TOPICS = mentor.Topics(topics=[{"topic": "Python", "revise": "loops and functions", "why": "Automate checks", "exercise": "Write a small script."}])


def fixture_vectors(texts, **options):
    return [[1, 0] for _ in texts]


SOURCE = {"id": "S1", "title": "Engineering Intern | Example Robotics",
          "url": "https://example.com/jobs/intern", "kind": "exact-role", "excerpt": JOB,
          "retrieved": "2026-12-17", "posting_date": None}


def fixture_pdf(include_text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=420, height=420)
    if include_text:
        page[Name("/Resources")] = Dict({Name("/Font"): Dict({Name("/F1"): Dict({
            Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"), Name("/BaseFont"): Name("/Helvetica")
        })})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 390 Td (Skills: Python and SQL) Tj ET")
        page.replace_contents(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class Tests(TestCase):
    def setUp(self):
        self.client = TestClient(app)
        provider_keys = patch("providers.key_for", return_value="")
        provider_keys.start()
        self.addCleanup(provider_keys.stop)

    def test_jd_mode(self):
        with patch("placement.research", return_value=([], [], [])) as research, \
                patch("providers.select_qwen", return_value="fixture"), \
                patch("providers.local_json", side_effect=[SKILLS, EDITS, TOPICS]), \
                patch("providers.embed", side_effect=fixture_vectors):
            response = self.client.post("/api/analyse", json=INPUT)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()["report"]
        self.assertEqual(report["coverage"]["matched"], 2)
        self.assertEqual(report["coverage"]["total"], 3)
        self.assertEqual(report["coverage"]["percent"], 67)
        self.assertTrue(report["sections"]["Projects"])
        self.assertEqual(len(report["preparation"]["rewrites"]), 0)
        self.assertEqual(report["pipeline"]["embedding_model"], providers.embedding_model())
        self.assertIn("JS", report["brief"]["resume"][0]["text"])
        self.assertEqual(research.call_args.args, (INPUT["company"], INPUT["role"], INPUT["website"], "jd"))

    def test_role_only_exact_posting(self):
        with patch("providers.select_qwen", return_value="fixture"), \
                patch("providers.local_json", side_effect=[SKILLS, EDITS, TOPICS]), \
                patch("providers.embed", side_effect=fixture_vectors):
            report = p.analyse({**INPUT, "mode": "role", "jd": None}, [SOURCE], [], [])
        self.assertTrue(report["coverage"]["estimated"])
        self.assertIn("exact-role", report["basis"])

    def test_role_only_without_company_requirements(self):
        with patch("providers.select_qwen", return_value="fixture"), \
                patch("providers.local_json", side_effect=[SKILLS, SKILLS, EDITS, TOPICS]) as local, \
                patch("providers.embed", side_effect=fixture_vectors):
            report = p.analyse({**INPUT, "mode": "role", "jd": None}, [], [], [])
        self.assertEqual(report["basis"], "Estimated generic role guidance")
        self.assertEqual(local.call_args_list[1].args[2], {"role": INPUT["role"]})

    def test_ambiguous_companies_and_deduplication(self):
        results = [{"title": "Atlas Tools", "url": "https://www.atlastools.com/", "content": "Industry: Tools."},
                   {"title": "Atlas Tools", "url": "https://atlastools.com/about", "content": "About"},
                   {"title": "Atlas Labs", "url": "https://atlaslabs.io/", "content": "Location: Delhi."}]
        with patch("providers.search", return_value=results):
            data = self.client.post("/api/discover", json={"company": "Atlas"}).json()
        self.assertEqual(len(data["candidates"]), 2)
        self.assertEqual(data["candidates"][0]["industry"], "Tools")
        self.assertEqual(data["candidates"][1]["location"], "Delhi")

    def test_no_reliable_company_match(self):
        with patch("providers.search", return_value=[{"title": "Atlas", "url": "https://linkedin.com/atlas"}]):
            response = self.client.post("/api/discover", json={"company": "Atlas"})
        self.assertEqual(response.json()["candidates"], [])
        self.assertIn("official website", response.json()["notice"])

    def test_empty_inputs_and_confirmation(self):
        for update in ({"resume": " "}, {"jd": None}, {"confirmed": False}, {"website": "http://127.0.0.1"}):
            with self.subTest(update=update):
                self.assertEqual(self.client.post("/api/analyse", json={**INPUT, **update}).status_code, 422)

    def test_text_pdf(self):
        data = self.client.post("/api/extract/pdf", content=fixture_pdf(True)).json()
        self.assertEqual(data["text"], "Skills: Python and SQL")

    def test_blank_pdf(self):
        response = self.client.post("/api/extract/pdf", content=fixture_pdf(False))
        self.assertEqual(response.status_code, 422)
        self.assertIn("OCR is unavailable", response.json()["detail"])

    def test_limits_and_cors(self):
        response = self.client.post("/api/extract/txt", content=b"x" * (p.MAX_UPLOAD + 1))
        self.assertEqual(response.status_code, 413)
        response = self.client.get("/api/status", headers={"Origin": "http://127.0.0.1:5173"})
        self.assertEqual(response.headers["access-control-allow-origin"], "http://127.0.0.1:5173")

    def test_alias_and_java_distinction(self):
        self.assertEqual(p.skill_key("Python Programming"), "python")
        self.assertEqual(p.skill_key("JS"), p.skill_key("JavaScript"))
        self.assertIsNone(p.evidence("Java", "JavaScript") or None)
        self.assertEqual(p.cosine([3, 4], [6, 8]), 1)
        with patch("providers.embed", return_value=[[1, 0], [1, 0]]):
            _, related, gaps = p.compare(p.unique_skills(["Java"], RESUME), p.unique_skills(["JavaScript"]))
        self.assertEqual((related, gaps), ([], ["JavaScript"]))

    def test_related_never_counted(self):
        with patch("providers.embed", return_value=[[1, 0], [1, 0]]):
            matched, related, gaps = p.compare(p.unique_skills(["Java"], RESUME), p.unique_skills(["Kotlin"]))
        self.assertEqual(len(related), 1)
        self.assertEqual(gaps, ["Kotlin"])
        self.assertEqual(p.coverage(matched, p.unique_skills(gaps), "jd")["percent"], 0)
        self.assertIsNone(p.coverage([], {}, "role")["percent"])

    def test_evidence_validation(self):
        self.assertEqual(set(p.unique_skills(["JS", "Kubernetes"], RESUME)), {"javascript"})
        self.assertIn(p.evidence("JS", RESUME), RESUME)

    def test_search_fail_and_auth(self):
        with patch("providers.search", side_effect=providers.ProviderError("Search is unavailable.")):
            response = self.client.post("/api/discover", json={"company": "Atlas"})
        self.assertIn("unavailable", response.json()["notice"])
        with patch("providers.httpx.Client.post", return_value=httpx.Response(401)):
            with self.assertRaisesRegex(providers.ProviderError, "credentials"):
                providers.request_json("Tavily", "https://api.tavily.com/search", {})

    def test_bounded_retry_and_json(self):
        outcomes = [httpx.Response(429, headers={"Retry-After": "0"}), httpx.Response(200, json={"ok": True})]
        with patch("providers.httpx.Client.post", side_effect=outcomes) as mock:
            self.assertEqual(providers.request_json("NVIDIA", "https://integrate.api.nvidia.com", {}), {"ok": True})
            self.assertEqual(mock.call_count, 2)
        completion = Mock(return_value="not JSON")
        with self.assertRaisesRegex(providers.ProviderError, "expected JSON"):
            providers.structured(p.SkillLists, completion)
        self.assertEqual(completion.call_count, 2)

    def test_source_classification(self):
        self.assertEqual(p.posting_kind(SOURCE["title"], SOURCE["url"], JOB, INPUT["role"]), "exact-role")
        self.assertEqual(p.posting_kind("Senior Engineering Intern", SOURCE["url"], JOB, INPUT["role"]), "related-role")
        self.assertEqual(p.posting_kind(SOURCE["title"], "https://example.com/careers", JOB, INPUT["role"]), "company")

    def test_research_keeps_posting_dates_and_official_domain(self):
        results = [
            {"title": SOURCE["title"], "url": SOURCE["url"], "content": JOB,
             "published_date": "2026-11-03T00:00:00Z"},
            {"title": "Copied posting", "url": "https://unrelated.com/jobs/demo", "content": JOB},
        ]
        with patch("providers.search", return_value=results):
            sources, facts, _ = p.research(INPUT["company"], INPUT["role"], INPUT["website"], "role")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["page_date"], "2026-11-03")
        self.assertIsNone(sources[0]["posting_date"])
        self.assertEqual(facts, [])

    def test_chunking_semantic_ranking_and_document_vector_reuse(self):
        text = "Python skills. " + "a line with several words " * 50
        parts = list(rag.chunk_text(text))
        self.assertTrue(all(len(part) <= rag.CHUNK_SIZE for part in parts))
        self.assertEqual(" ".join(text.split()), " ".join(" ".join(parts).split()))
        candidates = rag.make_passages([], "Android app development.\nPython machine learning.")
        vectors = {}
        with patch("providers.embed", side_effect=[[[0, 1], [1, 0]], [[1, 0]], [[1, 0]]]) as embed:
            ranked = rag.rank(vectors, candidates, "Applied AI", p.cosine)
            self.assertTrue(ranked[0]["text"].startswith("Python"))
            self.assertEqual(ranked[0]["score"], 1.0)
            rag.rank(vectors, candidates, "Python", p.cosine)
            self.assertEqual(embed.call_count, 3)
            self.assertEqual(len(vectors), 2)

    def test_target_mismatch_and_unrelated_posting_are_rejected(self):
        response = self.client.post("/api/analyse", json={**INPUT, "jd": "Company: Enjay IT Solutions\nRole: Android Developer"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(p.posting_kind("Android Developer Intern | Example Robotics",
            "https://example.com/jobs/android", "Qualifications: Android", "Applied AI Intern"), "other-role")
        self.assertEqual(p.evidence("Python", "No experience with Python."), "")

    def test_malformed_generation_returns_grounded_fallback(self):
        source = {**SOURCE, "kind": "company", "excerpt": "Example Robotics builds warehouse robots for small manufacturers."}
        drift = {**SOURCE, "id": "S2", "url": "https://enjay.example.org/jobs/android", "excerpt": "Enjay IT Solutions builds Android apps."}
        with patch("providers.select_qwen", return_value="local"), patch("providers.local_json",
                side_effect=providers.ProviderError("Invalid model output")), patch("providers.embed", side_effect=fixture_vectors):
            report = p.analyse(INPUT, [source, drift], [], [])
        brief = report["brief"]
        self.assertEqual(brief["company"][0]["source_ids"], ["S1"])
        self.assertNotIn("Enjay", str(brief))
        self.assertNotIn("Android", str(brief))
        self.assertIn("JavaScript", report["coverage"]["requirements"])
        self.assertTrue(all(brief[k] for k in ("company", "resume", "skills")))
        self.assertTrue(report["notices"])

    def test_cloud_cannot_cite_unretrieved_or_invented_facts(self):
        source = {**SOURCE, "kind": "company", "excerpt": "Example Robotics builds warehouse robots for small manufacturers."}
        selected = rag.make_passages([source], None)
        answer = p.CompanyFacts(items=[
            p.Claim(category="Products", text="Example Robotics builds rockets for space missions.", source_ids=["S1.1"]),
            p.Claim(category="Business", text=source["excerpt"], source_ids=["missing"]),
        ])
        with patch("providers.key_for", return_value="test"), patch("providers.public_json", return_value=answer):
            facts, _ = p.public_facts(selected, [source], INPUT["company"])
        self.assertEqual([item["text"] for item in facts], [source["excerpt"]])

    def test_follow_up_sources_and_reset(self):
        with patch("placement.research", return_value=([SOURCE], [], [])), \
                patch("providers.select_qwen", return_value="fixture"), \
                patch("providers.local_json", side_effect=[SKILLS, EDITS, TOPICS]), \
                patch("providers.embed", side_effect=fixture_vectors):
            response = self.client.post("/api/analyse", json=INPUT)
        path = "/api/sessions/" + response.json()["session_id"]
        with patch("providers.embed", side_effect=lambda texts, **kwargs: [[1, 0]] * len(texts)), \
                patch("providers.local_json", return_value=p.FollowUp(answer="The posting asks for Python.", source_ids=["S1"])):
            result = self.client.post(path + "/follow-up", json={"question": "What does the posting ask for?"})
        self.assertEqual(result.json()["source_ids"], ["S1"])
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.post(path + "/follow-up", json={"question": "What does it say?"}).status_code, 404)


    def test_numbered_company_point(self):
        fact = {"text": "Acme builds warehouse robots.", "quote": "robots", "source_ids": ["S3"]}
        result = p.follow_up({"facts": [fact], "role": "Engineer"}, "Explain company point 1", {})
        self.assertEqual(result["source_ids"], ["S3"])
        self.assertFalse(p.follow_up({"facts": [fact]}, "Company point 2", {})["source_ids"])

    def test_unsupported_edit_and_figures(self):
        rows = mentor.resume_lines("Personal Projects\nDemo | SQL\n• Built a dashboard using SQL to track orders.")
        edits = [mentor.Edit(line="L2", focus="Show a 99% improvement in speed in this dashboard description."),
                 mentor.Edit(line="L40", focus="Replace your old job title with an attractive new job.")]
        self.assertNotIn("99%", str(mentor.resume_advice(rows, edits, [], "Intern")))

    def test_split_pdf_and_revision(self):
        rows = mentor.resume_lines("Personal  Projects\nTool | Python\n• Built a tool using Python to collect\nrecords daily.")
        self.assertEqual(rows["L2"]["section"], "Tool")
        self.assertEqual(mentor.shorter_bullet(rows["L2"]["text"]), "Built a tool to collect records daily, using Python.")

    def test_section_retrieval_and_session_isolation(self):
        with patch("providers.embed", side_effect=fixture_vectors):
            first, second = {}, {}
            for index, text in [(first, "First secret"), (second, "Second secret")]:
                chunks = rag.make_passages([{**SOURCE, "kind": "company"}], JOB, text)
                groups = rag.retrieve(index, chunks, "Intern", p.cosine, [])
                self.assertEqual([v[0]["kind"] for v in groups.values()], ["company", "resume", "jd"])
                self.assertEqual(groups["resume"][0]["text"], text)
            self.assertIsNot(first["CV1"], second["CV1"])

    def test_company_switch_api(self):
        with patch("placement.research", return_value=([], [], [])), \
                patch("providers.select_qwen", return_value=None), patch("providers.embed", side_effect=fixture_vectors):
            a = self.client.post("/api/analyse", json=INPUT).json()
            b = self.client.post("/api/analyse", json={**INPUT, "resume": "Other project in Python",
                "company": "Another", "website": "https://another.com", "role": "Python Intern"}).json()
        self.assertNotEqual(a["session_id"], b["session_id"])
        self.assertNotIn("weather dashboard", str(b))
        self.assertNotIn("Example Robotics", str(b))
        self.assertEqual(b["report"]["matched"][0]["requirement"], "Python")

    def test_external_source_needs_identity(self):
        self.assertFalse(p.trusted_source("https://linkedin.com/company/atlas", "atlas.com", "Atlas", "Atlas Ltd"))
        self.assertTrue(p.trusted_source("https://linkedin.com/company/atlas", "atlas.com", "Atlas", "Atlas https://atlas.com"))
        self.assertFalse(p.trusted_source("https://notatlas.com", "atlas.com", "Atlas", "Atlas https://atlas.com"))


    def test_pdf_bullet_heading_boundaries(self):
        rows = mentor.resume_lines("Research Experience\n\uf0b7 Developed a model with Logistic\nRegression for spam.\n"
                                   "Personal Projects\nTool | SQL\n• Created a query.\n"
                                   "Demo – Search engine 2025\n• Designed an index.")
        self.assertEqual(rows["L1"]["section"], "Research Experience")
        self.assertIn("Logistic Regression", rows["L1"]["text"])
        self.assertTrue(rows["L5"]["section"].startswith("Demo"))

    def test_fake_figure_and_duplicate_cannot_pass(self):
        source = {**SOURCE, "kind": "company", "excerpt": "Our platform processes insurance claims in batches."}
        selected = rag.make_passages([source], None)
        proposals = p.CompanyFacts(items=[
            p.Claim(category="Products", text=text, source_ids=["S1.1"], quote=source["excerpt"])
            for text in ["Our platform processes 500 insurance claims.", source["excerpt"], source["excerpt"]]])
        with patch("providers.key_for", return_value="test"), patch("providers.public_json", return_value=proposals):
            facts, _ = p.public_facts(selected, [source], INPUT["company"])
        self.assertEqual([fact["text"] for fact in facts], [source["excerpt"]])

    def test_cloud_payload_excludes_private_passages(self):
        public = {**SOURCE, "kind": "company", "excerpt": "Example Robotics builds small industrial robots."}
        selected = rag.make_passages([public], "confidential JD", "private applicant")
        with patch("providers.key_for", return_value="configured"), \
                patch("providers.public_json", return_value=p.CompanyFacts(items=[])) as cloud:
            p.public_facts(selected, [public], INPUT["company"], INPUT["role"])
        payload = str(cloud.call_args.args[0])
        self.assertIn("industrial robots", payload)
        self.assertNotIn("private applicant", payload)
        self.assertNotIn("confidential JD", payload)

    def test_lost_embeddings_reported(self):
        with patch("providers.embed", side_effect=providers.ProviderError("offline")):
            notices = []
            result = rag.retrieve({}, rag.make_passages([], JOB, RESUME), "Intern", p.cosine, notices)
        self.assertTrue(notices)
        self.assertIsNone(result["interview"][0]["score"])

    def test_bad_pdf(self):
        self.assertEqual(self.client.post("/api/extract/pdf", content=b"%PDF-broken").status_code, 422)


    def test_refresh_replaces_stale_content(self):
        result = {"url": "https://example.com/about", "title": "About Example",
                  "content": "Example used to offer an unrelated service."}
        new = "Example now builds medical scheduling software."
        with patch("providers.key_for", return_value="fixture"), patch("providers.search", return_value=[result]), \
                patch("providers.extract_pages", return_value={result["url"]: new}):
            sources, _, _ = p.research("Example", "Intern", "https://example.com", "role")
        self.assertEqual([item["excerpt"] for item in sources], [new])

    def test_role_topics_use_only_public_evidence(self):
        groups = {"interview": [{"kind": "company", "text": "Example Inc does forecasting."},
                                {"kind": "jd", "text": "Private JD."}]}
        with patch("providers.key_for", return_value="fixture"), patch("providers.public_json", return_value=TOPICS) as api:
            p.public_topics("Intern", groups, [])
        self.assertNotIn("Private JD", str(api.call_args))
        self.assertIn("forecasting", str(api.call_args))
        self.assertNotIn("Example Inc", str(api.call_args))


    def test_teasers_and_unlinked_product_claims(self):
        source = {**SOURCE, "kind": "company", "excerpt": "Learn how analytics platforms detect billing mistakes. Contracts become searchable text in seconds."}
        selected = rag.make_passages([source], None)
        proposals = p.CompanyFacts(items=[
            p.Claim(category="Technology", source_ids=["S1.1"], quote="analytics platforms detect billing mistakes",
                    text="Example Robotics uses analytics platforms to detect billing mistakes."),
            p.Claim(category="Products", source_ids=["S1.1"], quote="Contracts become searchable text in seconds",
                    text="Unrelated Product converts contracts to searchable text in seconds.")])
        with patch("providers.key_for", return_value="fixture"), patch("providers.public_json", return_value=proposals):
            facts, _ = p.public_facts(selected, [source], INPUT["company"])
        self.assertEqual(facts, [])


def live_local():
    inputs = {**INPUT, "resume": (ROOT / "sample_resume.txt").read_text(encoding="utf-8"),
              "jd": (ROOT / "sample_job_description.txt").read_text(encoding="utf-8")}
    client = TestClient(app)
    # Isolate the real local-model calls from the public, potentially billable providers.
    with patch("placement.research", return_value=([], [], ["Public research was omitted for this local check."])):
        result = client.post("/api/analyse", json=inputs)
    if result.status_code != 200:
        raise SystemExit(result.json().get("detail", "Local analysis failed"))
    data = result.json()
    report = data["report"]
    assert report["matched"] and all(item["evidence"] in inputs["resume"] for item in report["matched"])
    assert report["pipeline"]["retrieved"] and report["pipeline"]["embedding_model"]
    assert report["model"] in report["pipeline"]["models"]
    print("LIVE local report:", report["pipeline"]["models"], "retrieved", len(report["pipeline"]["retrieved"]), "of", report["pipeline"]["available"], flush=True)
    follow = client.post(f"/api/sessions/{data['session_id']}/follow-up",
                         json={"question": "Which skills were evidenced in the resume?"})
    assert follow.status_code == 200, follow.text
    assert follow.json()["source_ids"], follow.text
    explanation = client.post(f"/api/sessions/{data['session_id']}/follow-up",
                              json={"question": "Explain the first skill."})
    assert explanation.status_code == 200 and explanation.json()["source_ids"], explanation.text
    print("LIVE local skill explanation cited", explanation.json()["source_ids"], flush=True)
    assert client.delete(f"/api/sessions/{data['session_id']}").status_code == 204
    print("LIVE local follow-up cited", follow.json()["source_ids"], "and reset succeeded.", flush=True)


if __name__ == "__main__":
    if "--live-local" in sys.argv:
        live_local()
    else:
        main()

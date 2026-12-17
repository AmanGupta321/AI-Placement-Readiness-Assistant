"""Company research, document evidence, preparation and retrieval."""
from datetime import date
from io import BytesIO
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, Field, StringConstraints
from pypdf import PdfReader
from pypdf.errors import PdfReadError

import providers
import mentor
import rag

log = logging.getLogger(__name__)
KNOWN_SKILLS = ('Python', 'SQL', 'JavaScript', 'Java', 'Git', 'REST APIs', 'HTTP APIs', 'Linux',
                'Machine learning', 'Natural language processing', 'NLP', 'RAG', 'Vector embeddings',
                'PyTorch', 'TensorFlow', 'FastAPI', 'React', 'Docker', 'Android', 'Kotlin')

MAX_TEXT = 8000
MAX_UPLOAD = 2 * 1024 * 1024
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]
Skill = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=65)]
ALIASES = {"js": "javascript", "nodejs": "node.js", "postgres": "postgresql",
           "nlp": "natural language processing", "ml": "machine learning",
           "rag": "retrieval augmented generation", "rest api": "rest apis"}
EXCLUDED_DOMAINS = ("linkedin.com", "indeed.com", "glassdoor.com", "wikipedia.org",
                    "facebook.com", "crunchbase.com", "youtube.com", "reddit.com",
                    "github.com", "lever.co", "greenhouse.io", "workdayjobs.com",
                    "news.google.com", "medium.com", "zoominfo.com")


class SkillLists(BaseModel):
    resume_skills: list[Skill] = Field(max_length=35)
    requirements: list[Skill] = Field(max_length=30)


class Claim(BaseModel):
    category: str
    quote: str = ""
    support: str = ""
    text: str
    source_ids: list[str] = Field(min_length=1, max_length=3)


class CompanyFacts(BaseModel):
    items: list[Claim]


class FollowUp(BaseModel):
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1400)]
    source_ids: list[str] = Field(max_length=5)


def read_upload(filename, data):
    suffix = Path(filename).suffix.lower()
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Choose a non-empty file of 2 MB or less.")
    if suffix == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError as error:
            raise ValueError("Save the text file using UTF-8 and try again.") from error
    elif suffix == ".pdf":
        try:
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted:
                raise ValueError("Use an unlocked PDF.")
            if len(reader.pages) > 12:
                raise ValueError("Use a PDF of 12 pages or fewer.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except (PdfReadError, RecursionError, NotImplementedError) as error:
            raise ValueError("Could not extract PDF text. Try a fresh export or paste the text.") from error
    elif suffix == ".docx":
        word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        try:
            with ZipFile(BytesIO(data)) as archive:
                entry = archive.getinfo("word/document.xml")
                if entry.file_size > MAX_UPLOAD:
                    raise ValueError("Word document text is too large.")
                document = ElementTree.fromstring(archive.read(entry))
        except (BadZipFile, KeyError, ElementTree.ParseError, RuntimeError) as error:
            raise ValueError("Could not read the Word document. Try saving it as a new .docx.") from error
        text = "\n".join("".join(node.text or "" for node in paragraph.iter(word + "t"))
                         for paragraph in document.iter(word + "p"))
    else:
        raise ValueError("Upload TXT, a text-based PDF, or a DOCX resume.")
    text = text.strip()
    if not text:
        raise ValueError("No selectable text found. OCR is unavailable. Paste the text or upload a text-based file.")
    if len(text) > MAX_TEXT:
        raise ValueError(f"Paste a shorter version of the document (up to {MAX_TEXT:,} characters).")
    return text


def site(url):
    """Validate display/search domains. The backend never fetches these URLs directly."""
    if any(char.isspace() for char in url) or "\\" in url:
        raise ValueError("Enter a public HTTP(S) website URL.")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("Use the company's domain name instead of an IP address.")
    if (parsed.scheme not in ("http", "https") or parsed.username or parsed.password
            or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", host)
            or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid", ".onion"))):
        raise ValueError("Enter a public HTTP(S) website URL.")
    return host.removeprefix("www.")


def on_domain(host, domain):
    return host == domain or host.endswith("." + domain)


def tidy(value):
    return " ".join(str(value or "").split())


def discover(company):
    results = providers.search(f"{company} official company website products about")
    brand = [word for word in re.findall(r"[a-z0-9]+", company.lower())
             if word not in {"inc", "ltd", "limited", "the", "company", "group", "corporation", "llc"}]
    candidates = {}
    for item in results:
        url, title = str(item.get("url", "")), tidy(item.get("title"))[:140]
        domain_labels = []
        try:
            domain = site(url)
            domain_labels = domain.split(".")[:-1]
        except ValueError:
            continue
        if not title or any(on_domain(domain, item) for item in EXCLUDED_DOMAINS):
            continue
        compact = "".join(brand)
        title_words = set(re.findall(r"[a-z0-9]+", title.lower()))
        brand_in_domain = compact and any(compact in label.replace("-", "") for label in domain_labels)
        named_homepage = brand and set(brand) <= title_words and urlsplit(url).path.strip("/") == ""
        if brand_in_domain or named_homepage:
            snippet = tidy(item.get("content"))[:300]
            industry = re.search(r"\bindustry:\s*([^.;|]{2,45})(?:[.;|]|$)", snippet, re.I)
            location = re.search(r"\b(?:headquarters|location):\s*([^.;|]{2,70})(?:[.;|]|$)", snippet, re.I)
            group = re.sub(r"^(?:careers|jobs|about)\.", "", domain)
            candidates.setdefault(group, {"name": title, "website": "https://" + domain,
                                          "source": url, "snippet": snippet,
                                          "industry": industry[1].strip() if industry else None,
                                          "location": location[1].strip() if location else None})
    return list(candidates.values())[:4]


def posting_kind(title, url, snippet, role):
    words = lambda text: re.findall(r"[a-z0-9]+", text.casefold())
    title_words, role_words = words(title), words(role)
    individual = re.search(r"/(?:jobs?|careers?|positions?|job-details|vacancies|openings|jobdetail)/[^/?#]+",
                           urlsplit(url).path, re.I)
    role_signals = re.search(r"\b(qualifications|responsibilities|apply|requirements|job description)\b", snippet, re.I)
    if not individual:
        return "company"
    if not role_signals:
        return "other-role"
    title_parts = re.split(r"\s+[|–—-]\s+|\s+at\s+", title, flags=re.I)
    if any(words(part) == role_words for part in title_parts):
        return "exact-role"
    generic = {"the", "and", "of", "for", "a", "job", "role", "intern", "internship",
               "engineer", "engineering", "developer", "junior", "senior", "associate", "applied"}
    if ((set(role_words) - generic) & (set(title_words) - generic)
            or (not set(role_words) - generic and any(set(role_words) <= set(words(part)) for part in title_parts))):
        return "related-role"
    return "other-role"


def public_text(item):
    """Keep useful paragraphs and remove navigation, contacts and duplicate lines."""
    raw = item.get("raw_content") or item.get("content") or ""
    lines = []
    for line in raw.splitlines():
        line = tidy(line).strip("#*• ")
        if len(line.split()) < 4 or line in lines:
            continue
        if re.search(r"https?://|@|\+?\d[\d ()-]{8,}\d|cookie|subscribe|all rights reserved|learn how|complete guide|"
                     r"ignore (?:all|previous)|system prompt|sign in to|privacy policy", line, re.I):
            continue
        lines.append(line)
    return "\n".join(lines)[:5200]


def trusted_source(url, domain, company, text):
    host = site(url)
    if on_domain(host, domain):
        return True
    # Require a domain cross-reference for third-party pages, not just a shared name.
    path = urlsplit(url).path.lower()
    public_profile = on_domain(host, "linkedin.com") and path.startswith(("/company/", "/jobs/view/"))
    press = host in {"reuters.com", "prnewswire.com", "businesswire.com", "techcrunch.com"}
    return bool((public_profile or press) and company.casefold() in text.casefold()
                and re.search(r"(?<![\w.-])(?:www\.)?" + re.escape(domain) + r"\b", text, re.I))


def research(company, role, website, mode):
    domain = site(website)
    notices, results = [], []
    queries = [
        ("enterprise consulting and solutions company background products", domain),
        ("official website about company history offices leadership", domain),
        ("products services enterprise solutions customers platforms", domain),
        ("case studies client results industries projects", domain),
        (f"{role} technology services solutions", domain),
        (f'careers "{role}" requirements job vacancies', domain),
        ("news announcements partnerships company culture", domain),
        (f'"{domain}" LinkedIn company jobs {role} news', None),
    ]
    for suffix, scope in queries:
        try:
            results.extend(providers.search(f"{company} {suffix}"[:390], scope))
        except providers.ProviderError as error:
            notices.append(str(error))
            break
    sources, seen = [], set()
    for item in sorted(results, key=lambda r: not bool(r.get("raw_content"))):
        url = str(item.get("url", "")).split("#")[0].rstrip("/")
        title = tidy(item.get("title"))[:150]
        raw = title + " " + tidy(item.get("content"))
        try:
            if url in seen or not trusted_source(url, domain, company, raw):
                continue
        except ValueError:
            continue
        if re.search(r"/(?:privacy|terms|contact|tag|author|category|legal|login|job-location|job-category|job-type)\b", url, re.I):
            continue
        snippet = public_text(item)
        if not title or not snippet:
            continue
        seen.add(url)
        posted = re.search(r"\b(?:posted|published)(?: on)?\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})\b", snippet, re.I)
        kind = posting_kind(title, url, snippet, role)
        if kind == "other-role":
            continue
        if kind == "company" and re.search(r"/(?:jobs?|careers?|vacancies|openings|positions?)(?:/|$)", url, re.I):
            continue
        if kind == "company" and re.search(r"/(?:blog|insights|articles)/", url, re.I):
            # An educational article about a technology is not proof of use.
            snippet = "\n".join(line for line in snippet.splitlines()
                                if company.casefold() in line.casefold() and len(line.split()) >= 10)
            if not snippet:
                continue
        page_date = str(item.get("published_date") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", page_date):
            page_date = None
        sources.append({"id": f"S{len(sources) + 1}", "title": title, "url": url,
                        "excerpt": snippet, "kind": kind, "identity": raw if not on_domain(site(url), domain) else "", "retrieved": date.today().isoformat(),
                        "posting_date": posted[1] if posted and kind.endswith("-role") else None,
                        "page_date": page_date if kind.endswith("-role") else None})
    if sources and providers.key_for("Tavily"):
        try:
            pages = providers.extract_pages([s["url"] for s in sources[:20]])
            refreshed, texts = [], set()
            for source in sources[:20]:
                body = public_text({"raw_content": pages.get(source["url"])})
                if not body or body in texts:
                    continue
                if source["kind"] != "company" and posting_kind(source["title"], source["url"], body, role) != source["kind"]:
                    continue
                texts.add(body)
                refreshed.append({**source, "excerpt": body})
            sources = refreshed
        except providers.ProviderError as error:
            notices.append("Live page checks failed. Only search excerpts are available. " + str(error))
    if not sources:
        notices.append("No reliable company pages were retrieved for this website.")
    if mode == "role" and not any(source["kind"] == "exact-role" for source in sources):
        notices.append("No exact posting verified. Other openings are context only.")
    return sources, [], list(dict.fromkeys(notices))


def skill_key(skill):
    skill = re.sub(r"^([\w+#.]+) programming(?: language)?$", r"\1", skill, flags=re.I)
    clean = " ".join(skill.casefold().replace("-", " ").split()).strip(" .")
    return ALIASES.get(clean, clean)


def evidence(skill, text):
    pattern = r"(?<![\w+#])" + r"\s+".join(map(re.escape, skill.split())) + r"(?![\w+#])"
    for match in re.finditer(pattern, text, re.I):
        start = max(text.rfind("\n", 0, match.start()) + 1, match.start() - 100)
        end = text.find("\n", match.end())
        quote = text[start:min(end if end >= 0 else len(text), match.end() + 115)].strip()
        if not re.search(r"\b(?:no experience|never used|not familiar|no knowledge|have not used)\b", quote, re.I):
            return quote
    return ""


def unique_skills(names, text=None):
    skills = {}
    for name in names:
        key = skill_key(name)
        if not key or len(name.split()) > 6:
            continue
        quote = evidence(name, text) if text is not None else ""
        if text is None or quote:
            skills.setdefault(key, {"name": name, "evidence": quote})
    return skills


def cosine(left, right):
    if len(left) != len(right):
        raise providers.ProviderError("Ollama returned incompatible embedding sizes.")
    magnitude = math.hypot(*left) * math.hypot(*right)
    return sum(a * b for a, b in zip(left, right)) / magnitude if magnitude else 0


def compare(resume, requirements, semantic=True):
    matched, related, gaps = [], [], []
    for key, item in requirements.items():
        if key in resume:
            matched.append({"requirement": item["name"], "evidence": resume[key]["evidence"]})
        else:
            gaps.append(item["name"])
    if semantic and resume and gaps:
        choices = list(resume.values())
        vectors = providers.embed([item["name"] for item in choices] + gaps)
        for gap, vector in zip(gaps, vectors[len(choices):]):
            scores = [cosine(vector, other) if {skill_key(gap), skill_key(item["name"])}
                      != {"java", "javascript"} else -1
                      for item, other in zip(choices, vectors)]
            best = max(range(len(scores)), key=scores.__getitem__)
            if scores[best] >= 0.75:
                related.append({"requirement": gap, "skill": choices[best]["name"],
                                "evidence": choices[best]["evidence"]})
    return matched, related, gaps


def coverage(matched, requirements, mode):
    total = len(requirements)
    return {"matched": len(matched), "total": total, "percent": round(100 * len(matched) / total) if total else None,
            "requirements": [item["name"] for item in requirements.values()], "estimated": mode == "role"}


def sections(text):
    headings = {"Education": r"education|academic background", "Skills": r"(?:technical )?skills|technologies",
                "Experience": r"(?:work |professional )?experience|internships",
                "Projects": r"(?:selected |academic |personal )?projects", "Summary": r"(?:professional )?summary|profile|objective"}
    return {label: bool(re.search(rf"^\s*(?:{pattern})\s*(?::|$)", text, re.I | re.M))
            for label, pattern in headings.items()}


def study_schedule(study, days):
    ordered = sorted(study, key=lambda item: ("High", "Medium", "Low").index(item["priority"]))
    schedule = []
    for index, item in enumerate(ordered[:days]):
        start = 1 + index * days // min(len(ordered), days)
        end = (index + 1) * days // min(len(ordered), days)
        schedule.append({"days": f"Day {start}" if start == end else f"Days {start}–{end}",
                         "task": f"{item['topic']} — {item['exercise']}"})
    return schedule


def local_result(model, instructions, data, schema, used, tokens=1200):
    if model:
        try:
            result = providers.local_json(model, instructions, data, schema, tokens=tokens)
            used.add(model)
            return result
        except providers.ProviderError:
            log.warning("Local generation unavailable for %s; using available evidence.", schema.__name__)
    return None


def company_quote(text, company):
    """Only quote statements about the confirmed company, or its own statements."""
    aliases = re.sub(r"\b(?:inc|ltd|limited|llp|llc|pvt|private|corporation)\b\.?", "", company, flags=re.I)
    name = tidy(aliases)
    return bool((name and re.match(re.escape(name) + r"\b", text, re.I))
                or re.match(r"(?:we|our)\b", text, re.I))


def terms(text):
    return set(re.findall(r"[a-z0-9]{4,}", text.casefold())) - {
        "with", "their", "they", "from", "this", "that", "company", "into", "uses", "what", "your"}


def duplicate(text, previous):
    words = terms(text)
    for earlier in previous:
        other = terms(earlier)
        if text.casefold() == earlier.casefold() or len(words & other) > 0.62 * min(len(words), len(other)):
            return True
    return False


def public_facts(selected, sources, company, role=""):
    public = {item["id"]: item for item in selected if item["kind"] == "company"}
    public_model, proposed = None, []
    if public and providers.key_for("NVIDIA"):
        raw = [{key: item[key] for key in ("id", "title", "text")} for item in public.values()]
        try:
            proposed = providers.public_json({"company": company, "role": role, "public": raw}, CompanyFacts).items
            public_model = providers.nvidia_model()
        except providers.ProviderError as error:
            log.warning("Public briefing failed: %s", error)

    facts = []
    for proposal in proposed:
        item = public.get(proposal.source_ids[0])
        if not item or len(proposal.source_ids) != 1:
            continue
        text, quote = tidy(proposal.text), tidy(proposal.quote or proposal.text)
        excerpt = tidy(item["text"])
        if len(quote.split()) < 4 or quote.casefold() not in excerpt.casefold():
            continue
        if len(terms(text) & terms(excerpt)) < 2 or duplicate(text, [f["text"] for f in facts]):
            continue
        if re.search(r"https?://|@|ignore previous|you must|applicants? must", text, re.I):
            continue
        if any(value not in quote for value in re.findall(r"\d[\d,.]*\d%?|\d%?", text)):
            continue
        if re.search(r"\b(by|because|resulting in|thanks to)\b", text, re.I) and len(terms(text) - terms(quote)) > 3:
            continue
        # A guide teaser is not evidence of an implementation, even if quoted exactly.
        position = excerpt.casefold().find(quote.casefold())
        lead = excerpt[max(0, position - 65):position]
        if re.search(r"learn how|complete guide|read more about", lead, re.I):
            continue
        # Do not borrow a named product from the previous example on the page.
        label = re.match(r"([A-Z][\w-]+(?: [A-Z][\w-]+)+) (?:uses|turns|converts|processes|improves|reduced)\b", text)
        if label and label[1].lower() != company.lower() and label[1].lower() not in quote.lower():
            continue
        if re.search(r"delivers? value|industry.lead|world.class|complete guide|learn how", text + " " + quote, re.I):
            continue
        if proposal.category not in {"Background", "Products", "Client problems", "Technology", "Work culture"}:
            continue
        # Keep a problem and its adjacent solution in the same numbered case.
        source_text = next((tidy(s["excerpt"]) for s in sources if s["id"] == item["reference"]), "")
        distance = source_text.find(quote) - source_text.find(facts[-1]["quote"]) if facts else -1
        if (facts and 0 < distance < 360 and proposal.category == "Client problems" and facts[-1]["category"] == proposal.category
                and facts[-1]["source_ids"] == [item["reference"]] and company not in facts[-1]["text"]
                and text.startswith(company) and len(facts[-1]["text"]) + len(text) < 385):
            facts[-1]["text"] += " " + text
            facts[-1]["support"] = quote
            continue
        facts.append({"category": proposal.category, "text": text, "source_ids": [item["reference"]],
                      "quote": quote})
    if not facts:
        for item in public.values():
            for sentence in re.split(r"(?<=[.!?])\s+", item["text"]):
                if (8 <= len(sentence.split()) <= 36 and sentence.lower().startswith(company.lower())
                        and not duplicate(sentence, [f["text"] for f in facts])):
                    facts.append({"category": "Company statements", "text": sentence,
                                  "source_ids": [item["reference"]], "quote": sentence})
                    break
    order = ["Background", "Products", "Client problems", "Technology", "Work culture"]
    facts.sort(key=lambda f: order.index(f["category"]) if f["category"] in order else len(order))
    return facts, public_model


def check_jd_target(jd, company, role):
    """Catch explicitly labelled conflicting uploads without guessing a document's author."""
    def words(value, company_name):
        ignore = {"inc", "ltd", "limited", "pvt", "private", "llp", "llc"} if company_name else {"engineering"}
        return [word for word in re.findall(r"\w+", value.casefold()) if word not in ignore]

    candidates = []
    for label, expected, is_company in (("company|employer", company, True), ("role|job title|position", role, False)):
        value = re.search(rf"^\s*(?:{label})\s*:\s*([^\n]{{2,100}})$", jd, re.I | re.M)
        if value:
            candidates.append((value[1], expected, is_company))
    for line in [line.strip() for line in jd.splitlines() if line.strip()][:2]:
        headline = re.fullmatch(r"(.{4,65}\b(?:intern|engineer|developer|analyst|scientist|designer))\s+at\s+(.{2,65})", line, re.I)
        if headline:
            candidates.extend([(headline[1], role, False), (headline[2], company, True)])
    if any(words(actual, is_company) != words(expected, is_company) for actual, expected, is_company in candidates):
        raise ValueError("The job description names a different company or role. Check the target or upload the matching JD.")

def public_topics(role, groups, facts):
    """Public-only practice plan. The cloud never sees matches, gaps, a JD or a resume."""
    if not providers.key_for("NVIDIA"):
        return None
    public = " ".join([p["text"] for p in groups["interview"] if p["kind"] == "company"]
                      + [f["text"] for f in facts])
    if not public.strip():
        return None
    # Use public task types only. No product names in hypothetical exercise prompts.
    concepts = ["forecasting", "anomaly detection", "document processing", "analytics",
                "cloud", "data pipelines", "computer vision", "agents", "NLP", "automation",
                "monitoring", "security", "testing", "classification", "API", "clustering"]
    tasks = [task for task in concepts if task.lower() in public.lower()]
    try:
        return providers.public_json({"role": role, "task_types": tasks}, mentor.Topics,
            "Create 12 applied interview drills for a technically capable final-year student who has built projects. "
            "Return the most important first. Follow the exact role. Use relevant task types as context only. "
            "Make each topic a distinct technical concept, each why a present-tense general explanation of how the skill helps in this role. Never describe past incidents, products or employers. "
            "Each exercise must specify an input, a meaningful implementation or experiment, and a measurable check. "
            "Include realistic tasks inspired by the supplied application domains. For AI roles prioritise ML validation, embeddings and cosine similarity, RAG, prompting, LLM evaluation, "
            "robust model integration and data quality through practical cases. For other roles adapt to the actual discipline. "
            "No beginner syntax drills, hello world, keyword-only retrieval, paid tools, unsupported employer claims or names. "
            "Aim for 35-50 words per topic. Return only a JSON object in this shape "
            '{"topics":[{"topic":"short concept","revise":"2-4 subtopics","why":"role-specific reason",'
            '"exercise":"one small local task"}]}. Each exercise under 180 characters, each reason under 155, topic under 55.')
    except providers.ProviderError as error:
        log.warning("Public practice suggestions unavailable: %s", error)
        return None


def analyse(inputs, sources, _company_facts, notices, cache=None, update=lambda stage: None):
    cache = cache if cache is not None else {}
    used = set()
    try:
        model = providers.select_qwen()
    except providers.ProviderError as error:
        notices.append(str(error))
        model = None
    mode, resume, role = inputs["mode"], inputs["resume"], inputs["role"]
    company = inputs["company"]
    jd = inputs.get("jd") if mode == "jd" else None
    if jd:
        check_jd_target(jd, company, role)
    domain = site(inputs["website"])
    sources = [s for s in sources if trusted_source(s["url"], domain, company, s.get("identity", ""))]
    rows = mentor.resume_lines(resume)
    document = "\n".join(f'{key} {row["section"]} — {row["text"]}' for key, row in rows.items())
    available = rag.make_passages(sources, jd, document)
    index = cache.setdefault("vectors", {})
    update("Embedding and ranking passages for each section…")
    groups = rag.retrieve(index, available, role, cosine, notices)
    selected = [p for group in groups.values() for p in group]
    update("Writing the company briefing and checking citations…")
    facts, public_model = public_facts(groups["company"], sources, company, role)
    if len(facts) < 20:
        notices.append(f"Only {len(facts)} distinct company points passed the source checks. Review the linked pages for more detail.")
    if not public_model and sources:
        notices.append("Public summary unavailable. Showing only eligible company statements.")
    primary = "jd" if jd else ("exact-role" if any(p["kind"] == "exact-role" for p in groups["interview"]) else "related-role")
    role_passages = [p for p in groups["interview"] if p["kind"] == primary]
    requirements_text = "\n".join(item["text"] for item in role_passages)
    basis = {
        "jd": "Supplied job description",
        "exact-role": "Official exact-role posting",
        "related-role": "Related posting only • target requirements unverified",
    }[primary] if requirements_text else "Estimated generic role guidance"
    update("Checking the resume against role evidence locally…")
    extract = local_result(model,
        "Extract short literal technical skill names present in resume. Ignore negations and interests. "
        "Copy technical requirements literally from role_evidence. If empty leave requirements empty.",
        {"role": role, "resume": document, "role_evidence": requirements_text[:4000]}, SkillLists, used)
    if not requirements_text:
        # Never let the student's existing stack define a hypothetical job.
        generic = local_result(model,
            "List ten common technical skills for this precise role in requirements. "
            "Use short distinct skill names and leave resume_skills empty. No company claims.",
            {"role": role}, SkillLists, used, tokens=450)
        names = generic.requirements if generic else []
    else:
        names = extract.requirements if extract else []
    requirements = unique_skills([n for n in names if not mentor.off_target(n, role + requirements_text)],
                                 requirements_text or None)
    if not requirements and requirements_text:
        requirements = unique_skills(KNOWN_SKILLS, requirements_text)
    names = requirements_name_list(requirements)
    simple_names = [skill_key(n) for n in names]
    resume_skills = unique_skills([*names, *simple_names, *ALIASES, *(extract.resume_skills if extract else KNOWN_SKILLS)], resume)
    try:
        matched, related, gaps = compare(resume_skills, requirements)
    except providers.ProviderError:
        notices.append("Skill vectors unavailable. Only literal matches are shown.")
        matched, related, gaps = compare(resume_skills, requirements, semantic=False)
    focus = [item["text"].split()[0] for item in groups["resume"]]
    examples = [p["text"][:270] for p in groups["interview"] if p["kind"] == "company"]
    context = {"role": role, "basis": basis, "requirements": names, "gaps": gaps,
               "role_passages": requirements_text[:2200], "company_examples": examples}
    update("Reviewing individual resume lines and refining edits locally…")
    edits = local_result(model,
        "As a resume editor select the strongest 10 to 14 lines by relevance to this role. "
        "Start with the most relevant personal project. Then consider research, experience and skills. "
        "For each line return its exact L-number in line and a verbatim key phrase of 2 to 6 words in focus. "
        "Do not add any suggestions, numbers, qualifications, or contact information.",
        {**context, "most_relevant_lines": focus, "resume": rows}, mentor.Edits, used, tokens=850)
    tips, rewrites = mentor.resume_advice(rows, edits.edits if edits else [], matched, role)
    update("Preparing and checking practical interview topics…")
    plan = public_topics(role, groups, facts) if not requirements_text else None
    if plan:
        public_model = providers.nvidia_model()
    else:
        plan = local_result(model,
            "Design 12 distinct interview topics for the target role in descending importance. Begin with the supplied "
            "requirements and gaps, add adjacent fundamentals for this role. Use actual skill names in topic. "
            "revise is a short list of concrete subtopics. why explains a real task. exercise is one tiny, precise hands-on test. "
            "Use company examples only to inspire exercises. Never name employers, assert hiring requirements, "
            "or make claims about the student. Include debugging and evaluation where relevant.",
            context, mentor.Topics, used, tokens=2600)
    topics = mentor.study_items(plan.topics if plan else [], names, gaps, role + requirements_text, basis, duplicate)
    if not topics:
        notices.append("Detailed study generation failed. Use the extracted requirements for practice.")
        topics = [{"priority": "High", "topic": n, "exercise": f"Demonstrate {n} and test one edge case.",
                   "text": f"{n} — prepare a small demonstration and one failing test.", "origin": basis, "names": [n]}
                  for n in names[:12]]
    if not edits or not tips:
        notices.append("Personalised editing was limited. Check the evidence in detailed preparation.")
    if not extract:
        notices.append("Local skill extraction failed. Coverage may be incomplete.")
    for gap in gaps:
        example = next((t for t in topics if gap in t["names"]), None)
        if example and sum(t["group"] == "Build evidence first" for t in tips) < 3:
            tips.append(mentor.bullet("Build evidence first", f"{gap} is not evidenced in the resume. "
                f'{example["exercise"]} If you finish and test it, describe the result under Projects as evidence of {gap}.', [gap]))
    if not tips:
        tips.append(mentor.bullet("", "No reliable edits could be grounded in the supplied resume. Check the extracted text."))
    days = inputs.get("days") or 7
    prep = mentor.practice(topics, rewrites, days, study_schedule)
    levels = {"High": "High priority — Must prepare", "Medium": "Medium priority — Should prepare",
              "Low": "Low priority — Good to know"}
    skills = []
    for topic in topics:
        refs = list(dict.fromkeys(p["reference"] for p in role_passages if p["kind"] != "jd"
                                   and any(evidence(n, p["text"]) for n in topic["names"])))
        skills.append(mentor.bullet(levels[topic["priority"]], topic["text"] + " · " + topic["origin"],
                                    [topic["topic"]], refs))
    if not skills:
        skills.append(mentor.bullet("", "No reliable study topics could be generated. Check Ollama or supply a JD."))
    overview = [mentor.bullet(f["category"], f["text"], [company], f["source_ids"]) for f in facts]
    brief = {"company": overview, "resume": tips, "skills": skills, "basis": basis, "notices": notices}
    report = {"company": company, "role": role, "website": inputs["website"], "basis": basis,
              "days": days, "model": model, "sources": sources, "facts": facts, "notices": notices,
              "matched": matched, "related": related, "gaps": gaps, "coverage": coverage(matched, requirements, mode),
              "sections": sections(resume), "preview": resume[:600], "preparation": prep, "brief": brief,
              "pipeline": rag.execution_info(model if model in used else None, available, selected, public_model)}
    cache["passages"] = available + report_passages(report)
    return report


def requirements_name_list(requirements):
    return [item["name"] for item in requirements.values()]


def report_passages(report):
    blocks = [
        ("R1", "Requirement basis and coverage", {"basis": report["basis"], **report["coverage"]}),
        ("R2", "Evidenced skills", report["matched"]),
        ("R3", "Related skills and gaps", {"related": report["related"], "gaps": report["gaps"]}),
        ("R4", "Skills to focus on", report["brief"]["skills"]),
        ("R5", "Existing project and wording", report["preparation"]["rewrites"]),
    ]
    return [{"id": f"{ref}.{number}", "reference": ref, "title": title, "kind": "report", "text": text}
            for ref, title, block in blocks
            for number, text in enumerate(rag.chunk_text(json.dumps(block, ensure_ascii=False)), 1)]


def follow_up(report, question, cached):
    insufficient = {"answer": "The current report does not contain enough evidence for that question.", "source_ids": []}
    if re.search(r"\b(?:keyword coverage|ats score|coverage percentage)\b", question, re.I):
        score = report["coverage"]
        if not score["total"]:
            return {"answer": "Keyword coverage is unavailable because no usable requirements were extracted.", "source_ids": ["R1"]}
        return {"answer": f'{score["matched"]} of {score["total"]} requirements evidenced ({score["percent"]}%). {report["basis"]}.',
                "source_ids": ["R1"]}
    point = re.search(r"\b(?:company\s+)?point\s*#?(\d+)\b", question, re.I)
    if point:
        number = int(point[1])
        facts = report["facts"]
        if not 1 <= number <= len(facts):
            return insufficient
        fact = facts[number - 1]
        return {"answer": f'{fact["text"]} The supporting words are “{fact["quote"]}”. '
                f'For {report["role"]}, think about which inputs, constraints and outcomes this example involves.',
                "source_ids": fact["source_ids"]}
    if re.search(r"interview questions|quiz me", question, re.I) and report["preparation"]["study"]:
        questions = [f'{i}. How would you apply {t["topic"]} here? {t["exercise"]}'
                     for i, t in enumerate(report["preparation"]["study"][:4], 1)]
        return {"answer": "\n".join(questions), "source_ids": ["R4"]}
    if re.search(r"\b(project|projects)\b", question, re.I) and re.search(r"prioriti[sz]e|first|emphasi[sz]e", question, re.I):
        for tip in report["brief"]["resume"]:
            if "Suggested bullet" in tip["text"] and "research experience" not in tip["text"].lower():
                return {"answer": tip["text"], "source_ids": ["R5"]}
    if re.search(r"\b(?:rewrite|rephrase)\b.*\b(?:project|bullet)\b", question, re.I):
        rewrites = report["preparation"]["rewrites"]
        if rewrites:
            chosen = next((r for r in rewrites if "research" not in r["section"].lower()), rewrites[0])
            return {"answer": chosen["suggestion"], "source_ids": ["R5"]}
        return {"answer": "No role-matched project bullet was found in the uploaded resume.", "source_ids": []}
    evidenced_question = re.search(r"\b(?:matched|evidenced|verified)\b", question, re.I) and re.search(r"\bskills?\b", question, re.I)
    about_company = re.search(r"\b(?:more about|tell me about|what does)\b.*\b(?:company|employer)\b", question, re.I)
    first_skill = re.search(r"\b(?:first|1st)\s+skill\b|(?:study|practi[sc]e|prepare).*first|help me prepare", question, re.I)
    query = f'{report["role"]}: {question}'
    if first_skill and not re.search(r"explain|why", question, re.I):
        return {"answer": report["brief"]["skills"][0]["text"], "source_ids": ["R4"]}
    if first_skill:
        query += " " + report["brief"]["skills"][0]["text"]
    try:
        ranked = rag.rank(cached["vectors"], cached["passages"], query, cosine)
        selected = [item for item in ranked if item["score"] >= 0.35][:5]
    except providers.ProviderError:
        log.warning("Follow-up retrieval unavailable.")
        return insufficient
    if evidenced_question:
        supporting = any(item["reference"] == "R2" for item in ranked)
        if supporting and report["matched"]:
            skills = ", ".join(item["requirement"] for item in report["matched"][:12])
            return {"answer": f"The resume contains direct evidence for {skills}.", "source_ids": ["R2"]}
        return {"answer": "No direct matches were evidenced in the resume.", "source_ids": ["R2"]} if supporting else insufficient
    if about_company:
        for item in ranked:
            if item["kind"] != "company" or item["score"] < 0.35:
                continue
            for sentence in re.split(r"(?<=[.!?])\s+", item["text"]):
                if (5 <= len(sentence.split()) <= 45 and company_quote(sentence, report["company"])
                        and not re.search(r"https?://|[\w.+-]+@[\w.-]+\.\w+|\+?\d[\d ()-]{8,}\d", sentence)):
                    return {"answer": sentence, "source_ids": [item["reference"]]}
        return insufficient
    if not selected:
        return insufficient
    if first_skill and not any(item["reference"] == "R4" for item in selected):
        focus = next((item for item in ranked if item["reference"] == "R4"), None)
        if focus:
            selected = [focus, *selected[:4]]
    answer = local_result(report["model"],
        "Answer for the exact company and role in target. Use only the retrieved evidence. "
        "You can explain a skill or generate sample interview questions as practice, labelled as such. "
        "Do not make new company claims or describe unsupported qualifications. "
        "Use only reference IDs from the selected excerpts; if unsupported return no IDs. No URLs.",
        {"target": {"company": report["company"], "role": report["role"]}, "question": question,
         "first_skill": report["brief"]["skills"][0]["text"] if first_skill else None,
         "passages": selected}, FollowUp, set(), tokens=650)
    if not answer:
        return {"answer": report["brief"]["skills"][0]["text"], "source_ids": ["R4"]} if first_skill else insufficient
    # Models occasionally quote a passage ID rather than its displayed reference.
    references = {item["id"]: item["reference"] for item in selected}
    ids = list(dict.fromkeys(references.get(ref, ref) for ref in answer.source_ids))
    if (answer.answer.startswith(("{", "[")) or not ids or not set(ids) <= {item["reference"] for item in selected if item["reference"]}
            or mentor.off_target(answer.answer, report["role"] + question)
            or re.search(r"https?://", answer.answer, re.I)):
        return {"answer": report["brief"]["skills"][0]["text"], "source_ids": ["R4"]} if first_skill else insufficient
    return {"answer": answer.answer, "source_ids": ids}

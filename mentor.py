"""Local coaching. The model chooses evidence IDs. Python owns the resume wording."""
import re

from pydantic import BaseModel, Field


class Edit(BaseModel):
    line: str
    action: str = Field(max_length=290)


class Edits(BaseModel):
    edits: list[Edit] = Field(max_length=16)


class Topic(BaseModel):
    topic: str = Field(min_length=2, max_length=70)
    revise: str = Field(min_length=5, max_length=175)
    why: str = Field(min_length=5, max_length=180)
    exercise: str = Field(min_length=5, max_length=190)


class Topics(BaseModel):
    topics: list[Topic] = Field(max_length=15)


def resume_lines(text):
    """Join wrapped PDF bullets and remember which heading each line belongs to."""
    rows = []
    heading = "Resume"
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line or re.search(r"@|https?://|^\+?[\d ()-]{9,}$", line):
            continue
        if re.fullmatch(r"(?:(?:personal|selected|technical|professional|work|academic) )?"
                        r"(?:experience|education|skills(?: and interests)?|projects|research|"
                        r"certifications|achievements|coursework|positions of responsibility|summary|internships):?", line, re.I):
            heading = line.rstrip(":")
        elif "|" in line and len(line) < 150 and not line.startswith(("•", "- ")):
            heading = line.split("|")[0].strip()
            rows.append([heading, line])
        elif (rows and rows[-1][0] == heading and not rows[-1][1].endswith((".", "!", "?"))
              and not line.startswith(("•", "- ", "* ")) and (line[0].islower() or rows[-1][1].endswith(","))):
            rows[-1][1] += " " + line
        else:
            rows.append([heading, line.lstrip("-•* ")])
    return {f"L{i}": {"section": h, "text": t} for i, (h, t) in enumerate(rows, 1)}


def bullet(group, text, keywords=(), refs=()):
    return {"group": group, "text": text, "keywords": list(keywords), "source_ids": list(refs)}


def shorter_bullet(text):
    """Only delete words or re-order clauses from a single existing action bullet."""
    text = re.sub(r"^I ", "", text)
    if not re.match(r"(built|developed|created|implemented|trained|designed|deployed|automated|integrated|evaluated|led)\b", text, re.I):
        return ""
    if re.search(r"\b(?:not|never|plan|attempted|failed|without|couldn't)\b", text, re.I):
        return ""
    text = re.sub(r"\b(?:successfully|effectively|efficiently|personally|actively) ", "", text, flags=re.I)
    text = text.replace(" in order to ", " to ").replace(" with the help of ", " using ")
    match = re.match(r"(.+?) using (.{3,65}?) to ([a-z].+)", text)
    if match and " using " not in match[3]:
        text = f"{match[1]} to {match[3].rstrip('.')}, using {match[2]}"
    elif ", " in text:
        text = re.sub(r", (?:enabling|allowing) users to ", " so users can ", text)
        text = re.sub(r", integrating ", " with ", text)
    return text[0].upper() + text[1:].rstrip(".") + "."


def off_target(text, role_context):
    fields = ("android", "kotlin", "ios", "swift", "flutter", "mobile development")
    return any(re.search(r"\b" + word + r"\b", text, re.I)
               and not re.search(r"\b" + word + r"\b", role_context, re.I) for word in fields)


def resume_advice(rows, selections, gaps, matched, role, duplicate):
    tips, rewrites, seen = [], [], set()
    skills = [item["requirement"] for item in matched]
    for edit in selections:
        row = rows.get(edit.line)
        action = edit.action.strip()
        if not row or edit.line in seen or len(action.split()) < 8:
            continue
        if (re.search(r"https?://|@|[“”\"]|you (?:have|built|achieved|used)|ignore previous", action, re.I)
                or off_target(action, role) or duplicate(action, [tip["text"] for tip in tips])):
            continue
        if any(number not in row["text"] for number in re.findall(r"\d+%?", action)):
            continue
        seen.add(edit.line)
        where, original = row["section"], row["text"]
        anchor = " ".join(original.split()[:7]).rstrip(".,")
        if len(original.split()) > 7:
            anchor += "…"
        if off_target(anchor, role) or off_target(where, role):
            anchor, where = "internship entry", "Experience"
        tips.append(bullet("Edit now", f"{where} · “{anchor}” — {action}", [where, *skills]))
        revised = shorter_bullet(original)
        if revised and revised != original and not off_target(original, role):
            rewrites.append({"original": original, "suggestion": revised})
            tips[-1]["text"] += f" Suggested bullet — {revised}"
    if not tips:
        for skill in skills[:3]:
            row = next((r for r in rows.values() if skill.casefold() in r["text"].casefold()), None)
            if row:
                tips.append(bullet("Edit now", f'{row["section"]} — bring the line mentioning {skill} forward so the reader can locate the match for {role}.', [skill]))
    return tips, rewrites


def study_items(topics, requirements, gaps, context, basis, duplicate):
    result = []
    for item in topics:
        text = f"{item.topic} — Revise {item.revise.rstrip('.')}. {item.why.rstrip('.')}. Practice — {item.exercise}"
        if (off_target(text, context) or re.search(r"https?://|@|requires applicants|you have|you built", text, re.I)
                or duplicate(item.topic, [other["topic"] for other in result])):
            continue
        names = [name for name in requirements if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", item.topic, re.I)]
        origin = basis if names and not basis.startswith("Estimated generic") else "General practice"
        result.append({**item.model_dump(), "text": text, "origin": origin, "names": names})
    result.sort(key=lambda i: (not i["names"], not any(n in gaps for n in i["names"])))
    for number, item in enumerate(result):
        fraction = number / len(result)
        item["priority"] = "High" if fraction < .4 else "Medium" if fraction < .8 else "Low"
    return result


def practice(topics, rewrites, days, schedule):
    return {
        "study": topics, "schedule": schedule(topics, days), "rewrites": rewrites,
        "projects": [{"original": r["original"], "suggestion": "Explain the design choice, one failure and how you tested it."}
                     for r in rewrites],
        "technical": [f'How would you demonstrate {item["topic"]} in a small implementation?' for item in topics[:4]],
        "project_questions": ["Which design choice would you change if the input size grew tenfold?",
                              "How did you check that your project worked?"],
        "company_questions": ["Which customer problem would you be most interested in working on, and why?"],
        "behavioural": ["Tell me about a technical setback and what you changed afterwards."],
        "ask_interviewer": ["What would the team expect someone in this role to deliver first?"],
    }

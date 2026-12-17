"""Local coaching. The model chooses evidence IDs. Python owns the resume wording."""
import re

from pydantic import BaseModel, Field


class Edit(BaseModel):
    line: str
    focus: str = Field(max_length=75)


class Edits(BaseModel):
    edits: list[Edit] = Field(max_length=16)


class Topic(BaseModel):
    topic: str = Field(min_length=2, max_length=90)
    revise: str = Field(min_length=5, max_length=260)
    why: str = Field(min_length=5, max_length=280)
    exercise: str = Field(min_length=5, max_length=320)


class Topics(BaseModel):
    topics: list[Topic] = Field(max_length=15)


def resume_lines(text):
    """Join wrapped PDF bullets and remember which heading each line belongs to."""
    rows = []
    heading = "Resume"
    in_bullet = False
    for raw in text.replace("\uf0b7", "•").splitlines():
        line = " ".join(raw.split())
        if not line or re.search(r"@|https?://|^\+?[\d ()-]{9,}$", line):
            continue
        if re.fullmatch(r"(?:(?:personal|research|selected|technical|professional|work|academic) )?"
                        r"(?:experience|education|skills(?: and interests)?|projects|research|"
                        r"certifications|achievements|coursework|positions of responsibility|summary|internships):?", line, re.I):
            heading = line.rstrip(":")
        elif ("|" in line or re.search(r"\s[–—]\s.+\s20\d\d$", line)) and len(line) < 150 and not line.startswith(("•", "- ")):
            heading = line.split("|")[0].strip()
            rows.append([heading, line])
        elif (rows and rows[-1][0] == heading and not rows[-1][1].endswith((".", "!", "?"))
              and not line.startswith(("•", "- ", "* ")) and (in_bullet or line[0].islower() or rows[-1][1].endswith(","))):
            rows[-1][1] += " " + line
            continue
        else:
            rows.append([heading, line.lstrip("-•* ")])
        in_bullet = line.startswith(("•", "- ", "* "))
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
    if ", achieving " in text:
        method, outcome = text.split(", achieving ", 1)
        return f"{method}. Achieved {outcome.rstrip('.')}."
    match = re.match(r"(.+?) using (.{3,65}?) to ([a-z].+)", text)
    if match and " using " not in match[3]:
        text = f"{match[1]} to {match[3].rstrip('.')}, using {match[2]}"
    elif " to explore " in text and " while " in text:
        text = text.replace(" while generating ", " and generate ")
    elif ", " in text:
        text = re.sub(r", (?:enabling|allowing) users to ", " so users can ", text)
        text = re.sub(r", integrating ", " with ", text)
    if " to explore " in text and " and generate " in text:
        start, rest = text.split(" to explore ", 1)
        methods, output = rest.split(" and generate ", 1)
        text = f"{start} to generate {output.rstrip('.')}. Explored {methods}"
    return text[0].upper() + text[1:].rstrip(".") + "."


def off_target(text, role_context):
    fields = ("android", "kotlin", "ios", "swift", "flutter", "mobile development")
    return any(re.search(r"\b" + word + r"\b", text, re.I)
               and not re.search(r"\b" + word + r"\b", role_context, re.I) for word in fields)


def resume_advice(rows, selections, matched, role):
    """Rank lines locally. Only Python may construct suggested résumé wording."""
    tips, rewrites, seen = [], [], set()
    skills = [item["requirement"] for item in matched]
    focus = {e.line: e.focus for e in selections if e.line in rows and e.focus in rows[e.line]["text"]}
    ordered = list(dict.fromkeys([*focus, *rows]))
    for key in ordered:
        if key not in rows:
            continue
        where, original = rows[key]["section"], rows[key]["text"]
        revised = shorter_bullet(original)
        if not revised or off_target(original, role) or original in seen:
            continue
        seen.add(original)
        if re.search(r"\d+(\.\d+)?%", original):
            result = original.split(", achieving ")[-1].rstrip(".")
            if "agreement" in result.lower():
                action = "Keep the comparison baseline next to the agreement figure. Explain what was compared so readers can distinguish agreement from predictive accuracy."
            else:
                action = "Separate the method from the measured result. Keep the dataset and test conditions visible so the interviewer can ask how you evaluated the model."
        elif re.search(r"\b(RAG|retrieval|embedding[s]?)\b", original, re.I):
            action = "Lead with what gets retrieved and the user task. Replace exploratory wording with the actual input and output so you can explain what retrieval contributes."
        elif re.search(r"history|persistent|storage", original, re.I):
            action = "Separate persistence from the model call. Name the operations a user can perform so an interviewer can probe state management."
        elif re.search(r"\bAPI\b", original):
            action = "Put the integration and its user-visible purpose ahead of the framework list. This makes the boundary between application code and the external service clear."
            if ", integrating " in original:
                task, api = original.rstrip(".").split(", integrating ", 1)
                revised = f"Integrated {api}. {task}."
        elif re.search(r"\b(inputs?|upload[s]?)\b", original, re.I):
            action = "Use this line to show how inputs change the output. Merge it with the preceding description if they describe the same feature."
        else:
            action = "Use this implementation as a project example. Keep the action and its purpose together so the interviewer can identify your contribution."
        anchor = focus.get(key) or " ".join(original.split()[:7]).rstrip(".,") + "…"
        text = f"{where} · “{anchor}” — {action}"
        if revised != original:
            rewrites.append({"original": original, "suggestion": revised, "section": where})
            text += " Suggested bullet — " + revised
        if action not in seen:
            tips.append(bullet("Edit now", text, [where, *skills]))
            seen.add(action)
    # Prefer evidence from projects and research over disconnected keyword lists.
    work = " ".join(row["text"] for row in rows.values() if shorter_bullet(row["text"])).lower()
    for row in rows.values():
        where, original = row["section"], row["text"]
        if "skill" not in where.lower() or ":" not in original:
            continue
        label, values = original.split(":", 1)
        items = [v.strip() for v in values.split(",") if v.strip()]
        if len(items) < 2:
            continue
        linked = [v for v in items if v.lower() in work and len(v) > 2]
        relevant = [v for v in items if any(v.lower() == s.lower().removesuffix(" programming") for s in skills)]
        if "interest" in label.lower():
            action = f"Shorten “{values.strip()}” to make room for one design choice from your strongest project. A concrete decision gives the interviewer more to discuss than a list of interests."
        elif "framework" in label.lower() and linked:
            action = f"Move {', '.join(linked)} next to the project that uses it. Keep a separate tools line for the rest so your application stack and modelling tools are easy to distinguish."
        elif linked and len(linked) == 1 and any(" " in item for item in items):
            action = f"Replace the bare keyword {linked[0]} with its precise method from the project or research entry. Keep the other methods separate if they are coursework only."
        elif linked:
            action = f"Pair {', '.join(linked)} with their examples in Projects. Shorten the remaining list to tools you can demonstrate so the reader can distinguish real integrations from familiarity."
        elif relevant and items[0] != relevant[0]:
            action = f"Put {', '.join(relevant)} first for {role}. Suggested order — {', '.join(relevant + [v for v in items if v not in relevant])}."
        elif relevant:
            action = f"Keep {', '.join(relevant)} near the top. If used in a specific project, name the operation there so the reader can distinguish hands-on use from familiarity."
        elif len(items) >= 5:
            action = f"Split the list beginning with {items[0]} and {items[1]} into concepts you applied and topics studied. Tie the applied ones to a result you can defend."
        else:
            continue
        tips.append(bullet("Edit now", f"{where} · {label} — {action}", [label, *relevant, *linked]))
    if not tips:
        for skill in skills[:3]:
            row = next((r for r in rows.values() if skill.casefold() in r["text"].casefold()), None)
            if row and row["section"] not in seen:
                seen.add(row["section"])
                tips.append(bullet("Edit now", f'{row["section"]} — bring the line mentioning {skill} forward so the reader can locate the match for {role}.', [skill]))
    return tips, rewrites


def study_items(topics, requirements, gaps, context, basis, duplicate):
    result = []
    for item in topics:
        reason = item.why[0].upper() + item.why[1:].rstrip(".")
        text = f"{item.topic} — Revise {item.revise.rstrip('.')}. {reason}. Practice — {item.exercise.rstrip('.')}."
        if (off_target(text, context) or re.search(r"https?://|@|requires applicants|you have|you built", text, re.I)
                or duplicate(item.topic, [other["topic"] for other in result])):
            continue
        names = [name for name in requirements if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", item.topic, re.I)]
        origin = basis if names and not basis.startswith("Estimated generic") else "General practice"
        result.append({**item.model_dump(), "text": text, "origin": origin, "names": names})
    if not basis.startswith("Estimated generic"):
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

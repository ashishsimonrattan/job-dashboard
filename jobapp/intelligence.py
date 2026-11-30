"""Job/candidate matching and the verified fact sheet every AI feature is grounded in.

Facts come ONLY from resume/base_resume.tex and profile.json. Nothing here invents experience: skills count as
"yours" only if they literally appear in the résumé.
"""
import json
import re
from functools import lru_cache

from .config import RESUME_DIR, load_profile

# canonical name -> regex (applied to lower-cased text)
SKILLS = {
    "Go": r"\bgolang\b|\bgo\b(?=\s*(?:,|/|\)|and\b|or\b|lang|programming|developer|services|microservices|backend))",
    "Python": r"\bpython\b", "Java": r"\bjava\b(?!\s*script)", "C++": r"c\+\+|\bcpp\b", "C": r"\bc\s*/\s*c\+\+|\bc,\s*c\+\+",
    "JavaScript": r"\bjavascript\b|\bjs\b", "TypeScript": r"\btypescript\b", "Rust": r"\brust\b", "Kotlin": r"\bkotlin\b",
    "Scala": r"\bscala\b", "Ruby": r"\bruby\b|\brails\b", "PHP": r"\bphp\b", "C#": r"c#|\.net\b", "Swift": r"\bswift\b",
    "React": r"\breact\b|react\.?js|react-based", "Next.js": r"next\.?js", "Angular": r"\bangular\b", "Vue": r"\bvue",
    "Node.js": r"node\.?js", "Spring Boot": r"\bspring\b", "Django": r"\bdjango\b", "Flask": r"\bflask\b",
    "FastAPI": r"\bfastapi\b", "SQL": r"\bsql\b", "PostgreSQL": r"postgres", "MySQL": r"\bmysql\b", "MongoDB": r"mongo",
    "Redis": r"\bredis\b", "Kafka": r"\bkafka\b", "Spark": r"\bspark\b", "Airflow": r"\bairflow\b",
    "Elasticsearch": r"elasticsearch|\belastic\b", "Couchbase": r"couchbase", "Oracle": r"\boracle\b",
    "DynamoDB": r"dynamo", "Cassandra": r"cassandra", "Docker": r"\bdocker\b|container", "Kubernetes": r"kubernetes|\bk8s\b",
    "AWS": r"\baws\b|amazon web services", "GCP": r"\bgcp\b|google cloud", "Azure": r"\bazure\b", "Terraform": r"terraform",
    "CI/CD": r"ci/cd|continuous (integration|delivery|deployment)|github actions|jenkins", "Linux": r"\blinux\b|\bunix\b",
    "Git": r"\bgit\b", "Microservices": r"micro-?services?", "Distributed systems": r"distributed (systems?|storage|synchroni)",
    "REST APIs": r"\brest(ful)?\b", "gRPC": r"\bgrpc\b", "Protocol Buffers": r"protocol buffers?|protobuf", "GraphQL": r"graphql",
    "Event-driven": r"event[\s-]driven|asynchronous processing|message queue", "WebSockets": r"websocket",
    "Observability": r"observability|monitoring|splunk|grafana|prometheus|alert", "Splunk": r"splunk", "Grafana": r"grafana",
    "Testing": r"unit test|testing|gtest|junit|pytest", "GenAI/LLMs": r"\bllms?\b|genai|generative ai|large language",
    "RAG": r"\brag\b|retrieval[\s-]augmented", "Vector search": r"vector|embedding|semantic search",
    "AI agents": r"ai agents?|agentic", "Machine learning": r"machine learning|\bml\b|deep learning|pytorch|tensorflow",
    "Data structures & algorithms": r"data structures|algorithms|\bdsa\b|competitive programming|leetcode|codeforces",
    "System design": r"system design|low[\s-]latency|scalab|high availability|highly available",
    "Security": r"security|cryptograph|\bauth(entication|orization)\b|jwt|oauth",
}
FOCUS_WEIGHT = {"backend": 10, "distributed": 10, "fullstack": 9, "reliability": 8, "data": 7, "frontend": 6}
AI_TITLE = re.compile(r"\b(ai|ml|machine learning|llm|genai|applied scientist)\b", re.I)
# Testing-centred roles are a weaker fit for an SDE profile; they stay listed but rank lower.
OFF_TRACK_TITLE = re.compile(r"\b(qa|quality assurance|quality engineer|sdet|tester|test(ing)?|automation test)\b", re.I)
# Verified skills that imply a broader one (RAG pipelines and AI agents are hands-on LLM work).
IMPLIES = {"RAG": ["GenAI/LLMs"], "AI agents": ["GenAI/LLMs"], "Vector search": ["GenAI/LLMs"]}
AUTOMATABLE_ATS = ("greenhouse", "lever", "ashby", "workable")
REDIRECT_ATS = ("linkedin", "naukri", "indeed", "hirist")     # may hand off to an automatable ATS
MANUAL_ATS = ("google", "microsoft", "amazon", "workday", "smartrecruiters", "yc", "other")


def _plain(tex):
    text = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", tex)
    text = text.replace("$\\sim$", "~").replace("\\%", "%").replace("\\&", "&").replace("\\,", " ")
    text = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", " ", text)
    text = re.sub(r"\s+", " ", re.sub(r"[{}$|]", " ", text)).strip()
    return re.sub(r"\s+([,.;:)])", r"\1", text)  # "guardrails , and" -> "guardrails, and"


def _groups(text):
    """Top-level {...} groups of a LaTeX fragment (handles nesting such as {\\textbf{x}})."""
    out, depth, start = [], 0, None
    for index, char in enumerate(text):
        if char == "{" and text[index - 1:index] != "\\":
            if depth == 0:
                start = index + 1
            depth += 1
        elif char == "}" and text[index - 1:index] != "\\" and depth:
            depth -= 1
            if depth == 0:
                out.append(text[start:index])
    return out


@lru_cache(maxsize=1)
def _resume_cached(mtime):
    source = (RESUME_DIR / "base_resume.tex").read_text(encoding="utf-8")
    macros = {name: value for name, value in re.findall(r"\\providecommand\{\\(\w+)\}\{([^}]*)\}", source)}
    lines = source.splitlines()
    begin = next((i for i, line in enumerate(lines) if "\\begin{document}" in line), 0)
    lines = lines[begin:]
    bullets, roles, projects, education, skills, header = [], [], [], [], [], []
    section, current = None, None
    for index, line in enumerate(lines):
        stripped = line.strip()
        heading = re.match(r"\\section\{([^}]*)\}", stripped)
        if heading:
            section = heading.group(1)
            continue
        if section is None:
            header.append(_plain(stripped))  # contact line, Codeforces rating
            continue
        if stripped.startswith("\\resumeSubheading"):
            first = _groups(stripped[len("\\resumeSubheading"):])
            second = _groups(lines[index + 1].strip()) if index + 1 < len(lines) else []
            org, place = (first + ["", ""])[:2]
            role, when = (second + ["", ""])[:2]
            if section == "Education":
                education.append(f"{_plain(role)}, {_plain(org)} ({_plain(place)}; {_plain(when)})")
            else:
                current = _plain(org)
                roles.append(f"{_plain(role)} at {_plain(org)}, {_plain(place)} ({_plain(when)})")
        elif stripped.startswith("\\resumeProjectHeading"):
            groups = _groups(stripped[len("\\resumeProjectHeading"):]) + _groups(lines[index + 1].strip() if index + 1 < len(lines) else "")
            current = f"Project {_plain(groups[0])}" if groups else "Project"
            projects.append(" | ".join(_plain(g) for g in groups))
        elif re.match(r"\\resume(?:Project)?Item\{", stripped):
            bullets.append({"where": current, "text": _plain(stripped)})
        elif re.match(r"\\textbf\{[^}]+\}:", stripped):
            expanded = re.sub(r"\\(resume\w+)", lambda m: macros.get(m.group(1), m.group(0)), stripped)
            skills.append(_plain(expanded))
        elif section == "Technical Skills" and _plain(stripped) and skills:
            skills[-1] += " " + _plain(stripped)  # continuation lines, e.g. the certifications list
    text = " ".join([b["text"] for b in bullets] + roles + projects + education + skills + header).lower()
    header_text = re.sub(r"\b(document|center)\b|-?\d+pt\b|\\\\", " ", " ".join(h for h in header if h))
    return {"text": text, "bullets": bullets, "roles": roles, "projects": projects, "skills": skills,
            "education": education, "header": re.sub(r"\s+", " ", header_text).strip()}


def resume():
    path = RESUME_DIR / "base_resume.tex"
    return _resume_cached(path.stat().st_mtime)


def candidate_skills():
    text = resume()["text"]
    have = {name for name, pattern in SKILLS.items() if re.search(pattern, text)}
    for skill, implied in IMPLIES.items():
        if skill in have:
            have.update(implied)
    return have


def jd_skills(job):
    text = f"{job.get('title', '')} {job.get('title', '')} {job.get('description') or ''}".lower()
    counts = {name: len(re.findall(pattern, text)) for name, pattern in SKILLS.items()}
    return [name for name, count in sorted(counts.items(), key=lambda kv: -kv[1]) if count][:14]


def fact_sheet(max_bullets=40):
    """Compact, verified candidate facts for AI prompts. The model must not claim anything beyond this."""
    profile = load_profile()
    data = resume()
    lines = [
        f"Name: {profile.get('full_name') or 'Ashish Simon Rattan'}",
        f"Location: {profile.get('location', 'Bengaluru, India')}",
        f"Current role: {profile.get('current_title', '')} at {profile.get('current_company', '')}",
        f"Total professional experience: {profile.get('years_experience', '')} years",
        f"Notice period: {profile.get('notice_period', 'not stated')}",
        f"Links: LinkedIn {profile.get('linkedin', '')}; GitHub {profile.get('github', '')}; website {profile.get('website', '')}",
        f"Header: {data['header']}",
        "Roles: " + "; ".join(data["roles"]),
        "Projects: " + "; ".join(data["projects"]),
        "Education: " + "; ".join(data["education"]),
        "Skills: " + " | ".join(data["skills"]),
        "Résumé bullets (verified facts):",
    ]
    lines += [f"- [{b['where']}] {b['text']}" for b in data["bullets"][:max_bullets]]
    return "\n".join(lines)


def score(job):
    """(0-100 match score, reasons dict). Grounded in skills present in the base résumé."""
    from .tailor import choose_focus  # lazy: tailor imports a lot

    have = candidate_skills()
    wanted = jd_skills(job)
    matched = [s for s in wanted if s in have]
    missing = [s for s in wanted if s not in have]
    # Coverage alone over-rewards thin JDs ("Python, SQL" = 100%), so breadth of overlap carries a third.
    points = (30 * len(matched) / len(wanted) + 15 * min(len(matched), 6) / 6) if wanted else 15
    notes = []

    exp = job.get("exp_min")
    if exp is None:
        points += 14
    elif exp <= 1:
        points += 20
        notes.append("Open to freshers" if exp == 0 else f"JD asks {exp:g}+ yrs")
    elif exp <= 2:
        points += 16
        notes.append(f"JD asks {exp:g}+ yrs")
    else:
        points += 4
        notes.append(f"JD asks {exp:g}+ yrs (above your experience)")

    points += {"entry": 15, "match": 12, "unknown": 10, "stretch": 5, "tracked": 8}.get(job.get("fit"), 8)
    if job.get("fit") == "entry":
        notes.append("Entry-level / new-grad title")
    elif job.get("fit") == "stretch":
        notes.append("Level II title (stretch)")

    if AI_TITLE.search(job.get("title", "")):
        focus, focus_points = "ai", 8
    else:
        focus = choose_focus({"title": job.get("title", ""), "description": job.get("description") or ""})
        focus_points = FOCUS_WEIGHT.get(focus, 6)
    points += focus_points

    location = (job.get("location") or "").lower()
    if re.search(r"bengaluru|bangalore", location):
        points += 5
        notes.append("Bengaluru")
    elif "remote" in location:
        points += 4
        notes.append("Remote")
    else:
        points += 3
    if OFF_TRACK_TITLE.search(job.get("title", "")):
        points -= 15
        notes.append("QA/test-focused role")
    reasons = {"matched": matched, "missing": missing[:6], "focus": focus, "notes": notes}
    return round(max(0.0, min(100.0, points)), 1), reasons


def score_fields(job):
    value, reasons = score(job)
    return {"match_score": value, "match_reasons": json.dumps(reasons)}


def apply_mode(ats):
    if ats in AUTOMATABLE_ATS:
        return "auto"
    if ats in REDIRECT_ATS:
        return "maybe"
    return "manual"

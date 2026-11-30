"""Drafts free-text application answers from facts in the base résumé only.

The JD and company decide which facts are used and how they are framed; no new claims are made.
"""
import re

from .config import RESUME_DIR

STOP = set("""a an and are as at be by can do for from has have how i in is it its of on or our please share that the their
this to us we what when where which who why will with you your about any tell describe give example briefly role team
work working company job position""".split())
TECH = ["Go", "Golang", "Java", "Python", "C++", "Kafka", "Kubernetes", "Docker", "gRPC", "REST", "microservices",
        "distributed systems", "observability", "Splunk", "React", "Spring Boot", "PostgreSQL", "Azure", "AWS", "CI/CD",
        "incident", "reliability", "latency", "performance", "security", "cryptograph", "data pipelines", "event-driven",
        "APIs", "backend", "full-stack", "WebSockets", "authentication", "deployment", "automation", "AI"]
ESSAY = re.compile(r"tell us|describe|why|achievement|accomplish|proud|project|share|explain|walk us|example|"
                   r"cover letter|anything else|additional information|motivat|interest", re.I)
LINKS = re.compile(r"\blinks?\b|url|github|portfolio|open[\s-]?source", re.I)
_facts = None


def _clean(tex):
    tex = re.sub(r"\\textbf\{([^}]*)\}", r"\1", tex)
    tex = tex.replace(r"\%", "%").replace("$\\sim$", "~").replace("\\&", "&")
    return re.sub(r"\\[a-zA-Z]+\{?|[{}]", "", tex).strip()


def facts():
    """[(context, sentence)] from the experience and project bullets of base_resume.tex."""
    global _facts
    if _facts is None:
        _facts, context = [], "At Amadeus Software Labs"
        for line in (RESUME_DIR / "base_resume.tex").read_text(encoding="utf-8").splitlines():
            if "resumeSubheading{Legal Trust Network" in line:
                context = "During my internship at Legal Trust Network"
            elif "resumeProjectHeading{SoulScape" in line:
                context = "On SoulScape, a full-stack travel platform I built"
            match = re.search(r"\\resume(?:Project)?Item\{(.*)\}\s*$", line)
            if match:
                _facts.append((context, _clean(match.group(1)).rstrip(".")))
    return _facts


def _tokens(text):
    return {w for w in re.findall(r"[a-z][a-z+#/.-]{1,}", (text or "").lower()) if w not in STOP}


def _sentence(context, fact):
    return f"{context}, I {fact[0].lower()}{fact[1:]}."


def _keywords(job, limit=3):
    text = f"{job.get('title', '')} {job.get('description') or ''}"
    found = [(len(re.findall(rf"(?<![a-z]){re.escape(k.lower())}(?![a-z])", text.lower())), k) for k in TECH]
    found = [f for f in found if f[0]]
    return [k for _, k in sorted(found, key=lambda x: -x[0])[:limit]]


def draft(question, job, profile):
    if re.search(r"\blinks?\b|url", question, re.I) or (LINKS.search(question) and not ESSAY.search(question)):
        return (f"GitHub: {profile.get('github')}\nLinkedIn: {profile.get('linkedin')}\n"
                f"SoulScape (live project): https://www.soulscapeindia.com")
    q_tokens = _tokens(question)
    jd_tokens = _tokens(f"{job.get('title', '')} {job.get('description') or ''}")
    impact = 4 if re.search(r"achiev|accomplish|proud|impact", question, re.I) else 0
    scored = sorted(facts(), key=lambda f: -(3 * len(_tokens(f[1]) & q_tokens) + len(_tokens(f[1]) & jd_tokens)
                                                + (impact if re.search(r"\d", f[1]) else 0)))
    best, second = scored[0], scored[1]
    company, title = job.get("company", "your team"), job.get("title", "this role")
    keywords = ", ".join(_keywords(job)) or "building reliable backend systems"
    second_text = _sentence(*second)
    if second[0] == best[0]:
        second_text = f"I also {second[1][0].lower()}{second[1][1:]}."
    body = f"{_sentence(*best)} {second_text}"
    asks_built = re.search(r"(tool|system|project|feature|service)\s+(that\s+)?you\s+(built|created|wrote|designed)", question, re.I)
    if asks_built and asks_built.group(1).lower() not in best[1].lower():
        subject = re.search(r"(?:about|describe)\s+(?:a|an|the)\s+(.{3,60}?)\s+(?:tool|system|project|feature|service)\s", question, re.I)
        thing = f"{subject.group(1)} {asks_built.group(1)}" if subject else asks_built.group(1)
        return (f"I haven't built a standalone {thing} myself, so here is the closest work I've done. {body} "
                f"I'd be excited to go deeper on this in the {title} role at {company}.")
    if re.search(r"why|interest|motivat", question, re.I):
        return (f"The {title} role at {company} centres on {keywords}, which is the work I do every day. {body} "
                f"I want to bring that production experience to {company} and keep growing as an engineer there.")
    if re.search(r"achiev|accomplish|proud", question, re.I):
        return f"{body} Both taught me to own production systems end to end, which is what {company}'s {title} role is about ({keywords})."
    return f"{body} This experience lines up with {company}'s focus on {keywords} in the {title} role."

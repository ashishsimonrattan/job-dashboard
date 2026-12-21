"""Builds a one-page tailored résumé from verified LaTeX content.

Per job, the Profile text and skill order change, experience/project bullets are reordered by JD relevance, and
the least relevant bullets (and the optional AI/ML and Code Quality skill rows) are dropped until the résumé fits
one page. Bullet wording, section order, and layout stay exactly as in resume/base_resume.tex.

Enhanced with smart resume tailoring backend that:
  - Analyzes job descriptions to extract keywords
  - Maps JD requirements to Amadeus experience
  - Tailors profile summary with JD keywords for ATS matching
  - Reorders skills to match job description priorities
"""
import re
import shutil
import subprocess

from .config import BUILD_DIR, RESUME_DIR, load_profile, load_settings
from . import resume_tailor_backend

PROFILES = {
    "backend": r"""\textbf{Software Development Engineer} building low-latency backend APIs, event-driven services, and production alerts.
  Built Python financial-incident detection, Kafka pipelines, and 100+ SLA-based Splunk alerts.
  Cut API latency from approximately 5s to 150ms and built a full-stack platform with Spring Boot, PostgreSQL, and Next.js.""",
    "java": r"""\textbf{Software Development Engineer} with Java/Spring Boot, REST API, microservices, and cloud-native
  experience. Built a Spring Boot platform with 30+ domain services and approximately 200 REST APIs.
  Migrated 15 legacy services to Golang microservices and deployed services using Docker and Kubernetes;
  experienced in production debugging, testing, and observability.""",
    "reliability": r"""\textbf{Software Development Engineer} focused on low-latency distributed services, production observability, and incident automation.
  Deployed Go microservices with Docker and Kubernetes, cut API latency from approximately 5s to 150ms, and reduced manual monitoring by 80\% with 100+ SLA-based Splunk alerts.
  Built Kafka event pipelines and Python production incident tooling.""",
    "distributed": r"""\textbf{Software Development Engineer} focused on distributed systems, latency, and production reliability in Go and Python.
  Migrated 15 legacy services to Go microservices, built Kafka pipelines, and reduced manual monitoring by 80\% with Splunk alerts.
  Built GTest validation suites and shipped real-time WebSocket chat for a full-stack platform.""",
    "frontend": r"""\textbf{Software Development Engineer} building production web applications with React and Next.js,
  supported by Python, Java/Spring Boot, and Golang.
  Built REST APIs and React Admin UI pages with a sub-300ms latency SLO.
  Owns a full-stack social travel platform with JWT/OTP authentication and real-time WebSocket chat.""",
    "fullstack": r"""\textbf{Software Development Engineer} building full-stack features with React, Next.js, Spring Boot, and PostgreSQL.
  Shipped 10+ REST APIs and React admin pages, automated production incident detection in Python, and deployed Go services with Docker and Kubernetes.
  Built a full-stack platform with authentication, real-time chat, and containerized services.""",
    "data": r"""\textbf{Software Development Engineer} building event-driven data pipelines and backend services.
  Built Kafka event pipelines for asynchronous processing and cross-service synchronization, and automated Python financial-incident detection over production data.
  Reduced manual monitoring by 80\% with 100+ SLA-based Splunk alerts and cut API latency from approximately 5s to 150ms.""",
}

LANGUAGES = {
    "Go": r"\bgolang\b|\bgo\b(?=\s*(?:,|/|\)|and\b|or\b|lang|programming|developer|services|microservices|backend))",
    "Python": r"\bpython\b",
    "Java": r"\bjava\b(?!\s*script)",
    "C++": r"c\+\+|\bcpp\b",
    "C": r"\bc\s*/\s*c\+\+|\bc,\s*c\+\+|\bc programming\b",
}
# React/Next.js work in the résumé implies these; they are only listed when the job asks for them.
OPTIONAL_LANGUAGES = {"JavaScript": r"\bjavascript\b|\bnode\.?js\b", "TypeScript": r"\btypescript\b"}
FRAMEWORKS = {
    "React.js": r"\breact", "Next.js": r"\bnext\.?js", "Spring Boot": r"\bspring", "Hibernate": r"hibernate|\bjpa\b|\borm\b",
    "Angular": r"\bangular", "GORM": r"\bgorm\b|\bgolang\b",
    "GTest": r"\bgtest\b|google ?test|unit test|testing",
}
TOOLS = {
    "AWS": r"\baws\b|amazon web services", "GCP": r"\bgcp\b|google cloud", "Docker": r"docker|container", "Kubernetes": r"kubernetes|\bk8s\b",
    "Azure": r"\bazure\b", "Splunk": r"splunk|observability|monitoring", "Grafana": r"grafana|observability|monitoring",
    "CI/CD": r"ci/cd|continuous (integration|delivery|deployment)", "Git": r"\bgit\b",
}
FOCUS = {
    "java": r"\bjava\b(?!\s*script)|\bspring\b|\bj2ee\b|\bhibernate\b",
    "frontend": r"front[\s-]?end|\breact\b|\bui\b|javascript|typescript|\bcss\b|\bhtml\b|web app",
    "fullstack": r"full[\s-]?stack",
    "reliability": r"\bsre\b|reliability|observability|on-?call|incident|kubernetes|devops|infrastructure|monitoring",
    "data": r"data engineer|\bspark\b|\betl\b|data pipeline|warehouse|\bairflow\b|\bkafka\b",
    "distributed": r"distributed systems?|\bgolang\b|scalab|concurren|low[\s-]latency",
    "backend": r"back[\s-]?end|\bapi\b|microservice|server[\s-]side",
}


def _count(pattern, text, flags=re.I):
    return len(re.findall(pattern, text, flags))


def _ordered(options, text):
    base = list(options)
    return sorted(base, key=lambda name: (-min(_count(options[name], text), 5), base.index(name)))


def choose_focus(job):
    title = job["title"].lower()
    text = f"{job['title']} {job['title']} {job['title']}\n{job.get('description') or ''}"
    if re.search(r"front[\s-]?end|\bui\b", title):
        return "frontend"
    if re.search(r"full[\s-]?stack", title):
        return "fullstack"
    if re.search(r"\bsre\b|reliability|devops|infra", title):
        return "reliability"
    if re.search(r"data engineer", title):
        return "data"
    scores = {name: _count(pattern, text) for name, pattern in FOCUS.items()}
    scores["fullstack"] += min(scores["frontend"], scores["backend"]) // 2
    best = max(scores, key=lambda name: (scores[name], name == "backend"))
    # Generic SWE descriptions mention UI work in passing; only pick frontend when it clearly dominates.
    if best == "frontend" and scores["backend"] + scores["distributed"] >= scores["frontend"] / 2:
        best = "fullstack"
    return best if scores[best] else "backend"


def skills_for(job):
    text = f"{job['title']}\n{job.get('description') or ''}"
    languages = _ordered(LANGUAGES, text)
    extras = [name for name, pattern in OPTIONAL_LANGUAGES.items() if re.search(pattern, text, re.I)]
    if extras:
        languages = languages[:2] + extras + languages[2:]
    return languages, _ordered(FRAMEWORKS, text), _ordered(TOOLS, text)



def skills_for_smart(job):
    """Enhanced skill extraction using smart backend analysis.
    
    Uses resume_tailor_backend to:
    1. Analyze job description for technical keywords
    2. Extract languages, frameworks, tools, and domains
    3. Reorder skills to match job priorities
    4. Maximize ATS matching and relevance
    """
    try:
        analysis = resume_tailor_backend.analyze_and_tailor(job)
        text = f"{job['title']}\n{job.get('description') or ''}"
        base_languages, base_frameworks, base_tools = skills_for(job)
        jd_keywords = analysis['jd_keywords']
        languages, frameworks, tools = resume_tailor_backend.reorder_skills_for_jd(
            jd_keywords, base_languages, base_frameworks, base_tools)
        return languages, frameworks, tools, analysis
    except Exception as e:
        from . import db
        db.log('tailor', 'warn', f'Smart tailoring failed: {str(e)[:100]}')
        languages, frameworks, tools = skills_for(job)
        return languages, frameworks, tools, None


def _tex(value):
    return value.replace("&", r"\&").replace("#", r"\#").replace("%", r"\%")


def safe_name(value):
    return re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_") or "Company"


def _measure(pdf):
    import pymupdf

    def extent(page):
        blocks = [b for b in page.get_text("blocks") if b[4].strip()]
        return (min(b[1] for b in blocks), max(b[3] for b in blocks)) if blocks else (0, 0)

    with pymupdf.open(pdf) as document:
        first = extent(document[0])
        # Page 2+ content height plus the section gap it would need on page 1.
        overflow = sum(extent(page)[1] - extent(page)[0] + 14 for page in list(document)[1:])
        return {"pages": len(document), "text": document[0].get_text(), "last_y": first[1], "overflow": overflow}


def _compile(workdir, stem):
    settings = load_settings()
    result = subprocess.run(
        [settings["tectonic"], "--keep-logs", f"{stem}.tex"], cwd=workdir, capture_output=True, text=True, timeout=180,
    )
    pdf = workdir / f"{stem}.pdf"
    if result.returncode != 0 or not pdf.exists():
        raise RuntimeError(f"LaTeX build failed: {(result.stderr or result.stdout)[-400:]}")
    log = (workdir / f"{stem}.log").read_text(encoding="utf-8", errors="replace")
    metrics = _measure(pdf)
    problems = []
    if metrics["pages"] != 1:
        problems.append(f"{metrics['pages']} pages")
    if "Overfull" in log:
        problems.append("overfull line")
    profile = load_profile()
    for required in (profile.get("full_name", ""), profile.get("email", ""), "Experience", "Education"):
        if not required:
            continue
        if required not in metrics["text"]:
            problems.append(f"missing '{required}'")
    return pdf, problems, metrics


# ---- JD-driven bullet selection --------------------------------------------------------------------------------
# Bullets are reordered and the least JD-relevant ones dropped until the résumé fits one page. Wording never changes,
# no section is removed, and every role keeps a minimum number of bullets.
BULLET = re.compile(r"^\\(?:resumeItem|resumeProjectItem)\{")
OPTIONAL_SKILL_ROW = re.compile(r"^\s*\\textbf\{(?:AI/ML|Code Quality)")
MIN_BULLETS = {"newest_role": 3, "other_role": 1, "project": 2}
PAGE_BOTTOM = 750      # y (pt) of the last usable text line on a letter page with this layout
LINE_PT = 12.6         # \small line height with \baselinestretch 1.05; each bullet adds ~3pt of item spacing
CHARS_PER_LINE = 130   # measured: 121-char bullets fit one line, 157 chars wrap to two
QUANTIFIED = re.compile(r"\d+\s*%|\d+\s*ms\b|\d+[kK]?\+|\d+x\b")
TECH_TERMS = {
    "go", "python", "java", "c++", "c", "javascript", "typescript", "react", "next.js", "spring", "hibernate", "angular",
    "gorm", "gtest", "kafka", "kubernetes", "docker", "aws", "gcp", "azure", "splunk", "grafana", "ci/cd", "git", "rest",
    "api", "microservices", "distributed", "latency", "grpc", "protocol", "buffers", "postgresql", "couchbase", "oracle",
    "sql", "ai", "rag", "agent", "agents", "embeddings", "vector", "search", "semantic", "testing", "quality", "static",
    "sonarqube", "security", "cryptographic", "observability", "monitoring", "alerts", "incident", "websocket", "jwt",
    "authentication", "backend", "frontend", "full-stack", "pipelines", "event-driven", "asynchronous", "scalability",
    "performance", "reliability", "linux", "data", "cloud", "ui", "admin", "serialization", "storage", "caching",
}
SYNONYMS = {
    "golang": "go", "k8s": "kubernetes", "llm": "ai", "llms": "ai", "genai": "ai", "ml": "ai", "postgres": "postgresql",
    "apis": "api", "microservice": "microservices", "tests": "testing", "test": "testing", "unit": "testing",
    "nextjs": "next.js", "reactjs": "react", "react.js": "react", "springboot": "spring", "cpp": "c++", "c/c++": "c++",
    "back-end": "backend", "front-end": "frontend", "fullstack": "full-stack", "event": "event-driven",
    "streaming": "kafka", "containers": "docker", "container": "docker", "observable": "observability",
    "alerting": "alerts", "restful": "rest", "agentic": "agent", "retrieval": "rag", "embedding": "embeddings",
}
STOP = set("""a an and the for with from into using use used across over under via per of to in on at by as or is are be
this that these those our your their its it we you they will can built build building designed design implemented
implement enabling enable improving improve reduced reduce cut created create integrated integrate shipped ship owning
own experience years year team teams work working strong ability skills knowledge good excellent software engineer
engineering engineers development developer developers role job including such well new more all any etc""".split())


def _plain(tex):
    text = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", tex)
    text = text.replace("$\\sim$", "~").replace("\\%", "%").replace("\\&", "&")
    text = re.sub(r"\\[a-zA-Z]+\*?", " ", text)
    return re.sub(r"\s+", " ", re.sub(r"[{}$]", " ", text)).strip()


def _terms(text):
    out = []
    for word in re.findall(r"[a-z][a-z0-9+#./-]*[a-z0-9+#]|[a-z]", text.lower()):
        word = SYNONYMS.get(word, word)
        if word in STOP or (len(word) < 3 and word not in TECH_TERMS):
            continue
        out.append(word)
    return out


def _parse_items(lines, job, focus):
    """Droppable lines (bullets, optional skill rows) with JD relevance, size, and block constraints."""
    from collections import Counter

    jd = f"{job['title']} {job['title']}\n{job.get('description') or ''}"
    jd_counts = Counter(_terms(jd))
    items, blocks = [], {}
    section, block, roles = None, None, 0
    for number, line in enumerate(lines):
        heading = re.match(r"\\section\{([^}]*)\}", line)
        if heading:
            section = heading.group(1)
        if line.startswith("\\resumeItemListStart"):
            block = len(blocks)
            if section == "Experience":
                minimum = MIN_BULLETS["newest_role" if roles == 0 else "other_role"]
                roles += 1
            else:
                minimum = MIN_BULLETS["project"]
            blocks[block] = {"min": minimum, "newest": section == "Experience" and roles == 1, "items": []}
        elif line.startswith("\\resumeItemListEnd"):
            block = None
        elif (block is not None and BULLET.match(line)) or OPTIONAL_SKILL_ROW.match(line):
            plain = _plain(line)
            terms = set(_terms(plain))
            score = sum(min(jd_counts[t], 3) * (3 if t in TECH_TERMS else 1) for t in terms if t in jd_counts)
            score += 4 * min(_count(FOCUS[focus], plain), 2)
            if QUANTIFIED.search(plain):
                score += 2  # measurable impact reads well for any role
            key = block if block is not None else "skills"
            item = {"line": number, "block": key, "score": score, "plain": plain,
                    "height": LINE_PT * -(-len(plain) // CHARS_PER_LINE) + 3}
            if key == "skills":
                blocks.setdefault("skills", {"min": 0, "newest": False, "items": []})
            blocks[key]["items"].append(item)
            items.append(item)
    for key, info in blocks.items():
        count = len(info["items"])
        for position, item in enumerate(info["items"]):
            lines_used = item["height"] / LINE_PT
            # Long keyword-dense bullets shouldn't win just by length. Ties keep the original order, and the
            # current role is worth slightly more than older ones.
            item["rank"] = item["score"] / lines_used ** 0.5 + (1 - position / count) + (1 if info["newest"] else 0)
            item["value"] = item["rank"] / lines_used
    return items, blocks


def _render(lines, items, blocks, dropped):
    by_line = {item["line"]: item for item in items}
    queues = {key: sorted((i for i in info["items"] if i["line"] not in dropped), key=lambda i: -i["rank"])
              for key, info in blocks.items() if key != "skills"}
    out = []
    for number, line in enumerate(lines):
        item = by_line.get(number)
        if item is None:
            out.append(line)
        elif item["block"] == "skills":
            if number not in dropped:
                out.append(line)
        elif queues[item["block"]]:
            out.append(lines[queues[item["block"]].pop(0)["line"]])
    return "\n".join(out) + "\n"


def _droppable(blocks, dropped):
    candidates = []
    for info in blocks.values():
        kept = [i for i in info["items"] if i["line"] not in dropped]
        if len(kept) > info["min"]:
            candidates.extend(kept)
    return sorted(candidates, key=lambda i: i["value"])


def _fit(workdir, lines, items, blocks):
    """Drop the least relevant lines until the résumé is one page, then re-add any that still fit."""
    dropped = set()

    def attempt():
        (workdir / "base_resume.tex").write_text(_render(lines, items, blocks, dropped), encoding="utf-8")
        return _compile(workdir, "tailored")

    pdf, problems, metrics = attempt()
    for _ in range(12):
        if not problems or metrics["pages"] == 1:
            break
        need = max(1, metrics["overflow"] - max(0, PAGE_BOTTOM - metrics["last_y"]))
        freed = 0
        while freed < need:
            candidates = _droppable(blocks, dropped)
            if not candidates:
                break
            dropped.add(candidates[0]["line"])
            freed += candidates[0]["height"]
        if not freed:
            break
        pdf, problems, metrics = attempt()

    for item in sorted((i for i in items if i["line"] in dropped), key=lambda i: -i["rank"])[:2]:
        if problems or item["height"] + 3 > PAGE_BOTTOM - metrics["last_y"]:
            break
        dropped.discard(item["line"])
        trial = attempt()
        if trial[1]:
            dropped.add(item["line"])
            pdf, problems, metrics = attempt()
            break
        pdf, problems, metrics = trial
    return pdf, problems, [i for i in items if i["line"] in dropped]


def _ai_profile(job):
    """Optional AI-written Profile section (settings.agent.ai_resume_summary). Rejected (None) unless every number and
    every skill it mentions is verifiably on the résumé, so the PDF can never gain invented claims."""
    from . import intelligence, llm

    try:
        if not (load_settings()["agent"].get("ai_resume_summary") and llm.configured()):
            return None
        facts = intelligence.fact_sheet()
        text = llm.text(
            "You write the 2-3 line Profile section of a software engineer's one-page résumé. Use ONLY the verified "
            "facts given; no new skills, numbers, employers or adjectives like 'expert'. Plain text only.",
            f"VERIFIED FACTS:\n{facts}\n\nTARGET JOB: {job.get('title')} at {job.get('company')}\n"
            f"{(job.get('description') or '')[:2000]}\n\nWrite 2-3 sentences (max 330 characters) starting with "
            f"'Software Development Engineer', emphasising the facts most relevant to this job.",
            max_tokens=800, temperature=0.3)
    except Exception:
        return None
    text = re.sub(r"\s+", " ", text.replace("*", "")).strip().strip('"')
    verified = intelligence.resume()["text"] + " " + facts.lower()
    numbers_ok = set(re.findall(r"\d+(?:\.\d+)?", text)) <= set(re.findall(r"\d+(?:\.\d+)?", verified))
    skills = {name for name, pattern in intelligence.SKILLS.items() if re.search(pattern, text.lower())}
    if not (80 <= len(text) <= 380 and text.startswith("Software Development Engineer") and numbers_ok
            and skills <= intelligence.candidate_skills()):
        return None
    return "\\textbf{Software Development Engineer}" + _tex(text[len("Software Development Engineer"):])


def build(job, target_path):
    """Compile a JD-tailored one-page résumé for job and copy it to target_path. Returns a short summary."""
    workdir = BUILD_DIR / safe_name(job["id"])
    workdir.mkdir(parents=True, exist_ok=True)
    lines = (RESUME_DIR / "base_resume.tex").read_text(encoding="utf-8").splitlines()

    # Use smart tailoring for better ATS matching
    result = skills_for_smart(job)
    if len(result) == 4:
        languages, frameworks, tools, analysis = result
    else:
        languages, frameworks, tools = result
        analysis = None

    # Log the analysis if available
    if analysis:
        from . import db
        db.log(job["id"], "info", f"JD analysis: focus={analysis.get('recommended_focus')}, "
                                  f"languages found={len(analysis['jd_analysis']['languages_found'])}")

    focus = choose_focus(job)
    items, blocks = _parse_items(lines, job, focus)
    profiles = dict(PROFILES)
    ai_profile = _ai_profile(job)
    attempts = ([("ai")] if ai_profile else []) + ([focus] if focus == "backend" else [focus, "backend"])
    if ai_profile:
        profiles["ai"] = ai_profile
    last_problems = []
    for profile in attempts:
        source = "\n".join([
            "\\newcommand{\\resumeProfile}{\n  " + profiles[profile] + "\n}",
            "\\newcommand{\\resumeLanguages}{" + _tex(", ".join(languages)) + "}",
            "\\newcommand{\\resumeFrameworks}{" + _tex(", ".join(frameworks)) + "}",
            "\\newcommand{\\resumeCloudTools}{" + _tex(", ".join(tools)) + "}",
            "\\input{base_resume.tex}",
            "",
        ])
        (workdir / "tailored.tex").write_text(source, encoding="utf-8")
        pdf, last_problems, dropped = _fit(workdir, lines, items, blocks)
        if not last_problems:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(pdf, target_path)
            kept = len(items) - len(dropped)
            return (f"{profile} profile; {kept}/{len(items)} bullets kept, ordered by JD relevance; "
                    f"languages: {', '.join(languages)}")
    raise RuntimeError("Résumé failed one-page validation: " + ", ".join(last_problems))


def build_tailored_content(job):
    """Generate tailored resume content (profile, skills) for preview without building PDF.
    
    Returns:
        (profile_text, skills_text, analysis_notes)
    """
    # Use smart tailoring for better ATS matching
    result = skills_for_smart(job)
    if len(result) == 4:
        languages, frameworks, tools, analysis = result
    else:
        languages, frameworks, tools = result
        analysis = None
    
    # Choose profile based on job
    focus = choose_focus(job)
    profile_text = PROFILES.get(focus, PROFILES["backend"])
    
    # Format skills text
    skills_text = {
        "languages": languages,
        "frameworks": frameworks,
        "tools": tools,
    }
    
    # Prepare analysis notes
    analysis_notes = ""
    if analysis:
        recommended_focus = analysis.get('recommended_focus', focus)
        keywords_found = analysis['jd_analysis'].get('keywords_found', {})
        should_apply = analysis.get('should_apply', True)
        
        analysis_notes = {
            "recommended_profile": recommended_focus,
            "keywords_matched": keywords_found,
            "should_apply": should_apply,
            "yoe_analysis": analysis.get('yoe_analysis', ''),
            "recommendation": analysis.get('recommendation', '')
        }
    
    return profile_text, skills_text, analysis_notes

"""LinkedIn automation: referral outreach, plus the pacing shared with Easy Apply (forms.FormFiller.easy_apply).

Referral flow for a job. Every step that reaches a person needs your approval in the Referrals tab:
  find    -> people at the company: Thapar/BITS alumni and ex-Amadeus first, then engineers, managers, recruiters
  invite  -> connection requests WITHOUT a note (free accounts get very few notes) to the people you select
  accept  -> accepted invitations are spotted on your connections page and a personal message is drafted
  send    -> the message you approved (edit it freely) is sent from their profile
  replies -> picked up from your LinkedIn inbox; one polite follow-up is drafted after `followup_days`

All browser work runs on the agent's worker thread (it owns the automation browser): one tab, closed afterwards, at a
human pace (`min_gap_seconds` + jitter, active hours, daily/weekly caps). LinkedIn's User Agreement prohibits
automated activity; the caps keep the volume close to a person's, but the account risk is yours to weigh.
"""
import json
import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote, urlencode

from . import db, intelligence, llm
from .config import load_profile, load_settings, update_settings

BASE = "https://www.linkedin.com"
INDIA_GEO = "102713980"
ALUMNI_KEYWORDS = 'Thapar OR TIET OR "BITS Pilani" OR Amadeus'
ROLE_KEYWORDS = 'engineer OR developer OR "engineering manager" OR recruiter OR "talent acquisition"'
MAX_ATTEMPTS = 3
PERSON_STATUSES = ("suggested", "invite_queued", "invited", "connected", "messaged", "replied", "referred", "skipped", "error")

DEFAULT_TEMPLATE = """Hello {first_name}, good {time_of_day}.
{opening}

{intro}{personal}

I came across {company}'s {role} opening, and the opportunity to {hook} really caught my interest. It's the kind of path I want to grow in.

A quick snapshot of what I've worked on:
{snapshot}

I'd love the opportunity to contribute to what {company} is building. {ask}

Job link: {job_link}

Completely understand if you are busy or if it isn't a fit. Really appreciate your time!

Thanks"""

FOLLOWUP_TEMPLATE = """Hi {first_name}, hope you're doing well.

Just following up on my note about the {role} opening at {company}. {followup_ask}

Job link: {job_link}

Thanks"""

PLACEHOLDERS = {
    "first_name": "Their first name", "time_of_day": "morning / afternoon / evening (set when the message is sent)",
    "opening": "'Thanks for accepting my connection request.' or, for existing connections, 'Hope you're doing well.'",
    "intro": "Your intro line (Settings)", "personal": "' I noticed we're both Thapar alumni.' and similar, when true",
    "company": "Company name", "role": "Job title", "hook": "What caught your interest, taken from the JD",
    "snapshot": "Three JD-relevant wins as '- ' bullets", "ask": "The referral ask (recruiters get a softer ask)",
    "followup_ask": "Follow-up ask", "job_link": "Link to the job", "name": "Your first name",
}
ASKS = {"recruiter": "Would you be open to considering my profile for this role?",
        "default": "Would you be comfortable referring me for this role?"}
FOLLOWUP_ASKS = {"recruiter": "If you could consider my profile, it would mean a lot; and if it's not possible, no worries at all.",
                 "default": "If you're comfortable referring me, it would mean a lot; and if it's not possible, no worries at all."}

# ---- people: classification --------------------------------------------------------------------------------------
RECRUITER = re.compile(r"recruit|talent (acquisition|partner)|\bsourc(er|ing)\b|human resources|\bhr\b|hrbp|people (partner|operations)|"
                       r"hiring (partner|specialist)", re.I)
MANAGER = re.compile(r"manager|\bem\b|head of|director|\bvp\b|vice president|\bcto\b|tech(nical)? lead|team lead|"
                     r"lead (software )?engineer|principal|architect", re.I)
ENGINEER = re.compile(r"engineer|developer|\bsde\b|\bswe\b|\bsse\b|programmer|devops|\bsre\b|back-?end|front-?end|"
                      r"full[- ]?stack|data scientist|software|\bml\b", re.I)
JUNIOR = re.compile(r"\bintern(ship)?\b|\bstudent\b|\btrainee\b|\bretired\b|\baspiring\b", re.I)
SENIOR = re.compile(r"\bsenior\b|\bsr\.?\s|\blead\b|\bstaff\b|\bprincipal\b|\bsde\s*-?\s*(2|ii|3|iii)\b|\bsse\b", re.I)
OPEN_TO_WORK = re.compile(r"open to work|#opentowork|seeking (new )?(opportunit|role)|looking for (new )?(opportunit|role)", re.I)
INDIA = re.compile(r"india|bengaluru|bangalore|hyderabad|pune|mumbai|delhi|\bncr\b|gurgaon|gurugram|noida|chennai|kolkata|"
                   r"ahmedabad|karnataka|maharashtra|telangana|tamil nadu|haryana|uttar pradesh", re.I)
SCHOOLS = (("Thapar", re.compile(r"\bthapar\b|\bTIET\b", re.I)),
           ("BITS Pilani", re.compile(r"\bBITS\b|[Bb]irla [Ii]nstitute of [Tt]echnology (and|&) [Ss]cience")))
AMADEUS = re.compile(r"\bamadeus\b", re.I)
# Strong evidence that someone WORKED at Amadeus; travel people often just list the Amadeus GDS as a skill.
EX_AMADEUS = re.compile(r"\bex[- ]?amadeus\b|\b(past|previous(ly)?|former(ly)?)\b[^|]{0,80}\bamadeus\b|"
                        r"\bamadeus (software labs|labs|it group|it services|india)\b|\bat amadeus\b", re.I)
CARD_NOISE = re.compile(r"^(view .*profile|•?\s*(1st|2nd|3rd\+?)( degree connection)?|(1st|2nd|3rd\+?) degree connection|connect|"
                        r"message|follow|following|pending|status is \w+|premium|verified|provides services|"
                        r".*mutual connections?.*|(current|past|summary|skills|education)\s*:.*|•)$", re.I)
PLACE_HINT = re.compile(r"india|area|region|remote|united states|singapore|dubai|london|" + INDIA.pattern, re.I)

SEARCH_LIMIT = re.compile(r"commercial use limit|monthly limit for (profile )?search|reached the monthly limit", re.I)
INVITE_LIMIT = re.compile(r"weekly invitation limit|out of invitations|reached the (weekly )?(invitation|connection) limit|"
                          r"too many pending invitations", re.I)
EMAIL_REQUIRED = re.compile(r"enter (their|the member.s|his|her) email|email address to connect|to verify this member knows you", re.I)
STOPWORDS = set("a an and the for with from into using use to of in on at by as is are be built build designed implemented "
                "across via that this your you our their work working role team".split())
TECH_NAMES = {"Go", "Python", "Java", "C++", "JavaScript", "TypeScript", "React", "Node.js", "Kafka", "Kubernetes", "Docker",
              "AWS", "GCP", "Azure", "Redis", "PostgreSQL", "MySQL", "MongoDB", "gRPC", "Spark", "Elasticsearch", "SQL",
              "Terraform", "Spring Boot", "Django", "FastAPI", "Flask", "GraphQL", "Couchbase", "Oracle"}
HOOKS = [  # (JD theme, phrase); the theme the JD mentions most wins
    (r"\bllms?\b|genai|generative ai|ai[- ](powered|native|first)|agentic|\bai agents?\b|machine learning|\bml\b", "build AI-powered products"),
    (r"distributed systems?|at scale|high[- ]scale|scalab|high[- ]throughput|low[- ]latency", "build scalable, low-latency distributed systems"),
    (r"payments?|fintech|banking|lending|\bupi\b", "build reliable fintech and payments systems"),
    (r"platform engineering|infrastructure|devops|kubernetes|cloud[- ]native|\bsre\b", "work on platform and infrastructure engineering"),
    (r"full[- ]?stack|end[- ]to[- ]end", "build products end to end"),
    (r"data pipelines?|data platform|streaming|real[- ]time data|kafka|spark", "build data-intensive backend systems"),
    (r"back[- ]?end|\bapis?\b|microservices?", "build backend systems and APIs"),
]
HOOK_SYSTEM = ("You help a software engineer write a short LinkedIn referral request. Use only what the job description says. "
               "Reply with a JSON object only.")
HYPE = re.compile(r"exciting|cutting[- ]edge|world[- ]class|innovative|revolutioni|game[- ]chang|passionate|dynamic", re.I)
_PLACES = (r"bengaluru|bangalore|blr|india|remote|hybrid|hyderabad|hyd|pune|mumbai|delhi|ncr|gurgaon|gurugram|noida|chennai|"
           r"kolkata|ahmedabad|onsite|on-site")
_COMPANY_SUFFIX = re.compile(r"[,.]?\s+(?:(?:software|technologies|technology|solutions|systems|services|labs)\s+)?"
                             r"(?:pvt\.?|private|ltd\.?|limited|inc\.?|llc|llp|corp\.?|corporation|gmbh)\b.*$", re.I)
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "er", "prof", "ca", "adv", "cs", "sir"}


def cfg():
    return load_settings()["linkedin"]


# ---- text helpers (pure) -------------------------------------------------------------------------------------------
def clean_name(name):
    name = re.sub(r"\s+", " ", name or "").strip()
    name = re.sub(r"\s*\((?:he|she|they)[^)]*\)", "", name, flags=re.I)
    name = re.sub("[\u2600-\u27bf\U0001F000-\U0001FAFF\uFE0F\u200d]+", "", name)
    name = re.split(r",|\s[|•·]\s|\s-\s", name)[0]
    return re.sub(r"\s+", " ", name).strip()


def first_name(name):
    tokens = clean_name(name).split()
    kept = [t for t in tokens if t.strip(".").lower() not in _TITLES]
    for token in kept:
        word = token.strip(".'-")
        if not word:
            continue
        if len(word) == 1:  # an initial ("A. Kumar"): greet with the full name instead
            return " ".join(kept)
        return word[0].upper() + word[1:].lower() if word.isupper() or word.islower() else word
    return "there"


def time_of_day(when=None):
    hour = (when or datetime.now()).hour
    return "morning" if 5 <= hour < 12 else "afternoon" if 12 <= hour < 17 else "evening"


def refresh_greeting(body, when=None):
    """Re-time 'good morning/afternoon/evening' on the first line, at the moment the message is actually sent."""
    head, sep, rest = (body or "").partition("\n")
    head = re.sub(r"\bgood (morning|afternoon|evening)\b", f"good {time_of_day(when)}", head, count=1, flags=re.I)
    return head + sep + rest


def clean_company(name):
    text = re.sub(r"\s+", " ", name or "").strip()
    return _COMPANY_SUFFIX.sub("", text).strip(" ,.") or text


def clean_role(title):
    """'Software Engineer - Go/Python Distributed Systems - 7 to 12 yrs - BLR' -> 'Software Engineer'."""
    text = re.sub(r"\s+", " ", title or "").strip()
    text = re.sub(r"\((?:m/f/d|f/m/d|m/w/d|w/m/d)\)", "", text, flags=re.I)
    text = re.sub(r"\(?\b\d+(?:\.\d+)?\s*(?:\+|-|–|to)?\s*(?:\d+(?:\.\d+)?)?\s*\+?\s*(?:yrs?|years?)\b(?:\s*(?:of\s+)?exp\w*)?\)?",
                  "", text, flags=re.I)
    text = re.sub(rf"\s*\([^)]*\b(?:{_PLACES})\b[^)]*\)", "", text, flags=re.I)
    parts = [part.strip(" ,") for part in re.split(r"\s+[|–—-]\s+|\s*\|\s*", text) if part.strip(" ,")]
    role = parts[0] if parts else text
    if len(parts) > 1 and re.fullmatch(r"(?:I{1,3}|IV|[1-4])", parts[1]):
        role += f" {parts[1]}"  # "Software Development Engineer - II"
    role = re.sub(rf"\s*[,/@]\s*(?:{_PLACES})\b.*$", "", role, flags=re.I)
    role = re.sub(r"\s*\b(?:req(?:uisition)?|job)\s*(?:id)?\s*[:#]?\s*[A-Z0-9-]*\d[A-Z0-9-]*\s*$", "", role, flags=re.I)
    return re.sub(r"\s+", " ", role).strip(" -–|,") or (title or "").strip()


def personal_line(person):
    school = person.get("school")
    if school == "Thapar":
        return " I noticed we're both Thapar alumni."
    if school == "BITS Pilani":
        return " I noticed you're from BITS Pilani too; I'm pursuing my M.Tech in AI there."
    if person.get("ex_amadeus"):
        return " I noticed you were at Amadeus as well."
    return ""


def fallback_hook(job):
    text = f"{job.get('title', '')} {job.get('description') or ''}".lower()
    pattern, phrase = max(HOOKS, key=lambda hook: len(re.findall(hook[0], text)))
    if not re.search(pattern, text):
        phrase = "build software that real users depend on"
    mine = intelligence.candidate_skills()
    skills = [s for s in intelligence.jd_skills(job) if s in mine and s in TECH_NAMES][:2]
    return phrase + (" with " + " and ".join(skills) if skills else "")


def valid_hook(phrase, job):
    phrase = re.sub(r"\s+", " ", phrase or "").strip().strip("\"'").rstrip(".!").strip()
    phrase = re.sub(r"^(?:the opportunity to|opportunity to|to)\s+", "", phrase, flags=re.I)
    words = phrase.split()
    if not 3 <= len(words) <= 16 or re.search(r"\d|[{}\[\]<>]", phrase) or HYPE.search(phrase):
        return None
    company = clean_company(job.get("company") or "").lower()
    if company and company in phrase.lower():
        return None
    jd = f"{job.get('title') or ''} {job.get('description') or ''}".lower()
    content = [w for w in re.findall(r"[a-z][a-z-]{3,}", phrase.lower()) if w not in STOPWORDS]
    if content and sum(1 for w in content if w[:5] in jd) < max(1, (len(content) + 1) // 2):
        return None  # not grounded in the JD
    first = words[0]
    return phrase if (first.isupper() and len(first) > 1) else phrase[0].lower() + phrase[1:]


def ai_hook(job):
    """What caught your interest, phrased from the JD by the AI (validated); None when unavailable."""
    jd = (job.get("description") or "")[:3000]
    if len(jd) < 200 or not llm.configured():
        return None
    prompt = (f"JOB: {job.get('title')} at {job.get('company')}\nJOB DESCRIPTION:\n{jd}\n\n"
              "Complete the sentence with what this role lets the engineer do, taken from the job description: "
              "\"...and the opportunity to ____ really caught my interest.\" Use 5-12 words, start with a verb, "
              "lowercase, no company name, no numbers, no hype words (exciting, cutting-edge, world-class, innovative).\n"
              'Return JSON: {"phrase": "..."}')
    try:
        data = llm.ask_json(HOOK_SYSTEM, prompt, max_tokens=200)
    except llm.LLMError:
        return None
    return valid_hook(str(data.get("phrase") or ""), job)


def punchy(text, limit=125):
    """A résumé bullet trimmed to one short line for a chat message."""
    sentence = re.split(r"(?<=[.!?])\s+(?=[A-Z])", (text or "").strip())[0].strip().rstrip(".")
    sentence = re.sub(r"\bGolang\b", "Go", sentence)
    sentence = re.sub(r"~(\d+(?:\.\d+)?)s\b", r"~\1 seconds", sentence)
    sentence = re.sub(r"(\d)ms\b", r"\1 ms", sentence)
    sentence = re.sub(r",?\s+(?:enabling|improving|reducing|achieving|accelerating|simplifying|identifying|allowing|"
                      r"resulting in|helping|making|ensuring)\b.*$", "", sentence)
    if len(sentence) > limit:
        for marker, shortest in ((": ", 30), (" by ", 45), (" using ", 45), (" with ", 45), (", ", 45), (" for ", 45)):
            cut = sentence.rfind(marker, 0, limit)
            if cut >= shortest:
                sentence = sentence[:cut]
                break
    if len(sentence) > limit:
        sentence = sentence[:limit].rsplit(" ", 1)[0]
    dangling = r"\s+(?:and|or|with|for|to|of|in|on|by|using|combining|including|across|via|the|a|an)$"
    while re.search(dangling, sentence, re.I):
        sentence = re.sub(dangling, "", sentence, flags=re.I)
    return sentence.rstrip(" ,;:-") + "."


def _tokens(text):
    return set(re.findall(r"[a-z0-9+#]+", (text or "").lower())) - STOPWORDS


def _similar(a, b):
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta and tb) and len(ta & tb) / min(len(ta), len(tb)) >= 0.5


def snapshot(job, count=3, highlights=None):
    """The `count` wins most relevant to this JD: your highlights first, then trimmed résumé bullets. No duplicates."""
    pool = [(h.strip().rstrip(".") + ".", True) for h in (highlights or []) if h and h.strip()]
    pool += [(punchy(b["text"]), False) for b in intelligence.resume()["bullets"]]
    wanted = set(intelligence.jd_skills(job))

    def score(item):
        text, mine = item
        skills = set(intelligence.jd_skills({"title": "", "description": text}))
        return 3 * len(skills & wanted) + (2 if re.search(r"\d", text) else 0) + (3 if mine else 0)

    chosen = []
    for _, (text, _) in sorted(enumerate(pool), key=lambda entry: (-score(entry[1]), entry[0])):
        if not any(_similar(text, other) for other in chosen):
            chosen.append(text)
        if len(chosen) == count:
            break
    return chosen


class _Keep(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def render(template, values):
    try:
        text = template.format_map(_Keep(values))
    except (ValueError, IndexError, AttributeError):
        text = DEFAULT_TEMPLATE.format_map(_Keep(values))  # a broken custom template never blocks drafting
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def compose(person, job, kind="referral", hook=None, when=None, settings=None):
    """The message for one person about one job, in your template. Pure apart from reading the résumé/profile."""
    c = settings or cfg()
    profile = load_profile()
    category = person.get("category") if person.get("category") in ASKS else "default"
    intro = (c.get("intro") or "").strip() or (f"I am {profile.get('first_name', '')}, currently working as "
                                              f"{profile.get('current_title', '')} at {profile.get('current_company', '')}.")
    values = {
        "first_name": person.get("first_name") or first_name(person.get("name") or ""),
        "time_of_day": time_of_day(when),
        "opening": "Thanks for accepting my connection request." if person.get("invited_at") else "Hope you're doing well.",
        "intro": intro, "personal": personal_line(person),
        "company": clean_company(job.get("company") or person.get("company") or ""),
        "role": clean_role(job.get("title") or "Software Engineer"),
        "hook": hook or fallback_hook(job),
        "snapshot": "\n".join(f"- {line}" for line in snapshot(job, 3, c.get("highlights"))),
        "ask": ASKS[category], "followup_ask": FOLLOWUP_ASKS[category],
        "job_link": job.get("url") or job.get("apply_url") or "",
        "name": profile.get("first_name") or "Ashish",
    }
    template = FOLLOWUP_TEMPLATE if kind == "followup" else ((c.get("template") or "").strip() or DEFAULT_TEMPLATE)
    return render(template, values)


# ---- people: parsing and ranking (pure) ------------------------------------------------------------------------------
def profile_slug(url):
    match = re.search(r"/in/([^/?#]+)", url or "")
    return unquote(match.group(1)).strip().lower() if match else None


def profile_url(url):
    slug = profile_slug(url)
    return f"{BASE}/in/{quote(slug)}/" if slug else None


def _norm(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").lower())).strip()


def parse_mutual(text):
    """'Rahul Verma, Sneha Rao and 4 other mutual connections' -> 6 (only the mutual-connections line is read)."""
    line = next((part for part in re.split(r"\s*\|\s*|\n", text or "") if re.search(r"mutual connection", part, re.I)), "")
    match = re.search(r"(\d+)\s+other mutual connections?", line, re.I)
    if match:
        prefix = line[:match.start()].strip()
        return int(match.group(1)) + ((prefix.count(",") + 1) if prefix else 0)
    match = re.search(r"(\d+)\s+mutual connections?", line, re.I)
    if match:
        return int(match.group(1))
    if re.search(r"are mutual connections", line, re.I):
        return 2
    return 1 if re.search(r"is a mutual connection", line, re.I) else 0


# Bits LinkedIn mixes into a card's name line: "Anand Kumar View Anand Kumar's profile • 2nd 2nd degree connection".
NOISE_BITS = re.compile(r"view\s.{0,80}?(?:’|')s\s+profile|•?\s*\b(?:1st|2nd|3rd\+?)\b(?:\s+degree connection)?|status is \w+", re.I)


def _clean_line(line, name):
    text = re.sub(r"\s+", " ", NOISE_BITS.sub(" ", line or "")).strip(" •·|")
    return "" if not text or _norm(text) == _norm(name) or CARD_NOISE.match(text) else text


def parse_card(card, company, filtered=True):
    """One search-result/connection card (from PEOPLE_JS) -> person dict, or None for hidden/irrelevant cards."""
    name = clean_name(card.get("name") or (card.get("lines") or [""])[0])
    url = profile_url(card.get("url") or "")
    if not name or not url or re.match(r"linkedin member", name, re.I):
        return None
    lines = [line for line in (card.get("lines") or []) if line]
    text = card.get("text") or " | ".join(lines)
    degree = re.search(r"\b(1st|2nd|3rd\+?)\b", text)
    rest = [cleaned for cleaned in (_clean_line(line, name) for line in lines) if cleaned]
    headline = rest[0] if rest else ""
    location = rest[1] if len(rest) > 1 and (PLACE_HINT.search(rest[1]) or (
        "," in rest[1] and len(rest[1].split()) <= 6 and not re.search(r"@|\|| at ", rest[1]))) else ""
    snippet = " ".join(line for line in lines if re.match(r"(current|past|summary|skills|education)\s*:", line, re.I))
    if not filtered:
        # Keyword search (no company filter): keep only people who currently show the company.
        about = f"{headline} {snippet}".lower()
        target = clean_company(company).lower()
        if target not in about or re.search(rf"\b(ex|former(ly)?|past)\b[^|]{{0,30}}{re.escape(target)}", about):
            return None
    return {"name": name, "headline": headline[:300], "location": location[:120], "profile_url": url,
            "degree": degree.group(1) if degree else None, "mutual": parse_mutual(text), "text": text[:1500]}


def classify(headline):
    if RECRUITER.search(headline or ""):
        return "recruiter"
    if MANAGER.search(headline or ""):
        return "manager"
    return "engineer" if ENGINEER.search(headline or "") else "other"


def rank(candidates, company, limit=8):
    """Best people to ask: alumni / ex-Amadeus first, then engineers, managers and at most one recruiter."""
    seen, scored = set(), []
    for cand in candidates:
        if not cand or cand["profile_url"] in seen or JUNIOR.search(cand.get("headline") or ""):
            continue
        seen.add(cand["profile_url"])
        text = f"{cand.get('headline') or ''} | {cand.get('text') or ''}"
        category = classify(cand.get("headline"))
        school = next((label for label, pattern in SCHOOLS if pattern.search(text)), None)
        ex_amadeus = bool(EX_AMADEUS.search(text)) and not AMADEUS.search(company or "")
        mentions_amadeus = bool(AMADEUS.search(text)) and not AMADEUS.search(company or "")
        if category == "other" and not (school or mentions_amadeus):
            continue
        score, reasons = 0, []
        if school:
            score += 35 if school == "Thapar" else 25
            reasons.append(f"{school} alum")
        if ex_amadeus:
            score += 30
            reasons.append("Ex-Amadeus")
        elif mentions_amadeus:
            score += 8
            reasons.append("Mentions Amadeus")
        score += {"engineer": 22, "manager": 18, "recruiter": 14, "other": 0}[category]
        reasons.append({"engineer": "Engineer", "manager": "Manager / lead", "recruiter": "Recruiter", "other": "Employee"}[category])
        if category == "engineer" and SENIOR.search(cand.get("headline") or ""):
            score += 4
        if cand.get("degree") == "1st":
            score += 20
            reasons.append("Already connected")
        elif cand.get("degree") == "2nd":
            score += 12
            reasons.append("2nd degree")
        if cand.get("mutual"):
            score += min(cand["mutual"], 10)
            reasons.append(f"{cand['mutual']} mutual")
        if INDIA.search(cand.get("location") or ""):
            score += 8
        if OPEN_TO_WORK.search(text):
            score -= 6
        scored.append({**cand, "category": category, "school": school, "ex_amadeus": int(ex_amadeus), "score": score,
                       "reasons": reasons})
    scored.sort(key=lambda person: -person["score"])
    picked, recruiters, managers = [], 0, 0
    for person in scored:
        if (person["category"] == "recruiter" and recruiters >= 1) or (person["category"] == "manager" and managers >= 2):
            continue
        picked.append(person)
        recruiters += person["category"] == "recruiter"
        managers += person["category"] == "manager"
        if len(picked) >= limit:
            break
    return picked


def people_search_url(company_id=None, keywords="", india=False):
    params = {"origin": "FACETED_SEARCH"}
    if company_id:
        params["currentCompany"] = json.dumps([str(company_id)])
    if keywords:
        params["keywords"] = keywords
    if india:
        params["geoUrn"] = json.dumps([INDIA_GEO])
    return f"{BASE}/search/results/people/?{urlencode(params)}"


# ---- storage -----------------------------------------------------------------------------------------------------------
def _rows(sql, params=()):
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def _row(sql, params=()):
    rows = _rows(sql, params)
    return rows[0] if rows else None


def _set(table, row_id, fields):
    fields = {**fields, "updated": db.now()}
    with db.connect() as conn:
        conn.execute(f"UPDATE {table} SET {', '.join(f'{key}=?' for key in fields)} WHERE id=?", (*fields.values(), row_id))


def update_person(person_id, **fields):
    _set("li_people", person_id, fields)


def update_message(message_id, **fields):
    _set("li_messages", message_id, fields)


def update_campaign(campaign_id, **fields):
    _set("li_campaigns", campaign_id, fields)


def get_person(person_id):
    return _row("SELECT * FROM li_people WHERE id=?", (person_id,))


def get_message(message_id):
    return _row("SELECT * FROM li_messages WHERE id=?", (message_id,))


def _insert_person(job_id, company, person, status="suggested"):
    stamp = db.now()
    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO li_people (job_id, company, name, first_name, headline, location, profile_url, degree, "
            "mutual, category, school, ex_amadeus, reasons, score, status, created, updated) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, company, person["name"], first_name(person["name"]), person.get("headline"), person.get("location"),
             person["profile_url"], person.get("degree"), person.get("mutual") or 0, person.get("category"),
             person.get("school"), int(bool(person.get("ex_amadeus"))), json.dumps(person.get("reasons") or []),
             person.get("score"), status, stamp, stamp))
        return cursor.lastrowid if cursor.rowcount else None


# ---- pacing and limits --------------------------------------------------------------------------------------------------
_state_lock = threading.Lock()
STATE = {"current": None, "last_error": None, "signed_in": None, "signin_retry": 0.0, "next_ok": None, "next_search": 0.0,
         "next_check": 0.0, "check_requested": False, "followup_scan": 0.0, "last_check": None,
         "selftest_requested": False, "selftest": None}


def record(kind, detail=None):
    with db.connect() as conn:
        conn.execute("INSERT INTO li_actions (kind, ts, detail) VALUES (?,?,?)", (kind, db.now(), (detail or "")[:200] or None))


def used(kind, since):
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM li_actions WHERE kind=? AND ts>=?", (kind, since)).fetchone()[0]


def _midnight():
    local = datetime.now().astimezone()
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")


def _hours_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")


def used_today(kind):
    return used(kind, _midnight())


def blocked(kind):
    """LinkedIn itself said we hit a limit recently (recorded as '<kind>_limit')."""
    window = {"invite": _hours_ago(72), "search": _hours_ago(24 * 7), "easy_apply": _midnight()}[kind]
    return used(f"{kind}_limit", window) > 0


def in_hours(c=None, when=None):
    c = c or cfg()
    hour = (when or datetime.now()).hour
    start, end = c["active_from"], c["active_to"]
    return start <= hour < end if start < end else (hour >= start or hour < end)


def usage(c=None):
    c = c or cfg()
    return {
        "invite": {"today": used_today("invite"), "limit": c["daily_invites"], "week": used("invite", _hours_ago(24 * 7)),
                   "week_limit": c["weekly_invites"], "blocked": blocked("invite")},
        "message": {"today": used_today("message"), "limit": c["daily_messages"]},
        "search": {"today": used_today("search"), "limit": c["daily_searches"], "blocked": blocked("search")},
        "easy_apply": {"today": used_today("easy_apply"), "limit": c["easy_apply_daily"], "blocked": blocked("easy_apply")},
    }


def easy_apply_allowed(c=None):
    c = c or cfg()
    return bool(c["easy_apply"]) and used_today("easy_apply") < c["easy_apply_daily"] and not blocked("easy_apply")


def seconds_until_tomorrow(c=None):
    """Seconds until a little after `active_from` tomorrow (when daily LinkedIn budgets have reset)."""
    c = c or cfg()
    local = datetime.now().astimezone()
    target = (local + timedelta(days=1)).replace(hour=c["active_from"], minute=random.randint(5, 40), second=0, microsecond=0)
    return max(900, int((target - local).total_seconds()))


def _next_ok():
    with _state_lock:
        if STATE["next_ok"] is None:
            last = _row("SELECT MAX(ts) AS ts FROM li_actions WHERE kind IN ('invite','message')")
            STATE["next_ok"] = (datetime.fromisoformat(last["ts"]).timestamp() + cfg()["min_gap_seconds"]) if last and last["ts"] else 0.0
        return STATE["next_ok"]


def _bump_gap(c=None):
    c = c or cfg()
    with _state_lock:
        STATE["next_ok"] = time.time() + c["min_gap_seconds"] * random.uniform(1.0, 1.8)


def _signed_out():
    with _state_lock:
        STATE["signed_in"] = False
        STATE["signin_retry"] = time.time() + 600


def request_check():
    """'Check now': look for accepted invitations/replies at the next opportunity (also re-tries after a sign-in)."""
    with _state_lock:
        STATE["check_requested"] = True
        STATE["signin_retry"] = 0.0


def request_selftest():
    """Queue a read-only test of how LinkedIn's pages are read (works while outreach is paused; sends nothing)."""
    with _state_lock:
        STATE["selftest_requested"] = True
        STATE["selftest"] = {"state": "queued", "at": db.now(), "checks": []}
        STATE["signin_retry"] = 0.0


# ---- scheduling (called by the agent's worker thread) -------------------------------------------------------------------
def next_action():
    """The next LinkedIn action that is due and allowed, or None. Cheap: a few small queries."""
    c = cfg()
    with _state_lock:
        if STATE.get("selftest_requested"):
            STATE["selftest_requested"] = False
            return {"kind": "selftest", "label": "Testing how LinkedIn pages are read (nothing is sent)"}
    if not c["enabled"]:
        return None
    with _state_lock:
        if STATE["signed_in"] is False and time.time() < STATE["signin_retry"]:
            return None
        forced = STATE["check_requested"]
        next_search, next_check = STATE["next_search"], STATE["next_check"]
    _schedule_followups(c)
    hours = in_hours(c)
    if time.time() >= next_search and used_today("search") < c["daily_searches"] and not blocked("search"):
        campaign = _row("SELECT * FROM li_campaigns WHERE status='queued' " + ("" if hours else "AND requested_by='user' ")
                        + "ORDER BY CASE requested_by WHEN 'user' THEN 0 ELSE 1 END, id LIMIT 1")
        if campaign:
            return {"kind": "search", "campaign": campaign, "label": f"Finding people at {campaign['company']}"}
    ready = hours and time.time() >= _next_ok()
    if ready and used_today("message") < c["daily_messages"]:
        message = _row("SELECT m.*, p.name FROM li_messages m JOIN li_people p ON p.id=m.person_id "
                       "WHERE m.status='approved' ORDER BY m.approved_at, m.id LIMIT 1")
        if message:
            return {"kind": "message", "message": message, "label": f"Messaging {message['name']}"}
    if (ready and used_today("invite") < c["daily_invites"] and used("invite", _hours_ago(24 * 7)) < c["weekly_invites"]
            and not blocked("invite")):
        person = _row("SELECT * FROM li_people WHERE status='invite_queued' ORDER BY updated, id LIMIT 1")
        if person:
            return {"kind": "invite", "person": person, "label": f"Inviting {person['name']}"}
    if forced or (hours and time.time() >= next_check):
        if forced or _row("SELECT COUNT(*) AS n FROM li_people WHERE status IN ('invited','messaged')")["n"]:
            return {"kind": "check", "label": "Checking accepted invitations and replies"}
        with _state_lock:
            STATE["next_check"] = time.time() + c["check_minutes"] * 60
    return None


def _schedule_followups(c):
    if not c["followup_days"] or time.time() < STATE["followup_scan"]:
        return
    STATE["followup_scan"] = time.time() + 600
    cutoff = (datetime.now(timezone.utc) - timedelta(days=c["followup_days"])).isoformat(timespec="seconds")
    due = _rows("SELECT id FROM li_people p WHERE status='messaged' AND messaged_at <= ? AND NOT EXISTS "
                "(SELECT 1 FROM li_messages m WHERE m.person_id=p.id AND m.kind='followup')", (cutoff,))
    for person in due:
        draft_message(person["id"], kind="followup")


# ---- actions you take in the dashboard ----------------------------------------------------------------------------------
def find_people(job_id, by="user"):
    """Queue a search for people at this job's company who could refer you. Returns the campaign."""
    job = db.get(job_id)
    if not job:
        raise ValueError("Job not found")
    stamp = db.now()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM li_campaigns WHERE job_id=?", (job_id,)).fetchone()
        if row and (row["status"] in ("queued", "searching") or by == "agent"):
            return dict(row)
        if row:
            conn.execute("UPDATE li_campaigns SET status='queued', error=NULL, requested_by=?, updated=? WHERE id=?",
                         (by, stamp, row["id"]))
        else:
            conn.execute("INSERT INTO li_campaigns (job_id, company, status, requested_by, created, updated) "
                         "VALUES (?,?,'queued',?,?,?)", (job_id, job["company"], by, stamp, stamp))
    db.log(job_id, "info", "LinkedIn: looking for people who could refer you"
           + (" (started automatically after applying)" if by == "agent" else ""))
    return _row("SELECT * FROM li_campaigns WHERE job_id=?", (job_id,))


def after_submit(job):
    """Called when the agent submits an application: optionally start a referral search for strong matches."""
    c = cfg()
    if job and c["enabled"] and c["auto_find"] and (job.get("match_score") or 0) >= c["auto_find_min_score"]:
        find_people(job["id"], by="agent")


def add_person(job_id, url, name, headline=""):
    """Someone you found yourself (paste their profile link)."""
    job = db.get(job_id)
    if not job:
        raise ValueError("Job not found")
    link = profile_url(url)
    if not link:
        raise ValueError("Paste a LinkedIn profile link (linkedin.com/in/...)")
    if not clean_name(name):
        raise ValueError("Add their name")
    category = classify(headline)
    person_id = _insert_person(job_id, job["company"], {"name": clean_name(name), "headline": headline.strip()[:300],
                                                        "profile_url": link, "category": category, "score": 100,
                                                        "reasons": ["Added by you"]})
    if not person_id:
        raise ValueError("This person is already in your referral list")
    return person_id


def invite(person_ids):
    """Approve connection requests. Existing connections skip the invite and get a message draft straight away."""
    queued = drafted = 0
    for person_id in person_ids:
        person = get_person(int(person_id))
        if not person or person["status"] not in ("suggested", "skipped", "error"):
            continue
        if person.get("degree") == "1st":
            update_person(person["id"], status="connected", error=None)
            draft_message(person["id"])
            drafted += 1
        else:
            update_person(person["id"], status="invite_queued", error=None, attempts=0)
            queued += 1
    return {"queued": queued, "drafted": drafted}


def skip(person_ids):
    count = 0
    for person_id in person_ids:
        person = get_person(int(person_id))
        if person and person["status"] in ("suggested", "invite_queued", "error"):
            update_person(person["id"], status="skipped")
            count += 1
    return count


def mark(person_id, status):
    """Manual status (e.g. 'referred' once they confirm). Only outcomes you can know better than the agent."""
    if status not in ("suggested", "connected", "replied", "referred", "skipped"):
        raise ValueError("Unsupported status")
    person = get_person(person_id)
    if not person:
        raise ValueError("Person not found")
    stamp = db.now()
    extra = {"replied_at": person["replied_at"] or stamp} if status in ("replied", "referred") else {}
    if status == "connected":
        extra["accepted_at"] = person["accepted_at"] or stamp
    update_person(person_id, status=status, error=None, **extra)
    if status == "connected":
        draft_message(person_id)


def _hook_for(job):
    if not job.get("id"):
        return None
    row = _row("SELECT id, hook FROM li_campaigns WHERE job_id=?", (job["id"],))
    if row and row["hook"]:
        return row["hook"]
    hook = ai_hook(job)
    if hook and row:
        update_campaign(row["id"], hook=hook)
    return hook


def draft_message(person_id, kind="referral"):
    """Create (or refresh) the draft for this person. Never touches messages that are approved or already sent."""
    person = get_person(person_id)
    if not person:
        raise ValueError("Person not found")
    job = db.get(person["job_id"]) if person.get("job_id") else None
    job = job or {"company": person.get("company") or "", "title": "Software Engineer", "url": ""}
    existing = _row("SELECT * FROM li_messages WHERE person_id=? AND kind=? AND status NOT IN ('discarded') "
                    "ORDER BY id DESC LIMIT 1", (person_id, kind))
    if existing and existing["status"] not in ("draft",):
        return existing["id"]
    body = compose(person, job, kind=kind, hook=_hook_for(job) if kind == "referral" else None)
    if existing:
        update_message(existing["id"], body=body, error=None)
        return existing["id"]
    stamp = db.now()
    with db.connect() as conn:
        cursor = conn.execute("INSERT INTO li_messages (person_id, job_id, body, kind, status, created, updated) "
                              "VALUES (?,?,?,?,'draft',?,?)", (person_id, person.get("job_id"), body, kind, stamp, stamp))
        message_id = cursor.lastrowid
    db.log(person.get("job_id"), "info", f"LinkedIn: {'follow-up' if kind == 'followup' else 'referral message'} for "
                                         f"{person['name']} is ready for your approval")
    return message_id


def save_message(message_id, body):
    message = get_message(message_id)
    if not message or message["status"] not in ("draft", "approved", "failed"):
        raise ValueError("This message can't be edited any more")
    body = (body or "").strip()
    if not body:
        raise ValueError("The message is empty")
    if len(body) > 7500:
        raise ValueError("Too long for a LinkedIn message (keep it under ~7,500 characters)")
    update_message(message_id, body=body)


def approve_message(message_id, body=None):
    message = get_message(message_id)
    if not message or message["status"] not in ("draft", "failed"):
        raise ValueError("Only drafts can be approved")
    person = get_person(message["person_id"])
    if not person or person["status"] not in ("connected", "messaged", "replied"):
        raise ValueError("You're not connected with this person yet")
    if body is not None:
        save_message(message_id, body)
    update_message(message_id, status="approved", approved_at=db.now(), error=None, attempts=0)


def discard_message(message_id):
    message = get_message(message_id)
    if not message or message["status"] in ("sent", "sending"):
        raise ValueError("Sent messages can't be discarded")
    update_message(message_id, status="discarded")


def redraft(message_id):
    message = get_message(message_id)
    if not message or message["status"] not in ("draft", "failed"):
        raise ValueError("Only drafts can be regenerated")
    person = get_person(message["person_id"])
    job = (db.get(person["job_id"]) if person.get("job_id") else None) or {"company": person.get("company") or "",
                                                                            "title": "Software Engineer", "url": ""}
    update_message(message_id, body=compose(person, job, kind=message["kind"],
                                            hook=_hook_for(job) if message["kind"] == "referral" else None),
                   status="draft", error=None)


def set_enabled(enabled):
    update_settings({"linkedin": {"enabled": bool(enabled)}})
    if enabled:
        request_check()


# ---- browser: page readers -----------------------------------------------------------------------------------------------
# Search results, connections and similar lists: one entry per profile link, with the text of its card.
PEOPLE_JS = r"""
() => {
  const txt = e => ((e && (e.innerText || e.textContent)) || '').trim();
  const slugOf = h => { const m = (h || '').match(/\/in\/([^\/?#]+)/); return m ? decodeURIComponent(m[1]).toLowerCase() : null; };
  const root = document.querySelector('main') || document.body;
  // Search pages: only real result cards (not "People also searched" or promoted modules) when they can be told apart.
  const results = [...root.querySelectorAll('.reusable-search__result-container, [data-chameleon-result-urn], ' +
                                            '[data-view-name="search-entity-result-universal-template"]')];
  const anchors = results.length ? results.flatMap(r => [...r.querySelectorAll('a[href*="/in/"]')]) : [...root.querySelectorAll('a[href*="/in/"]')];
  const out = []; const seen = new Set();
  for (const a of anchors) {
    const slug = slugOf(a.getAttribute('href'));
    if (!slug || seen.has(slug)) continue;
    const card = a.closest('li') || a.closest('[data-chameleon-result-urn]') || a.closest('[data-view-name*="result"]') || a.parentElement;
    if (!card) continue;
    const own = card.querySelector('a[href*="/in/"]');
    if (own && slugOf(own.getAttribute('href')) !== slug) continue;  // a mutual-connection link inside someone else's card
    seen.add(slug);
    let name = '';
    for (const x of card.querySelectorAll('a[href*="/in/"]')) {
      if (slugOf(x.getAttribute('href')) !== slug) continue;
      const hidden = x.querySelector('span[aria-hidden="true"]');
      const t = (hidden ? txt(hidden) : txt(x)).split('\n')[0].trim();
      if (t && !/^view .*profile$/i.test(t)) { name = t; break; }
    }
    const lines = txt(card).split('\n').map(s => s.replace(/\s+/g, ' ').trim()).filter(Boolean);
    out.push({ slug, url: location.origin + '/in/' + encodeURIComponent(slug) + '/', name, lines: lines.slice(0, 16),
               text: lines.join(' | ').slice(0, 1500) });
  }
  return out;
}
"""
PROFILE_JS = r"""
() => {
  const txt = e => ((e && (e.innerText || e.textContent)) || '').trim();
  const h1 = document.querySelector('main h1') || document.querySelector('h1');
  const card = h1 ? (h1.closest('section') || h1.parentElement) : null;
  const top = txt(card);
  const section = id => { const a = document.getElementById(id); const s = a && a.closest('section'); return s ? txt(s).slice(0, 2500) : ''; };
  const headline = card && card.querySelector('.text-body-medium, [data-generated-suggestion-target]');
  return { name: txt(h1), degree: (top.match(/\b(1st|2nd|3rd\+?)\b/) || [])[1] || '', headline: txt(headline).slice(0, 300),
           top: top.slice(0, 2000), experience: section('experience'), education: section('education'), url: location.href };
}
"""
COMPANIES_JS = r"""
() => {
  const txt = e => ((e && (e.innerText || e.textContent)) || '').trim();
  const root = document.querySelector('main') || document.body;
  const out = []; const seen = new Set();
  for (const a of root.querySelectorAll('a[href*="/company/"]')) {
    const m = (a.getAttribute('href') || '').match(/\/company\/([^\/?#]+)/);
    if (!m) continue;
    const slug = decodeURIComponent(m[1]);
    const hidden = a.querySelector('span[aria-hidden="true"]');
    const name = (hidden ? txt(hidden) : txt(a)).split('\n')[0].trim();
    if (!name || seen.has(slug) || /^(setup|unavailable)$/.test(slug)) continue;  // logo links have no text
    seen.add(slug);
    const card = a.closest('li') || a.parentElement;
    out.push({ slug, name, text: txt(card).replace(/\s+/g, ' ').slice(0, 300) });
  }
  return out.slice(0, 10);
}
"""
COMPANY_ID_JS = r"""
() => {
  for (const a of document.querySelectorAll('a[href*="urrentCompany"]')) {
    const h = decodeURIComponent(a.getAttribute('href') || '');
    const m = h.match(/currentCompany=\[?"?(\d+)/i);
    if (m) return m[1];
  }
  const el = document.querySelector('[data-entity-urn*="company:"]');
  const m = el && el.getAttribute('data-entity-urn').match(/company:(\d+)/);
  return m ? m[1] : null;
}
"""
INBOX_JS = r"""
() => {
  const txt = e => ((e && (e.innerText || e.textContent)) || '').trim();
  const items = [...document.querySelectorAll('li.msg-conversation-listitem, li[class*="conversation-listitem"]')];
  for (const a of document.querySelectorAll('a[href*="/messaging/thread/"]')) { const li = a.closest('li'); if (li && !items.includes(li)) items.push(li); }
  return items.slice(0, 80).map(li => {
    const lines = txt(li).split('\n').map(s => s.trim()).filter(Boolean);
    const snippet = li.querySelector('[class*="message-snippet"], [class*="snippet"]');
    return { names: txt(li.querySelector('h3, [class*="participant-names"]')) || lines[0] || '',
             snippet: txt(snippet) || '', text: lines.join(' | ').slice(0, 500) };
  });
}
"""


class LinkedInError(Exception):
    pass


class SignedOut(LinkedInError):
    pass


class LimitReached(LinkedInError):
    pass


class SendUnconfirmed(LinkedInError):
    """Send was clicked but delivery couldn't be confirmed: never retried automatically (no double messages)."""


def signed_in(context):
    try:
        return any(cookie["name"] == "li_at" for cookie in context.cookies(BASE))
    except Exception:
        return False


def _goto(page, url, ready=None):
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    if ready:
        try:
            page.locator(ready).first.wait_for(state="attached", timeout=15000)
        except Exception:
            pass
    else:
        try:
            page.wait_for_load_state("networkidle", timeout=4000)  # LinkedIn keeps a live connection; never waits long
        except Exception:
            pass
    page.wait_for_timeout(random.randint(1200, 2600))
    if re.search(r"/(login|authwall|uas/login|signup)\b", page.url):
        _signed_out()
        raise SignedOut("LinkedIn asked you to sign in again. Sign in via Accounts → LinkedIn, then press Check now.")
    if "/checkpoint/" in page.url:
        raise LinkedInError("LinkedIn is showing a security check. Open LinkedIn from Accounts → LinkedIn and complete it.")


def _first_visible(*locators):
    for locator in locators:
        try:
            for index in range(min(locator.count(), 8)):
                if locator.nth(index).is_visible():
                    return locator.nth(index)
        except Exception:
            continue
    return None


def _dialog(page):
    dialogs = page.locator("[role=dialog]")
    for index in reversed(range(dialogs.count())):
        if dialogs.nth(index).is_visible():
            return dialogs.nth(index)
    return None


def _close_dialog(page):
    dialog = _dialog(page)
    if dialog:
        button = _first_visible(dialog.get_by_role("button", name=re.compile(r"^(dismiss|close|cancel)", re.I)))
        if button:
            button.click()
            return
    page.keyboard.press("Escape")


def _top_card(page):
    card = page.locator("main section").filter(has=page.locator("h1")).first
    return card if card.count() else page.locator("main")


# ---- browser: actions ---------------------------------------------------------------------------------------------------
def perform(context, page, action):
    """Run one action from next_action() in `page` (the caller owns and closes the tab)."""
    with _state_lock:
        STATE["current"] = action["label"]
    try:
        if not signed_in(context):
            _signed_out()
            raise SignedOut("Not signed in to LinkedIn in the automation browser. Sign in via Accounts → LinkedIn, "
                            "then press Check now in Referrals.")
        with _state_lock:
            STATE["signed_in"] = True
        {"search": _search, "invite": _invite, "message": _send, "check": _check, "selftest": _selftest}[action["kind"]](page, action)
        with _state_lock:
            STATE["last_error"] = None
    finally:
        with _state_lock:
            STATE["current"] = None


def failed(action, exc):
    """Book-keeping when an action raised: retry later, wait for sign-in, or stop on unconfirmed sends."""
    message = str(exc) if isinstance(exc, LinkedInError) else f"{type(exc).__name__}: {str(exc)[:200]}"
    with _state_lock:
        STATE["last_error"] = {"at": db.now(), "action": action["label"], "message": message}
    waiting = isinstance(exc, (SignedOut, LimitReached))
    job_id = None
    if action["kind"] == "search":
        campaign = action["campaign"]
        job_id = campaign["job_id"]
        update_campaign(campaign["id"], status="queued" if waiting else "error", error=message)
    elif action["kind"] == "invite":
        person = get_person(action["person"]["id"]) or action["person"]
        job_id = person.get("job_id")
        attempts = person.get("attempts", 0) + (0 if waiting else 1)
        update_person(person["id"], attempts=attempts, error=message,
                      status="invite_queued" if waiting or attempts < MAX_ATTEMPTS else "error")
    elif action["kind"] == "message":
        msg = get_message(action["message"]["id"]) or action["message"]
        job_id = msg.get("job_id")
        attempts = msg.get("attempts", 0) + (0 if waiting else 1)
        retry = waiting or (attempts < MAX_ATTEMPTS and not isinstance(exc, SendUnconfirmed))
        update_message(msg["id"], attempts=attempts, error=message, status="approved" if retry else "failed")
    elif action["kind"] == "selftest":
        with _state_lock:
            report = STATE.get("selftest") or {"checks": []}
            STATE["selftest"] = {**report, "state": "error", "ok": False, "message": message, "at": db.now()}
    else:
        with _state_lock:
            STATE["check_requested"] = False
            STATE["next_check"] = time.time() + 30 * 60
    db.log(job_id, "warn" if waiting else "error", f"LinkedIn: {action['label'].lower()} didn't work: {message}")
    _bump_gap()


def resolve_company(page, company):
    """LinkedIn's numeric id for the company (cached), used to filter people by current company."""
    key = _norm(clean_company(company))
    cached = _row("SELECT * FROM li_companies WHERE key=?", (key,))
    if cached and (cached["company_id"] or cached["resolved"] >= _hours_ago(24 * 14)):
        return cached
    _goto(page, f"{BASE}/search/results/companies/?{urlencode({'keywords': clean_company(company)})}", ready="main a[href*='/company/']")
    record("search", f"company {company}")
    results = page.evaluate(COMPANIES_JS)
    wanted = _norm(clean_company(company))
    best = next((r for r in results if _norm(r["name"]) == wanted), None) or next(
        (r for r in results if _norm(r["name"]).startswith(wanted) or wanted.startswith(_norm(r["name"]))), None)
    company_id = None
    if best:
        _goto(page, f"{BASE}/company/{quote(best['slug'])}/", ready="main")
        record("view", f"company {best['slug']}")
        company_id = page.evaluate(COMPANY_ID_JS)
    with db.connect() as conn:
        conn.execute("INSERT INTO li_companies (key, name, slug, company_id, resolved) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(key) DO UPDATE SET name=excluded.name, slug=excluded.slug, company_id=excluded.company_id, "
                     "resolved=excluded.resolved", (key, best and best["name"], best and best["slug"], company_id, db.now()))
    return _row("SELECT * FROM li_companies WHERE key=?", (key,))


def _search(page, action):
    c = cfg()
    campaign = action["campaign"]
    update_campaign(campaign["id"], status="searching", error=None)
    company = campaign["company"]
    info = resolve_company(page, company)
    company_id = info and info.get("company_id")
    if company_id:
        queries = [(people_search_url(company_id, ALUMNI_KEYWORDS), "alumni"),
                   (people_search_url(company_id, ROLE_KEYWORDS, india=True), "roles")]
    else:
        queries = [(people_search_url(None, f'"{clean_company(company)}" AND ({ROLE_KEYWORDS})', india=True), "keywords")]
    found, notes = [], []
    for url, label in queries:
        if used_today("search") >= c["daily_searches"]:
            notes.append("today's search limit was reached")
            break
        _goto(page, url, ready="main a[href*='/in/']")
        record("search", f"{label} {company}")
        if SEARCH_LIMIT.search(page.inner_text("body")[:4000]):
            record("search_limit")
            notes.append("LinkedIn's monthly search limit for free accounts was reached")
            break
        page.mouse.wheel(0, random.randint(500, 1200))
        page.wait_for_timeout(random.randint(700, 1600))
        found += [parse_card(card, company, filtered=bool(company_id)) for card in page.evaluate(PEOPLE_JS)]
    known = {row["profile_url"] for row in _rows("SELECT profile_url FROM li_people")}
    fresh = [p for p in rank([p for p in found if p], company, limit=c["per_job"] * 2) if p["profile_url"] not in known]
    added = sum(1 for person in fresh if _insert_person(campaign["job_id"], company, person))
    with _state_lock:
        STATE["next_search"] = time.time() + random.uniform(20, 45)
    if not company_id:
        notes.insert(0, "couldn't pin down the company on LinkedIn, so results come from a keyword search")
    error = ("No new people found" + (f" ({'; '.join(notes)})" if notes else "")) if not added else ("; ".join(notes) or None)
    update_campaign(campaign["id"], status="done", found=added, error=error)
    db.log(campaign["job_id"], "info", f"LinkedIn: found {added} people at {company} who could refer you"
           + (f" ({'; '.join(notes)})" if notes and added else ""))


def _enrich(person, info, page_url):
    fields = {}
    canonical = profile_url(page_url)
    if canonical and canonical != person["profile_url"]:
        clash = _row("SELECT id FROM li_people WHERE profile_url=? AND id != ?", (canonical, person["id"]))
        if not clash:
            fields["profile_url"] = canonical
    if info.get("name"):
        fields.update(name=clean_name(info["name"]), first_name=first_name(info["name"]))
    if info.get("headline"):
        fields["headline"] = info["headline"][:300]
    education, experience = info.get("education") or "", info.get("experience") or ""
    if len(education) > 20:
        fields["school"] = next((label for label, pattern in SCHOOLS if pattern.search(education)), None)
    if len(experience) > 20 and not AMADEUS.search(person.get("company") or ""):
        fields["ex_amadeus"] = int(bool(AMADEUS.search(experience)))
    if info.get("degree"):
        fields["degree"] = info["degree"]
    update_person(person["id"], **fields)
    return {**person, **fields}


def _connect_button(page, card, name):
    by_name = re.compile(rf"^invite {re.escape(name)} to connect", re.I) if name else None
    generic = re.compile(r"^invite .{1,100} to connect$", re.I)
    found = _first_visible(*([card.get_by_role("button", name=by_name)] if by_name else []),
                           card.get_by_role("button", name=generic), card.get_by_role("button", name=re.compile(r"^connect$", re.I)))
    if found:
        return found
    more = _first_visible(card.get_by_role("button", name=re.compile(r"^more( actions)?$", re.I)))
    if not more:
        return None
    more.click()
    page.wait_for_timeout(900)
    # The menu may render outside the card; only accept items naming this person there (the side rail has others).
    return _first_visible(*([page.get_by_role("button", name=by_name), page.get_by_role("menuitem", name=by_name)] if by_name else []),
                          card.get_by_role("button", name=generic), card.get_by_role("menuitem", name=generic))


def _invite(page, action):
    person = get_person(action["person"]["id"])
    if not person or person["status"] != "invite_queued":
        return
    _goto(page, person["profile_url"], ready="main h1")
    record("view", person["name"])
    person = _enrich(person, page.evaluate(PROFILE_JS), page.url)
    card = _top_card(page)
    if person.get("degree") == "1st":
        update_person(person["id"], status="connected", accepted_at=db.now(), error=None)
        draft_message(person["id"])
        return
    if _first_visible(card.get_by_role("button", name=re.compile(r"^pending", re.I))):
        update_person(person["id"], status="invited", invited_at=person.get("invited_at") or db.now(), error=None)
        return
    button = _connect_button(page, card, person["name"])
    if not button:
        update_person(person["id"], status="error", error="No Connect option on their profile (they may only allow Follow)")
        return
    button.click()
    page.wait_for_timeout(1500)
    dialog = _dialog(page)
    text = dialog.inner_text() if dialog else page.inner_text("body")[:3000]
    if INVITE_LIMIT.search(text):
        record("invite_limit")
        _close_dialog(page)
        raise LimitReached("LinkedIn says you've reached the weekly invitation limit; invites pause for a few days.")
    if EMAIL_REQUIRED.search(text):
        _close_dialog(page)
        update_person(person["id"], status="error", error="LinkedIn needs their email address to connect; invite them yourself")
        return
    if dialog:
        send = _first_visible(dialog.get_by_role("button", name=re.compile(r"^send without a note", re.I)),
                              dialog.get_by_role("button", name=re.compile(r"^send( now| invitation)?$", re.I)))
        if not send:
            _close_dialog(page)
            update_person(person["id"], status="error", error="LinkedIn asked for more details to connect; invite them yourself")
            return
        send.click()
        page.wait_for_timeout(1800)
        if INVITE_LIMIT.search(page.inner_text("body")[:4000]):
            record("invite_limit")
            raise LimitReached("LinkedIn says you've reached the weekly invitation limit; invites pause for a few days.")
    record("invite", person["name"])
    update_person(person["id"], status="invited", invited_at=db.now(), error=None)
    db.log(person.get("job_id"), "info", f"LinkedIn: connection request sent to {person['name']}")
    _bump_gap()


def _type_message(page, box, body):
    box.click()
    lines = body.split("\n")
    for index, line in enumerate(lines):
        if line:
            page.keyboard.insert_text(line)
        if index < len(lines) - 1:
            page.keyboard.press("Shift+Enter")  # Enter alone may send (LinkedIn's "Press Enter to send")
    page.wait_for_timeout(700)


def _send(page, action):
    msg = get_message(action["message"]["id"])
    if not msg or msg["status"] != "approved":
        return
    person = get_person(msg["person_id"])
    update_message(msg["id"], status="sending")
    _goto(page, person["profile_url"], ready="main h1")
    record("view", person["name"])
    info = page.evaluate(PROFILE_JS)
    if info.get("degree") and info["degree"] != "1st":
        raise LinkedInError(f"You're not connected with {person['name']} (LinkedIn shows {info['degree']}); "
                            "the message would become an InMail, so it wasn't sent")
    card = _top_card(page)
    button = _first_visible(card.get_by_role("button", name=re.compile(r"^message\b", re.I)),
                            card.get_by_role("link", name=re.compile(r"^message\b", re.I)))
    if not button:
        raise LinkedInError("No Message button on their profile")
    button.click()
    box = None
    for _ in range(20):
        box = _first_visible(page.locator("div[role=textbox][contenteditable=true]"),
                             page.locator(".msg-form__contenteditable[contenteditable=true]"))
        if box:
            break
        page.wait_for_timeout(500)
    if not box:
        raise LinkedInError("LinkedIn's message window didn't open")
    window = box.locator("xpath=ancestor::*[contains(@class,'msg-overlay-conversation-bubble') or "
                         "contains(@class,'msg-convo-wrapper') or @role='dialog'][1]")
    window = window if window.count() else page.locator("body")
    if _first_visible(window.locator("input[name=subject], input[placeholder*='Subject' i]")):
        _close_dialog(page)
        raise LinkedInError("LinkedIn would send this as an InMail (not connected), so it wasn't sent")
    body = refresh_greeting(msg["body"])
    _type_message(page, box, body)
    typed = box.inner_text()
    if body.split("\n")[0].strip()[:30] not in typed:
        box.fill(body)
    send = _first_visible(window.locator("button.msg-form__send-button"),
                          window.get_by_role("button", name=re.compile(r"^send$", re.I)))
    if not send:
        raise LinkedInError("Couldn't find LinkedIn's Send button")
    if not send.is_enabled():
        page.keyboard.type(" ")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(400)
    send.click()
    marker = (re.search(r"https?://\S+", body) or re.search(r"[^\n]{12,}", body)).group(0)[:60]
    delivered = False
    for _ in range(12):
        page.wait_for_timeout(500)
        try:
            delivered = marker in window.inner_text() and not box.inner_text().strip()
        except Exception:
            delivered = False
        if delivered:
            break
    stamp = db.now()
    record("message", person["name"])
    _bump_gap()
    if not delivered:
        raise SendUnconfirmed("Pressed Send but couldn't confirm the message appeared. Check the conversation on "
                              "LinkedIn before approving it again.")
    update_message(msg["id"], status="sent", sent_at=stamp, error=None, body=body)
    update_person(person["id"], status="messaged", messaged_at=stamp, error=None)
    db.log(person.get("job_id"), "info", f"LinkedIn: {'follow-up' if msg['kind'] == 'followup' else 'referral message'} "
                                         f"sent to {person['name']}")
    close = _first_visible(window.get_by_role("button", name=re.compile(r"^close your (conversation|draft)", re.I)))
    if close:
        try:
            close.click()
        except Exception:
            pass


def _check(page, action):
    c = cfg()
    with _state_lock:
        STATE["check_requested"] = False
    accepted = replied = 0
    invited = _rows("SELECT * FROM li_people WHERE status='invited'")
    if invited:
        _goto(page, f"{BASE}/mynetwork/invite-connect/connections/", ready="main a[href*='/in/']")
        record("view", "connections")
        cards = page.evaluate(PEOPLE_JS)
        slugs = {card["slug"] for card in cards}
        names = {_norm(clean_name(card.get("name"))) for card in cards if card.get("name")}
        for person in invited:
            if profile_slug(person["profile_url"]) in slugs or _norm(person["name"]) in names:
                update_person(person["id"], status="connected", accepted_at=db.now(), error=None)
                db.log(person.get("job_id"), "info", f"LinkedIn: {person['name']} accepted your connection request")
                draft_message(person["id"])
                accepted += 1
    messaged = _rows("SELECT * FROM li_people WHERE status='messaged'")
    if messaged:
        _goto(page, f"{BASE}/messaging/", ready="main li")
        record("view", "inbox")
        conversations = page.evaluate(INBOX_JS)
        for person in messaged:
            wanted = _norm(person["name"])
            conversation = next((conv for conv in conversations if wanted and wanted in _norm(conv["names"])), None)
            snippet = (conversation or {}).get("snippet") or ""
            if conversation and snippet and not re.match(r"\s*you\s*:", snippet, re.I):
                update_person(person["id"], status="replied", replied_at=db.now(), reply_snippet=snippet[:300])
                db.log(person.get("job_id"), "info", f"LinkedIn: {person['name']} replied: {snippet[:120]}")
                replied += 1
    with _state_lock:
        STATE["next_check"] = time.time() + c["check_minutes"] * 60
        STATE["last_check"] = {"at": db.now(), "accepted": accepted, "replied": replied}


def _selftest(page, action):
    """Read-only check that LinkedIn's current pages are understood: opens and reads pages, clicks nothing."""
    report = {"state": "running", "at": db.now(), "checks": []}
    with _state_lock:
        STATE["selftest"] = report

    def note(name, ok, detail):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    _goto(page, f"{BASE}/mynetwork/invite-connect/connections/", ready="main a[href*='/in/']")
    cards = page.evaluate(PEOPLE_JS)
    names = [clean_name(card.get("name")) for card in cards[:4]]
    note("Connections page", cards, f"{len(cards)} connections read" + (f", e.g. {', '.join(n for n in names if n)}" if cards else ""))
    _goto(page, f"{BASE}/messaging/", ready="main li")
    conversations = page.evaluate(INBOX_JS)
    note("Inbox", conversations, f"{len(conversations)} conversations read" + (
        f", e.g. {conversations[0]['names'][:40]}: “{conversations[0]['snippet'][:50]}”" if conversations else ""))
    recent = _row("SELECT company FROM li_campaigns ORDER BY updated DESC LIMIT 1")
    top = _row("SELECT company FROM jobs WHERE active=1 ORDER BY COALESCE(match_score, 0) DESC LIMIT 1")
    company = (recent or top or {}).get("company") or "Google"
    info = resolve_company(page, company) or {}
    company_id = info.get("company_id")
    note("Company lookup", company_id, f"{company} → linkedin.com/company/{info.get('slug') or '?'} (id {company_id or 'not found'})")
    _goto(page, people_search_url(company_id, ROLE_KEYWORDS, india=True) if company_id
          else people_search_url(None, f'"{clean_company(company)}"', india=True), ready="main a[href*='/in/']")
    record("search", "self-test")
    people = [p for p in (parse_card(card, company, filtered=bool(company_id)) for card in page.evaluate(PEOPLE_JS)) if p]
    note("People search", people, f"{len(people)} people parsed" + (": " + "; ".join(
        f"{p['name']} · {p['headline'][:45]} · {p['degree'] or '?'} · {p['location'][:25] or '?'} · {p['mutual']} mutual"
        for p in people[:3]) if people else ""))
    if people:
        _goto(page, people[0]["profile_url"], ready="main h1")
        record("view", "self-test")
        profile = page.evaluate(PROFILE_JS)
        card = _top_card(page)
        buttons = [label for label, pattern in (("Connect", r"^invite .* to connect|^connect$"), ("Message", r"^message\b"),
                                                ("More", r"^more( actions)?$"), ("Pending", r"^pending"), ("Follow", r"^follow\b"))
                   if _first_visible(card.get_by_role("button", name=re.compile(pattern, re.I))) is not None]
        note("Profile page", profile.get("name") and buttons,
             f"{profile.get('name') or 'name not found'} · {profile.get('degree') or 'degree ?'} · "
             f"{(profile.get('headline') or 'headline not found')[:60]} · buttons: {', '.join(buttons) or 'none found'} · "
             f"experience {'read' if profile.get('experience') else 'not found'} · "
             f"education {'read' if profile.get('education') else 'not found'}")
    report.update(state="done", ok=all(check["ok"] for check in report["checks"]), at=db.now())
    db.log(None, "info" if report["ok"] else "warn", "LinkedIn self-test: " + "; ".join(
        f"{check['name']} {'ok' if check['ok'] else 'FAILED'}" for check in report["checks"]))


# ---- dashboard view -------------------------------------------------------------------------------------------------------
def status(c=None):
    c = c or cfg()
    with _state_lock:
        state = dict(STATE)
    counts = {row["status"]: row["n"] for row in _rows("SELECT status, COUNT(*) AS n FROM li_people GROUP BY status")}
    drafts = _row("SELECT COUNT(*) AS n FROM li_messages WHERE status='draft'")["n"]
    return {
        "enabled": c["enabled"], "easy_apply": c["easy_apply"], "signed_in": state["signed_in"], "in_hours": in_hours(c),
        "hours": [c["active_from"], c["active_to"]], "usage": usage(c), "current": state["current"],
        "last_error": state["last_error"], "last_check": state["last_check"], "counts": counts, "drafts": drafts,
        "selftest": state.get("selftest"),
        "next_send_in": max(0, int(_next_ok() - time.time())),
        "next_check_in": max(0, int(state["next_check"] - time.time())), "per_job": c["per_job"],
    }


def for_job(job_id):
    """Referral progress for one job (job details drawer)."""
    people = _rows("SELECT id, name, headline, profile_url, status, category, reasons, error FROM li_people WHERE job_id=? "
                   "ORDER BY score DESC, id", (job_id,))
    for person in people:
        try:
            person["reasons"] = json.loads(person["reasons"] or "[]")
        except ValueError:
            person["reasons"] = []
    return {"campaign": _row("SELECT * FROM li_campaigns WHERE job_id=?", (job_id,)), "people": people}


def overview():
    campaigns = _rows("SELECT c.*, j.title, j.url, j.match_score, j.status AS job_status FROM li_campaigns c "
                      "LEFT JOIN jobs j ON j.id=c.job_id ORDER BY c.updated DESC LIMIT 200")
    people = _rows("SELECT p.*, j.title AS job_title FROM li_people p LEFT JOIN jobs j ON j.id=p.job_id "
                   "ORDER BY p.score DESC, p.id LIMIT 3000")
    for person in people:
        try:
            person["reasons"] = json.loads(person["reasons"] or "[]")
        except ValueError:
            person["reasons"] = []
    messages = _rows("SELECT m.*, p.name, p.headline, p.profile_url, p.company, p.category, j.title AS job_title "
                     "FROM li_messages m JOIN li_people p ON p.id=m.person_id LEFT JOIN jobs j ON j.id=m.job_id "
                     "WHERE m.status != 'discarded' ORDER BY m.id DESC LIMIT 1000")
    return {"status": status(), "campaigns": campaigns, "people": people, "messages": messages,
            "template": cfg().get("template") or DEFAULT_TEMPLATE, "default_template": DEFAULT_TEMPLATE,
            "placeholders": PLACEHOLDERS}

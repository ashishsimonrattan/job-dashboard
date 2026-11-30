import html
import re

INDIA = re.compile(
    r"\b(india|bengaluru|bangalore|hyderabad|pune|gurgaon|gurugram|noida|mumbai|chennai|new delhi|delhi|kolkata|"
    r"ahmedabad|jaipur|chandigarh|kochi|trivandrum|thiruvananthapuram|coimbatore|indore)\b|,\s*(ind|in)\s*(,|$)",
    re.I,
)
ENGINEERING = re.compile(
    r"\b(software|sde|swe|developers?|programmers?|engineers?|engineering|member of technical staff|mts|backend|"
    r"back-end|frontend|front-end|full[\s-]?stack|platform|devops|devsecops|sre|reliability|data engineer|"
    r"ml engineer|computer scientist|machine learning|deep learning|(ml|llm|ai|gen ?ai)[\s-]?ops|"
    r"applied[\s-](ai|ml|machine learning|artificial intelligence)|"
    r"(ai|ml|gen ?ai|generative ai|llm|nlp)[\s/-]+(scientist|researcher|specialist)s?)\b",
    re.I,
)
NON_SOFTWARE = re.compile(
    r"\b(sales|support|solutions?|customer|field|pre-?sales|account|marketing|recruit\w*|legal|finance|"
    r"hardware|mechanical|electrical|civil|analog|rf|silicon|asic|physical design|verification|technical writer|"
    r"program manager|product manager|design(er)?|security analyst|consultant|business|"
    r"(?<!ml )(?<!ml-)(?<!machine learning )operations|"
    r"escalation|implementation|deployment strategist|forward[\s-]deployed|manufacturing|technicians?|facilit(y|ies)|"
    r"trainers?|tutors?|training specialist|annotat(or|ors|ion)|data label\w*|contact cent(er|re)|call cent(er|re))\b",
    re.I,
)
SENIOR = re.compile(
    r"\b(senior|sr\.?|snr|staff|principal|lead|leader|manager|mgr|mgmt|director|head|architect|vp|avp|svp|evp|president|"
    r"distinguished|fellow|iii|iv|v|3|4|5|intern|internship|apprentice|co-?op)\b|\b(sde|swe|l)[\s-]?([3-9]|iii|iv)\b",
    re.I,
)
LEVEL_TWO = re.compile(r"\b(ii|2)\b|\b(sde|swe)[\s-]?(2|ii)\b", re.I)
ENTRY = re.compile(
    r"\b(new grad\w*|graduate|fresher|freshers|entry[\s-]level|junior|jr\.?|associate|early career|campus|"
    r"university|sde[\s-]?(i|1)|software (development )?engineer[\s-]?(i|1)|0\s*[-–to]+\s*[12] years?)\b",
    re.I,
)
YEARS = re.compile(
    r"(?<![\d.])(\d{1,2})(?:\.\d)?\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*(\d{1,2})\s*)?\+?\s*(?:years?|yrs?)\b"
    r"(?:\s+(?:of|in|with))?[^.;\n]{0,80}?\b(experience|exp)\b",
    re.I,
)
# Remote listings count only when their stated eligibility lets someone living in India apply.
REMOTE_NOT_INDIA = re.compile(r"\b(except|excluding|excludes|not open to|not in|outside( of)?)\b[^.;]{0,30}\bindia\b", re.I)
REMOTE_APAC = re.compile(r"\b(apac|apj|asia[\s-]?pacific)\b", re.I)
REMOTE_ASIA = re.compile(r"(?<!east )(?<!east-)(?<!eastern )(?<!central )(?<!west )(?<!western )\b(south[\s-])?asia\b", re.I)
REMOTE_WORLD = re.compile(
    r"\b(world[\s-]?wide|global(ly)?|international|all countries|anywhere(?!\s+(in|within|across)\s+(?!the\s+world))|"
    r"no (location|country|geographic(al)?) restrictions?)\b",
    re.I,
)
REMOTE_ELSEWHERE = re.compile(
    r"\b(us|usa|u\.s|united states|north america|americas|latam|latin america|canada|uk|united kingdom|europe(an)?|"
    r"eu|emea|cet|cest|est|edt|pst|pdt|bst)\b[^;|]{0,20}?\b(only|time ?zones?|hours|overlap)\b",
    re.I,
)
UTC_RANGE = re.compile(
    r"(?:utc|gmt)\s*([+\-−]\s*\d{1,2}(?::?\d{2})?)\s*(?:to|-|–|—|and)\s*(?:utc|gmt)?\s*([+\-−]\s*\d{1,2}(?::?\d{2})?)",
    re.I,
)


def clean_html(text):
    if not text:
        return ""
    text = html.unescape(html.unescape(text))
    text = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def is_india(location):
    return any(INDIA.search(part.strip()) for part in re.split(r"[;|]", location or ""))


def _utc_offset(text):
    text = re.sub(r"\s+", "", text).replace("−", "-")
    sign = -1 if text.startswith("-") else 1
    digits = text.lstrip("+-")
    hours, minutes = digits.split(":") if ":" in digits else (digits[:-2], digits[-2:]) if len(digits) > 2 else (digits, 0)
    return sign * (int(hours) + int(minutes) / 60)


def remote_eligibility(text):
    """'India', 'APAC', 'Asia' or 'Worldwide' when a remote listing's location text explicitly admits someone living in
    India; None otherwise (unstated, other regions only, or a UTC window that leaves out IST)."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text or REMOTE_NOT_INDIA.search(text):
        return None
    if re.search(r"\bindia\b", text, re.I):
        return "India"
    window = UTC_RANGE.search(text)
    if window:
        low, high = sorted((_utc_offset(window.group(1)), _utc_offset(window.group(2))))
        if not low <= 5.5 <= high:
            return None
    if REMOTE_APAC.search(text):
        return "APAC"
    if REMOTE_ASIA.search(text):
        return "Asia"
    if REMOTE_WORLD.search(text) and not REMOTE_ELSEWHERE.search(text):
        return "Worldwide"
    return None


def remote_location(eligibility):
    """Location string for an India-eligible remote role; it names India so is_india() accepts it."""
    return f"Remote (India eligible: {eligibility})"


def title_ok(title):
    title = (title or "").replace("_", " ")
    return bool(ENGINEERING.search(title)) and not NON_SOFTWARE.search(title) and not SENIOR.search(title)


def min_experience(text):
    """Smallest required-years figure mentioned next to the word 'experience'."""
    values = []
    for match in YEARS.finditer(text or ""):
        low = int(match.group(1))
        if low <= 15:
            values.append(low)
    return min(values) if values else None


def assess(title, location, description, max_years=2, exp=None):
    """Returns (eligible, exp_min, fit). exp overrides the JD scan when a source states it explicitly."""
    if not is_india(location) or not title_ok(title):
        return False, None, None
    if exp is None:
        exp = min_experience(description)
    if exp is not None and exp > max_years:
        return False, exp, None
    if ENTRY.search(title) or (not LEVEL_TWO.search(title) and ENTRY.search((description or "")[:3000])):
        fit = "entry"
    elif LEVEL_TWO.search(title) and (exp is None or exp >= 2):
        fit = "stretch"
    elif exp is not None:
        fit = "match"
    else:
        fit = "unknown"
    return True, exp, fit


def detect_ats(url):
    url = (url or "").lower()
    for marker, name in (
        ("greenhouse.io", "greenhouse"), ("gh_jid=", "greenhouse"), ("lever.co", "lever"), ("ashbyhq.com", "ashby"),
        ("workable.com", "workable"), ("myworkdayjobs", "workday"), ("myworkdaysite", "workday"), ("amazon.jobs", "amazon"),
        ("careers.microsoft.com", "microsoft"), ("google.com/about/careers", "google"),
        ("workatastartup.com", "yc"), ("ycombinator.com", "yc"), ("smartrecruiters", "smartrecruiters"),
        ("linkedin.com", "linkedin"), ("naukri.com", "naukri"), ("indeed.com", "indeed"), ("hirist.tech", "hirist"),
    ):
        if marker in url:
            return name
    return "other"


_COMPANY_NOISE = {"pvt", "private", "ltd", "limited", "inc", "llc", "llp", "corp", "corporation", "co", "the",
                  "technologies", "technology", "tech", "india", "solutions", "labs", "software", "services", "group"}


def signature(company, title):
    """Normalised company+title, used to spot the same opening listed on several sites."""
    words = [w for w in re.findall(r"[a-z0-9]+", (company or "").lower()) if w not in _COMPANY_NOISE]
    return "".join(words) + "|" + "".join(re.findall(r"[a-z0-9]+", (title or "").lower()))

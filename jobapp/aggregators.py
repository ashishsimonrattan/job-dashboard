"""Job aggregators: LinkedIn, Naukri, Y Combinator, Hirist and Indeed, plus remote boards (Remotive, Himalayas, Remote OK,
Jobicy, We Work Remotely).

They feed the same eligibility rules as the company boards (India, SDE-type title, <= max years). Searches are
India-scoped, so a bare city the INDIA regex doesn't know (e.g. "Mohali") is still treated as India. Remote boards only
keep roles whose stated eligibility admits India (Worldwide/Anywhere/APAC/Asia/India); their location reads
"Remote (India eligible: ...)". Pay a source states in its own fields goes to _build as salary=... (see jobapp/ctc.py);
otherwise the description's pay wording is read.
"""
import hashlib
import html
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

from .config import load_profile
from .filters import clean_html, is_india, remote_eligibility, remote_location, title_ok
from .sources import _build, _details, _get

DEFAULT_QUERIES = ["software engineer", "software developer", "sde"]
# Each scan runs at most this many queries per aggregator (settings: aggregator_queries_per_scan), rotating through
# the full list so every query gets its turn.
QUERIES_PER_SCAN = 3
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
BROWSER_HEADERS = {"User-Agent": BROWSER_UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"}
# Detail pages cost one request each; leftovers are picked up on the next scan because they stay unknown.
MAX_DETAILS = 40
# No new detail page is started after this many seconds of a fetcher's run, so each run stays under ~90 s.
DETAIL_BUDGET = 70

_query_cursor = {}
_cursor_lock = threading.Lock()


def rotate_queries(queries, per_scan=QUERIES_PER_SCAN, key=""):
    """The next `per_scan` queries for one fetcher (cursor per key), wrapping around the list across scans."""
    queries = list(dict.fromkeys(query.strip() for query in queries or [] if query and query.strip()))
    try:
        per_scan = max(1, int(per_scan))
    except (TypeError, ValueError):
        per_scan = QUERIES_PER_SCAN
    if len(queries) <= per_scan:
        return queries
    with _cursor_lock:
        start = _query_cursor.get(key, 0) % len(queries)
        _query_cursor[key] = (start + per_scan) % len(queries)
    return [queries[(start + offset) % len(queries)] for offset in range(per_scan)]


def _text(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment or ""))).strip()


def _india(location):
    location = (location or "").strip()
    if is_india(location):
        return location
    return f"{location}, India" if location else "India"


def _years(text):
    """'0-5 Yrs' / '2+ years' / 'Any (new grads ok)' -> minimum years, or None."""
    if not text:
        return None
    if re.search(r"new grad|any|fresher", str(text), re.I):
        return 0
    match = re.search(r"\d+", str(text))
    return int(match.group()) if match else None


def _experience_years():
    try:
        return int(float(load_profile().get("years_experience") or 0))
    except (TypeError, ValueError):
        return 0


# ---- LinkedIn (public guest endpoints, no login) -------------------------------------------------------------
def linkedin(known, max_years, queries, pages=3):
    started = time.monotonic()
    candidates = {}
    for query in queries:
        for page in range(pages):
            text = _get(
                "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search", headers=BROWSER_HEADERS,
                params={"keywords": query, "location": "India", "geoId": "102713980", "f_E": "2,3",
                        "f_TPR": "r604800", "sortBy": "DD", "start": page * 10},
            ).text
            cards = text.split("<li>")[1:]
            for card in cards:
                urn = re.search(r"urn:li:jobPosting:(\d+)", card)
                title = re.search(r'base-search-card__title[^>]*>(.*?)</h3>', card, re.S)
                if not urn or not title:
                    continue
                key = urn.group(1)
                company = re.search(r'base-search-card__subtitle[^>]*>(.*?)</h4>', card, re.S)
                location = re.search(r'job-search-card__location[^>]*>(.*?)</span>', card, re.S)
                posted = re.search(r'<time[^>]*datetime="([^"]+)"', card)
                item = {"key": key, "title": _text(title.group(1)), "company": _text(company.group(1) if company else ""),
                        "location": _india(_text(location.group(1) if location else "")),
                        "posted": posted.group(1) if posted else None}
                if f"linkedin:{key}" in known or key in candidates or not title_ok(item["title"]):
                    continue
                candidates[key] = item
            if len(cards) < 10:
                break

    def detail(item):
        if time.monotonic() - started > DETAIL_BUDGET:
            return None
        page = _get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{item['key']}", headers=BROWSER_HEADERS).text
        body = re.search(r'show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', page, re.S)
        criteria = re.findall(r'description__job-criteria-subheader[^>]*>(.*?)</h3>\s*<span[^>]*>(.*?)</span>', page, re.S)
        # "Base pay range" box, e.g. "₹1,200,000.00/yr - ₹1,800,000.00/yr".
        pay = re.search(r'class="[^"]*\bcompensation__salary\b(?!-)[^"]*"[^>]*>(.*?)</div>', page, re.S)
        extra = "\n".join(f"{_text(k)}: {_text(v)}" for k, v in criteria)
        url = f"https://www.linkedin.com/jobs/view/{item['key']}"
        return _build("linkedin", item["key"], item["company"] or "Unknown", item["title"], item["location"], url, url,
                      item["posted"], clean_html(body.group(1) if body else "") + ("\n" + extra if extra else ""),
                      max_years, salary=_text(pay.group(1)) if pay else None)

    return _details(list(candidates.values())[:MAX_DETAILS], detail, workers=2)


# ---- Naukri (its JSON API demands a reCAPTCHA token, so a headless Edge page makes the calls) -------------------
def naukri(known, max_years, queries, pages=2):
    from playwright.sync_api import sync_playwright

    edge_ua = BROWSER_UA.replace("Safari/537.36", "Safari/537.36 Edg/131.0.0.0")
    started = time.monotonic()
    candidates = {}
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="msedge", headless=True,
                                                 args=["--disable-blink-features=AutomationControlled"])
        except Exception:
            browser = playwright.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        try:
            page = browser.new_context(user_agent=edge_ua, locale="en-IN").new_page()
            experience = _experience_years()
            for query in queries:
                slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")
                for number in range(1, pages + 1):
                    suffix = "" if number == 1 else f"-{number}"
                    url = f"https://www.naukri.com/{slug}-jobs-in-india{suffix}?experience={experience}&jobAge=7"
                    with page.expect_response(lambda r: "/jobapi/v3/search" in r.url, timeout=30000) as info:
                        page.goto(url, wait_until="domcontentloaded", timeout=60000)
                    if info.value.status != 200:
                        raise RuntimeError(f"Naukri search returned HTTP {info.value.status}")
                    items = info.value.json().get("jobDetails") or []
                    for item in items:
                        key = str(item.get("jobId") or "")
                        if not key or f"naukri:{key}" in known or key in candidates or not title_ok(item.get("title", "")):
                            continue
                        exp = _years(item.get("minimumExperience"))
                        if exp is not None and exp > max_years:
                            continue
                        candidates[key] = item
                    if len(items) < 20:
                        break

            jobs = []
            for key, item in list(candidates.items())[:MAX_DETAILS]:
                if time.monotonic() - started > DETAIL_BUDGET:
                    break
                description = clean_html(item.get("jobDescription", ""))
                try:
                    with page.expect_response(lambda r: "/jobapi/v4/job/" in r.url, timeout=20000) as info:
                        page.goto("https://www.naukri.com" + item["jdURL"], wait_until="domcontentloaded", timeout=45000)
                    details = (info.value.json() or {}).get("jobDetails") or {}
                    description = clean_html(details.get("description") or "") or description
                except Exception:
                    pass  # keep the search snippet
                location = next((p.get("label") for p in item.get("placeholders") or [] if p.get("type") == "location"), "")
                url = "https://www.naukri.com" + item["jdURL"]
                skills = item.get("tagsAndSkills") or ""
                job = _build("naukri", key, item.get("companyName") or "Unknown", item["title"], _india(location), url, url,
                             item.get("createdDate"), description + (f"\nSkills: {skills}" if skills else ""), max_years,
                             _years(item.get("minimumExperience")), salary=_naukri_salary(item))
                if job:
                    jobs.append(job)
            return jobs
        finally:
            browser.close()


def _naukri_salary(item):
    """salaryDetail holds annual amounts (0/0 with hideSalary when hidden); the "salary" placeholder is the shown
    wording, e.g. "4-6 Lacs P.A." or "Not disclosed"."""
    label = next((p.get("label") for p in item.get("placeholders") or [] if p.get("type") == "salary"), None)
    detail = item.get("salaryDetail") or {}
    if detail.get("hideSalary"):
        return label
    return {"min": detail.get("minimumSalary"), "max": detail.get("maximumSalary"),
            "currency": detail.get("currency") or item.get("currency") or "INR", "period": "year", "text": label}


# ---- Y Combinator (ycombinator.com/jobs, Inertia JSON embedded in the page) ------------------------------------
def _inertia(url):
    text = _get(url, headers=BROWSER_HEADERS).text
    match = re.search(r'data-page="([^"]+)"', text)
    if not match:
        raise RuntimeError("YC page layout changed (no data-page)")
    return json.loads(html.unescape(match.group(1)))["props"]


def _relative_age(text):
    """'14 days' / 'about 1 month' / 'over 2 years' -> timedelta."""
    match = re.search(r"(\d+|an?)\s+(minute|hour|day|week|month|year)", text or "")
    if not match:
        return timedelta(0)
    count = 1 if match.group(1) in ("a", "an") else int(match.group(1))
    days = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}[match.group(2)]
    return timedelta(days=count * days)


def ycombinator(known, max_years, queries, max_age_days=180):
    postings = _inertia("https://www.ycombinator.com/jobs/role/software-engineer/india").get("jobPostings") or []
    candidates = []
    for item in postings:
        key = str(item["id"])
        # YC uses ISO country codes: "IN", "Remote (IN)", "US / IN / SG".
        location = re.sub(r"\bIN\b", "India", item.get("location") or "")
        age = _relative_age(item.get("createdAt"))
        exp = _years(item.get("minExperience"))
        if (f"yc:{key}" in known or not title_ok(item["title"]) or not is_india(location)
                or age.days > max_age_days or (exp is not None and exp > max_years)):
            continue
        candidates.append((item, location, age, exp))

    def detail(entry):
        item, location, age, exp = entry
        job = _inertia("https://www.ycombinator.com" + item["url"]).get("job") or {}
        url = "https://www.ycombinator.com" + item["url"]
        description = clean_html(job.get("description") or "")
        description += f"\nMinimum experience: {item.get('minExperience') or 'not stated'}"
        company = item.get("companyName") or "YC startup"
        posted = (datetime.now(timezone.utc) - age).isoformat(timespec="seconds")
        # salaryRange reads like "₹20L - ₹40L", "₹4M - ₹7M INR" or "$100K - $150K".
        return _build("yc", str(item["id"]), company, item["title"], location, url, url, posted, description, max_years, exp,
                      salary=item.get("salaryRange") or job.get("salaryRange") or None)

    return _details(candidates[:MAX_DETAILS], detail, workers=3)


# ---- Hirist (tech-only Indian board, open JSON API) ------------------------------------------------------------
def hirist(known, max_years, queries, pages=2):
    candidates = {}
    for query in queries:
        for page in range(pages):
            data = _get("https://gladiator.hirist.tech/job/search", headers=BROWSER_HEADERS,
                        params={"query": query, "minexp": 0, "maxexp": max_years, "page": page, "size": 50}).json()
            for item in data.get("data") or []:
                key = str(item["id"])
                exp = _years(item.get("min"))
                if (f"hirist:{key}" in known or key in candidates or not title_ok(item.get("title", ""))
                        or (exp is not None and exp > max_years)):
                    continue
                candidates[key] = item
            if not data.get("hasMore"):
                break

    def detail(item):
        info = _get("https://gladiator.hirist.tech/job/detail", headers=BROWSER_HEADERS,
                    params={"jobcode": item["id"]}).json().get("data") or {}
        location = "; ".join(loc.get("name", "") for loc in item.get("locations") or [])
        company = (item.get("companyData") or {}).get("companyName") or item.get("companyName") or "Unknown"
        url = item.get("jobDetailUrl") or f"https://www.hirist.tech/j/{item['id']}"
        description = clean_html(f"{info.get('introText') or ''}\n{info.get('jobJdContent') or ''}")
        title = item["title"].strip()
        if title.lower().startswith(company.lower() + " - "):
            title = title[len(company) + 3:].strip()
        return _build("hirist", str(item["id"]), company, title, _india(location), url,
                      info.get("applyUrl") or url, item.get("createdTimeMs"), description, max_years,
                      _years(item.get("min")), salary=_hirist_salary(info, item))

    return _details(list(candidates.values())[:MAX_DETAILS], detail, workers=4)


def _hirist_salary(*records):
    """minSal / maxSal are lakhs a year (e.g. 22 and 27); hideSal=1 (sent with 0/0) means the pay isn't shown."""
    for record in records:
        if record and not record.get("hideSal") and (record.get("minSal") or record.get("maxSal")):
            return {"min": record.get("minSal"), "max": record.get("maxSal"), "currency": "INR", "period": "year"}
    return None


# ---- Indeed (search page only: job pages sit behind a bot check, so the listing snippet is the description) ----
def indeed(known, max_years, queries):
    jobs, seen = [], set()
    for query in queries:
        text = _get("https://in.indeed.com/jobs", headers=BROWSER_HEADERS,
                    params={"q": query, "l": "India", "fromage": 7, "sort": "date"}).text
        match = re.search(r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});\s*\n', text, re.S)
        if not match:
            raise RuntimeError("Indeed served a bot check instead of results")
        results = json.loads(match.group(1))["metaData"]["mosaicProviderJobCardsModel"]["results"]
        for item in results:
            key = item.get("jobkey")
            if not key or key in seen or f"indeed:{key}" in known:
                continue
            seen.add(key)
            url = f"https://in.indeed.com/viewjob?jk={key}"
            job = _build("indeed", key, item.get("company") or "Unknown", item.get("displayTitle") or item.get("title", ""),
                         _india(item.get("formattedLocation")), url, item.get("thirdPartyApplyUrl") or url,
                         item.get("pubDate"), clean_html(item.get("snippet", "")), max_years, salary=_indeed_salary(item))
            if job:
                jobs.append(job)
    return jobs


def _indeed_salary(item):
    """extractedSalary = {min, max, type: "YEARLY" | "MONTHLY" | ...}; salarySnippet = {currency, text}."""
    pay, snippet = item.get("extractedSalary") or {}, item.get("salarySnippet") or {}
    text = snippet.get("text") or None
    if pay.get("min") or pay.get("max"):
        return {"min": pay.get("min"), "max": pay.get("max"), "currency": snippet.get("currency") or "INR",
                "period": pay.get("type") or "year", "text": text}
    return text


# ---- Remote boards (public APIs/feeds; each listing links back to the board, as their terms ask) ----------------
def _utc(value):
    """Naive ISO timestamps from the remote boards are UTC."""
    value = str(value or "").strip()
    if value and not re.search(r"(z|[+-]\d\d:?\d\d)$", value, re.I):
        value += "+00:00"
    return value or None


def remotive(known, max_years, queries):
    # Remotive asks for <= 4 calls a day (see MIN_INTERVAL); one category call returns every active listing.
    data = _get("https://remotive.com/api/remote-jobs", headers=BROWSER_HEADERS, params={"category": "software-dev"}).json()
    jobs = []
    for item in data.get("jobs") or []:
        key, title = str(item.get("id") or ""), item.get("title") or ""
        if not key or f"remotive:{key}" in known or not title_ok(title) or item.get("job_type") == "internship":
            continue
        eligibility = remote_eligibility(item.get("candidate_required_location"))
        if not eligibility:
            continue
        job = _build("remotive", key, (item.get("company_name") or "").strip() or "Unknown", title,
                     remote_location(eligibility), item["url"], item["url"], _utc(item.get("publication_date")),
                     clean_html(item.get("description")), max_years,
                     salary=item.get("salary") or None)  # free text: "$57K - $67K", "$14/hour"
        if job:
            jobs.append(job)
    return jobs


def _himalayas_eligibility(item):
    """Himalayas lists the countries (and UTC offsets) a remote role is open to; empty means anywhere."""
    countries, zones = item.get("locationRestrictions") or [], item.get("timezoneRestrictions") or []
    if any(re.search(r"\bindia\b", str(country), re.I) for country in countries):
        return "India"
    if not countries and (not zones or 5.5 in zones):
        return "Worldwide"
    return None


def himalayas(known, max_years, queries, pages=2):
    # country=India also returns worldwide roles open to applicants in India.
    jobs, seen = [], set()
    for query in queries:
        for page in range(1, pages + 1):
            items = _get("https://himalayas.app/jobs/api/search", headers=BROWSER_HEADERS,
                         params={"q": query, "country": "India", "sort": "recent", "page": page,
                                 "seniority": "Entry-level,Mid-level"}).json().get("jobs") or []
            for item in items:
                guid, title = item.get("guid") or "", item.get("title") or ""
                slug = re.search(r"/companies/([^/]+)/jobs/([^/?#]+)", guid)
                key = (f"{slug.group(1)}-{slug.group(2)}" if slug else hashlib.sha1(guid.encode()).hexdigest()[:12])
                key = re.sub(r"[^A-Za-z0-9_.-]+", "-", key)
                levels = set(item.get("seniority") or [])
                if (not guid or key in seen or f"himalayas:{key}" in known or not title_ok(title)
                        or item.get("employmentType") in ("Intern", "Volunteer")
                        or (levels and levels <= {"Senior", "Manager", "Director", "Executive"})):
                    continue
                seen.add(key)
                eligibility = _himalayas_eligibility(item)
                if not eligibility:
                    continue
                posted = item.get("pubDate")
                posted = int(posted) if str(posted or "").isdigit() else posted
                job = _build("himalayas", key, item.get("companyName") or "Unknown", title, remote_location(eligibility),
                             guid, item.get("applicationLink") or guid, posted, clean_html(item.get("description")),
                             max_years, salary={"min": item.get("minSalary"), "max": item.get("maxSalary"),
                                                "currency": item.get("currency") or "USD",
                                                "period": item.get("salaryPeriod") or "year"})
                if job:
                    jobs.append(job)
            if not items:  # short pages can occur mid-results, so only an empty page ends the search
                break
    return jobs


def remoteok(known, max_years, queries):
    data = _get("https://remoteok.com/api", headers=BROWSER_HEADERS, params={"tag": "dev"}).json()
    jobs = []
    for item in data if isinstance(data, list) else []:
        key, title = str(item.get("id") or ""), item.get("position") or ""
        if not key or f"remoteok:{key}" in known or not title_ok(title):
            continue  # the first element is the API's legal notice, without an id
        eligibility = remote_eligibility(item.get("location"))
        if not eligibility:
            continue
        url = item.get("url") or f"https://remoteok.com/remote-jobs/{item.get('slug')}"
        job = _build("remoteok", key, item.get("company") or "Unknown", title, remote_location(eligibility), url,
                     item.get("apply_url") or url, item.get("date") or item.get("epoch"),
                     clean_html(item.get("description")), max_years,
                     salary={"min": item.get("salary_min"), "max": item.get("salary_max"), "currency": "USD",
                             "period": "year"})  # 0/0 when not stated
        if job:
            jobs.append(job)
    return jobs


def jobicy(known, max_years, queries):
    data = _get("https://jobicy.com/api/jobs", headers=BROWSER_HEADERS,
                params={"count": 100, "geo": "anywhere,apac,india", "industry": "engineering,data-science"}).json()
    jobs = []
    for item in data.get("jobs") or []:
        key, title = str(item.get("id") or ""), html.unescape(item.get("jobTitle") or "")
        if (not key or f"jobicy:{key}" in known or not title_ok(title)
                or re.search(r"senior|lead|manager|director|executive", item.get("jobLevel") or "", re.I)):
            continue
        eligibility = remote_eligibility(item.get("jobGeo"))
        if not eligibility:
            continue
        job = _build("jobicy", key, html.unescape(item.get("companyName") or "") or "Unknown", title,
                     remote_location(eligibility), item["url"], item["url"], item.get("pubDate"),
                     clean_html(item.get("jobDescription")), max_years,
                     salary={"min": item.get("salaryMin"), "max": item.get("salaryMax"),
                             "currency": item.get("salaryCurrency") or "USD", "period": item.get("salaryPeriod") or "year"})
        if job:
            jobs.append(job)
    return jobs


WWR_FEEDS = ("remote-full-stack-programming-jobs", "remote-back-end-programming-jobs",
             "remote-front-end-programming-jobs", "remote-devops-sysadmin-jobs")


def weworkremotely(known, max_years, queries):
    jobs, seen = [], set()
    for feed in WWR_FEEDS:
        root = ElementTree.fromstring(
            _get(f"https://weworkremotely.com/categories/{feed}.rss", headers=BROWSER_HEADERS).content)
        for item in root.iter("item"):
            link = (item.findtext("link") or item.findtext("guid") or "").strip()
            key = re.sub(r"[^A-Za-z0-9_.-]+", "-", link.rstrip("/").rsplit("/", 1)[-1])
            company, _, title = (item.findtext("title") or "").partition(": ")
            if not title:
                company, title = "", company
            if not key or key in seen or f"weworkremotely:{key}" in known or not title_ok(title):
                continue
            seen.add(key)
            # "Anywhere in the World" can still be narrowed by an explicit country list.
            countries = (item.findtext("country") or "").strip()
            if countries:
                eligibility = "India" if re.search(r"\bindia\b", countries, re.I) else None
            else:
                eligibility = remote_eligibility(item.findtext("region"))
            if not eligibility:
                continue
            try:
                posted = parsedate_to_datetime(item.findtext("pubDate")).isoformat()
            except (TypeError, ValueError):
                posted = None
            job = _build("weworkremotely", key, company.strip() or "Unknown", title.strip(), remote_location(eligibility),
                         link, link, posted, clean_html(item.findtext("description")), max_years)
            if job:
                jobs.append(job)
    return jobs


# (settings key, label shown in the Sources panel, fetcher)
FETCHERS = [
    ("linkedin", "LinkedIn", linkedin),
    ("naukri", "Naukri", naukri),
    ("yc", "Y Combinator", ycombinator),
    ("hirist", "Hirist", hirist),
    ("indeed", "Indeed", indeed),
    ("remotive", "Remotive", remotive),
    ("himalayas", "Himalayas", himalayas),
    ("remoteok", "Remote OK", remoteok),
    ("jobicy", "Jobicy", jobicy),
    ("weworkremotely", "We Work Remotely", weworkremotely),
]
SOURCES = {key for key, _, _ in FETCHERS}

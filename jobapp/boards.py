"""Company career sites on Workday and SmartRecruiters, read through their public JSON APIs (no login).

Every configured company is its own fetcher (e.g. "Adobe (workday)"), so one slow or failing site never holds up the
others. Detail requests are capped per scan; leftovers stay unknown, so the next scan picks them up.
"""
import hashlib
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from .filters import clean_html, is_india, title_ok
from .sources import _build, _details, _get, _post, _pretty

# An empty Workday search lists the newest postings first; keyword passes then reach relevant older ones on big sites.
WORKDAY_QUERIES = ("software engineer", "developer")
WORKDAY_PAGE = 20  # the API rejects bigger pages
WORKDAY_RECENT_PAGES = 5
WORKDAY_QUERY_PAGES = 2
WORKDAY_MAX_DETAILS = 25
WORKDAY_FACET_TTL = 12 * 3600
SMARTRECRUITERS_PAGES = 5
SMARTRECRUITERS_MAX_DETAILS = 30
# Seconds after which a fetcher stops paging, and stops starting detail requests (keeps each run well under 90 s).
LIST_SECONDS = 40
DETAIL_SECONDS = 60

_india_facets = {}  # Workday API base -> (fetched_at, appliedFacets)
_facet_lock = threading.Lock()


def workday_posted(text, today=None):
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago' -> ISO date, else None."""
    text = (text or "").lower()
    today = today or datetime.now(timezone.utc).date()
    if "today" in text:
        days = 0
    elif "yesterday" in text:
        days = 1
    else:
        match = re.search(r"(\d+)\+?\s*days?\b", text)
        if not match:
            return None
        days = int(match.group(1))
    return (today - timedelta(days=days)).isoformat()


def _india_place(name):
    # "Indianapolis, IN" passes is_india() through its ", IN" country-code rule, so a US city must not slip in here.
    return bool(re.search(r"\bindia\b", name, re.I)) or (is_india(name) and not re.search(r",\s*in\s*(,|$)", name, re.I))


def workday_india_facets(facets):
    """appliedFacets restricting a Workday search to India: the site's country facet value "India" when it has one,
    else every Indian city of its location facet. {} when the site offers neither."""
    exact, cities = [], {}

    def walk(items):
        for facet in items or []:
            param = facet.get("facetParameter") or ""
            for value in facet.get("values") or []:
                if "facetParameter" in value:  # nested group such as locationMainGroup
                    walk([value])
                elif value.get("id"):
                    name = (value.get("descriptor") or "").strip()
                    if name.lower() == "india":
                        exact.append(("country" in param.lower(), param, value["id"]))
                    elif "location" in param.lower() and _india_place(name):
                        cities.setdefault(param, []).append(value["id"])

    walk(facets)
    if exact:
        _, param, value = max(exact, key=lambda entry: entry[0])
        return {param: [value]}
    if cities:
        param = max(cities, key=lambda name: len(cities[name]))
        return {param: cities[param]}
    return {}


def workday_key(tenant, item):
    """Stable id: the requisition id (in bulletFields and at the end of externalPath), else a hash of the path."""
    path = item.get("externalPath") or ""
    tail = re.search(r"_([A-Za-z0-9][\w.-]*)$", path)
    token = tail.group(1) if tail else ""
    bullets = [str(field).strip() for field in item.get("bulletFields") or []]
    req = next((field for field in bullets if field and (token == field or token.startswith(field + "-"))), None)
    if not req and sum(ch.isdigit() for ch in token) >= 3:
        req = token
    req = re.sub(r"[^A-Za-z0-9_.-]", "", req or "") or hashlib.sha1(path.encode()).hexdigest()[:12]
    return f"{tenant}-{req}"


def _workday_facets(api):
    with _facet_lock:
        cached = _india_facets.get(api)
    if cached and time.time() - cached[0] < WORKDAY_FACET_TTL:
        return cached[1]
    data = _post(api + "/jobs", json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}).json()
    facets = workday_india_facets(data.get("facets"))
    with _facet_lock:
        _india_facets[api] = (time.time(), facets)
    return facets


def workday(site, known, max_years):
    """site = {"company", "host", "tenant", "site"} from settings.sources.workday."""
    host, tenant, name = site["host"], site["tenant"], site["site"]
    company = site.get("company") or _pretty(tenant)
    api = f"https://{host}/wday/cxs/{tenant}/{name}"
    started = time.monotonic()
    candidates = {}
    try:
        facets = _workday_facets(api)

        def collect(text, pages):
            """Adds promising postings; returns True once the search has no further pages."""
            for page in range(pages):
                if time.monotonic() - started > LIST_SECONDS:
                    return False
                data = _post(api + "/jobs", json={"appliedFacets": facets, "limit": WORKDAY_PAGE,
                                                  "offset": page * WORKDAY_PAGE, "searchText": text}).json()
                postings = data.get("jobPostings") or []
                for item in postings:
                    where = item.get("locationsText") or ""
                    if not item.get("externalPath") or not title_ok(item.get("title") or ""):
                        continue
                    # Without an India facet, only postings naming India (or hiding several locations) earn a detail call.
                    if not facets and not (is_india(where) or re.match(r"\d+\s+locations?$", where, re.I)):
                        continue
                    key = workday_key(tenant, item)
                    if f"workday:{key}" not in known:
                        candidates.setdefault(key, item)
                if len(postings) < WORKDAY_PAGE:
                    return True
            return False

        if not collect("", WORKDAY_RECENT_PAGES):
            for text in WORKDAY_QUERIES:
                collect(text, WORKDAY_QUERY_PAGES)
    except requests.HTTPError:
        with _facet_lock:  # a stale facet id can break the search; rediscover next time
            _india_facets.pop(api, None)
        raise

    def detail(entry):
        key, item = entry
        if time.monotonic() - started > DETAIL_SECONDS:
            return None
        info = _get(api + item["externalPath"]).json().get("jobPostingInfo") or {}
        places = [info.get("location") or item.get("locationsText") or ""] + list(info.get("additionalLocations") or [])
        location = "; ".join(dict.fromkeys(place.strip() for place in places if place and place.strip()))
        country = ((info.get("country") or {}).get("descriptor") or "").strip().lower()
        if not is_india(location) and (facets or country == "india"):
            location = f"{location}, India" if location else "India"
        url = f"https://{host}/{name}{item['externalPath']}"
        posted = info.get("startDate") or workday_posted(info.get("postedOn") or item.get("postedOn"))
        return _build("workday", key, company, info.get("title") or item["title"], location, url, url, posted,
                      clean_html(info.get("jobDescription") or ""), max_years)

    return _details(list(candidates.items())[:WORKDAY_MAX_DETAILS], detail, workers=4)


def smartrecruiters(company, known, max_years):
    """company = SmartRecruiters company identifier, e.g. "BoschGroup" (case as in jobs.smartrecruiters.com/<id>)."""
    base = f"https://api.smartrecruiters.com/v1/companies/{company}/postings"
    started = time.monotonic()
    candidates = []
    for page in range(SMARTRECRUITERS_PAGES):
        if time.monotonic() - started > LIST_SECONDS:
            break
        data = _get(base, params={"country": "in", "limit": 100, "offset": page * 100}).json()
        content = data.get("content") or []
        for item in content:
            key = f"{company}-{item['id']}"
            place = item.get("location") or {}
            location = place.get("fullLocation") or ", ".join(filter(None, (place.get("city"), place.get("region"))))
            location = re.sub(r"(\s*,)+\s*", ", ", location).strip(", ")  # "Chennai, , India" -> "Chennai, India"
            if (place.get("country") or "").lower() == "in" and not is_india(location):
                location = f"{location}, India" if location else "India"
            if place.get("remote"):
                location += " (Remote)"
            level = (item.get("experienceLevel") or {}).get("id")
            if (f"smartrecruiters:{key}" in known or level in ("internship", "director", "executive")
                    or not title_ok(item.get("name") or "") or not is_india(location)):
                continue
            candidates.append((key, item, location))
        if len(content) < 100 or (page + 1) * 100 >= (data.get("totalFound") or 0):
            break

    def detail(entry):
        key, item, location = entry
        if time.monotonic() - started > DETAIL_SECONDS:
            return None
        info = _get(f"{base}/{item['id']}").json()
        sections = (info.get("jobAd") or {}).get("sections") or {}
        description = clean_html("\n".join(
            (sections.get(part) or {}).get("text") or ""
            for part in ("jobDescription", "qualifications", "additionalInformation", "companyDescription")))
        url = info.get("postingUrl") or f"https://jobs.smartrecruiters.com/{company}/{item['id']}"
        employer = (item.get("company") or {}).get("name") or _pretty(company)
        return _build("smartrecruiters", key, employer, item["name"], location, url, info.get("applyUrl") or url,
                      item.get("releasedDate"), description, max_years)

    return _details(candidates[:SMARTRECRUITERS_MAX_DETAILS], detail, workers=4)

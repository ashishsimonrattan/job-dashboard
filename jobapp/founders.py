"""Founder / contact discovery for cold outreach to startups (research only).

Nothing in this module sends email or writes to the database: it returns candidate contacts, and every outgoing email
is drafted, reviewed and approved by the user elsewhere.

Sources
- YC company directory: the public Algolia index behind ycombinator.com/companies. The search-only key is read at
  runtime from ``window.AlgoliaOpts`` on YC pages (or their JS bundles) and cached in-process until it expires; the
  Inertia ``data-page`` JSON on ycombinator.com/companies/<slug> supplies founders.
- The company's own website: homepage plus about/team/contact/careers-style pages, for published email addresses.
- Web search results (DuckDuckGo HTML, then Bing HTML, then Yahoo HTML as a last resort) for founder names, titles
  and LinkedIn profile URLs. linkedin.com itself is never requested; LinkedIn data comes only from search listings.

Email-pattern guesses are produced only when the caller passes allow_guess=True, only for domains that publish MX
records, and are always labelled ``guessed``.
"""
import base64
import binascii
import html
import json
import logging
import random
import re
import threading
import time
import unicodedata
from collections import namedtuple
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests

log = logging.getLogger(__name__)

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
BROWSER_HEADERS = {"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9",
                   "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
TIMEOUT = 15                 # seconds per HTTP request
CONTACT_BUDGET = 45          # wall-clock seconds per company in find_contacts
SEARCH_BUDGET = 20           # part of that budget web search may use (the site crawl keeps at least 15 s)
MAX_PAGE_BYTES = 1_500_000
SITE_PACE = 0.6              # min seconds between requests to one company site (plus jitter)
SEARCH_PACE = 2.0            # min seconds between requests to one search engine (plus jitter)
YC_PACE = 0.5
SEARCH_COOLDOWN = 3600       # an engine that served a CAPTCHA / decoy page is skipped this long
SEARCH_ENGINES = ("duckduckgo", "bing", "yahoo")

YC = "https://www.ycombinator.com"
# Known values used when discovery fails. The app id and index names are stable, but the secured search key YC
# embeds rotates (it carries a ~24 h validUntil), so with no discoverable key the YC job listings are used instead.
KNOWN_ALGOLIA_APP = "45BWZJ1SGC"
KNOWN_ALGOLIA_INDEX = "YCCompany_production"
KNOWN_ALGOLIA_LAUNCH_INDEX = "YCCompany_By_Launch_Date_production"
ALGOLIA_DISCOVERY_PAGES = (YC + "/companies", YC + "/jobs", YC + "/founders")
YC_JOB_PAGES = {"india": "/jobs/role/software-engineer/india", "remote": "/jobs/role/software-engineer/remote"}
COMPANY_FIELDS = ["name", "slug", "website", "one_liner", "long_description", "batch", "team_size", "regions",
                  "all_locations", "isHiring", "industries", "tags", "status", "stage"]
GUESS_PATTERNS = ("first", "first.last", "firstlast", "flast", "f.last", "first_last")

_MULTI_PART_SUFFIXES = {
    "co.in", "net.in", "org.in", "firm.in", "gen.in", "ind.in", "ac.in", "edu.in", "res.in", "gov.in",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk", "com.au", "net.au", "org.au", "edu.au",
    "co.nz", "org.nz", "com.sg", "edu.sg", "com.my", "com.br", "com.mx", "com.ar", "com.co", "com.tr", "com.cn",
    "com.hk", "com.tw", "co.jp", "ne.jp", "co.kr", "co.id", "co.il", "co.za", "co.ke", "com.ng", "com.pk",
    "com.bd", "com.np", "com.ph", "com.vn", "com.eg", "com.sa", "co.th", "com.ua", "com.pl", "com.es", "com.pe",
    "com.gh", "co.ug", "co.tz", "com.lk",
}
# Hosting platforms where each customer gets a subdomain: the subdomain is the "registrable" part.
_PLATFORM_SUFFIXES = {
    "github.io", "gitlab.io", "vercel.app", "netlify.app", "herokuapp.com", "web.app", "firebaseapp.com",
    "pages.dev", "workers.dev", "notion.site", "webflow.io", "framer.website", "framer.app", "framer.ai",
    "wixsite.com", "carrd.co", "super.site", "replit.app", "onrender.com", "fly.dev", "azurewebsites.net",
    "appspot.com", "blogspot.com", "substack.com", "myshopify.com", "bubbleapps.io", "glitch.me", "gitbook.io",
    "softr.app", "typedream.app", "squarespace.com", "wordpress.com", "medium.com",
}
# Websites that are profiles/listings rather than the company's own domain.
_NOT_COMPANY_DOMAINS = {
    "linkedin.com", "lnkd.in", "twitter.com", "x.com", "facebook.com", "instagram.com", "youtube.com", "github.com",
    "medium.com", "substack.com", "ycombinator.com", "workatastartup.com", "crunchbase.com", "wellfound.com",
    "angel.co", "google.com", "apple.com", "notion.so", "notion.site", "linktr.ee", "bit.ly", "producthunt.com",
    "t.me", "wa.me", "calendly.com", "typeform.com", "forms.gle", "wikipedia.org", "glassdoor.com", "glassdoor.co.in",
    "tracxn.com", "ambitionbox.com", "zaubacorp.com", "pitchbook.com", "cbinsights.com", "bloomberg.com",
    "techcrunch.com", "indeed.com", "naukri.com", "lever.co", "greenhouse.io", "ashbyhq.com", "zoominfo.com",
    "rocketreach.co", "apollo.io", "f6s.com", "owler.com", "dnb.com", "yourstory.com", "inc42.com",
    "economictimes.com", "gmail.com", "bing.com", "duckduckgo.com", "yahoo.com", "reddit.com", "quora.com",
    # parked / for-sale domain services: a homepage redirecting here means the company site is gone
    "sedo.com", "sedoparking.com", "dan.com", "afternic.com", "hugedomains.com", "godaddy.com", "parkingcrew.net",
    "bodis.com", "namecheap.com", "squadhelp.com", "atom.com", "brandbucket.com",
}
_FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com",
              "icloud.com", "me.com", "proton.me", "protonmail.com", "aol.com", "zoho.com", "zohomail.in",
              "rediffmail.com", "yandex.com", "gmx.com", "mail.com"}
_JUNK_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "domain.com", "email.com", "yourdomain.com",
                       "yourcompany.com", "company.com", "mycompany.com", "test.com", "sentry.io", "wixpress.com",
                       "wix.com", "cloudflare.com", "godaddy.com", "squarespace.com", "mysite.com", "website.com",
                       "yoursite.com", "sentry-next.wixpress.com"}
_JUNK_LOCALS = {"noreply", "no-reply", "no_reply", "donotreply", "do-not-reply", "do_not_reply", "mailer-daemon",
                "postmaster", "bounce", "bounces", "unsubscribe", "abuse", "webmaster", "hostmaster", "nobody",
                "root", "example", "test", "user", "username", "email", "name", "yourname", "your.name", "you",
                "firstname", "first.last", "firstname.lastname", "first_last", "lastname"}
_FILE_TLDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp", "tif", "tiff", "avif", "heic", "css", "js",
              "mjs", "json", "xml", "pdf", "mp4", "webm", "mov", "mp3", "wav", "woff", "woff2", "ttf", "otf", "eot",
              "map", "txt", "zip", "gz", "php", "html", "htm", "asp", "aspx", "jsp"}
# Role inboxes, best first for an engineering-job enquiry.
_ROLE_GROUPS = (
    ("founders", "founder", "cofounders", "cofounder", "ceo", "cto"),
    ("careers", "career", "jobs", "job", "hiring", "recruiting", "recruitment", "recruiter", "talent", "hr", "people",
     "joinus", "join", "workwithus", "apply", "resume", "resumes", "cv", "intern", "internship", "internships"),
    ("hello", "hi", "hey", "team", "contact", "contactus", "info", "general", "office", "mail", "connect",
     "enquiries", "enquiry", "inquiries", "inquiry", "admin", "business", "bd", "partnerships", "partners"),
    ("sales", "support", "help", "helpdesk", "care", "customercare", "service", "services", "press", "media", "pr",
     "marketing", "community", "feedback", "ops", "operations", "investors", "ir", "events", "social", "news",
     "newsletter", "partner", "growth", "product", "engineering", "tech", "design"),
)
_ROLE_RANK = {word: rank for rank, group in enumerate(_ROLE_GROUPS) for word in group}
# Role addresses that exist for other purposes; never suggested for a job enquiry.
_NOT_FOR_OUTREACH = {"privacy", "legal", "security", "abuse", "dmca", "compliance", "gdpr", "dpo", "grievance",
                     "grievances", "nodal", "billing", "invoice", "invoices", "accounts", "accounting", "payments",
                     "finance", "refunds", "returns", "orders", "copyright", "trust", "safety", "fraud", "disputes",
                     "tax", "vendor", "vendors", "procurement", "purchase", "data", "dataprotection"}
_METHOD_RANK = {"mailto": 0, "cloudflare": 1, "text": 2, "obfuscated": 3}

_EMAIL_RE = re.compile(r"(?<![\w.%+-])([a-z0-9](?:[a-z0-9._%+-]{0,62}[a-z0-9_])?@"
                       r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})(?![a-z0-9-])", re.I)
_MAILTO_RE = re.compile(r"mailto:([^\"'<>\s?#]+)", re.I)
_CFEMAIL_RE = re.compile(r"data-cfemail\s*=\s*[\"']([0-9a-fA-F]{4,})[\"']|/cdn-cgi/l/email-protection#([0-9a-fA-F]{4,})")
_OBFUSCATIONS = (
    (re.compile(r"\s*[\[({]\s*(?:at|@)\s*[\])}]\s*", re.I), "@"),       # name [at] / (at) / {at} / [@]
    (re.compile(r"\s*[\[({]\s*(?:dot|\.)\s*[\])}]\s*", re.I), "."),     # [dot] / (dot) / [.]
)
# "name at domain dot com" (any case); "dot" must be spelled out so "find us at acme.io" stays plain text.
_SPELLED_RE = re.compile(r"\b([a-z0-9][a-z0-9._+-]*)\s+at\s+([a-z0-9-]+(?:\s+dot\s+[a-z0-9-]+)+)\b", re.I)
_TRAILING_DOT_RE = re.compile(r"(@[a-z0-9-]+(?:\.[a-z0-9-]+)*)\s+dot\s+([a-z]{2,})\b", re.I)
_SPELLED_STOP = {"are", "is", "am", "be", "we", "us", "me", "you", "them", "him", "her", "it", "look", "find",
                 "visit", "available", "located", "based", "here", "there", "online", "live", "now", "only", "just",
                 "also", "work", "works", "working", "meet", "see", "join", "apply", "hiring", "jobs", "careers",
                 "team", "people", "engineers", "roles", "built", "made", "home", "life", "fun", "fellow", "in", "on",
                 "up", "out", "log", "sign", "signup", "login", "download", "available", "listed", "featured"}

_PAGE_HINTS = (("contact", 5), ("team", 5), ("founder", 5), ("people", 4), ("about", 4), ("imprint", 4),
               ("impressum", 4), ("company", 3), ("career", 3), ("jobs", 3), ("join", 2), ("hiring", 2), ("press", 1))
_DEFAULT_PATHS = ("/about", "/team", "/contact", "/company", "/careers", "/jobs")
_CONTENT_SECTIONS = {"blog", "blogs", "news", "posts", "post", "articles", "article", "docs", "resources",
                     "changelog", "events", "case-studies", "customers", "guides", "learn", "help", "support", "tag",
                     "tags", "category", "author", "authors", "podcast", "videos"}
_SKIP_EXT = re.compile(r"\.(?:pdf|png|jpe?g|gif|svg|webp|ico|css|js|mjs|json|xml|zip|gz|mp4|webm|mov|mp3|woff2?|"
                       r"ttf|eot|txt|rss|atom|dmg|exe|apk)$", re.I)

_FOUNDER_RE = re.compile(r"\b(?:co[\s-]*)?founder\b|\bceo\b|\bcto\b|\bchief\s+(?:executive|technology)\s+officer\b",
                         re.I)
_NOT_FOUNDER_RE = re.compile(
    r"\bfounder(?:['’]?s)?\s*(?:office|associate|staff)\b|\b(?:ceo|cto)(?:['’]?s)?\s+office\b"
    r"|\b(?:co[\s-]*)?founder['’]s\b|\bfounders['’]|\b(?:ceo|cto)['’]s\b"     # possessives: "Founder's Office"
    r"|\boffice\s+of\s+(?:the\s+)?(?:co[\s-]*)?(?:ceo|cto|founders?)\b"
    r"|\b(?:to|for)\s+(?:the\s+)?(?:co[\s-]*)?(?:ceo|cto|founders?)\b"
    r"|\b(?:ex|former|formerly|previously|past)[\s-]+(?:co[\s-]*)?(?:founder|ceo|cto)s?\b"
    r"|\b(?:meet|our|their|his|her|with)\s+(?:the\s+)?(?:co[\s-]*)?(?:founders?|ceo|cto)\b", re.I)
# Search results that describe one person; anything else (news, company/team pages) is not parsed for names.
_PERSON_URL_RE = re.compile(r"^https?://([a-z]{1,3}\.)?(?:www\.)?(?:linkedin\.com/in/|crunchbase\.com/person/|"
                            r"wellfound\.com/u/|angel\.co/u/)", re.I)
_TITLE_SEP = re.compile(r"\s*\|\s*|\s+[-–—·•]\s+")
_NAME_TOKEN = re.compile(r"[^\W\d_]+(?:['’.-][^\W\d_]+)*\.?")
_NAME_PARTICLES = {"van", "von", "der", "den", "de", "da", "di", "du", "la", "le", "bin", "al", "el", "dos", "das"}
_NAME_STOP = {"founder", "cofounder", "co-founder", "founders", "ceo", "cto", "coo", "cfo", "cpo", "vp", "head", "lead",
              "engineer", "inc", "llc", "ltd", "pvt", "the", "and", "of", "for", "with", "at", "in", "on", "to",
              "our", "team", "company", "careers", "career", "jobs", "job", "hiring", "about", "news", "blog",
              "press", "post", "posts", "profile", "profiles", "linkedin", "crunchbase", "yc", "combinator",
              "startup", "startups", "official", "website", "home", "page", "meet", "raises", "raised", "funding",
              "series", "seed", "app", "labs", "technologies", "technology", "software", "group", "india",
              "private", "limited", "people", "employees", "overview", "contact", "email", "phone", "salary",
              "reviews", "wikipedia", "twitter", "facebook", "instagram", "youtube", "github", "medium", "ai", "ml",
              "hq", "io", "co", "corp", "video", "podcast", "interview", "story", "weekly", "daily", "report",
              "leadership", "board", "management", "executive", "executives", "directors", "advisors", "investors",
              "partners", "staff", "members", "committee", "office", "officers", "mission", "vision", "values",
              "culture", "history", "welcome", "introducing", "careers", "openings", "join", "us"}
_HONORIFICS = {"dr", "mr", "mrs", "ms", "miss", "prof", "er", "adv", "sir", "shri", "smt"}
_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "mba"}
_COMPANY_SUFFIXES = {"inc", "llc", "ltd", "limited", "pvt", "private", "corp", "corporation", "co", "company",
                     "technologies", "technology", "tech", "labs", "lab", "hq", "ai", "io", "app", "software",
                     "systems", "solutions", "group", "global", "india"}

Page = namedtuple("Page", "status url text content_type")


class _OutOfTime(Exception):
    """The caller's time budget is used up."""


# ---- plumbing: environment, HTTP with guards, pacing, caches ------------------------------------------------------
_env_lock = threading.Lock()
_env_ready = False
_tls = threading.local()
_pace_lock = threading.Lock()
_next_slot = {}
_cache_lock = threading.Lock()
_cache = {}
_algolia_lock = threading.Lock()
_algolia_state = {}
_engine_lock = threading.Lock()
_engine_block = {}


def _ensure_env():
    """setup_environment() injects truststore for the corporate TLS proxy; make sure it ran before any request."""
    global _env_ready
    if _env_ready:
        return
    with _env_lock:
        if not _env_ready:
            try:
                from .config import setup_environment
                setup_environment()
            except Exception as exc:  # the module stays usable on machines without the proxy setup
                log.debug("setup_environment failed: %s", exc)
            _env_ready = True


def _session():
    session = getattr(_tls, "session", None)
    if session is None:
        session = _tls.session = requests.Session()
        session.headers.update(BROWSER_HEADERS)
    return session


def _remaining(deadline):
    return float("inf") if deadline is None else deadline - time.monotonic()


def _is_linkedin(host):
    host = (host or "").lower().rstrip(".")
    return host in ("linkedin.com", "lnkd.in") or host.endswith(".linkedin.com")


def _pace(host, interval, jitter=0.0, deadline=None):
    """Serialise requests to one host: each caller reserves the next free slot after the previous request."""
    with _pace_lock:
        now = time.monotonic()
        slot = max(now, _next_slot.get(host, 0.0))
        if deadline is not None and slot > deadline - 1:
            raise _OutOfTime(host)
        _next_slot[host] = slot + interval + random.uniform(0, jitter)
    if slot > now:
        time.sleep(slot - now)


def _decode(body, content_type):
    match = re.search(r"charset=[\"']?([\w.:-]+)", content_type or "", re.I)
    if match:
        charset = match.group(1)
    else:
        meta = re.search(rb"<meta[^>]+charset=[\"']?([\w.:-]+)", body[:4096], re.I)
        charset = meta.group(1).decode("ascii", "ignore") if meta else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _request(method, url, *, deadline=None, pace=0.0, jitter=0.0, max_bytes=MAX_PAGE_BYTES, headers=None,
             params=None, data=None):
    """One HTTP exchange with this module's guards: redirects are followed by hand so linkedin.com is never
    requested, each request is bounded by TIMEOUT and the caller's deadline, and bodies are capped at max_bytes."""
    _ensure_env()
    session = _session()
    for _ in range(6):
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not host:
            raise ValueError(f"unsupported URL: {url!r}")
        if _is_linkedin(host):
            raise ValueError("linkedin.com is never fetched; LinkedIn data comes only from search results")
        if pace:
            _pace(host, pace, jitter, deadline)
        left = _remaining(deadline)
        if left < 1:
            raise _OutOfTime(url)
        timeout = min(TIMEOUT, left)
        response = session.request(method, url, headers=headers, params=params, data=data, stream=True,
                                   allow_redirects=False, timeout=(min(8.0, timeout), timeout))
        try:
            location = response.headers.get("Location")
            if response.status_code in (301, 302, 303, 307, 308) and location:
                url = urljoin(response.url, location)
                if response.status_code == 303 or (response.status_code in (301, 302) and method == "POST"):
                    method, data = "GET", None
                params = None
                continue
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                chunks.append(chunk)
                size += len(chunk)
                if size >= max_bytes or _remaining(deadline) <= 0:
                    break
            content_type = response.headers.get("Content-Type", "")
            return Page(response.status_code, response.url, _decode(b"".join(chunks), content_type), content_type)
        finally:
            response.close()
    raise requests.TooManyRedirects(f"too many redirects for {url}")


def _cached(bucket, key):
    with _cache_lock:
        hit = _cache.get((bucket, key))
    if hit and hit[0] > time.monotonic():
        return hit[1]
    return None


def _remember(bucket, key, value, ttl):
    with _cache_lock:
        if len(_cache) > 2000:
            _cache.clear()
        _cache[(bucket, key)] = (time.monotonic() + ttl, value)
    return value


# ---- text helpers ---------------------------------------------------------------------------------------------------
def _text(fragment):
    fragment = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", fragment or "", flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _fold(text):
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()


def _ascii(text):
    """'José García-López' -> 'josegarcialopez' (letters only, for email local parts)."""
    return re.sub(r"[^a-z]", "", _fold(text))


def _norm(text):
    """Lower-case words separated by single spaces, padded so ' word ' tests are word-boundary safe."""
    return " " + " ".join(re.findall(r"[a-z0-9]+", _fold(text))) + " "


def _attr(attrs, name):
    match = re.search(r"\b" + name + r"\s*=\s*([\"'])(.*?)\1", attrs or "", re.S | re.I)
    return html.unescape(match.group(2)).strip() if match else ""


def _abs_url(url):
    url = str(url or "").strip()
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if not re.match(r"https?://", url, re.I):
        return "https://" + url.lstrip("/")
    return url


# ---- domains --------------------------------------------------------------------------------------------------------
def domain_from_url(url):
    """Bare registrable domain: 'https://www.acme.co.in/about' -> 'acme.co.in', 'jane@mail.acme.io' -> 'acme.io'."""
    url = str(url or "").strip()
    if not url:
        return None
    if "@" in url and "://" not in url:
        url = url.rsplit("@", 1)[1]
    if not re.match(r"[a-z][a-z0-9+.-]*://", url, re.I):
        url = "http://" + url.lstrip("/")
    try:
        host = (urlparse(url).hostname or "").lower().strip(".")
    except ValueError:
        return None
    if "." not in host or re.fullmatch(r"[\d.]+", host) or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in (_MULTI_PART_SUFFIXES | _PLATFORM_SUFFIXES):
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _brand(domain):
    """'getacme.com' / 'acmehq.io' / 'acme.co.in' -> 'acme' (used only for emails found on the company's own pages)."""
    label = (domain or "").split(".")[0]
    label = re.sub(r"^(?:get|try|use|join|hey|hello|meet)(?=[a-z0-9]{3,})", "", label)
    label = re.sub(r"(?<=[a-z0-9]{3})(?:hq|app|inc|labs|ai|io|team|global|tech)$", "", label)
    return label if len(label) >= 3 else ""


def _domain_belongs(email_domain, company_domains):
    registrable = domain_from_url(email_domain)
    if not registrable or registrable in _FREE_MAIL or registrable in _JUNK_EMAIL_DOMAINS:
        return False
    if registrable in company_domains:
        return True
    brand = _brand(registrable)
    return bool(brand) and any(brand == _brand(domain) for domain in company_domains if domain)


# ---- email extraction -----------------------------------------------------------------------------------------------
def _cf_decode(hexstr):
    """Cloudflare email protection: first byte is the XOR key for the rest."""
    try:
        data = bytes.fromhex(hexstr)
        return bytes(byte ^ data[0] for byte in data[1:]).decode("utf-8")
    except (ValueError, IndexError, UnicodeDecodeError):
        return ""


def _normalize_email(candidate):
    email = str(candidate or "").strip().strip(".,;:()[]<>\"'").lower()
    if email.startswith("mailto:"):
        email = email[7:]
    if not _EMAIL_RE.fullmatch(email) or ".." in email:
        return None
    local, _, domain = email.partition("@")
    if domain.rsplit(".", 1)[-1] in _FILE_TLDS:                     # logo@2x.png, bundle@1.2.js
        return None
    if local in _JUNK_LOCALS or local.startswith(("noreply", "no-reply", "no_reply", "donotreply", "do-not-reply",
                                                  "mailer-daemon", "bounce")):
        return None
    if re.fullmatch(r"[0-9a-f]{16,}", local) or re.search(r"\d{7,}", local):   # sentry DSN keys, phone numbers
        return None
    registrable = domain_from_url(domain)
    if not registrable or registrable in _JUNK_EMAIL_DOMAINS:
        return None
    return email


def _deobfuscate(text):
    for pattern, replacement in _OBFUSCATIONS:
        text = pattern.sub(replacement, text)

    def spelled(match):
        if match.group(1).lower() in _SPELLED_STOP:
            return match.group(0)
        return match.group(1) + "@" + re.sub(r"\s+dot\s+", ".", match.group(2), flags=re.I)

    text = _SPELLED_RE.sub(spelled, text)
    for _ in range(3):  # "jane[at]acme dot co dot in"
        text, count = _TRAILING_DOT_RE.subn(r"\1.\2", text)
        if not count:
            break
    return text


def _extract_emails(raw):
    """[(email, method)] in page order; method is mailto | cloudflare | text | obfuscated. Junk is dropped."""
    if not raw:
        return []
    found = {}

    def add(candidate, method):
        email = _normalize_email(candidate)
        if email and (email not in found or _METHOD_RANK[method] < _METHOD_RANK[found[email]]):
            found[email] = method

    raw = raw.replace("\\u0040", "@").replace("\\u002e", ".").replace("\\u002E", ".")
    raw = re.sub(r"\bplaceholder\s*=\s*(?:\"[^\"]*\"|'[^']*')", " ", raw, flags=re.I)   # form hints, not contacts
    for match in _CFEMAIL_RE.finditer(raw):
        add(_cf_decode(match.group(1) or match.group(2)), "cloudflare")
    unescaped = html.unescape(raw)
    for match in _MAILTO_RE.finditer(unescaped):
        for part in re.split(r"[,;]", unquote(match.group(1))):
            add(part, "mailto")
    for match in _EMAIL_RE.finditer(unescaped):
        add(match.group(1), "text")
    plain = _deobfuscate(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", unescaped)))
    for match in _EMAIL_RE.finditer(plain):
        add(match.group(1), "obfuscated")
    for email in list(found):
        local, _, domain = email.partition("@")
        prefixed = re.fullmatch(r"\d{1,3}[-_.](.+)", local)
        if prefixed and f"{prefixed.group(1)}@{domain}" in found:
            del found[email]     # React/Next.js element keys such as "1-hello@acme.com"
    return list(found.items())


def _role_word(local):
    local = (local or "").lower()
    words = _ROLE_RANK.keys() | _NOT_FOR_OUTREACH
    compact = re.sub(r"[^a-z]", "", local)
    if local in words or compact in words:
        return local if local in words else compact
    for part in re.split(r"[._+-]", local):
        part = re.sub(r"\d", "", part)
        if part in words:
            return part
    return None


def _email_kind(email):
    return "role" if _role_word(email.split("@", 1)[0]) else "personal"


def _role_rank(email):
    """Lower is better for a job enquiry; None for inboxes that must not be used (privacy@, legal@, billing@...)."""
    word = _role_word(email.split("@", 1)[0])
    if word is None or word in _NOT_FOR_OUTREACH:
        return None
    return _ROLE_RANK.get(word)


# ---- YC directory (Algolia) and company pages -------------------------------------------------------------------------
def _decode_secured_key(key):
    """YC's key is an Algolia *secured* key: base64(hmac-hex + query string of the restrictions it enforces)."""
    try:
        raw = base64.b64decode(key + "=" * (-len(key) % 4)).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return {}
    if not re.match(r"[0-9a-f]{64}", raw):
        return {}
    return {name: values[0] for name, values in parse_qs(raw[64:]).items()}


def _parse_algolia_opts(text):
    """{'app', 'key', 'valid_until', 'indices'} from `window.AlgoliaOpts = {...}` (or appId/apiKey pairs in a bundle)."""
    text = text or ""
    opts = {}
    match = re.search(r"AlgoliaOpts\s*=\s*(\{.*?\})\s*;", text, re.S)
    if match:
        try:
            opts = json.loads(match.group(1))
        except ValueError:
            opts = {}
    app = opts.get("app") or opts.get("appId") or opts.get("applicationId")
    key = opts.get("key") or opts.get("apiKey") or opts.get("searchKey")
    if not (app and key) and "algolia" in text.lower():
        app_m = re.search(r"[\"']?(?:appId|applicationId|app)[\"']?\s*[:=]\s*[\"']([A-Z0-9]{8,12})[\"']", text)
        key_m = re.search(r"[\"']?(?:apiKey|searchKey|searchOnlyApiKey|key)[\"']?\s*[:=]\s*[\"']([A-Za-z0-9+/=]{24,})[\"']",
                          text)
        if app_m and key_m:
            app, key = app_m.group(1), key_m.group(1)
    if not (app and key):
        return None
    restrictions = _decode_secured_key(key)
    valid_until = opts.get("valid_until") or restrictions.get("validUntil")
    try:
        valid_until = int(valid_until) if valid_until else None
    except (TypeError, ValueError):
        valid_until = None
    indices = [name for name in (restrictions.get("restrictIndices") or "").split(",") if name]
    return {"app": app, "key": key, "valid_until": valid_until, "indices": indices}


def _algolia_from_scripts(page, limit=4):
    """Scan the page's own YC-hosted JS bundles for an app id / search key pair."""
    for src in re.findall(r"<script[^>]+src=\"([^\"]+)\"", page.text)[:limit]:
        url = urljoin(page.url, html.unescape(src))
        if domain_from_url(url) != "ycombinator.com":
            continue
        try:
            found = _parse_algolia_opts(_request("GET", url, pace=YC_PACE, max_bytes=3_000_000).text)
        except Exception as exc:
            log.debug("bundle %s unreadable: %s", url, exc)
            continue
        if found:
            return found
    return None


def _algolia_credentials(refresh=False):
    """Search credentials, discovered from YC pages and cached until shortly before the key's validUntil."""
    with _algolia_lock:
        creds = _algolia_state.get("creds")
        fresh = creds and (not creds["valid_until"] or creds["valid_until"] - time.time() > 300)
        if fresh and not refresh:
            return creds
        if not refresh and time.monotonic() - _algolia_state.get("failed_at", -1e9) < 300:
            return _algolia_state["fallback"]
        for url in ALGOLIA_DISCOVERY_PAGES:
            try:
                page = _request("GET", url, pace=YC_PACE)
            except Exception as exc:
                log.info("Algolia discovery: %s failed: %s", url, exc)
                continue
            found = _parse_algolia_opts(page.text) or _algolia_from_scripts(page)
            if found and found["app"]:
                found["source"] = url
                _algolia_state["creds"] = found
                return found
        log.warning("YC Algolia key discovery failed; using known app id/index without a key")
        fallback = {"app": KNOWN_ALGOLIA_APP, "key": None, "valid_until": None, "source": "fallback",
                    "indices": [KNOWN_ALGOLIA_INDEX, KNOWN_ALGOLIA_LAUNCH_INDEX]}
        _algolia_state.update(failed_at=time.monotonic(), fallback=fallback)
        return fallback


def _algolia_query(creds, index, body):
    app = creds["app"]
    headers = {"x-algolia-application-id": app, "x-algolia-api-key": creds["key"], "Accept": "application/json",
               "Content-Type": "application/json", "Referer": YC + "/companies", "Origin": YC}
    error = None
    for host in (f"{app.lower()}-dsn.algolia.net", f"{app.lower()}-1.algolianet.com", f"{app.lower()}-2.algolianet.com"):
        try:
            page = _request("POST", f"https://{host}/1/indexes/{quote(index)}/query", headers=headers,
                            data=json.dumps(body), max_bytes=40_000_000)
        except requests.RequestException as exc:
            error = exc
            continue
        if page.status in (401, 403):
            raise PermissionError(f"Algolia rejected the search key (HTTP {page.status})")
        if page.status >= 500:
            error = RuntimeError(f"Algolia HTTP {page.status}")
            continue
        if page.status != 200:
            raise RuntimeError(f"Algolia HTTP {page.status}: {page.text[:200]}")
        return json.loads(page.text)
    raise error or RuntimeError("Algolia unreachable")


def _algolia_search(body, newest_first=False):
    for attempt in range(2):
        creds = _algolia_credentials(refresh=attempt > 0)
        if not creds.get("key"):
            raise RuntimeError("no YC Algolia search key available")
        index = KNOWN_ALGOLIA_LAUNCH_INDEX if newest_first else KNOWN_ALGOLIA_INDEX
        allowed = creds.get("indices") or []
        if allowed and index not in allowed:
            index = next((name for name in allowed if ("Launch" in name) == newest_first), allowed[0])
        try:
            return _algolia_query(creds, index, body).get("hits") or []
        except PermissionError:
            if attempt:
                raise  # a freshly discovered key was rejected too
    return []


def _company_from_hit(hit):
    website = (hit.get("website") or "").strip()
    slug = hit.get("slug") or ""
    domain = domain_from_url(website)
    return {
        "name": (hit.get("name") or "").strip(), "slug": slug, "website": website,
        "domain": None if domain in _NOT_COMPANY_DOMAINS else domain,
        "one_liner": (hit.get("one_liner") or "").strip(), "long_description": (hit.get("long_description") or "").strip(),
        "batch": hit.get("batch") or "", "team_size": hit.get("team_size"), "regions": list(hit.get("regions") or []),
        "location": hit.get("all_locations") or "", "is_hiring": bool(hit.get("isHiring")),
        "industries": list(hit.get("industries") or []), "tags": list(hit.get("tags") or []),
        "status": hit.get("status") or "", "stage": hit.get("stage") or "",
        "yc_url": f"{YC}/companies/{slug}" if slug else "", "source": "algolia",
    }


def _parse_inertia(text):
    match = re.search(r"data-page=\"([^\"]+)\"", text or "")
    if not match:
        raise ValueError("no Inertia data-page payload (YC page layout changed?)")
    return (json.loads(html.unescape(match.group(1))) or {}).get("props") or {}


def _inertia_props(url, deadline=None):
    page = _request("GET", url, pace=YC_PACE, deadline=deadline)
    if page.status != 200:
        raise RuntimeError(f"HTTP {page.status} for {url}")
    return _parse_inertia(page.text)


def _yc_companies_from_jobs(limit, regions, query):
    """Degraded mode when Algolia is unusable: hiring companies from YC's software-engineer job listings."""
    pages = []
    for region in regions or ["India", "Remote"]:
        low = region.lower()
        key = "remote" if "remote" in low else "india" if low in ("india", "south asia") else None
        if key and key not in pages:
            pages.append(key)
    companies = {}
    for key in pages:
        try:
            props = _inertia_props(YC + YC_JOB_PAGES[key])
        except Exception as exc:
            log.warning("YC jobs page %s failed: %s", key, exc)
            continue
        for job in props.get("jobPostings") or []:
            slug = (job.get("companyUrl") or "").rstrip("/").rsplit("/", 1)[-1]
            if not slug:
                continue
            entry = companies.setdefault(slug, {
                "name": (job.get("companyName") or slug).strip(), "slug": slug, "website": "", "domain": None,
                "one_liner": (job.get("companyOneLiner") or "").strip(), "long_description": "",
                "batch": job.get("companyBatchName") or "", "team_size": None, "regions": [], "location": "",
                "is_hiring": True, "industries": [], "tags": [], "status": "", "stage": "",
                "yc_url": f"{YC}/companies/{slug}", "source": "yc_jobs_page"})
            label = "Remote" if key == "remote" else "India"
            if label not in entry["regions"]:
                entry["regions"].append(label)
            entry["location"] = entry["location"] or job.get("location") or ""
    items = list(companies.values())
    if query:
        needle = query.lower()
        items = [c for c in items if needle in c["name"].lower() or needle in c["one_liner"].lower()]
    return items[:limit]


def yc_companies(limit=200, hiring_only=True, regions=("India", "Remote"), query="", *, newest_first=False,
                 max_team_size=None):
    """YC companies from the public directory index (Algolia), filtered with facets.

    regions: any of YC's region facet values ("India", "Remote", "Fully Remote", "South Asia", ...), OR-ed together;
    empty/None disables the filter. newest_first uses YC's launch-date index; max_team_size adds a numeric filter.
    Falls back to the YC software-engineer job listings (fewer fields, no website) when Algolia is unusable.
    """
    limit = max(1, min(int(limit or 1), 1000))
    if isinstance(regions, str):
        regions = [regions]
    regions = [str(region).strip() for region in (regions or ()) if str(region).strip()]
    facet_filters = []
    if hiring_only:
        facet_filters.append("isHiring:true")
    if regions:
        facet_filters.append([f"regions:{region}" for region in regions])
    body = {"query": query or "", "hitsPerPage": limit, "page": 0, "facetFilters": facet_filters,
            "attributesToRetrieve": COMPANY_FIELDS, "attributesToHighlight": [], "attributesToSnippet": []}
    if max_team_size:
        body["numericFilters"] = [f"team_size<={int(max_team_size)}"]
    try:
        hits = _algolia_search(body, newest_first)
    except Exception as exc:
        log.warning("YC Algolia search failed (%s); falling back to YC job listings", exc)
        return _yc_companies_from_jobs(limit, regions, query)
    return [_company_from_hit(hit) for hit in hits[:limit]]


def _yc_slug(slug):
    slug = str(slug or "").strip()
    if "/companies/" in slug:
        slug = slug.split("/companies/", 1)[1]
    slug = slug.split("?")[0].split("#")[0].strip("/").split("/")[0]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", slug):
        raise ValueError(f"invalid YC company slug: {slug!r}")
    return slug.lower()


def _yc_company(slug, deadline=None):
    slug = _yc_slug(slug)
    company = _cached("yc", slug)
    if company is None:
        company = _inertia_props(f"{YC}/companies/{slug}", deadline).get("company") or {}
        if not company:
            raise ValueError(f"YC page for {slug!r} has no company data")
        _remember("yc", slug, company, 3600)
    return company


def _clean_name(name):
    name = html.unescape(str(name or ""))
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", name)          # (she/her), [YC W21]
    name = name.split(",")[0].split("|")[0]                      # "Jane Doe, PhD"
    name = re.sub(r"[^\w\s.'’-]|_|\d", " ", name)               # emoji, symbols
    tokens = name.split()
    while len(tokens) > 1 and tokens[-1].strip(".").lower() in _NAME_SUFFIXES:
        tokens.pop()
    return " ".join(tokens).strip(" .-'’")


def _split_name(name):
    tokens = _clean_name(name).split()
    while len(tokens) > 1 and tokens[0].strip(".").lower() in _HONORIFICS:
        tokens.pop(0)
    real = [token for token in tokens if len(token.strip(".")) > 1]   # skip initials such as "K." in "K. Ramesh"
    if not real:
        return (tokens[0].strip(".") if tokens else ""), ""
    return real[0], (real[-1] if len(real) > 1 else "")


def _yc_founder_list(company):
    founders = []
    for item in company.get("founders") or []:
        name = _clean_name(item.get("full_name"))
        if not name:
            continue
        first, last = _split_name(name)
        founders.append({
            "name": name, "first_name": first, "last_name": last, "title": (item.get("title") or "").strip(),
            "linkedin": _linkedin_profile(item.get("linkedin_url")) or _abs_url(item.get("linkedin_url")),
            "twitter": _abs_url(item.get("twitter_url")),
            "bio": re.sub(r"\s+", " ", item.get("founder_bio") or "").strip(),
            "active": item.get("is_active") is not False, "source": "yc"})
    return founders


def yc_founders(slug):
    """Founders listed on ycombinator.com/companies/<slug> (empty list if the page can't be read)."""
    try:
        company = _yc_company(slug)
    except Exception as exc:
        log.warning("YC founders for %r unavailable: %s", slug, exc)
        return []
    return _yc_founder_list(company)


# ---- company website --------------------------------------------------------------------------------------------------
def _page_key(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return host, parsed.path.rstrip("/").lower(), parsed.query


def _is_html(page):
    ctype = (page.content_type or "").lower()
    return "html" in ctype or "xml" in ctype or (not ctype and "<html" in page.text[:2000].lower())


def _candidate_pages(home, allowed):
    """Likely contact pages: homepage links that look like about/team/contact/careers, then common default paths."""
    scored = []
    links = re.findall(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", home.text, re.I | re.S)
    for index, (href, label) in enumerate(links):
        href = html.unescape(href).strip()
        if not href or href.startswith("#") or re.match(r"(?:mailto|tel|javascript|data):", href, re.I):
            continue
        url = urljoin(home.url, href).split("#")[0]
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or _SKIP_EXT.search(parsed.path):
            continue
        if domain_from_url(url) not in allowed or _is_linkedin(parsed.hostname):
            continue
        segments = [segment for segment in parsed.path.lower().split("/") if segment]
        if len(segments) > 2 or (segments and segments[0] in _CONTENT_SECTIONS):
            continue
        text = _text(label).lower()
        score = 0
        for word, weight in _PAGE_HINTS:
            if any(word in segment for segment in segments) or (len(text) <= 30 and word in text):
                score = max(score, weight)
        if score:
            scored.append((-score, index, url))
    parsed_home = urlparse(home.url)
    root = f"{parsed_home.scheme}://{parsed_home.netloc}"
    return [url for _, _, url in sorted(scored)] + [root + path for path in _DEFAULT_PATHS]


def _fetch_homepage(start, base, deadline, stats):
    candidates = ([start] if start else []) + [f"https://{base}/", f"https://www.{base}/", f"http://{base}/"]
    tried = set()
    for url in candidates:
        parsed = urlparse(url)
        key = (parsed.scheme, (parsed.hostname or "").lower(), parsed.path.rstrip("/"))
        if key in tried:
            continue
        tried.add(key)
        try:
            page = _request("GET", url, deadline=deadline, pace=SITE_PACE, jitter=0.4)
        except _OutOfTime:
            return None
        except Exception as exc:
            stats["errors"].append(f"{url}: {type(exc).__name__}")
            continue
        stats["pages"] += 1
        if page.status < 400 and _is_html(page):
            return page
        stats["errors"].append(f"{url}: HTTP {page.status}")
    return None


def _collect_emails(page, allowed, found):
    for email, method in _extract_emails(page.text):
        if email not in found and _domain_belongs(email.split("@", 1)[1], allowed):
            found[email] = {"email": email, "source_url": page.url, "kind": _email_kind(email), "method": method}


def _site_emails(domain, max_pages, deadline, stats):
    stats.update(pages=0, errors=[], home=None)
    value = str(domain or "").strip()
    base = domain_from_url(value)
    if not base or base in _NOT_COMPANY_DOMAINS:
        stats["errors"].append(f"not a company domain: {value!r}")
        return []
    start = value if re.match(r"https?://", value, re.I) else None
    max_pages = max(1, int(max_pages or 1))
    cached = _cached("site", (start or base, max_pages))
    if cached is not None:
        stats.update(cached[1])
        return [dict(item) for item in cached[0]]
    allowed = {base}
    found = {}
    home = _fetch_homepage(start, base, deadline, stats)
    if home is None:
        return []
    if domain_from_url(home.url) in _NOT_COMPANY_DOMAINS:
        stats["errors"].append(f"homepage redirects to {home.url} (parked domain or profile page)")
        return []
    stats["home"] = home.url
    allowed.add(domain_from_url(home.url) or base)            # e.g. acme.io redirecting to acme.ai
    seen = {_page_key(home.url)}
    _collect_emails(home, allowed, found)
    fetched = 1
    for url in _candidate_pages(home, allowed):
        if fetched >= max_pages or _remaining(deadline) < 2:
            break
        if _page_key(url) in seen:
            continue
        seen.add(_page_key(url))
        fetched += 1
        try:
            page = _request("GET", url, deadline=deadline, pace=SITE_PACE, jitter=0.4)
        except _OutOfTime:
            break
        except Exception as exc:
            stats["errors"].append(f"{url}: {type(exc).__name__}")
            continue
        stats["pages"] += 1
        if page.status >= 400 or not _is_html(page) or domain_from_url(page.url) not in allowed:
            continue
        seen.add(_page_key(page.url))
        _collect_emails(page, allowed, found)
    results = list(found.values())
    _remember("site", (start or base, max_pages), (results, {"pages": stats["pages"], "home": stats["home"]}), 3600)
    return [dict(item) for item in results]


def site_emails(domain, max_pages=6, *, deadline=None):
    """Emails published on the company's own site: [{email, source_url, kind: 'personal'|'role', method}].

    domain may be a bare domain ('acme.com') or a URL to start from. Fetches the homepage plus up to max_pages-1 likely
    pages (about/team/contact/company/careers/jobs links, then default paths), sequentially and politely. Only
    addresses on the company's own domain are kept; placeholders, no-reply, tracking keys and image names are dropped.
    """
    if deadline is None:
        deadline = time.monotonic() + CONTACT_BUDGET
    return _site_emails(domain, max_pages, deadline, {})


# ---- web search -------------------------------------------------------------------------------------------------------
def _ddg_url(href):
    href = html.unescape(href or "").strip()
    if href.startswith("//"):
        href = "https:" + href
    elif href.startswith("/"):
        href = "https://duckduckgo.com" + href
    parsed = urlparse(href)
    if (parsed.hostname or "").endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
        return parse_qs(parsed.query).get("uddg", [""])[0] or None
    return href or None


def _bing_url(href):
    href = html.unescape(href or "").strip()
    parsed = urlparse(href)
    if (parsed.hostname or "").endswith("bing.com") and parsed.path.startswith("/ck/a"):
        target = parse_qs(parsed.query).get("u", [""])[0]
        if target.startswith("a1"):
            encoded = target[2:] + "=" * (-len(target[2:]) % 4)
            try:
                return base64.urlsafe_b64decode(encoded).decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                return href
    return href or None


def _yahoo_url(href):
    href = html.unescape(href or "").strip()
    match = re.search(r"/RU=([^/]+)/R[KS]=", href)
    return unquote(match.group(1)) if match else (href or None)


def _parse_ddg(text):
    results = []
    anchors = list(re.finditer(r"<a\b([^>]*\bclass=\"[^\"]*\bresult__a\b[^\"]*\"[^>]*)>(.*?)</a>", text or "",
                               re.S | re.I))
    for index, match in enumerate(anchors):
        block_start = text.rfind("<div class=\"result", 0, match.start())
        if "result--ad" in text[max(block_start, 0):match.start()]:
            continue
        url = _ddg_url(_attr(match.group(1), "href"))
        if not url or "duckduckgo.com/y.js" in url:
            continue
        end = anchors[index + 1].start() if index + 1 < len(anchors) else len(text)
        snippet = re.search(r"class=\"[^\"]*\bresult__snippet\b[^\"]*\"[^>]*>(.*?)</(?:a|div|td)>",
                            text[match.end():end], re.S | re.I)
        results.append({"title": _text(match.group(2)), "url": url, "snippet": _text(snippet.group(1)) if snippet else ""})
    return results


def _parse_bing(text):
    results = []
    for chunk in re.split(r"<li\b[^>]*\bclass=\"b_algo\b[^\"]*\"", text or "")[1:]:
        heading = re.search(r"<h2\b[^>]*>(.*?)</h2>", chunk, re.S | re.I)
        anchor = heading and re.search(r"<a\b([^>]*)>(.*?)</a>", heading.group(1), re.S | re.I)
        if not anchor:
            continue
        url = _bing_url(_attr(anchor.group(1), "href"))
        snippet = (re.search(r"<p\b[^>]*class=\"[^\"]*b_lineclamp[^\"]*\"[^>]*>(.*?)</p>", chunk, re.S | re.I)
                   or re.search(r"class=\"[^\"]*b_caption[^\"]*\"[^>]*>.*?<p\b[^>]*>(.*?)</p>", chunk, re.S | re.I)
                   or re.search(r"<p\b[^>]*>(.*?)</p>", chunk, re.S | re.I))
        if url:
            results.append({"title": _text(anchor.group(2)), "url": url,
                            "snippet": _text(snippet.group(1)) if snippet else ""})
    return results


def _parse_yahoo(text):
    results = []
    for chunk in re.split(r"<div\b[^>]*\bclass=\"(?:[^\"]*\s)?algo(?:\s[^\"]*)?\"", text or "")[1:]:
        anchor = re.search(r"<a\b([^>]*\bhref=\"[^\"]+\"[^>]*)>(.*?)</a>", chunk, re.S | re.I)
        if not anchor:
            continue
        url = _yahoo_url(_attr(anchor.group(1), "href"))
        if not url or re.search(r"bing\.com/aclick|/cbclk|doubleclick", url):
            continue
        heading = re.search(r"<h3\b[^>]*>(.*?)</h3>", chunk, re.S | re.I)
        snippet = re.search(r"class=\"[^\"]*\bcompText\b[^\"]*\"[^>]*>(.*?)</div>", chunk, re.S | re.I)
        results.append({"title": _text(heading.group(1) if heading else anchor.group(2)), "url": url,
                        "snippet": _text(snippet.group(1)) if snippet else ""})
    return results


def _ddg_challenged(page):
    low = page.text.lower()
    return page.status == 202 or "anomaly-modal" in low or "challenge-form" in low or "bots use duckduckgo" in low


def _search_duckduckgo(query, max_results, deadline):
    page = _request("POST", "https://html.duckduckgo.com/html/", data={"q": query, "kl": "wt-wt"},
                    headers={"Referer": "https://html.duckduckgo.com/", "Origin": "https://html.duckduckgo.com"},
                    deadline=deadline, pace=SEARCH_PACE, jitter=1.0)
    if page.status == 405:
        page = _request("GET", "https://html.duckduckgo.com/html/", params={"q": query}, deadline=deadline,
                        pace=SEARCH_PACE, jitter=1.0)
    if _ddg_challenged(page):
        return [], "blocked (CAPTCHA/anomaly page)"
    if page.status in (403, 418, 429):
        return [], f"blocked (HTTP {page.status})"
    if page.status != 200:
        raise RuntimeError(f"HTTP {page.status}")
    return _parse_ddg(page.text), None


def _search_bing(query, max_results, deadline):
    params = {"q": query, "setlang": "en"}
    if max_results > 10:
        params["count"] = min(max_results, 50)
    page = _request("GET", "https://www.bing.com/search", params=params, deadline=deadline, pace=SEARCH_PACE,
                    jitter=1.0)
    low = page.text.lower()
    if page.status in (403, 429) or "turing/captcha" in low or "b_captcha" in low:
        return [], f"blocked (HTTP {page.status} / CAPTCHA)"
    if page.status != 200:
        raise RuntimeError(f"HTTP {page.status}")
    return _parse_bing(page.text), None


def _search_yahoo(query, max_results, deadline):
    page = _request("GET", "https://search.yahoo.com/search", params={"p": query, "ei": "UTF-8"}, deadline=deadline,
                    pace=SEARCH_PACE, jitter=1.0)
    if page.status in (403, 429, 999):
        return [], f"blocked (HTTP {page.status})"
    if page.status != 200:
        raise RuntimeError(f"HTTP {page.status}")
    return _parse_yahoo(page.text), None


_ENGINES = {"duckduckgo": _search_duckduckgo, "bing": _search_bing, "yahoo": _search_yahoo}


def _off_topic(results, query):
    """True when no result mentions any query term: Bing serves such decoy pages to clients it flags as bots."""
    phrases = re.findall(r"\"([^\"]+)\"", query)
    words = [word for word in re.sub(r"\"[^\"]*\"", " ", query).split() if ":" not in word]
    terms = {_norm(term).strip() for term in phrases + words}
    terms = {term for term in terms if len(term.replace(" ", "")) >= 3 and term not in ("the", "and", "for", "with")}
    if len(results) < 3 or not terms:
        return False
    for result in results:
        blob = _norm(" ".join((result.get("title", ""), result.get("snippet", ""), unquote(result.get("url", "")))))
        if any(f" {term} " in blob for term in terms):
            return False
    return True


def _search(query, max_results=10, deadline=None):
    """(results, info) where info = {'engine': used engine or None, 'attempts': [human-readable notes]}."""
    query = re.sub(r"\s+", " ", str(query or "")).strip()
    max_results = max(1, min(int(max_results or 10), 50))
    info = {"engine": None, "attempts": []}
    if not query:
        return [], info
    cached = _cached("search", (query, max_results))
    if cached is not None:
        info["engine"] = "cache"
        return [dict(item) for item in cached], info
    for engine in SEARCH_ENGINES:
        with _engine_lock:
            until, reason = _engine_block.get(engine, (0.0, ""))
        if until > time.monotonic():
            info["attempts"].append(f"{engine}: skipped ({reason}; cooling down)")
            continue
        if _remaining(deadline) < 3:
            info["attempts"].append(f"{engine}: skipped (time budget)")
            break
        try:
            results, blocked = _ENGINES[engine](query, max_results, deadline)
        except _OutOfTime:
            info["attempts"].append(f"{engine}: skipped (time budget)")
            break
        except Exception as exc:
            info["attempts"].append(f"{engine}: error ({type(exc).__name__}: {str(exc)[:80]})")
            continue
        if not blocked and _off_topic(results, query):
            blocked = "served unrelated decoy results"
        if blocked:
            with _engine_lock:
                _engine_block[engine] = (time.monotonic() + SEARCH_COOLDOWN, blocked)
            info["attempts"].append(f"{engine}: {blocked}")
            continue
        if not results:
            info["attempts"].append(f"{engine}: no results")
            continue
        results = [dict(result, engine=engine) for result in results[:max_results]]
        info["engine"] = engine
        _remember("search", (query, max_results), results, 3600)
        return [dict(item) for item in results], info
    return [], info


def web_search(query, max_results=10):
    """[{title, url, snippet, engine}] from DuckDuckGo's HTML endpoint, falling back to Bing then Yahoo when an engine
    errors, returns nothing, shows a CAPTCHA or serves decoy results (blocked engines cool down for SEARCH_COOLDOWN s).
    Requests are paced (>= 2 s per engine) and results cached in-process for an hour."""
    return _search(query, max_results)[0]


# ---- founders from search results ---------------------------------------------------------------------------------
def _linkedin_profile(url):
    """Canonical https://www.linkedin.com/in/<slug> for profile URLs only (posts, companies, jobs -> None)."""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return None
    if not _is_linkedin(parsed.hostname) or (parsed.hostname or "").lower() == "lnkd.in":
        return None
    match = re.match(r"/in/([^/?#]+)", parsed.path)
    return f"https://www.linkedin.com/in/{match.group(1)}" if match else None


def _company_names(company, domain=None):
    """Normalised ways a result may name the company: 'Shape (ShapeScale), Inc.' -> shape, shapescale, ..."""
    raw = str(company or "")
    names = set()
    for variant in [raw, re.sub(r"\([^)]*\)", " ", raw)] + re.findall(r"\(([^)]*)\)", raw):
        words = _norm(variant).split()
        if words:
            names.add(" ".join(words))
        while len(words) > 1 and words[-1] in _COMPANY_SUFFIXES:
            words = words[:-1]
        names.add(" ".join(words))
    if domain:
        names.add(_norm(domain_from_url(domain) or domain).strip())
    return {name for name in names if len(name.replace(" ", "")) >= 2}


def _query_name(company):
    """('Shape', 'ShapeScale') for 'Shape (ShapeScale)'; legal suffixes are dropped: 'Vernius Systems, Inc.'."""
    extra = " ".join(part.strip() for part in re.findall(r"\(([^)]*)\)", company or "") if part.strip())
    name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", company or "")).strip()
    name = re.sub(r"[,\s]+(?:inc|llc|ltd|limited|corp|corporation|gmbh|pvt\.?\s*ltd|private\s+limited)\.?$", "", name,
                  flags=re.I).strip(" ,")
    return (name or (company or "").strip()), extra


def _mentions_company(text, company, domain=None):
    blob = _norm(text)
    compact = blob.replace(" ", "")
    for name in _company_names(company, domain):
        if f" {name} " in blob:
            return True
        squeezed = name.replace(" ", "")
        if len(squeezed) >= 5 and squeezed in compact:    # "Cal.com" vs "Calcom", "Acme AI" vs "AcmeAI"
            return True
    return False


def _founderish(text):
    return bool(text) and bool(_FOUNDER_RE.search(_NOT_FOUNDER_RE.sub(" ", text)))


def _valid_person_name(name, company=""):
    tokens = name.split()
    if not 2 <= len(tokens) <= 4 or len(name) > 40:
        return False
    company_words = {word for word in _norm(company).split() if len(word) >= 3}
    for position, token in enumerate(tokens):
        low = token.lower().strip(".")
        if position and low in _NAME_PARTICLES:
            continue
        if not _NAME_TOKEN.fullmatch(token) or not token[0].isupper():
            return False
        if low in _NAME_STOP or low.endswith(("'s", "’s")) or _fold(low) in company_words:
            return False
    return True


def _trim_title(segment):
    segment = re.sub(r"^(?:title|headline|experience)\s*:\s*", "", segment.strip(" -–—|·,."), flags=re.I)
    return segment if len(segment) <= 100 else segment[:97].rsplit(" ", 1)[0] + "..."


def _names_other_company(role, company, domain=None):
    """'Founder at OtherCo' for a search about Acme -> True; 'Co-founder' or 'CEO at Acme' -> False."""
    return not _mentions_company(role, company, domain) and bool(re.search(r"(?:\b(?:at|of)\s+|@\s*)[A-Z]", role))


def _founder_title_from_snippet(snippet, company, domain=None):
    """'Co-Founder & CTO at Acme · Experience: Acme · ...' -> 'Co-Founder & CTO at Acme'. Only short headline-like
    segments count: sentences in posts ('Meet Acme CEO Jane Doe at ...') usually describe someone else."""
    segments = [s.strip() for s in re.split(r"\s*[·|•]\s*|(?<=[.!?])\s+", snippet or "") if s.strip()]
    for segment in segments:
        segment = re.sub(r"\s+", " ", re.sub(r"[^\w\s&@.,'’()/+:#-]", " ", segment)).strip()
        keyword = _FOUNDER_RE.search(_NOT_FOUNDER_RE.sub(lambda m: " " * len(m.group(0)), segment))
        if not keyword or keyword.start() > 40 or len(segment) > 70 or _names_other_company(segment, company, domain):
            continue
        if _mentions_company(segment, company, domain) or _mentions_company(snippet, company, domain):
            return _trim_title(segment)
    return ""


def _person_from_result(result, company, domain=None):
    """Parse a result like 'Jane Doe - Co-Founder & CTO - Acme | LinkedIn' into a founder dict, or None."""
    url = result.get("url") or ""
    if not _PERSON_URL_RE.match(url):
        return None
    title = _text(result.get("title") or "")
    snippet = _text(result.get("snippet") or "")
    if re.search(r"\bon LinkedIn\s*:", title, re.I):        # a post, not a profile
        return None
    head = re.sub(r"\s*(?:\.\.\.|…)\s*$", "", title)
    head = re.sub(r"\s*(?:[-–—|·:]\s*)?LinkedIn\s*$", "", head, flags=re.I).strip()
    parts = [part.strip() for part in _TITLE_SEP.split(head) if part.strip()]
    if len(parts) == 1 and "," in parts[0]:
        parts = [part.strip() for part in parts[0].split(",", 1)]
    if not parts:
        return None
    name = _clean_name(parts[0])
    if not _valid_person_name(name, company):
        return None
    rest = parts[1:]
    role, org = "", ""
    if len(rest) >= 2:
        role, org = rest[0], " ".join(rest[1:])
    elif rest:
        role, org = (rest[0], "") if _founderish(rest[0]) else ("", rest[0])
    role_in_title = _founderish(role)
    if not role_in_title:
        role = _founder_title_from_snippet(snippet, company, domain) or (org if _founderish(org) else "")
    if not _founderish(role) or _names_other_company(role, company, domain):
        return None
    if not _mentions_company(f"{title} {snippet}", company, domain):
        return None
    if role_in_title and org and not _mentions_company(org, company, domain) \
            and not _mentions_company(role, company, domain):
        return None   # "Name - Founder - OtherCo": the title names a different company
    first, last = _split_name(name)
    return {"name": name, "first_name": first, "last_name": last, "title": _trim_title(role),
            "linkedin": _linkedin_profile(url), "source": "search", "url": url}


def _linkedin_slug(url):
    match = re.search(r"/in/([^/?#]+)", str(url or ""))
    return unquote(match.group(1)).lower() if match else ""


def _same_person(a, b):
    slug_a, slug_b = _linkedin_slug(a.get("linkedin")), _linkedin_slug(b.get("linkedin"))
    if slug_a and slug_a == slug_b:
        return True
    first_a, first_b = _ascii(a.get("first_name")), _ascii(b.get("first_name"))
    if not first_a or first_a != first_b:
        return False
    last_a, last_b = _ascii(a.get("last_name")), _ascii(b.get("last_name"))
    if last_a == last_b:
        return True
    return bool(last_a and last_b) and last_a[0] == last_b[0] and min(len(last_a), len(last_b)) == 1


def _merge_people(primary, extra):
    merged = [dict(person) for person in primary]
    for person in extra:
        match = next((existing for existing in merged if _same_person(existing, person)), None)
        if match is None:
            merged.append(dict(person))
            continue
        for field in ("linkedin", "title", "url"):
            if not match.get(field) and person.get(field):
                match[field] = person[field]
        sources = [s for s in (match.get("source") or "").split("+") if s]
        if person.get("source") and person["source"] not in sources:
            match["source"] = "+".join(sources + [person["source"]])
    return merged


def _founders_by_search(company, domain=None, max_results=10, deadline=None, query_count=2):
    company = (company or "").strip()
    people, notes = [], []
    if not company:
        return people, notes
    host = domain_from_url(domain) if domain else None
    name, extra = _query_name(company)
    queries = [re.sub(r"\s+", " ", f'"{name}" {extra} {words}').strip()
               for words in ("founder linkedin", "co-founder CEO CTO")][:max(1, query_count)]
    for query in queries:
        if _remaining(deadline) < 4:
            notes.append(f"search {query!r}: skipped (time budget)")
            break
        results, info = _search(query, max_results, deadline)
        found = [p for p in (_person_from_result(r, company, host) for r in results) if p]
        people = _merge_people(people, found)
        via = f"via {info['engine']}" if info["engine"] else "no engine available"
        tried = f" [{'; '.join(info['attempts'])}]" if info["attempts"] else ""
        notes.append(f"search {query!r}: {len(results)} results {via}, {len(found)} founder match(es){tried}")
    return people, notes


def find_founders_by_search(company, domain=None, max_results=10):
    """Founders/CEOs/CTOs of `company` parsed from web-search listings of person profiles (linkedin.com/in, Crunchbase
    person, Wellfound/AngelList user pages; the pages themselves are never fetched):
    [{name, first_name, last_name, title, linkedin (linkedin.com/in/... only, else None), source: 'search', url}].
    Only people whose title mentions founder/co-founder/CEO/CTO and whose result mentions the company are kept;
    same-name companies can still slip through, so treat these as leads to review."""
    return _founders_by_search(company, domain, max_results)[0]


def _domain_by_search(company, deadline):
    target = _ascii(company)
    if len(target) < 3:
        return None
    results, _ = _search(f'"{company}" official website', 10, deadline)
    for result in results:
        host = domain_from_url(result.get("url"))
        if not host or host in _NOT_COMPANY_DOMAINS:
            continue
        label = host.split(".")[0]
        if target in (label, _brand(host)) or (label.startswith(target) and len(label) - len(target) <= 4):
            return host
    return None


# ---- DNS and email patterns ---------------------------------------------------------------------------------------
def _mx_verdict(data):
    """True/False from a DNS-over-HTTPS JSON answer, None when the resolver could not decide."""
    status = data.get("Status")
    if status == 3:                       # NXDOMAIN
        return False
    if status != 0:
        return None
    hosts = [str(answer.get("data", "")).split()[-1].rstrip(".")
             for answer in data.get("Answer") or [] if answer.get("type") == 15 and str(answer.get("data", "")).split()]
    return any(hosts)                     # a null MX ("0 .") leaves only empty hosts


def mx_ok(domain):
    """Whether the domain publishes usable MX records (DNS-over-HTTPS: dns.google, then Cloudflare). Cached."""
    host = domain_from_url(domain)
    if not host:
        return False
    cached = _cached("mx", host)
    if cached is not None:
        return cached
    resolvers = (("https://dns.google/resolve", None),
                 ("https://cloudflare-dns.com/dns-query", {"accept": "application/dns-json"}))
    for url, headers in resolvers:
        try:
            page = _request("GET", url, params={"name": host, "type": "MX"}, headers=headers, max_bytes=200_000)
            verdict = _mx_verdict(json.loads(page.text))
        except Exception as exc:
            log.debug("DoH %s failed for %s: %s", url, host, exc)
            continue
        if verdict is not None:
            return _remember("mx", host, verdict, 6 * 3600)
    return False


def _local_for(pattern, first, last):
    if not first:
        return None
    if pattern == "first":
        return first if len(first) >= 2 else None
    if not last:
        return None
    return {"first.last": f"{first}.{last}", "firstlast": first + last, "flast": first[0] + last,
            "f.last": f"{first[0]}.{last}", "first_last": f"{first}_{last}"}.get(pattern)


def guess_emails(first, last, domain):
    """Common address patterns (first@, first.last@, firstlast@, flast@, f.last@, first_last@), most likely first.
    Pure string work - callers must only use these when guessing is explicitly allowed, and label them 'guessed'."""
    host = domain_from_url(domain)
    first, last = _ascii(first), _ascii(last)
    if not host or not first:
        return []
    guesses = []
    for pattern in GUESS_PATTERNS:
        local = _local_for(pattern, first, last)
        if local and f"{local}@{host}" not in guesses:
            guesses.append(f"{local}@{host}")
    return guesses


def _pattern_of(local, first, last):
    first, last = _ascii(first), _ascii(last)
    return next((p for p in GUESS_PATTERNS if _local_for(p, first, last) == (local or "").lower()), None)


def _email_match_score(local, first, last):
    """How clearly an address local part belongs to a person (0 = not at all, 5 = first.last-style)."""
    first, last = _ascii(first), _ascii(last)
    if not first:
        return 0
    letters = re.sub(r"[^a-z]", "", (local or "").lower())
    parts = [p for p in (re.sub(r"[^a-z]", "", piece) for piece in re.split(r"[._+-]", (local or "").lower())) if p]
    if last:
        if letters in (first + last, last + first):
            return 5
        if len(last) >= 2 and letters in (first[0] + last, first + last[0]):
            return 4
        if first in parts and last in parts:
            return 4
    if len(first) >= 2 and letters == first:
        return 4
    if last and len(last) >= 3 and letters == last + first[0]:
        return 3
    if last and len(last) >= 3 and letters == last:
        return 2
    if last and letters == first[0] + last[0]:
        return 2
    if len(first) >= 3 and parts and parts[0] == first:
        return 2
    return 0


def _match_founder_emails(founders, emails):
    """{founder index: (email record, score)} for personal addresses that clearly belong to exactly one founder."""
    best = {}
    for record in emails:
        local = record["email"].split("@", 1)[0]
        scores = sorted(((_email_match_score(local, f.get("first_name"), f.get("last_name")), i)
                         for i, f in enumerate(founders)), reverse=True)
        if not scores or scores[0][0] < 2 or (len(scores) > 1 and scores[1][0] == scores[0][0]):
            continue
        score, index = scores[0]
        if index not in best or score > best[index][1]:
            best[index] = (record, score)
    return best


# ---- orchestration --------------------------------------------------------------------------------------------------
def find_contacts(company, domain=None, yc_slug=None, allow_guess=False):
    """Founders and contact emails for one company, within ~CONTACT_BUDGET seconds. Never sends or stores anything.

    Returns {company, domain, website, founders, possible_founders, role_emails, other_emails, notes, elapsed_s}.
    Each person has name, first_name, last_name, title, linkedin, twitter, bio, source ('yc', 'search' or
    'yc+search') and the best email: email / email_confidence / email_source, where confidence is
      'verified_site' - the address appears on the company's own site and matches the person's name,
      'role_inbox'    - no personal address; best role inbox on the site (founders@, careers@, hello@ ...),
      'guessed'       - pattern guess, only with allow_guess=True and when the domain has MX records,
    plus email_candidates listing every option in that order of preference. When YC lists the founders, search-only
    people go to possible_founders (unverified leads: often a different company with the same name).
    """
    started = time.monotonic()
    deadline = started + CONTACT_BUDGET
    company = (company or "").strip()
    notes, founders, possible, website = [], [], [], None

    if yc_slug:
        try:
            yc = _yc_company(yc_slug, deadline)
            company = company or (yc.get("name") or "").strip()
            website = (yc.get("website") or "").strip() or None
            listed = _yc_founder_list(yc)
            founders = [f for f in listed if f["active"]]
            skipped = len(listed) - len(founders)
            notes.append(f"YC: {len(listed)} founder(s) listed" + (f", {skipped} inactive skipped" if skipped else ""))
        except Exception as exc:
            notes.append(f"YC page unavailable for {yc_slug!r}: {exc}")

    if domain and re.match(r"https?://", str(domain), re.I):
        website = str(domain).strip()
    host = domain_from_url(domain) if domain else domain_from_url(website)
    if host in _NOT_COMPANY_DOMAINS:
        notes.append(f"{website or host} is a profile/listing site, not the company's domain; site steps skipped")
        host = None
    if host and domain_from_url(website) != host:
        website = f"https://{host}"

    if company and _remaining(deadline) > 8:
        search_deadline = max(time.monotonic() + 5, min(deadline - 15, time.monotonic() + SEARCH_BUDGET))
        people, search_notes = _founders_by_search(company, host, 10, search_deadline, 1 if founders else 2)
        notes.extend(search_notes)
        if founders:
            possible = [p for p in people if not any(_same_person(f, p) for f in founders)]
            people = [p for p in people if p not in possible]
            if possible:
                notes.append(f"{len(possible)} search-only founder match(es) kept in possible_founders: YC lists the "
                             "founders, so these are unverified (often a same-name company)")
        founders = _merge_people(founders, people)

    if not host and company and _remaining(deadline) > 15:
        host = _domain_by_search(company, min(deadline, time.monotonic() + 10))
        if host:
            website = f"https://{host}"
            notes.append(f"domain {host} inferred from web search - verify before emailing")
        else:
            notes.append("no company domain known; website/email steps skipped")

    emails = []
    if host and _remaining(deadline) > 3:
        stats = {}
        try:
            emails = _site_emails(website or host, 6, deadline, stats)
        except Exception as exc:
            notes.append(f"site crawl failed: {type(exc).__name__}: {exc}")
        else:
            if stats.get("home"):
                notes.append(f"site: {stats['pages']} page(s) fetched from {stats['home']}, {len(emails)} email(s)")
            else:
                notes.append(f"site: homepage unreachable ({'; '.join(stats.get('errors', [])[:3]) or 'no response'})")

    everyone = founders + [dict(p) for p in possible]
    personal = [e for e in emails if e["kind"] == "personal"]
    roles = sorted((e for e in emails if e["kind"] == "role" and _role_rank(e["email"]) is not None),
                   key=lambda e: _role_rank(e["email"]))
    matched = _match_founder_emails(everyone, personal)
    used = {record["email"] for record, _ in matched.values()}
    inbox = next((r for r in roles if _role_rank(r["email"]) <= 2), None)
    patterns = [_pattern_of(record["email"].split("@", 1)[0], everyone[i]["first_name"], everyone[i]["last_name"])
                for i, (record, _) in matched.items()]
    preferred = next((p for p in patterns if p), None)
    mx = None

    results = []
    for index, founder in enumerate(everyone):
        person = {field: founder.get(field) for field in
                  ("name", "first_name", "last_name", "title", "linkedin", "twitter", "bio", "source")}
        candidates = []
        if index in matched:
            record = matched[index][0]
            candidates.append({"email": record["email"], "confidence": "verified_site", "source": record["source_url"]})
        if inbox:
            candidates.append({"email": inbox["email"], "confidence": "role_inbox", "source": inbox["source_url"]})
        if allow_guess and host and index not in matched and person["first_name"]:
            if mx is None:
                mx = mx_ok(host)
                if not mx:
                    notes.append(f"no MX records for {host}; no addresses guessed")
            if mx:
                guesses = guess_emails(person["first_name"], person["last_name"], host)
                ordered = sorted(guesses, key=lambda g: _pattern_of(g.split("@")[0], person["first_name"],
                                                                    person["last_name"]) != preferred)
                for guess in ordered[:3]:
                    pattern = _pattern_of(guess.split("@")[0], person["first_name"], person["last_name"])
                    why = "pattern seen on site" if pattern == preferred else "common pattern"
                    candidates.append({"email": guess, "confidence": "guessed",
                                       "source": f"guess:{pattern} ({why}; MX ok)"})
        best = candidates[0] if candidates else {}
        person.update(email=best.get("email"), email_confidence=best.get("confidence"),
                      email_source=best.get("source"), email_candidates=candidates)
        results.append(person)

    return {"company": company, "domain": host, "website": website, "founders": results[:len(founders)],
            "possible_founders": results[len(founders):], "role_emails": [dict(r) for r in roles],
            "other_emails": [dict(e) for e in personal if e["email"] not in used],
            "notes": notes, "elapsed_s": round(time.monotonic() - started, 1)}

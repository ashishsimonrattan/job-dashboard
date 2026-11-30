"""Interview experiences from LeetCode Discuss, Reddit and GeeksforGeeks.

refresh() pulls interview-experience posts, classifies each one with the rule-based classify() (company, level,
role, location, YOE, outcome) and upserts it into the `experiences` table. query(), get(), facets(), count_new()
and for_company() serve the dashboard.

Sources
- LeetCode Discuss GraphQL (https://leetcode.com/graphql/): `ugcArticleDiscussionArticles` filtered to the
  "interview" topic tag (newest posts plus keyword searches) and `ugcArticleDiscussionArticle` for post bodies,
  ten per request using aliased fields.
- Reddit search JSON (www.reddit.com, then old.reddit.com). With REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET set
  (a "script" app from https://www.reddit.com/prefs/apps) the official OAuth API is used instead. When reddit.com
  refuses anonymous clients, posts come from the PullPush archive (api.pullpush.io), which lags Reddit by weeks.
- GeeksforGeeks "Interview Experiences" category and company tag archives (Next.js page data).
"""
import html
import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from . import db
from .filters import clean_html

SOURCES = ("leetcode", "reddit", "gfg")
LEVELS = ("SDE1", "SDE2", "SDE3", "Intern", "New grad", "Other")
ROLES = ("SDE", "Frontend", "Backend", "Fullstack", "Mobile", "Data", "ML", "DevOps", "QA", "Security", "Other")
OUTCOMES = ("offer", "reject", "pending", "unknown")

TIMEOUT = 25
SUMMARY_CHARS = 600
CONTENT_CHARS = 20000
MAX_AGE_DAYS = 3 * 365
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
REDDIT_UA = "windows:job-dashboard.interview-experiences:v1.0 (personal read-only dashboard)"
_IST = timezone(timedelta(hours=5, minutes=30))

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiences (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    url TEXT UNIQUE,
    title TEXT,
    company TEXT,
    level TEXT,
    role TEXT,
    location TEXT,
    yoe REAL,
    outcome TEXT,
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    score INTEGER,
    comments INTEGER,
    summary TEXT,
    content TEXT,
    tags TEXT
);
CREATE INDEX IF NOT EXISTS experiences_company ON experiences(company COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS experiences_level ON experiences(level);
CREATE INDEX IF NOT EXISTS experiences_posted_at ON experiences(posted_at);
CREATE INDEX IF NOT EXISTS experiences_first_seen ON experiences(first_seen);
"""

_LIST_COLUMNS = ("id, source, url, title, company, level, role, location, yoe, outcome, posted_at, first_seen, "
                 "score, comments, summary, tags")


def ensure_schema():
    with db.connect() as conn:
        conn.executescript(SCHEMA)


# ----------------------------------------------------------------------------------------------- text helpers


def _squash(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _int(value):
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _slate_text(node):
    if isinstance(node, list):
        return "\n".join(filter(None, (_slate_text(child) for child in node)))
    if isinstance(node, dict):
        if isinstance(node.get("text"), str):
            return node["text"]
        children = node.get("children") or []
        inline = all(isinstance(child, dict) and "text" in child for child in children)
        return ("" if inline else "\n").join(filter(None, (_slate_text(child) for child in children)))
    return ""


def _clean(raw, fmt="markdown"):
    """Readable plain text from markdown, HTML or Slate JSON, capped at CONTENT_CHARS."""
    if not raw:
        return ""
    text = str(raw).replace("\r\n", "\n").replace("\r", "\n")
    first = text.lstrip()[:1]
    if fmt == "slate" or (first and first in "[{"):
        try:
            text = _slate_text(json.loads(text)) or text
        except ValueError:
            pass
    if fmt == "html" or re.search(r"</?(?:p|br|div|li|ul|ol|span|strong|b|h\d)\b", text[:3000], re.I):
        text = clean_html(text)
    else:
        text = html.unescape(text)
    text = re.sub(r"```[\w+#.-]*", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\((?:https?://|/)[^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*", "", text)
    text = re.sub(r"(?m)^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*$", "", text)
    text = re.sub(r"\*\*|__|~~", "", text)
    text = re.sub(r"(?m)^[ \t]*>[ \t]?", "", text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:CONTENT_CHARS]


def _summary(text):
    flat = _squash(text)
    if len(flat) <= SUMMARY_CHARS:
        return flat
    cut = flat[:SUMMARY_CHARS]
    space = cut.rfind(" ")
    if space > SUMMARY_CHARS - 80:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "…"


def _iso(value, assume=timezone.utc):
    """ISO-8601 UTC ('2026-11-30T17:27:57+00:00') from an ISO string, datetime or epoch seconds/ms; None if invalid.
    Naive values are read in the `assume` timezone."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, datetime):
            stamp = value
        elif isinstance(value, (int, float)) or re.fullmatch(r"\s*\d{9,13}(?:\.\d+)?\s*", str(value)):
            seconds = float(value)
            stamp = datetime.fromtimestamp(seconds / 1000 if seconds > 1e11 else seconds, timezone.utc)
        else:
            text = re.sub(r"\s+-\s+", "T", str(value).strip())
            stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=assume)
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds")


def _flair_text(flair):
    if not flair:
        return ""
    if isinstance(flair, str):
        return _squash(flair)
    return " | ".join(_squash(part) for part in flair if part)


# -------------------------------------------------------------------------------------------------- gazetteer

_SEP = r"[\s\-_.'’&+/]*"
_WORD = re.compile(r"[^\W_]+")


def _key(text):
    return "".join(_WORD.findall(str(text).lower()))


class _Gazetteer:
    """Finds names listed as 'Canonical: alias, =CaseSensitiveAlias, ~raw regex'. A canonical starting with '!' is not
    matched by its own name (ambiguous words such as Target or Visa get a raw regex instead). Aliases match with
    flexible separators, so 'Goldman-Sachs', 'GoldmanSachs' and 'Goldman Sachs' are the same name."""

    def __init__(self, table):
        self.names, self.raw, self.conflicts, self.canonical = {}, [], [], {}
        loose, strict = [], []
        for line in table.strip().splitlines():
            canonical, _, rest = line.strip().partition(":")
            explicit = canonical.startswith("!")
            canonical = canonical.lstrip("!").strip()
            self.canonical[_key(canonical)] = canonical
            aliases = [alias.strip() for alias in rest.split(",") if alias.strip()]
            if not explicit:
                aliases.insert(0, canonical)
            for alias in aliases:
                if alias.startswith("~"):
                    self.raw.append((re.compile(alias[1:]), canonical))
                    continue
                exact = alias.startswith("=")
                tokens = _WORD.findall(alias.lstrip("="))
                if not tokens:
                    continue
                key = "".join(tokens).lower()
                if self.names.setdefault(key, canonical) != canonical:
                    self.conflicts.append((alias, canonical, self.names[key]))
                (strict if exact else loose).append(_SEP.join(map(re.escape, tokens)))
        self.loose = self._compile(loose, re.I)
        self.strict = self._compile(strict, 0)

    @staticmethod
    def _compile(patterns, flags):
        if not patterns:
            return None
        ordered = sorted(set(patterns), key=len, reverse=True)
        return re.compile(r"(?<![^\W_])(?:" + "|".join(ordered) + r")(?![^\W_])", flags)

    def find_all(self, text):
        """[(position, canonical)] for every mention, in order of appearance (longest first on ties)."""
        hits = []
        if not text:
            return hits
        for rx in (self.loose, self.strict):
            if rx is None:
                continue
            for match in rx.finditer(text):
                name = self.names.get(_key(match.group(0)))
                if name:
                    hits.append((match.start(), -len(match.group(0)), name))
        for rx, name in self.raw:
            for match in rx.finditer(text):
                hits.append((match.start(), -len(match.group(0)), name))
        hits.sort()
        return [(position, name) for position, _, name in hits]

    def first(self, text):
        hits = self.find_all(text)
        return hits[0][1] if hits else None

    def whole(self, text):
        """Canonical name when all of `text` is a known name or alias, ignoring case ('fb', 'visa')."""
        key = _key(text)
        return self.canonical.get(key) or self.names.get(key)


# Tech employers (big tech, Indian unicorns/startups, banks and trading firms with tech roles, IT services). Aliases
# normalise to the canonical name: AWS -> Amazon, FB -> Meta, GS -> Goldman Sachs.
_COMPANY_TABLE = r"""
Amazon: aws, amazon web services, amazon india, adci, amazon development centre, amazon.com, =AMZN
Google: alphabet, google india, google deepmind, =GOOG, =GOOGL
Microsoft: msft, microsoft india, microsoft idc, microsoft corporation
Meta: facebook, =FB, instagram, whatsapp, meta platforms
Apple:
Netflix:
LinkedIn:
Twitter: x corp, twitter x
ByteDance: byte dance, tiktok
Uber:
Lyft:
Airbnb:
DoorDash: door dash
Instacart:
Stripe:
Databricks:
Snowflake:
Nvidia:
!AMD: =AMD, advanced micro devices
Intel:
Qualcomm:
Samsung: samsung r&d, samsung research, srib, sri-b, sri bangalore, sri-noida, sri noida, sri-delhi, srin
Cisco:
Oracle: =OCI, oracle cloud, oracle health, cerner
Salesforce: =SFDC
Adobe:
Atlassian:
Intuit:
VMware:
Broadcom:
!SAP: =SAP, sap labs, sap labs india
IBM:
Dell: dell technologies
!HP: =HP, hp inc, hewlett packard
HPE: hewlett packard enterprise
Red Hat: redhat
Nutanix:
NetApp:
Cohesity:
Rubrik:
Pure Storage: everpure
Commvault:
Druva:
Juniper Networks: juniper
Arista Networks: arista
Palo Alto Networks: =PANW
Zscaler:
CrowdStrike:
Fortinet:
Cloudflare:
Akamai:
Okta:
Twilio:
MongoDB:
!Elastic: =Elastic, elastic.co
Datadog:
Splunk:
Confluent:
ServiceNow:
Workday:
Autodesk:
Synopsys:
Cadence: cadence design systems
Texas Instruments:
Micron: micron technology
Western Digital:
Seagate:
Siemens: siemens healthineers
Bosch:
Honeywell:
Philips:
!GE: ge healthcare, ge vernova, ge aerospace, general electric, ge digital
Spotify:
Pinterest:
!Snap: =Snap, snap inc, snapchat
Dropbox:
!Zoom: ~(?<![\w-])Zoom(?![\w-])(?!\s+(?:call|calls|meeting|meetings|link|interview|interviews|round|rounds|session|video)\b)
!Slack: ~(?<![\w-])Slack(?![\w-])(?!\s+(?:channel|channels|message|messages|workspace|community|group)\b)
!Notion: ~(?<![\w-])Notion(?![\w-])(?!\s+(?:of|that|page|pages|doc|docs|template)\b)
Figma:
Canva:
Shopify:
eBay:
Etsy:
Wayfair:
Expedia:
Booking.com: booking holdings
Agoda:
Tripadvisor:
Walmart: walmart global tech, walmart labs, walmartlabs
!Target: ~(?<![\w-])Target(?![\w-])(?!\s*[:=])(?!\s+(?:role|roles|company|companies|level|position|date|audience|sum|of|is|was|for)\b)
Home Depot: the home depot
Lowe's:
Tesco:
!Visa: ~(?<![\w-])(?:Visa|VISA)(?![\w-])(?<!H1B Visa)(?<!H-1B Visa)(?<!F1 Visa)(?<!F-1 Visa)(?<!work Visa)(?<!US Visa)(?!\s+(?:interview|interviews|slot|slots|appointment|stamping|application|sponsorship|status|process|issue|issues)\b)
Mastercard: master card
American Express: amex
PayPal:
Fidelity: fidelity investments
Charles Schwab: schwab
Nike:
BlackRock:
Goldman Sachs: goldman, =GS
Morgan Stanley:
JP Morgan: j.p. morgan, jpmorgan chase, jpmc, =JPM
Deutsche Bank: deutsche
Barclays:
Citi: citibank, citigroup, citicorp
HSBC:
Wells Fargo:
!UBS: =UBS
Credit Suisse:
BNY Mellon: =BNY, bank of new york mellon
State Street:
Standard Chartered:
Societe Generale: société générale, socgen
BNP Paribas:
NatWest:
Lloyds Banking Group: lloyds
Bank of America: =BofA, =BOFA
Capital One:
Nomura:
Northern Trust:
Synchrony:
DE Shaw: d.e. shaw, deshaw
Tower Research Capital: tower research
Arcesium:
Two Sigma:
Citadel: citadel securities
Jane Street:
Hudson River Trading: =HRT
Optiver:
!IMC Trading: =IMC, imc trading
Jump Trading:
!DRW: =DRW
Akuna Capital: akuna
!Millennium: millennium management, =Millennium
WorldQuant:
Squarepoint: squarepoint capital
Graviton Research Capital: graviton
Quadeye:
AlphaGrep:
Trexquant:
Media.net:
Directi:
Sprinklr:
Codenation: trilogy innovations
InMobi:
Flipkart:
Myntra:
Cleartrip:
Swiggy:
Zomato:
Blinkit: grofers
Zepto:
BigBasket: big basket
Dunzo:
Meesho:
Nykaa:
Lenskart:
Ola: ola cabs, ola electric
Rapido:
OYO: oyo rooms
MakeMyTrip: make my trip, =MMT
Goibibo:
Paytm: one97
PhonePe: phone pe
Razorpay:
!CRED: =CRED, =Cred, dreamplug
Groww:
Zerodha:
Upstox:
Angel One: angel broking
Dream11: dream 11, dream sports
!MPL: =MPL, mobile premier league
Games24x7:
Unacademy:
BYJU'S:
upGrad:
PhysicsWallah: physics wallah
Vedantu:
Scaler: scaler academy, interviewbit
Freshworks:
Zoho:
Chargebee:
!Postman: =Postman
BrowserStack:
Hasura:
HackerRank:
Innovaccer:
Practo:
PharmEasy:
Cars24:
Spinny:
CarDekho: car dekho
Udaan:
ShareChat: moj
Dailyhunt:
!Glance: =Glance
!Navi: navi technologies, ~(?<![\w-])(?:Navi|NAVI)(?![\w-])(?!\s+[Mm]umbai)
Juspay:
Pine Labs:
BharatPe:
MobiKwik:
PolicyBazaar: policy bazaar, pb fintech
Acko:
Urban Company: urbanclap
Delhivery:
Shiprocket:
BlackBuck:
Darwinbox:
Uniphore:
Icertis:
MindTickle:
Whatfix:
Hevo Data: hevo
Atlan:
Sarvam AI: sarvam
Krutrim:
Tekion:
Gupshup:
Yellow.ai:
Haptik:
Observe.AI:
Eightfold: eightfold.ai
ThoughtSpot:
!Harness: =Harness
Amagi:
Info Edge:
PayU:
Cashfree:
!Zeta: =Zeta, zeta suite
Perfios:
Smallcase:
INDmoney:
Khatabook:
Fi Money: epifi
Rippling:
Plaid:
Brex:
Coinbase:
Robinhood:
Affirm:
Klarna:
Revolut:
Adyen:
Checkout.com:
!Grab: =Grab
Gojek:
Tokopedia:
Shopee: sea group, sea limited
Rakuten:
Mercari:
Coupang:
Alibaba:
Tencent:
Baidu:
Huawei:
Xiaomi:
Sony:
LG Electronics: lg soft india, =LG
Accenture:
TCS: tata consultancy services, tata consultancy
Infosys:
Wipro:
HCLTech: hcl, hcl tech, hcl technologies
Tech Mahindra: techm
Cognizant: =CTS
Capgemini:
Deloitte:
!EY: =EY, ernst & young, ernst and young
KPMG:
PwC:
LTIMindtree: mindtree, =LTI, larsen & toubro infotech
Mphasis:
!Persistent Systems: persistent systems, =Persistent
Zensar:
Hexaware:
Virtusa:
EPAM: epam systems
Globant:
Nagarro:
Coforge:
Thoughtworks:
Publicis Sapient: sapient
Sigmoid:
Tredence:
!Fractal: fractal analytics, fractal ai, =Fractal
Mu Sigma:
Tiger Analytics:
MathWorks:
Bloomberg:
Thomson Reuters:
LSEG: london stock exchange group
S&P Global:
Moody's:
MSCI:
Morningstar:
Optum: unitedhealth group, united health group, unitedhealth, =UHG
Amadeus:
Sabre:
Tesla:
SpaceX:
OpenAI: open ai
Anthropic:
Scale AI:
Perplexity:
Hugging Face:
!Cohere: =Cohere
!xAI: =xAI
Waymo:
Zoox:
Rivian:
Qualtrics:
HubSpot:
Zendesk:
GitHub:
GitLab:
JetBrains:
HashiCorp:
DigitalOcean:
Vercel:
Couchbase:
Yugabyte: yugabytedb
Cockroach Labs: cockroachdb
Informatica:
Veritas:
Experian:
Equifax:
TransUnion:
Kotak Mahindra Bank: kotak, kotak mahindra, kotak securities
HDFC Bank: hdfc
ICICI Bank: icici
Axis Bank:
!Jio: reliance jio, jio platforms, =Jio
Airtel: bharti airtel
Tata 1mg: 1mg
Tata Digital: tata neu
Hotstar: disney hotstar, jiohotstar
BookMyShow:
Ixigo:
redBus:
NoBroker:
Livspace:
Pocket FM:
Zupee:
WinZO:
Gameskraft:
Ather Energy: ather
Licious:
DevRev:
Dezerv:
Palantir:
Electronic Arts: ea sports, ea games
Ubisoft:
Riot Games:
Epic Games:
Zynga:
Mozilla:
Yahoo:
Yelp:
Zillow:
Duolingo:
Coursera:
Udemy:
Chegg:
Roblox:
Grammarly:
Miro:
Asana:
Monday.com:
Clari:
MoEngage:
CleverTap:
Infoblox:
Ciena:
Nokia:
Ericsson:
Verizon:
T-Mobile:
Comcast:
Cvent:
Gartner:
McKinsey:
Motorola Solutions: motorola
"""

_LOCATION_TABLE = r"""
Bangalore: bengaluru, banglore, bengalore, =BLR
Hyderabad: hyd
Pune:
Gurgaon: gurugram, =GGN
Noida: greater noida
Delhi: new delhi, delhi ncr, =NCR
Mumbai: bombay, navi mumbai
Chennai:
Kolkata: calcutta
Ahmedabad:
Jaipur:
Chandigarh: mohali
Kochi: cochin
Indore:
Coimbatore:
Trivandrum: thiruvananthapuram
Mysore: mysuru
Bhubaneswar:
Nagpur:
Vadodara:
Lucknow:
Visakhapatnam: vizag
Seattle: bellevue, redmond
Bay Area: san francisco, =SF, mountain view, sunnyvale, san jose, menlo park, cupertino, santa clara, ~(?<![\w-])Palo Alto(?!\s+Networks)
New York: =NYC, new york city
Austin:
Boston:
Chicago:
Atlanta:
Dallas:
Denver:
Toronto:
Vancouver:
Montreal:
London:
Dublin:
Berlin:
Munich:
Amsterdam:
Zurich: zürich
Paris:
Madrid:
Barcelona:
Warsaw:
Krakow: kraków
Prague:
Stockholm:
Copenhagen:
Tel Aviv:
Dubai:
Singapore:
Tokyo:
Sydney:
Melbourne:
Hong Kong:
Shanghai:
Beijing:
Seoul:
Taipei:
Lisbon:
Edinburgh:
Belfast:
!Remote: ~(?<![\w-])(?:Remote|REMOTE)(?![\w-])(?!\s+(?:interview|interviews|round|rounds|onsite|test|assessment|OA)\b)
India:
!USA: =US, =USA, =U.S., united states
!UK: =UK, united kingdom, england
Canada:
Germany:
Ireland:
Netherlands:
Switzerland:
France:
Spain:
Poland:
Israel:
UAE: united arab emirates
Japan:
Australia:
China:
"""
_REGIONS = {"Remote", "India", "USA", "UK", "Canada", "Germany", "Ireland", "Netherlands", "Switzerland", "France",
            "Spain", "Poland", "Israel", "UAE", "Japan", "Australia", "China"}

_COMPANIES = _Gazetteer(_COMPANY_TABLE)
_LOCATIONS = _Gazetteer(_LOCATION_TABLE)

_BANKS = {"Goldman Sachs", "Morgan Stanley", "JP Morgan", "Deutsche Bank", "Barclays", "Citi", "HSBC", "Wells Fargo",
          "UBS", "Credit Suisse", "BNY Mellon", "State Street", "Standard Chartered", "Societe Generale",
          "BNP Paribas", "NatWest", "Lloyds Banking Group", "Bank of America", "Nomura", "Northern Trust",
          "BlackRock", "Fidelity"}
# Companies whose "L<n>" means a career level; elsewhere "L1/L2/L3" often names interview rounds.
_L_LADDER = {"Google", "Amazon", "Uber", "Airbnb", "Lyft", "Stripe", "Snap", "Pinterest", "Rippling", "Coinbase",
             "DoorDash", "Instacart", "Dropbox", "Databricks", "Robinhood", "Twitter", "LinkedIn", "Netflix"}

# ------------------------------------------------------------------------------------------- level detection

_INTERN = re.compile(
    r"(?i)(?<![\w-])(?:intern|interns|internship|internships|co-?op|apprentice(?:ship)?)(?![\w-])"
    r"|(?<![\w-])(?-i:SIP|PPO|PPI)(?![\w-])"
)
_INTERN_BODY = re.compile(
    r"(?i)\b(?:for|applied\s+for|interview(?:ed|ing)?\s+for|selected\s+for|offer\s+for)\s+(?:an?\s+|the\s+|my\s+)?"
    r"(?:[\w()/+-]+\s+){0,4}?(?:intern|internship)s?\b"
    r"|\b(?:summer|winter|spring|fall|\d[\s-]?months?|six[\s-]months?)\s+(?:sde\s+|swe\s+|software\s+)?intern(?:ship)?s?\b"
)
_NEW_GRAD = re.compile(
    r"(?i)(?<![\w-])(?:new[\s-]?grad\w*|fresher|freshers|on[\s-]?campus|off[\s-]?campus"
    r"|campus\s+(?:placement|hiring|drive|recruitment|interview)s?|university\s+grad\w*"
    r"|graduate\s+(?:engineer|software|developer|trainee|hire|program(?:me)?)\w*|entry[\s-]level|early[\s-]career"
    r"|class\s+of\s+20\d\d|20\d\d\s+(?:batch|grads?|graduates?|pass[\s-]?outs?)|batch\s+(?:of\s+)?20\d\d"
    r"|placement\s+(?:drive|season|process)|final[\s-]year\s+(?:student|b\.?\s?tech|undergrad)|(?-i:NG))(?![\w-])"
)
_SDE_NUM = re.compile(
    r"(?i)(?<![\w-])(?P<w>sde|swe|sdet|se|software\s+development\s+engineer|software\s+dev(?:eloper)?"
    r"|software\s+engineer|developer|engineer|dev|mts)\s*[-–_]?\s*(?P<n>[123]|(?-i:III|II|I))(?![\w+])(?!\.\d)"
    r"(?!\s*(?:\+|years?|yrs?|yoe|rounds?|months?|lpa|lakhs?|weeks?|days?|hours?|hrs?|mins?|minutes?|problems?"
    r"|questions?|people|of)\b)"
)
_PRONOUN_AFTER = re.compile(
    r"\s+(?:am|was|have|had|got|did|do|would|will|can|could|should|cleared|applied|interviewed|think|feel|need"
    r"|want|believe|recently|also|just|wanted|gave|went|received|started)\b", re.I)
_L_LEVEL = re.compile(
    r"(?<![\w-])[Ll]\s?-?(?P<n>[1-8])(?P<s>[ABab])?(?![\w+])"
    r"(?!\s*(?i:rounds?|technical|tech|screening|support|cache|regularization|norm)\b)"
)
_L_ROUND = re.compile(r"(?<![\w-])[Ll]\s?-?[12](?![\w+])")
_MS_LEVEL = re.compile(
    r"(?i)(?<![\w-])(?:l|level|lvl)\s*-?\s*(?P<n>59|6[0-7])(?!\d)|(?<![\w.])(?P<m>59|6[0-6])\s*/\s*(?:60|6[0-7])(?![\w.])")
_MS_BARE = re.compile(r"(?<![\w.$₹])(?P<n>59|6[0-7])(?![\w.%])")
_E_LEVEL = re.compile(r"(?<![\w-])E(?P<n>[3-8])(?![\w+])")
_IC_LEVEL = re.compile(r"(?<![\w-])ICT?\s?-?(?P<n>[1-6])(?![\w+])")
_P_LEVEL = re.compile(r"(?<![\w-])[Pp]\s?(?P<n>[3-7])0(?![\w+])")
_MTS = re.compile(
    r"(?<![\w-])(?P<p>A|S|L|P|Senior\s+|Sr\.?\s*|Principal\s+|Lead\s+)?(?:MTS|Member\s+of\s+(?:the\s+)?Technical\s+Staff)"
    r"(?![\w-])(?!\s*[-–_]?\s*(?:[123]|I{1,3})(?!\w))")
_SENIOR = re.compile(
    r"(?i)(?<![\w-])(?:senior|sr\.?)\s*(?:[\w/+.#-]+\s+){0,3}?(?:software|sde|swe|engineer|developer|programmer"
    r"|scientist|analyst|backend|frontend|full[\s-]?stack)(?![\w])|(?<![\w-])(?-i:SSE)(?![\w-])")
_STAFF = re.compile(
    r"(?i)(?<![\w-])(?:staff|principal|distinguished|lead)\s+(?:[\w/+.#-]+\s+){0,2}?(?:software|sde|swe|engineer"
    r"|developer|scientist|architect|mts)(?![\w])"
    r"|(?<![\w-])(?:engineering\s+manager|software\s+(?:development\s+)?manager|tech(?:nical)?\s+lead|team\s+lead"
    r"|(?:solutions?|software|enterprise|cloud)\s+architect|director\s+of\s+engineering|head\s+of\s+engineering"
    r"|vp\s+(?:of\s+)?engineering)(?![\w-])|(?<![\w-])(?-i:EM|SDM|CTO)(?![\w-])")
_JUNIOR = re.compile(
    r"(?i)(?<![\w-])(?:junior|jr\.?|associate)\s+(?:software|sde|swe|systems?|applications?)(?:\s+development)?"
    r"(?:\s+(?:engineer|developer))?(?![\w-])|(?<![\w-])(?-i:ASE|JSE)(?![\w-])")
_BANK_TITLE = re.compile(
    r"(?i)(?<![\w-])(?:(?P<a>analyst)|(?P<b>associate|avp|assistant\s+vice\s+president)|(?P<c>vp|vice\s+president))"
    r"(?![\w-])")
_NOT_TECH_ANALYST = re.compile(
    r"(?i)(?:data|business|quant\w*|financial|research|credit|risk|marketing|operations|equity|investment)\s+$")
_CURRENT = re.compile(
    r"(?i)(?:\bcurrently\b|\bpresently\b|\bworking\s+as\b|\bwork\s+as\b|\bjoined\s+as\b|\bi\s+am\s+an?\b|\bi'?m\s+an?\b"
    r"|\bas\s+an?\b|\bex[\s-]|\bformer\b|\bpreviously\b|\bpromoted\s+to\b|\bpromotion\s+to\b)\W*(?:[\w'-]+\W+){0,3}$")
_TARGET = re.compile(
    r"(?i)\b(?:for|applied|applying|interview\w*|role|position|opening|offer|level|loop|onsite)\b\W*(?:[\w'-]+\W+){0,3}$")


def _ladder(n, base):
    """Map a numbered ladder whose entry level is `base` onto SDE1/SDE2/SDE3/Other."""
    if n <= base:
        return "SDE1"
    return ("SDE2", "SDE3")[n - base - 1] if n - base <= 2 else "Other"


def _from_l(n, company):
    if company == "Amazon":
        return _ladder(n, 4) if n >= 4 else None
    return _ladder(n, 3) if n >= 3 else None


def _from_ms(n):
    return "SDE1" if n <= 60 else "SDE2" if n <= 62 else "SDE3" if n <= 64 else "Other"


def _markers(segment, company, strong):
    """Explicit level mentions in `segment` as sorted [(position, level)]. Weak scans (free text) skip words such as
    'Senior' or 'Lead', which in a story usually describe the interviewer rather than the role."""
    found = []
    if not segment:
        return found
    shift = company in ("Google", "Walmart")  # their "Software Engineer II/III" sit one rung lower (L3/L4)
    for match in _SDE_NUM.finditer(segment):
        raw = match.group("n")
        if raw == "I" and _PRONOUN_AFTER.match(segment, match.end()):
            continue
        n = {"I": 1, "II": 2, "III": 3}.get(raw) or int(raw)
        if shift and not match.group("w").lower().startswith(("sde", "software dev")):
            n = max(1, n - 1)
        found.append((match.start(), f"SDE{n}"))
    if company in _L_LADDER or not _L_ROUND.search(segment):
        for match in _L_LEVEL.finditer(segment):
            level = _from_l(int(match.group("n")), company)
            if level:
                found.append((match.start(), level))
    for match in _MS_LEVEL.finditer(segment):
        found.append((match.start(), _from_ms(int(match.group("n") or match.group("m")))))
    if company == "Microsoft" and strong:
        found += [(match.start(), _from_ms(int(match.group("n")))) for match in _MS_BARE.finditer(segment)]
    if strong or company == "Meta":
        found += [(match.start(), _ladder(int(match.group("n")), 3)) for match in _E_LEVEL.finditer(segment)]
    found += [(match.start(), _ladder(int(match.group("n")), 2)) for match in _IC_LEVEL.finditer(segment)]
    if company == "Atlassian":
        found += [(match.start(), _ladder(int(match.group("n")), 3)) for match in _P_LEVEL.finditer(segment)]
    for match in _MTS.finditer(segment):
        prefix = (match.group("p") or "").strip().rstrip(".").lower()
        if prefix == "a":
            found.append((match.start(), "SDE1"))
        elif prefix in ("s", "senior", "sr"):
            found.append((match.start(), "SDE3"))
        elif prefix in ("l", "p", "principal", "lead"):
            found.append((match.start(), "Other"))
        elif company == "Salesforce":
            found.append((match.start(), "SDE2"))
    if strong:
        found += [(match.start(), "SDE3") for match in _SENIOR.finditer(segment)]
        found += [(match.start(), "Other") for match in _STAFF.finditer(segment)]
        found += [(match.start(), "SDE1") for match in _JUNIOR.finditer(segment)]
        if company in _BANKS:
            for match in _BANK_TITLE.finditer(segment):
                if match.group("a"):
                    if not _NOT_TECH_ANALYST.search(segment[max(0, match.start() - 30):match.start()]):
                        found.append((match.start(), "SDE1"))
                elif match.group("b"):
                    found.append((match.start(), "SDE2"))
                elif not re.search(r"(?i)assistant\s+$", segment[max(0, match.start() - 12):match.start()]):
                    found.append((match.start(), "SDE3"))
    return sorted(found)


def _first_level(segment, company, strong=True):
    if not strong:
        for position, level in _markers(segment, company, strong):
            before = segment[max(0, position - 60):position]
            if _TARGET.search(before) or not _CURRENT.search(before):
                return level
        return None
    found = _markers(segment, company, strong)
    return found[0][1] if found else None


# ----------------------------------------------------------------------------------------- yoe / outcome / role

_YOE_NUM = r"(?P<n>\d{1,2}(?:\.\d{1,2})?)(?:\s*(?:-|–|to)\s*\d{1,2}(?:\.\d{1,2})?)?"
_YOE_PATTERNS = (
    re.compile(r"(?i)(?<![\w])(?:yoe|y\.o\.e\.?|years?\s+of\s+(?:work\s+|industry\s+|professional\s+|relevant\s+)?"
               r"(?:exp|experience))\s*[:=\-–]?\s*~?\s*" + _YOE_NUM +
               r"(?!\d)\s*\+?\s*(?P<u>years?|yrs?|y|months?|mos?)?(?![\w])"),
    re.compile(r"(?i)(?<![\w])(?:total\s+|work\s+|relevant\s+|industry\s+|professional\s+)?(?:experience|exp)\s*[:=]"
               r"\s*~?\s*" + _YOE_NUM + r"\s*\+?\s*(?P<u>years?|yrs?|y|months?|mos?)(?![\w])"),
    re.compile(r"(?i)(?<![\w.])~?" + _YOE_NUM + r"\s*\+?\s*(?:(?P<u>years?|yrs?|y|months?)\s*)?(?:of\s+)?"
               r"(?:yoe|y\.o\.e)(?![\w])"),
    re.compile(r"(?i)(?<![\w.])~?" + _YOE_NUM + r"\s*\+?\s*(?P<u>years?|yrs?|months?)\s+(?:of\s+)?(?:total\s+|work\s+"
               r"|industry\s+|professional\s+|relevant\s+|full[\s-]?time\s+)?(?:experience|exp)(?![\w])"),
)


def _yoe(*segments):
    for segment in segments:
        if not segment:
            continue
        best = None
        for rx in _YOE_PATTERNS:
            for match in rx.finditer(segment):
                value = float(match.group("n"))
                if (match.group("u") or "").lower().startswith("m"):
                    value /= 12
                if 0 <= value <= 30:
                    if best is None or match.start() < best[0]:
                        best = (match.start(), round(value, 1))
                    break
        if best:
            return best[1]
    return None


_OFFER_WORDS = re.compile(
    r"(?i)\b(?:offer(?:ed)?|selected|accepted|hired|got\s+(?:it|in|the\s+job)|cleared\s+(?:all|every|final)\w*"
    r"|converted|ppo\s+(?:received|offered|converted))\b|(?:→|->)\s*PPO\b|✅|🎉")
_REJECT_WORDS = re.compile(
    r"(?i)\b(?:reject\w*|not\s+selected|no\s+offer|didn'?t\s+(?:get|make|clear|pass)|did\s+not\s+(?:get|make|clear|pass)"
    r"|failed|ghosted|dinged|no[\s-]hire|not\s+moving\s+forward|unsuccessful|not\s+(?:been\s+)?shortlisted"
    r"|not\s+placed)\b|❌")
_PENDING_WORDS = re.compile(
    r"(?i)\b(?:pending|awaiting|awaited|waiting|in\s+progress|under\s+(?:review|consideration)|team\s+match\w*"
    r"|hiring\s+committee|on\s+hold|hc\s+(?:review|pending|stage))\b|⏳")
_OFFER_BODY = re.compile(
    r"(?i)\b(?:got|received|bagged|landed|secured|accepted|grabbed|cracked)\s+(?:an?\s+|the\s+|my\s+)?(?:verbal\s+"
    r"|written\s+|final\s+|full[\s-]time\s+|formal\s+)?offer\b|\boffer\s+(?:letter\s+)?(?:was\s+)?(?:received|accepted"
    r"|extended|rolled\s+out|in\s+hand)\b|\b(?:i\s+(?:was|got|have\s+been|am)\s+|got\s+)selected\b"
    r"|\bcleared\s+(?:all|every)\s+(?:the\s+)?(?:\w+\s+)?(?:rounds|interviews)\b"
    r"|\bconverted\s+(?:to\s+)?(?:an?\s+)?(?:ppo|full[\s-]time|fte)\b|\bgot\s+(?:an?\s+|the\s+)?ppo\b")
_REJECT_BODY = re.compile(
    r"(?i)\b(?:got|was|been|were|get|am)\s+rejected\b|\brejection\s+(?:mail|email|letter|call)\b"
    r"|\b(?:received|got)\s+(?:an?\s+)?rejection\b|\bdid(?:n'?t|\s+not)\s+(?:get|make|clear|pass|receive)\s+(?:it|through"
    r"|selected|the\s+(?:offer|cut|job|role|position)|an\s+offer)\b|\bnot\s+(?:been\s+)?(?:selected|shortlisted)\b"
    r"|\b(?:won'?t|will\s+not|not)\s+(?:be\s+)?(?:moving|move)\s+forward\b"
    r"|\bdecided\s+(?:not\s+to\s+(?:move|proceed)|to\s+(?:move|go)\s+(?:forward|ahead)\s+with\s+other)\b"
    r"|\bghosted\b|\bno\s+offer\b|\bdinged\b|\bno[\s-]hire\b")
_PENDING_BODY = re.compile(
    r"(?i)\b(?:awaiting|waiting\s+for)\s+(?:the\s+)?(?:results?|feedback|response|decision|update|hr|outcome|hc|offer)\b"
    r"|\b(?:results?|feedback|decision)\s+(?:is\s+)?(?:still\s+)?(?:awaited|pending)\b|\bin\s+team\s+match\w*"
    r"|\bteam\s+match(?:ing)?\s+(?:phase|stage|round|process)\b|\bhiring\s+committee\b|\byet\s+to\s+(?:hear|receive|get)\b"
    r"|\bno\s+(?:update|response)\s+yet\b|\bstill\s+waiting\b")


def _verdict(text):
    if not text:
        return None
    reject = _REJECT_WORDS.search(text)
    # "no offer" / "didn't get the offer" must not also count as an offer.
    offer = _OFFER_WORDS.search(_REJECT_WORDS.sub(" ", text) if reject else text)
    if reject and offer:
        return None
    if reject:
        return "reject"
    if offer:
        return "offer"
    return "pending" if _PENDING_WORDS.search(text) else None


def _outcome(title, labels, body):
    for text in [title] + labels.get("result", []):
        verdict = _verdict(text)
        if verdict:
            return verdict
    for chunk in (body[-2500:], body[:2500]):
        if _REJECT_BODY.search(chunk):
            return "reject"
        if _OFFER_BODY.search(chunk):
            return "offer"
    return "pending" if _PENDING_BODY.search(body[:6000] + "\n" + body[-2500:]) else "unknown"


_ROLE_PATTERNS = [(name, re.compile(rx, re.I)) for name, rx in (
    ("Other", r"\b(?:product\s+manager|program\s+manager|project\s+manager|tpm|apm|business\s+analyst|consultant|sales"
              r"|marketing|designer|ux\s+researcher|ui/ux|(?:technical\s+)?support\s+"
              r"(?:engineer|ops|specialist|associate|executive)|customer\s+(?:success|support)|solutions?\s+(?:engineer"
              r"|consultant)|pre[\s-]?sales|technical\s+writer|quant(?:itative)?\s+(?:researcher|trader)|trader"
              r"|investment\s+banking|operations\s+(?:analyst|associate|executive)|instructor|teacher|trainer"
              r"|teaching\s+assistant|scrum\s+master)\b"),
    ("ML", r"\b(?:machine\s+learning|ml\s*(?:engineer|scientist|intern|role|ops)|mle|ai\s+(?:engineer|scientist"
           r"|researcher|developer|intern)|ai/ml|ml/ai|applied\s+scientist|research\s+(?:scientist|engineer)"
           r"|deep\s+learning|computer\s+vision|nlp\s+engineer|gen\s*ai\s+(?:engineer|developer)|llm\s+engineer)\b"),
    ("Data", r"\b(?:data\s+(?:engineer\w*|analyst|analytics|scien\w*|platform|warehouse)|analytics\s+engineer"
             r"|business\s+intelligence|bie|big\s+data|etl\s+developer|bi\s+(?:engineer|developer)|sql\s+developer)\b"),
    ("Security", r"\b(?:security\s+(?:engineer|analyst|intern|researcher)|infosec|appsec|application\s+security"
                 r"|cyber\s*security|penetration\s+test\w*|pentest\w*|soc\s+analyst)\b"),
    ("DevOps", r"\b(?:devops|dev\s+ops|sre|site\s+reliability|platform\s+engineer|cloud\s+(?:engineer|support)"
               r"|infra(?:structure)?\s+engineer|production\s+engineer|release\s+engineer|build\s+engineer|mlops)\b"),
    ("QA", r"\b(?:sdet|qa|qae|quality\s+(?:assurance|engineer\w*|analyst)|test(?:ing)?\s+engineer|automation\s+"
           r"(?:engineer|tester|testing)|software\s+(?:engineer|developer)\s+in\s+test|tester|test\s+automation)\b"),
    ("Mobile", r"\b(?:android|ios|mobile\s+(?:engineer|developer|app\w*)|flutter|react\s+native|swift\s+developer"
               r"|kotlin\s+developer)\b"),
    ("Fullstack", r"\b(?:full[\s-]?stack|mern|mean\s+stack)\b"),
    ("Frontend", r"\b(?:front[\s-]?end|ui\s+(?:engineer|developer)|react(?:\.?js)?\s+(?:developer|engineer)"
                 r"|angular\s+developer|web\s+developer|javascript\s+developer|js\s+developer)\b"),
    ("Backend", r"\b(?:back[\s-]?end|server[\s-]side|java\s+(?:developer|engineer|backend)|golang\s+(?:developer"
                r"|engineer)|go\s+developer|node(?:\.?js)?\s+(?:developer|engineer)|python\s+(?:developer|engineer)"
                r"|\.net\s+developer|api\s+developer)\b"),
)]
_ROLE_CONTEXT = re.compile(r"(?i)\b(?:for|as|role|position|profile|opening|applied|team)\b[^.\n]{0,30}$")


def _roles_in(segment):
    hits = []
    for name, rx in _ROLE_PATTERNS:
        for match in rx.finditer(segment or ""):
            hits.append((match.start(), name))
            break
    return sorted(hits)


def _role(title, flair, labels, body, company):
    for segment in (title, " | ".join(labels.get("role", [])), flair):
        hits = _roles_in(segment)
        if hits:
            return hits[0][1]
    head = body[:800]
    for position, name in _roles_in(head):
        if _ROLE_CONTEXT.search(head[max(0, position - 40):position]):
            return name
    if company not in _BANKS and re.search(r"(?i)\banalyst\b", title) and not re.search(
            r"(?i)\b(?:engineer\w*|developer|software|sde|swe|application|programmer)\b", title):
        return "Data"
    return "SDE"


_LABEL = re.compile(
    r"(?im)(?:^|[|•;]|\s{2,})[ \t*_>#-]*(?P<k>role|position|level|designation|job\s+title|profile"
    r"|applied\s+(?:for|role|position)|target\s+(?:role|position)|company(?:\s+name)?|organi[sz]ation|location"
    r"|job\s+location|city|(?:final\s+)?(?:result|verdict|outcome|status|decision))[ \t*_]*[:=][ \t*_]*"
    r"(?P<v>[^\n|•;]{1,100})")
_LABEL_KINDS = (("company", "compan|organi"), ("location", "location|city"),
                ("result", "result|verdict|outcome|status|decision"))


def _labels(text):
    labels = {}
    for match in _LABEL.finditer(text[:6000]):
        key = match.group("k").lower()
        kind = next((name for name, rx in _LABEL_KINDS if re.search(rx, key)), "role")
        value = re.split(r"(?<=[a-z)])(?=[A-Z][a-z]+(?:\s[A-Za-z]+)?\s*:)", match.group("v"))[0]
        value = value.strip(" *_-–")
        if value:
            labels.setdefault(kind, []).append(value)
    return labels


# --------------------------------------------------------------------------------------------- company detection

_LEGAL = re.compile(r"(?i)(?:[,\s]+(?:pvt\.?|private|ltd\.?|limited|inc\.?|incorporated|llc|llp|corp\.?|corporation"
                    r"|co\.|gmbh|plc|india))+\s*$")
_TITLE_SPLIT = re.compile(r"\s*(?:[|:(\[{,]|–|—|\s-\s)\s*")
_AT_COMPANY = re.compile(
    r"(?i:\b(?:interview(?:ed|ing)?|experience|exp|offer|onsite|loop|oa|rounds?|role|position|internship|intern"
    r"|sde\S*|swe|engineer|developer)\s+(?:at|@|with|from)\s+)(?P<c>[A-Z0-9][\w&.'’+-]*(?:\s+[A-Z0-9][\w&.'’+-]*){0,3})")
_FOLLOWER = re.compile(
    r"(?i)^(?:interviews?|interview(?:ed|ing)|(?:sde|swe|sdet)(?:[-_]?(?:[123]|i{1,3}))?s?|software"
    r"|engineer(?:s|ing)?|developers?|intern(?:s|ship|ships)?|oa|online|offline|assessments?|rounds?"
    r"|offers?|offered|reject(?:ed|ion)?|selected|onsite|on-site|phone|screen(?:ing)?|virtual|final|technical|coding"
    r"|machine|system|hr|managerial|loop|superday|l\d[ab]?|e\d|ic\d|p\d0|senior|sr\.?|junior|jr\.?|lead|staff"
    r"|principal|backend|back-end|frontend|front-end|full-?stack|data|ml|new|grads?|graduates?|freshers?"
    r"|off-?campus|on-?campus|campus|hiring|recruitment|drive|process|questions?|20\d\d|mts|smts|amts|analysts?"
    r"|associates?|trainees?|dsa|lld|hld|instructor|consultant|manager|architect|scientist|tester|qa|sre|devops"
    r"|android|ios|mobile|cloud|security|product|program|business|support|specialist|summer|winter|6m|behaviou?ral"
    r"|ppo|f2f|placements?|test|aptitude|telephonic|r\d|round\d)$")
_WEAK_FOLLOWER = re.compile(r"(?i)^(?:exp|experiences?|journey|story|update)$")
_FILLER = {"my", "the", "recent", "latest", "sharing", "finally", "recently", "a", "an"}
_GENERIC = set("""
need needs help any anyone anybody has have did does is are how what why when where which who should can could would
will got get getting cleared rejected selected offer final first second third phone onsite virtual technical hiring
managerial bar raiser system design dsa lld hld coding round rounds advice question questions tips guide preparation
prep mock experience experiences interview interviews off on campus fresher freshers new grad senior junior associate
tech product big top faang maang startup startups unicorn indian india us usa europe remote today yesterday just
after failed cracked crack cracking bombed ghosted share received accepted declined update updates result results
status feedback compensation salary ctc lpa tc team match upcoming mnc service company companies job jobs career
switch resume referral oa sde swe hr ppo fte ama psa rant vent urgent please hi hello thanks thank someone our your
this that these those it i im me we you they he she one two three long short quick detailed brief complete full
journey story finally title post great good bad amazing awesome terrible horrible humbling worst best nice smooth
ai beginner practice daily weekly contest
""".split())


def _candidate(text, ends_at_separator=True):
    """A company-looking name (Title Case, 1-4 words, not a generic word) at the start of `text`. The name must be
    followed by an interview/role word ('Socure SDE-2 ...') unless `text` ended at a separator ('FleetX | ...')."""
    words = [word.strip(".,;:!?\"'()[]{}") for word in (text or "").split()]
    while words and words[0].lower() in _FILLER:
        words.pop(0)
    picked, stop = [], None
    for word in words:
        if not word:
            continue
        if _FOLLOWER.match(word) or _WEAK_FOLLOWER.match(word) or _LOCATIONS.first(word):
            stop = word
            break
        picked.append(word)
        if len(picked) > 4:
            return None
    if not picked or (stop is None and not ends_at_separator) or (stop and _WEAK_FOLLOWER.match(stop)):
        return None
    if any(position == 0 for position, _ in _LOCATIONS.find_all(" ".join(picked + [stop or ""]))):
        return None  # "Navi Mumbai ...", "Bangalore | ..." name a place, not an employer
    name = _LEGAL.sub("", " ".join(picked)).strip(" -–.,&")
    if not 2 <= len(name) <= 40 or not re.search(r"[A-Za-z]", name):
        return None
    tokens = name.split()
    if any(not (t[0].isupper() or t[0].isdigit()) and t.lower() not in ("of", "and", "&", "de", "la") for t in tokens):
        return None
    if name.lower() in _GENERIC or tokens[0].lower() in _GENERIC or re.fullmatch(r"[\d.,+~]+(?:st|nd|rd|th)?", tokens[0]):
        return None
    if any(_key(token) in _NEVER_IN_NAME for token in tokens):
        return None
    if len(tokens) > 1 and tokens[-1].lower().endswith("ing") and tokens[-1].lower() not in _ING_NAMES:
        return None  # "Public Sapient Frustrating" is a mood, not a name
    return name


_ING_NAMES = {"consulting", "engineering", "computing", "banking", "trading", "gaming", "learning", "printing",
              "staffing", "sourcing", "networking", "holding", "publishing", "manufacturing", "marketing", "testing",
              "processing", "shipping", "clearing", "billing", "ticketing", "lending", "investing", "trucking"}


_NEVER_IN_NAME = {"visa", "h1b", "f1", "opt", "greencard", "immigration", "interview", "experience", "round", "offer",
                  "yoe", "lpa", "ctc", "tc", "salary"}


# LeetCode marks some topics as company tags.
_NOT_COMPANIES = {"python", "python3", "java", "javascript", "c", "cpp", "sql", "golang", "contest", "placement",
                  "placements", "leetcode", "interview", "career", "dsa", "fresher", "freshers", "india", "remote",
                  "startup", "startups", "faang", "maang", "mnc", "general", "other", "others", "service", "product"}
# Product names in a story ("the first round was a Google Form") are not the employer.
_PRODUCT_MENTION = re.compile(
    r"(?i)\b(?:google|microsoft|amazon|apple|zoom)\s+(?:forms?|meet|docs?|sheets|drive|colab|calendar|search|maps|chrome"
    r"|teams|word|excel|outlook|prime|alexa|pay|play|photos|translate|lens|analytics|ads|gemini|copilot|store|music"
    r"|tv|watch|id|call|link)\b")


def _company_from_title(title):
    match = _AT_COMPANY.search(title)
    if match:
        name = _candidate(match.group("c"))
        if name:
            return name
    parts = _TITLE_SPLIT.split(title.strip(), maxsplit=1)
    name = _candidate(parts[0], ends_at_separator=len(parts) > 1)
    if name or len(parts) == 1 or not re.search(r"(?i)\b(?:interview|experience|offer|reject\w*|selected|oa)\b", parts[0]):
        return name
    # "6th Interview Rejection | Nation With Namo | ...": the first part only describes the post.
    rest = _TITLE_SPLIT.split(parts[1].strip(), maxsplit=1)
    return _candidate(rest[0], ends_at_separator=len(rest) > 1)


def _company(title, flair, labels, body, hint=None):
    for text in (title, flair):
        name = _COMPANIES.first(text)
        if name:
            return name
    for value in labels.get("company", []):
        name = _COMPANIES.first(value) or _candidate(value)
        if name:
            return name
    pattern = _company_from_title(title)
    hinted = normalize_company(hint) if hint and _key(hint) not in _NOT_COMPANIES else None
    if hinted:
        if pattern and (_key(hinted).startswith(_key(pattern)) or _key(pattern).startswith(_key(hinted))):
            return pattern  # same name, better cased in the title ("FleetX" over tag "fleetx")
        return hinted[0].upper() + hinted[1:]
    if pattern:
        return pattern
    head = _PRODUCT_MENTION.sub(" ", body[:600])
    match = re.search(r"(?i)\b(?:interview(?:ed|ing)?|interview\s+experience|onsite|loop|offer|applied|selected)\s+"
                      r"(?:at|with|for|from|by)\s+(?P<c>[^\n.,;:!?]{2,40})", head)
    if match:
        name = _COMPANIES.first(match.group("c"))
        if name:
            return name
    names = {name for _, name in _COMPANIES.find_all(head)}
    return names.pop() if len(names) == 1 else None


def normalize_company(name):
    """Canonical company name: known aliases map to one name ('AWS' -> 'Amazon', 'JPMorgan Chase & Co.' ->
    'JP Morgan'); unknown names lose legal suffixes ('FleetX Pvt Ltd' -> 'FleetX'). None for empty input."""
    text = _squash(name).strip(" \t-–—|:,.;()[]")
    if not text:
        return None
    known = _COMPANIES.whole(text) or _COMPANIES.first(text)
    if known:
        return known
    return _LEGAL.sub("", text).strip(" ,.-") or None


# ------------------------------------------------------------------------------------------ experience filter

_EXP_STRONG = re.compile(
    r"(?i)\binterview\s+exp\w*|\bexperience\s+(?:at|with|for|in|of)\b|\b(?:my|our)\s+(?:[\w-]+\s+){0,3}?(?:interview"
    r"|experience|onsite|loop|oa)\b|\bon-?site\b|\bloop\b|\boa\b|\bassessments?\b|\b(?:online|coding|technical)\s+test\b"
    r"|\bphone\s+screen\w*|\bscreening\s+round\b|\bround\s*(?:\d|one|two|three|i{1,3})\b|\b\d\s*rounds?\b"
    r"|\b(?:final|first|second|third|technical|hr|managerial|coding|onsite|virtual|design|dsa)\s+round\b|\bverdict\b"
    r"|\bquestions?\s+asked\b|\basked\s+(?:in|at)\b|\binterviewed\b|\bsuperday\b|\bbar\s+raiser\b|\bmachine\s+coding\b"
    r"|\bcoderpad\b|\bpanel\s+interview\b")
_EXP_OUTCOME = re.compile(r"(?i)\boffer\b|\breject\w*|\bselected\b|\bghosted\b|\bppo\b|\bcleared\b|✅|❌")
_EXP_WEAK = re.compile(r"(?i)\binterview\w*|\bexperience\b|\bprocess\b|\bf2f\b|\bround\b|\btechnical\b|\bhr\b")
_ASK_START = re.compile(
    r"(?i)^\W*(?:any(?:one|body)?|has\s+any\w*|have\s+any\w*|did\s+any\w*|does\s+any\w*|do\s+any\w*"
    r"|is\s+(?:it|there|this|anyone)|are\s+(?:there|they|you|companies)|should\s+i|how\s+(?:to|do|does|did|long|much"
    r"|many|can|should|is|are)|what(?:'s|’s|\s+is|\s+are|\s+to|\s+should|\s+does|\s+do|\s+can|\s+would)|which|when"
    r"|where|why|who|can\s+(?:i|someone|anyone|you|we)|could\s+(?:someone|anyone|you)|would\s+(?:you|it)|need|needs"
    r"|help|looking\s+for|seeking|advice|tips?|suggest\w*|request\w*|guidance|confused|doubt|query|upcoming|preparing"
    r"|resources?|referral|rate\s+my|roast|vent|rant|share)\b"
    r"|(?i:^\W*(?:does|do|did|is|are|was|were|can|could|should|would|will|has|have)\b[^?]*\?)")
_ASK_ANY = re.compile(
    r"(?i)\b(?:needed|need\s+(?:help|advice|guidance|tips|suggestions?|insights?)|any\s+(?:tips|advice|suggestions?"
    r"|insights?|leads?|ideas?|help)|please\s+(?:help|suggest|guide|advise)|help\s+needed|question\s+bank"
    r"|what\s+to\s+expect|how\s+to\s+prepare|upcoming|looking\s+for|want\s+(?:some\s+)?(?:tips|advice|help|suggestions?)"
    r"|tips\s+(?:to|for|on)|(?:should|must)\s+know|look\s+like|do\s+(?:we|i)\s+need"
    r"|prep(?:aration)?\s+(?:tips|guide|help|resources|strategy|roadmap)|anyone|help|what\s+should|what\s+is\s+being"
    r"|how\s+(?:does|do|should|can|long|much|many)|tomorrow|tommorow|tmrw|any\s+chances?|chances|is\s+it\s+(?:worth|normal"
    r"|over|done)|any\s+(?:recent\s+)?(?:experiences?|updates?)|advice|(?:in\s+a|next|this)\s+week)\b")
_ASK_BODY = re.compile(
    r"(?i)\b(?:has|did|does|have)\s+any(?:one|body)\b|\bcan\s+(?:any(?:one|body)|someone)\b|\bcould\s+(?:any(?:one"
    r"|body)|someone|you)\b|\bplease\s+(?:share|help|suggest|guide|advise)\b|\bany\s+(?:ideas?|insights?|tips"
    r"|suggestions?|advice|help|leads?|info(?:rmation)?|pointers)\b|\bwhat\s+(?:should|can)\s+i\s+expect\b"
    r"|\bwhat\s+to\s+expect\b|\bhow\s+(?:should|do|can)\s+i\s+prepare\b|\blooking\s+for\s+(?:advice|guidance|tips"
    r"|suggestions|help)\b|\bneed\s+(?:advice|guidance|help|suggestions?|tips|insights?)\b"
    r"|\bi\s+have\s+(?:an?\s+|my\s+)?(?:upcoming|scheduled)\b|\bappreciate\s+(?:some\s+|any\s+|your\s+)?(?:guidance"
    r"|help|advice|suggestions?|inputs?)\b|\bwould\s+love\s+to\s+hear\b")
# Evidence that the author went through an interview (any one is required unless the title says so) ...
_CORE_MARKERS = [re.compile(rx, re.I | re.M) for rx in (
    r"\bround\s*[-#]?\s*(?:\d|one|two|three|four|i{1,3}|iv)\b|\b(?:first|second|third|fourth|final|1st|2nd|3rd|4th"
    r"|last)\s+round\b|^\s*(?:r|round)\s*\d\s*[:.)\-–]",
    r"\b(?:oa|online\s+assessment|(?:coding|technical|online|hackerrank|aptitude)\s+(?:assessment|test|round)"
    r"|hackerrank|codesignal|hackerearth|codility|mcqs?)\b",
    r"\b(?:was|were|got|been)\s+asked\b|\bquestions?\s+(?:asked|were)\b|\basked\s+(?:me|to|about|a|an|the)\b"
    r"|\binterviewer\s+(?:asked|gave|wanted|said)\b",
    r"\b(?:verdict|result|outcome)\s*[:\-–]\s*(?:selected|rejected|reject|offer\w*|pending|not\s+selected|cleared|hired"
    r"|no\s+offer|accepted|waiting|on\s+hold|passed|failed)\b|\bgot\s+(?:the\s+|an\s+)?offer\b|\b(?:got\s+)?rejected\b"
    r"|\bselected\b",
    r"\b(?:phone\s+screen\w*|onsite|on-site|virtual\s+onsite|superday|recruiter\s+(?:call|reached)"
    r"|technical\s+(?:round|interview))\b",
    r"\bsharing\s+my\b|\bi\s+(?:recently\s+)?(?:appeared|interviewed|attended)\b|\bi\s+(?:gave|took|had|cleared)\s+"
    r"(?:the\s+|my\s+|an?\s+)?(?:\w+\s+){0,2}?(?:oa|interview|onsite|loop|round|test|assessment)s?\b"
    r"|\bhere(?:'s|\s+is)\s+my\s+(?:\w+\s+){0,2}?experience\b",
)]
# A problem statement only shows an interview when the title or tags say it was asked in one.
_PROBLEM_MARKER = re.compile(
    r"\bproblem\s+statement\b|\bgiven\s+(?:an?\s+|two\s+|n\s+)?(?:array|arrays|string|strings|list|binary\s+tree|tree"
    r"|graph|integer|integers|matrix|grid|linked\s+list)\b|\bcomplete\s+the\s+function\b|\bconstraints?\s*:"
    r"|\bexample\s*\d*\s*:|\b(?:sample\s+)?(?:input|output)\s*:", re.I)
# ... and topical words that support it but also fill prep essays.
_TOPIC_MARKERS = [re.compile(rx, re.I) for rx in (
    r"\binterviewers?\b",
    r"\b(?:system\s+design|lld|hld|low[\s-]level\s+design|high[\s-]level\s+design|machine\s+coding)\b",
    r"\b(?:behaviou?ral|leadership\s+principles?|hiring\s+manager|bar\s+raiser|managerial|hr\s+round|culture\s+fit"
    r"|googleyness)\b",
    r"\b(?:dsa|leetcode\s+(?:easy|medium|hard)|(?:easy|medium|hard)\s+(?:level\s+)?(?:question|problem)"
    r"|time\s+complexity|space\s+complexity|dry\s+run|follow[\s-]?ups?|brute\s+force|optimi[sz]ed\s+(?:solution"
    r"|approach))\b",
)]
_ROLE_WORD = re.compile(r"(?i)\b(?:engineer|developer|sde\w*|swe\w*|intern\w*|analyst|scientist|mts|sse)\b")
_NOT_EXPERIENCE_TITLE = re.compile(
    r"(?i)\b(?:practice|roadmap|guide|resources|cheat\s*sheet|notes|patterns|template|tutorial|explained|study\s+plan"
    r"|must\s+do|top\s+\d+|list\s+of|compilation|megathread|thread|join\s+(?:our|my|the)|discord|telegram"
    r"|whatsapp\s+group|community|onboarding|rejoin)\b")
_LC_TAG_BONUS = {"online assessment": 2, "online-assessment": 2, "phone screening": 2, "phone-screening": 2,
                 "onsite": 2, "interview experience": 1, "interview-experience": 1}


def _experience_score(title, text, flair=None, bonus=0):
    title, body = _squash(title), text or ""
    strong = bool(_EXP_STRONG.search(title))
    weak = bool(_EXP_WEAK.search(title))
    score = (3 if strong else 0) + (2 if _EXP_OUTCOME.search(title) else 0) + (1 if weak else 0)
    if title.count("|") >= 2 or ("|" in title and (_COMPANIES.first(title) or _ROLE_WORD.search(title))):
        score += 1
    asking_title = bool(_ASK_START.search(title) or _ASK_ANY.search(title) or title.endswith("?"))
    score -= 4 if _ASK_START.search(title) else 0
    score -= 2 if _ASK_ANY.search(title) else 0
    score -= 2 if title.endswith("?") else 0
    score -= 2 if _NOT_EXPERIENCE_TITLE.search(title) else 0
    asking = bool(_ASK_BODY.search(body[:500]))
    score -= 3 if asking else 0
    sample = body[:8000]
    core = sum(1 for rx in _CORE_MARKERS if rx.search(sample))
    if (strong or weak or bonus) and _PROBLEM_MARKER.search(sample):
        core += 1
    topical = sum(1 for rx in _TOPIC_MARKERS if rx.search(sample))
    score += min(core, 2 if asking else 4) + min(topical, 2)
    if not core and not strong:
        score -= 3
    score -= 2 if len(body) < 200 else 1 if len(body) < 400 else 0
    flair = _flair_text(flair).lower()
    if re.search(r"interview[\s-]*exp", flair):
        score += 3
    elif re.search(r"\binterviews?\b", flair):
        score += 1
    elif re.search(r"\b(?:question|help|advice|discussion|rant|vent|meme|news|resume|general|career|suggestions?"
                   r"|tips)\b", flair):
        score -= 2
    return score + (0 if asking or asking_title else bonus)


def is_experience(title, text, flair=None):
    """True when the post reads like a first-hand interview experience, not a question about interviews."""
    return _experience_score(title, text, flair) >= 3


_TOPICS = [(name, re.compile(rx, re.I)) for name, rx in (
    ("OA", r"\b(?:oa|online\s+assessment|hackerrank|codesignal|hackerearth|codility)\b"),
    ("DSA", r"\b(?:dsa|data\s+structures?|algorithms?|leetcode)\b"),
    ("System Design", r"\b(?:system\s+design|hld|high[\s-]level\s+design)\b"),
    ("LLD", r"\b(?:lld|low[\s-]level\s+design|object[\s-]oriented\s+design)\b"),
    ("Machine Coding", r"\bmachine\s+coding\b"),
    ("Behavioral", r"\b(?:behaviou?ral|leadership\s+principles?|googleyness|culture\s+fit|bar\s+raiser|hiring\s+manager"
                   r"|managerial)\b"),
    ("HR", r"\bhr\s+(?:round|interview|discussion|call)\b"),
    ("Phone Screen", r"\b(?:phone\s+screen\w*|telephonic|screening\s+round)\b"),
    ("Referral", r"\b(?:referral|referred)\b"),
    ("On-campus", r"\bon[\s-]?campus\b"),
    ("Off-campus", r"\boff[\s-]?campus\b"),
)]
_GENERIC_TAGS = {"interview", "interviews", "interview experience", "interview experiences", "interview-experience",
                 "experiences", "experiences-qna", "experience", "discuss", "career", "leetcode"}


def _tags(source_tags, title, text):
    tags, seen = [], set()
    blob = f"{title}\n{text[:8000]}"
    for tag in list(source_tags or []) + [name for name, rx in _TOPICS if rx.search(blob)]:
        tag = _squash(tag)[:40]
        if tag and tag.lower() not in _GENERIC_TAGS and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags[:15]


# ------------------------------------------------------------------------------------------------- classify


def classify(title, text, flair=None, *, company_hint=None):
    """Rule-based classification of one interview post.

    title/text: post title and plain-text body; flair: Reddit flair or source tags (str or list of str).
    company_hint: a company named by the source itself (e.g. a LeetCode company tag), used when the title, flair and
    body labels name none. Returns {"company", "level", "role", "location", "yoe", "outcome"}; level is one of
    LEVELS, role one of ROLES, outcome one of OUTCOMES, company/location/yoe may be None.
    """
    title = _squash(title)
    body = str(text or "")
    flair = _flair_text(flair)
    head = body[:6000]
    labels = _labels(head)
    company = _company(title, flair, labels, head, company_hint)
    role_labels = " | ".join(labels.get("role", []))
    yoe = _yoe(title, role_labels, head[:3000])

    def level():
        for segment in (title, flair, role_labels):
            if segment and _INTERN.search(segment):
                return "Intern"
            found = _first_level(segment, company) if segment else None
            if found:
                return found
        found = _first_level(head[:2500], company, strong=False)
        if found:
            return found
        if _INTERN_BODY.search(head[:2500]):
            return "Intern"
        if any(segment and _NEW_GRAD.search(segment) for segment in (title, flair, role_labels)):
            return "New grad"
        if yoe is not None:
            return "SDE1" if yoe < 2 else "SDE2" if yoe < 5 else "SDE3"
        return "New grad" if _NEW_GRAD.search(head[:2500]) else "Other"

    location = region = None
    for segment in (title, flair, " | ".join(labels.get("location", [])), head[:800]):
        hits = _LOCATIONS.find_all(segment)
        location = next((name for _, name in hits if name not in _REGIONS), None)
        if location:
            break
        region = region or (hits[0][1] if hits else None)
    location = location or region
    return {
        "company": company,
        "level": level(),
        "role": _role(title, flair, labels, head, company),
        "location": location,
        "yoe": yoe,
        "outcome": _outcome(title, labels, body),
    }


# -------------------------------------------------------------------------------------------------- storage


def _item(source, native_id, url, title, content, cls, posted_at, score, comments, source_tags, summary=None):
    content = content or ""
    summary = summary if summary is not None else _summary(content)
    return {
        "id": f"{source}:{native_id}", "source": source, "url": url, "title": _squash(title)[:300],
        "company": cls["company"], "level": cls["level"], "role": cls["role"], "location": cls["location"],
        "yoe": cls["yoe"], "outcome": cls["outcome"], "posted_at": posted_at, "score": score, "comments": comments,
        "summary": summary, "content": content, "tags": json.dumps(_tags(source_tags, title, content or summary)),
    }


def _upsert(items):
    """Insert or update rows keyed by id or url. first_seen is set once; score/comments/content only change when the
    new value is present. Returns the number of new rows."""
    new = 0
    stamp = db.now()
    with db.connect() as conn:
        for item in items:
            row = conn.execute("SELECT id FROM experiences WHERE id=? OR url=? ORDER BY id=? DESC LIMIT 1",
                               (item["id"], item["url"], item["id"])).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO experiences (id, source, url, title, company, level, role, location, yoe, outcome, "
                    "posted_at, first_seen, score, comments, summary, content, tags) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (item["id"], item["source"], item["url"], item["title"], item["company"], item["level"],
                     item["role"], item["location"], item["yoe"], item["outcome"], item["posted_at"], stamp,
                     item["score"], item["comments"], item["summary"], item["content"] or None, item["tags"]),
                )
                new += 1
                continue
            conn.execute(
                "UPDATE experiences SET "
                "url=CASE WHEN EXISTS (SELECT 1 FROM experiences WHERE url=? AND id<>?) THEN url ELSE ? END, "
                "title=?, company=?, level=?, role=?, location=?, yoe=?, outcome=?, "
                "posted_at=COALESCE(?, posted_at), score=COALESCE(?, score), comments=COALESCE(?, comments), "
                "summary=CASE WHEN ? IS NOT NULL OR content IS NULL THEN ? ELSE summary END, "
                "content=COALESCE(?, content), tags=? WHERE id=?",
                (item["url"], row["id"], item["url"], item["title"], item["company"], item["level"], item["role"],
                 item["location"], item["yoe"], item["outcome"], item["posted_at"], item["score"], item["comments"],
                 item["content"] or None, item["summary"], item["content"] or None, item["tags"], row["id"]),
            )
    return new


def _known(source):
    """{id: has_content} for rows already stored for `source`."""
    with db.connect() as conn:
        rows = conn.execute("SELECT id, length(COALESCE(content, '')) > 0 AS has FROM experiences WHERE source=?",
                            (source,))
        return {row["id"]: bool(row["has"]) for row in rows}


def _stored_content(ids):
    ids, out = list(ids), {}
    with db.connect() as conn:
        for start in range(0, len(ids), 400):
            chunk = ids[start:start + 400]
            rows = conn.execute(f"SELECT id, content FROM experiences WHERE id IN ({','.join('?' * len(chunk))})", chunk)
            out.update({row["id"]: row["content"] for row in rows if row["content"]})
    return out


def _row(row, with_content=False):
    item = dict(row)
    try:
        item["tags"] = json.loads(item.get("tags") or "[]")
    except ValueError:
        item["tags"] = []
    if not with_content:
        item.pop("content", None)
    return item


def _norm_level(value):
    key = _key(value)
    aliases = {"sde1": "SDE1", "sdei": "SDE1", "sde2": "SDE2", "sdeii": "SDE2", "sde3": "SDE3",
               "sdeiii": "SDE3", "intern": "Intern", "internship": "Intern", "newgrad": "New grad",
               "fresher": "New grad", "other": "Other"}
    return aliases.get(key) or next((level for level in LEVELS if _key(level) == key), None)


def _many(value, normalise):
    if value is None or value == "":
        return []
    parts = re.split(r"\s*,\s*", value) if isinstance(value, str) else list(value)
    return [item for item in dict.fromkeys(normalise(part) for part in parts if part) if item]


_SORTS = {
    "recent": "COALESCE(posted_at, first_seen) DESC, id DESC",
    "new": "first_seen DESC, COALESCE(posted_at, first_seen) DESC, id DESC",
    "top": "COALESCE(score, 0) DESC, COALESCE(posted_at, first_seen) DESC, id DESC",
    "comments": "COALESCE(comments, 0) DESC, COALESCE(posted_at, first_seen) DESC, id DESC",
}


def query(company=None, level=None, source=None, q=None, new_since=None, limit=50, offset=0, sort="recent"):
    """Filtered page of experiences: {"items": [...rows without content...], "total": int}.

    company: case-insensitive exact match on the normalised name (aliases accepted: 'aws' finds Amazon).
    level / source: a value, a comma-separated string or a list. q: every word must appear in title, summary or
    company. new_since: ISO timestamp; only rows first seen after it. sort: recent | new | top | comments.
    """
    ensure_schema()
    where, params = [], []
    if company and _squash(company):
        where.append("company = ? COLLATE NOCASE")
        params.append(normalize_company(company) or _squash(company))
    for column, values in (("level", _many(level, _norm_level)),
                           ("source", _many(source, lambda s: _squash(s).lower()))):
        if values:
            where.append(f"{column} IN ({','.join('?' * len(values))})")
            params += values
    for term in _squash(q).split()[:8]:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"
        where.append("(title LIKE ? ESCAPE '\\' OR summary LIKE ? ESCAPE '\\' OR company LIKE ? ESCAPE '\\')")
        params += [like, like, like]
    since = _iso(new_since) if new_since else None
    if since:
        where.append("first_seen > ?")
        params.append(since)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    try:
        limit, offset = max(1, min(int(limit or 50), 500)), max(0, int(offset or 0))
    except (TypeError, ValueError):
        limit, offset = 50, 0
    with db.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM experiences {clause}", params).fetchone()[0]
        rows = conn.execute(f"SELECT {_LIST_COLUMNS} FROM experiences {clause} ORDER BY {_SORTS.get(sort, _SORTS['recent'])} "
                            "LIMIT ? OFFSET ?", params + [limit, offset]).fetchall()
    return {"items": [_row(row) for row in rows], "total": total}


def get(exp_id):
    """Full row including content, or None."""
    ensure_schema()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM experiences WHERE id=?", (exp_id,)).fetchone()
    return _row(row, with_content=True) if row else None


def facets():
    """{"companies": [[name, count], ...] by count desc, "levels": [[level, count]] in LEVELS order,
    "sources": [[source, count]] by count desc}."""
    ensure_schema()
    with db.connect() as conn:
        companies = conn.execute(
            "SELECT company, COUNT(*) AS n FROM experiences WHERE COALESCE(company, '') <> '' "
            "GROUP BY company COLLATE NOCASE ORDER BY n DESC, company COLLATE NOCASE").fetchall()
        levels = dict(conn.execute("SELECT level, COUNT(*) FROM experiences GROUP BY level").fetchall())
        sources = conn.execute("SELECT source, COUNT(*) AS n FROM experiences GROUP BY source ORDER BY n DESC, source")
        sources = sources.fetchall()
    order = list(LEVELS) + sorted(str(level) for level in levels if level not in LEVELS)
    return {
        "companies": [[row[0], row[1]] for row in companies],
        "levels": [[level, levels[level]] for level in order if level in levels],
        "sources": [[row[0], row[1]] for row in sources],
    }


def count_new(since_iso):
    """Rows first seen after `since_iso` (ISO timestamp or epoch); every row when it is empty or invalid."""
    ensure_schema()
    since = _iso(since_iso) if since_iso else None
    with db.connect() as conn:
        if since:
            return conn.execute("SELECT COUNT(*) FROM experiences WHERE first_seen > ?", (since,)).fetchone()[0]
        return conn.execute("SELECT COUNT(*) FROM experiences").fetchone()[0]


def for_company(company, limit=5):
    """Latest experiences at one company: {"company": normalised name, "items": [...], "total": int}."""
    ensure_schema()
    name = normalize_company(company)
    if not name:
        return {"company": None, "items": [], "total": 0}
    return {"company": name, **query(company=name, limit=limit)}


# -------------------------------------------------------------------------------------------------- fetching


class _OutOfTime(Exception):
    pass


class _Blocked(Exception):
    pass


class _Run:
    """Per-source state for one refresh: collected items, notes, deadline and request pacing."""

    def __init__(self, source, max_items, deadline):
        self.source, self.max_items, self.deadline = source, max_items, deadline
        self.items, self.notes, self.error = [], [], None
        self.stored = {}
        self._last = 0.0

    def left(self):
        return self.deadline - time.monotonic()

    def full(self):
        return len(self.items) >= self.max_items

    def pace(self, gap):
        wait = self._last + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()


def _session(headers):
    session = requests.Session()
    session.headers.update(headers)
    return session


def _request(run, session, method, url, gap=0.6, retries=2, min_left=4.0, **kwargs):
    """One polite request: at least `gap` seconds after the previous one for this source, retried with backoff on
    429/5xx, never started when fewer than `min_left` seconds remain."""
    response = None
    for attempt in range(retries + 1):
        if run.left() < min_left:
            raise _OutOfTime()
        run.pace(gap)
        response = session.request(method, url, timeout=min(TIMEOUT, max(3.0, run.left() - 1)), **kwargs)
        if response.status_code not in (429, 500, 502, 503, 504) or attempt == retries:
            return response
        try:
            delay = float(response.headers.get("Retry-After") or 0) or 2.0 * (attempt + 1)
        except ValueError:
            delay = 2.0 * (attempt + 1)
        if delay > min(20.0, run.left() - 5):
            return response
        time.sleep(delay)
    return response


def _too_old(posted):
    return bool(posted) and posted < _iso(datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS))


# --- LeetCode Discuss

_LC_ENDPOINT = "https://leetcode.com/graphql/"
_LC_HEADERS = {"User-Agent": BROWSER_UA, "Accept": "application/json", "Accept-Language": "en-US,en;q=0.9",
               "Content-Type": "application/json", "Origin": "https://leetcode.com",
               "Referer": "https://leetcode.com/discuss/"}
_LC_LIST = (
    "query discussPostItems($orderBy: ArticleOrderByEnum, $keywords: [String]!, $tagSlugs: [String!], $skip: Int, "
    "$first: Int) { ugcArticleDiscussionArticles(orderBy: $orderBy, keywords: $keywords, tagSlugs: $tagSlugs, "
    "skip: $skip, first: $first) { totalNum pageInfo { hasNextPage } edges { node { uuid title slug summary createdAt "
    "topicId status canSee reactions { count reactionType } tags { name slug tagType } "
    "topic { id topLevelCommentCount } } } } }")
_LC_LEVEL_SEARCHES = ("SDE 1", "SDE 2", "SDE 3", "new grad", "fresher", "L3", "L4", "L5", "E4", "off campus")
_LC_COMPANY_SEARCHES = (
    "Amazon", "Google", "Microsoft", "Meta", "Flipkart", "Uber", "Atlassian", "Walmart", "Goldman Sachs", "PhonePe",
    "Salesforce", "Adobe", "Oracle", "Swiggy", "Zomato", "Razorpay", "Intuit", "DE Shaw", "Rippling", "Sprinklr",
    "Media.net", "Arcesium", "Tower Research", "LinkedIn", "Nvidia", "Qualcomm", "Samsung", "Paytm", "CRED", "Meesho",
    "Zepto", "Stripe", "Visa", "JP Morgan", "Morgan Stanley", "Cisco", "Apple", "Netflix", "ByteDance", "Twitter")
_LC_HIDDEN = {"deleted", "hidden", "draft", "offline", "muted"}


def _lc_graphql(run, session, operation, query, variables):
    payload = {"operationName": operation, "query": query, "variables": variables}
    response = _request(run, session, "POST", _LC_ENDPOINT, gap=0.5, json=payload)
    if response.status_code == 403 and not session.cookies.get("csrftoken"):
        # Anonymous queries need no CSRF token today; if LeetCode starts asking, pick one up from the page and retry.
        _request(run, session, "GET", "https://leetcode.com/discuss/", gap=0.5)
        token = session.cookies.get("csrftoken")
        if token:
            session.headers["x-csrftoken"] = token
        response = _request(run, session, "POST", _LC_ENDPOINT, gap=0.5, json=payload)
    try:
        body = response.json()
    except ValueError:
        body = {}
    errors = "; ".join(str(error.get("message")) for error in body.get("errors") or [] if isinstance(error, dict))
    if not response.ok:
        raise RuntimeError(f"LeetCode HTTP {response.status_code}{': ' + errors if errors else ''}"[:200])
    if errors and not body.get("data"):
        raise RuntimeError(f"LeetCode GraphQL: {errors}"[:200])
    return body.get("data") or {}


def _lc_list(run, session, keyword, order, skip, first):
    data = _lc_graphql(run, session, "discussPostItems", _LC_LIST, {
        "orderBy": order, "keywords": [keyword], "tagSlugs": ["interview"], "skip": skip, "first": first})
    block = data.get("ugcArticleDiscussionArticles") or {}
    nodes = [edge["node"] for edge in block.get("edges") or [] if isinstance(edge, dict) and edge.get("node")]
    return nodes, bool((block.get("pageInfo") or {}).get("hasNextPage"))


def _lc_details(run, session, topic_ids):
    parts = " ".join(f'p{i}: ugcArticleDiscussionArticle(topicId: "{int(tid)}") {{ topicId content contentFormat }}'
                     for i, tid in enumerate(topic_ids))
    data = _lc_graphql(run, session, "discussPostDetails", f"query discussPostDetails {{ {parts} }}", {})
    return {str(post["topicId"]): post for post in data.values() if isinstance(post, dict) and post.get("topicId")}


def _lc_item(node, text):
    """Experience row for a LeetCode post node and its cleaned body, or None when it is not an experience."""
    title = _squash(node.get("title"))
    tags = [tag for tag in node.get("tags") or [] if isinstance(tag, dict) and tag.get("name")]
    names = [tag["name"] for tag in tags]
    if not title or not text:
        return None
    # LeetCode tag names are free-form (question posts get "interview experience" too), so only a few count, weakly.
    bonus = min(2, sum(_LC_TAG_BONUS.get(name.lower(), 0) for name in names))
    if _experience_score(title, text, None, bonus) < 3:
        return None
    companies = [tag["name"] for tag in tags
                 if (tag.get("tagType") or "").upper() == "COMPANY" and _key(tag["name"]) not in _NOT_COMPANIES]
    cls = classify(title, text, names, company_hint=companies[0] if companies else None)
    tid, slug = str(node["topicId"]), node.get("slug") or ""
    upvotes = sum(_int(r.get("count")) or 0 for r in node.get("reactions") or []
                  if isinstance(r, dict) and (r.get("reactionType") or "").upper() == "UPVOTE")
    return _item("leetcode", tid, f"https://leetcode.com/discuss/post/{tid}/{slug + '/' if slug else ''}", title,
                 text, cls, _iso(node.get("createdAt")), upvotes, _int((node.get("topic") or {}).get(
                     "topLevelCommentCount")), names)


def _fetch_leetcode(run):
    session = _session(_LC_HEADERS)
    pool, order = {}, []

    def add(nodes):
        for node in nodes:
            tid = str(node.get("topicId") or "")
            if not tid or tid in pool or node.get("canSee") is False:
                continue
            if str(node.get("status") or "").lower() in _LC_HIDDEN or _too_old(_iso(node.get("createdAt"))):
                continue
            pool[tid] = node
            order.append(tid)

    listing_until = time.monotonic() + max(20.0, run.left() * 0.4)
    for page in range(max(1, math.ceil(run.max_items / 50))):
        nodes, more = _lc_list(run, session, "", "MOST_RECENT", page * 50, 50)
        add(nodes)
        if not more:
            break
    # Keyword searches: levels by relevance (recency-ordered keyword search is fuzzy), companies newest first.
    streams = []
    searches = [(word, "MOST_RELEVANT") for word in _LC_LEVEL_SEARCHES]
    searches += [(word, "MOST_RECENT") for word in _LC_COMPANY_SEARCHES]
    for keyword, order_by in searches:
        if time.monotonic() > listing_until or len(order) + sum(map(len, streams)) >= 3 * run.max_items:
            break
        try:
            streams.append(_lc_list(run, session, keyword, order_by, 0, 25)[0])
        except (requests.RequestException, RuntimeError) as exc:
            run.notes.append(f"search {keyword!r} failed: {exc}"[:160])
    for i in range(max(map(len, streams), default=0)):
        add(stream[i] for stream in streams if i < len(stream))

    candidates = []
    for tid in order:
        node = pool[tid]
        names = [str(tag.get("name") or "").lower() for tag in node.get("tags") or [] if isinstance(tag, dict)]
        bonus = min(2, sum(_LC_TAG_BONUS.get(name, 0) for name in names))
        if _experience_score(node.get("title"), _clean(node.get("summary")), None, bonus) > -3:
            candidates.append(tid)
    have = _stored_content(f"leetcode:{tid}" for tid in candidates if run.stored.get(f"leetcode:{tid}"))
    read = unread = 0
    for start in range(0, len(candidates), 10):
        if run.full():
            break
        chunk = candidates[start:start + 10]
        missing = [tid for tid in chunk if f"leetcode:{tid}" not in have]
        details = {}
        if missing:
            try:
                details = _lc_details(run, session, missing)
            except _OutOfTime:
                unread = len(candidates) - start
                break
            except (requests.RequestException, RuntimeError, ValueError) as exc:
                run.notes.append(f"post bodies failed: {exc}"[:160])
        for tid in chunk:
            post = details.get(tid) or {}
            text = have.get(f"leetcode:{tid}") or _clean(post.get("content"), str(post.get("contentFormat") or "").lower())
            read += 1
            item = _lc_item(pool[tid], text) if text else None
            if item:
                run.items.append(item)
                if run.full():
                    break
    run.notes.append(f"{len(pool)} posts listed, {len(candidates)} after the question filter, {read} read"
                     + (f", {unread} left for the next refresh (time budget)" if unread else ""))


# --- Reddit

_REDDIT_SEARCHES = (
    ("developersIndia", 'flair_name:"Interviews"'),
    ("developersIndia", "interview experience"),
    ("leetcode", "interview experience"),
    ("csMajors", "interview experience"),
    ("cscareerquestions", "interview experience"),
    ("leetcode", "onsite OR OA OR offer"),
    ("developersIndia", "SDE interview"),
    ("cscareerquestionsEU", "interview experience"),
)
_PULLPUSH = "https://api.pullpush.io/reddit/search/submission/"
_PULLPUSH_SEARCHES = (
    ("developersIndia", "interview experience"),
    ("leetcode", "interview experience"),
    ("csMajors", "interview experience"),
    ("cscareerquestions", "interview experience"),
    ("developersIndia", "SDE interview"),
    ("leetcode", "onsite"),
    ("cscareerquestionsEU", "interview experience"),
)


def _reddit_posts(payload):
    children = ((payload or {}).get("data") or {}).get("children") or []
    return [child["data"] for child in children if isinstance(child, dict) and child.get("kind") == "t3"]


def _reddit_token(run, session):
    client_id, secret = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not (client_id and secret):
        return None
    try:
        response = _request(run, session, "POST", "https://www.reddit.com/api/v1/access_token", gap=1.0,
                            auth=(client_id, secret), data={"grant_type": "client_credentials"})
        if response.ok and response.json().get("access_token"):
            return response.json()["access_token"]
        run.notes.append(f"Reddit OAuth token refused (HTTP {response.status_code})")
    except (requests.RequestException, ValueError) as exc:
        run.notes.append(f"Reddit OAuth token failed: {exc}"[:160])
    return None


def _reddit_search(run, session, sub, query, token=None):
    """Newest matching posts from Reddit's search JSON; raises _Blocked when every endpoint refuses us."""
    params = {"q": query, "restrict_sr": 1, "sort": "new", "t": "all", "limit": 100, "raw_json": 1, "type": "link"}
    if token:
        response = _request(run, session, "GET", f"https://oauth.reddit.com/r/{sub}/search", gap=1.0, params=params,
                            headers={"Authorization": f"bearer {token}"}, allow_redirects=False)
        if response.status_code != 200:
            raise _Blocked(f"oauth.reddit.com HTTP {response.status_code}")
        return _reddit_posts(response.json())
    failures = []
    for host in ("https://www.reddit.com", "https://old.reddit.com"):
        # Anonymous JSON allows about 10 requests a minute.
        response = _request(run, session, "GET", f"{host}/r/{sub}/search.json", gap=6.0, params=params,
                            allow_redirects=False)
        if response.status_code == 200 and "json" in response.headers.get("content-type", ""):
            return _reddit_posts(response.json())
        wall = " login wall" if response.is_redirect and "login" in response.headers.get("location", "") else ""
        failures.append(f"{host[8:]} HTTP {response.status_code}{wall}")
    raise _Blocked("; ".join(failures))


def _reddit_item(post):
    """Experience row for a Reddit submission (Reddit or PullPush JSON), or None."""
    if not isinstance(post, dict) or post.get("over_18") or post.get("removed_by_category") or post.get("is_self") is False:
        return None
    raw = (post.get("selftext") or "").strip()
    pid = str(post.get("id") or "")
    if not pid or raw in ("[removed]", "[deleted]") or len(raw) < 80:
        return None
    title = _squash(html.unescape(post.get("title") or ""))
    text, flair, sub = _clean(raw), _squash(post.get("link_flair_text")), str(post.get("subreddit") or "")
    if not is_experience(title, text, flair):
        return None
    cls = classify(title, text, flair)
    if not cls["location"] and sub.lower() == "developersindia":
        cls["location"] = "India"
    permalink = post.get("permalink") or f"/comments/{pid}/"
    url = permalink if permalink.startswith("http") else "https://www.reddit.com" + permalink
    return _item("reddit", pid, url, title, text, cls, _iso(post.get("created_utc")), _int(post.get("score")),
                 _int(post.get("num_comments")), [f"r/{sub}"] + ([flair] if flair else []))


def _fetch_reddit(run):
    session = _session({"User-Agent": REDDIT_UA, "Accept": "application/json"})
    posts = {}

    def add(batch):
        for post in batch:
            if isinstance(post, dict) and post.get("id") and not _too_old(_iso(post.get("created_utc"))):
                posts.setdefault(str(post["id"]), post)

    token = _reddit_token(run, session)
    blocked = None
    for sub, query in _REDDIT_SEARCHES:
        if run.left() < 10 or len(posts) >= 3 * run.max_items:
            break
        try:
            add(_reddit_search(run, session, sub, query, token))
        except _Blocked as exc:
            blocked = str(exc)
            break
        except (requests.RequestException, ValueError) as exc:
            run.notes.append(f"r/{sub} search failed: {exc}"[:160])
    if blocked:
        run.notes.append(f"reddit.com refused anonymous access ({blocked}); used the PullPush archive "
                         "(api.pullpush.io), which lags Reddit by a few weeks")
        failures, answered = [], 0
        for sub, query in _PULLPUSH_SEARCHES:
            if run.left() < 15:
                break
            try:
                response = _request(run, session, "GET", _PULLPUSH, gap=1.0, retries=0, min_left=15.0,
                                    params={"subreddit": sub, "q": query, "size": 100, "sort": "desc",
                                            "sort_type": "created_utc"})
                response.raise_for_status()
                add(response.json().get("data") or [])
                answered += 1
            except _OutOfTime:
                break
            except (requests.RequestException, ValueError) as exc:
                failures.append(f"r/{sub} {type(exc).__name__}")
        if failures:
            run.notes.append("PullPush failures: " + ", ".join(failures))
        if not answered:
            run.error = f"reddit.com blocked ({blocked}) and the PullPush archive did not answer"
    for post in sorted(posts.values(), key=lambda p: p.get("created_utc") or 0, reverse=True):
        if run.full():
            break
        item = _reddit_item(post)
        if item:
            run.items.append(item)
    run.notes.append(f"{len(posts)} posts screened")


# --- GeeksforGeeks

_GFG_BASE = "https://www.geeksforgeeks.org"
_GFG_CATEGORY = _GFG_BASE + "/category/experiences/interview-experiences/"
_GFG_TAGS = ("amazon", "microsoft", "google", "flipkart", "walmart", "adobe", "goldman-sachs", "uber", "atlassian",
             "oracle", "intuit", "de-shaw", "paytm", "samsung", "morgan-stanley", "jp-morgan", "visa", "phonepe",
             "swiggy", "salesforce")
_GFG_HEADERS = {"User-Agent": BROWSER_UA, "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9"}
_GFG_DETAILS_PER_RUN = 150


def _next_data(page):
    """pageProps from a Next.js page's __NEXT_DATA__ script ({} when absent)."""
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page or "", re.S)
    if not match:
        return {}
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return {}
    return (data.get("props") or {}).get("pageProps") or {}


def _gfg_listing(run, session, url):
    response = _request(run, session, "GET", url, gap=0.6)
    if response.status_code == 404:
        return []
    response.raise_for_status()
    articles = (_next_data(response.text).get("tagCategoryArticlesData") or {}).get("article") or []
    keep = []
    for article in articles:
        if not isinstance(article, dict) or not article.get("article_id") or not article.get("article_link"):
            continue
        tags = {str(tag.get("tag_name") or "").lower() for tag in article.get("article_tags") or [] if isinstance(tag, dict)}
        if re.search(r"(?i)\b(?:exam|entrance)\b", article.get("article_title") or "") and not re.search(
                r"(?i)\binterview", article.get("article_title") or ""):
            continue  # competitive-exam write-ups share the archive
        if "interview experiences" in tags or "/interview-experiences/" in article["article_link"]:
            keep.append(article)
    return keep


def _gfg_detail(run, session, url):
    response = _request(run, session, "GET", url, gap=0.6)
    response.raise_for_status()
    props = _next_data(response.text)
    post = props.get("postDataFromWriteApi") or {}
    body = post.get("post_content") or "".join(part for part in props.get("articleContentArray") or []
                                                if isinstance(part, str))
    likes = post.get("like_count") if post.get("like_count") is not None else props.get("postLikeCount")
    return {"content": _clean(body, "html"), "likes": _int(likes),
            "posted": _iso(post.get("publish_date") or post.get("post_created_date"), _IST)}


def _gfg_item(article, detail=None, stored=None):
    """Experience row for a GeeksforGeeks archive entry plus its fetched page (detail) or stored body."""
    title = _squash(html.unescape(article.get("article_title") or ""))
    if not title:
        return None
    tags = [tag["tag_name"] for tag in article.get("article_tags") or [] if isinstance(tag, dict) and tag.get("tag_name")]
    excerpt = _clean(article.get("article_excrpt"))
    detail = detail or {}
    content = detail.get("content") or stored or ""
    cls = classify(title, content or excerpt, tags)
    # Listing pages only carry last_modified_at (IST); keep the publish date from an earlier page fetch.
    posted = detail.get("posted") or (None if stored else _iso(article.get("last_modified_at"), _IST))
    return _item("gfg", str(article["article_id"]), article["article_link"], title, content, cls, posted,
                 detail.get("likes"), None, tags, summary=_summary(content) if content else _summary(excerpt))


def _fetch_gfg(run):
    session = _session(_GFG_HEADERS)
    budget = run.left()
    entries = {}
    for page in range(1, max(1, math.ceil(run.max_items / 2 / 15)) + 1):
        articles = _gfg_listing(run, session, _GFG_CATEGORY if page == 1 else f"{_GFG_CATEGORY}page/{page}/")
        if not articles:
            break
        for article in articles:
            entries.setdefault(str(article["article_id"]), article)
    failed = []
    for slug in _GFG_TAGS:
        if len(entries) >= run.max_items or run.left() < budget * 0.6:
            break
        try:
            for article in _gfg_listing(run, session, f"{_GFG_BASE}/tag/{slug}/"):
                entries.setdefault(str(article["article_id"]), article)
        except requests.RequestException as exc:
            failed.append(f"tag {slug}: {type(exc).__name__}")
    chosen = list(entries.items())[:run.max_items]
    have = _stored_content(f"gfg:{key}" for key, _ in chosen if run.stored.get(f"gfg:{key}"))
    fetched = skipped = 0
    for key, article in chosen:
        detail = None
        if f"gfg:{key}" not in have:
            if fetched < _GFG_DETAILS_PER_RUN and run.left() > 8:
                try:
                    detail = _gfg_detail(run, session, article["article_link"])
                    fetched += 1
                except _OutOfTime:
                    skipped += 1
                except (requests.RequestException, ValueError) as exc:
                    failed.append(f"page {key}: {type(exc).__name__}")
            else:
                skipped += 1
        item = _gfg_item(article, detail, have.get(f"gfg:{key}"))
        if item:
            run.items.append(item)
    run.notes.append(f"{len(entries)} archive entries, {fetched} pages read"
                     + (f", {skipped} stored with the excerpt only (read on a later refresh)" if skipped else ""))
    if failed:
        run.notes.append(f"{len(failed)} requests failed (" + ", ".join(failed[:5]) + (", ..." if len(failed) > 5 else "")
                         + ")")


# --- refresh

_FETCHERS = {"leetcode": _fetch_leetcode, "reddit": _fetch_reddit, "gfg": _fetch_gfg}
_refresh_lock = threading.Lock()
_network_ready = False


def _run_source(source, max_items, deadline):
    started = time.monotonic()
    run = _Run(source, max_items, deadline)
    result = {"fetched": 0, "new": 0, "error": None, "note": None, "seconds": 0.0}
    try:
        run.stored = _known(source)
        _FETCHERS[source](run)
    except _OutOfTime:
        run.notes.append("stopped at the time budget")
    except Exception as exc:  # a broken source must not take the others down
        run.error = f"{type(exc).__name__}: {exc}"[:300]
    try:
        result["new"] = _upsert(run.items)
        result["fetched"] = len(run.items)
    except Exception as exc:
        run.error = f"saving failed: {type(exc).__name__}: {exc}"[:300]
    result.update(error=run.error, note="; ".join(run.notes) or None, seconds=round(time.monotonic() - started, 1))
    return result


def refresh(max_per_source=300, time_budget=180):
    """Fetch, classify and upsert interview experiences from every source, one thread per source (requests to a
    single host stay sequential and paced). Returns {source: {"fetched", "new", "error", "note", "seconds"}}.
    'fetched' counts experiences kept this run, 'new' those not stored before."""
    global _network_ready
    ensure_schema()
    blank = {"fetched": 0, "new": 0, "error": None, "note": None, "seconds": 0.0}
    if not _refresh_lock.acquire(blocking=False):
        return {source: dict(blank, error="refresh already running") for source in SOURCES}
    try:
        if not _network_ready:
            try:  # truststore for the corporate proxy; the server has normally done this at startup already
                from .config import setup_environment
                setup_environment()
            except Exception:
                pass
            _network_ready = True
        max_items = max(1, int(max_per_source))
        deadline = time.monotonic() + max(15.0, float(time_budget))
        with ThreadPoolExecutor(max_workers=len(SOURCES), thread_name_prefix="experiences") as pool:
            futures = {source: pool.submit(_run_source, source, max_items, deadline) for source in SOURCES}
            return {source: future.result() for source, future in futures.items()}
    finally:
        _refresh_lock.release()

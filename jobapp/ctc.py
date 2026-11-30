"""Stated pay (CTC) in Indian lakhs per annum (LPA), read from job-post wording or structured API values.

1 LPA = INR 1,00,000 a year, so INR 12,00,000/yr = 12.0. parse() reads wording ("12-18 LPA", "₹45,000 per month",
"$80k-$120k", ...), from_fields() reads structured API values and fields() returns the ctc_min / ctc_max / ctc_text keys
of a job dict, preferring structured salary data over the description.

A number only counts as pay when it sits next to a currency (₹, Rs, INR, $, USD, €, £, ...), an Indian unit (LPA, lakh,
crore, p.a.) or right after a pay keyword (salary, CTC, compensation, ...). Experience ranges, funding and revenue,
head counts, benefits (bonus, allowance, insurance, learning budget), dates, phone numbers and percentages are skipped,
and so are foreign-currency ranges scoped to another country ("US base salary range", "if located in New York").
"""
import re

# Approximate INR per unit of each currency (late 2026). Good enough to filter "CTC >= N LPA"; not for accounting.
INR_PER_UNIT = {"INR": 1.0, "USD": 85.0, "EUR": 92.0, "GBP": 108.0, "CAD": 62.0, "AUD": 56.0, "SGD": 64.0, "AED": 23.0}
# Pay period -> periods per year (full time: 52 weeks, 260 working days, 2080 hours).
PER_YEAR = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}
# Results outside this band (in LPA) are misreads, not salaries.
MIN_LPA, MAX_LPA = 0.5, 500.0
# A bare number this small after a pay keyword ("CTC: 12-15") is already in lakhs.
BARE_LAKHS_MAX = 200
TEXT_LIMIT = 120
LAKH = 1e5

_CURRENCY_TOKENS = {
    "₹": "INR", "rs": "INR", "inr": "INR", "rupee": "INR", "rupees": "INR",
    "$": "USD", "usd": "USD", "us$": "USD", "dollar": "USD", "dollars": "USD",
    "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR",
    "£": "GBP", "gbp": "GBP",
    "cad": "CAD", "c$": "CAD", "ca$": "CAD",
    "aud": "AUD", "a$": "AUD", "au$": "AUD",
    "sgd": "SGD", "s$": "SGD", "sg$": "SGD",
    "aed": "AED",
}
_MAGNITUDE = {"lpa": "lakh", "lakh": "lakh", "lakhs": "lakh", "lac": "lakh", "lacs": "lakh", "l": "lakh",
              "cr": "crore", "crore": "crore", "crores": "crore", "k": "thousand", "thousand": "thousand",
              "m": "million", "mn": "million", "million": "million", "b": "billion", "bn": "billion",
              "billion": "billion"}
_MULTIPLIER = {"lakh": 1e5, "crore": 1e7, "thousand": 1e3, "million": 1e6}
_INTERVALS = (("hour", r"hour|\bhrs?\b|\bph\b|p\.\s?h\b"), ("day", r"day|daily"), ("week", r"week|\bwk"),
              ("month", r"month|\bmo\b|\bmth|\bpm\b|p\.\s?m\b"),
              ("year", r"year|annu|anum|\byr|\bpa\b|p\.\s?a\b"))

_CUR = (r"(?:(?<![a-z])(?:us|ca|au|sg)[ \t]?\$|(?<![a-z])[cas]\$|[₹$€£]"
        r"|(?<![a-z])(?:rs\.?|inr|usd|eur|gbp|cad|aud|sgd|aed)(?![a-z]))")
# An amount: optional currency, a number (Indian or western digit grouping, "35,3k" decimal comma) and a magnitude.
_AMOUNT = re.compile(
    r"(?:(?P<cur>" + _CUR + r")[ \t]?)?(?(cur)|(?<![\w.,+]))"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?(?!\d)|\d+,\d{1,2}(?=[ \t]?[km](?![a-z]))|\d+(?:\.\d+)?)"
    r"(?:[ \t]?(?P<mag>lpa|l\.p\.a\.?|lakhs?|lacs?|l|crores?|cr|k|thousand|mn|million|m|bn|billion|b)(?![a-z0-9]))?",
    re.I,
)
_TASK_UNITS = (r"task|project|article|word|piece|lesson|session|class|call|ticket|referral|unit|item|submission|"
               r"assignment|hire|placement|sale|lead|install|ride|delivery|order|page|minute|min|video|image|question|"
               r"review|post|survey|interview|participant|person|head|seat|license|line|bug|feature|module|test")
# What may follow an amount: "+", "/-", a pay period, a currency code or an Indian unit; "per task" disqualifies it.
_TAIL = re.compile(
    r"(?P<plus>\+)|[ \t]?/-"
    r"|[ \t]*(?:/|per|an?|every)[ \t]*(?P<word>annum|anum|annual|year|yr|month|mth|mo|hour|hr|day|week|wk)s?(?![a-z])"
    r"|[ \t]*(?P<adverb>annually|annual|yearly|monthly|hourly|daily|weekly|p\.?[ \t]?a\.?|p\.?[ \t]?m\.?)(?![a-z])"
    r"|[ \t]*(?P<code>inr|usd|eur|gbp|cad|aud|sgd|aed|rupees?|dollars?|euros?)(?![a-z])"
    r"|[ \t]*(?P<unit>lpa|l\.p\.a\.?|lakhs?|lacs?|crores?)(?![a-z])"
    r"|[ \t]*(?:/|per)[ \t]*(?P<bad>(?:" + _TASK_UNITS + r")s?)(?![a-z])",
    re.I,
)
_SEP = re.compile(r"[ \t]*(?:-{1,2}|–|—|−|~|to(?![a-z])|and(?![a-z]))[ \t]*", re.I)
_BREAK = re.compile(r"[\n|;•·]|\.(?=\s)")

_STRONG_PAY = r"salary|salaries|ctc|compensation|remuneration|pay|wages?"
_PAY_KEYWORD = re.compile(r"\b(?:" + _STRONG_PAY + r"|stipend|package)\b", re.I)
_STRONG_KEYWORD = re.compile(r"\b(?:" + _STRONG_PAY + r")\b", re.I)
# Sentences of a description that may state pay (the line after a short pay heading counts too).
_CONTEXT = re.compile(r"\b(?:" + _STRONG_PAY + r"|stipend|package|lpa|lakhs?|lacs?|crores?|per[ \t]+annum)\b"
                      r"|\bp\.[ \t]?a\.", re.I)
# "CTC: 12-15": a bare number right after a pay keyword, with only these words in between.
_KEYWORD_GAP = re.compile(r"\b(?:" + _STRONG_PAY + r"|stipend|package|in[- ]?hand|take[- ]home)\b(?P<gap>[^\d|]{0,40})$",
                          re.I)
_FILLER = set("""range scale band bracket offered offer is of will be would upto up to between from approx approximately
around about fixed annual annually yearly monthly gross net total expected max maximum min minimum starting starts start
at in lpa ctc inr rs per annum pa pm month year the for this role position budget package salary pay base stipend
compensation structure details only hand take home lakhs lakh lacs lac a an and""".split())
# Words that may follow a bare keyword-anchored number ("CTC: 12 fixed"); anything else ("Salary: 2 rounds") rejects it.
_BARE_AFTER = set("""fixed ctc gross net in inhand take approx approximately negotiable plus and or depending depends based
with including inclusive excluding variable onwards only as for per is""".split())
_PERIOD_HINT = re.compile(r"\b(?:per|a|every)[ \t]+(?:month|year|annum|week|day|hour)\b"
                          r"|\b(?:monthly|yearly|annual(?:ly)?|weekly|daily|hourly)\b", re.I)
_MAX_ONLY = re.compile(
    r"(?:\bup[ \t]?to|\bupto|\bmax(?:imum)?\.?|\bnot more than|\bno more than|\bless than|\bbelow|\bunder|"
    r"\bcapped at|\btill|\bmaximum\b[^.;:\n]{0,40}\b(?:is|of|at))[ \t:-]*(?:of[ \t]*)?(?:\?[ \t]*)?$", re.I)
_MIN_ONLY = re.compile(
    r"(?:\bstarting(?:[ \t]+(?:at|from))?|\bstarts?[ \t]+(?:at|from)|\bfrom|\bmin(?:imum)?\.?|\bat[ \t]?least|"
    r"\babove|\bover|\bmore than|\bgreater than|\bupwards of|>=?|≥|\b(?:minimum|starting)\b[^.;:\n]{0,40}\b(?:is|of|at))"
    r"[ \t:-]*(?:of[ \t]*)?(?:\?[ \t]*)?$", re.I)

# Amounts followed by these are counts, durations, percentages, funding or benefits, not pay.
_AFTER_BAD = re.compile(
    r"[ \t]*(?:\+[ \t]*)?(?:years?|yrs?|months?|mos\b|weeks?|days?|hours?|hrs?|minutes?|mins?|"
    r"people|persons?|employees?|staff|customers?|users?|clients?|merchants?|businesses|companies|brands?|sellers?|"
    r"countries|cities|offices|locations?|engineers?|developers?|members?|candidates?|openings?|positions?|vacancies|"
    r"students?|learners?|downloads?|installs?|transactions?|requests?|queries|orders?|"
    r"%|percent|per[ \t]?cent|x\b|times\b|:\d|\(k\)|million|billion|trillion|bn\b|mn\b|"
    r"in[ \t]+(?:funding|revenue|sales|payments?|transactions?|arr|gmv|assets|investments?|annuali[sz]ed|ecosystem|value)|"
    r"(?:of[ \t]+)?(?:funding|raised|valuation|revenue|arr|mrr|gmv|turnover|series|seed|round)\b)",
    re.I,
)
_AFTER_BENEFIT = re.compile(
    r"[ \t]*(?:(?:one[- ]time|joining|sign[- ]?on|signing|relocation|retention|referral|health|medical|life|accident|"
    r"term|group|personal|learning|wellness|internet|phone|mobile|meal|food|travel|education|home|annual|yearly|"
    r"monthly|performance|festival|cash|gift)[ \t]+){0,2}"
    r"(?:bonus(?:es)?|allowances?|reimburs\w*|insurance|cover(?:age)?|vouchers?|budget|grants?|credits?|equipment|"
    r"set[- ]?up|office|fees?|charges?|deposit|registration|penalty|fine|loan|advance)\b",
    re.I,
)
# Words before an amount (in the same clause) that make it funding, revenue, a price or a benefit.
_BEFORE_FUNDING = re.compile(
    r"\b(?:raised|raising|raise|funding|funded|valuation|valued|revenues?|arr|mrr|gmv|aum|turnover|investments?|"
    r"invested|investors?|series[ \t]+[a-h]|seed|backed|market[ \t]+(?:cap|value|size)|worth|transactions?|payments?|"
    r"processes|processed|sales|profits?|ebitda|assets|prices?|pricing|costs?(?![ \t]+to[ \t]+(?:the[ \t]+)?company)|"
    r"discount|prizes?|awards?|grants?|loans?|fines?|penalty|deposit|fees?|bond)\b",
    re.I,
)
_BENEFIT_WORD = re.compile(
    r"\b(?:bonus(?:es)?|allowances?|reimburs\w*|insurance|cover(?:age)?|vouchers?|gifts?|esops?|equity|stock|rsus?|"
    r"401|pension|provident|gratuity|relocation|referral|joining|sign[- ]?on|signing|retention|tuition|rewards?|"
    r"incentives?|perks?|"
    r"(?:learning|development|training|education|equipment|travel|wellness|conference|books?|tech|hardware|internet|"
    r"meal|gym)\b[^.;:\n]{0,25}\b(?:budget|stipend|allowance|credits?|reimbursement|fund|grant)|"
    r"home[- ]office|equipment|wellness|gym|internet|meals?)\b",
    re.I,
)
_NEGATED = re.compile(r"\b(?:excluding|excludes|exclusive of|excl\.?|not including|without|plus|other than|apart from|"
                      r"besides)\s+(?:[\w&,/-]+\s+){0,3}$", re.I)
# Pay transparency ranges for another country don't describe pay in India.
_FOREIGN = re.compile(
    r"\bU\.S\.(?:A\.)?|\b(?:USA|US(?![$D])|United States|America|North America|NAMER|LATAM|Canada|Canadian|CAN|UK|"
    r"United Kingdom|Britain|England|London|Europe|EU|EMEA|Germany|France|Ireland|Netherlands|Poland|Spain|Portugal|"
    r"Australia|Japan|Israel|Mexico|Brazil|Singapore|New York|NYC|California|Colorado|Washington|Seattle|"
    r"San Francisco|Bay Area|Hawaii|Illinois|Chicago|Maryland|Massachusetts|Boston|Minnesota|Vermont|New Jersey|"
    r"Connecticut|Texas|Austin|Los Angeles|Denver|Atlanta|Toronto|Vancouver|Montreal|Berlin|Paris|Dublin|Amsterdam|"
    r"Sydney|Melbourne|Tokyo)\b")
_INDIA_SCOPE = re.compile(r"\b(?:india|indian|inr)\b|₹", re.I)


def parse(text):
    """First pay statement in `text` -> {"min", "max", "text"} in LPA (either bound may be None), else None.

    "12-18 LPA" -> 12/18, "up to 16 LPA" -> None/16, "12+ LPA" -> 12/None, "₹45,000 per month" -> 5.4/5.4."""
    return _public(next(_scan(text), None))


def from_fields(min=None, max=None, currency="INR", period="year", text=None):
    """Structured pay (absolute amounts in `currency` per `period`) -> {"min", "max", "text"} in LPA, else None.

    INR yearly values up to 200 are taken as lakhs already (Hirist's 12 -> 12 LPA). 0 means "not stated". `period`
    may be any API spelling ("YEARLY", "1 YEAR", "per-month-salary", "hourly"); `text` is the original wording, also
    parsed when the numbers are missing. Unknown currencies or periods give None."""
    low, high = _number(min), _number(max)
    code = _currency(currency) if currency not in (None, "") else "INR"
    per = _interval(period) if period not in (None, "") else "year"
    if (low is None and high is None) or code is None or per is None:
        return _public(next(_scan(text, assume_pay=True), None)) if text else None
    if text and code != "INR" and _FOREIGN.search(str(text)) and not _INDIA_SCOPE.search(str(text)):
        return None
    if low is not None and high is not None and low > high:
        low, high = high, low
    in_lakhs = code == "INR" and per == "year" and all(v is None or v <= BARE_LAKHS_MAX for v in (low, high))
    factor = 1.0 if in_lakhs else INR_PER_UNIT[code] * PER_YEAR[per] / LAKH
    # One impossible bound (e.g. a max of 200,000,000) is dropped rather than discarding the other.
    bounds = [None if v is None or not MIN_LPA <= v * factor <= MAX_LPA else _round(v * factor) for v in (low, high)]
    if bounds == [None, None]:
        return None
    described = _describe(low, high, code, per, in_lakhs)
    # Wording without the figures (e.g. a range title) gets the amount appended.
    wording = _squash(text) if text and re.search(r"\d", str(text)) else " ".join(filter(None, [_squash(text), described]))
    return {"min": bounds[0], "max": bounds[1], "text": _trim(wording)}


def fields(salary=None, description=""):
    """ctc_min / ctc_max / ctc_text for a job dict (all None when pay isn't stated).

    `salary` is structured source data: a dict of from_fields() arguments, a salary string (e.g. Naukri's
    "4-6 Lacs P.A.") or a list of those, tried in order. Without a usable one, the description's pay sentences are
    scanned and the first good match wins."""
    hit = None
    for candidate in salary if isinstance(salary, (list, tuple)) else [salary]:
        hit = _structured(candidate)
        if hit:
            break
    if hit is None and description:
        hit = _public(_from_description(description))
    if not hit:
        return {"ctc_min": None, "ctc_max": None, "ctc_text": None}
    return {"ctc_min": hit["min"], "ctc_max": hit["max"], "ctc_text": _trim(hit["text"]) or None}


# ---- internals ------------------------------------------------------------------------------------------------
def _structured(salary):
    if isinstance(salary, dict):
        return from_fields(**{key: salary[key] for key in ("min", "max", "currency", "period", "text") if key in salary})
    if isinstance(salary, str) and salary.strip():
        return _public(next(_scan(salary, assume_pay=True), None))
    return None


def _from_description(text):
    text = str(text or "")
    spans = _context_spans(text)
    return next(_scan(text, spans=spans), None) if spans else None


def _context_spans(text):
    """(start, end) of each sentence that names pay, plus the sentence right after a short pay heading."""
    spans, heading = [], False
    for line in re.finditer(r"[^\n]+", text):
        for piece in re.finditer(r".+?(?:[.!?](?=\s+[A-Z])|$)", line.group()):
            sentence = piece.group()
            if heading or _CONTEXT.search(sentence):
                spans.append((line.start() + piece.start(), line.start() + piece.end()))
            heading = bool(_PAY_KEYWORD.search(sentence)) and len(sentence.strip()) <= 100
    return spans


def _scan(text, assume_pay=False, spans=None):
    """Yields every pay statement in `text`, in order. assume_pay: the whole text is known to be a salary field, so
    bare numbers count. spans: only amounts inside these (start, end) ranges are considered."""
    text = str(text or "")
    pos = 0
    while True:
        first = _AMOUNT.search(text, pos)
        if not first:
            return
        start, amounts = first.start(), [first]
        tail, end = _tail(text, first.end())
        tails = [tail]
        separator = None if tail["bad"] else _SEP.match(text, end)
        if separator and (separator.group().strip().lower() != "and"
                          or re.search(r"between[ \t]*$", text[max(0, start - 12):start], re.I)):
            second = _AMOUNT.match(text, separator.end())
            if second:
                amounts.append(second)
                tail, end = _tail(text, second.end())
                tails.append(tail)
        pos = max(end, first.end())
        if spans is not None and not any(low <= start and end <= high for low, high in spans):
            continue
        hit = _evaluate(text, start, end, amounts, tails, assume_pay)
        if hit:
            yield hit


def _tail(text, pos):
    info = {"plus": False, "period": None, "code": None, "unit": None, "pa": False, "bad": False}
    for _ in range(5):
        match = _TAIL.match(text, pos)
        if not match or match.end() == pos:
            break
        if match.group("bad"):
            info["bad"] = True
            break
        period = match.group("word") or match.group("adverb")
        if match.group("plus"):
            info["plus"] = True
        elif period:
            info["period"] = info["period"] or _interval(period)
            info["pa"] = info["pa"] or bool(re.fullmatch(r"p\.?\s?a\.?|annum|anum", period.strip(), re.I))
        elif match.group("code"):
            info["code"] = info["code"] or _currency(match.group("code"))
        elif match.group("unit"):
            info["unit"] = info["unit"] or match.group("unit")
        pos = match.end()
    return info, pos


def _evaluate(text, start, end, amounts, tails, assume_pay):
    """One candidate amount or range -> hit dict, or None when it isn't (plausible) pay."""
    if any(tail["bad"] for tail in tails):
        return None
    before, after = _before(text, start), _after(text, end)
    if _AFTER_BAD.match(after) or _AFTER_BENEFIT.match(after) or _bad_before(before):
        return None
    raw = [amount.group("num") for amount in amounts]
    if any(number.isdigit() and len(number) >= 10 for number in raw) or text[max(0, start - 1):start] == "+":
        return None  # phone number
    values = [float(n.replace(",", ".")) if re.fullmatch(r"\d+,\d{1,2}", n) else float(n.replace(",", "")) for n in raw]
    mags = [_magnitude(amount.group("mag")) for amount in amounts]
    units = [_magnitude(tail["unit"]) for tail in tails]
    if "billion" in mags:
        return None
    # A magnitude stated once covers both ends of a range ("12-18 LPA", "₹12L - 18", "12+ LPA").
    shared = next((m for m in mags[::-1] + units[::-1] if m), None)
    mags = [m or (shared if value < 1000 else None) for m, value in zip(mags, values)]
    code = next((c for c in [_currency(a.group("cur")) for a in amounts] + [t["code"] for t in tails] if c), None)
    indian = any(m in ("lakh", "crore") for m in mags)
    code = "INR" if indian else code
    period = next((tail["period"] for tail in tails[::-1] if tail["period"]), None)
    words = [(amount.group("mag") or "") for amount in amounts] + [(tail["unit"] or "") for tail in tails]
    if any(re.match(r"l\.?p", word, re.I) for word in words):
        period = "year"
    period = period or _period_hint(before)
    per_annum = any(tail["pa"] for tail in tails)
    keyword = _keyword_anchor(text, start)
    if not (code or indian or keyword or per_annum or assume_pay):
        return None
    if not code and not any(mags) and all(v.is_integer() and 1900 <= v <= 2100 for v in values):
        return None  # a year such as "2025"
    if keyword and not (code or indian or per_annum or assume_pay) and not _bare_ok(text, end, after, keyword,
                                                                                    len(values), period):
        return None
    bare_lakhs = (not any(mags) and code in (None, "INR") and max(values) <= BARE_LAKHS_MAX
                  and period in (None, "year") and (keyword or per_annum or assume_pay))
    code = code or "INR"
    if code not in INR_PER_UNIT:
        return None
    scale = INR_PER_UNIT[code] * PER_YEAR[period or "year"] / LAKH
    lpa = [v if bare_lakhs else v * _MULTIPLIER.get(m, 1.0) * scale for v, m in zip(values, mags)]
    if any(not MIN_LPA <= value <= MAX_LPA for value in lpa):
        return None
    if code != "INR" and _foreign_scope(text, start, end):
        return None
    if len(lpa) == 2:
        low, high = sorted(lpa)
    elif tails[0]["plus"]:
        low, high = lpa[0], None
    elif _MAX_ONLY.search(before):
        low, high = None, lpa[0]
    elif _MIN_ONLY.search(before):
        low, high = lpa[0], None
    else:
        low = high = lpa[0]
    return {"min": _round(low), "max": _round(high), "text": _wording(text, start, end, assume_pay),
            "start": start, "end": end}


def _bad_before(clause):
    """Funding, prices or benefits named before the amount, unless a pay keyword comes after them."""
    clause = re.sub(r"\([^)]*\)", " ", clause)
    last_pay = max((m.end() for m in _STRONG_KEYWORD.finditer(clause)), default=-1)
    for pattern in (_BEFORE_FUNDING, _BENEFIT_WORD):
        for match in pattern.finditer(clause):
            if match.start() >= last_pay and not _NEGATED.search(clause[max(0, match.start() - 40):match.start()]):
                return True
    return False


def _keyword_anchor(text, start):
    """0 = no pay keyword right before the number; 1 = on the same line ("CTC: 12"); 2 = on the line above."""
    match = _KEYWORD_GAP.search(text, max(0, start - 60), start)
    if not match or match.group("gap").count("\n") > 1:
        return 0
    if not all(word in _FILLER for word in re.findall(r"[a-z]+", match.group("gap").lower())):
        return 0
    return 2 if "\n" in match.group("gap") else 1


def _bare_ok(text, end, after, keyword, count, period):
    """A bare number after a pay keyword must look like an amount: not a list marker ("2. Industry's best ESOPs"), not
    followed by an unrelated word ("Salary: 2 rounds"), and a range or per-period figure when the keyword is a line up."""
    if count == 1 and re.match(r"[.)](?:\s|$)", text[end:end + 2]):
        return False
    word = re.match(r"[ \t]*([a-z]+)", after, re.I)
    if word and word.group(1).lower() not in _BARE_AFTER:
        return False
    return keyword == 1 or count == 2 or period is not None


def _foreign_scope(text, start, end):
    """The amount's line (and a short line above it, e.g. "US based applicants only") names another country."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    window = text[max(line_start, start - 150):min(len(text) if line_end < 0 else line_end, end + 80)]
    if line_start:
        previous = text[text.rfind("\n", 0, line_start - 1) + 1:line_start - 1]
        if len(previous.strip()) <= 100:
            window = previous + "\n" + window
    return bool(_FOREIGN.search(window)) and not _INDIA_SCOPE.search(window)


def _before(text, start, limit=50):
    chunk = text[max(0, start - limit):start]
    cut = 0
    for match in _BREAK.finditer(chunk):
        cut = match.end()
    return chunk[cut:]


def _after(text, end, limit=40):
    chunk = text[end:end + limit]
    match = _BREAK.search(chunk)
    return chunk[:match.start()] if match else chunk


def _wording(text, start, end, assume_pay):
    """The original words for ctc_text: the whole salary field, else the amount with its lead-in ("CTC: ...")."""
    if assume_pay and len(_squash(text)) <= TEXT_LIMIT:
        return _squash(text)
    lead = _before(text, start, 60)
    if len(lead) == 60 and " " in lead:
        lead = lead.split(" ", 1)[1]
    keyword = _PAY_KEYWORD.search(lead)
    lead = lead[keyword.start():] if keyword else lead
    words = lead + text[start:end]
    line_start = text.rfind("\n", 0, start) + 1
    if line_start and not _PAY_KEYWORD.search(words):
        previous = text[text.rfind("\n", 0, line_start - 1) + 1:line_start - 1].strip()
        if previous and len(previous) <= 80 and _PAY_KEYWORD.search(previous):
            words = previous + " " + words
    return _squash(words)


def _period_hint(before):
    match = None
    for match in _PERIOD_HINT.finditer(before):
        pass
    return _interval(match.group()) if match else None


def _interval(value):
    text = str(value or "").lower()
    return next((name for name, pattern in _INTERVALS if re.search(pattern, text)), None)


def _currency(token):
    return _CURRENCY_TOKENS.get(re.sub(r"[\s.]", "", str(token or "")).lower())


def _magnitude(token):
    return _MAGNITUDE.get(re.sub(r"[^a-z]", "", str(token or "").lower()))


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except ValueError:
        return None
    return number if number > 0 else None


def _describe(low, high, code, per, in_lakhs):
    def show(value):
        return f"{value:,.2f}".rstrip("0").rstrip(".")

    prefix, suffix = ("", " LPA") if in_lakhs else (code + " ", f" per {per}")
    if low is not None and high is not None:
        body = f"{prefix}{show(low)}" + (f" - {show(high)}" if high != low else "")
    elif low is not None:
        body = f"{prefix}{show(low)}+"
    else:
        body = f"up to {prefix}{show(high)}"
    return body + suffix


def _public(hit):
    return None if not hit else {"min": hit["min"], "max": hit["max"], "text": hit["text"]}


def _round(value):
    return None if value is None else round(value, 2)


def _squash(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _trim(text):
    text = _squash(text)
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT - 1].rstrip() + "…"
"""Application-form engine: reads a form, fills it from profile.json, your answer bank and (optionally) AI answers
grounded in the verified r?sum?, uploads the tailored r?sum?, submits, and detects the portal's confirmation.

Rules: CAPTCHAs are never solved; a job counts as submitted only when the portal confirms; demographic questions are
only ever declined (when profile.json allows); AI answers come only from verified facts or are left for the user.
"""
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from . import answers, db, intelligence, llm, tailor
from .config import load_profile, load_settings
from .filters import detect_ats
from .intelligence import AUTOMATABLE_ATS, REDIRECT_ATS

FIELD_RULES = [
    (r"first\s*name|given\s*name|forename", "first_name"),
    (r"last\s*name|surname|family\s*name", "last_name"),
    (r"preferred\s*(first\s*)?name|nickname", "first_name"),
    (r"^\s*(full\s*|legal\s*|your\s*)?name\s*\*?\s*$|full\s*name|legal\s*name", "full_name"),
    (r"e-?mail", "email"),
    (r"phone|mobile|contact\s*(number|no)", "phone"),
    (r"linked\s*in", "linkedin"),
    (r"git\s*hub", "github"),
    (r"portfolio|personal\s*(web)?site|^website|other\s*website|blog", "website"),
    (r"post[\s-]*employment|employment\s*agreements?|non[\s-]*compete", "post_employment_restrictions"),
    (r"(based|located|living|residing)\s*in\s*(bengaluru|bangalore)\s*\??\s*(,?\s*or\s*willing\s*to\s*relocate[^?]*)?\??\s*[*✱]?\s*$", "in_bengaluru"),
    (r"current\s*(company|employer|organi[sz]ation)|current\s*or\s*(previous|most recent)\s*employer|^\s*(company|employer|organization)\s*\*?\s*$|most recent (company|employer)", "current_company"),
    (r"current\s*(job\s*)?(title|role|designation|position)|current\s*or\s*previous\s*(job\s*)?title|^\s*(job\s*)?title\s*\*?\s*$", "current_title"),
    (r"school|university|college|institut", "school"),
    (r"degree|qualification|education level", "degree"),
    (r"graduat\w*\s*(year|date)|year\s*of\s*graduation|passing\s*year|batch", "graduation_year"),
    (r"(total|how many)?\s*years?\s*of\s*(professional\s*|relevant\s*|work\s*|industry\s*)?experience|how\s*many\s*years|years\s*of\s*[\w\s,/()-]{0,60}experience|total\s*(work\s*|professional\s*)?experience|years?\s*of\s*exp\b|\bexp(erience)?\s*\(?(in\s*)?(years|yrs)|^\s*(work\s*)?experience\s*(in years)?\s*[*✱]?\s*$", "years_experience"),
    (r"notice\s*period|when can you (start|join)|earliest start|available\s*to\s*(start|join)|start\s*date", "notice_period"),
    (r"current\s*(ctc|compensation|salary|pay)", "current_ctc"),
    (r"expected\s*(ctc|compensation|salary|pay)|salary\s*expectation|desired\s*(salary|compensation)", "expected_ctc"),
    (r"authori[sz]ed\s*to\s*work|work\s*authori[sz]ation|legally\s*(eligible|authori[sz]ed|permitted)|right\s*to\s*work|eligible\s*to\s*work", "work_authorization_india"),
    (r"sponsor", "requires_sponsorship"),
    (r"post[\s-]*employment|employment\s*agreements?|non[\s-]*compete", "post_employment_restrictions"),
    (r"\bis\s+your\s+primary\s+(programming\s+)?language\s+(?!and\b)[A-Za-z+#]+\s*\?", "primary_language_yesno"),
    (r"primary\s*(programming\s*)?language", "primary_language"),
    (r"(currently|ever|previously)\s*(or\s*have\s*you\s*ever\s*)?(been\s*)?(employed|worked)\s*(by|at|for|with)|former\s*employee|worked\s*(here|for us)\s*before", "previously_employed"),
    (r"(are you|currently)\s*(located|based|living|residing)\s*in\s*india|reside\s*in\s*india", "located_in_india"),
    (r"country\s*of\s*residence|which\s*country|country\s*where\s*you|^\s*country\s*[*✱]?\s*$", "country"),
    (r"present\s*in\s*(bengaluru|bangalore)|(bengaluru|bangalore)[^?]{0,40}(describe|situation)", "bengaluru_presence"),
    (r"how\s*did\s*you\s*(hear|find|learn)|where did you (hear|find)|referral source|^source", "how_did_you_hear"),
    (r"(current\s*)?location|city|where\s*are\s*you\s*(currently\s*)?(based|located)|reside", "location"),
]
VOLUNTARY = re.compile(r"gender|race|ethnic|veteran|disabilit|hispanic|latino|sexual orientation|pronoun|transgender|identify as", re.I)
DECLINE = re.compile(r"decline|prefer not|don.?t wish|not to (say|disclose|answer|self)|choose not", re.I)
# Privacy-notice acknowledgements required by many ATS forms. Only answered when the user enabled
# accept_privacy_acknowledgements in profile.json (the Apply dialog states this).
ACK = re.compile(r"privacy (policy|notice)|by clicking|acknowledg|consent to|data (protection|processing)|i (have )?read and", re.I)
ACK_OPTION = re.compile(r"acknowledge|\bagree|accept|i confirm|^yes\b|i have read|i understand", re.I)
CONFIRMATION = re.compile(
    r"thank(s| you)[^.]{0,80}(appl|submi|interest)|application (has been |was )?(received|submitted|sent)|"
    r"we('ve| have) received your application|successfully (submitted|applied)|you('ve| have) (successfully )?applied|"
    r"application submitted|we('ll| will) be in touch",
    re.I,
)
SIGN_IN = re.compile(r"sign in|log ?in|create (an )?account|continue with google", re.I)
SUBMIT_TEXT = re.compile(r"^\s*(submit( application| your application)?|apply( now)?|send application)\s*$", re.I)
# Only buttons that leave the aggregator. A bare "Apply" on Naukri/Hirist would submit their own one-click application.
EXTERNAL_APPLY = re.compile(r"company('s)? (web)?site|employer('s)? (web)?site|apply externally|career(s)? (site|page)", re.I)
# LinkedIn Easy Apply
EA_ROOT = ".jobs-easy-apply-modal, [data-test-modal-id='easy-apply-modal'], [role=dialog]"
LI_APPLIED = re.compile(r"\bapplied (?:now|just now|\d+ (?:second|minute|hour|day|week|month)s? ago)|\bapplication submitted", re.I)
LI_SENT = re.compile(r"your application was sent|\bapplication (?:was )?sent|\bapplied (?:now|just now|\d+ \w+ ago)", re.I)
LI_LIMIT = re.compile(r"easy apply limit|limit daily submissions|reached (?:the|today.s|your) (?:daily )?(?:easy apply |application )?limit", re.I)
LI_CLOSED = re.compile(r"no longer accepting applications", re.I)
EA_ERRORS_JS = r"""
(rootSelector) => {
  const visible = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const txt = e => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
  const once = t => { const n = t.length;
    if (n >= 4 && n % 2 === 0 && t.slice(0, n / 2) === t.slice(n / 2)) return t.slice(0, n / 2);
    if (n >= 5 && n % 2 === 1 && t[(n - 1) / 2] === ' ' && t.slice(0, (n - 1) / 2) === t.slice((n + 1) / 2)) return t.slice(0, (n - 1) / 2);
    return t; };
  const root = [...document.querySelectorAll(rootSelector)].reverse().find(visible) || document;
  const out = [];
  for (const err of root.querySelectorAll('.artdeco-inline-feedback--error, [role=alert], [class*="form-element-error"], [class*="error-message"]')) {
    const message = txt(err);
    if (!visible(err) || !message) continue;
    let p = err.parentElement, label = '';
    for (let k = 0; k < 6 && p && !label; k++, p = p.parentElement) {
      const l = p.querySelector('label, legend');
      if (l && !l.contains(err)) label = once(txt(l));
    }
    out.push({ question: label, message });
  }
  return out.slice(0, 10);
}
"""

COLLECT_JS = r"""
(rootSelector) => {
  const txt = e => ((e && (e.innerText || e.textContent)) || '').replace(/\s+/g, ' ').trim();
  const visible = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  // LinkedIn renders labels twice (visible + screen-reader copy): "Question?Question?" -> "Question?"
  const once = t => { const n = t.length;
    if (n >= 4 && n % 2 === 0 && t.slice(0, n / 2) === t.slice(n / 2)) return t.slice(0, n / 2);
    if (n >= 5 && n % 2 === 1 && t[(n - 1) / 2] === ' ' && t.slice(0, (n - 1) / 2) === t.slice((n + 1) / 2)) return t.slice(0, (n - 1) / 2);
    return t; };
  const labelOf = el => {
    let t = '';
    if (el.labels && el.labels.length) t = [...el.labels].map(txt).join(' ');
    if (!t && el.getAttribute('aria-labelledby'))
      t = el.getAttribute('aria-labelledby').split(/\s+/).map(id => txt(document.getElementById(id))).join(' ');
    if (!t) t = el.getAttribute('aria-label') || '';
    let p = el.parentElement;
    for (let k = 0; k < 5 && p && !t; k++, p = p.parentElement) {
      const l = p.querySelector('label, legend, [class*="label"], [class*="question"]');
      if (l && !l.contains(el)) t = txt(l);
    }
    return once((t || el.placeholder || el.name || el.id || '').slice(0, 300));
  };
    const out = []; let i = 0;
    const questionOf = el => {
      const fs = el.closest('fieldset');
      if (fs && fs.querySelector('legend')) return once(txt(fs.querySelector('legend')));
      let p = (el.closest('label') || el).parentElement;
      for (let k = 0; k < 6 && p; k++, p = p.parentElement) {
        const cands = [...p.querySelectorAll('legend, [class*="label"], [class*="question"], label, h3, h4, p, span, div')]
          .filter(c => !c.querySelector('input, select, textarea') && !c.closest('label') && txt(c));
        if (cands.length) return once(txt(cands[0]));
      }
      return '';
    };
  // Optional scope (e.g. LinkedIn's Easy Apply window): the topmost visible match.
  const root = rootSelector ? ([...document.querySelectorAll(rootSelector)].reverse().find(visible) || null) : document;
  if (!root) return out;
  document.querySelectorAll('[data-ja]').forEach(e => e.removeAttribute('data-ja'));  // markers from earlier steps
  for (const el of root.querySelectorAll('input, textarea, select')) {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type)) continue;
    if (type !== 'file' && !visible(el)) continue;
    // react-select keeps an aria-hidden "required" shadow input next to each combobox; it is not fillable.
    if (el.getAttribute('aria-hidden') === 'true' && el.tabIndex === -1 && !['checkbox', 'radio', 'file'].includes(type)) continue;
    el.setAttribute('data-ja', String(i));
    const question = (type === 'radio' || type === 'checkbox') ? questionOf(el) : '';
    const label = labelOf(el);
    let value = (type === 'checkbox' || type === 'radio') ? (el.checked ? 'on' : '') : (el.value || '');
    if (el.tagName === 'SELECT' && /^\s*(select|choose|--)/i.test((el.options[el.selectedIndex] || {}).text || '')) value = '';
    if (!value && el.getAttribute('role') === 'combobox') {
      const control = el.closest('[class*="control"]') || el.parentElement;
      const chosen = control && control.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"], [class*="multiValue"]');
      value = chosen ? txt(chosen) : '';
    }
    out.push({ idx: i, tag: el.tagName.toLowerCase(), type, label, question, name: el.name || '', id: el.id || '',
      role: el.getAttribute('role') || '', value,
      required: !!(el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test(label) || /\*\s*$/.test(question)),
      options: el.tagName === 'SELECT' ? [...el.options].map(o => o.text.trim()) : [] });
    i++;
  }
  return out;
}
"""

class ManualAction(Exception):
    """The agent can't finish this application on its own. keep_tab=True only when the user must act in that tab."""

    def __init__(self, status, message, keep_tab=False):
        super().__init__(message)
        self.status = status
        self.keep_tab = keep_tab


class AlreadyApplied(Exception):
    """LinkedIn shows this job as applied already (e.g. you applied yourself)."""


class Deferred(Exception):
    """Not now (e.g. today's LinkedIn Easy Apply budget is used up): retry after `seconds` without counting an attempt."""

    def __init__(self, message, seconds):
        super().__init__(message)
        self.seconds = seconds


def _first_visible(*locators):
    for locator in locators:
        try:
            for index in range(min(locator.count(), 8)):
                if locator.nth(index).is_visible():
                    return locator.nth(index)
        except Exception:
            continue
    return None


def resume_target(job):
    settings = load_settings()
    folder = Path(settings["resume_output_dir"])
    company = tailor.safe_name(job["company"])
    path = folder / f"Ashish_Simon_Rattan_{company}_resume.pdf"
    taken = {row["resume_path"] for row in db.list_jobs() if row["id"] != job["id"] and row.get("resume_path")}
    if str(path) in taken:
        path = folder / f"Ashish_Simon_Rattan_{company}_{tailor.safe_name(job['title'])[:40]}_resume.pdf"
    return path


def _skill_years(label, profile):
    """'How many years of experience do you have with X?': your total when X is on the résumé, otherwise 0 (truthful)."""
    total = (profile.get("years_experience") or "").strip()
    asked = [name for name, pattern in intelligence.SKILLS.items() if re.search(pattern, label.lower())]
    if not asked:
        return total
    return total if set(asked) & intelligence.candidate_skills() else "0"


def answer_for(label, profile):
    if ACK.search(label) and len(label) > 20:
        return ("privacy_ack", "yes") if profile.get("accept_privacy_acknowledgements") else (None, "")
    for pattern, key in FIELD_RULES:
        if re.search(pattern, label, re.I):
            if key == "primary_language_yesno":
                asked = re.search(r"language\s+(?:is\s+)?([A-Za-z+#]+)", label, re.I)
                known = [l.lower() for l in profile.get("_resume_languages", [])] + ["golang"]
                return key, "Yes" if asked and asked.group(1).lower() in known else "No"
            if key == "years_experience":
                return key, _skill_years(label, profile)
            return key, (profile.get(key) or DERIVED.get(key, "")).strip()
    return None, ""


# Answers implied by the profile (Bengaluru-based) rather than stored separately.
DERIVED = {"in_bengaluru": "Yes"}


def choose_option(key, value, options):
    """Pick the option that truthfully matches value; None when unsure."""
    options = [o for o in options if o and o.strip() and not re.match(r"^(select|choose|--)", o.strip(), re.I)]
    if key == "privacy_ack":
        return next((o for o in options if ACK_OPTION.search(o)), None)
    if not value:
        return None
    wanted = value.strip().lower()
    for option in options:
        if option.strip().lower() == wanted:
            return option
    for option in options:
        if option.strip().lower().startswith(wanted):
            return option
    if key == "years_experience":
        years = float(wanted)
        for option in options:
            text = option.lower()
            below = re.search(r"(less than|under|below|<|up ?to)\s*(\d+)", text)
            if below and years < float(below.group(2)):
                return option
            span = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", text)
            if span and float(span.group(1)) <= years <= float(span.group(2)):
                return option
        return None
    if wanted in ("yes", "no"):
        pattern = r"^yes\b|^i (am|do|have)\b(?!.*\bnot\b)" if wanted == "yes" else r"^no\b|\bnever\b|\b(do|have|am|was) not\b|n't\b"
        hits = [o for o in options if re.search(pattern, o.strip(), re.I)]
        if len(hits) == 1:
            return hits[0]
    if key == "phone":  # a country-code picker: "+91 79861 36389" -> "India (+91)"
        code = re.match(r"\s*\+(\d{1,3})", value)
        return next((o for o in options if code and re.search(rf"\(\+{code.group(1)}\)|\+{code.group(1)}\b", o)), None)
    if len(wanted) > 3:
        match = next((o for o in options if wanted in o.lower()), None)
        if match:
            return match
    if key == "location":
        return next((o for o in options if re.search(r"\b(india|bengaluru|bangalore)\b", o, re.I)), None)
    if key == "notice_period" and re.match(r"immediate", wanted):
        exact = next((o for o in options if re.search(r"immediate|asap|right away", o, re.I)), None)
        return exact or next((o for o in options if re.search(r"\b(q[1-4]|20\d\d|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)", o, re.I)), None)
    if key == "how_did_you_hear":
        return next((o for o in options if re.search(r"company\s*(careers?\s*)?(web)?site|careers?\s*(page|site)", o, re.I)), None)
    if key == "degree" and re.match(r"bachelor", wanted):
        hits = [o for o in options if re.search(r"bachelor", o, re.I)]
        return next((o for o in hits if re.search(r"engineer|b\.?\s?e\b|b\.?\s?tech", o, re.I)), hits[0] if hits else None)
    if key == "school":
        stop = {"of", "and", "the", "institute", "university", "college", "&"}
        want = set(re.findall(r"[a-z]+", wanted)) - stop
        best = max(options, key=lambda o: len(want & set(re.findall(r"[a-z]+", o.lower()))), default=None)
        if best and len(want & set(re.findall(r"[a-z]+", best.lower()))) >= max(2, len(want) - 1):
            return best
    return None

CAPTCHA_FRAMES = ("recaptcha/api2/bframe", "recaptcha/enterprise/bframe", "hcaptcha.com/captcha", "challenges.cloudflare.com")
AI_SYSTEM = ("You fill in job applications for one candidate. Use ONLY the verified facts and standard answers you are "
             "given. Never invent employers, dates, numbers, skills, certifications, visas or personal details. If the "
             "facts do not answer the question, say UNKNOWN. Reply with a JSON object only.")
# Sent to the AI provider. Phone, email and salary figures are deliberately excluded (rules fill those locally).
AI_PROFILE_FIELDS = ("location", "notice_period", "work_authorization_india", "requires_sponsorship", "degree", "school",
                     "graduation_year", "years_experience", "current_company", "current_title", "linkedin", "github",
                     "website", "located_in_india", "previously_employed", "post_employment_restrictions")


class JobTimeout(Exception):
    pass


class FormFiller:
    """Drives ONE application form in ONE tab. It never leaves tabs behind on its own: the agent closes every page in
    `self.pages` after the attempt (unless the attempt explicitly keeps the tab for the user)."""

    MAX_AI_CALLS = 8

    def __init__(self, context, page, job, log, deadline=None, use_ai=True):
        self.context, self.page, self.job, self.log = context, page, job, log
        self.pages = [page]
        self.deadline = deadline
        self.use_ai = use_ai and llm.configured()
        self.ai_calls = 0
        self.profile = load_profile()
        # Primary language follows the JD, limited to languages on the résumé (tailor orders them by JD mentions).
        languages = tailor.skills_for(job)[0]
        self.profile["_resume_languages"] = languages
        if languages:
            self.profile["primary_language"] = languages[0]
        self.national_phone = False   # LinkedIn Easy Apply has a separate country-code picker
        self.assume_required = False  # Easy Apply questions are required unless marked optional
        self.ea_root = EA_ROOT

    # ---- navigation ----------------------------------------------------------------------------------------------
    def check_time(self):
        if self.deadline and time.time() > self.deadline:
            raise JobTimeout("Time budget for this application ran out")

    def navigate(self):
        url = self.job.get("apply_url") or self.job["url"]
        self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        ats = self.job["ats"]
        self._settle(timeout=6000 if ats == "linkedin" else 15000)  # LinkedIn never goes network-idle
        if ats == "linkedin" and self._linkedin_easy_apply():
            return "linkedin_easy"
        if ats in REDIRECT_ATS:
            ats = self.leave_aggregator()
        return ats

    def _settle(self, page=None, timeout=15000):
        try:
            (page or self.page).wait_for_load_state("networkidle", timeout=timeout)
        except Exception:
            pass

    def leave_aggregator(self):
        """Follow the listing's 'Apply on company site' link so the real ATS form can be automated."""
        site = {"linkedin": "LinkedIn", "naukri": "Naukri", "indeed": "Indeed", "hirist": "Hirist"}[self.job["ats"]]
        button = None
        for role in ("link", "button"):
            found = self.page.get_by_role(role, name=EXTERNAL_APPLY)
            for index in range(found.count()):
                candidate = found.nth(index)
                if candidate.is_visible() and not re.search(r"easy apply", candidate.inner_text() or "", re.I):
                    button = candidate
                    break
            if button:
                break
        if button is None:
            raise ManualAction("needs_manual", f"Apply on {site} itself ({site}'s own apply flow isn't automated). "
                                               f"Click Open to do it; your tailored résumé is ready.")
        try:
            with self.context.expect_page(timeout=10000) as popup:
                button.click()
            target = popup.value
            self.pages.append(target)
        except Exception:
            target = self.page  # the link navigated in the same tab
        if target is not self.page:
            try:
                self.page.close()  # one tab per job: the company site replaces the listing
                self.pages.remove(self.page)
            except Exception:
                pass
            self.page = target
        try:
            target.wait_for_load_state("domcontentloaded", timeout=30000)
        except Exception:
            pass
        self._settle(target)
        ats = detect_ats(target.url)
        self.log("info", f"{site} listing leads to {target.url[:150]} ({ats})")
        if ats not in AUTOMATABLE_ATS:
            raise ManualAction("needs_manual", f"{site} sends applicants to "
                                               f"{'the company site' if ats == 'other' else ats.title()}, which needs you. "
                                               f"Click Open to finish; your tailored résumé is ready.")
        return ats

    # ---- LinkedIn Easy Apply -------------------------------------------------------------------------------------
    @staticmethod
    def _text(locator):
        try:
            return locator.inner_text(timeout=5000) if locator is not None else ""
        except Exception:
            return ""

    def _linkedin_easy_apply(self):
        """True when this LinkedIn job can be applied to with Easy Apply (signed in, enabled, button present)."""
        from . import linkedin

        page = self.page
        if re.search(r"/(login|authwall|checkpoint|uas/login)", page.url):
            raise ManualAction("login_required", "LinkedIn wants you to sign in. Sign in once via Accounts → LinkedIn "
                                                 "(logins are kept), then Retry.")
        if not linkedin.signed_in(self.context):
            return False  # signed out: only a "company website" link can be followed
        try:
            page.locator("main").first.wait_for(timeout=10000)
        except Exception:
            pass
        head = self._text(page.locator("main").first)[:4000]
        applied = LI_APPLIED.search(head)
        if applied:
            raise AlreadyApplied(f"LinkedIn shows '{applied.group(0)}'")
        if LI_CLOSED.search(head):
            raise ManualAction("blocked", "Posting appears closed or unavailable (LinkedIn: no longer accepting applications)")
        return bool(linkedin.cfg()["easy_apply"]) and self._easy_button() is not None

    def _easy_button(self):
        pattern = re.compile(r"easy apply", re.I)
        for _ in range(8):
            button = _first_visible(self.page.locator("button.jobs-apply-button"),
                                    self.page.get_by_role("button", name=pattern), self.page.get_by_role("link", name=pattern))
            if button is not None and pattern.search(f"{self._text(button)} {button.get_attribute('aria-label') or ''}"):
                return button
            self.page.wait_for_timeout(600)
        return None

    def _ea_dialog(self, wait_ms=0):
        deadline = time.time() + wait_ms / 1000
        while True:
            if self.ea_root == "main":
                return self.page.locator("main").first
            for selector in (".jobs-easy-apply-modal", "[data-test-modal-id='easy-apply-modal']", "[role=dialog]"):
                found = self.page.locator(selector)
                for index in reversed(range(found.count())):
                    if found.nth(index).is_visible():
                        return found.nth(index)
            if time.time() >= deadline:
                return None
            self.page.wait_for_timeout(400)

    def _ea_errors(self):
        try:
            errors = self.page.evaluate(EA_ERRORS_JS, self.ea_root)
        except Exception:
            return []
        for error in errors:
            self.log("warn", f"LinkedIn: {(error['question'] or 'a field')[:80]}: {error['message'][:120]}")
        return list(dict.fromkeys(error["question"] or error["message"] for error in errors))

    def _ea_close(self):
        """Close the Easy Apply window, saving LinkedIn's draft so a retry resumes where it stopped."""
        try:
            dialog = self._ea_dialog()
            dismiss = _first_visible(dialog.get_by_role("button", name=re.compile(r"^dismiss$", re.I))) if dialog is not None else None
            if dismiss is None:
                return
            dismiss.click()
            self.page.wait_for_timeout(800)
            # "Save this application?" is its own (alert) dialog on top of the Easy Apply window.
            save = _first_visible(self.page.locator("[role=alertdialog], [role=dialog]").get_by_role(
                "button", name=re.compile(r"^save$", re.I)))
            if save is not None:
                save.click()
        except Exception:
            pass

    def _ea_unfollow(self, dialog):
        """LinkedIn ticks 'Follow <company>' by default; don't follow every company you apply to."""
        box = dialog.locator("input[type=checkbox][id*='follow-company']")
        try:
            if box.count() and box.first.is_checked():
                try:
                    box.first.uncheck(force=True, timeout=3000)
                except Exception:
                    dialog.locator("label[for*='follow-company']").first.click(timeout=3000)
        except Exception:
            pass

    def _ea_confirm(self):
        page = self.page
        deadline = time.time() + 30
        while time.time() < deadline:
            page.wait_for_timeout(1500)
            text = f"{self._text(self._ea_dialog())} {self._text(page.locator('main').first)[:3000]}"
            sent = LI_SENT.search(text)
            if sent:
                done = _first_visible(page.get_by_role("button", name=re.compile(r"^(done|dismiss|not now)$", re.I)))
                if done is not None:
                    try:
                        done.click(timeout=3000)
                    except Exception:
                        pass
                return "LinkedIn: " + re.sub(r"\s+", " ", text[max(0, sent.start() - 30):sent.end() + 60]).strip()
            errors = self._ea_errors()
            if errors:
                raise ManualAction("needs_manual", "LinkedIn didn't accept the application: " + "; ".join(errors[:3]))
        raise ManualAction("needs_manual", "Pressed Submit on LinkedIn but no confirmation appeared. Check LinkedIn → "
                                           "My jobs → Applied before retrying.")

    def easy_apply(self, submit=True, keep_open=False):
        """Apply with LinkedIn Easy Apply, step by step. Returns ("submitted", confirmation), ("review", None) when
        submit=False (filled up to the final step) or ("missing", [questions]) when it needs answers from you."""
        from . import linkedin

        page = self.page
        self.national_phone = self.assume_required = True
        if submit and not linkedin.easy_apply_allowed():
            raise Deferred("Today's LinkedIn Easy Apply limit is reached; the agent continues tomorrow",
                           linkedin.seconds_until_tomorrow())
        button = self._easy_button()
        if button is None:
            raise ManualAction("needs_manual", "LinkedIn's Easy Apply button disappeared. Click Open to apply yourself.")
        button.click()
        dialog = self._ea_dialog(wait_ms=12000)
        if dialog is None and "/apply" in page.url:
            self.ea_root = "main"  # the newer full-page apply flow
            dialog = self._ea_dialog()
        if dialog is None:
            if LI_LIMIT.search(self._text(page.locator("body"))[:6000]):
                linkedin.record("easy_apply_limit")
                raise Deferred("LinkedIn says today's Easy Apply limit is reached; the agent continues tomorrow",
                               linkedin.seconds_until_tomorrow())
            raise ManualAction("needs_manual", "LinkedIn's Easy Apply window didn't open. Click Open to apply yourself.")
        stalls = 0
        for _ in range(25):
            self.check_time()
            dialog = self._ea_dialog() or dialog
            text = self._text(dialog)
            if LI_LIMIT.search(text):
                linkedin.record("easy_apply_limit")
                self._ea_close()
                raise Deferred("LinkedIn says today's Easy Apply limit is reached; the agent continues tomorrow",
                               linkedin.seconds_until_tomorrow())
            missing = self.fill(root=self.ea_root, allow_empty=True, check_resume=False)
            if missing:
                if not keep_open:
                    self._ea_close()
                return "missing", missing
            final = _first_visible(dialog.get_by_role("button", name=re.compile(r"^submit application", re.I)))
            if final is not None:
                self._ea_unfollow(dialog)
                if not submit:
                    return "review", None
                final.click()
                return "submitted", self._ea_confirm()
            step = _first_visible(dialog.get_by_role("button", name=re.compile(r"^review( your application)?$", re.I)),
                                  dialog.get_by_role("button", name=re.compile(r"^(continue to next step|next)$", re.I)))
            if step is None:
                if not keep_open:
                    self._ea_close()
                raise ManualAction("needs_manual", "Couldn't find Next in LinkedIn's Easy Apply window. Click Open to finish it.")
            before = text[:800]
            step.click()
            page.wait_for_timeout(1400)
            errors = self._ea_errors()
            if errors:
                if not keep_open:
                    self._ea_close()
                return "missing", errors
            stalls = stalls + 1 if self._text(self._ea_dialog() or dialog)[:800] == before else 0
            if stalls >= 2:
                if not keep_open:
                    self._ea_close()
                raise ManualAction("needs_manual", "LinkedIn's Easy Apply didn't move past a step. Click Open to finish it.")
        if not keep_open:
            self._ea_close()
        raise ManualAction("needs_manual", "LinkedIn's Easy Apply had more steps than expected. Click Open to finish it.")

    def open_form(self, ats):
        page = self.page
        if ats == "lever" and "/apply" not in page.url:
            page.goto(page.url.rstrip("/") + "/apply", wait_until="domcontentloaded")
        if ats == "ashby":
            tab = page.get_by_role("tab", name=re.compile("application", re.I))
            if tab.count():
                tab.first.click()
        if ats == "greenhouse":
            # Some boards (Stripe, Rubrik) redirect to a company careers page without the form; the embed URL never does.
            match = re.match(r"greenhouse:(.+)-(\d+)$", self.job.get("id", ""))
            self._settle(timeout=10000)
            if match and "greenhouse.io" not in page.url and not page.locator("input[type=file]").count():
                page.goto(f"https://boards.greenhouse.io/embed/job_app?for={match[1]}&token={match[2]}",
                          wait_until="domcontentloaded")
                self._settle()
            button = page.get_by_role("button", name=re.compile(r"^apply", re.I))
            if button.count() and button.first.is_visible():
                button.first.click()
        if ats == "workable":
            button = page.get_by_role("button", name=re.compile(r"apply for this job", re.I))
            if button.count() and button.first.is_visible():
                button.first.click()
        page.wait_for_timeout(1500)

    def check_blockers(self):
        page = self.page
        for frame in page.frames:
            if any(marker in (frame.url or "") for marker in CAPTCHA_FRAMES):
                try:
                    element = frame.frame_element()
                    box, visible = element.bounding_box(), element.is_visible()
                except Exception:
                    box, visible = None, False
                if box and box["height"] > 60 and visible:
                    raise ManualAction("blocked", f"CAPTCHA on {urlparse(page.url).hostname}. The agent never solves "
                                                  f"CAPTCHAs; click Open to finish this one yourself.")
        body = page.inner_text("body")[:4000] if page.locator("body").count() else ""
        has_form = page.locator("input[type=file], input[type=email]").count() > 0
        login_wall = page.locator("input[type=password]:visible").count() > 0 or re.search(
            r"(sign|log)\s?in\s+(to|before you)\s+(apply|continue)|create an account to apply", body, re.I)
        if login_wall and not has_form:
            raise ManualAction("login_required", f"{urlparse(page.url).hostname} wants you to sign in. Sign in once via "
                                                 f"Accounts (or Open this job); logins are kept. Then Retry.")
        if re.search(r"no longer (accepting|available|open)|position (has been )?(filled|closed)|job not found|page not found",
                     body, re.I):
            raise ManualAction("blocked", "Posting appears closed or unavailable")

    # ---- filling -------------------------------------------------------------------------------------------------
    def _collect(self, root=None):
        fields = self.page.evaluate(COLLECT_JS, root)
        if self.assume_required:
            for field in fields:
                if field["type"] not in ("checkbox", "file") and not re.search(r"optional", f"{field['label']} {field['question']}", re.I):
                    field["required"] = True
        return fields

    def _pick(self, option):
        """Tick a radio/checkbox option; styled inputs (LinkedIn) sometimes only react to their label."""
        try:
            self.page.locator(f"[data-ja='{option['idx']}']").check(force=True, timeout=4000)
        except Exception:
            if not option["id"] or "'" in option["id"]:
                raise
            self.page.locator(f"label[for='{option['id']}']").first.click(timeout=4000)

    def fill(self, root=None, allow_empty=False, check_resume=True):
        """Fill the form (or only the part inside `root`, a CSS selector). Returns the required fields still empty."""
        page, job, profile = self.page, self.job, self.profile
        page.set_default_timeout(10000)
        fields = self._collect(root)
        if not fields:
            if allow_empty:
                return []
            raise ManualAction("needs_manual", "No application form found on the page")

        files = [f for f in fields if f["type"] == "file"
                 and not re.search(r"cover|autofill|transcript", f"{f['label']} {f['name']} {f['id']}", re.I)]
        resume_inputs = [f for f in files if re.search(r"resume|\bcv\b", f"{f['label']} {f['name']} {f['id']}", re.I)]
        target = resume_inputs or files[:1]
        if target:
            page.locator(f"[data-ja='{target[0]['idx']}']").set_input_files(job["resume_path"])
            page.wait_for_timeout(3000)  # ATS résumé parsers may autofill fields; fill afterwards
            # Résumé parsing re-renders React forms and drops the data-ja markers, so collect again.
            fields = self._collect(root)
        self.check_time()

        groups = {}
        for field in fields:
            if field["type"] == "radio" or (field["type"] == "checkbox" and field["question"]
                                            and not ACK.search(field["question"]) and not ACK.search(field["label"])):
                groups.setdefault(field["name"] or field["question"], []).append(field)

        for options in groups.values():
            question = options[0]["question"] or options[0]["label"]
            labels = [o["label"] for o in options]
            if VOLUNTARY.search(question):
                choice = next((l for l in labels if DECLINE.search(l)), None) if profile.get("decline_voluntary_disclosures") else None
            else:
                key, value = answer_for(question, profile)
                choice = choose_option(key, value, labels)
                if (not choice and key is None and any(o["required"] for o in options)
                        and not any(o["value"] == "on" for o in options)):  # keep answers the portal pre-filled
                    choice = self._smart_choice(question, labels)
            if choice:
                self._try(question, lambda: self._pick(options[labels.index(choice)]))

        for field in fields:
            self.check_time()
            if field["type"] in ("file", "radio"):
                continue
            locator = page.locator(f"[id='{field['id']}']" if field["id"] and "'" not in field["id"] else f"[data-ja='{field['idx']}']").first
            label = field["label"]
            if field["type"] == "checkbox":
                if ACK.search(f"{field['question']} {label}") and profile.get("accept_privacy_acknowledgements"):
                    self._try(label, lambda: locator.check(force=True))
                continue
            if field["tag"] == "select":
                if VOLUNTARY.search(label):
                    option = next((o for o in field["options"] if DECLINE.search(o)), None) \
                        if profile.get("decline_voluntary_disclosures") else None
                else:
                    key, value = answer_for(label, profile)
                    option = choose_option(key, value, field["options"])
                    if not option and key is None and field["required"] and not field["value"]:
                        option = self._smart_choice(label, field["options"])
                if option:
                    self._try(label, lambda: locator.select_option(label=option))
                continue
            if field["value"].strip():
                continue
            if field["role"] == "combobox":
                self._try(label, lambda: self._fill_combobox(locator, label, field["required"]))
                continue
            key, value = answer_for(label, profile)
            if key == "phone" and self.national_phone:
                value = re.sub(r"\D", "", re.sub(r"^\s*\+\d{1,3}", "", value))  # the country code has its own picker
            if not value and key is None:
                essay = field["tag"] == "textarea" or bool(answers.ESSAY.search(label))
                value = self._smart_text(label, essay=essay, required=field["required"] or field["tag"] == "textarea")
            if value and key != "privacy_ack":
                self._try(label, lambda: locator.fill(value))
        page.wait_for_timeout(800)
        return self.missing(root, check_resume)

    def _try(self, label, action):
        try:
            action()
        except Exception as exc:
            self.log("warn", f"Could not fill '{label[:60]}': {str(exc)[:120]}")

    def _fill_combobox(self, locator, label, required):
        page, profile = self.page, self.profile
        if VOLUNTARY.search(label):
            if not profile.get("decline_voluntary_disclosures"):
                return
            key, value = "voluntary", ""
        else:
            key, value = answer_for(label, profile)
            if not value and key is None and required:
                value = self._smart_text(label, essay=False, required=True)
            if not value:
                return
        locator.scroll_into_view_if_needed()
        locator.click()
        page.wait_for_timeout(700)
        # Only the open menu's options: native <option>s of other selects also have role=option.
        options = page.locator("[role=option]:visible")
        texts = [t.strip() for t in options.all_inner_texts()]
        term = value.split(",")[0] if key == "location" else value.split()[0] if key in ("school", "degree") else value

        def pick(texts):
            if key == "voluntary":
                return next((t for t in texts if DECLINE.search(t)), None)
            return choose_option(key, value if key in ("school", "degree") else term, texts)

        choice = pick(texts)
        if not choice and key != "voluntary":
            locator.fill(term if key != "years_experience" else "")
            page.wait_for_timeout(1800)
            texts = [t.strip() for t in options.all_inner_texts()]
            choice = pick(texts)
        if choice:
            options.nth(texts.index(choice)).click()
        else:
            locator.fill("")
            page.keyboard.press("Escape")

    # ---- learned and AI answers ----------------------------------------------------------------------------------
    def _bank(self, question):
        saved = db.answer_lookup(question)
        if saved:
            self.log("info", f"Answered '{question[:60]}' from your answer bank")
            return saved["answer"]
        return None

    def _smart_choice(self, question, options):
        options = [o for o in options if o and o.strip()]
        saved = self._bank(question)
        if saved:
            choice = choose_option(None, saved, options) or next(
                (o for o in options if o.strip().lower() == saved.strip().lower()), None)
            if choice:
                return choice
        answer = self._ai(question, options=options)
        if answer:
            choice = next((o for o in options if o.strip().lower() == answer.strip().lower()), None)
            if choice:
                db.answer_save(question, choice, "ai")
                return choice
        return None

    def _smart_text(self, question, essay, required):
        saved = self._bank(question)
        if saved:
            return saved
        if not required:
            return ""
        if essay:
            if not self.profile.get("draft_free_text_answers"):
                return ""
            drafted = self._ai(question, essay=True)
            if drafted:
                return drafted
            if answers.ESSAY.search(question) or answers.LINKS.search(question):
                self.log("info", f"Drafted answer for '{question[:60]}' from résumé facts")
                return answers.draft(question, self.job, self.profile)
            return ""
        answer = self._ai(question)
        if answer:
            db.answer_save(question, answer, "ai")
        return answer or ""

    def _ai(self, question, options=None, essay=False):
        if not self.use_ai or self.ai_calls >= self.MAX_AI_CALLS:
            return None
        self.ai_calls += 1
        profile = {k: self.profile.get(k) for k in AI_PROFILE_FIELDS if self.profile.get(k)}
        job = self.job
        prompt = (
            f"FACTS ABOUT THE CANDIDATE (verified; the only source of truth):\n{intelligence.fact_sheet()}\n\n"
            f"STANDARD ANSWERS: {json.dumps(profile, ensure_ascii=False)}\n\n"
            f"JOB: {job.get('title')} at {job.get('company')} ({job.get('location')})\n"
            f"JOB DESCRIPTION (excerpt): {(job.get('description') or '')[:1800]}\n\n"
            f"APPLICATION QUESTION: {question}\n"
            + (f"OPTIONS (choose exactly one and copy it verbatim): {json.dumps(options, ensure_ascii=False)}\n" if options else "")
            + ("Write a specific first-person answer of 60-120 words that connects real facts above to this job.\n"
               if essay else "Answer as briefly as the question allows.\n")
            + 'Return JSON: {"answer": "...", "confident": true or false}. Use "UNKNOWN" with confident=false if the '
              "facts do not answer it.")
        try:
            data = llm.ask_json(AI_SYSTEM, prompt)
        except llm.LLMError as exc:
            self.use_ai = False
            self.log("warn", f"AI answers unavailable for this application: {str(exc)[:150]}")
            return None
        answer = str(data.get("answer") or "").strip()
        if not answer or answer.upper() == "UNKNOWN" or not data.get("confident"):
            self.log("info", f"AI could not answer '{question[:60]}' from your facts; left for you")
            return None
        self.log("info", f"AI answered '{question[:60]}' → '{answer[:100]}'")
        return answer

    # ---- validation, submission, confirmation --------------------------------------------------------------------
    def missing(self, root=None, check_resume=True):
        page = self.page
        fields = self._collect(root)
        groups, missing = {}, []
        for field in fields:
            if field["type"] in ("radio", "checkbox"):
                key = field["name"] or field["question"]
                entry = groups.setdefault(key, {"required": False, "checked": False, "label": field["question"] or field["label"]})
                entry["required"] |= field["required"]
                entry["checked"] |= field["value"] == "on"
            elif field["type"] == "file":
                continue
            elif field["required"] and not field["value"].strip():
                missing.append(field["label"] or field["name"])
        missing += [g["label"] or name for name, g in groups.items() if g["required"] and not g["checked"]]
        if check_resume and not page.locator("input[type=file]").count() and not re.search(r"resume|cv", page.inner_text("body"), re.I):
            missing.append("Résumé upload (no upload field found)")
        return list(dict.fromkeys(re.sub(r"\s+", " ", m).strip()[:120] for m in missing if m))

    def click_submit(self):
        candidates = self.page.locator("button[type=submit], input[type=submit], button")
        for index in range(candidates.count()):
            button = candidates.nth(index)
            try:
                if not button.is_visible():
                    continue
                text = button.inner_text() if button.evaluate("e => e.tagName") == "BUTTON" else button.get_attribute("value")
                if SUBMIT_TEXT.search(text or ""):
                    button.scroll_into_view_if_needed()
                    button.click()
                    return
            except Exception:
                continue
        raise ManualAction("needs_manual", "Form was filled, but no Submit button was found. Click Open to submit it yourself.")

    def await_confirmation(self, before):
        page = self.page
        deadline = time.time() + 30
        body = ""
        while time.time() < deadline:
            page.wait_for_timeout(1500)
            try:
                body = page.inner_text("body")
            except Exception:
                continue
            match = CONFIRMATION.search(body)
            if match:
                start = max(0, match.start() - 40)
                return re.sub(r"\s+", " ", body[start:match.end() + 120]).strip()
            if re.search(r"/(confirmation|thank[s-]?you|thanks|success)", page.url, re.I) and page.url != before:
                return f"Redirected to confirmation page {page.url}"
            self.check_blockers()
        errors = page.locator("[class*='error'], [role='alert'], [aria-invalid='true']")
        detail = "; ".join(t.strip() for t in errors.all_inner_texts() if t.strip())[:300] if errors.count() else ""
        if re.search(r"security code|verification code|enter the code|sent (a|an) (code|email)", body or "", re.I):
            # The emailed code must be typed into THIS tab, so it is the one case where the tab stays open.
            raise ManualAction("needs_manual", "The portal emailed you a security code. Enter it in the open tab to finish.",
                               keep_tab=True)
        if not detail and any("recaptcha" in (f.url or "") for f in page.frames):
            raise ManualAction("blocked", "Form fully filled, but the site's invisible reCAPTCHA blocked the automated "
                                          "submit. Click Open and press Submit yourself.")
        raise ManualAction("needs_manual", "Clicked Submit but no confirmation appeared. "
                           + (f"Portal says: {detail}" if detail else "Click Open to check before retrying."))

    def screenshot(self, path):
        try:
            self.page.screenshot(path=str(path), full_page=False, timeout=10000)
            return str(path)
        except Exception:
            return None

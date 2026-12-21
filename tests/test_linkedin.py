"""LinkedIn automation tests: message composition and ranking (pure), pacing and approvals (temp database), the
browser flows (referral search, invites, acceptance, messaging, replies, Easy Apply) against tests/fake_linkedin.py,
and the agent wiring. Nothing touches the real LinkedIn, your browser profile, settings, profile.json, résumé or database.

Run from the project root:  python -m unittest discover -s tests -p "test_linkedin.py" -v
"""
import atexit
import re
import shutil
import sys
import tempfile
import time
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

TMP = Path(tempfile.mkdtemp(prefix="lazyapply-li-tests-"))
from jobapp import config  # noqa: E402

# Tests run against the committed example templates, never your personal profile/settings/résumé.
shutil.copy(ROOT / "settings.example.json", TMP / "settings.json")
shutil.copy(ROOT / "profile.example.json", TMP / "profile.json")
(TMP / "resume").mkdir()
shutil.copy(ROOT / "resume" / "base_resume.example.tex", TMP / "resume" / "base_resume.tex")
from jobapp import answers, db, intelligence, tailor, vault  # noqa: E402


def _point():
    """Other test modules re-point the shared paths on import; (re)claim them."""
    config.SETTINGS_PATH, config.PROFILE_PATH = TMP / "settings.json", TMP / "profile.json"
    config.DB_PATH, config.SHOTS_DIR = TMP / "jobs.db", TMP / "shots"
    config.RESUME_DIR = answers.RESUME_DIR = intelligence.RESUME_DIR = tailor.RESUME_DIR = TMP / "resume"
    db.DB_PATH = TMP / "jobs.db"
    vault.SECRETS_PATH = TMP / "secrets.json"


_point()
from jobapp import agent as agent_module, forms, intelligence, linkedin, llm  # noqa: E402
import fake_linkedin  # noqa: E402

FAST = types.SimpleNamespace(randint=lambda a, b: min(a, 40), uniform=lambda a, b: a, random=lambda: 0.0)
PROFILE = config.load_profile()
JOB = {"id": "linkedin:4001", "source": "linkedin", "company": "FirstWork", "title": "Software Engineer",
       "location": "Bengaluru, Karnataka, India", "url": "https://www.linkedin.com/jobs/view/4001/", "ats": "linkedin",
       "description": ("FirstWork builds AI-powered products end to end. You will build backend services in Go, design Kafka "
                       "event pipelines, deploy on Kubernetes and work with LLMs and RAG to ship AI agents to customers. "
                       "You will own features from design to production and work closely with product and design."),
       "exp_min": 1, "fit": "match", "match_score": 82}


def setUpModule():
    _point()
    db.init()
    config.update_settings({"min_ctc_lpa": 12, "linkedin": {"active_from": 0, "active_to": 24, "min_gap_seconds": 20,
                                                            "enabled": True, "easy_apply": True}})


# TMP holds copies of settings.json / profile.json. Modules that run later may still read the paths pointed here, so it
# is removed when the test process exits rather than in tearDownModule.
atexit.register(shutil.rmtree, TMP, ignore_errors=True)


def reset():
    _point()
    with db.connect() as conn:
        for table in ("li_campaigns", "li_people", "li_messages", "li_actions", "li_companies", "jobs", "events", "answers"):
            conn.execute(f"DELETE FROM {table}")
    linkedin.STATE.update(current=None, last_error=None, signed_in=None, signin_retry=0.0, next_ok=0.0, next_search=0.0,
                          next_check=time.time() + 3600, check_requested=False, followup_scan=0.0, last_check=None,
                          selftest_requested=False, selftest=None)


def add_job(**overrides):
    job = {**JOB, **overrides}
    db.upsert_found(job)
    return db.get(job["id"])


def person(**fields):
    base = {"name": "Anand Kumar", "headline": "Senior Software Engineer at FirstWork", "location": "Bengaluru, Karnataka, India",
            "profile_url": f"{linkedin.BASE}/in/anand-kumar-123/", "degree": "2nd", "mutual": 3, "category": "engineer",
            "score": 50, "reasons": ["Engineer"]}
    return {**base, **fields}


# ---- pure: names, titles, message --------------------------------------------------------------------------------
class ComposeTests(unittest.TestCase):
    def test_first_names(self):
        cases = {"Dr. Anand Kumar": "Anand", "A. Kumar": "A. Kumar", "ANAND KUMAR": "Anand", "rahul sharma": "Rahul",
                 "Priya \U0001F680 Sharma": "Priya", "Sneha Reddy, PMP": "Sneha", "Anand Kumar (He/Him)": "Anand",
                 "McKenzie Rao": "McKenzie", "": "there"}
        for raw, expected in cases.items():
            self.assertEqual(linkedin.first_name(raw), expected, raw)

    def test_role_and_company_cleaning(self):
        roles = {"Software Engineer  - Go/Python Distributed Systems - 7 to 12 yrs - BLR": "Software Engineer",
                 "Software Engineer | Golang, AWS, K8's, Microservices | 7 to 11 Years | Bangalore": "Software Engineer",
                 "Software Engineer II - Backend (Bengaluru, Hybrid)": "Software Engineer II", "SDE 2, Bangalore": "SDE 2",
                 "SDE-2 (3+ years)": "SDE-2", "Software Development Engineer - II": "Software Development Engineer II",
                 "Member of Technical Staff (2-4 yrs) - Hyderabad": "Member of Technical Staff",
                 "Senior Software Engineer, Payments": "Senior Software Engineer, Payments"}
        for raw, expected in roles.items():
            self.assertEqual(linkedin.clean_role(raw), expected, raw)
        self.assertEqual(linkedin.clean_company("Razorpay Software Private Limited"), "Razorpay")
        self.assertEqual(linkedin.clean_company("Stripe, Inc."), "Stripe")
        self.assertEqual(linkedin.clean_company("Amadeus Software Labs"), "Amadeus Software Labs")

    def test_message_follows_the_template(self):
        job = {**JOB, "url": "https://example.com/jobs/1"}
        text = linkedin.compose(person(invited_at="2026-12-01T10:00:00+00:00", school="Thapar"), job,
                                hook="build AI-powered products end to end", when=datetime(2026, 12, 1, 19, 5),
                                settings={**linkedin.cfg(), "template": ""})
        lines = text.split("\n")
        self.assertEqual(lines[0], "Hello Anand, good evening.")
        self.assertEqual(lines[1], "Thanks for accepting my connection request.")
        self.assertIn("I am Ashish, currently working as an SDE at Amadeus. I noticed we're both Thapar alumni.", text)
        self.assertIn("I came across FirstWork's Software Engineer opening, and the opportunity to build AI-powered products "
                      "end to end really caught my interest. It's the kind of path I want to grow in.", text)
        bullets = [line for line in lines if line.startswith("- ")]
        self.assertEqual(len(bullets), 3)
        self.assertIn("A quick snapshot of what I've worked on:\n- ", text)
        self.assertIn("I'd love the opportunity to contribute to what FirstWork is building. Would you be comfortable "
                      "referring me for this role?", text)
        self.assertIn("Job link: https://example.com/jobs/1", text)
        self.assertTrue(text.endswith("Completely understand if you are busy or if it isn't a fit. Really appreciate your time!"
                                      "\n\nThanks"))
        self.assertNotRegex(text, r"\{\w+\}")
        self.assertNotIn("\n\n\n", text)

    def test_message_variants(self):
        job = dict(JOB)
        recruiter = linkedin.compose(person(name="Priya Sharma", category="recruiter"), job, hook="build things",
                                     when=datetime(2026, 12, 1, 9, 0))
        self.assertTrue(recruiter.startswith("Hello Priya, good morning.\nHope you're doing well."))  # existing connection
        self.assertIn("Would you be open to considering my profile for this role?", recruiter)
        self.assertIn("I'm pursuing my M.Tech in AI there.", linkedin.compose(person(school="BITS Pilani"), job, hook="x y z"))
        self.assertIn("I noticed you were at Amadeus as well.", linkedin.compose(person(ex_amadeus=1), job, hook="x y z"))
        followup = linkedin.compose(person(), job, kind="followup", when=datetime(2026, 12, 1, 14, 0))
        self.assertTrue(followup.startswith("Hi Anand, hope you're doing well."))
        self.assertIn("Just following up on my note about the Software Engineer opening at FirstWork.", followup)
        self.assertIn(f"Job link: {JOB['url']}", followup)

    def test_greeting_is_retimed_when_sent(self):
        body = "Hello Anand, good morning.\nThanks for accepting.\n\nHave a good morning ahead"
        sent = linkedin.refresh_greeting(body, when=datetime(2026, 12, 1, 20, 0))
        self.assertTrue(sent.startswith("Hello Anand, good evening.\n"))
        self.assertTrue(sent.endswith("Have a good morning ahead"))  # only the greeting line changes
        self.assertEqual(linkedin.time_of_day(datetime(2026, 1, 1, 13, 0)), "afternoon")
        self.assertEqual(linkedin.time_of_day(datetime(2026, 1, 1, 2, 0)), "evening")

    def test_custom_templates_never_break_drafting(self):
        settings = {**linkedin.cfg(), "template": "Hi {first_name}! {unknown} {company}"}
        self.assertEqual(linkedin.compose(person(), JOB, hook="x y z", settings=settings), "Hi Anand! {unknown} FirstWork")
        broken = linkedin.compose(person(), JOB, hook="x y z", settings={**linkedin.cfg(), "template": "Hi {first_name"})
        self.assertTrue(broken.startswith("Hello Anand"))  # falls back to the default template

    def test_snapshot_is_relevant_and_unique(self):
        ai = linkedin.snapshot({"title": "AI Engineer", "description": "LLM, RAG, AI agents, vector search, Azure"}, 3,
                               linkedin.cfg()["highlights"])
        self.assertTrue(any(re.search(r"RAG|Agent", line) for line in ai), ai)
        go = linkedin.snapshot({"title": "Backend Engineer", "description": "Go microservices, Kubernetes, Docker, gRPC"}, 3,
                               linkedin.cfg()["highlights"])
        self.assertTrue(any("Go microservices" in line for line in go), go)
        for picked in (ai, go):
            self.assertEqual(len(picked), 3)
            for i, a in enumerate(picked):
                for b in picked[i + 1:]:
                    self.assertFalse(linkedin._similar(a, b), (a, b))
            self.assertTrue(all(line.endswith(".") and len(line) <= 130 for line in picked))

    def test_punchy_bullets(self):
        self.assertEqual(linkedin.punchy("Migrated 15 legacy C++ services to Golang microservices, enabling independent "
                                         "deployments and simpler service ownership."),
                         "Migrated 15 legacy C++ services to Go microservices.")
        self.assertEqual(linkedin.punchy("Automated financial-incident detection with Python, identifying production data "
                                         "desyncs and reducing revenue risk."), "Automated financial-incident detection with Python.")
        long = linkedin.punchy("Built Unified Relational RAG Pipeline for RFP Scoring Agent: designed end-to-end Azure AI Search "
                               "system combining vector embeddings with relational MDM data.")
        self.assertEqual(long, "Built Unified Relational RAG Pipeline for RFP Scoring Agent.")

    def test_hook_must_come_from_the_jd(self):
        job = dict(JOB)
        self.assertEqual(linkedin.valid_hook("Build AI-powered products end to end.", job), "build AI-powered products end to end")
        self.assertEqual(linkedin.valid_hook("the opportunity to design Kafka event pipelines", job), "design Kafka event pipelines")
        for bad in ("work on exciting cutting-edge problems", "build FirstWork's platform for customers", "scale to 10 million users",
                    "paint watercolour landscapes for galleries", "go"):
            self.assertIsNone(linkedin.valid_hook(bad, job), bad)
        self.assertIn("AI-powered products", linkedin.fallback_hook(job))

    def test_ai_hook_is_validated(self):
        with mock.patch.object(llm, "configured", lambda: True), \
                mock.patch.object(llm, "ask_json", lambda *a, **k: {"phrase": "revolutionise the world with 10x growth"}):
            self.assertIsNone(linkedin.ai_hook(JOB))
        with mock.patch.object(llm, "configured", lambda: True), \
                mock.patch.object(llm, "ask_json", lambda *a, **k: {"phrase": "build backend services in Go and Kafka"}):
            self.assertEqual(linkedin.ai_hook(JOB), "build backend services in Go and Kafka")


# ---- pure: people ---------------------------------------------------------------------------------------------------
class PeopleTests(unittest.TestCase):
    def test_mutual_counts(self):
        self.assertEqual(linkedin.parse_mutual("Rahul Verma and 11 other mutual connections"), 12)
        self.assertEqual(linkedin.parse_mutual("Rahul Verma, Sneha Rao and 4 other mutual connections"), 6)
        self.assertEqual(linkedin.parse_mutual("7 mutual connections"), 7)
        self.assertEqual(linkedin.parse_mutual("Rahul and Sneha are mutual connections"), 2)
        self.assertEqual(linkedin.parse_mutual("Rahul is a mutual connection"), 1)
        self.assertEqual(linkedin.parse_mutual(""), 0)

    def test_card_parsing_drops_noise(self):
        card = {"name": "Anand Kumar", "url": "https://x/in/anand-kumar-123/",
                "lines": ["Anand Kumar", "View Anand Kumar’s profile", "• 2nd", "2nd degree connection",
                          "Senior Software Engineer at FirstWork", "Bengaluru, Karnataka, India",
                          "Past: Thapar Institute of Engineering and Technology", "Rahul and 11 other mutual connections", "Connect"]}
        card["text"] = " | ".join(card["lines"])
        parsed = linkedin.parse_card(card, "FirstWork")
        self.assertEqual(parsed["headline"], "Senior Software Engineer at FirstWork")
        self.assertEqual(parsed["location"], "Bengaluru, Karnataka, India")
        self.assertEqual(parsed["degree"], "2nd")
        self.assertEqual(parsed["mutual"], 12)
        self.assertEqual(parsed["profile_url"], f"{linkedin.BASE}/in/anand-kumar-123/")
        merged = {**card, "lines": ["Anand Kumar View Anand Kumar’s profile • 2nd 2nd degree connection",
                                    "Senior Software Engineer at FirstWork"]}
        self.assertEqual(linkedin.parse_card(merged, "FirstWork")["headline"], "Senior Software Engineer at FirstWork")
        self.assertIsNone(linkedin.parse_card({**card, "name": "LinkedIn Member"}, "FirstWork"))
        # keyword search without a company filter keeps only people who currently show the company
        self.assertIsNone(linkedin.parse_card({**card, "lines": ["Anand Kumar", "Engineer at Other Co"], "text": "Engineer at Other Co"},
                                              "FirstWork", filtered=False))
        self.assertIsNone(linkedin.parse_card({**card, "lines": ["Anand Kumar", "Engineer at Acme | ex-FirstWork"],
                                               "text": "Engineer at Acme | ex-FirstWork"}, "FirstWork", filtered=False))

    def test_ranking(self):
        cands = [
            person(name="Eng Two", profile_url="u1", headline="Software Engineer at FirstWork", degree="3rd", mutual=0),
            person(name="Thapar Alum", profile_url="u2", headline="SDE II at FirstWork", text="Past: Thapar Institute"),
            person(name="Ex Amadeus", profile_url="u3", headline="Engineering Manager | Ex-Amadeus"),
            person(name="Gds Agent", profile_url="u4", headline="Travel consultant at FirstWork", text="Skills: Amadeus GDS"),
            person(name="Recruiter One", profile_url="u5", headline="Technical Recruiter at FirstWork", degree="2nd"),
            person(name="Recruiter Two", profile_url="u6", headline="Talent Acquisition Partner", degree="3rd"),
            person(name="Intern", profile_url="u7", headline="Software Engineering Intern"),
            person(name="Sales Person", profile_url="u8", headline="Account Executive at FirstWork"),
            person(name="Old Friend", profile_url="u9", headline="Software Engineer at FirstWork", degree="1st"),
        ]
        ranked = linkedin.rank(cands, "FirstWork", limit=8)
        names = [p["name"] for p in ranked]
        self.assertEqual(names[:2], ["Thapar Alum", "Ex Amadeus"])
        self.assertNotIn("Intern", names)
        self.assertNotIn("Sales Person", names)
        self.assertEqual(sum(p["category"] == "recruiter" for p in ranked), 1)
        self.assertIn("Recruiter One", names)
        gds = next(p for p in ranked if p["name"] == "Gds Agent")
        self.assertEqual(gds["ex_amadeus"], 0)  # listing the Amadeus GDS is not working at Amadeus
        self.assertIn("Already connected", next(p for p in ranked if p["name"] == "Old Friend")["reasons"])
        self.assertIn("Thapar alum", ranked[0]["reasons"])

    def test_search_urls(self):
        url = linkedin.people_search_url("12345", linkedin.ALUMNI_KEYWORDS, india=True)
        self.assertIn("currentCompany=%5B%2212345%22%5D", url)
        self.assertIn("geoUrn=%5B%22102713980%22%5D", url)
        self.assertIn("keywords=Thapar+OR", url)


# ---- temp database: pacing, approvals, failures --------------------------------------------------------------------
class FlowTests(unittest.TestCase):
    def setUp(self):
        reset()

    def _people(self, job_id, count=3, degree="2nd"):
        ids = []
        for i in range(count):
            ids.append(linkedin._insert_person(job_id, "FirstWork", person(name=f"Person {i}", degree=degree,
                                                                           profile_url=f"{linkedin.BASE}/in/p{i}-{degree}/")))
        return ids

    def test_next_action_priorities_and_caps(self):
        job = add_job()
        self.assertIsNone(linkedin.next_action())
        linkedin.find_people(job["id"])
        self.assertEqual(linkedin.next_action()["kind"], "search")
        linkedin.update_campaign(linkedin._row("SELECT id FROM li_campaigns")["id"], status="done")
        ids = self._people(job["id"])
        linkedin.invite(ids)
        self.assertEqual(linkedin.next_action()["kind"], "invite")
        target = ids[0]
        linkedin.update_person(target, status="connected")
        message_id = linkedin.draft_message(target)
        linkedin.approve_message(message_id)
        self.assertEqual(linkedin.next_action()["kind"], "message")  # approved messages go before invites
        linkedin.STATE["next_ok"] = time.time() + 60
        self.assertIsNone(linkedin.next_action())  # human pace: wait for the gap
        linkedin.STATE["next_ok"] = 0.0
        for _ in range(linkedin.cfg()["daily_messages"]):
            linkedin.record("message")
        self.assertEqual(linkedin.next_action()["kind"], "invite")
        for _ in range(linkedin.cfg()["daily_invites"]):
            linkedin.record("invite")
        self.assertIsNone(linkedin.next_action())  # both daily caps used
        with db.connect() as conn:
            conn.execute("DELETE FROM li_actions")
        linkedin.record("invite_limit")  # LinkedIn said "weekly invitation limit"
        self.assertTrue(linkedin.blocked("invite"))
        self.assertEqual(linkedin.next_action()["kind"], "message")
        config.update_settings({"linkedin": {"enabled": False}})
        try:
            self.assertIsNone(linkedin.next_action())
        finally:
            config.update_settings({"linkedin": {"enabled": True}})

    def test_active_hours_hold_invites_but_not_your_searches(self):
        job = add_job()
        hour = datetime.now().hour
        config.update_settings({"linkedin": {"active_from": (hour + 2) % 24, "active_to": (hour + 3) % 24 or 24}})
        try:
            ids = self._people(job["id"])
            linkedin.invite(ids)
            self.assertIsNone(linkedin.next_action())
            linkedin.find_people(job["id"])
            self.assertEqual(linkedin.next_action()["kind"], "search")  # you asked: runs now
            with db.connect() as conn:
                conn.execute("UPDATE li_campaigns SET requested_by='agent'")
            self.assertIsNone(linkedin.next_action())  # automatic searches wait for active hours
        finally:
            config.update_settings({"linkedin": {"active_from": 0, "active_to": 24}})

    def test_approvals(self):
        job = add_job()
        connected, pending = self._people(job["id"], 2)
        self.assertEqual(linkedin.invite([connected])["queued"], 1)
        linkedin.update_person(connected, status="connected", invited_at=db.now())
        message_id = linkedin.draft_message(connected)
        draft = linkedin.get_message(message_id)
        self.assertIn("Thanks for accepting my connection request.", draft["body"])
        with self.assertRaises(ValueError):
            linkedin.save_message(message_id, "   ")
        with self.assertRaises(ValueError):
            linkedin.save_message(message_id, "x" * 8000)
        linkedin.save_message(message_id, draft["body"] + "\nP.S. edited")
        linkedin.approve_message(message_id)
        self.assertEqual(linkedin.get_message(message_id)["status"], "approved")
        self.assertEqual(linkedin.draft_message(connected), message_id)  # approved drafts are never rewritten
        self.assertIn("P.S. edited", linkedin.get_message(message_id)["body"])
        with self.assertRaises(ValueError):
            linkedin.approve_message(message_id)  # only drafts
        other = linkedin.draft_message(pending)
        with self.assertRaises(ValueError):
            linkedin.approve_message(other)  # not connected yet
        linkedin.discard_message(other)
        self.assertEqual(linkedin.get_message(other)["status"], "discarded")
        linkedin.update_message(message_id, status="sent")
        with self.assertRaises(ValueError):
            linkedin.discard_message(message_id)

    def test_existing_connections_skip_the_invite(self):
        job = add_job()
        ids = self._people(job["id"], 1, degree="1st")
        self.assertEqual(linkedin.invite(ids), {"queued": 0, "drafted": 1})
        body = linkedin._row("SELECT body FROM li_messages")["body"]
        self.assertIn("Hope you're doing well.", body)
        self.assertNotIn("Thanks for accepting", body)

    def test_followup_is_drafted_once(self):
        job = add_job()
        (pid,) = self._people(job["id"], 1)
        old = (datetime.now(timezone.utc) - timedelta(days=6)).isoformat(timespec="seconds")
        linkedin.update_person(pid, status="messaged", messaged_at=old)
        linkedin.next_action()
        linkedin.STATE["followup_scan"] = 0.0
        linkedin.next_action()
        rows = linkedin._rows("SELECT * FROM li_messages WHERE kind='followup'")
        self.assertEqual(len(rows), 1)
        self.assertIn("Just following up", rows[0]["body"])

    def test_failures(self):
        job = add_job()
        (pid,) = self._people(job["id"], 1)
        linkedin.update_person(pid, status="connected")
        message_id = linkedin.draft_message(pid)
        linkedin.approve_message(message_id)
        action = {"kind": "message", "message": linkedin.get_message(message_id), "label": "Messaging Person 0"}
        linkedin.failed(action, RuntimeError("boom"))
        self.assertEqual(linkedin.get_message(message_id)["status"], "approved")  # retried later
        linkedin.failed(action, linkedin.SendUnconfirmed("not sure it went out"))
        self.assertEqual(linkedin.get_message(message_id)["status"], "failed")  # never resent automatically
        linkedin.approve_message(message_id)
        linkedin.failed({**action, "message": linkedin.get_message(message_id)}, linkedin.SignedOut("signed out"))
        self.assertEqual(linkedin.get_message(message_id)["status"], "approved")
        linkedin._signed_out()
        self.assertIsNone(linkedin.next_action())  # waits for you to sign in
        linkedin.request_check()
        self.assertIsNotNone(linkedin.next_action())
        linkedin.update_person(pid, status="invite_queued", attempts=0)
        invite = {"kind": "invite", "person": linkedin.get_person(pid), "label": "Inviting"}
        for _ in range(linkedin.MAX_ATTEMPTS):
            linkedin.failed({**invite, "person": linkedin.get_person(pid)}, RuntimeError("flaky"))
        self.assertEqual(linkedin.get_person(pid)["status"], "error")

    def test_auto_find_after_applying(self):
        strong, weak = add_job(), add_job(id="linkedin:9", url="https://x/9", match_score=40)
        linkedin.after_submit(db.get(strong["id"]))
        linkedin.after_submit(db.get(weak["id"]))
        campaigns = linkedin._rows("SELECT job_id, requested_by FROM li_campaigns")
        self.assertEqual(campaigns, [{"job_id": strong["id"], "requested_by": "agent"}])
        linkedin.update_campaign(linkedin._row("SELECT id FROM li_campaigns")["id"], status="done")
        linkedin.after_submit(db.get(strong["id"]))  # the agent never re-runs a finished search
        self.assertEqual(linkedin._row("SELECT status FROM li_campaigns")["status"], "done")

    def test_add_and_mark(self):
        job = add_job()
        pid = linkedin.add_person(job["id"], "https://www.linkedin.com/in/Some-One-1/?trk=x", "Some One", "Staff Engineer")
        self.assertEqual(linkedin.get_person(pid)["profile_url"], f"{linkedin.BASE}/in/some-one-1/")
        with self.assertRaises(ValueError):
            linkedin.add_person(job["id"], "https://www.linkedin.com/in/some-one-1/", "Some One")
        with self.assertRaises(ValueError):
            linkedin.add_person(job["id"], "https://example.com/profile", "X")
        linkedin.mark(pid, "connected")
        self.assertTrue(linkedin._row("SELECT id FROM li_messages WHERE person_id=?", (pid,)))
        linkedin.mark(pid, "referred")
        self.assertEqual(linkedin.get_person(pid)["status"], "referred")
        with self.assertRaises(ValueError):
            linkedin.mark(pid, "messaged")

    def test_easy_apply_budget(self):
        self.assertTrue(linkedin.easy_apply_allowed())
        for _ in range(linkedin.cfg()["easy_apply_daily"]):
            linkedin.record("easy_apply")
        self.assertFalse(linkedin.easy_apply_allowed())
        self.assertGreaterEqual(linkedin.seconds_until_tomorrow(), 900)

    def test_ctc_floor_for_auto_pick(self):
        rows = {"low": (6, 8), "high": (18, 25), "unknown": (None, None), "range": (10, 14), "minonly": (15, None),
                "maxonly": (None, 9)}
        for key, (low, high) in rows.items():
            add_job(id=f"greenhouse:{key}", url=f"https://x/{key}", ats="greenhouse", ctc_min=low, ctc_max=high,
                    ctc_text=None if low is None and high is None else "stated")
        picked = set(db.auto_candidates(0, 50, ["greenhouse"], min_ctc=12))
        self.assertEqual(picked, {"greenhouse:high", "greenhouse:unknown", "greenhouse:range", "greenhouse:minonly"})
        self.assertEqual(len(db.auto_candidates(0, 50, ["greenhouse"], min_ctc=0)), 6)

    def test_assistant_knows_referrals_and_ctc(self):
        from jobapp import assistant

        low = add_job(ctc_min=10, ctc_max=11, ctc_text="10-11 LPA")
        add_job(id="greenhouse:hi", url="https://x/hi", ats="greenhouse", ctc_min=20, ctc_max=30, ctc_text="20-30 LPA")
        add_job(id="greenhouse:unknown", url="https://x/unknown", ats="greenhouse")
        ids = {j["id"] for j in assistant.tool_search_jobs(min_ctc=12, limit=25)["jobs"]}
        self.assertEqual(ids, {"greenhouse:hi", "greenhouse:unknown"})
        stated = {j["id"]: j["ctc_lpa"] for j in assistant.tool_search_jobs(stated_ctc_only=True, limit=25)["jobs"]}
        self.assertEqual(stated, {low["id"]: [10, 11], "greenhouse:hi": [20, 30]})
        linkedin.find_people(low["id"])
        (pid,) = self._people(low["id"], 1)
        linkedin.update_person(pid, status="replied", reply_snippet="Sure, send me your resume")
        overview = assistant.tool_referrals_overview()
        self.assertEqual(overview["searches"][0]["company"], "FirstWork")
        self.assertEqual(overview["replies"][0]["reply"], "Sure, send me your resume")
        reply, _ = assistant._fallback("Did anyone answer my referral requests?", None)
        self.assertIn("LinkedIn referrals", reply)
        self.assertIn("1 person(s) replied", reply)

    def test_truthful_skill_years_and_phone_codes(self):
        years = PROFILE.get("years_experience", "").strip()
        self.assertEqual(forms._skill_years("How many years of work experience do you have with Ruby?", PROFILE), "0")
        self.assertEqual(forms._skill_years("How many years of work experience do you have with Kafka?", PROFILE), years)
        self.assertEqual(forms._skill_years("How many years of professional experience do you have?", PROFILE), years)
        self.assertEqual(forms.choose_option("phone", "+91 90000 00000", ["Select an option", "United States (+1)", "India (+91)"]),
                         "India (+91)")

    def test_profile_updates_are_validated(self):
        before = config.load_profile()
        config.update_profile({"email": "apply.me@example.com", "years_experience": "1.5"})
        after = config.load_profile()
        self.assertEqual(after["email"], "apply.me@example.com")
        self.assertEqual(after["years_experience"], "1.5")
        self.assertEqual(after["full_name"], before["full_name"])  # other fields untouched
        for bad in ({"email": "not-an-email"}, {"years_experience": "a lot"}, {"full_name": "X"}, {"linkedin": "linkedin.com/in/x"}):
            with self.assertRaises(ValueError):
                config.update_profile(bad)
        config.update_profile({"email": before["email"], "years_experience": before["years_experience"]})


# ---- browser: the real Playwright code against the fake LinkedIn ----------------------------------------------------------
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("playwright is not installed")
        cls.server, cls.base = fake_linkedin.start()
        cls.saved_base = linkedin.BASE
        linkedin.BASE = cls.base
        cls.pw = sync_playwright().start()
        try:
            cls.browser = cls.pw.chromium.launch(channel="msedge", headless=True)
        except Exception:
            try:
                cls.browser = cls.pw.chromium.launch(headless=True)
            except Exception as exc:
                cls.pw.stop()
                cls.server.shutdown()
                linkedin.BASE = cls.saved_base
                raise unittest.SkipTest(f"no browser available: {exc}")
        cls.context = cls.browser.new_context()
        cls.context.add_cookies([{"name": "li_at", "value": "test", "url": cls.base}])
        cls.patches = [mock.patch.object(linkedin, "random", FAST), mock.patch.object(llm, "configured", lambda: False)]
        for patch in cls.patches:
            patch.start()

    @classmethod
    def tearDownClass(cls):
        for patch in cls.patches:
            patch.stop()
        cls.context.close()
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        linkedin.BASE = cls.saved_base

    def setUp(self):
        reset()
        fake_linkedin.WORLD = fake_linkedin.World(emails=("someone.else@example.com", PROFILE["email"]))

    def run_action(self, action, context=None):
        page = (context or self.context).new_page()
        try:
            linkedin.perform(context or self.context, page, action)
        finally:
            page.close()
            linkedin.STATE["next_ok"] = 0.0
            linkedin.STATE["next_search"] = 0.0

    def people(self):
        return {p["name"]: p for p in linkedin._rows("SELECT * FROM li_people")}

    def test_referral_flow_end_to_end(self):
        world = fake_linkedin.WORLD
        job = add_job(url=f"{self.base}/jobs/view/4001/")
        linkedin.find_people(job["id"])
        self.run_action(linkedin.next_action())
        company = linkedin._row("SELECT * FROM li_companies")
        self.assertEqual((company["slug"], company["company_id"]), ("firstwork-ai", "12345"))  # not "FirstWorks Staffing"
        self.assertTrue(any("currentCompany=%5B%2212345%22%5D" in r and "Thapar" in r for r in world.requests))
        people = self.people()
        self.assertEqual(set(people), {"Anand Kumar", "Priya Sharma", "Sneha Reddy", "Deepa Iyer", "Karan Shah", "Meera Nair"})
        anand = people["Anand Kumar"]
        self.assertEqual((anand["headline"], anand["location"], anand["degree"], anand["mutual"]),
                         ("Senior Software Engineer at FirstWork", "Bengaluru, Karnataka, India", "2nd", 12))
        self.assertIn("Thapar alum", anand["reasons"])
        self.assertIn("Ex-Amadeus", people["Priya Sharma"]["reasons"])
        campaign = linkedin._row("SELECT * FROM li_campaigns")
        self.assertEqual((campaign["status"], campaign["found"]), ("done", 6))

        result = linkedin.invite([p["id"] for p in people.values()])
        self.assertEqual(result, {"queued": 5, "drafted": 1})  # Deepa is already a connection
        while True:
            action = linkedin.next_action()
            if not action or action["kind"] != "invite":
                break
            self.run_action(action)
        people = self.people()
        self.assertEqual(sorted(world.invites), ["anand-kumar-123", "priya-sharma-9", "sneha-r"])  # Priya via "More"
        self.assertEqual(people["Meera Nair"]["status"], "invited")  # already pending: nothing sent
        self.assertEqual(people["Karan Shah"]["status"], "error")
        self.assertIn("email", people["Karan Shah"]["error"])
        self.assertEqual(people["Anand Kumar"]["school"], "Thapar")  # confirmed from the profile's education
        self.assertEqual(people["Priya Sharma"]["ex_amadeus"], 1)
        self.assertEqual(linkedin.used_today("invite"), 3)

        late = linkedin.add_person(job["id"], f"{self.base}/in/zoya-k/", "Zoya Khan", "Staff Engineer")
        linkedin.invite([late])
        world.invite_limit = True
        action = linkedin.next_action()
        with self.assertRaises(linkedin.LimitReached) as raised:
            self.run_action(action)
        linkedin.failed(action, raised.exception)
        self.assertEqual(linkedin.get_person(late)["status"], "invite_queued")
        self.assertTrue(linkedin.blocked("invite"))
        self.assertNotIn("zoya-k", world.invites)

        world.accepted = {"anand-kumar-123", "priya-sharma-9"}
        linkedin.request_check()
        self.run_action(linkedin.next_action())
        drafts = {m["name"]: m for m in linkedin._rows(
            "SELECT m.*, p.name FROM li_messages m JOIN li_people p ON p.id=m.person_id WHERE m.status='draft'")}
        self.assertEqual(set(drafts), {"Anand Kumar", "Priya Sharma", "Deepa Iyer"})
        self.assertIn("Thanks for accepting my connection request.", drafts["Anand Kumar"]["body"])
        self.assertIn("I noticed we're both Thapar alumni.", drafts["Anand Kumar"]["body"])
        self.assertIn("I noticed you were at Amadeus as well.", drafts["Priya Sharma"]["body"])
        self.assertIn("Hope you're doing well.", drafts["Deepa Iyer"]["body"])
        self.assertIn(f"Job link: {self.base}/jobs/view/4001/", drafts["Anand Kumar"]["body"])

        linkedin.approve_message(drafts["Anand Kumar"]["id"])
        action = linkedin.next_action()
        self.assertEqual(action["kind"], "message")
        self.run_action(action)
        self.assertEqual(len(world.messages), 1)
        slug, text = world.messages[0]
        expected = linkedin.refresh_greeting(drafts["Anand Kumar"]["body"])
        normalise = lambda s: re.sub(r"[ \t\u00a0]+\n", "\n", s.replace("\r", "")).strip()  # noqa: E731
        self.assertEqual(slug, "anand-kumar-123")
        self.assertEqual(normalise(text), normalise(expected))  # every line and blank line arrived intact
        self.assertEqual(linkedin.get_message(drafts["Anand Kumar"]["id"])["status"], "sent")
        self.assertEqual(self.people()["Anand Kumar"]["status"], "messaged")

        world.inbox = [("Anand Kumar", "Sure, happy to refer you! Send me your resume."),
                       ("Priya Sharma", "You: Hello Priya, good evening.")]
        linkedin.request_check()
        self.run_action(linkedin.next_action())
        anand = self.people()["Anand Kumar"]
        self.assertEqual(anand["status"], "replied")
        self.assertIn("happy to refer", anand["reply_snippet"])

        signed_out = self.browser.new_context()
        try:
            linkedin.request_check()
            with self.assertRaises(linkedin.SignedOut):
                self.run_action(linkedin.next_action(), context=signed_out)
        finally:
            signed_out.close()
        self.assertFalse(linkedin.STATE["signed_in"])
        self.assertIsNone(linkedin.next_action())  # waits until you sign in and press Check

    def test_selftest_reads_pages_without_acting(self):
        world = fake_linkedin.WORLD
        world.accepted = {"deepa-iyer"}
        world.inbox = [("Deepa Iyer", "Happy to help!")]
        add_job(url=f"{self.base}/jobs/view/4001/")
        config.update_settings({"linkedin": {"enabled": False}})  # works while outreach is paused
        try:
            linkedin.request_selftest()
            action = linkedin.next_action()
            self.assertEqual(action["kind"], "selftest")
            self.run_action(action)
        finally:
            config.update_settings({"linkedin": {"enabled": True}})
        report = linkedin.STATE["selftest"]
        self.assertTrue(report["ok"], report)
        self.assertEqual([c["name"] for c in report["checks"]],
                         ["Connections page", "Inbox", "Company lookup", "People search", "Profile page"])
        self.assertIn("Connect", report["checks"][-1]["detail"])
        self.assertEqual((world.invites, world.messages, world.applications), ([], [], []))  # read-only

    def easy_filler(self, job_id="linkedin:4001", path="/jobs/view/4001/", context=None):
        resume = TMP / "Ashish_Simon_Rattan_FirstWork_resume.pdf"
        resume.write_bytes(b"%PDF-1.4\n% test resume\n")
        job = add_job(id=job_id, url=f"{self.base}{path}", resume_path=str(resume))
        job = {**job, "resume_path": str(resume)}
        logs = []
        context = context or self.context
        return forms.FormFiller(context, context.new_page(), job, lambda level, message: logs.append((level, message)),
                                deadline=time.time() + 300, use_ai=False), logs

    def test_easy_apply(self):
        world = fake_linkedin.WORLD
        question = "Are you comfortable working from our Bengaluru office?"
        filler, logs = self.easy_filler()
        try:
            self.assertEqual(filler.navigate(), "linkedin_easy")
            outcome, missing = filler.easy_apply(submit=True)
        finally:
            filler.page.close()
        self.assertEqual((outcome, missing), ("missing", [question]))  # LinkedIn's doubled label read once
        self.assertEqual(world.saved, 1)  # the draft was saved, not discarded
        self.assertEqual(world.applications, [])

        db.answer_save(question, "Yes", "user")
        filler, logs = self.easy_filler()
        try:
            self.assertEqual(filler.navigate(), "linkedin_easy")
            outcome, confirmation = filler.easy_apply(submit=True)
        finally:
            filler.page.close()
        self.assertEqual(outcome, "submitted", logs)
        self.assertIn("Your application was sent to FirstWork", confirmation)
        sent = world.applications[-1]
        self.assertEqual(sent["email"], PROFILE["email"])
        self.assertEqual(sent["cc"], "India (+91)")
        self.assertEqual(sent["phone"], re.sub(r"\D", "", PROFILE["phone"])[-10:])
        self.assertEqual(sent["resume"], 1)
        self.assertEqual(sent["yrs_go"], PROFILE["years_experience"].strip())
        self.assertEqual(sent["yrs_ruby"], "0")  # not on the résumé: answered truthfully
        self.assertEqual((sent["office"], sent["auth"], sent["follow"]), ("Yes", "Yes", False))

        filler, _ = self.easy_filler()
        try:
            filler.navigate()
            self.assertEqual(filler.easy_apply(submit=False, keep_open=True), ("review", None))
            self.assertTrue(filler.page.locator(".jobs-easy-apply-modal").is_visible())  # left open for you
        finally:
            filler.page.close()
        self.assertEqual(len(world.applications), 1)

        for _ in range(linkedin.cfg()["easy_apply_daily"]):
            linkedin.record("easy_apply")
        filler, _ = self.easy_filler()
        try:
            filler.navigate()
            with self.assertRaises(forms.Deferred):
                filler.easy_apply(submit=True)
        finally:
            filler.page.close()

        filler, _ = self.easy_filler(job_id="linkedin:4002", path="/jobs/view/4002/")
        try:
            with self.assertRaises(forms.AlreadyApplied):
                filler.navigate()
        finally:
            filler.page.close()

        guest = self.browser.new_context()
        try:
            filler, _ = self.easy_filler(context=guest)
            with self.assertRaises(forms.ManualAction) as raised:
                filler.navigate()  # signed out: only a company-site link could be followed, and there is none
            self.assertEqual(raised.exception.status, "needs_manual")
        finally:
            guest.close()


# ---- agent wiring ------------------------------------------------------------------------------------------------------------
class FakeFiller:
    def __init__(self, outcome):
        self.outcome, self.page, self.pages = outcome, object(), []

    def easy_apply(self, submit=True, keep_open=False):
        self.called = (submit, keep_open)
        return self.outcome

    def screenshot(self, path):
        return None


class AgentWiringTests(unittest.TestCase):
    def setUp(self):
        reset()
        agent_module.HELD_QUEUE = TMP / "held_queue.json"
        self.patches = [mock.patch.object(agent_module.tracker, "record", lambda *a, **k: None),
                        mock.patch.object(agent_module.threading, "Thread",
                                          lambda *a, **k: types.SimpleNamespace(start=lambda: None))]
        for patch in self.patches:
            patch.start()
        self.agent = agent_module.Agent()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()

    def test_easy_apply_outcomes(self):
        job = add_job()
        confirmation, keep = self.agent._easy_apply(job, FakeFiller(("submitted", "LinkedIn: Your application was sent")))
        self.assertEqual((confirmation, keep), ("LinkedIn: Your application was sent", False))
        self.assertEqual(linkedin.used_today("easy_apply"), 1)
        confirmation, keep = self.agent._easy_apply(job, FakeFiller(("missing", ["Notice period?"])))
        self.assertIsNone(confirmation)
        stored = db.get(job["id"])
        self.assertEqual(stored["status"], "needs_manual")
        self.assertEqual(db.needs_of(stored), ["Notice period?"])
        confirmation, keep = self.agent._easy_apply(job, FakeFiller(("review", None)))
        self.assertIsNone(confirmation)
        self.assertIn("Review mode", db.get(job["id"])["status_detail"])

    def test_linkedin_turn_always_closes_its_tab(self):
        closed, failures = [], []
        page = types.SimpleNamespace(close=lambda: closed.append(True), is_closed=lambda: False)
        context = types.SimpleNamespace(pages=[], new_page=lambda: page)
        action = {"kind": "check", "label": "Checking"}
        with mock.patch.object(linkedin, "next_action", lambda: action), \
                mock.patch.object(linkedin, "perform", mock.Mock(side_effect=RuntimeError("layout changed"))), \
                mock.patch.object(linkedin, "failed", lambda a, exc: failures.append((a, str(exc)))), \
                mock.patch.object(self.agent, "_browser", lambda: context):
            self.assertTrue(self.agent._linkedin_turn())
        self.assertEqual(closed, [True])
        self.assertEqual(failures, [(action, "layout changed")])
        self.assertIsNone(self.agent.li_step)
        self.assertFalse(self.agent._linkedin_turn())  # throttled: at most one LinkedIn check every few seconds


if __name__ == "__main__":
    unittest.main()

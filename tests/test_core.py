"""Backend tests for Lazy Apply v2 (stdlib unittest; no network, no real browser, no real AI provider).

Run from the project root:  python -m unittest discover -s tests -v
A mock OpenAI-compatible server stands in for the AI provider, and all state lives in a temp directory.
"""
import json
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="lazyapply-tests-"))
from jobapp import config  # noqa: E402

# Tests run against the committed example templates, never your personal profile/settings/résumé.
shutil.copy(ROOT / "settings.example.json", TMP / "settings.json")
shutil.copy(ROOT / "profile.example.json", TMP / "profile.json")
(TMP / "resume").mkdir()
shutil.copy(ROOT / "resume" / "base_resume.example.tex", TMP / "resume" / "base_resume.tex")
config.SETTINGS_PATH = TMP / "settings.json"
config.PROFILE_PATH = TMP / "profile.json"
config.RESUME_DIR = TMP / "resume"
config.DB_PATH = TMP / "jobs.db"
config.SHOTS_DIR = TMP / "shots"
from jobapp import db, vault  # noqa: E402

db.DB_PATH = TMP / "jobs.db"
vault.SECRETS_PATH = TMP / "secrets.json"
from jobapp import answers, assistant, forms, intelligence, llm, outreach, tailor  # noqa: E402

answers.RESUME_DIR = intelligence.RESUME_DIR = tailor.RESUME_DIR = config.RESUME_DIR


class MockAI(BaseHTTPRequestHandler):
    """Scripted OpenAI-compatible endpoint."""
    requests = []

    def log_message(self, *args):
        pass

    def _send(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send({"data": [{"id": "models/mock-embed"}, {"id": "models/mock-flash-2"}, {"id": "models/mock-flash-1"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        MockAI.requests.append({"auth": self.headers.get("Authorization"), "body": body})
        messages = body["messages"]
        last = messages[-1]
        text = last.get("content") or ""
        if body.get("tools"):
            if last["role"] == "user":
                message = {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "type": "function", "function": {"name": "search_jobs", "arguments": json.dumps({"query": "backend"})}},
                    {"id": "c2", "type": "function", "function": {"name": "propose_action", "arguments": json.dumps(
                        {"action": "start_agent", "mode": "continuous", "label": "Start the agent"})}}]}
            else:
                found = json.loads(messages[-2]["content"])
                job = found["jobs"][0] if found.get("jobs") else None
                message = {"role": "assistant", "content": f"Top pick: [{job['company']} - {job['title']}](job:{job['id']})" if job else "none"}
        elif "APPLICATION QUESTION: Favourite colour" in text:
            message = {"role": "assistant", "content": json.dumps({"answer": "UNKNOWN", "confident": False})}
        elif "APPLICATION QUESTION" in text:
            options = "Bengaluru" if "OPTIONS" in text else "Yes, I am based in Bengaluru."
            message = {"role": "assistant", "content": "```json\n" + json.dumps({"answer": options, "confident": True}) + "\n```"}
        elif "TARGET JOB" in text:
            content = ("Software Development Engineer who scaled systems to 9999 users and cut costs 77%." if "Invented Inc" in text else
                       "Software Development Engineer building Go microservices at Example Corp; migrated 15 legacy services to "
                       "Golang microservices and built Kafka event pipelines.")
            message = {"role": "assistant", "content": content}
        elif "INVENT" in text or "Invented Inc" in text:
            message = {"role": "assistant", "content": json.dumps({"subject": "Hello", "body": "I scaled systems to 9999 users at Example Corp, cutting costs 77% and more."})}
        else:
            message = {"role": "assistant", "content": json.dumps({"subject": "Engineer keen on Acme", "body":
                       "Hi Jane,\n\nI build Go microservices at Example Corp and migrated 15 legacy services to Golang. "
                       "I'd love to help Acme. Résumé attached.\n\nThanks,\nAlex"})}
        self._send({"choices": [{"message": message}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def start_mock():
    server = HTTPServer(("127.0.0.1", 0), MockAI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


MOCK = start_mock()


def use_mock_llm():
    config.update_settings({"llm": {"provider": "custom", "base_url": f"http://127.0.0.1:{MOCK.server_port}/v1", "model": "", "rpm": 600}})
    vault.set_secret(llm.SECRET, "test-key")
    llm._model_cache.clear()


def no_llm():
    vault.set_secret(llm.SECRET, "")
    config.update_settings({"llm": {"provider": "gemini", "base_url": "", "model": ""}})


def make_job(job_id, **extra):
    job = {"id": job_id, "source": "greenhouse", "company": extra.pop("company", "Acme"), "title": extra.pop("title", "Backend Engineer"),
           "location": "Bengaluru, India", "url": f"https://example.com/{job_id}", "apply_url": f"https://example.com/{job_id}/apply",
           "description": extra.pop("description", "Go, Kafka, Kubernetes, microservices. 1+ years of experience."),
           "exp_min": 1, "fit": "match", "ats": "greenhouse"}
    job.update(extra)
    job.update(intelligence.score_fields(job))
    db.upsert_found(job)
    return job


def setUpModule():
    """Other test modules point the shared paths at their own temp files on import; take them back."""
    config.SETTINGS_PATH, config.DB_PATH, config.SHOTS_DIR = TMP / "settings.json", TMP / "jobs.db", TMP / "shots"
    db.DB_PATH = TMP / "jobs.db"
    vault.SECRETS_PATH = TMP / "secrets.json"
    db.init()


db.init()


class ConfigTests(unittest.TestCase):
    def test_validation_and_merge(self):
        merged = config.update_settings({"agent": {"batch_size": "500", "mode": "autopilot"}})
        self.assertEqual(merged["agent"]["batch_size"], 200)  # clamped
        self.assertEqual(merged["agent"]["mode"], "autopilot")
        self.assertIn("cooldown_minutes", merged["agent"])  # defaults merged
        with self.assertRaises(ValueError):
            config.update_settings({"agent": {"mode": "yolo"}})
        with self.assertRaises(ValueError):
            config.update_settings({"not_a_setting": 1})
        config.update_settings({"agent": {"mode": "manual"}})


class VaultTests(unittest.TestCase):
    def test_roundtrip_is_encrypted(self):
        vault.set_secret("x", "hunter2")
        self.assertEqual(vault.get_secret("x"), "hunter2")
        self.assertNotIn("hunter2", vault.SECRETS_PATH.read_text())
        vault.set_secret("x", "")
        self.assertFalse(vault.has_secret("x"))


class QueueTests(unittest.TestCase):
    def test_priority_retry_and_candidates(self):
        db.clear_queue()
        make_job("t:q1", title="Software Engineer I", fit="entry")
        make_job("t:q2", title="Backend Engineer")
        self.assertEqual(db.queue_jobs(["t:q2"], by="agent", priority=1), ["t:q2"])
        self.assertEqual(db.queue_jobs(["t:q1"], by="user"), ["t:q1"])
        self.assertEqual(db.next_queued(), "t:q1")              # user priority first
        self.assertEqual(db.next_queued(user_only=True), "t:q1")
        db.set_status("t:q1", "queued", "retry", next_attempt_at=db.later(600))
        self.assertEqual(db.next_queued(), "t:q2")              # retry not due yet
        self.assertEqual(db.queue_counts()["total"], 2)
        self.assertEqual(db.clear_queue(), 2)
        make_job("t:q3", title="Backend Engineer II", ats="greenhouse")
        self.assertIn("t:q3", db.auto_candidates(0, 50, ["greenhouse"]))
        self.assertNotIn("t:q3", db.auto_candidates(0, 50, ["lever"]))

    def test_answer_bank_normalises(self):
        db.answer_save("Notice period? *", "Immediately")
        self.assertEqual(db.answer_lookup("notice   PERIOD")["answer"], "Immediately")


class IntelligenceTests(unittest.TestCase):
    def test_scores_and_grounding(self):
        good = intelligence.score({"title": "Software Engineer I - Backend", "description": "Go, Kafka, Kubernetes, gRPC, microservices, distributed systems. 0-1 years.",
                                   "exp_min": 0, "fit": "entry", "location": "Bengaluru"})
        poor = intelligence.score({"title": "Senior PHP Developer", "description": "PHP, Laravel, WordPress. 6+ years.", "exp_min": 6,
                                   "fit": "unknown", "location": "Pune"})
        self.assertGreater(good[0], 80)
        self.assertLess(poor[0], 45)
        self.assertIn("Go", good[1]["matched"])
        facts = intelligence.fact_sheet()
        self.assertIn("Example Corp", facts)
        self.assertNotIn("10K+ RPS", facts)  # fabricated knowledge-base claim must not leak in
        self.assertNotIn("2.5", facts.split("Total professional experience:")[1].split("\n")[0])


class FormRuleTests(unittest.TestCase):
    def test_choose_option(self):
        self.assertEqual(forms.choose_option("requires_sponsorship", "No", ["Yes", "No"]), "No")
        self.assertEqual(forms.choose_option("years_experience", "1", ["Less than 1 year", "1-2 years", "3-5 years"]), "1-2 years")
        self.assertIsNone(forms.choose_option("location", "", ["Bengaluru"]))
        key, _ = forms.answer_for("Are you legally authorized to work in India?", {"work_authorization_india": "Yes"})
        self.assertEqual(key, "work_authorization_india")


class FakeLocator:
    pass


class FillerAITests(unittest.TestCase):
    def setUp(self):
        use_mock_llm()
        self.logs = []
        filler = forms.FormFiller.__new__(forms.FormFiller)
        filler.job = {"id": "t:f1", "title": "Backend Engineer", "company": "Acme", "location": "Bengaluru", "description": "Go"}
        filler.log = lambda level, msg: self.logs.append(msg)
        filler.use_ai, filler.ai_calls = True, 0
        filler.profile = {"location": "Bengaluru", "draft_free_text_answers": True}
        self.filler = filler

    def tearDown(self):
        no_llm()

    def test_ai_choice_must_match_an_option_and_is_learned(self):
        choice = self.filler._smart_choice("Which office do you prefer?", ["Pune", "Bengaluru", "Delhi"])
        self.assertEqual(choice, "Bengaluru")
        self.assertEqual(db.answer_lookup("Which office do you prefer?")["source"], "ai")
        prompt = MockAI.requests[-1]["body"]["messages"][1]["content"]
        self.assertNotIn("phone", prompt.lower().split("standard answers")[1][:400])  # phone never sent

    def test_unknown_stays_for_the_user(self):
        self.assertEqual(self.filler._smart_text("Favourite colour", essay=False, required=True), "")
        self.assertIsNone(db.answer_lookup("Favourite colour"))

    def test_answer_bank_beats_ai(self):
        db.answer_save("Expected joining date", "Within 30 days")
        before = len(MockAI.requests)
        self.assertEqual(self.filler._smart_text("Expected joining date", essay=False, required=True), "Within 30 days")
        self.assertEqual(len(MockAI.requests), before)


class LLMTests(unittest.TestCase):
    def setUp(self):
        use_mock_llm()

    def tearDown(self):
        no_llm()

    def test_model_autoselect_and_json(self):
        self.assertEqual(llm.resolve_model(), "mock-flash-2")  # skips embeddings, newest flash
        data = llm.ask_json("sys", "APPLICATION QUESTION: Are you in Bengaluru?")
        self.assertTrue(data["confident"])
        self.assertEqual(MockAI.requests[-1]["auth"], "Bearer test-key")

    def test_not_configured(self):
        no_llm()
        with self.assertRaises(llm.NotConfigured):
            llm.chat([{"role": "user", "content": "hi"}])


class AssistantTests(unittest.TestCase):
    def test_tool_loop_and_proposals(self):
        make_job("t:a1", title="Backend Engineer", company="Zeta")
        use_mock_llm()
        try:
            result = assistant.ask("What backend jobs should I apply to?")
        finally:
            no_llm()
        self.assertIn("job:", result["reply"])
        self.assertEqual(result["actions"][0]["action"], "start_agent")  # proposed, not executed
        self.assertEqual(assistant.history()[-1]["role"], "assistant")

    def test_fallback_without_ai(self):
        no_llm()
        result = assistant.ask("how many jobs are on the dashboard?")
        self.assertIn("jobs", result["reply"])
        self.assertEqual(result["actions"], [])


class OutreachTests(unittest.TestCase):
    def setUp(self):
        self.ids = outreach.save_contacts({"company": "Acme", "domain": "acme.com", "website": "https://acme.com",
                                           "one_liner": "Payments infra for India",
                                           "founders": [{"name": "Jane Doe", "title": "CEO", "email": "jane@acme.com",
                                                         "email_confidence": "verified_site", "email_source": "https://acme.com/about"}]}, "yc")
        outreach._attachment = lambda contact, job: None  # skip the LaTeX build in unit tests

    def test_upsert_is_idempotent(self):
        again = outreach.save_contacts({"company": "Acme", "founders": [{"name": "Jane Doe", "title": "CEO & Co-founder"}]}, "yc")
        self.assertEqual(again, self.ids)
        self.assertEqual(outreach.get_contact(self.ids[0])["email"], "jane@acme.com")

    def test_shared_inbox_goes_to_one_founder_only(self):
        inbox = {"email": "hello@lab.ai", "email_confidence": "role_inbox", "email_source": "https://lab.ai"}
        ids = outreach.save_contacts({"company": "Lab", "founders": [{"name": "Ann CTO", "title": "CTO", **inbox},
                                                                    {"name": "Raj Boss", "title": "Founder & CEO", **inbox}]}, "yc")
        people = {outreach.get_contact(i)["name"]: outreach.get_contact(i)["email"] for i in ids}
        self.assertEqual(people, {"Raj Boss": "hello@lab.ai", "Ann CTO": None})  # CEO gets the inbox, once

    def test_template_draft_without_ai(self):
        no_llm()
        email = outreach.get_email(outreach.draft(self.ids[0])["id"])
        self.assertEqual(email["status"], "draft")
        self.assertIn("Hi Jane", email["body"])
        self.assertIn("Acme", email["subject"])

    def test_ai_draft_and_fact_check(self):
        use_mock_llm()
        try:
            good = outreach.get_email(outreach.draft(self.ids[0])["id"])
            self.assertEqual(good["subject"], "Engineer keen on Acme")
            bad_id = outreach.save_contacts({"company": "Invented Inc", "founders": [{"name": "Bob Roe", "email": "bob@invented.io",
                                                                                     "email_confidence": "verified_site"}]}, "yc")[0]
            result = outreach.draft(bad_id)
            self.assertIn("fact check", result["note"])          # 9999 / 77% are not in the facts -> rejected
            self.assertNotIn("9999", outreach.get_email(result["id"])["body"])
        finally:
            no_llm()

    def test_send_requires_draft_and_setup(self):
        email_id = outreach.draft(self.ids[0])["id"]
        outreach.discard(email_id)
        with self.assertRaises(ValueError):
            outreach.send(email_id)
        draft_id = outreach.draft(self.ids[0])["id"]
        with self.assertRaises(ValueError):  # no Gmail address / app password configured
            outreach.send(draft_id)


class AIProfileTests(unittest.TestCase):
    def test_profile_is_rejected_unless_grounded(self):
        from jobapp import tailor
        use_mock_llm()
        config.update_settings({"agent": {"ai_resume_summary": True}})
        try:
            good = tailor._ai_profile({"title": "Backend Engineer", "company": "Acme", "description": "Go"})
            bad = tailor._ai_profile({"title": "Backend Engineer", "company": "Invented Inc", "description": "Go"})
        finally:
            config.update_settings({"agent": {"ai_resume_summary": False}})
            no_llm()
        self.assertTrue(good.startswith("\\textbf{Software Development Engineer}"))
        self.assertIn("15 legacy services", good)
        self.assertIsNone(bad)  # 9999 / 77% are not on the résumé
        self.assertIsNone(tailor._ai_profile({"title": "x", "company": "y"}))  # off by default


class AgentSchedulingTests(unittest.TestCase):
    def test_modes_cooldown_and_user_priority(self):
        from jobapp import agent as agent_module
        agent_module.HELD_QUEUE = TMP / "held_queue.json"   # never touch the real held queue
        attempts = []
        agent_module.Agent._attempt = lambda self, job_id: (attempts.append(job_id), db.set_status(job_id, "needs_manual", "fake"),
                                                            self._after_attempt(db.get(job_id)))
        agent_module.Agent._refresh_tabs = lambda self: None
        for i in range(4):
            make_job(f"t:ag{i}", title=f"Software Engineer I {i}", fit="entry", description="Go Kafka Kubernetes microservices gRPC")
        real_thread = agent_module.threading.Thread
        agent_module.threading.Thread = lambda *args, **kwargs: type("NoThread", (), {"start": lambda self: None})()
        try:
            a = agent_module.Agent()                         # no worker thread: the test drives scheduling directly
        finally:
            agent_module.threading.Thread = real_thread
        try:
            config.update_settings({"agent": {"mode": "manual", "paused": False, "auto_queue": True, "min_score": 0,
                                               "batch_size": 2, "cooldown_minutes": 30}})
            self.assertIsNone(a._next_job())                 # manual: nothing queued by the user
            a.set_mode("autopilot")
            first = a._next_job()
            self.assertTrue(first)
            a._attempt(first)
            a._attempt(a._next_job())
            self.assertGreater(a.cooldown_until, 0)          # batch of 2 done -> cooldown
            self.assertIsNone(a._next_job())
            make_job("t:aguser", title="Software Engineer I user")
            a.enqueue(["t:aguser"])
            self.assertEqual(a._next_job(), "t:aguser")      # user-queued jobs ignore the cooldown
            a.stop()
            self.assertIsNone(a._next_job())                 # stopped: nothing at all
            self.assertEqual(a.state()["headline"], "Stopped")
        finally:
            config.update_settings({"agent": {"mode": "manual", "paused": False}})
            db.clear_queue()


if __name__ == "__main__":
    unittest.main()

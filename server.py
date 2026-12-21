"""Lazy Apply server: python server.py -> http://127.0.0.1:8765 (binds to localhost only)."""
import json
import mimetypes
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from jobapp.config import PROFILE_EDITABLE, STATIC, load_profile, load_settings, setup_environment, update_profile, update_settings

setup_environment()

from jobapp import accounts, assistant, db, intelligence, linkedin, llm, outreach, sources, tracker, vault  # noqa: E402
from jobapp.agent import Agent  # noqa: E402
from jobapp.aggregators import SOURCES as AGGREGATOR_SOURCES  # noqa: E402
from jobapp.filters import signature  # noqa: E402

try:
    from jobapp import experiences  # noqa: E402
except ImportError:  # module optional
    experiences = None


class Refresher:
    """Scans every job source on a timer (and on demand), scores new jobs, de-duplicates across sites."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.last_started = self.last_finished = self.error = self.next_poll = None
        self.last_new, self.report = [], []

    def trigger(self):
        if self.running:
            return False
        threading.Thread(target=self.run, daemon=True).start()
        return True

    def run(self):
        with self.lock:
            if self.running:
                return
            self.running = True
        self.last_started = db.now()
        try:
            jobs, report = sources.scan(load_settings(), db.known_ids())
            # Company career sites go first so they win when an aggregator lists the same opening.
            jobs.sort(key=lambda job: job["source"] in AGGREGATOR_SOURCES)
            seen = db.signatures()
            new_ids = []
            for job in jobs:
                key = signature(job["company"], job["title"])
                if job["source"] in AGGREGATOR_SOURCES and key in seen:
                    sources.mark_rejected(job["id"])
                    continue
                seen.add(key)
                try:
                    job.update(intelligence.score_fields(job))
                except Exception as exc:
                    print(f"Scoring failed for {job['id']}: {exc}", file=sys.stderr)
                if db.upsert_found(job):
                    new_ids.append(job["id"])
            for job_id in new_ids:
                db.log(job_id, "info", "New opening discovered")
            self.last_new, self.report, self.error = new_ids, report, None
            Background.backfill_ctc()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
        finally:
            self.last_finished = db.now()
            self.running = False

    def poll_forever(self):
        while True:
            settings = load_settings()
            interval = max(30, int(settings.get("poll_seconds", 300)))
            self.next_poll = time.time() + interval
            if settings.get("poll_enabled", True):
                self.run()
            time.sleep(max(1, self.next_poll - time.time()))


class Background:
    """Slow periodic work: score backfill, interview-experience refresh, outreach reply checks."""

    def __init__(self):
        self.experiences = {"running": False, "last": None, "report": None}
        self._last_replies = 0.0

    def start(self):
        threading.Thread(target=self._backfill_scores, daemon=True).start()
        threading.Thread(target=self.backfill_ctc, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def backfill_ctc():
        """Read stated pay (CTC) out of descriptions for jobs not checked yet ('' = checked, none stated)."""
        from jobapp import ctc

        while True:
            batch = db.missing_ctc(500)
            if not batch:
                return
            rows = []
            for job in batch:
                try:
                    found = ctc.fields(None, job.get("description") or "")
                except Exception:
                    found = {}
                rows.append((job["id"], found.get("ctc_min"), found.get("ctc_max"), found.get("ctc_text")))
            db.set_ctc(rows)

    @staticmethod
    def _backfill_scores():
        while True:
            batch = db.missing_scores(300)
            if not batch:
                return
            for job in batch:
                try:
                    db.set_fields(job["id"], **intelligence.score_fields(job))
                except Exception:
                    db.set_fields(job["id"], match_score=0, match_reasons="{}")

    def refresh_experiences(self):
        if not experiences or self.experiences["running"]:
            return False
        threading.Thread(target=self._refresh_experiences, daemon=True).start()
        return True

    def _refresh_experiences(self):
        self.experiences["running"] = True
        try:
            self.experiences["report"] = experiences.refresh()
        except Exception as exc:
            self.experiences["report"] = {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            self.experiences.update(running=False, last=time.time())

    def _loop(self):
        while True:
            try:
                hours = load_settings()["experiences"]["refresh_hours"]
                if experiences and (self.experiences["last"] is None or time.time() - self.experiences["last"] > hours * 3600):
                    self.refresh_experiences()
                if outreach.email_ready() and time.time() - self._last_replies > 1800:
                    self._last_replies = time.time()
                    outreach.check_replies()
            except Exception as exc:
                print(f"Background task error: {exc}", file=sys.stderr)
            time.sleep(60)


refresher = Refresher()
background = Background()
agent = None
ROUTES = {"GET": [], "POST": []}


def route(method, pattern):
    def register(fn):
        ROUTES[method].append((re.compile(f"^{pattern}$"), fn))
        return fn
    return register


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ---- GET ---------------------------------------------------------------------------------------------------------
@route("GET", "/api/jobs")
def get_jobs(h, m, q):
    stamp = db.now()
    since = q.get("since", [None])[0]
    jobs = db.list_jobs(since)
    return {"jobs": jobs, "partial": bool(since), "server_time": stamp}


@route("GET", "/api/jobs/(?P<id>.+)")
def get_job(h, m, q):
    job = db.get(m["id"])
    if not job:
        raise HttpError(404, "not found")
    extra = {}
    if experiences:
        try:
            found = experiences.for_company(job["company"], limit=5)
            extra["experiences"] = found.get("items", []) if isinstance(found, dict) else found
            extra["experiences_total"] = found.get("total", len(extra["experiences"])) if isinstance(found, dict) else len(found)
        except Exception:
            extra["experiences"] = []
    return {"job": job, "events": db.events(m["id"], 60), "needs": db.needs_of(job),
            "apply_mode": intelligence.apply_mode(job.get("ats")), "referrals": linkedin.for_job(job["id"]), **extra}


@route("GET", "/api/status")
def get_status(h, m, q):
    settings = load_settings()
    return {"refreshing": refresher.running, "last_started": refresher.last_started,
            "last_finished": refresher.last_finished, "last_new": refresher.last_new, "report": refresher.report,
            "error": refresher.error, "next_poll_in": max(0, int((refresher.next_poll or time.time()) - time.time())),
            "agent": agent.state(), "queue": agent.pending(), "current": agent.current,
            "settings": {k: settings.get(k) for k in ("poll_enabled", "poll_seconds", "auto_submit", "max_open_tabs", "min_ctc_lpa")}}


@route("GET", "/api/events")
def get_events(h, m, q):
    return {"events": db.events(None, min(int(q.get("limit", ["100"])[0]), 500))}


@route("GET", "/api/resume/(?P<id>.+)")
def get_resume(h, m, q):
    job = db.get(m["id"])
    if not job or not job.get("resume_path"):
        raise HttpError(404, "no résumé yet")
    return Path(job["resume_path"])


@route("GET", "/api/shot/(?P<id>.+)")
def get_shot(h, m, q):
    job = db.get(m["id"])
    if not job or not job.get("screenshot"):
        raise HttpError(404, "no screenshot")
    return Path(job["screenshot"])


@route("GET", "/api/resume-preview/(?P<id>.+)")
def get_resume_preview(h, m, q):
    from jobapp import tailor
    job = db.get(m["id"])
    if not job:
        raise HttpError(404, "not found")
    profile, skills, notes = tailor.build_tailored_content(job)
    return {"job_id": job["id"], "company": job["company"], "title": job["title"], "profile": profile, "skills": skills,
            "analysis_notes": notes}


@route("GET", "/api/accounts")
def get_accounts(h, m, q):
    return agent.account_status()


@route("GET", "/api/agent")
def get_agent(h, m, q):
    return agent.state()


@route("GET", "/api/answers")
def get_answers(h, m, q):
    return {"answers": db.answers_list()}


@route("GET", "/api/experiences/facets")
def get_experience_facets(h, m, q):
    if not experiences:
        return {"available": False}
    since = q.get("since", [None])[0]
    return {"available": True, **experiences.facets(), "new": experiences.count_new(since) if since else 0,
            "refresh": {k: background.experiences[k] for k in ("running", "last", "report")}}


@route("GET", "/api/experiences/(?P<id>.+)")
def get_experience(h, m, q):
    item = experiences.get(m["id"]) if experiences else None
    if not item:
        raise HttpError(404, "not found")
    return item


@route("GET", "/api/experiences")
def get_experiences(h, m, q):
    if not experiences:
        return {"items": [], "total": 0, "available": False}
    arg = lambda name: (q.get(name, [""])[0] or None)  # noqa: E731
    return experiences.query(company=arg("company"), level=arg("level"), source=arg("source"), q=arg("q"),
                             new_since=arg("new_since"), limit=min(int(arg("limit") or 30), 100),
                             offset=int(arg("offset") or 0), sort=arg("sort") or "recent")


@route("GET", "/api/outreach")
def get_outreach(h, m, q):
    return {"status": outreach.status(), "contacts": outreach.list_contacts(q=q.get("q", [None])[0]),
            "emails": outreach.list_emails()}


@route("GET", r"/api/outreach/emails/(?P<id>\d+)/attachment")
def get_email_attachment(h, m, q):
    email = outreach.get_email(int(m["id"]))
    if not email or not email.get("attachment"):
        raise HttpError(404, "no attachment")
    return Path(email["attachment"])


@route("GET", "/api/settings")
def get_settings(h, m, q):
    settings = load_settings()
    src = settings.get("sources", {})
    return {"settings": {k: settings.get(k) for k in ("poll_enabled", "poll_seconds", "auto_submit", "max_open_tabs", "llm",
                                                      "agent", "email", "outreach", "experiences", "aggregators", "linkedin",
                                                      "min_ctc_lpa")},
            "llm": llm.status(), "email": {"has_password": vault.has_secret(outreach.SECRET), "ready": outreach.email_ready()},
            "sources": {k: (len(v) if isinstance(v, list) else bool(v)) for k, v in src.items()},
            "profile": {k: load_profile().get(k, "") for k in PROFILE_EDITABLE},
            "linkedin_default_template": linkedin.DEFAULT_TEMPLATE, "linkedin_placeholders": linkedin.PLACEHOLDERS}


@route("GET", "/api/chat")
def get_chat(h, m, q):
    return {"messages": assistant.history(60), "ai": llm.configured()}


# ---- POST --------------------------------------------------------------------------------------------------------
@route("POST", "/api/refresh")
def post_refresh(h, m, b):
    return {"started": refresher.trigger()}


@route("POST", "/api/apply")
def post_apply(h, m, b):
    ids = [str(i) for i in b.get("ids", [])][:500]
    return {"queued": agent.enqueue(ids), "paused": agent.paused, "mode": load_settings()["agent"]["mode"]}


@route("POST", "/api/agent/start")
def post_agent_start(h, m, b):
    return {"agent": agent.start(b.get("mode"))}


@route("POST", "/api/(?:agent/stop|apply/pause)")
def post_agent_stop(h, m, b):
    agent.stop()
    return {"paused": True, "current": agent.current}


@route("POST", "/api/apply/resume")
def post_resume(h, m, b):
    return {"agent": agent.start()}


@route("POST", "/api/agent/mode")
def post_agent_mode(h, m, b):
    return {"agent": agent.set_mode(b.get("mode"))}


@route("POST", "/api/(?:agent/clear|apply/clear)")
def post_clear(h, m, b):
    return {"cleared": agent.clear_queue(bool(b.get("only_agent")))}


@route("POST", "/api/agent/settings")
def post_agent_settings(h, m, b):
    return {"agent": update_settings({"agent": b})["agent"]}


@route("POST", "/api/jobs/retry")
def post_retry(h, m, b):
    ids = b.get("ids") or [j["id"] for j in db.list_jobs() if j["status"] == b.get("status")]
    return {"queued": agent.enqueue(ids[:500])}


@route("POST", "/api/jobs/(?P<id>.+)/(?P<action>skip|reset|seen|open|mark-submitted|answers|retry)")
def post_job_action(h, m, b):
    job_id, action = m["id"], m["action"]
    job = db.get(job_id)
    if not job:
        raise HttpError(404, "not found")
    if action in ("skip", "reset") and job["status"] == "submitted":
        raise HttpError(409, "already submitted")
    if action == "skip":
        db.set_status(job_id, "skipped", b.get("reason") or "Skipped by you", priority=0, queued_by=None)
    elif action == "reset":
        db.set_status(job_id, "seen", "Reset by you", needs=None, attempts=0, next_attempt_at=None)
    elif action == "seen":
        if job["status"] == "new":
            db.set_status(job_id, "seen", "Reviewed")
    elif action == "retry":
        agent.enqueue([job_id])
    elif action == "open":
        if not agent.open_manual(job_id):
            raise HttpError(409, f"{agent.state()['assist_tabs']} job tabs are already open for you. Close one first.")
    elif action == "answers":
        answered = {str(k): str(v) for k, v in (b.get("answers") or {}).items() if str(v).strip()}
        if not answered:
            raise HttpError(400, "No answers given")
        return {"saved": agent.answer_needs(job_id, answered), "job": db.get(job_id)}
    elif action == "mark-submitted":
        confirmation = (b.get("confirmation") or "").strip()
        if len(confirmation) < 5:
            raise HttpError(400, "Paste the confirmation message or email subject")
        db.set_status(job_id, "submitted", "Marked submitted by you", confirmation=confirmation, applied_at=db.now(), needs=None)
        note = tracker.record(db.get(job_id), "Submitted", confirmation=confirmation,
                              comments="Submitted manually; confirmed by user in dashboard")
        if note:
            db.log(job_id, "error", note)
            return {"ok": True, "warning": note}
    return {"ok": True, "job": db.get(job_id)}


@route("POST", "/api/answers")
def post_answer(h, m, b):
    key = db.answer_save(b.get("question", ""), b.get("answer", ""), "user")
    if not key:
        raise HttpError(400, "Question and answer are required")
    return {"key": key}


@route("POST", "/api/answers/delete")
def post_answer_delete(h, m, b):
    db.answer_delete(b.get("key", ""))
    return {"ok": True}


@route("POST", "/api/settings")
def post_settings(h, m, b):
    return {"settings": update_settings(b)}


@route("POST", "/api/settings/llm-key")
def post_llm_key(h, m, b):
    vault.set_secret(llm.SECRET, (b.get("api_key") or "").strip())
    llm._model_cache.clear()
    return {"llm": llm.status()}


@route("POST", "/api/settings/llm-test")
def post_llm_test(h, m, b):
    llm._model_cache.clear()
    try:
        return {"ok": True, **llm.test_connection()}
    except llm.LLMError as exc:
        raise HttpError(400, str(exc))


@route("POST", "/api/settings/email-password")
def post_email_password(h, m, b):
    vault.set_secret(outreach.SECRET, re.sub(r"\s+", "", b.get("password") or ""))
    return {"has_password": vault.has_secret(outreach.SECRET)}


@route("POST", "/api/settings/email-test")
def post_email_test(h, m, b):
    try:
        return {"ok": True, **outreach.test_connection()}
    except Exception as exc:
        raise HttpError(400, f"{type(exc).__name__}: {exc}")


@route("POST", "/api/accounts/open")
def post_accounts_open(h, m, b):
    site = accounts.SITE_BY_KEY.get(b.get("site"))
    if not site:
        raise HttpError(400, "unknown site")
    if b.get("clean", site.get("clean")):
        if not agent.clean_signin(site["key"]):
            raise HttpError(409, "A sign-in window is already open")
        return {"ok": True, "mode": "clean"}
    agent.open_url(site["login"])
    return {"ok": True, "mode": "tab"}


@route("POST", "/api/accounts/done")
def post_accounts_done(h, m, b):
    agent.finish_signin()
    return {"ok": True}


@route("POST", "/api/experiences/refresh")
def post_experiences_refresh(h, m, b):
    return {"started": background.refresh_experiences()}


@route("POST", "/api/outreach/discover")
def post_discover(h, m, b):
    started = outreach.start_discovery(limit=max(1, min(int(b.get("limit") or 15), 60)), query=b.get("query") or "",
                                       company=b.get("company") or None, job_id=b.get("job_id"))
    if not started:
        raise HttpError(409, "Discovery is already running")
    return {"started": True}


@route("POST", r"/api/outreach/contacts/(?P<id>\d+)/draft")
def post_draft(h, m, b):
    return outreach.draft(int(m["id"]), job_id=b.get("job_id") or None)


@route("POST", r"/api/outreach/contacts/(?P<id>\d+)")
def post_contact(h, m, b):
    outreach.update_contact(int(m["id"]), **b)
    return {"contact": outreach.get_contact(int(m["id"]))}


@route("POST", r"/api/outreach/emails/(?P<id>\d+)/send")
def post_send(h, m, b):
    if b.get("confirm") is not True:
        raise HttpError(400, "Sending needs explicit confirmation")
    return {"email": outreach.send(int(m["id"]))}


@route("POST", r"/api/outreach/emails/(?P<id>\d+)/discard")
def post_discard(h, m, b):
    outreach.discard(int(m["id"]))
    return {"ok": True}


@route("POST", r"/api/outreach/emails/(?P<id>\d+)/followup")
def post_followup(h, m, b):
    email = outreach.get_email(int(m["id"]))
    if not email or email["status"] != "sent":
        raise HttpError(400, "Follow-ups are for sent emails without a reply")
    return outreach.draft(email["contact_id"], job_id=email.get("job_id"), followup_of=email["id"])


@route("POST", r"/api/outreach/emails/(?P<id>\d+)")
def post_email_edit(h, m, b):
    outreach.update_draft(int(m["id"]), subject=b.get("subject"), body=b.get("body"), to_addr=b.get("to_addr"))
    return {"email": outreach.get_email(int(m["id"]))}


@route("POST", "/api/outreach/check-replies")
def post_check_replies(h, m, b):
    return outreach.check_replies()


@route("POST", "/api/chat")
def post_chat(h, m, b):
    return assistant.ask(b.get("message"), agent=agent)


@route("POST", "/api/chat/clear")
def post_chat_clear(h, m, b):
    assistant.clear()
    return {"ok": True}


@route("POST", "/api/import-tracker")
def post_import_tracker(h, m, b):
    return {"imported": tracker.import_rows()}


# ---- profile (application answers) and LinkedIn ---------------------------------------------------------------------
@route("GET", "/api/profile")
def get_profile(h, m, q):
    return {"profile": {k: load_profile().get(k, "") for k in PROFILE_EDITABLE}}


@route("POST", "/api/profile")
def post_profile(h, m, b):
    profile = update_profile(b.get("profile") or {})
    return {"profile": {k: profile.get(k, "") for k in PROFILE_EDITABLE}}


@route("GET", "/api/linkedin")
def get_linkedin(h, m, q):
    if q.get("light"):
        return {"status": linkedin.status()}
    return linkedin.overview()


def _ids(b):
    ids = [int(i) for i in (b.get("ids") or [])][:200]
    if not ids:
        raise HttpError(400, "Select at least one person")
    return ids


@route("POST", "/api/linkedin/find")
def post_linkedin_find(h, m, b):
    return {"campaign": linkedin.find_people(str(b.get("job_id") or ""))}


@route("POST", "/api/linkedin/invite")
def post_linkedin_invite(h, m, b):
    return linkedin.invite(_ids(b))


@route("POST", "/api/linkedin/skip")
def post_linkedin_skip(h, m, b):
    return {"skipped": linkedin.skip(_ids(b))}


@route("POST", "/api/linkedin/people")
def post_linkedin_add(h, m, b):
    return {"id": linkedin.add_person(str(b.get("job_id") or ""), b.get("url") or "", b.get("name") or "",
                                      b.get("headline") or "")}


@route("POST", r"/api/linkedin/people/(?P<id>\d+)/status")
def post_linkedin_mark(h, m, b):
    linkedin.mark(int(m["id"]), b.get("status") or "")
    return {"person": linkedin.get_person(int(m["id"]))}


@route("POST", r"/api/linkedin/messages/(?P<id>\d+)/(?P<action>save|approve|discard|redraft)")
def post_linkedin_message(h, m, b):
    message_id, action = int(m["id"]), m["action"]
    if action == "save":
        linkedin.save_message(message_id, b.get("body"))
    elif action == "approve":
        linkedin.approve_message(message_id, b.get("body"))
    elif action == "discard":
        linkedin.discard_message(message_id)
    else:
        linkedin.redraft(message_id)
    return {"message": linkedin.get_message(message_id)}


@route("POST", "/api/linkedin/check")
def post_linkedin_check(h, m, b):
    linkedin.request_check()
    return {"ok": True}


@route("POST", "/api/linkedin/selftest")
def post_linkedin_selftest(h, m, b):
    linkedin.request_selftest()
    return {"ok": True}


@route("POST", "/api/linkedin/enabled")
def post_linkedin_enabled(h, m, b):
    linkedin.set_enabled(bool(b.get("enabled")))
    return {"status": linkedin.status()}


# ---- HTTP plumbing -----------------------------------------------------------------------------------------------
QUIET = ("/api/jobs", "/api/status", "/api/events", "/api/accounts", "/api/agent", "/api/chat", "/api/experiences/facets",
         "/api/outreach", "/api/linkedin", "/static/")


class Handler(BaseHTTPRequestHandler):
    server_version = "LazyApply/2.0"

    def log_message(self, fmt, *args):
        if self.command == "POST" or not any(self.path.startswith(p) for p in QUIET):
            super().log_message(fmt, *args)

    def _json(self, payload, status=200):
        body = json.dumps(payload, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition", f'inline; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def _dispatch(self, method, path, arg):
        for pattern, fn in ROUTES[method]:
            match = pattern.match(path)
            if match:
                result = fn(self, {k: unquote(v) for k, v in match.groupdict().items()}, arg)
                return self._file(result) if isinstance(result, Path) else self._json(result)
        return self._json({"error": "not found"}, 404)

    def _guarded(self, method, path, arg):
        try:
            return self._dispatch(method, path, arg)
        except HttpError as exc:
            return self._json({"error": str(exc)}, exc.status)
        except ValueError as exc:
            return self._json({"error": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            return self._json({"error": f"{type(exc).__name__}: {str(exc)[:300]}"}, 500)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            return self._file(STATIC / "index.html")
        if url.path.startswith("/static/"):
            target = (STATIC / unquote(url.path[len("/static/"):])).resolve()
            if STATIC.resolve() not in target.parents:
                return self._json({"error": "forbidden"}, 403)
            return self._file(target)
        return self._guarded("GET", url.path, parse_qs(url.query))

    def do_POST(self):
        # Blocks other websites from driving this local API (CSRF); the UI always sends this header.
        if self.headers.get("X-Requested-With") != "job-dashboard":
            return self._json({"error": "missing X-Requested-With header"}, 403)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except (ValueError, json.JSONDecodeError):
            return self._json({"error": "invalid JSON"}, 400)
        if not isinstance(body, dict):
            return self._json({"error": "JSON object expected"}, 400)
        return self._guarded("POST", urlparse(self.path).path, body)


def _close_browser_on_console_exit():
    """Closing the console window kills Python ~5 s later; use that time to close Edge cleanly (keeps logins)."""
    if sys.platform != "win32":
        return
    import ctypes

    handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

    def handler(event):
        if event in (2, 5, 6):  # CTRL_CLOSE_EVENT, CTRL_LOGOFF_EVENT, CTRL_SHUTDOWN_EVENT
            if agent:
                agent.shutdown(timeout=4)
            return True
        return False  # Ctrl+C / Ctrl+Break: let Python raise KeyboardInterrupt

    _close_browser_on_console_exit.handler = handler_type(handler)  # must stay referenced
    ctypes.windll.kernel32.SetConsoleCtrlHandler(_close_browser_on_console_exit.handler, True)


def main():
    global agent
    db.init()
    try:
        print(f"Imported {tracker.import_rows()} new rows from the Excel tracker")
    except Exception as exc:
        print(f"Tracker import skipped: {exc}")
    agent = Agent()
    _close_browser_on_console_exit()
    threading.Thread(target=refresher.poll_forever, daemon=True).start()
    background.start()
    settings = load_settings()
    server = ThreadingHTTPServer((settings["host"], settings["port"]), Handler)
    print(f"Lazy Apply running at http://{settings['host']}:{settings['port']}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("Closing the automation browser so logins are saved...")
        agent.shutdown()


if __name__ == "__main__":
    main()

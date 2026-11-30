"""The application agent: one worker thread that owns the automation browser and works through the persistent,
prioritised queue in data/jobs.db - one job and one tab at a time.

Modes (settings.agent.mode; Start/Stop toggle settings.agent.paused):
- manual:     applies only to jobs you queue.
- continuous: also picks the strongest new matches itself and keeps going until you press Stop.
- autopilot:  like continuous, but in batches of `batch_size` with `cooldown_minutes` between batches.
Jobs you queue always go first, even during a cooldown. The tab used for an attempt is always closed afterwards;
only tabs you ask for ("Open") stay open, at most `assist_tabs` of them. Sign-in portals (Workday, Google, ...)
never get a tab automatically: the agent prepares the tailored résumé and leaves the apply step to you.
"""
import itertools
import json
import queue
import re
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

from . import accounts, db, intelligence, linkedin, tailor, tracker
from .config import BROWSER_PROFILE, DATA, SHOTS_DIR, load_settings, update_settings
from .forms import AlreadyApplied, Deferred, FormFiller, JobTimeout, ManualAction, resume_target

# Google refuses sign-in when navigator.webdriver is true; this flag keeps it false (Playwright's own CLI does the same).
LAUNCH_ARGS = ["--start-maximized", "--disable-blink-features=AutomationControlled"]
HELD_QUEUE = DATA / "held_queue.json"
PORTALS = {"google": "Google Careers", "microsoft": "Microsoft Careers", "amazon": "Amazon Jobs", "workday": "Workday",
           "smartrecruiters": "SmartRecruiters", "yc": "Work at a Startup (YC)", "other": "the company's careers site"}


class Agent:
    def __init__(self):
        self.queue = queue.PriorityQueue()  # browser/UI tasks; applications live in the database queue
        self._seq = itertools.count()
        self.current = None
        self.step = None
        self.signin = None
        self._signin_done = threading.Event()
        self._cookie_request = None
        self._accounts_cache = None
        self._playwright = None
        self._context = None
        self._home = None
        self._assist = []
        self.open_tabs = 0
        self.batch_done = 0
        self.cooldown_until = 0.0
        self._next_pick = 0.0
        self.idle_reason = "Starting"
        self.last_result = None
        self.li_step = None
        self._li_next = 0.0
        self.session = {"started": db.now(), "attempted": 0, "submitted": 0}
        self._restore_held_queue()
        self._thread = threading.Thread(target=self._run, name="agent", daemon=True)
        self._thread.start()

    # ---- controls (called from HTTP threads) -----------------------------------------------------------------------
    @staticmethod
    def _cfg():
        return load_settings()["agent"]

    @property
    def paused(self):
        return self._cfg()["paused"]

    def enqueue(self, job_ids):
        return db.queue_jobs(job_ids, by="user", priority=10)

    def start(self, mode=None):
        changes = {"paused": False}
        if mode:
            changes["mode"] = mode
        cfg = update_settings({"agent": changes})["agent"]
        self.cooldown_until, self.batch_done, self._next_pick = 0.0, 0, 0.0
        db.log(None, "info", f"Agent started ({cfg['mode']} mode)")
        return cfg

    def stop(self):
        update_settings({"agent": {"paused": True}})
        db.log(None, "info", "Agent stopped" + (": the application in progress finishes first" if self.current else ""))

    def set_mode(self, mode):
        cfg = update_settings({"agent": {"mode": mode}})["agent"]
        self.cooldown_until, self.batch_done, self._next_pick = 0.0, 0, 0.0
        return cfg

    def clear_queue(self, only_agent=False):
        return db.clear_queue(only_agent)

    def pending(self):
        return db.queue_counts()["total"]

    def answer_needs(self, job_id, answered):
        """Save the user's answers to the job's open questions in the answer bank and retry the job."""
        saved = [q for q, a in answered.items() if str(a).strip() and db.answer_save(q, str(a), "user")]
        job = db.get(job_id)
        if job and saved:
            remaining = [q for q in db.needs_of(job) if q not in saved]
            db.set_fields(job_id, needs=json.dumps(remaining) if remaining else None)
            db.log(job_id, "info", f"You answered {len(saved)} question(s); they are saved for future applications too")
            self.enqueue([job_id])
        return saved

    def assist_full(self):
        return len(self._assist) >= self._cfg()["assist_tabs"]

    def open_manual(self, job_id):
        if self.assist_full():
            return False
        self._put(0, ("open", job_id))
        return True

    def open_url(self, url):
        self._put(0, ("url", url))

    def clean_signin(self, site_key):
        """Close the automation browser and open the same profile in a plain Edge window (no automation at all)."""
        if self.signin:
            return False
        self._signin_done.clear()
        self.signin = {"site": site_key, "state": "starting", "since": db.now()}
        self._put(0, ("signin", site_key))
        return True

    def finish_signin(self):
        self._signin_done.set()
        if not self.signin:
            # A sign-in window from an earlier server run: nothing is waiting on the event, so close it here.
            plain = [h["pid"] for h in accounts.profile_browsers() if not h["automated"]]
            if plain:
                threading.Thread(target=accounts.close_browser_processes, args=(plain,), daemon=True).start()

    def shutdown(self, timeout=10):
        """Close the browser gracefully so Edge writes recent logins to disk."""
        done = threading.Event()
        self._put(-1, ("close", done))
        return done.wait(timeout)

    def state(self):
        cfg = self._cfg()
        counts = db.queue_counts()
        cooldown = max(0, int(self.cooldown_until - time.time()))
        if cfg["paused"]:
            headline = "Stopped"
        elif self.current:
            headline = "Applying"
        elif cfg["mode"] == "autopilot" and cooldown:
            headline = "Cooling down"
        else:
            headline = "Idle"
        return {
            "mode": cfg["mode"], "paused": cfg["paused"], "headline": headline, "current": self.current, "step": self.step,
            "idle_reason": None if self.current else self.idle_reason, "queue": counts, "cooldown_seconds": cooldown,
            "batch_done": self.batch_done, "batch_size": cfg["batch_size"], "cooldown_minutes": cfg["cooldown_minutes"],
            "min_score": cfg["min_score"], "auto_queue": cfg["auto_queue"], "open_tabs": self.open_tabs,
            "assist_open": len(self._assist), "assist_tabs": cfg["assist_tabs"], "session": dict(self.session),
            "last_result": self.last_result, "use_ai_answers": cfg["use_ai_answers"],
            "prepare_manual": cfg["prepare_manual"], "job_timeout_seconds": cfg["job_timeout_seconds"],
            "linkedin_step": self.li_step,
        }

    def account_status(self):
        cookies, source, external = None, None, None
        try:
            cookies, source = accounts.read_cookie_db(), "saved profile"
        except sqlite3.Error:
            if self._context is None and not self.signin:
                # Not our browser: probably a sign-in window left open from an earlier server run.
                if any(not h["automated"] for h in accounts.profile_browsers()):
                    external = {"site": None, "state": "open", "external": True}
            request = self._cookie_request
            if request is None or request["done"].is_set():
                request = self._cookie_request = {"done": threading.Event(), "cookies": None}
                self._put(0, ("cookies", request))
            if request["done"].wait(4) and request["cookies"] is not None:
                cookies, source = request["cookies"], "open browser"
        if cookies is not None:
            self._accounts_cache = {"sites": accounts.status(cookies), "source": source, "checked_at": db.now()}
        payload = dict(self._accounts_cache or {"sites": accounts.status(None), "source": None, "checked_at": None})
        payload["stale"] = cookies is None
        payload["signin"] = self.signin or external
        payload["profile"] = str(BROWSER_PROFILE)
        return payload

    # ---- worker thread -------------------------------------------------------------------------------------------
    def _put(self, priority, item):
        self.queue.put((priority, next(self._seq), item))

    def _run(self):
        while True:
            try:
                _, _, item = self.queue.get(timeout=1)
            except queue.Empty:
                item = None
            if item is not None:
                self._handle_task(item)
                continue
            if self._linkedin_turn():
                continue
            try:
                job_id = self._next_job()
            except Exception as exc:  # never let scheduling kill the worker
                db.log(None, "error", f"Agent scheduling error: {exc}")
                time.sleep(5)
                continue
            if job_id:
                self._attempt(job_id)

    def _linkedin_turn(self):
        """One due LinkedIn action (referral search, invite, message, check), in its own tab, between applications.
        Runs on its own switch (Referrals tab), independent of Start/Stop for applications."""
        if self.signin or time.time() < self._li_next:
            return False
        self._li_next = time.time() + 10
        try:
            action = linkedin.next_action()
        except Exception as exc:
            db.log(None, "error", f"LinkedIn scheduling error: {exc}")
            return False
        if not action:
            return False
        self.li_step = action["label"]
        page, existing = None, set()
        try:
            context = self._browser()
            existing = set(context.pages)
            page = context.new_page()
            linkedin.perform(context, page, action)
        except Exception as exc:
            linkedin.failed(action, exc)
        finally:
            self.li_step = None
            if page is not None:
                self._close_pages([page])
            self._close_strays(existing)
        self._li_next = time.time() + 3
        return True

    def _next_job(self):
        self._refresh_tabs()
        cfg = self._cfg()
        if cfg["paused"]:
            self.idle_reason = "Stopped. Press Start to continue"
            return None
        job_id = db.next_queued(user_only=True)
        if job_id:
            return job_id
        if cfg["mode"] == "manual":
            self.idle_reason = "Waiting for jobs you queue (or switch to Continuous / Autopilot)"
            return None
        if cfg["mode"] == "autopilot" and time.time() < self.cooldown_until:
            self.idle_reason = f"Cooling down until {time.strftime('%H:%M', time.localtime(self.cooldown_until))}"
            return None
        job_id = db.next_queued()
        if job_id or not cfg["auto_queue"]:
            if not job_id:
                self.idle_reason = "Queue empty (auto-pick is off)"
            return job_id
        if time.time() < self._next_pick:
            return None
        allowed = list(intelligence.AUTOMATABLE_ATS + intelligence.REDIRECT_ATS)
        if cfg["prepare_manual"]:
            allowed += list(intelligence.MANUAL_ATS)
        size = cfg["batch_size"] - self.batch_done if cfg["mode"] == "autopilot" else cfg["batch_size"]
        min_ctc = load_settings().get("min_ctc_lpa") or 0
        picks = db.auto_candidates(cfg["min_score"], max(1, size), allowed, min_ctc=min_ctc)
        if not picks:
            self._next_pick = time.time() + 120
            self.idle_reason = (f"No new matches scoring ≥ {cfg['min_score']}"
                                + (f" with stated pay ≥ {min_ctc} LPA (or undisclosed)" if min_ctc else "")
                                + "; waiting for the next scan")
            return None
        queued = db.queue_jobs(picks, by="agent", priority=1)
        db.log(None, "info", f"Agent picked {len(queued)} strong match(es) (score ≥ {cfg['min_score']})")
        return db.next_queued()

    def _after_attempt(self, job):
        self.session["attempted"] += 1
        cfg = self._cfg()
        if job and job.get("queued_by") == "agent":
            self.batch_done += 1
            if cfg["mode"] == "autopilot" and self.batch_done >= cfg["batch_size"]:
                self.batch_done = 0
                self.cooldown_until = time.time() + cfg["cooldown_minutes"] * 60
                db.log(None, "info", f"Autopilot batch done; next batch at "
                                     f"{time.strftime('%H:%M', time.localtime(self.cooldown_until))}")

    def _attempt(self, job_id):
        job = db.get(job_id)
        if not job or job["status"] != "queued":
            return
        cfg = self._cfg()
        self.current, started = job_id, time.time()
        try:
            if not self._prepare_resume(job):
                return
            job = db.get(job_id)
            if intelligence.apply_mode(job["ats"]) == "manual":
                portal = PORTALS.get(job["ats"], job["ats"])
                self._finish(job, "needs_manual", f"{portal} needs your own account to apply. Your tailored résumé is "
                                                  f"ready ({Path(job['resume_path']).name}); click Open to apply.")
                return
            self._apply_in_browser(job, started + cfg["job_timeout_seconds"], cfg)
        except Exception as exc:
            db.log(job_id, "error", f"Agent error: {type(exc).__name__}: {exc}")
            self._retry_or_fail(db.get(job_id) or job, exc, None)
        finally:
            self.current, self.step = None, None
            self._after_attempt(job)

    def _prepare_resume(self, job):
        job_id = job["id"]
        path = Path(job["resume_path"]) if job.get("resume_path") else None
        base = tailor.RESUME_DIR / "base_resume.tex"
        if path and path.exists() and path.stat().st_mtime >= base.stat().st_mtime:
            return True  # a retry: the tailored résumé is still current
        self.step = "Tailoring the résumé to this JD"
        db.set_status(job_id, "tailoring", "Building a one-page résumé tailored to this JD")
        try:
            target = resume_target(job)
            summary = tailor.build(job, target)
        except Exception as exc:
            db.set_status(job_id, "failed", f"Résumé build failed: {exc}")
            self.last_result = {"job_id": job_id, "status": "failed", "at": db.now()}
            return False
        db.set_status(job_id, "tailoring", f"Résumé ready ({summary})", resume_path=str(target))
        return True

    def _apply_in_browser(self, job, deadline, cfg):
        job_id = job["id"]
        self.step = "Opening the application form"
        db.set_status(job_id, "applying", f"Opening the {job['ats']} application form")
        context = self._browser()
        existing = set(context.pages)
        filler = FormFiller(context, context.new_page(), job, lambda level, message: db.log(job_id, level, message),
                            deadline=deadline, use_ai=cfg["use_ai_answers"])
        keep = False
        try:
            ats = filler.navigate()
            if ats == "linkedin_easy":
                confirmation, keep = self._easy_apply(job, filler)
                if confirmation is None:
                    return
            else:
                filler.open_form(ats)
                filler.check_blockers()
                self.step = "Filling the form"
                missing = filler.fill()
                if missing:
                    shot = filler.screenshot(self._shot_path(job_id))
                    self._finish(job, "needs_manual",
                                 f"Needs {len(missing)} answer(s) from you: " + "; ".join(missing[:4])
                                 + ". Answer them here and the agent retries; answers are remembered for next time.",
                                 needs=json.dumps(missing), screenshot=shot)
                    return
                filler.check_blockers()
                if not load_settings().get("auto_submit", True):
                    keep = self._assist_room()
                    self._finish(job, "needs_manual", "Review mode: the form is filled"
                                 + (" and open for you to check and press Submit." if keep else ". Click Open to review and submit."))
                    return
                self.step = "Submitting"
                before = filler.page.url
                filler.click_submit()
                filler.check_blockers()
                self.step = "Waiting for the portal's confirmation"
                confirmation = filler.await_confirmation(before)
        except AlreadyApplied as done:
            db.set_status(job_id, "submitted", f"Already applied: {done}", confirmation=str(done), applied_at=db.now(),
                          needs=None, next_attempt_at=None)
            self.last_result = {"job_id": job_id, "status": "submitted", "at": db.now()}
            tracker.record(db.get(job_id), "Submitted", confirmation=str(done), comments="Already applied on LinkedIn")
            return
        except Deferred as later:
            db.set_status(job_id, "queued", str(later), next_attempt_at=db.later(later.seconds))
            self.last_result = {"job_id": job_id, "status": "deferred", "at": db.now()}
            return
        except ManualAction as action:
            keep = action.keep_tab and self._assist_room()
            shot = filler.screenshot(self._shot_path(job_id)) if action.status != "login_required" else None
            if action.status == "blocked" and "closed or unavailable" in str(action):
                shot = None
            self._finish(job, action.status, str(action), screenshot=shot)
            return
        except Exception as exc:
            self._retry_or_fail(job, exc, filler.screenshot(self._shot_path(job_id)))
            return
        finally:
            if keep:
                self._assist.append(filler.page)
                filler.page.bring_to_front()
            self._close_pages([p for p in filler.pages if not (keep and p is filler.page)])
            self._close_strays(existing)
        db.set_status(job_id, "submitted", "Portal confirmed the submission", confirmation=confirmation,
                      applied_at=db.now(), needs=None, next_attempt_at=None)
        self.session["submitted"] += 1
        self.last_result = {"job_id": job_id, "status": "submitted", "at": db.now()}
        note = tracker.record(db.get(job_id), "Submitted", confirmation=confirmation, comments="Submitted by the dashboard agent")
        if note:
            db.log(job_id, "error", note)
        try:
            linkedin.after_submit(db.get(job_id))
        except Exception as exc:
            db.log(job_id, "error", f"Couldn't start the LinkedIn referral search: {exc}")

    def _easy_apply(self, job, filler):
        """LinkedIn Easy Apply -> (confirmation, keep_tab). confirmation is None when the job was parked for you
        (answers needed, or review mode with the filled form left open)."""
        job_id = job["id"]
        self.step = "Applying with LinkedIn Easy Apply"
        db.set_status(job_id, "applying", "Applying with LinkedIn Easy Apply")
        auto = load_settings().get("auto_submit", True)
        outcome, detail = filler.easy_apply(submit=auto, keep_open=not auto)
        if outcome == "submitted":
            linkedin.record("easy_apply", job["company"])
            return detail, False
        if outcome == "missing":
            shot = filler.screenshot(self._shot_path(job_id))
            self._finish(job, "needs_manual", f"LinkedIn Easy Apply needs {len(detail)} answer(s) from you: "
                         + "; ".join(detail[:4]) + ". Answer them here and the agent retries; answers are remembered.",
                         needs=json.dumps(detail), screenshot=shot)
            return None, False
        keep = self._assist_room()
        self._finish(job, "needs_manual", "Review mode: LinkedIn Easy Apply is filled up to the last step"
                     + (" and open for you to press Submit application." if keep else ". Click Open to review and submit."))
        return None, keep

    def _finish(self, job, status, detail, **fields):
        db.set_status(job["id"], status, detail, **fields)
        self.last_result = {"job_id": job["id"], "status": status, "at": db.now()}
        note = tracker.record(db.get(job["id"]), "Needs manual action" if status in ("needs_manual", "login_required") else "Blocked",
                              comments=f"Dashboard: {detail}")
        if note:
            db.log(job["id"], "error", note)

    def _retry_or_fail(self, job, exc, shot):
        attempts = int(job.get("attempts") or 0) + 1
        reason = "Ran out of time" if isinstance(exc, JobTimeout) else f"{type(exc).__name__}: {str(exc)[:240]}"
        if attempts < self._cfg()["max_attempts"]:
            db.set_status(job["id"], "queued", f"Attempt {attempts} failed ({reason}); retrying in {10 * attempts} min",
                          attempts=attempts, next_attempt_at=db.later(600 * attempts), screenshot=shot)
        else:
            db.set_status(job["id"], "failed", f"Gave up after {attempts} attempt(s): {reason}", attempts=attempts,
                          screenshot=shot, next_attempt_at=None)
        self.last_result = {"job_id": job["id"], "status": "retry" if attempts < self._cfg()["max_attempts"] else "failed",
                            "at": db.now()}

    @staticmethod
    def _shot_path(job_id):
        SHOTS_DIR.mkdir(parents=True, exist_ok=True)
        return SHOTS_DIR / (re.sub(r"[^\w-]", "_", job_id)[:120] + ".png")

    # ---- tabs ------------------------------------------------------------------------------------------------------
    def _assist_room(self):
        self._refresh_tabs()
        return len(self._assist) < self._cfg()["assist_tabs"]

    def _close_pages(self, pages):
        for page in pages:
            if page is self._home or page in self._assist:
                continue
            try:
                page.close()
            except Exception:
                pass

    def _close_strays(self, existing):
        """Close pop-ups/tabs that a site opened during this attempt. Tabs that were already open (yours, the home
        tab, assist tabs) are left alone."""
        if not self._context:
            return
        try:
            self._close_pages([p for p in self._context.pages if p not in existing])
        except Exception:
            pass

    def _refresh_tabs(self):
        if not self._context:
            self.open_tabs, self._assist = 0, []
            return
        try:
            pump = self._home if self._home and not self._home.is_closed() else (self._context.pages or [None])[0]
            if pump:
                pump.wait_for_timeout(1)  # lets Playwright process "tab closed" events while idle
            self._assist = [p for p in self._assist if not p.is_closed()]
            self.open_tabs = sum(1 for p in self._context.pages if p.url and p.url != "about:blank")
        except Exception:
            self._context, self._home, self._assist, self.open_tabs = None, None, [], 0

    # ---- browser/UI tasks ------------------------------------------------------------------------------------------
    def _handle_task(self, item):
        try:
            if item[0] == "open":
                self._open_assist(item[1])
            elif item[0] == "url":
                page = self._browser().new_page()
                page.goto(item[1], wait_until="domcontentloaded", timeout=60000)
                page.bring_to_front()
                self._assist.append(page)
            elif item[0] == "signin":
                self._clean_signin(item[1])
            elif item[0] == "cookies":
                self._read_live_cookies(item[1])
            elif item[0] == "close":
                self._close_browser()
                item[1].set()
        except Exception as exc:  # keep the worker alive no matter what
            db.log(item[1] if item[0] == "open" else None, "error", f"Browser task '{item[0]}' failed: {exc}")

    def _open_assist(self, job_id):
        """'Open' on a job: a tab for the user, pre-filled when the portal allows it. It stays open."""
        job = db.get(job_id)
        if not job:
            return
        cfg = self._cfg()
        context = self._browser()
        filler = FormFiller(context, context.new_page(), job, lambda level, message: db.log(job_id, level, message),
                            use_ai=cfg["use_ai_answers"])
        prefilled = False
        try:
            if job.get("resume_path") and Path(job["resume_path"]).exists() and intelligence.apply_mode(job["ats"]) != "manual":
                ats = filler.navigate()
                if ats == "linkedin_easy":
                    filler.easy_apply(submit=False, keep_open=True)  # fills what it can; you press Submit application
                else:
                    filler.open_form(ats)
                    filler.fill()
                prefilled = True
            else:
                filler.page.goto(job.get("apply_url") or job["url"], wait_until="domcontentloaded", timeout=60000)
        except Exception as exc:
            db.log(job_id, "info", f"Opened the page; pre-filling stopped early ({str(exc)[:160]})")
        self._close_pages([p for p in filler.pages if p is not filler.page])
        filler.page.bring_to_front()
        self._assist.append(filler.page)
        db.log(job_id, "info", "Opened in the automation browser for you" + (" (form pre-filled)" if prefilled else ""))

    def _browser(self):
        if self._context:
            try:
                if self._home is None or self._home.is_closed():
                    self._home = self._context.new_page()
                return self._context
            except Exception:
                self._context, self._home = None, None
        if not self._playwright:
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()
        options = dict(user_data_dir=str(BROWSER_PROFILE), channel=load_settings().get("browser_channel") or None,
                       headless=False, viewport=None, args=LAUNCH_ARGS, accept_downloads=True)
        try:
            self._context = self._playwright.chromium.launch_persistent_context(**options)
        except Exception:
            holders = accounts.profile_browsers()
            if not holders:
                raise
            if any(not h["automated"] for h in holders):
                self._wait_for_signin_window()
            # Edge left over from an earlier server run still holds the profile lock: close it and retry.
            # Never fall back to another browser build on this profile; it can't decrypt Edge's cookies (logs you out).
            leftovers = [h["pid"] for h in accounts.profile_browsers() if h["automated"]]
            if leftovers:
                accounts.close_browser_processes(leftovers)
            self._context = self._playwright.chromium.launch_persistent_context(**options)
        self._home = self._context.pages[0] if self._context.pages else self._context.new_page()
        self._assist = []
        return self._context

    def _wait_for_signin_window(self, minutes=15):
        """A plain Edge window (sign-in) is using the profile. Never close it under the user; wait instead."""
        message = "Waiting for you to close the Edge sign-in window (it uses the automation profile)"
        self.step = message
        if self.current:
            db.set_status(self.current, "applying", message)
        else:
            db.log(None, "info", message)
        deadline = time.time() + minutes * 60
        while time.time() < deadline:
            if not any(not h["automated"] for h in accounts.profile_browsers()):
                return
            time.sleep(3)
        raise RuntimeError("An Edge sign-in window is still open on the automation profile. "
                           "Close it (or click Done in Accounts), then Retry")

    def _close_browser(self):
        if self._context:
            try:
                self._context.close()
            except Exception:
                pass
        self._context, self._home, self._assist = None, None, []

    def _read_live_cookies(self, request):
        try:
            if self._context:
                request["cookies"] = [(c["domain"], c["name"], c.get("expires", -1)) for c in self._context.cookies()]
        except Exception:
            self._context = None
        finally:
            request["done"].set()

    def _clean_signin(self, site_key):
        site = accounts.SITE_BY_KEY.get(site_key) or accounts.SITES[0]
        try:
            self._close_browser()
            leftovers = accounts.profile_browser_pids()
            if leftovers:
                accounts.close_browser_processes(leftovers)
            exe = accounts.edge_executable()
            if not exe:
                raise RuntimeError("Microsoft Edge not found")
            subprocess.Popen([exe, f"--user-data-dir={BROWSER_PROFILE}", "--no-first-run", "--no-default-browser-check",
                              "--edge-skip-compat-layer-relaunch", "--new-window", site["login"]])
            self.signin = {**self.signin, "state": "open"}
            db.log(None, "info", f"Opened a plain Edge window for {site['name']} sign-in (automation paused)")
            time.sleep(5)
            deadline = time.time() + 1800
            while time.time() < deadline and not self._signin_done.is_set():
                if not accounts.profile_browser_pids():
                    break
                self._signin_done.wait(3)
            pids = accounts.profile_browser_pids()
            if pids:
                accounts.close_browser_processes(pids)
            db.log(None, "info", f"{site['name']} sign-in window closed; automation resumed")
        finally:
            self.signin = None

    def _restore_held_queue(self):
        """Jobs set aside in data/held_queue.json (stopping an older server without closing its tabs) are queued
        again, with the agent stopped so nothing starts until you press Start."""
        if not HELD_QUEUE.exists():
            return
        try:
            ids = json.loads(HELD_QUEUE.read_text(encoding="utf-8"))
        except ValueError:
            ids = []
        held = [i for i in ids if (db.get(i) or {}).get("status") == "seen"]
        if held:
            db.queue_jobs(held, by="user")
            update_settings({"agent": {"paused": True}})
            db.log(None, "info", f"{len(held)} held application(s) are back in the queue; press Start to continue")
        HELD_QUEUE.unlink()

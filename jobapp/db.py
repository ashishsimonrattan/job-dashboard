"""SQLite storage. One file (data/jobs.db), WAL mode, short-lived connections serialised by a process-wide lock.

Tables: jobs (+ the agent's persistent queue), events (timeline), answers (learned answers to application
questions), contacts + emails (cold outreach), chat_messages (assistant history), li_* (LinkedIn referral outreach:
campaigns per job, people, messages, an action log for pacing, and a company-id cache). The experiences module
creates its own table lazily.
"""
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .config import DB_PATH
from .filters import signature

_lock = threading.RLock()

ACTIVE = ("queued", "tailoring", "applying")
DONE = ("submitted", "skipped")
STATUSES = ("new", "seen", "queued", "tailoring", "applying", "needs_manual", "login_required",
            "blocked", "failed", "submitted", "skipped")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT,
    url TEXT NOT NULL,
    apply_url TEXT,
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    description TEXT,
    exp_min REAL,
    fit TEXT,
    ats TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    status_detail TEXT,
    resume_path TEXT,
    confirmation TEXT,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_url ON jobs(url);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS answers (
    key TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    uses INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    domain TEXT,
    website TEXT,
    yc_slug TEXT,
    one_liner TEXT,
    name TEXT,
    title TEXT,
    linkedin TEXT,
    email TEXT,
    email_confidence TEXT,
    email_source TEXT,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    notes TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL,
    job_id TEXT,
    to_addr TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    attachment TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    error TEXT,
    created TEXT NOT NULL,
    approved_at TEXT,
    sent_at TEXT,
    message_id TEXT,
    replied_at TEXT,
    followup_of INTEGER
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT,
    ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS li_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL UNIQUE,
    company TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    requested_by TEXT NOT NULL DEFAULT 'user',
    found INTEGER NOT NULL DEFAULT 0,
    hook TEXT,
    error TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS li_companies (
    key TEXT PRIMARY KEY,
    name TEXT,
    slug TEXT,
    company_id TEXT,
    resolved TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS li_people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    company TEXT,
    name TEXT NOT NULL,
    first_name TEXT,
    headline TEXT,
    location TEXT,
    profile_url TEXT NOT NULL UNIQUE,
    degree TEXT,
    mutual INTEGER,
    category TEXT,
    school TEXT,
    ex_amadeus INTEGER NOT NULL DEFAULT 0,
    reasons TEXT,
    score REAL,
    status TEXT NOT NULL DEFAULT 'suggested',
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    reply_snippet TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    invited_at TEXT,
    accepted_at TEXT,
    messaged_at TEXT,
    replied_at TEXT
);
CREATE TABLE IF NOT EXISTS li_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL,
    job_id TEXT,
    body TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'referral',
    status TEXT NOT NULL DEFAULT 'draft',
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    approved_at TEXT,
    sent_at TEXT
);
CREATE TABLE IF NOT EXISTS li_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    ts TEXT NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS li_people_status ON li_people(status, job_id);
CREATE INDEX IF NOT EXISTS li_messages_status ON li_messages(status);
CREATE INDEX IF NOT EXISTS li_actions_kind ON li_actions(kind, ts);
CREATE INDEX IF NOT EXISTS events_job ON events(job_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS contacts_key ON contacts(company, COALESCE(name, ''), COALESCE(email, ''));
CREATE INDEX IF NOT EXISTS emails_status ON emails(status);
CREATE INDEX IF NOT EXISTS chat_session ON chat_messages(session, id);
"""
# Columns added after v1; added in place so existing databases keep their data.
JOB_COLUMNS = {
    "match_score": "REAL", "match_reasons": "TEXT", "priority": "INTEGER NOT NULL DEFAULT 0",
    "attempts": "INTEGER NOT NULL DEFAULT 0", "next_attempt_at": "TEXT", "needs": "TEXT", "screenshot": "TEXT",
    "queued_by": "TEXT", "applied_at": "TEXT",
    # Stated pay in lakhs per annum (LPA); NULL when the posting doesn't say. ctc_text keeps the original wording.
    "ctc_min": "REAL", "ctc_max": "REAL", "ctc_text": "TEXT",
}
JOB_INDEXES = """
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status, priority, next_attempt_at);
CREATE INDEX IF NOT EXISTS jobs_first_seen ON jobs(first_seen);
"""
LIST_COLUMNS = ("id, source, company, title, location, url, apply_url, posted_at, first_seen, updated_at, exp_min, fit, "
                "ats, status, status_detail, resume_path, confirmation, match_score, match_reasons, priority, attempts, "
                "next_attempt_at, needs, screenshot, queued_by, applied_at, ctc_min, ctc_max, ctc_text")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def later(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


@contextmanager
def connect():
    with _lock:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init():
    with connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
        for column, kind in JOB_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {kind}")
        conn.executescript(JOB_INDEXES)
        # Work interrupted by a restart must not stay "in progress" forever; it goes back to the queue.
        conn.execute(
            "UPDATE jobs SET status='queued', status_detail='Interrupted by a restart; will retry' "
            "WHERE status IN ('tailoring','applying')"
        )


# ---- jobs -----------------------------------------------------------------------------------------------------
def upsert_found(job):
    """Insert a newly discovered job. Returns True when the job is new."""
    with connect() as conn:
        existing = conn.execute("SELECT id FROM jobs WHERE id=? OR url=?", (job["id"], job["url"])).fetchone()
        stamp = now()
        if existing:
            conn.execute(
                "UPDATE jobs SET title=?, location=?, apply_url=COALESCE(?, apply_url), posted_at=COALESCE(?, posted_at), "
                "description=COALESCE(?, description), exp_min=?, fit=?, ats=?, active=1, "
                "match_score=COALESCE(?, match_score), match_reasons=COALESCE(?, match_reasons), "
                "ctc_min=COALESCE(?, ctc_min), ctc_max=COALESCE(?, ctc_max), ctc_text=COALESCE(?, ctc_text) WHERE id=?",
                (job["title"], job["location"], job.get("apply_url"), job.get("posted_at"), job.get("description"),
                 job.get("exp_min"), job.get("fit"), job.get("ats"), job.get("match_score"), job.get("match_reasons"),
                 job.get("ctc_min"), job.get("ctc_max"), job.get("ctc_text"), existing["id"]),
            )
            return False
        conn.execute(
            "INSERT INTO jobs (id, source, company, title, location, url, apply_url, posted_at, first_seen, updated_at, "
            "description, exp_min, fit, ats, status, match_score, match_reasons, ctc_min, ctc_max, ctc_text) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job["id"], job["source"], job["company"], job["title"], job["location"], job["url"], job.get("apply_url"),
             job.get("posted_at"), stamp, stamp, job.get("description"), job.get("exp_min"), job.get("fit"),
             job.get("ats"), job.get("status", "new"), job.get("match_score"), job.get("match_reasons"),
             job.get("ctc_min"), job.get("ctc_max"), job.get("ctc_text")),
        )
        return True


def known_ids():
    with connect() as conn:
        return {row["id"] for row in conn.execute("SELECT id FROM jobs")}


def signatures():
    with connect() as conn:
        return {signature(row["company"], row["title"]) for row in conn.execute("SELECT company, title FROM jobs")}


def get(job_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None


def list_jobs(since=None):
    """All active jobs, or (since=ISO time) only those discovered or updated since then."""
    with connect() as conn:
        if since:
            rows = conn.execute(f"SELECT {LIST_COLUMNS} FROM jobs WHERE active=1 AND (updated_at >= ? OR first_seen >= ?)",
                                (since, since))
        else:
            rows = conn.execute(f"SELECT {LIST_COLUMNS} FROM jobs WHERE active=1")
        return [dict(row) for row in rows]


def jobs_by_ids(ids):
    if not ids:
        return []
    with connect() as conn:
        marks = ",".join("?" * len(ids))
        return [dict(row) for row in conn.execute(f"SELECT {LIST_COLUMNS}, description FROM jobs WHERE id IN ({marks})", list(ids))]


def set_status(job_id, status, detail=None, **fields):
    assert status in STATUSES, status
    columns = {"status": status, "status_detail": detail, "updated_at": now(), **fields}
    assignments = ", ".join(f"{key}=?" for key in columns)
    with connect() as conn:
        conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*columns.values(), job_id))
    log(job_id, "info" if status not in ("failed", "blocked") else "error", f"{status}: {detail or ''}".strip())


def set_fields(job_id, **fields):
    """Update columns without changing status or writing a timeline event (still marks the row as updated)."""
    if not fields:
        return
    fields = {**fields, "updated_at": now()}
    assignments = ", ".join(f"{key}=?" for key in fields)
    with connect() as conn:
        conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*fields.values(), job_id))


def missing_scores(limit=500):
    with connect() as conn:
        return [dict(row) for row in conn.execute(
            "SELECT id, title, company, location, description, exp_min, fit, ats, posted_at FROM jobs "
            "WHERE match_score IS NULL AND active=1 LIMIT ?", (limit,))]


# ---- the agent's persistent queue ------------------------------------------------------------------------------
def queue_jobs(ids, by="user", priority=10):
    """Queue jobs for the agent. Returns the ids actually queued (skips submitted / in-progress jobs)."""
    queued = []
    for job_id in ids:
        job = get(job_id)
        if not job or job["status"] in ("submitted", "tailoring", "applying"):
            continue
        if job["status"] == "queued" and by != "user":
            continue
        set_status(job_id, "queued", "Waiting for the agent" if by == "user" else "Picked by the agent (strong match)",
                   priority=priority, queued_by=by, next_attempt_at=None, attempts=0 if by == "user" else job["attempts"])
        queued.append(job_id)
    return queued


def next_queued(user_only=False):
    query = ("SELECT id FROM jobs WHERE status='queued' AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
             + ("AND queued_by='user' " if user_only else "")
             + "ORDER BY priority DESC, COALESCE(match_score, 0) DESC, updated_at LIMIT 1")
    with connect() as conn:
        row = conn.execute(query, (now(),)).fetchone()
        return row["id"] if row else None


def queue_counts():
    with connect() as conn:
        rows = conn.execute("SELECT COALESCE(queued_by, 'user') AS by, COUNT(*) AS n, MIN(next_attempt_at) AS retry "
                            "FROM jobs WHERE status='queued' GROUP BY COALESCE(queued_by, 'user')").fetchall()
    counts = {row["by"]: row["n"] for row in rows}
    return {"total": sum(counts.values()), "user": counts.get("user", 0), "agent": counts.get("agent", 0)}


def queued_ids():
    with connect() as conn:
        return [row["id"] for row in conn.execute("SELECT id FROM jobs WHERE status='queued' ORDER BY updated_at, id")]


def clear_queue(only_agent=False):
    with connect() as conn:
        ids = [row["id"] for row in conn.execute(
            "SELECT id FROM jobs WHERE status='queued'" + (" AND queued_by='agent'" if only_agent else ""))]
    for job_id in ids:
        set_status(job_id, "seen", "Removed from the apply queue", priority=0, queued_by=None, next_attempt_at=None)
    return len(ids)


def auto_candidates(min_score, limit, ats_allowed, max_age_days=45, min_ctc=0):
    """Best unapplied matches the autopilot may pick, strongest first.

    min_ctc (LPA) drops jobs whose stated pay tops out below it; jobs that don't state pay are kept.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat(timespec="seconds")
    marks = ",".join("?" * len(ats_allowed))
    with connect() as conn:
        rows = conn.execute(
            f"SELECT id FROM jobs WHERE active=1 AND status IN ('new','seen') AND source != 'tracker' "
            f"AND COALESCE(match_score, 0) >= ? AND attempts = 0 AND ats IN ({marks}) "
            f"AND COALESCE(posted_at, first_seen) >= ? "
            f"AND (COALESCE(ctc_max, ctc_min) IS NULL OR COALESCE(ctc_max, ctc_min) >= ?) "
            f"ORDER BY match_score DESC, COALESCE(posted_at, first_seen) DESC LIMIT ?",
            (min_score, *ats_allowed, cutoff, min_ctc or 0, limit)).fetchall()
    return [row["id"] for row in rows]


def missing_ctc(limit=2000):
    """Jobs whose description hasn't been checked for stated pay yet (ctc_text NULL; '' means checked, none found)."""
    with connect() as conn:
        return [dict(row) for row in conn.execute(
            "SELECT id, description FROM jobs WHERE ctc_text IS NULL LIMIT ?", (limit,))]


def set_ctc(rows):
    """Bulk-store CTC results [(job_id, ctc_min, ctc_max, ctc_text)] without touching updated_at."""
    with connect() as conn:
        conn.executemany("UPDATE jobs SET ctc_min=?, ctc_max=?, ctc_text=? WHERE id=?",
                         [(low, high, text if text is not None else "", job_id) for job_id, low, high, text in rows])


def counts_since(since_iso):
    with connect() as conn:
        submitted = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='submitted' AND COALESCE(applied_at, updated_at) >= ?",
                                 (since_iso,)).fetchone()[0]
        new = conn.execute("SELECT COUNT(*) FROM jobs WHERE first_seen >= ?", (since_iso,)).fetchone()[0]
    return {"submitted": submitted, "discovered": new}


# ---- events ---------------------------------------------------------------------------------------------------
def log(job_id, level, message):
    with connect() as conn:
        conn.execute("INSERT INTO events (job_id, ts, level, message) VALUES (?,?,?,?)", (job_id, now(), level, message))


def events(job_id=None, limit=200):
    with connect() as conn:
        if job_id:
            rows = conn.execute("SELECT * FROM events WHERE job_id=? ORDER BY id DESC LIMIT ?", (job_id, limit))
        else:
            rows = conn.execute(
                "SELECT e.*, j.company, j.title FROM events e LEFT JOIN jobs j ON j.id=e.job_id ORDER BY e.id DESC LIMIT ?",
                (limit,),
            )
        return [dict(row) for row in rows]


# ---- answer bank ------------------------------------------------------------------------------------------------
def question_key(question):
    """Normalised question text, so 'Notice period? *' and 'notice period' share one answer."""
    text = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#]+", " ", (question or "").lower())).strip()
    return text[:300]


def answer_lookup(question):
    key = question_key(question)
    if not key:
        return None
    with connect() as conn:
        row = conn.execute("SELECT * FROM answers WHERE key=?", (key,)).fetchone()
        if row:
            conn.execute("UPDATE answers SET uses=uses+1 WHERE key=?", (key,))
        return dict(row) if row else None


def answer_save(question, answer, source="user"):
    key = question_key(question)
    if not key or not str(answer).strip():
        return None
    stamp = now()
    with connect() as conn:
        conn.execute(
            "INSERT INTO answers (key, question, answer, source, created, updated) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET answer=excluded.answer, question=excluded.question, "
            "source=excluded.source, updated=excluded.updated",
            (key, question.strip()[:500], str(answer).strip()[:4000], source, stamp, stamp))
    return key


def answers_list():
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM answers ORDER BY updated DESC")]


def answer_delete(key):
    with connect() as conn:
        conn.execute("DELETE FROM answers WHERE key=?", (key,))


def needs_of(job):
    try:
        return json.loads(job.get("needs") or "[]")
    except (TypeError, ValueError):
        return []

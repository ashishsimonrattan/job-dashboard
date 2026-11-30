"""Cold outreach to startup founders.

discover -> contacts (YC directory + company websites + web search, via founders.py)
draft    -> a short personal email grounded ONLY in your verified résumé facts, with a company-tailored résumé attached
send     -> ONLY when you approve that specific email in the dashboard (Gmail SMTP + App Password), within a daily cap
track    -> replies and bounces over IMAP
"""
import imaplib
import json
import re
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from . import db, intelligence, llm, tailor, vault
from .config import load_profile, load_settings

SECRET = "gmail_app_password"
DISCOVERY = {"running": False, "started": None, "finished": None, "done": 0, "total": 0, "found": 0, "errors": [],
             "message": None}
_discovery_lock = threading.Lock()
DRAFT_SYSTEM = ("You write short, specific cold emails from a software engineer to a startup founder about joining their "
                "engineering team. Use ONLY the verified facts provided about the candidate and the company; never invent "
                "metrics, employers, skills, mutual connections or details about the company. Warm, direct, no flattery, "
                "no buzzwords, no placeholders. Reply with a JSON object only.")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def email_settings():
    return load_settings()["email"]


def email_ready():
    return bool(email_settings().get("address")) and vault.has_secret(SECRET)


# ---- contacts ----------------------------------------------------------------------------------------------------
def save_contacts(found, source):
    """Store founders (and a role inbox when no founder email exists) from founders.find_contacts()."""
    company = found.get("company") or ""
    base = {"company": company, "domain": found.get("domain"), "website": found.get("website"),
            "yc_slug": found.get("yc_slug"), "one_liner": found.get("one_liner"), "source": source}
    rows = []
    people = sorted(found.get("founders") or [], key=lambda p: 0 if re.search(r"\bceo\b|chief exec", p.get("title") or "", re.I) else 1)
    inbox_used = False
    for person in people:
        email, confidence = person.get("email"), person.get("email_confidence")
        if confidence == "role_inbox":
            # A shared inbox is one mailbox: give it to one founder (CEO first) so it is never emailed twice.
            if inbox_used:
                email, confidence = None, None
            inbox_used = inbox_used or bool(email)
        rows.append({**base, "name": person.get("name"), "title": person.get("title"), "linkedin": person.get("linkedin"),
                     "email": email, "email_confidence": confidence, "email_source": person.get("email_source") if email else None})
    if not any(r["email"] for r in rows):
        for role in (found.get("role_emails") or [])[:1]:
            address = role.get("email") if isinstance(role, dict) else role
            rows.append({**base, "name": None, "title": "Team inbox", "linkedin": None, "email": address,
                         "email_confidence": "role_inbox", "email_source": role.get("source_url") if isinstance(role, dict) else None})
    ids = []
    stamp = _now()
    with db.connect() as conn:
        for row in rows:
            existing = conn.execute("SELECT id FROM contacts WHERE company=? AND COALESCE(name,'')=COALESCE(?,'') ",
                                    (row["company"], row["name"])).fetchone()
            if existing:
                conn.execute("UPDATE contacts SET title=COALESCE(?, title), linkedin=COALESCE(?, linkedin), "
                             "email=COALESCE(email, ?), email_confidence=CASE WHEN email IS NULL THEN ? ELSE email_confidence END, "
                             "email_source=COALESCE(email_source, ?), domain=COALESCE(?, domain), website=COALESCE(?, website), "
                             "one_liner=COALESCE(?, one_liner), updated=? WHERE id=?",
                             (row["title"], row["linkedin"], row["email"], row["email_confidence"], row["email_source"],
                              row["domain"], row["website"], row["one_liner"], stamp, existing["id"]))
                ids.append(existing["id"])
            else:
                cursor = conn.execute(
                    "INSERT INTO contacts (company, domain, website, yc_slug, one_liner, name, title, linkedin, email, "
                    "email_confidence, email_source, source, created, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["company"], row["domain"], row["website"], row["yc_slug"], row["one_liner"], row["name"], row["title"],
                     row["linkedin"], row["email"], row["email_confidence"], row["email_source"], source, stamp, stamp))
                ids.append(cursor.lastrowid)
    return ids


def list_contacts(status=None, q=None, limit=500):
    sql = ("SELECT c.*, (SELECT status FROM emails e WHERE e.contact_id=c.id ORDER BY e.id DESC LIMIT 1) AS email_status, "
           "(SELECT COUNT(*) FROM emails e WHERE e.contact_id=c.id AND e.status IN ('sent','replied')) AS sent_count "
           "FROM contacts c WHERE 1=1")
    params = []
    if status:
        sql += " AND c.status=?"
        params.append(status)
    if q:
        sql += " AND (c.company LIKE ? OR c.name LIKE ? OR c.one_liner LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY c.updated DESC LIMIT ?"
    params.append(limit)
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def get_contact(contact_id):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
        return dict(row) if row else None


def update_contact(contact_id, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("status", "notes", "email", "name", "title")}
    if not allowed:
        return
    if "status" in allowed and allowed["status"] not in ("new", "drafted", "emailed", "replied", "do_not_contact"):
        raise ValueError("invalid status")
    allowed["updated"] = _now()
    with db.connect() as conn:
        conn.execute(f"UPDATE contacts SET {', '.join(f'{k}=?' for k in allowed)} WHERE id=?", (*allowed.values(), contact_id))


# ---- discovery (background) --------------------------------------------------------------------------------------
def start_discovery(limit=15, query="", company=None, job_id=None):
    """Find founders + emails in the background. company=... looks up one company (e.g. from a job)."""
    with _discovery_lock:
        if DISCOVERY["running"]:
            return False
        DISCOVERY.update(running=True, started=_now(), finished=None, done=0, total=0, found=0, errors=[], message=None)
    threading.Thread(target=_discover, args=(limit, query, company, job_id), daemon=True).start()
    return True


def _discover(limit, query, company, job_id):
    from . import founders

    settings = load_settings()["outreach"]
    try:
        if company:
            targets = [{"name": company, "domain": None, "slug": None, "one_liner": None, "website": None}]
            hits = founders.yc_companies(limit=5, hiring_only=False, regions=(), query=company)
            exact = [h for h in hits if h.get("name", "").lower() == company.lower()]
            if exact:
                targets = exact
        else:
            known = {c["company"].lower() for c in list_contacts(limit=5000)}
            pool = founders.yc_companies(limit=max(limit * 3, 30), hiring_only=settings["hiring_only"],
                                         regions=tuple(settings["regions"]), query=query,
                                         max_team_size=settings.get("max_team_size") or None)
            targets = [c for c in pool if c.get("name", "").lower() not in known][:limit]
        DISCOVERY["total"] = len(targets)
        for target in targets:
            try:
                found = founders.find_contacts(target["name"], domain=target.get("domain"), yc_slug=target.get("slug"),
                                               allow_guess=settings["allow_guess"])
                found.setdefault("one_liner", target.get("one_liner"))
                found.setdefault("yc_slug", target.get("slug"))
                found.setdefault("website", target.get("website"))
                ids = save_contacts(found, "yc" if target.get("slug") else "search")
                DISCOVERY["found"] += len(ids)
            except Exception as exc:
                DISCOVERY["errors"].append(f"{target.get('name')}: {type(exc).__name__}: {str(exc)[:120]}")
            DISCOVERY["done"] += 1
        DISCOVERY["message"] = f"Checked {DISCOVERY['done']} compan{'y' if DISCOVERY['done'] == 1 else 'ies'}, saved {DISCOVERY['found']} contact(s)"
    except Exception as exc:
        DISCOVERY["errors"].append(f"{type(exc).__name__}: {str(exc)[:200]}")
        DISCOVERY["message"] = "Discovery failed"
    finally:
        DISCOVERY.update(running=False, finished=_now())
        db.log(None, "info", f"Founder discovery: {DISCOVERY['message']}")


# ---- drafting ----------------------------------------------------------------------------------------------------
def _company_job(company):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE lower(company)=lower(?) AND status NOT IN ('skipped') "
                           "ORDER BY COALESCE(match_score,0) DESC LIMIT 1", (company,)).fetchone()
        return dict(row) if row else None


def _relevant_facts(text, count=2):
    tokens = set(intelligence.jd_skills({"title": "", "description": text}))
    bullets = intelligence.resume()["bullets"]

    def overlap(bullet):
        skills = set(intelligence.jd_skills({"title": "", "description": bullet["text"]}))
        return len(skills & tokens) * 3 + (2 if re.search(r"\d", bullet["text"]) else 0)
    return sorted(bullets, key=lambda b: -overlap(b))[:count]


def _numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text or ""))


def _short(fact, limit=190):
    """First sentence of a résumé bullet, trimmed for an email."""
    sentence = re.split(r"(?<=[.!?])\s+(?=[A-Z])", fact.strip())[0].rstrip(".")
    if len(sentence) > limit:
        sentence = sentence[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return sentence


def _template(contact, job, profile):
    first = (contact.get("name") or "").split(" ")[0] or "there"
    company = contact["company"]
    about = f" ({contact['one_liner'].rstrip('.')})" if contact.get("one_liner") else ""
    context = f"{contact.get('one_liner') or ''} {job.get('title', '') if job else ''} {(job or {}).get('description') or ''}"
    facts = _relevant_facts(context)
    lines = [f"Hi {first},", "",
             f"I came across {company}{about} and would love to help build it. I'm a software engineer at "
             f"{profile.get('current_company', 'Amadeus')} in Bengaluru."
             + (f" I noticed you're hiring for {job['title']}." if job else ""), "", "A couple of things I've built:"]
    lines += [f"- {_short(fact['text'])}." for fact in facts]
    lines += ["", f"My résumé is attached, and my work is at {profile.get('linkedin')} and {profile.get('github')}.",
              f"Would you be open to a quick chat about engineering roles at {company}?", "", "Thanks,",
              profile.get("full_name") or "Ashish Simon Rattan"]
    return f"Software engineer interested in {company}", "\n".join(lines)


def _ai_draft(contact, job, profile, followup_of=None):
    company_info = {k: contact.get(k) for k in ("company", "one_liner", "website") if contact.get(k)}
    job_text = f"{job['title']} ({job.get('location')})\n{(job.get('description') or '')[:2000]}" if job else "none"
    prompt = (
        f"CANDIDATE FACTS (verified; the only facts you may use):\n{intelligence.fact_sheet()}\n\n"
        f"RECIPIENT: {contact.get('name') or 'the founding team'}, {contact.get('title') or 'founder'} at {contact['company']}\n"
        f"COMPANY INFO: {json.dumps(company_info, ensure_ascii=False)}\n"
        f"OPEN ROLE AT THIS COMPANY (may be 'none'): {job_text}\n\n"
        + ("This is a polite follow-up to an earlier email that got no reply; 2-3 sentences, reference the earlier note.\n"
           if followup_of else
           "Write the first email: subject under 8 words; body 90-140 words; greet by first name; 1 line on why this "
           "company (from COMPANY INFO only); 2 concrete facts from the candidate's work that fit them; mention the "
           "attached résumé; ask for a short chat about engineering roles; sign off with the candidate's name and "
           "LinkedIn/GitHub links from the facts.\n")
        + 'Return JSON: {"subject": "...", "body": "..."} (body is plain text with line breaks).')
    data = llm.ask_json(DRAFT_SYSTEM, prompt, max_tokens=1500)
    subject, body = str(data.get("subject") or "").strip(), str(data.get("body") or "").strip()
    allowed = _numbers(intelligence.fact_sheet()) | _numbers(json.dumps(company_info)) | _numbers(job_text) | {"1", "2", "15", "30"}
    invented = _numbers(body) - allowed
    if not subject or len(body) < 60 or invented or re.search(r"\[[^\]]+\]|\{[^}]+\}", body):
        raise llm.LLMError(f"Draft rejected by the fact check (numbers not in your facts: {sorted(invented)})"
                           if invented else "Draft was incomplete")
    return subject[:150], body


def _attachment(contact, job):
    if job and job.get("resume_path") and Path(job["resume_path"]).exists():
        return job["resume_path"]
    from .forms import resume_target

    pseudo = job or {"id": f"outreach:{contact['company']}", "title": "Software Engineer", "company": contact["company"],
                     "description": f"{contact.get('one_liner') or ''}"}
    target = resume_target({**pseudo, "company": contact["company"]})
    tailor.build(pseudo, target)
    return str(target)


def draft(contact_id, job_id=None, followup_of=None):
    contact = get_contact(contact_id)
    if not contact:
        raise ValueError("contact not found")
    if not contact.get("email"):
        raise ValueError("No email address for this contact yet; add one first")
    if contact.get("status") == "do_not_contact":
        raise ValueError("This contact is marked do-not-contact")
    job = db.get(job_id) if job_id else _company_job(contact["company"])
    profile = load_profile()
    note = None
    if llm.configured():
        try:
            subject, body = _ai_draft(contact, job, profile, followup_of)
        except llm.LLMError as exc:
            note = f"AI draft unavailable ({str(exc)[:120]}); used the template"
            subject, body = _template(contact, job, profile)
    else:
        subject, body = _template(contact, job, profile)
    if followup_of:
        previous = get_email(followup_of)
        subject = f"Re: {previous['subject']}" if previous else subject
    signature = email_settings().get("signature")
    if signature and signature not in body:
        body = f"{body}\n\n{signature}"
    attachment = None if followup_of else _attachment(contact, job)
    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO emails (contact_id, job_id, to_addr, subject, body, attachment, status, created, followup_of) "
            "VALUES (?,?,?,?,?,?, 'draft', ?, ?)",
            (contact_id, (job or {}).get("id"), contact["email"], subject, body, attachment, _now(), followup_of))
        email_id = cursor.lastrowid
    update_contact(contact_id, status="drafted" if contact["status"] == "new" else contact["status"])
    return {"id": email_id, "note": note}


def get_email(email_id):
    with db.connect() as conn:
        row = conn.execute("SELECT e.*, c.company, c.name AS contact_name, c.title AS contact_title, c.email_confidence "
                           "FROM emails e JOIN contacts c ON c.id=e.contact_id WHERE e.id=?", (email_id,)).fetchone()
        return dict(row) if row else None


def list_emails(status=None, limit=300):
    sql = ("SELECT e.*, c.company, c.name AS contact_name, c.title AS contact_title, c.email_confidence "
           "FROM emails e JOIN contacts c ON c.id=e.contact_id")
    params = []
    if status:
        sql += " WHERE e.status=?"
        params.append(status)
    sql += " ORDER BY e.id DESC LIMIT ?"
    params.append(limit)
    with db.connect() as conn:
        return [dict(row) for row in conn.execute(sql, params)]


def update_draft(email_id, subject=None, body=None, to_addr=None):
    email = get_email(email_id)
    if not email or email["status"] != "draft":
        raise ValueError("Only drafts can be edited")
    with db.connect() as conn:
        conn.execute("UPDATE emails SET subject=COALESCE(?, subject), body=COALESCE(?, body), to_addr=COALESCE(?, to_addr) "
                     "WHERE id=?", (subject, body, to_addr, email_id))


def discard(email_id):
    with db.connect() as conn:
        conn.execute("UPDATE emails SET status='discarded' WHERE id=? AND status IN ('draft','failed')", (email_id,))


# ---- sending (only on explicit approval) -------------------------------------------------------------------------
def _sent_since(since_iso):
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM emails WHERE sent_at >= ?", (since_iso,)).fetchone()[0]


def _last_sent():
    with db.connect() as conn:
        row = conn.execute("SELECT MAX(sent_at) FROM emails").fetchone()
        return row[0]


def sending_limits():
    cfg = email_settings()
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    sent = _sent_since(day_ago)
    last = _last_sent()
    wait = 0
    if last:
        elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds()
        wait = max(0, int(cfg["min_gap_seconds"] - elapsed))
    return {"sent_24h": sent, "daily_cap": cfg["daily_cap"], "wait_seconds": wait}


def _smtp(cfg):
    password = vault.get_secret(SECRET)
    if not cfg.get("address") or not password:
        raise ValueError("Set your Gmail address and App Password in Settings first")
    context = ssl.create_default_context()
    if int(cfg["smtp_port"]) == 465:
        server = smtplib.SMTP_SSL(cfg["smtp_host"], 465, context=context, timeout=30)
    else:
        server = smtplib.SMTP(cfg["smtp_host"], int(cfg["smtp_port"]), timeout=30)
        server.starttls(context=context)
    server.login(cfg["address"], password)
    return server


def send(email_id):
    """Send ONE approved draft. Called only from the dashboard's per-email 'Approve & send' action."""
    email = get_email(email_id)
    if not email or email["status"] != "draft":
        raise ValueError("Only drafts can be sent")
    limits = sending_limits()
    if limits["sent_24h"] >= limits["daily_cap"]:
        raise ValueError(f"Daily cap reached ({limits['daily_cap']} emails / 24 h). Try later or raise it in Settings.")
    if limits["wait_seconds"]:
        raise ValueError(f"Spacing emails out to protect your sender reputation: wait {limits['wait_seconds']} s.")
    cfg = email_settings()
    profile = load_profile()
    message = EmailMessage()
    message["From"] = formataddr((cfg.get("from_name") or profile.get("full_name") or "", cfg["address"]))
    message["To"] = email["to_addr"]
    message["Subject"] = email["subject"]
    message["Message-ID"] = make_msgid(domain=cfg["address"].split("@")[-1])
    if email.get("followup_of"):
        previous = get_email(email["followup_of"])
        if previous and previous.get("message_id"):
            message["In-Reply-To"] = previous["message_id"]
            message["References"] = previous["message_id"]
    message.set_content(email["body"])
    if email.get("attachment") and Path(email["attachment"]).exists():
        message.add_attachment(Path(email["attachment"]).read_bytes(), maintype="application", subtype="pdf",
                               filename=Path(email["attachment"]).name)
    with db.connect() as conn:
        conn.execute("UPDATE emails SET status='sending', approved_at=? WHERE id=?", (_now(), email_id))
    try:
        with _smtp(cfg) as server:
            server.send_message(message)
    except Exception as exc:
        with db.connect() as conn:
            conn.execute("UPDATE emails SET status='failed', error=? WHERE id=?", (f"{type(exc).__name__}: {str(exc)[:300]}", email_id))
        raise
    with db.connect() as conn:
        conn.execute("UPDATE emails SET status='sent', sent_at=?, message_id=?, error=NULL WHERE id=?",
                     (_now(), message["Message-ID"], email_id))
    update_contact(email["contact_id"], status="emailed")
    db.log(None, "info", f"Email sent to {email['contact_name'] or email['to_addr']} at {email['company']}")
    return get_email(email_id)


def test_connection():
    cfg = email_settings()
    with _smtp(cfg):
        pass
    imap = imaplib.IMAP4_SSL(cfg["imap_host"], 993, ssl_context=ssl.create_default_context(), timeout=30)
    imap.login(cfg["address"], vault.get_secret(SECRET))
    imap.logout()
    return {"smtp": "ok", "imap": "ok", "address": cfg["address"]}


def check_replies():
    """Mark sent emails as replied (a message from that address since sending) or bounced (mailer-daemon)."""
    cfg = email_settings()
    if not email_ready():
        return {"checked": 0, "replied": 0, "bounced": 0, "skipped": "email not configured"}
    sent = list_emails("sent")
    if not sent:
        return {"checked": 0, "replied": 0, "bounced": 0}
    imap = imaplib.IMAP4_SSL(cfg["imap_host"], 993, ssl_context=ssl.create_default_context(), timeout=30)
    replied = bounced = 0
    try:
        imap.login(cfg["address"], vault.get_secret(SECRET))
        imap.select("INBOX", readonly=True)
        for email in sent:
            since = datetime.fromisoformat(email["sent_at"]).strftime("%d-%b-%Y")
            status, data = imap.search(None, "FROM", f'"{email["to_addr"]}"', "SINCE", since)
            if status == "OK" and data and data[0].split():
                with db.connect() as conn:
                    conn.execute("UPDATE emails SET status='replied', replied_at=? WHERE id=?", (_now(), email["id"]))
                update_contact(email["contact_id"], status="replied")
                replied += 1
                continue
            status, data = imap.search(None, "FROM", '"mailer-daemon"', "SINCE", since, "TEXT", f'"{email["to_addr"]}"')
            if status == "OK" and data and data[0].split():
                with db.connect() as conn:
                    conn.execute("UPDATE emails SET status='failed', error='Bounced (address not found)' WHERE id=?", (email["id"],))
                bounced += 1
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    return {"checked": len(sent), "replied": replied, "bounced": bounced}


def status():
    return {"discovery": dict(DISCOVERY), "email_ready": email_ready(), "address": email_settings().get("address"),
            "limits": sending_limits(), "ai": llm.configured()}

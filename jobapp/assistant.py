"""Job-search assistant: answers questions about the dashboard's jobs, agent, interview experiences and outreach.

With an AI provider it uses tool calls over live data; without one it falls back to simple intent rules. It never
performs actions by itself: state-changing steps come back as proposals the user confirms in the UI.
"""
import json
import re

from . import db, intelligence, llm, outreach
from .config import load_settings

SESSION = "default"
MAX_STEPS = 6
SYSTEM = """You are Lazy Apply's assistant, helping {name} (software engineer, {years} years of experience, based in
{location}) with an SDE-1 / 0-2-years job search. Ground every claim about jobs, statuses, experiences or contacts in
tool results; say so when something isn't in the data. Use the candidate facts below for advice and never invent
experience. Be concise and practical: bullets, short paragraphs, concrete next steps.

Reference jobs as [Company - Title](job:JOB_ID) and interview experiences as [title](exp:EXP_ID) so the user can open
them. You cannot change anything yourself: to queue/skip jobs, start/stop the agent, change its mode, draft an email or
refresh data, call propose_action; the user confirms it with a button.

How the dashboard works (for how-to questions):
- Jobs: scanned from company career sites and aggregators every few minutes; each gets a 0-100 match score from the
  user's verified résumé. Statuses: New, Not applied, Queued, Tailoring, Applying, Needs you, Login needed, Blocked,
  Error, Submitted, Skipped.
- Agent: Manual (only jobs the user queues), Continuous (also picks strong matches until stopped), Autopilot
  (batches with a cooldown). One tab per attempt, always closed afterwards. "Needs you" jobs list the questions it
  couldn't answer; answers typed in the job panel go to the answer bank and the job is retried.
- Interview prep: interview experiences from LeetCode and Reddit, filterable by company and level (SDE1/2/3).
- Outreach: finds startup founders, drafts emails grounded in the résumé, sends only after per-email approval.
- Referrals (LinkedIn): for a job, finds people at the company (Thapar/BITS alumni and ex-Amadeus first, then
  engineers, managers, one recruiter); the user picks whom to invite; when someone accepts, a referral message in the
  user's template is drafted and sent only after the user approves it. Daily caps, active hours and human pacing apply.
  The agent can also apply through LinkedIn Easy Apply (daily cap) when LinkedIn is signed in via Accounts.
- CTC: pay stated in a posting is shown in lakhs per annum (LPA); most postings don't state it. The Jobs filter
  "CTC ≥ N LPA" hides only jobs whose stated pay is below N (undisclosed pay stays), and the agent skips jobs whose
  stated pay is below the "min CTC" setting.
- Settings: AI provider key, Gmail App Password, application profile (the email/phone used in forms), agent pacing.

CANDIDATE FACTS:
{facts}
"""

TOOLS = [
    {"name": "dashboard_summary", "description": "Counts of jobs by status/source, today's activity, agent state.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "search_jobs", "description": "Search jobs on the dashboard. Returns compact rows sorted by match score.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Words to match in company, title, location or skills"},
         "status": {"type": "string", "description": "Optional status filter, e.g. new, seen, queued, needs_manual, submitted"},
         "source": {"type": "string", "description": "Optional source, e.g. linkedin, naukri, greenhouse, workday"},
         "min_score": {"type": "number"},
         "min_ctc": {"type": "number", "description": "Hide jobs whose STATED pay is below this many LPA (undisclosed pay is kept)"},
         "stated_ctc_only": {"type": "boolean", "description": "Only jobs that state their pay"},
         "limit": {"type": "integer"}}}},
    {"name": "get_job", "description": "Full details of one job: description excerpt, match reasons, status timeline.",
     "parameters": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]}},
    {"name": "needs_attention", "description": "Jobs waiting for the user (questions to answer, sign-ins, CAPTCHAs, errors).",
     "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
    {"name": "agent_status", "description": "Agent mode, queue, cooldown, what it is doing now.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "search_experiences", "description": "Interview experiences (LeetCode/Reddit) filtered by company, level and text.",
     "parameters": {"type": "object", "properties": {
         "company": {"type": "string"}, "level": {"type": "string", "description": "SDE1, SDE2, SDE3, Intern, New grad"},
         "query": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "get_experience", "description": "Full text of one interview experience.",
     "parameters": {"type": "object", "properties": {"experience_id": {"type": "string"}}, "required": ["experience_id"]}},
    {"name": "outreach_overview", "description": "Founder contacts and email drafts/sent/replied.",
     "parameters": {"type": "object", "properties": {"company": {"type": "string"}}}},
    {"name": "answer_bank", "description": "Saved answers to application questions (optionally filtered).",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}},
    {"name": "referrals_overview", "description": "LinkedIn referral outreach: limits used today, people found/invited/"
                                                  "connected/messaged/replied per company, messages waiting for approval.",
     "parameters": {"type": "object", "properties": {"company": {"type": "string"}}}},
    {"name": "propose_action", "description": "Propose an action for the user to confirm with a button.",
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["queue_jobs", "skip_jobs", "start_agent", "stop_agent", "set_mode",
                                                "draft_email", "find_founders", "scan_now", "refresh_experiences",
                                                "find_referrers"]},
         "job_ids": {"type": "array", "items": {"type": "string"}},
         "mode": {"type": "string", "enum": ["manual", "continuous", "autopilot"]},
         "contact_id": {"type": "integer"}, "company": {"type": "string"},
         "label": {"type": "string", "description": "Short button text describing the action"}},
         "required": ["action", "label"]}},
]


def _openai_tools():
    return [{"type": "function", "function": tool} for tool in TOOLS]


def _compact(job):
    reasons = {}
    try:
        reasons = json.loads(job.get("match_reasons") or "{}")
    except ValueError:
        pass
    return {"id": job["id"], "company": job["company"], "title": job["title"], "location": (job.get("location") or "")[:60],
            "status": job["status"], "score": job.get("match_score"), "source": job["source"], "ats": job.get("ats"),
            "matched": reasons.get("matched", [])[:6], "missing": reasons.get("missing", [])[:4],
            "ctc_lpa": [job.get("ctc_min"), job.get("ctc_max")] if job.get("ctc_min") or job.get("ctc_max") else None,
            "detail": (job.get("status_detail") or "")[:160]}


# ---- tools ---------------------------------------------------------------------------------------------------------
def tool_dashboard_summary(agent=None, **_):
    jobs = db.list_jobs()
    by_status, by_source = {}, {}
    for job in jobs:
        by_status[job["status"]] = by_status.get(job["status"], 0) + 1
        by_source[job["source"]] = by_source.get(job["source"], 0) + 1
    from datetime import datetime, timedelta, timezone
    day = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    return {"total_jobs": len(jobs), "by_status": by_status, "by_source": by_source,
            "last_24h": db.counts_since(day), "agent": agent.state() if agent else None,
            "strong_matches_unapplied": sum(1 for j in jobs if j["status"] in ("new", "seen") and (j.get("match_score") or 0) >= 75)}


def tool_search_jobs(query="", status=None, source=None, min_score=None, limit=10, min_ctc=None, stated_ctc_only=False, **_):
    words = [w for w in re.findall(r"[a-z0-9+#.]+", (query or "").lower()) if len(w) > 1]
    rows = []
    for job in db.list_jobs():
        if status and job["status"] != status:
            continue
        if source and job["source"] != source:
            continue
        if min_score is not None and (job.get("match_score") or 0) < float(min_score):
            continue
        stated = job.get("ctc_max") if job.get("ctc_max") is not None else job.get("ctc_min")
        if (stated_ctc_only and stated is None) or (min_ctc and stated is not None and stated < float(min_ctc)):
            continue
        haystack = f"{job['company']} {job['title']} {job.get('location') or ''} {job.get('match_reasons') or ''}".lower()
        hits = sum(1 for w in words if w in haystack)
        if words and not hits:
            continue
        rows.append((hits, job.get("match_score") or 0, job))
    rows.sort(key=lambda r: (-r[0], -r[1]))
    return {"count": len(rows), "jobs": [_compact(r[2]) for r in rows[:max(1, min(int(limit or 10), 25))]]}


def tool_get_job(job_id, **_):
    job = db.get(job_id)
    if not job:
        return {"error": "job not found"}
    out = _compact(job)
    out.update({"url": job["url"], "posted_at": job.get("posted_at"), "exp_min": job.get("exp_min"),
                "description": (job.get("description") or "")[:2500], "needs": db.needs_of(job),
                "timeline": [f"{e['ts'][:16]} {e['message'][:140]}" for e in db.events(job_id, 12)]})
    try:
        from . import experiences
        found = experiences.for_company(job["company"], limit=5)
        items = found.get("items", []) if isinstance(found, dict) else found
        out["interview_experiences"] = [{k: x.get(k) for k in ("id", "title", "level", "outcome", "source", "summary")}
                                        for x in items]
    except Exception:
        pass
    return out


def tool_needs_attention(limit=15, **_):
    rows = [j for j in db.list_jobs() if j["status"] in ("needs_manual", "login_required", "blocked", "failed")]
    rows.sort(key=lambda j: -(j.get("match_score") or 0))
    return {"count": len(rows), "jobs": [{**_compact(j), "questions": db.needs_of(j)[:6]} for j in rows[:int(limit or 15)]]}


def tool_agent_status(agent=None, **_):
    return agent.state() if agent else {"error": "agent not running"}


def tool_search_experiences(company=None, level=None, query=None, limit=8, **_):
    try:
        from . import experiences
    except ImportError:
        return {"error": "interview experiences are not available"}
    result = experiences.query(company=company or None, level=level or None, q=query or None, limit=int(limit or 8))
    return {"total": result["total"], "items": [{k: item.get(k) for k in ("id", "title", "company", "level", "role", "outcome",
                                                                         "posted_at", "source", "summary", "url")}
                                                for item in result["items"]]}


def tool_get_experience(experience_id, **_):
    from . import experiences
    item = experiences.get(experience_id)
    if not item:
        return {"error": "not found"}
    item["content"] = (item.get("content") or "")[:6000]
    return item


def tool_outreach_overview(company=None, **_):
    contacts = outreach.list_contacts(q=company, limit=40)
    emails = outreach.list_emails(limit=40)
    if company:
        emails = [e for e in emails if company.lower() in (e["company"] or "").lower()]
    return {"contacts": [{k: c.get(k) for k in ("id", "company", "name", "title", "email", "email_confidence", "status",
                                                 "email_status")} for c in contacts[:25]],
            "emails": [{k: e.get(k) for k in ("id", "company", "contact_name", "subject", "status", "sent_at", "replied_at")}
                       for e in emails[:25]],
            "status": outreach.status()}


def tool_answer_bank(query=None, **_):
    rows = db.answers_list()
    if query:
        rows = [r for r in rows if query.lower() in (r["question"] + " " + r["answer"]).lower()]
    return {"answers": [{"question": r["question"], "answer": r["answer"][:300], "source": r["source"]} for r in rows[:30]]}


def tool_referrals_overview(company=None, **_):
    from . import linkedin

    data = linkedin.overview()
    people = [p for p in data["people"] if not company or company.lower() in (p.get("company") or "").lower()]
    by_company = {}
    for p in people:
        entry = by_company.setdefault(p.get("company") or "?", {})
        entry[p["status"]] = entry.get(p["status"], 0) + 1
    waiting = [{"person": m["name"], "company": m.get("company"), "job": m.get("job_title"), "kind": m["kind"],
                "status": m["status"]} for m in data["messages"] if m["status"] in ("draft", "approved", "failed")]
    replies = [{"person": p["name"], "company": p.get("company"), "reply": (p.get("reply_snippet") or "")[:200],
                "job_id": p.get("job_id")} for p in people if p["status"] in ("replied", "referred")]
    status = data["status"]
    return {"enabled": status["enabled"], "signed_in": status["signed_in"], "usage_today": status["usage"],
            "people_by_company": by_company, "messages_waiting": waiting[:20], "replies": replies[:20],
            "searches": [{"company": c["company"], "job_id": c["job_id"], "status": c["status"], "found": c["found"],
                          "note": c.get("error")} for c in data["campaigns"][:20]]}


TOOL_FUNCS = {"dashboard_summary": tool_dashboard_summary, "search_jobs": tool_search_jobs, "get_job": tool_get_job,
              "needs_attention": tool_needs_attention, "agent_status": tool_agent_status,
              "search_experiences": tool_search_experiences, "get_experience": tool_get_experience,
              "outreach_overview": tool_outreach_overview, "answer_bank": tool_answer_bank,
              "referrals_overview": tool_referrals_overview}


# ---- conversation --------------------------------------------------------------------------------------------------
def history(limit=40):
    with db.connect() as conn:
        rows = conn.execute("SELECT role, content, meta, ts FROM chat_messages WHERE session=? ORDER BY id DESC LIMIT ?",
                            (SESSION, limit)).fetchall()
    out = []
    for row in reversed(rows):
        meta = json.loads(row["meta"]) if row["meta"] else {}
        out.append({"role": row["role"], "content": row["content"], "actions": meta.get("actions", []), "ts": row["ts"]})
    return out


def clear():
    with db.connect() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session=?", (SESSION,))


def _store(role, content, actions=None):
    with db.connect() as conn:
        conn.execute("INSERT INTO chat_messages (session, role, content, meta, ts) VALUES (?,?,?,?,?)",
                     (SESSION, role, content, json.dumps({"actions": actions or []}), db.now()))


def ask(message, agent=None):
    message = (message or "").strip()[:4000]
    if not message:
        raise ValueError("empty message")
    prior = history(12)
    _store("user", message)
    if llm.configured():
        try:
            reply, actions = _ask_llm(message, prior, agent)
        except llm.LLMError as exc:
            reply, actions = _fallback(message, agent)
            reply = f"_AI is unavailable right now ({str(exc)[:120]}), so here's a basic answer._\n\n{reply}"
    else:
        reply, actions = _fallback(message, agent)
        reply += "\n\n_Tip: add an AI provider key in Settings for full answers._"
    _store("assistant", reply, actions)
    return {"reply": reply, "actions": actions}


def _ask_llm(message, prior, agent):
    from .config import load_profile
    profile = load_profile()
    system = SYSTEM.format(name=profile.get("full_name", "the candidate"), years=profile.get("years_experience", "?"),
                           location=profile.get("location", "India"), facts=intelligence.fact_sheet(max_bullets=25))
    messages = [{"role": "system", "content": system}]
    messages += [{"role": m["role"], "content": m["content"]} for m in prior if m["role"] in ("user", "assistant")]
    messages.append({"role": "user", "content": message})
    actions = []
    for _ in range(MAX_STEPS):
        reply = llm.chat(messages, tools=_openai_tools(), max_tokens=2000)
        calls = reply.get("tool_calls") or []
        if not calls:
            return (reply.get("content") or "").strip() or "I couldn't find an answer to that.", actions
        messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
        for call in calls:
            name = call.get("function", {}).get("name")
            try:
                args = json.loads(call.get("function", {}).get("arguments") or "{}")
            except ValueError:
                args = {}
            if name == "propose_action":
                actions.append({k: v for k, v in args.items() if v not in (None, "", [])})
                result = {"ok": True, "note": "Shown to the user as a button; not executed yet."}
            elif name in TOOL_FUNCS:
                try:
                    result = TOOL_FUNCS[name](agent=agent, **args)
                except Exception as exc:
                    result = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
            else:
                result = {"error": f"unknown tool {name}"}
            messages.append({"role": "tool", "tool_call_id": call.get("id") or name,
                             "content": json.dumps(result, ensure_ascii=False, default=str)[:12000]})
    return "I gathered a lot of information but ran out of steps; try a narrower question.", actions


def _fallback(message, agent):
    text = message.lower()
    if re.search(r"referr|linkedin|invit", text):
        r = tool_referrals_overview()
        counts = {}
        for statuses in r["people_by_company"].values():
            for key, value in statuses.items():
                counts[key] = counts.get(key, 0) + value
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])) or "no one yet"
        return (f"**LinkedIn referrals** ({'on' if r['enabled'] else 'paused'}): {summary}. "
                f"{len(r['messages_waiting'])} message(s) wait for your approval and {len(r['replies'])} person(s) replied. "
                "Open the Referrals tab to invite people and approve messages."), []
    if re.search(r"how many|summary|overview|stats|status of|dashboard", text):
        s = tool_dashboard_summary(agent=agent)
        top = ", ".join(f"{k}: {v}" for k, v in sorted(s["by_status"].items(), key=lambda kv: -kv[1]))
        return (f"**{s['total_jobs']} jobs** on the dashboard ({top}).\n\n"
                f"Last 24 h: {s['last_24h']['discovered']} discovered, {s['last_24h']['submitted']} submitted. "
                f"{s['strong_matches_unapplied']} strong matches (score ≥ 75) are not applied yet."), []
    if re.search(r"need|attention|stuck|answer|blocked|login", text):
        rows = tool_needs_attention(limit=8)
        lines = [f"- [{j['company']} - {j['title']}](job:{j['id']}) ({j['status']}): {j['detail'][:90]}" for j in rows["jobs"]]
        return f"**{rows['count']} jobs need you.**\n" + "\n".join(lines), []
    if re.search(r"interview|experience|asked|rounds", text):
        company = next((w for w in re.findall(r"[A-Z][a-zA-Z]+", message) if w.lower() not in ("sde", "how", "what", "interview")), None)
        level = next((lvl for lvl in ("SDE1", "SDE2", "SDE3") if lvl.lower() in text.replace(" ", "").replace("-", "")), None)
        result = tool_search_experiences(company=company, level=level, limit=6)
        if "error" in result:
            return result["error"], []
        lines = [f"- [{i['title']}](exp:{i['id']}) ({i['company'] or '?'}, {i['level']})" for i in result["items"]]
        return f"**{result['total']} interview experiences** found.\n" + "\n".join(lines), []
    if re.search(r"agent|autopilot|queue|applying", text):
        s = agent.state() if agent else {}
        return (f"Agent: **{s.get('headline')}** ({s.get('mode')} mode), {s.get('queue', {}).get('total', 0)} queued. "
                f"{s.get('idle_reason') or ''}"), []
    result = tool_search_jobs(query=message, limit=8)
    lines = [f"- [{j['company']} - {j['title']}](job:{j['id']}) score {j['score']}, {j['status']}" for j in result["jobs"]]
    return (f"Found **{result['count']} matching jobs**:\n" + "\n".join(lines)) if lines else "No jobs matched that.", []

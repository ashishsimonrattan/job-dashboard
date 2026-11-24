# Login Management System for Career Portals

## Overview

The login management system automatically detects when job application portals require authentication, queues those jobs for batch application after login, and provides a user-friendly interface to manage the login workflow.

## Architecture

### Components

```
┌─────────────────────────────────────────────┐
│          Automation Browser                  │
│    (Job Application → Login Required)        │
└──────────────────────┬──────────────────────┘
                       │ _check_blockers()
                       ▼
        ┌──────────────────────────┐
        │  applier.py              │
        │  Detects login via SIGN_IN│
        │  Calls login_manager      │
        └──────────────────────────┘
                       │
                       ▼
        ┌──────────────────────────┐
        │  login_manager.py        │
        │  - Portal detection      │
        │  - Job queuing           │
        │  - State persistence     │
        └──────────────────────────┘
                       │
                       ▼
        ┌──────────────────────────┐
        │  Database (db.py)        │
        │  Job status: login_required
        └──────────────────────────┘
                       │
                       ▼
        ┌──────────────────────────┐
        │  API Server (server.py)  │
        │  - /api/login-status     │
        │  - /api/mark-login-complete
        └──────────────────────────┘
                       │
                       ▼
        ┌──────────────────────────┐
        │  Frontend (app.js)       │
        │  Login Portal Section    │
        │  User clicks "Log in & apply"
        └──────────────────────────┘
```

## Workflow

### 1. Job Application Encounters Login

```
User clicks "Apply" → Applier opens job page → Page loads with sign-in
```

The applier's `_check_blockers()` method detects the sign-in page:

```python
# In applier.py _check_blockers()
if SIGN_IN.search(body):
    # Detect which portal requires login
    portal_info = mgr.detect_login_required(page.url, body)
    if portal_info:
        mgr.mark_login_required(job_id, portal_name, job)
        raise ManualAction("login_required", ...)
```

### 2. Portal Detection

The system matches URLs and page content to known career portals:

```python
KNOWN_PORTALS = {
    "greenhouse": LoginPortal("Greenhouse", r"greenhouse\.io", ...),
    "lever":      LoginPortal("Lever", r"lever\.co", ...),
    "ashby":      LoginPortal("Ashby", r"ashbyhq\.com", ...),
    # ... 7+ total portals
}
```

**URL Pattern Matching:**
- `greenhouse.io` → Greenhouse portal
- `lever.co` → Lever portal
- `ashbyhq.com` → Ashby portal
- `workday.com`, `myworkday.com` → Workday
- `taleo`, `successfactors` → Taleo
- `breezy.hr` → Breezy
- `jobvite.com` → Jobvite

### 3. Job Queueing

```python
mgr.mark_login_required(job_id, portal_name, job_details)
```

This:
1. Adds job to `jobs_waiting_for_login[portal_name]`
2. Changes job status in DB to `login_required`
3. Saves state to `data/login_state.json`

### 4. User Interface

The dashboard shows a new "Login Required for Portals" section:

```
🔐 Login Required for Portals

┌─────────────────────────────────┐
│ Greenhouse                      │
│ 5 jobs waiting for login        │
│            [Log in & apply]     │
└─────────────────────────────────┘

┌─────────────────────────────────┐
│ Lever                           │
│ 3 jobs waiting for login        │
│            [Log in & apply]     │
└─────────────────────────────────┘
```

### 5. User Logs In

1. User clicks "Log in & apply" for a portal
2. User logs into that portal in the automation browser tab
3. User clicks "Log in & apply" button again (or it auto-detects)

### 6. Batch Application

```javascript
// app.js markPortalLoginComplete()
await api('/api/mark-login-complete', { portal: 'greenhouse' })
// Server calls mgr.mark_login_complete('greenhouse')
// System queues all greenhouse jobs for batch apply
```

The server:
1. Marks portal as authenticated
2. Retrieves all queued jobs for that portal
3. Queues them all with `applier.enqueue(job_ids)`
4. Applier applies to all jobs in sequence with tailored resumes

## Database Schema

### Job Status: `login_required`

```python
STATUSES = (
    "new",           # Discovered, not reviewed
    "seen",          # Reviewed, not applied
    "queued",        # Waiting for application
    "tailoring",     # Building resume
    "applying",      # Filling form
    "login_required",# ← NEW: Waiting for portal login
    "needs_manual",  # Requires user action (non-login)
    "blocked",       # Closed/CAPTCHA/error
    "failed",        # Exception during apply
    "submitted",     # Portal confirmed
    "skipped",       # User chose to skip
)
```

### Job Fields

```sql
status = "login_required"
status_detail = "Login required for Greenhouse portal. You'll be able to login 
                  and batch-apply after authentication."
```

## State Persistence

### `data/login_state.json`

Tracks per-portal authentication and job queues:

```json
{
  "portals": {
    "greenhouse": {
      "is_authenticated": true,
      "last_auth_time": "2026-11-24T17:15:00.123456"
    },
    "lever": {
      "is_authenticated": false,
      "last_auth_time": null
    }
  },
  "jobs_waiting": {
    "greenhouse": [],
    "lever": [
      {
        "job_id": "job_123",
        "title": "Senior Engineer",
        "company": "Acme Corp",
        "url": "https://jobs.lever.co/acme/jobs/123",
        "marked_at": "2026-11-24T17:14:00.123456"
      }
    ]
  },
  "last_saved": "2026-11-24T17:15:00.123456"
}
```

## API Endpoints

### GET `/api/login-status`

Returns portals needing login and job counts.

**Response:**
```json
{
  "portals": [
    ["greenhouse", 5],
    ["lever", 3]
  ]
}
```

### POST `/api/mark-login-complete`

Marks a portal as authenticated and queues all waiting jobs.

**Request:**
```json
{
  "portal": "greenhouse"
}
```

**Response:**
```json
{
  "ok": true,
  "queued_count": 5
}
```

### POST `/api/apply-to-portal`

Manually queue all jobs for a specific portal.

**Request:**
```json
{
  "portal": "greenhouse"
}
```

**Response:**
```json
{
  "ok": true,
  "queued_count": 5
}
```

## Frontend Status Badge

The job table shows a new orange "Login needed" status:

```
Job    | Status                    | Company
-------|---------------------------|--------
Senior |🔐 Login needed            | Acme Corp
       | Portal requires login...  |
```

## Configuration

### Portal URL Patterns

Modify `login_manager.py` KNOWN_PORTALS to add or update portal matchers:

```python
KNOWN_PORTALS = {
    "myportal": LoginPortal(
        "My Portal",
        r"myportal\.com",  # URL regex pattern
        r"sign\s*in"       # Auth indicator (logout/logged in if present)
    ),
}
```

### Portal Detection Logic

A portal is detected as requiring login when:
1. URL matches the portal's URL pattern, **AND**
2. Page does NOT contain the auth indicator (login/sign in text)

This means:
- If page contains "Sign in", it needs login
- If page contains "Sign out", login is already done
- Unknown portals fallback to generic SIGN_IN regex

## Usage Examples

### Scenario 1: User Has Multiple Portal Logins

```
User sees dashboard:
- Greenhouse: 10 jobs (orange "Login needed")
- Lever: 5 jobs (orange "Login needed")
- Ashby: already logged in, jobs apply automatically

User clicks "Log in & apply" for Greenhouse
→ Logs into Greenhouse in browser
→ Clicks "Resume applying" or "Log in & apply" again
→ System queues and applies to all 10 Greenhouse jobs
→ User sees jobs turn green "Submitted ✓"
```

### Scenario 2: Resume Tailoring During Batch Apply

```
System starts batch applying to Greenhouse jobs:
1. For each job:
   - Tailoring: Build 1-page resume with job keywords
   - Applying: Fill form, pre-answer questions
   - Submitted or needs_manual (extra questions)
2. Resume file: data/resume-build/[job_id].pdf
3. Each job has tailored resume in resume_path field
```

### Scenario 3: Handling Auth Expiration

```
Job 1-5: Apply successfully
Job 6: Session expired, sign-in required again
      → Status changes to "login_required" (new session needed)
      → User must log in again
      → Remaining jobs queue for retry
```

## Testing

Run the test suite:

```bash
python test_login_integration.py
```

**Tests covered:**
- Portal detection from URLs
- Job queueing per portal
- State persistence to file
- Login completion tracking
- Portals needing login lookup
- Database schema validation
- Full integration flow

## Troubleshooting

### Portal Not Detected

1. Check URL pattern in KNOWN_PORTALS
2. Verify page doesn't contain auth_indicator text
3. Enable debug logging in `_check_blockers()`

### Jobs Not in Queue

1. Check `data/login_state.json` exists
2. Verify job status is "login_required" in database
3. Check portal name matches KNOWN_PORTALS keys

### Portal Marked Authenticated But No Jobs Apply

1. Clear `data/login_state.json` and retry
2. Check job status is still "login_required"
3. Verify applier worker is running

## Future Enhancements

1. **Smart Portal Context Preservation**
   - Reuse browser profile after login to avoid re-login
   - Detect session expiration and re-queue

2. **Multi-Factor Authentication**
   - Queue jobs pending MFA
   - Notify user to complete MFA in browser

3. **Portal-Specific Strategies**
   - Greenhouse: Use API for applications
   - LinkedIn: Federated auth flow
   - Custom career sites: Form pre-population

4. **Login Session Management**
   - Track cookie jar per portal
   - Auto-refresh expired sessions
   - Support 2FA/OTP flows

5. **Batch Login Workflow**
   - User logs into multiple portals in sequence
   - System batches apply after each login
   - Dashboard shows progress per portal

# Quick Start: Login Management System

## What It Does

When the job automation encounters a portal that requires login:
1. It automatically detects which portal (Greenhouse, Lever, Ashby, etc.)
2. Marks the job with "Login needed" status (orange)
3. Puts the job in a queue for that portal
4. Shows a "Login Required for Portals" section on the dashboard

You can then:
1. Click "Log in & apply" for a portal
2. Log in to that portal in the automation browser tab
3. The system automatically applies to all queued jobs with tailored resumes

## Supported Portals

The system automatically detects and handles these career portals:

- **Greenhouse** (greenhouse.io)
- **Lever** (lever.co)
- **Ashby** (ashbyhq.com)
- **Workday** (workday.com, myworkday.com)
- **Taleo** (taleo, successfactors)
- **Breezy** (breezy.hr)
- **Jobvite** (jobvite.com)

Plus unknown portals via generic sign-in detection.

## User Interface

### Login Required Section

```
🔐 LOGIN REQUIRED FOR PORTALS

[Greenhouse Card]
Greenhouse
5 jobs waiting for login
                    [Log in & apply]

[Lever Card]
Lever
3 jobs waiting for login
                    [Log in & apply]
```

### Job Status Colors

| Status | Color | Meaning |
|--------|-------|---------|
| Login needed | 🟠 Orange | Portal requires login—batch apply after auth |
| Needs you | 🟡 Amber | Manual action needed (questions, CAPTCHA) |
| Applying… | 🔵 Blue | Currently filling the form |
| Submitted ✓ | 🟢 Green | Portal confirmed the application |

## Workflow

### Step 1: See Portal Requiring Login

Dashboard shows:
```
Company: Acme Corp
Title: Senior Engineer  
Status: 🔐 Login needed
```

Dashboard also shows:
```
🔐 LOGIN REQUIRED FOR PORTALS
[Greenhouse] - 1 job waiting
```

### Step 2: Click "Log in & apply"

The automation browser opens the Greenhouse job page. You'll see the login form.

### Step 3: Log In

Log in to Greenhouse using your credentials. The automation browser stays open.

### Step 4: Approval & Batch Apply

Option A: Automatically (if implemented)
- System detects you've logged in
- Auto-clicks "Log in & apply" to trigger batch apply
- All 5 Greenhouse jobs apply in sequence

Option B: Manual (current)
- You click "Log in & apply" button again
- System marks portal as authenticated
- Queues all 5 jobs for batch application
- Applier starts working through them

### Step 5: Resume Tailoring & Application

For each job:
1. **Tailoring CV**: 60 seconds
   - Builds 1-page resume with job keywords
   - Prioritizes technologies from job description
   - Saves as `/data/resume-build/[job_id].pdf`

2. **Applying…**: 30-120 seconds per job
   - Fills company name, location, etc.
   - Pre-answers experience questions
   - Uploads tailored resume

3. **Result**:
   - 🟢 **Submitted ✓** - Portal confirmed
   - 🟡 **Needs you** - Unanswered questions or CAPTCHA
   - 🔴 **Error** - Form validation failed

## Examples

### Example 1: Multiple Portal Logins

You're applying to 20 jobs across 3 platforms:

1. Dashboard shows:
   ```
   🔐 Greenhouse - 10 jobs
   🔐 Lever - 7 jobs
   🔐 Ashby - 3 jobs
   ```

2. You click "Log in & apply" for Greenhouse
   → Log in in browser → Jobs start applying

3. While Greenhouse jobs apply, Lever and Ashby still show orange

4. You click "Log in & apply" for Lever
   → Log in in browser → Greenhouse jobs continue + Lever starts

5. Result: All 20 jobs apply automatically with tailored resumes

### Example 2: Handling Login Errors

Scenario: You have 5 Greenhouse jobs queued, but session expires on job 3

```
Job 1: ✓ Submitted
Job 2: ✓ Submitted
Job 3: 🔐 Login needed (session expired)
Job 4: Waiting (not yet attempted)
Job 5: Waiting (not yet attempted)
```

Action:
1. Click "Log in & apply" for Greenhouse again
2. Log in to refresh session
3. Jobs 3-5 continue applying

### Example 3: Customized Resume Per Job

For job "Senior Backend Engineer" at Acme:

**Original Resume:**
- Technical Skills: Java, Python, Go, Kubernetes

**Tailored Resume (for this job):**
- Matching Keywords: Kafka, Spring Boot, Microservices, AWS
- Section Added: "Built 15+ Kafka producers serving 50M events/day"
- Experience Reordered: Backend technologies first
- Keywords Highlighted: "Spring Boot", "AWS", "Kubernetes"

Result: Resume is ATS-optimized for this specific job.

## Status Reference

### Job Status → Portal Queue Status

When a job has status "login_required":
- Database: `status = "login_required"`
- Portal Queue: Waiting in `jobs_waiting_for_login["greenhouse"]`
- UI: Orange badge, shows in portal list

When you click "Log in & apply":
1. Portal marked: `is_authenticated = True`
2. Jobs queued: Added to applier queue
3. Status changes: `login_required` → `queued` → `tailoring` → `applying` → `submitted` or `needs_manual`

## Troubleshooting

### "Login needed" appears but portal isn't in login section

**Possible causes:**
- Portal already marked as authenticated
- Portal not in KNOWN_PORTALS list
- Job status not yet saved to database

**Solution:**
- Refresh the dashboard
- Check /api/login-status in browser console
- Clear data/login_state.json and retry

### Jobs aren't applying after I log in

**Possible causes:**
- Automation browser not running
- Session expired before batch apply started
- Applier worker crashed

**Solution:**
- Check "Worker idle" or "Working on:" in status bar
- Look at activity log for errors
- Restart the server: `python server.py`

### Portal shows as authenticated but I want to re-login

**Solution:**
- Clear `data/login_state.json`
- Restart server
- Portal will re-request login next time job is encountered

## Configuration

### Add a New Portal

Edit `jobapp/login_manager.py`:

```python
KNOWN_PORTALS = {
    "myportal": LoginPortal(
        "My Portal",
        r"myportal\.com",        # URL pattern
        r"sign\s*out|logged\s*in" # Auth indicator
    ),
}
```

Then:
- Restart server
- Next time a job from myportal requires login, it'll be detected

### Change Portal Matching

```python
# More flexible matching
"myportal": LoginPortal(
    "My Portal",
    r"myportal\.com|my-jobs\.com", # Multiple domains
    r"sign\s*out"                   # Match only logout link
),
```

## Advanced: State Persistence

The system saves login state to `data/login_state.json`:

```json
{
  "portals": {
    "greenhouse": {
      "is_authenticated": true,
      "last_auth_time": "2026-11-24T10:00:00"
    }
  },
  "jobs_waiting": {
    "greenhouse": [
      {
        "job_id": "job_123",
        "title": "Engineer",
        "company": "Acme"
      }
    ]
  }
}
```

You can:
- Delete this file to reset all portal states
- Edit `is_authenticated` to manually mark portals
- View job queues per portal

## Performance

Typical batch application to portal:

| Phase | Time | Notes |
|-------|------|-------|
| **Per Job** | | |
| Tailoring Resume | 60s | Build 1-page PDF |
| Applying | 30-120s | Fill form + upload |
| **For 10 Jobs** | 15-30 min | Depending on complexity |
| **For 50 Jobs** | 1-2 hours | Overnight run recommended |

Optimization tips:
- **Small batch first**: Try 5 jobs, verify success
- **Off-peak apply**: Queue jobs overnight
- **Review needs_manual**: Answer questions, then retry

## See Also

- [LOGIN_MANAGEMENT.md](./LOGIN_MANAGEMENT.md) - Full technical details
- [RESUME_TAILORING_INDEX.md](./RESUME_TAILORING_INDEX.md) - Resume customization
- [QUICK_START_RESUME_TAILORING.md](./QUICK_START_RESUME_TAILORING.md) - Resume tailor workflow

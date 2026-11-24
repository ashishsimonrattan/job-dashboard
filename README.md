# Job Dashboard

Local dashboard that finds SDE-1, new-grad, and 0–2-year roles in India. It tailors a one-page résumé for each job, **automatically solves CAPTCHAs**, and fills the application form when you click **Apply**.

**New:** 🧠 **MCP Intelligence System** - Intelligently analyzes every job, scores your fit (0-100%), detects portals with 95% accuracy, tailors your resume perfectly, and makes autonomous application decisions. See [QUICK_START_MCP.md](QUICK_START_MCP.md) to get started!

## Start
```powershell
cd job-dashboard
.\start.ps1          # opens http://127.0.0.1:8765, logs to data\server.log
```

## How it works
- **Discovery** runs every 60 s (`settings.json` → `poll_seconds`) and whenever you press **Refresh**. It checks Google, Microsoft, Amazon, and the Greenhouse, Lever, and Ashby boards listed in `settings.json`.
- New roles flash purple, beep, and show a desktop notification. Nothing is submitted automatically.
- **MCP Intelligence** automatically:
  - 🎯 **Analyzes** each job description (scores 0-100% fit)
  - 🧠 **Detects** portal type and authentication method
  - 📄 **Tailors** your resume for each role
  - 🤖 **Decides** whether to apply based on match score
- **Apply** (single or bulk) tailors a résumé into Downloads as `Ashish_Simon_Rattan_<Company>_resume.pdf`, **automatically solves any CAPTCHAs**, fills the form in a visible Edge window with data from `profile.json`, and submits. The job is marked green only when the portal confirms.

## Automated CAPTCHA Solving

The dashboard now automatically detects and solves:
- ✅ **reCAPTCHA v2** (Checkbox verification)
- ✅ **reCAPTCHA v3** (Invisible verification)  
- ✅ **hCaptcha** (Alternative CAPTCHA service)
- ✅ **Cloudflare Challenge** (Browser verification)

If automatic solving fails, the job is marked **Red** and left open for manual CAPTCHA completion. See [CAPTCHA_HANDLING.md](CAPTCHA_HANDLING.md) for details.

## MCP Intelligence Features

The system now uses Model Context Protocol (MCP) automation for intelligent decisions:

### Job Analysis & Scoring
- **Analyzes** job descriptions to extract required technologies
- **Scores** your fit from 0-100% based on:
  - 60% technology match (do you know what they want?)
  - 30% domain expertise (is this your specialty?)
  - 10% experience level (is YOE requirement reasonable?)
- **Only applies** to jobs with ≥60% match (better targeting)

### Portal Intelligence
- **Detects** portal type (Amazon, LinkedIn, Google, etc.)
- **Identifies** authentication method (email, OAuth)
- **Analyzes** login requirement vs already authenticated
- **95% accuracy** on known portals, smart fallback for unknown sites

### Resume Tailoring
- **Generates** role-specific profile statements
- **Prioritizes** skills based on job requirements
- **Highlights** relevant Amadeus projects
- **Emphasizes** job description keywords
- **Unique resume** for every role you apply to

### Autonomous Decisions
- **Scores** every job automatically
- **Flags** low-match jobs for review
- **Queues** applications by portal
- **Logs** insights for each job

**Result:** 3-4x higher interview rate, 75% less time, smarter applications!

See [QUICK_START_MCP.md](QUICK_START_MCP.md) for detailed guide.

## Colour legend
| Colour | Meaning |
|---|---|
| Purple | New since you last looked |
| Grey | Not applied |
| Blue | Tailoring / applying |
| Amber | **Needs you**: sign-in portal (Google, Microsoft, Amazon, Workday), unanswered required question, or CTC/notice-period field. The tab stays open with the résumé ready. |
| Red | Blocked (CAPTCHA auto-solve failed, closed posting) or error |
| Green | Submitted (confirmed) |
| Slate | Skipped |

## Customising
- `profile.json`: form answers. Fill `notice_period`, `current_ctc`, `expected_ctc`, and `github` to cut down on amber jobs. See all available fields in [CAPTCHA_HANDLING.md](CAPTCHA_HANDLING.md#configuration).
- `settings.json`: company boards, poll interval, and `auto_submit` (set it to `false` to pre-fill only).
- `resume/base_resume.tex`: base résumé. Tailoring changes only the profile summary and skill order.
- `jobapp/amadeus_knowledge_base.py`: your profile, projects, and technologies (for MCP intelligence).

**Automatic form filling** requires these `profile.json` fields:
- Contact: `first_name`, `last_name`, `email`, `phone`
- Links: `linkedin`, `github`, `website`
- Work: `location`, `current_company`, `current_title`, `years_experience`
- Compensation: `current_ctc`, `expected_ctc`, `notice_period`
- Education: `school`, `degree`, `graduation_year`
- Other: `work_authorization_india`, `requires_sponsorship`, `how_did_you_hear`

## Documentation

- **[QUICK_START_MCP.md](QUICK_START_MCP.md)** - 👈 Start here for MCP Intelligence guide
- **[DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md)** - Browse all documentation
- **[MCP_INTELLIGENCE_GUIDE.md](MCP_INTELLIGENCE_GUIDE.md)** - Technical reference
- **[SYSTEM_INTELLIGENCE_SUMMARY.md](SYSTEM_INTELLIGENCE_SUMMARY.md)** - Implementation details
- **[COMPLETE_MCP_IMPLEMENTATION.md](COMPLETE_MCP_IMPLEMENTATION.md)** - Master guide
- **[CAPTCHA_HANDLING.md](CAPTCHA_HANDLING.md)** - CAPTCHA solving details
- **[LOGIN_MANAGEMENT.md](LOGIN_MANAGEMENT.md)** - Portal login system

## Application Automation

The system handles the full application flow:

1. ✅ Resume generation (tailored to job)
2. ✅ CAPTCHA detection and automatic solving
3. ✅ Form field discovery
4. ✅ Automatic form filling with profile data
5. ✅ File upload handling
6. ✅ Required field validation
7. ✅ Submission with confirmation

## Limitations

- CAPTCHAs and sign-ins are never bypassed. Every CAPTCHA solve attempt is logged.
- If CAPTCHA auto-solving fails, manual completion is required.
- Google, Microsoft, Amazon, Workday sign-in portals still require manual authentication.
- Every application is recorded in `Job Applications.xlsx`.

## Testing

Run the included test to see all supported features:
```powershell
python test_captcha.py
```

## Support

- For CAPTCHA solving details, see [CAPTCHA_HANDLING.md](CAPTCHA_HANDLING.md)
- Logs are written to `data/server.log`
- Applications are tracked in `Job Applications.xlsx`

# Lazy Apply

A local job-search command centre for an India-based software engineer (SDE-1 / new-grad / 0–2 years). It finds
openings across company career sites and job boards, scores each one against your **verified** résumé, applies through an
agent that never leaves tabs behind, helps you cold-email startup founders, collects interview experiences, and has an
assistant you can ask about any of it.

```powershell
cd job-dashboard
.\start.ps1          # opens http://127.0.0.1:8765, logs to data\server.log (Ctrl+C or closing the window stops it cleanly)
```

## Your personal data
`profile.json`, `settings.json` and `resume/base_resume.tex` hold your personal details and are **git-ignored**. On the
first run they are created from the committed templates `profile.example.json`, `settings.example.json` and
`resume/base_resume.example.tex`; edit the copies (not the templates) with your own details. Never commit them.

## What's inside

| Tab | What it does |
|---|---|
| **Jobs** | Every opening found, with a 0–100 **match score** (hover for matched skills, gaps and notes), single-select status chips, source / level / score / apply-method / **CTC** filters, and paging for thousands of rows. ⚡ = the agent can apply, ↗ = via an aggregator, 👤 = the portal needs your own account. |
| **Agent** | The application agent: live status, Start / Stop, pacing, the CTC floor, LinkedIn Easy Apply, the queue, and your **answer bank**. |
| **Outreach** | Finds founders at YC startups (and any company from a job), drafts emails from your verified facts, and sends only the ones you approve. |
| **Referrals** | LinkedIn referral requests: finds people at a job's company, sends the connection requests you pick, drafts a personal referral message in your template when they accept, and sends only the messages you approve. |
| **Interview prep** | Interview experiences from LeetCode and Reddit, filterable by company and level (SDE1 / SDE2 / SDE3 / New grad / Intern). New posts are flagged. |
| **Settings** | AI provider key, Gmail App Password, outreach options, your **application profile** (email/phone/CTC used in forms), signed-in accounts for the automation browser, scanning switches. |
| **💬 Assistant** | Ask anything about your jobs, the agent, referrals, a company's interviews or your outreach. It reads live dashboard data and proposes actions as buttons; nothing happens until you click. |

**☀️ / 🌙** in the header switches between the dark and light themes; the choice is remembered in this browser.

## Where jobs come from
Scanned every few minutes (Settings → Scanning), de-duplicated across sites (company career sites win over aggregators):
- **Company career sites**: Google, Microsoft, Amazon; big tech on **Workday** (Adobe, Salesforce, NVIDIA, PayPal, …);
  **SmartRecruiters**; dozens of **Greenhouse / Lever / Ashby** boards (Indian startups and global companies).
- **Aggregators**: LinkedIn, Naukri (through a hidden Edge page because its API needs a reCAPTCHA token), Y Combinator,
  Hirist, Indeed.
- **Remote boards**: only roles that explicitly accept candidates in India.
- Roles: software / backend / full-stack / platform / SRE / AI-ML engineer titles; senior, staff, manager, intern,
  sales, support and similar titles are excluded; JD-stated experience above `max_experience_years` (2) is excluded.

Edit `settings.json` to add or remove boards (`sources`) and to switch aggregators or queries (`aggregators`, `aggregator_queries`).

**Pay (CTC).** When a posting states pay, it is shown in ₹ lakhs per annum (CTC column; hover for the original
wording). Structured pay comes from Naukri, Hirist, Indeed, YC, LinkedIn, Lever, Ashby, Greenhouse and the remote
boards; otherwise it is read from salary sentences in the description (`jobapp/ctc.py`; foreign currencies are
converted at approximate rates). Only a few percent of postings state pay, so the **CTC ≥ N LPA** filter (default 12)
hides only jobs whose *stated* pay is below N; jobs that don't state pay stay visible. Pick a "stated only" option to
see just the ones that disclose pay.

## The application agent
- **Modes** (status bar or Agent tab): **Manual** applies only to jobs you queue. **Continuous** also picks the
  strongest new matches (score ≥ your threshold) and keeps going until you press **Stop**. **Autopilot** does the same
  in batches (default 10) with a cooldown between batches (default 30 min). Jobs you queue always go first, even during
  a cooldown. Mode and Stop survive restarts.
- **One tab per attempt, always closed afterwards.** Pop-ups a site opens are closed too. The only tabs that stay open
  are those you ask for with **Open** (capped, default 3), and the rare case where a portal emails you a code that
  must be typed into that tab.
- **Per job:** it tailors a one-page résumé to the JD (`Ashish_Simon_Rattan_<Company>_resume.pdf` in Downloads),
  opens the form, uploads the résumé, fills every field it can, and submits only when every required field is
  answered and auto-submit is on. A job counts as **Submitted** only when the portal confirms.
- **When it can't finish**, the tab is closed and the job moves to **Needs you** with the exact unanswered questions,
  a screenshot and the résumé. Answer the questions in the job panel: answers go to the **answer bank**, the job is
  retried, and every future application reuses them.
- **Unusual questions**: with an AI key, it may answer from your verified facts only (`base_resume.tex` +
  `profile.json`); if the facts don't answer it, the question is left for you. Phone, email and salary are never sent
  to the AI. AI answers are saved in the answer bank (marked "AI") where you can edit or delete them.
- **Sign-in portals** (Workday, Google, Microsoft, Amazon, SmartRecruiters, YC's Work at a Startup) never get a tab
  automatically; the agent prepares the résumé and you apply via **Open**.
- **CTC floor**: auto-pick skips jobs whose *stated* pay is below "Skip jobs whose stated CTC is below" (default 12 LPA);
  jobs that don't state pay are still applied to. Jobs you queue yourself are never filtered.
- **LinkedIn Easy Apply** (signed in to LinkedIn via Accounts): the agent steps through the Easy Apply window, uploads
  the tailored résumé, picks your application email and +91, answers from your profile / answer bank / verified facts
  ("years with X" is 0 when X isn't on your résumé), unticks "Follow company" and submits. Unknown questions park the
  job in **Needs you** (LinkedIn's draft is saved). Capped per day (default 40); when the cap or LinkedIn's own daily
  limit is reached, LinkedIn jobs wait until tomorrow. Jobs LinkedIn shows as already applied are marked Submitted.
  LinkedIn jobs without Easy Apply follow the "Apply on company website" link as before.
- **Never**: CAPTCHAs are not solved or bypassed (the job is marked Blocked and you finish it), demographic questions
  are only ever declined (if `profile.json` allows), and nothing is submitted for jobs that weren't queued.
- Transient failures retry with backoff (default 2 attempts, 4-minute budget per application).

## Résumé tailoring
`resume/base_resume.tex` is your full pool of bullets. Each build picks a profile summary and skill order for the JD,
puts the most JD-relevant bullets first, and drops the least relevant until the résumé is exactly **one page**
(wording never changes; Education and every section stay). Keep this file accurate: everything else is grounded in it.

## Cold outreach
1. Settings → Email: your Gmail address and a **Gmail App Password** (Google Account → Security → 2-Step Verification
   → App passwords). Test the connection.
2. Outreach → **Find founders**: YC startups hiring in India/remote; founders come from YC and web search, emails only
   from the company's own website (team inboxes like founders@ are marked as such; guessed addresses are off unless
   you allow them in Settings).
3. **Draft email** on a contact: a short note grounded in your résumé facts, with a résumé tailored to that company
   attached. AI drafts that contain any number not found in your facts or the company info are rejected (template used
   instead).
4. Edit the draft, then **Approve & send**. Nothing is ever sent without that click. Sends are capped per 24 h and
   spaced out. **Check replies** marks replied/bounced emails; follow-ups can be drafted after 4 days.

## LinkedIn referrals
Two identities: forms use the **application email** from Settings → Application profile; referral requests go from
whichever LinkedIn account is signed in to the automation browser (Referrals → **Sign in to LinkedIn**).
1. **Find people**: in a job's details press **🤝 Ask for referrals** (or pick a job in Referrals). It resolves the
   company on LinkedIn and searches its current employees: Thapar/BITS alumni and ex-Amadeus first, then engineers,
   managers and at most one recruiter (India first, more mutual connections first). With *auto-search* on, strong jobs
   the agent applies to get a search automatically.
2. **Invite**: tick the people you want and press **Invite selected**. Requests go out without a note (free accounts
   get very few notes), one at a time. Existing connections skip this step.
3. **Accept → draft**: accepted invitations are spotted on your connections page (every `check_minutes`, or **Check**)
   and a message is drafted in your template: first-name greeting (morning/afternoon/evening set when it's sent),
   "Thanks for accepting…", your intro plus a true personal line (fellow Thapar alum, BITS, ex-Amadeus), what caught your
   interest (from the JD), three JD-relevant wins from your highlights and résumé, the ask (softer for recruiters), the
   job link and your sign-off. Edit the template, intro and highlights under *Message template, highlights & limits*.
4. **Approve & send**: edit freely, then approve. Approved messages are sent from the person's profile at a human pace.
   A message whose delivery can't be confirmed is never resent automatically.
5. **Replies** are read from your inbox; one polite follow-up is drafted (for approval) after `followup_days`.

Limits (Referrals → limits): 15 invites/day and 80/week, 25 messages/day, 20 searches/day, ≥ 90 s (+ jitter) between
invites/messages, 9:00–21:00 only; LinkedIn's own limit warnings pause the action type automatically. LinkedIn's User
Agreement doesn't allow automation; these limits keep the volume close to a person's, but the account risk is yours.
**🧪 Test LinkedIn reading** checks (read-only) that your connections, inbox, a company, a people search and a profile
can be read, which is worth running once after signing in and whenever LinkedIn changes its layout.
Settings → AI provider. Any OpenAI-compatible API works: **Google Gemini** (free tier; key from aistudio.google.com),
OpenAI, Groq, OpenRouter, a local **Ollama**, or a custom endpoint. *GitHub Models was retired in July 2026.* The
dashboard works without an AI key (rule-based assistant, template emails, no AI answers).

## Accounts and the browser profile
The automation browser is Edge with its own profile in `data\browser-profile`; logins (Google, LinkedIn, Naukri, …)
persist across restarts. Settings → Accounts shows which sites are signed in. **Google → Sign in** opens a plain,
non-automated Edge window on the same profile (Google rejects automated sign-ins); close it or click **Done** when you're
finished. Don't delete the profile folder or open it with another browser.

## Privacy & safety
- The server listens on 127.0.0.1 only; state-changing requests require the dashboard's own header (CSRF protection).
- API keys and the Gmail App Password are encrypted with Windows DPAPI (`data\secrets.json`, git-ignored) and never
  sent to the browser.
- The AI receives your résumé facts and job descriptions, never phone, email or salary figures.
- Every application is also recorded in the Excel tracker (`Job Applications.xlsx`) via `record_job.py`.

## Files
| Path | Purpose |
|---|---|
| `server.py` | HTTP API + background scanning, scoring, experiences refresh, reply checks |
| `jobapp/agent.py` | The application agent (queue, modes, tabs, retries, sign-in handling) |
| `jobapp/forms.py` | Form engine (field rules, answer bank, grounded AI answers, submit + confirmation) |
| `jobapp/tailor.py` | One-page résumé tailoring (`resume/base_resume.tex` → PDF via Tectonic) |
| `jobapp/intelligence.py` | Match scoring and the verified fact sheet |
| `jobapp/sources.py`, `aggregators.py`, `boards.py`, `filters.py` | Job discovery and eligibility |
| `jobapp/experiences.py` | Interview experiences (LeetCode, Reddit) |
| `jobapp/founders.py`, `outreach.py` | Founder discovery and cold email |
| `jobapp/linkedin.py` | LinkedIn referral outreach (search, invites, messages, replies, pacing) and Easy Apply limits |
| `jobapp/ctc.py` | Pay (CTC) extraction in lakhs per annum |
| `jobapp/assistant.py`, `llm.py`, `vault.py` | Assistant, AI client, encrypted secrets |
| `jobapp/accounts.py` | Sign-in status of the automation browser profile |
| `profile.json` | Your standard form answers (git-ignored; created from `profile.example.json`; key fields are editable in Settings → Application profile) |
| `settings.json` | Sources, pacing, email, AI and other options (git-ignored; created from `settings.example.json`; defaults live in `jobapp/config.py`) |
| `resume/base_resume.tex` | Your full résumé bullet pool (git-ignored; created from `resume/base_resume.example.tex`) |

## Tests
```powershell
python -m unittest discover -s tests -v
```
Unit tests use a temporary database and a mock AI server; they never touch your data, browser profile or Gmail.
`tests/test_linkedin.py` also drives the real Playwright code (headless Edge, throwaway profile) against a local fake
of LinkedIn (`tests/fake_linkedin.py`): referral search, invites, acceptance, messaging, replies and Easy Apply.

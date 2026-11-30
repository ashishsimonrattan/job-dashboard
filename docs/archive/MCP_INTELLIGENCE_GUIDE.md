# MCP Intelligence System - Smart Job Application Automation

## Overview

The MCP Intelligence System makes the job application automation **highly intelligent** by:

1. **Deep Job Analysis** - Understands job descriptions at a semantic level
2. **Skill Mapping** - Maps job requirements to Amadeus work experience  
3. **Smart Portal Detection** - Identifies portal types and authentication methods
4. **Intelligent Resume Tailoring** - Generates role-specific profiles and skill selections
5. **Autonomous Decisions** - Decides if you should apply based on fit, skills, and YOE

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                   Job Application Dashboard                 │
└─────────────────────────────────────────────────────────────┘
                            ↓
        ┌───────────────────────────────────────┐
        │      Applier (browser automation)     │
        │   - Navigates to job pages            │
        │   - Fills forms intelligently         │
        │   - Detects blockers (CAPTCHA, login) │
        └───────────────────────────────────────┘
                            ↓
        ┌───────────────────────────────────────┐
        │      MCP Intelligence Layer           │
        │  ┌─────────────────────────────────┐  │
        │  │  MCPJobAnalyzer                 │  │
        │  │  - Analyzes job descriptions    │  │
        │  │  - Scores fit (0-100%)          │  │
        │  │  - Finds matching projects      │  │
        │  │  - Identifies concerns          │  │
        │  └─────────────────────────────────┘  │
        │  ┌─────────────────────────────────┐  │
        │  │  MCPPortalIntelligence          │  │
        │  │  - Detects portal type          │  │
        │  │  - Identifies auth method       │  │
        │  │  - Analyzes forms               │  │
        │  └─────────────────────────────────┘  │
        │  ┌─────────────────────────────────┐  │
        │  │  MCPResumeOptimizer             │  │
        │  │  - Generates role-specific text │  │
        │  │  - Selects relevant skills      │  │
        │  │  - Prioritizes projects         │  │
        │  └─────────────────────────────────┘  │
        └───────────────────────────────────────┘
                            ↓
        ┌───────────────────────────────────────┐
        │   Amadeus Knowledge Base              │
        │  - 9 major projects                   │
        │  - 10+ technologies                   │
        │  - 6 domain areas                     │
        │  - 2.5 years experience               │
        └───────────────────────────────────────┘
```

## Components

### 1. **Amadeus Knowledge Base** (`amadeus_knowledge_base.py`)

Comprehensive structured profile of your work at Amadeus:

```python
AMADEUS_PROJECTS = {
    "incident_detection": {
        "title": "Financial Incident Detection Pipeline",
        "technologies": ["Python", "Kafka", "Pandas", "Splunk"],
        "metrics": ["Reduced monitoring by 80%", "100+ SLA alerts"],
        "domain": "reliability",
    },
    # ... 8 more projects
}

DOMAIN_EXPERTISE = {
    "backend_services": {...},
    "reliability_and_sre": {...},
    "data_pipelines": {...},
    # ... 3 more domains
}
```

**Key Features:**
- Maps technologies to actual Amadeus projects
- Tracks years of experience per technology
- Groups experience by domain (backend, fullstack, data, reliability, etc.)
- Determines job eligibility

### 2. **MCP Job Analyzer** (`mcp_intelligence.py`)

Intelligently analyzes job descriptions:

```python
analyzer = get_job_analyzer()
analysis = analyzer.analyze_job({
    "title": "Senior Backend Engineer",
    "description": "Go, Kubernetes, Kafka...",
    "experience_required": "2-3 years"
})

# Returns:
{
    "domain": "backend",           # Detected role type
    "match_score": 85.0,           # 0-100% fit
    "can_apply": True,            # Should apply?
    "required_technologies": [...],  # What they want
    "matching_projects": [...],    # Your relevant work
    "recommendation": "...",       # Resume guidance
    "concerns": [...],             # Gaps (if any)
}
```

**How it works:**
1. **Technology Extraction** - Identifies all required tech (Java, Go, Kubernetes, etc.)
2. **Domain Detection** - Classifies job as backend/frontend/fullstack/data/reliability
3. **YOE Analysis** - Checks experience requirement vs. yours (2.5 years)
4. **Project Matching** - Finds Amadeus projects relevant to the job
5. **Score Calculation** - Composite score based on:
   - Technology match (60%)
   - Domain expertise (30%)
   - Experience level fit (10%)

**Scoring Examples:**
- Job wants Go + Kubernetes (you have both) = HIGH SCORE (85-90%)
- Job wants React, wants 5+ YOE (you have React but only 2.5 YOE) = MEDIUM (60-70%)
- Job wants Rust (you don't have) = LOW SCORE (< 50%)

### 3. **MCP Portal Intelligence** (`mcp_intelligence.py`)

Smart detection of career portals and authentication:

```python
portal = get_portal_intelligence()
analysis = portal.analyze_portal(url, page_content)

# Returns:
{
    "portal_name": "amazon",      # Detected portal
    "requires_login": True,        # Does it need auth?
    "login_method": "email",       # Type of auth
    "form_type": "application",    # What form is this?
    "confidence": 0.95,            # How sure?
}
```

**Supported Portals:**
- Amazon Jobs
- LinkedIn
- Google Careers
- Generic fall back (extracts domain name)

**Smart Detection:**
- Analyzes URL patterns
- Checks for login UI elements
- Verifies if already authenticated
- Identifies login method (email, Google OAuth, LinkedIn OAuth)
- Detects form purpose (job search, profile, application)

### 4. **MCP Resume Optimizer** (`mcp_intelligence.py`)

Generates optimized resume content for each role:

```python
optimizer = get_resume_optimizer()
optimized = optimizer.optimize_for_job(job_analysis)

# Returns:
{
    "profile": "Software Development Engineer specializing...",
    "highlighted_skills": ["Go", "Kubernetes", "Docker", ...],
    "projects_to_highlight": ["Go Migration", "Latency Optimization"],
    "keywords_to_emphasize": ["microservices", "gRPC", ...],
    "tone": "professional",  # or "technical" or "leader"
}
```

**How Resume Tailoring Works:**
1. **Role-Specific Profile** - Generates intro matching job domain
2. **Skill Prioritization** - Orders skills by job relevance
3. **Project Selection** - Chooses 3 most relevant projects
4. **Keyword Injection** - Emphasizes job description terms
5. **Tone Selection** - Adjusts voice (SRE roles = "leader", Data = "technical")

**Examples:**
- Backend job → "Built microservices with Spring Boot"
- Frontend job → "React admin pages with 300ms SLO"
- Data job → "Kafka pipelines and incident detection"
- SRE job → "Led reliability initiatives, 80% monitoring reduction"

## Integration Points

### In `applier.py`

**Before applying to a job:**
```python
# Analyze the job
job_analyzer = get_job_analyzer()
analysis = job_analyzer.analyze_job(job_data)

# Log insights
db.log(job_id, "info", f"Match score: {analysis['match_score']:.0f}%")

# Make intelligent decisions
if analysis['match_score'] < 60:
    # Could reject job or flag for review
    pass
```

**When detecting login requirement:**
```python
# Use MCP portal intelligence
portal_intel = get_portal_intelligence()
portal_analysis = portal_intel.analyze_portal(page.url, page_content)

# Log the analysis
db.log(job_id, "info", f"Portal: {portal_analysis['portal_name']}, "
                       f"Login: {portal_analysis['login_method']}")
```

### In `tailor.py`

**MCP-enhanced resume building:**
```python
def build_mcp_tailored_resume(job):
    """Uses MCP intelligence for perfect resume tailoring"""
    analyzer = get_job_analyzer()
    optimizer = get_resume_optimizer()
    
    # Deep analysis
    analysis = analyzer.analyze_job(job)
    
    # Optimized resume
    resume = optimizer.optimize_for_job(analysis)
    
    return resume  # {profile, skills, projects, keywords, ...}
```

## Usage Examples

### Example 1: Analyze a Backend Job

```python
from jobapp.mcp_intelligence import get_job_analyzer

analyzer = get_job_analyzer()

job = {
    "id": "job-123",
    "title": "Backend Engineer - Go",
    "company": "Stripe",
    "description": "Build Go microservices. Work with Kubernetes, Kafka, PostgreSQL. 2-3 years required.",
    "experience_required": "2-3 years"
}

analysis = analyzer.analyze_job(job)

print(f"Match: {analysis['match_score']:.0f}%")
print(f"Apply: {analysis['can_apply']}")
print(f"Why: {analysis['recommendation']}")
# Output:
# Match: 85%
# Apply: True
# Why: Lead with Go Migration project - emphasize Kubernetes, Kafka work
```

### Example 2: Detect Portal and Auth Method

```python
from jobapp.mcp_intelligence import get_portal_intelligence

portal_intel = get_portal_intelligence()

analysis = portal_intel.analyze_portal(
    "https://amazon.com/jobs/apply",
    "Sign in with your email and password..."
)

print(f"Portal: {analysis['portal_name']}")
print(f"Login: {analysis['login_method']}")
print(f"Confidence: {analysis['confidence']:.0%}")
# Output:
# Portal: amazon
# Login: email
# Confidence: 95%
```

### Example 3: Get Optimized Resume

```python
from jobapp.mcp_intelligence import get_job_analyzer, get_resume_optimizer

analyzer = get_job_analyzer()
optimizer = get_resume_optimizer()

job = {...}  # Job data

analysis = analyzer.analyze_job(job)
optimized = optimizer.optimize_for_job(analysis)

print(f"Profile: {optimized['profile'][:80]}...")
print(f"Skills: {', '.join(optimized['highlighted_skills'][:5])}")
print(f"Projects: {', '.join(optimized['projects_to_highlight'])}")
# Output:
# Profile: Software Development Engineer specializing in Go microservices...
# Skills: Go, Kubernetes, Docker, Kafka, PostgreSQL
# Projects: Go Migration, Spring Boot Platform, Incident Detection
```

## How the System Makes Decisions

### Job Eligibility Decision

A job is flagged as "can apply" when:

1. **Title Match** - Is it a software engineer role? ✓
2. **YOE Fit** - Required YOE ≤ 3-4 years? ✓
3. **Match Score** - Overall fit ≥ 60%? ✓

### Portal Authentication Decision

A portal is marked "login_required" when:

1. **URL matches known portal** (amazon.com, linkedin.com, etc.)
2. **Page has login UI** (email, password, sign-in button)
3. **User is NOT authenticated** (no "sign out" link)
4. **Login method detected** (email or OAuth)

### Resume Tailoring Decision

Resume is optimized by:

1. **Detecting job domain** - Backend? Fullstack? Data?
2. **Finding matching projects** - Which Amadeus work is relevant?
3. **Selecting skills** - What technologies does job need?
4. **Prioritizing by relevance** - Most important first
5. **Setting tone** - Professional, Technical, or Leader?

## Key Metrics

### Your Profile (from Amadeus)
- **Experience**: 2.5 years
- **Technologies**: 10+ languages/frameworks
- **Domains**: Backend, Fullstack, Reliability, Data, Infrastructure
- **Major Projects**: 9 (Incident Detection, Spring Boot Services, Go Migration, etc.)
- **Skills Strength**: Java (Expert), Go (Expert), Python (Advanced)

### Job Matching Scoring
- **80-100%**: Perfect fit - Apply immediately
- **60-79%**: Good fit - Apply with confidence
- **40-59%**: Partial fit - Review concerns first
- **0-39%**: Poor fit - Skip this job

### Portal Detection Accuracy
- **Known portals** (Amazon, LinkedIn, Google): 95% confidence
- **Generic portals**: 70-80% confidence (uses domain extraction)

## Configuration & Customization

### Add a New Technology

Edit `amadeus_knowledge_base.py`:

```python
YOE_BY_TECHNOLOGY = {
    "Rust": 0.5,  # Add new tech
    "Kotlin": 1.0,
    # ...
}
```

### Add a New Amadeus Project

Edit `amadeus_knowledge_base.py`:

```python
AMADEUS_PROJECTS = {
    "new_project": {
        "title": "Project Name",
        "description": "What it was about",
        "technologies": ["Tech1", "Tech2"],
        "metrics": ["Achievement 1", "Achievement 2"],
        "domain": "backend",  # or fullstack, data, etc.
    },
    # ...
}
```

### Add a New Portal

Edit `mcp_intelligence.py`:

```python
class MCPPortalIntelligence:
    def __init__(self):
        self.known_patterns = {
            "my_portal": {
                "url_patterns": [r"myportal\.com"],
                "login_indicators": [r"sign in", r"email"],
                "auth_indicators": [r"sign out", r"profile"],
            },
            # ...
        }
```

## Testing

Run the test suite:

```bash
cd job-dashboard
python test_mcp_intelligence.py
```

Expected output:
```
✓ Amadeus Knowledge Base loaded (9 projects, 10+ techs)
✓ Job Analyzer working (scores jobs 0-100%)
✓ Portal Intelligence working (95%+ accuracy)
✓ Resume Optimizer working (generates role-specific content)
```

## Logging & Debugging

The system logs insights for each job:

```
INFO: JD Analysis: focus=backend, match_score=85, can_apply=True
INFO: Portal analysis: amazon, login_method=email
INFO: Tailoring: Go Backend Engineer - highlighting Go, Kubernetes, Docker
```

View logs in dashboard activity section.

## Future Enhancements

1. **Learning** - Track which jobs you get offers for, improve scoring
2. **Skill Gaps** - Recommend skills to learn based on job market
3. **Salary Intelligence** - Estimate salary based on role and location
4. **Company Ratings** - Integrate Glassdoor/Blind ratings
5. **Custom Rules** - Allow user to define application rules
6. **Multi-Language** - Extend beyond English job descriptions

## Security & Privacy

- **No data leaves your machine** - All analysis local
- **No external API calls** - MCP intelligence is self-contained
- **Resume data secure** - Stored locally only
- **Knowledge base only** - No personal data storage

---

**Ready to apply intelligently! 🚀**

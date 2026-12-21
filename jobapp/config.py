import copy
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATIC = ROOT / "static"
RESUME_DIR = ROOT / "resume"
BUILD_DIR = DATA / "resume-build"
BROWSER_PROFILE = DATA / "browser-profile"
SHOTS_DIR = DATA / "shots"
DB_PATH = DATA / "jobs.db"
SETTINGS_PATH = ROOT / "settings.json"
PROFILE_PATH = ROOT / "profile.json"

_lock = threading.Lock()


def ensure_personal_files():
    """Create the git-ignored personal files from their committed *.example templates when missing."""
    import shutil

    for path in (SETTINGS_PATH, PROFILE_PATH, RESUME_DIR / "base_resume.tex"):
        example = path.with_name(path.name.replace(".", ".example.", 1))
        if not path.exists() and example.exists():
            shutil.copyfile(example, path)


ensure_personal_files()

# Defaults for everything newer than settings.json; values in the file win.
DEFAULTS = {
    "poll_enabled": True,
    "poll_seconds": 300,
    "auto_submit": True,
    "max_open_tabs": 8,
    "llm": {"provider": "gemini", "base_url": "", "model": "", "rpm": 10},
    "agent": {
        "mode": "manual",          # manual: only jobs you queue | continuous: until you stop | autopilot: batches + cooldown
        "paused": False,
        "batch_size": 10,
        "cooldown_minutes": 30,
        "min_score": 55,
        "auto_queue": True,
        "prepare_manual": False,   # also tailor résumés for sign-in portals (Workday, Google, ...) during autopilot
        "job_timeout_seconds": 240,
        "max_attempts": 2,
        "assist_tabs": 3,
        "use_ai_answers": True,
        "ai_resume_summary": False,
    },
    "email": {
        "address": "", "from_name": "", "smtp_host": "smtp.gmail.com", "smtp_port": 587,
        "imap_host": "imap.gmail.com", "daily_cap": 25, "min_gap_seconds": 90, "signature": "",
    },
    "outreach": {"allow_guess": False, "hiring_only": True, "regions": ["India"], "max_team_size": 100},
    "linkedin": {
        "enabled": True,            # referral outreach actions (only ever for people/messages you approved)
        "easy_apply": True,         # the agent may apply through LinkedIn Easy Apply
        "easy_apply_daily": 40,
        "daily_invites": 15, "weekly_invites": 80, "daily_messages": 25, "daily_searches": 20,
        "min_gap_seconds": 90,      # plus random jitter, between LinkedIn actions
        "active_from": 9, "active_to": 21,  # local hours
        "per_job": 4,               # people suggested per job
        "check_minutes": 120,       # how often to look for accepted invites and replies
        "intro": "I am Ashish, currently working as an SDE at Amadeus.",
        "template": "",             # empty = built-in template (see linkedin.DEFAULT_TEMPLATE)
        # Your own short wins for the message's snapshot; the most JD-relevant 3 are picked per job (plus résumé bullets).
        "highlights": [
            "Migrated 15 legacy C++ services to Go microservices.",
            "Reduced API latency from ~5 seconds to ~150 ms.",
            "Built Kafka-based, AI-assisted incident workflows and automated production operations.",
        ],
        "auto_find": True,          # after the agent applies to a strong match, look for referrers (you still approve invites)
        "auto_find_min_score": 70,
        "followup_days": 5,         # draft one follow-up (for your approval) when there's no reply; 0 = never
    },
    "min_ctc_lpa": 12,              # jobs whose STATED pay is below this are hidden/skipped; undisclosed pay is kept
    "experiences": {"refresh_hours": 6},
}

# section -> field -> (type, low, high) or (type, choices)
_SCHEMA = {
    None: {"poll_enabled": (bool,), "poll_seconds": (int, 30, 86400), "auto_submit": (bool,),
           "max_open_tabs": (int, 0, 50), "min_ctc_lpa": (int, 0, 500)},
    "llm": {"provider": (str, ("gemini", "openai", "groq", "openrouter", "ollama", "custom")), "base_url": (str,),
            "model": (str,), "rpm": (int, 1, 600)},
    "agent": {"mode": (str, ("manual", "continuous", "autopilot")), "paused": (bool,), "batch_size": (int, 1, 200),
              "cooldown_minutes": (int, 0, 1440), "min_score": (int, 0, 100), "auto_queue": (bool,),
              "prepare_manual": (bool,), "job_timeout_seconds": (int, 60, 900), "max_attempts": (int, 1, 5),
              "assist_tabs": (int, 1, 10), "use_ai_answers": (bool,), "ai_resume_summary": (bool,)},
    "email": {"address": (str,), "from_name": (str,), "smtp_host": (str,), "smtp_port": (int, 1, 65535),
              "imap_host": (str,), "daily_cap": (int, 1, 500), "min_gap_seconds": (int, 0, 3600), "signature": (str,)},
    "outreach": {"allow_guess": (bool,), "hiring_only": (bool,), "regions": (list,), "max_team_size": (int, 0, 100000)},
    "linkedin": {"enabled": (bool,), "easy_apply": (bool,), "easy_apply_daily": (int, 0, 150), "daily_invites": (int, 0, 40),
                 "weekly_invites": (int, 0, 150), "daily_messages": (int, 0, 80), "daily_searches": (int, 0, 60),
                 "min_gap_seconds": (int, 20, 3600), "active_from": (int, 0, 23), "active_to": (int, 1, 24),
                 "per_job": (int, 1, 15), "check_minutes": (int, 15, 1440), "intro": (str,), "template": (str,),
                 "highlights": (list,), "auto_find": (bool,), "auto_find_min_score": (int, 0, 100),
                 "followup_days": (int, 0, 60)},
    "experiences": {"refresh_hours": (int, 1, 168)},
}


def _merge(base, override):
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _coerce(rule, value):
    kind = rule[0]
    if kind is bool:
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if kind is int:
        number = int(float(value))
        return max(rule[1], min(rule[2], number)) if len(rule) == 3 else number
    if kind is str:
        text = str(value).strip()[:2000]
        if len(rule) == 2 and text not in rule[1]:
            raise ValueError(f"must be one of {', '.join(rule[1])}")
        return text
    if kind is list:
        if not isinstance(value, list):
            raise ValueError("must be a list")
        return [str(item).strip()[:200] for item in value][:50]
    raise ValueError("unsupported setting")


def load_settings():
    with _lock:
        return _merge(DEFAULTS, json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))


def update_settings(changes):
    """Apply validated changes ({key: value} or {section: {field: value}}) and return the merged settings."""
    with _lock:
        stored = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        for key, value in (changes or {}).items():
            if isinstance(value, dict) and key in _SCHEMA:
                section = stored.setdefault(key, {})
                for field, field_value in value.items():
                    rule = _SCHEMA[key].get(field)
                    if rule is None:
                        raise ValueError(f"Unknown setting {key}.{field}")
                    section[field] = _coerce(rule, field_value)
            elif key in ("aggregators", "sources") and isinstance(value, dict):
                # On/off switches for existing sources only (board lists are edited in settings.json).
                section = stored.setdefault(key, {})
                for field, field_value in value.items():
                    if not isinstance(section.get(field), bool):
                        raise ValueError(f"Unknown switch {key}.{field}")
                    section[field] = _coerce((bool,), field_value)
            elif key in _SCHEMA[None]:
                stored[key] = _coerce(_SCHEMA[None][key], value)
            else:
                raise ValueError(f"Unknown setting {key}")
        SETTINGS_PATH.write_text(json.dumps(stored, indent=2, ensure_ascii=False), encoding="utf-8")
        return _merge(DEFAULTS, stored)


def load_profile():
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8-sig"))


# Fields the dashboard may edit in profile.json (everything else is edited in the file itself).
PROFILE_EDITABLE = ("email", "phone", "location", "current_company", "current_title", "years_experience", "notice_period",
                    "current_ctc", "expected_ctc", "linkedin", "github", "website")


def update_profile(changes):
    """Validated edits to profile.json (the answers used in application forms). Returns the updated profile."""
    import re

    with _lock:
        profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8-sig"))
        for key, value in (changes or {}).items():
            if key not in PROFILE_EDITABLE:
                raise ValueError(f"Unknown profile field {key}")
            text = re.sub(r"\s+", " ", str(value or "")).strip()[:300]
            if key == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", text):
                raise ValueError("Enter a valid email address")
            if key in ("linkedin", "github", "website") and text and not re.match(r"https?://", text):
                raise ValueError(f"{key} must be a full link (https://...)")
            if key == "years_experience" and not re.fullmatch(r"\d{1,2}(\.\d)?", text):
                raise ValueError("Years of experience must be a number like 1 or 1.5")
            profile[key] = text
        PROFILE_PATH.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return profile


def setup_environment():
    DATA.mkdir(exist_ok=True)
    BUILD_DIR.mkdir(exist_ok=True)
    BROWSER_PROFILE.mkdir(exist_ok=True)
    SHOTS_DIR.mkdir(exist_ok=True)
    libs = load_settings().get("python_libs")
    if libs and libs not in sys.path:
        sys.path.append(libs)
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass

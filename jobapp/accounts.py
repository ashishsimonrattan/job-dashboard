"""Sign-in state of the automation browser profile (data/browser-profile).

The profile is a normal Edge user-data directory, so site logins (Google, LinkedIn, ...) live in its cookie store and
survive server restarts. They are lost only if the browser is killed before Edge flushes cookies (~30 s after a
login), or if a different browser build opens the profile and cannot decrypt Edge's cookies. The agent avoids both.
"""
import os
import re
import shutil
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import BROWSER_PROFILE

SITES = [
    {"key": "google", "name": "Google", "domain": "google.com", "cookies": ["SID", "__Secure-1PSID"], "clean": True,
     "login": "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fmyaccount.google.com%2F",
     "note": "Used by 'Continue with Google' on career portals"},
    {"key": "linkedin", "name": "LinkedIn", "domain": "linkedin.com", "cookies": ["li_at"],
     "login": "https://www.linkedin.com/login"},
    {"key": "naukri", "name": "Naukri", "domain": "naukri.com", "cookies": ["nauk_at"],
     "login": "https://www.naukri.com/nlogin/login"},
    {"key": "yc", "name": "Y Combinator", "domain": "ycombinator.com", "cookies": [],
     "login": "https://account.ycombinator.com/?continue=https%3A%2F%2Fwww.workatastartup.com%2F",
     "note": "Work at a Startup account, needed to apply to YC jobs"},
    {"key": "indeed", "name": "Indeed", "domain": "indeed.com", "cookies": ["PPID"],
     "login": "https://secure.indeed.com/auth"},
    {"key": "hirist", "name": "Hirist", "domain": "hirist.tech", "cookies": [], "login": "https://www.hirist.tech/"},
]
SITE_BY_KEY = {site["key"]: site for site in SITES}
_CHROME_EPOCH_OFFSET = 11644473600  # seconds between 1601-01-01 and 1970-01-01
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def read_cookie_db(profile=BROWSER_PROFILE):
    """[(domain, name, expires_epoch_or_-1)] straight from the profile. Raises while a browser holds the file."""
    path = Path(profile) / "Default" / "Network" / "Cookies"
    if not path.exists():
        return []
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)
    try:
        rows = conn.execute("SELECT host_key, name, expires_utc, has_expires FROM cookies").fetchall()
    finally:
        conn.close()
    return [(host, name, (expires / 1_000_000 - _CHROME_EPOCH_OFFSET) if has_expires and expires else -1)
            for host, name, expires, has_expires in rows]


def status(cookies):
    """Per-site sign-in state. state: signed_in | signed_out | unknown (no reliable cookie to check)."""
    now = time.time()
    result = []
    for site in SITES:
        entry = {key: site.get(key) for key in ("key", "name", "note", "clean")}
        if cookies is None or not site["cookies"]:
            entry["state"] = "unknown"
        else:
            live = [expires for domain, name, expires in cookies
                    if name in site["cookies"] and domain.lstrip(".").endswith(site["domain"]) and (expires == -1 or expires > now)]
            entry["state"] = "signed_in" if live else "signed_out"
            finite = [e for e in live if e != -1]
            if finite:
                entry["expires"] = datetime.fromtimestamp(max(finite), timezone.utc).isoformat(timespec="seconds")
        result.append(entry)
    return result


def edge_executable():
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
        if base:
            candidate = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if candidate.exists():
                return str(candidate)
    return shutil.which("msedge")


def profile_browsers(profile=BROWSER_PROFILE):
    """Browser (not renderer/helper) processes using the profile: [{"pid", "automated"}].

    automated=False means a plain Edge window (e.g. a sign-in window) that the user may still be using.
    """
    script = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' or Name='chrome.exe'\" | "
              "Where-Object { $_.CommandLine -and $_.CommandLine -notlike '*--type=*' } | "
              "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                             timeout=30, creationflags=_NO_WINDOW).stdout
    except Exception:
        return []
    found = []
    for line in out.splitlines():
        pid, _, command = line.partition("\t")
        # Windows quotes the whole argument when the path has spaces: "--user-data-dir=C:\...\Teams Away\..."
        match = re.search(r'"--user-data-dir=([^"]+)"|--user-data-dir="([^"]+)"|--user-data-dir=(\S+)', command)
        if not match or not pid.strip().isdigit():
            continue
        try:
            # samefile also matches short (8.3) vs long spellings of the same folder.
            if os.path.samefile(next(g for g in match.groups() if g), profile):
                found.append({"pid": int(pid), "automated": "--remote-debugging-pipe" in command})
        except OSError:
            continue
    return found


def profile_browser_pids(profile=BROWSER_PROFILE):
    return [entry["pid"] for entry in profile_browsers(profile)]


def close_browser_processes(pids, wait=15):
    """Ask the browser windows to close (lets Edge flush cookies), then force whatever is left."""
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True, creationflags=_NO_WINDOW)
    deadline = time.time() + wait
    while time.time() < deadline and profile_browser_pids():
        time.sleep(1)
    for pid in profile_browser_pids():
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=_NO_WINDOW)

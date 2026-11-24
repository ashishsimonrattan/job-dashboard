"""Login management system for career portals.

Handles:
1. Detecting when login is required
2. Storing login state per portal
3. Managing batch application after login
4. Tracking which jobs are waiting for each portal login
"""

import json
import re
from pathlib import Path
from datetime import datetime

from .config import load_settings

LOGIN_STATE_FILE = Path(__file__).parent.parent / "data" / "login_state.json"


class LoginPortal:
    """Represents a career portal that requires login."""
    
    def __init__(self, portal_name, url_pattern, auth_indicator):
        self.name = portal_name
        self.url_pattern = url_pattern
        self.auth_indicator = auth_indicator
        self.is_authenticated = False
        self.last_auth_time = None
        
    def matches(self, url, page_text):
        """Check if URL and page match this portal and require login.
        
        Returns True if:
        - URL matches the portal pattern AND
        - Page shows login/sign-in content (NOT already authenticated)
        """
        if not re.search(self.url_pattern, url, re.I):
            return False
        
        # Check for logout/authenticated indicators (means already logged in)
        if re.search(self.auth_indicator, page_text, re.I):
            return False  # User is logged in
        
        # Check for login/sign-in content
        if re.search(r"sign\s*in|log\s*in|login|create\s*account", page_text, re.I):
            return True  # Login is required
        
        return False


# Common career portals requiring authentication
KNOWN_PORTALS = {
    "amazon": LoginPortal(
        "Amazon",
        r"amazon\.com|amazon\.jobs",
        r"sign\s*out|log\s*out|my\s*jobs"
    ),
    "greenhouse": LoginPortal(
        "Greenhouse",
        r"greenhouse\.io",
        r"sign\s*in|log\s*in|create\s*account"
    ),
    "lever": LoginPortal(
        "Lever",
        r"lever\.co",
        r"sign\s*in|log\s*in|create\s*account"
    ),
    "ashby": LoginPortal(
        "Ashby",
        r"ashbyhq\.com",
        r"sign\s*in|log\s*in|create\s*account"
    ),
    "workday": LoginPortal(
        "Workday",
        r"workday\.com|myworkday\.com",
        r"sign\s*in|log\s*in|already\s*have"
    ),
    "taleo": LoginPortal(
        "Taleo",
        r"taleo|successfactors",
        r"sign\s*in|log\s*in|login"
    ),
    "breezy": LoginPortal(
        "Breezy",
        r"breezy\.hr",
        r"sign\s*in|log\s*in"
    ),
    "jobvite": LoginPortal(
        "Jobvite",
        r"jobvite\.com",
        r"sign\s*in|log\s*in"
    ),
    "linkedin": LoginPortal(
        "LinkedIn",
        r"linkedin\.com|jobs\.linkedin",
        r"sign\s*out|log\s*out|my\s*jobs|your\s*dashboard"
    ),
    "google": LoginPortal(
        "Google Careers",
        r"google\.com/careers|careers\.google\.com",
        r"sign\s*out|log\s*out|profile"
    ),
}


class LoginStateManager:
    """Manages login state for all portals."""
    
    def __init__(self):
        self.portals = {}
        self.jobs_waiting_for_login = {}
        self.load_state()
    
    def load_state(self):
        """Load login state from file."""
        try:
            if LOGIN_STATE_FILE.exists():
                data = json.loads(LOGIN_STATE_FILE.read_text())
                for portal_name, state in data.get("portals", {}).items():
                    if portal_name in KNOWN_PORTALS:
                        KNOWN_PORTALS[portal_name].is_authenticated = state.get("is_authenticated", False)
                        KNOWN_PORTALS[portal_name].last_auth_time = state.get("last_auth_time")
                self.jobs_waiting_for_login = data.get("jobs_waiting", {})
        except Exception as e:
            print(f"[login_manager] Error loading state: {e}")
    
    def save_state(self):
        """Save login state to file."""
        try:
            LOGIN_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "portals": {
                    name: {
                        "is_authenticated": portal.is_authenticated,
                        "last_auth_time": portal.last_auth_time
                    }
                    for name, portal in KNOWN_PORTALS.items()
                },
                "jobs_waiting": self.jobs_waiting_for_login,
                "last_saved": datetime.now().isoformat()
            }
            LOGIN_STATE_FILE.write_text(json.dumps(data, indent=2))
        except Exception as e:
            print(f"[login_manager] Error saving state: {e}")
    
    def detect_login_required(self, url, page_text):
        """Detect if any known portal requires login.
        
        Returns:
            (portal_name, portal_object) if login required, else None
        """
        for name, portal in KNOWN_PORTALS.items():
            if portal.matches(url, page_text):
                return name, portal
        
        # Generic sign-in detection
        if re.search(r"sign\s*in|log\s*in|create\s*account", page_text, re.I):
            # Extract domain name as portal identifier
            domain_match = re.search(r"(?:https?://)?([a-z-]+(?:\.[a-z-]+)+)", url, re.I)
            if domain_match:
                domain = domain_match.group(1)
                return f"portal_{domain}", None
        
        return None
    
    def mark_login_required(self, job_id, portal_name, job_details):
        """Mark a job as requiring login to a portal.
        
        Args:
            job_id: Job ID
            portal_name: Name of portal requiring login
            job_details: Job details for reference
        """
        if portal_name not in self.jobs_waiting_for_login:
            self.jobs_waiting_for_login[portal_name] = []
        
        job_info = {
            "job_id": job_id,
            "title": job_details.get("title", ""),
            "company": job_details.get("company", ""),
            "url": job_details.get("url", ""),
            "marked_at": datetime.now().isoformat()
        }
        
        # Avoid duplicates
        if not any(j["job_id"] == job_id for j in self.jobs_waiting_for_login[portal_name]):
            self.jobs_waiting_for_login[portal_name].append(job_info)
        
        self.save_state()
    
    def mark_login_complete(self, portal_name):
        """Mark a portal as authenticated and ready to apply.
        
        Args:
            portal_name: Name of portal that was authenticated
        """
        if portal_name in KNOWN_PORTALS:
            KNOWN_PORTALS[portal_name].is_authenticated = True
            KNOWN_PORTALS[portal_name].last_auth_time = datetime.now().isoformat()
        
        self.save_state()
    
    def get_jobs_for_portal(self, portal_name):
        """Get all jobs waiting for a specific portal to be authenticated.
        
        Returns:
            List of job details
        """
        return self.jobs_waiting_for_login.get(portal_name, [])
    
    def get_queued_jobs_for_portal(self, portal_name):
        """Alias for get_jobs_for_portal for API compatibility."""
        return self.get_jobs_for_portal(portal_name)
    
    def get_portals_needing_login(self):
        """Get all portals that have jobs waiting and aren't authenticated.
        
        Returns:
            List of (portal_name, job_count)
        """
        result = []
        for portal_name, jobs in self.jobs_waiting_for_login.items():
            if jobs:
                portal = KNOWN_PORTALS.get(portal_name)
                is_auth = portal.is_authenticated if portal else False
                if not is_auth:
                    result.append((portal_name, len(jobs)))
        return result
    
    def clear_portal_jobs(self, portal_name):
        """Clear jobs waiting for a portal (after successfully applying to them).
        
        Args:
            portal_name: Name of portal
        """
        if portal_name in self.jobs_waiting_for_login:
            del self.jobs_waiting_for_login[portal_name]
        self.save_state()
    
    def get_status_summary(self):
        """Get a summary of login status for all portals.
        
        Returns:
            Dict with portal status information
        """
        summary = {}
        for name, portal in KNOWN_PORTALS.items():
            jobs_waiting = len(self.jobs_waiting_for_login.get(name, []))
            if jobs_waiting > 0 or portal.is_authenticated:
                summary[name] = {
                    "is_authenticated": portal.is_authenticated,
                    "jobs_waiting": jobs_waiting,
                    "last_auth_time": portal.last_auth_time
                }
        return summary


# Global instance
_login_manager = None

def get_login_manager():
    """Get or create the global login manager instance."""
    global _login_manager
    if _login_manager is None:
        _login_manager = LoginStateManager()
    return _login_manager

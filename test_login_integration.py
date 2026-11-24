#!/usr/bin/env python3
"""Test suite for login management integration with the application system."""

import json
import tempfile
import sys
from pathlib import Path

# Fix encoding on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding='utf-8')

sys.path.insert(0, str(Path(__file__).parent))

from jobapp import login_manager, db


def test_login_manager_initialization():
    """Test that login manager initializes correctly."""
    mgr = login_manager.LoginStateManager()
    assert mgr is not None
    assert len(login_manager.KNOWN_PORTALS) >= 7
    print("[PASS] Login manager initialization works")


def test_portal_detection():
    """Test portal detection from URLs and page content."""
    mgr = login_manager.LoginStateManager()
    
    # Test Greenhouse detection - must NOT have auth_indicator to match (needs login)
    result = mgr.detect_login_required(
        "https://jobs.greenhouse.io/acmecorp",
        "Welcome to our careers page"  # Page WITHOUT "sign in" = needs login
    )
    assert result is not None
    portal_name, _ = result
    assert portal_name in login_manager.KNOWN_PORTALS
    print("[PASS] Portal detection works")


def test_job_queueing():
    """Test marking jobs as requiring login and queuing them."""
    login_manager._login_manager = None
    mgr = login_manager.LoginStateManager()
    
    job_id = "test_job_123"
    portal_name = "greenhouse"
    job_details = {
        "id": job_id,
        "title": "Senior Engineer",
        "company": "Acme Corp",
        "url": "https://jobs.greenhouse.io/acmecorp/jobs/123"
    }
    
    # Mark job as requiring login
    mgr.mark_login_required(job_id, portal_name, job_details)
    
    # Verify it's queued
    queued = mgr.get_jobs_for_portal(portal_name)
    assert len(queued) > 0
    assert any(j["job_id"] == job_id for j in queued)
    
    # Clean up state for next tests
    mgr.jobs_waiting_for_login.clear()
    
    print("[PASS] Job queueing works")


def test_login_completion():
    """Test marking a portal as authenticated."""
    # Reset all portals first
    for portal in login_manager.KNOWN_PORTALS.values():
        portal.is_authenticated = False
        portal.last_auth_time = None
    
    login_manager._login_manager = None
    mgr = login_manager.LoginStateManager()
    
    portal_name = "greenhouse"
    
    # Initially should be unauthenticated
    assert not login_manager.KNOWN_PORTALS[portal_name].is_authenticated
    
    # Mark as complete
    mgr.mark_login_complete(portal_name)
    
    # Now should be authenticated
    assert login_manager.KNOWN_PORTALS[portal_name].is_authenticated
    
    # Reset for other tests (don't save state)
    login_manager.KNOWN_PORTALS[portal_name].is_authenticated = False
    login_manager.KNOWN_PORTALS[portal_name].last_auth_time = None
    
    print("[PASS] Login completion tracking works")


def test_portals_needing_login():
    """Test getting list of portals needing login."""
    # Reset all portals and clear waiting jobs
    for portal in login_manager.KNOWN_PORTALS.values():
        portal.is_authenticated = False
        portal.last_auth_time = None
    
    # Create a fresh state manager
    login_manager._login_manager = None
    mgr = login_manager.LoginStateManager()
    
    # Clear any existing jobs from file (for test isolation)
    mgr.jobs_waiting_for_login = {}
    
    # Queue a job
    job_details = {
        "id": "portal_test_job_1",
        "title": "Role",
        "company": "Company",
        "url": "https://test.com/lever"
    }
    mgr.mark_login_required("portal_test_job_1", "lever", job_details)
    
    portals_needed = mgr.get_portals_needing_login()
    # Should have at least 1 portal needing login
    assert len(portals_needed) >= 1, f"Expected at least 1 portal, got {len(portals_needed)}: {portals_needed}"
    
    # Each entry should be (portal_name, job_count)
    for portal_name, job_count in portals_needed:
        assert isinstance(portal_name, str)
        assert job_count > 0
    
    print("[PASS] Portals needing login lookup works")


def test_state_persistence():
    """Test that login state persists to file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        state_file = Path(tmpdir) / "login_state.json"
        
        # Monkey-patch the state file location
        original_file = login_manager.LOGIN_STATE_FILE
        login_manager.LOGIN_STATE_FILE = state_file
        
        try:
            mgr = login_manager.LoginStateManager()
            
            # Queue a job
            job_details = {
                "id": "persist_test_1",
                "title": "Test Role",
                "company": "Test Corp",
                "url": "https://test.com"
            }
            mgr.mark_login_required("persist_test_1", "greenhouse", job_details)
            
            # Verify file was created
            assert state_file.exists()
            
            # Load the JSON and verify content
            data = json.loads(state_file.read_text())
            assert "jobs_waiting" in data
            assert "greenhouse" in data["jobs_waiting"]
            
            print("[PASS] State persistence works")
        finally:
            login_manager.LOGIN_STATE_FILE = original_file


def test_db_status_enum():
    """Test that login_required status is in DB statuses."""
    assert "login_required" in db.STATUSES
    print("[PASS] Database status enum includes login_required")


def test_integration_flow():
    """Test complete flow: job detection -> queuing -> batch apply."""
    mgr = login_manager.LoginStateManager()
    
    # Step 1: Detect login requirement
    page_content = """
    <html>
        <body>
            Welcome to our jobs page
            <form>
                <input type="email" name="email">
                <input type="password" name="password">
            </form>
        </body>
    </html>
    """
    
    result = mgr.detect_login_required(
        "https://jobs.greenhouse.io/company/jobs/123",
        page_content
    )
    assert result is not None
    portal_name, _ = result
    
    # Step 2: Queue jobs for this portal
    jobs = []
    for i in range(3):
        job = {
            "id": f"integration_test_job_{i}",
            "title": f"Role {i}",
            "company": f"Company {i}",
            "url": f"https://jobs.greenhouse.io/company/jobs/{i}"
        }
        jobs.append(job)
        mgr.mark_login_required(job["id"], portal_name, job)
    
    # Step 3: Verify all jobs are queued
    queued = mgr.get_jobs_for_portal(portal_name)
    assert len(queued) == 3
    
    # Step 4: Mark portal login complete
    mgr.mark_login_complete(portal_name)
    
    # Step 5: Verify portal is now authenticated
    assert login_manager.KNOWN_PORTALS[portal_name].is_authenticated
    
    # Step 6: Clear portal jobs (simulating successful batch apply)
    mgr.clear_portal_jobs(portal_name)
    queued_after = mgr.get_jobs_for_portal(portal_name)
    assert len(queued_after) == 0
    
    print("[PASS] Full integration flow works")


def main():
    """Run all tests."""
    print("\n=== Testing Login Management Integration ===\n")
    
    try:
        test_login_manager_initialization()
        test_portal_detection()
        test_job_queueing()
        test_login_completion()
        test_portals_needing_login()
        test_state_persistence()
        test_db_status_enum()
        test_integration_flow()
        
        print("\n[SUCCESS] All tests passed!\n")
        return 0
    except AssertionError as e:
        print(f"\n[FAILED] Test failed: {e}\n")
        import traceback
        traceback.print_exc()
        return 1
    except Exception as e:
        print(f"\n[ERROR] Unexpected error: {e}\n")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())

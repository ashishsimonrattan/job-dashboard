#!/usr/bin/env python
"""Test MCP Intelligence System"""

from jobapp.mcp_intelligence import get_job_analyzer, get_portal_intelligence, get_resume_optimizer

def test_job_analyzer():
    """Test job analysis with MCP intelligence"""
    print("=" * 60)
    print("Testing Job Analyzer")
    print("=" * 60)
    
    analyzer = get_job_analyzer()
    
    # Test backend job
    test_job = {
        'id': 'test-1',
        'title': 'Senior Backend Engineer - Go',
        'company': 'Tech Corp',
        'description': 'Looking for a Go backend engineer with microservices experience, Kubernetes, Docker, and gRPC expertise. Must have 2-3 years of experience.',
        'experience_required': '2-3 years'
    }
    
    analysis = analyzer.analyze_job(test_job)
    print(f"\nJob: {test_job['title']} at {test_job['company']}")
    print(f"  Domain: {analysis['domain']}")
    print(f"  Match Score: {analysis['match_score']:.0f}%")
    print(f"  Can Apply: {analysis['can_apply']}")
    print(f"  Required Technologies: {', '.join(analysis['required_technologies'])}")
    print(f"  Optional Technologies: {', '.join(analysis['optional_technologies'])}")
    print(f"  YOE Required: {analysis['yoe_required']:.1f} years")
    print(f"  Matching Projects: {', '.join(analysis['matching_projects'])}")
    print(f"  Recommendation: {analysis['recommendation']}")
    if analysis['concerns']:
        print(f"  Concerns: {', '.join(analysis['concerns'])}")
    
    # Test fullstack job
    test_job_2 = {
        'id': 'test-2',
        'title': 'Full Stack Engineer',
        'company': 'Startup Inc',
        'description': 'Full stack engineer needed. Work with React, Next.js, Spring Boot, PostgreSQL. 1-2 years required.',
        'experience_required': '1-2 years'
    }
    
    print("\n" + "-" * 60)
    analysis2 = analyzer.analyze_job(test_job_2)
    print(f"\nJob: {test_job_2['title']} at {test_job_2['company']}")
    print(f"  Domain: {analysis2['domain']}")
    print(f"  Match Score: {analysis2['match_score']:.0f}%")
    print(f"  Can Apply: {analysis2['can_apply']}")
    print(f"  Required Technologies: {', '.join(analysis2['required_technologies'])}")
    print(f"  Recommendation: {analysis2['recommendation']}")


def test_portal_intelligence():
    """Test portal detection with MCP"""
    print("\n" + "=" * 60)
    print("Testing Portal Intelligence")
    print("=" * 60)
    
    portal_intel = get_portal_intelligence()
    
    # Test Amazon portal
    test_pages = [
        ("https://amazon.com/jobs/apply", "Sign in to continue. Enter your email and password."),
        ("https://careers.google.com/apply", "Sign in with Google account"),
        ("https://linkedin.com/jobs/apply", "Create account or sign in"),
    ]
    
    for url, content in test_pages:
        analysis = portal_intel.analyze_portal(url, content)
        print(f"\nURL: {url}")
        print(f"  Portal: {analysis['portal_name']}")
        print(f"  Requires Login: {analysis['requires_login']}")
        print(f"  Login Method: {analysis['login_method']}")
        print(f"  Form Type: {analysis['form_type']}")
        print(f"  Confidence: {analysis['confidence']:.0%}")


def test_resume_optimizer():
    """Test resume optimization"""
    print("\n" + "=" * 60)
    print("Testing Resume Optimizer")
    print("=" * 60)
    
    analyzer = get_job_analyzer()
    optimizer = get_resume_optimizer()
    
    # Analyze a job first
    test_job = {
        'id': 'test-3',
        'title': 'Go Backend Engineer',
        'company': 'FinTech Corp',
        'description': 'Go microservices, gRPC, Kubernetes, Docker, production reliability',
        'experience_required': '2-3 years'
    }
    
    job_analysis = analyzer.analyze_job(test_job)
    
    # Optimize resume for this job
    optimized = optimizer.optimize_for_job(job_analysis)
    
    print(f"\nOptimized Resume for: {test_job['title']}")
    print(f"  Domain: {optimized['domain']}")
    print(f"  Profile: {optimized['profile'][:100]}...")
    print(f"  Highlighted Skills: {', '.join(optimized['highlighted_skills'][:5])}")
    print(f"  Projects to Highlight: {', '.join(optimized['projects_to_highlight'])}")
    print(f"  Tone: {optimized['tone']}")
    print(f"  Keywords: {', '.join(optimized['keywords_to_emphasize'])}")


def test_amadeus_knowledge():
    """Test Amadeus knowledge base"""
    print("\n" + "=" * 60)
    print("Testing Amadeus Knowledge Base")
    print("=" * 60)
    
    from jobapp.amadeus_knowledge_base import (
        AMADEUS_PROFILE, TECHNOLOGY_STACK, DOMAIN_EXPERTISE,
        get_project_for_domain, should_apply_to_job
    )
    
    print(f"\nProfile: {AMADEUS_PROFILE['name']}")
    print(f"Experience: {AMADEUS_PROFILE['years_of_experience']} years at {AMADEUS_PROFILE['current_company']}")
    
    print("\nTechnology Stack:")
    for lang, details in list(TECHNOLOGY_STACK['languages'].items())[:3]:
        print(f"  {lang}: {details['proficiency']} ({details['years']} years)")
    
    print("\nDomain Expertise:")
    for domain in list(DOMAIN_EXPERTISE.keys())[:3]:
        projects = get_project_for_domain(domain)
        print(f"  {domain.title()}: {len(projects)} projects")
    
    # Test job eligibility
    test_jobs = [
        {"title": "Senior Backend Engineer", "experience_required": "2-3 years"},
        {"title": "Staff Engineer", "experience_required": "5+ years"},
        {"title": "React Developer", "experience_required": "1-2 years"},
    ]
    
    print("\nJob Eligibility:")
    for job in test_jobs:
        can_apply, reason = should_apply_to_job(job)
        status = "YES" if can_apply else "NO"
        print(f"  {job['title']} ({job['experience_required']}): {status} - {reason}")


if __name__ == "__main__":
    test_amadeus_knowledge()
    test_job_analyzer()
    test_portal_intelligence()
    test_resume_optimizer()
    
    print("\n" + "=" * 60)
    print("All Tests Completed!")
    print("=" * 60)

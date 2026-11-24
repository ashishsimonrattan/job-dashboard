"""MCP Intelligence Layer - Uses MCP for intelligent job application automation.

This module leverages MCP to:
1. Intelligently analyze job descriptions and portal requirements
2. Make smart decisions about portal detection and authentication
3. Tailor resumes with deep understanding of job requirements
4. Intelligently fill application forms
5. Understand application workflows

It uses the Amadeus Knowledge Base to map job requirements to actual experience.
"""

import re
import json
from typing import Dict, List, Tuple, Optional, Any
from .amadeus_knowledge_base import (
    AMADEUS_PROJECTS, TECHNOLOGY_STACK, DOMAIN_EXPERTISE, 
    YOE_BY_TECHNOLOGY, JOB_TITLES_CAN_APPLY, YOE_MAPPINGS,
    get_project_for_domain, get_technologies_for_role, should_apply_to_job
)

class MCPJobAnalyzer:
    """Analyzes job descriptions using MCP intelligence."""
    
    def __init__(self):
        self.projects = AMADEUS_PROJECTS
        self.tech_stack = TECHNOLOGY_STACK
        self.domains = DOMAIN_EXPERTISE
        self.yoe_mappings = YOE_MAPPINGS
    
    def analyze_job(self, job_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Intelligently analyze a job description.
        
        Returns:
        {
            "job_id": str,
            "title": str,
            "domain": str,  # backend, frontend, fullstack, data, reliability
            "required_technologies": [str],
            "optional_technologies": [str],
            "yoe_required": float,
            "match_score": float,  # 0-100, how well Ashish matches
            "matching_projects": [str],  # Relevant Amadeus projects
            "can_apply": bool,
            "reason": str,  # Why or why not
            "recommendation": str,  # What to highlight
            "concerns": [str],  # Any gaps
            "keywords": [str],  # Key terms from JD
        }
        """
        title = job_data.get("title", "").lower()
        description = job_data.get("description", "").lower()
        full_text = f"{title} {description}"
        
        # Extract technologies
        required_techs = self._extract_technologies(full_text, required=True)
        optional_techs = self._extract_technologies(full_text, required=False)
        
        # Determine domain
        domain = self._determine_domain(title, description)
        
        # Extract YOE requirement
        yoe_required = self._extract_yoe(description)
        
        # Get matching Amadeus projects
        matching_projects = self._find_matching_projects(domain, required_techs)
        
        # Calculate match score
        match_score = self._calculate_match_score(
            required_techs, optional_techs, domain, yoe_required
        )
        
        # Determine if should apply
        can_apply = match_score >= 60 and self._check_yoe_fit(yoe_required)
        
        # Get recommendation
        recommendation = self._get_recommendation(
            domain, matching_projects, required_techs
        )
        
        # Find concerns
        concerns = self._find_concerns(required_techs, yoe_required)
        
        return {
            "job_id": job_data.get("id"),
            "title": job_data.get("title", ""),
            "company": job_data.get("company", ""),
            "domain": domain,
            "required_technologies": required_techs,
            "optional_technologies": optional_techs,
            "yoe_required": yoe_required,
            "match_score": match_score,
            "matching_projects": matching_projects,
            "can_apply": can_apply,
            "reason": f"Match score: {match_score}%",
            "recommendation": recommendation,
            "concerns": concerns,
            "keywords": self._extract_keywords(full_text),
        }
    
    def _extract_technologies(self, text: str, required: bool = True) -> List[str]:
        """Extract required or optional technologies from job description."""
        techs = []
        
        # Languages
        for lang, keywords in {
            "Java": [r"\bjava\b(?!\s*script)"],
            "Go": [r"\bgo\b(?=\s*(?:,|/|\)|and|lang|programming|developer))", r"\bgolang\b"],
            "Python": [r"\bpython\b"],
            "C++": [r"c\+\+", r"\bcpp\b"],
            "TypeScript": [r"\btypescript\b"],
            "JavaScript": [r"\bjavascript\b", r"\bnode\.?js\b"],
            "Rust": [r"\brust\b"],
            "Kotlin": [r"\bkotlin\b"],
        }.items():
            if any(re.search(pattern, text, re.I) for pattern in keywords):
                techs.append(lang)
        
        # Frameworks
        for framework, keywords in {
            "Spring Boot": [r"\bspring\s+boot\b", r"\bspring\b"],
            "React": [r"\breact\b", r"\breact\.?js\b"],
            "Next.js": [r"\bnext\.?js\b", r"\bnextjs\b"],
            "Angular": [r"\bangular\b"],
            "Vue": [r"\bvue\b", r"\bvue\.?js\b"],
            "Django": [r"\bdjango\b"],
            "FastAPI": [r"\bfastapi\b"],
            "gRPC": [r"\bgrpc\b"],
        }.items():
            if any(re.search(pattern, text, re.I) for pattern in keywords):
                techs.append(framework)
        
        # Cloud platforms
        for platform, keywords in {
            "AWS": [r"\baws\b", r"amazon web services"],
            "GCP": [r"\bgcp\b", r"google cloud"],
            "Azure": [r"\bazure\b"],
            "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
            "Docker": [r"\bdocker\b"],
        }.items():
            if any(re.search(pattern, text, re.I) for pattern in keywords):
                techs.append(platform)
        
        # Data & tools
        for tool, keywords in {
            "Kafka": [r"\bkafka\b"],
            "PostgreSQL": [r"\bpostgres(?:ql)?\b"],
            "MongoDB": [r"\bmongodb\b"],
            "Redis": [r"\bredis\b"],
            "Elasticsearch": [r"\belasticsearch\b"],
            "Splunk": [r"\bsplunk\b"],
            "Git": [r"\bgit\b"],
        }.items():
            if any(re.search(pattern, text, re.I) for pattern in keywords):
                techs.append(tool)
        
        return techs
    
    def _determine_domain(self, title: str, description: str) -> str:
        """Determine the primary domain of the job."""
        full_text = f"{title} {description}"
        
        # Check title first (most accurate)
        if re.search(r"frontend|\bui\b|javascript|react|angular", title, re.I):
            return "frontend"
        if re.search(r"fullstack|full-stack", title, re.I):
            return "fullstack"
        if re.search(r"data engineer|etl|warehouse|pipeline", title, re.I):
            return "data"
        if re.search(r"sre|reliability|devops|infra", title, re.I):
            return "reliability"
        if re.search(r"backend|api|microservice", title, re.I):
            return "backend"
        
        # Check description
        backend_score = len(re.findall(r"backend|api|microservice|spring|golang", full_text, re.I))
        frontend_score = len(re.findall(r"frontend|react|ui|javascript", full_text, re.I))
        data_score = len(re.findall(r"data|pipeline|kafka|etl|warehouse", full_text, re.I))
        reliability_score = len(re.findall(r"kubernetes|docker|monitoring|incident", full_text, re.I))
        
        scores = {
            "backend": backend_score,
            "frontend": frontend_score,
            "data": data_score,
            "reliability": reliability_score,
        }
        
        return max(scores, key=scores.get) if max(scores.values()) > 0 else "backend"
    
    def _extract_yoe(self, text: str) -> float:
        """Extract years of experience requirement from text."""
        # Look for patterns like "2-3 years", "2+ years", etc.
        patterns = [
            (r"(\d+)\s*\+\s*years", lambda m: float(m.group(1)) + 2),
            (r"(\d+)\s*-\s*(\d+)\s*years", lambda m: (float(m.group(1)) + float(m.group(2))) / 2),
            (r"(\d+)\s*years", lambda m: float(m.group(1))),
        ]
        
        for pattern, extract in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                return extract(match)
        
        return 2.0  # Default assumption
    
    def _find_matching_projects(self, domain: str, technologies: List[str]) -> List[str]:
        """Find Amadeus projects that match the job domain and technologies."""
        matching = []
        
        # Get domain-based projects
        domain_projects = get_project_for_domain(domain)
        for project in domain_projects:
            matching.append(project.get("title", ""))
        
        # Find tech-based projects
        for project_key, project in self.projects.items():
            project_techs = set(project.get("technologies", []))
            job_techs = set(technologies)
            
            if project_techs & job_techs:
                matching.append(project.get("title", ""))
        
        return list(set(matching))[:3]  # Top 3
    
    def _calculate_match_score(
        self, 
        required_techs: List[str],
        optional_techs: List[str],
        domain: str,
        yoe_required: float
    ) -> float:
        """Calculate match score (0-100) based on skills and experience."""
        score = 0
        
        # Technology matching (60% of score)
        yoe_scores = []
        for tech in required_techs:
            yoe = YOE_BY_TECHNOLOGY.get(tech, 0)
            yoe_scores.append(min(yoe / max(yoe_required, 1), 1.0) * 100)
        
        if yoe_scores:
            tech_score = sum(yoe_scores) / len(yoe_scores)
            score += tech_score * 0.6
        
        # Domain expertise (30% of score)
        if domain in self.domains:
            domain_projects = get_project_for_domain(domain)
            if domain_projects:
                score += 100 * 0.3
            else:
                score += 70 * 0.3
        
        # YOE fit (10% of score)
        ashish_yoe = 2.5
        if yoe_required <= ashish_yoe + 1:
            score += 100 * 0.1
        elif yoe_required <= ashish_yoe + 1.5:
            score += 70 * 0.1
        
        return min(score, 100)
    
    def _check_yoe_fit(self, yoe_required: float) -> bool:
        """Check if Ashish's YOE fits the job requirement."""
        # Ashish has 2.5 YOE, can apply to jobs requiring up to 3-4 years
        ashish_yoe = 2.5
        return yoe_required <= ashish_yoe + 1.5
    
    def _get_recommendation(
        self,
        domain: str,
        matching_projects: List[str],
        required_techs: List[str]
    ) -> str:
        """Get recommendation for resume tailoring."""
        if not matching_projects:
            return f"Highlight {domain} experience and {', '.join(required_techs[:2])}"
        
        project = matching_projects[0]
        techs = ", ".join(required_techs[:2])
        return f"Lead with {project} - emphasize {techs} work"
    
    def _find_concerns(self, required_techs: List[str], yoe_required: float) -> List[str]:
        """Find any potential concerns or gaps."""
        concerns = []
        ashish_yoe = 2.5
        
        if yoe_required > ashish_yoe + 1:
            concerns.append(f"YOE requirement ({yoe_required:.1f}) exceeds Ashish's ({ashish_yoe})")
        
        for tech in required_techs:
            if YOE_BY_TECHNOLOGY.get(tech, 0) == 0:
                concerns.append(f"No experience with {tech}")
        
        return concerns
    
    def _extract_keywords(self, text: str) -> List[str]:
        """Extract key terms from job description."""
        # Look for capitalized technical terms
        keywords = re.findall(r'\b[A-Z][a-zA-Z0-9+#]*(?:\s*[A-Z][a-zA-Z0-9+#]*)*\b', text)
        # Also get common technical terms
        keywords += re.findall(r'\b(?:microservice|pipeline|rest|api|event-driven|cloud|distributed|latency|optimization)\b', text, re.I)
        return list(set(keywords))[:10]


class MCPPortalIntelligence:
    """Intelligent portal detection using MCP."""
    
    def __init__(self):
        self.known_patterns = {
            "amazon": {
                "url_patterns": [r"amazon\.com", r"amazon\.jobs"],
                "login_indicators": [r"sign in", r"log in", r"email", r"password"],
                "auth_indicators": [r"sign out", r"log out", r"my jobs", r"dashboard"],
            },
            "linkedin": {
                "url_patterns": [r"linkedin\.com"],
                "login_indicators": [r"sign in", r"log in"],
                "auth_indicators": [r"sign out", r"profile", r"dashboard"],
            },
            "google": {
                "url_patterns": [r"careers\.google\.com", r"google\.com/careers"],
                "login_indicators": [r"sign in", r"log in"],
                "auth_indicators": [r"sign out", r"profile"],
            },
        }
    
    def analyze_portal(self, url: str, page_content: str) -> Dict[str, Any]:
        """
        Intelligently analyze a portal and its requirements.
        
        Returns:
        {
            "portal_name": str,
            "requires_login": bool,
            "login_method": str,  # email, google, linkedin, etc.
            "form_type": str,  # application, job_search, profile
            "confidence": float,  # 0-1
            "recommendations": [str],
        }
        """
        result = {
            "url": url,
            "portal_name": "unknown",
            "requires_login": self._check_login_required(url, page_content),
            "login_method": self._detect_login_method(page_content),
            "form_type": self._detect_form_type(page_content),
            "confidence": 0.0,
            "recommendations": [],
        }
        
        # Identify portal
        for portal, patterns in self.known_patterns.items():
            if any(re.search(p, url, re.I) for p in patterns["url_patterns"]):
                result["portal_name"] = portal
                result["confidence"] = 0.95
                break
        
        if result["requires_login"] and result["login_method"]:
            result["recommendations"].append(
                f"Use {result['login_method']} to authenticate"
            )
        
        return result
    
    def _check_login_required(self, url: str, content: str) -> bool:
        """Check if login is required."""
        # Look for login-related content
        has_login_ui = re.search(
            r"sign\s*in|log\s*in|email|password|credential",
            content,
            re.I
        )
        
        # Check for auth indicators (already logged in)
        has_auth = re.search(
            r"sign\s*out|log\s*out|my\s*jobs|dashboard|profile",
            content,
            re.I
        )
        
        return has_login_ui is not None and has_auth is None
    
    def _detect_login_method(self, content: str) -> Optional[str]:
        """Detect login method (email, Google, LinkedIn, etc.)."""
        if re.search(r"continue with google|google sign", content, re.I):
            return "google"
        if re.search(r"continue with linkedin|linkedin sign", content, re.I):
            return "linkedin"
        if re.search(r"email|@", content, re.I):
            return "email"
        
        return None
    
    def _detect_form_type(self, content: str) -> str:
        """Detect what type of form/page this is."""
        if re.search(r"apply|submit|upload", content, re.I):
            return "application"
        if re.search(r"search|find|filter", content, re.I):
            return "job_search"
        if re.search(r"profile|resume|upload", content, re.I):
            return "profile"
        
        return "unknown"


class MCPResumeOptimizer:
    """Optimize resume tailoring using MCP intelligence."""
    
    def __init__(self):
        self.projects = AMADEUS_PROJECTS
        self.domains = DOMAIN_EXPERTISE
    
    def optimize_for_job(self, job_analysis: Dict[str, Any]) -> Dict[str, Any]:
        """
        Generate optimized resume content for a specific job.
        
        Returns:
        {
            "profile": str,
            "highlighted_skills": [str],
            "projects_to_highlight": [str],
            "keywords_to_emphasize": [str],
            "tone": str,  # professional, technical, leader
        }
        """
        domain = job_analysis.get("domain", "backend")
        required_techs = job_analysis.get("required_technologies", [])
        keywords = job_analysis.get("keywords", [])
        
        return {
            "domain": domain,
            "profile": self._generate_profile(domain, required_techs),
            "highlighted_skills": self._select_skills(domain, required_techs),
            "projects_to_highlight": self._select_projects(domain, required_techs),
            "keywords_to_emphasize": keywords[:5],
            "tone": self._determine_tone(domain),
        }
    
    def _generate_profile(self, domain: str, technologies: List[str]) -> str:
        """Generate role-specific profile statement."""
        profiles = {
            "backend": f"Software Development Engineer specializing in {technologies[0] if technologies else 'backend'} microservices and APIs",
            "frontend": f"Software Development Engineer building production web applications with {technologies[0] if technologies else 'React'}",
            "fullstack": f"Full-Stack Software Development Engineer with expertise in both frontend and backend systems",
            "data": f"Data-focused Software Development Engineer building event-driven pipelines and data systems",
            "reliability": f"Software Development Engineer focused on production reliability, observability, and incident automation",
        }
        
        return profiles.get(domain, f"Software Development Engineer")
    
    def _select_skills(self, domain: str, technologies: List[str]) -> List[str]:
        """Select skills to highlight based on domain."""
        # Get domain expertise
        domain_obj = self.domains.get(domain, {})
        domain_techs = set(domain_obj.get("technologies", []))
        
        # Prioritize required technologies
        highlighted = []
        for tech in technologies:
            if tech in domain_techs:
                highlighted.append(tech)
        
        # Add domain technologies
        highlighted += [t for t in domain_techs if t not in highlighted]
        
        return highlighted[:8]  # Top 8
    
    def _select_projects(self, domain: str, technologies: List[str]) -> List[str]:
        """Select Amadeus projects most relevant to the job."""
        projects = get_project_for_domain(domain)
        
        # Score projects by technology match
        scored = []
        for project in projects:
            project_techs = set(project.get("technologies", []))
            job_techs = set(technologies)
            match_count = len(project_techs & job_techs)
            scored.append((project.get("title", ""), match_count))
        
        # Sort by match count
        scored.sort(key=lambda x: x[1], reverse=True)
        
        return [title for title, _ in scored[:3]]
    
    def _determine_tone(self, domain: str) -> str:
        """Determine resume tone based on domain."""
        if domain in ["reliability", "infrastructure"]:
            return "leader"  # SRE/DevOps roles value leadership
        if domain == "data":
            return "technical"  # Data roles value technical depth
        return "professional"


# Singleton instances
_job_analyzer = None
_portal_intelligence = None
_resume_optimizer = None

def get_job_analyzer() -> MCPJobAnalyzer:
    global _job_analyzer
    if _job_analyzer is None:
        _job_analyzer = MCPJobAnalyzer()
    return _job_analyzer

def get_portal_intelligence() -> MCPPortalIntelligence:
    global _portal_intelligence
    if _portal_intelligence is None:
        _portal_intelligence = MCPPortalIntelligence()
    return _portal_intelligence

def get_resume_optimizer() -> MCPResumeOptimizer:
    global _resume_optimizer
    if _resume_optimizer is None:
        _resume_optimizer = MCPResumeOptimizer()
    return _resume_optimizer

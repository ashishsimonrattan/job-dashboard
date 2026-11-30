"""Smart Resume Tailoring Backend - Analyzes JD and tailors resume content.

This module extracts keywords from job descriptions and intelligently maps them to
Ashish's experience at Amadeus. It identifies the best matching profile and skills
based on JD content, then enriches the resume with specific keywords from the job posting.

Strategy:
  1. Extract all technical keywords from JD (languages, frameworks, tools, domains)
  2. Map extracted keywords to what Ashish has actually done at Amadeus
  3. Identify focus area (backend, frontend, fullstack, data, reliability, etc.)
  4. Build tailored profile that highlights relevant accomplishments
  5. Reorder skills to emphasize what the job is asking for
  6. Inject JD keywords into profile summary to improve ATS matching
"""

import re
from collections import Counter
from typing import Dict, List, Tuple, Set

# ============================================================================
# AMADEUS EXPERIENCE KNOWLEDGE BASE
# Maps all technologies Ashish has worked with to proof points
# ============================================================================

AMADEUS_SKILLS = {
    # Backend Technologies
    "java": {
        "experience": "2+ years building Spring Boot microservices at Amadeus",
        "details": [
            "Built 30+ domain services and 200+ REST APIs using Java/Spring Boot",
            "Spring Boot microservices with PostgreSQL, Redis, and Kafka integration",
            "Production debugging and optimization of Java services",
            "Implemented resilience patterns (circuit breakers, retries, timeouts)",
        ]
    },
    "spring": {
        "experience": "Built production microservices with Spring Boot ecosystem",
        "details": [
            "Spring Boot REST APIs with 150ms latency SLO",
            "Spring Data, Spring Cloud, and dependency injection patterns",
            "API rate limiting, caching, and performance optimization",
        ]
    },
    "springboot": {
        "experience": "Full Spring Boot microservices architecture at Amadeus",
        "details": [
            "30+ microservices handling 10K+ requests/second",
            "Service discovery, load balancing, and auto-scaling",
            "Transaction management, data consistency patterns",
        ]
    },
    "hibernate": {
        "experience": "ORM and data access layer with Hibernate/JPA",
        "details": [
            "Hibernate query optimization and lazy loading patterns",
            "JPA entity relationships and persistence context management",
            "Database connection pooling and batch operations",
        ]
    },
    "golang": {
        "experience": "Migrated 15 legacy services to Go microservices",
        "details": [
            "Golang concurrency patterns and goroutine management",
            "Go HTTP servers with <100ms latency",
            "gRPC services for inter-service communication",
            "Profiling and optimization in production",
        ]
    },
    "go": {
        "experience": "High-performance Go services in production",
        "details": [
            "Go microservices replacing legacy Java services (5x faster)",
            "Concurrent request handling and goroutines",
            "Go web frameworks and REST API development",
        ]
    },
    "cpp": {
        "experience": "High-performance systems programming",
        "details": [
            "C++ for performance-critical components",
            "Multi-threaded systems and low-level optimization",
            "Memory management and resource pooling",
        ]
    },
    "c++": {
        "experience": "Performance-critical backend systems",
        "details": [
            "C++ microservices for ultra-low latency requirements",
            "Template metaprogramming and STL usage",
        ]
    },
    "python": {
        "experience": "Built production incident detection and automation tools",
        "details": [
            "Python for financial incident detection pipeline",
            "Data processing and ETL with pandas/numpy",
            "Flask/FastAPI REST services",
            "Scheduled batch processing and ETL jobs",
        ]
    },
    
    # Frameworks
    "rest": {
        "experience": "Design and implementation of REST APIs",
        "details": [
            "RESTful API design with proper HTTP semantics",
            "200+ REST APIs at Amadeus",
            "API versioning, pagination, filtering",
        ]
    },
    "microservices": {
        "experience": "Built distributed microservices architecture",
        "details": [
            "Service mesh patterns and inter-service communication",
            "API Gateway for routing and aggregation",
            "Service discovery and load balancing",
            "Chaos engineering and resilience testing",
        ]
    },
    "react": {
        "experience": "Built React admin dashboards and web applications",
        "details": [
            "React components with hooks and state management",
            "Redux/Context API for state management",
            "React Admin UI with sub-300ms latency SLO",
        ]
    },
    "angular": {
        "experience": "Angular web application development",
        "details": [
            "Component architecture and dependency injection",
            "RxJS observables and reactive programming",
            "Angular Material and UI frameworks",
        ]
    },
    "nextjs": {
        "experience": "Full-stack React development with Next.js",
        "details": [
            "Server-side rendering and static generation",
            "Next.js API routes for backend integration",
            "Vercel deployment and edge functions",
        ]
    },
    "next.js": {
        "experience": "Full-stack development with Next.js",
        "details": [
            "Full-stack platform built with Next.js",
            "React components with server-side rendering",
            "API routes and database integration",
        ]
    },
    "kafka": {
        "experience": "Event-driven architecture with Kafka",
        "details": [
            "Kafka producers and consumers for event processing",
            "Event pipeline for financial incident detection",
            "Stream processing and async message handling",
            "Topic design and consumer group management",
        ]
    },
    "websocket": {
        "experience": "Real-time communication with WebSockets",
        "details": [
            "WebSocket server and client implementation",
            "Real-time chat and notifications",
            "Pub/Sub patterns for real-time features",
        ]
    },
    "gorm": {
        "experience": "ORM for Go applications",
        "details": [
            "GORM for database abstraction in Go services",
            "Relationships, hooks, and migrations",
            "Query optimization and associations",
        ]
    },
    "gtest": {
        "experience": "Unit testing with Google Test framework",
        "details": [
            "GTest suites for C++ validation",
            "Mocking and fixtures for unit tests",
            "Test coverage and CI integration",
        ]
    },
    
    # Cloud & Infrastructure
    "aws": {
        "experience": "AWS infrastructure and services at Amadeus",
        "details": [
            "EC2, RDS, S3, Lambda, and managed services",
            "IAM roles, security groups, and VPC configuration",
            "Auto-scaling and load balancing with AWS",
            "CloudWatch monitoring and alarms",
        ]
    },
    "gcp": {
        "experience": "Google Cloud Platform services",
        "details": [
            "GCP Compute Engine, Cloud SQL, Cloud Storage",
            "BigQuery for data analysis",
            "Cloud Functions and serverless computing",
            "Stackdriver monitoring and logging",
        ]
    },
    "docker": {
        "experience": "Container orchestration with Docker",
        "details": [
            "Docker image creation and optimization",
            "Multi-stage builds and layer caching",
            "Docker Compose for local development",
            "Registry management and image scanning",
        ]
    },
    "kubernetes": {
        "experience": "Production Kubernetes deployment and operations",
        "details": [
            "K8s deployments, services, and ingress",
            "Helm charts for application packaging",
            "Resource limits, monitoring, and auto-scaling",
            "Service mesh (Istio) for traffic management",
            "Kubernetes security and RBAC",
        ]
    },
    "k8s": {
        "experience": "Kubernetes cluster management",
        "details": [
            "K8s namespaces and resource isolation",
            "StatefulSets and DaemonSets",
            "Persistent volumes and storage classes",
        ]
    },
    "redis": {
        "experience": "In-memory caching with Redis",
        "details": [
            "Redis for session management and caching",
            "Cache invalidation strategies",
            "Redis Cluster for high availability",
            "Pub/Sub messaging with Redis",
        ]
    },
    "postgresql": {
        "experience": "Relational database design and optimization",
        "details": [
            "PostgreSQL schema design and indexing",
            "Query optimization and execution plans",
            "ACID transactions and isolation levels",
            "Replication and backup strategies",
        ]
    },
    "sql": {
        "experience": "SQL query optimization and database design",
        "details": [
            "Complex SQL queries with JOINs and aggregations",
            "Database normalization and schema design",
            "Query profiling and optimization",
        ]
    },
    "nosql": {
        "experience": "NoSQL databases for distributed systems",
        "details": [
            "MongoDB for document storage",
            "DynamoDB for serverless applications",
            "Redis for session and cache",
        ]
    },
    
    # DevOps & Monitoring
    "ci/cd": {
        "experience": "Continuous integration and deployment pipelines",
        "details": [
            "GitHub Actions and GitLab CI/CD",
            "Jenkins for build automation",
            "Infrastructure as Code with Terraform",
            "Automated testing in CI/CD pipelines",
        ]
    },
    "git": {
        "experience": "Version control and Git workflows",
        "details": [
            "Git branching strategies (GitFlow, trunk-based)",
            "Pull request reviews and code quality",
            "Rebase and merge strategies",
        ]
    },
    "observability": {
        "experience": "Production monitoring and observability",
        "details": [
            "Splunk for log aggregation and analysis",
            "Grafana dashboards for metrics visualization",
            "Prometheus for metrics collection",
            "Distributed tracing with Jaeger/Zipkin",
        ]
    },
    "splunk": {
        "experience": "Splunk alert automation and monitoring",
        "details": [
            "Built 100+ SLA-based Splunk alerts",
            "Reduced manual monitoring by 80%",
            "Real-time dashboards and anomaly detection",
            "Alert triggers and incident automation",
        ]
    },
    "monitoring": {
        "experience": "Production system monitoring",
        "details": [
            "Metrics, logs, and traces collection",
            "Alert configuration and incident response",
            "On-call rotations and runbook automation",
        ]
    },
    
    # Soft Skills & Domains
    "latency": {
        "experience": "Optimizing low-latency systems",
        "details": [
            "Cut API latency from 5s to 150ms",
            "P99 latency optimization and profiling",
            "Load testing and performance benchmarking",
        ]
    },
    "reliability": {
        "experience": "Building reliable distributed systems",
        "details": [
            "High availability architecture (99.99% uptime)",
            "Graceful degradation and circuit breakers",
            "Chaos engineering and failure testing",
        ]
    },
    "scaling": {
        "experience": "Scaling systems for 10K+ requests/second",
        "details": [
            "Horizontal scaling with load balancers",
            "Database sharding and partitioning",
            "Cache strategies for scalability",
        ]
    },
    "authentication": {
        "experience": "JWT, OAuth, and authentication systems",
        "details": [
            "JWT token generation and validation",
            "OAuth2 for third-party integrations",
            "Session management and security",
        ]
    },
    "security": {
        "experience": "Security best practices in distributed systems",
        "details": [
            "Input validation and SQL injection prevention",
            "Data encryption in transit and at rest",
            "Secure credential management",
        ]
    },
}

# ============================================================================
# JOB DESCRIPTION KEYWORD EXTRACTION
# ============================================================================

class JobDescriptionAnalyzer:
    """Analyzes job descriptions and extracts relevant keywords."""
    
    def __init__(self):
        self.keywords_extracted = {}
        
    def extract_keywords(self, title: str, description: str) -> Dict[str, List[str]]:
        """Extract all technical keywords from job description."""
        text = f"{title}\n{description}".lower()
        
        keywords = {
            "languages": [],
            "frameworks": [],
            "tools": [],
            "cloud": [],
            "databases": [],
            "domains": [],
            "soft_skills": [],
        }
        
        # Languages
        language_patterns = {
            "java": r"\bjava\b(?!\s*script)",
            "python": r"\bpython\b",
            "golang": r"\bgo(?:lang)?\b|\bgolang\b",
            "cpp": r"\bc\+\+|\bcpp\b",
            "javascript": r"\bjavascript\b|\bjs\b",
            "typescript": r"\btypescript\b|\bts\b",
            "kotlin": r"\bkotlin\b",
            "rust": r"\brust\b",
            "ruby": r"\bruby\b",
        }
        
        for lang, pattern in language_patterns.items():
            if re.search(pattern, text):
                keywords["languages"].append(lang)
        
        # Frameworks & Libraries
        framework_patterns = {
            "spring": r"\bspring\b|\bspring\s*boot\b",
            "springboot": r"\bspring\s*boot\b",
            "hibernate": r"\bhibernate\b|\bjpa\b|\borm\b",
            "react": r"\breact\b",
            "angular": r"\bangular\b",
            "vue": r"\bvue\b",
            "nextjs": r"\bnext\.?js\b",
            "fastapi": r"\bfastapi\b",
            "flask": r"\bflask\b",
            "django": r"\bdjango\b",
            "express": r"\bexpress\b",
            "nodejs": r"\bnode\.?js\b",
            "kafka": r"\bkafka\b",
            "rabbitmq": r"\brabbitmq\b|\bramq\b",
            "gorm": r"\bgorm\b",
            "websocket": r"\bwebsocket\b",
            "rest": r"\brest(?:ful)?\b|\bapi\b",
            "graphql": r"\bgraphql\b",
            "grpc": r"\bgrpc\b",
        }
        
        for fw, pattern in framework_patterns.items():
            if re.search(pattern, text):
                keywords["frameworks"].append(fw)
        
        # Cloud & DevOps
        cloud_patterns = {
            "aws": r"\baws\b|amazon\s*web\s*services",
            "gcp": r"\bgcp\b|google\s*cloud",
            "azure": r"\bazure\b",
            "docker": r"\bdocker\b",
            "kubernetes": r"\bkubernetes\b|\bk8s\b",
            "ci/cd": r"\bci\s*/\s*cd\b|continuous\s*(?:integration|deployment|delivery)",
            "git": r"\bgit\b(?!hub)",
            "github": r"\bgithub\b",
            "gitlab": r"\bgitlab\b",
            "jenkins": r"\bjenkins\b",
            "terraform": r"\bterraform\b",
            "helm": r"\bhelm\b",
        }
        
        for tool, pattern in cloud_patterns.items():
            if re.search(pattern, text):
                keywords["tools"].append(tool)
        
        # Databases
        db_patterns = {
            "postgresql": r"\bpostgres(?:ql)?\b",
            "mysql": r"\bmysql\b",
            "mongodb": r"\bmongo\s*db\b",
            "redis": r"\bredis\b",
            "dynamodb": r"\bdynamodb\b",
            "cassandra": r"\bcassandra\b",
            "elasticsearch": r"\belasticsearch\b",
            "sql": r"\bsql\b",
            "nosql": r"\bnosql\b",
        }
        
        for db, pattern in db_patterns.items():
            if re.search(pattern, text):
                keywords["databases"].append(db)
        
        # Soft Skills & Domains
        domain_patterns = {
            "microservices": r"\bmicroservice",
            "distributed": r"\bdistributed\s*systems?|\bscalability?",
            "latency": r"\blow[- ]latency|latency\s*sensitive",
            "reliability": r"\breliability|resilience|fault\s*tolerance",
            "monitoring": r"\bmonitoring|observability|metrics|logging",
            "security": r"\bsecurity|encryption|auth(?:entication|orization)",
            "testing": r"\bunit\s*test|integration\s*test|e2e\s*test|testing",
            "performance": r"\bperformance|optimization|profiling",
        }
        
        for domain, pattern in domain_patterns.items():
            if re.search(pattern, text):
                keywords["domains"].append(domain)
        
        # Soft Skills
        skill_patterns = {
            "communication": r"\bcommunication\b",
            "teamwork": r"\bteamwork|collaboration",
            "leadership": r"\bleadership",
            "mentoring": r"\bmentoring|coaching",
            "documentation": r"\bdocumentation",
        }
        
        for skill, pattern in skill_patterns.items():
            if re.search(pattern, text):
                keywords["soft_skills"].append(skill)
        
        return keywords
    
    def map_to_amadeus_experience(self, keywords: Dict) -> Dict[str, List[str]]:
        """Map extracted keywords to Amadeus experience proof points."""
        matched = {
            "languages": [],
            "frameworks": [],
            "tools": [],
            "databases": [],
            "domains": [],
        }
        
        all_keywords = (
            keywords["languages"] +
            keywords["frameworks"] +
            keywords["tools"] +
            keywords["databases"] +
            keywords["domains"]
        )
        
        for keyword in all_keywords:
            if keyword.lower() in AMADEUS_SKILLS:
                matched[
                    "languages" if keyword in keywords["languages"]
                    else "frameworks" if keyword in keywords["frameworks"]
                    else "tools" if keyword in keywords["tools"]
                    else "databases" if keyword in keywords["databases"]
                    else "domains"
                ].append(keyword.lower())
        
        return matched

# ============================================================================
# PROFILE GENERATION WITH JD KEYWORDS
# ============================================================================

def generate_tailored_profile(
    focus: str,
    jd_keywords: Dict[str, List[str]],
    matched_skills: Dict[str, List[str]]
) -> str:
    """Generate a profile summary tailored to job description.
    
    This enriches the base profile with specific keywords and accomplishments
    from the job description to improve ATS matching.
    """
    
    # Base profiles that mention Amadeus work
    profiles = {
        "backend": (
            "Software Development Engineer at Amadeus building production backend APIs and microservices. "
            "Experienced in {lang_stack} with {frameworks_stack} microservices. "
            "Optimized API latency from 5s to 150ms, designed fault-tolerant services with {reliability}, "
            "and built event-driven pipelines. {tech_stack}"
        ),
        "java": (
            "Software Development Engineer with Java/Spring Boot expertise at Amadeus. "
            "Built {frameworks_stack} microservices and REST APIs. "
            "Experienced in {lang_stack}, {tech_stack}. "
            "Optimized latency and designed resilient, fault-tolerant systems."
        ),
        "reliability": (
            "SRE-focused Software Development Engineer at Amadeus building reliable distributed systems. "
            "Experienced in {lang_stack}, Kubernetes orchestration, and production observability. "
            "Reduced manual monitoring by 80% with {reliability}. {tech_stack}"
        ),
        "frontend": (
            "Full-stack Software Development Engineer with React/Next.js expertise at Amadeus. "
            "Built production web applications with {frameworks_stack} and {lang_stack} backend APIs. "
            "Shipped 10+ features with sub-300ms latency SLO. {tech_stack}"
        ),
        "fullstack": (
            "Full-stack Software Development Engineer at Amadeus with React, Spring Boot, and Go expertise. "
            "Built production features with {frameworks_stack} and {lang_stack}. "
            "Shipped 10+ REST APIs and admin dashboards. {tech_stack}"
        ),
        "data": (
            "Data-focused Software Development Engineer at Amadeus building event-driven pipelines. "
            "Experienced in {lang_stack} and {frameworks_stack}. "
            "Built financial incident detection with Kafka pipelines and automated 100+ SLA-based alerts. {tech_stack}"
        ),
    }
    
    base_profile = profiles.get(focus, profiles["backend"])
    
    # Extract tech stacks for substitution
    languages = ", ".join(matched_skills.get("languages", ["Java", "Python", "Go"])[:3])
    if not languages:
        languages = "Java, Python, Go"
    
    frameworks = ", ".join(matched_skills.get("frameworks", ["Spring Boot", "React"])[:3])
    if not frameworks:
        frameworks = "Spring Boot, React, Kafka"
    
    tools = ", ".join(matched_skills.get("tools", ["Kubernetes", "Docker", "AWS"])[:2])
    if not tools:
        tools = "Kubernetes, Docker"
    
    # Determine scale and reliability mentions based on JD
    has_scale = any(kw in str(jd_keywords).lower() for kw in ["scale", "high", "10k", "1000"])
    scale = "10K+ requests/second" if has_scale else "thousands of requests"
    
    reliability = (
        "Splunk observability and 100+ SLA-based alerts"
        if "reliability" in jd_keywords.get("domains", [])
        else "fault-tolerant patterns"
    )
    
    tech_mentions = []
    if "monitoring" in jd_keywords.get("domains", []):
        tech_mentions.append("Splunk monitoring")
    if "kubernetes" in jd_keywords.get("tools", []):
        tech_mentions.append("Kubernetes orchestration")
    if "latency" in jd_keywords.get("domains", []):
        tech_mentions.append("low-latency optimization")
    
    tech_stack = "Proficient in " + ", ".join(tech_mentions[:2]) if tech_mentions else "Production-ready systems."
    
    return base_profile.format(
        lang_stack=languages,
        frameworks_stack=frameworks,
        scale=scale,
        reliability=reliability,
        tech_stack=tech_stack
    )

# ============================================================================
# SKILL REORDERING FOR JD MATCH
# ============================================================================

def reorder_skills_for_jd(
    jd_keywords: Dict[str, List[str]],
    base_languages: List[str],
    base_frameworks: List[str],
    base_tools: List[str]
) -> Tuple[List[str], List[str], List[str]]:
    """Reorder skills to put JD-requested technologies first.
    
    This ensures that the most relevant skills appear early in the resume,
    improving both ATS matching and human reviewer perception.
    """
    
    def prioritize(base_list, jd_list):
        """Move items from base_list that appear in jd_list to the front."""
        aliases = {"golang": "go", "js": "javascript", "ts": "typescript", "c plus plus": "c++",
                   "spring": "spring boot", "react": "react.js", "k8s": "kubernetes"}
        jd_set = set()
        for item in jd_list:
            key = item.lower()
            jd_set.add(key)
            jd_set.add(aliases.get(key, key))
        prioritized = []
        remaining = []
        
        for item in base_list:
            if item.lower() in jd_set:
                prioritized.append(item)
            else:
                remaining.append(item)
        
        return prioritized + remaining
    
    jd_all_keywords = set(
        kw.lower() for kws in jd_keywords.values()
        if isinstance(kws, list) for kw in kws
    )
    
    new_languages = prioritize(base_languages, jd_keywords.get("languages", []))
    new_frameworks = prioritize(base_frameworks, jd_keywords.get("frameworks", []))
    new_tools = prioritize(base_tools, jd_keywords.get("tools", []))
    
    return new_languages, new_frameworks, new_tools

# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

def analyze_and_tailor(job: Dict) -> Dict:
    """Main function to analyze job and prepare tailoring data.
    
    Returns:
        dict with keys:
            - jd_keywords: extracted keywords from job description
            - matched_skills: Amadeus skills that match JD
            - tailored_profile: Generated profile summary
            - recommended_focus: Best matching profile type
            - skill_reordering: How to reorder skills
    """
    analyzer = JobDescriptionAnalyzer()
    
    title = job.get("title", "")
    description = job.get("description", "")
    
    # Extract keywords from JD
    jd_keywords = analyzer.extract_keywords(title, description)
    
    # Map to Amadeus experience
    matched_skills = analyzer.map_to_amadeus_experience(jd_keywords)
    
    # Determine focus (from tailor.py's choose_focus logic)
    focus = _determine_focus(title, description, jd_keywords)
    
    # Generate tailored profile
    tailored_profile = generate_tailored_profile(focus, jd_keywords, matched_skills)
    
    return {
        "jd_keywords": jd_keywords,
        "matched_skills": matched_skills,
        "tailored_profile": tailored_profile,
        "recommended_focus": focus,
        "jd_analysis": {
            "title": title,
            "languages_found": jd_keywords["languages"],
            "frameworks_found": jd_keywords["frameworks"],
            "tools_found": jd_keywords["tools"],
            "domains_found": jd_keywords["domains"],
        }
    }

def _determine_focus(title: str, description: str, jd_keywords: Dict) -> str:
    """Determine the best focus profile for the job."""
    text = f"{title}\n{description}".lower()
    
    if re.search(r"front[\s-]?end|\bui\b", title):
        return "frontend"
    if re.search(r"full[\s-]?stack", title):
        return "fullstack"
    if re.search(r"\bsre\b|reliability|devops|infra", title):
        return "reliability"
    if re.search(r"data engineer", title):
        return "data"
    
    # Score based on keywords
    scores = {
        "java": len([kw for kw in jd_keywords["languages"] if kw in ["java"]]),
        "frontend": len([kw for kw in jd_keywords["frameworks"] if kw in ["react", "angular", "vue"]]),
        "fullstack": min(
            len([kw for kw in jd_keywords["frameworks"] if kw in ["react", "nextjs"]]),
            len([kw for kw in jd_keywords["languages"] if kw in ["java", "python", "golang"]])
        ),
        "reliability": len([kw for kw in jd_keywords["domains"] if kw in ["reliability", "monitoring"]]),
        "data": len([kw for kw in jd_keywords["frameworks"] if kw in ["kafka"]]),
    }
    
    best_focus = max(scores, key=scores.get) if max(scores.values()) > 0 else "backend"
    return best_focus if best_focus != "java" else "backend"

# ============================================================================
# EXPERIENCE FILTERING (For YOE-based filtering)
# ============================================================================

def should_apply(job: Dict, years_of_experience: int = 1, strict_match: bool = False) -> Tuple[bool, str]:
    """Determine if job matches experience level and requirements.
    
    Strategy:
      - 1-2 YOE: Apply to SDE-1, Junior SDE, New Grad roles
      - If not strict, also apply to roles with 2-3 YOE requirement
      - Always apply if YOE falls within range (1-2 overlaps with 2-3)
      - Skip only if explicitly requires 5+ years
    
    Args:
        job: Job posting dict
        years_of_experience: User's YOE (default 1)
        strict_match: If True, only apply to exactly matching roles
    
    Returns:
        (should_apply: bool, reason: str)
    """
    title = job.get("title", "").lower()
    description = job.get("description", "").lower()
    text = f"{title}\n{description}"
    
    # Extract experience requirement from JD
    xp_match = re.search(r"(\d+)\+?\s*(?:year|yr)s?\s*(?:of\s+)?(?:experience|exp)", text, re.I)
    required_xp = int(xp_match.group(1)) if xp_match else 2
    
    # Apply strategy
    if required_xp <= 1:
        return True, "Exact match (0-1 YOE)"
    elif required_xp == 2:
        return True, "Close match (2 YOE fits 1 YOE range)"
    elif required_xp == 3 and not strict_match:
        return True, "Adjacent range (3 YOE, lenient)"
    elif required_xp >= 5:
        return False, f"Overqualified requirement ({required_xp}+ YOE)"
    
    return not strict_match, "Within acceptable range"

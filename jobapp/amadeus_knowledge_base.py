"""Amadeus Knowledge Base - Structured representation of Ashish's actual work and achievements.

This is a comprehensive profile of work done at Amadeus that can be referenced by MCP
for intelligent resume tailoring, portal detection, and application decisions.
"""

AMADEUS_PROFILE = {
    "name": "Ashish Simon Rattan",
    "current_company": "Amadeus",
    "years_of_experience": 2.5,
    "work_location": "India",
    "yoe_range": "2-3 years",
}

# Core projects and achievements at Amadeus
AMADEUS_PROJECTS = {
    "incident_detection": {
        "title": "Financial Incident Detection Pipeline",
        "description": "Built automated incident detection system for production financial services",
        "technologies": ["Python", "Kafka", "Pandas", "NumPy", "Splunk"],
        "metrics": ["Reduced manual monitoring by 80%", "100+ SLA-based alerts"],
        "keywords": ["incident detection", "monitoring", "alerting", "automation"],
        "domain": "reliability",
        "impact": "Automated detection of production financial incidents"
    },
    "spring_boot_services": {
        "title": "Spring Boot Microservices Platform",
        "description": "Built 30+ domain services and 200+ REST APIs at Amadeus",
        "technologies": ["Java", "Spring Boot", "PostgreSQL", "Redis", "Kafka"],
        "metrics": ["30+ microservices", "200+ APIs", "150ms latency SLO", "10K+ RPS"],
        "keywords": ["microservices", "REST API", "Spring Boot", "distributed systems"],
        "domain": "backend",
        "impact": "Production platform handling 10K+ requests per second"
    },
    "migration_to_go": {
        "title": "Legacy Service Migration to Go",
        "description": "Migrated 15 legacy services to high-performance Go microservices",
        "technologies": ["Golang", "gRPC", "Docker", "Kubernetes"],
        "metrics": ["15 services migrated", "5x performance improvement", "<100ms latency"],
        "keywords": ["Go", "migration", "microservices", "performance", "concurrency"],
        "domain": "backend",
        "impact": "5x faster services with better resource utilization"
    },
    "latency_optimization": {
        "title": "API Latency Optimization",
        "description": "Cut API latency from ~5s to 150ms through optimization",
        "technologies": ["Java", "Go", "Redis", "PostgreSQL", "Profiling"],
        "metrics": ["Latency: 5s → 150ms", "97% reduction"],
        "keywords": ["latency", "optimization", "performance", "profiling", "caching"],
        "domain": "reliability",
        "impact": "Dramatic improvement in API response times"
    },
    "kafka_pipelines": {
        "title": "Event-Driven Kafka Pipelines",
        "description": "Built Kafka event pipelines for asynchronous processing and cross-service sync",
        "technologies": ["Kafka", "Java", "Python", "Spring Boot"],
        "metrics": ["Asynchronous processing", "Cross-service data consistency"],
        "keywords": ["Kafka", "event-driven", "data pipeline", "asynchronous"],
        "domain": "data",
        "impact": "Reliable event-driven architecture"
    },
    "fullstack_platform": {
        "title": "Full-Stack Social Travel Platform",
        "description": "Built complete full-stack platform with backend APIs and React frontend",
        "technologies": ["React", "Next.js", "Spring Boot", "PostgreSQL", "JWT", "WebSocket"],
        "metrics": ["REST APIs", "React admin pages", "Real-time chat", "JWT/OTP auth"],
        "keywords": ["full-stack", "React", "Next.js", "authentication", "real-time"],
        "domain": "fullstack",
        "impact": "Complete production platform with 10+ shipped features"
    },
    "testing_framework": {
        "title": "GTest Validation Suite",
        "description": "Built comprehensive testing framework for C++ services",
        "technologies": ["C++", "GTest", "Unit Testing"],
        "metrics": ["Comprehensive test coverage"],
        "keywords": ["testing", "GTest", "validation", "quality assurance"],
        "domain": "backend",
        "impact": "Improved code quality and reliability"
    },
    "deployment": {
        "title": "Docker & Kubernetes Deployment",
        "description": "Deployed and managed microservices using Docker and Kubernetes",
        "technologies": ["Docker", "Kubernetes", "k8s", "containerization"],
        "metrics": ["Production deployment", "Auto-scaling", "Service discovery"],
        "keywords": ["Docker", "Kubernetes", "deployment", "infrastructure", "DevOps"],
        "domain": "reliability",
        "impact": "Reliable container orchestration and deployment"
    },
    "observability": {
        "title": "Production Observability & Monitoring",
        "description": "Implemented Splunk-based monitoring and observability for production systems",
        "technologies": ["Splunk", "Monitoring", "Logging", "Alerting"],
        "metrics": ["100+ SLA-based alerts", "Real-time monitoring"],
        "keywords": ["observability", "monitoring", "Splunk", "alerting", "SRE"],
        "domain": "reliability",
        "impact": "Comprehensive production visibility"
    }
}

# Technology stack - what Ashish can work with
TECHNOLOGY_STACK = {
    "languages": {
        "Java": {
            "proficiency": "Expert",
            "years": 2.5,
            "context": ["Spring Boot microservices", "30+ domain services"],
            "keywords": ["Java", "JVM", "concurrency", "performance"]
        },
        "Go": {
            "proficiency": "Expert",
            "years": 1.5,
            "context": ["Migrated 15 legacy services", "gRPC services"],
            "keywords": ["Golang", "concurrency", "goroutines", "performance"]
        },
        "Python": {
            "proficiency": "Advanced",
            "years": 2,
            "context": ["Incident detection", "Data processing", "ETL"],
            "keywords": ["Python", "pandas", "numpy", "automation"]
        },
        "C++": {
            "proficiency": "Intermediate",
            "years": 1,
            "context": ["Performance-critical components", "GTest validation"],
            "keywords": ["C++", "STL", "template metaprogramming"]
        },
        "JavaScript": {
            "proficiency": "Advanced",
            "years": 1.5,
            "context": ["React admin UI", "real-time features"],
            "keywords": ["JavaScript", "modern web"]
        },
        "TypeScript": {
            "proficiency": "Advanced",
            "years": 1.5,
            "context": ["React/Next.js", "type safety"],
            "keywords": ["TypeScript", "type-safe"]
        }
    },
    "frameworks": {
        "Spring Boot": {
            "proficiency": "Expert",
            "projects": ["spring_boot_services"],
            "details": "Built 30+ microservices, 200+ APIs, production systems"
        },
        "React": {
            "proficiency": "Advanced",
            "projects": ["fullstack_platform"],
            "details": "React admin pages, 300ms latency SLO"
        },
        "Next.js": {
            "proficiency": "Advanced",
            "projects": ["fullstack_platform"],
            "details": "Full-stack platform, server-side rendering"
        },
        "Hibernate": {
            "proficiency": "Advanced",
            "projects": ["spring_boot_services"],
            "details": "ORM, entity relationships, query optimization"
        },
        "gRPC": {
            "proficiency": "Advanced",
            "projects": ["migration_to_go"],
            "details": "Inter-service communication, high performance"
        }
    },
    "cloud_platforms": {
        "AWS": {
            "proficiency": "Advanced",
            "services": ["EC2", "RDS", "S3", "ECS", "EKS"],
        },
        "GCP": {
            "proficiency": "Intermediate",
            "services": ["Compute Engine", "Cloud SQL", "GKE"],
        },
        "Docker": {
            "proficiency": "Advanced",
            "projects": ["deployment"],
            "details": "Container images, production deployments"
        },
        "Kubernetes": {
            "proficiency": "Advanced",
            "projects": ["deployment"],
            "details": "Service discovery, auto-scaling, orchestration"
        }
    },
    "tools": {
        "Kafka": {
            "proficiency": "Advanced",
            "projects": ["kafka_pipelines", "incident_detection"],
            "details": "Event-driven architecture, data pipelines"
        },
        "PostgreSQL": {
            "proficiency": "Advanced",
            "projects": ["spring_boot_services", "fullstack_platform"],
            "details": "Database design, query optimization, scaling"
        },
        "Redis": {
            "proficiency": "Advanced",
            "projects": ["spring_boot_services"],
            "details": "Caching, session management, performance"
        },
        "Splunk": {
            "proficiency": "Advanced",
            "projects": ["observability", "incident_detection"],
            "details": "100+ SLA-based alerts, production monitoring"
        },
        "Git": {
            "proficiency": "Expert",
            "details": "Version control, CI/CD pipelines"
        },
        "Docker": {
            "proficiency": "Advanced",
            "details": "Containerization and deployment"
        }
    }
}

# Domain expertise - what areas Ashish specializes in
DOMAIN_EXPERTISE = {
    "backend_services": {
        "focus": "Building low-latency, production-grade backend APIs and microservices",
        "projects": ["spring_boot_services", "migration_to_go", "latency_optimization"],
        "technologies": ["Java", "Go", "Spring Boot", "PostgreSQL", "Redis", "gRPC"],
        "achievements": [
            "30+ microservices handling 10K+ RPS",
            "150ms API latency SLO",
            "5x performance improvement through migration",
            "Production debugging and optimization"
        ]
    },
    "reliability_and_sre": {
        "focus": "Production reliability, observability, and incident automation",
        "projects": ["incident_detection", "latency_optimization", "observability"],
        "technologies": ["Python", "Splunk", "Kafka", "Monitoring", "Alerting"],
        "achievements": [
            "Reduced manual monitoring by 80%",
            "100+ SLA-based production alerts",
            "Automated incident detection",
            "5s → 150ms latency optimization"
        ]
    },
    "data_pipelines": {
        "focus": "Event-driven data processing and ETL",
        "projects": ["kafka_pipelines", "incident_detection"],
        "technologies": ["Kafka", "Python", "Pandas", "NumPy", "Event-driven"],
        "achievements": [
            "Kafka event pipelines for async processing",
            "Cross-service data consistency",
            "Financial data processing"
        ]
    },
    "fullstack_development": {
        "focus": "Complete full-stack features with frontend and backend",
        "projects": ["fullstack_platform"],
        "technologies": ["React", "Next.js", "Spring Boot", "PostgreSQL", "JWT", "WebSocket"],
        "achievements": [
            "10+ shipped full-stack features",
            "Real-time WebSocket chat",
            "JWT/OTP authentication",
            "React admin UI with sub-300ms SLO"
        ]
    },
    "infrastructure_and_devops": {
        "focus": "Container orchestration, deployment, and infrastructure",
        "projects": ["deployment", "migration_to_go"],
        "technologies": ["Docker", "Kubernetes", "AWS", "GCP", "CI/CD"],
        "achievements": [
            "Production Docker and Kubernetes deployments",
            "Auto-scaling and service discovery",
            "Infrastructure management"
        ]
    },
    "performance_optimization": {
        "focus": "Latency reduction and system optimization",
        "projects": ["latency_optimization", "migration_to_go"],
        "technologies": ["Profiling", "Caching", "Database optimization", "Go"],
        "achievements": [
            "5s → 150ms API latency reduction",
            "5x performance improvement through migration",
            "Production profiling and optimization"
        ]
    }
}

# Years of experience by technology
YOE_BY_TECHNOLOGY = {
    "Java": 2.5,
    "Spring Boot": 2.5,
    "Go": 1.5,
    "Python": 2.0,
    "React": 1.5,
    "Next.js": 1.5,
    "Kubernetes": 1.5,
    "Docker": 1.5,
    "PostgreSQL": 2.0,
    "Kafka": 1.5,
    "AWS": 1.5,
    "C++": 1.0,
    "GCP": 1.0,
    "Redis": 1.5,
    "Splunk": 1.5,
    "TypeScript": 1.5,
    "JavaScript": 1.5,
}

# Job title mapping - what Ashish can apply for
JOB_TITLES_CAN_APPLY = [
    "Software Engineer",
    "Software Development Engineer",
    "Backend Engineer",
    "Backend Software Engineer",
    "Full Stack Engineer",
    "Full Stack Developer",
    "Senior Software Engineer",
    "Senior Backend Engineer",
    "Go Engineer",
    "Java Engineer",
    "Data Engineer",
    "Infrastructure Engineer",
    "DevOps Engineer",
    "Site Reliability Engineer",
    "Platform Engineer",
    "API Engineer",
    "Service Engineer",
]

# Experience level mapping
YOE_MAPPINGS = {
    "0-1 years": 1,
    "1-2 years": 1.5,
    "1-3 years": 2,
    "2-3 years": 2.5,
    "2-4 years": 3,
    "3-5 years": 4,
    "3-6 years": 4.5,
    "5+ years": 6,
    "5-7 years": 6,
    "7+ years": 8,
    "10+ years": 11,
    "Entry level": 0.5,
    "Mid-level": 2.5,
    "Senior": 5,
    "Lead": 7,
}

def get_project_for_domain(domain):
    """Get relevant Amadeus project for a job domain."""
    domain_to_projects = {
        "backend": ["spring_boot_services", "migration_to_go", "latency_optimization"],
        "frontend": ["fullstack_platform"],
        "fullstack": ["fullstack_platform", "spring_boot_services"],
        "data": ["kafka_pipelines", "incident_detection"],
        "reliability": ["incident_detection", "latency_optimization", "observability"],
        "distributed": ["migration_to_go", "spring_boot_services", "kafka_pipelines"],
        "java": ["spring_boot_services"],
        "go": ["migration_to_go"],
        "python": ["incident_detection"],
        "infrastructure": ["deployment"],
    }
    projects = domain_to_projects.get(domain, [])
    return [AMADEUS_PROJECTS[p] for p in projects if p in AMADEUS_PROJECTS]

def get_technologies_for_role(role_keywords):
    """Get relevant technologies based on role keywords."""
    matching_tech = {}
    keywords_str = " ".join(role_keywords).lower()
    
    for lang, details in TECHNOLOGY_STACK["languages"].items():
        if any(kw.lower() in keywords_str for kw in details["keywords"]):
            matching_tech[lang] = details
    
    for framework, details in TECHNOLOGY_STACK["frameworks"].items():
        if any(kw.lower() in keywords_str for kw in [framework.lower()]):
            matching_tech[framework] = details
    
    return matching_tech

def should_apply_to_job(job):
    """Determine if Ashish should apply to this job based on requirements."""
    title = job.get("title", "").lower()
    description = job.get("description", "").lower()
    yoe = job.get("experience_required", "")
    
    # Check if title is relevant
    is_relevant_title = any(
        title_pattern.lower() in title 
        for title_pattern in JOB_TITLES_CAN_APPLY
    )
    
    if not is_relevant_title:
        return False, "Title not relevant"
    
    # Check YOE requirement
    if yoe:
        try:
            required_yoe = YOE_MAPPINGS.get(yoe, 2)
            if required_yoe > 4:  # Only 2.5 YOE but can apply to 3-4 YOE roles
                return False, f"YOE requirement too high: {yoe}"
        except:
            pass
    
    return True, "Eligible to apply"

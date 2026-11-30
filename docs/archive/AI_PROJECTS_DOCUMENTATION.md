# AI & LLM Projects at Amadeus - Resume Integration

## Project 1: Windy - Hotel Distribution AI Agent

### Project Summary
**Windy** is an enterprise AI agent built on the HDIS (Hotel Distribution Information System) AI Portal that provides read-only product and technical support for internal Hotel Distribution teams. Using an agentic architecture with Azure AI Foundry and approved knowledge sources, Windy enables intelligent investigation planning and product guidance at scale.

### Your Role & Contributions
- Architected and implemented Windy agent using **A3TK** (Amadeus AI Toolkit) runtime
- Designed and deployed **Azure AI Foundry** integration with Private Link connectivity
- Built **GitHub Proxy sidecar** for secure, role-based, read-only access to approved HDS repositories
- Implemented security controls: A2A authentication, RBAC, guardrails, rate limiting, input validation
- Designed agent card and A2A protocol endpoints for authorized agent-to-agent communication
- Built UI with HTML/CSS/Vanilla JavaScript for internal user experience
- Integrated Confluence and GitHub knowledge sources for semantic retrieval

### Technologies & Stack
- **LLM & AI**: Azure AI Foundry, A3TK (Amadeus AI Toolkit), Large Language Models
- **Backend**: Python, A3TK agent runtime, A2A protocol (OAuth2)
- **Frontend**: HTML, CSS, Vanilla JavaScript
- **Infrastructure**: Azure (AI Foundry, Private Link), Forge/OpenShift (TNZ zone)
- **Security**: A2A authentication, RBAC model, guardrails, secrets management, rate limiting
- **Knowledge Sources**: Confluence (read-only), GitHub (allowlisted repos, read-only via proxy)
- **Observability**: Splunk, Forge/OpenShift monitoring

### Key Features Implemented
1. **Conversational Interface**: Users ask product/technical questions in natural language
2. **Approved Context Retrieval**: RAG-based retrieval from Confluence and GitHub (read-only)
3. **Investigation Planning**: Generates structured investigation plans for IR/PTR scenarios
4. **Agent-to-Agent Communication**: A2A endpoints enable integration with authorized agents (e.g., Sherlock)
5. **Security-First Design**: GitHub Proxy enforces validated identity, RBAC membership, allowlist, read-only operations
6. **Guardrails & Controls**: Input validation, tool controls, operation restrictions (no code execution, no writes)

### Business Impact & Metrics
- **User Experience**: Internal teams can get instant product guidance without manual escalation
- **Knowledge Accessibility**: Makes approved documentation and code context searchable via natural language
- **Operational Efficiency**: Reduces manual investigation time for incident response
- **Security**: Zero-trust architecture with multi-layer validation (identity, RBAC, allowlist, operation type)
- **Scalability**: Containerized deployment in Kubernetes (Forge/OpenShift)
- **Compliance**: Read-only access, audit logging, namespace isolation

### Great UX Features
- **Natural Language Interface**: Users ask questions in plain English, get intelligent responses
- **Instant Context**: Pulls relevant code/documentation context automatically for answers
- **Investigation Support**: Helps teams structure investigation plans faster
- **No Credentials**: UI stores zero integration credentials, eliminating credential management burden
- **Authorized Sharing**: A2A protocol lets authorized agents use Windy's capabilities
- **Fast Response Time**: Azure AI Foundry provides low-latency inference

---

## Project 2: Unified Relational RAG Pipeline - RFP Scoring Agent

### Project Summary
**Unified Relational RAG Pipeline** is an Azure AI Search + Azure SQL + Azure AI Foundry system that powers the RFP (Request for Proposal) Scoring Agent. Using a hybrid approach combining relational MDM (Master Data Management) data with vector embeddings and semantic retrieval, the system provides intelligent RFP scoring and prediction for hotel distribution teams. The pipeline processes structured business data, generates contextual embeddings, and powers AI-driven decision-making.

### Your Role & Contributions
- Designed and implemented **end-to-end RAG pipeline architecture**
- Built **Azure AI Search** integration with custom skillsets and vector indexing
- Designed **Azure SQL MDM schema** (40+ fields tracking RFP/meeting metadata)
- Implemented **hybrid retrieval** combining vector search + semantic ranking
- Built **embedding generation pipeline** using Azure OpenAI text-embedding-3-small
- Designed **retrieval text contract** for optimal semantic context
- Integrated **Azure AI Foundry** agent with RAG pipeline for inference
- Implemented vector search with HNSW algorithm for efficient similarity matching

### Technologies & Stack
- **RAG Framework**: Azure AI Search (Azure Cognitive Search)
- **LLM & Embeddings**: Azure OpenAI (text-embedding-3-small), Azure AI Foundry
- **Data Layer**: Azure SQL Database (MDM schema), 40+ fields per RFP record
- **Vector Search**: HNSW algorithm, 1536-dimensional embeddings (text-embedding-3-small)
- **Semantic Ranking**: Azure AI Search semantic configuration with prioritized fields
- **Frontend Integration**: Azure AI Foundry agent runtime with payload contract
- **Data Processing**: SQL queries, outcome mapping logic, feature engineering
- **Indexing**: Azure AI Search Indexers, Skillsets with embedding enrichment

### RAG Pipeline Architecture
```
Data Layer (Azure SQL MDM)
  ├─ RFP records (RfpScoringMdm table)
  ├─ User, location, meeting metadata
  ├─ Business status and outcome labels
  └─ 40+ features per record

Retrieval Text Generation
  ├─ Format: rfp=<id> user=<id> status=... outcome=...
  │           meeting=<name> type=... segment=...
  │           city=<city> country=... rooms=...
  └─ Used as embedding source and semantic context

Embedding Generation
  ├─ Azure OpenAI text-embedding-3-small
  ├─ 1536-dimensional vectors
  └─ HNSW vector index (m=4, efConstruction=400)

Semantic Retrieval
  ├─ Vector search (HNSW algorithm)
  ├─ Semantic ranking with field prioritization
  ├─ Hybrid: vector + BM25 keyword search
  └─ Response size and path limits enforced

Agent Integration
  ├─ Azure AI Foundry runtime
  ├─ Payload contract matching schema
  └─ Inference and prediction on retrieved context
```

### Key Features Implemented
1. **Master Data Management**: Centralized RFP, meeting, user, location data with consistent schema
2. **Vector Embeddings**: Auto-generated from retrieval text, enables semantic search
3. **Hybrid Search**: Combines vector similarity with keyword matching and semantic ranking
4. **Dynamic Access Control**: Row-level security via UserLocation mapping
5. **Outcome Labels**: Intelligent mapping from business status to won/lost/undecided
6. **Feature Engineering**: Computed fields (LeadTimeDays, AgeDays, SizeBucket) for ML context
7. **Skill-based Enrichment**: Azure AI Search skillsets generate embeddings at index time
8. **Semantic Ranking**: Prioritizes fields (is_won, meeting_type, segment, location) in results

### RAG-Specific Metrics & Performance
- **Vector Embedding Efficiency**: Automated via Azure AI Search indexer (batch processing)
- **Search Latency**: HNSW algorithm optimized with efSearch=500 for balance of speed/accuracy
- **Retrieval Accuracy**: Semantic ranking using field prioritization and contextual understanding
- **Data Volume**: Handles 1000s+ RFP records with consistent retrieval performance
- **MDM Field Coverage**: 40+ features tracked per RFP (comprehensive business context)
- **Vector Dimensions**: 1536-dim embeddings (text-embedding-3-small) for rich semantic representation
- **Index Size**: Efficient HNSW storage with configurable M=4 neighbors per node

### Business Impact & Metrics
- **Faster Decision-Making**: RAG-powered agent provides intelligent RFP scoring instantly
- **Context-Aware Predictions**: Uses related meeting metadata, location, segment for accurate scoring
- **User Empowerment**: Internal teams make better decisions with AI-assisted insights
- **Historical Learning**: Leverages historical RFP outcomes (IsWon label) for predictions
- **Scalable Knowledge**: Growing MDM data automatically improves predictions via vector index
- **Compliance**: Row-level access control, audit logging, secure data handling

### Great UX Features
- **Natural Language Queries**: Ask about RFPs, meetings, segments in plain English
- **Contextual Retrieval**: System automatically finds relevant historical RFPs and meetings
- **Smart Scoring**: ML predictions based on similar historical outcomes
- **Business Context**: Results show location, meeting type, segment, event details
- **Fast Insights**: HNSW vector search provides results in milliseconds
- **Outcome-Driven**: Leverages historical win/loss data to inform current predictions

---

## Why These Projects Matter for Your Resume

### Technical Depth
- ✅ **LLM Architecture**: Understand agentic systems, RAG, embeddings, vector search
- ✅ **Enterprise AI**: Azure AI Foundry, production-grade systems, security-first
- ✅ **Data Engineering**: MDM design, schema normalization, feature engineering
- ✅ **Full Stack**: Backend (Python/A3TK), data layer (SQL/Azure), frontend (JavaScript)

### AI/ML Specific Skills
- ✅ **RAG Systems**: End-to-end pipeline (retrieval → ranking → inference)
- ✅ **Vector Embeddings**: Azure OpenAI integration, HNSW indexing, semantic search
- ✅ **Semantic Understanding**: Retrieval text contracts, field prioritization, hybrid search
- ✅ **LLM Optimization**: Prompt engineering, context minimization, response grounding

### Enterprise & Reliability
- ✅ **Production AI**: Not research; real systems with real users
- ✅ **Security & Compliance**: Zero-trust, RBAC, audit logging, read-only by design
- ✅ **Scalability**: Kubernetes deployment, cloud-native architecture
- ✅ **Observability**: Splunk monitoring, logging, alert handling

### User Experience & Product
- ✅ **UX Focus**: Not just ML; real user experience improvements
- ✅ **Business Impact**: Faster decisions, better insights, reduced manual work
- ✅ **Multi-User Design**: RBAC, access control, team collaboration features

---

## Talking Points for Interviews

### "Tell me about your AI/ML experience"
> "I've built two production AI systems at Amadeus:
>
> **Windy**: An enterprise AI agent that helps internal teams get product guidance using RAG with Confluence and GitHub. I designed the architecture, built the Azure integration, implemented security controls (A2A auth, RBAC), and created the GitHub Proxy for secure code access. It handles agent-to-agent communication and investigation planning at scale.
>
> **RFP Scoring Agent**: A hybrid RAG system combining Azure AI Search vector embeddings with relational MDM data. I designed the entire pipeline—40-field SQL schema, retrieval text generation, embedding enrichment via Azure AI Search skillsets, semantic ranking, and integration with Azure AI Foundry. The system learns from historical RFP outcomes to predict future success.
>
> Both systems are production systems serving internal Amadeus teams, with real security requirements and performance SLOs."

### "What's your experience with RAG systems?"
> "I've designed end-to-end RAG pipelines. For example, in the RFP Scoring Agent, I built:
>
> 1. **Data layer**: 40-field Azure SQL schema capturing RFP context (meeting type, location, segment, historical outcomes)
> 2. **Retrieval text**: Structured format combining key fields for semantic context
> 3. **Embedding generation**: Azure OpenAI text-embedding-3-small, 1536-dimensional vectors
> 4. **Indexing**: Azure AI Search with HNSW vector algorithm for efficient similarity search
> 5. **Semantic ranking**: Hybrid search combining vector similarity + keyword matching + field prioritization
> 6. **Agent integration**: Connected to Azure AI Foundry for inference on retrieved context
>
> The key insight: RAG works best when you have high-quality, structured retrieval text that captures business context. We engineered our text carefully and used semantic ranking to surface the most relevant results."

### "How would you handle scalability in an AI system?"
> "In production AI systems, you need multiple layers of optimization:
>
> **Data layer**: Azure SQL MDM with indexed fields for fast filtering before vector search
> **Vector indexing**: HNSW algorithm (not brute force) for sub-second retrieval even with 1000s+ records
> **Batch processing**: Azure AI Search indexers handle embedding generation offline
> **Containerization**: Kubernetes deployment for horizontal scaling
> **Monitoring**: Splunk observability for latency and quality tracking
> 
> For Windy, the GitHub Proxy is a dedicated sidecar container, so GitHub access doesn't block agent inference."

### "Tell me about vector embeddings and semantic search"
> "I've integrated Azure OpenAI text-embedding-3-small for the RFP system:
>
> - **Embeddings**: Convert retrieval text (business context) into 1536-dimensional vectors
> - **Storage**: HNSW vector index for efficient similarity matching
> - **Search**: User query gets embedded, then matched against stored vectors
> - **Semantic ranking**: Azure AI Search semantic configuration prioritizes important fields (like IsWon, meeting type)
> - **Hybrid search**: Combine vector similarity with keyword BM25 for comprehensive retrieval
>
> The challenge: generation embeddings take time and storage. We use batch indexing and careful field selection to optimize."

---

## Resume Bullets (Ready to Use)

**Windy - Hotel Distribution AI Agent**:
- Built enterprise AI agent using **A3TK** and **Azure AI Foundry**, serving internal hotel distribution teams
- Designed secure agent architecture with **A2A authentication, RBAC, guardrails**, and GitHub Proxy sidecar for read-only code access
- Implemented **RAG-based retrieval** from Confluence and GitHub, enabling natural language product/technical queries
- Created UI for user queries and A2A endpoints for authorized agent-to-agent integration

**RFP Scoring Agent - Unified Relational RAG Pipeline**:
- Designed end-to-end RAG pipeline combining **Azure AI Search vector embeddings** with relational MDM data
- Built **40-field Azure SQL schema** capturing RFP, meeting, location, and outcome context
- Implemented **semantic retrieval** with HNSW vector indexing (1536-dim embeddings) and field prioritization
- Integrated **Azure AI Foundry** agent for ML-powered RFP scoring and prediction

---

## For Interviews

You can confidently claim:
- ✅ **LLM/AI Experience**: Two production systems with real users
- ✅ **RAG Systems**: End-to-end pipeline design from data to inference
- ✅ **Vector Embeddings**: Azure OpenAI, HNSW indexing, semantic search optimization
- ✅ **Enterprise AI**: Security, scalability, production reliability
- ✅ **Full Stack**: Data (SQL), ML (embeddings/indexing), backend (Python), frontend (JavaScript)
- ✅ **Business Impact**: Better decisions, faster insights, operational efficiency
- ✅ **UX & Product**: Not just ML models; real user experience improvements

---

**Key Differentiators**:
1. **End-to-end implementation**: Not just LLM calls; complete system design
2. **Production scale**: Real systems with real SLOs and monitoring
3. **Security-first**: Zero-trust architecture, audit logging, role-based access
4. **Hybrid approach**: Combining vector search with relational data and semantic ranking
5. **Business-focused**: Every design decision tied to user value and business impact

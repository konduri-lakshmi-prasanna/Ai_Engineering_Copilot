# 🤖 AI Engineering Copilot
### An Evidence-Driven Multi-Agent AI System for Autonomous Software Incident Investigation

<p align="center">

**Investigate • Correlate • Verify • Resolve**

</p>

AI Engineering Copilot is an autonomous multi-agent AI engineering assistant designed to investigate software deployment failures, identify potential root causes, verify technical evidence, and generate actionable incident reports with concrete remediation instructions.

Instead of relying on a single AI model, the system coordinates **7 specialized AI agents** using LangGraph. Each agent investigates a different engineering area, including source code, application logs, CI/CD pipelines, infrastructure, and technical documentation.

The agents work in parallel, consolidate their findings, and pass the collected evidence to a Verification Agent before generating the final incident report.

---

# 📌 Table of Contents

1. [Project Overview](#-1-project-overview)
2. [Problem Statement](#-2-problem-statement)
3. [Proposed Solution](#-3-proposed-solution)
4. [Project Objectives](#-4-project-objectives)
5. [Key Features](#-5-key-features)
6. [Technology Stack](#-6-technology-stack)
7. [System Architecture](#-7-system-architecture)
8. [UML Use Case Diagram](#-8-uml-use-case-diagram)
9. [Multi-Agent Architecture](#-9-multi-agent-architecture)
10. [Agent Responsibilities](#-10-agent-responsibilities)
11. [Complete System Workflow](#-11-complete-system-workflow)
12. [Sequence Diagram](#-12-sequence-diagram)
13. [GitHub MCP Integration](#-13-github-mcp-integration)
14. [RAG-Based Knowledge Retrieval](#-14-rag-based-knowledge-retrieval)
15. [Infrastructure and Deployment Architecture](#-15-infrastructure-and-deployment-architecture)
16. [API Documentation](#-16-api-documentation)
17. [Project Structure](#-17-project-structure)
18. [Installation and Setup](#-18-installation-and-setup)
19. [Running the Application](#-19-running-the-application)
20. [Testing](#-20-testing)
21. [Security and Reliability](#-21-security-and-reliability)
22. [Future Enhancements](#-22-future-enhancements)

---

# 🚀 1. Project Overview

Modern software applications depend on multiple interconnected components such as source code, deployment pipelines, container infrastructure, and application services.

When a deployment fails, identifying the actual cause can be difficult because the failure may originate from different parts of the development and deployment lifecycle.

AI Engineering Copilot addresses this challenge through a coordinated multi-agent architecture.

### How does it work?

1. The engineer submits a software incident containing error logs and repository information.
2. The Orchestrator Agent understands the incident and creates an investigation plan.
3. Four specialist agents investigate different engineering areas simultaneously.
4. Their findings are consolidated into a common evidence collection.
5. The Knowledge Agent retrieves relevant technical documentation.
6. The Verification Agent checks the proposed root causes against available evidence.
7. If evidence is insufficient, the system initiates another bounded investigation round.
8. The Orchestrator generates the final incident report.

### Core Idea

**One engineering problem → Multiple specialized AI agents → Evidence consolidation → Verification → Actionable solution.**

---

# ⚠️ 2. Problem Statement

Software deployment failures are difficult to diagnose because relevant information is distributed across different engineering tools and systems.

Traditional debugging often requires engineers to manually:

- Inspect application error logs.
- Identify problematic code changes.
- Review GitHub commits.
- Analyze CI/CD pipeline failures.
- Investigate Docker and container errors.
- Search technical documentation.
- Compare different failure signals.
- Determine the actual root cause.

This process is time-consuming and may lead to incorrect conclusions when individual error messages are interpreted without sufficient context.

### Challenges Addressed

| Challenge | Impact |
|---|---|
| Distributed debugging information | Engineers must inspect multiple sources. |
| Complex application logs | Primary errors can be hidden by cascading failures. |
| Code-change correlation | Identifying problematic commits takes time. |
| CI/CD failures | Build and deployment failures require separate investigation. |
| Infrastructure issues | Container and configuration problems are difficult to correlate. |
| Unverified AI responses | Incorrect root-cause assumptions can lead to ineffective fixes. |

---

# 💡 3. Proposed Solution

The proposed system is an AI-powered software incident investigation platform that uses multiple specialized agents instead of depending on a single general-purpose AI assistant.

Each agent has a clearly defined responsibility.

The system uses LangGraph to coordinate the agents, execute investigations in parallel, consolidate evidence, and control the verification and re-investigation process.

### Why a Multi-Agent System?

A single AI agent may need to analyze code, logs, infrastructure, and documentation together.

This creates a complex reasoning task.

Our approach divides the problem into smaller specialized investigations.

| Single-Agent Approach | Multi-Agent Approach |
|---|---|
| One agent handles everything. | Seven specialized agents have separate responsibilities. |
| Multiple investigation tasks are handled together. | Independent investigations can run in parallel. |
| Difficult to organize evidence by source. | Findings are consolidated into structured evidence. |
| Root-cause assumptions may remain unchecked. | A dedicated Verification Agent evaluates evidence. |
| Less structured investigation flow. | LangGraph controls the investigation lifecycle. |

---

# 🎯 4. Project Objectives

- Automate software deployment failure investigation.
- Analyze application logs and identify primary errors.
- Correlate code changes with deployment failures.
- Investigate CI/CD pipeline configurations and failures.
- Detect infrastructure and container-related problems.
- Retrieve relevant engineering documentation using RAG.
- Verify proposed root causes using supporting evidence.
- Generate structured incident reports.
- Provide actionable remediation recommendations.
- Reduce manual investigation effort for software engineers.

---

# ✨ 5. Key Features

### 5.1 Multi-Agent Investigation
Seven specialized agents collaborate to investigate software incidents.

### 5.2 Parallel Agent Execution
GitHub, Logs, CI/CD, and Infrastructure agents investigate independently through LangGraph parallel execution.

### 5.3 GitHub Repository Investigation
Analyzes repository files, commits, source-code changes, and relevant configuration files.

### 5.4 Log Intelligence
Uses deterministic log parsing to identify exception signatures, primary errors, cascading failures, and rollback messages.

### 5.5 CI/CD Pipeline Analysis
Inspects GitHub Actions workflow configurations, build failures, test failures, and pipeline exit codes.

### 5.6 Infrastructure Investigation
Analyzes Docker configurations, container lifecycle events, CrashLoopBackOff, OOMKilled, and port allocation conflicts.

### 5.7 RAG-Based Documentation Retrieval
Uses TF-IDF-based retrieval over a curated local technical documentation corpus.

### 5.8 Evidence-Based Verification
Checks root-cause hypotheses against actual code, logs, and investigation findings.

### 5.9 Bounded Re-investigation
If evidence is insufficient, the system can initiate additional investigation rounds within a configured maximum.

### 5.10 Live Investigation Updates
The frontend supports live agent progress through Server-Sent Events (SSE).

### 5.11 Context-Aware Engineering Chat
Allows follow-up questions grounded in the completed investigation.

### 5.12 Docker Deployment
Supports containerized deployment using Docker Compose.

---

# 🛠️ 6. Technology Stack

The project uses the following technologies and frameworks.

| Layer | Technology | Purpose |
|---|---|---|
| Frontend | React | Interactive user interface |
| Backend | Python 3.11+ | Backend application and agent logic |
| API Framework | FastAPI | REST API and streaming endpoints |
| AI Model Integration | Groq API | Language model access |
| Agent Orchestration | LangGraph | Multi-agent coordination and workflow |
| Agent Communication | LangGraph StateGraph | Shared state and execution flow |
| Repository Integration | GitHub API | Repository and commit investigation |
| MCP Integration | Model Context Protocol | Standardized GitHub tool integration |
| MCP SDK | Official Python MCP SDK | MCP client implementation |
| GitHub Fallback | PyGithub | Direct GitHub API access |
| Knowledge Retrieval | TF-IDF | Similarity-based document retrieval |
| Data Validation | Pydantic | Structured data and schema validation |
| Backend Server | Uvicorn | ASGI application server |
| Containerization | Docker | Application containerization |
| Container Orchestration | Docker Compose | Multi-container application management |
| Frontend Production Server | Nginx | Production frontend serving |
| Testing | Pytest | Automated backend and integration testing |

---

# 🏗️ 7. System Architecture

The system follows a modular multi-agent architecture.

The Orchestrator Agent acts as the central controller and manages the entire investigation lifecycle.

### High-Level Architecture Diagram

```mermaid
flowchart TD
    A["Software Engineer"] --> B["React Frontend"]
    B --> C["FastAPI Backend"]
    C --> D["Orchestrator Agent"]

    D --> E["LangGraph StateGraph"]

    E --> F["GitHub Agent"]
    E --> G["Logs Agent"]
    E --> H["CI/CD Agent"]
    E --> I["Infrastructure Agent"]

    F --> J["Evidence Merge"]
    G --> J
    H --> J
    I --> J

    J --> K["Knowledge and Documentation Agent"]
    K --> L["Verification Agent"]

    L --> M{"Evidence Sufficient?"}

    M -->|No| N["Re-investigation"]
    N --> E

    M -->|Yes| O["Incident Report"]

    O --> P["React Frontend"]
    P --> A
```

### Architecture Explanation

**Frontend Layer:** Provides the interface where engineers submit incidents, monitor agent execution, and view investigation reports.

**Backend Layer:** FastAPI receives requests and communicates with the multi-agent system.

**Orchestration Layer:** LangGraph controls agent execution, parallel investigation, evidence merging, verification, and retries.

**Specialist Layer:** Four agents investigate GitHub, logs, CI/CD, and infrastructure.

**Knowledge Layer:** Retrieves relevant technical documentation.

**Verification Layer:** Evaluates the investigation findings before the final report is produced.

---

# 📐 8. UML Use Case Diagram

The primary actor in the system is the Software Engineer.

The engineer interacts with the application to investigate deployment incidents, monitor progress, and understand the final diagnosis.

### Use Case Diagram (UML-Style)

```mermaid
flowchart LR
    Engineer(["👤 Software Engineer"])

    subgraph System["AI Engineering Copilot"]
        UC1(["Submit Incident"])
        UC2(["Connect GitHub Repository"])
        UC3(["Start Investigation"])
        UC4(["Monitor Agent Progress"])
        UC5(["Analyze Error Logs"])
        UC6(["Inspect Code Changes"])
        UC7(["Investigate CI/CD"])
        UC8(["Investigate Infrastructure"])
        UC9(["Retrieve Documentation"])
        UC10(["Verify Root Cause"])
        UC11(["View Incident Report"])
        UC12(["Ask Follow-up Questions"])
    end

    Engineer --> UC1
    Engineer --> UC2
    Engineer --> UC3
    Engineer --> UC4
    Engineer --> UC11
    Engineer --> UC12

    UC3 --> UC5
    UC3 --> UC6
    UC3 --> UC7
    UC3 --> UC8

    UC5 --> UC9
    UC6 --> UC9
    UC7 --> UC9
    UC8 --> UC9

    UC9 --> UC10
    UC10 --> UC11
```

### Actor Description

| Actor | Responsibility |
|---|---|
| Software Engineer | Submits incidents, connects repositories, monitors investigations, views reports, and asks follow-up questions. |

### Main Use Cases

| Use Case | Description |
|---|---|
| Submit Incident | Provides incident details and error logs. |
| Connect Repository | Provides access to the GitHub repository. |
| Start Investigation | Initiates the multi-agent investigation. |
| Monitor Progress | Displays live agent execution updates. |
| Verify Root Cause | Evaluates candidate explanations against evidence. |
| View Report | Displays the final incident analysis and remediation instructions. |
| Follow-up Chat | Allows additional engineering questions. |

---

# 🤖 9. Multi-Agent Architecture

The system contains seven specialized agents.

They are coordinated through a LangGraph StateGraph.

### Agent Classification

```mermaid
flowchart TB
    O["Orchestrator Agent"]

    O --> A["Investigation Planning"]
    O --> B["Parallel Specialist Execution"]

    B --> C["GitHub Agent"]
    B --> D["Logs Agent"]
    B --> E["CI/CD Agent"]
    B --> F["Infrastructure Agent"]

    C --> G["Evidence Consolidation"]
    D --> G
    E --> G
    F --> G

    G --> H["Knowledge and Documentation Agent"]
    H --> I["Verification Agent"]

    I --> J{"Validation Result"}

    J -->|Insufficient| K["Re-investigation"]
    K --> O

    J -->|Sufficient| L["Incident Report"]
```

### Why Seven Agents?

Each agent performs a specialized function, which makes the investigation modular, structured, and easier to maintain.

The agents are not independent applications. They collaborate through a shared investigation workflow.

---

# 🧠 10. Agent Responsibilities

| No. | Agent | Module | Responsibility |
|---|---|---|---|
| 1 | Orchestrator Agent | `agents/orchestrator_agent.py` | Plans investigations, dispatches agents, consolidates findings, manages retries, and generates reports. |
| 2 | GitHub Agent | `agents/github_agent.py` | Investigates repository files, commits, source code, and configuration changes. |
| 3 | Logs Agent | `agents/logs_agent.py` | Parses logs, identifies primary errors, and distinguishes cascading failures. |
| 4 | CI/CD Agent | `agents/cicd_agent.py` | Investigates GitHub Actions workflows, build failures, and pipeline execution signals. |
| 5 | Infrastructure Agent | `agents/infra_agent.py` | Investigates Docker configurations, container events, and infrastructure failures. |
| 6 | Knowledge and Documentation Agent | `agents/docs_rag_agent.py` | Retrieves relevant technical information using local TF-IDF-based RAG. |
| 7 | Verification Agent | `agents/verification_agent.py` | Validates root-cause hypotheses, detects contradictions, and evaluates evidence sufficiency. |

### Agent 1: Orchestrator Agent

The Orchestrator is the central brain of the application.

Responsibilities:

- Understands the incident request.
- Creates an InvestigationPlan.
- Dispatches specialist agents.
- Coordinates parallel execution.
- Merges investigation findings.
- Controls the verification process.
- Manages bounded re-investigation.
- Generates the final IncidentReport.

### Agent 2: GitHub Agent

Investigates the source-code repository.

Responsibilities:

- Retrieves repository information.
- Inspects recent commits.
- Analyzes code changes.
- Examines package.json and Dockerfile.
- Identifies potentially problematic source files.
- Uses MCP or PyGithub fallback.

### Agent 3: Logs Agent

Investigates application and deployment logs.

Responsibilities:

- Parses stack traces.
- Identifies exception signatures.
- Finds primary root errors.
- Separates cascading errors.
- Identifies rollback notices.
- Produces line-number-based evidence.

### Agent 4: CI/CD Agent

Investigates automated development and deployment pipelines.

Responsibilities:

- Inspects `.github/workflows/`.
- Analyzes YAML workflow configurations.
- Identifies build and test failures.
- Examines pipeline exit codes.
- Produces structured CI/CD findings.

### Agent 5: Infrastructure Agent

Investigates infrastructure and container-related problems.

Responsibilities:

- Examines Dockerfile.
- Inspects docker-compose.yml.
- Identifies container lifecycle errors.
- Detects CrashLoopBackOff.
- Detects OOMKilled events.
- Identifies port allocation conflicts.

### Agent 6: Knowledge and Documentation Agent

Uses Retrieval-Augmented Generation (RAG) principles to retrieve relevant technical information.

Responsibilities:

- Searches curated technical documentation.
- Uses TF-IDF similarity-based retrieval.
- Retrieves relevant troubleshooting playbooks.
- Provides supporting documentation references.
- Avoids fabricating external citations.

### Agent 7: Verification Agent

The Verification Agent is an important component that improves the reliability of the investigation.

Responsibilities:

- Evaluates root-cause hypotheses.
- Checks supporting code and log evidence.
- Identifies contradictions.
- Detects unsupported assumptions.
- Performs deterministic validations.
- Determines whether evidence is sufficient.

---

# 🔄 11. Complete System Workflow

The following diagram explains the complete lifecycle of an incident investigation.

```mermaid
flowchart TD
    A["Engineer Submits Incident"] --> B["FastAPI Receives Request"]
    B --> C["Orchestrator Analyzes Incident"]
    C --> D["Creates Investigation Plan"]

    D --> E["LangGraph Executes Specialist Agents"]

    E --> F["GitHub Investigation"]
    E --> G["Log Investigation"]
    E --> H["CI/CD Investigation"]
    E --> I["Infrastructure Investigation"]

    F --> J["Merge Agent Findings"]
    G --> J
    H --> J
    I --> J

    J --> K["Documentation Retrieval using RAG"]
    K --> L["Verification Agent"]

    L --> M{"Are Findings Supported by Evidence?"}

    M -->|No| N["Identify Missing Evidence"]
    N --> O{"Maximum Retry Reached?"}

    O -->|No| D
    O -->|Yes| P["Generate Report with Evidence Limitations"]

    M -->|Yes| Q["Generate Verified Incident Report"]

    P --> R["Display Report"]
    Q --> R

    R --> S["Engineer Reviews Recommendations"]
```

### Step-by-Step Explanation

**Step 1: Incident Submission**

The engineer submits the incident details, including relevant error logs and repository information.

**Step 2: API Processing**

FastAPI receives the request and passes it to the Orchestrator Agent.

**Step 3: Investigation Planning**

The Orchestrator understands the problem and creates an investigation plan.

**Step 4: Parallel Investigation**

Four specialist agents investigate different engineering areas simultaneously.

**Step 5: Evidence Consolidation**

The findings from all specialist agents are collected into a common investigation state.

**Step 6: Documentation Retrieval**

The Knowledge Agent searches relevant troubleshooting documentation using TF-IDF-based retrieval.

**Step 7: Verification**

The Verification Agent checks the proposed root cause against the collected evidence.

**Step 8: Re-investigation**

If the evidence is insufficient, the system can perform another investigation round within its configured retry limit.

**Step 9: Final Report**

The Orchestrator generates a structured incident report containing findings, supporting evidence, and remediation instructions.

**Step 10: Frontend Display**

The React interface displays the investigation results to the engineer.

---

# 🔗 12. Sequence Diagram

This diagram explains how different components communicate during an investigation.

```mermaid
sequenceDiagram
    actor Engineer
    participant UI as React Frontend
    participant API as FastAPI Backend
    participant O as Orchestrator
    participant LG as LangGraph
    participant Agents as Specialist Agents
    participant RAG as Knowledge Agent
    participant V as Verification Agent

    Engineer->>UI: Submit Incident
    UI->>API: POST /analyze/stream
    API->>O: Forward Incident
    O->>LG: Start Investigation

    par Parallel Investigation
        LG->>Agents: Execute GitHub Agent
        LG->>Agents: Execute Logs Agent
        LG->>Agents: Execute CI/CD Agent
        LG->>Agents: Execute Infrastructure Agent
    end

    Agents-->>LG: Return Findings
    LG->>RAG: Retrieve Relevant Documentation
    RAG-->>LG: Return Documentation Evidence

    LG->>V: Validate Root Cause
    V-->>LG: Verification Result

    alt Evidence Insufficient
        LG->>O: Request Re-investigation
        O->>LG: Start Next Investigation Round
    else Evidence Sufficient
        LG->>O: Return Verified Findings
    end

    O-->>API: Generate Incident Report
    API-->>UI: Stream Progress and Results
    UI-->>Engineer: Display Investigation Report
```

---

# 🔌 13. GitHub MCP Integration

The project integrates the Model Context Protocol (MCP) to provide standardized communication with GitHub investigation tools.

### What is MCP?

Model Context Protocol is a standard that allows AI applications to communicate with external tools and data sources.

In this project, MCP allows the GitHub Agent to access repository information through an official GitHub MCP server.

### MCP Architecture

```mermaid
flowchart TD
    A["GitHub Agent"] --> B["GitHub MCP Client"]
    B --> C["MCP stdio Transport"]
    C --> D["Official GitHub MCP Server"]
    D --> E["GitHub Repository"]

    E --> F["Repository Files"]
    E --> G["Commit History"]
    E --> H["Source Code"]

    F --> I["Investigation Evidence"]
    G --> I
    H --> I

    I --> A
```

### Implementation Details

| Component | Description |
|---|---|
| Client | `orchestrator/mcp_clients/github_mcp_client.py` |
| SDK | Official Python MCP SDK |
| Transport | Standard input/output (stdio) |
| Server | `@modelcontextprotocol/server-github` |
| Fallback | PyGithub |
| Default Safety | Read-only operations |

### Supported MCP Operations

The read-only tools include:

- `get_file_contents`
- `list_commits`
- `search_code`

### MCP Fallback Mechanism

The project supports automatic fallback to direct GitHub API calls using PyGithub when MCP is disabled or unavailable.

```mermaid
flowchart TD
    A["GitHub Agent"] --> B{"MCP Enabled?"}

    B -->|Yes| C["Connect to MCP Server"]
    B -->|No| E["Use PyGithub"]

    C --> D{"MCP Connection Successful?"}

    D -->|Yes| F["Retrieve GitHub Data"]
    D -->|No| E

    E --> F
    F --> G["Return Investigation Findings"]
```

### MCP Configuration

In `orchestrator/.env`:

```env
GITHUB_MCP_ENABLED=true
GITHUB_MCP_SERVER_COMMAND=npx -y @modelcontextprotocol/server-github
GITHUB_TOKEN=your_github_personal_access_token
```

---

# 📚 14. RAG-Based Knowledge Retrieval

The project includes a local documentation retrieval system.

RAG stands for Retrieval-Augmented Generation.

It allows the Knowledge Agent to retrieve relevant information from a curated technical documentation corpus instead of relying only on the language model's general knowledge.

### RAG Workflow

```mermaid
flowchart TD
    A["Investigation Findings"] --> B["Knowledge Agent"]
    B --> C["User Query / Technical Problem"]
    C --> D["TF-IDF Vectorization"]
    D --> E["Compare with Local Documentation"]
    E --> F["Calculate Similarity Scores"]
    F --> G["Retrieve Relevant Documents"]
    G --> H["Return Documentation Evidence"]
    H --> I["Verification Agent"]
```

### How It Works

1. The investigation identifies a technical problem.
2. The Knowledge Agent receives the problem context.
3. The system searches the curated local documentation corpus.
4. TF-IDF is used to represent text and compare similarity.
5. Relevant documents are retrieved.
6. The retrieved documentation is returned as supporting evidence.
7. The Verification Agent uses this evidence during validation.

### Benefits

- Faster technical documentation retrieval.
- Offline retrieval over the curated local corpus.
- Relevant troubleshooting references.
- Reduced dependence on unrestricted external searches.

---

# 🐳 15. Infrastructure and Deployment Architecture

The project supports containerized deployment through Docker Compose.

It contains two main application containers.

1. Backend container.
2. Frontend container.

### Deployment Architecture

```mermaid
flowchart TD
    U["User Browser"]

    subgraph Docker["Docker Compose Environment"]
        subgraph Network["copilot-net Bridge Network"]
            F["Frontend Container"]
            N["Nginx Server"]
            B["Backend Container"]
            API["FastAPI + Uvicorn"]
            AG["LangGraph Multi-Agent System"]
        end
    end

    U -->|Port 3000| F
    F --> N
    N -->|API Requests| B
    B --> API
    API --> AG

    AG --> GH["GitHub / MCP"]
    AG --> GQ["Groq API"]
    AG --> DOC["Local Documentation Corpus"]
```

### Container Details

| Container | Technology | Responsibility |
|---|---|---|
| `copilot-backend` | Python 3.11-slim | Executes FastAPI and AI agent logic. |
| `copilot-frontend` | Nginx 1.25-alpine | Serves the React production build. |

### Backend Container Features

- Python 3.11-slim base image.
- Node.js runtime for internal MCP execution.
- Non-root `copilot` user.
- Automated health check.
- Uvicorn server on port 8000.

### Frontend Container Features

- Multi-stage Docker build.
- Node.js 20 build environment.
- Nginx 1.25-alpine production environment.
- SPA routing support.
- Security headers.
- External port 3000 mapped to Nginx port 80.

### Docker Compose Commands

Production mode:

```bash
docker compose up --build
```

Development mode:

```bash
docker compose -f docker-compose.dev.yml up --build
```

---

# 🌐 16. API Documentation

The backend uses FastAPI to expose the system's functionality through REST APIs and streaming endpoints.

### API Endpoint Reference

| HTTP Method | Endpoint | Description |
|---|---|---|
| POST | `/analyze` | Executes a complete multi-agent investigation. |
| POST | `/analyze/stream` | Streams live agent progress using SSE. |
| POST | `/chat` | Provides context-aware follow-up engineering chat. |
| GET | `/health` | Returns health, readiness, MCP status, and registered agents. |
| GET | `/github/repos` | Fetches repositories for a GitHub username. |
| GET | `/auth/login` | Initiates GitHub OAuth authentication. |
| GET | `/auth/callback` | Handles GitHub OAuth callback. |
| GET | `/auth/repos` | Lists repositories for the authenticated OAuth user. |
| GET | `/` | Returns API status information. |

### Additional Repository Investigation APIs

| HTTP Method | Endpoint | Description |
|---|---|---|
| GET | `/github/repo/code` | Retrieves repository code information. |
| GET | `/github/repo/search` | Searches repository source code. |
| GET | `/github/repo/diff` | Inspects Git diff ranges. |
| GET | `/github/repo/commit-diff` | Inspects a specific commit diff. |

### Interactive API Documentation

FastAPI automatically provides Swagger UI.

After starting the backend, visit:

**http://localhost:8000/docs**

This allows developers to explore endpoints and test API requests.

---

# 📁 17. Project Structure

The following is a high-level view of the documented project modules.

```text
AI-ENGINEERING-COPILOT/
│
├── orchestrator/
│   │
│   ├── agents/
│   │   ├── orchestrator_agent.py
│   │   ├── github_agent.py
│   │   ├── logs_agent.py
│   │   ├── cicd_agent.py
│   │   ├── infra_agent.py
│   │   ├── docs_rag_agent.py
│   │   ├── verification_agent.py
│   │   │
│   │   └── docs/
│   │       └── Curated technical documentation
│   │
│   ├── mcp_clients/
│   │   └── github_mcp_client.py
│   │
│   ├── frontend/
│   │   └── React application
│   │
│   ├── tests/
│   │   └── Automated test cases
│   │
│   ├── main.py
│   ├── requirements.txt
│   └── .env.example
│
├── Dockerfile
├── docker-compose.yml
├── docker-compose.dev.yml
└── README.md
```

*Note: This is a high-level representation of documented modules, not a complete listing of every file in the repository.*

---

# ⚙️ 18. Installation and Setup

### Prerequisites

Install the following software before running the project.

| Software | Minimum / Documented Version |
|---|---|
| Python | 3.11+ |
| Node.js | 18+ for local setup |
| npm | Installed with Node.js |
| Git | Required for repository workflows |
| Docker | Required for containerized deployment |

### Step 1: Clone the Repository

```bash
git clone YOUR_REPOSITORY_URL
```

```bash
cd AI-ENGINEERING-COPILOT
```

Replace `YOUR_REPOSITORY_URL` with your actual GitHub repository URL.

### Step 2: Backend Setup

```bash
cd orchestrator
```

Create a virtual environment:

```bash
python -m venv venv
```

Activate it on Windows PowerShell:

```powershell
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

### Step 3: Configure Environment Variables

Copy the example environment file:

Windows:

```powershell
Copy-Item .env.example .env
```

Linux / macOS:

```bash
cp .env.example .env
```

Configure the required credentials in `.env`.

Example:

```env
GROQ_API_KEY=your_groq_api_key
GITHUB_TOKEN=your_github_personal_access_token
```

Configure optional MCP integration:

```env
GITHUB_MCP_ENABLED=true
GITHUB_MCP_SERVER_COMMAND=npx -y @modelcontextprotocol/server-github
```

Keep all API keys private. Never commit `.env` to GitHub.

### Step 4: Start the Backend

From the `orchestrator` directory:

```bash
uvicorn main:app --reload --port 8000
```

Backend URL:

```text
http://localhost:8000
```

Swagger documentation:

```text
http://localhost:8000/docs
```

### Step 5: Start the Frontend

Open another terminal from the project root:

```bash
cd orchestrator/frontend
```

Install dependencies:

```bash
npm install
```

Start the frontend:

```bash
npm start
```

Frontend URL:

```text
http://localhost:3000
```

---

# ▶️ 19. Running the Application

The application can be run in two ways.

### Option 1: Local Development

Run the backend and frontend separately.

| Component | Command | URL |
|---|---|---|
| Backend | `uvicorn main:app --reload --port 8000` | localhost:8000 |
| Frontend | `npm start` | localhost:3000 |

Both processes must remain active while using the application.

### Option 2: Docker Deployment

Run the complete application using:

```bash
docker compose up --build
```

This builds and starts the frontend and backend containers.

### Application Access

| Service | URL |
|---|---|
| Frontend | http://localhost:3000 |
| Backend | http://localhost:8000 |
| Swagger API Docs | http://localhost:8000/docs |

---

# 🧪 20. Testing

Automated tests are implemented using Pytest.

The test suite validates the main application components and integration workflows.

### Run Tests

From the project root:

```bash
python -m pytest orchestrator/tests/ -v
```

### Testing Coverage

The documented test coverage includes:

- Individual agent behavior.
- LangGraph orchestration.
- API request validation.
- MCP fallback mechanism.
- Docker configuration validation.
- Investigation workflow behavior.

The latest development milestone documented in this README records **50 total automated tests**.

---

# 🔐 21. Security and Reliability

Security is an important part of the AI Engineering Copilot architecture.

### Security Measures

| Security Feature | Implementation |
|---|---|
| Credential Management | API keys and tokens loaded using environment variables. |
| Input Size Protection | Log payloads capped at 500,000 characters. |
| CORS Protection | Configurable allowed origins. |
| Read-Only Investigation | Agents do not execute arbitrary Bash scripts or make unverified code changes. |
| Prompt Injection Defense | Logs and repository files are treated as untrusted data. |
| Container Security | Backend runs as a non-root user. |
| Frontend Hardening | Minimal Nginx Alpine production container. |

### Reliability Mechanisms

1. Parallel execution of specialist agents.
2. MCP-to-PyGithub fallback.
3. Structured evidence collection.
4. Dedicated verification agent.
5. Contradiction detection.
6. Bounded re-investigation.
7. Backend health checks.

### Autonomous AI Software Engineer & VS Code Extension

The **Project Doubt / Error** mode (together with the `vscode-extension/` sidebar and `/agent/*` backend endpoints) operates as an **Autonomous AI Software Engineer**:

1. **Paste an Error** — Connect a GitHub repo or local VS Code folder in **Project Doubt / Error** (or use the VS Code sidebar) and paste any traceback, build error, or failing test.
2. **Investigate Local Workspace** — Clones/opens the project locally and reads implicated source files, manifests, and symbols safely inside the workspace.
3. **Modify Source Code Live in VS Code** — Writes targeted repairs directly to disk and automatically launches VS Code with a side-by-side **Before ↔ After** diff editor so students visually see every change.
4. **Run Application & Tests** — Auto-detects or runs configured build/app/test commands.
5. **Detect & Repair Further Errors** — Iteratively loops (**edit → run/test → repair**) until checks pass without errors or `max_iterations` is reached.
6. **Synchronise Verified Changes to GitHub** — Commits and pushes verified changes (with optional branch + Pull Request creation) via `/agent/git/sync`.
7. **Student-Friendly Explanations** — Explains **what changed** (short & exact), **why the correction works** (simple, in-depth human explanation), and the **key concept takeaway** for every modified file.

#### Autonomous Agent API Endpoints

| HTTP Method | Endpoint | Description |
|---|---|---|
| POST | `/agent/prepare-workspace` | Prepares/clones a local VS Code folder, detects runtime & git status, and opens VS Code. |
| GET | `/agent/detect-runtime` | Auto-detects language, manifests, and suggested run/test commands. |
| POST | `/agent/run` | Runs the autonomous investigate → edit → test → repair → explain loop. |
| POST | `/agent/run/stream` | Streams live agent phases, file diffs, and command results via SSE. |
| POST | `/agent/revert` | Reverts a modified file back to its original content. |
| GET | `/agent/git/status` | Inspects local Git branch, remote repo, and uncommitted changes. |
| POST | `/agent/git/sync` | Commits and pushes verified changes to GitHub (and optional PR). |

#### Using the VS Code Extension (`vscode-extension/`)

```bash
cd vscode-extension
npm install
npm run compile
```

Then open `vscode-extension/` in VS Code and press **F5** (Run Extension) — or open your target project folder in the Extension Development Host window, click the **AI Engineering Copilot** icon in the Activity Bar, click **Start Agent Backend** if needed, paste an error, and click **Fix & Verify Automatically**.

---

# 🔮 22. Future Enhancements

Potential future improvements include:

- Integration with additional source-code hosting platforms.
- More advanced log anomaly detection.
- Historical incident analysis and comparison.
- Enhanced evidence visualization.
- Additional cloud infrastructure integrations.
- More advanced documentation retrieval.
- Incident severity classification.
- Automated remediation suggestions with human approval.
- Expanded observability and performance monitoring.

---

# 🏆 Project Highlights

| Category | Achievement |
|---|---|
| Architecture | Genuine 7-agent AI architecture |
| Orchestration | LangGraph StateGraph |
| Execution | Parallel specialist investigation |
| Repository Integration | GitHub MCP + PyGithub fallback |
| Knowledge Retrieval | Local TF-IDF-based RAG |
| Reliability | Dedicated Verification Agent |
| Backend | FastAPI |
| Frontend | React |
| Communication | REST API + SSE |
| Deployment | Docker Compose |
| Testing | 50 documented automated tests |

---

# 💬 Conclusion

AI Engineering Copilot demonstrates how multiple specialized AI agents can collaborate to solve complex software engineering problems.

By combining LangGraph orchestration, GitHub MCP integration, log analysis, CI/CD investigation, infrastructure inspection, RAG-based knowledge retrieval, and evidence-based verification, the system provides a structured approach to software incident investigation.

The key innovation is not simply using AI to explain an error. It is coordinating multiple investigation specialists, collecting evidence from different engineering sources, and validating potential root causes before presenting recommendations.

**AI Engineering Copilot — From debugging errors to evidence-driven engineering intelligence.**

---

<p align="center">

**Built with Python • React • FastAPI • LangGraph • MCP • Docker**

</p>

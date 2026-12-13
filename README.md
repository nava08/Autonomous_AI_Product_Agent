# CredResolve — AI Product & Engineering Agent

CredResolve is a voice-first AI Product and Engineering Agent that helps operations teams turn business problems and product requests into actionable, traceable engineering workflows.

A user describes an issue in plain English. The agent investigates the available application, database, logs and source code; gathers evidence; classifies the request; and proposes the appropriate next action.

The system is designed around **human review and approval**: the agent can investigate, draft, test and propose, but cannot approve its own work or merge code.

**[Open the Live Demo](https://upload-jovial-maternal.ngrok-free.dev)** · **[GitHub Repository](https://github.com/nava08/Autonomous_AI_Product_Agent)**

> The live demo currently uses a temporary ngrok tunnel. It is accessible only while the application and tunnel are running. The URL may change.

---

## Explore the interactive demo

The best way to understand CredResolve is to use the application and switch between its demo identities. Each identity represents a different responsibility in the workflow.

### Demo identities

| User | Role | What they can do |
|---|---|---|
| Riya (Ops) | Requester | Raise cases, provide information and validate resolutions |
| Kiran (Ops) | Requester | Raise and track their own cases |
| Arjun (PM-A) | Product Manager | Review PRDs, approve proposals and resolve requirement decisions |
| Meera (PM-B) | Product Manager | Review product decisions and handle stakeholder conflicts |
| Dev (Engineer) | Engineer | Inspect agent traces, review proposed code changes and manage engineering tickets |
| Admin | Administrator | Access administrative functions, approvals and follow-up controls |

These are fictional seeded identities for demonstrating role-based access. They are not real customer accounts.

### Switching between users

1. Open the application and select a workspace user.
2. After entering the application, find **Demo: view as** in the bottom section of the sidebar.
3. Select another identity to switch roles.
4. The application returns to the Overview page and loads the selected user's workspace.
5. The selected identity is remembered in the browser, so you can continue from where you left off.

The backend validates the user's demo token and enforces permissions. The user switcher is a demonstration convenience, not a substitute for production authentication.

### Suggested walkthrough

Follow this sequence to see how the different roles collaborate.

**1. Start as Riya — raise a business issue**

- Open the application as Riya (Ops).
- Submit a case describing an incorrect collection dashboard total.
- Give the agent the information it requests.
- Observe how it investigates the issue and proposes a correction.

**2. Switch to Dev — inspect the investigation**

- Use **Demo: view as** to switch to Dev (Engineer).
- Open the corresponding case.
- Inspect **Agent Trace** and the evidence collected.
- Review the investigation steps, tool calls, classification and test results.
- Open the proposed PR and inspect the changes.
- Notice that the proposal requires an engineer's decision before it can be merged.

**3. Switch to Arjun — review product requirements**

- Open a product-requirement case.
- Inspect the PRD, including its problem statement, affected users, alternatives, requirements, acceptance criteria and success metrics.
- Notice that unconfirmed targets remain marked as TBD rather than being presented as established facts.
- Review the PRD version history and approval workflow.

**4. Switch to Meera — handle conflicting requirements**

- Open the conflicting-requirements scenario.
- Review the competing stakeholder requests and supporting evidence.
- Observe how the system records the conflict and prevents a stakeholder from approving their own proposed change.

**5. Switch to Admin — explore operational controls**

- Open the administrative workspace.
- Inspect the available follow-up and management functions.
- Explore the audit trail and workflow records.

**6. Return to Riya — validate the outcome**

- Return to the requester identity.
- Open a resolved case and inspect the validation options.
- Confirm whether the issue is resolved or reopen it with an explanation.

### Replay demo and live LLM modes

The application supports two different demonstration paths:

- **Replay demo:** Seeded scenarios marked `[Replay demo]` use scripted model decisions. This provides a repeatable way to explore the workflows.
- **Live LLM:** New cases use the configured LLM provider when an API key and model are configured.

Without a configured LLM key, seeded replay scenarios can still be explored, but new live agent turns cannot run successfully.

---

## What the agent can do

| Capability | Behaviour |
|---|---|
| Bug investigation | Examine sandbox code, logs, APIs and database records |
| Evidence gathering | Collect and record supporting evidence for its conclusions |
| Classification | Distinguish bugs, product requirements, enhancements and configuration issues |
| Fix proposals | Modify sandbox code, execute tests and create a proposed PR |
| Product requirements | Ask clarifying questions and draft structured PRDs |
| Approval workflows | Route proposed changes and decisions to the appropriate human |
| Engineering tickets | Create and track work requiring engineering attention |
| Requester validation | Allow the requester to confirm or reopen a resolution |
| Audit and traces | Preserve agent steps, evidence and human decisions |

---

## Architecture

CredResolve uses one FastAPI backend to coordinate the agent, tool execution, business workflows and human approvals. React provides the interface, while SQLite stores application state and workflow records.

### High-level architecture

```mermaid
flowchart TD
    U["Users and Demo Roles"] --> UI["React + Vite Frontend"]
    UI --> API["FastAPI Backend"]

    API --> AUTH["Authentication and RBAC"]
    API --> CTRL["Agent Controller"]

    CTRL --> CTX["Context Builder"]
    CTRL --> LLM["LLM Provider Interface"]
    LLM --> OR["OpenRouter Adapter"]
    LLM --> RP["Replay Provider"]

    CTRL --> EXEC["Tool Executor"]
    EXEC --> REG["Tool Registry"]
    REG --> SAFE["Safety and Validation Layer"]

    SAFE --> SB["Sandbox Application"]
    SAFE --> DB["SQLite Database"]

    API --> WF["Workflow and Approval Logic"]
    WF --> DB

    CTRL --> TRACE["Agent Steps, Evidence and Audit"]
    TRACE --> DB
```

### Main components

- **Frontend:** React and Vite application for requesters, product managers, engineers and administrators.
- **Backend:** FastAPI routes, permissions, workflow management and agent orchestration.
- **Agent controller:** Runs the agent turn, builds context and coordinates tool execution.
- **LLM provider layer:** Supports an OpenAI-compatible provider such as OpenRouter and a deterministic ReplayProvider for testing and demo scenarios.
- **Tool registry:** Exposes controlled tools for investigation, classification, PRD drafting, ticket creation and proposed fixes.
- **Safety layer:** Validates tool arguments and restricts file, SQL and command execution.
- **Workflow engine:** Controls case transitions, approvals, escalation and other human decisions.
- **SQLite:** Stores cases, PRDs, approvals, tickets, traces, evidence and audit records.
- **Sandbox:** A fictional Collections application containing the code, data, logs and tests used in the demonstration.

### Engineering workflow

```mermaid
flowchart TD
    A["Requester submits issue"] --> B["Agent gathers context and evidence"]
    B --> C["Classify the issue"]
    C --> D["Investigate sandbox"]
    D --> E["Propose code correction"]
    E --> F["Run tests"]
    F --> G{"Tests pass?"}
    G -->|No| H["Rollback failed attempt"]
    H --> D
    G -->|Yes| I["Create proposed PR"]
    I --> J["Engineer reviews"]
    J --> K{"Approved?"}
    K -->|Yes| L["Merge change"]
    K -->|No| M["Reject or request changes"]
    L --> N["Requester validates resolution"]
```

### Product workflow

```mermaid
flowchart TD
    A["User describes product need"] --> B["Clarify business problem"]
    B --> C["Explore existing capabilities and alternatives"]
    C --> D["Draft structured PRD"]
    D --> E["Record assumptions and TBDs"]
    E --> F["Check completeness"]
    F --> G["Submit for PM approval"]
    G --> H["Human reviews PRD"]
    H --> I["Approve or request changes"]
```

---

## Demonstration scenarios

The project includes five primary scenarios and additional robustness cases.

| Scenario | What it demonstrates |
|---|---|
| S1 — Dashboard calculation bug | Investigating incorrect collection totals and proposing a tested correction |
| S2 — Product requirement | Turning a broad AI-productivity request into a structured PRD |
| S3 — Configuration issue | Distinguishing intended business behaviour from a software bug and routing the decision for approval |
| S4 — Conflicting requirements | Recording stakeholder conflicts and enforcing approval rules |
| S5 — Failed fix and recovery | Detecting a failed test attempt, rolling back and trying a revised correction |

The replay-based evaluation is intended to demonstrate workflow behaviour consistently. Live LLM behaviour can vary by model, prompt, provider and available context.

---

## Technology stack

| Area | Technologies |
|---|---|
| Backend | Python, FastAPI |
| Frontend | React, Vite |
| Database | SQLite, SQL |
| LLM integration | OpenRouter, OpenAI-compatible API |
| Testing | Pytest, Playwright |
| Version control | Git |
| Agent architecture | Tool calling, controlled execution, evidence and trace recording |

---

## Run locally

### Requirements

- Python 3.11+
- Node.js 18+
- npm
- Git

### 1. Clone the repository

```bash
git clone https://github.com/nava08/Autonomous_AI_Product_Agent.git
cd Autonomous_AI_Product_Agent
```

### 2. Start the demo

```bash
chmod +x run.sh
./run.sh --demo
```

Open **http://localhost:8000** in your browser and select a demo user.

### 3. Configure your own OpenRouter API key

To run new cases using a live LLM, you need your own API key.

1. Create an API key through [OpenRouter](https://openrouter.ai/).
2. In the project root, copy the example environment file:

```bash
cp .env.example .env
```

3. Open `.env` and configure the provider:

```dotenv
LLM_PROVIDER=openrouter
LLM_BASE_URL=https://openrouter.ai/api/v1
LLM_API_KEY=your_openrouter_api_key
LLM_MODEL=your_tool_calling_model
LLM_TOOL_CHOICE_REQUIRED=true
LLM_TIMEOUT_SECONDS=60
LLM_MAX_OUTPUT_TOKENS=1500
```

4. Replace the example key and model with your own values. Choose a model that supports tool calling.
5. Restart the application.

**Security:** Keep `.env` local. Do not commit it, upload it publicly or share your API key. The repository includes `.env.example` as a configuration template.

The project uses an OpenAI-compatible HTTP interface to communicate with the configured provider.

---

## Testing

The latest recorded full test run:

- **422 backend tests**
- **11 browser tests**
- **433 tests in total**

Run the backend test suite from the backend directory:

```bash
cd backend
source .venv/bin/activate
python -m pytest -q
```

The browser tests use Playwright and Chromium. See the project setup and test configuration for the complete test environment.

---

## Human approval and safety

CredResolve is designed to keep important decisions under human control.

- The agent cannot approve its own proposals.
- Engineers review and approve proposed code changes.
- Product managers review PRDs and product decisions.
- Stakeholder conflicts require an authorised human decision.
- Requesters validate whether their reported issue has been resolved.
- Tool permissions, case access and workflow transitions are enforced by the backend.

The demo uses a controlled sandbox rather than a live production Collections system.

---

## Current limitations

This is a working proof of concept, not a production deployment.

| Area | Current implementation |
|---|---|
| Collections integration | Fictional sandbox application; no real customer-system integration |
| Jira | Tickets represented by local database records |
| GitHub | PR workflow simulated using local Git branches and database records |
| Notifications | In-app notifications; no real Slack, email or WhatsApp integration |
| Authentication | Seeded demo identities and tokens; not production authentication |
| Scheduling | Follow-ups are manually triggered; no background scheduler |
| Search | Keyword-based knowledge search; no embeddings-based retrieval |
| Execution isolation | Controlled sandbox execution, but no OS-level container isolation |
| Hosting | Temporary demo tunnel; no permanent production hosting |

Live model outputs are not guaranteed to succeed on every request. The deterministic replay scenarios and automated tests verify important platform workflows, but they do not establish production-level LLM reliability.

For a fuller discussion of known limitations, safety boundaries and implementation trade-offs, see [`docs/limitations.md`](docs/limitations.md).

---

## Project documentation

Further technical details are available in the repository:

- [`docs/architecture.md`](docs/architecture.md) — System architecture and component responsibilities.
- [`docs/demo_script.md`](docs/demo_script.md) — Detailed scenario walkthrough.
- [`docs/limitations.md`](docs/limitations.md) — Known limitations and safety considerations.
- [`docs/`](docs/) — Additional design, implementation and evaluation documentation.

---

## About

CredResolve explores how an AI agent can connect business-facing problem reporting with engineering investigation and product workflows, while preserving evidence, accountability and human approval.

**The central idea:** an AI agent should not just answer a request. It should investigate, produce traceable work and involve the right human before consequential changes are accepted.

# CredResolve — AI Product & Engineering Agent

An AI-powered agent that helps business and operations teams turn problems and requests into actionable engineering work.

Users describe an issue in plain English. The agent investigates, gathers evidence, understands what needs to be done, and moves the request through the appropriate workflow.

## Live Demo

**[Open CredResolve Demo](https://upload-jovial-maternal.ngrok-free.dev)**

**[GitHub Repository](https://github.com/nava08/Autonomous_AI_Product_Agent)**

> Note: The live demo is hosted temporarily through ngrok. It is available while the application and tunnel are running.

## What it does

- **Bug Investigation:** Examines application logs, database records, APIs and source code to identify problems. It can propose a fix, run tests and create a PR for human review.
- **Requirement Gathering:** Asks follow-up questions, explores alternatives and generates structured Product Requirement Documents (PRDs).
- **Human Approvals:** Routes proposed changes and conflicting requirements to the appropriate people for approval.
- **Workflow Tracking:** Manages engineering tickets, follow-ups, ownership and requester validation.
- **Audit Trail:** Maintains a record of agent actions, evidence and decisions.

**Human approval is required for important decisions.** The agent cannot approve its own proposals, merge code or change configurations.

## Tech Stack

| Area | Technologies |
|---|---|
| Backend | Python, FastAPI |
| Frontend | React, Vite |
| Database | SQLite, SQL |
| LLM Integration | OpenRouter |
| Testing | Pytest, Playwright |
| Version Control | Git |

## How it works

1. A user submits a problem or requirement.
2. The agent gathers context and investigates using available tools.
3. It classifies the request as a bug, feature, enhancement or configuration issue.
4. It takes the appropriate action: proposes a fix, prepares a PRD or requests human approval.
5. Humans review important decisions before changes are accepted.
6. The case is tracked until completion and requester validation.

## Key Scenarios

The project includes five scenarios to demonstrate how the agent handles different situations:

- **S1 – Bug Investigation:** Identifies and fixes an incorrect dashboard calculation.
- **S2 – Product Requirement:** Converts a broad AI-productivity request into a structured PRD.
- **S3 – Configuration Issue:** Identifies an incorrect classification and routes the proposed correction for approval.
- **S4 – Conflicting Requirements:** Handles conflicting stakeholder requests and prevents authors from approving their own changes.
- **S5 – Failed Fix:** Detects a failed fix, rolls it back, investigates the failure and attempts a revised solution.

## Testing

- 422 backend tests.
- 11 browser tests.
- Replay-based evaluation covering the five main scenarios and additional robustness cases.

## Running Locally

**Requirements:** Python 3.11+, Node.js 18+ and Git.

Clone the repository:

```bash
git clone https://github.com/nava08/Autonomous_AI_Product_Agent.git
cd Autonomous_AI_Product_Agent
```

Start the demo:

```bash
chmod +x run.sh
./run.sh --demo
```

Open `http://localhost:8000` and select a demo user.

To enable live LLM interactions, configure your OpenRouter API key in the root `.env` file using `.env.example` as a reference.

## Project Limitations

Some external systems are simulated for the demonstration:

- Jira tickets are represented using local database records.
- GitHub PRs are simulated using local Git branches and database records.
- Notifications are handled inside the application.
- The Collections application is a fictional sandbox used for investigation and testing.

See [`docs/limitations.md`](docs/limitations.md) for details.

## Documentation

Additional documentation covering architecture, agent workflow, technical decisions, evaluation and the demo walkthrough is available in the [`docs/`](docs/) directory.

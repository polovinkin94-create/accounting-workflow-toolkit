# Accounting Workflow Toolkit | Design and code walkthrough

[Project overview and quick start](../README.md) · [Contributing](../CONTRIBUTING.md) · [Security and private data](../SECURITY.md)

## Business problem

Provide a reusable operations blueprint for accounting teams that need consistent daily work instructions, versioned policy and authorization checks, and an evidence trail without having to build a company-specific application from scratch.

## System design

```mermaid
flowchart LR
  A["Manual intake or authorized Google Tasks GET"] --> B["Stable local tasks"]
  R["Versioned policy, workflow, reference, software and role index"] --> C["Effective-version planning"]
  B --> C
  C -->|Ambiguity or missing authorization| X["Blocked review"]
  C -->|Valid plan| D["Independent approval"]
  D --> E["Ordered evidence steps"]
  E --> F["Local completion and audit"]
  G["Separate mock AP / AR data"] --> H["Independent mock posting controls"]
  C --> F
  D --> F
```

The diagram shows implemented local data flows, not a claim that all external actions are connected. Local registry and mock workflow; HTTP transport is tested against fixtures, not a live Google company. No document-content scan or accounting posting.

## Code map

| File or directory | Responsibility |
| --- | --- |
| [finance_ops.py](../finance_ops.py) | Policy/flow registry, stable task intake, planning, approvals, evidence and audit. |
| [config/finance_ops.example.json](../config/finance_ops.example.json) | Fictional editable company contract with versioned records and software presets. |
| [google_workspace.py](../google_workspace.py) | Read-only Google Tasks transport with pagination, assignment opt-in and dedup. |
| [google_oauth_sync.py](../google_oauth_sync.py) | Optional customer-owned OAuth launcher; ephemeral access token. |
| [ops_demo.py](../ops_demo.py) | Daily finance-operations simulation through the CLI. |
| [workflow.py](../workflow.py) | Independent AP/AR mock data and controlled local posting simulation. |
| [mcp_server.py](../mcp_server.py) | MCP stdio entry point limited to local mock operations. |
| [docs/COMPANY_ONBOARDING.md](../docs/COMPANY_ONBOARDING.md) | How to tailor the policy and reference index. |
| [tests](../tests) | Regression suite including an integrated local HTTP fixture and optional OAuth constructor. |

## Design decisions

| Decision | Reason |
| --- | --- |
| Versioned record selection | The exact effective policy, software snapshot and required reference versions attach to the work plan; changed inputs require fresh review. |
| Separate intake and authorization | An external task status is not approval to take a finance action. |
| Role-labelled evidence workflow | Only explicitly approved local plans progress through ordered evidence; labels are not authenticated identity. |
| Two independent demonstrations | The daily planning blueprint cannot automatically trigger even the separate mock posting flow. |

## How to validate

Follow the [reproducible quick start](../README.md) with generated fictional data, then run:

```bash
python -m unittest discover -s tests -v
```

Verified behavior includes:

- Three fictional checklists, ambiguous-task block and policy version transition.
- Read-only task retrieval, pagination, duplicate protection, changed-source invalidation and no remote write.
- Evidence ordering, reviewer independence and local audit history.

Use the repository's test workflow to reproduce results; the first private GitHub workflow completed successfully; consult the Actions tab for current status. No fixed financial samples, company data, secrets, private output or certifications are included.

## Next milestones

- Verify a customer-owned Google OAuth client and dedicated authorized task list.
- Validate approved policy synchronization, identity and role enforcement before any real accounting execution integration.

Feedback on correctness, data contracts and clearer documentation is welcome. Do not share confidential data in public issues or pull requests.

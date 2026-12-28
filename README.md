# Accounting Workflow Toolkit

**Verification:** 71/71 local automated tests passed; the initial private GitHub Actions workflow completed successfully. Check Actions for the current workflow status.

[Design & code walkthrough](docs/PROJECT_GUIDE.md) · [Public-source validation](docs/PUBLIC_VALIDATION.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

**A configurable finance-operations blueprint, version-aware task workflow, and controlled local AP/AR mock.**  
Python · SQLite · CLI · Model Context Protocol (MCP) stdio demonstration

Manual invoice and bill processing creates opportunities for duplicates, incorrect amounts, and poorly documented approvals. This project demonstrates a small, inspectable accounting control layer that validates incoming documents, puts them into a review queue, and records the outcome before simulating any ledger posting.

**This is a portfolio demonstration using invented companies and transactions, not a live accounting integration.** The offline demo uses no credentials; optional Google Tasks sync uses customer-authorized read-only OAuth. It never sends an invoice, pays a bill or calls QuickBooks.

## Install locally (v3.1.0)

Python 3.11+; the core has no third-party runtime dependencies. A source checkout or owner-authorized source archive is required. These packages are not published to a public package registry.

```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows PowerShell instead: .venv\Scripts\Activate.ps1
python -m pip install .
finance-ops-demo
accounting-workflow-demo
finance-ops library --as-of 2026-12-27
```

Run installed commands from a private working directory; they do not require a source checkout after installation. The original source-based commands below remain supported. See [developer reproduction and backup guide](docs/DEVELOPMENT.md) for wheel/source builds, private config, data backup and restoration.

## Start here: Finance operations blueprint (v3)

The [Company Onboarding Guide](docs/COMPANY_ONBOARDING.md) explains the business setup before the first task. The editable [example registry](config/finance_ops.example.json) supplies a fictional AP, AR and close policy/control library, versioned workflows, individual authorizations, independent review labels, pinned reference links and software presets. Daily tasks can be captured manually or imported with an optional Google Tasks **read-only** adapter. The workflow selects an effective version and records what was reviewed before any checklist is completed.

```mermaid
flowchart LR
  G[Explicit Google task lists] --> T[Local task intake]
  L[Manual local task] --> T
  R[Versioned policy / workflow / references / permissions] --> P[Plan and assign]
  T --> P
  P -->|Missing / ambiguous / outdated| X[Block for review]
  P -->|Unique effective versions| V[Independent review]
  V -->|Approved| C[Ordered evidence checklist]
  C --> Q[Local checklist complete]
  T --> A[(Local audit)]
  P --> A
  V --> A
  C --> A
```

**Run immediately (offline; Python 3.11+; no third-party packages needed):**

```bash
python ops_demo.py
python demo.py
python -m unittest discover -s tests -v
```

The operations demo uses the real CLI and disposable local database, completes fictional AP, AR and close checklists with evidence links, blocks an ambiguous task, and selects the new AP policy version when its effective date arrives. Compare [expected-ops-controls.json](examples/expected-ops-controls.json): three completed simulated checklists, one blocked task, nine documented steps, and 23 audit events. No actual Google account or books are accessed. The older AP/AR posting simulation is independent: an operations checklist never triggers a mock or production posting automatically.

### Configure your organization's library

Copy the example file to an ignored private location such as `config/company.local.json` (or a path outside this directory) before replacing any data. Do **not** put actual policy documents, employee names, customer records, financial values, Workspace tokens or private configuration in the repository. Use a protected local database and independent backups.

Registry structure:

| Collection | Customize |
|---|---|
| `policies` | Generic business rules, reviewer, approved document link and effective interval |
| `workflows` | Category, title routing terms, required policy/reference IDs, exact software version and ordered evidence steps |
| `references` | Approved reference ID/version, source type, exact HTTPS URL, source edition, note and effective interval |
| `software` | Named software/environment and reference snapshot identifier, verified version or approved configuration label |
| `authorizations` | Role, permitted review/step/complete action, workflow IDs and effective interval |
| `actors` | Named local actor labels and roles for authorization checks; not authenticated identity |
| `google_tasks` | Explicit opt-in, account alias, permitted task-list IDs, assignment opt-in and pagination limit |

Registry files reject duplicate JSON keys and are capped at a local size limit. Dates use `YYYY-MM-DD`, with inclusive `effective_from` and exclusive `effective_to` (null means open-ended). Only approved records with reviewer and review date on/before the action date qualify; missing or overlapping active versions, ambiguous title routing, stale registry/record, missing authorization, incompatible software and a completed/deleted external task block processing. An explicit intake category can resolve title ambiguity. A later effective policy requires fresh planning and review, not automatic continuation. The example AP v1→v2 change demonstrates this boundary.

**Reference library:** Link to approved internal documents, current SaaS help and appropriate accounting/IRS sources. The examples include IRS Publication 583, the FASB revenue-recognition overview and US Intuit data-import documentation. Their fictional version approval metadata is only an illustration of the registry schema; it is not a current regulatory opinion or an actual company's approval. Verify current content, jurisdiction, edition, retention rules and reviewer authority before reliance. The QuickBooks Online US `snapshot-2026-12-27` preset pins a fictional documentation review snapshot, not a claimed QuickBooks cloud release, live access or feature validation. Select actual product, version/tier/region and approved instructions for your organization. External source links are not fetched automatically; the editable registry is the authoritative local daily reference index. Versioning captures the selected records in the task plan/audit rather than changing the source documents.

### Run a daily manual task through the workflow

Use the sample configuration by omitting `--config`; for customized installs include the explicit private path. The following shows a full local workflow using sample actor labels. Substitute the task ID returned by intake for `<TASK_ID>` (in a shell, omit angle brackets).

```bash
python finance_ops.py library --as-of 2026-12-27
python -c "from pathlib import Path; Path('local-output').mkdir(exist_ok=True)"
python finance_ops.py --db local-output/ops.sqlite3 intake --actor demo-maker --source-id example-ap --title "Review vendor bill" --source-link https://example.invalid/source/example-ap
python finance_ops.py --db local-output/ops.sqlite3 plan <TASK_ID> --actor demo-maker --as-of 2026-12-27
python finance_ops.py --db local-output/ops.sqlite3 review <TASK_ID> --actor demo-reviewer --on 2026-12-27 --decision approve --reason "Synthetic evidence checked" --confirm
python finance_ops.py --db local-output/ops.sqlite3 step <TASK_ID> --actor demo-operator --on 2026-12-27 --step-id source --evidence https://example.invalid/evidence/source --confirm
python finance_ops.py --db local-output/ops.sqlite3 step <TASK_ID> --actor demo-operator --on 2026-12-27 --step-id validate --evidence https://example.invalid/evidence/validate --confirm
python finance_ops.py --db local-output/ops.sqlite3 step <TASK_ID> --actor demo-operator --on 2026-12-27 --step-id check --evidence https://example.invalid/evidence/check --confirm
python finance_ops.py --db local-output/ops.sqlite3 complete <TASK_ID> --actor demo-operator --on 2026-12-27 --confirm
python finance_ops.py --db local-output/ops.sqlite3 report
```

Create the ignored `local-output/` directory before running these commands. For authorized reject, choose `--decision reject`; rejected tasks cannot execute. Use `status <TASK_ID>` and `library --as-of YYYY-MM-DD` as daily review tools. Each recorded step is a manually supplied evidence pointer, not a verified attachment or automated accounting operation; example URLs are deliberately fictitious. The tool does not fetch URL contents. Separate roles and explicit confirmation are local workflow checks, not an identity provider or a legally binding signature. Reviewers must inspect actual records before real-world decisions.

### Optional Google Workspace integration: Google Tasks read-only

The transport uses the official **Tasks v1** API:

- `GET https://tasks.googleapis.com/tasks/v1/lists/{tasklist}/tasks`
- Required OAuth scope: `https://www.googleapis.com/auth/tasks.readonly`
- Only **explicitly configured** task-list IDs, with `showCompleted`, `showHidden`, `showDeleted` and pagination. No tasklist discovery, Gmail, Calendar, full Drive scan, remote writes or implicit wildcard. Assigned Docs/Chat tasks are excluded by default; set `include_assigned: true` to request them and retain the assignment surface metadata only. Underlying Docs/Chat content is not fetched.
- Configure an account alias unique to the authorized account/list set; this is a user-entered namespace, not independent identity verification. Titles, scheduled date, source link, source status and update revision are retained locally; notes, attached content, task descendants outside scope, and the distinct Google task `deadline` field are not imported. Scheduled `due` is date only and not interpreted as deadline or time.
- Repeated unchanged snapshots are idempotent. Updated source records invalidate local review; external completion/deletion cannot complete accounting work. Missing tasks are not silently deleted or completed. All authorized lists/pages must fetch successfully before local intake (local cap of 20,000 tasks per run); malformed data, repeated tokens, cap exhaustion, stale/conflicting revisions or failure on any list stop the batch. Transient GETs retry at most twice, with no partial import.

**Onboard the adapter privately:**

1. Create a customer-owned Google Cloud project, enable Tasks API, configure its OAuth consent screen and approved users, and create a Desktop OAuth client following the [official Google desktop flow](https://developers.google.com/identity/protocols/oauth2/native-app). Keep the downloaded OAuth JSON outside all repos. Use only the read-only Tasks scope.
2. In your private registry file, enable `google_tasks.enabled`, set an alias, enter only the explicit approved `allowed_list_ids`, leave `include_assigned` false unless approved, and review the page limit. All list IDs must be actual IDs, not display names or `@default`.
3. Optional official OAuth library launcher (no persisted token, no token printed):

```bash
python -m pip install -r requirements-google.txt
python google_oauth_sync.py --client-secrets <PRIVATE_DESKTOP_OAUTH_JSON> --db <PRIVATE_DB> --config <PRIVATE_CONFIG_JSON> --actor demo-maker --confirm-read
```

This explicitly opens browser consent and injects a short-lived token into the child process environment for one sync. The project does not persist or refresh credentials, and no real Google consent or account sync is represented in verified results. Repeat with renewed authorization when expired. A production scheduler would need a separate customer-approved refresh-token secret store, retention policy, access review and provider account validation.

If an authorized local process already obtained a suitable short-lived read-only token via customer-owned OAuth, it may supply it securely in the `GOOGLE_TASKS_ACCESS_TOKEN` process environment and run:

```bash
python finance_ops.py --db <PRIVATE_DB> --config <PRIVATE_CONFIG_JSON> sync-google --actor demo-maker --confirm-read
```

Never place the token in shell history, configuration JSON, source code, query strings, logs, command-line arguments or a public repository. The transport never prints the credential, follows no HTTP redirects, and performs no authorization flow unless the explicitly launched helper is invoked. In each case, `--confirm-read` and a configured preparer are required before provider access. Review your local scope and data before authorization; the resulting database contains private task titles and IDs. Revoke access through Google if no longer required.

**Verified scope:** Tests exercised the genuine HTTP request/parser against an independent loopback mock server using official-like Tasks v1 schema, including paginated lists, authorization-header presence, scope filters, repeated snapshots, updated/completed records, retries, redirects and incomplete-fetch failures. An integrated HTTP-to-workflow acceptance test traverses an explicitly opted-in fictional Docs-assigned Google task with no notes, separate scheduled date, matching an effective-date policy, authorized review, ordered evidence, local completion, idempotent re-sync and source-completion reopening without duplicate approval or accounting posting. No live account, production OAuth request, automated Workspace mutation, QuickBooks connection, Calendar integration or Google Docs reference-body sync was tested. A future explicit `documents.get` read-only reference-snapshot adapter could check only approved document IDs with owner-reviewed hashes; do not treat it as implemented or assume the editable index synchronizes policy bodies today.

## What it demonstrates

| Accounting objective | Implementation |
|---|---|
| Validate source records | Required fields, canonical document ID, ISO dates, currency and exact-cent amounts |
| Enforce workflow state | Pending → approved or rejected; only approved documents can be mock-posted |
| Separate preparation from review | Distinct actor labels and explicit local reviewer confirmation |
| Avoid duplicate entries | Stable source ID plus content fingerprint; retry returns the original record/posting |
| Maintain traceability | Persistent audit events and mock journal entries with append-only SQLite triggers |
| Support agentic workflows safely | A limited MCP server previews/reads by default; locally opted-in draft queue only; never approves or posts |

## Workflow

```mermaid
flowchart LR
  A[Invoice or bill JSON] --> B[Validate and normalize]
  B --> C[(SQLite: pending)]
  X[Local MCP client - queue opt-in] --> B
  C --> D{Local operator review}
  D -->|Explicit approval| E[Approved]
  D -->|Rejected| F[Rejected; no posting]
  E --> G[Simulate balanced journal]
  G --> H[(Journal + audit)]
  C --> H
  D --> H
```

A customer invoice debits Accounts Receivable and credits Revenue in the illustrative ledger. A vendor bill debits Expense and credits Accounts Payable. Each posting has one stable identity, and the debit and credit use the same validated total. This is deliberately a two-account example, not a full chart-of-accounts or revenue-recognition engine.

## Quick start

Requires Python 3.11+ and no third-party packages.

```bash
python demo.py
python -m unittest discover -s tests -v
```

The demo generates synthetic invoice and bill data locally, uses a fresh temporary SQLite file, calls the CLI for each step, tests that a pending document cannot post, retries a completed posting, prints an amount-free control summary, and removes the temporary database and input files. See [expected-control-summary.json](examples/expected-control-summary.json) for the checked public-safe output. No dollar values or precomputed monetary sample totals are stored in this repository.

### Example control results

| Fictional document | Final state | Journal direction | Control |
|---|---|---|---|
| AR-0007, customer invoice | Posted (mock) | DR Receivables / CR Revenue | Balanced |
| AP-0012, vendor bill | Posted (mock) | DR Expense / CR Payables | Balanced |
| **Overall** | **2 postings** | **Debit equals credit** | **Documents reconcile** |

The demo records six audit events: submission, approval and mock posting for each document. A blocked pre-approval posting and a repeated completed posting do not create extra journal entries.

The default demo never prints monetary values, even though they are generated and validated internally. For repeatable local testing, use an optional `--seed`; only if you deliberately need simulated amounts on your own machine, add `--show-amounts`. Do not commit full-output logs.

### Walk through a persistent review queue

Generate fresh synthetic records in the ignored local directory `generated/` and begin with a new local file, for example `review-demo.sqlite3`. The following status and report commands reveal generated monetary values locally; do not publish their outputs.

```bash
python generate_examples.py --out generated --seed local-demo
python workflow.py --db review-demo.sqlite3 submit generated/invoice.json --preparer demo-maker
python workflow.py --db review-demo.sqlite3 status AR-0007

# A pending document cannot post (expected exit code 2).
python workflow.py --db review-demo.sqlite3 post AR-0007 --operator demo-operator

# A separate local reviewer must inspect the sample and provide explicit confirmation.
python workflow.py --db review-demo.sqlite3 approve AR-0007 --reviewer demo-reviewer --reason "Sample checked" --confirm
python workflow.py --db review-demo.sqlite3 post AR-0007 --operator demo-operator
python workflow.py --db review-demo.sqlite3 report
```

To reject a pending record, use `reject` with the same reviewer, reason and confirmation options; a rejected record cannot post. In this example, rejected documents are retained instead of edited. A corrected document needs a new source identity and an explicit external reference to the earlier one.

## Agent interface (optional)

The repository includes a minimal **local MCP 2025-06-18 stdio demonstration**. It uses newline-delimited JSON-RPC over standard input/output, negotiates the documented legacy initialization lifecycle and advertises three read-only tools by default, with one optional locally opted-in queue tool:

| Tool | Input | Effect |
|---|---|---|
| `preview_document` | A synthetic document generated locally, matching the JSON schema | Validate/normalize without writing |
| `queue_document` (optional) | Same schema | Submit with fixed `mcp-preparer` role; no posting |
| `document_status` | `source_id` | Read draft, reviewer status and optional posting ID |
| `workflow_report` | Empty object | Read the mock journal and audit history |

Run it as a subprocess:

```bash
python mcp_server.py --db review-demo.sqlite3
```

By default the server uses SQLite read-only mode and never creates a database; preview works even if none exists. Existing database reads require a file initialized by the local CLI. For explicit local authorization to create **draft queue entries only**, append `--allow-queue` when launching the server. No approval or financial posting is exposed.

A local MCP host that supports the negotiated protocol can be configured to launch this command with absolute paths. For example, an illustrative host configuration is:

```json
{
  "mcpServers": {
    "accounting-review-demo": {
      "command": "python",
      "args": ["/absolute/path/accounting-workflow-toolkit/mcp_server.py", "--db", "/absolute/path/review-demo.sqlite3"]
    }
  }
}
```

Host configuration formats and support vary. The included subprocess test performs the handshake, discovers tools, checks default no-write behavior, opts into drafting, queues a document, checks its status, attempts a nonexistent approval tool and verifies it cannot post. It does not prove compatibility with a particular AI host or a production accounting system.

## Controls and limitations

- Financial arithmetic uses integer cents, not binary floating point. Amounts must arrive as positive decimal strings, with at most two fractional digits; actual generated values are not committed.
- The source ID is unique across this sample store. A normalized, identical replay is accepted idempotently; conflicting content under the same ID is rejected. The sample supports USD, positive amounts and a fixed two-account mapping only.
- SQLite transactions keep the state transition, corresponding journal write and audit event together. Journal and audit rows resist ordinary UPDATE/DELETE statements through triggers. They are **not cryptographically tamper-proof**.
- Separate CLI actor names and an explicit `--confirm` flag demonstrate approval controls; they are **not authentication**, and do not establish the identity or authority of a human. Restrict the local database and CLI to a trusted operator; an unrestricted process with filesystem access could bypass these controls.
- The MCP server is read-only by default; local `--allow-queue` explicitly enables draft submissions, and the server intentionally excludes approval/posting tools. The local CLI must perform the separate review and simulated posting. This is an educational prototype, not a guarantee that an AI host cannot invoke shell commands or directly edit storage.
- Taxes, credits, discounts, split accounts, invoice payments, exchange rates, account mappings, legal/compliance determinations, and book-system import or posting are not implemented. The sample data must not be fed into live books.
- No connection to Intuit, QuickBooks, payment processors or LLM services. A production adapter would require authorization, a reviewed API contract, secure credential storage, access control, error recovery, reconciliation and live sandbox validation before deployment.

## Project structure

```text
finance_ops.py              versioned registry, task plan/approval/checklist, local audit, CLI
google_workspace.py         optional allowlisted Google Tasks read-only transport
google_oauth_sync.py        optional customer-owned one-sync OAuth launcher
ops_demo.py                 offline v3 workflow demo
config/finance_ops.example.json fictional editable policy and workflow library
docs/COMPANY_ONBOARDING.md  company-specific configuration guide
workflow.py                 AP/AR validation, state machine, SQLite storage, CLI
mcp_server.py               limited local MCP tool adapter
demo.py                     end-to-end disposable demo
generate_examples.py        local on-demand synthetic fixture generator
examples/                   verified amount-free control summary
tests/test_workflow.py      ledger, control, CLI, and wire-protocol tests
.github/workflows/tests.yml configured CI matrix (initial private hosted run passed)
```

### Technical references

- Google Tasks [list](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks/list), [task schema](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks), [authorization scopes](https://developers.google.com/workspace/tasks/auth), [desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app).
- Registry examples: [IRS Publication 583](https://www.irs.gov/publications/p583), [IRS business recordkeeping](https://www.irs.gov/businesses/small-businesses-self-employed/how-should-i-record-my-business-transactions), [FASB revenue overview](https://fasb.org/projects/recently-completed-projects/revenue-recognition-summary), [Intuit US import FAQ](https://quickbooks.intuit.com/learn-support/en-us/help-article/import-export-data-files/common-questions-importing-data-quickbooks-online/L4OYJRFdj_US_en_US).
- Model Context Protocol [stdio transport](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports), [initialization lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle), [tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools) (pinned 2025-06-18 revision).
- Python standard library `sqlite3`, `decimal`, `hashlib`, and `unittest`.

All generated data are fictitious and local. The public-safe files show only control relationships, workflow states and non-monetary counts. The source is an original, standalone example of a finance automation workflow with an agent interface and human-review step; no employer system, private data or production implementation is represented.

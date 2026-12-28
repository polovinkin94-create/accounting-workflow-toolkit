# Tailor the Accounting Workflow Toolkit to your business

This guide describes the business setup for a local, approval-first blueprint. The repository examples are fictional; use the exact CLI and setup instructions in the [README](../README.md) for the implemented functionality. Do not place your company's real policy files, credentials, tasks, approvals, financial records, or generated reports in a shared or public repository.

## 1. Decide what the system should cover

Start with one narrow operational area, such as accounts payable document review, receivables support, or the monthly close. Record these decisions with a responsible business owner before connecting any task source:

| Decision | Your business should define |
|---|---|
| Organization and jurisdiction | Legal entity or operating scope, applicable reporting and tax frameworks, fiscal calendar and time zone |
| Accounting workflows | The named processes in scope, the documents and checks each requires, and who owns exceptions |
| Software preset | Product, edition/region, approved configuration or API version, environment, and validation date |
| Authority | Named preparer, reviewer and operator roles; independent approval requirements; escalation owner |
| Evidence | Required source identifiers, document references, checks and review history |
| Task sources | Exact authorized Google task lists and any separately supported source IDs; personal and unrelated task lists are out of scope |
| Publication and retention | Who may access the local store and logs, how long records are retained, and where copies or backups belong |

The system cannot infer your company policy from a task title, email, invoice, external document, or third-party instruction. Those inputs may provide facts or a proposed action but are not permission to perform it.

## 2. Establish your policy and reference index

Copy the [fictional example configuration](../config/finance_ops.example.json) into an ignored private working directory. Never edit the example into a real-company configuration that then gets committed. Use the supplied schema as a starting point, not an adopted policy.

Maintain distinct records for:

- **Company policies:** approved policy ID and revision, effective date range, business owner or reviewer, approved document reference, scope and controls.
- **Workflow procedures:** versioned process ID, applicable policy, explicit task matching criteria, required ordered steps, references and the approved software preset.
- **Authorization rules:** role, permitted actions, covered workflow, applicable dates and revision. Assign people to roles through your own approved access process; the demonstration's actor labels do not authenticate a person.
- **External references:** edition or review date, official source URL, purpose, applicable scope and reviewer note. An external guide informs the authorized reviewer; it does not grant access, create a filing obligation or make an accounting decision.
- **Software presets:** provider and actual account edition or API version, validated configuration, process coverage, environment, and date checked. A cloud product may update continuously; pin your own validated configuration and documentation snapshot rather than inventing an exact vendor release number.

Use an explicitly approved revision with a known effective window. Do not silently edit a prior approved version. Create a new reviewable revision for a changed policy or software preset, and re-evaluate work affected by the change. Overlapping effective versions, missing references and ambiguous task matches should be resolved by the owner before work continues.

### External reference examples, not accounting determinations

For a US software business whose reviewer has determined the guidance applies:

| Area | Reference | How to use it |
|---|---|---|
| Books and records | [IRS Publication 583](https://www.irs.gov/publications/p583), [IRS recordkeeping overview](https://www.irs.gov/businesses/small-businesses-self-employed/how-should-i-record-my-business-transactions) | Check the evidence and recordkeeping requirements appropriate to the business. |
| Revenue from contracts | [FASB revenue recognition project overview](https://fasb.org/projects/recently-completed-projects/revenue-recognition-summary) | Identify which issues need a reviewer to consult current authoritative GAAP and applicable contracts; do not treat billing as automatic revenue recognition. |
| Vendor software | [Intuit QuickBooks Online US import guidance](https://quickbooks.intuit.com/learn-support/en-us/help-article/import-export-data-files/common-questions-importing-data-quickbooks-online/L4OYJRFdj_US_en_US) | Confirm your actual product edition, account settings, regional requirements and current workflow before using a file format or software operation. |

Publication editions and software documentation can change. Set a review cadence with the responsible owner and replace stale references with a reviewed new revision. For other jurisdictions, frameworks or accounting methods, substitute the appropriate authoritative sources and obtain qualified guidance. This project does not certify tax or accounting compliance.

## 3. Connect only relevant tasks

In a dedicated test Google Workspace account or a newly created synthetic task list, authorize only the documented read-only scopes in the README and configure the exact allowed list identifiers. Follow the customer's own OAuth setup and IT approval process. Never copy tokens, OAuth client files, real IDs or account details into source control.

An initial refresh should retrieve the complete set of configured source pages before recording a successful check. Re-running it should not create duplicates. A change in external task status is separate from review and execution in this toolkit. A failed, partial or expired-credential sync is not proof that a task disappeared or was completed. This design intentionally does not write back, email, move documents or post to an accounting system.

## 4. Run a representative workflow end to end

Use fictional tasks and local examples first. For each type of task, verify:

1. Intake receives one stable task ID, source and timestamp (without implicitly authorizing the task).
2. The task resolves to the appropriate approved workflow, policy revision, reference set and software preset. Unknown or conflicting cases go to review rather than guessing.
3. The reviewer sees the exact process and evidence expected, and gives an explicit decision under the applicable authorization.
4. The required checklist evidence is recorded in order. Source documents and current business records remain unchanged by preview actions.
5. Completion is allowed only with the required approved steps; the history identifies the rule versions and status. Repeating the same source refresh cannot repeat a local financial activity.

Try failure cases as well: an unrecognized task, multiple matching workflows, wrong role, missing evidence, retired policy, changed policy revision, expired login, partial API response, and a repeated source task. Reconcile the resulting review queue and make sure no outside system was changed.

## 5. Validate before a real-business rollout

| Gate | Acceptance evidence |
|---|---|
| Source scope | Actual source IDs authorized by the business; no unrelated Workspace reads |
| Provider connection | User-owned OAuth login, read-only API call through a designated sandbox/test list, exact identity and retry behavior confirmed |
| Policy library | Approved configuration version tied to the signed-off company policies and current references |
| Routing | Representative AP, AR and close tasks resolve correctly; ambiguous cases remain blocked |
| Authorization | Real identity, role enforcement and segregation of duties provided by an appropriately secured deployment |
| Reconciliation | Complete source coverage, no duplicate task or posting, exceptions and review history repeatable |
| Operations | Protected storage, credential handling, backup/recovery, logging redaction, data deletion/retention and a defined owner |

The local blueprint does not supply production identity management, a hosted scheduler, a verified live accounting connector or an organization-wide data governance program. An optional real connector must be validated against the appropriate nonproduction service before any wider deployment. Any future write-back, email, approval automation or financial-system posting needs separately defined permission, review, testing and explicit authorization. Local mock posting remains a demonstration only.

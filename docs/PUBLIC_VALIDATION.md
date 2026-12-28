# Public-source reference and workflow validation

Reviewed 2026-12-28 UTC. The project is local and generic. The public-source review validates references and exercises controls; it does not establish compliance, customer-specific policy approval, or live provider connectivity.

## Official references and practical relevance

| Reference | Public evidence reviewed | What the toolkit supports |
|---|---|---|
| [IRS Publication 583 (December 2024 edition)](https://www.irs.gov/publications/p583) and [IRS transaction recordkeeping](https://www.irs.gov/businesses/small-businesses-self-employed/how-should-i-record-my-business-transactions) | Retaining evidence and maintaining complete, retrievable electronic records | AP original vendor evidence, AR customer evidence, close reconciliation pointers and local review/audit records |
| [FASB revenue-recognition project overview](https://fasb.org/projects/recently-completed-projects/revenue-recognition-summary) and [FASB Topic 606 post-implementation review](https://storage.fasb.org/Post-Implementation%20Review%E2%80%94Revenue%20from%20Contracts%20with%20Customers%20%28Topic%20606%29.pdf) | Revenue guidance concerns contracts, obligations, consideration and timing of recognition; the project overview is not a substitute for the applicable Codification | AR and close plans point to the reference for human inspection; neither invoice dates nor checklist completion determine revenue recognition |
| [US QuickBooks importing FAQs](https://quickbooks.intuit.com/learn-support/en-us/help-article/import-export-data-files/common-questions-importing-data-quickbooks-online/L4OYJRFdj_US_en_US) and [US invoice import](https://quickbooks.intuit.com/learn-support/en-us/help-article/import-export-data-files/import-multiple-invoices/L7E9Xrd8l_US_en_US) | Product/tier and account settings matter; bill import is subscription-dependent, and the documented bulk invoice path excludes accounts configured for sales tax | AP/AR software reference preset pins a fictional review snapshot; no QBO import or posting is attempted |
| [Google Tasks list method](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks/list), [task resource](https://developers.google.com/workspace/tasks/reference/rest/v1/tasks) and [OAuth scopes](https://developers.google.com/workspace/tasks/auth) | Task-list GET endpoint, explicit pagination, completed/hidden/deleted and assigned-task options, read-only scope; scheduled due date is distinct from deadline | Local mock-wire-tested read-only adapter, explicitly allowlisted lists, review invalidation on updates; no remote mutation or live account test |

## Independent reference-driven scenario

The shipped versioned registry was read and its selected references checked against the actual official URLs above. Three simulated tasks (vendor bill review, customer invoice review, month-end close evidence review) were created locally using public documentation links as **reference-review pointers**, not fabricated proof of a real invoice, contract or bank reconciliation.

| Control observation | Result |
|---|---|
| AP plan selects the exact IRS and US provider bill-help URLs | Pass |
| AR plan selects the exact IRS, FASB and US provider invoice-help URLs | Pass |
| Close plan selects the exact IRS and FASB URLs | Pass |
| Earlier AP plan cannot be approved after its fictional effective-date boundary; replanning selects v2 | Pass |
| All three fictional approved flows complete their ordered review steps | Pass — 9 documented steps |
| Draft status on the IRS reference blocks a subsequent AP plan | Pass |

The AP version transition is **fictional company policy metadata**, not a claim that the IRS or FASB rule changes on that date. A human must independently review and approve an organization's real policies, editions, source records, effective dates and roles. No actual accounting entries were posted. The local mock AP/AR demo, registry control suite, OAuth constructor and simulated HTTP tests are separate technical evidence; no real credentials or remote account were used.

A customer should copy the registry to a private path, substitute approved current reference links and applicable product/version, and independently verify underlying documents before review. See [Company Onboarding](COMPANY_ONBOARDING.md). No standards text or third-party financial file is redistributed.

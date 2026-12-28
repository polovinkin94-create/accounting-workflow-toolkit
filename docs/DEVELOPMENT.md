# Developer install, release and recovery

**Candidate version:** 3.1.0. Core: Python 3.11+; standard library only. CI source-test matrix: Python 3.11–3.13. Local clean packaging validation uses the installed Python version recorded in the build evidence. Cross-platform/remote CI is a configured gate, not proof of an executed hosted build.

## Clean delivery build

From an owner-authorized source checkout or archive, create a virtual environment, activate it, install the build tools, build and check distributions:

```bash
python -m venv .venv-build
source .venv-build/bin/activate
python -m pip install build twine
python -m build --outdir ../private-release
python -m twine check ../private-release/*
python -m unittest discover -s tests -v
```

Windows PowerShell activation: `.venv-build\Scripts\Activate.ps1`. Build tools require package downloads; the installed core does not. For an offline environment with setuptools and wheel already present, an alternative is calling the PEP 517 backend build functions for sdist/wheel. Do not upload any artifact to a registry or GitHub until ownership and redistribution rights are reviewed. Archive checksums and build environment versions alongside the private artifact; build output is not itself a cryptographic proof of source identity. A verified fresh source copy, no generated financial files, and a successful package install are release prerequisites.

## Install and smoke test the actual wheel

Create a clean venv in a different working directory, then install the specific wheel filename from the owner-approved release folder. No network or runtime dependencies are required.

```bash
python -m venv .venv-runtime
source .venv-runtime/bin/activate
python -m pip install --no-index --no-deps /path/to/approved-release.whl
finance-ops-demo
accounting-workflow-demo
finance-ops library --as-of 2026-12-27
```

Use `python -m pip show accounting-workflow-toolkit` to inspect installed version. The tool is usable locally without any employer configuration, real credentials or provider access.

## Safe work and backups

- Keep the source tree, private working data, config, credentials, and generated outputs separate. Use a private OS-account-controlled directory outside the source tree; do not place live financial files in Git, build artifacts, issue reports, cloud sharing, logs, or example folders.
- Save complete source plus pyproject, lock or record build-tool versions, docs, tests, and package artifact in an owner-controlled versioned backup. Record SHA-256 checksums; restore into a **new** empty directory, check the archive contents and checksum, recreate the venv and run the same source tests and installed CLI smoke checks. Keep previous known-good versions; never overwrite the only copy.
- Back up local input files and output review evidence separately, with permissions and encryption appropriate for financial data. Retain source lineage and input hashes privately; a content hash is evidence of byte identity, not source truth or authorization.
- Review schema/version changes before restoring production-like data; no automatic migration or external posting is implied. Do not manually alter audit or review records to force a result.

The installed package includes the fictional finance operations registry (config format version 1) and public-safe expected control summaries. For a real setup, copy the repository's example JSON to a private path, change only after authorized review, and pass `--config` explicitly. Review schema rules and effective dates in [Company Onboarding](COMPANY_ONBOARDING.md). Local actor names are not authenticated users. Google Tasks remains optional; its customer-authorized read-only OAuth launcher requires the separate `google` extra (install with `python -m pip install '.[google]'` from source). Real authentication has not been tested.

For a local SQLite state backup, stop all CLI writers and MCP processes first. Use SQLite's consistent backup API, not a blind copy of a database with outstanding WAL data. In a trusted private directory, use:

```python
import sqlite3
from pathlib import Path

source = Path("operations.sqlite3").resolve(strict=True)
target = Path("operations-backup.sqlite3").resolve()
if target.exists():
    raise FileExistsError(target)
with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src:
    with sqlite3.connect(target) as dst:
        src.backup(dst)
        assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
```

Keep corresponding registry versions and evidence pointers together. Restore the verified backup under a new name; open the restored copy with the applicable report command and compare review/audit event counts to the archived baseline before selecting it for work. Test the corresponding AP/AR database and operations database separately. Because these local examples do not authenticate users or tamper-proof storage, administrative and encryption controls are a deployment responsibility.

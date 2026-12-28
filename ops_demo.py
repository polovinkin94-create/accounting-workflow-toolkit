"""Run the local reference-index and finance task lifecycle via documented CLI."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def run_demo():
    with tempfile.TemporaryDirectory(prefix="finance-ops-demo-") as work:
        db = Path(work) / "operations.sqlite3"

        def run(*args):
            proc = subprocess.run([sys.executable, str(ROOT / "finance_ops.py"), "--db", str(db), *args],
                                  cwd=ROOT, text=True, capture_output=True, timeout=10, check=True)
            return json.loads(proc.stdout)

        earlier = "2026-12-27"
        later = "2027-01-01"
        old_index = run("library", "--as-of", earlier)
        new_index = run("library", "--as-of", later)
        select_ap = lambda index: next(p["version"] for p in index["index"]["policies"] if p["id"] == "ap-source-review")
        tasks = []
        for identity, title in (("demo-ap", "Review vendor bill"), ("demo-ar", "Review customer invoice"),
                                ("demo-close", "Prepare month-end close"), ("demo-ambiguous", "Vendor bill and customer invoice")):
            rid = run("intake", "--actor", "demo-maker", "--source-id", identity, "--title", title,
                      "--source-link", "https://example.invalid/source/" + identity)["task_ids"][0]
            planned = run("plan", rid, "--actor", "demo-maker", "--as-of", earlier)
            if planned["state"] == "blocked":
                tasks.append({"example": identity, "state": "blocked", "exception": planned["plan"]["exception"]})
                continue
            run("review", rid, "--actor", "demo-reviewer", "--on", earlier, "--decision", "approve",
                "--reason", "Fictional source and checklist reviewed", "--confirm")
            for step in planned["plan"]["workflow"]["steps"]:
                run("step", rid, "--actor", "demo-operator", "--on", earlier, "--step-id", step["id"],
                    "--evidence", "https://example.invalid/evidence/" + step["id"], "--confirm")
            completed = run("complete", rid, "--actor", "demo-operator", "--on", earlier, "--confirm")
            tasks.append({"example": identity, "state": completed["state"],
                          "workflow": planned["plan"]["workflow"]["id"],
                          "policy": planned["plan"]["policy"]["id"],
                          "policy_version": planned["plan"]["policy"]["version"],
                          "reference_count": len(planned["plan"]["references"]),
                          "software_version": planned["plan"]["software"]["version"],
                          "steps_completed": len(completed["steps"])})
        report = run("report")
        return {"mode": "synthetic_local_checklists", "policy_effective_date_rollover": {
                    "earlier": select_ap(old_index), "later": select_ap(new_index)},
                "tasks": tasks, "audit_event_count": len(report["audit"]),
                "real_accounting_posted": False, "google_account_accessed": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(run_demo(), indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

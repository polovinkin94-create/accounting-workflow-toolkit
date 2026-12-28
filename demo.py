"""Run the synthetic workflow through its CLI with a public-safe control summary."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile

if __package__:
    from .generate_examples import write_examples
else:
    from generate_examples import write_examples

ROOT = Path(__file__).resolve().parent


def run_demo(*, seed: str | None = None, show_amounts: bool = False):
    with tempfile.TemporaryDirectory(prefix="accounting-workflow-demo-") as tmp:
        database = Path(tmp) / "demo.sqlite3"
        fixtures = write_examples(Path(tmp) / "inputs", seed=seed)

        def call(*args, expected=0):
            command = [sys.executable, str(ROOT / "workflow.py"), "--db", str(database), *args]
            result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=10)
            if result.returncode != expected:
                raise RuntimeError(f"Expected return code {expected}, got {result.returncode}: {result.stderr}")
            return json.loads(result.stdout) if expected == 0 else result.stderr.strip()

        call("submit", str(fixtures["invoice"]), "--preparer", "demo-maker")
        call("submit", str(fixtures["bill"]), "--preparer", "demo-maker")
        blocked = call("post", "AR-0007", "--operator", "demo-operator", expected=2)
        for source in ("AR-0007", "AP-0012"):
            call("approve", source, "--reviewer", "demo-reviewer", "--reason", "Synthetic example verified", "--confirm")
            call("post", source, "--operator", "demo-operator")
        retry = call("post", "AR-0007", "--operator", "demo-operator")
        result = call("report")
        control_summary = {
            "mode": result["mode"],
            "pre_approval_post_blocked": "only an approved document can be posted" in blocked,
            "retry_prevented_duplicate": retry["replayed"],
            "documents": [{"source_id": d["source_id"], "state": d["state"]}
                          for d in result["documents"]],
            "journal": [{"source_id": row["source_id"], "debit_account": row["debit_account"],
                         "credit_account": row["credit_account"],
                         "balanced": row["debit_cents"] == row["credit_cents"]}
                        for row in result["journal"]],
            "control_totals_balanced": result["totals"]["debit_cents"] == result["totals"]["credit_cents"],
            "document_totals_reconcile": sum(d["amount_cents"] for d in result["documents"])
                                          == result["totals"]["debit_cents"],
            "audit_event_count": len(result["audit"]),
        }
        if show_amounts:  # Local explicit opt-in; don't publish this output.
            return {"controls": control_summary, "local_generated_report": result}
        return control_summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", help="Optional repeatable generator seed")
    parser.add_argument("--show-amounts", action="store_true", help="Explicitly include generated values in local output")
    args = parser.parse_args()
    print(json.dumps(run_demo(seed=args.seed, show_amounts=args.show_amounts), indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

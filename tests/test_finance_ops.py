import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from workflow import WorkflowError
from finance_ops import Registry, OpsStore, sync_tasks, MAX_CONFIG_BYTES

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/finance_ops.example.json").read_text())
DAY = "2026-12-27"
LATER = "2027-01-01"
URL = "https://example.invalid/evidence/demo"


def source(*, source_id="local:bill", title="Review vendor bill", category=None,
           external_status="open", updated=None):
    return {"source_id": source_id, "title": title, "category": category, "due_date": None,
            "source_link": URL, "external_status": external_status, "updated": updated, "assignment_kind": None}


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "ops.sqlite3"
        self.reg = Registry(copy.deepcopy(CONFIG))
        self.store = OpsStore(self.db)

    def intake(self, record=None):
        return self.store.intake([record or source()], registry=self.reg, actor="demo-maker")["task_ids"][0]

    def plan(self, task_id, as_of=DAY, registry=None):
        return self.store.plan(task_id, registry=registry or self.reg, actor="demo-maker", as_of=as_of)

    def review(self, task_id, on=DAY, actor="demo-reviewer", registry=None, decision="approve", confirmed=True):
        return self.store.review(task_id, registry=registry or self.reg, actor=actor, on=on,
                                 decision=decision, reason="Synthetic evidence verified", confirmed=confirmed)

    def steps(self, task_id, step_id, on=DAY, actor="demo-operator", confirmed=True):
        return self.store.step(task_id, registry=self.reg, actor=actor, on=on,
                               step_id=step_id, evidence=URL + "/" + step_id, confirmed=confirmed)

    def complete(self, task_id, on=DAY, confirmed=True):
        return self.store.complete(task_id, registry=self.reg, actor="demo-operator", on=on, confirmed=confirmed)

    def test_library_selects_policy_versions_and_software(self):
        for day, version in ((DAY, "v1"), (LATER, "v2")):
            doc = self.reg.library(day)
            self.assertEqual(doc["exceptions"], [])
            selected = [r for r in doc["index"]["policies"] if r["id"] == "ap-source-review"]
            self.assertEqual(len(selected), 1)
            self.assertEqual(selected[0]["version"], version)
            qbo = [r for r in doc["index"]["software"] if r["id"] == "qbo-us-reference"][0]
            self.assertEqual(qbo["execution_mode"], "mock_only")

    def test_config_validation(self):
        changed = copy.deepcopy(CONFIG)
        changed["workflows"][0]["policy_id"] = "unknown"
        with self.assertRaises(WorkflowError):
            Registry(changed)
        changed = copy.deepcopy(CONFIG)
        changed["software"][0]["execution_mode"] = "production"
        with self.assertRaises(WorkflowError):
            Registry(changed)
        changed = copy.deepcopy(CONFIG)
        changed["authorizations"][0]["workflow_ids"].append("unknown")
        with self.assertRaises(WorkflowError):
            Registry(changed)

    def test_registry_file_rejects_nested_duplicate_keys_and_oversize(self):
        path = Path(self.tmp.name) / "registry.json"
        path.write_text('{"actors":{"reviewer":["reviewer"],"reviewer":["operator"]}}')
        with self.assertRaisesRegex(WorkflowError, "duplicate"):
            Registry.load(path)
        path.write_bytes(b" " * (MAX_CONFIG_BYTES + 1))
        with self.assertRaisesRegex(WorkflowError, "size limit"):
            Registry.load(path)

    def test_match_independent_ap_ar_close_policy(self):
        for title, expected in (("Review vendor bill", "ap"), ("Reconcile customer invoice", "ar"), ("Prepare month-end close", "close")):
            result = self.reg.match(source(title=title), DAY)
            self.assertEqual(result["workflow"]["id"], expected + "-review")
            self.assertEqual(result["policy"]["id"], expected + "-source-review")
            self.assertTrue(any(r["kind"] == "irs" for r in result["references"]))
            self.assertEqual(result["software"]["version"], result["workflow"]["required_software_version"])

    def test_explicit_category_routes_when_title_ambiguous(self):
        task_id = self.intake(source(title="Vendor bill and customer invoice", category="AR"))
        result = self.plan(task_id)
        self.assertEqual(result["plan"]["workflow"]["id"], "ar-review")

    def test_ambiguous_title_and_no_match_are_blocked(self):
        for title in ("Vendor bill and customer invoice", "Unknown workflow"):
            task_id = self.intake(source(source_id="local:" + title.replace(" ", "-"), title=title))
            plan = self.plan(task_id)
            self.assertEqual(plan["state"], "blocked")
            with self.assertRaises(WorkflowError):
                self.review(task_id)

    def test_overlap_and_draft_reference_block(self):
        new = copy.deepcopy(CONFIG)
        overlap = copy.deepcopy(new["policies"][0])
        overlap["version"] = "overlap"
        new["policies"].append(overlap)
        task_id = self.intake()
        plan = self.plan(task_id, registry=Registry(new))
        self.assertEqual(plan["state"], "blocked")
        self.assertIn("ambiguous", plan["plan"]["exception"])
        new = copy.deepcopy(CONFIG)
        new["references"][0]["status"] = "draft"
        plan = self.plan(task_id, registry=Registry(new))
        self.assertEqual(plan["state"], "blocked")
        self.assertIn("no active", plan["plan"]["exception"])

    def test_software_version_mismatch_blocks(self):
        new = copy.deepcopy(CONFIG)
        old = next(x for x in new["software"] if x["id"] == "qbo-us-reference")
        next_version = copy.deepcopy(old)
        old["effective_to"] = LATER
        next_version["version"] = "new-snapshot"
        next_version["effective_from"] = LATER
        new["software"].append(next_version)
        plan = self.plan(self.intake(), as_of=LATER, registry=Registry(new))
        self.assertEqual(plan["state"], "blocked")
        self.assertIn("software version", plan["plan"]["exception"])

    def test_repeated_intake_and_plan_idempotent(self):
        task_id = self.intake()
        first = self.plan(task_id)
        self.assertEqual(first, self.plan(task_id))
        again = self.store.intake([source()], registry=self.reg, actor="demo-maker")
        self.assertEqual(again["unchanged"], 1)
        self.assertEqual(len(self.store.report()["audit"]), 2)

    def test_completed_external_task_not_finance_completion(self):
        task_id = self.intake(source(external_status="completed"))
        self.assertEqual(self.plan(task_id)["state"], "blocked")

    def test_review_independent_authorized_and_confirmed(self):
        task_id = self.intake()
        self.plan(task_id)
        for actor, confirm in (("demo-maker", True), ("demo-operator", True), ("demo-reviewer", False)):
            with self.subTest(actor=actor), self.assertRaises(WorkflowError):
                self.review(task_id, actor=actor, confirmed=confirm)
        self.assertEqual(self.review(task_id)["state"], "approved")

    def test_expired_and_overlapping_authorizations_block(self):
        task_id = self.intake()
        for change in ("expired", "overlap"):
            new = copy.deepcopy(CONFIG)
            if change == "expired":
                new["authorizations"][0]["effective_to"] = DAY
            else:
                dup = copy.deepcopy(new["authorizations"][0])
                dup["id"] = "conflicting-review"
                new["authorizations"].append(dup)
            reg = Registry(new)
            self.plan(task_id, registry=reg)
            with self.subTest(change=change), self.assertRaises(WorkflowError):
                self.review(task_id, registry=reg)

    def test_new_policy_date_invalidates_existing_plan(self):
        task_id = self.intake()
        self.plan(task_id)
        with self.assertRaisesRegex(WorkflowError, "effective"):
            self.review(task_id, on=LATER)
        self.plan(task_id, as_of=LATER)
        self.assertEqual(self.review(task_id, on=LATER)["state"], "approved")

    def test_registry_change_requires_replan(self):
        task_id = self.intake()
        self.plan(task_id)
        new = copy.deepcopy(CONFIG)
        new["policies"][0]["controls"].append("New fictional evidence rule")
        changed = Registry(new)
        with self.assertRaisesRegex(WorkflowError, "registry"):
            self.review(task_id, registry=changed)
        self.plan(task_id, registry=changed)
        self.assertEqual(self.review(task_id, registry=changed)["state"], "approved")

    def test_ordered_steps_and_completion_no_posting(self):
        task_id = self.intake()
        plan = self.plan(task_id)
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "source")
        self.review(task_id)
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "validate")
        with self.assertRaises(WorkflowError):
            self.complete(task_id)
        for step in plan["plan"]["workflow"]["steps"]:
            self.steps(task_id, step["id"])
        self.assertEqual(self.complete(task_id)["state"], "complete")
        audit = self.store.report()["audit"]
        self.assertEqual(audit[-1]["action"], "checklist_complete")
        self.assertFalse(audit[-1]["detail"]["accounting_posted"])

    def test_step_permissions_and_confirmations(self):
        task_id = self.intake()
        self.plan(task_id)
        self.review(task_id)
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "source", actor="demo-maker")
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "source", confirmed=False)
        one = self.steps(task_id, "source")
        self.assertEqual(one, self.steps(task_id, "source"))
        self.assertEqual(len(self.store.report()["audit"]), 4)

    def test_postapproval_cannot_backdate_step(self):
        task_id = self.intake()
        self.plan(task_id, as_of=DAY)
        self.review(task_id, on="2026-12-29")
        with self.assertRaisesRegex(WorkflowError, "precede"):
            self.steps(task_id, "source", on=DAY)

    def test_source_update_invalidates_approval(self):
        one = source(source_id="google-tasks:fixture", updated="2026-12-27T00:00:00.000000000Z")
        task_id = self.intake(one)
        self.plan(task_id)
        self.review(task_id)
        two = {**one, "title": "Vendor bill updated", "updated": "2026-12-28T00:00:00.000000000Z"}
        result = self.store.intake([two], registry=self.reg, actor="demo-maker")
        self.assertEqual(result["updated"], 1)
        self.assertEqual(self.store.status(task_id)["state"], "intake")
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "source")
        with self.assertRaises(WorkflowError):
            self.store.intake([one], registry=self.reg, actor="demo-maker")

    def test_append_only_audit(self):
        task_id = self.intake()
        self.plan(task_id)
        with sqlite3.connect(self.db) as con:
            for statement in ("DELETE FROM ops_events", "UPDATE ops_events SET actor='x'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(statement)

    def test_rejected_task_does_not_execute(self):
        task_id = self.intake()
        self.plan(task_id)
        self.review(task_id, decision="reject")
        with self.assertRaises(WorkflowError):
            self.steps(task_id, "source")

    def test_sync_confirmation_before_fetch_and_mutation(self):
        class NeverFetch:
            def fetch(self):
                raise AssertionError("must not fetch")
        other = Path(self.tmp.name) / "never.sqlite3"
        with self.assertRaises(WorkflowError):
            sync_tasks(other, registry=self.reg, actor="demo-maker", adapter=NeverFetch(), confirm_read=False)
        self.assertFalse(other.exists())

    def test_ops_demo_matches_amount_free_control_summary(self):
        p = subprocess.run([sys.executable, "ops_demo.py"], cwd=ROOT, capture_output=True,
                           text=True, timeout=30, check=True)
        self.assertEqual(p.stdout, (ROOT / "examples/expected-ops-controls.json").read_text())

    def test_cli_offline_lifecycle(self):
        def call(*args):
            p = subprocess.run([sys.executable, "finance_ops.py", "--db", str(self.db), *args],
                               cwd=ROOT, capture_output=True, text=True, timeout=5)
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout)
        task = call("intake", "--source-id", "cli", "--title", "Review vendor bill", "--actor", "demo-maker")
        rid = task["task_ids"][0]
        plan = call("plan", rid, "--actor", "demo-maker", "--as-of", DAY)
        call("review", rid, "--actor", "demo-reviewer", "--on", DAY, "--decision", "approve",
             "--reason", "Synthetic demo", "--confirm")
        for step in plan["plan"]["workflow"]["steps"]:
            call("step", rid, "--actor", "demo-operator", "--on", DAY,
                 "--step-id", step["id"], "--evidence", URL, "--confirm")
        result = call("complete", rid, "--actor", "demo-operator", "--on", DAY, "--confirm")
        self.assertEqual(result["state"], "complete")


if __name__ == "__main__":
    unittest.main()

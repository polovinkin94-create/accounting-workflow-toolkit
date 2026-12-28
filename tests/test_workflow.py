import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from workflow import Workflow, WorkflowError, validate
from generate_examples import generate, write_examples

ROOT = Path(__file__).resolve().parents[1]
DOCS = generate(seed="workflow-tests")
INVOICE = DOCS["invoice"]
BILL = DOCS["bill"]


def expected_cents(document):
    """Independent integer parser for test assertions."""
    total = 0
    for line in document["lines"]:
        whole, fraction = line["amount"].split(".")
        total += int(whole) * 100 + int(fraction.ljust(2, "0"))
    return total


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "run.sqlite3"
        self.flow = Workflow(self.db)

    def submit(self, raw=INVOICE):
        return self.flow.submit(raw, preparer="maker")

    def approve(self, source="AR-0007"):
        return self.flow.review(source, reviewer="reviewer", decision="approved", reason="Checked sample",
                                confirmed=True)

    def test_invoice_exact_cents(self):
        self.assertEqual(validate(INVOICE)["amount_cents"], expected_cents(INVOICE))

    def test_bill_exact_cents(self):
        self.assertEqual(validate(BILL)["amount_cents"], expected_cents(BILL))

    def test_invalid_dates(self):
        for value in ("2026-02-30", "20260107", "2025-12-01"):
            with self.subTest(value=value):
                doc = copy.deepcopy(INVOICE)
                doc["due_date"] = value
                with self.assertRaises(WorkflowError):
                    validate(doc)

    def test_invalid_amounts(self):
        valid_amount = INVOICE["lines"][0]["amount"]
        for value in ("-" + valid_amount, str(0), valid_amount + "1", "1e2", "NaN", float(valid_amount), "0" + valid_amount):
            with self.subTest(value=value):
                doc = copy.deepcopy(INVOICE)
                doc["lines"][0]["amount"] = value
                with self.assertRaises(WorkflowError):
                    validate(doc)

    def test_non_usd_rejected(self):
        doc = copy.deepcopy(INVOICE)
        doc["currency"] = "EUR"
        with self.assertRaises(WorkflowError):
            validate(doc)

    def test_unknown_fields_and_types_rejected(self):
        doc = copy.deepcopy(INVOICE)
        doc["kind"] = []
        with self.assertRaises(WorkflowError):
            validate(doc)
        doc = copy.deepcopy(INVOICE)
        doc["tax"] = INVOICE["lines"][0]["amount"]
        with self.assertRaises(WorkflowError):
            validate(doc)

    def test_pending_document_cannot_post(self):
        self.assertEqual(self.submit()["state"], "pending")
        with self.assertRaises(WorkflowError):
            self.flow.post("AR-0007", operator="ops")
        self.assertEqual(self.flow.report()["journal"], [])

    def test_review_requires_confirm(self):
        self.submit()
        with self.assertRaises(WorkflowError):
            self.flow.review("AR-0007", reviewer="reviewer", decision="approved", reason="reviewed")
        self.assertEqual(self.flow.status("AR-0007")["state"], "pending")

    def test_reviewer_cannot_be_preparer(self):
        self.submit()
        with self.assertRaises(WorkflowError):
            self.flow.review("AR-0007", reviewer="maker", decision="approved", reason="reviewed", confirmed=True)

    def test_approval_and_posting(self):
        self.submit()
        self.assertEqual(self.approve()["state"], "approved")
        status = self.flow.post("AR-0007", operator="ops")
        self.assertEqual(status["state"], "posted")
        report = self.flow.report()
        self.assertEqual(report["totals"], {"debit_cents": expected_cents(INVOICE), "credit_cents": expected_cents(INVOICE)})
        self.assertEqual(report["journal"][0]["debit_account"], "Accounts Receivable")
        self.assertEqual(report["journal"][0]["credit_account"], "Revenue")
        self.assertEqual([e["action"] for e in report["audit"]], ["submitted", "approved", "mock_posted"])

    def test_bill_ledger_direction(self):
        self.submit(BILL)
        self.approve("AP-0012")
        self.flow.post("AP-0012", operator="ops")
        entry = self.flow.report()["journal"][0]
        self.assertEqual((entry["debit_account"], entry["credit_account"]), ("Expense", "Accounts Payable"))

    def test_rejection_blocks_post_and_rereview(self):
        self.submit()
        self.flow.review("AR-0007", reviewer="reviewer", decision="rejected", reason="Rejected sample", confirmed=True)
        with self.assertRaises(WorkflowError):
            self.flow.post("AR-0007", operator="ops")
        with self.assertRaises(WorkflowError):
            self.approve()

    def test_replay_unchanged_content_produces_one_record(self):
        self.submit()
        again = copy.deepcopy(INVOICE)
        again["lines"][0]["amount"] = again["lines"][0]["amount"][:-1]
        self.assertTrue(self.submit(again)["replayed"])
        self.assertEqual(len(self.flow.report()["audit"]), 1)

    def test_conflicting_duplicate_fails_closed(self):
        self.submit()
        modified = copy.deepcopy(INVOICE)
        whole, fraction = modified["lines"][0]["amount"].split(".")
        modified["lines"][0]["amount"] = f"{int(whole) + 1}.{fraction}"
        with self.assertRaises(WorkflowError):
            self.submit(modified)
        self.assertEqual(self.flow.status("AR-0007")["amount_cents"], expected_cents(INVOICE))

    def test_post_retry_and_process_restart(self):
        self.submit()
        self.approve()
        first = self.flow.post("AR-0007", operator="ops")
        flow = Workflow(self.db)
        retry = flow.post("AR-0007", operator="ops")
        self.assertTrue(retry["replayed"])
        self.assertEqual(first["posting_id"], retry["posting_id"])
        self.assertEqual(len(flow.report()["journal"]), 1)
        self.assertEqual(len(flow.report()["audit"]), 3)

    def test_audit_and_posting_rows_cannot_be_updated_or_deleted(self):
        self.submit()
        self.approve()
        self.flow.post("AR-0007", operator="ops")
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        for stmt in ("UPDATE audit SET actor='tampered'", "DELETE FROM audit",
                     "UPDATE postings SET amount_cents=amount_cents+1", "DELETE FROM postings",
                     "UPDATE documents SET amount_cents=amount_cents+1"):
            with self.subTest(stmt=stmt), self.assertRaises(sqlite3.IntegrityError):
                conn.execute(stmt)

    def test_two_approved_documents_reconcile(self):
        for doc in (INVOICE, BILL):
            self.submit(doc)
            self.approve(doc["source_id"])
            self.flow.post(doc["source_id"], operator="ops")
        report = self.flow.report()
        self.assertEqual(report["totals"], {"debit_cents": expected_cents(INVOICE) + expected_cents(BILL), "credit_cents": expected_cents(INVOICE) + expected_cents(BILL)})
        self.assertEqual(len(report["audit"]), 6)


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "cli.db"
        self.fixtures = write_examples(Path(self.tmp.name) / "generated", seed="workflow-tests")

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "workflow.py", "--db", str(self.db), *args],
                           cwd=ROOT, text=True, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, code, p.stderr)
        return json.loads(p.stdout) if code == 0 else p.stderr

    def test_cli_full_lifecycle(self):
        self.assertEqual(self.cli("submit", str(self.fixtures["invoice"]), "--preparer", "maker")["state"], "pending")
        self.assertIn("only an approved", self.cli("post", "AR-0007", "--operator", "ops", code=2))
        self.cli("approve", "AR-0007", "--reviewer", "reviewer", "--reason", "Sample checked", "--confirm")
        self.assertEqual(self.cli("post", "AR-0007", "--operator", "ops")["state"], "posted")
        self.assertTrue(self.cli("post", "AR-0007", "--operator", "ops")["replayed"])
        self.assertEqual(self.cli("report")["totals"]["credit_cents"], expected_cents(INVOICE))

    def test_mcp_wire_protocol_and_approval_boundary(self):
        def message(rid, method, params):
            return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}

        reqs = [
            message(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "1.0"}}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            message(2, "tools/list", {}),
            message(3, "tools/call", {"name": "queue_document", "arguments": {"document": INVOICE}}),
            message(4, "tools/call", {"name": "document_status", "arguments": {"source_id": "AR-0007"}}),
            message(5, "tools/call", {"name": "approve", "arguments": {"source_id": "AR-0007"}}),
            message(6, "tools/call", {"name": "workflow_report", "arguments": {}}),
            message(7, "tools/call", {"name": "queue_document", "arguments": {"document": {}}}),
        ]
        p = subprocess.run([sys.executable, "mcp_server.py", "--db", str(self.db), "--allow-queue"], cwd=ROOT,
                           input="\n".join(json.dumps(r) for r in reqs) + "\n", text=True,
                           capture_output=True, timeout=5, check=True)
        answers = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(len(answers), 7)
        self.assertEqual(answers[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual({t["name"] for t in answers[2]["result"]["tools"]},
                         {"preview_document", "queue_document", "document_status", "workflow_report"})
        payload = lambda i: json.loads(answers[i]["result"]["content"][0]["text"])
        self.assertEqual(payload(3)["state"], "pending")
        self.assertEqual(payload(4)["prepared_by"], "mcp-preparer")
        self.assertEqual(answers[5]["error"]["code"], -32602)
        self.assertEqual(payload(6)["journal"], [])
        self.assertTrue(answers[7]["result"]["isError"])
        self.assertEqual(self.cli("status", "AR-0007")["state"], "pending")

    def test_generated_fixtures_are_repeatable(self):
        self.assertEqual(generate("fixture-seed"), generate("fixture-seed"))
        self.assertEqual(generate("workflow-tests"), DOCS)
        self.assertEqual(json.loads(self.fixtures["invoice"].read_text()), INVOICE)
        self.assertEqual(json.loads(self.fixtures["bill"].read_text()), BILL)

    def test_demo_matches_checked_sample(self):
        for seed in ("first", "second"):
            with self.subTest(seed=seed):
                p = subprocess.run([sys.executable, "demo.py", "--seed", seed], cwd=ROOT, text=True,
                                   capture_output=True, timeout=10, check=True)
                self.assertEqual(p.stdout, (ROOT / "examples/expected-control-summary.json").read_text())
                self.assertNotIn("amount_cents", p.stdout)
                self.assertNotIn("debit_cents", p.stdout)
                self.assertNotIn("credit_cents", p.stdout)

    def test_mcp_default_preview_does_not_create_database(self):
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1.0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "preview_document", "arguments": {"document": INVOICE}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "queue_document", "arguments": {"document": INVOICE}}},
        ]
        p = subprocess.run([sys.executable, "mcp_server.py", "--db", str(self.db)], cwd=ROOT,
                           input="\n".join(json.dumps(r) for r in reqs) + "\n", text=True,
                           capture_output=True, timeout=5, check=True)
        answers = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
        self.assertEqual({x["name"] for x in answers[2]["result"]["tools"]},
                         {"preview_document", "document_status", "workflow_report"})
        result = json.loads(answers[3]["result"]["content"][0]["text"])
        self.assertEqual(result["amount_cents"], expected_cents(INVOICE))
        self.assertEqual(answers[4]["error"]["code"], -32602)
        self.assertFalse(self.db.exists())

    def test_readonly_core_blocks_mutations(self):
        self.cli("submit", str(self.fixtures["invoice"]), "--preparer", "maker")
        flow = Workflow(self.db, readonly=True)
        self.assertEqual(flow.status("AR-0007")["state"], "pending")
        with self.assertRaises(WorkflowError):
            flow.submit(BILL, preparer="maker")
        with self.assertRaises(WorkflowError):
            flow.review("AR-0007", reviewer="reviewer", decision="approved", reason="x", confirmed=True)
        with self.assertRaises(WorkflowError):
            flow.post("AR-0007", operator="ops")

    def test_mcp_invalid_json_and_preinit(self):
        lines = 'not-json\n{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'
        p = subprocess.run([sys.executable, "mcp_server.py", "--db", str(self.db)], cwd=ROOT,
                           input=lines, text=True, capture_output=True, timeout=5, check=True)
        rows = list(map(json.loads, p.stdout.splitlines()))
        self.assertEqual(rows[0]["error"]["code"], -32700)
        self.assertEqual(rows[1]["error"]["code"], -32000)


if __name__ == "__main__":
    unittest.main()

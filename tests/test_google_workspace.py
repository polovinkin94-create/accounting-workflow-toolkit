import copy
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from finance_ops import Registry, OpsStore, sync_tasks
from google_workspace import GoogleTasks, GOOGLE_TASKS_API, normalized_timestamp, token_from_environment
from workflow import WorkflowError

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config/finance_ops.example.json").read_text())
SETTINGS = {"enabled": True, "account_alias": "mock-account",
            "allowed_list_ids": ["finance-list", "close-list"], "max_pages_per_list": 5,
            "include_assigned": False}


def task(tid, title, *, status="needsAction", updated="2026-12-27T08:00:00.123456789Z", **extra):
    return {"kind": "tasks#task", "id": tid, "title": title, "status": status,
            "updated": updated, **extra}


def page(items=(), next_token=None):
    body = {"kind": "tasks#tasks", "items": list(items)}
    if next_token:
        body["nextPageToken"] = next_token
    return body


class MockServer:
    def __init__(self, responder):
        self.requests = []
        root = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                q = urlsplit(self.path)
                params = parse_qs(q.query)
                # Capture only an auth-presence check, never credential content.
                root.requests.append((self.command, q.path, params, self.headers.get("Authorization") == "Bearer mock-readonly"))
                status, body, headers = responder(q.path, params)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))

            def do_POST(self):
                raise AssertionError("read-only adapter must never POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/tasks/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def success(body):
    return 200, body, {}


class GoogleTransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "ops.sqlite3"
        self.waits = []

    def make_adapter(self, responder, settings=None):
        configuration = copy.deepcopy(settings or SETTINGS)
        mock = MockServer(responder)
        self.addCleanup(mock.close)
        adapter = GoogleTasks(configuration, "mock-readonly", _base_url=mock.base, _sleep=self.waits.append)
        index = copy.deepcopy(CONFIG)
        index["google_tasks"] = configuration
        return adapter, mock, Registry(index)

    def test_pagination_scope_idempotent_sync_and_mapping(self):
        def responder(path, query):
            if path.endswith("/finance-list/tasks"):
                if "pageToken" not in query:
                    return success(page([task("a", "Vendor bill", due="2026-12-29T00:00:00Z",
                                              webViewLink="https://tasks.google.com/view/task",
                                              notes="not retained")], "second"))
                self.assertEqual(query["pageToken"], ["second"])
                return success(page([task("b", "Customer invoice", status="completed")]))
            self.assertTrue(path.endswith("/close-list/tasks"))
            return success(page([task("a", "Month-end close")]))
        adapter, mock, reg = self.make_adapter(responder)
        first = sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        second = sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        self.assertEqual(first["created"], 3)
        self.assertEqual(second["unchanged"], 3)
        self.assertEqual(first["task_ids"], second["task_ids"])
        self.assertEqual(len(mock.requests), 6)
        for method, path, params, correct_auth in mock.requests:
            self.assertEqual(method, "GET")
            self.assertTrue(correct_auth)
            self.assertIn(path, ("/tasks/v1/lists/finance-list/tasks", "/tasks/v1/lists/close-list/tasks"))
            for key in ("showCompleted", "showHidden", "showDeleted"):
                self.assertEqual(params[key], ["true"])
            self.assertEqual(params["showAssigned"], ["false"])
            self.assertNotIn("access_token", params)
        report = OpsStore(self.db).report()
        self.assertEqual(len(report["tasks"]), 3)
        self.assertEqual(len(report["audit"]), 3)
        bill = next(t for t in report["tasks"] if t["source"]["title"] == "Vendor bill")
        self.assertEqual(bill["source"]["due_date"], "2026-12-29")
        self.assertEqual(bill["source"]["source_link"], "https://tasks.google.com/view/task")
        self.assertNotIn("notes", bill["source"])
        self.assertNotIn("not retained", json.dumps(report))
        completed = next(t for t in report["tasks"] if t["source"]["title"] == "Customer invoice")
        self.assertEqual(completed["source"]["external_status"], "completed")
        self.assertEqual(completed["state"], "intake")
        self.assertEqual(OpsStore(self.db).plan(completed["task_id"], registry=reg, actor="demo-maker",
                                                as_of="2026-12-27")["state"], "blocked")

    def test_transient_retry_and_no_extra_records(self):
        calls = [0]
        settings = {**SETTINGS, "allowed_list_ids": ["finance-list"]}
        def responder(path, query):
            calls[0] += 1
            if calls[0] == 1:
                return 503, {"error": "synthetic transient"}, {}
            return success(page([task("a", "Vendor bill")]))
        adapter, mock, reg = self.make_adapter(responder, settings)
        result = sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        self.assertEqual(result["created"], 1)
        self.assertEqual(len(mock.requests), 2)
        self.assertEqual(self.waits, [1])

    def test_failure_after_first_page_commits_nothing(self):
        def responder(path, query):
            if "pageToken" not in query:
                return success(page([task("a", "Vendor bill")], "later"))
            return 403, {"error": "synthetic"}, {}
        adapter, _, reg = self.make_adapter(responder)
        with self.assertRaisesRegex(WorkflowError, "HTTP 403"):
            sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        self.assertFalse(self.db.exists())
        self.assertEqual(self.waits, [])

    def test_second_list_failure_does_not_change_previous_state(self):
        state = {"fail": False}
        def responder(path, query):
            if path.endswith("/finance-list/tasks"):
                return success(page([task("a", "Updated bill" if state["fail"] else "Vendor bill",
                                          updated="2026-12-28T08:00:00Z" if state["fail"] else "2026-12-27T08:00:00Z")]))
            if state["fail"]:
                return 503, {}, {}
            return success(page())
        adapter, _, reg = self.make_adapter(responder)
        sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        before = OpsStore(self.db).report()
        state["fail"] = True
        with self.assertRaises(WorkflowError):
            sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        self.assertEqual(OpsStore(self.db).report(), before)

    def test_page_cycle_and_cap_fail_closed(self):
        def responder(path, query):
            return success(page([], "same-token"))
        for limit in (1, 5):
            settings = {**SETTINGS, "max_pages_per_list": limit}
            adapter, _, reg = self.make_adapter(responder, settings)
            with self.assertRaises(WorkflowError):
                sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
            self.assertFalse(self.db.exists())

    def test_duplicate_across_pages_fails_closed(self):
        def responder(path, query):
            return success(page([task("a", "Vendor bill")], None if "pageToken" in query else "next"))
        adapter, _, reg = self.make_adapter(responder)
        with self.assertRaisesRegex(WorkflowError, "duplicate"):
            sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)

    def test_redirect_is_rejected_without_following(self):
        def responder(path, query):
            return 302, {}, {"Location": "https://example.invalid/no-follow"}
        adapter, mock, _ = self.make_adapter(responder)
        with self.assertRaisesRegex(WorkflowError, "302"):
            adapter.fetch()
        self.assertEqual(len(mock.requests), 1)

    def test_assigned_opt_in_and_provenance_only(self):
        settings = {**SETTINGS, "allowed_list_ids": ["finance-list"], "include_assigned": True}
        def responder(path, query):
            self.assertEqual(query["showAssigned"], ["true"])
            return success(page([task("a", "Vendor bill", assignmentInfo={"surfaceType": "DOCUMENT",
                                     "linkToTask": "https://docs.google.com/document/d/mock-document"})]))
        adapter, mock, _ = self.make_adapter(responder, settings)
        result = adapter.fetch()
        self.assertEqual(result[0]["assignment_kind"], "DOCUMENT")
        self.assertEqual(len(mock.requests), 1)
        self.assertNotIn("mock-document", json.dumps(result))

    def test_unexpected_assigned_payload_not_ingested_by_default(self):
        adapter, _, _ = self.make_adapter(lambda a,b: success(page([task("a", "Vendor bill",
                                                        assignmentInfo={"surfaceType": "DOCUMENT"})])))
        with self.assertRaises(WorkflowError):
            adapter.fetch()

    def test_remote_completion_and_absence_never_auto_complete(self):
        state = {"phase": 0}
        def responder(path, query):
            if path.endswith("/close-list/tasks"):
                return success(page())
            if state["phase"] == 0:
                return success(page([task("a", "Vendor bill")]))
            if state["phase"] == 1:
                return success(page([task("a", "Vendor bill", status="completed", updated="2026-12-28T08:00:00Z")]))
            return success(page())
        adapter, _, reg = self.make_adapter(responder)
        rid = sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)["task_ids"][0]
        store = OpsStore(self.db)
        store.plan(rid, registry=reg, actor="demo-maker", as_of="2026-12-27")
        store.review(rid, registry=reg, actor="demo-reviewer", on="2026-12-27", decision="approve",
                     reason="sample", confirmed=True)
        state["phase"] = 1
        self.assertEqual(sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)["updated"], 1)
        self.assertEqual(store.status(rid)["state"], "intake")
        self.assertEqual(store.status(rid)["source"]["external_status"], "completed")
        state["phase"] = 2
        before = store.report()
        sync_tasks(self.db, registry=reg, actor="demo-maker", adapter=adapter, confirm_read=True)
        self.assertEqual(store.report(), before)

    def test_timestamp_nanoseconds_and_timezone(self):
        self.assertEqual(normalized_timestamp("2026-12-27T08:00:00.123456789Z"),
                         normalized_timestamp("2026-12-27T00:00:00.123456789-08:00"))
        self.assertLess(normalized_timestamp("2026-12-27T08:00:00.123456788Z"),
                        normalized_timestamp("2026-12-27T08:00:00.123456789Z"))

    def test_scope_settings_and_no_credential_logging(self):
        for settings in ({**SETTINGS, "allowed_list_ids": ["@default"]}, {**SETTINGS, "enabled": False}):
            with self.assertRaises(WorkflowError):
                GoogleTasks(settings, "mock-readonly")
        with self.assertRaises(WorkflowError):
            GoogleTasks(SETTINGS, "mock-readonly", _base_url="https://example.invalid/tasks/v1")
        with patch.dict("os.environ", {}, clear=True), self.assertRaises(WorkflowError):
            token_from_environment()


if __name__ == "__main__":
    unittest.main()

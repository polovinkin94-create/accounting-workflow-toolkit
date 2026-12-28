"""End-to-end acceptance gate: local HTTP provider → versioned policy → human review → evidence completion."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from finance_ops import Registry, OpsStore, sync_tasks
from google_workspace import GoogleTasks
from test_google_workspace import CONFIG, SETTINGS, MockServer, task, page, success


class IntegratedWorkspaceOpsTests(unittest.TestCase):
    def test_readonly_http_to_completed_checklist_and_repeated_sync(self):
        with tempfile.TemporaryDirectory(prefix="ops-integrated-test-") as tmp:
            db = Path(tmp) / "ops.sqlite3"
            phase = {"changed": False}
            settings = copy.deepcopy(SETTINGS)
            settings["allowed_list_ids"] = ["finance-list"]
            settings["include_assigned"] = True
            index = copy.deepcopy(CONFIG)
            index["google_tasks"] = settings
            registry = Registry(index)

            def responder(path, query):
                self.assertTrue(path.endswith("/finance-list/tasks"))
                self.assertNotIn("access_token", query)
                self.assertEqual(query["showAssigned"], ["true"])
                update = "2027-01-03T09:00:00Z" if phase["changed"] else "2027-01-02T08:00:00Z"
                status = "completed" if phase["changed"] else "needsAction"
                # Docs assignments can lack notes: never treat a missing memo as authorization or deadline.
                return success(page([task("fictional-ap", "Review vendor bill evidence", updated=update, status=status,
                                          due="2027-01-02T00:00:00Z", deadline={"date": {"year": 2027, "month": 1, "day": 5}},
                                          assignmentInfo={"surfaceType": "DOCUMENT"})]))

            mock = MockServer(responder)
            try:
                adapter = GoogleTasks(settings, "mock-readonly", _base_url=mock.base, _sleep=lambda _: None)
                imported = sync_tasks(db, registry=registry, actor="demo-maker", adapter=adapter, confirm_read=True)
                self.assertEqual(imported["created"], 1)
                rid = imported["task_ids"][0]
                store = OpsStore(db)
                first_source = store.status(rid)["source"]
                self.assertEqual(first_source["assignment_kind"], "DOCUMENT")
                self.assertEqual(first_source["due_date"], "2027-01-02")
                self.assertNotIn("notes", first_source)
                self.assertNotIn("deadline", first_source)
                planned = store.plan(rid, registry=registry, actor="demo-maker", as_of="2027-01-02")
                self.assertEqual(planned["state"], "needs_review")
                self.assertEqual(planned["plan"]["workflow"]["id"], "ap-review")
                self.assertEqual(planned["plan"]["policy"]["version"], "v2")
                self.assertTrue(planned["plan"]["references"])
                self.assertEqual(planned["plan"]["software"]["execution_mode"], "mock_only")
                store.review(rid, registry=registry, actor="demo-reviewer", on="2027-01-02", decision="approve",
                             reason="Fictional configured policy and evidence reviewed", confirmed=True)
                for step in planned["plan"]["workflow"]["steps"]:
                    store.step(rid, registry=registry, actor="demo-operator", on="2027-01-02", step_id=step["id"],
                               evidence="https://example.invalid/evidence/" + step["id"], confirmed=True)
                done = store.complete(rid, registry=registry, actor="demo-operator", on="2027-01-02", confirmed=True)
                self.assertEqual(done["state"], "complete")
                report = store.report()
                self.assertEqual(len(report["tasks"]), 1)
                self.assertEqual(report["audit"][-1]["action"], "checklist_complete")
                self.assertFalse(report["audit"][-1]["detail"]["accounting_posted"])
                retry = sync_tasks(db, registry=registry, actor="demo-maker", adapter=adapter, confirm_read=True)
                self.assertEqual(retry["unchanged"], 1)
                self.assertEqual(retry["task_ids"], [rid])
                self.assertEqual(store.report(), report)
                phase["changed"] = True
                revision = sync_tasks(db, registry=registry, actor="demo-maker", adapter=adapter, confirm_read=True)
                self.assertEqual(revision["updated"], 1)
                self.assertEqual(revision["task_ids"], [rid])
                self.assertEqual(len(store.report()["tasks"]), 1)
                self.assertEqual(store.status(rid)["state"], "intake")
                self.assertIsNone(store.status(rid)["plan"])
                self.assertEqual(store.status(rid)["source"]["external_status"], "completed")
                self.assertEqual(store.plan(rid, registry=registry, actor="demo-maker", as_of="2027-01-03")["state"], "blocked")
                self.assertEqual(sum(e["action"] == "approved" for e in store.report()["audit"]), 1)
                self.assertEqual(len(mock.requests), 3)
                self.assertTrue(all(method == "GET" and auth for method, _, _, auth in mock.requests))
                self.assertNotIn("mock-readonly", json.dumps(store.report()))
            finally:
                mock.close()


if __name__ == "__main__":
    unittest.main()

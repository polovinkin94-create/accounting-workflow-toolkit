"""Versioned finance operations reference index, task review and auditable local checklist."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

if __package__:
    from .workflow import canonical, identifier, WorkflowError, clean_text
else:
    from workflow import canonical, identifier, WorkflowError, clean_text

COLLECTIONS = ("policies", "workflows", "references", "software", "authorizations")
MAX_CONFIG_BYTES = 2 * 1024 * 1024


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise WorkflowError("registry contains duplicate JSON fields")
        result[key] = value
    return result
SCHEMA = """
CREATE TABLE IF NOT EXISTS ops_tasks (
    task_id TEXT PRIMARY KEY, source_id TEXT NOT NULL UNIQUE, source_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL, prepared_by TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('intake','blocked','needs_review','approved','rejected','complete')),
    plan_json TEXT, reviewer TEXT, steps_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS ops_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES ops_tasks(task_id),
    action TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL,
    event_time TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TRIGGER IF NOT EXISTS ops_events_no_update BEFORE UPDATE ON ops_events BEGIN
    SELECT RAISE(ABORT,'operations audit is append-only');
END;
CREATE TRIGGER IF NOT EXISTS ops_events_no_delete BEFORE DELETE ON ops_events BEGIN
    SELECT RAISE(ABORT,'operations audit is append-only');
END;
CREATE TRIGGER IF NOT EXISTS ops_tasks_no_delete BEFORE DELETE ON ops_tasks BEGIN
    SELECT RAISE(ABORT,'operations tasks are retained');
END;
"""


def sha(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def iso_day(value: Any, field: str = "date") -> str:
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise WorkflowError(f"invalid {field}; expected YYYY-MM-DD") from None


def text_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or not value or any(not isinstance(v, str) or not v.strip() for v in value):
        raise WorkflowError(f"{field} must be a nonempty list of strings")
    if len(set(value)) != len(value):
        raise WorkflowError(f"{field} contains duplicates")
    return value


def external_link(value: Any) -> str:
    value = clean_text(value, "reference link", 2048)
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise WorkflowError("reference link must be HTTPS without credentials, query or fragment")
    return value


def active(record: dict, as_of: str) -> bool:
    return (record["status"] == "approved" and record["reviewed_on"] <= as_of
            and record["effective_from"] <= as_of
            and (record["effective_to"] is None or as_of < record["effective_to"]))


class Registry:
    def __init__(self, data: dict):
        required = {"schema_version", "organization", "actors", *COLLECTIONS, "google_tasks"}
        optional = set()
        if (not isinstance(data, dict) or not required <= set(data) or set(data) - required - optional
                or type(data["schema_version"]) is not int or data["schema_version"] != 1):
            raise WorkflowError("unsupported registry schema or unknown root fields")
        clean_text(data["organization"], "organization")
        if not isinstance(data["actors"], dict) or not data["actors"]:
            raise WorkflowError("registry actors required")
        for actor, roles in data["actors"].items():
            identifier(actor, "actor")
            for role in text_list(roles, "roles"):
                identifier(role, "role")
        common = {"id", "version", "status", "effective_from", "effective_to", "reviewed_on", "reviewed_by", "title"}
        specific = {
            "policies": {"document_uri", "controls"},
            "workflows": {"category", "title_matches", "policy_id", "reference_ids", "software_id", "required_software_version", "steps"},
            "references": {"kind", "source_url", "source_edition", "note"},
            "software": {"product", "environment", "version_source", "execution_mode", "reference"},
            "authorizations": {"role", "actions", "workflow_ids"},
        }
        all_ids = {}
        for collection in COLLECTIONS:
            rows = data[collection]
            if not isinstance(rows, list) or not rows:
                raise WorkflowError(f"{collection} must contain records")
            seen = set()
            all_ids[collection] = set()
            for row in rows:
                if not isinstance(row, dict) or set(row) != common | specific[collection]:
                    raise WorkflowError(f"invalid fields in {collection}")
                key = (identifier(row["id"], "record id"), identifier(row["version"], "version"))
                if key in seen:
                    raise WorkflowError(f"duplicate {collection} id/version")
                seen.add(key)
                all_ids[collection].add(row["id"])
                if row["status"] not in ("draft", "approved", "retired"):
                    raise WorkflowError("invalid registry status")
                first = iso_day(row["effective_from"], "effective_from")
                if row["effective_to"] is not None and iso_day(row["effective_to"], "effective_to") <= first:
                    raise WorkflowError("effective_to must follow effective_from (exclusive)")
                iso_day(row["reviewed_on"], "reviewed_on")
                if row["reviewed_by"] not in data["actors"] or "reviewer" not in data["actors"][row["reviewed_by"]]:
                    raise WorkflowError("registered reviewer role required")
                clean_text(row["title"], "record title")
                if collection == "policies":
                    external_link(row["document_uri"])
                    text_list(row["controls"], "controls")
                elif collection == "workflows":
                    for field in ("category", "policy_id", "software_id", "required_software_version"):
                        identifier(row[field], field)
                    text_list(row["title_matches"], "title_matches")
                    text_list(row["reference_ids"], "reference_ids")
                    if not isinstance(row["steps"], list) or not row["steps"]:
                        raise WorkflowError("workflow steps required")
                    step_ids = []
                    for step in row["steps"]:
                        if not isinstance(step, dict) or set(step) != {"id", "title"}:
                            raise WorkflowError("invalid workflow step")
                        step_ids.append(identifier(step["id"], "step id"))
                        clean_text(step["title"], "step title")
                    text_list(step_ids, "step ids")
                elif collection == "references":
                    if row["kind"] not in ("irs", "accounting", "saas", "internal"):
                        raise WorkflowError("invalid reference kind")
                    external_link(row["source_url"])
                    clean_text(row["source_edition"], "source edition", 500)
                    clean_text(row["note"], "reference note", 500)
                elif collection == "software":
                    for field in ("product", "environment", "version_source", "reference"):
                        clean_text(row[field], field, 500)
                    if row["execution_mode"] != "mock_only":
                        raise WorkflowError("only mock software presets can execute locally")
                elif collection == "authorizations":
                    identifier(row["role"], "role")
                    if row["role"] not in {r for roles in data["actors"].values() for r in roles}:
                        raise WorkflowError("authorization role absent from actor index")
                    if not set(text_list(row["actions"], "actions")) <= {"review", "step", "complete"}:
                        raise WorkflowError("unsupported authorization action")
                    text_list(row["workflow_ids"], "workflow_ids")
        for row in data["workflows"]:
            if (row["policy_id"] not in all_ids["policies"] or row["software_id"] not in all_ids["software"]
                    or not set(row["reference_ids"]) <= all_ids["references"]):
                raise WorkflowError("workflow has unregistered policy, reference or software ID")
            if not any(s["id"] == row["software_id"] and s["version"] == row["required_software_version"]
                       for s in data["software"]):
                raise WorkflowError("workflow required software version absent")
        for row in data["authorizations"]:
            if not set(row["workflow_ids"]) <= all_ids["workflows"]:
                raise WorkflowError("authorization refers to unknown workflow")
        if __package__:
            from .google_workspace import validate_settings
        else:
            from google_workspace import validate_settings
        validate_settings(data["google_tasks"])
        self.data = data
        self.digest = sha(data)

    @classmethod
    def load(cls, path: str | Path):
        with Path(path).open("rb") as handle:
            payload = handle.read(MAX_CONFIG_BYTES + 1)
        if len(payload) > MAX_CONFIG_BYTES:
            raise WorkflowError("registry file exceeds local size limit")
        return cls(json.loads(payload, object_pairs_hook=reject_duplicate_keys))

    def require_preparer(self, actor: str) -> None:
        if "preparer" not in self.data["actors"].get(identifier(actor, "actor"), []):
            raise WorkflowError("actor lacks configured preparer role")

    def pick(self, collection: str, rid: str, as_of: str) -> dict:
        matches = [r for r in self.data[collection] if r["id"] == rid and active(r, as_of)]
        if len(matches) != 1:
            raise WorkflowError(f"{collection}/{rid} has {'ambiguous' if matches else 'no'} active reviewed version")
        return matches[0]

    def authorization(self, actor: str, action: str, workflow_id: str, as_of: str) -> dict:
        roles = self.data["actors"].get(identifier(actor, "actor"), [])
        matches = [r for r in self.data["authorizations"] if active(r, as_of)
                   and r["role"] in roles and action in r["actions"] and workflow_id in r["workflow_ids"]]
        if len(matches) != 1:
            raise WorkflowError(f"authorization {action} is {'ambiguous' if matches else 'missing'}")
        return self.pick("authorizations", matches[0]["id"], as_of)

    def library(self, as_of: str) -> dict:
        iso_day(as_of)
        result = {"as_of": as_of, "organization": self.data["organization"], "registry_digest": self.digest,
                  "index": {}, "exceptions": []}
        for col in COLLECTIONS:
            result["index"][col] = []
            for rid in sorted({r["id"] for r in self.data[col]}):
                try:
                    result["index"][col].append(self.pick(col, rid, as_of))
                except WorkflowError as exc:
                    result["exceptions"].append(str(exc))
        return result

    def match(self, source: dict, as_of: str) -> dict:
        iso_day(as_of)
        if source["external_status"] != "open":
            raise WorkflowError("source is not open; external completion/deletion cannot approve finance work")
        explicit = source.get("category")
        title = source["title"].casefold()
        # Match ID candidates across active reviewed versions, then enforce unique
        # version selection even if overlapping versions contain different rules.
        candidates = {
            w["id"] for w in self.data["workflows"] if active(w, as_of)
            and (w["category"] == explicit if explicit else any(
                re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", title)
                for term in w["title_matches"]))
        }
        if len(candidates) != 1:
            raise WorkflowError("workflow assignment is ambiguous" if candidates else "no matching reviewed workflow")
        w = self.pick("workflows", next(iter(candidates)), as_of)
        p = self.pick("policies", w["policy_id"], as_of)
        refs = [self.pick("references", rid, as_of) for rid in w["reference_ids"]]
        software = self.pick("software", w["software_id"], as_of)
        if software["version"] != w["required_software_version"]:
            raise WorkflowError("selected software version differs from workflow preset")
        return {"as_of": as_of, "registry_digest": self.digest, "workflow": w, "policy": p,
                "references": refs, "software": software}


def source_record(raw: dict) -> dict:
    keys = {"source_id", "title", "category", "due_date", "source_link", "external_status", "updated", "assignment_kind"}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise WorkflowError("invalid task source record fields")
    source_id = clean_text(raw["source_id"], "source_id", 512)
    title = clean_text(raw["title"], "title", 1024)
    category = identifier(raw["category"], "category") if raw["category"] is not None else None
    due = iso_day(raw["due_date"], "due_date") if raw["due_date"] is not None else None
    url = external_link(raw["source_link"]) if raw["source_link"] else None
    if raw["external_status"] not in {"open", "completed", "deleted"}:
        raise WorkflowError("invalid source status")
    assignment = raw["assignment_kind"]
    if assignment not in (None, "DOCUMENT", "SPACE"):
        raise WorkflowError("invalid task assignment source")
    updated = raw["updated"]
    if updated is not None:
        clean_text(updated, "source update", 100)
    return {"source_id": source_id, "title": title, "category": category, "due_date": due,
            "source_link": url, "external_status": raw["external_status"], "updated": updated, "assignment_kind": assignment}


class OpsStore:
    def __init__(self, db: str | Path):
        self.db = str(db)
        if self.db == ":memory:":
            raise WorkflowError("operations require a local file database")
        with closing(self.connect()) as con:
            con.executescript(SCHEMA)

    def connect(self):
        con = sqlite3.connect(self.db, timeout=5)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    @staticmethod
    def event(con, task_id, action, actor, detail):
        con.execute("INSERT INTO ops_events(task_id,action,actor,detail) VALUES(?,?,?,?)",
                    (task_id, action, actor, canonical(detail)))

    @staticmethod
    def fetch(con, task_id):
        row = con.execute("SELECT * FROM ops_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise WorkflowError("unknown operations task")
        return row

    @staticmethod
    def render(row):
        return {"task_id": row["task_id"], "source": json.loads(row["source_json"]), "state": row["state"],
                "prepared_by": row["prepared_by"], "reviewer": row["reviewer"],
                "plan": json.loads(row["plan_json"]) if row["plan_json"] else None,
                "steps": json.loads(row["steps_json"])}

    def intake(self, records: list[dict], *, registry: Registry, actor: str) -> dict:
        registry.require_preparer(actor)
        normalized = [source_record(r) for r in records]
        if len({r["source_id"] for r in normalized}) != len(normalized):
            raise WorkflowError("duplicate source in intake batch")
        outcomes = {"created": 0, "unchanged": 0, "updated": 0, "task_ids": []}
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            for r in normalized:
                task_id = "TASK-" + sha(r["source_id"])
                fp = sha(r)
                old = con.execute("SELECT * FROM ops_tasks WHERE source_id=?", (r["source_id"],)).fetchone()
                outcomes["task_ids"].append(task_id)
                if old is None:
                    con.execute("INSERT INTO ops_tasks(task_id,source_id,source_json,fingerprint,prepared_by,state) VALUES(?,?,?,?,?,'intake')",
                                (task_id, r["source_id"], canonical(r), fp, actor))
                    self.event(con, task_id, "intake", actor, {"fingerprint": fp})
                    outcomes["created"] += 1
                elif old["fingerprint"] == fp:
                    outcomes["unchanged"] += 1
                else:
                    prev = json.loads(old["source_json"])
                    # Provider normalizes updated timestamps to UTC. Never silently
                    # replace a newer observed revision with an older conflicting one.
                    if (r["source_id"].startswith("google-tasks:") and
                            (prev["updated"] is None or r["updated"] is None or r["updated"] <= prev["updated"])):
                        raise WorkflowError("conflicting or stale source revision; no batch changes committed")
                    self.event(con, task_id, "source_changed", actor,
                               {"previous_fingerprint": old["fingerprint"], "new_fingerprint": fp,
                                "prior_state": old["state"], "prior_plan": json.loads(old["plan_json"]) if old["plan_json"] else None,
                                "prior_steps": json.loads(old["steps_json"])})
                    con.execute("UPDATE ops_tasks SET source_json=?,fingerprint=?,prepared_by=?,state='intake',plan_json=NULL,reviewer=NULL,steps_json='{}' WHERE task_id=?",
                                (canonical(r), fp, actor, task_id))
                    outcomes["updated"] += 1
        return outcomes

    def plan(self, task_id: str, *, registry: Registry, actor: str, as_of: str) -> dict:
        registry.require_preparer(actor)
        iso_day(as_of)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = self.fetch(con, task_id)
            if actor != row["prepared_by"]:
                raise WorkflowError("only the recorded preparer can plan this task")
            try:
                plan = registry.match(json.loads(row["source_json"]), as_of)
                plan["source_fingerprint"] = row["fingerprint"]
                state = "needs_review"
            except WorkflowError as exc:
                plan = {"as_of": as_of, "registry_digest": registry.digest,
                        "source_fingerprint": row["fingerprint"], "exception": str(exc)}
                state = "blocked"
            if row["plan_json"] == canonical(plan):
                return self.render(row)
            if row["plan_json"]:
                self.event(con, task_id, "plan_replaced", actor,
                           {"prior_plan": json.loads(row["plan_json"]), "prior_state": row["state"],
                            "prior_steps": json.loads(row["steps_json"])})
            con.execute("UPDATE ops_tasks SET state=?,plan_json=?,reviewer=NULL,steps_json='{}' WHERE task_id=?",
                        (state, canonical(plan), task_id))
            self.event(con, task_id, "planned" if state == "needs_review" else "plan_blocked", actor, plan)
            return self.render(self.fetch(con, task_id))

    @staticmethod
    def verify_plan(row, registry, on):
        plan = json.loads(row["plan_json"]) if row["plan_json"] else None
        if not plan or "exception" in plan:
            raise WorkflowError("task needs a valid workflow plan")
        if plan["registry_digest"] != registry.digest or plan["source_fingerprint"] != row["fingerprint"]:
            raise WorkflowError("registry/source changed; re-plan and obtain review")
        if on < plan["as_of"]:
            raise WorkflowError("action date cannot precede plan date")
        actual = registry.match(json.loads(row["source_json"]), on)
        for key in ("workflow", "policy", "references", "software"):
            if actual[key] != plan[key]:
                raise WorkflowError("effective reference/policy/workflow/software changed; re-plan and obtain review")
        return plan

    def review(self, task_id, *, registry, actor, on, decision, reason, confirmed=False):
        if not confirmed:
            raise WorkflowError("explicit local reviewer confirmation required")
        iso_day(on, "review date")
        reason = clean_text(reason, "review reason", 500)
        if decision not in ("approve", "reject"):
            raise WorkflowError("decision must be approve or reject")
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = self.fetch(con, task_id)
            if actor == row["prepared_by"]:
                raise WorkflowError("independent reviewer must differ from preparer")
            if row["state"] != "needs_review":
                raise WorkflowError("task is not pending review")
            plan = self.verify_plan(row, registry, on)
            authorization = registry.authorization(actor, "review", plan["workflow"]["id"], on)
            state = "approved" if decision == "approve" else "rejected"
            con.execute("UPDATE ops_tasks SET state=?,reviewer=? WHERE task_id=?", (state, actor, task_id))
            self.event(con, task_id, state, actor, {"date": on, "reason": reason, "authorization": authorization,
                                                  "plan_digest": sha(plan)})
            return self.render(self.fetch(con, task_id))

    @staticmethod
    def verify_execution_date(con, row, on):
        approval = con.execute("SELECT detail FROM ops_events WHERE task_id=? AND action='approved' ORDER BY seq DESC LIMIT 1",
                               (row["task_id"],)).fetchone()
        if approval is None or json.loads(approval["detail"])["date"] > on:
            raise WorkflowError("execution date cannot precede recorded approval")
        if any(step["date"] > on for step in json.loads(row["steps_json"]).values()):
            raise WorkflowError("execution date cannot precede recorded checklist evidence")

    def step(self, task_id, *, registry, actor, on, step_id, evidence, confirmed=False):
        if not confirmed:
            raise WorkflowError("explicit local execution confirmation required")
        iso_day(on, "step date")
        evidence = external_link(evidence)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = self.fetch(con, task_id)
            if row["state"] != "approved":
                raise WorkflowError("only an approved task can record checklist execution")
            plan = self.verify_plan(row, registry, on)
            self.verify_execution_date(con, row, on)
            auth = registry.authorization(actor, "step", plan["workflow"]["id"], on)
            ordered = [s["id"] for s in plan["workflow"]["steps"]]
            steps = json.loads(row["steps_json"])
            entry = {"actor": actor, "date": on, "evidence": evidence}
            if step_id in steps:
                if steps[step_id] == entry:
                    return self.render(row)
                raise WorkflowError("completed step evidence conflicts; re-plan with review")
            expected = next((s for s in ordered if s not in steps), None)
            if step_id != expected:
                raise WorkflowError("step must follow the approved workflow order")
            steps[step_id] = entry
            con.execute("UPDATE ops_tasks SET steps_json=? WHERE task_id=?", (canonical(steps), task_id))
            self.event(con, task_id, "step_recorded", actor, {"step": step_id, **entry, "authorization": auth})
            return self.render(self.fetch(con, task_id))

    def complete(self, task_id, *, registry, actor, on, confirmed=False):
        if not confirmed:
            raise WorkflowError("explicit local completion confirmation required")
        iso_day(on, "completion date")
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = self.fetch(con, task_id)
            if row["state"] != "approved":
                raise WorkflowError("only approved task can complete")
            plan = self.verify_plan(row, registry, on)
            self.verify_execution_date(con, row, on)
            auth = registry.authorization(actor, "complete", plan["workflow"]["id"], on)
            if set(json.loads(row["steps_json"])) != {s["id"] for s in plan["workflow"]["steps"]}:
                raise WorkflowError("all ordered steps must have evidence")
            con.execute("UPDATE ops_tasks SET state='complete' WHERE task_id=?", (task_id,))
            self.event(con, task_id, "checklist_complete", actor, {"date": on, "authorization": auth,
                                                                  "accounting_posted": False})
            return self.render(self.fetch(con, task_id))

    def status(self, task_id):
        with closing(self.connect()) as con:
            return self.render(self.fetch(con, task_id))

    def report(self):
        with closing(self.connect()) as con, con:
            con.execute("BEGIN")
            rows = [self.render(r) for r in con.execute("SELECT * FROM ops_tasks ORDER BY task_id")]
            events = [dict(e) for e in con.execute("SELECT * FROM ops_events ORDER BY seq")]
            for event in events:
                event["detail"] = json.loads(event["detail"])
            return {"mode": "local_checklist_only", "tasks": rows, "audit": events}


def sync_tasks(db, *, registry: Registry, actor: str, adapter, confirm_read: bool = False) -> dict:
    if not confirm_read:
        raise WorkflowError("explicit --confirm-read required before authorized provider GETs")
    registry.require_preparer(actor)
    # Stage a complete allowlisted snapshot before initializing or writing the database.
    records = adapter.fetch()
    return OpsStore(db).intake(records, registry=registry, actor=actor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parent / "config/finance_ops.example.json")
    commands = parser.add_subparsers(dest="command", required=True)
    library = commands.add_parser("library")
    library.add_argument("--as-of", required=True)
    intake = commands.add_parser("intake")
    intake.add_argument("--actor", required=True)
    intake.add_argument("--source-id", required=True)
    intake.add_argument("--title", required=True)
    intake.add_argument("--category")
    intake.add_argument("--due-date")
    intake.add_argument("--source-link")
    plan = commands.add_parser("plan")
    plan.add_argument("task_id")
    plan.add_argument("--actor", required=True)
    plan.add_argument("--as-of", required=True)
    for name in ("review", "step", "complete"):
        cmd = commands.add_parser(name)
        cmd.add_argument("task_id")
        cmd.add_argument("--actor", required=True)
        cmd.add_argument("--on", required=True)
        cmd.add_argument("--confirm", action="store_true")
        if name == "review":
            cmd.add_argument("--decision", choices=["approve", "reject"], required=True)
            cmd.add_argument("--reason", required=True)
        elif name == "step":
            cmd.add_argument("--step-id", required=True)
            cmd.add_argument("--evidence", required=True)
    status = commands.add_parser("status")
    status.add_argument("task_id")
    commands.add_parser("report")
    sync = commands.add_parser("sync-google")
    sync.add_argument("--actor", required=True)
    sync.add_argument("--confirm-read", action="store_true")
    args = parser.parse_args()
    try:
        reg = Registry.load(args.config)
        if args.command == "library":
            value = reg.library(args.as_of)
        else:
            if not args.db:
                raise WorkflowError("--db required for operations state changes or reads")
            if args.command == "sync-google":
                if __package__:
                    from .google_workspace import GoogleTasks, token_from_environment
                else:
                    from google_workspace import GoogleTasks, token_from_environment
                if not args.confirm_read:
                    raise WorkflowError("explicit --confirm-read required before authorized provider GETs")
                reg.require_preparer(args.actor)
                settings = reg.data["google_tasks"]
                value = sync_tasks(args.db, registry=reg, actor=args.actor,
                                   adapter=GoogleTasks(settings, token_from_environment()), confirm_read=args.confirm_read)
            else:
                store = OpsStore(args.db)
                if args.command == "intake":
                    record = {"source_id": "local:" + identifier(args.source_id, "source-id"), "title": args.title,
                              "category": args.category, "due_date": args.due_date, "source_link": args.source_link,
                              "external_status": "open", "updated": None, "assignment_kind": None}
                    value = store.intake([record], registry=reg, actor=args.actor)
                elif args.command == "plan":
                    value = store.plan(args.task_id, registry=reg, actor=args.actor, as_of=args.as_of)
                elif args.command == "review":
                    value = store.review(args.task_id, registry=reg, actor=args.actor, on=args.on,
                                         decision=args.decision, reason=args.reason, confirmed=args.confirm)
                elif args.command == "step":
                    value = store.step(args.task_id, registry=reg, actor=args.actor, on=args.on,
                                       step_id=args.step_id, evidence=args.evidence, confirmed=args.confirm)
                elif args.command == "complete":
                    value = store.complete(args.task_id, registry=reg, actor=args.actor, on=args.on, confirmed=args.confirm)
                elif args.command == "status":
                    value = store.status(args.task_id)
                else:
                    value = store.report()
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(json.dumps(value, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

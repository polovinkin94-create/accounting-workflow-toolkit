"""Local, mock AP/AR approval workflow. No real accounting connection."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

ACCOUNT_TYPES = {"invoice": ("Accounts Receivable", "Revenue"), "bill": ("Expense", "Accounts Payable")}
MAX_CENTS = 100_000_000_00
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS documents (
    source_id TEXT PRIMARY KEY, payload TEXT NOT NULL,
    fingerprint TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
    state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','posted')),
    prepared_by TEXT NOT NULL, reviewed_by TEXT,
    reviewed_reason TEXT, posting_id TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS postings (
    posting_id TEXT PRIMARY KEY, source_id TEXT NOT NULL UNIQUE REFERENCES documents(source_id),
    debit_account TEXT NOT NULL, credit_account TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK(amount_cents > 0)
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL REFERENCES documents(source_id),
    action TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL,
    event_time TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN
    SELECT RAISE(ABORT,'audit is append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN
    SELECT RAISE(ABORT,'audit is append-only');
END;
CREATE TRIGGER IF NOT EXISTS posting_no_update BEFORE UPDATE ON postings BEGIN
    SELECT RAISE(ABORT,'postings are append-only');
END;
CREATE TRIGGER IF NOT EXISTS posting_no_delete BEFORE DELETE ON postings BEGIN
    SELECT RAISE(ABORT,'postings are append-only');
END;
CREATE TRIGGER IF NOT EXISTS document_fields_immutable
BEFORE UPDATE OF source_id,payload,fingerprint,amount_cents,prepared_by ON documents BEGIN
    SELECT RAISE(ABORT,'submitted content cannot be changed');
END;
CREATE TRIGGER IF NOT EXISTS document_no_delete BEFORE DELETE ON documents BEGIN
    SELECT RAISE(ABORT,'documents are retained');
END;
"""


class WorkflowError(ValueError):
    """Business-rule rejection; safe to show in CLI or tool output."""


def identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise WorkflowError(f"{label} must be 1–64 letters/digits/._-")
    return value


def clean_text(value: Any, label: str, max_length: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_length:
        raise WorkflowError(f"{label} must be nonempty and at most {max_length} characters")
    return value.strip()


def cents(value: Any) -> int:
    # Input strings avoid binary-float rounding and preserve decimal intent.
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?", value):
        raise WorkflowError("amount must be a positive decimal string with at most two decimals")
    try:
        result = int(Decimal(value) * 100)
    except (InvalidOperation, ValueError) as exc:
        raise WorkflowError("invalid amount") from exc
    if not 0 < result <= MAX_CENTS:
        raise WorkflowError("amount outside allowed range")
    return result


def validate(raw: Any) -> dict[str, Any]:
    expected = {"source_id", "kind", "counterparty", "document_date", "due_date", "currency", "lines"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise WorkflowError(f"document must have exactly: {', '.join(sorted(expected))}")
    if not isinstance(raw["kind"], str) or raw["kind"] not in ACCOUNT_TYPES:
        raise WorkflowError("kind must be invoice or bill")
    if raw["currency"] != "USD":
        raise WorkflowError("only USD is supported by this mock")
    try:
        dates = [date.fromisoformat(raw[k]) for k in ("document_date", "due_date")]
        if any(d.isoformat() != raw[k] for d, k in zip(dates, ("document_date", "due_date"))):
            raise ValueError
    except (TypeError, ValueError):
        raise WorkflowError("dates must be ISO YYYY-MM-DD") from None
    if dates[1] < dates[0]:
        raise WorkflowError("due_date cannot precede document_date")
    lines = raw["lines"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise WorkflowError("lines must contain 1–100 entries")
    normalized = []
    for line in lines:
        if not isinstance(line, dict) or set(line) != {"description", "amount"}:
            raise WorkflowError("each line must contain description and amount")
        normalized.append({"description": clean_text(line["description"], "description"),
                           "amount_cents": cents(line["amount"])})
    total = sum(line["amount_cents"] for line in normalized)
    if total > MAX_CENTS:
        raise WorkflowError("document total outside allowed range")
    return {"source_id": identifier(raw["source_id"], "source_id"), "kind": raw["kind"],
            "counterparty": clean_text(raw["counterparty"], "counterparty"),
            "document_date": dates[0].isoformat(), "due_date": dates[1].isoformat(),
            "currency": "USD", "lines": normalized, "amount_cents": total}


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Workflow:
    """SQLite-backed state machine with transaction-bound audit and mock postings."""

    def __init__(self, db: str | Path, *, readonly: bool = False):
        self.db = str(db)
        self.readonly = readonly
        if self.db == ":memory:":
            raise WorkflowError("use a file-backed SQLite database for persistent workflow state")
        if not readonly:
            with closing(self._connect()) as conn:
                conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        if self.readonly:
            conn = sqlite3.connect(Path(self.db).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        else:
            conn = sqlite3.connect(self.db, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @staticmethod
    def _fetch(conn: sqlite3.Connection, source_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM documents WHERE source_id=?", (source_id,)).fetchone()
        if row is None:
            raise WorkflowError("unknown source_id")
        return row

    @staticmethod
    def _summary(row: sqlite3.Row, *, replayed: bool = False) -> dict[str, Any]:
        data = json.loads(row["payload"])
        return {"source_id": row["source_id"], "kind": data["kind"], "amount_cents": row["amount_cents"],
                "currency": data["currency"], "state": row["state"],
                "prepared_by": row["prepared_by"], "reviewed_by": row["reviewed_by"],
                "posting_id": row["posting_id"], "replayed": replayed}

    @staticmethod
    def _audit(conn: sqlite3.Connection, source_id: str, action: str, actor: str, detail: Any) -> None:
        conn.execute("INSERT INTO audit(source_id,action,actor,detail) VALUES(?,?,?,?)",
                     (source_id, action, actor, canonical(detail)))

    def submit(self, raw: Any, *, preparer: str) -> dict[str, Any]:
        if self.readonly:
            raise WorkflowError("read-only workflow cannot create drafts")
        data = validate(raw)
        preparer = identifier(preparer, "preparer")
        payload = canonical(data)
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        source_id = data["source_id"]
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM documents WHERE source_id=?", (source_id,)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise WorkflowError("source_id already exists with different document content")
                return self._summary(row, replayed=True)
            conn.execute("INSERT INTO documents(source_id,payload,fingerprint,amount_cents,state,prepared_by) "
                         "VALUES(?,?,?,?,?,?)", (source_id, payload, fingerprint, data["amount_cents"], "pending", preparer))
            self._audit(conn, source_id, "submitted", preparer, {"sha256": fingerprint})
            return self._summary(self._fetch(conn, source_id))

    def review(self, source_id: str, *, reviewer: str, decision: str, reason: str,
               confirmed: bool = False) -> dict[str, Any]:
        if self.readonly:
            raise WorkflowError("read-only workflow cannot review")
        source_id = identifier(source_id, "source_id")
        reviewer = identifier(reviewer, "reviewer")
        reason = clean_text(reason, "reason")
        if not confirmed:
            raise WorkflowError("explicit local confirmation required")
        if decision not in {"approved", "rejected"}:
            raise WorkflowError("decision must be approved or rejected")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._fetch(conn, source_id)
            if reviewer == row["prepared_by"]:
                raise WorkflowError("reviewer must be different from preparer")
            if row["state"] != "pending":
                if row["state"] == decision and row["reviewed_by"] == reviewer and row["reviewed_reason"] == reason:
                    return self._summary(row, replayed=True)
                raise WorkflowError("document is not pending review")
            conn.execute("UPDATE documents SET state=?,reviewed_by=?,reviewed_reason=? WHERE source_id=?",
                         (decision, reviewer, reason, source_id))
            self._audit(conn, source_id, decision, reviewer, {"reason": reason, "sha256": row["fingerprint"]})
            return self._summary(self._fetch(conn, source_id))

    def post(self, source_id: str, *, operator: str) -> dict[str, Any]:
        if self.readonly:
            raise WorkflowError("read-only workflow cannot post")
        source_id = identifier(source_id, "source_id")
        operator = identifier(operator, "operator")
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._fetch(conn, source_id)
            if row["state"] == "posted":
                return self._summary(row, replayed=True)
            if row["state"] != "approved":
                raise WorkflowError("only an approved document can be posted")
            data = json.loads(row["payload"])
            debit, credit = ACCOUNT_TYPES[data["kind"]]
            posting_id = "MOCK-" + row["fingerprint"][:24]
            conn.execute("INSERT INTO postings VALUES (?,?,?,?,?)",
                         (posting_id, source_id, debit, credit, row["amount_cents"]))
            conn.execute("UPDATE documents SET state='posted',posting_id=? WHERE source_id=?",
                         (posting_id, source_id))
            self._audit(conn, source_id, "mock_posted", operator, {"posting_id": posting_id, "sha256": row["fingerprint"]})
            return self._summary(self._fetch(conn, source_id))

    def status(self, source_id: str) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            row = self._fetch(conn, identifier(source_id, "source_id"))
            result = self._summary(row)
            result["document"] = json.loads(row["payload"])
            result["reviewed_reason"] = row["reviewed_reason"]
            return result

    def report(self) -> dict[str, Any]:
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN")
            documents = [self._summary(row) for row in conn.execute("SELECT * FROM documents ORDER BY source_id")]
            journal = []
            totals = {"debit_cents": 0, "credit_cents": 0}
            for row in conn.execute("SELECT * FROM postings ORDER BY source_id"):
                entry = {"posting_id": row["posting_id"], "source_id": row["source_id"],
                         "debit_account": row["debit_account"], "credit_account": row["credit_account"],
                         "debit_cents": row["amount_cents"], "credit_cents": row["amount_cents"]}
                totals["debit_cents"] += entry["debit_cents"]
                totals["credit_cents"] += entry["credit_cents"]
                journal.append(entry)
            events = [dict(row) for row in conn.execute("SELECT * FROM audit ORDER BY seq")]
            for event in events:
                event["detail"] = json.loads(event["detail"])
            return {"mode": "mock_only", "documents": documents, "journal": journal, "totals": totals, "audit": events}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to local SQLite database")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="Validate JSON and queue pending approval")
    submit.add_argument("file", type=Path)
    submit.add_argument("--preparer", required=True)
    for decision in ("approve", "reject"):
        review = commands.add_parser(decision, help="Human-operated local review")
        review.add_argument("source_id")
        review.add_argument("--reviewer", required=True)
        review.add_argument("--reason", required=True)
        review.add_argument("--confirm", action="store_true")
    post = commands.add_parser("post", help="Simulate a posting, never a real transaction")
    post.add_argument("source_id")
    post.add_argument("--operator", required=True)
    commands.add_parser("report")
    status = commands.add_parser("status")
    status.add_argument("source_id")
    args = parser.parse_args()
    try:
        flow = Workflow(args.db)
        if args.command == "submit":
            result = flow.submit(json.loads(args.file.read_text(encoding="utf-8")), preparer=args.preparer)
        elif args.command in {"approve", "reject"}:
            result = flow.review(args.source_id, reviewer=args.reviewer,
                                 decision={"approve": "approved", "reject": "rejected"}[args.command],
                                 reason=args.reason, confirmed=args.confirm)
        elif args.command == "post":
            result = flow.post(args.source_id, operator=args.operator)
        elif args.command == "status":
            result = flow.status(args.source_id)
        else:
            result = flow.report()
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

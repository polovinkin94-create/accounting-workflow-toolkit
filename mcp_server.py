"""Small local MCP 2025-06-18 stdio demonstration; submission/read tools only."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from typing import Any
if __package__:
    from .workflow import Workflow, WorkflowError, validate
else:
    from workflow import Workflow, WorkflowError, validate

PROTOCOL_VERSION = "2025-06-18"
ID_SCHEMA = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"}
DOCUMENT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "source_id": ID_SCHEMA,
        "kind": {"type": "string", "enum": ["bill", "invoice"]},
        "counterparty": {"type": "string", "minLength": 1, "maxLength": 200},
        "document_date": {"type": "string", "format": "date"},
        "due_date": {"type": "string", "format": "date"},
        "currency": {"type": "string", "const": "USD"},
        "lines": {"type": "array", "minItems": 1, "maxItems": 100, "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"description": {"type": "string", "minLength": 1, "maxLength": 200},
                           "amount": {"type": "string", "pattern": r"^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$"}},
            "required": ["description", "amount"],
        }},
    },
    "required": ["source_id", "kind", "counterparty", "document_date", "due_date", "currency", "lines"],
}
QUEUE_TOOL = {"name": "queue_document", "description": "Validate a synthetic AP/AR document and queue for local human review; never posts.",
              "inputSchema": {"type": "object", "additionalProperties": False,
                              "properties": {"document": DOCUMENT_SCHEMA}, "required": ["document"]}}
TOOLS = [
    {"name": "preview_document", "description": "Validate and normalize a synthetic document without changing local storage.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "properties": {"document": DOCUMENT_SCHEMA}, "required": ["document"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "document_status", "description": "Read one document and its review/posting status.",
     "inputSchema": {"type": "object", "additionalProperties": False,
                     "properties": {"source_id": ID_SCHEMA}, "required": ["source_id"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "workflow_report", "description": "Read the mock workflow report, balanced journal and audit events.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
     "annotations": {"readOnlyHint": True}},
]


def error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def response(rid: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def tool_result(value: Any, failed: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "isError": failed}


class Server:
    def __init__(self, workflow: Workflow, *, allow_queue: bool = False):
        self.workflow = workflow
        self.tools = [*TOOLS, QUEUE_TOOL] if allow_queue else TOOLS
        self.initialized = False
        self.handshake = False

    def dispatch(self, req: Any) -> dict[str, Any] | None:
        if not isinstance(req, dict):
            return error(None, -32600, "Invalid Request")
        rid = req.get("id")
        if req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return error(None, -32600, "Invalid Request")
        method = req["method"]
        params = req.get("params", {})
        # JSON-RPC notifications never receive responses.
        if "id" not in req:
            if method == "notifications/initialized" and self.handshake:
                self.initialized = True
            return None
        if not isinstance(rid, (int, str)) or isinstance(rid, bool):
            return error(None, -32600, "Invalid request id")
        if not isinstance(params, dict):
            return error(rid, -32602, "Invalid params")
        if method == "ping":
            return response(rid, {})
        if method == "initialize":
            if self.handshake:
                return error(rid, -32600, "Already initialized")
            if (not isinstance(params.get("protocolVersion"), str)
                    or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(params.get("clientInfo"), dict)):
                return error(rid, -32602, "Missing initialization parameters")
            self.handshake = True
            return response(rid, {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}},
                                  "serverInfo": {"name": "accounting-workflow-toolkit", "version": "1.0.0"},
                                  "instructions": "Synthetic documents only. Default interface is read-only. Approval and mock posting are local CLI operations, not MCP tools."})
        if not self.initialized:
            return error(rid, -32000, "Initialize before tool requests")
        if method == "tools/list":
            return response(rid, {"tools": self.tools})
        if method != "tools/call":
            return error(rid, -32601, "Method not found")
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(args, dict):
            return error(rid, -32602, "Invalid tool arguments")
        if name not in {tool["name"] for tool in self.tools}:
            return error(rid, -32602, "Unknown tool")
        try:
            if name == "preview_document" and set(args) == {"document"}:
                value = validate(args["document"])
            elif name == "queue_document" and set(args) == {"document"}:
                value = self.workflow.submit(args["document"], preparer="mcp-preparer")
            elif name == "document_status" and set(args) == {"source_id"}:
                value = self.workflow.status(args["source_id"])
            elif name == "workflow_report" and not args:
                value = self.workflow.report()
            else:
                raise WorkflowError("Invalid or unexpected arguments")
            return response(rid, tool_result(value))
        except (WorkflowError, TypeError, KeyError) as exc:
            return response(rid, tool_result({"error": str(exc)}, failed=True))
        except sqlite3.Error:
            return response(rid, tool_result({"error": "Local database operation failed"}, failed=True))


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", required=True)
    cli.add_argument("--allow-queue", action="store_true", help="Local opt-in to draft queue writes; never approval or posting")
    args = cli.parse_args()
    server = Server(Workflow(args.db, readonly=not args.allow_queue), allow_queue=args.allow_queue)
    for line in sys.stdin:
        try:
            if len(line) > 1_000_000:
                reply = error(None, -32600, "Message too large")
            else:
                reply = server.dispatch(json.loads(line))
        except json.JSONDecodeError:
            reply = error(None, -32700, "Parse error")
        if reply is not None:
            print(json.dumps(reply, separators=(",", ":"), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Optional read-only, explicitly allowlisted Google Tasks v1 transport."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

if __package__:
    from .workflow import WorkflowError, canonical, identifier
else:
    from workflow import WorkflowError, canonical, identifier

GOOGLE_TASKS_API = "https://tasks.googleapis.com/tasks/v1"
READONLY_SCOPE = "https://www.googleapis.com/auth/tasks.readonly"
RESPONSE_LIMIT = 8 * 1024 * 1024
MAX_TASKS_PER_SYNC = 20_000
TRANSIENT = {429, 500, 502, 503, 504}


def validate_settings(settings: dict) -> None:
    required = {"enabled", "account_alias", "allowed_list_ids", "max_pages_per_list", "include_assigned"}
    if not isinstance(settings, dict) or set(settings) != required:
        raise WorkflowError("invalid Google Tasks settings")
    if type(settings["enabled"]) is not bool or type(settings["include_assigned"]) is not bool:
        raise WorkflowError("Google Tasks enable/include_assigned settings must be booleans")
    identifier(settings["account_alias"], "Google account alias")
    lists = settings["allowed_list_ids"]
    if (not isinstance(lists, list) or len(lists) > 20 or any(not isinstance(x, str) or not x
          or len(x) > 512 or x == "@default" or any(ord(c) < 32 for c in x) for x in lists)
            or len(set(lists)) != len(lists)):
        raise WorkflowError("Google Tasks requires unique explicit list IDs (not @default)")
    if settings["enabled"] and not lists:
        raise WorkflowError("enabled Google Tasks requires at least one explicitly authorized list ID")
    pages = settings["max_pages_per_list"]
    if type(pages) is not int or not 1 <= pages <= 1000:
        raise WorkflowError("max_pages_per_list must be between 1 and 1000")


def token_from_environment() -> str:
    token = os.environ.get("GOOGLE_TASKS_ACCESS_TOKEN", "")
    if not token or len(token) > 8192 or re.search(r"\s|[\x00-\x1f\x7f]", token):
        raise WorkflowError("supply a valid short-lived Google Tasks read-only access token via environment")
    return token


class NoRedirect(HTTPRedirectHandler):
    """Prevent following a redirect with a bearer credential."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def normalized_timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value):
        raise WorkflowError("malformed Google Tasks timestamp")
    try:
        # Preserve RFC3339 fractional precision through nanoseconds while
        # converting the integral time component to UTC for lexical ordering.
        fraction = re.search(r"\.(\d+)", value)
        digits = fraction.group(1) if fraction else ""
        if len(digits) > 9:
            raise ValueError
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        utc = dt.astimezone(timezone.utc).replace(microsecond=0)
        return utc.strftime("%Y-%m-%dT%H:%M:%S") + "." + digits.ljust(9, "0") + "Z"
    except (ValueError, OverflowError):
        raise WorkflowError("invalid Google Tasks timestamp") from None


def provider_id(value):
    if not isinstance(value, str) or not value or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise WorkflowError("invalid Google Tasks opaque ID")
    return value


def safe_google_link(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    p = urlsplit(value)
    if (p.scheme == "https" and p.hostname is not None and (p.hostname == "google.com"
            or p.hostname.endswith(".google.com") or p.hostname.endswith(".googleapis.com"))
            and not p.username and not p.password and not p.query and not p.fragment and p.port in (None, 443)):
        return value
    return None


class GoogleTasks:
    """Read configured list pages only; return complete staged snapshot before caller writes.

    Production uses the fixed official HTTPS endpoint; loopback endpoint override
    is solely a dependency-injected local HTTP test transport, not exposed in CLI.
    """
    def __init__(self, settings: dict, token: str, *, _base_url: str = GOOGLE_TASKS_API,
                 _sleep=time.sleep):
        validate_settings(settings)
        if not settings["enabled"]:
            raise WorkflowError("Google Tasks adapter disabled")
        if not isinstance(token, str) or not token or len(token) > 8192 or re.search(r"\s|[\x00-\x1f\x7f]", token):
            raise WorkflowError("invalid bearer credential")
        if _base_url != GOOGLE_TASKS_API:
            parsed = urlsplit(_base_url)
            if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                    or parsed.username or parsed.password or parsed.query or parsed.fragment
                    or parsed.path != "/tasks/v1"):
                raise WorkflowError("nonofficial endpoint allowed only on explicit loopback test port")
        self.settings = settings
        self._token = token
        self._base_url = _base_url
        self._opener = build_opener(NoRedirect())
        self._sleep = _sleep

    def _page(self, list_id, page_token):
        path = "/lists/" + quote(list_id, safe="") + "/tasks"
        query = {"maxResults": 100, "showCompleted": "true", "showHidden": "true", "showDeleted": "true",
                 "showAssigned": "true" if self.settings["include_assigned"] else "false"}
        if page_token:
            query["pageToken"] = page_token
        request = Request(self._base_url + path + "?" + urlencode(query),
                          headers={"Authorization": "Bearer " + self._token, "Accept": "application/json"},
                          method="GET")
        for attempt in range(3):
            try:
                with self._opener.open(request, timeout=15) as response:
                    body = response.read(RESPONSE_LIMIT + 1)
                if len(body) > RESPONSE_LIMIT:
                    raise WorkflowError("Google Tasks response exceeds local limit")
                page = json.loads(body)
                if not isinstance(page, dict) or page.get("kind") != "tasks#tasks":
                    raise WorkflowError("invalid Google Tasks page schema")
                items = page.get("items", [])
                if not isinstance(items, list):
                    raise WorkflowError("invalid Google Tasks page items")
                token = page.get("nextPageToken")
                if token is not None and (not isinstance(token, str) or not token or len(token) > 4096):
                    raise WorkflowError("invalid Google Tasks page token")
                return items, token
            except HTTPError as exc:
                status = exc.code
                exc.close()
                if status in TRANSIENT and attempt < 2:
                    self._sleep(2 ** attempt)
                    continue
                if status in (401, 403):
                    raise WorkflowError(f"Google Tasks access rejected (HTTP {status}); review OAuth scope, access and expiry") from None
                raise WorkflowError(f"Google Tasks request failed (HTTP {status}); no partial sync committed") from None
            except (URLError, TimeoutError, OSError):
                if attempt < 2:
                    self._sleep(2 ** attempt)
                    continue
                raise WorkflowError("Google Tasks transport failed; no partial sync committed") from None
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise WorkflowError("Google Tasks returned invalid JSON") from None
        raise WorkflowError("Google Tasks retry limit reached")

    def _map(self, list_id, item):
        if not isinstance(item, dict) or item.get("kind") != "tasks#task":
            raise WorkflowError("invalid Google Tasks task schema")
        tid = provider_id(item.get("id"))
        # Store stable identity per account alias and allowlisted list ID, never email.
        source_id = "google-tasks:" + hashlib.sha256(canonical([self.settings["account_alias"], list_id, tid]).encode()).hexdigest()
        if type(item.get("deleted", False)) is not bool:
            raise WorkflowError("invalid Google Tasks deleted flag")
        status = "deleted" if item.get("deleted", False) else {
            "needsAction": "open", "completed": "completed"}.get(item.get("status"))
        if status is None:
            raise WorkflowError("unrecognized/missing Google Tasks status")
        title = item.get("title") or ("Deleted source task" if status == "deleted" else "Untitled source task")
        if not isinstance(title, str) or len(title) > 1024:
            raise WorkflowError("invalid Google Tasks title")
        due = item.get("due")
        if due is not None:
            normalized_timestamp(due)
            due = due[:10]  # Tasks scheduled date, not a time-of-day or a deadline.
        updated = normalized_timestamp(item["updated"]) if item.get("updated") is not None else None
        assignment = item.get("assignmentInfo")
        if assignment and not self.settings["include_assigned"]:
            raise WorkflowError("unexpected assigned task; explicitly opt in or review provider scope")
        provenance = assignment.get("surfaceType") if isinstance(assignment, dict) else None
        if provenance not in (None, "DOCUMENT", "SPACE"):
            raise WorkflowError("unrecognized assignment provenance")
        source_link = safe_google_link(item.get("webViewLink"))
        if not source_link:
            # Stable reference to exactly the authorized task API resource; no credential.
            source_link = GOOGLE_TASKS_API + "/lists/" + quote(list_id, safe="") + "/tasks/" + quote(tid, safe="")
        return {"source_id": source_id, "title": title, "category": None, "due_date": due,
                "source_link": source_link, "external_status": status, "updated": updated,
                "assignment_kind": provenance}

    def fetch(self):
        records = []
        source_ids = set()
        for list_id in self.settings["allowed_list_ids"]:
            token = None
            seen_tokens = set()
            for _ in range(self.settings["max_pages_per_list"]):
                items, next_token = self._page(list_id, token)
                for item in items:
                    record = self._map(list_id, item)
                    if record["source_id"] in source_ids:
                        raise WorkflowError("duplicate source in paginated snapshot; no partial sync committed")
                    source_ids.add(record["source_id"])
                    records.append(record)
                    if len(records) > MAX_TASKS_PER_SYNC:
                        raise WorkflowError("Google Tasks local snapshot size limit reached; no partial sync committed")
                if next_token is None:
                    break
                if next_token in seen_tokens:
                    raise WorkflowError("repeated page token; no partial sync committed")
                seen_tokens.add(next_token)
                token = next_token
            else:
                raise WorkflowError("Google Tasks page limit reached; no partial sync committed")
        return records

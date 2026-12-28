"""Optional interactive Desktop OAuth launcher; no credential/token persistence.

Uses the official google-auth-oauthlib package only when invoked. The access
 token is scoped to the single child sync process; the main toolkit is stdlib.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

TASKS_READONLY = "https://www.googleapis.com/auth/tasks.readonly"
AUTH_URIS = {"https://accounts.google.com/o/oauth2/auth", "https://accounts.google.com/o/oauth2/v2/auth"}
TOKEN_URIS = {"https://oauth2.googleapis.com/token"}


class LaunchError(ValueError):
    """Safe local error that does not interpolate config/credential contents."""


def _unique_pairs(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise LaunchError("Duplicate private JSON configuration key.")
        result[name] = value
    return result


def read_object(path: Path) -> dict[str, Any]:
    try:
        if path.stat().st_size > 1_000_000:
            raise LaunchError("Private JSON exceeds the launcher size limit.")
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise LaunchError("Could not read a private JSON configuration.") from exc
    if not isinstance(value, dict):
        raise LaunchError("Private JSON configuration must be an object.")
    return value


def client_config(path: Path) -> dict[str, Any]:
    raw = read_object(path)
    installed = raw.get("installed")
    if set(raw) != {"installed"} or not isinstance(installed, dict):
        raise LaunchError("Use a Google Cloud Desktop app OAuth client JSON, not a web or service account credential.")
    if installed.get("auth_uri") not in AUTH_URIS or installed.get("token_uri") not in TOKEN_URIS:
        raise LaunchError("The credential file does not specify the expected Google OAuth endpoints.")
    for name in ("client_id", "client_secret"):
        if not isinstance(installed.get(name), str) or not installed[name]:
            raise LaunchError("The Desktop OAuth client configuration is incomplete.")
    return raw


def validate_sync_scope(config: Path, actor: str) -> None:
    raw = read_object(config)
    settings, actors = raw.get("google_tasks"), raw.get("actors")
    if not isinstance(settings, dict) or settings.get("enabled") is not True:
        raise LaunchError("Enable Google Tasks explicitly in your private company configuration first.")
    lists = settings.get("allowed_list_ids")
    if (not isinstance(lists, list) or not lists or len(lists) > 20
            or not all(isinstance(i, str) and i and i != "@default" and len(i) <= 512
                       and all(ord(c) >= 32 for c in i) for i in lists)
            or len(set(lists)) != len(lists)):
        raise LaunchError("Configure at least one exact authorized Google task-list identifier first.")
    if not isinstance(actors, dict) or not isinstance(actors.get(actor), list) or "preparer" not in actors[actor]:
        raise LaunchError("Choose an authorized preparer from the private configuration.")


def oauth_access_token(config: dict[str, Any], *, flow_cls=None) -> str:
    if flow_cls is None:
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise LaunchError("Install the optional official package: python -m pip install google-auth-oauthlib") from exc
        flow_cls = InstalledAppFlow
    # Prevent authorization callback URLs and token details from the HTTP libraries
    # ending up in terminal logs. Do not enable debug logging for OAuth.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        flow = flow_cls.from_client_config(config, scopes=[TASKS_READONLY], autogenerate_code_verifier=True)
        credentials = flow.run_local_server(
            host="127.0.0.1", port=0, open_browser=True, timeout_seconds=180,
            authorization_prompt_message="Authorize the read-only Google Tasks request in the opened browser.",
            success_message="Authorization received. Return to the terminal for the sync result.",
            access_type="online", include_granted_scopes="false", prompt="consent",
        )
    except Exception:
        # OAuth/library exception strings can contain URLs, states or credentials.
        raise LaunchError("Google OAuth was not completed; no task sync was started.") from None
    finally:
        logging.disable(previous)
    # The provider can omit a granted scope when it is identical to the requested
    # scope. Fail closed if it reports any unexpected permission instead.
    scopes = getattr(credentials, "granted_scopes", None)
    if scopes is None:
        scopes = getattr(credentials, "scopes", None)
    if not isinstance(scopes, (list, tuple, set)) or set(scopes) != {TASKS_READONLY}:
        raise LaunchError("The returned permission does not match the requested read-only Tasks scope; sync stopped.")
    token = getattr(credentials, "token", None)
    if not isinstance(token, str) or not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
        raise LaunchError("No usable access token was returned; sync stopped.")
    return token


def launch(args: argparse.Namespace, *, flow_cls=None, runner=subprocess.run) -> int:
    if not args.confirm_read:
        raise LaunchError("Pass --confirm-read only after reviewing the authorized task lists and consent.")
    validate_sync_scope(args.config, args.actor)
    token = oauth_access_token(client_config(args.client_secrets), flow_cls=flow_cls)
    entry = Path(__file__).resolve().with_name("finance_ops.py")
    command = [sys.executable, str(entry), "--db", str(args.db), "--config", str(args.config),
               "sync-google", "--actor", args.actor, "--confirm-read"]
    # The token is not in command arguments, local files, or the parent's environment.
    # A same-user process can potentially observe a child process environment, so run
    # only on a trusted workstation or in an authorized isolated runtime.
    env = os.environ.copy()
    env["GOOGLE_TASKS_ACCESS_TOKEN"] = token
    try:
        return runner(command, env=env, check=False).returncode
    finally:
        env.pop("GOOGLE_TASKS_ACCESS_TOKEN", None)
        del token


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--client-secrets", type=Path, required=True, help="Private Google Desktop app OAuth JSON path")
    cli.add_argument("--db", type=Path, required=True, help="Private local operations store")
    cli.add_argument("--config", type=Path, required=True, help="Private approved operations configuration")
    cli.add_argument("--actor", required=True, help="Configured preparer label (not real authentication)")
    cli.add_argument("--confirm-read", action="store_true", help="Confirm read-only sync of the configured lists")
    args = cli.parse_args(argv)
    try:
        return launch(args)
    except LaunchError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Could not start the local sync process.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

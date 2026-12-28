"""Test the optional launcher without real credentials, sign-in or network."""
import argparse
import importlib.util
import urllib.parse
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from google_oauth_sync import TASKS_READONLY, LaunchError, launch, oauth_access_token


class FakeFlow:
    config = None
    kwargs = None
    returned_scopes = [TASKS_READONLY]
    token = "fictional-token-for-in-memory-test"
    def __init__(self):
        pass
    @classmethod
    def from_client_config(cls, config, **kwargs):
        cls.config, cls.kwargs = config, kwargs
        return cls()
    def run_local_server(self, **kwargs):
        type(self).oauth_settings = kwargs
        return SimpleNamespace(token=type(self).token, granted_scopes=type(self).returned_scopes)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "ops.json"
        self.creds = self.root / "desktop.json"
        self.config.write_text(json.dumps({"google_tasks": {"enabled": True, "allowed_list_ids": ["fictitious-list"]},
                                           "actors": {"demo-maker": ["preparer"], "demo-reviewer": ["reviewer"]}}))
        self.creds.write_text(json.dumps({"installed": {"client_id": "fictional-client", "client_secret": "fictional-only",
                              "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}}))
        FakeFlow.returned_scopes = [TASKS_READONLY]
        FakeFlow.token = "fictional-token-for-in-memory-test"
        self.args = argparse.Namespace(config=self.config, client_secrets=self.creds, db=self.root / "work.sqlite3",
                                       actor="demo-maker", confirm_read=True)

    def test_exact_scope_ephemeral_token_in_child_environment_only(self):
        seen = {}
        def runner(command, *, env, check):
            seen.update(command=command, child_token=env.get("GOOGLE_TASKS_ACCESS_TOKEN"))
            self.assertFalse(check)
            self.assertNotIn(FakeFlow.token, " ".join(command))
            return SimpleNamespace(returncode=0)
        before = dict(os.environ)
        self.assertEqual(launch(self.args, flow_cls=FakeFlow, runner=runner), 0)
        self.assertEqual(FakeFlow.kwargs["scopes"], [TASKS_READONLY])
        self.assertTrue(FakeFlow.kwargs["autogenerate_code_verifier"])
        self.assertEqual(FakeFlow.oauth_settings["host"], "127.0.0.1")
        self.assertEqual(FakeFlow.oauth_settings["access_type"], "online")
        self.assertEqual(seen["child_token"], FakeFlow.token)
        self.assertEqual(seen["command"][-4:], ["sync-google", "--actor", self.args.actor, "--confirm-read"])
        self.assertEqual(dict(os.environ), before)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"ops.json", "desktop.json"})

    def test_requires_confirmation_before_oauth(self):
        self.args.confirm_read = False
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow, runner=lambda *a, **k: self.fail("unexpected subprocess"))

    def test_disabled_or_unscoped_configuration_rejects(self):
        for settings in ({"enabled": False, "allowed_list_ids": ["list"]}, {"enabled": True, "allowed_list_ids": []}):
            self.config.write_text(json.dumps({"google_tasks": settings, "actors": {"demo-maker": ["preparer"]}}))
            with self.assertRaises(LaunchError):
                launch(self.args, flow_cls=FakeFlow, runner=lambda *a, **k: self.fail("unexpected subprocess"))

    def test_wrong_role_rejected(self):
        self.args.actor = "demo-reviewer"
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow)

    def test_duplicate_configuration_keys_rejected_before_oauth(self):
        self.config.write_text('{"google_tasks":{"enabled":false,"enabled":true,"allowed_list_ids":["fixture"]},"actors":{"demo-maker":["preparer"]}}')
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow, runner=lambda *a, **k: self.fail("unexpected subprocess"))

    def test_non_google_endpoints_rejected(self):
        self.creds.write_text(json.dumps({"installed": {"client_id": "fake", "client_secret": "fake",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://example.invalid/token"}}))
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow)

    def test_broader_scope_rejected_and_no_child(self):
        FakeFlow.returned_scopes = [TASKS_READONLY, "https://www.googleapis.com/auth/tasks"]
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow, runner=lambda *a, **k: self.fail("unexpected subprocess"))

    def test_library_error_is_redacted(self):
        class BadFlow:
            @classmethod
            def from_client_config(cls, *args, **kwargs):
                raise RuntimeError("SECRET_URL_NOT_FOR_OUTPUT")
        with self.assertRaises(LaunchError) as e:
            oauth_access_token({}, flow_cls=BadFlow)
        self.assertNotIn("SECRET_URL_NOT_FOR_OUTPUT", str(e.exception))

    def test_invalid_token_rejected(self):
        FakeFlow.token = "invalid\nheader"
        with self.assertRaises(LaunchError):
            launch(self.args, flow_cls=FakeFlow)

    @unittest.skipUnless(importlib.util.find_spec("google_auth_oauthlib"), "optional official package is not installed")
    def test_official_oauth_client_constructor_and_pkce_without_network(self):
        from google_auth_oauthlib.flow import InstalledAppFlow
        config = json.loads(self.creds.read_text())
        flow = InstalledAppFlow.from_client_config(config, scopes=[TASKS_READONLY], autogenerate_code_verifier=True)
        flow.redirect_uri = "http://127.0.0.1:12345/"
        url, _ = flow.authorization_url(access_type="online", include_granted_scopes="false", prompt="consent")
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        self.assertEqual((parsed.scheme, parsed.netloc), ("https", "accounts.google.com"))
        self.assertEqual(query["scope"], [TASKS_READONLY])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["access_type"], ["online"])
        self.assertIn("state", query)

    def test_child_exit_status_propagated(self):
        result = launch(self.args, flow_cls=FakeFlow, runner=lambda *a, **k: SimpleNamespace(returncode=2))
        self.assertEqual(result, 2)


if __name__ == "__main__":
    unittest.main()

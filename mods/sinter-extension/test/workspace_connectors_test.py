"""Synthetic discovery flags only. No installed tools, settings or accounts."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "workspace" / "connectors.py"
SPEC = importlib.util.spec_from_file_location("connectors", SOURCE)
connectors = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(connectors)


class WorkspaceConnectors(unittest.TestCase):
    def test_discovery_never_proves_connection(self):
        found = {"claude": False, "pi": True, "codex": False, "agy": True}
        rows = connectors.catalog(found)
        self.assertEqual([r["harness"] for r in rows], ["pi", "claude", "codex", "agy"])
        for row in rows:
            self.assertIs(row["available"], found[row["harness"]])
            self.assertEqual(row["configured"], "unknown")
            self.assertEqual(row["authenticated"], "unknown")
        self.assertEqual(json.loads(json.dumps(rows, allow_nan=False)), rows)

    def test_missing_or_untrusted_input_never_reaches_display(self):
        empty = connectors.catalog({})
        self.assertEqual([r["available"] for r in empty], [None] * 4)
        data = {"pi": 1, "codex": "true", "claude": {"authenticated": True},
                "agy": ["sample"], "unexpected": "https://example.invalid/"}
        before = json.dumps(data)
        for flags in (data, None, [], "sample"):
            self.assertEqual(connectors.catalog(flags), empty)
        self.assertEqual(json.dumps(data), before)

    def test_catalog_is_offline_and_returns_fresh_values(self):
        expected = connectors.catalog({})
        with patch("builtins.open", side_effect=AssertionError), \
                patch("io.open", side_effect=AssertionError), \
                patch("subprocess.Popen", side_effect=AssertionError), \
                patch("socket.socket", side_effect=AssertionError):
            rows = connectors.catalog({})
            rows[0]["tools"].clear()
            rows[1]["docs"].clear()
            self.assertEqual(connectors.catalog({}), expected)

    def test_documentation_only(self):
        allowed = {
            "https://docs.pi.dev/latest/mcp",
            "https://docs.pi.dev/latest/windows",
            "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md",
            "https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md",
            "https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-claude.md",
            "https://developers.google.com/workspace/drive/api/guides/configure-mcp-server",
            "https://code.claude.com/docs/en/mcp",
            "https://code.claude.com/docs/en/plugins/install",
            "https://learn.chatgpt.com/docs/extend/mcp?surface=cli",
            "https://learn.chatgpt.com/docs/plugins",
            "https://learn.chatgpt.com/docs/codex/cli",
            "https://antigravity.google/docs/mcp/?tab=cli",
            "https://antigravity.google/docs/cli/reference/",
        }
        for row in connectors.catalog({}):
            links = row.pop("docs")
            self.assertTrue(links)
            self.assertLessEqual(set(links.values()), allowed)
            self.assertNotIn("://", json.dumps(row))
            for field in ("tools", "scope", "limits", "platform", "github", "drive"):
                self.assertTrue(row[field])
            self.assertIn("/mcp", row["route"])
            self.assertIn("Windows", row["platform"])

    def test_routes_and_limits_are_specific_to_the_cli(self):
        pi, claude, codex, agy = connectors.catalog({})
        self.assertIn("pi config", pi["route"])
        self.assertIn("unverified", pi["drive"])
        self.assertIn("Trusted project", pi["scope"])
        self.assertIn("/plugin", claude["route"])
        self.assertIn("subscription", claude["limits"])
        self.assertIn("claude mcp add", claude["github"])
        self.assertIn("/plugins", codex["github"])
        self.assertIn("/plugins", codex["drive"])
        self.assertIn("IDE extension", codex["platform"])
        self.assertIn("agy mcp add", agy["github"])
        self.assertIn("global", agy["scope"])
        self.assertIn("Authenticate", agy["drive"])
        for row in (pi, agy):
            self.assertIn("SSE is unsupported", row["limits"])


if __name__ == "__main__":
    unittest.main()

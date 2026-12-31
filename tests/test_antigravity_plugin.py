"""Contract tests for the official WayriCAD Antigravity plugin bundle and MCP server."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "antigravity_plugin"
SERVER_PY = PLUGIN_DIR / "mcp_server" / "server.py"
ALLOWED_MANIFEST_KEYS = {
    "name", "description", "logo", "suggestedPrompts", "displayName",
    "version", "author", "homepage", "repository", "disabled",
}


class AntigravityPluginTests(unittest.TestCase):
    def test_manifest_and_bundle_files_valid(self):
        manifest = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "wayricad")
        self.assertTrue(set(manifest.keys()).issubset(ALLOWED_MANIFEST_KEYS))
        self.assertEqual(len(manifest["suggestedPrompts"]), 3)
        logo = PLUGIN_DIR / manifest["logo"]
        self.assertTrue(logo.is_file(), f"Missing logo: {logo}")
        self.assertTrue((PLUGIN_DIR / "rules" / "AGENTS.md").is_file())
        self.assertTrue((PLUGIN_DIR / "skills" / "wayricad-quick-suite" / "SKILL.md").is_file())
        mcp_cfg = json.loads((PLUGIN_DIR / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("wayricad_mcp", mcp_cfg["mcpServers"])

    def test_inspector_html_is_offline_self_contained(self):
        html = (PLUGIN_DIR / "mcp_server" / "inspector.html").read_text(encoding="utf-8")
        self.assertIn("ui/initialize", html)
        self.assertIn("ui/notifications/tool-result", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)

    def test_mcp_stdio_roundtrip_and_3d_hud(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "ui://wayricad/inspector.html"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "wayricad_capabilities", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "wayricad_quick_magnetics", "arguments": {"preset": "power_inductor_10uh"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "wayricad_open_3d_hud", "arguments": {}}},
        ]
        stdin_data = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(SERVER_PY)],
            input=stdin_data,
            text=True,
            capture_output=True,
            timeout=30,
            check=True,
        )
        responses = {r["id"]: r for r in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
        self.assertEqual(len(responses), 6)

        tools = responses[2]["result"]["tools"]
        tool_names = {t["name"] for t in tools}
        self.assertTrue({
            "wayricad_capabilities", "wayricad_inspect_board", "wayricad_quick_therm",
            "wayricad_quick_pi", "wayricad_quick_si", "wayricad_quick_rlc",
            "wayricad_quick_magnetics", "wayricad_open_3d_hud",
        }.issubset(tool_names))

        hud_tool = next(t for t in tools if t["name"] == "wayricad_open_3d_hud")
        self.assertEqual(hud_tool["_meta"]["ui"]["resourceUri"], "ui://wayricad/inspector.html")
        self.assertEqual(responses[3]["result"]["contents"][0]["mimeType"], "text/html;profile=mcp-app")

        caps = responses[4]["result"]["structuredContent"]
        self.assertTrue(caps["packages"]["wayricad_runtime"])

        mag = responses[5]["result"]["structuredContent"]
        self.assertGreater(mag["inductance_uh"], 0)
        self.assertTrue(mag["result_id"].startswith("quick_magnetics-"))

        hud = responses[6]["result"]["structuredContent"]
        self.assertEqual(hud["tool"], "QUICK MAGNETICS")
        self.assertGreaterEqual(hud["fields_count"], 1)
        self.assertLess(len(json.dumps(responses[6]["result"]).encode("utf-8")), 1_000_000)


if __name__ == "__main__":
    unittest.main()

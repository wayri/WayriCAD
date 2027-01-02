"""Contract tests for the official WayriCAD Antigravity plugin bundle and MCP server."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "integrations" / "antigravity"
SERVER_PY = PLUGIN_DIR / "mcp_server" / "server.py"
ALLOWED_MANIFEST_KEYS = {
    "name", "description", "logo", "suggestedPrompts", "displayName",
    "version", "author", "homepage", "repository", "disabled",
}
EXPECTED_SKILLS = (
    "wayricad-quick-suite",
    "wayricad-bom-and-constraints",
    "wayricad-layout-and-mechanical",
    "wayricad-systems-and-export",
)


class AntigravityPluginTests(unittest.TestCase):
    def test_manifest_skills_and_bundle_files_valid(self):
        manifest = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "wayricad")
        self.assertTrue(set(manifest.keys()).issubset(ALLOWED_MANIFEST_KEYS))
        self.assertEqual(len(manifest["suggestedPrompts"]), 3)
        logo = PLUGIN_DIR / manifest["logo"]
        self.assertTrue(logo.is_file(), f"Missing logo: {logo}")
        self.assertTrue((PLUGIN_DIR / "rules" / "AGENTS.md").is_file())
        for skill in EXPECTED_SKILLS:
            skill_md = PLUGIN_DIR / "skills" / skill / "SKILL.md"
            self.assertTrue(skill_md.is_file(), f"Missing skill: {skill_md}")
            text = skill_md.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\nname: " + skill))
        mcp_cfg = json.loads((PLUGIN_DIR / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("wayricad_mcp", mcp_cfg["mcpServers"])

    def test_inspector_html_is_offline_self_contained(self):
        html = (PLUGIN_DIR / "mcp_server" / "inspector.html").read_text(encoding="utf-8")
        self.assertIn("ui/initialize", html)
        self.assertIn("ui/notifications/tool-result", html)
        self.assertIn("AirSlice", html)
        self.assertIn("Iso-contours", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)

    def test_mcp_stdio_roundtrip_all_quick_suite_and_suite_tools(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "ui://wayricad/inspector.html"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "wayricad_capabilities", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "wayricad_list_presets", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "wayricad_quick_magnetics", "arguments": {"preset": "power_inductor_10uh"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "wayricad_quick_therm_transient", "arguments": {"preset": "mission_boot_burst_sleep"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "wayricad_open_3d_hud", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "wayricad_heater_designer", "arguments": {"preset": "serpentine_12v"}}},
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "wayricad_constraint_detect", "arguments": {"nets": ["USB_DP", "USB_DM", "+3V3", "GND"]}}},
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "wayricad_cli_runner", "arguments": {"tool": "jobs", "args": ["presets"]}}},
            {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "wayricad_cli_runner", "arguments": {"tool": "rm_rf_invalid", "args": []}}},
        ]
        stdin_data = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(SERVER_PY)],
            input=stdin_data,
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=45,
            check=True,
        )
        responses = {r["id"]: r for r in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())}
        self.assertEqual(len(responses), 12)

        tools = responses[2]["result"]["tools"]
        tool_names = {t["name"] for t in tools}
        self.assertTrue({
            "wayricad_capabilities", "wayricad_list_presets", "wayricad_inspect_board",
            "wayricad_quick_therm", "wayricad_quick_therm_transient",
            "wayricad_quick_pi", "wayricad_quick_pi_electrothermal",
            "wayricad_quick_si", "wayricad_quick_rlc",
            "wayricad_quick_magnetics", "wayricad_heater_designer",
            "wayricad_manufacturing_readiness", "wayricad_constraint_detect",
            "wayricad_bom_review", "wayricad_portable_web_export",
            "wayricad_cli_runner", "wayricad_open_3d_hud", "wayricad_list_cached_results",
        }.issubset(tool_names))

        hud_tool = next(t for t in tools if t["name"] == "wayricad_open_3d_hud")
        self.assertEqual(hud_tool["_meta"]["ui"]["resourceUri"], "ui://wayricad/inspector.html")
        self.assertEqual(responses[3]["result"]["contents"][0]["mimeType"], "text/html;profile=mcp-app")

        caps = responses[4]["result"]["structuredContent"]
        self.assertEqual(len(caps["plugins"]), 20)
        self.assertTrue(caps["runtime"]["wayricad_runtime"])

        presets = responses[5]["result"]["structuredContent"]
        self.assertIn("quick_therm", presets)
        self.assertIn("heater_designer", presets)

        mag = responses[6]["result"]["structuredContent"]
        self.assertGreater(mag["inductance_uh"], 0)

        tr = responses[7]["result"]["structuredContent"]
        self.assertGreaterEqual(tr["frames"], 10)
        self.assertEqual(tr["profile_kind"], "mission")
        self.assertGreater(tr["peak_temperature_c"], 25.0)

        hud = responses[8]["result"]["structuredContent"]
        self.assertEqual(hud["tool"], "QUICKTHERM")
        self.assertEqual(hud["frames_count"], tr["frames"])
        self.assertLess(len(json.dumps(responses[8]["result"]).encode("utf-8")), 1_000_000)

        heater = responses[9]["result"]["structuredContent"]
        self.assertGreater(heater["power_w"], 0)
        self.assertGreater(heater["steady_temp_c"], 25.0)

        constraints = responses[10]["result"]["structuredContent"]
        self.assertEqual(constraints["net_count_scanned"], 4)

        cli_ok = responses[11]["result"]["structuredContent"]
        self.assertEqual(cli_ok["returncode"], 0)

        cli_rejected = responses[12]["result"]
        self.assertTrue(cli_rejected["isError"])


if __name__ == "__main__":
    unittest.main()

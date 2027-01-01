# WayriCAD 5.6.0 Release Notes

## Highlights

- **Official Antigravity Plugin (`integrations/antigravity/`)**:
  - Ships a zero-dependency stdio MCP server (`wayricad_mcp`) exposing **18 tools** across the Quick Suite (`QuickTherm` steady + transient RC, `Quick PI` DC + coupled electrothermal, `Quick SI`, `Quick RLGC`, `Quick Magnetics`, `Heater Designer`), Manufacturing Readiness, Constraint Studio protocol detection, BOM Studio review, Portable Web Export, allowlisted CLI runners, and read-only `.kicad_pcb` inspection.
  - Includes **4 focused skills** (`wayricad-quick-suite`, `wayricad-bom-and-constraints`, `wayricad-layout-and-mechanical`, `wayricad-systems-and-export`), always-on operating rules (`rules/AGENTS.md`), and the offline interactive **WayriCAD 3D HUD** MCP App (`ui://wayricad/inspector.html`).
- **Unified Dark 3D HUD & Preset-First Runtime (`wayricad_runtime/`)**:
  - Added `wayricad_runtime/webview_3d.py` (unified dark glassmorphic 3D field & transient viewer for QuickTherm, Quick PI, Quick SI, Quick RLGC, Quick Magnetics, and Heater Designer) and `wayricad_runtime/ui_chrome.py` (icon-based preset-first controls).
  - Added `LocalHtmlServer` to `wayricad_runtime/local_webview.py` to serve large self-contained HTML previews over loopback without hitting WebView2's `SetPage` size cap.
- **Documentation & CI Fixes**:
  - Fixed `README.md` link validation (`tools/validate_docs.py`) and added `tests/test_antigravity_plugin.py` contract tests covering manifest validation, offline HTML CSP compliance, and full MCP stdio roundtrip.

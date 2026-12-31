# WayriCAD Plugin for Antigravity

Official Antigravity plugin bundle (`wayricad`) exposing the **WayriCAD Quick Suite** (`QuickTherm`, `Quick PI`, `Quick SI`, `Quick RLGC`, `Quick Magnetics`), saved-board inspection, and the offline **WayriCAD 3D HUD** MCP App (`ui://wayricad/inspector.html`).

## Requirements

- Python 3.10+ with `wayricad` installed (`pip install -e .` from the WayriCAD repo or `pip install wayricad`).
- Optional scientific stack (`numpy`, `scipy`, `matplotlib`) for full 2.5D PI, thermal field, and planar magnetics solves.

## Installation

Copy this directory (`antigravity_plugin/`) to:

- **Windows**: `%USERPROFILE%\.gemini\config\plugins\wayricad\`
- **macOS / Linux**: `~/.gemini/config/plugins/wayricad/`

Antigravity discovers the plugin automatically. If you want `wayricad_mcp` to use a specific virtual environment Python (recommended on Windows), set `WAYRICAD_PYTHON` or point `command` in `mcp_config.json` to your `.venv` interpreter.

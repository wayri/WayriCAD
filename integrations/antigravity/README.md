# WayriCAD Plugin for Antigravity

Official Antigravity plugin bundle (`wayricad`) covering all 20 WayriCAD KiCad plugins, with deep **Quick Suite** MCP tooling and the offline interactive **WayriCAD 3D HUD** MCP App (`ui://wayricad/inspector.html`).

## What's Included

- **4 Focused Skills**:
  - `wayricad-quick-suite`: QuickTherm (steady + transient RC), Quick PI (DC + coupled electrothermal), Quick SI, Quick RLGC, Quick Magnetics, Heater Designer, and 3D HUD visualization.
  - `wayricad-bom-and-constraints`: Manufacturing Readiness DFM audits, Constraint Studio protocol detection, and BOM Studio reviews.
  - `wayricad-layout-and-mechanical`: Copper Balancer, Mechanical Check, Embed3D, Fanout Generator, Via Stitching, and Bulk Label Editor.
  - `wayricad-systems-and-export`: Portable Web Export, Extract Pins, Harness Workbench, Engineering Workbench, and Graph Studio.
- **16 MCP Tools (`wayricad_mcp`)** + **Offline 3D HUD MCP App (`ui://wayricad/inspector.html`)** with iso-contours, AirSlice plume toggle, depth exaggeration, hover probe, and transient playback scrubber.
- **Operating Rules (`rules/AGENTS.md`)**: Enforces read-only `.kicad_pcb` SHA-256 verification, honest physics boundaries, and `< 1 MiB` bounded MCP responses.

## Requirements

- Python 3.10+ with `wayricad` installed (`pip install -e .` from the WayriCAD repo or `pip install wayricad`).
- Optional scientific stack (`numpy`, `scipy`, `matplotlib`) for 2.5D PI, thermal field, transient, and planar magnetics solves.

## Installation

Copy `antigravity_plugin/` to:
- **Windows**: `%USERPROFILE%\.gemini\config\plugins\wayricad\`
- **macOS / Linux**: `~/.gemini/config/plugins/wayricad/`

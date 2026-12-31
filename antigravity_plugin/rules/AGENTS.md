# WayriCAD Antigravity Plugin — Operating Rules

These rules apply whenever the `wayricad` plugin is enabled.

## 1. Read-Only Board Safety & Provenance

- Never mutate `.kicad_pcb` or `.kicad_sch` files through `wayricad_mcp` tools.
- Verify `source_sha256` before and after board reads/solves whenever a saved board path is supplied.
- Never fabricate net names, stackup layers, copper weights, boundary conditions, or solver metrics.

## 2. Honest Physics & Model Boundaries

- Probe live runtime availability with `wayricad_capabilities` before claiming a solver or scientific dependency (`numpy`, `scipy`, `matplotlib`) is ready.
- Preserve every solver limitation verbatim:
  - **Quick PI**: 2.5D DC IR-drop & coupled electrothermal model (not full 3D AC PDN).
  - **QuickTherm**: 2.5D/multilayer rasterized thermal network & RC transient model (explicit convection $h$, no CFD signoff).
  - **Quick SI & Quick RLGC**: Saved-copper route & analytical/EMerge line screening (not full-wave 3D EM signoff).
  - **Quick Magnetics**: Analytical/equivalent planar winding & actuator estimation (not production qualification).

## 3. Preset-First UX & Interactive 3D HUD

- Default to explicit, transparent presets (`Natural Air 25 °C`, `3.3 V / 1 A`, `50 Ω SE`, `10 µH Power Inductor`) when the user does not specify custom parameters, and report the exact preset assumptions used.
- After running any Quick Suite solver, call `wayricad_open_3d_hud` when visual inspection helps so the user gets the offline interactive 3D HUD in Antigravity's side pane.
- Keep every MCP `CallToolResult` under **1 MiB** and keep `ui://wayricad/inspector.html` strictly self-contained (`default-src 'none'`, zero external CDN or network fetches).

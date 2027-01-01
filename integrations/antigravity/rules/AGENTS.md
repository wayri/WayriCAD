# WayriCAD Antigravity Plugin — Operating Rules

These rules apply whenever the `wayricad` plugin is enabled.

## 1. Read-Only Board Safety & Provenance

- Never mutate `.kicad_pcb`, `.kicad_sch`, or `.kicad_pro` files through `wayricad_mcp` tools.
- Verify `source_sha256` before and after board reads/solves whenever a saved board path is supplied.
- Never fabricate net names, stackup layers, copper weights, boundary conditions, fab capabilities, BOM pricing, or solver metrics.

## 2. Honest Physics & Model Boundaries

- Probe live runtime availability with `wayricad_capabilities` before claiming a solver or scientific dependency (`numpy`, `scipy`, `matplotlib`) is ready.
- Preserve every solver limitation verbatim:
  - **Quick PI**: 2.5D DC IR-drop & coupled electrothermal model (not full 3D AC PDN).
  - **QuickTherm**: 2.5D/multilayer rasterized thermal network & lumped RC transient model (explicit convection $h$, no CFD signoff).
  - **Quick SI & Quick RLGC**: Saved-copper route & analytical/EMerge line screening (not full-wave 3D EM signoff).
  - **Quick Magnetics & Heater Designer**: Analytical/equivalent planar winding, actuator, and resistive heater estimation (not production or flight qualification).
  - **Manufacturing Readiness & Constraint Studio**: Saved-file rule screening; does not replace native KiCad DRC or fabricator CAM signoff.

## 3. Preset-First UX, Safe CLI Boundaries & Offline 3D HUD

- Default to explicit, transparent presets (`natural_air`, `logic_3v3`, `se_50`, `power_inductor_10uh`, `serpentine_12v`) when the user does not specify custom parameters, and report the exact preset assumptions used.
- After running any Quick Suite solver (including transient RC, electrothermal, magnetics, or heater designer), call `wayricad_open_3d_hud` when visual inspection helps so the user gets the offline interactive 3D HUD in Antigravity's side pane.
- Use `wayricad_cli_runner` only with allowlisted WayriCAD CLI entrypoints — never execute arbitrary shell commands through MCP.
- Keep every MCP `CallToolResult` under **1 MiB** and keep `ui://wayricad/inspector.html` strictly self-contained (`default-src 'none'`, zero external CDN or network fetches).

---
name: wayricad-quick-suite
description: Run WayriCAD KiCad Quick Suite analyses (QuickTherm, Quick PI, Quick SI, Quick RLGC, Quick Magnetics), inspect saved KiCad boards, and open the offline 3D HUD MCP App via wayricad_mcp. Use when analyzing KiCad PCBs or planar magnetics with WayriCAD. Do not use for native KiCad GUI editing or commercial CAD suites.
---

# WayriCAD Quick Suite Skill

Use the `wayricad_mcp` server tools to inspect saved `.kicad_pcb` files, run Quick Suite electrical/thermal/magnetic analyses, and visualize results in the offline **WayriCAD 3D HUD** side-pane app (`ui://wayricad/inspector.html`).

## Workflow

1. **Probe runtime first** (once per session):
   - Call `wayricad_capabilities` to verify Python, `numpy`/`scipy`/`matplotlib`, and WayriCAD package availability.
2. **Inspect the saved board** (for PCB-backed studies):
   - Call `wayricad_inspect_board(board_path=...)` to read board outline, thickness, copper layers, footprints, and nets (read-only, SHA-256 checked).
3. **Run the matching Quick Suite solver**:
   - **Thermal (`wayricad_quick_therm`)**: Supply `board_path` + `power_map` (e.g. `{"U1": 1.5}`) + `preset` (`"natural_air"`, `"forced_air"`, `"sealed"`, `"vacuum"`, `"potting"`), or run standalone transient RC check.
   - **Power Integrity (`wayricad_quick_pi`)**: Supply `board_path`, `net`, `source_terminal`, `sink_terminal`, `source_voltage` (default `3.3`), and `sink_current` (default `1.0`).
   - **Signal Integrity (`wayricad_quick_si`)**: Supply `board_path`, `net`, and optional `preset` (`"cmos_3v3"`, `"spi"`, `"usb2_hs"`, `"pcie"`, `"ddr4"`).
   - **Trace Impedance / RLGC (`wayricad_quick_rlc`)**: Supply `board_path`, `net`, and optional `frequency_mhz` / `target_z0_ohm`.
   - **Planar Magnetics (`wayricad_quick_magnetics`)**: Works **without** a board file — choose `preset` (`"power_inductor_10uh"`, `"planar_transformer_1to1"`, `"nfc_13_56mhz"`, `"voice_coil"`) or pass explicit `CoilSpec` fields (`turns`, `layers`, `outer_width_mm`, `trace_width_mm`, `spacing_mm`, `frequency_khz`, `current_a`).
4. **Open the 3D HUD**:
   - Call `wayricad_open_3d_hud` with the solver's `result_id` (or `board_path` + inline `result_payload`) to render the interactive dark glassmorphic 3D scene in the side pane.

## Honesty & Guardrails

- Always report model assumptions, units, and non-qualification disclaimers returned by the tool.
- Never claim a solver ran if a required scientific package (`numpy`/`scipy`) is missing; report the exact missing package from `wayricad_capabilities`.

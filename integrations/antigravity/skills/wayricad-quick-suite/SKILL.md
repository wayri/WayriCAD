---
name: wayricad-quick-suite
description: Run WayriCAD Quick Suite analyses (QuickTherm steady & transient RC, Quick PI DC & coupled electrothermal, Quick SI protocol/eye screening, Quick RLGC impedance, Quick Magnetics planar coils/actuators, and PCB Heater Designer) and visualize results in the offline 3D HUD MCP App. Use for any KiCad PCB electrical, thermal, impedance, magnetic, or heater analysis. Do not use for native KiCad GUI editing or commercial CAD suites.
---

# WayriCAD Quick Suite Skill

Use `wayricad_mcp` to run preset-first, read-only electrical, thermal, impedance, magnetic, and heater analyses and inspect them in the offline **WayriCAD 3D HUD** (`ui://wayricad/inspector.html`).

## Standard Workflow

1. **Probe once**: Call `wayricad_capabilities` to confirm Python, `numpy`/`scipy`/`matplotlib`, and installed WayriCAD modules. Use `wayricad_list_presets` if you need exact preset parameters.
2. **Inspect saved PCB** (for board-backed studies): Call `wayricad_inspect_board(board_path=...)` to verify `source_sha256` and discover valid net names, copper layers, and component references. Never invent net names or refs.
3. **Run the matching Quick Suite tool** (pick the closest preset, then override only what the user tuned):

| Tool | Presets | Key Inputs | Model Scope |
|---|---|---|---|
| `wayricad_discover_power_rails` | — | `board_path` | Auto-discover power nets & candidate source/sink pads for 1-click Joule heating |
| `wayricad_quick_therm` | `natural_air`, `forced_air`, `sealed`, `vacuum`, `potting` | `board_path`, `power_map`, `auto_joule_rails`, `transient_profile` | 2.5D/multilayer thermal network + optional 1-click 2.5D Joule heating (no CFD signoff) |
| `wayricad_quick_therm_transient` | `step_100s`, `pulse_10s`, `pwm_50pct`, `mission_boot_burst_sleep`, `ramp_soak` | `components` (with `max_temperature_c` for margin checks), `profile`, `ambient_c` | Exact knot-integrated multi-component RC mission profile |
| `wayricad_quick_pi` | `logic_3v3`, `bus_5v`, `core_1v2`, `power_12v` | `board_path`, `net`, `source_terminal`, `sink_terminal`, `source_voltage`, `sink_current` | 2.5D DC IR-drop & copper loss |
| `wayricad_quick_pi_electrothermal` | `fr4_natural_air`, `fr4_forced_air`, `vacuum` | `board_path`, `net`, `source_terminal`, `sink_terminal`, `source_voltage`, `sink_current`, `ambient_c` | Coupled 2.5D DC-thermal iteration |
| `wayricad_quick_si` | `cmos_3v3`, `spi_qspi`, `usb2_hs`, `pcie_gen3`, `ddr4` | `board_path`, `net`, `rise_time_ns`, `target_z0_ohm` | Saved-copper route & return-path screening |
| `wayricad_quick_rlc` | `se_50`, `diff_90_usb`, `diff_100_eth`, `diff_85_pcie` | `board_path`, `net`, `frequency_mhz` | Quasi-static/EMerge section RLGC & $Z_0$ |
| `wayricad_quick_magnetics` | `power_inductor_10uh`, `planar_transformer_1to1`, `nfc_13_56mhz`, `voice_coil` | `turns`, `layers`, `outer_width_mm`, `trace_width_mm`, `spacing_mm`, `frequency_khz`, `current_a` (no board required) | Analytical planar winding & actuator estimator |
| `wayricad_heater_designer` | `serpentine_12v`, `compact_5v`, `high_power_24v` | `width_mm`, `height_mm`, `trace_width_mm`, `spacing_mm`, `voltage_v`, `layers`, `ambient_c` (no board required) | Resistive trace geometry & steady thermal estimate |

4. **Visualize in 3D HUD**: Call `wayricad_open_3d_hud(result_id=...)` right after a solve to open/update the dark glassmorphic 3D HUD in Antigravity's side pane (supports grids, triangle meshes, multilayer copper/coil segments, iso-contours, AirSlice plume, probe readout, and transient scrubber).

## Guardrails

- Report the exact preset assumptions, units, and `model_status` verbatim.
- Never claim full-wave 3D EM, CFD, or flight/production qualification from Quick Suite screening results.

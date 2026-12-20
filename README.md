# WayriCAD — KiCad Plugins for PCB Design and Analysis

![KiCad](https://img.shields.io/badge/KiCad-10.0%2B-green)
![License](https://img.shields.io/badge/License-GPL--3.0-orange)
![Suite](https://img.shields.io/badge/WayriCAD-20%20Plugins-blue)
![Runtime](https://img.shields.io/badge/Local--First-Offline%20Capable-teal)

**WayriCAD** (formerly **KiWay**) is an open-source, local-first suite of independently installable KiCad plugins for PCB layout, electrical/thermal/magnetic analysis, constraint management, BOM workflows, and offline review exports. Each plugin installs independently through KiCad's Plugin and Content Manager (PCM) and runs locally after setup.

[Website & Directory](https://wayri.github.io/wayricad/) · [Latest Release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation Guide](docs/INSTALLATION.md) · [User Guide](docs/USER_GUIDE.md) · [CLI Guide](docs/CLI_USER_GUIDE.md) · [Jobsets](wayricad_runtime/JOBSETS.md) · [Compatibility](docs/COMPATIBILITY.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

> [!NOTE]
> **KiCad 10 is the validated target.** Use [Releases](https://github.com/wayri/WayriCAD/releases) for published PCM packages (development inventory on `develop` can differ from published releases). KiCad 11-only installations are not supported yet because several engines still require KiCad 10 native Python. See [compatibility and known limits](docs/COMPATIBILITY.md) and the [validation audit](docs/audits/2026-09-24-kicad10-local-validation.md).

---

## Quick start: install and open

Add the WayriCAD PCM repository URL in **KiCad Manager → Plugin and Content Manager**:

```text
https://raw.githubusercontent.com/wayri/WayriCAD/develop/pcm/repo.json
```

1. **Install**: Select **WayriCAD Plugin Repository** in PCM and install only the tools you need — or download an individual `WayriCAD-<tool>-<version>-PCM.zip` from [Releases](https://github.com/wayri/WayriCAD/releases) and use **Install from File** (do not unpack the ZIP manually).
2. **Enable Python & API**: In **Preferences → Plugins**, enable the API and configure Python, let KiCad finish preparing each plugin environment, then restart the PCB Editor.
3. **Launch**: Open and save your project, then launch tools from **Tools → External Plugins** (use **WayriCAD — All tools…** at the top of the menu to search the full installed list) or from the PCB Editor's top toolbar (**Preferences → PCB Editor → Plugins** controls button visibility).

![Illustrated KiCad 10 installation workflow](docs/images/install-workflow.svg)

*New to KiCad plugins? Follow the [step-by-step installation guide](docs/INSTALLATION.md). Initial dependency setup needs internet access or a prepared wheel cache; afterwards, previews and processing run locally. See [runtime setup](wayricad_runtime/RUNTIME_SETUP.md) for offline overrides.*

---

<a id="all-16-plugins"></a>
<a id="all-17-plugins"></a>

## Plugin catalogue

Every name opens that plugin's README. See the [full tool directory](docs/USER_GUIDE.md#tool-directory) for inputs, outputs, and write boundaries.

### Electrical, thermal & magnetics analysis

| Icon | Plugin | Start here |
|---|---|---|
| <img src="quick_pi_plugin/icon.png" width="56" height="56" alt="Quick PI icon"> | **[Quick PI](quick_pi_plugin/README.md)** | 2.5D DC IR-drop, copper meshes, and PDN decoupling placement (`net`, source/sink pads, V/I) |
| <img src="quick_therm_plugin/icon.png" width="56" height="56" alt="QuickTherm icon"> | **[QuickTherm](quick_therm_plugin/README.md)** | Steady-state & transient thermal screening (`saved PCB`, mapped power, materials, boundaries) |
| <img src="signal_integrity_advisor_plugin/icon.png" width="56" height="56" alt="Quick SI icon"> | **[Quick SI](signal_integrity_advisor_plugin/ReadMe.md)** | Signal delay/termination screening, return-path audit, and test-point review (`signal path`, stackup) |
| <img src="trace_impedance_plugin/icon.png" width="56" height="56" alt="Trace RLC / Impedance icon"> | **[Trace RLC / Impedance](trace_impedance_plugin/ReadMe.md)** | Connected trace/via/zone RLC and impedance estimates against an explicit reference layer |
| <img src="planar_magnetics_plugin/icon.png" width="56" height="56" alt="Planar Magnetics icon"> | **[Planar Magnetics](planar_magnetics_plugin/ReadMe.md)** | Planar PCB coils, coupled 2D axisymmetric FEM, capacitance, motor windings, and KiCad SPICE export |
| <img src="heater_designer_plugin/icon.png" width="56" height="56" alt="Heater Designer icon"> | **[Heater Designer](heater_designer_plugin/ReadMe.md)** | Zoned PCB / foil resistive heater synthesis and electrical/thermal preview |

### Layout, routing, constraints & mechanics

| Icon | Plugin | Start here |
|---|---|---|
| <img src="protocol_constraint_composer_plugin/icon.png" width="56" height="56" alt="Constraint Studio icon"> | **[Constraint Studio](protocol_constraint_composer_plugin/ReadMe.md)** | Visual custom DRC rules, clearance matrices, netclasses, and per-layer routing profiles |
| <img src="fanout_generator_plugin/icon.png" width="56" height="56" alt="Fanout Generator icon"> | **[Fanout Generator](fanout_generator_plugin/ReadMe.md)** | SMD, BGA, and LGA escape fanouts with clearance preview and grouped commits |
| <img src="via_stitching_plugin/icon.png" width="56" height="56" alt="Via Stitching icon"> | **[Via Stitching](via_stitching_plugin/ReadMe.md)** | Net-aware copper-zone via stitching with geometric clearance exclusions |
| <img src="copper_balancer_plugin/icon.png" width="56" height="56" alt="Copper Balancer icon"> | **[Copper Balancer](copper_balancer_plugin/README.md)** | Isolated copper thieving and per-tile density balancing on saved PCB copies |
| <img src="mechanical_check_plugin/icon.png" width="56" height="56" alt="Mechanical Check icon"> | **[Mechanical Check](mechanical_check_plugin/README.md)** | Mechanical clearance, height, hardware, 2D envelope screen, and STEP interference review |
| <img src="manufacturing_readiness_plugin/icon.png" width="56" height="56" alt="Manufacturing Readiness icon"> | **[Manufacturing Readiness](manufacturing_readiness_plugin/ReadMe.md)** | Fabricator capability audit and deterministic KiCad manufacturing release gating |

### BOM, documentation, libraries & offline review

| Icon | Plugin | Start here |
|---|---|---|
| <img src="bom_studio_plugin/icon.png" width="56" height="56" alt="BOM Studio icon"> | **[BOM Studio](bom_studio_plugin/README.md)** | Templates, bulk field editing, grouping, cost/mass coverage, and assembly exports |
| <img src="portable_web_export_plugin/icon.png" width="56" height="56" alt="Portable Web Export icon"> | **[Portable Web Export](portable_web_export_plugin/README.md)** | Self-contained offline HTML review bundle (Schematic, PCB, 3D with X-ray highlight, BoM tracking) |
| <img src="embed_3d_plugin/icon.png" width="56" height="56" alt="Embed3D icon"> | **[Embed3D](embed_3d_plugin/README.md)** | Project-local footprint, symbol, and embedded 3D model libraries with backup |
| <img src="extract_pins_plugin/icon.png" width="56" height="56" alt="Pin Extractor icon"> | **[Pin Extractor](extract_pins_plugin/ReadMe.md)** | Pin/net extraction, signal-flow charts, power trees, and interactive HTML reports |
| <img src="harness_workbench_plugin/icon.png" width="56" height="56" alt="Harness Workbench icon"> | **[Harness Workbench](harness_workbench_plugin/ReadMe.md)** | Multi-board connector maps, wire bundles, splices, drawings, and harness BoMs |
| <img src="bulk_label_editor_plugin/icon.png" width="56" height="56" alt="Bulk Label Editor icon"> | **[Bulk Label Editor](bulk_label_editor_plugin/ReadMe.md)** | Wildcard/regex bulk editing for labels, references, values, and PCB text |

### Development previews & beta candidates

| Icon | Plugin | Start here |
|---|---|---|
| <img src="engineering_workbench_plugin/icon.png" width="56" height="56" alt="Engineering Workbench icon"> | **[Engineering Workbench](engineering_workbench_plugin/README.md)** *(dev preview)* | Eleven read-only saved-file review engines (assembly, change guardian, zone doctor, pinout sync, etc.) |
| <img src="graph_studio_plugin/icon.png" width="56" height="56" alt="Graph Studio icon"> | **[Graph Studio](graph_studio_plugin/README.md)** *(beta candidate)* | Native pinless schematic graph symbols with editable equations and a 42-type plot catalogue (inspired by [Artemis M's KiCon Europe 2026 talk](graph_studio_plugin/CREDITS.md)) |

---

## Measured local benchmarks & workflow scope

Wall-clock timings below were measured locally on Windows 11 with KiCad 10.0.6 Python against a 78 × 44 mm 2-layer 18-part SMD board (including cold CLI startup) plus Quick PI's 8 analytical verification cases ([PI reference benchmarks](docs/PI_REFERENCE_BENCHMARKS.md)). Commercial tools are listed strictly for **workflow and modeling scope** — no unmeasured commercial runtimes are claimed.

| Critical plugin | Measured local workload | Typical setup in KiCad | Measured wall-clock time | Accuracy / evidence | Scope vs. commercial signoff tools |
|---|---|---|---:|---|---|
| **[Quick PI](quick_pi_plugin/README.md)** | 3-level board mesh (`56,238` tri) · 8 analytical cases (`--verify`) | `< 1 min` (select net & pads; reads stackup) | **`~18 s`** (board) · **`37.6 s`** (8 refs) | Linear/via/beam `R` `< 4e-13`; annulus `R` `0.1023%` | **Ansys SIwave / Cadence Sigrity**: full 3D/AC/PDN signoff (license + ODB++/IPC-2581 export); Quick PI is local 2.5D DC screening directly on `.kicad_pcb`. |
| **[Planar Magnetics](planar_magnetics_plugin/ReadMe.md)** | 36T 2L spiral + 2D coupled magnetic FEM (`40×56`) + 2D cap FEM (`36×48`) | `< 2 min` (coil params; no 3D CAD redraw) | **`0.004 s`** (analytic) · **`3.77 s`** (2D FEM) · **`0.008 s`** (cap FEM) | 2D axisymmetric FEM + SPICE subcircuit export | **Ansys Maxwell / COMSOL AC/DC**: full 3D eddy/nonlinear core signoff; Planar Magnetics gives fast 2D axisymmetric & planar synthesis inside KiCad. |
| **[Quick SI](signal_integrity_advisor_plugin/ReadMe.md)** | Endpoint path screen (`7.67 mm`, 6 segments) | `< 30 s` (select net & endpoints) | **`2.16 s`** | Per-section length, DC/AC `R`, return-path audit | **Siemens HyperLynx / Keysight ADS**: full IBIS/S-parameter/crosstalk signoff; Quick SI provides rapid pre-signoff screening on saved routes. |
| **[Trace RLC](trace_impedance_plugin/ReadMe.md)** | Closed-form microstrip cross-section (`0.20 mm` / `1.51 mm` FR-4) | `< 15 s` (reads stackup or geometry) | **`1.12 s`** (incl. CLI startup) | Ported EMerge quasi-static cross-section | **Polar Si9000 / Ansys 2D Extractor**: 2D field solvers with mask/trapezoid/roughness; Trace RLC gives zero-setup local estimates in KiCad. |
| **[Mechanical Check](mechanical_check_plugin/README.md)** | Saved-board footprint + height + KiCad STEP solid check | `< 30 s` (reads board & 3D models) | **`17.68 s`** (incl. STEP export) | Positioned STEP + height audit (HTML/JSON/CSV) | **SolidWorks / NX / Altium MCAD**: full parametric enclosure assembly; Mechanical Check runs local STEP/envelope checks without an MCAD license. |
| **[Portable Web Export](portable_web_export_plugin/README.md)** | Offline HTML + KiCad WebView 1.2.2 + 18 VRML 3D models | `< 30 s` (select sheets/3D/BoM) | **`2.70 s`** | Offline CSP HTML + SHA-256 manifest + X-ray 3D | **Altium 365 / Cadence Pulse**: cloud-hosted review requiring upload/accounts; Portable Web Export outputs a single air-gapped local HTML file. |
| **`wayricad_runtime verify`** | Native KiCad 10 DRC gate + SHA-256 provenance | `0 s` (single CLI command) | **`37.09 s`** (cold KiCad CLI) | Hash-bound native DRC JSON | **Valor NPI / commercial DFM**: fab-server DFM signoff; `wayricad_runtime` wraps native KiCad DRC with reproducible hash evidence. |

---

## Plugin previews

Application captures and rendered interface previews; click any image or title to open its guide. Machine-specific paths in screenshots are replaced with generic project locations while preserving surrounding UI and numerical results. Example values are not predictions for your board.

<table>
<tr>
<td width="50%"><h3><a href="fanout_generator_plugin/ReadMe.md">Adaptive fanout</a></h3><a href="fanout_generator_plugin/ReadMe.md"><img src="fanout_generator_plugin/help-adaptive.png" width="480" alt="Adaptive fanout native window preview"></a><p>Review pads, existing copper and proposed tracks/vias before applying.</p></td>
<td width="50%"><h3><a href="quick_pi_plugin/README.md">Quick PI</a></h3><a href="quick_pi_plugin/README.md"><img src="quick_pi_plugin/help-power-rail.png" width="480" alt="Quick PI native window preview"></a><p>Marble MGTAVCC at a hypothetical 1 A; a selected rail path, not a whole-board load.</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="signal_integrity_advisor_plugin/ReadMe.md">Quick SI</a></h3><a href="signal_integrity_advisor_plugin/ReadMe.md"><img src="signal_integrity_advisor_plugin/help-protocols.png" width="480" alt="Quick SI native window preview"></a><p>Protocol screening keeps missing models and reference coverage visible.</p></td>
<td width="50%"><h3><a href="trace_impedance_plugin/ReadMe.md">Trace RLC</a></h3><a href="trace_impedance_plugin/ReadMe.md"><img src="trace_impedance_plugin/help-ac-geometry.png" width="480" alt="Trace RLC native window preview"></a><p>Inspect the connected copper path and per-section electrical coverage.</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="bom_studio_plugin/README.md">BOM Studio</a></h3><a href="bom_studio_plugin/README.md"><img src="bom_studio_plugin/help-cost-mass.png" width="480" alt="BOM Studio native window preview"></a><p>Templates, bulk editing, conditional exports and explicit cost/mass coverage.</p></td>
<td width="50%"><h3><a href="planar_magnetics_plugin/ReadMe.md">Magnetics</a></h3><a href="planar_magnetics_plugin/ReadMe.md"><img src="planar_magnetics_plugin/help-motor-emf.png" width="480" alt="Magnetics native window preview"></a><p>Motor EMF/force, winding layouts, coupled fields and KiCad SPICE; see model limits.</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="quick_therm_plugin/README.md">QuickTherm — Unified 3D Field &amp; AirSlice</a></h3><a href="quick_therm_plugin/README.md"><img src="docs/images/unified-3d-therm-airflow.png" width="480" alt="Unified dark 3D HUD viewer with QuickTherm iso-contours, AirSlice plume, crisp edges, and feature toggles"></a><p>Shared dark HUD with iso-contours, crisp PCB rim &amp; beveled parts, AirSlice plume, Peak/Min pin probing, and instant KiCad 3D PCB switch.</p></td>
<td width="50%"><h3><a href="quick_therm_plugin/README.md">QuickTherm — 3D Transient RC Playback</a></h3><a href="quick_therm_plugin/README.md"><img src="docs/images/unified-3d-therm-transient.png" width="480" alt="Unified dark 3D transient thermal viewer with Play/Pause scrubber, sparkline curve, and glowing U1 package"></a><p>Full transient scrubbing (Play/Pause, step, speed, Loop, Lock scale) with a live peak/mean sparkline and time-evolving thermal contours.</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="quick_pi_plugin/README.md">Quick PI — Unified 3D Voltage Mesh</a></h3><a href="quick_pi_plugin/README.md"><img src="docs/images/unified-3d-pi-voltage.png" width="480" alt="Unified dark 3D Quick PI triangle mesh showing voltage drop in Viridis with crisp edge outlines"></a><p>Same unified 3D HUD for 2.5D DC voltage drop, current density, and power loss with Viridis/Inferno/Plasma/Turbo palettes and clipping.</p></td>
<td width="50%"><h3><a href="quick_therm_plugin/README.md">QuickTherm — Enclosure airflow (AirSlice)</a></h3><a href="quick_therm_plugin/README.md"><img src="docs/images/quicktherm-enclosure-airflow.png" width="480" alt="QuickTherm Enclosure 3D view with vertical AirSlice thermal plume at 52.9 °C peak"></a><p>Sealed-air thermal screen showing convection (0.362 W), radiation (0.638 W), and a vertical AirSlice plume on a 2 mm grid (52.9 °C peak).</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="quick_therm_plugin/README.md">QuickTherm — 3D thermal surface</a></h3><a href="quick_therm_plugin/README.md"><img src="docs/images/quicktherm-3d-fem-surface.png" width="480" alt="QuickTherm 3D exterior FEM temperature surface with pinned probe at 36.906 °C"></a><p>Interactive exterior FEM surface interpolation (29.35–62.14 °C) with pinned 3D probe coordinates and depth exaggeration.</p></td>
<td width="50%"><h3><a href="quick_therm_plugin/README.md">QuickTherm — Marble top &amp; bottom STEP</a></h3><a href="quick_therm_plugin/README.md"><img src="docs/images/quicktherm-marble-top.png" width="480" alt="QuickTherm Marble top-side thermal map showing U1 FPGA package at 50.6 °C"></a><p>Saved-board thermal screening on Berkeley Lab Marble with STEP bodies and package probes (<code>U1</code> ≈ 50.6 °C top, <code>U37</code> ≈ 54.5 °C bottom).</p></td>
</tr>
<tr>
<td width="50%"><h3><a href="quick_pi_plugin/README.md">Quick PI — 3D IR-drop path</a></h3><a href="quick_pi_plugin/README.md"><img src="docs/images/quickpi-3d-voltage-drop.png" width="480" alt="Quick PI 3D voltage drop across copper path and via on Marble VCCADC"></a><p>3D exterior triangle view of fixed-temperature DC voltage drop (0.99935–1 V) across a copper path and via (3× depth).</p></td>
<td width="50%"><h3><a href="portable_web_export_plugin/README.md">Portable Web Export — Offline 3D</a></h3><a href="portable_web_export_plugin/README.md"><img src="docs/images/portable-webview-3d.png" width="480" alt="Portable Web Export offline KiCad WebView 3D showing exploded PCB and GND net highlight"></a><p>Self-contained offline HTML using KiCad WebView with exploded 3D layers, net highlighting (<code>GND</code>, 324 objects), and BoM tracking.</p></td>
</tr>
<tr>
<td colspan="2"><h3><a href="planar_magnetics_plugin/ReadMe.md">Quick Magnetics — 3D coupled winding stack</a></h3><a href="planar_magnetics_plugin/ReadMe.md"><img src="docs/images/magnetics-3d-stack.png" width="960" alt="Quick Magnetics exploded 3D forward transformer winding stack with Quick PI resistance breakdown"></a><p>200 W 5:4 forward transformer stack with coupled foil losses, leakage inductance, and Quick PI per-via DC resistance diagnostics.</p></td>
</tr>
<tr>
<td colspan="2"><h3><a href="protocol_constraint_composer_plugin/ReadMe.md">Constraint Studio — visual constraint manager</a></h3><a href="protocol_constraint_composer_plugin/ReadMe.md"><img src="protocol_constraint_composer_plugin/help-workflow.png" width="960" alt="Constraint Studio visual worksheet with rule priorities, layout scope and context inspector"></a><p>Edit custom DRC rules visually, manage clearance matrices and reusable constraint sets, and stage per-layer routing profiles for reviewed export. Shipped interface rendered with a demonstration snapshot; scope colours are condition matches, not native DRC results.</p></td>
</tr>
</table>

---

## Upgrading & consolidated tools

Several earlier standalone tools have been consolidated into shared plugins to reduce menu clutter while keeping each check distinct:

- **Embed3D** combines the former *Localizer* and *Portable Assets* workflows (`embed-3d` package ID).
- **Quick PI** includes *PDN Decoupling* as a dedicated tab.
- **Quick SI** includes *Return-Path Auditor* and *Test Point Descriptor* as dedicated tabs.
- *Visual Diff* and *Design Variant Workbench* are retired (native KiCad variants replace the standalone variant tool).

Remove obsolete package entries to avoid duplicate actions; the source installer backs up retired installations without deleting project data or BOM workspaces. For source installs, preview with `python tools/install_suite.py` and apply with `--apply` ([installation paths](docs/TROUBLESHOOTING.md#installation-paths)).

---

## Automation, CLI & development

- **KiCad Jobsets**: Use `wayricad jobs` to generate repeatable DRC/ERC, BOM, PI, SI, and RLC report sequences with an HTML index and SHA-256 hash evidence ([jobset guide](wayricad_runtime/JOBSETS.md)).
- **Headless CLI**: Install the editable package (`python -m pip install -e .`) for reviewed plan/apply routing, native DRC verification, PI/SI/RLC screening, and portable exports ([CLI guide](docs/CLI_USER_GUIDE.md)).
- **Release notes**: [3.4 RC](docs/RELEASE_NOTES_3.4.0.md) · [3.3 jobsets](docs/RELEASE_NOTES_3.3.0.md) · [3.2.1 privacy](docs/RELEASE_NOTES_3.2.1.md) · [Marble smoke-test record](docs/audits/MARBLE_SUITE_SMOKE.md).

For contributing, read [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md):

```text
python -m pip install -e ".[test]"
python tools/prepare_suite.py
python tools/generate_suite_icons.py
python -m unittest discover -s tests
python build_pcm.py --output-dir .validation/candidate-pcm-3.4.0
python tools/validate_packages.py --archive-dir .validation/candidate-pcm-3.4.0
```

*Imported applications have separate test suites; native tests require their installed engines, and skipped tests are not compatibility evidence.*

---

## Acknowledgements & AI disclosure

**WayriCAD** is maintained by [Wayri](https://github.com/wayri) under the [GPL-3.0 license](LICENSE) (embedded KiCad WebView remains MPL-2.0). Development has made substantial use of AI coding assistants and large language models (LLMs), including OpenAI Codex, for implementation, debugging, tests, documentation, and research assistance. Project maintainers remain responsible for code and release decisions; validation evidence and model limitations are documented per plugin.

We thank the KiCad community, upstream open-source projects, researchers, and contributors whose work supports this suite. See [ACKNOWLEDGEMENTS.md](ACKNOWLEDGEMENTS.md) for the full AI-development disclosure and third-party credits.

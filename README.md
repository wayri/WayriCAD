# WayriCAD

[![Release](https://img.shields.io/github/v/release/wayri/WayriCAD?color=168b78)](https://github.com/wayri/WayriCAD/releases/latest)
[![Release downloads — GitHub and PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/total?label=downloads%20%28GitHub%20%2B%20PCM%29&color=168b78)](https://github.com/wayri/WayriCAD/releases)
[![CI](https://github.com/wayri/WayriCAD/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/wayri/WayriCAD/actions/workflows/ci.yml)
[![KiCad target](https://img.shields.io/badge/KiCad-10-315b7d)](docs/COMPATIBILITY.md)
[![Tools](https://img.shields.io/badge/Tools-27-168b78)](#all-27-plugins)
[![Licenses](https://img.shields.io/badge/License-GPL--3.0%20%2F%20MIT-64748b)](#acknowledgements-and-ai-disclosure)

**Open-source KiCad plugins for PCB design and simulation.** Find voltage drop and copper loss, screen signal integrity and return paths, and inspect steady-state or transient board temperatures. WayriCAD also covers trace impedance, BGA fanout, via stitching, BOMs and manufacturing review. Each plugin installs independently. KiCad 10 is the native validation target.

[Install in KiCad](#install-and-open) · [Try the interactive PCB results demo](https://wayri.github.io/assets/demos/wayricad-results.html) · [Find a plugin](#all-27-plugins) · [What’s new in 5.5.0](#whats-new-in-550) · [Download 5.5.0](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0)

| Start with | Use |
| --- | --- |
| Check trace impedance or extract parasitics from a routed PCB | [QuickRLCG getting started](trace_impedance_plugin/ReadMe.md) |
| Check voltage drop on a power rail | [Quick PI getting started](quick_pi_plugin/README.md) |
| Review a signal while routing in KiCad 10 | [Quick SI Native Live](signal_integrity_advisor_plugin/USER_GUIDE.md) |
| Inspect PCB hotspots or thermal transients | [QuickTherm getting started](quick_therm_plugin/QUICK_THERM_USER_GUIDE.md) |
| Generate a BGA or connector escape | [Fanout styles and examples](fanout_generator_plugin/ReadMe.md) |

Web quick starts for [trace impedance and RLC extraction](https://wayri.github.io/wayricad/trace-rlc/), [PCB voltage drop and power integrity](https://wayri.github.io/wayricad/quick-pi/), [signal integrity and return paths](https://wayri.github.io/wayricad/quick-si/) and [PCB thermal simulation](https://wayri.github.io/wayricad/quicktherm/).

[![WayriCAD in action: board-level power integrity, 3D thermal analysis, AESA beam steering, antenna fields, magnetic modelling and signal eye diagrams](docs/images/wayricad-showcase.png)](docs/images/wayricad-showcase.png)

<sub>Actual plugin captures and computed examples, not measured hardware. [Showcase](#showcase) · [Image sources and model limits](docs/images/SHOWCASE_SOURCES.md)</sub>

[Guides](#documentation-and-guides) · [Validation](VALIDATION.md) · [Roadmap](ROADMAP.md) · [Benchmarks](#measured-local-benchmarks) · [CLI and development](#automation-and-development) · [Release history](#release-history) · [Project website](https://wayri.github.io/wayricad/)

---

## Module maturity

WayriCAD separates usable KiCad 10 plugins from experimental/testing packages and KiCad 11 retirement candidates:

| Tier | Scope | Reference |
| --- | --- | --- |
| **Stable / usable on KiCad 10** | Core PI, SI, thermal, RLCG, fanout, BoM, silkscreen, mechanical check, and layout helpers (`Quick PI`, `QuickTherm`, `QuickRLCG`, `Quick SI`, `Fanout Generator`, `Portable Web Export`, etc.) | [All 27 plugins](#all-27-plugins) · [Compatibility](docs/COMPATIBILITY.md) |
| **Active on KiCad 10 · planned retirement for KiCad 11** | 8 plugins overlapping upcoming native KiCad 11 features (`Via Stitching`, `Trace Refiner`, `Copper Balancer`, `Project Fusion`, `Variant Manager`, `Embed3D`, `Bulk Label Editor`, `Constraint Studio`) | [ROADMAP.md](ROADMAP.md) |
| **Experimental / testing** | `Quick EMerge` (beta, opt-in external EMerge runtime), `WayriCAD Review`, `WayriCAD Assistant` | [ROADMAP.md](ROADMAP.md) |

## Architecture & validation

- **Analytical verification:** Run `python -m quick_pi_plugin.cli --verify` locally to check DC resistance, current conservation, energy balance, and annulus mesh convergence against closed-form solutions — see [VALIDATION.md](VALIDATION.md) for recorded `v5.5.0` results.
- **Methods & audits:** Formulation boundaries, solver references, and dated validation records live in [docs/METHODS_AND_RESEARCH.md](docs/METHODS_AND_RESEARCH.md), [docs/PI_REFERENCE_BENCHMARKS.md](docs/PI_REFERENCE_BENCHMARKS.md), [VALIDATION.md](VALIDATION.md), and `docs/audits/`.
- **Continuous integration:** Automated checks run on `develop` via [GitHub Actions](https://github.com/wayri/WayriCAD/actions/workflows/ci.yml); interactive browser result previews are hosted at [wayri.github.io/assets/demos/wayricad-results.html](https://wayri.github.io/assets/demos/wayricad-results.html).

---

<a id="install-and-open"></a>

## Install in KiCad (PCM)

1. Open **KiCad Manager → Plugin and Content Manager → Repository → Manage…** and add:

   ```text
   https://raw.githubusercontent.com/wayri/WayriCAD/develop/pcm/repo.json
   ```

2. Select **WayriCAD Plugin Repository**, install the plugins you want, open **Pending**, and click **Apply Pending Changes**.
3. For IPC plugins, enable **Enable KiCad API** and configure Python under **Preferences → Plugins**; allow first-time dependency setup to finish.
4. Restart **PCB Editor**, open and save your project, and launch from **Tools → External Plugins** or the toolbar.

**Updating?** Refresh the repository in PCM, apply pending updates, and restart PCB Editor.
**Offline / manual install:** Download individual ZIPs from [Release 5.5.0](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) and use **Install from File** without unpacking.
**Native-loader plugins** (no IPC API required): Project Fusion, Variant Manager, Silkscreen Label Placer, Trace Refiner, Quick Place, and Layer Counter.

[Installation & offline guide](docs/INSTALLATION.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Release 5.5.0 notes](docs/RELEASE_NOTES_5.5.0.md)

---

<a id="whats-new-in-550"></a>

## What’s new in 5.5.0

**QuickTherm** compares enclosed air and vacuum cooling on a saved board. Inspect package temperatures, try chassis contact locations and export [a local 3D study](quick_therm_plugin/README.md#enclosure-cooling).

**Quick Magnetics** adds pulse transformers, coreless links, stitched via banks and solder heating. Explore [air and vacuum cooling](planar_magnetics_plugin/advanced/ReadMe.md) on preset 20. These models use equivalent copper and nominal packages.

- If PCM reports **Download is too large**, [download the offline suite](https://github.com/wayri/WayriCAD/releases/download/v5.5.0/WayriCAD-offline-5.5.0.zip). Extract it and follow README.txt. The installer verifies every archive before updating plugins and retains backups.
- Release checks now enforce KiCad’s repository, index and icon download limits. [Diagnose a repository error](docs/RELEASE_NOTES_5.3.2.md).

### Also available

- [Offline help](docs/HELP_INDEX.md) now includes first tasks, troubleshooting, searchable topics and updated illustrations for the suite.
- [Compare saved PI, SI and thermal results](docs/COMPARE_SAVED_RUNS.md) in the viewer or CLI. Inspect PDN target violations, rank signal lanes, and catch transient junction limit violations.
- QuickRLCG highlights the section and layer with the largest impedance deviation and shows how much of each route was assessed.
- [Quick EMerge reverse refinement](quick_emerge_plugin/README.md#reverse-refinement) tunes geometry and checks coarser meshes against the original sampled response.
- Review and Portable Web Export include updated KiCad WebView assets.

[Download WayriCAD 5.5.0](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) · [Release notes](docs/RELEASE_NOTES_5.5.0.md)

<a id="whats-new-in-512"></a>

## What’s new in 5.2.0

- Larger board and results viewports across 11 plugins, with focus controls and improved 3D framing.
- QuickTherm 3D STEP bodies, thermal contact modeling for leads and solder balls, and precise board and part probes.
- Constraint-aware Quick SI and QuickRLCG studies, and a local project MCP server.

[Download WayriCAD 5.2.0](https://github.com/wayri/WayriCAD/releases/tag/v5.2.0) · [Release notes](docs/RELEASE_NOTES_5.2.0.md) · [Screenshot sources](docs/images/SHOWCASE_SOURCES.md#520-release-captures)

### QuickTherm interactive 3D on Marble

Inspect the board from either side and probe board and component temperatures. The top-side view shows the FPGA STEP body and its simulated package temperature. The bottom-side view shows the U37 regulator probe. This steady-state example uses 7.93 W of assigned dissipation at 25 °C ambient.

<a href="docs/images/wayricad-5.2.0-marble-quicktherm-3d.png"><img src="docs/images/wayricad-5.2.0-marble-quicktherm-3d.png" alt="QuickTherm interactive 3D top view of Marble with the U1 FPGA STEP body, a 50.6 °C package probe, and the temperature scale" width="1452"></a>

[Open the bottom-side capture](docs/images/wayricad-5.2.0-marble-quicktherm-3d-bottom.png) · [QuickTherm user guide](quick_therm_plugin/QUICK_THERM_USER_GUIDE.md)

### Larger layout viewports

**Fanout Generator.** Focus view expands the board preview and keeps Fit, zoom and pan available. Candidate details and rejected items stay accessible below the preview.

<a href="docs/images/wayricad-5.2.0-fanout-focus.png"><img src="docs/images/wayricad-5.2.0-fanout-focus.png" alt="Fanout Generator Focus view with the board preview expanded above the collapsed candidate details" width="1008"></a>

**Mechanical Check.** The expanded 2D board view keeps the findings and measurements accessible next to the drawing.

<a href="docs/images/wayricad-5.2.0-mechanical-2d.png"><img src="docs/images/wayricad-5.2.0-mechanical-2d.png" alt="Mechanical Check with an expanded 2D board view, a measured gap, and the findings panel" width="1184"></a>

## 5.1.2 showcase

**Portable Web Export** and **Review** use KiCad WebView 2.0.3 in the development checkout. Use the schematic tree and
**Find a sheet** to navigate a bundled project. PCB cross-selection can follow
the saved occurrence into a reused schematic sheet. [Portable Web Export guide](portable_web_export_plugin/README.md)

[![KiCad WebView 1.2.6 showing the Encoder schematic, sheet tree, and Find a sheet field](docs/images/wayricad-5.1.2-webview-schematic.png)](docs/images/wayricad-5.1.2-webview-schematic.png)

**Pin Extractor** builds interface diagrams for selected components. Each
colored link represents a shared exact net between selected pins. Export and
filter the map in offline HTML. [Pin-to-pin interface diagram guide](extract_pins_plugin/ReadMe.md#pin-to-pin-interface-diagram)

[![Pin Extractor interface map showing exact shared nets between U1, BT1, and timing capacitors](docs/images/wayricad-5.1.2-pin-to-pin.png)](docs/images/wayricad-5.1.2-pin-to-pin.png)

Both captures use the public KERO Encoder project. [Screenshot sources](docs/images/SHOWCASE_SOURCES.md#512-release-captures) · [Layer-routing guide](docs/guides/WAYRICAD_LAYER_CHANGE_GUIDE.html) · [5.1.2 downloads](https://github.com/wayri/WayriCAD/releases/tag/v5.1.2)

---

<a id="all-27-plugins"></a>

## All 27 plugins

Click any plugin for its user guide, setup steps, CLI usage, and model limits. **Quick EMerge** (beta), **WayriCAD Review**, and **WayriCAD Assistant** are marked testing packages in PCM.

| Plugin | Category | What it does | 5.5.0 PCM |
|---|---|---|---|
| <img src="quick_pi_plugin/icon.png" width="24" height="24" alt="Quick PI icon"> [Quick PI](quick_pi_plugin/README.md) | Analysis | DC voltage drop, current density, Joule heating, shared returns, power trees, and AC/SMPS copper losses. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-quick-pi-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="quick_therm_plugin/icon.png" width="24" height="24" alt="QuickTherm icon"> [QuickTherm](quick_therm_plugin/README.md) | Analysis | Steady-state and transient board/component temperatures, 3D views, and thermal playback reports. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-quick-therm-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="signal_integrity_advisor_plugin/icon.png" width="24" height="24" alt="Quick SI icon"> [Quick SI](signal_integrity_advisor_plugin/ReadMe.md) | Analysis | Signal delay, reflections, return-path screening, local crosstalk, pair timing, and IBIS export. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-signal-integrity-advisor-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="trace_impedance_plugin/icon.png" width="24" height="24" alt="QuickRLCG icon"> [QuickRLCG](trace_impedance_plugin/ReadMe.md) | Analysis | Route, all-net, and bundle R/L/C/Z0 extraction with reference-plane evidence and cross-section calculators. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-trace-impedance-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="quick_emerge_plugin/icon.png" width="24" height="24" alt="Quick EMerge beta icon"> [Quick EMerge (beta)](quick_emerge_plugin/README.md) | Analysis | Exploratory antenna templates, phased arrays, and bounded saved-PCB electromagnetic studies (testing). | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-quick-emerge-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="planar_magnetics_plugin/icon.png" width="24" height="24" alt="Quick Magnetics icon"> [Quick Magnetics](planar_magnetics_plugin/ReadMe.md) | Analysis | PCB spiral/planar coil synthesis, 2D axisymmetric coupled FEM, SPICE subcircuits, and actuator screening. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-planar-magnetics-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="heater_designer_plugin/icon.png" width="24" height="24" alt="Heater Designer icon"> [Heater Designer](heater_designer_plugin/ReadMe.md) | Analysis | Design and preview PCB or flex/foil resistive heating patterns with resistance and power estimates. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-heater-designer-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="fanout_generator_plugin/icon.png" width="24" height="24" alt="Fanout Generator icon"> [Fanout Generator](fanout_generator_plugin/ReadMe.md) | Layout | Preview and place BGA, perimeter, and connector escape tracks and vias with live style thumbnails. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-fanout-generator-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="via_stitching_plugin/icon.png" width="24" height="24" alt="Via Stitching icon"> [Via Stitching](via_stitching_plugin/ReadMe.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Layout | Add reviewed net-connected stitching and guard-via fences with clearance and rejection previews. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-via-stitching-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="trace_refiner_plugin/icon.png" width="24" height="24" alt="Trace Refiner icon"> [Trace Refiner](trace_refiner_plugin/README.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Layout | Clean routing jogs and center pad/via track endpoints with before/after DRC-gated Apply. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-trace-refiner-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="component_arranger_plugin/icon.png" width="24" height="24" alt="Quick Place icon"> [Quick Place](component_arranger_plugin/README.md) | Layout | Courtyard-aware anchored group placement and capacitor ordering gated by native validation. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-component-arranger-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="copper_balancer_plugin/icon.png" width="24" height="24" alt="Copper Balancer icon"> [Copper Balancer](copper_balancer_plugin/README.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Layout | Add isolated copper thieving patterns for more uniform copper density across layers. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-copper-balancer-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="silkscreen_label_plugin/icon.png" width="24" height="24" alt="Silkscreen Label Placer icon"> [Silkscreen Label Placer](silkscreen_label_plugin/README.md) | Layout | Arrange readable reference designators with bounded sizing, footprint-axis alignment, and formatting rules. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-silkscreen-label-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="layer_counter_plugin/icon.png" width="24" height="24" alt="Layer Counter icon"> [Layer Counter](layer_counter_plugin/README.md) | Layout | Place movable copper L1/L2… layer markers with zone keepouts and 24 core/mirrored styles. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-layer-counter-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="manufacturing_readiness_plugin/icon.png" width="24" height="24" alt="Manufacturing Readiness icon"> [Manufacturing Readiness / DFM](manufacturing_readiness_plugin/ReadMe.md) | Verification | Vendor process checklists (24 processes / 28 suppliers), visual DFM/DFA findings, and release gates. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-manufacturing-readiness-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="mechanical_check_plugin/icon.png" width="24" height="24" alt="Mechanical Check icon"> [Mechanical Check](mechanical_check_plugin/README.md) | Verification | Inspect 3D STEP collisions, height envelopes, clearances, and board assemblies. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-mechanical-check-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="protocol_constraint_composer_plugin/icon.png" width="24" height="24" alt="Constraint Studio icon"> [Constraint Studio](protocol_constraint_composer_plugin/ReadMe.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Verification | Protocol rule presets, clearance matrices, scoped layer profiles, and reviewed rule export. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-protocol-constraint-composer-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="bom_studio_plugin/icon.png" width="24" height="24" alt="Analytics Studio icon"> [Analytics Studio](bom_studio_plugin/README.md) | BOM & Export | BOM editing, purchasing exports, and board/copper/component cost, mass, and power analytics. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-bom-studio-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="portable_web_export_plugin/icon.png" width="24" height="24" alt="Portable Web Export icon"> [Portable Web Export](portable_web_export_plugin/README.md) | BOM & Export | Export schematic, PCB, BoM, and 3D views into a single self-contained offline HTML review with local Quick result viewing in the development checkout. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-portable-web-export-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="embed_3d_plugin/icon.png" width="24" height="24" alt="Embed3D icon"> [Embed3D](embed_3d_plugin/README.md) [*Under consideration*](#kicad-11-native-feature-overlap) | BOM & Export | Collect and localize project symbol/footprint libraries and 3D models for portable archives. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-embed-3d-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="extract_pins_plugin/icon.png" width="24" height="24" alt="Pin Extractor icon"> [Pin Extractor](extract_pins_plugin/ReadMe.md) | BOM & Export | Export pin tables, exact-net pin-to-pin interface maps, mating connector diagrams, physical pin grids, and CSV-to-schematic labels. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-extract-pins-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="harness_workbench_plugin/icon.png" width="24" height="24" alt="Harness Workbench icon"> [Harness Workbench](harness_workbench_plugin/ReadMe.md) | BOM & Export | Map connectors, cables, bundles, and wire/harness documentation from KiCad projects. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-harness-workbench-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="review_comments_plugin/icon.png" width="24" height="24" alt="WayriCAD Review icon"> [WayriCAD Review](review_comments_plugin/README.md) | Workflow | Revision-bound comments on PCB, schematic, and 3D views synced with GitHub/GitLab (testing). | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-review-comments-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="suite_assistant_plugin/icon.png" width="24" height="24" alt="WayriCAD Assistant icon"> [WayriCAD Assistant](suite_assistant_plugin/README.md) | Workflow | Local circuit-aware assistant for reviewed tool runs, checks, and result explanations (testing). | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-suite-assistant-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="project_fusion_plugin/icon.png" width="24" height="24" alt="Project Fusion icon"> [Project Fusion](project_fusion_plugin/README.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Workflow | Combine KiCad projects or reusable circuit blocks and review linked updates. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-project-fusion-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="variant_manager_plugin/icon.png" width="24" height="24" alt="Variant Manager icon"> [Variant Manager](variant_manager_plugin/README.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Workflow | Compare, edit, merge, and recover assembly variants across schematics and BOMs. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-variant-manager-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |
| <img src="bulk_label_editor_plugin/icon.png" width="24" height="24" alt="Bulk Label Editor icon"> [Bulk Label Editor](bulk_label_editor_plugin/ReadMe.md) [*Under consideration*](#kicad-11-native-feature-overlap) | Workflow | Browse/search PCB nets and review bulk reference, field, and PCB-text edits. | [![5.5.0 PCM](https://img.shields.io/github/downloads/wayri/WayriCAD/v5.5.0/WayriCAD-bulk-label-editor-5.5.0-PCM.zip?label=downloads&color=168b78)](https://github.com/wayri/WayriCAD/releases/tag/v5.5.0) |

### KiCad 11 native feature overlap

Plugins marked **Under consideration** are candidates for reduced maintenance or eventual deprecation because KiCad 11 includes overlapping workflows. These are proposed maintenance changes. The marked plugins remain supported at their documented scope. Before reducing maintenance or deprecating a plugin, we require verified coverage of its complete supported workflow on a released KiCad 11 build, including automation and migration. All eight reviews remain open. [Full workflow parity checklist](docs/KICAD11_FEATURE_PARITY.md)

| WayriCAD tool | Native workflow in KiCad 11 | What to check before changing maintenance |
| --- | --- | --- |
| [Via Stitching](via_stitching_plugin/ReadMe.md) | Zone-based via stitching and guard-via generation | Review the plug-in's candidate previews and clearance workflow before switching existing projects. |
| [Copper Balancer](copper_balancer_plugin/README.md) | Copper thieving zones | Compare the required fill patterns and density workflow. |
| [Variant Manager](variant_manager_plugin/README.md) | Design variants and variant-aware BOM export, introduced in KiCad 10 | The plug-in also provides variant comparison, merging and recovery. |
| [Trace Refiner](trace_refiner_plugin/README.md) | Track and via cleanup, including combining collinear segments | Jog refinement and previewed pad/via recentering have separate workflows. |
| [Constraint Studio](protocol_constraint_composer_plugin/ReadMe.md) | The visual Design Rule Editor from KiCad 10, plus net chains in KiCad 11 | Protocol presets, clearance matrices and reviewed bulk rule generation remain useful. |
| [Embed3D](embed_3d_plugin/README.md) | Collect and embed 3D models from the PCB Editor | Selective unbundling, relinking and project-copy upgrades remain useful. |
| [Project Fusion](project_fusion_plugin/README.md) | PCB design blocks from KiCad 10 and schematic/PCB diff and merge in KiCad 11 | Full-project composition and linked updates have separate workflows. |
| [Bulk Label Editor](bulk_label_editor_plugin/ReadMe.md) | Bulk symbol-field editing and native PCB text/graphics editing | The plug-in also offers PCB net search and reviewed batch replacements. |

KiCad 11's microvia stacks support manual BGA routing. Fanout Generator's automatic escape generation is a separate workflow.

[KiCad 11 development update](https://www.kicad.org/blog/2026/12/2026-End-of-Year-Fund-Drive-The-Year-Our-Contributors-Doubled/) · [PCB Editor manual](https://docs.kicad.org/master/en/pcbnew/pcbnew.html) · [Schematic Editor manual](https://docs.kicad.org/master/en/eeschema/eeschema.html) · [WayriCAD compatibility](docs/COMPATIBILITY.md)

---

## Measured local benchmarks

Measured locally on Windows 11 with KiCad 10.0.6 Python against a 78 × 44 mm 2-layer 18-part SMD board (including cold CLI startup) plus Quick PI's 8 analytical verification cases ([PI reference benchmarks](docs/PI_REFERENCE_BENCHMARKS.md)). Commercial tools are listed strictly for **workflow and modeling scope** — no unmeasured commercial runtimes are claimed.

| Plugin / command | Measured local workload | Typical KiCad setup | Measured wall-clock | Accuracy / evidence | Scope vs. commercial signoff tools |
|---|---|---|---:|---|---|
| **[Quick PI](quick_pi_plugin/README.md)** | 3-level board mesh (`56,238` tri) · 8 analytical refs (`--verify`) | `< 1 min` | **`~18 s`** (board) · **`37.6 s`** (8 refs) | Linear/via/beam `R` `< 4e-13`; annulus `R` `0.1023%` | **Ansys SIwave / Cadence Sigrity**: full 3D/AC/PDN signoff; Quick PI runs local 2.5D DC screening on `.kicad_pcb`. |
| **[Quick Magnetics](planar_magnetics_plugin/ReadMe.md)** | 36T 2L spiral + 2D coupled FEM (`40×56`) + 2D cap FEM (`36×48`) | `< 2 min` | **`0.004 s`** (analytic) · **`3.77 s`** (FEM) · **`0.008 s`** (cap) | 2D axisymmetric FEM + SPICE subcircuit | **Ansys Maxwell / COMSOL AC/DC**: full 3D eddy/nonlinear core signoff; Quick Magnetics gives fast 2D axisymmetric synthesis in KiCad. |
| **[Quick SI](signal_integrity_advisor_plugin/ReadMe.md)** | Endpoint path screen (`7.67 mm`, 6 segments) | `< 30 s` | **`2.16 s`** | Per-section length, DC/AC `R`, return-path audit | **Siemens HyperLynx / Keysight ADS**: full IBIS/S-parameter/crosstalk signoff; Quick SI provides rapid pre-signoff screening. |
| **[QuickRLCG](trace_impedance_plugin/ReadMe.md)** | Closed-form microstrip cross-section (`0.20 mm` / `1.51 mm` FR-4) | `< 15 s` | **`1.12 s`** | Ported EMerge quasi-static cross-section | **Polar Si9000 / Ansys 2D Extractor**: 2D field solvers with mask/trapezoid/roughness; QuickRLCG gives zero-setup local estimates. |
| **[Mechanical Check](mechanical_check_plugin/README.md)** | Saved-board footprint + height + KiCad STEP solid check | `< 30 s` | **`17.68 s`** (incl. STEP) | Positioned STEP + height audit (HTML/JSON/CSV) | **SolidWorks / NX / Altium MCAD**: full parametric enclosure assembly; Mechanical Check runs local STEP/envelope checks. |
| **[Portable Web Export](portable_web_export_plugin/README.md)** | Offline HTML + KiCad WebView 1.2.2 + 18 VRML 3D models | `< 30 s` | **`2.70 s`** | Offline CSP HTML + SHA-256 manifest + X-ray 3D | **Altium 365 / Cadence Pulse**: cloud-hosted review requiring upload; Portable Web Export outputs one air-gapped HTML file. |
| **`wayricad_runtime verify`** | Native KiCad 10 DRC gate + SHA-256 provenance | `0 s` | **`37.09 s`** (cold CLI) | Hash-bound native DRC JSON | **Valor NPI / commercial DFM**: fab-server DFM signoff; `wayricad_runtime` wraps native KiCad DRC with reproducible hashes. |

---

<a id="showcase"></a>

## Showcase

Click any preview for full resolution. See each plugin's README or the [searchable website](https://wayri.github.io/wayricad/) for full galleries and capture assumptions.

| [Quick PI](quick_pi_plugin/README.md) — copper drop & loss | [QuickTherm](quick_therm_plugin/README.md) — 3D temperature view |
|---|---|
| <a href="quick_pi_plugin/help-workspace-polish-4.0.1.png"><img src="quick_pi_plugin/help-workspace-polish-4.0.1.png" width="460" alt="Quick PI setup guidance, copper viewport and loss table"></a> | <a href="quick_therm_plugin/examples/quicktherm-3d-3.6.38.png"><img src="quick_therm_plugin/examples/quicktherm-3d-3.6.38.png" width="460" alt="QuickTherm native 3D temperature surface on the thermal demonstration board"></a> |
| **[Quick SI](signal_integrity_advisor_plugin/ReadMe.md) — board-derived RLC eye** | **[Portable Web Export](portable_web_export_plugin/README.md) — offline review HTML** |
| <a href="signal_integrity_advisor_plugin/help-result-feedback.png"><img src="signal_integrity_advisor_plugin/help-result-feedback.png" width="460" alt="Quick SI header and eye tab identifying a board-derived RLC channel"></a> | <a href="portable_web_export_plugin/help-page-preview.png"><img src="portable_web_export_plugin/help-page-preview.png" width="460" alt="Portable Web Export offline review page with linked views and traceability"></a> |

---

## Documentation and guides

Save your PCB, refill zones, and save Board Setup before running analysis. Unknown results mean an input or model is missing — never a silent pass.

| Topic | Guide |
|---|---|
| Complete walkthrough & setup | [Full User Guide](docs/USER_GUIDE.md) · [Offline Help Index](docs/HELP_INDEX.md) |
| Step-by-step solver guides | [Quick PI](quick_pi_plugin/USER_GUIDE.md) · [Quick SI](signal_integrity_advisor_plugin/USER_GUIDE.md) · [QuickTherm](quick_therm_plugin/QUICK_THERM_USER_GUIDE.md) · [Quick EMerge](quick_emerge_plugin/README.md) · [DFM/DFA Studio](manufacturing_readiness_plugin/DFM_DFA.md) |
| Real-board worked examples | [Olimex / Marble public board gallery](docs/examples/public-boards/README.md) · [Marble & White Rabbit prep](docs/QUICK_TOOL_EXAMPLE_BOARDS.md) |
| Methods, validation & limits | [Methods & Research](docs/METHODS_AND_RESEARCH.md) · [PI Benchmarks](docs/PI_REFERENCE_BENCHMARKS.md) · [Saved-Board Analysis](docs/SAVED_BOARD_ANALYSIS.md) |
| Project results & 3D export | [Project Results & JSON Formats](docs/PROJECT_RESULTS.md) · [Blender Scene Export](wayricad_runtime/BLENDER.md) |
| Compatibility & troubleshooting | [Compatibility Matrix](docs/COMPATIBILITY.md) · [System Requirements](docs/SYSTEM_REQUIREMENTS.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [UI Accessibility](docs/UI_ACCESSIBILITY.md) |

<a id="upgrade-safely"></a>

**Upgrading from earlier suites:** Remove retired standalone packages to avoid duplicate actions — PDN Decoupling is in Quick PI, Return-Path Auditor and Test Point Descriptor are in Quick SI, BOM Studio is now Analytics Studio, and Embed3D combines Localizer and Portable Assets.

---

<a id="automation-and-development"></a>

## Automation and development

All 27 tools expose headless CLI workflows via `wayricad`:

```bash
wayricad tools list
wayricad tools doctor
wayricad tools run TOOL -- --help
wayricad jobs presets
```

[CLI User Guide](docs/CLI_USER_GUIDE.md) · [All-Tools CLI Catalogue](docs/TOOL_CLI_CATALOGUE.md) · [KiCad Jobsets](wayricad_runtime/JOBSETS.md) · [Runtime Setup](wayricad_runtime/RUNTIME_SETUP.md) · [WayriCAD skill package](skills/wayricad/SKILL.md) · [Local project MCP](wayricad_runtime/MCP.md)

To use the skill with a skill-aware assistant, copy the complete `skills/wayricad` directory into its configured skills folder. The skill covers tool selection, thermal study setup, and reproducible board probes.

**Local development & validation** ([CONTRIBUTING.md](CONTRIBUTING.md) · [AGENTS.md](AGENTS.md)):

```bash
python -m pip install -e ".[test]"
python -m pytest tests -q
python build_pcm.py --output-dir .validation/candidate-pcm
python tools/validate_packages.py --archive-dir .validation/candidate-pcm
python tools/validate_docs.py --source-only
```

---

## Release history

- **[5.5.0](docs/RELEASE_NOTES_5.5.0.md)** — Standalone plugin runtime fixes.
- **[5.3.2](docs/RELEASE_NOTES_5.3.2.md)** — Offline installer and PCM feed checks.
- **[5.3.1](docs/RELEASE_NOTES_5.3.1.md)** — Offline guides and current screenshots for all 27 plugins.
- **[5.3.0](docs/RELEASE_NOTES_5.3.0.md)** — Saved-run comparisons, routing diagnostics and reverse refinement.
- **[5.2.1](docs/RELEASE_NOTES_5.2.1.md)** — Coupled QuickTherm 3D meshes, cross sections, and via analysis.
- **[5.2.0](docs/RELEASE_NOTES_5.2.0.md)** — Larger viewports, STEP package heating, constraint-aware analysis, and project MCP.
- **[5.1.2](docs/RELEASE_NOTES_5.1.2.md)** — Portable Web Export bundles KiCad WebView 1.2.6. Pin Extractor adds exact-net interface maps, and Constraint Studio adds an illustrated layer-routing guide.
- **[5.1.1](docs/RELEASE_NOTES_5.1.1.md)** — Quick SI adds Native Live refresh for unsaved PCB edits and a saved-board lossy channel workflow.
- **[5.0.1](docs/RELEASE_NOTES_5.0.1.md)** — Guided Quick PI rail batches, grouped loads, pinned probes, background analysis yielding to PCB Editor, and local Assistant multi-net/transient setup.
- **[4.9.0](docs/RELEASE_NOTES_4.9.0.md)** — Quick PI scoped board viewport, independent front/back silkscreen and field controls, fixed comparison scales, and pinned probes.
- **[4.8.8](docs/RELEASE_NOTES_4.8.8.md)** — QuickTherm automatic board model and mesh selection while preserving user edits.

<details>
<summary>Earlier releases (4.8.7 – 4.6.0 & full GitHub archive)</summary>

- **[4.8.7](docs/RELEASE_NOTES_4.8.7.md)** — Shared audited WebView pin across Review and Portable Web Export, occurrence-aware hierarchy, and improved 3D inspection.
- **[4.8.6](docs/RELEASE_NOTES_4.8.6.md)** — One-click QuickTherm source discovery, sparse thermal solves, and verified Windows CalculiX provisioning.
- **[4.8.5](docs/RELEASE_NOTES_4.8.5.md)** — PCB-driven PI/SI selection, sequential power-path diagram, explicit MQS two-port impedance, and quasi-TEM planar PDN cavity.
- **[4.8.4](docs/RELEASE_NOTES_4.8.4.md)** — Staged-export source-hash revalidation in Portable Web Export.
- **[4.8.3](docs/RELEASE_NOTES_4.8.3.md)** — Shared steady 3D Joule/Seebeck/Peltier studies, heater flex materials, magnetics thermal feedback, and CAM short/open comparison.
- **[4.8.2](docs/RELEASE_NOTES_4.8.2.md)** — DFM/DFA 24-process / 28-supplier library, custom profiles, and headless vendor audits.
- **[4.8.1](docs/RELEASE_NOTES_4.8.1.md)** — Coupled FEM phased arrays (up to 16 ports) and simultaneous 2D/3D radiation views in Quick EMerge.
- **[4.8.0](docs/RELEASE_NOTES_4.8.0.md)** — RLC protocol discovery, simpler QuickTherm setup, EMerge 3.0.4 adapter, and searchable website.
- **[4.7.0](docs/RELEASE_NOTES_4.7.0.md)** — Quick EMerge research antenna benchmarks and reproduction walkthroughs.
- **[4.6.0](docs/RELEASE_NOTES_4.6.0.md)** — Portable Web Export joins the suite as the 27th independently installable package.

See all older releases on [GitHub Releases](https://github.com/wayri/WayriCAD/releases).

</details>

---

<a id="acknowledgements-and-ai-disclosure"></a>

## Acknowledgements and AI disclosure

WayriCAD uses AI assistance for development, research, and documentation; maintainers remain responsible for validation and releases.

| Project information | Reference |
|---|---|
| Maintainer | [Wayri (Yawar)](https://github.com/wayri) |
| WayriCAD license | [GPL-3.0](LICENSE) |
| Project Fusion & Variant Manager | MIT licensed (see each package's license) |
| Credits & AI assistance | [Acknowledgements](ACKNOWLEDGEMENTS.md) |

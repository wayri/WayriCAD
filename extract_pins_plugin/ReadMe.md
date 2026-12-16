# WayriCAD Extract Pins Plugin

<img src="resources/icon-96.png" width="96" height="96" alt="WayriCAD Extract Pins icon">

| Start here | Link |
|---|---|
| Download and install | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation guide](../docs/INSTALLATION.md) |
| First use | [Getting started](#usage) |
| Help | [Offline help](help.html) · [Compatibility](../docs/COMPATIBILITY.md) |
| Connector mating and labels | [Workflow and CLI guide](CONNECTOR_TOOLS.md) · [Offline version](CONNECTOR_TOOLS.html) |
| Command line | `wayricad tools run extract-pins -- --help` |

CLI scope: Pin extraction, inspection, diagrams and reports. The unified command requires the [suite CLI installation](../docs/TOOL_CLI_CATALOGUE.md); installing this PCM plugin alone does not install the complete CLI suite.

## Capabilities

- Extracts component, pin, and net data with reference, value, and connector-type filters.
- Exports reviewed data to CSV, Markdown, JSON, and self-contained SVG diagrams.
- Traces signal flow, endpoint paths, controller-to-connector maps, and IC signal charts.
- Builds power trees and programming/bring-up packages with editable classification rules.
- Links pin documents across projects and produces tracker tables and harness-style diagrams.
- Provides GUI and command-line workflows for board analysis and automation.
- Shows a live selection basket and reference wildcards (for example `J*`), then previews exact pin rows and common nets before export.
- Produces a self-contained, interactive HTML report for selected components and connectors. Net clicks cross-highlight matching pin rows; pin 1 and available board bounding-box dimensions are marked.
- Renders IC charts, block diagrams, and power trees in a native SVG viewer, so these previews do not depend on Edge WebView2.
- Draws connector-to-IC, GPIO, and protocol pin-to-pin interface maps with a native preview and searchable, interactive offline HTML export.
- Reviews mating-connector pin pairs with explicit top/bottom, rotation, reflection and position settings, then prepares matching label sets with editable naming modifiers.
- Converts a pasted name column or pin/name CSV into selectable native global, local or hierarchical schematic labels.
- Exports physical multirow/multicolumn pin tables from numbered pad positions, retaining empty positions and actual pin identities.

## Limitations

- PCB nets do not inherently encode signal direction, so endpoint traces do not claim an unverified source.
- Controller maps cross components only through exact approved pin pairs; capacitors are excluded from safe defaults.
- Active-device paths require explicit rules and enablement, remain conditional, and do not infer device state or electrical direction.
- Full native hierarchical sheet coverage comes from a KiCad XML netlist; PCB-only coverage depends on saved fields.
- Generated tables and diagrams do not replace ERC, DRC, or engineering review of ambiguous cross-board links.
- The embedded connector table is a native HTML summary; use **Export Preview → Interactive HTML** for searchable, cross-highlighting pin rows.
- Connector mating is a planar contact correspondence review, not a datasheet compatibility or 3D mechanical-fit certification. Copying labels does not apply pin assignments to the board or schematic.

## Overview

A comprehensive KiCAD plugin for extracting component/pin data and analyzing signal flow. Features both GUI and CLI interfaces.

[![Latest release](https://img.shields.io/github/v/release/wayri/WayriCAD)](https://github.com/wayri/WayriCAD/releases/latest)
[![KiCad 10 validated](https://img.shields.io/badge/KiCad-10_validated-green)](../docs/COMPATIBILITY.md)
![License](https://img.shields.io/badge/License-GPL--3.0-orange)

![Native Extract Pins selection and preview workspace](help-workflow.png)

Interface overview before selecting footprints. Choose components, refresh the
preview, review pin/net rows, then export. An empty preview does not mean the board
has no pins. The installed [offline guide](help.html) covers the selection,
connector mapping, diagrams and bring-up workflows.

On **Extract Pins**, leave **Follow PCB selection** on to add footprints as you
select them in PCB Editor, or enter comma-separated reference patterns such as
`J*,P1`. Choose whether to use the selection, patterns, or their union, then
click **Preview Extraction**. **View connector tables** opens the embedded
pin-order view and a table of nets shared by two or more extracted components.
**Export Preview → Interactive HTML** saves the same view as a portable offline
file. Its row diagram describes pin order, not physical pad pitch; dimensions
are shown only when KiCad supplies the footprint's board bounding box. Changing
the scope or filters invalidates the previous export until it is previewed again.

An open pin preview follows unsaved edits to its reviewed footprints. It checks
up to 24 footprints per interval and refreshes the pin table when their data
changes. A saved board, project or rules change refreshes the full preview scope.
Use **Preview Extraction** to include new unsaved footprints matching a reference
pattern immediately. The selection basket follows footprint UUIDs across edits.

PCB selection is supported in the PCB Editor. An isolated KiCad 10.0.6 Schematic
Editor opened the test schematic with IPC enabled and exposed no schematic IPC
endpoint. Pin Extractor reads saved schematic connectivity for project analysis.

## Features

### Data Extraction
- Extract pin and net information from any component
- Filter by reference pattern (`J*`, `U*`, etc.), value, or connector type
- Export to clean **CSV**, **Markdown**, or **JSON** formats
- Support for custom `connector-type` properties
- Preserve native hierarchical schematic sheet paths from KiCad XML netlists
- Define sheet display aliases with path and component-reference wildcards
- Import pin documents from other projects and build cross-board signal trackers
- Auto-link exact or normalized labels and apply custom wildcard/regex rules
- Export cross-project tracker CSV/Markdown and harness-style SVG diagrams

### Connector mating, physical pinouts and pasteable labels

Included in WayriCAD 3.6.42. Refresh the WayriCAD repository in KiCad PCM,
install the Pin Extractor update and restart PCB Editor.

Open **Connector tools** for three focused pages:

| Page | Workflow |
|---|---|
| Mating pair | Select the two connectors, review their posed contact layouts and pin-to-pin mapping, then copy either or both label sets. Add/select naming modifiers and edit individual rows. |
| Paste labels | Paste one name column or pin/name CSV/TSV, select a numbering sequence, edit the table, then copy all labels or selected rows. |
| Physical pinout | Export the connector's spatial rows and columns, with side/rotation controls, pin numbers, net names and empty cells. |

The [detailed guide](CONNECTOR_TOOLS.md) explains coordinate conventions,
label scope, bulk and individual row handling, supported numbering, and the
`labels`, `connector-grid` and `connector-mate` CLI commands. All three workflows
are read-only; place copied label anchors on the intended schematic pins/wires.
See the [validation record](../docs/audits/CONNECTOR_TOOLS_2026-10-28.md) for
native checks, Marble examples and the remaining interactive-paste test boundary.

### Signal Flow Analysis
- Generate consolidated source-to-destination signal flow tables
- Trace connections between connectors, ICs, and passives
- Find all signal paths between any two components
- Identify intermediate components in signal chains
- Show source and destination pin lists, net class, protocol, path, and link count
- Double-click a route to highlight its net in PCB Editor

### Wildcard Label Endpoint Trace
- Match label/net families such as `*TM`, `*_TD`, or `DEMO_CTRL_*`
- Resolve exact or wildcard endpoint sets such as `U1,U2`, `J1,U1`, or `U*`
- Trace across user-approved resistor/filter/jumper references and `NetTie_Path` parts
- Report endpoint pins, pin functions, terminal nets, ordered intermediate components, and complete paths
- Export software and harness endpoint maps to CSV or Markdown

### Safeguarded Controller-to-Connector Map
- Select controller/IC and connector scopes by exact reference, wildcard, or live PCB selection
- Trace across net-name changes while retaining source pin/function, every net, every inline component pin transition, and final connector pin
- Cross only exact approved pin pairs such as `R* | 1-2 | passive`
- Keep capacitors out of the safe defaults because a shunt capacitor is not a series path
- Support MOSFET `D-S`, BJT `C-E`, jumper-state, and other IC `IN-OUT` paths through explicit rules
- Require **Enable conditional active paths** before active-device rules are used
- Mark active-device routes `Conditional` and alternate routes `Ambiguous`; device state and electrical direction are not inferred
- Bound traversal with maximum component-hop and route-count controls
- Double-click a reviewed row to highlight its source net; export the exact preview to CSV or Markdown

### IC Signal Charts
- Create complete pin-to-destination mapping for ICs
- Optionally include or exclude power/ground nets
- Group and sort power nets separately from signals
- Preview the IC connectivity as an embedded visual flow diagram
- Perfect for documentation and debugging

### Block Diagrams (NEW!)
- Generate SVG block diagrams - fully self-contained, no external dependencies
- Show every component once in a harness-style component/net topology
- Use distinct signal, supply, power, and ground bus colors with pin labels
- Switch between system map, signal topology, and directed power flow
- Zoom with the mouse wheel, drag to pan, double-click to fit, and click nets to highlight them in KiCad

#### Pin-to-pin interface diagram

On **Extract Pins**, select the relevant ICs and connectors (or enter patterns such
as `U1,J*,P*`), then click **Build pin-to-pin diagram**. Alternatively, open
**6 Block Diagrams**, choose **Pin-to-pin interfaces**, set the **Components**
scope and **Center IC**, and refresh the preview. The diagram puts the chosen IC
in the center and shows selected connectors and peripheral components on either
side. Each colored link represents an exact net shared by selected pads; pin
numbers/functions are shown at the endpoints. Protocol names such as CAN, USB,
I2C and GPIO are inferred from net/pin labels for presentation only. Enter
optional `NET_PATTERN=Protocol` lines (for example `CAN*=CAN`) to label your
own groups. Click a net to highlight it in PCB Editor, export the SVG, or use
**Export Interactive HTML** for offline search, protocol filters and a
pin-to-pin table. Include every endpoint of interest in the scope; a PCB net
does not establish signal direction or continuity through an intervening part.

The same board snapshot can be exported from KiCad's Python environment:

```text
python -m extract_pins_plugin.cli board-interface-diagram C:/Projects/Example/board.kicad_pcb --refs U1,J*,P* --center U1 --protocol CAN*=CAN -f html -o interfaces.html
```

### Power Net Classification
- Automatic detection of power/ground nets (VCC, VDD, GND, VSS, voltage rails, etc.)
- Sort and group power nets separately from signal nets
- User-defined power, supply, ground, and forced-signal wildcard patterns
- Shared classification rules across extraction, signal flow, IC charts, and diagrams
- Auto-extracted converter/filter power tree with editable rules and issue checks
- Power-tree SVG and CSV export, including inferred direction and confidence

### Programming and Bring-Up Package
- Detect SWD, JTAG, UART, reset, boot-strap, target-reference voltage, power, and ground pins
- Scope discovery to connector/controller reference wildcards such as `J*,U*`
- Preview reference, pin, net, function, direction, and required engineering review notes
- Export a bring-up Markdown document with a first-power checklist
- Export firmware-friendly C macros for reviewed net and physical pin mappings

### CLI Support (NEW!)
- Full command-line interface for automation
- Batch processing of multiple boards
- Integration with build systems and CI/CD
- All GUI features available from command line

---

## Installation

1. Download the **Extract Pins PCM ZIP** from the published WayriCAD release, or build it with the repository's `build_pcm.py`.
2. In KiCad Manager, open **Plugin and Content Manager → Install from File** and select the ZIP.
3. Enable the API in **Preferences → Plugins**, configure Python, and restart KiCad.

The ZIP includes the shared runtime. For a source installation, use the repository's `tools/install_suite.py` after building the packages; copying this source folder alone omits its runtime.

Once the release is published, the repository feed is `https://raw.githubusercontent.com/wayri/WayriCAD/develop/pcm/repo.json`.

---

## Usage

### GUI Mode
1. Open your PCB in the PCB Editor
2. *(Optional)* Select components on the PCB
3. Launch **WayriCAD Pin Extractor**. The additional **WayriCAD Interboard & Harness** menu action opens the project connectivity and ICD workbench.
4. Use **Extract Pins** to follow PCB selection, filter components, preview rows, and export
5. Use **Controller Map** for an auditable IC-to-connector table across approved series and active-device pin pairs
6. Use **Signal Flow** and **IC Signal Chart** to review same-net table and visual connectivity
7. Use **Power Tree & Net Rules** to define classification wildcards and build the checked rail tree

Controller-map rules use one crossing per line:

```text
R* | 1-2 | passive | two-terminal series resistor
Q12 | D-S | active | MOSFET state must be verified
Q20 | C-E | active | BJT bias must be verified
U7 | IN-OUT | active | explicitly reviewed pass-through IC
```

Pin tokens match either physical pad numbers or schematic pin functions. Active
rules are ignored until conditional paths are enabled. Do not use a broad `U*`
rule unless every matched IC and pin pair has been reviewed.

Double-click an extracted pin to select that exact physical pad in the originating PCB Editor. Use **Highlight Net** for the whole net. Double-clicking a signal-flow route or IC-chart row highlights its net. **Select Copper** selects matching tracks, vias, and zones for
native KiCad operations. The **Help** button opens the bundled guide inside a
native KiCad window and provides an external-browser fallback.

### CLI Mode (Installed Plugin)

### Hierarchical Sheet Definitions

The **Sheet Definitions** tab shows sheets detected from each XML netlist's
`sheetpath` metadata. Optional rules use this format:

```text
Display Name | /native/sheet/path/* | reference wildcard
```

Rules are evaluated from top to bottom and both filters must match. Examples:

```text
Channel 1 Power | /Power/Channel1/* | *
Control MCU | * | U1
Connector Sheets | /Interfaces/* | J*
```

The resolved sheet name and native path are included in TM/TC, test-point,
connector, peripheral, and component exports.

### Cross-Project Pin Linking

Use the **Cross-Link** tab to import WayriCAD CSV or Markdown pin documents from
multiple projects. The current PCB can be added directly. Exact and normalized
label matching are available by default; power rails are opt-in.

Custom rules use:

```text
Rule Name | wildcard | DEMO_CTRL_* | DEMO_SENSOR_*
Harness || regex || ^SRC_(?P<signal>.+)$ || ^DST_(?P<signal>.+)$
```

Wildcard `*` and `?` captures, or regex capture groups, must resolve to the
same text. Use the `||` delimiter when a regex contains `|` alternation. The
tracker records project, board, sheet, component, pin, label, match method,
rule, confidence, and ambiguity status. Export it to CSV/Markdown or generate
a multi-project harness SVG.

```bash
# Basic extraction - all J* connectors to CSV
python -m extract_pins_plugin extract --refs "J*" --format csv board.kicad_pcb
```

### CLI Mode (Standalone / Without Installation)
You can run the plugin directly from the downloaded folder without installing it into KiCad, as long as you use KiCad's bundled Python.

**Windows:**
```cmd
"C:\Program Files\KiCad\9.0\bin\python.exe" -m extract_pins_plugin extract --refs "J*" "C:\path\to\your\board.kicad_pcb"
```

**Linux/Mac:**
If you have the `pcbnew` python module available in your system python:
```bash
export PYTHONPATH=$PYTHONPATH:/usr/share/kicad/scripting/plugins
python3 -m extract_pins_plugin extract --refs "J*" board.kicad_pcb
```

---

## CLI Commands Reference

### `extract` - Extract component/pin data
```
--refs          Reference patterns (wildcards: *, ?)
--connector-types  Filter by connector-type property
--value-filter  Filter by component value
--net-filter    Filter by net name (comma-separated patterns)
--ignore-unconnected  Skip 'unconnected' pins
--ignore-free   Skip pins with no net
--ignore-power  Skip power/ground nets
--sort-by-net-type  Sort signals before power
--format        csv, md, json (default: csv)
```

### `signal-flow` - Source/destination table
```
--source        Source components (wildcards supported)
--dest          Destination components (wildcards supported)
--intermediates Include intermediate components
--format        csv, md, json, svg
```

### `ic-chart` - IC signal chart
```
--ic            IC reference (wildcards for batch)
--include-power Include power nets
--power-nets    Custom power net patterns
--format        csv, md, json, svg
```

### `diagram` - SVG block diagrams
```
--refs          Component references (wildcards supported)
```

### `unique-nets` - Extract unique net names
```
--sort-by-type  Group signals first, then power, then ground
```

### `find-path` - Find signal paths
```
--start         Starting component
--end           Ending component
--max-hops      Maximum hops (default: 10)
```

### `board-list` - List board components
```
--refs          Filter by reference pattern
```

For a saved PCB, run `python -m extract_pins_plugin board-list board.kicad_pcb --refs "J*" --format json`. The output includes each matching reference and its readable footprint library ID.

---

## Wildcard Patterns

All reference and filter arguments support wildcards:

| Pattern | Matches |
|---------|---------|
| `J*` | J1, J2, J10, JCONN1 |
| `U?` | U1, U2, but not U10 |
| `J*,U*` | All J and U components |
| `SPI_*` | SPI_MOSI, SPI_CLK, etc. |
| `*GND*` | Any net containing GND |

---

## Output Formats

### CSV
Clean, one-row-per-pin format ideal for spreadsheet analysis.

### Markdown
Human-readable tables with optional net highlighting.

### JSON
Structured data for programmatic processing.

### SVG
Self-contained vector diagrams with:
- Color-coded net types (signal/power/ground)
- Component blocks with pin details
- Connection paths with labels
- Legend and summary

## Implemented methods and evidence

| Method | Inputs and result | Implementation and limits |
|---|---|---|
| PCB pin extraction | PCB footprints and pads become rows containing reference, value, footprint ID, pad number, net and available pin/function metadata. | [`DataExtractor.extract_footprint_data`](core/data_extractor.py) uses editor/saved-board objects, natural sorting and explicit reference/connector filters. A PCB exposes physical pad connectivity but not every schematic label or symbol-pin semantic. |
| Net classification | Configurable anchored wildcard/regular-expression sets classify power, ground and signal nets. | [`configure_net_patterns`, `classify_net`](core/data_extractor.py). The result is a naming heuristic; voltage/function must not be inferred from classification alone. |
| Connectivity graph | Component, pin and net nodes are assembled from available schematic documents and board connectivity; configured passive components add pass-through edges. | [`SchematicGraphParser.build`](core/schematic_graph.py). Native UUID/sheet information is retained where available. Same-name nets and configured pass-throughs are explicit graph rules, not analogue/electrical simulation. |
| Bounded path tracing | Graph traversal searches from a component pin or matching net with hop limits and records ordered nodes, intermediates and ambiguity. | [`trace_from_pin`, `trace_matching_nets`](core/schematic_graph.py) and [`SignalFlowAnalyzer.find_signal_path`](core/signal_flow.py). Multiple paths remain review findings; path existence does not establish signal direction or integrity. |
| Controller-to-connector map | Endpoint patterns start a traversal; passive crossings are followed, while active crossings require an explicit pin-pair rule or supported component fields. | [`ControllerConnectorMapper.trace`](core/controller_connector_mapper.py). Conditional paths keep rule/status notes rather than being promoted to certain connectivity. Connector report regressions are in [`test_connector_report.py`](tests/test_connector_report.py). |
| Cross-project endpoint matching | CSV/Markdown rows normalize to endpoint records; exact/indexed wildcard or regex captures pair endpoints under explicit project/rule scope. | [`PinDocumentImporter` and `CrossProjectLinker`](core/cross_linker.py). Duplicate/ambiguous candidates and unmatched endpoints stay visible; matching names do not prove compatible voltage, direction or connector orientation. |
| Interface and differential-pair grouping | Structured label tokens group buses/interfaces and attach recognized positive/negative members. | [`parse_interface_label`, `group_interfaces`, `_attach_diff_pairs`](core/schematic_graph.py). This is label parsing, not differential routing verification. |
| Power-tree screening | Named voltage/ground nets and explicit component pin roles produce directed candidate edges, voltage-order findings and cycle detection. | [`PowerTreeAnalyzer`](core/power_tree.py). Direction and voltage are metadata/name based; the result is not a power-flow, startup or stability simulation. |
| Bring-up and diagram generation | Selected pin rows become Markdown, CSV and C headers; deterministic sorted records become escaped SVG block/signal diagrams. | [`bringup_packager.py`](core/bringup_packager.py) and [`diagram_generator.py`](core/diagram_generator.py). Generated macros need firmware review, and diagram placement is illustrative. Saved-board CLI inventory is covered by [`test_cli_board_list.py`](tests/test_cli_board_list.py). |

### Technical background

- KiCad's [schematic format](https://dev-docs.kicad.org/en/file-formats/sexpr-schematic/) documents hierarchical UUID paths, symbols, labels and sheets used by the graph parser.
- KiCad's [board format](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) documents footprints, pads and nets used by PCB extraction.
- The graph construction, naming rules and bounded traversals are project heuristics. They are documented from the implementation above and are not presented as published circuit-analysis research.

---

## License

GPL-3.0 - See [LICENSE](https://github.com/wayri/WayriCAD/blob/develop/LICENSE) for details.

## Author

**Wayri (Yawar)**
- GitHub: [@wayri](https://github.com/wayri)

[Ribbon, control search and side panels](../docs/USER_GUIDE.md#workspace-controls)

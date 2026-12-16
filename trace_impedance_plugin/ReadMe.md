# WayriCAD Trace, Via and Plane RLC

[Web quick start for PCB trace impedance and RLC extraction](https://wayri.github.io/wayricad/trace-rlc/)

<img src="resources/icon-96.png" width="96" height="96" alt="WayriCAD Trace RLC / Impedance Analyzer icon">

| Start here | Link |
|---|---|
| Download and install | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation guide](../docs/INSTALLATION.md) |
| First use | [Getting started](#workflow) |
| Help | [Offline help](help.html) · [Compatibility](../docs/COMPATIBILITY.md) |
| Command line | `wayricad tools run trace-impedance -- --help` |

CLI scope: Read-only path, via and filled-zone estimates. The unified command requires the [suite CLI installation](../docs/TOOL_CLI_CATALOGUE.md); installing this PCM plugin alone does not install the complete CLI suite.

**Newer saved boards:** read-only analysis uses a strict private conversion for
boards newer than KiCad 10. The launching editor supplies its matching CLI;
standalone runs can select it with `KICAD_CLI`. Unsupported conversion stops the
run. The original PCB, project and rules stay unchanged; converted reports retain
their source and converter provenance. This does not establish editing or DRC
equivalence. The path workspace reloads saved PCB, project and rule changes. Reopen after a converter change and rerun the analysis.


## KiCad tuning profiles and routing rules

Assign a tuning profile to the appropriate net class in KiCad Board Setup,
save the project, then analyze with **Auto** reference. The analyzer finds
the effective profile and uses the declared reference layer or pair of
reference layers for each routed signal layer. Each reference must be
adjacent and have continuous saved fill under the section. A missing declared
reference stays unresolved. Select an explicit reference to override the
profile for an individual review.

Reports keep the impedance target, preferred width and configured track
delay separate from the extracted impedance, geometry and electrical delay.
Trace RLC also compares supported paired spans with their differential target
and preferred gap. Width review covers the board minimum and simple custom
track-width rules with global, exact-net or named-netclass conditions.
More complex conditions and full rule checking use KiCad DRC. KiCad profile
references and units are documented in the [PCB Editor manual](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html#tuning-profiles).

## Capabilities

**4.8.5 source update:** via reports distinguish the physical drilled span from
the selected path span and remaining barrel candidates. Branch/alternate-route
ambiguity and unverified reference roles remain partial. Missing physical
stackup thickness no longer falls back to equally spaced layers. See the
[zone/via/stub coverage audit](RLC_ZONE_VIA_AUDIT.md) for implemented behavior,
unknown parasitics and the integration/validation boundary.

- Discover protocol-labelled nets with bounded fuzzy/wildcard/regex matching,
  then screen supported saved-copper sections with corrective suggestions.
  Includes RGMII, SGMII, DDR, PCI/PCIe, SerDes and GTH/GTY/GTX/GTP.
  In **Protocol scan**, the largest out-of-tolerance deviations appear first.
  **Worst Δ** shows the signed percentage relative to the selected impedance target.
  Select a row to inspect the layer, section ID and suggested correction.
  **Checked / tracks** counts supported estimates among extracted track and arc
  sections. Check extraction completeness separately, especially for partial scans.
  The HTML report and CLI JSON (`impedance_summary`) retain this information.
  See [Protocol discovery: GUI, CLI, safeguards and limits](PROTOCOL_SCANNING.md).

- Inspect connected trace/via/zone paths or terminal-defined filled-zone/plane corridors, with actual copper previews.
- Identify candidate grounds and verify adjacent reference-copper coverage, or select a reference layer explicitly.
- Estimate section DC resistance, supported transmission-line L/C/Z0, isolated via terms and plane-overlap capacitance. The board microstrip and centered-stripline models now use the corrected EMerge cross-section equations.
- Open **Line cross section** to estimate manually entered CPW, grounded CPW or edge-coupled stripline impedance with a live diagram. This does not substitute for extracting the actual selected copper.
- Plot AC conductor-loss sweeps with skin-effect models, layer/section highlighting and CSV export.
- Export read-only CLI JSON with source hashes, units, modeled sections and unresolved terms.

## Limitations

- Zone R/L uses an assumed current corridor, not spreading resistance; full-island C and corridor R/L are not one extracted series circuit.
- Mixed routes do not have a single uniform Z0. Via capacitance remains unknown without antipad geometry; partial totals omit unresolved terms.
- Remaining via barrel is reported as a candidate open stub or connected branch,
  not automatically classified as open. Stub shunt capacitance, input impedance,
  resonance and broadband S-parameters are unknown; residual barrel is not added
  to the traversed route's series R/L. Bulk slices have no terminal-defined stub
  classification. Blind/buried spans use physical endpoint layers; microvia taper
  and backdrilled/stepped barrels are not modeled (stepped barrels are rejected).
  Frequency sweeps retain traversed-copper resistance but leave series reactance
  and magnitude unknown for branch/alternate-path or residual-barrel cases.
- Arbitrary proximity, roughness, dielectric loss, full return-current distribution and connector/package effects are not solved.
- Copper arcs retain their circular length, with small chords used for coverage checks. Complex current paths around zone obstacles can still remain unresolved.
- Analysis follows existing layer transitions and never reroutes copper. Saved stackup/reference data and native KiCad geometry support are required.
- Automatic characteristic impedance covers verified **single-ended microstrip or symmetric stripline** sections. Differential-pair board mode measures the two paths and skew, not coupled odd-mode or differential impedance. A separate manual cross-section calculator supports zero-thickness CPW, grounded CPW and edge-coupled symmetric stripline; it requires measured gaps and assumes continuous grounds. Automatic CPWG/CPW gap extraction, asymmetric/embedded stripline, broadside coupling and differential CPW remain unresolved. Nearby same-layer copper blocks a plain-microstrip Z0 instead of reporting a misleading value.

## Measured local benchmark & workflow scope

- **Local measurement** (Windows 11, KiCad 10.0.6 Python): `< 15 s` setup; **`1.12 s`** wall-clock CLI run (including startup) for a closed-form microstrip cross-section estimate.
- **Scope vs. commercial tools**: Commercial 2D field solvers (Polar Si9000, Ansys 2D Extractor) model trapezoid etch, mask, and roughness via BEM/FEM; Trace RLC gives zero-setup local quasi-static estimates inside KiCad.

## Overview

Inspect an existing connected route or a filled zone between two terminals. The local preview shows actual pads, copper, vias and filled islands. The section table records each layer transition, reference layer/net and model.

## Current native workspace — 3.6.38

![Current RLC routed-path and section view](help-path-3.6.38.png)

![Current RLC numerical evidence](help-results-3.6.38.png)

Actual native analysis of public Marble `/ETH_PHY/MII_MDC`, `U6.8` to `U54.16`,
without changing the board: **253.670 mm**, three vias and three layer changes.
The DC resistance estimate is **0.978676 Ω**. This is a **PARTIAL** result:
unresolved reference coverage and via antipad capacitance remain visible, and
the mixed route has no single uniform Z0. The displayed L/C totals contain
modeled sections only; they are not a complete return-loop equivalent circuit.
The analysis frequency is 100 MHz and default via plating is an assumed 25 µm.
[Capture provenance](../docs/audits/QUICK_TOOL_VISUALS_3.6.38.md).

Use **Copper & sections** for the full-height route view. **Setup** shows the scrollable path inputs beside it. Open **Sections** to compare linked rows beneath the board, and drag the divider to resize either pane. **Focus view** or **F11** hides both panels and restores their former visibility on the next press. Use **Model values** in the **RLC Model** tab to show the quantities beside its plot. Use **Results** for totals and
unknowns, **Board Stackup** for saved material evidence, and **Engineering Notes**
for model blockers. **Line cross section** is a separate manually entered
calculator; **AC loss sweep** is a conductor-loss estimate. Neither tab silently
fills missing board geometry. Drag the horizontal divider to give the active
view more room; expanded **Reference and pair options** scroll within settings.
Earlier Marble and AC captures below remain available as historical examples.

## Native analysis views

![Trace RLC path inspection on Berkeley Marble](help-marble-path.png)

Actual saved-board path inspection, including layer transitions. Per-segment estimates and unresolved reference coverage should be reviewed before interpreting a single global impedance.

![Plane and zone analysis view](help-marble-plane.png)

Plane/zone estimates use the stated geometry and return assumptions; this is not a full-wave field solution. The installed [offline help](help.html) explains the available modes.

## Workflow

1. Save and refill the PCB in KiCad, then launch the plugin. The PCM action opens a saved-board snapshot; it refreshes when you save further PCB, project or rule changes. Choose a net and two different pads, or use the selection from the PCB Editor that launched the analyzer.
2. Choose **Path** for existing trace/via/zone connections, or **Zone/plane** for a selected filled island and an assumed current-corridor width.
3. Leave the reference at **Auto**, or choose a copper layer explicitly.
4. Analyze, inspect the geometry and section status, then export the results.

For a large saved board, a small WayriCAD loading window appears while KiCad reads the PCB and prepares the analyzer. Closing that window cancels opening the analyzer after the current read finishes; it does not change the board.

In the native editor window, **More → Refresh stackup** rereads the saved stackup, retains the chosen reference layer when it still exists, and clears the previous result and AC sweep. Run Analyze again before exporting. The PCM path workspace reloads automatically. Use **More → Reload saved PCB** to retry after a read error.

Auto ground recognition uses names such as GND, AGND, DGND and VSS. A name alone does not establish a reference: the engine checks filled copper coverage on adjacent copper layers. Explicit reference selection still requires copper coverage. Unfilled zones must be filled in KiCad first.

Paths follow existing layer transitions through vias and plated pads. Analysis does not shift or reroute the board's copper. Crossings on different layers are not connections. Zone links require a finite-width corridor inside one filled island; holes and disconnected islands cannot be crossed by a shortcut. Circular arcs retain their exact length; coverage/contact checks use small chords. Large filled islands are no longer excluded by a fixed contact-count limit, although obstacle geometry can still leave a path unresolved. Use terminal-defined zone mode to review a specific island.

Path mode reports a shortest geometric candidate, not a solved current path.
Branches or alternate paths set `ROUTE_AMBIGUOUS`, retain modeled section values,
and prevent a passing uniform-route result. Duplicate endpoint labels are
rejected instead of joining separate pads by their number. Same-net drawings,
arbitrary overlapping zone unions and all possible copper intersections are not
a certified connectivity extraction; unresolved geometry never falls back to
an aggregate-net impedance.

## What the numbers mean

| Geometry | Estimate |
|---|---|
| Trace | DC conductor resistance; skin-effect estimate; EMerge-derived quasi-static microstrip or centered-stripline L/C/Z0 where the reference geometry supports that model |
| Manual line cross section | Single-ended CPW/GCPW Z0 or edge-coupled centered-stripline differential Z0 from entered dimensions; not linked to a board section |
| Via | Barrel resistance with assumed 25 µm plating and isolated partial inductance; capacitance remains unknown without antipad geometry |
| Zone/plane | Terminal-corridor resistance and inductance; capacitance from filled-island/reference overlap and stackup separation |
| Trace + zone + via | Connected path and individual section models; unresolved terms remain identified |

Plane R/L depends on the selected terminals and assumed corridor width. It is not a spreading-resistance solution. Full-island capacitance and corridor R/L are different estimates and must not be interpreted as one series RLC circuit. Mixed routes have section impedances; they do not have a single uniform Z0. Partial totals contain modeled sections only. The JSON report's circuit handoff lists incomplete R/L/C quantities and blocker codes. Review missing terms and return geometry before using a route in a transient or impedance model. Disconnected endpoints produce an unresolved result instead of an aggregate-net fallback.

The stackup source, copper thickness, dielectric separation and permittivity are recorded. Automatic transmission-line estimates require saved dielectric thickness and Er; missing values remain structured blockers and are not replaced by generic FR-4 dimensions. A manufacturing document can disagree with embedded board data; resolve that discrepancy before using these estimates for design decisions. Models exclude copper roughness, etch shape, solder mask, dielectric loss, pad and thermal-spoke impedance, full return-current distribution, and connector/package effects. Critical high-speed work needs field simulation or measurement beyond this preliminary geometry analysis.

The summary labels modeled subtotals when part of a route is outside the
model. In JSON, `quantity_coverage` gives the subtotal, modeled and omitted
section counts, and a nullable complete total for each quantity. Via barrel
partial inductance is listed separately from return-loop inductance. Missing via
capacitance stays unavailable. The frequency sweep retains conductor-loss
estimates and leaves series reactance and magnitude unavailable if a via loop
or another necessary inductance term is unresolved.

## Read-only CLI

### Use the PCB Editor selection

Select one or two pads on the same net in PCB Editor and click **Use PCB
selection** in the analyzer. Two pads set both endpoints. One pad fills Start
and leaves End for you to choose. Selected tracks, vias or zones identify the
net while leaving endpoints for you to choose. Use **More → Select net on
PCB** to locate the current net in the originating PCB Editor.

The PCM path workspace follows saves in its originating project. It restores
each unambiguous endpoint by pad UUID, including reference or pad-number
renames. A deleted or ambiguous endpoint stays empty. Review the selected
zone island, reference layer and differential mate after a refill or layer change,
then run **Analyze**. Frequency and corridor width stay as entered.

Enable **Live path analysis** after choosing a net, two endpoint pads, frequency,
and reference layer. In PCB Editor sessions with live geometry support, the
analyzer takes a read-only copy from the originating editor and runs the same
path analysis in the background after its net or differential mate settles.
Unsaved routing edits are included. Selection changes and edits on other nets
do not trigger a run. Saved project or custom rule changes trigger a refresh.
Changing the analysis setup stops the watch. Re-enable it to analyze the new
setup. Check the status while a new result is pending. To export CSV, save the
PCB, turn off live analysis and run **Analyze** on the saved board.

Use manual **Analyze** for zone/plane islands, bundle scans, protocol discovery,
and standalone sessions. Rerun manually when editing return copper on other
nets, and refill copper zones in KiCad before relying on their coverage.

Enable **Follow PCB selection** to highlight selected tracks, vias, pads and zones
in the current route preview. Double-click a section row to select and zoom to
its exact copper item in the launching editor. Use **Use PCB selection** to
change the analysis inputs. Save new copper before using it as an endpoint.

### Whole-board sections and net bundles

In the native analyzer, choose **Bundles…**. **Use PCB selection**
sets **Checked nets** to the distinct nets from selected pads, tracks, vias,
and zones. You can also select all saved nets,
check exact nets, or load/edit a named bundle definition. **Infer reference
planes from filled copper** searches geometric reference candidates, including
non-ground-named planes. Choose a section budget and **Extract sections**.
The saved board is loaded in a private worker snapshot so editing and the
existing path workspace remain responsive. Cancel stops after the current
native read/section; a long native board read cannot be interrupted mid-call.

Select a full net/path in the result list to show its actual copper and sections.
The preview and section table select each other. **Select section in PCB**
resolves its UUID in the originating editor, checks source identity, confirms
the complete selection and requests zoom-to-selection. This requires the
originating KiCad IPC connection; a saved-board window opened outside that
context cannot navigate an arbitrary editor. Source PCB, project and custom
rule changes invalidate results. No analysis action edits copper or rules.

**Load bundles…** and **Save bundles…** retain exact net names and independent
group membership. **Export HTML…** and **Export PDF…** publish a paired HTML/JSON
report (plus PDF when selected) with complete net/path headings, pin labels,
per-section units, reference evidence and unknowns. HTML diagrams are inline SVG;
PDF diagrams use compact lossless PNG. Export checks the PCB/project/rule hashes
again and protects input files. PDF uses the shared optional report runtime;
no dependency installation is triggered by this workspace.

`wayricad-rlc bulk Example.kicad_pcb --output board-sections.json`
extracts every routed trace/arc and via section on all saved nets. Repeat
`--net /Interface/D0 --net /Interface/D1` to restrict the scope. Branches are
retained as independent physical sections with item UUIDs and endpoints;
the tool does not choose arbitrary terminal pairs or invent a net-equivalent
resistance/impedance. Filled islands and unfilled zones remain listed as
unresolved zone geometry until a terminal corridor is reviewed in Zone mode.

Use `--bundles bundles.json` for portable, explicit net groups:

```json
{
  "schema": "wayricad.rlc-bundles/v1",
  "bundles": [
    {"name": "Data bus", "nets": ["/Interface/D0", "/Interface/D1"]},
    {"name": "Clock pair", "nets": ["CLK_P", "CLK_N"]}
  ]
}
```

With bundles and no explicit `--net`, only bundle members are extracted.
Overlapping bundles reuse the same per-net results. Grouping a clock pair or
bus does not extract coupled/differential impedance, crosstalk, mutual L/C or
terminations; these remain explicitly unknown.

Reference inference searches actual saved filled islands on adjacent copper
layers and requires full section-corridor coverage. It records the candidate
net, layer, island ID and saved dielectric evidence. Ground-like names are not
required in this mode; non-ground-named candidates retain an explicit unknown
electrical-return role and a partial status. A plane's geometry is not proof
of its AC return connection. Overlapping candidates on one layer are ambiguous
and are not chosen by their name or enumeration order. Use
`--named-ground-only` to retain the path tool's named-ground candidate policy.
Missing dielectric data, unsupported via fields, lateral coupling and other
existing model blockers remain visible.

`--max-sections 20000` bounds extracted sections by default. A budget limit
or cancellation returns an incomplete report with omitted item UUIDs and
never a passing status. CLI exit code 3 identifies a partial or incomplete
bulk extraction. Source PCB bytes are checked before and after extraction.
Results contain per-section Z0 where supported; they are not a whole-board
electromagnetic solve or one uniform impedance for a branched net.

`wayricad-rlc infer-series Example.kicad_pcb --start J1.1 --end J2.1 --output candidates.json`
discovers candidate net chains, parallel banks and incoming/outgoing/excluded pin
groups through the shared PI/RLC topology engine. It does not run an RLC or DC
solver or infer component parameters. Review the route and enter electrical
models in Quick PI's Series editor. Default device classes, search bounds and
limitations are documented in the [path discovery guide](../quick_pi_plugin/SERIES_PAD_GROUPS.md#automatic-path-discovery).
Use `--include-unknown` only when reviewing other device classes explicitly.

Run with KiCad 10's Python, from this repository or with the wheel installed:

```powershell
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -m trace_impedance_plugin.cli inspect board.kicad_pcb --net MDI0_P
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -m trace_impedance_plugin.cli path board.kicad_pcb --net MDI0_P --start U1.1 --end J1.1 --output route.json
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -m trace_impedance_plugin.cli zone board.kicad_pcb --net +3V3 --start C1.1 --end C2.1 --zone-id '<ID from inspect>' --corridor-width-mm 0.2 --output plane.json
& 'C:/Program Files/KiCad/10.0/bin/python.exe' -m trace_impedance_plugin.cli cross-section --topology grounded-cpw --width-mm 1.5 --gap-mm 0.3 --height-mm 1.53 --er 4.5 --output gcpw-estimate.json
```

Replace the example net/pad/zone identifiers with those returned by `inspect`. `wayricad-rlc` is the installed entrypoint. JSON contains numeric values, source-board SHA-256 and section status. Exit codes: 0 resolved, 1 input/runtime error, 2 disconnected (also argparse usage errors), 3 partial. Reports use a separate `.json` file and never save the source board.

`cross-section` needs no board and therefore has no board hash. Its `--height-mm` is trace-to-plane dielectric height for microstrip/grounded CPW and full plane-to-plane spacing for centered stripline. `--gap-mm` is the edge-to-ground slot for CPW/GCPW or trace-to-trace gap for edge-coupled stripline. The coplanar/coupled formulas require `--copper-mm 0`; finite-thickness versions need further validation. The normal PCB path uses the saved stackup and actual filled-reference coverage.

See the [RLC/EMerge capability matrix](../docs/audits/RLC_EMERGE_CAPABILITY_MATRIX.md), [Marble smoke report](../docs/audits/MARBLE_SUITE_SMOKE.md) and [open-board impedance validation](../docs/audits/RLC_OPEN_BOARD_VALIDATION.md) for coverage and limitations. KiCad 10 is the native geometry target; KiCad 11 operation requires validation against its available native geometry API.

The scalar formulas are ported from [EMerge's calculator](https://github.com/wayri/EMerge/blob/50283a2/src/emerge/_emerge/geo/pcb_tools/calculator.py), revision `50283a2`, with no NumPy/SciPy runtime dependency. EMerge's [validation PR](https://github.com/wayri/EMerge/pull/1) corrects the source equations. The automatic board estimate is quasi-static; the entered analysis frequency affects AC resistance, not Z0 dispersion. Physical line and protocol compliance still require the actual dielectric and conductor profile, return geometry, transitions and often field/channel simulation or measurement.

Model references: [TI Analog Engineer's Pocket Reference](https://www.ti.com/seclit/eb/slyw038d/slyw038d.pdf) for the approximate via inductance relation; [Analog Devices PCB layout guidance](https://www.analog.com/en/resources/analog-dialogue/articles/high-speed-printed-circuit-board-layout.html) for plane-overlap capacitance. These references do not validate this implementation against measurements.

## Visual AC loss review

The copper preview can colour the actual route by layer, DC resistance
contribution, AC resistance contribution or model coverage. Select a section
row to highlight its copper; click a route/via marker to inspect the section.
Changing path inputs clears the reviewed geometry and frequency results.

![Actual copper coloured by AC resistance, linked to section rows](help-ac-geometry.png)

The **AC / RLGC sweep** tab plots 41 frequency points with editable start/stop
frequencies and CSV export. It includes trace, corridor and plated-via copper.
Move the pointer over the plot to inspect frequency, resistance and skin depth.
One-face and two-face curves compare assumed through-thickness excitation:
`R/Rdc = Re(q coth(q))`, `q=(1+j)t/(faces*skin_depth)`. This gives a continuous
DC-to-skin transition. It does not extract arbitrary neighboring-conductor
proximity, edge crowding, roughness or return-plane loss. These curves are not
rigorous upper/lower bounds on your real board. Narrow traces need field review.

![Native AC resistance sweep on Marble](help-ac-sweep.png)

The fixture is a selected signal path, not a power-rail voltage-drop claim.
Via plating defaults to 25 um; the thin annulus is treated as a sheet. Series
R+jωL uses the available lumped section contributions, and is not characteristic
impedance or terminated input impedance. Missing L remains unknown.

CLI: add `--sweep-mhz 0.001 1000` to a `path` or `zone` command to include the
same model, assumptions and points in JSON. Ordinary AC result totals now
include via resistance, which earlier versions omitted.


Trace measurement and AC-sweep CSV exports start in the originating board’s project folder with board-specific filenames. Export refuses a non-CSV destination for measurements.


### Distributed RLGC for a reviewed track section

Open **AC / RLGC sweep**, enter the number from **Copper & sections**, and provide
a reviewed effective dielectric loss tangent for that section. A blank field
keeps the conductor sweep. A value of zero explicitly models a lossless
dielectric while retaining modeled conductor loss. The sweep can estimate
straight sections with available quasi-static L and C and modeled reference
coverage. Other sections retain their existing coverage status.

Choose **Section characteristic impedance** or **Section propagation loss**.
Hover to read the complex Z₀, forward-wave loss and per-metre R, L, G and C.
The CSV records the section number, item UUID, layer, reference layer and
assumed effective loss tangent alongside the results. An optional nominal target
and percentage tolerance flag sampled frequencies where |Z₀| falls outside
the section budget. Add `--impedance-target-ohm 50 --impedance-tolerance-pct 10`
to the example below for the same screen. A section within target does not
establish route or protocol compliance. For machine-readable
model and coverage evidence, use the CLI:

`wayricad-rlc path Example.kicad_pcb --net CLK --start J1.1 --end U1.1 --sweep-mhz 1 1000 --rlgc-section 1 --effective-loss-tangent 0.015`

The model uses one-face conductor skin resistance and the existing quasi-static
L/C. The entered tanδ is effective across the local field, including its
distribution in air and substrate where applicable. It is held constant over
the sweep. A substrate datasheet's bulk tanδ need not equal microstrip's
effective tanδ. The solver computes G = ωC tanδ and uses the passive
telegrapher-equation branches for complex Z₀ and propagation. Reported dB
describes a forward wave along the selected length. Mismatch, cascaded
transitions, differential coupling, return-conductor loss, dispersion and
roughness are outside this model. Use the separate DC resistance result at DC.
See [TI AN-808](https://www.ti.com/lit/an/snla028/snla028.pdf) for the equations.

## Jobsets and automatic reports

Use this tool’s existing CLI in a shared WayriCAD report sequence. The runner adds ordered steps, failure propagation, per-run logs and an HTML/JSON report index, and can insert the sequence into a native KiCad jobset. See [setup, presets and examples](../wayricad_runtime/JOBSETS.md). The CLI keeps the same input requirements and engineering limitations as interactive use.


## Solver methods

| Quantity or workflow | Method used | References and limits |
|---|---|---|
| Trace resistance and conductor loss | DC resistance from resistivity, length and cross-sectional area; skin-depth/slab approximations for frequency sweeps. | [Implemented equations](rlc_model.py). Proximity effect, roughness and a complete frequency-dependent return path are not solved. |
| Board-section Z0, L and C | EMerge-derived quasi-static microstrip or centered-stripline equations, including supported copper-thickness corrections; telegrapher relations convert impedance and velocity to distributed L/C. | [Pinned EMerge source](https://github.com/wayri/EMerge/blob/50283a2/src/emerge/_emerge/geo/pcb_tools/calculator.py), [local port](emerge_lines.py), [Qucs microstrip equations](https://qucs.github.io/tech/node75.html). Actual saved reference coverage and supported stackup geometry are required. |
| Manual CPW/GCPW and coupled stripline | Conformal-mapping/elliptic-integral cross-section formulas evaluated from user-entered dimensions. | [Qucs CPW method](https://qucs.github.io/tech/node86.html), [local implementation](emerge_lines.py). These manual models use zero-thickness conductors and ideal continuous grounds; The separate Path workflow can extract a supported straight pair span described below. |
| Vias | Plated-barrel DC resistance and isolated partial-inductance approximation. | [TI Analog Engineer's Pocket Reference](https://www.ti.com/seclit/eb/slyw038d/slyw038d.pdf), [implementation](rlc_model.py). Antipad capacitance and return-loop inductance need additional geometry and remain unknown. |
| Filled zones and planes | An assumed terminal-to-terminal current corridor for R/L, with parallel-plate capacitance from saved plane overlap and dielectric separation. | [Model and result meanings](#what-the-numbers-mean), [plane-capacitance background](https://www.analog.com/en/resources/analog-dialogue/articles/high-speed-printed-circuit-board-layout.html). Corridor R/L and whole-island C are different estimates, not one extracted circuit. |

This tool combines geometry extraction and analytical approximations; it does
not run a whole-board FEM or full-wave electromagnetic solver. Mixed routes
retain section results and unresolved terms. The
[capability matrix](../docs/audits/RLC_EMERGE_CAPABILITY_MATRIX.md) and
[open-board checks](../docs/audits/RLC_OPEN_BOARD_VALIDATION.md) record what was
tested separately from the literature's broader formula coverage.

### Equation and verification map

[rlc_model.py](rlc_model.py) evaluates `Rdc = ρℓ/(wt)` with default copper
resistivity `1.724 × 10⁻⁸ Ω·m`. For a supported uniform line,
`v = c/√εeff`, `L′ = Z0/v`, `C′ = 1/(Z0 v)` and `delay = ℓ/v`;
section totals retain their separate geometry and assumptions. Skin depth is
`δ = √[ρ/(πfμ0)]`; the slab correction assumes explicitly selected one- or
two-face excitation rather than solving return/proximity fields. Via R uses
the annular plating area and via partial L uses
`μ0ℓ/(2π)[ln(4ℓ/d) + 1]` only in its supported aspect range. A partial
inductance is not a closed-loop inductance, and missing via C remains unknown.

[Scalar-model regressions](../tests/test_rlc_emerge_models.py) check the supported
cross sections and units; [CLI regressions](../tests/test_rlc_cli.py) check route
and report contracts. The [capability matrix](../docs/audits/RLC_EMERGE_CAPABILITY_MATRIX.md)
and [open-board evidence](../docs/audits/RLC_OPEN_BOARD_VALIDATION.md) describe
recorded coverage separately from these formulas. Neither a literature accuracy
bound nor a successful fixture is automatically transferred to an arbitrary PCB.

## Coupled path and via transition review

In **Path**, select the routed signal endpoints and enable **Detect differential
mate** or choose a mate net. The automatic mate needs two unique terminals.
For a multi-terminal mate, give its explicit routed endpoints in the CLI.

```text
wayricad-rlc path board.kicad_pcb --net DATA_P --start J1.1 --end U1.1 --mate-net DATA_N --mate-pads J1.2 U1.2 --output route.json
```

The result table and export show modeled span length, actual gap, local
differential impedance and blocked spans. The calculation projects parallel
equal-width straight sections, requires common continuous named-ground fill,
and checks for neighboring same-layer copper. Supported cross sections are
coupled microstrip and centered edge-coupled stripline with finite foil.
The static Kirschning–Jansen outer model limits foil thickness to 25% of
dielectric height and 30% of width and edge gap. Centered stripline uses
Cohn's finite-thickness correction
when t/b ≤ 0.25, w/(b−t) ≥ 0.35 and gap ≥ t, with b the plane-to-plane
spacing. Coupled impedance is twice the modeled odd-mode impedance. Pads,
bends, launches, frequency dispersion, multilayer nonuniformity and
overlapping or branched path assignments need separate models.
[Kirschning–Jansen odd-mode equations](https://qucs.github.io/tech/node77.html) · [Finite-foil correction in KiCad](https://docs.kicad.org/doxygen/coupled__microstrip_8cpp_source.html)

Via transition review looks for a unique equal-diameter, equal-span return via
whose land touches the actual saved reference fill at both ends of the modeled
span. The span between those planes must be at least three barrel spacings
and shorter than one tenth of a wavelength at the selected frequency. The
external loop inductance and interbarrel capacitance describe a homogeneous
two-wire approximation. Return-plane spreading, antipads, residual stubs
and end effects remain unknown. These local values are reported separately
from route RLC totals and protocol screening.
[MIT two-wire transmission-line equations](https://web.mit.edu/course/22/22.09/ClassHandouts/Charged%20Particle%20Accel/CHAP09.PDF#page=46)

## References and research

### Implemented methods and research basis

The read-only route engine is implemented in [copper_path.py](copper_path.py), [rlc_model.py](rlc_model.py), [emerge_lines.py](emerge_lines.py), and [frequency_ui.py](frequency_ui.py). It measures saved KiCad geometry in mm; reports R in ohm, L in nH, C in pF and Z0 in ohm; uses copper cross-section/resistivity for DC R, supported EMerge quasi-static microstrip/centered-stripline sections, and a slab skin-depth AC approximation. [Scalar-model tests](../tests/test_rlc_emerge_models.py), [CLI tests](../tests/test_rlc_cli.py) and the recorded open-board checks cover supported equations, geometry and blockers, not measured-board accuracy. Roughness, proximity, arbitrary return current, via antipads and full-wave fields remain unsupported. Manual coupled-stripline formulas have the restrictions listed above; The Path workflow separately checks supported pair spans against actual board geometry. The references below are theoretical background, not evidence that every cited model is implemented.

| Source | How it relates to Trace RLC / Impedance |
|---|---|
| [EMerge calculator, pinned revision 50283a2](https://github.com/wayri/EMerge/blob/50283a2/src/emerge/_emerge/geo/pcb_tools/calculator.py) | Recorded source of the scalar microstrip/stripline and supported manual cross-section port in `emerge_lines.py`. |
| [Hammerstad & Jensen, *Accurate Models for Microstrip Computer-Aided Design*, 1980](https://doi.org/10.1109/MWSYM.1980.1124303) | Related microstrip/thickness-correction literature. This is not a claim that WayriCAD implements every equation or accuracy bound from the paper. |
| [Qucs microstrip equations](https://qucs.github.io/tech/node75.html) and [CPW conformal mappings](https://qucs.github.io/tech/node86.html) | Independent equation background, including elliptic-integral and grounded-CPW formulations. The manual calculator keeps its zero-thickness restrictions. |
| [TI Analog Engineer's Pocket Reference](https://www.ti.com/seclit/eb/slyw038d/slyw038d.pdf) | Approximate via-inductance relation already cited in the model documentation. |
| [Analog Devices PCB layout guide](https://www.analog.com/en/resources/analog-dialogue/articles/high-speed-printed-circuit-board-layout.html) | Plane-overlap capacitance and layout context. |
| [RFsim pinned validation sources](https://github.com/NBalciunas/kicad-rfsim/tree/efa0ea9bd34b13f7819c6f2d4c02e78d34b116c3/validation) | Independent geometry/formula fixtures used in the recorded open-board checks; not measured-board qualification. |

[Implemented capability matrix](../docs/audits/RLC_EMERGE_CAPABILITY_MATRIX.md) ·
[Open-board checks](../docs/audits/RLC_OPEN_BOARD_VALIDATION.md).
The implementation is quasi-static with declared geometry limits; the bibliography
does not add dispersion, arbitrary coupled fields or automatic differential CPW extraction.

## Search long net and terminal names

Use **Find…** beside net, start/end terminal, saved filled-island, reference-layer and differential-mate selectors. Search matches any literal part of a name, case-insensitively, and displays the full selected name below the results. Choose an item and **OK**, or **Cancel** without changing the route. These fields remain single selections. **Ctrl+F** and the dropdown context menu open the same picker.


## Resizing the workspace

Drag the horizontal divider under the path settings to give reference/pair options more room or enlarge the analysis views. The settings scroll independently when expanded. Help is available beside the workflow header.

## HTML and PDF reports

Use [the common report workflow](../wayricad_runtime/REPORTS.md) to save HTML as PDF, or render this tool's saved JSON as readable HTML/PDF tables. The direct PDF exporter retains text, tables and embedded PNG/JPEG figures; interactive-only views are listed explicitly and remain available in HTML. Install the optional `reports` extra only in the interpreter performing PDF export.

## Workspace shortcuts

Press F11 to expand the viewport or restore your panels. Press Ctrl+Shift+P or right-click the focus toggle to search visible controls. Type words from a label or tooltip, then use the arrow keys and Enter to move focus without running the action. In supported tables, Ctrl+Shift+Enter opens searchable row details and Ctrl+C copies selected rows. Search across columns and use Copy matching rows to copy the filtered table with headers.

[Ribbon, control search and side panels](../docs/USER_GUIDE.md#workspace-controls)

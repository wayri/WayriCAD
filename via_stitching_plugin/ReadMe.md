# WayriCAD Via Stitching

<img src="resources/icon-96.png" width="96" height="96" alt="WayriCAD Via Stitching icon">

## KiCad 11 overlap and maintenance

**Under consideration for reduced maintenance or eventual deprecation.** KiCad 11 is still in development. This plugin is available in WayriCAD 5.2.0 while the native workflow and remaining differences are reviewed.

**Native KiCad workflow.** PCB Editor’s zone-based via stitching fills a region with vias. Guard zones place vias along the clearance envelope of a selected net. [KiCad reference](https://docs.kicad.org/kicad-python/board.html)

**What this plugin adds.** Preview candidate and rejected vias before applying a change, with explicit layer span, exclusions and per-candidate clearance feedback.

[Full workflow parity checklist](../docs/KICAD11_FEATURE_PARITY.md) · [Suite maintenance review](../README.md#kicad-11-native-feature-overlap)

Use **Focus view** above the board to hide setup and the candidate table temporarily. **Exit focus** restores their sizes and keeps the preview.

Place reviewed through-via grids in filled copper, or add ground/guard vias
beside selected signal routes. Preview first; Apply remains a separate action.

| Task | Start here |
|---|---|
| Download and install | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation guide](../docs/INSTALLATION.md) |
| Fill an area with stitching vias | [Workflow](#workflow) · [Controls and checks](#controls-and-checks) |
| Guard a signal route | [Signal-guard workflow](#guard-a-signal-route) |
| Run without the window | [Command line](#command-line) |
| Resize controls or resolve a limitation | [Workspace/help](#resize-the-workspace-and-find-help) · [Limitations](#limitations) |

## Capabilities

- Preview square/staggered via grids on a chosen net with configurable spacing, diameter, drill and clearance.
- Add guard vias along exact signal nets or captured PCB tracks, on one or both sides, with adjustable pitch and centre-to-centre offset.
- Use uniform/density profiles, rectangular or selected-item bounds and footprint exclusions.
- Check filled target-net copper, other-net obstacles, keepouts and board outline/cutouts before placement.
- Review contextual geometry and rejection reasons, then apply recoverable groups with stale-preview checks.
- Use CLI plan/apply to export JSON/SVG and write a separately reviewed board copy.
- Keep the window responsive while a cancellable native process plans against an owned board snapshot.

## Limitations

- Filled target-net zones are required by default; missing or unfilled zones fail explicitly.
- Conservative obstacle envelopes can reject valid placements; arc previews are approximate and native DRC is still required.
- Grids are bounded to 50,000 candidates; the tool does not establish RF shielding, return-path quality or manufacturing suitability.
- IPC geometry coverage depends on the host API. Native KiCad 11 behavior remains unverified.

## Overview

A fully local routing tool for PCB Editor. No hosted UI or remote preview assets are required.

## Native workflows

### Grid placement

![Native WayriCAD Via Stitching window](help-workflow.png)

Synthetic GND-board preview illustrating candidate via placement. Preview candidates are reviewed before copper is modified.

### Guard a signal route

![Actual native guard-via preview](help-guard-preview.png)

Retained actual Windows / KiCad 10.0.6 native capture on a synthetic two-layer
board: the selected signal is dark teal; the **22 proposed GND through-vias** are
light cyan. Filled top and bottom GND planes and an existing plated ground
connection provide the target copper. The status reads “22 prepared vias”;
this image shows a preview, not a committed board or an RF qualification.
No private board or machine paths appear. See [capture provenance](../docs/audits/ROUTING_README_SCREENSHOTS_2026-10-23.md).

1. Select **Guard selected routes**. Keep **Via net** on the intended ground/guard net; it must differ from the signal nets.
2. Check one or more exact **Signal nets**, or select tracks in PCB Editor and click **Use selected PCB tracks**. Checked nets and captured track IDs are combined. **Ctrl+F** opens the full-name wildcard/fuzzy search with multiple selection.
3. Choose **Both**, **Left**, or **Right**, then set the via pitch and track-centre-to-via-centre offset. Left/right follow each stored track's start-to-end direction in the top board view; reversing a segment swaps its sides. Both is useful when a route contains mixed segment directions.
4. Preview. The selected routes are highlighted before placement; proposed vias and rejection reasons appear when the worker finishes. **Cancel planning** discards the entire pending result.
5. Apply only after checking the preview. All vias are through-vias on the explicitly selected guard net. No signal trace is rerouted or assigned a different net.

Straight tracks are supported. Arc and via targets are counted as unsupported/non-straight targets; they are never replaced by straight chords. A scope containing only unsupported targets fails explicitly. The offset does not override required copper clearance: a too-close candidate is rejected rather than pushed through another net.

The default preview reads a private copy of the **saved board**. Save working edits first, or explicitly enable **Include unsaved PCB edits (slower snapshot)** under advanced settings. Planning, board-context extraction and process termination occur outside the UI loop. Apply still checks the working board, source identity, saved project/rule files and current settings, and refuses a stale result. Unattached preview objects are never written into the PCB.

The installed package includes [offline help](help.html) with its workflow and limitations.

## Workflow

A save to the PCB or rules invalidates the current candidates. **Auto refresh**
runs the same settings on stable saved inputs. With auto refresh off, the window
reloads the board context and waits for Preview. **Locate guard routes in PCB**
selects the matching source routes in an IPC-launched editor. In the native
action it focuses the first matching segment.

1. Configure geometry and pad scope or target net.
2. Click **Preview**. The canvas and result table show accepted candidates and rejection reasons. Preview creates no PCB copper.
3. Inspect the result, then **Apply to board**. A named WayriCAD group contains the committed geometry. Run KiCad DRC before saving or manufacturing.

The optional **More → Review placement again** command rechecks the board snapshot and prepares the same geometry; it is not required before Apply. **More → Clear preview** discards unattached candidates. Settings changes invalidate the preview. Board changes require a new preview. Plugin Undo/Redo preserves a recoverable group; reopen the tool to find its existing named groups.

## Controls and checks

Choose a PCB net and square or staggered grid. Configure grid spacing, via diameter/drill, copper clearance, edge inset, and uniform or density profiles. Expand Area and exclusion settings to limit the rectangle, use selected-item bounds, or exclude footprints by reference.

By default candidates must fit completely inside filled target-net copper. Missing/unfilled target zones fail explicitly. Other-net copper and via keepouts are always excluded; same-net tracks and footprint envelopes have optional exclusions. The complete via radius plus clearance is checked against conservative obstacle envelopes, and vias remain inside the closed board outline, including cutouts. Too-dense grids and more than 50,000 candidates fail before modifying the board.

Guard mode additionally separates proposed vias from each other and rejects missing track IDs, empty scopes, invalid native-resolution dimensions and a guard net equal to a signal net. A spatial index narrows obstacle checks; native polygon containment and closed-chain edge distances preserve filled-copper holes. Saved netclass clearance floors are not weakened. Conditional/custom rules still require native KiCad DRC; a preview is not an RF shielding, signal-integrity or fabrication qualification.

The target-fill check requires full via-annulus coverage on **at least one** target-copper layer. It does not prove a connection on two layers, continuity to the intended ground port, or RF effectiveness. A native single-plane test produced `via_dangling` warnings even though every candidate cleared other copper. Provide the intended additional ground connections and run DRC; the planner does not silently add ground traces or waive these findings.

Guard candidate count is bounded by **50,000** and its default planning time budget is **15 seconds**. Both can be reduced; the time limit can be explicitly raised to at most 120 seconds. Exceeding either limit returns no partial placement. The result table shows at most its first 1,000 accepted candidates to keep large plans readable; the complete accepted set remains in the canvas and reviewed plan.

## Implemented methods and research basis

The planner is `StitchingPlanner` in
[routing.py](../wayricad_runtime/routing.py); the plugin window delegates to it
through [via_stitching_plugin.py](via_stitching_plugin.py).

| Method | Implemented geometry/workflow | Assumptions and limits | Validation evidence |
|---|---|---|---|
| Grid enumeration | Candidate centres scan the requested rectangle at the configured spacing. Square mode aligns rows; staggered mode offsets alternate columns by half a step. The dense-perimeter/sparse-interior profile omits alternating interior sites beyond three spacings from the rectangle boundary. Diameter, drill, spacing, edge inset and clearance are positive finite millimetres and cannot undercut saved manufacturing floors. | This is deterministic sampling, not density optimization. Rectangular scope and selected-item bounds do not imply target-copper coverage. At most 50,000 sites are considered. | grid retention, manufacturing floors and invalid-resolution cases in [test_guard_stitching.py](tests/test_guard_stitching.py); base grid checks in [test_routing_behavior.py](../tests/test_routing_behavior.py) |
| Signal-guard sampling | Each selected straight segment is parameterized by arc length. Sites are placed at the configured pitch, with left/right unit normals `(-dy, dx)/length` multiplied by the centre-to-centre offset. Bends/endpoints may produce duplicates; accepted sites are deduplicated and separated using full via diameter plus clearance. | Side is relative to stored segment direction, not an inferred signal-flow direction. Arcs are explicitly unsupported rather than replaced by chords. No via fence effectiveness, wavelength or return-current model is computed. | exact scope, both/one-side, diagonal and arc-refusal cases in [test_guard_stitching.py](tests/test_guard_stitching.py) |
| Board/zone containment | Closed native outline and filled-zone polygons are converted to rings with holes. A via is accepted only when its annular disk, plus required inset where applicable, remains inside the board and outside cutouts; target-fill mode requires the annulus inside at least one filled target-net polygon. Point-to-edge distance preserves holes rather than relying on a center-point test. | One-layer filled coverage does not prove a two-layer connection, plane continuity or a path to ground. Missing/unfilled target copper fails closed by default. | independent Python-vs-native hole-distance and filled-zone cases in [test_guard_stitching.py](tests/test_guard_stitching.py) |
| Obstacle screening | Cell-based spatial indexes prune footprint, track/via and zone candidates. Narrow-phase checks use native effective copper/hole geometry, via keepouts, other-net clearance, proposal-to-proposal separation and optional same-net/footprint exclusions. Rejection priority is deterministic and counts the first blocking category. | Conditional/custom rules that are not exposed through the native API still require DRC. Conservative envelopes may reject legal sites. | clearance, existing-via, proposal separation and rejection-order tests in [test_guard_stitching.py](tests/test_guard_stitching.py) |
| Bounded and atomic planning | Guard planning checks cancellation, candidate budget and monotonic deadline throughout polygon extraction and enumeration; any exceeded bound discards the complete plan. Preview objects remain unattached. Source/rule/settings fingerprints reject stale Apply; materialization creates only through-vias on the selected net in a recoverable group. | No partial fence is silently accepted. Through-vias always span F.Cu–B.Cu; blind/buried recipes are unsupported. | budget/cancel/source-custody and CLI round-trip tests in [test_guard_stitching.py](tests/test_guard_stitching.py); async discard/materialization in [test_guard_ui.py](tests/test_guard_ui.py) |

These lattice and normal-offset procedures are project-specific layout
heuristics, not a published RF via-fence synthesis method. KiCad's [PCB Editor
manual](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html#design_rules_checking)
is cited only for final design-rule/connectivity checking; it does not validate
shielding or return-path performance.

## Local preview

Primary choices remain visible; detailed dimensions and rejection tables are collapsed until needed. The clean, neutral canvas shows footprint outlines and references, real native pad polygons/rotation, existing copper, and generated geometry. A visible legend, millimetre scale, and coordinate orientation support review; the grid is optional and off by default. The resizable canvas supports wheel zoom at the cursor, drag to pan, double-click to fit, and via picking for coordinates. Pads, existing tracks/vias, zone outlines, and board edges provide context. Candidate copper and drill sizes use board units. Arc tracks currently appear as conservative bounding envelopes; native pads use their effective polygons; the IPC fallback uses supported padstack shapes. The canvas is a review aid, not a replacement for PCB Editor or DRC.

## Command line

Use KiCad 10's bundled Python so `pcbnew` is available. List JSON option names and actual project choices with `python -m wayricad_runtime.cli fanout settings --board source.kicad_pcb` (or `stitching settings`). Settings are a JSON object, for example:

```json
{"net_choice":"GND","pattern":"Staggered grid","spacing":2.5,"diameter":0.6,"drill":0.3,"clearance":0.2,"require_target_zone":true}
```

For a signal-guard plan, use the same commands with settings such as:

```json
{"mode":"Guard selected routes","net_choice":"GND","guard_nets":["/ADC/CLK_P","/ADC/CLK_N"],"guard_tracks":[],"guard_side":"Both","guard_offset":1.0,"spacing":2.5,"diameter":0.6,"drill":0.3,"clearance":0.2,"require_target_zone":true,"guard_budget":50000,"guard_timeout":15}
```

`guard_nets` contains exact signal-net names, not patterns. `guard_tracks` optionally contains exact saved track UUIDs; both scopes are combined. `net_choice` alone determines the generated via net. Dimensions are millimetres; `guard_offset` is centre-to-centre and `spacing` is pitch along each source segment. Near bends/endpoints, duplicate or too-close proposals are rejected. Arc targets and all other exclusions are recorded in `rejected`. The CLI's source/rule fingerprint and reviewed-candidate checks apply to this mode as well.

On public Marble, a dense FMC clock-pair check returned **zero legal sites** at the tested offsets with filled-copper, pad and trace guards enabled. That is an explicit placement limitation, not successful guard coverage. The synthetic filled-plane example above demonstrates the positive case; every real design still needs its own native DRC and return-path review.

```text
python -m wayricad_runtime.cli stitching plan --board source.kicad_pcb --settings settings.json --output plan.json --svg preview.svg
python -m wayricad_runtime.cli stitching apply --board source.kicad_pcb --plan plan.json --output routed.kicad_pcb
```

Plan is read-only and produces reviewable JSON plus an optional standalone local SVG. Apply recomputes and checks the reviewed geometry and board fingerprint, then writes a **new** `.kicad_pcb` file. It refuses source overwrites, existing destinations, empty plans, and stale or altered candidate geometry. The source remains unchanged.

## Compatibility

Native in-memory board tests, file round-trips, and hidden wx frame smoke checks run against KiCad 10. The suite also packages an IPC entry point for forward compatibility; supported geometry depends on the live IPC API. Unsupported capabilities fail explicitly. Live KiCad 11 behavior must be validated against its released runtime.


## Resize the workspace and find help

Drag the settings/board-preview divider to make room for net, grid and area/exclusion controls. Expanded settings scroll independently; inspect the accepted/rejected candidates before Apply.

Open [offline help](help.html) for the workflow and troubleshooting. See [readable windows, panels and tables](../docs/UI_ACCESSIBILITY.md) for resizing, complete-row reading and keyboard controls.

## Workspace shortcuts

Press F11 to expand the viewport or restore your panels. Press Ctrl+Shift+P or right-click the focus toggle to search visible controls. Type words from a label or tooltip, then use the arrow keys and Enter to move focus without running the action. In supported tables, Ctrl+Shift+Enter opens searchable row details and Ctrl+C copies selected rows. Search across columns and use Copy matching rows to copy the filtered table with headers.

[Ribbon, control search and side panels](../docs/USER_GUIDE.md#workspace-controls)

# WayriCAD Component Arranger

<img src="icon.png" width="64" height="64" alt="Component Arranger icon">

Use **Focus view** beside the board-side selector to enlarge the arrangement. **Exit focus** restores setup and the summary.

| Start here | Link |
|---|---|
| Download and install | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation guide](../docs/INSTALLATION.md) |
| First use | [Getting started](#quick-start) |
| Help | [Offline help](help.html) · [Compatibility](../docs/COMPATIBILITY.md) |
| Command line | `wayricad tools run component-arranger -- --help` |

CLI scope: Placement preview, validation and candidate output. The unified command requires the [suite CLI installation](../docs/TOOL_CLI_CATALOGUE.md); installing this PCM plugin alone does not install the complete CLI suite.

Arrange a chosen set of **unrouted PCB footprints** around a fixed anchor. Choose a schematic sub-sheet, a PCB group, wire-connected schematic clusters, or check parts yourself. Review the allowed area, original/proposed courtyards, projected connections and measured improvement before applying.

![Native Component Arranger preview](help-workflow.png)

This native synthetic six-part example reduces projected crossings from two to zero and net-MST length from 71.85 to 17.49 mm. It is a fixture, not a result promised for other boards. Dashed courtyards are original positions; solid outlines show the proposal; `[B]` marks bottom parts. The white outline is the anchor.

## Quick start

1. Save the PCB and matching project, including intended Board Setup changes. A valid closed **Edge.Cuts** outline and closed courtyards are required. Start with a small unrouted group.
2. Open **WayriCAD Component Arranger** from PCB Editor. Choose **Selected PCB parts / group**, **Schematic sub-sheet**, **Native PCB group**, **Schematic wire clusters**, or **Manual selection**. Search narrows the checked-reference list without clearing hidden choices.
3. Select the group and inspect its A/B/C labels. Check or uncheck its members. For wire clusters, adjust the drawn-wire threshold and review the updated groups. Label jumps are separate: explicitly confirm whether local or global label-linked clusters should be combined.
4. Click **Infer anchor and area**. The inferred anchor is normally a connected, high-pin-count part. Confirm it in the anchor selector or click a checked footprint in the preview. The anchor stays at its exact original position, side and angle.
5. Choose **Top**, **Bottom**, or **Top and bottom**, desired density and area width/height. The area stays centred on the anchor. Both sides use the same XY region. Default movable-part rotations are `0,90`; enter `0,45,90,135,180,225,270,315` to allow all 45-degree orientations. These are absolute board angles, not relative turns.
6. Review the capacitor section below. Click **Preview arrangement**. Wheel zooms, drag pans and double-click fits. The highlighted rectangle is a hard placement boundary. If no complete legal placement is found, original poses are retained; enlarge the area or reduce the selected group.
7. Inspect before/after crossings, net length, achieved density and warnings. **Validate native candidate** runs independent before/after native KiCad DRC and pad/via/zone connectivity checks on detached copies with matching saved project rules. No live placement changes during preview or validation.
8. **Apply reviewed placement** creates a board backup beside the source before moving footprints. Inspect the board, refill zones and run final DRC before saving. **Undo placement** restores that window's placement transaction. It is not PCB Editor's ordinary Undo; a backup survives closing the window. Undo restores complete native footprint data, including child fields and their identities. Saving or external edits can invalidate window history.

If the anchor or another fixed footprint blocks the search, the result
identifies the footprint, the conflicting placement boundary, keepout or
courtyard, and the rule. For footprints held fixed by existing routing, review
the listed pad numbers, nets and example contact UUIDs before changing the
scope. These details describe the placement screen. Run native checks to
validate pad and copper clearance.

**Locate anchor in PCB** focuses the confirmed anchor in the originating
editor. Selected PCB parts can be captured from footprints, their selected
pads, and native groups. Saved changes discard old proposals and retain
matching member and anchor UUIDs with the existing dimensions and placement
settings. Preview and validate the updated board before applying.

## Work around placed parts and move a finished block

1. Leave unrelated parts unchecked. They remain obstacles. To include a preplaced part in the study without moving it, enter its checked reference under **Keep checked parts fixed**, for example `J1, U2`. This leaves KiCad locks unchanged. Locked and copper-contacted parts stay fixed automatically. Fixed neighbours may extend beyond the search rectangle.
2. Arrange, validate and apply the local placement first. Select only the members of the finished block, then enable **Move checked parts as one rigid block**. Choose the anchor as the moving origin. Enter its requested absolute board coordinates in mm, for example `42, 31`. Increase the search dimensions for more travel.
3. Preview the translation. Grey outlines show nearby obstacles. The search tries the requested position first, then nearby samples in distance order. Check the actual anchor and offset in the summary. Each member keeps its side, rotation and relative position. An immovable member blocks the entire translation. A failed search keeps the original layout.
4. Run native validation before applying. Repeat for the next block. This moves footprints only, one block at a time. It does not move tracks, zones or group artwork. Route after block placement.

For CLI previews add `--hold J1 --hold U2` to an arrangement, or `--anchor U1 --block-at 42 31` to translate a completed selection. Use `--width-mm` and `--height-mm` together to set the search rectangle.

## What the controls mean

| Control | Behaviour |
|---|---|
| Group | A placement scope; no new KiCad group is created. Native group membership is retained. Non-footprint group items are not moved. |
| Wire threshold | Shortest length along actual drawn schematic wires between pins, in mm. It is not visual straight-line proximity or a routed PCB length. Unjoined wire crossings do not connect. |
| Label-linked clusters | Local/global jumps are shown separately and merged only after explicit opt-in. Parent/child sheet-port mapping, buses and implicit power connections remain warned limitations. |
| Area | Courtyard plus routing reservation must fit inside the rectangle, the actual board outline and its cutouts, outside obstacles/footprint keepouts. The plugin never silently expands a user area. |
| Density | Courtyard area divided by the enclosing occupied rectangle on each permitted side. A screening metric, not actual routing capacity. The search aims within five percentage points, then shorter connections; otherwise it reports the nearest sampled legal result. |
| Routing space | Effective native net-class track width plus clearance reserves space around selected courtyards. Native DRC evaluates the final materialized candidate; custom rules may reject a proposal. This does not prove pin escape or return-path continuity. |
| Side | Movable SMD parts may flip when allowed. Through-hole parts keep their original side and obstruct both sides. Anchor, locks and parts contacting existing copper stay fixed. |
| Crossings | Intersections between different-net straight edges of actual pad/net minimum spanning trees, projected in XY across both sides. This is a ratsnest proxy, not a count of routed shorts. |
| Pin attraction | Strength 0–10, default 1. Shorter saved schematic wire paths give stronger same-net pin attraction; 0 disables it. Preview and JSON show measured spring costs. |

The search prioritizes capacitor order, then fewer projected crossings, requested density tolerance, and the combined net/capacitor distance plus schematic pin-attraction cost. Zero crossings and more than 90% reduction are goals, **not guarantees**. Pin mappings and geometry can force crossovers. Results report measured counts, including zero-baseline cases, instead of calling every proposal an improvement.

## Schematic pin attraction

Saved drawn-wire shortest paths now also guide placement in every selection
mode when a matching schematic is available. A shorter schematic pin-to-pin path
gives that pair a stronger attraction. Candidate positions and rotations use
the corresponding PCB pad positions, so parts gather near their respective pins
rather than only around the anchor centre. Multi-unit mappings must identify
one component occurrence; ambiguous references or mismatched PCB nets are omitted
with a warning. Connections within one footprint do not create springs.

**Schematic pin attraction** defaults to 1; set it to 0 to retain the original
MST/capacitor objective, or increase it up to 10. The wire threshold limits the
drawn paths considered. CLI uses `--attraction-strength` and `--wire-mm`.
Label jumps, implicit power connections and graphical proximity do not create
spring links. High-fanout pins have normalized weights so power nets do not
dominate simply because they connect many parts.

The soft score adds `0.5 × strength × weight × PCB_pin_distance² / 1 mm`, where
`weight = 1 / (1 + schematic_wire_length / 1 mm) / maximum_endpoint_degree`.
This is a placement preference, not a physical spring or routed-length estimate.
Capacitor ordering, projected crossings, density priority and all existing
legality checks remain in force. Without usable schematic metadata, the original
PCB-net objective remains available. Bounded metadata omissions are reported.

Preview reports show spring count and before/after cost; CLI JSON also retains
pin numbers, nets, wire lengths, weights and schematic hashes. Root/child sheet
changes invalidate validation and Apply. Native DRC, reviewed Apply, exact
rollback and the fixed-anchor contract remain required.

## Bypass and decoupling capacitors

The engine identifies capacitor-like references/metadata and shared power-like net names. Inference is advisory: confirm the intended anchor power pin. Add overrides such as:

```text
C1=12, C2=12, C3=24
```

Each value is an **anchor pad number**, not a capacitor pin number. Only electrically shared-net capacitor pads are used for distance. The smallest known capacitance must have the smallest pad-to-pin distance within its assigned pin group; equal known values need no ordering. If the policy cannot be met, the search remains incomplete rather than accepting reversed order.

| Metadata | Interpretation |
|---|---|
| `100nF`, `0.1 uF`, `10 µF`, `4n7` | Explicit capacitance; converted to farads |
| `104` in an explicitly named capacitance-code/marking field | EIA code: 100 nF |
| `104` in an ordinary Value field | Unknown; no invented unit |
| Missing, contradictory or ambiguous values | Reported as unknown; ordering cannot be established for them |

Recognized capacitance/value fields are inspected using explicit-unit patterns and normalized aliases such as Cap Value and Nominal Capacitance. This does not infer a reliable capacitance from an arbitrary part number. Unknown values remain warnings. Value ordering is a requested placement policy, not a universal PDN design rule: package inductance, return vias, stackup and device guidance still determine the real bypass loop. Capacitor distance is a pad-distance proxy, not a loop-inductance calculation.

## Clearance and rule checks

**Preview** checks movable pads against the board outline, cutouts, neighbouring pads, tracks and vias for both individual placements and rigid blocks. It uses the larger applicable board minimum, net-class clearance and local pad or footprint reserve. It also reserves hole and drill spacing. Same-net copper is protected against new contacts. The search uses conservative pad and arc bounding boxes, combines inner layers and uses the largest via diameter across its span. It can reject a location that exact native geometry would allow.

**Validate** compares the original and proposed board with saved project rules, including the matching `.kicad_dru`, and refills zones in disposable copies. Save Board Setup first. Conditional rules and filled-zone clearance are checked here. A rejected proposal lists up to five native findings with rule details and item IDs when available. Adjust the target, group or search area and preview again. Apply stays unavailable until validation succeeds.

## Package handling and limits

| Package | Current handling |
|---|---|
| SMD passives, QFP, QFN | Actual native pads/courtyard, rotations, side permissions, routing-space reservation |
| BGA/LGA | Same measured geometry and pad-net objective; explicit escape/via-access warnings. No automatic dogbones, via-in-pad approval or routing qualification. |
| THT/connectors | Both-side obstruction, original side retained; locked/mechanical interfaces should remain fixed |

Bounds: 128 selected footprints, 512 selected plus relevant external pad endpoints, a finite pose-evaluation budget and finite passes. Endpoints are never silently discarded to fit a limit. Missing or malformed courtyards fail actionably. Other footprints use conservative courtyard/body obstacles. Three-dimensional component collisions, height and assembly access require separate mechanical review.

Parts already touching tracks, vias, zones or other footprints are held fixed. This tool does not rip up or move their attached copper. Existing tracks, vias, nets, references and UUIDs are preserved. A complete geometric proposal is **not** permission to Apply: native validation can still reject existing findings involving the group, new findings, excessive baseline reports, changed connectivity or stale inputs. It does not replace schematic parity checks or final routing.

Saved schematic groups are available from PCB Editor. Live selections in a separate Schematic Editor window are not exposed by this native action; use a sub-sheet, saved wire cluster or explicit references instead. Unsupported hierarchical port/bus/power semantics are reported, not guessed.

## Implemented methods and research basis

The implementation is a bounded deterministic heuristic, not a general PCB
placement optimizer. The authoritative method is in [engine.py](engine.py),
with saved-schematic grouping in [grouping.py](grouping.py) and native
materialization/validation in [native.py](native.py).

| Method | Implemented geometry and objective | Assumptions and limits | Validation evidence |
|---|---|---|---|
| Pose transform and legality screen | Footprint-local courtyard vertices are mirrored in local X for bottom-side placement, rotated, then translated in millimetres. Segment intersection, ray-crossing point-in-polygon and point-to-segment distance reject overlap, containment, edge contact and inadequate routing margin against the requested rectangle, board outline/cutouts, keepouts and fixed footprints. | Courtyards and 2D routing reservations are proxies; no 3D collision, pin-escape or field solution is performed. Multipart/concave polygons are supported, but malformed or self-intersecting input is rejected. | [geometry and transform tests](tests/test_engine.py), including rotated polygons, concave boundaries, holes and both sides |
| Electrical proxy | For each net, transformed pad centres plus retained external endpoints form a complete Euclidean graph. A deterministic O(pads²) Prim minimum spanning tree supplies total straight-edge length; intersections between different-net tree edges supply the projected-crossing count. This is the algorithm described by [Prim (1957)](https://doi.org/10.1002/j.1538-7305.1957.tb01515.x). | It is an XY ratsnest proxy across both sides, not routed length, short detection or proof of routability. | [`test_mst_known_length_and_crossings`](tests/test_engine.py) and external-endpoint/crossing-priority cases in the same file |
| Bounded placement search | Movable parts are ordered by package/courtyard difficulty. Each pass evaluates legal side/angle/grid poses, retaining deterministic target-adjacent and original poses. Large regions coarsen the grid so allocations stay within `max_candidates`; lexicographic scoring minimizes capacitor-order violations, crossings, density error beyond ±5 percentage points, then MST plus capacitor distance and schematic pin-spring cost. | This is project-specific greedy coordinate search with finite passes, not simulated annealing, analytical placement or a global optimum. Failure preserves every original pose. Density is courtyard area divided by each side's occupied bounding rectangle. | deterministic, infeasible, density, crossing-priority and resource-limit cases in [test_engine.py](tests/test_engine.py) |
| Capacitor policy | Explicit F/mF/µF/uF/nF/pF and embedded forms such as `4n7` are normalized to farads; three-digit EIA codes are accepted only from an explicitly identified code/marking field. Each capacitor is associated with an explicit or shared power-like anchor pad and scored by nearest same-net pad distance; smaller known values must not be farther away within the same anchor-pin group. | This is an explicit placement policy and pad-distance proxy, not a loop-inductance or PDN calculation. Ambiguous, contradictory and unitless ordinary values remain unknown. | capacitance parsing, target override and ordering cases in [test_engine.py](tests/test_engine.py) |
| Schematic grouping | Saved wire segments are split at endpoints, explicit junctions, pins and labels. Dijkstra shortest paths along drawn wire length form thresholded edges; union-find produces stable connected clusters. The shortest-path basis is [Dijkstra (1959)](https://doi.org/10.1007/BF01386390); label joins remain separate opt-ins. | Crossings without a junction do not connect. Bus members, implicit power connectivity and parent/child hierarchical pin mapping are deliberately not inferred. Optional symbol-origin proximity is marked non-electrical. | [test_grouping.py](tests/test_grouping.py), including T-junctions, non-junction crossings, hierarchy, mirroring and label opt-in |
| Native acceptance and custody | Preview is detached. Candidate copies undergo native connectivity and before/after DRC checks using matching saved project/rule inputs; source/rules/settings fingerprints reject stale Apply. Apply/Undo restore full footprint state with rollback and a backup. KiCad documents DRC as the board-rules and connectivity checker in the [PCB Editor manual](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html#design_rules_checking). | Passing the comparison establishes only the checks run; final refill, DRC, assembly and routing review remain required. | [test_native.py](tests/test_native.py), including real DRC, stale rules, exact restore and injected mutation failures |

The cited graph algorithms explain only the MST and shortest-path primitives.
The pose enumeration, scoring order, capacitor policy and geometric screening are
WayriCAD-specific heuristics; no published placement pedigree is claimed for
them.

## Command line

Use the matching KiCad native Python with `pcbnew`, or `wayricad-arrange` in an equivalent configured environment. Reports and output projects must use new filenames.

```text
python -m component_arranger_plugin.cli C:/Projects/Example/board.kicad_pcb --refs U1,C1,C2,R1 --anchor U1 --sides both --density 0.5 --width-mm 24 --height-mm 20 --report preview.json
python -m component_arranger_plugin.cli C:/Projects/Example/board.kicad_pcb --scope schematic --wire-mm 20 --list-groups
python -m component_arranger_plugin.cli C:/Projects/Example/board.kicad_pcb --scope schematic --group B --include-local-labels --capacitor C1=12 --validate --report checked.json
python -m component_arranger_plugin.cli C:/Projects/Example/board.kicad_pcb --refs U1,C1,C2,R1 --anchor U1 --angles 0,45,90,135,180,225,270,315 --output C:/Projects/Review/arranged.kicad_pcb
```

Omit area dimensions to size a suggested region from reserved envelopes and requested density. `--scope sheet` and `--scope native_groups` list/import those scopes. Label flags are explicit CLI authorization to merge those links. JSON includes original/result geometry, anchor, area, metrics, warnings, source hash and validation evidence. Export copies matching project/rules to the new basename; the original remains untouched.

## Installation and evidence

Install the **Component Arranger PCM ZIP** from the latest WayriCAD release with **KiCad Manager → Plugin and Content Manager → Install from File**, then restart PCB Editor. The package is independently versioned; no sibling plugin or IPC API is required.

See [offline help](help.html) and [validation evidence](https://github.com/wayri/WayriCAD/blob/develop/docs/audits/COMPONENT_ARRANGER.md). Windows/KiCad 10.0.6 is the native test target. Other platforms/versions require native verification.


## Resize the workspace and find help

Drag the vertical divider to widen the scrolling group/anchor settings, or the horizontal divider to enlarge the board preview or results summary. Confirm the highlighted area and retained anchor before applying a placement.

Open [offline help](help.html) for the workflow and troubleshooting. See [readable windows, panels and tables](../docs/UI_ACCESSIBILITY.md) for resizing, complete-row reading and keyboard controls.

## Workspace shortcuts

Filter names by substring or use * and ? for whole-name patterns. Separate alternatives with commas. Filtering keeps checked items. Press F11 to expand the viewport or restore your panels. Press Ctrl+Shift+P or right-click the focus toggle to search visible controls. Type words from a label or tooltip, then use the arrow keys and Enter to move focus without running the action.

[Ribbon, control search and side panels](../docs/USER_GUIDE.md#workspace-controls)

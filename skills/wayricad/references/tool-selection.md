# Choose a WayriCAD tool

Start with `wayricad tools list` and `wayricad tools show TOOL`. The IDs below are CLI catalogue IDs. The right column gives a useful entry point and cautions where a planned operation needs native review. The CLI may expose a report, preview, or validation subset. Read the installed version's command help and the corresponding plugin guide before relying on particular options.

| Tool ID | Plugin | Start here |
| --- | --- | --- |
| `assistant` | Assistant | Turn local requests into reviewed tool plans. Resolve missing endpoints and model inputs before starting a study. |
| `bom-studio` | Analytics Studio | Inspect BoM and board analytics. Check the selection and grouping before drawing conclusions about parts or copper. |
| `bulk-label-editor` | Bulk Label Editor | Discover labels and preview scoped replacements. Check the sheet and label scope before applying changes. |
| `component-arranger` | Component Arranger | Preview placement around a fixed anchor. Check the proposed courtyard and copper clearance and routing access in KiCad. |
| `copper-balancer` | Copper Balancer | Review copper distribution by layer and proposed balancing. Check the intended net and exclusions before placing anything. |
| `embed-3d` | Embed3D | Inspect model paths and portability. Confirm that model files may be copied or embedded where intended. |
| `extract-pins` | Extract Pins | Extract real connector pin and net assignments. Check row order, side, and physical mating orientation before generating labels. |
| `fanout-generator` | Fanout Generator | Preview a fanout style for the pad pattern and routing constraints. Review partial fanouts and run native DRC after any apply. |
| `harness-workbench` | Harness and Cable Workbench | Map endpoints and inspect physical pin assignments. Check cable connectivity against both intended connectors. |
| `heater-designer` | PCB / Foil Heater Designer | Compare trace geometry, resistance and power for the target supply. Review material assumptions and conductor limits. |
| `layer-counter` | Layer Counter | Preview physical copper-layer labels and zone keepouts. Check physical ordering and lower-half mirroring on the target stack. |
| `manufacturing-readiness` | Manufacturing Readiness Manager | Run readiness checks for a saved release candidate and retain actionable findings. Verify critical limits against the actual manufacturer. |
| `mechanical-check` | Mechanical Check | Review assembly geometry, clearances, and model coverage. Record missing models and inspect collisions in the supported view. |
| `planar-magnetics` | Planar Magnetics & Actuator Workbench | Synthesize or screen windings with explicit material, geometry, and excitation. Select the relevant model and report its limits. |
| `portable-web-export` | Portable Web Export | Build a local KiCad WebView review bundle. Inspect included board data and markup before sharing. |
| `project-fusion` | Project Fusion | Compare project inputs and preview the fusion or separation plan. Review references, hierarchy and board identity before applying. |
| `protocol-constraints` | Constraint Studio | Review or stage protocol-oriented constraints. Use native KiCad checks after applying reviewed rules. |
| `quick-emerge` | Quick EMerge (beta) | Define the EM region, excitation, return and outputs. Verify available backend, model scope, and solved result coverage. |
| `quick-pi` | Quick PI | Model power delivery with explicit excitation, independent load groups and applicable returns. Match DC, AC or transient setup to the question. |
| `quick-therm` | QuickTherm | Enter dissipations and thermal paths, solve the declared environment, and inspect board, model and probe evidence. |
| `review-comments` | Review | Open a review or navigate to revision-bound PCB and schematic comments. Keep draft and publication decisions separate. |
| `signal-integrity` | Quick SI | Select the actual routed endpoints, trace tuning context and reference path. Check model coverage before interpreting loss, impedance, skew or an eye. |
| `silkscreen-label-placer` | Silkscreen Label Placer | Preview reference-only placement and unresolved cases. Preserve manual artwork unless requested otherwise and run native DRC. |
| `trace-impedance` | Trace RLC / Impedance Analyzer | Inspect sections and coverage before using R, L, G or C. Verify where geometry, stackup, line models and return assumptions came from. |
| `trace-refiner` | Trace Refiner | Compare before and proposed tracks and any centering repairs; require native clearance and connectivity evidence before application. |
| `variant-manager` | Variant Manager | Compare variants and assembly intent for the selected scope. Preserve source data while reviewing a candidate. |
| `via-stitching` | Via Stitching | Preview stitching or guarding for specified nets and layers. Check copper contact, applicable drilling limits and native DRC. |

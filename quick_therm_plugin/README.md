# <img src="resources/icon-96.png" width="48" height="48" alt="QuickTherm icon"> WayriCAD QuickTherm

[Web quick start for KiCad PCB thermal simulation](https://wayri.github.io/wayricad/quicktherm/)

## Enclosure cooling

Run a saved-board thermal study, then choose **Enclosure**. Compare a horizontal board in an isothermal still-air enclosure with vacuum cooling through two candidate chassis contacts. Toggle projected radiation and inspect the reported energy balance. Use the 3D window to switch materials, focus on parts or contacts and display the air slice. File → Save study and report writes local JSON and HTML.

This independent steady estimate uses the last run’s component powers, isothermal footprint envelopes and a sheet with equivalent copper. It excludes detailed pad, via, STEP, heatsink and trace-loss geometry. Check grid sensitivity, convergence and contact clearances. The existing detailed thermal workflows remain separate.

Enter the grid pitch in mm, wall temperature in °C and equivalent number of continuous 35 µm planes. The default 10 K/W package-to-board resistance applies only where a board-path resistance is unavailable. Each source is one isothermal block one grid cell tall. The board is one cell thick for air exchange. In-plane sheet conductance uses 390 W/(m K) for copper and 0.3 W/(m K) for laminate. Projected emissivity is 0.9. Keep component bounds separate at the selected pitch. Each vacuum trial shares the total W/K equally across two clipped 5 mm squares. Contacts are candidates only. The report lists PCB coordinates.

To replay the exported study with default settings run `wayricad-enclosure study.json new-folder`. Use `--vacuum --budget 0.5` for a chassis sweep. Match `--pitch`, `--planes`, `--ambient`, `--resistance` and `--no-radiation` to cooling.json for other settings. Native and CLI runs need Numba for airflow. Inspect cooling.json for the convergence flag, residual and individual package temperatures. The CLI also writes field.npz. A return code of 2 indicates incomplete convergence or invalid arguments.

## Compare stored samples

In the saved simulation viewer, click two known samples to mark A and B and read B minus A. The third click starts a new pair. Switching plots or frames clears the markers and retains the probe table.

## Junction headroom in reports

Enter or map minimum and maximum junction limits on Components, then export the report. Mapped junction limits are ranked by the smaller available margin (Tj minus minimum or maximum minus Tj). A negative margin in kelvin means a violation. For transient studies, review the worst stored margin, its time, the first sampled violation and frame coverage per part. A violation at any stored frame flags the report even after cooldown. Missing junction data, body-only estimates and invalid limits cannot establish compliance. Shorter frame intervals may reveal missed excursions. This report check leaves the steady-state checks in the JSON and CLI unchanged.

## Quick start

1. Open **Components** and enter dissipated watts for the heat-producing parts.
2. Click **Run**. Ambient starts at 20 C and can be edited; **Setup** is optional.
3. Inspect the board temperatures, probes and heat balance.

From the launching PCB Editor, select footprints or pads and click **Use PCB
parts** to set the included thermal sources. Exact saved references and existing
power values are retained. After saving the PCB, project or custom rules,
QuickTherm refreshes the component inventory and clears previous thermal results.
Use **Reload saved PCB** to retry a failed refresh. Analysis uses saved inputs.

**Automatic setup** is on by default. Each run selects the built-in layered
model when a supported saved physical stackup exists, otherwise an explicitly
labelled thin-sheet screen. It enables automatic meshing and fills blank
starting material/ambient values without replacing entered values. No CalculiX
installation or package thermal resistance is needed for this board screen.
The illustrative defaults below remain assumptions, not measured properties.

Choosing a model or manual mesh turns automatic setup off. Existing saved studies
without an automatic-mode flag load as advanced studies, preserving their model
and mesh choices. Re-enable **Automatic setup** to return to the simple workflow.
Unsupported layer-dependent studies, unknown selected powers and conflicting
physical boundaries still stop with an explanation rather than changing physics.

### Solver setup and recovery

Click **Run** with no selected sources to include all available valid saved or
edited power inputs automatically. Unknown/invalid powers are excluded and the
included scope remains visible. An explicit nonempty selection is preserved:
missing power on selected parts opens Component inputs rather than dropping
those parts. If no power is known, enter watts for the heat-producing parts,
then Run. Automatic geometry-based meshing and supported saved stackup selection
remain the defaults. No package resistance is required for board temperatures.

The built-in thin-sheet and multilayer solvers do not require CalculiX. The
multilayer solver now equilibrates its sparse conductance matrix, refines linear
solutions when needed and checks their backward error. Radiation steps are
damped to avoid rejecting a valid equilibrium because of an oversized first
Newton step. These are numerical robustness improvements, not new CFD physics
or a substitute for mesh convergence and measured validation.

Compatible zero-resistance fixture contacts in the same mesh cell are combined.
Their shared reaction is counted once in the heat balance; individual contact
heat flows remain **Unknown**. Conflicting temperatures still stop with an
actionable mesh/contact message. A failed run no longer retains an
"Analysis running" message in the results panel.

For optional **CalculiX 3D steady conduction**, Windows x64 first-run setup
downloads the official 2.23 static solver (59 MiB), verifies pinned SHA-256 hashes,
checks that it launches and installs it atomically in a user-local cache. It
does not modify KiCad, the system PATH or an existing user-selected solver.
Gmsh is prepared by the existing managed scientific runtime. Subsequent runs
reuse the verified solver. Source and provenance are retained in the cache.

Offline: use **Locate CalculiX**, `--calculix-exe`, or `WAYRICAD_CCX`.
`--no-solver-install` disables automatic downloads. Linux/macOS users currently
install ccx with their OS package manager and select its executable.
`WAYRICAD_SOLVER_CACHE` selects the managed solver cache location. A corrupted
cache is rejected, not silently overwritten. No alternative engine is silently
substituted for a requested CalculiX run. CalculiX mode retains its existing
geometry/contact limitations and explicit lower-face boundary requirements.

Upstream: [CalculiX downloads, source and license](https://www.dhondt.de/).

**Introduced in 4.8.3:** Files now opens an explicit volumetric
current/Joule/heat study using the same numerical kernel, construction format
and offline 3D viewer as Heater Designer and Quick PI. CLI:
`wayricad-therm --thermoelectric-3d study.json --output result.json --html report.html`.
It supports declared Seebeck/Peltier coupling, not guessed alloy coefficients.
This is separate from the existing thin-sheet/layer-resolved board models;
opening the window does not automatically convert the current board to voxels.
See [model scope and help](../wayricad_runtime/THERMOELECTRIC_3D.html).

**Simplified starting workflow (4.8.3 source update):** choose parts and
enter their dissipated power and ambient, then Run. Board screening is enabled
by default. A usable explicit saved stackup selects the copper-layer model;
otherwise the first run uses an explicitly labelled thin-sheet screen without
inventing layer thicknesses. Automatic mesh sizing is enabled. STEP models are
optional visualization and are off by default, not a prerequisite for solving.

Starting material/boundary assumptions remain editable in Setup: dielectric
conductivity 0.3 W/(m K), copper 385 W/(m K), via plating 0.025 mm, emissivity
0.9 and still air. These are illustrative inputs, not values measured or
inferred for your board. Thin-sheet effective conductivity starts at 0.3 W/(m K)
and does not resolve copper layers. Review these assumptions for quantitative work.

For a partly populated board, **Components > Include known power** explicitly
replaces the run scope with valid known powers, including true zero. Unknown
power is excluded, never assigned zero. Every included source still needs power.
Missing RthetaJB leaves **junction temperature unknown**, but does not block the
board field. The status now separates modeled power sources from available
junction estimates. Saved user-selected advanced models and values are retained.

Native verification uses the unchanged public demo, only C1=0.25 W, C2=0.5 W
and ambient=25 C, no package resistances. The automatic fallback screen
converges with a 2.22e-16 W heat-balance residual; this is execution evidence,
not measured temperature accuracy. Reproduce with a complete wx/Matplotlib
desktop interpreter and the installed KiCad worker:

```text
python tools/verify_quick_therm_quick_start.py --worker-python "C:/Program Files/KiCad/10.0/bin/python.exe"
```

| Step | Action |
| --- | --- |
| 1. Prepare inputs | Save the PCB and use **Components** to choose parts and review their power inputs. |
| 2. Run and inspect | Choose **Run**; automatic setup selects a supported board model and mesh. Inspect views and probes. |
| 3. Optional advanced study | Open **Setup** to change cooling, materials, model or time settings. Explicit model/mesh changes leave automatic mode. |
| 4. Keep the study | **Files** saves or loads setup and simulation data separately and exports reports. |

[Latest release](https://github.com/wayri/WayriCAD/releases/latest) ·
[Complete thermal guide](QUICK_THERM_USER_GUIDE.md) · [Thermal model and limits](QUICK_THERM.md)

**Newer saved boards:** read-only analysis uses a strict private conversion for
boards newer than KiCad 10. The launching editor supplies its matching CLI;
standalone runs can select it with `KICAD_CLI`. Unsupported conversion stops the
run. The original PCB, project and rules stay unchanged; converted results retain
their source and converter provenance. This does not establish editing or DRC
equivalence. Reload and rerun after source, rules or converter changes.

**Board-first workspace:** the board view opens with **Setup** and **Details**
closed. Use **Components** to choose parts, **Setup** for materials/cooling/time,
and the always-visible **Run** action to solve. **Files** contains separate
setup and simulation Save/Load actions, report and Blender exports, and the
dissipation Sankey. **Focus view** hides open panels and
restores their previous widths; narrow windows show one sidebar at a time.
Top, Bottom, 3D, Fit and time playback stay beside the viewport.

![QuickTherm board-first workspace](help-viewport-first.png)

The native screenshot reopens the public saved thermal example with illustrative
inputs; it is not a new solve or hardware measurement. At a 1280 × 800 window,
the canvas increased from 560 × 447 to 1244 × 560 pixels. See
[viewport capture details](VIEWPORT_LAYOUT.md).

**Thermal material library:** in the board heat-model controls, use **Dielectric
material…** or **Copper material…**. Review the preset's source and conditions,
check the conductivity/capacity properties to apply, and edit known overrides.
Opening the picker changes no settings. Applied values retain their evidence;
manual changes invalidate that selection and previous simulation results.
[Available references, units and limits](../docs/THERMAL_MATERIALS.md).

**Material + ambient defaults…** in Setup previews the suite's known
illustrative conductivity, heat-storage, surface, plating and environment inputs
together. It fills blanks while retaining loaded or edited values; an explicit
replacement option applies the preview to existing fields too. **Apply starting
ambient to all temperature inputs** updates ambient, initial, enclosure and
lower-face temperatures together while retaining edited material properties.
With both replacement options off, only blank fields change. Review these
starting assumptions before solving; missing material/package evidence stays
unknown. Material pickers populate all known supported properties and reopen with
the previous selection and overrides.

**Setup and simulation files:** **Save setup…** and **Load setup…** retain
editable inputs separately from results. **Save simulation…** opens a filename
and folder chooser starting in the saved PCB project directory; **Load
simulation…** opens the chosen complete numerical record read-only without
solving again. Source evidence and all stored samples remain in the JSON.
[File workflow, supported setup fields and CLI](../docs/PROJECT_RESULTS.md).

Save two runs with **Save simulation**. Open the newer archive with **Load simulation**, then select **Compare runs → Choose baseline**. Compare converged thermal networks or completed transients at matching frame times. Signed changes show the open value minus the baseline. Check the board digest and assumptions before attributing differences to the layout. [Comparison guide](../docs/COMPARE_SAVED_RUNS.md)

**Saved results (updated source):** **Save results** writes HTML, complete
numerical JSON and a portable `.pocket-kivi.json` companion. Available computed
grids and time frames are retained, including unknown cells. The companion is
bound to the saved PCB used by the analysis.
[Export workflow, CLI and limits](../docs/POCKET_KIVI_EXPORT.md).

**Blender visualization (updated source):** after a supported result, choose **Blender…** to export geometry and fields, with computed-frame animation where available. [Export workflow and limits](../wayricad_runtime/BLENDER.md).

![QuickTherm saved transient frame](help-saved-simulation.png)

Saved public-example data in the native read-only viewer; [capture details and loading limits](../docs/PROJECT_RESULTS.md#saved-viewer-examples).

## Start here

| Need | Open |
|---|---|
| Detailed instructions for every workflow | [Complete user guide](QUICK_THERM_USER_GUIDE.md) · [Offline HTML edition](QUICK_THERM_USER_GUIDE.html) |
| Find an individual control | [Control-by-control reference](QUICK_THERM_USER_GUIDE.md#control-reference) |
| Follow public-board tutorials | [Marble steady and transient](QUICK_THERM_USER_GUIDE.md#marble-worked-example) · [White Rabbit thin sheet](QUICK_THERM_USER_GUIDE.md#white-rabbit-worked-example) |
| Reproduce a complete setup | [Marble transient JSON](studies/marble-transient.json) · [White Rabbit JSON](studies/white-rabbit-thin-sheet.json) |
| Install or update | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation](../docs/INSTALLATION.md) |
| Choose component inputs | [Native workspace](#native-workspace-and-component-inputs) |
| Run a known example | [Reproducible example](#reproducible-example) |
| Top, bottom, 3D and probes | [Interactive views](#interactive-views-and-time-evolution) |
| Automation and help | [CLI catalogue](../docs/TOOL_CLI_CATALOGUE.md) · [Offline help](help.html) |
| Equations and applicability | [Solver methods](#solver-methods) · [References](#references-and-research) |

1. Save the PCB, open QuickTherm and choose the component-input fields. Review
   power, thermal resistance, temperature limits and included references.
2. Select the thermal model and explicitly review materials, ambient and cooling
   assumptions. Inspect the recommended mesh and its budget warnings.
3. Run, then inspect top/bottom geometry, component temperatures and model
   coverage. Add probes and export HTML/JSON. Unknown inputs remain unknown.

**3.6.28** batches inventory updates and fixes selected/hovered component labels
so they do not leave duplicate annotations. This changes interface behavior,
not the thermal equations. [Measurements and remaining limits](../docs/audits/SUITE_RESPONSIVENESS_2026-10-23.md).

### Guided heating study

After reviewing **Component inputs**, open **Heating study…** on Board + results.
The guide lists included source watts and unknown sources, retains the selected
cooling environment, and offers **Steady state** or **Time-varying board heating**.
It does not infer heat paths or change material/cooling values. **Apply setup**
retains the choices; **Apply and run** follows the normal validation and worker.

Time inputs accept seconds, `100 ms`, `2 min` or `1 h`. Review volumetric heat
capacities and initial temperature; existing capacities are illustrative. The
live advice bounds stored frames, integration intervals and nodes per frame
under the five-million-value budget. Schedule events can add computed states;
the solver checks the exact mesh/timeline limits. **Use 100 playback intervals**
is an explicit convenience choice, not a convergence claim. Refine space and
time separately. Narrow dialogs scroll vertically and retain readable fields.

![Native heating-study guide](examples/quicktherm-heating-study.png)

This actual native KiCad 10.0.6 / wxPython 4.2.2 dialog reads the unchanged public
`thermal-demo.kicad_pcb` (SHA-256
`1cfc57ddd9bb546f22ad6984c961ce0745ec1c0f7b9203f749574ade49c9c3ee`). Four included
sources total 1.05 W. The example requests 10 s, 0.1 s maximum step and 0.1 s
stored frames; C2 switches off at 4 s. The shown capacities/cooling are declared
illustrative inputs. This is a setup capture, not a solved temperature result.
The image is an opaque native client-area capture, with no private path or
identifier redaction needed.

**Power steps…** now accepts actual **Initially W** and **After W**, rather than
requiring mental multiplier arithmetic. Leave switch time blank for constant
power. Watts convert to the existing source multipliers without changing base
component powers. A zero/unknown base cannot supply positive scheduled power;
enter it in Component inputs first. Applying this editor chooses held steps.
Existing multi-event profiles are retained and directed to **Advanced schedules
+ sinks**, where linear ramps and multiple events remain available. Imported PI
losses stay fixed unless explicitly scheduled by source ID.

The separate independent-component RC transient report now provides per-unit
peak/final temperatures and explicit limit status, a sortable/searchable summary,
exact stored-time selection, row-to-trace selection and pinned sample probes.
Missing limits say **NOT EVALUATED**. This lumped RC screen is distinct from the
native spatial board transient; its report does not add copper-field physics.

## Current native previews — 3.6.38

**Review saved inputs**

![QuickTherm current component inputs](examples/quicktherm-input-3.6.38.png)

Four sources are included; the two mounting footprints remain excluded.
This input-table capture precedes the solve.

**Inspect the 3D board field**

![QuickTherm current 3D thin-sheet screen](examples/quicktherm-3d-3.6.38.png)

**Compare both faces and component temperatures**

![QuickTherm current paired top and bottom views](examples/quicktherm-paired-3.6.38.png)

Actual native captures from `thermal-demo.kicad_pcb`: 1.05 W total, 20 °C ambient,
assumed 35 W/(m·K) sheet conductivity, emissivity 0.8 and 10 m/s airflow.
The automatic mesh used 600 cells. Both faces show the same approximate
midplane field, with the back view mirrored; this example has no bottom-side
footprints. Component junction estimates use the declared RθJB paths, not
internal package gradients. STEP loading was off; the outlines/markers are not
loaded component solids. These are illustrative model results, not measurements.
[Current capture provenance](../docs/audits/QUICK_TOOL_VISUALS_3.6.38.md).

Earlier [input](examples/quicktherm-input-3.6.28.png), [3D](examples/quicktherm-3d-3.6.28.png) and [paired](examples/quicktherm-paired-3.6.28.png) captures remain available with their [original provenance](../docs/audits/README_GALLERY.md#23-october-2026-refresh).

Large-board HTML exports keep three printable plots: top, bottom and component temperatures. The interactive board, every computed layer, 3D view, cursor/probes and complete JSON remain available. This bounds printing work on boards with hundreds of components or drills. Use `--extended-report-snapshots` to also render static 3D, contours and all layer snapshots; that export can take much longer. Numerical mesh resolution and results are unchanged.


Component-only results also export HTML/JSON when no board heat model was run.
The report retains the component estimates and marks board-field and mesh
acceptance evidence as unavailable.

QuickTherm is an independently installable KiCad PCB Editor plugin for read-only thermal screening with steady-state and scheduled spatial transient models. It has its own PCM package, toolbar action, native window, icon, command-line interface and HTML/JSON export. It does not require Quick PI to be installed.

The separate `wayricad-therm-transient` command runs an explicitly parameterized, four-board lumped RC transient screen. It uses saved-board source hashes and KiCad reference checks, a declared fan P–Q/system operating point or prescribed-flow sensitivity case, explicit serial or parallel-passage airflow topology, optional package/body and isolated-sink paths, and ohmic R(T) loss feedback. The parallel model warms air from high X to low X within each board and retains a user-entered passage flow split; it is not CFD. See the [transient model guide](TRANSIENT_MODEL.md) for the input contract and limitations. This lumped workflow remains separate from the spatial board transient described below.

For the separate steady multilayer model, set `"source_refinement_factor": 2` inside `thermal_network_settings` to subdivide rectilinear cells near mapped footprint sources. A CLI JSON config can also include `"mesh_acceptance": {"grid_cells_long_axis": [24, 48, 80], "maximum_change_c": 0.1, "minimum_source_cells": 4}`. The solver repeats the same saved geometry on increasing grids and reports PASS/FAIL from the two finest component, source-peak, layer-peak and spatial-field temperatures, numerical balance and effective source-contact coverage. An optional phase-shifted solve exposes grid sensitivity. A failed or absent mesh gate must not be read as a converged local hotspot result. Source-aligned refinement is a rectilinear screening mesh; it does not resolve package-to-copper contact geometry or qualify physical hotspots.

### Native workspace and component inputs

**Automatic mesh** is on by default in the native board setup. A run reviews the
saved board dimensions, scoped heat-source bounds, selected pad/fixture contacts,
barrels and copper-region bounds, then chooses a base grid and nonuniform local
intervals for the multilayer finite-volume model. Heat sources and contacts take
priority over tiny barrel/material targets when the budget is tight. The result
shows the actual X/Y cells, minimum/maximum cell sizes, omitted regions and unmet
targets in the setup sidebar, HTML report and JSON evidence. Uncheck the option
to retain full manual control of the long-axis cells and existing source refinement.

For CLI/config and job requests, set `"mesh_mode": "auto"` inside
`thermal_network_settings`, or use `--config study.json --auto-mesh`.
`--mesh-mode manual` restores the explicit `grid_cells_long_axis`. Automatic
base grids use 24–64 long-axis cells, with up to four midpoint-refinement passes,
at most 511 intervals per axis and a default budget of **50,000 cells summed
across all layers**. `auto_mesh_max_layer_cells` (1152–150000) and
`auto_mesh_max_refinement_passes` (1–4) may be reviewed explicitly. Storage/sink
nodes still count against the solver's existing 150,000-node hard limit. At most
2048 feature regions drive sizing; omitted/unmet features remain explicit.

This is geometry-based sizing, not field-error adaptivity, contact qualification
or proof of mesh convergence. Region bounds do not resolve rotated trace width,
plated-wall thickness or package solids. Existing copper face connectivity and
hole/annulus checks still apply. Thin-sheet mode recommends a **uniform** grid;
CalculiX/Gmsh 3D sizing remains manual. Transient playback keeps one spatial grid
and does not remesh at every frame. Explicit `mesh_acceptance` grid sweeps retain
each requested base grid, scale local targets with that grid, and reject identical
actual meshes; spatial and time-step convergence remain separate checks.

QuickTherm opens maximized with two tabs: **Component inputs** and **Board + results**. The input table scans saved values and shows every component's power, RθJA, RθJB, RθJC, temperature limits, source and status. Edit numeric cells to add or override values. **Select all**, **Select none**, search and **Include visible** control the scope; filtering preserves checked hidden rows. **Restore saved row** removes overrides. Blank values remain unknown, and the PCB is unchanged.

RθJB is always editable. A physical board study without virtual heatsinks needs known power, reviewed material/boundary settings and optional RθJB; it does not also require RθJA. A known RθJB gives `modeled board site + power × RθJB`; missing RθJB leaves the package junction and its limit check unknown. The independent air screen still requires RθJA, and virtual heatsink screening uses RθJC and declared sink paths. **Field mapping…** maps nonstandard property names or resolves ambiguous aliases. The default **Scanned values + edits** combines saved inputs with explicit overrides; **Saved fields only** ignores table overrides.

The board tab keeps compact setup at the left and **Details**, **Results** and **Probes** at the right. Hide either side for more viewport space. **Top**, **Bottom**, **3D**, **Fit**, field/time selection and probes stay above the board. The native viewport removes graph axes; exported scientific plots keep units and axes. In 3D, drag to orbit, Shift-drag to pan and wheel to zoom. Saved contours and drilled voids stay open; unknown field cells remain blank. A thin-sheet field is shown once at the board midplane, and layered fields retain their declared depths. **STEP models** loads real saved component shapes with KiCad CLI and FreeCAD; native and offline views retain their placements, offsets, scale and rotation. Missing models remain explicit footprint outlines and are listed in the report. Select or hover over a part to see its temperature; labels stay sparse.

On Windows, net, terminal and settings dropdowns open wider than the sidebar
when needed. Hover over the closed control to read the complete selected value
and its help text. Filtering and programmatic selection keep exact names. Other
platforms retain native popup sizing and the same full-value tooltips.

### Component heating and copper losses

Setup inputs fit the available sidebar width. Long field names remain selectable,
labels wrap, and expanded sections scroll vertically.

**Lead / solder contacts…** in the setup sidebar adds explicit physical package-to-pad paths. Select a saved copper layer by name and enter the pad number, axial dimensions and reviewed material conductivity. Repeat a Path ID for lead and solder segments in series; different IDs are parallel contacts. Cylindrical pins, rectangular leads and symmetric truncated spherical BGA balls are supported. Solder alloy, wetting, neck size and package properties are never inferred from STEP appearance or pad diameter. [Equations, input examples and model limits](../docs/PACKAGE_CONDUCTION.md).

For each contacted part, enable **Component heating · R / C…** and declare whether its endpoint represents body or junction temperature. Physical paths replace aggregate R and the single-pad proxy: R is 0 in that table. Clear overlapping RθJB values; place reviewed internal/interface resistance in the explicit path, rather than adding a complete datasheet RθJB again. Steady studies may use C=0; transient studies need a positive reviewed heat capacity. The solver connects each path to its saved pad copper face, retains pad/barrel conduction and solves signed heat sharing. Selected-part details and HTML/JSON reports show each path's resistance and heat flow. Missing/ambiguous pads, duplicate ownership and unresolved annuli reject the study.

PI import retains contact I²R heat separately from planar/barrel copper losses. Configure matching thermal paths with the same identities, pad faces and segment geometry before running. Constant-property massless segments allocate joint heat conservatively to package and board endpoints; series lead/solder paths use their thermal-resistance midpoints, rather than assuming equal heat splitting. Extra lumped interface/internal resistances have unknown heat location and reject joint-heat transfer; represent such a path with reviewed material segments. Component dissipation remains a separate input, entered once. This is a fixed-operating-point transfer: imported contact heat does not re-solve electrical currents or material properties during playback. These paths do not currently participate in Quick PI's separate electrothermal feedback model.

Under **Component heating · R / C…** in the setup sidebar, enable individual sources and enter reviewed thermal resistance (K/W), heat capacity (J/K), body/junction meaning and optional initial temperature. Dissipated component power enters that storage node once, then flows through the declared contact resistance to the board or virtual sink. An optional contact pad uses saved copper geometry; blank uses a footprint bounding-box proxy. Optional exposed area (mm²), convection h (W/m²/K) and emissivity must be entered together to include direct package cooling. Vacuum requires h=0. Missing surface inputs do not imply a cooling boundary. Body temperatures leave junction limits UNKNOWN. A junction RC is a declared equivalent thermal model, not proof that the entire body shares the die temperature.

**Board heat model → Import PI copper losses…** reads a solved Quick PI 2.5D JSON report from the exact saved board. It verifies feasible operation, stackup, planar and via I²R watts, then deposits losses conservatively into the physical copper cells. Via segments use half power at each endpoint through the retained, resolved contact stencil. Unsupported cutouts, drill intersections, missing lands or unresolved coarse contacts reject the transfer; refine the model instead of accepting lost heat. Component branch and delivered load power are separate: enter actual dissipated component watts in Component inputs, avoiding duplicate heat. Clear imported losses before changing the operating point. Copper-only studies can run with no selected component sources.

STEP supplies geometry, not material properties. Each enabled RC part has one computed temperature; internal solid gradients, die/package multilayer structure and radiation view factors are not resolved. Imported copper losses stay fixed during playback unless explicitly scheduled by their source IDs; use Quick PI's electrothermal studies for coupled current/resistivity/temperature feedback. Refine space and time and compare suitable measurements before treating a local peak or heating time as accurate. See [component heating validation](../docs/audits/QUICKTHERM_COMPONENT_HEATING.md).

![Real STEP models with computed component heating](examples/quicktherm-component-heating.png)

This native capture uses the public demo, two validation STEP boxes and real library capacitor/connector models. The assumed component RC values and board stackup demonstrate heating playback; gray parts have no declared temperature. The [component heating audit](../docs/audits/QUICKTHERM_COMPONENT_HEATING.md) records the inputs and verification.

![Editable scanned component inputs](examples/quicktherm-input-3.6.38.png)
![Interactive 3D thermal workspace](examples/quicktherm-3d-3.6.38.png)

These native Windows/KiCad 10.0.6 captures use the public thermal demo with four invented power sources. The 3D field is a thin-sheet result using assumed 35 W/(m·K) conductivity, 0.8 emissivity and 10 m/s airflow. It demonstrates the workflow, not measured temperatures or a qualified hardware model. The screenshots contain no user project data or private paths.

### Interactive views and time evolution

After a run, **Dissipation Sankey…** opens an offline, hoverable diagram in your
browser. HTML reports from the UI and CLI always include the same diagram:
individual components on the left flow into **Total known dissipation** on the
right, in watts. Retained copper and package-contact I²R sources appear separately;
component watts, imported Joule losses and heat-balance totals are not added twice.
Known zero-power sources and unknown/excluded parts are listed explicitly.
The total covers only known scoped sources at the saved steady/reference operating
point; it is not heat-transfer routing, transient heat storage or proof that all
board power has been captured. It does not change when playback selects a frame.

Component labels appear only for the selected part or the part under the pointer in the main map, paired top/bottom workspace and 3D overview. Selection keeps one label visible; hovering another component shows one temporary label, which clears when the pointer leaves. Hovering does not reset the view or change component selection. Unknown junction temperatures stay unknown.

Choose Top, Bottom or 3D. The 3D view fits the full board and loaded parts as the camera orbits and the window resizes. Drag to orbit, Shift-drag to pan, and use the wheel to zoom. Fit restores the whole scene after a manual pan or zoom. Hover over a board cell or component. Click with Probe enabled to pin a board reading. Values follow the selected field and stored time frame.

Use the STEP selector above the board to choose **STEP: Analyzed parts**, **STEP: All parts** or **STEP: Off**. The default loads saved models for the analyzed parts through KiCad and FreeCAD. **STEP: All parts** includes other available board models while prioritizing analyzed parts within the mesh and display budgets. Switch scope after a solve to update the display without recomputing temperatures. Unavailable models retain their saved footprint outlines and coverage diagnostics. A gray STEP body carries no component temperature result. Small dots mark source locations where body geometry is unavailable. **Details → Full 3D detail** shows loaded bodies and internal copper layers beyond the fast exterior overview.

The offline HTML report includes interactive board views, component temperature probes and time curves alongside printable snapshots. Saved spatial views default to **Smooth gradient**, using the native inferno color map and selected-field temperature scale. **Solver cells** exposes the raw cell display. Layer selection and computed transient frames retain the smooth view; probes still return the saved cell/sample values. Missing cells, board cutouts and drilled voids stay blank, and smoothing does not add a solved field to component-only results. Unknown junction temperatures remain unknown without explicit RθJB; coordinate probes in other analysis tools do not imply a solved field. See [analysis interactions](../docs/ANALYSIS_INTERACTIONS.md).

Air, vacuum, forced air, potting, sealed-enclosure and low-pressure modes are available. For **forced air**, enter the effective board/sink convection coefficients. **Vacuum** requires zero convection and an explicit radiation or fixture path. **Potting** needs conductivity, thickness and outer convection, and models their series thermal resistance. **Sealed** needs a fixed enclosure temperature and effective heat-transfer coefficient. Potting heat capacity and lateral spreading, enclosure heating and airflow fields are not solved.

For **Low pressure**, enter absolute pressure (0–101325 Pa, exclusive) and a reviewed effective gas heat-transfer coefficient (W/m²K) under **Environment boundaries**. The desktop applies that coefficient to board faces and exposed virtual sinks. A value of zero omits gas heat transfer; radiation and the selected fixture paths continue to use their declared inputs. Declare any direct component surface coefficient for the same pressure. The solver records pressure and uses the entered coefficient rather than computing it from pressure, gas species, flow or rarefaction. Use **Vacuum** for zero pressure. The CLI accepts this mode through `--config` with `environment: "low_pressure"`, `thermal_model_kind: "multilayer"` and `thermal_network_settings` containing `ambient_pressure_pa` and `board_h_w_m2k`. Configs may supply a separate `sink_h_w_m2k`.

In multilayer mode, **Environment boundaries** also lets you switch off surface convection, surface radiation or heat rejection through the selected mounts independently. Unchecking mounts keeps the saved selection for later studies. Board spreading and package-to-board conduction remain active. A steady powered region still needs a heat-rejection path. CLI multilayer settings can use `rejection_paths` with Boolean `convection`, `radiation` and `fixtures` keys; omitted switches keep their default on state.

#### Build a detailed via study

The QuickTherm CLI can solve a reviewed, circular plated via as a local 3D model. Supply a JSON file with `via`, `layers` and `settings`. Use the finished drill diameter, saved XY position, ordered layer IDs, and actual flashed land diameters. Enter distances in mm. Copper depth is measured from the model's first face. Use fabrication data and reviewed cooling conditions.

```text
python -m quick_therm_plugin.cli --via-coupon via.json --output via-study
```

Use a new output directory. In **Coupled 3D…**, open its `mesh.npz`, `temperatures.npz` and `via-profiles.json`. The material section shows the bore, barrel, lands, fill and caps where present. The depth plot gives wall and land temperatures and signed axial heat flow in the plated wall. Positive heat flow is toward increasing model depth. The `geometry.json` and `evidence.json` files keep the fabrication inputs and energy balance.

For a two-layer circular coupon, this is a complete illustrative input.

```json
{
  "via": {
    "id": "reviewed-via-1", "kind": "via", "x_mm": 20.0, "y_mm": 15.0,
    "drill_mm": 0.3, "span_layers": [0, 31], "contact_layers": [0, 31],
    "outer_diameters_mm": {"0": 0.6, "31": 0.6}
  },
  "layers": [
    {"id": 0, "name": "F.Cu", "z_mm": 0.0175, "thickness_mm": 0.035},
    {"id": 31, "name": "B.Cu", "z_mm": 1.5825, "thickness_mm": 0.035}
  ],
  "settings": {
    "half_width_mm": 0.6, "pitch_mm": 0.12, "sector_count": 32, "plating_divisions": 2,
    "plating_mm": 0.025, "dielectric_k_w_mk": 0.3, "copper_k_w_mk": 385,
    "heat_w": 0.02, "bottom_c": 25
  }
}
```

The default is an open bore. Use the reviewed `fill_k_w_mk` for a uniform fill that spans the entire modeled depth. For a cap, add `caps` in `settings`. Each `top` or `bottom` record supplies its reviewed `diameter_mm`, `thickness_mm` and `conductivity_w_mk`. For example, `"caps": {"top": {"diameter_mm": 0.48, "thickness_mm": 0.035, "conductivity_w_mk": 385}}` adds a copper cap with an open bore. Supply the other face independently for a two-sided cap.

Use a face temperature or a uniform heat input on the first face. The opposite face requires a fixed temperature. The sides are adiabatic by default, or can follow temperatures supplied at the modeled layer depths. Compare mesh refinements before interpreting peak temperature or via heat flow.

The built-in coupon generator supports circular through vias. The layered board model also follows saved blind and buried spans using axial links. For detailed tapered, partial-fill, blind, buried or backdrilled solids, prepare a reviewed mesh externally and open it under **Coupled 3D…**. The saved KiCad span alone does not specify the full drill or material geometry for those constructions. The layered extractor rejects backdrills that it cannot represent faithfully.

## Thermal vias and laminate conductivity

QuickTherm's layered model follows each saved plated via's layer span and uses the finished drill and entered plating thickness to compute the metal wall's axial conductance. Plated slots use the actual capsule-wall cross-section. The default uses the global plating input and models the bore as unfilled. Use the saved via ID from `board_thermal_view.drills` in a previous JSON result to attach fabrication-specific overrides.

In a multilayer `--config` JSON, add these entries to the existing `thermal_network_settings` object. The via ID is an example.

```json
{
  "dielectric_k_w_mk": 0.7,
  "dielectric_through_k_w_mk": 0.3,
  "via_construction": {
    "00000000-0000-0000-0000-000000000001": {
      "plating_mm": 0.025,
      "fill_k_w_mk": 3.0
    }
  }
}
```

Use reviewed material data. The optional laminate entry controls through-plane conduction independently of the in-plane value and defaults to the in-plane value when omitted. A positive fill conductivity models a uniformly filled bore with perfect contact to the barrel and adds a parallel axial path. The model does not infer fill from tenting, via size or proximity to a powered part. The report lists the saved span, cross-section areas and axial conductance. Partial fills, backdrills and separate cap geometry need additional modeling. The layered solver uses a reduced-order contact stencil. When cell centers miss a circular barrel, it clips the plated wall to the active cells. The result reports subcell wall mappings and unresolved contacts separately. A recovered wall mapping alone cannot establish imported barrel Joule-loss coverage. Use mesh refinement to check a dense via field. The separate CalculiX board bridge has a narrower supported geometry and currently rejects drilled boards.

### Coupled 3D volume studies

In the board toolbar choose **Coupled 3D…**, then **Open mesh…** and **Solve**. The window keeps the layered board result and runs the coupled mesh independently. Switch between **3D temperature**, **Section temperature** and **Section materials** where supported by the mesh. Select the plane normal and position in millimetres, then click **Show section**. Click a section to probe its temperature. **Open via profiles…** accepts a profile file tied to the loaded mesh hash. Choose **Via profile** to see wall and land temperatures and axial heat flow where the prepared model supplies them.

The standalone conformal via model uses a selected saved circular through-via, a hollow bore, copper wall and flashed lands as separate tetrahedral regions. Its local temperature field depends on the declared coupon boundaries. The whole-board Marble reference uses an equivalent axial representation at its coarser scale.

Replay a reviewed steady conduction mesh with `python -m quick_therm_plugin.cli --coupled-mesh input.npz --output temperatures.npz`. The input arrays are `nodes_mm`, zero-based `tetrahedra` with four node indices each, `conductivity_w_mk` per element, `loads_w` per node, `fixed_nodes` and `fixed_c`, and contact arrays `link_nodes` and `link_w_k`. Use empty arrays of shape (0, 2) and (0,) for a conformal mesh with no discrete links.

The solver computes board and package temperatures together across the declared thermal contacts. A contact can represent an axial via or solder path. The solver validates thermal connectivity and reports heat balance, assembly time and solve time. The result contains nodal temperatures bound to the input mesh hash. The normal saved-board workflow continues to use its layered solver. Prepare and refine the coupled mesh with explicit material properties and contact evidence.

### Fixed-temperature edges, zones and STEP packages

In **Board model**, select **Multilayer** and open **Fixed-temperature edges /
zones…**. Choose an exterior outline, a straight bounding edge, interior cutout
edges, or a saved filled zone on a named copper layer. Set its fixture
temperature. Edge settings apply through all modeled board layers. A zone
setting applies only to its selected fill and layer. Refilling the board
can change the geometric contact even if the zone UUID stays the same.
QuickTherm applies the setpoint to finite-volume cells touched by the
geometry. A coarse grid can clamp a cell only partly covered by a contact.
Refine the mesh and check the reported heat flow. Shared contacts with the same
setpoint count their heat reaction once, and conflicting setpoints fail.

Use **STEP package conduction…** in the same pane to generate heat within a steady solid-body model. Select a powered footprint, one connected STEP solid, its local planar contact face, an effective thermal conductivity and a target tetrahedron size. Pick a single PCB pad with a reviewed contact resistance, or choose **Lead / solder paths and adhesive**. Define pin, lead, exposed-pad and BGA-ball paths to actual saved pads in **Lead / solder contacts…**. An optional adhesive patch models a reviewed width, height, through-thickness conductivity and bond thickness. It is centered on the saved footprint origin, aligned with the board axes, and excludes overlapping pads and drilled voids.

The solver distributes the part's power through the STEP solid, uses an isothermal contact face, and resolves heat entering the board through the configured paths. Parallel paths share heat according to their conductances and local board temperatures. A board fill or via spreads heat after it enters the board. Clear overlapping body RC and junction-to-board inputs for a STEP source to avoid counting a heat path twice.

The model records STEP SHA-256, mesh count, contact heat flow and balance. Other package faces are adiabatic. The result is peak package-body temperature. Die junction, internal die/lead-frame materials, solder wetting, glue coverage and transient solid temperatures need separate data and models. Display geometry is loaded independently. [Contact equations and units](../docs/PACKAGE_CONDUCTION.md)

For CLI use, put the reviewed settings inside `thermal_network_settings`
and select `"thermal_model_kind": "multilayer"`:

```json
{
  "fixed_temperature_boundaries": [
    {"kind": "edge", "target": "left", "temperature_c": 20},
    {"kind": "zone", "zone_id": "actual-saved-zone-uuid", "layer_id": 0, "temperature_c": 24}
  ],
  "step_component_models": {
    "U1": {
      "file": "C:/Projects/Example/package.step",
      "sha256": "replace-with-reviewed-file-sha256",
      "conductivity_w_m_k": 10,
      "mesh_mm": 0.15,
      "contact_face": "min_z",
      "contact_pad_number": "1",
      "contact_r_k_per_w": 1.0
    }
  }
}
```

The boundary portion also applies to multilayer transients. The **Fixture
conduction** switch controls mounting-hole, edge and zone heat rejection.
STEP model files must remain available alongside saved study inputs.
The native regression solves a 2 × 2 × 1 mm uniformly heated STEP slab with
conductivity 10 W/(m K). Refinement from 1,395 to 9,959 tetrahedra moves the
peak resistance from 12.7088 to 12.5617 K/W, versus an analytical 12.5 K/W.
The same solid contributes 0.2 W through one saved native PCB pad and the
board outline fixture removes 0.2 W. The board and STEP source hashes survive
the run. [Gmsh OpenCASCADE geometry and tetrahedral mesh documentation](https://gmsh.info/doc/texinfo/).

Enable **Transient · watch board heating** on the board tab. This selects the multilayer board model and opens **Transient setup**. Review the saved stackup, copper/dielectric conductivity, plating, emissivity and boundaries in **Board heat model**. Enter copper and dielectric volumetric heat capacities, initial temperature, duration, maximum solver step and stored frame interval; the displayed capacity defaults are illustrative assumptions. Heatsinks additionally need explicit heat capacities. The native default is a 10 s study with 0.1 s solver steps and 0.1 s stored frames. The solver lands on stored-frame times and schedule events, so a frame interval shorter than the maximum solver step also makes integration steps shorter. Neither interval changes the spatial mesh or establishes numerical convergence.

**Power steps…** opens a table of included parts and entered power. Set an initial multiplier, optional switch time and final multiplier: `1` means the entered dissipation, `0` switches it off. **Advanced schedules + sinks** accepts several `[time_s, multiplier]` points per reference and optional sink capacities. Choose **Power steps** to hold each value until the next event, or **Linear ramps** for interpolated power with held endpoints. Integration lands on every schedule event and preserves interval input energy, including pulses shorter than the maximum time step.

After running, the board starts at the computed initial frame. **Play/Pause**, **Previous/Next**, the time slider and **0.25× / 1× / 5× / 20×** speed show heating and cooling in top, bottom and interactive 3D views, and in the offline HTML report. Playback holds stored computed frames; it does not invent intermediate temperatures. Fast playback or a slow redraw may skip visible frames; use Previous/Next to inspect each stored solve. The fixed board-temperature scale spans the entire study, and the camera, selected component, probes, power and junction-limit checks remain synchronized. Select **Steady state** to compare the separate steady solution. Changing inputs stops playback and disables stale exports; closing the window stops its timer. At most 1000 frames and five million node values can be stored with `frame_interval_s`; a rejected study reports the required interval or mesh reduction instead of silently thinning output. Smaller intervals increase solve, memory and report size.

![Native vacuum transient playback at 10 seconds](examples/quicktherm-transient-workspace.png)

This standalone PCM capture uses the public demo with an assumed two-layer stackup, illustrative material capacities and 0.8 emissivity. C2 switches off at 4 s. The colored field is a computed screening result; the footprint bounds are interactive, and component STEP solids are not loaded. Reproduction inputs and verification are recorded in the [transient playback audit](../docs/audits/QUICKTHERM_TRANSIENT_PLAYBACK.md).

In **Air**, the board convection approximation is `h = 5 + 4 × airflow_m_s` W/(m²·K), with declared radiation to ambient; use **Forced air** for an explicit effective convection coefficient. In **Vacuum**, convection controls are disabled and the solve uses zero convection, with declared radiation and fixture conduction. The board workflow requires a solvable steady rejection path before evolving the transient: vacuum needs nonzero emissivity or a fixture path. These are thermal boundary models, not CFD or residual-gas flow simulations.

Reduce the time step and compare results before relying on a peak; numerical stability and energy balance do not establish convergence. Check spatial refinement separately. Explicit component RC nodes include the reviewed package/die equivalent capacity; other package junction values use a massless RθJB offset. Plated-barrel thermal storage is excluded.

A CLI JSON config accepts this top-level section together with the existing multilayer settings (the capacity values below are illustrative assumptions):

```json
{
  "transient_settings": {
    "duration_s": 60,
    "timestep_s": 1,
    "frame_interval_s": 0.5,
    "initial_c": 25,
    "copper_volumetric_capacity_j_m3k": 3450000,
    "dielectric_volumetric_capacity_j_m3k": 1800000,
    "power_schedules": {"U1": [[0, 1], [30, 1], [31, 0], [60, 0]]}
  }
}
```

Run with `wayricad-therm C:/Projects/Example/board.kicad_pcb --config thermal.json --html thermal.html`. Use separate grid analyses for transient spatial refinement; the steady mesh-acceptance option cannot be combined with this transient section.

Start with the [step-by-step user guide](QUICK_THERM_USER_GUIDE.md) or its [offline HTML version](QUICK_THERM_USER_GUIDE.html). The [model and limits](QUICK_THERM.md) explain the equations and supported evidence.

The optional [CalculiX 3D steady-conduction mode](CALCULIX_BRIDGE.md) meshes a supported saved board with Gmsh, runs `ccx`, checks its nodal temperatures and heat balance, and displays imported top/bottom board fields. Select it in the native board-model controls, locate the `ccx` executable, and check the solver setup before running; the executable choice is remembered locally. First use may install Gmsh in QuickTherm's private runtime. Enter or map dissipated power for the selected parts; RθJB is optional and is used only to estimate package junction temperature from the solved board field. The mode requires a fixed lower-face temperature and rejects vias, mounting contacts, heatsinks, convection and radiation until those physics have a qualified mesh contract.

![QuickTherm field mapping and board preview in the native window](examples/quicktherm-native-window.png)

![QuickTherm expanded board view with a temperature scale and component estimates](examples/quicktherm-large-board-view.png)

![QuickTherm approximate board-midplane temperature overlay from the optional heat model](examples/quicktherm-board-model-view.png)

![QuickTherm simultaneous top and bottom board workspace with shared temperature scale and cross-selectable component table](examples/quicktherm-paired-workspace.png)

The paired-workspace screenshot was recaptured from the native KiCad Python window using the public thermal demo and the same four-source thin-sheet model described above. Both views show one approximate board-midplane field, with the back view mirrored. The editable-input, 3D and paired captures use opaque backgrounds; [recapture provenance](../docs/audits/README_GALLERY.md) records the inputs and checks. These are demonstrations with assumed material and boundary values, not measured temperatures or qualified hardware results.

The **Open top + bottom workspace** button opens simultaneous front and mirrored-back thermal views with a live cursor readout, probe placement and a component summary that cross-selects with the plots and PCB Editor. Top and bottom maps display component junction estimates with a translucent, same-side interpolation where enough mapped points exist. Only the selected or hovered component is labelled, so large studies remain readable. The optional board conduction model provides an approximate board-temperature overlay; it needs material, airflow and boundary inputs. The first expanded map above is **not** a computed board-surface temperature. The second view is the optional thin-sheet model, using an assumed 35 W/(m·K) in-plane conductivity, 0.8 emissivity, 10 m/s forced airflow, a 48-cell long-axis grid and the saved 1.6 mm thickness. Those inputs are illustrative, not measured properties of the fixture.

The [component-results screenshot](examples/quicktherm-native-results.png) shows the sortable temperature table and summary in the same native window.

### When color covers only a small area

A small colored quadrilateral can be **partial junction interpolation** between selected same-side components. Its dashed boundary is the component-anchor hull; blank regions are unknown, not ambient temperature. This overlay is not a board-surface solution and is never extrapolated across the PCB.

Click **Whole-board study…** to enable and reveal the existing board-model setup. Review the model, material conductivity, saved thickness, cooling and fixture boundaries, and include every actual heat source before running. The action retains your model choices, mappings, entered component values and scope; it does not infer missing physics. A solved board or layer field is preferred automatically, while a later deliberate view selection is retained. With insufficient interpolation support, the component map stays available with point estimates.

Physical finite-volume colors cover known mesh cells through their declared edges, including supported edge and isolated cells. Smooth gradients require neighboring known samples. Cutouts, drills and unsupported cells remain blank; junction and sampled CalculiX interpolation keep their own support limits. Coverage and smoothness do not establish mesh convergence or qualified temperatures.

Reloading the same board retains entered values, valid explicit field mappings and checked references. A unique recognized saved-field alias may be suggested; ambiguous aliases stay blank for review. A board with one component initially selects that reference, without inventing its power or thermal resistance. Reload still clears the previous result and export.

Open a saved board in KiCad PCB Editor and launch **WayriCAD QuickTherm**. Choose only the dissipating components, review the ambient temperature, then use **Component inputs** to supply power and the applicable thermal resistance for each selected part. No saved `Power_W` or `RthetaJA` fields are required for this path, and the PCB is not modified. If your board has complete thermal properties, switch to **Saved fields only** and map them. Both paths show top and bottom views, contours, a 3D overview, a component temperature table, and cross-selection back to PCB Editor. Optional virtual heatsinks and board models include thin-sheet and layer-resolved copper/vertical-path approximations. The report records input provenance, assumptions, coverage and heat balance where applicable. The multilayer viewport also supports explicitly parameterized spatial time evolution. The separate four-board transient CLI remains a lumped RC screen; neither model is CFD.

For automation, install the source wheel and use `wayricad-therm`:

```text
wayricad-therm C:/Projects/Example/board.kicad_pcb --environment air --power-field Power_W --theta-ja-field RthetaJA --thermal-refs U1 U2 --html quicktherm-air.html
```

### Reproducible example

The public [demonstration PCB](examples/thermal-demo.kicad_pcb) has four hypothetical dissipating parts spread across a 60 × 40 mm board. From the repository root with KiCad 10 native Python and the declared dependencies available:

```text
python -m quick_therm_plugin.cli quick_therm_plugin/examples/thermal-demo.kicad_pcb --environment air --power-field Power_W --theta-ja-field RthetaJA --thermal-refs C1 C2 C3 J1 --ambient 20 --html quicktherm-demo.html
```

The actual run produced the [JSON summary](examples/thermal-demo-result.json) and [self-contained HTML report](examples/thermal-demo-report.html). The result was generated with KiCad 10.0.6 on Windows; the public example files use relative paths.

| Part | Power | Supplied RθJA | Estimated junction at 20 °C ambient |
|---|---:|---:|---:|
| C1 | 0.20 W | 45 K/W | 29.0 °C |
| C2 | 0.45 W | 35 K/W | 35.75 °C |
| C3 | 0.10 W | 65 K/W | 26.5 °C |
| J1 | 0.30 W | 50 K/W | 35.0 °C |

These are independent `ambient + power × RθJA` estimates. The sample board is a visual fixture with hypothetical fields and repositioned parts, not a routed design or thermal qualification. To regenerate it from the repository fixture, run `examples/build_demo.py`, then run the command above. The example report contains board views and assumptions; the JSON summary is a small subset of the full report evidence.

For the board-model view and automatic limits, use the reviewed [example configuration](examples/thermal-demo-config.json):

```text
wayricad-therm quick_therm_plugin/examples/thermal-demo.kicad_pcb --config quick_therm_plugin/examples/thermal-demo-config.json --html quicktherm-demo.html --require-limits-pass
```

The saved example converged with 1.05 W input and a heat-balance residual below 10⁻¹² W. The resulting board-midplane range is about 23.6–27.6 °C, with four component limits passing and two virtual probes recorded. This is a model output under the declared forced-air assumption, not a measurement. The displayed `Tj≈` labels in the board-model view come from the model and mapped `RthetaJB` fields; the simpler table above uses the separate `RthetaJA` screen.

The PCM action uses the native KiCad Python runtime and launches a separate bounded worker for board analysis. Each installed QuickTherm ZIP carries its own shared runtime files, so it never imports a sibling plugin package.


### Inspecting the saved board in a thermal report

The offline HTML report opens with an interactive full-board viewport. **Top** and **Bottom** show the corresponding saved footprint bounds, reference labels, Edge.Cuts, mounting drills, slots and vias; the bottom view is mirrored. Only the selected component and the component under the pointer show a reference and junction estimate. Hover a part for a temporary label, or select it in the view or sortable table to keep its label visible. Moving away clears the hover label; missing junction values remain unknown. Wheel zooms, drag pans, and **Fit board** resets the view. Hover exposed board space to see the modeled field or layer, board coordinates, containing cell or nearest saved sample, and selected frame time. Drilled voids and unsupported portions of the selected field have no probe temperature. A pin keeps its original field as you browse other layers or time steps.

Native and HTML part hover identify the footprint and show the saved power, modeled junction or body temperature, contact and sink temperatures, heat path and junction-limit status when the study provides them. A modeled body temperature does not substitute for a missing junction temperature.

**3D overview** provides an orbitable board extrusion and saved footprint bounds on both faces. Package heights are illustrative and no STEP models are loaded. The report also embeds three offline Matplotlib plots: top board overlay, bottom board overlay and component temperature comparison with available limits. Junction, package case and board contact temperatures are separate quantities; a missing case temperature stays unknown. A thin-sheet solve supplies one shared midplane field on both faces, not independently calculated top and bottom surface temperatures. Drilled slots can be displayed even when the multilayer thermal-contact model does not support solving them.


## Solver methods

| Workflow | Method used | References and limits |
|---|---|---|
| Independent component screen | Lumped thermal resistances: ambient plus dissipated power times the applicable Rθ, or explicitly connected junction/case/sink paths. | [Model and field meanings](QUICK_THERM.md), [package conduction assumptions](../docs/PACKAGE_CONDUCTION.md). Datasheet thermal resistance depends on its test conditions; maximum power ratings are not operating dissipation. |
| Thin-sheet board | Conservative cell-centered finite-volume conductance network for lateral heat flow, with convection and gray-body radiation. Sparse solves and Newton linearization enforce the nonlinear boundary balance. | [Implementation](thermal_network.py), [NIST finite-volume discretization](https://pages.nist.gov/fipy/en/stable/numerical/discret.html). NIST explains the method; FiPy is not a dependency. One shared midplane field cannot resolve a top-to-bottom gradient. |
| Copper layers and vertical paths | Rectilinear finite-volume network using saved copper coverage, lateral and interlayer conductances, plated-barrel paths and explicit package/fixture/sink connections. Radiation is Newton-linearized. | [Implementation](thermal_multilayer.py), [layered model](QUICK_THERM.md#layer-resolved-board-screen), [finite-volume background](https://pages.nist.gov/fipy/en/stable/numerical/discret.html). Subcell coverage approximates copper geometry; unresolved contacts and failed mesh checks remain visible. |
| Spatial thermal transient | Backward Euler for the assembled thermal conductance/capacitance network, with scheduled power and Newton-linearized radiation. | [Implementation](thermal_spatial_transient.py), [finite-volume transient discretization](https://pages.nist.gov/fipy/en/stable/numerical/discret.html#transient-term-partial-rho-phi-partial-t). Explicit heat capacities and initial/boundary conditions are required. Implicit stability does not replace time-step refinement. |
| Independent single-RC transient | Analytical exponential response to a declared component power step, sampled at the requested output times. | [Implementation](transient.py). This separate lumped mode has one temperature per component; it does not resolve a board field or package gradients. |
| Optional 3D steady conduction | Gmsh creates the supported volume mesh; the external CalculiX `ccx` FEM solver computes nodal temperatures. QuickTherm imports the field and checks heat balance. | [Bridge setup and restrictions](CALCULIX_BRIDGE.md), [Gmsh paper](https://doi.org/10.1002/nme.2579), [CalculiX manuals](https://www.dhondt.de/). This bridge requires a fixed lower-face temperature and currently rejects vias, mounting contacts, heatsinks, convection and radiation. |

Air, forced-air, vacuum, potting and sealed-enclosure settings select explicit
boundary approximations; they do not run CFD or calculate radiation view factors.
Imported PI losses stay fixed unless explicitly scheduled; a thermal-only run
does not recompute electrical current. See the
[Marble mesh, balance and unresolved-contact results](../docs/audits/MARBLE_COUPLED_ANALYSIS.md)
for the distinction between a completed solve and an accepted thermal estimate.

### Equations, inputs and discretization

These methods describe the v3.6.32 implementation. Thermal conductance is in
W/K, thermal resistance in K/W, capacity in J/K, power in W and time in s.
Board coordinates in mm are converted to metres for physical assembly.
Temperature differences may use °C; radiation uses absolute kelvin.

The independent component estimate is `Tj = Ta + P RθJA` only when the supplied
RθJA applies to that cooling arrangement. It is not silently reused as RθJB or
RθJC. Explicit board/case/sink paths retain their separate quantities and
unknowns; see [package conduction](../docs/PACKAGE_CONDUCTION.md).

The board networks balance each node's supplied heat against neighboring
conduction and boundary loss. A representative node equation is
`Σ Gij(Ti − Tj) + hA(Ti − Ta) + εσA(Ti,K⁴ − Ta,K⁴) = Pi`, with
`G = kApath/ℓ`. The thin sheet uses lateral `k × thickness × face length /
cell spacing`. Its exposed-area term includes both faces. Newton linearization
uses the radiation derivative `4εσA T³`; the implementation checks finite,
physical temperatures and convergence. These are gray-body exchange-to-ambient
approximations without enclosure view factors or an airflow solution.

| Supporting method | Source and interpretation |
|---|---|
| Heat-source placement | [thermal_network.py](thermal_network.py) distributes footprint-bounding-box overlap weights conservatively across active cells, with a recorded point fallback when bounds are absent. A footprint box is a contact proxy, not measured die/pad heat spreading. |
| Cooling coefficients | [thermal_network.py](thermal_network.py) accepts explicit convection coefficients. Its fallback air correlations are `hboard = 5 + 4v` and `hsink = 5 + 5v` in W/(m²·K), with speed `v` in m/s; vacuum requires zero convection and airflow. These simple screening correlations are not geometry-resolved or experimentally calibrated CFD. |
| Layers and contacts | [thermal_multilayer.py](thermal_multilayer.py) uses saved copper coverage and explicit vertical/package/mount/sink conductances. Finite-contact and spreading approximations require declared geometry/material inputs. Missing or unresolved contacts remain reported rather than acquiring an invented thermal path. |
| Mesh sizing | [mesh_sizing.py](mesh_sizing.py) recommends/refines rectilinear cells from source, contact and via dimensions under bounded work limits. Feature coverage warnings and refinement checks matter independently of a successful sparse solve; this is not an a posteriori thermal error estimate. |
| Spatial dynamics | [thermal_spatial_transient.py](thermal_spatial_transient.py) adds declared node capacities: `C(Tnew − Told)/Δt + heat_loss(Tnew) = Pnew`, including conduction and Newton-linearized radiation. Heat/energy balance and time refinement remain necessary even with an implicit method. |
| Independent component dynamics | [transient.py](transient.py) uses `T(t) = Ta + PRθ + [T(0) − Ta − PRθ] exp[−t/(RθC)]` over each constant-power interval. Capacity and resistance are supplied; one scalar temperature cannot resolve internal package gradients. |
| Thermal playback frames | [thermal_spatial_transient.py](thermal_spatial_transient.py) retains solved states on a bounded timeline that includes requested output times and power-schedule knots. A requested frame interval can therefore add integration points; frames are not fabricated interpolated temperature fields. Storage/node budgets bound output. [Playback tests](tests/test_thermal_playback.py) check retention and UI controls; finer playback does not by itself establish time-step convergence. |
| Imported electrical losses | [PI coupling documentation](../quick_pi_plugin/README.md#solver-methods) and [package conduction](../docs/PACKAGE_CONDUCTION.md) describe conservative heat transfer and board/source identity checks. Imported power remains fixed in a thermal-only solve; electrical feedback belongs to the explicitly coupled PI workflow. |
| Geometry and displayed fields | [component_models.py](component_models.py) can supply native component geometry for supported views, but STEP geometry does not determine material properties. Junction interpolation, a solved board field and the illustrative offline 3D overview are distinct outputs. Blank unsupported regions are unknown, not ambient. |
| External 3D bridge | [thermal_calculix.py](thermal_calculix.py) writes supported mesh/boundary inputs and [thermal_calculix_result.py](thermal_calculix_result.py) imports results. Gmsh is the mesher and CalculiX is the external solver; neither runs in the internal finite-volume path. |

### Verification evidence and research scope

Existing checks below verify declared numerical and data contracts. They are
not measurement correlation or a claim of physical qualification; no solver
test rerun is implied by this documentation update.

| Evidence | Scope |
|---|---|
| [Thin sheet](tests/test_thermal_network.py), [multilayer](tests/test_thermal_multilayer.py), [package conduction](tests/test_package_conduction.py) | Known network behavior, heat accounting and explicit contact assumptions. |
| [Bounds](tests/test_thermal_bounds.py), [slots](tests/test_thermal_slots.py), [mesh sizing](tests/test_mesh_sizing.py) | Supported geometry/feature coverage and resolution guards. |
| [Spatial transient](tests/test_spatial_transient.py), [independent RC](tests/test_transient.py) | Time-domain response, energy accounting and declared-capacity requirements. |
| [CalculiX](tests/test_thermal_calculix.py), [3D](tests/test_thermal_3d.py) | Bridge input/output and unsupported-boundary contracts; a fixture/import test alone does not prove an external executable was run on a user board. |
| [Field support](tests/test_thermal_field_boundary.py), [plot/report](tests/test_thermal_plot_report.py) | Known-domain rendering and report consistency, separately from numerical accuracy. |

## References and research

| Source | How it relates to QuickTherm |
|---|---|
| [Geuzaine & Remacle, *Gmsh: a three-dimensional finite element mesh generator with built-in pre- and post-processing facilities*, 2009](https://gmsh.info/doc/preprints/gmsh_paper_preprint.pdf) — DOI [10.1002/nme.2579](https://doi.org/10.1002/nme.2579) | Research provenance for the optional 3D meshing backend. |
| [Gmsh manual](https://gmsh.info/doc/texinfo/gmsh.html) | Mesh syntax and MSH format used by the optional bridge. |
| [CalculiX manual, 2.22](https://www.dhondt.de/ccx_2.22.pdf) | Reference for the heat-transfer input format and documented boundary cards. This manual revision does not pin every supported installed executable. |
| [COMSOL Joule-heated busbar](https://doc.comsol.com/6.3/doc/com.comsol.help.models.llac.busbar_llac/busbar_llac.html) | Electrical/energy conservation and heating context for explicit contact-loss transfer. It is not an independent QuickTherm run. |
| [Ansys Icepak approximated package features](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/ice_ug/ice_ug_sec_mdlpkg_approx_feat.html) | Background on package/substrate/ball details omitted by simplified package models. Icepak is not invoked. |

[CalculiX/Gmsh bridge and limits](CALCULIX_BRIDGE.md) ·
[QuickTherm model](QUICK_THERM.md) · [Package conduction](../docs/PACKAGE_CONDUCTION.md).
The paper documents the external mesher; the manuals describe backend interfaces.
They do not turn the internal layered/RC screening model into CFD or a qualified
package-gradient solver. Local analytical and energy checks remain separate evidence.

## Search long names and choose multiple contacts

Use **Find…** beside mounting contacts to search any part of a contact name and check several contacts in one dialog. **Check visible** and **Uncheck visible** affect only matching rows; previously checked hidden contacts remain checked. The count includes hidden contacts. **OK** commits the selection; **Cancel** keeps it unchanged. The virtual-heatsink component selector has its own **Find…** button for long component references. Scalar inputs still select one item. Existing readable dropdowns also support **Ctrl+F** and a context-menu search.

## Select components together

Use Ctrl/Shift in the component table to select several parts. Plot highlights update without rebuilding the thermal mesh or resetting the camera. PCB synchronization retains multiple parts; selecting pads in PCB Editor also identifies their parent components. Selection changes queued during a job use the latest selection. Changing thermal inputs cancels the current job and discards its late output.


## Resizing the workspace

Drag the divider beside Setup or Details to resize that sidebar. Both sidebars can be hidden from the board toolbar and reopened; the board fills the released space. Setup sections scroll independently, and the Results and Probes tables retain horizontal scrolling for all columns.

## HTML and PDF reports

Export report now offers HTML and PDF. PDF saves a printable companion together with HTML and complete numerical JSON; interactive views remain available in HTML. Reports place plots and data under recorded net/path scope, list full source paths, and identify grouped endpoints by reference and pin number. Series stages retain their declared order and models; absent connectivity stays Unknown.

Use [the common report workflow](../wayricad_runtime/REPORTS.md) to save HTML as PDF, or render this tool's saved JSON as readable HTML/PDF tables. The direct PDF exporter retains text, tables and embedded PNG/JPEG figures; interactive-only views are listed explicitly and remain available in HTML. Install the optional `reports` extra only in the interpreter performing PDF export.

## Workspace shortcuts

Press F11 to expand the viewport or restore your panels. Press Ctrl+Shift+P or right-click the focus toggle to search visible controls. Type words from a label or tooltip, then use the arrow keys and Enter to move focus without running the action. In supported tables, Ctrl+Shift+Enter opens searchable row details and Ctrl+C copies selected rows. Search across columns and use Copy matching rows to copy the filtered table with headers.

[Ribbon, control search and side panels](../docs/USER_GUIDE.md#workspace-controls)

## Interactive 3D snapshot

In the board workspace choose Inspect 3D to view the current time step. Load STEP models first for placed solids. Only parts with both geometry and temperature are drawn. Each solid uses a single component estimate. In Coupled 3D, Inspect 3D interpolates nodal temperatures over the exterior mesh. Clipping reveals a shell. Use Section for interior temperatures.

Drag to orbit, Shift-drag to pan and scroll to zoom. Click to pin a probe. Choose X, Y or Z and move the slider to clip the view. Depth changes display spacing only. Reopen after changing results. This offline snapshot requires WebGL 2 in the native WebView. Existing native plots remain available.

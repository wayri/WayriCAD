# WayriCAD Analytics Studio

<img src="resources/icon-96.png" width="96" height="96" alt="WayriCAD Analytics Studio icon">

| Start here | Link |
|---|---|
| Download and install | [Latest release](https://github.com/wayri/WayriCAD/releases/latest) · [Installation guide](../docs/INSTALLATION.md) |
| First use | [Getting started](#everyday-workflow) |
| Help | [Offline help](help.html) · [Compatibility](../docs/COMPATIBILITY.md) |
| Command line | `wayricad tools run bom-studio -- --help` |

CLI scope: Fields, BOM, analytics and pipelines. The unified command requires the [suite CLI installation](../docs/TOOL_CLI_CATALOGUE.md); installing this PCM plugin alone does not install the complete CLI suite.

## Capabilities

- Edit component fields individually or in bulk, with grouping, reusable templates and a local desktop/browser interface.
- Export grouped or individual BOMs with DNP/test-point filters, plus separate DNP and test-point lists.
- Review staged changes before native source sync; save workspace settings and edits alongside the project.
- Analyze declared component cost, mass and power, bare-PCB estimates and component families.
- Inspect saved-board copper area by layer and net, filled-zone unions, track lengths, via counts and per-component pad contact area.
- Reuse local shared-parts catalogues and export recipient-specific assembler handoffs.

## Limitations

- Native KiCad exports read saved source; staged workspace edits require a workspace export or reviewed native sync.
- Costs, masses and operating power depend on supplied fields and assumptions; missing values and mixed currencies prevent complete combined totals.
- Area/power-density analytics are descriptive, not thermal simulation; unsupported PCB geometry remains unknown.
- Legacy source formats can restrict native writes. New recipient templates require review against the assembler’s requirements.
- The desktop UI needs a working WebView runtime or the local-browser fallback; native KiCad 11 acceptance remains unverified.

## Overview

Local BOM editing and exports for KiCad 10. The desktop window runs the bundled interface through wxPython WebView and a session-authenticated loopback server. UI assets are local; no CDN, account or cloud service is needed. Dependency installation may require internet access once.

## Install

In KiCad Manager, open Plugin and Content Manager → Install from File and select the **WayriCAD Analytics Studio PCM ZIP**. Keep the ZIP intact. Restart KiCad and launch Analytics Studio from the plugin toolbar. IPC support must be enabled in KiCad preferences. The toolbar launcher selects a compatible installed KiCad Python runtime and provisions its lightweight dependencies in a private WayriCAD cache. It does not build wxPython inside KiCad's managed plugin environment. Windows needs WebView2; Linux needs the distribution's wxGTK/WebKit runtime. If the native browser cannot initialize, the same fully local interface opens in your installed browser with the reason displayed.

The UI is a separate local desktop window. Windows requires a working WebView2 runtime; Linux requires wxGTK WebKit support. If an embedded runtime is unavailable, the launcher opens the same authenticated local interface in your installed browser. Use the page's Quit button to stop the local service. KiCad 11 compatibility is based on capability checks and an open-ended minimum version; live KiCad 11 acceptance has not been run.

In local browser mode, **Open project** uses KiCad's bundled wx file picker. You can also paste the absolute path to a saved `.kicad_pro` or root `.kicad_sch` file.

When a saved project takes time to parse, a native WayriCAD loading window shows indeterminate progress, then the desktop window shows a loading message until its local workspace is ready. Neither stage edits the KiCad project. First-time dependency setup occurs before the GUI runtime is available and can still take longer without a loading window; startup failures use the existing error dialog and setup log.

The interface waits for all local UI modules before opening the workspace. If a module fails to load, the page names the failed file and offers **Reload interface**. If retrying does not help, restart Analytics Studio and verify that the installed plugin package is complete. This failure screen does not apply project edits.

## Current desktop workspace

![Current WayriCAD Analytics Studio desktop](help-workflow.png)

The built-in sample contains 11 components and fictional part/pricing data. The earlier screenshot shows the original BOM views; it is not an electrically validated circuit.

## Everyday workflow

1. Launch from PCB Editor to use its saved project automatically. Standalone mode can open a `.kicad_pro` or root `.kicad_sch`, or explore the built-in sample.
2. Use **BOM settings** to arrange fields, labels, visibility, grouping, sorting, DNP filtering and CSV delimiters.
3. Use **BOM workspace**, **Board, copper & components**, **Exports & templates**, and **Review & native sync**. Variants, help, catalogue, sourcing, checks and automation remain under **More tools**.
4. Save workspace changes to the adjacent `.wayricad-bom.json` sidecar. Undo restores settings as well as component edits.
5. Export using the saved KiCad native engine, or select a custom workspace template for staged edits. Native export reads saved KiCad source files; it does not automatically apply staged component edits. Review & native sync handles explicit backed-up source changes.

## Simple exports

![Native simplified export preview](help-simple-exports.png)

Choose **Exports & templates**, a saved template, then **Bill of materials**, **Test points only**, or **DNP only**. The default BOM excludes test points and DNP components. Toggle either condition as required. **Group matching components** produces quantities and reference groups; turn it off for one component per row. Existing safety grouping separates differing packages and procurement data.

**Preview rows** shows the staged workspace data for the active variant that the export uses. Choose CSV, XLSX, HTML or another supported format and Export. Errors still block release exports unless you explicitly mark the output as draft. Separate test-point and DNP lists include parts excluded from the normal BOM.

If inline cell edits are still queued, calculation, simple preview and export open the existing edit review first. Choose **Stage edits and calculate** (or preview/export) to apply that undoable workspace transaction and continue. Cancelling keeps the drafts and leaves the source files unchanged.

Workspace export calculations use the saved cost mapping, including Rate/price-per-N fields and mapped MOQ/order multiples. The canonical `UnitPrice` and `Currency` columns show that normalized per-piece price; `@field:UnitPrice` and `@field:Currency` retain exact authored properties. The preview's installed subtotal is per board in the exported scope. `LineCost` includes build quantity and attrition, and `OrderCost` also includes MOQ/order multiples. Invalid purchase policies leave order quantities and costs unknown and produce a warning. Purchasing quantities round per export line, so changing grouping can change the purchasing amount; analytics procurement separately pools compatible parts. These purchasing amounts are distinct from installed cost and mass.

Choose **Sum all & consolidate** in the BOM workspace or analytics to sum the whole active variant, independently of the BOM search/filter and any previous analytics query. It uses your selected mass/rate mappings and enables both metrics. **MPN + value totals** retains every reference and quantity and shows summed mass and installed cost per group, plus the full-scope total even when the table preview is capped. Download the **consolidated** table for all rows. DNP and population exclusions remain explicit; missing observations remain unknown and currencies stay separate.

Consolidation requires the same MPN **and** value, manufacturer, footprint, supplier/SKU, mapped rate/currency/pack quantity, order policy and population. A missing manufacturer or MPN keeps the part separate. Different mass observations can be summed without pretending they are equal. The editable BOM's custom grouping remains a presentation tool: shared cell values are per component, not group totals. Consolidation and analytics do not change schematic parts or substitute equivalents.

Test-point detection uses TP-number references (for example TP12) or the component field `TestPoint=yes`; `TestPoint=no` explicitly opts out. Use bulk field editing to classify nonstandard reference names. DNP lists use the native DNP flag. These are schematic component lists, not PCB test-pad coordinate reports.

Expand **Templates, native exports and advanced settings** to edit, duplicate, import or share full templates, and to use saved-source KiCad exports. Quick export conditions are session choices; saved templates and project files are unchanged by preview or export. Editing and bulk editing remain in BOM workspace. Native source changes still require reviewed sync.

## Cost and mass, including the bare PCB

### Custom mappings and component analytics

Use **Board, copper & components → field mappings** to select your own KiCad fields for unit cost, currency, mass, operating dissipation and component type. For example, map `PurchasePrice`, `PartWeight` and `OperatingLoss`; values such as `100 mg` and `250 mW` retain their units. Resolved KiCad variables are supported, with raw/resolved source values recorded. **Export mapping template** and **Import mapping template** share these settings as JSON; Save settings, then Save workspace, persists them. These are analytics profiles, separate from BOM export-layout templates, and do not rename or overwrite native properties. Power rating is not operating dissipation.

**Run analytics** uses the mapping inputs currently on screen. Choose **Save settings to workspace** to use those same mappings in the BOM dashboard and workspace export costs; **Save workspace** persists them to the sidecar. Explicit mass units override the selected unit for bare numbers. Build quantity multiplies installed mass and cost; purchasing attrition does not add mass to an assembled board.

After **Run analytics**, **Components & area** shows passive, active and other-component cost, mass and dissipation, plus separate R, L, C and combined RLC views. Component-type fields override reference-prefix guesses; unknown types stay unclassified. Diodes/LEDs are grouped with actives by convention. Open **Component evidence** to see ranked reference-level observations for small samples; histograms are shown only when at least eight values are known. Missing mass or dissipation inputs are called out once with mapping guidance. Cost currencies remain separate; the existing **Cost & Pareto** view and summary provide total known BOM costs and build scenarios. RLC is an overlapping rollup, not another amount to add to the family totals.

Area analytics read the saved PCB beside the project (or the PCB path configured in Project health), matching reference, footprint identifier and UUID path when available. Footprint area uses the placement-side courtyard. The pad-contact proxy sums supported numbered copper lands on the placement side, subtracting supported drill openings. It is nominal copper area, not measured solder contact. Missing/mismatched footprints, open/curved courtyards, custom pads and potentially overlapping pad bounds remain unknown. Overlap bounds are conservative and can reject closely spaced disjoint pads. Unsaved PCB changes are not included.

Power/area uses **only components with both known power and known area**, with coverage shown beside results. These figures are descriptive densities, not temperature or cooling predictions. Expand geometry coverage to inspect source/hash and per-component reasons. **Download analytics → families** exports the breakdown; HTML reports include histograms and assumptions, and full JSON/XLSX exports include the new analysis. Saved project HTML/JSON reports include it too.

Open **Cost & mass…** beside BOM settings, or use **Board, copper & components**. Map the component `UnitPrice`, `Currency` and `Mass` fields (custom field names are supported). Bulk-edit these fields in BOM workspace. Enter build quantity, pricing basis and mass units; explicit units such as `100 mg` override the default mass unit. Each physical component is counted once, even when represented by several schematic units.

![Native cost and mass summary with deliberately incomplete component coverage](help-cost-mass.png)

The screenshot uses fictional sample prices and an illustrative PCB quote: 30 g, USD 4 per board plus USD 20 setup over 10 boards = USD 6 per board. Component mass is missing and component currency differs, so complete assembly totals correctly remain unknown.

Expand **Bare PCB mass and quoted cost** to enter either measured/declared PCB mass or all material-volume inputs: net laminate area in mm², dielectric thickness excluding copper in mm, dielectric density in g/cm³, summed copper thickness in mm, thickness-weighted copper coverage percent and copper density in g/cm³. This is an explicit material estimate, not an automatically extracted stackup. Cutouts, coatings, plating and solder need separate allowance; do not include a bare-PCB BOM component twice.

PCB cost uses an entered supplier quote: `unit cost + setup cost / quote quantity`. Enter setup cost as **0** when none. Blank quote quantity uses build quantity. The quote currency is mandatory; no current market price or quantity discount is guessed. Taxes, shipping and assembly labor are excluded unless explicitly included in your quote. Record supplier/date or material provenance in Source.

DNP parts are excluded from fitted cost and mass. Pricing also excludes BOM-excluded parts. Physical mass includes fitted on-board BOM-excluded parts only when its explicit scope checkbox is enabled. Build attrition applies to purchasing, not installed mass. Analytics query scope is independent of the BOM table’s temporary display filter. Missing values show coverage counts and known subtotals, never a complete zero. Complete component-plus-PCB totals require full relevant component coverage; cost totals also require one matching currency.

**Save settings to workspace**, then Save workspace, retains assumptions in the project sidecar. **Save reports in project** recomputes the current settings and writes `analysis.json`, `analysis.html`, `summary.csv` and `components.csv` into a unique folder under `reports/wayricad-bom/` beside the originating project. Repeated exports preserve earlier reports. Saved-source changes require reload; reports cannot overwrite design files. The existing Download analytics action retains XLSX and other formats.

## CLI

Older hierarchical projects can be upgraded through **Review & native sync > Upgrade project copy**. Select a new directory outside the source project. KiCad 10 upgrades every sheet; WayriCAD restores legacy annotation and power-net semantics, then compares native connectivity and component fields before publishing the copy. The original project stays unchanged. Unsupported or ambiguous hierarchies are rejected with a reason. Consistent multi-unit components spanning several sheets are grouped and edited together.

Run from this package directory with Python 3.10 or later:

```console
python cli.py gui --demo
python cli.py gui project.kicad_pro
python cli.py upgrade-copy legacy/project.kicad_pro --destination modern-project
python cli.py bom-format show project.kicad_pro
python cli.py bom-format configure project.kicad_pro --config settings.json
python cli.py export project.kicad_pro --format csv --acknowledge-saved-only --output bom.csv
python cli.py --help
```

`settings.json` contains `bom_settings` (including `fields_ordered`) and `bom_fmt_settings`. The **bom-format show** response exposes the current `preset` and `format` objects to use as these values. Configure updates the sidecar and preserves native files. `gui --ui none` starts the local headless service; `--ui browser` selects the local browser directly. CLI output refuses accidental overwrites.

Advanced tools include assembler and distributor exports, reusable custom templates, field inventories, variants, local parts catalogues, asset previews, checks and job sets. Supplier integrations are opt-in. STEP/IGES/BREP preview requires the optional packages listed in `requirements-preview.txt`; BOM editing and VRML/STL previews do not.

## Validation and licensing

Run `python -m unittest discover -s tests` from this directory. Contract tests do not establish native-editor equivalence or manufacturing qualification. Read the suite release validation report for actual host checks.

The optional DOM/HTTP workflow test uses an existing Node and jsdom installation. Set `BOM_STUDIO_JSDOM_PATH` to the jsdom package directory and optionally `BOM_STUDIO_NODE` to the Node executable, then run the same suite. It verifies shipped scripts, navigation, variant editing, preview/export consistency, analytics, save/reload and failed-file recovery. It does not establish native WebView rendering or live-editor compatibility; without the configured tools it is explicitly skipped.

The imported Analytics Studio implementation retains its original MIT license and copyright in [LICENSE](LICENSE). Suite bundles also include shared GPL-licensed runtime code with its own notice. The PCM package declares the combined distribution license. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for bundled asset attribution. Version-specific documents under `docs/` describe historical feature development; this README is the current installation guide.

## Shared parts and plugin-only alternatives

Use **Shared parts library** in BOM workspace to capture project assets, remember a catalogue across projects, share templates and review global KiCad registration. The **Alt (plugin only)** selectors provide keyword/regex suggestions with specification differences. [Workflow, safety boundaries and manufacturing formats](SHARED_PARTS.md).

## Shared parts across projects

Open **Shared parts library** in BOM workspace to create or attach a persistent catalogue outside the project. Save the workspace first, then review and capture reusable parts and their native assets. Templates can be saved to the catalogue and imported into other projects without replacing conflicting local names.

The **Alt (plugin only)** column searches catalogue candidates and shows matching, differing and unknown specifications. Recording a candidate preserves the native part and exported BOM; it does not establish pin or electrical compatibility.

**Review global registration** previews symbol and footprint table changes before the explicit REGISTER action. Complete captured assets are required; snapshots retain linked 3D models, preserve unrelated library entries and back up existing tables. Review the KiCad version configuration directory and close library managers before applying. Catalogue changes after preview require another review.

![Native shared-library registration preview](help-shared-parts.png)

*Disposable one-part catalogue preview in the native window; no global registration applied in this validation.*

OEM / assembly export also includes AISLER, PC Process and Krypton Solutions recipient handoffs. These editable generic mappings require review and are not verified vendor portal templates.


## Jobsets and automatic reports

Use this tool’s existing CLI in a shared WayriCAD report sequence. The runner adds ordered steps, failure propagation, per-run logs and an HTML/JSON report index, and can insert the sequence into a native KiCad jobset. See [setup, presets and examples](../wayricad_runtime/JOBSETS.md). The CLI keeps the same input requirements and engineering limitations as interactive use.

Report publication retries brief Windows file locks. Persistent locks, changed source or review evidence, and existing output folders still stop publication; a partial run is not published.

## Board and copper analytics

Open **Copper & routing** in the main sidebar. Choose a saved `.kicad_pcb`, then
**Analyze copper**. A schematic, component-field mappings and a BOM are not
required. PCB-only projects open directly in this view. Component cost, mass and
power remain in **Component analytics** and do not start a full copper analysis.

| View | Measurements |
|---|---|
| Layers | Combined copper union, saved zone fill, board coverage, tracks and vias |
| Nets / net × layer | Copper and fill areas, routing length, pad area and via count |
| Individual zones | Outline area, last saved fill area and polygon count |
| Pad contact | Sum of nominal pad copper for each component, including placement-side contact |

Search the net and component tables to narrow the display. JSON and HTML contain
all tables; CSV and TSV export the selected table. Reports retain the source hash.
If the saved PCB changes, analyze it again before exporting. The cancellable worker
keeps the interface responsive; cancellation and timeout discard partial results.
The desktop budget is five minutes. Complex or invalid geometry can still prevent
a complete report; warnings and unknown measurements must be reviewed.

```text
python cli.py copper C:/Projects/Example/board.kicad_pcb --format html --output C:/Projects/Example/copper.html
python cli.py copper C:/Projects/Example/board.kicad_pcb --format csv --table net_layers --output C:/Projects/Example/copper.csv
```

The standalone CLI requires the plugin's dependencies, including Shapely. The
PCM launcher prepares these in a private runtime. Use `--timeout` for a bounded
1–600 second CLI budget. Output files must be new; the PCB is never edited.

Copper unions remove same-layer overlaps and subtract supported drill holes.
Coverage clips copper to the board outline. Totals across layers can exceed the
physical face area. Refill zones and save in KiCad first: analytics reads the last
saved fill and does not regenerate it. Via transitions count vias rather than
inferring a signal route. Pad contact is nominal copper area, not solder wetting
or thermal resistance. Unsupported geometry stays **Unknown**.

![Copper & routing on a synthetic PCB](help-copper.png)

This board-only example uses real geometry calculations. Local paths were replaced
with generic example paths for capture; numerical results are unchanged. The
[workflow audit](../docs/audits/ANALYTICS_COPPER_WORKFLOW_2026-10-26.md) records
validation and limitations. Analytics Studio retains the `bom-studio` package
identifier, module paths and existing `.wayricad-bom.json` workspace files.

## Implemented methods, provenance and validation

Analytics Studio contains several related pipelines. The table below distinguishes
source extraction, project-specific policy and arithmetic; none of these methods
constitutes component qualification, supplier authorization or manufacturing sign-off.

| Method | Inputs and outputs | Implementation and evidence boundary |
|---|---|---|
| Project/BOM extraction and canonical fields | Saved KiCad project/hierarchy plus configured field aliases become stable component identities, source fields and variant-aware rows. | [`nativebom.py`](bomstudio/nativebom.py), [`engine.Workspace.rows`](bomstudio/engine.py) and [`field_registry.py`](bomstudio/field_registry.py). Native CLI output is an extraction backend; aliases normalize names but do not infer missing engineering facts. Core and native-interface regressions are in [`test_core.py`](tests/test_core.py) and [`test_nativefirst.py`](tests/test_nativefirst.py). |
| Variant inheritance and effective rows | Base data, parent variant chain, local population/field overrides and variables are folded into one effective row per component. | [`variant_chain`, `variables`, `own` and `rows`](bomstudio/engine.py). Cycles, unknown parents and malformed state are rejected. Output is workspace state, not a rewrite of native variant semantics unless a separate reviewed sync is applied. |
| Grouping, comparison and checks | Effective rows are grouped by configured identity fields and compared across variants; missing/duplicate/invalid fields become explicit issues. | [`checks`, `compare`, `snapshot`](bomstudio/engine.py). Grouping equality is a purchasing/BOM rule, not proof that two parts are interchangeable. |
| Exact money, quantity and mass arithmetic | Decimal prices, currencies, quantities, attrition, installed population, measured/declared mass and explicit PCB assumptions produce coverage-aware totals. | [`analytics.py`](bomstudio/analytics.py) and [`pcb_estimates.py`](bomstudio/pcb_estimates.py), tested by [`test_mass_cost_workflow.py`](tests/test_mass_cost_workflow.py) and [`test_pcb_estimates.py`](tests/test_pcb_estimates.py). Unknown inputs remain coverage gaps; mixed currencies are not silently summed and no live quote or exchange rate is inferred. |
| Component geometry analytics | Courtyard polygons, supported pad shapes/drills and saved board geometry produce package/contact areas and distribution summaries. | [`component_analytics.py`](bomstudio/component_analytics.py) with tests in [`test_component_analytics.py`](tests/test_component_analytics.py). Bounding/nominal copper geometry is descriptive; it is not solder-joint, thermal or assembly-process analysis. |
| Board and copper analytics | Saved S-expression geometry is normalized by layer/net; polygon unions remove same-layer overlap, while tracks, pads, vias and saved zone fills retain separate provenance. | [`board_analytics.py`](bomstudio/board_analytics.py) and [`test_board_analytics.py`](tests/test_board_analytics.py). Unsupported shapes remain unknown; saved fill is not recomputed and per-layer area sums are not physical board volume. |
| Imported sourcing evidence | CSV/XLSX tables are decoded under size/shape limits, normalized to manufacturer+MPN identity and previewed before records enter the evidence ledger. | [`evidence.py`](bomstudio/evidence.py). Records retain source URL/date/currency/tier fields and validation state; imported data is candidate evidence, not a trusted current quote. |
| Vendor/assembler handoff | Profile-specific mappings select explicit fields, quantities and routes, then create delimited/XLSX payloads and audit manifests. | [`vendor_export.py`](bomstudio/vendor_export.py), [`assembler_export.py`](bomstudio/assembler_export.py), and [`test_assemblers.py`](tests/test_assemblers.py). Generic editable mappings require portal/manufacturer review and never place an order. |
| Shared-parts suggestions | Bounded keyword or regex searches rank catalogue candidates and report matching, differing and unknown specifications. | [`suggestions`](bomstudio/sharedparts.py) and [`test_sharedparts.py`](tests/test_sharedparts.py). This is a review aid, not pin/electrical/reliability equivalence. Global table registration is previewed, backed up and applied separately. |
| Reviewed native writeback | Candidate schematic edits are compiled per file and instance, source hashes are rechecked, backups precede atomic per-file replacement, and validation failure rolls back. | [`compile_plan`, `_transaction`, `apply_plan`](bomstudio/writeback.py). Multi-file power-failure atomicity is not claimed; editor closure and post-write KiCad checks remain required. |
| Deterministic exports and reports | Normalized rows feed CSV/JSON/HTML/XLSX/simple exports, while project reports use unique folders and refuse accidental overwrite. | [`simple_exports.py`](bomstudio/simple_exports.py), [`analytics_exports.py`](bomstudio/analytics_exports.py) and the focused HTTP/export tests. The current suite report is [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md); historical reports are labelled historical and do not establish the current host state. |

### Technical background

- KiCad's official [schematic](https://dev-docs.kicad.org/en/file-formats/sexpr-schematic/) and [board](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) format documentation defines the saved records and hierarchy paths consumed by the extractors.
- The [KiCad CLI documentation](https://docs.kicad.org/10.0/en/cli/cli.html) defines the native export/check backend. Its successful execution is backend evidence, not proof of BOM sourcing accuracy.
- Python's [`decimal`](https://docs.python.org/3/library/decimal.html) supplies base-10 arithmetic for quantities and money. The business rules, coverage accounting and PCB assumptions are project methods documented above rather than claims from an external paper.

## HTML and PDF reports

Use [the common report workflow](../wayricad_runtime/REPORTS.md) to save HTML as PDF, or render this tool's saved JSON as readable HTML/PDF tables. The direct PDF exporter retains text, tables and embedded PNG/JPEG figures; interactive-only views are listed explicitly and remain available in HTML. Install the optional `reports` extra only in the interpreter performing PDF export.

[Navigation and project actions](../docs/USER_GUIDE.md#workspace-controls)

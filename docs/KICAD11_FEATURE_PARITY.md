# KiCad 11 feature parity review

## Maintenance decision

All eight plugins remain supported at their documented scope while this review is open. Before reducing maintenance or deprecating a plugin because of native overlap, verify its complete supported workflow on a released KiCad 11 build. Keep the plugin maintained while any supported workflow remains uncovered. The plugin guides define the scope, including the limits of the current releases. This checklist tracks documented capabilities and acceptance evidence. It does not establish native parity.

KiCad 11 is in development. The available native documentation identifies overlapping tools, and no plugin below has completed full native parity validation. [KiCad development update](https://www.kicad.org/blog/2026/12/2026-End-of-Year-Fund-Drive-The-Year-Our-Contributors-Doubled/) · [WayriCAD compatibility](COMPATIBILITY.md)

## Evidence required for each plugin

For every supported capability in the linked guide, record the exact KiCad version and platform, a reproducible input, native command or UI steps, expected outputs and observed results. For an editing workflow, use a copy of a representative existing KiCad project and verify object identity, connectivity, DRC or ERC where applicable, preservation of unrelated data, and save/reopen. Exercise rejected edits, cancellation, and the documented undo, backup or rollback path. Where exports, CLI commands or jobsets are supported, exercise equivalent batch behavior, including output fields, exit status and failure cases. A UI-only equivalent leaves automation coverage open. Verify migration and recovery of existing projects, generated objects, presets and saved artifacts where the plugin supports them.

Use **verified native** only after a native test passes. Use **documented overlap** for a capability described upstream, and **open** for remaining or untested capabilities. Keep evidence and the maintenance decision with the plugin guide.

## Via Stitching

Documented overlap includes region-based via stitching and guard vias around a net. [KiCad board API](https://docs.kicad.org/kicad-python/board.html)

Verify square and staggered grids, uniform and density profiles, via span and dimensions, net or exact selected-track guard scope, one- and two-sided placement, pitch and offset, region bounds and footprint exclusions. Compare behavior around filled versus unfilled target copper, board cutouts, keepouts, and other-net obstacles. Check candidate and rejection previews, cancellation, stale input detection, recoverable groups and plan/apply with JSON/SVG evidence and separate board output. Full workflow coverage is open. [Via Stitching guide](../via_stitching_plugin/ReadMe.md)

## Copper Balancer

Documented overlap is native copper thieving zones. [KiCad zone filler](https://docs.kicad.org/doxygen/classZONE__FILLER.html)

Verify uniform fill, local density ceilings and edge bands, all documented shapes and lattices, native outline and hole clipping, scope and per-layer controls, clearance and mask behavior, and per-layer and tile diagnostics including rejected sites and remaining deficits. Check ownership-aware replacement or removal of existing generated copper, preview invalidation, cancellation, CLI diagnostics and safe output to a separate board. Compare copper coverage and manufacturing outputs when migrating existing boards. Full workflow coverage is open. [Copper Balancer guide](../copper_balancer_plugin/README.md)

## Variant Manager

Documented overlap includes native Design Variants, the Symbol Fields Table and variant-aware outputs. [KiCad Schematic Editor](https://docs.kicad.org/master/en/eeschema/eeschema.html)

Verify creation, duplication, rename and deletion, exact hierarchy-instance overrides, bulk editing, comparing revisions over the board, merge conflict policies, swap and Default promotion. Check staged diffs, HTML/JSON/CSV review exports, variant-aware outputs, source and lock checks, transactional backup/rollback, selected-definition and full-source restore, and CLI batch jobs. Verify effective values, footprint assignments and assembly flags on reused sheets before and after migration. Full workflow coverage is open. [Variant Manager guide](../variant_manager_plugin/README.md)

## Trace Refiner

Documented overlap is native Cleanup Tracks & Vias, including collinear segment merging. [KiCad PCB Editor](https://docs.kicad.org/master/en/pcbnew/pcbnew.html#cleaning-up-tracks-and-vias)

Verify small-jog refinement and bounded same-net pad/via recentering separately, including ambiguous contacts, branches, arcs and protected tuning. Check selection/net/netclass/layer scope, exact before/after geometry, per-proposal review and selection, identity and connectivity preservation, baseline and candidate native DRC, stale rejection, Undo/Redo, saved-board CLI previews and reviewed output. Full workflow coverage is open. [Trace Refiner guide](../trace_refiner_plugin/README.md)

## Constraint Studio

Documented overlap includes the Design Rule Editor for individual rules and net chains for cross-component signal constraints. [KiCad development update](https://www.kicad.org/blog/2026/12/2026-End-of-Year-Fund-Drive-The-Year-Our-Contributors-Doubled/)

Verify protocol presets and net matching, scoped layer routing profiles and used constraints, clearance matrices, reusable sets, BGA regions, rule-area rebuilds and stale geometry guards. Check board-backed scope previews, priority and condition evidence, batch generation, staged undo and redo, file diffs, guarded export, recovery, and any documented automation for the supported workflow. Compare generated rules and native DRC behavior on the same design. Full workflow coverage is open. [Constraint Studio guide](../protocol_constraint_composer_plugin/ReadMe.md)

## Embed3D

Documented overlap is collecting footprint 3D models into PCB Embedded Files. [KiCad PCB Editor](https://docs.kicad.org/master/en/pcbnew/pcbnew.html)

Verify selective symbol, footprint and model localization, coordinated schematic and PCB assignments, content manifests, embedded asset extraction, unbundle and relink, library reconstruction, and project-copy upgrades. Check relative and variable paths, missing dependencies, model transforms, dry-run CLI, native validation, staged output and backup/rollback. Reopen the migrated design and verify that the selected assets resolve without the original external library paths. Full workflow coverage is open. [Embed3D guide](../embed_3d_plugin/README.md)

## Project Fusion

Documented overlap includes schematic and PCB Design Blocks and native schematic/PCB diff and merge. [KiCad development update](https://www.kicad.org/blog/2026/12/2026-End-of-Year-Fund-Drive-The-Year-Our-Contributors-Doubled/)

Verify whole-project and multi-instance composition, child-sheet occurrences, standalone schematics and PCB-only imports. Include routed copper and zone preservation, net and UUID remapping, variant selection, mixed layer counts, external assets, hierarchy and dependency handling, and linked source updates. Check preview and reviewed updates to existing destinations, separate project outputs, reports, backup and recovery, CLI workflows and native parity/DRC. Verify that saved links can be reopened and updated. Full workflow coverage is open. [Project Fusion guide](../project_fusion_plugin/README.md)

## Bulk Label Editor

Documented overlap includes Bulk Edit Symbol Fields and Edit Text & Graphic Properties. [KiCad Schematic Editor](https://docs.kicad.org/master/en/eeschema/eeschema.html) · [KiCad PCB Editor](https://docs.kicad.org/master/en/pcbnew/pcbnew.html#bulk-editing-text-and-graphics)

Verify scoped wildcard and regular-expression replacements of references, values, custom footprint fields, board text and footprint graphical text, including collision checks, selected-row apply, stale revalidation and Undo/Redo. Check read-only PCB net lookup, pad/track/via/zone counts and pin identities, fuzzy and wildcard search, editor highlighting, object location, CSV export, and CLI inventory and rename previews. Keep PCB text edits distinct from electrical net renames and schematic synchronization. Full workflow coverage is open. [Bulk Label Editor guide](../bulk_label_editor_plugin/ReadMe.md)

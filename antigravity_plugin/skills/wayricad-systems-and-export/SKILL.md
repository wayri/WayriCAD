---
name: wayricad-systems-and-export
description: Run WayriCAD system-level pin extraction, harness analysis, Engineering Workbench reviews, Graph Studio plotting, and Portable Web Export (offline interactive KiCad WebView HTML bundles). Use for multi-board ICDs, harness/cable planning, mathematical plotting, and sharing interactive 3D/2D PCB previews.
---

# WayriCAD Systems, Workbench & Portable Web Export Skill

Covers system-level engineering, documentation, plotting, and offline web export across the WayriCAD suite.

## Tools & Workflows

1. **Portable Web Export (`wayricad_portable_web_export`)**:
   - Pass `board_path` and `output_html` to generate a self-contained, zero-CDN offline HTML viewer bundling the saved `.kicad_pcb` (and optional schematics) with vendored KiCad WebView 1.2.2.
   - Verify the output file size and confirm source `.kicad_pcb` SHA-256 is unchanged.

2. **System & Workbench CLIs (`wayricad_cli_runner`)**:
   - **`extract_pins`** (`wayricad`): Extract pinout tables, hierarchical ICDs, and multi-board netlists (`inspect`, `benchmark`).
   - **`jobs`** (`wayricad-jobs`): List and inspect WayriCAD batch jobset presets (`presets`).
   - **`engineering`** (`wayricad-engineering`): Run Engineering Workbench domain calculations and structured engineering reviews.
   - **`graph`** (`wayricad-graph`): Evaluate and render mathematical/engineering plots with Graph Studio.

3. **Harness & Cable Workbench (`harness_workbench_plugin`)**:
   - Combines extracted board pinouts, connector rules, splices, and virtual loads into multi-board system signal paths; guide users through `extract_pins` -> Harness Workbench in KiCad for visual harness diagramming.

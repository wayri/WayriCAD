---
name: wayricad-layout-and-mechanical
description: Run and guide WayriCAD PCB layout, copper balancing, mechanical clearance, fanout, via stitching, bulk label editing, and Embed3D portable library workflows via wayricad_mcp CLI runners and KiCad IPC guidelines. Use for Copper Balancer, Mechanical Check, Embed3D, Fanout Generator, Via Stitching, and Bulk Label Editor.
---

# WayriCAD Layout, Mechanical & Library Skill

Covers WayriCAD's physical layout, mechanical verification, and portable 3D library tools.

## Headless MCP / CLI Tools (via `wayricad_cli_runner`)

Use `wayricad_cli_runner` with allowlisted tool keys (strictly read-only/preview or explicit output directory):
- **`copper`** (`wayricad-copper`): Inspect per-layer copper balance and area distribution on a saved `.kicad_pcb`.
- **`mechanical`** (`wayricad-mechanical`): Run mechanical clearance, keepout, and nozzle/pick-and-place checks and export HTML/JSON/CSV reports.
- **`library`** (`wayricad-library` / Embed3D): Inspect, validate, or audit embedded 3D model packages and portable board libraries.

## Interactive KiCad IPC / Native Plugins

The following plugins operate directly on a live KiCad editor selection or board context and require opening them inside KiCad (Tools -> External Plugins):
- **Fanout Generator** (`fanout_generator_plugin`): BGA/QFN escape fanout with preview-before-apply.
- **Via Stitching** (`via_stitching_plugin`): Net-scoped ground/power via fencing and stitching grids with preview-before-apply.
- **Bulk Label Editor** (`bulk_label_editor_plugin`): Batch rename/restyle schematic labels and PCB silkscreen references with undo support.

Always verify `board_path` exists and remind the user to save in KiCad before running headless checks.

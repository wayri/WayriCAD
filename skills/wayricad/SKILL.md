---
name: wayricad
description: Select and use the WayriCAD KiCad plugins for PCB and schematic analysis, simulation, layout previews, export, and review. Use for QuickTherm, Quick PI, Quick SI, Trace RLC, and the suite's layout and engineering tools when work needs native controls, local CLI or MCP discovery, repeatable setup, precise board probes, or revision-bound reports.
---

# WayriCAD

1. Identify the task, project, board or sheet, and wanted deliverable. Use the originating KiCad window for live selections and unsaved edits unless the tool expressly supports another source. Use an explicitly saved board for CLI or MCP and record its fingerprint where available.
2. Find the installed tool and the specific operation. Ask the CLI catalogue or the MCP server for its supported interface. The [tool selection guide](references/tool-selection.md) maps every active plugin to the right starting point.
3. Resolve exact references and pads, net names, layers, and the model and units before running. A bare connector reference can resolve to many electrical endpoints. Inspect the actual pin assignments, preserve independent source and sink groups, and ask for the missing decision if several assignments are plausible.
4. Keep the project and generated evidence local unless sharing is part of the request. Use local preview or a disposable copy for design changes. Before applying reviewed changes, confirm authorization, the expected revision, and the tool's apply and validation rules. Analysis, preview, and report export do not authorize edits.
5. Deliver scoped findings with the setup and result paths, source identity, units, assumptions, and model limits. Record what was measured, modeled, or unresolved. For visual evidence, preserve the scale and units, use a labeled view, and distinguish a geometry preview from a solved result.

For thermal analysis from datasheet and operating-point inputs, read [thermal study](references/thermal-study.md). For local tool discovery, precise board and part probes, and exporting evidence, use [MCP and probes](references/mcp-and-probes.md).

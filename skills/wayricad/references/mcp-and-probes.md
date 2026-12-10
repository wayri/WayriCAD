# Local tools and evidence

## Discover an installed interface

```text
wayricad tools list
wayricad tools show quick-therm
wayricad tools run quick-therm -- --help
```

Use `python -m wayricad_runtime.tool_cli` in a prepared source checkout if the CLI entry point is unavailable. If a tool needs a preconfigured Python runtime, `wayricad tools run --python PATH TOOL -- [arguments]` selects that runtime. Read the installed help for the particular operation. If native KiCad is required, run in the originating editor or use the documented KiCad runtime for batch work. [CLI user guide](https://github.com/wayri/WayriCAD/blob/develop/docs/CLI_USER_GUIDE.md) · [Runtime setup](https://github.com/wayri/WayriCAD/blob/develop/wayricad_runtime/RUNTIME_SETUP.md)

A project-scoped WayriCAD MCP server can be configured as a local stdio tool, with the suite's optional MCP runtime installed and `--project-root` set to the requested project directory. The optional `mcp` extra requires Python 3.11 or newer. If the project owner has authorized installation, use `python -m pip install .[mcp]` from a compatible source checkout in a prepared environment. Use that interpreter's `wayricad-mcp` entry point or `python -m wayricad_runtime.mcp_server` in the client.

```text
wayricad-mcp --project-root C:/Projects/Example
```

Discover the registered operation schemas through the MCP client. The suite catalogue describes all active plugins. An entry there establishes discovery only. Supported typed operations depend on the installed version and use saved files under the approved root. For an operation outside the MCP surface, use the documented CLI or native GUI. Do not wrap an arbitrary command or project write in a read-only tool request.

## Keep probes repeatable

- Identify the acquisition path in the result. Record KiCad and WayriCAD versions and the board fingerprint when supplied, along with model inputs and solver status. A saved file can lag behind editor changes. After unsaved changes, use a supported originating-editor refresh or save an authorized work copy and rerun the same setup.
- Resolve a board point to its exact net and layer, pad/part or solver cell using the tool's selection and hover controls. Use project coordinates and layer/side for a point; add the stable pad or item identifier when exposed. A connector can carry independent pin groups on the same net. Repeat probes with the same configuration and stable identifiers where possible; report removed or changed targets and missing coverage.
- Use supported hover, pinned or table probes for visual inspection, and saved report or structured output for reproducible readings. Include units, time or frequency for dynamic fields, and representative excerpts that let another reader trace the whole result. A point over a board cutout, a disconnected region, a missing return, or an unresolved model section may have no meaningful field value.
- Treat validity and pass criteria separately. For DC PI state source/sink grouping, return treatment, and voltage-drop or percent reference. For SI/RLC identify the route, reference and return geometry, tuning assumptions, and unresolved sections. For thermal name the field, layers, fixture conditions and relevant time. Distinguish design screening, numerical convergence, and independently checked evidence.
- Keep reports and board views inside the requested project or approved output directory. Before handing off a report, open the HTML or inspect the structured file, confirm scope and units, check that visuals match it, and verify whether any embedded design data is authorized for the intended recipient.

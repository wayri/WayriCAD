# WayriCAD project MCP

Install the source checkout into a dedicated environment, then run the local MCP server with a saved project directory as its scope. The server uses standard input and output. Use Python 3.11 or later with the optional dependency installed in its environment. Native analysis also needs a prepared KiCad 10 Python environment with the plug-ins' usual scientific dependencies.

```text
python -m pip install -e ".[mcp]"
wayricad-mcp --project-root "C:/Projects/Example" --native-python "C:/Program Files/KiCad/10.0/bin/python.exe"
```

Substitute the same executable and arguments in your MCP client's local server configuration. For source development, use `python -m wayricad_runtime.mcp_server` from the suite environment. `--native-python` is optional when automatic KiCad discovery is available. Native analysis calls default to 120 seconds and take a startup `--timeout` up to 300 seconds. On Windows, set `TEMP` and `TMP` before launching the server to choose the scratch volume.

| Operation | What it returns |
| --- | --- |
| `list_tools` | Active suite CLI catalog, aliases and the typed MCP operations available for each tool. |
| `inspect_thermal_board` | Paginated saved footprint identities, properties, stackup availability, and candidate zones and mounting holes. |
| `run_thermal` | A steady multilayer air estimate with explicitly supplied component powers, material and cooling properties, and optional junction-to-board resistance and junction limit per reference. Returns heat balance and a probe handle. |
| `probe_thermal` | A board sample at X/Y in millimetres or the exact footprint reference. Presents field source, layer, containing cell and available component context. Can select a layer or a frame from a saved transient report. |
| `run_pi` | One-net, fixed-temperature 2.5D DC copper solve with a source terminal and up to 16 independent, constant-current sinks. Returns terminal voltages, drops, and feasibility. The board return circuit is not modeled by this operation. |
| `probe_pi_report` | A Quick PI mesh triangle or via barrel and selected metric at X/Y in millimetres on an explicit copper layer. |
| `screen_signal_route` | Saved Quick SI route screen at an explicit frequency in MHz, with an exact net and two terminal IDs such as `J1.1`. |
| `analyze_trace_route` | Saved Trace RLC route extraction with the same endpoint and frequency inputs and model coverage evidence. |

Pass file paths relative to the configured project root or absolute paths inside it. Native operations check the saved PCB, project settings and design-rule file before and after the run. Unsaved edits require the native plugin. Board archives and reports are read only. Saved reports must identify the same PCB hash, and reports that declare project rule fingerprints must also match those. Thermal handles are local to the server process and only the two most recently accessed retained runs are kept.

Use the native QuickTherm workflow for setting up fixed-temperature boundaries, STEP packages and transient solves. MCP can inspect their saved results when the requested field is present. Use native Quick PI or its CLI to produce a mesh result for MCP probing. Analysis coverage and numerical limits remain those of the source tools. Review data sent to your MCP client under that client's project confidentiality policy.

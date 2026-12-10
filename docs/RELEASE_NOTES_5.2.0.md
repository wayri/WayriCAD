# WayriCAD 5.2.0

- **Larger board and results views.** Quick PI, Quick SI, Trace RLC, and Quick EMerge give the board or plot more space at smaller window sizes. Focus modes are available in the routing and placement previews. Mechanical Check refits during orbit and resize, and Portable Web Export uses the full window width for its embedded preview.
- **QuickTherm package heating.** Display saved STEP bodies in the interactive 3D view, inspect exact board-layer cells and package temperatures, and model heat transfer through explicit lead, BGA-ball, exposed-pad and optional adhesive contacts. The steady STEP model reports package-body temperature. Fixed-temperature edges and zones and explicit low-pressure boundaries are also supported by the multilayer board model.
- **Quick SI and Trace RLC.** Read saved KiCad routing constraints and tuning profiles, report differential pair and via coverage, and use supported RLGC calculations. Quick SI adds a bounded native IBIS transient workflow and broader Touchstone import. Results identify unsupported or assumed model terms.
- **Local automation.** The WayriCAD skill covers all 27 plugins. The optional project-scoped MCP server provides structured QuickTherm, Quick PI, Quick SI and Trace RLC operations with saved-source checks.

Quick EMerge remains beta. See the plugin guides for model inputs, runtime dependencies and coverage.

[Installation guide](INSTALLATION.md) · [QuickTherm guide](../quick_therm_plugin/QUICK_THERM_USER_GUIDE.md) · [MCP setup](../wayricad_runtime/MCP.md) · [WayriCAD skill](../skills/wayricad/SKILL.md)

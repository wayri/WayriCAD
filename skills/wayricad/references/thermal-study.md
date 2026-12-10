# QuickTherm study workflow

## Define what actually generates heat

- Tie the study to a saved PCB and its revision, matching schematic or BoM, stackup, filled copper, thermal vias, and any fixture geometry used. Identify each part by its exact reference and match its package and datasheet revision. Keep a per-source ledger of the dissipation, thermal path data, operating point, and provenance.
- Estimate device loss at the specified operating point with actual input and output conditions. For an LDO, a first estimate is load current times the input–output voltage difference plus input voltage times quiescent current. For a switching converter at known efficiency, use output power times \((1/\eta - 1)\); record whether the efficiency covers the complete stage. A power rating describes a limit. Use measured losses when available and keep uncertain allocations explicit.
- Apply junction-to-board thermal resistance only to a matching package and board path. Junction-to-ambient data depends on the source test board and environment. Junction-to-case data describes a different physical path. Treat characterization parameters such as ΨJT according to their datasheet definition. Record conditions, package, figure/table, and units for any value used.
- Keep device dissipation and imported copper Joule losses separate so they are counted once. Record whether the reported temperature is a junction estimate, component model temperature, board layer temperature or a surface value.

## Set the board and environment

Choose the least complex model that answers the question. A multilayer board analysis needs the thermal stackup, geometry, dissipations, and relevant board and component conduction paths. Record ambient temperature, convection settings, emissivity, and fixture contacts explicitly. In vacuum, turn off convection, and supply a modeled radiation or conductive path so steady-state heat can leave the board. Only clamp a board edge or copper zone when the fixture justifies the fixed temperature. Use the correct saved zone identity and layer if defining zone contacts. Include both coarse and refined settings when judging sensitivity.

STEP component models use a supported, homogeneous single-volume steady-state model with a designated planar contact face matched to a saved pad and explicit conductivity, contact resistance and mesh settings. A STEP body provides geometry. Junction physics needs a separately declared thermal path. For spatial transient studies, record the time-dependent power, initial condition, boundary conditions, heat capacities and requested times. Review the probe changes with time-step as well as mesh refinement.

## Run and record a reproducible study

From the project directory, prepare an output folder, use the managed QuickTherm runtime if needed, and discover the installed options.

```text
wayricad tools show quick-therm
wayricad tools run quick-therm -- --help
wayricad tools run quick-therm -- board.kicad_pcb --config thermal-study.json --html artifacts/thermal-review.html --output artifacts/thermal.json
```

This is an illustrative configuration for a saved board with footprint U1. Replace the source, values and material assumptions with documented study inputs.

```json
{
  "environment": "air",
  "ambient_c": 25,
  "input_mode": "manual",
  "references": ["U1"],
  "manual_values": {
    "U1": {"power_w": 0.8, "theta_jb_k_per_w": 5.0}
  },
  "thermal_model_kind": "multilayer",
  "board_power_only": true,
  "thermal_network_settings": {
    "component_to_board_k_per_w": {"U1": 5.0},
    "grid_cells_long_axis": 80
  }
}
```

In this example the same junction-to-board datum is recorded as a source input and assigned explicitly to the network coupling. Do not add it again as an extra series resistance. See the [QuickTherm user guide](https://github.com/wayri/WayriCAD/blob/develop/quick_therm_plugin/QUICK_THERM_USER_GUIDE.md) for configuration and convergence details.

For a smoke test from the WayriCAD source checkout, use the shipped `quick_therm_plugin/examples/thermal-demo.kicad_pcb` board with the neighboring `thermal-demo-config.json` configuration. It uses illustrative dissipation and thermal data and includes two named board probes. Save all new outputs to a separate directory.

For a coordinate probe in a reviewed configuration, append a `probes` entry such as `{"label": "Near U1", "x_mm": 30, "y_mm": 20, "side": "top"}` at a verified location. Use the native part selection for a component result. A coordinate over the part returns a board field and its reported sampling context.

## Review and probe

- Check total assigned watts, per-part and copper contributions, modeled loss paths, residual and heat balance when reported, and mesh/time sensitivity. Record verdict and warnings before interpreting temperature.
- Show a board-wide map, a close-up at a relevant part or hotspot and a 3D view where it can add context. Preserve a labeled color scale and comparable range across runs. Explain when an image is a board surface map, a layer slice, or an illustrative model view.
- Pick a part, pad or board coordinate, with side/layer and time when applicable. Capture reported values and units, component loss and thermal assumptions when available, and the source object or sampled cell. Use the discrete field or numeric output for comparisons. Smoothed rendering helps locate features. Heat and temperature around a component are different quantities.
- Preserve the configuration, stable probe locations, HTML and JSON. Read exported figures and tables against the run settings and note model limits, unknowns or missing coverage near the measured locations.

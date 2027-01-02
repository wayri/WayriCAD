# WayriCAD 5.7.0 Release Notes

## Highlights

- **Native Gmsh Conformal PCB & 3D Component FEM (`quick_therm_plugin/thermal_gmsh_fem.py`)**:
  - Unstructured Frontal-Delaunay triangular meshing via Gmsh conforming to arbitrary polygon outlines, cutouts, circular mounting holes, and adaptive local hotspot refinement (`Distance` + `Threshold`).
  - 3D tetrahedral component meshing (`mesh_component_3d_gmsh`) supporting KiCad `.step`/`.stp` 3D models and conformal molded package solids.
  - Automatic solder-pad thermal resistance extraction ($R_{\text{pad}} = t_{\text{solder}} / (k_{\text{solder}} A_{\text{pad}})$) coupling 3D component die heat generation through solder pads into the conformal PCB mesh in a single monolithic sparse Newton-Raphson solve.
- **Single-Click & Forget Auto Joule Heating (`quick_therm_plugin/auto_joule.py`)**:
  - Auto-discovers power rails and candidate source/sink pad pairs from saved `.kicad_pcb` files and couples Quick PI 2.5D DC copper $I^2 R$ losses directly into QuickTherm multilayer solves (`Auto Joule` toolbar button + `wayricad_discover_power_rails` MCP tool).
- **Transient Thermal Mission Profiles & Coupling Matrix (`transient_profiles.py`, `thermal_coupling.py`)**:
  - Exact knot-integrated Step, Surge Pulse, PWM Duty-Cycle, Multi-Phase Mission Profile (`Boot → Burst → Nominal → Sleep`), and Ramp-Soak schedules with $T_{J,\max}$ margin and exceeded-duration reporting.
  - Exact linearized thermal resistance ($\theta_{JA}$) and mutual coupling matrix ($\Psi_{ij}$ in K/W).
- **Antigravity Plugin `v5.7.0` (`integrations/antigravity/`)**:
  - Upgraded to **19 MCP tools**, **4 skills**, and a zero-overlap responsive CSS Flex offline 3D HUD (`ui://wayricad/inspector.html`) with X/Y cross-section slicing, 3D tetrahedral component rendering, and non-mirrored orbit controls.

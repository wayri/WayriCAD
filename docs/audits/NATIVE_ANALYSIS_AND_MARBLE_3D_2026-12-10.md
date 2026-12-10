# Native electrical, thermal and Marble 3D validation, 10 December 2026

This audit used the installed Windows KiCad 10.0.6 runtime and D: scratch
storage. Public Marble source bytes were unchanged. The model changes are in
the local development checkout.

## Trace RLC

The analyzer pairs straight overlapping portions of the two routed legs. It
uses measured edge gap, saved dielectric dimensions and common filled copper
reference evidence. The covered families are finite-foil coupled microstrip
and centered stripline. It reports unresolved sections separately. Native
fixtures exercise these families and an intervening conductor, and cover a
through-via transition with a verified same-span return. That reduced via
model reports external loop inductance and interbarrel capacitance. See the
[Trace RLC methods and scope](../../trace_impedance_plugin/ReadMe.md).

Twenty-nine native tests passed. Eight Marble routes examined for automatic
pair validation were outside the supported result scope. The saved-board
evidence identified short projected overlaps, near copper, missing common
reference or an unsupported foil ratio. The analyzer returned the reasons
and left those routes unresolved.

## Quick SI

KiCad converted the reviewed circuit into a SPICE netlist using a dedicated
per-run IBIS cache. The installed ngspice 46 and XSPICE code models produced
adaptive nonlinear transient samples. The synthetic two-section fixture
completed at 12 ns with 534 samples. The public Marble route
`/FPGA/FPGA_14_15/EXP_INT_T` from `U1.B17` to `U68.4` used six extracted
sections and the synthetic driver and receiver models for the same 12 ns
experiment. The native plot rendered 2,945 samples per trace. The complete CLI workflow reproduced that sample count. Source voltage
ranged from 0.0129 to 3.2872 V and receiver voltage from −0.0254 to 3.3254 V.
These values apply to the assigned synthetic models and ideal common return.
See the [native Quick SI workflow](../../signal_integrity_advisor_plugin/ReadMe.md#reviewed-ibis-circuit-export).

## QuickTherm

A Gmsh 4.15.2 tetrahedral package slab refined from 1,395 to 9,959 elements.
Its computed thermal resistance changed from 12.708827 to 12.561736 K/W,
against a 12.5 K/W analytical result. The fine result differs by 0.494%.
A native board fixture coupled one saved footprint pad to a reviewed package
contact face and recovered the full 0.2 W at the prescribed board boundaries.
With 1 K/W aggregate contact resistance, the package-to-board interface rose
0.2 °C. PCB and STEP hashes were unchanged. Fixed edge and filled-zone
setpoints have steady and transient board support. The STEP package model is
steady, single-solid and homogeneous with one planar contact to a saved pad.
See the [QuickTherm modeling guide](../../quick_therm_plugin/README.md).

## Quick PI 3D

A native saved-board solve on the public Marble layout modeled
`Net-(C143-Pad1)` from `U36.1` to `TP4.1` at 1.2 V and 0.2 A. With
a 0.25 mm mesh target and 0.025 mm plating, the same 37,279-tetrahedron solved
result was used for fourteen alternating redraw trials per mode.

| Native Quick PI 3D redraw | Median | Display points |
| --- | ---: | ---: |
| Detailed | 97.8 ms | 5,000 |
| During orbit drag | 27.9 ms | 999 |

Release restored the complete detailed color array exactly. The interaction
sample retained its color range and the solved values stayed intact.
The native solve took 16.17 s in this run. These display timings use actual
wx canvases with programmatic events and cover interaction with a solved
saved-board field.

## QuickTherm 3D

On the public Marble layout, the native projected 3D overview rendered an
archived field in 474 ms and orbited at 46.7 ms median per redraw. A fresh
11-frame thermal transient took 24.446 s. Playback retained the same
camera, axes, view limits and pinned U1 probe across seven consecutive
frame changes. Median playback time was 83.2 ms per update, versus
166.4 ms when rebuilding the scene. Reused playback geometry preserved the
solved temperature and power data. See the
[QuickTherm Marble 3D audit](QUICKTHERM_MARBLE_3D_2026-12-10.md).

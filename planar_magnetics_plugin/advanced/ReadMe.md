# WayriCAD Quick Magnetics

Local engineering preview for PCB transformers, inductors and axial voice coils. The generated boards are **detached winding coupons**. Keep the original project open or work offline.

![Eight-layer winding allocation](stack.svg)

## Three-dimensional fields and passive cooling

Select template 11 (paired 175 µm), then **3D field section**. Select balanced currents, one winding alone, or a one-volt tied-winding test. Move the section slider or change planes. Hover for the nearest cell. The 0.6 mm preview uses a slice-specific color scale. An input change closes obsolete sections. For numerical comparisons, use several meshes and inspect the air boundary.

```text
python -m planar_magnetics_plugin.advanced.cli --preset 11 --field3d balanced --pitch 0.4 --sub 2 --export magnetic
python -m planar_magnetics_plugin.advanced.cli --preset 11 --field3d electric --pitch 0.4 --sub 2 --export electrostatic
python -m planar_magnetics_plugin.advanced.cli --preset 11 --passive-cm2 400 --ambient 25 --export passive
python -m planar_magnetics_plugin.advanced.cli --bank-w 5000
```

The optional PyAMG preconditioner accelerates the SciPy solve. Allow sufficient memory for fine grids. Field exports contain cell-centre coordinates in mm and three vector components in field.npz. Only the preset 11 winding paths and their stack variations are supported. The magnetostatic solver minimizes the energy of an impressed winding field plus a scalar potential gradient. It uses rectangular posts and yokes, assumed linear relative permeability 1800, smoothed width currents and ideal terminal closures. The balanced nH value represents equal opposing ampere-turns. No frequency-dependent redistribution or nonlinear core is solved in 3D. Electrostatics uses equipotential copper, a voxelized barrel/land envelope, FR4 and air. Core dielectric, floating ferrite potential, connectors, mounting hardware, mask, external returns and distributed winding voltage are excluded. This terminal capacitance cannot establish converter EMI or breakdown. Closed boundaries need sensitivity checks.

Passive screening uses a 5 W/m²K assumed air film, an effective external area coupled under both terminal wings at 2.5 K/W total, and peak-temperature iteration of uniform copper resistivity. Radiation, airflow solution, separate ferrite temperature and attachment geometry are excluded. Losses use the harmonic foil model, independently of static fields. Stop at 150 °C or nonconvergence. The 1–5000 W bank command divides output equally among independent 48 V to 12 V forward cells capped at 200 W each. It omits light-load control, bus drops, inter-cell fields, cooling interaction and qualification. Do not infer a 5 kW single-transformer rating.

## Compare forward transformers

Save edits before using **Compare 24 forward designs**. This compares fixed 48 V to 12 V templates at 140, 175 and 200 µm. Select a row to replace the inputs. Enable **Operating corners** for live analysis on a supported E32 forward stack. Preset 11 uses paired 175 µm windings. The original --sweep is a fixed-sharing estimate. Use --rank for coupled screening.

```text
python -m planar_magnetics_plugin.advanced.cli --rank
python -m planar_magnetics_plugin.advanced.cli --preset 11 --corners --export review
```

With either command, --limits accepts JSON overrides of robust.DEFAULTS, for example `{"inputs_V":[42,48,54],"max_overlap_pF":180}`. The default grid uses 40/48/56 V, 50/100/200 W, 180/200/220 kHz, 25/100 °C copper, fixed 100 °C core data, −25% AL and ±5% stack builds including opposing branch variations for parallel paths. Ideal duty tracks the output and reset voltage equals input. Sensitivity checks include the 160 mT preset swing limit, 10% reset reserve, 10% excess branch RMS, 250 pF summed projected overlap, 95% transformer efficiency and 0.25 mm fit allowance. Eligible designs are compared on the Pareto frontier with equal normalized penalties for worst loss, leakage, efficiency and branch imbalance. These illustrative targets require engineering review.

The one-dimensional foil model solves complex current division at each harmonic by enforcing equal branch voltage and balanced ampere-turns. The real power feeds QuickTherm. DC is checked against Quick PI. Fundamental series reactance divided by angular frequency gives primary leakage including internal foil inductance. Equivalent k assumes series leakage and shunt incremental magnetizing inductance. No 3D fringing, core gap field, displacement current, magnetizing copper loss, AC barrel crowding or controller model is included. Confirm winding polarity, fit, isolation, leakage, thermal margins, common-mode response and closed-loop stability independently.

## Getting started

Choose **New stack**, application, layer count, turns per layer, parallel paths and RMS currents. Enable **Rotate parallel paths** for cyclic transposition across successive series groups. Select a preset for a split primary, several boards, an actuator or an air-core FEM example. Switching templates replaces the editor contents. Save your inputs first.

Edit **Dimensions** and **Stack & paths**. Choose **Run**, then select any section above the drawing. **Export coupons** creates a new subfolder containing one KiCad PCB per segment, study.json, results.json and terminals.json. Study files reopen with **Open study**. The host PCB remains unchanged.

From the source root with KiCad Python and the magnetics dependencies available, run

```text
python -m planar_magnetics_plugin.advanced.cli --preset 0 --export forward
python -m planar_magnetics_plugin.advanced.cli --input forward/study.json --json
```

## Live comparison

**Live electrical updates** waits 160 ms after the last edit, reuses unchanged geometry and harmonic factors, and discards stale results. The chosen layer stays visible after the next solve. Choose **Polygon** or **Programmable octagon** and vary 5–48 sides, height/width ratio 1–3, angular rotation and the fractional cut at both ends of each edge (0–0.45). Increase the envelope if the turn, opening or barrel check rejects a contour.

The 200 W design family compares 70–200 µm copper at 100 °C and multiple layer orders. The split-primary design retains 5:4 at 31.25% duty. The paired 4:4 option requires 25% duty and places two paths per winding in P–S–S–P–P–S–S–P order. Both deliver an ideal 12 V at 48 V input. Check reset, regulation range, winding insulation and AC current sharing independently. At 200 µm the nominal board thickness is 2.72 mm, leaving 0.26 mm in the 2.98 mm screening window before allowance for mask, warp and tolerances. Verify copper and dielectric manufacturability before choosing a stack. Interleaving can increase interface capacitance. The sum of overlap estimates is not a measured two-terminal capacitance.

Enable **Include QuickTherm** for a separate fixed-power calculation after electrical updates. The default effective coefficient of 150 W/m²K on each face represents strong assumed cooling at 25 °C ambient. Change it to suit the assembly. The reduced thermal model uses the QuickTherm tetrahedral solver, a slotted 0.3 W/mK FR4 substrate with copper represented as axial links (390 W/mK), five contact samples across each strip, and barrel links. Core loss is spread onto central board faces. It omits explicit core solids, convection blockage, radiation, lead heat sinking, material degradation and temperature feedback. Temperatures outside material limits indicate inadequate assumed cooling. Do not interpret them as achievable operating points.

Run the fixed design sweep or a single thermal case from the source root.

~~~text
python -m planar_magnetics_plugin.advanced.cli --sweep
python -m planar_magnetics_plugin.advanced.cli --preset 10 --thermal-h 150 --export paired
~~~

## Build a custom assembly

- List boards in physical layer indexing order. Dimensions are millimetres, except copper_um. Positions x and y locate the winding box corner. z is the first copper face. A segment has homogeneous dielectric gaps and one copper thickness. Declare flex and rigid segments independently. No fold, neutral-axis or rigid-flex transition model is applied.
- Number copper sections from 0 across the entire ordered assembly. A winding with rows [[2,4],[3,5]] and turns [2,2] has two four-turn paths. Transposition changes the paths to 2→5 and 4→3. On a single multilayer board the exporter joins each path with a distinct barrel and shares its input and output lands.
- Specify measured dielectric or separator properties. limit_V_mm is optional. The full step_V is applied across each facing pair for sensitivity. The thickness times strength divided by step is a material comparison only. No creepage, partial discharge, dielectric aging or isolation qualification is included.
- For a core, supply area_mm2 and pulse duty. Enter measured AL_nH and coupling k when available. The first winding receives the pulse. Its flux swing uses V·duty/(f·N·Ae). Waveform reset, peak bias, saturation, losses and power ratings require separate review. For an actuator set field_T to the assumed uniform radial field. Force is the tangential active length times field and RMS current.
- For straight-neighbour sensitivity, supply si_reference_mm. Choose **EMerge H field** to inspect the largest complex H-vector norm in a saved Quick EMerge field JSON plane. It is separate evidence, with no automatic geometry match or full-wave launch.

## Routed designs and power screening

Select **200 W forward · 5:4** for a 48 V to 12 V nominal design at 200 kHz. The 31.25% duty and 12.5 ns full current ramps set the transformer RMS currents from ideal output power. The forward preset recalculates those currents and overrides individual winding RMS entries. Changing input voltage or turns requires adjusting duty or output voltage. The pulse reset fraction defaults to the on-time fraction. Real rectifier, regulation and magnetizing currents require additional study.

For the contour gallery start with **Transposed inductor**. Choose one of 32 fixed contours including rectangular, rounded, elliptical and polygonal windings. The width sets the horizontal dimension. A blank slot height gives a round bore. Through barrels span the entire stack. Each adjacent series pair uses its own barrel. End pads J11/J12 and J21/J22 terminate the primary and secondary. Verify the drawing against the proposed core. A rectangular cutout needs a corner-radius and tolerance review with the fabricator.

**Screen 3C95 core assemblies** selects the first fitting catalogue entry in increasing effective area. It checks minimum-area pulse swing against flux_limit_mT, centre post dimensions, board width and stack height with screening allowances. Data come from [E32 with recessed plate](https://datasheet.chipsmall.com/E32-6-20-R-3C95/172816.pdf), [E43 paired halves](https://datasheet.lcsc.com/datasheet/pdf/ed7ce540a4fba53384d9339648e081e3.pdf?productCode=C20803167) and [3C95 material curves](https://download.ferrite.de/pdf/3c95.pdf). Assumptions include a 100 °C magnet, nominal AL and zero starting flux unless start_mT is given. A monotone tenth-power excess MMF represents the knee using the typical 410 mT at 1200 A/m point and amplitude permeability 5000. This surrogate omits hysteresis, bias history, air gaps and production spread. A sinusoid-normalized generalized Steinmetz integral uses the 100 kHz, 200 mT, 290 kW/m³ reference, assumed alpha 1.5 and beta 2.5. Treat the results as sensitivity estimates.

The AC calculation uses the infinite-foil diffusion solution for each harmonic. Forward current spectra use a rectangular pulse convolved with a linear-edge smoothing window. The proximity term uses cumulative ampere-turns for opposing, balanced windings only. Other drives receive a sinusoidal skin-effect screen. Compare the full and half harmonic grids. Leads, pads, vias, field fringing, edge crowding and parallel sharing at high frequency need independent checks.

## Model limits

Quick PI solves straightened constant-width strips with ideal end electrodes, finite barrels and copper pins. Jumper lengths use the lateral offset plus thickness. contact_mohm is per joint. Loss uses DC resistance at entered temperature, excluding skin, proximity, crowding, AC current redistribution, joint fatigue and thermal feedback. The separate AC screen adds foil losses to this baseline.

Only coaxial, facing adjacent copper sections contribute projected overlap capacitance. Routed shapes use a sampled Cartesian copper mask. The separator fills the entire gap between boards. Side-by-side fringing, shielding, common-mode return and distributed voltage are unresolved. Quick SI uses an assumed straight pair and matched terminations over one mean turn. This is a sensitivity check, without winding radiation or EMI compliance.

For contiguous coaxial air windings the Planar Magnetics axisymmetric solver compares 56×112 and 104×208 grids with aligned boundaries and homogenized winding volumes. Mesh change is a sensitivity indicator. For two coils the primary short-circuit inductance is L11 − M²/L22. The model omits magnetic cores, leads and asymmetric leakage. Split winding volumes and offset coils have no FEM result.

The routed geometry supports one board, two winding banks and one section per layer. Multiboard and legacy circular two-face designs use separate coupons with aligned two-layer vias. Interboard pins and jumpers need manual layout. KiCad export accepts even layer counts and a single active face with an unused back. Check the physical stack, terminal map, connection schedule, local clearances and native DRC before any further use. No manufacturing release is implied.

[Offline help](help.html)

[Ribbon, control search and side panels](../../docs/USER_GUIDE.md#workspace-controls)

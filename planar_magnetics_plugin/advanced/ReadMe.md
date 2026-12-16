# WayriCAD Quick Magnetics

Local engineering preview for PCB transformers, inductors and axial voice coils. The generated boards are **detached winding coupons**. Keep the original project open or work offline.

![Eight-layer winding allocation](stack.svg)

## Inspect the winding

Drag the copper to orbit, Shift-drag or middle-drag to pan and use the wheel to zoom at the cursor. Hover over a trace or layer tag to inspect it. Click to isolate the layer. Esc with the canvas focused or **Stack** restores the assembly. **Top**, **Side**, **Fit** (F), and **Focus** (F11) control the view. **Spread** exaggerates layer spacing for inspection only. This is an orthographic copper preview. Use the exported PCB to inspect the final vias, joins and fill.

## Interlayer stitching

In Dimensions choose one, two, four or six holes on a routed single board. **Optimize transitions** searches forward designs using the winding RMS currents, copper thickness and plating. It compares paired X/Y, square, wider square and 3 × 2 patterns and drills from 0.30 to 0.60 mm, then remeshes three finalists. A common pattern applies to all internal transfers. Rules reject crowded geometry. The ranking first minimizes excess over an editable 35 A/mm² comparison target, then balances local power, unequal sharing and land area. This target is illustrative. Always check your fabricator's limits and temperature rise.

Select **Mesh individual contacts on Run** and **Include QuickTherm**. Isolate a layer and zoom in to see site currents. The local Quick PI model solves the straight entry and exit leads at RMS-equivalent DC with independent equipotential bore contacts. Use the 99th percentile for the sheet and inspect individual barrels. Edge peaks are mesh dependent. Ordinary winding summaries assume equal sharing within a bank. QuickTherm replaces the straight-lead DC contribution with local integrated loss and assigns each site its own axial heat. It retains distributed foil AC excess. DC mode omits high-frequency redistribution and solder hotspots. Use an appropriate effective cooling coefficient. The 150 W/m²K preset assumes strong cooling.

**Copper rods in plated holes** uses rod diameter and solder resistance per face. A copper rod across a routed board adds a parallel electrical path through both outer joints and barrel stubs. Extra thermal conductance of the rod is included in harmonic mode. On preset 1 a single axial stack transfer uses an extended tab, plated endpoints and a non-plated clearance hole in the intervening coupon. This requires matching external winding endpoints on aligned two-sided boards. Confirm fit, solder access, insulation and mechanical span independently.

CLI example: python -m planar_magnetics_plugin.advanced.cli --preset 11 --optimize-vias --thermal-h 8 --export trial

## Passive 200 W comparison and contact harmonics

Choose preset 19 for a 48 V to 12 V, 375 kHz forward transformer, two turns per side, eight 175 µm layers, 3 mm traces and transverse pairs of 0.70 mm finished bores with 50 µm plating. This operating point requires a compatible converter. Check the core window, solder access, isolation and fabrication limits. Switching semiconductor loss is outside this transformer study.

Enable **Harmonic sharing + solder heat** and **Include QuickTherm**. The passive preset starts with 8 W/m²K and zero external area. Compare 120 cm² effective exposed collector area with and without a 3 K/W core clamp. A 2.5 K/W insulated board contact and 4 K/W core-to-board path are assumed in the clamped case. These are assumed effective parameters, not measured convection coefficients. The collector is isothermal. Radiation is omitted. The UI runs fixed losses. For iterative copper resistivity at the estimated peak use the CLI.

    python -m planar_magnetics_plugin.advanced.cli --preset 19 --thermal-h 8 --passive-cm2 120 --core-clamp 3 --export passive-study

Quick PI supplies the DC reference and straight-lead contact mesh. A condensed sheet resistance matrix, uniform foil diffusion, finite parallel axial partial inductance, thin barrel wall diffusion and cylindrical rod internal impedance redistribute current at each harmonic. The DC limit must agree with the independent Quick PI solve. The model uses branch spectra from the foil solution without feeding local impedance changes back into branch balance. It omits capacitive coupling, transverse lead inductance, local external proximity fields and resonances. The per-site currents in harmonic mode are RMS including phase differences. They need not add arithmetically. The exported mesh J samples are DC only.

QuickTherm applies integrated lead and hole heating, preserves the foil proximity term and adds thermal nodes for each outer rod fillet and shared terminal joint. The 0.10 mm solder path and 50 W/mK conductivity are assumptions. Terminal and rod resistances are independently editable. Contact peak values are lumped, without voids, fatigue or microscopic fillet gradients. Compare the no-rod case by clearing Copper rods. No converter efficiency, insulation, temperature or EMI qualification is implied.

## Still-air 3D comparison

Use preset 20 (E32 air cooling, plated pair). Run the winding study, then choose 3D natural convection. This optional mode needs Numba in the analysis interpreter. It runs separately from the prescribed-film model. Export saves air.json. The CLI also writes the field arrays in air.npz.

    python -m planar_magnetics_plugin.advanced.cli --preset 20 --mount integrated --host-mm 100 --host-planes 4 --export air-study

Choose smd or tht for a separate card with four stepped copper posts. The lower pin ends in a surface foot or through a plated host hole. The upper pin fits a 0.70 mm bore. Eight tapered solder fillets use 4 axial rings and 12 sectors each with a specified joint resistance. Integrated means the winding layers continue on the base PCB around side-leg slots. No separate module solder joints or clip heat path are counted. The exported KiCad coupon is only winding copper. Mounts and host are thermal scenarios only.

The model uses nominal simplified E32 and plate dimensions, routed copper embedded as thermal strips, FR4 with 0.30 W/mK conductivity, 4 W/mK ferrite, 390 W/mK copper and 50 W/mK solder. Host spreading is the effective coverage of 35 µm copper planes outside the winding region. No additional active board power, solid heatsink or fan. Air is still in a closed horizontal-board chamber with isothermal walls. Boussinesq flow uses staggered velocities, first-order upwind transport and an artificial-compressibility steady iteration. Keep the temperature rise modest. The air grid resolves the board and core, with smaller features treated by the solid network. Projected radiation uses six normal directions, opaque faces and linearized opposing exchange. Exposed faces radiate to ambient walls with emissivity 0.90 on board and 0.85 on ferrite. This is not a full view-factor solve.

Use --air-mm 1.6 to refine the fluid grid, --no-radiation for a sensitivity run. Check converged, the heat balance, mesh and enclosure sensitivity. The fixed electrical loss screen assumes 100 °C properties. Results are comparative estimates, without package STEP import, clip preload, voids, detailed plating, insulation testing or physical calibration.

## Coreless signal links

Choose magnetic spirals or paired capacitive electrodes with one or three receivers (presets 15–18). In the link controls enter two to six unique physical layers, transmitter first. For example, 2,1,3 drives L2 and receives on L1 and L3 on a four-layer PCB. Set source amplitude in mV, load resistance and input capacitance. Use the selector above the canvas to compare the loaded response and pulse waveform. Export includes signal.csv and gain.csv.

J11/J12 drive the transmitter. J21/J22 are the first differential receiver, J31/J32 the next. Magnetic terminals share copper within one coil. Capacitive electrodes are separate. There is no shared ground across ports. Keep the electrode zones filled.

The magnetic estimate uses circular filaments. The capacitive estimate uses two plate paths including the return. The periodic response has a finite harmonic limit. Winding self-resonance, fringing, receiver noise, interference and insulation qualification require separate checks. A simulated pulse peak does not establish detection margin. Background reading includes [published coreless PCB transformer characterization](https://scholar.harvard.edu/files/sct/files/characterization_of_coreless_printed_circuit_board_pcb_transformers.pdf).

## Pulse transformers

Choose **Pulse · 1:1** (4:4 turns), **Pulse · 2:1** (4:2) or **Pulse · 1:2** (2:4). Each preset uses an E32-size opening and two parallel paths per winding across eight layers. J11 and J12 are the primary start and finish. J21 and J22 are the secondary start and finish. J11 and J21 are the same polarity for the generated paths. Inspect individual layers using the viewport selector. The coupon has four ports and no driver, clamp, rectifier or core hardware.

1. In **Dimensions** set source amplitude, repetition frequency, full linear edge duration and copper temperature.
2. In **Pulse** set the positive pulse and negative reset widths at half height, the magnitude of the negative drive, and the zero-drive delay between pulses. **Balance reset volt-seconds** adjusts reset amplitude. Set both reset fields to zero to study missing reset. The source remains connected through its series resistor between pulses.
3. Enter driver resistance, parallel secondary termination and total effective output capacitance. Enter primary-referred leakage, core AL, area and your absolute flux limit. Defaults are illustrative. Replace them for a different winding, material or load. Do not substitute tied interwinding capacitance for the output capacitance.
4. Review voltage and flux for the zero-state first cycle and periodic steady state, then **Export coupons**. The folder contains the KiCad PCB, pulse.svg, pulse.csv and the study and result JSON files. Restore study.json with **Open study**.

```text
python -m planar_magnetics_plugin.advanced.cli --preset 12 --export pulse-example
python -m planar_magnetics_plugin.advanced.cli --input pulse-example/study.json --json
```

The circuit uses Quick PI DC winding resistances, an ideal turns ratio, primary series leakage, a shunt linear magnetizing inductance AL × Np² and R || C load. Piecewise linear state transitions solve startup and periodic closure. RMS and I²R values use the periodic solution. The rise time uses the first crossings at 10% and 90% of the resistive midband target. Droop compares the 10% and 90% positions of the flat top. Flux comes from magnetizing current and may exceed the linear model range. Reset imbalance flags applied source volt-seconds, not an assumption of indefinite flux drift. See [pulse transformer design background](https://www.slac.stanford.edu/pubs/slacpubs/7500/slac-pub-7513.pdf).

Excluded effects include nonlinear gate charge, saturation, hysteresis, AC copper loss, distributed parasitics and isolation qualification. Forward-power and thermal workflows are disabled for these pulses.

## Advanced studies

Start with paired E32 template 11 and select **AC, ferrite, EMI and published cases**. Choose a study, review the editable JSON and run it. Save advanced results before changing geometry. Study settings and a SHA-256 identity travel with the results. The EI38 paper example is independent of the editor. These modes do not silently modify the fixed-loss thermal model.

```text
python -m planar_magnetics_plugin.advanced.cli --preset 11 --advanced copper --export current
python -m planar_magnetics_plugin.advanced.cli --preset 11 --advanced matrix --export capacitance
python -m planar_magnetics_plugin.advanced.cli --preset 11 --advanced emissions --export spectrum
python -m planar_magnetics_plugin.advanced.cli --preset 11 --advanced ferrite --settings material.json --export core
python -m planar_magnetics_plugin.advanced.cli --advanced publication --export comparison
```

Use a new export directory each time. The settings file is an object with the same fields shown in the study dialog. PyAMG is optional for larger field problems. Run separate mesh refinements before drawing conclusions.

- **Copper** uses three-dimensional longitudinal, lateral and thickness resistors with an FFT-accelerated vector potential. Branch currents obey KCL and projected loop voltages. The CLI exports complex RMS currents and branch midpoints in currents.npz. The two coils carry opposing 1 A RMS currents. The formulation is inspired by [Guillod et al., PyPEEC](https://doi.org/10.21105/joss.06644). This independent implementation uses a smoothed air kernel, curvilinear strips, centreline resistance, ideal end sections and lumped barrel edges. It excludes magnetic reaction of the core, full barrel currents and capacitive feedback. Check step, pitch, width cells and thickness cells against skin depth.
- **Matrix** integrates electrostatic basis-field products for three voltage nodes per winding. Voltage varies linearly along each layer. Both parallel paths share midpoint potentials. This is an energy matrix. Its off-diagonal elements need not be negative. Check the tied result against the independent solve. The approach follows the [APEC 2026 capacitance study](https://scixplorer.org/abs/2026apec.conf16891L/abstract) with a different basis.
- **Emissions** uses these six voltages in primary start, midpoint, end and secondary start, midpoint, end order. Edit the periodic pulse amplitudes and delays. The secondary floats against a series receiver and return inductance. Lines are RMS, including the trapezoidal edge spectrum. Only report the [short uniform wire approximation](https://ntrs.nasa.gov/api/citations/20160009483/downloads/20160009483.pdf) for length ≤ λ/10 and distance ≥ λ. The defaults illustrate sensitivity. They do not model the actual converter reset, chassis, cables, receiver detector, resonant modes or differential emissions. See [matrix converter commutation and shielding](https://www.mdpi.com/2079-9292/15/9/1853).
- **Ferrite** iterates local secant permeability against peak flux density in a sinusoidal open-secondary solve. Supply strictly increasing Hz and T (tesla) axes, real relative mu and tan_delta arrays indexed by frequency then flux, temperature_C and source. Interpolation uses log frequency and linear peak flux. Keep one material, temperature and bias per table. No extrapolation. Loss is first-order for small loss tangent. The example is synthetic and has no 3C95 calibration. Strong hysteresis, DC bias, harmonic coupling and displacement in the ferrite remain unresolved. See [frequency-dependent ferrite modeling](https://pmc.ncbi.nlm.nih.gov/articles/PMC6722258/).
- **Publication** reconstructs the [EI38 flyback study, Tables 3 and 5](https://doi.org/10.18618/REP.e202623) with rectangular turns and assumed materials. Compare signed errors at multiple pitches. The published primary leakage measurement is at 160 kHz. A static approximation can disagree substantially. The additional [Chen et al. Fig. 20](https://www.princeton.edu/~minjie/files/chen-planarmodel-2016.pdf) comparison is the authors’ resonance prediction versus measurement. Neither design establishes E32 accuracy.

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

## Assembly cooling and 3D results

Use the 200 W plated-pair preset (20), run the winding study and choose **3D cooling · air / vacuum**.
Select integrated windings, surface mount or through hole. Browse to a saved KiCad PCB and enter
the winding centre in absolute KiCad X,Y millimetres, or leave it blank for the outline centre.
The read-only snapshot uses one exterior contour, internal cutouts and nominal thickness.
Each edge must fit within 80 mm of the centre. Integrated mounting needs a matching eight-layer
thickness and a clear winding envelope. The E32 cutouts are prospective. Existing parts, pads,
drilled holes, copper shapes and their dissipation are excluded. Set effective host copper
in equivalent 35 µm planes. Confirm actual clearances, stack and physical placement separately.

Natural convection assumes horizontal mounting inside a still isothermal enclosure. Toggle AirSlice
to see midplane fluid temperatures. Vacuum removes fluid flow and sealed-gap gas conduction.
Specify core-to-card resistance, chassis temperature and the combined conductance of two equal
chassis links. The search compares pairs of nominal 5 mm square contacts clipped to the base
or, when enabled, the top ferrite. Heat splits according to mean patch temperatures. Locations
are local cell centres relative to the winding centre. Contact markers are symbolic. Verify
usable area, electrical isolation and strap conductance mechanically. Disable radiation for a
conduction-only sensitivity check. Radiation uses six projections with approximate internal exchange.
Conductivities and electrical losses are fixed. Results are screening estimates.

Orbit by dragging, Shift-drag to pan, zoom with the wheel and hover to probe mesh temperatures.
Switch to materials, windings or solder detail. Export a fresh folder for cooling.html and air.json
or vacuum.json. CLI example: `python -m planar_magnetics_plugin.advanced.cli --preset 20 --mount tht --base-pcb base.kicad_pcb --vacuum --core-strap --contact-w-k 0.5 --clip-k-w 5 --export cooling-run`.
Omit --vacuum and --core-strap for air. Use --no-radiation for conduction only in vacuum.

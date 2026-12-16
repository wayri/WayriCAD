# WayriCAD 5.5.0

## QuickTherm enclosure cooling

Run a saved-board thermal study, then choose **Enclosure**. Compare a horizontal board in an isothermal still-air enclosure with vacuum cooling through two candidate chassis contacts. Toggle projected radiation and inspect the reported energy balance. Use the 3D window to switch materials, focus on parts or contacts and display the air slice. File → Save study and report writes local JSON and HTML.

This independent steady estimate uses the last run’s component powers, isothermal footprint envelopes and a sheet with equivalent copper. It excludes detailed pad, via, STEP, heatsink and trace-loss geometry. Check grid sensitivity, convergence and contact clearances. The existing detailed thermal workflows remain separate.

## Quick Magnetics

Open **Design → Stack designer** to inspect multilayer windings, isolate a layer, explore pulse transformers and coreless links, and compare stitched via banks. Review harmonic current redistribution, solder heating and power transfer. Preset 20 adds air and vacuum cooling for integrated, SMD and through-hole assemblies, optional ferrite contact and saved host outlines.

These are engineering estimates. Nominal E32 geometry and equivalent host copper cannot establish physical fit, isolation or hardware qualification. The airflow calculation uses Numba. No example project data is required for installation.

# Compare two saved simulations

1. Run a study on a saved PCB and choose **Save simulation**. Keep that JSON as the baseline.
2. Change the design or study settings, solve again, and save a second JSON.
3. Use **Load simulation** to open the second run. Select **Compare runs** and **Choose baseline**. Pick the first JSON.

The viewer checks the archive identities and reports the signed difference **open run minus baseline**. A positive 1 mV drop change means the drop increased by 1 mV. A dash marks an unavailable value. The comparison leaves the plot, probes and PCB untouched and does not run a solver.

| Study | Required match | Examples of stored metrics |
| --- | --- | --- |
| Quick PI DC | Model, rail, source pads and each sink pad group | Via and planar loss in mW, signed voltage margins in mV (negative means beyond the specified bound before numerical tolerance), current in A, per-load voltage in V and drop in mV |
| Quick SI screened route | Directed endpoints, net, delay and impedance methods, frequency | Delay to rise-time ratio, series match candidate in ohms, route length in mm, delay in ps, impedance in ohms and reflection coefficients |
| QuickTherm converged network | Model and unique source references | Board site and peak temperatures in °C, junction proxy in °C and source power in W |
| QuickTherm completed transient | Same thermal scope, transient model and identical frame times | Peak over saved frames, first time it occurs, final frame peak and energy balance residual in mW |

Use verified WayriCAD simulation archives with the same project-relative board path. Unverified files, unsupported studies and mismatched scopes remain inspectable separately. A changed board digest can be intentional. A stale source means a historical result may no longer describe the current project. Identical paths alone do not establish project lineage. Check that both archives belong to your design and review settings, assumptions, mesh, boundary conditions and producer versions before attributing a change to layout. A screen or a proxy remains an estimate.

## Command line

Run `python -m wayricad_runtime.project_results_cli --project . compare baseline.json current.json` from the project directory with WayriCAD on the Python path. The JSON contains both receipts and named metrics with units. A missing value produces a null difference. An incompatible pair exits with code 2.

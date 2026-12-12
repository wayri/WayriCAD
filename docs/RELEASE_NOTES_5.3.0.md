# WayriCAD 5.3.0

Compare saved runs, find the worst sections of a route, and inspect thermal margins across time.

- Quick PI highlights sampled PDN target violations, refines local impedance peaks and exports signed impedance margins.
- Quick SI summarizes multiple lanes, including delay relative to rise time, impedance deviations and unresolved returns.
- Trace RLC ranks out-of-tolerance routes and identifies the worst measured section and layer, with coverage counts.
- QuickTherm ranks junction headroom against declared limits and flags sampled transient violations even after cooldown.
- Place A/B markers on saved PI, SI and thermal plots to measure differences. Search indexed nets with ranges such as DATA[0..7] in Quick PI and Quick SI.
- Compare two saved DC, SI or thermal studies in the viewer or CLI. Check source revisions and model assumptions before attributing a change to layout.
- Quick EMerge adds bounded template tuning and mesh coarsening, separately or together. Mesh checks cover sampled complex S parameters. Verify field convergence separately. Managed updates require runtime qualification.
- Review and Portable Web Export update the bundled KiCad WebView. Several tools gain larger working views and faster access to layout controls.

The PDN check uses an explicit lumped network. Sampling can miss narrow peaks and excursions between frames. Partial route models and unknown temperatures remain unverified.

[Installation](https://github.com/wayri/WayriCAD/blob/v5.3.0/docs/INSTALLATION.md) · [Compare runs](https://github.com/wayri/WayriCAD/blob/v5.3.0/docs/COMPARE_SAVED_RUNS.md) · [Quick EMerge](https://github.com/wayri/WayriCAD/blob/v5.3.0/quick_emerge_plugin/README.md#reverse-refinement)

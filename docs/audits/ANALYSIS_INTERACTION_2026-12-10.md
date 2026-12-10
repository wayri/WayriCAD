# WayriCAD analysis and viewport checks, 10 December 2026

Windows and KiCad 10.0.6. The comparison uses the public Marble board with
models from the WayriCAD public board showcase and the 5.1.2 showcase source
baseline (5b8347d). Board bytes were read-only and their SHA-256 stayed
identical. All timings are local measurements.

| Operation | Baseline | Candidate | Result check |
| --- | ---: | ---: | --- |
| Native display extraction, 179,131 primitives | 8.59 s | 6.44 s | Complete scene dictionaries equal, one run per revision |
| wx front copper paint, fit-scale | 366 ms | 255 ms | Median of three offscreen draws, identical pixels |
| wx front copper paint, 8× zoom | 307 ms | 59 ms | Median of three offset views, identical pixels |
| Quick SI neighbour search, four locally routed nets | 483 ms | 418 ms | Eight alternating trials, 48 pairs, identical reports apart from time |
| Quick SI neighbour search, four most routed nets | 629 ms | 524 ms | Eight alternating trials, identical 2,000 returned pairs and explicit incomplete status |
| Trace RLC 41-point sweep, 34 sections | 3.65 ms | 0.40 ms | Median on already extracted sections, legacy rows exactly equal |

[KiCad WebView 1.2.7](https://github.com/wayri/kicad-webview/releases/tag/v1.2.7)
keeps motion lightweight and restores exact copper when it settles.
WayriCAD's native wx viewport reuses polygon rings and paint styles and culls
only fully offscreen polygons. [KiCad Online Fast DC drop](https://wayri.github.io/kicad-online/)
uses selected contacts on saved copper. Here the neighbour search uses
conservative spatial rejection before exact gap calculation and keeps its
existing candidate and output budgets. Its timings cover geometric proximity
with the optional NEXT model disabled. These timings cover saved-board display and geometric analysis.

The optional distributed RLGC sweep uses exp(+jωt), an entered effective loss
tangent and a single straight section with supported reference geometry.
An analytical distortionless line verifies real characteristic impedance and
propagation. On Marble, a B.Cu section yielded 60.9336 − j0.2787 Ω and
0.00216254 dB forward propagation loss at 1 GHz with effective tanδ = 0.02.
The rest of that route retained its partial coverage status. See the
[Trace RLC model and checks](../../trace_impedance_plugin/ReadMe.md).

QuickTherm's saved native fixture at 1,500 Pa rejected the declared 0.2 W
through convection with radiation and mounting conduction disabled. With
zero gas heat-transfer coefficient, the temperature field and heat balance
matched the corresponding vacuum run exactly. Pressure is recorded alongside
the entered coefficient. See the
[QuickTherm model and settings](../../quick_therm_plugin/README.md).

Quick SI's Touchstone fixtures verify unequal S12 and S21 in both two-port
orders, row order in a three-port matrix, the declared common reference, and
complex conversion. These are checks of sampled network import. See the
[Quick SI import scope](../../signal_integrity_advisor_plugin/ReadMe.md#optional-nubis-signalintegrity-interoperability).

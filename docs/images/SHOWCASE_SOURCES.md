# README Showcase Sources

The banner assembles existing program captures and computed results. Images are
scaled proportionally, without cropping, recolouring, smoothing away numerical
detail or changing values. Headings and captions are added outside the images.
There are no generated substitute plots or fabricated application screenshots.

| Panel | Original image | Context and limitations |
|---|---|---|
| Power integrity | [Native Quick PI viewport](../../quick_pi_plugin/help-native-viewport.png) | Public Marble board, declared source/load example; the capture states mesh convergence is not verified. [Model guide](../../quick_pi_plugin/README.md). |
| 3D thermal analysis | [QuickTherm demonstration](../../quick_therm_plugin/examples/quicktherm-3d-3.6.38.png) | Assumed-load demonstration on a thermal example board; shared thin-sheet field, not CFD; STEP models disabled. [Guide](../../quick_therm_plugin/README.md). |
| AESA steering | [30-degree radiation view](../../examples/quick_emerge/research_antennas/images/aesa-vnext/30/3d-radiation.png) | Ideal array factor with isotropic elements; normalized relative field, not a full-wave array solution or measured gain. [Research examples](../../examples/quick_emerge/research_antennas/README.md). |
| Antenna fields | [WLAN 3D electric field](../../examples/quick_emerge/research_antennas/images/dense/wlan-field-3d.png) | Original solved samples at Z = 2 mm and 2.45 GHz. Visible sampling is retained; paper-derived reconstruction, not measured hardware. [Reproduction and qualification limits](../../examples/quick_emerge/research_antennas/README.md). |
| Magnetic fields | [Coupled-field window](../../planar_magnetics_plugin/help-coupled-field.png) | Independent coaxial transformer geometry, primary 1 A and secondary open; not inferred from PCB traces. Mesh/domain convergence is not certified. [Guide](../../planar_magnetics_plugin/ReadMe.md). |
| Signal integrity | [RLC eye/step comparison](../../signal_integrity_advisor_plugin/help-board-rlc-eye.png) | Two synthetic 60 mm PCB routes, explicit source/load assumptions; skin/dielectric losses and IBIS absent. Not measured or protocol-qualified. [Guide](../../signal_integrity_advisor_plugin/ReadMe.md). |

Regenerate from the repository root with Node.js and the existing `sharp`
dependency available: `node tools/generate_showcase_banner.cjs`.
The banner is a visual index; open the originals and guides for readable scales,
complete assumptions and the capabilities of the current plugin version.

## 5.1.2 release captures

Both captures use the public [KERO Encoder design by Yawar Badri](https://github.com/wayri/KERO/tree/7be8fef589bc28eee149323e3790ef95b0873032/encoder)
as shipped in the [KiCad WebView 1.2.6 release ZIP](https://github.com/wayri/kicad-webview/releases/tag/v1.2.6).
The source PCB SHA-256 is `08437dcfd8f304786d4f3444a26bd56c443661ea22bd25d69c3900906c6ef109`.

- [WebView schematic](wayricad-5.1.2-webview-schematic.png) shows the `bank1.kicad_sch` sheet in a WayriCAD 5.1.2 Portable Web Export, with the project sidebar open. The export records WebView commit `48a5ee0da7216f09cd6e38de4129bd8c22554877`.
- [Pin-to-pin interface map](wayricad-5.1.2-pin-to-pin.png) shows the native KiCad 10 board data exported by WayriCAD 5.1.2 Pin Extractor. The selection is `U1,C1,C2,C3,BT1`, centered on `U1`. Timing and power labels are explicit display overrides. Links show shared nets between selected endpoints.

The PNGs are browser captures of the generated offline HTML at 1440 × 920.

## 5.2.0 release captures

These are native Windows plugin screenshots from the 5.2.0 validation work. The PNGs are included at their original dimensions.

- [QuickTherm top-side view](wayricad-5.2.0-marble-quicktherm-3d.png) and [bottom-side view](wayricad-5.2.0-marble-quicktherm-3d-bottom.png) use a model-path-adapted copy of the [public Berkeley Lab Marble design](https://github.com/BerkeleyLab/Marble/tree/a426777d92c0f22a546d4740b419a3937e0c1f90). KiCad 10.0.6 supplied the saved placements and FreeCAD 1.1 tessellated the placed STEP bodies. The steady-state study assigns 5.00 W to U1, 2.00 W to U35, 0.33 W to U36 and 0.60 W to U37, at 25 °C ambient. It models 676 solder-ball paths for U1 and exposed-pad solder paths for U36 and U37. The display omits the small ball solids. U35 uses board deposition with a footprint outline because its STEP model was unavailable. Probe labels show simulated package-body temperatures. The study uses assumed loads, cooling and effective package properties.
- [Fanout Generator Focus view](wayricad-5.2.0-fanout-focus.png) uses a small validation fixture with an existing routed connection. The board canvas increased from 688 × 308 to 986 × 432 pixels when focused and returned to its original size on exit. The screenshot shows a preview with zero current candidates.
- [Mechanical Check 2D workspace](wayricad-5.2.0-mechanical-2d.png) shows footprint envelopes, a measured gap and the findings panel on a validation fixture. This 2D check leaves component heights unchecked.

# WayriCAD 5.1.2

- **Portable Web Export** bundles the official [KiCad WebView 1.2.6](https://github.com/wayri/kicad-webview/releases/tag/v1.2.6) viewer, including compact schematic navigation, sheet search, and improved PCB cross-selection into repeated schematic sheets. The offline package retains the upstream release, source, and license records.
- **Pin Extractor** adds [pin-to-pin interface diagrams](../extract_pins_plugin/ReadMe.md#pin-to-pin-interface-diagram) with exact shared nets and pin identifiers. Export an offline HTML diagram from the plugin or use the `board-interface-diagram` CLI command.
- **Constraint Studio** adds an [illustrated layer-routing walkthrough](guides/WAYRICAD_LAYER_CHANGE_GUIDE.html) and a [six-page PDF](../output/pdf/WayriCAD_Constraint_Studio_Layer_Change_Guide.pdf). The guide covers selecting nets, previewing layer assignments, and validating changes in KiCad 10.

Install or update the plugins through [KiCad Plugin and Content Manager](INSTALLATION.md). Individual PCM ZIPs are available from the [release downloads](https://github.com/wayri/WayriCAD/releases/tag/v5.1.2).

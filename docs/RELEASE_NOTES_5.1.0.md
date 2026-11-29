# WayriCAD 5.1.0

- **Portable Web Export upgraded to KiCad WebView 1.2.2**: brings native X-ray translucent 3D selection highlight, bundled VRML/GLB 3D model loading via `loadAsset`, full-height viewport layout across narrow/split panes, a collapsible project sidebar, and a direct top-bar **ⓘ Properties** toggle in Schematic, PCB Layout, and 3D views.
- **BOM Studio CLI fix**: `python -m bom_studio_plugin.cli` now resolves its local `bomstudio` package cleanly from the repository root without requiring a manual `PYTHONPATH` override.
- **Measured local benchmarks & workflow scope**: added reproducible local wall-clock and analytical benchmark tables to the main `README.md` and critical plugin READMEs (`Quick PI`, `Planar Magnetics`, `Quick SI`, `Trace RLC`, `Mechanical Check`, `Portable Web Export`), keeping numerical limits and commercial signoff distinctions explicit.
- **All 27 plugins validated**: 27/27 packages compile and import cleanly under KiCad 10.0.6 Python, documentation and local illustrations pass `tools/validate_docs.py`, and all 27 PCM packages + wheel/sdist pass `tools/validate_packages.py`.

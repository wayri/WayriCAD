# WayriCAD 5.3.3

This patch fixes missing Python modules on machines where WayriCAD is installed through KiCad without a development checkout.

- Component Arranger, Trace Refiner and Silkscreen Placer now include the net filter used when searching names.
- Layer Counter includes its saved-board refresh helper. Project Fusion and Variant Manager also receive the complete shared runtime.
- Package validation checks every shared Python module before distribution. A regression test exercises bus filtering from an extracted plugin in isolation.

Refresh KiCad PCM, update the installed WayriCAD plugins and restart KiCad. For a manual installation, use **Install from File** with the individual PCM ZIPs.

If PCM reports **Download is too large**, [download the complete offline kit](https://github.com/wayri/WayriCAD/releases/download/v5.3.3/WayriCAD-offline-5.3.3.zip), extract it and follow README.txt. The offline installer preserves backups and leaves PCM version records unchanged. [Repository troubleshooting](https://github.com/wayri/WayriCAD/blob/v5.3.3/docs/RELEASE_NOTES_5.3.2.md) is available in the previous release notes.

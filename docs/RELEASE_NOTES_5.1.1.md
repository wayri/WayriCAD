# WayriCAD 5.1.1

## Quick SI

- **Native Live** screens the current unsaved PCB using a selective KiCad snapshot. It refreshes the electrical results after an editor commit while preserving the selected endpoints and board view.
- Manual Native Live screens clear stale results when the board changes. Continuous screening can be turned on from the same workspace.
- The routing feedback includes section-level electrical findings, return-path evidence and precise PCB navigation. The Lossy Channel workspace supports explicit series component models and frequency-domain two-port results, with unsupported channel sections called out.

Open **Tools → External Plugins → WayriCAD Quick SI — Native Live** in KiCad 10. The standard Quick SI action remains available for saved-board workflows. See the [Quick SI user guide](../signal_integrity_advisor_plugin/USER_GUIDE.md) for setup and model limits.

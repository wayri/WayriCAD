# WayriCAD 5.3.5

## A shared workspace for the 27 released plugins

- Native workspaces group visible actions in a compact ribbon. Use Find to focus a control, Panels to size sidebars and Commands when the window is narrow. Analytics Studio has a matching icon set and responsive navigation.
- Quick PI’s multi-net study has a searchable pad table. Combine a rail and a reference, such as `3V3 J`. Terminal IDs are optional. Fixed a missing import when checking the saved board before spacing review.
- Drag the Quick SI channel evidence panel to resize it. QuickTherm explains how to start a coupled 3D inspection. Trace RLC distinguishes manually entered dimensions from route data.
- Planar Magnetics groups geometry, load and excitation settings. Plot labels and measurement columns adapt to display scaling.
- Layer Counter now handles the embedded editor refusing to allocate a temporary board. Verification still fingerprints the detached geometry before applying.
- Fanout previews requested just after Save no longer get cancelled by the next saved-board refresh.

## Native checks and scope

Windows, KiCad 10.0.6, 200% display scaling. The screenshots show packaged windows opened inside PCB Editor on a copy of the [Marble board](https://github.com/BerkeleyLab/Marble). The Quick PI table used pad identities from the open board. The coil is a standalone example, not an extracted Marble winding. No copper was applied. These checks cover the shown workflows, not every control or OS. No solver accuracy or speed claims are implied.

[Workspace guide](USER_GUIDE.md#workspace-controls) · [Installation](INSTALLATION.md)

"""Quick Magnetics workstation navigation. All PCB edits use ReviewedGeometry."""
from pathlib import Path

import wx

from wayricad_runtime.help import open_help
from wayricad_runtime.visual_feedback import bitmap, decorate_button


def menu_bar(frame, groups):
    bar = wx.MenuBar()
    for name, actions in groups:
        menu = wx.Menu()
        for label, role, handler in actions:
            item = wx.MenuItem(menu, wx.ID_ANY, label)
            icon = bitmap(role, frame)
            if icon.IsOk():
                item.SetBitmap(icon)
            menu.Append(item)
            frame.Bind(wx.EVT_MENU, handler, item)
        bar.Append(menu, name)
    frame.SetMenuBar(bar)


def workspace(frame, panel, root):
    def page(index):
        return lambda _: frame.tabs.SetSelection(index)

    def tools(index):
        def activate(_event):
            frame.tabs.SetSelection(0)
            frame.design_splitter.GetWindow1().SetSelection(index)
        return activate

    def help_page(name):
        return lambda _: open_help(frame, Path(__file__).parent / name)

    def fit(event):
        frame.tabs.SetSelection(0)
        frame.preview.fit(event)

    files = [
        ("Import cores…", "open", frame.load_cores),
        ("Export cores…", "save", frame.save_cores),
        ("Export winding JSON…", "report", frame.export_json),
        ("Export copper CSV…", "report", frame.export_csv),
        ("Export motion…", "report", frame.export_motion),
        ("Close\tCtrl+W", "cancel", lambda _: frame.Close()),
    ]
    edit = [("Undo last PCB apply", "undo", frame.undo),
            ("Redo PCB apply", "redo", frame.redo)]
    views = [("Winding\tCtrl+1", "layers", page(0)), ("LCR and parasitics\tCtrl+2", "probe", page(1)),
             ("Field and actuator\tCtrl+3", "run", page(2)), ("Fit winding", "fit", fit),
             ("Clear winding probes", "clear", frame.preview.clear_probes)]
    design = [("Winding geometry", "layers", tools(0)), ("Drive and core", "settings", tools(1)),
              ("Stack designer…\tCtrl+Shift+M", "layers", frame.open_studio),
              ("Custom core…", "edit", frame.edit_core), ("Inspect STEP core…", "preview", frame.inspect_step_core),
              ("Motor and EMF…", "run", frame.motor_workbench),
              ("Sensors and speaker…", "probe", frame.transducers)]
    solve = [("Preview winding\tF5", "preview", frame.analyze),
             ("Core saturation sweep…", "validate", frame.core_sweep),
             ("Axisymmetric field…", "layers", frame.axisymmetric_field),
             ("Coupled motion", "run", frame.run_dynamics),
             ("Equivalent model and report…", "report", frame.equivalent_model),
             ("Winding thermal study…", "probe", frame.thermal_workbench)]
    pcb = [("Placement settings", "settings", tools(2)), ("Review placement", "preview", frame.show_pcb),
           ("Clear placement", "clear", frame.clear_preview), ("Apply reviewed geometry", "validate", frame.commit)]
    help_items = [("Workbench guide", "help", help_page("help.html")),
                  ("Stack designer guide", "help", help_page("advanced/help.html"))]
    menu_bar(frame, [("&File", files), ("&Edit", edit), ("&View", views), ("&Design", design),
                     ("&Simulation", solve), ("&PCB", pcb), ("&Help", help_items)])
    ribbon = wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
    for caption, (label, role, handler) in [
        ("Import", files[0]), ("Winding", views[0]), ("Stack designer", design[2]),
        ("Preview", solve[0]), ("Field", solve[2]), ("Thermal", solve[5]),
        ("Report", solve[4]), ("PCB review", pcb[1]), ("Export", files[2]),
    ]:
        button = wx.Button(panel, label=caption, style=wx.BU_EXACTFIT)
        decorate_button(button, role)
        button.SetToolTip(label)
        button.Bind(wx.EVT_BUTTON, handler)
        ribbon.Add(button, 0, wx.RIGHT | wx.BOTTOM, panel.FromDIP(4))
    root.Add(ribbon, 0, wx.EXPAND | wx.LEFT, panel.FromDIP(6))
    row = wx.BoxSizer(wx.HORIZONTAL)
    rail = wx.ScrolledWindow(panel, style=wx.VSCROLL)
    rail.SetScrollRate(0, rail.FromDIP(12))
    column = wx.BoxSizer(wx.VERTICAL)
    rail.SetSizer(column)
    sections = [
        ("Design", [("Stack", design[2]), ("Core", design[3]), ("Motor", design[5]), ("Sensor", design[6])]),
        ("Study", [("Sweep", solve[1]), ("Field", solve[2]), ("Motion", solve[3]),
                   ("LCR", solve[4]), ("Heat", solve[5])]),
        ("PCB", [("Review", pcb[1]), ("Fit", views[3])]),
    ]
    for title, actions in sections:
        heading = wx.StaticText(rail, label=title)
        heading.SetFont(heading.GetFont().Bold())
        column.Add(heading, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.ALL, rail.FromDIP(6))
        for caption, (label, role, handler) in actions:
            button = wx.Button(rail, label=caption, style=wx.BU_EXACTFIT)
            decorate_button(button, role)
            button.SetToolTip(label)
            button.Bind(wx.EVT_BUTTON, handler)
            column.Add(button, 0, wx.EXPAND | wx.BOTTOM, rail.FromDIP(3))
    rail.SetMinSize((column.GetMinSize().width + wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, rail), 1))
    rail.FitInside()
    row.Add(rail, 0, wx.EXPAND | wx.LEFT, panel.FromDIP(4))
    row.Add(frame.tabs, 1, wx.EXPAND | wx.ALL, panel.FromDIP(5))
    root.Add(row, 1, wx.EXPAND)
    frame.tool_rail = rail

    def toggle(event):
        rail.Show(event.IsChecked())
        panel.Layout()
    item = frame.GetMenuBar().GetMenu(2).AppendCheckItem(wx.ID_ANY, "Side tools")
    item.Check(True)
    frame.Bind(wx.EVT_MENU, toggle, item)


def winding_scene(used):
    """Use copper midplanes in millimetres. Do not infer links between sections."""
    paths, names = [], []
    for key, row in used.items():
        name = row["name"]
        if name not in names:
            names.append(name)
        points = [[x + row["x"], y + row["y"], row["z"]] for x, y in row["points"]]
        if len(points) > 1:
            label = f"{name} · PCB {row['board']+1} · L{row['layer']+1} · Z {row['z']:.4g} mm · {key}"
            paths.append(dict(label=label, layer=name, points=points))
    if not paths or sum(len(row["points"]) for row in paths) > 100000:
        raise ValueError("Run a winding study with up to 100,000 path vertices first.")
    return dict(label="Winding stack", paths=paths, physicalDepth=True, layers=names, flip_y=True,
                note="Copper centerlines at stack depths · no vias or core solids · colors distinguish windings")


def field_scene(result, data):
    import numpy as np
    from wayricad_runtime.inspect_3d import field_scene as scalar
    values = np.asarray(data["magnitude"])
    axes = [np.asarray(data[key]) for key in "xyz"]
    if values.shape != tuple(map(len, axes)):
        raise ValueError("Field cell dimensions do not match the sample axes.")
    # Keep the peak in a bounded display without changing the underlying field.
    valid = np.flatnonzero(np.isfinite(values))
    count = len(valid)
    if count > 100000:
        peak = valid[values.flat[valid].argmax()]
        valid = np.unique(np.r_[valid[np.linspace(0, count-1, 99999, dtype=int)], peak])
    xyz = np.column_stack([a[i] for a, i in zip(axes, np.unravel_index(valid, values.shape))])
    return scalar(f"{result['mode']} ({result['field_units']})", xyz, values.flat[valid],
                  note=f"Linear static screen · {len(valid):,} of {count:,} finite cell centers · verify mesh convergence")

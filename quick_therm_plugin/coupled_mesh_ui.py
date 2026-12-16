
"""Native QuickTherm inspection of a reviewed coupled thermal mesh."""

import threading

import numpy as np
import wx
from matplotlib.colors import BoundaryNorm, ListedColormap, Normalize
from matplotlib.figure import Figure
from matplotlib.cm import ScalarMappable
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from .coupled_mesh_results import (
    read_coupled_result, read_via_profiles, run_coupled_mesh, save_coupled_result,
)
from .plot_canvas import FigureCanvasWxAgg, NavigationToolbar2WxAgg


class CoupledMeshFrame(wx.Frame):
    def __init__(self, parent, board_path):
        from pathlib import Path

        super().__init__(parent, title="QuickTherm · Coupled 3D", size=(1200, 790))
        self.SetMinSize(self.FromDIP((720, 520)))
        self.directory = Path(board_path).parent
        self.mesh_path = None
        self.result = None
        self.profiles = []
        self._section_display = None
        self._operation = None
        self._cancelled = threading.Event()
        self._closed = False
        panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        from wayricad_runtime.ribbon import heading
        heading(panel,layout,'Coupled 3D thermal study','Open a mesh to solve, or load a saved result to inspect sections and via profiles.')
        actions = wx.WrapSizer(wx.HORIZONTAL)
        self.open_mesh = self._button(panel, actions, "Open mesh…", self._open_mesh)
        self.solve = self._button(panel, actions, "Solve", self._solve)
        self.open_result = self._button(panel, actions, "Open result…", self._open_result)
        self.save_result = self._button(panel, actions, "Save result…", self._save_result)
        self.open_profiles = self._button(panel, actions, "Open via profiles…", self._open_profiles)
        self.stop = self._button(panel, actions, "Cancel solve", self._stop)
        self.inspect_surface = self._button(panel, actions, "Inspect 3D…", self._inspect_surface)
        layout.Add(actions, 0, wx.EXPAND | wx.ALL, self.FromDIP(6))
        self.source = wx.StaticText(panel, label="Open a reviewed thermal tetrahedral mesh (NPZ).")
        layout.Add(self.source, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, self.FromDIP(8))

        controls = wx.WrapSizer(wx.HORIZONTAL)
        self.mode = self._choice(panel, controls, "View", ["3D temperature"], self._change_mode)
        self.axis = self._choice(panel, controls, "Plane normal", ["X (Y–Z)", "Y (X–Z)", "Z (X–Y)"],
                                 self._change_axis, selected=2)
        controls.Add(wx.StaticText(panel, label="Position (mm)"), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.position = wx.SpinCtrlDouble(panel, min=0, max=1, inc=.1, initial=0,
                                          size=self.FromDIP((102, -1)), style=wx.TE_PROCESS_ENTER | wx.SP_ARROW_KEYS)
        self.position.SetDigits(4)
        self.position.Bind(wx.EVT_TEXT_ENTER, self._draw_section)
        controls.Add(self.position, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        self.slice = self._button(panel, controls, "Show section", self._draw_section)
        self.via = self._choice(panel, controls, "Via", [], self._draw_profile)
        self.depth_scale = wx.CheckBox(panel, label="Enlarge Z 3×")
        self.depth_scale.SetToolTip("Display only. Dimensions and calculated temperatures stay unchanged.")
        self.depth_scale.Bind(wx.EVT_CHECKBOX, self._rescale_depth)
        controls.Add(self.depth_scale, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        layout.Add(controls, 0, wx.EXPAND | wx.ALL, self.FromDIP(6))

        self.figure = Figure(figsize=(9, 6), dpi=100)
        self.canvas = FigureCanvasWxAgg(panel, wx.ID_ANY, self.figure)
        self.canvas.mpl_connect("button_press_event", self._probe_section)
        layout.Add(self.canvas, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, self.FromDIP(6))
        bar = NavigationToolbar2WxAgg(self.canvas)
        bar.Realize()
        layout.Add(bar, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, self.FromDIP(6))
        self.status = wx.StaticText(panel, label="The mesh supplies material, boundary and contact definitions.")
        layout.Add(self.status, 0, wx.EXPAND | wx.ALL, self.FromDIP(8))
        panel.SetSizer(layout)
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self)
        self._empty_view("The coupled field appears here after a solve or when you open a matching result.")
        self.Bind(wx.EVT_CLOSE, self._close)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._destroyed)
        self._buttons()
        self.CentreOnParent()

    @staticmethod
    def _button(panel, sizer, label, handler):
        button = wx.Button(panel, label=label, style=wx.BU_EXACTFIT)
        button.Bind(wx.EVT_BUTTON, handler)
        sizer.Add(button, 0, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 4)
        return button

    @staticmethod
    def _choice(panel, sizer, label, options, handler, selected=0):
        sizer.Add(wx.StaticText(panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        widget = wx.Choice(panel, choices=options)
        if options:
            widget.SetSelection(selected)
        widget.Bind(wx.EVT_CHOICE, handler)
        sizer.Add(widget, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 5)
        return widget

    def _choose(self, label, suffix, *, save=False, name=""):
        from pathlib import Path

        directory = self.mesh_path.parent if self.mesh_path else self.directory
        style = wx.FD_SAVE if save else wx.FD_OPEN | wx.FD_FILE_MUST_EXIST
        with wx.FileDialog(self, label, defaultDir=str(directory), defaultFile=name,
                           wildcard=f"{suffix.upper()} (*.{suffix})|*.{suffix}", style=style) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                path = Path(dialog.GetPath())
                return path.with_suffix(f".{suffix}") if save and not path.suffix else path
        return None

    def _buttons(self):
        ready = self._operation is None
        result = self.result is not None
        selection = self.mode.GetStringSelection()
        section = selection.startswith("Section")
        for button, allowed in (
            (self.open_mesh, True), (self.solve, self.mesh_path is not None),
            (self.open_result, self.mesh_path is not None), (self.save_result, result),
            (self.open_profiles, result), (self.mode, result), (self.axis, section and result),
            (self.inspect_surface, result),
            (self.position, section and result), (self.slice, section and result),
            (self.via, selection == "Via profile" and bool(self.profiles)),
            (self.depth_scale, result and (selection == "3D temperature"
                                           or (section and self.axis.GetSelection() != 2))),
        ):
            button.Enable(ready and allowed)
        self.stop.Enable(self._operation == "solve")

    def _start(self, key, label, action, finish):
        if self._operation is not None or self._closed:
            return
        self._operation = key
        self._cancelled.clear()
        self.status.SetLabel(label)
        self._buttons()

        def worker():
            try:
                value, error = action(), None
            except Exception as exc:
                value, error = None, exc
            wx.CallAfter(deliver, value, error)

        def deliver(value, error):
            if self._closed:
                return
            self._operation = None
            try:
                if error is None and self._cancelled.is_set():
                    raise InterruptedError("Coupled 3D solve cancelled.")
                if error is not None:
                    raise error
                finish(value)
            except Exception as exc:
                self.status.SetLabel(str(exc))
            self._buttons()

        threading.Thread(target=worker, name="QuickTherm coupled 3D", daemon=True).start()

    def _open_mesh(self, _event):
        path = self._choose("Open reviewed coupled mesh", "npz")
        if path:
            self.mesh_path = path
            self.result = None
            self.profiles.clear()
            self.via.Clear()
            self.mode.SetItems(["3D temperature"])
            self.mode.SetSelection(0)
            self.source.SetLabel("Mesh  " + path.name)
            self.source.SetToolTip(str(path))
            self._empty_view("Choose Solve or Open result to display nodal temperatures.")
            self.status.SetLabel("Mesh selected.")
            self._buttons()

    def _solve(self, _event):
        self._start("solve", "Solving the reviewed mesh in the QuickTherm worker…",
                    lambda: run_coupled_mesh(self.mesh_path, self._cancelled.is_set), self._load_result)

    def _open_result(self, _event):
        path = self._choose("Open coupled thermal result", "npz")
        if path:
            self._start("open", "Checking saved result identity…",
                        lambda: read_coupled_result(self.mesh_path, path), self._load_result)

    def _save_result(self, _event):
        path = self._choose("Save coupled temperatures to a new file", "npz", save=True,
                            name=self.mesh_path.stem + "-temperatures.npz")
        if path:
            def finished(_value):
                self.status.SetLabel("Saved " + path.name)
            self._start("save", "Saving source-bound nodal temperatures…",
                        lambda: save_coupled_result(path, self.result), finished)

    def _open_profiles(self, _event):
        path = self._choose("Open via profile evidence for this mesh", "json")
        if path:
            self._start("profiles", "Checking via profile mesh identity…",
                        lambda: read_via_profiles(path, self.result.mesh_sha256), self._load_profiles)

    def _load_profiles(self, profiles):
        self.profiles = profiles
        self.via.SetItems([f"{item[0]} · {item[1][0]:.3f}, {item[1][1]:.3f} mm" for item in profiles])
        self.via.SetSelection(0)
        modes = ["3D temperature", "Section temperature"]
        if self.result.has_materials:
            modes.append("Section materials")
        self.mode.SetItems(modes + ["Via profile"])
        self.mode.SetStringSelection("Via profile")
        self._draw_profile()

    def _load_result(self, result):
        self.result = result
        self.profiles.clear()
        self.via.Clear()
        modes = ["3D temperature", "Section temperature"]
        if result.has_materials:
            modes.append("Section materials")
        self.mode.SetItems(modes)
        self.mode.SetSelection(0)
        self._set_section_range()
        self.source.SetLabel(f"{result.mesh_path.name}  ·  {len(result.tetrahedra):,} solid elements  ·  "
                             f"SHA-256 {result.mesh_sha256[:16]}…")
        self.source.SetToolTip(str(result.mesh_path))
        self._draw_surface()

    def _change_mode(self, _event):
        self._buttons()
        view = self.mode.GetStringSelection()
        if view == "3D temperature":
            self._draw_surface()
        elif view == "Via profile":
            self._draw_profile()
        else:
            self._draw_section()

    def _set_section_range(self):
        axis = self.axis.GetSelection()
        lower, upper = self.result.bounds_mm[:, axis]
        self.position.SetRange(float(lower), float(upper))
        self.position.SetIncrement(float((upper - lower) / 100))
        self.position.SetValue(float((lower + upper) / 2))

    def _change_axis(self, _event):
        self._set_section_range()
        self._draw_section()

    def _show_status(self, description):
        evidence = self.result.evidence
        low, high = self.result.color_range_c
        text = f"{description}  ·  Mesh range {low:.3g}–{high:.3g} °C"
        if all(k in evidence for k in ("solve_s", "balance_w")):
            text += f"  ·  Solve {float(evidence['solve_s']):.3g} s  ·  Heat residual {float(evidence['balance_w']):.3g} W"
        self.status.SetLabel(text)

    def _norm(self):
        low, high = self.result.color_range_c
        if low == high:
            low, high = low - .5, high + .5
        return Normalize(low, high)

    def _empty_view(self, message):
        self._section_display = None
        self.figure.clear()
        axes = self.figure.add_subplot()
        axes.set_axis_off()
        axes.text(.5, .55, message, ha="center", va="center", transform=axes.transAxes)
        self.canvas.draw_idle()

    def _inspect_surface(self, _event):
        from wayricad_runtime.inspect_3d import field_scene, inspect_3d
        data = self.result
        if data is not None:
            inspect_3d(self, lambda: field_scene(
                "Temperature (°C)", data.nodes_mm, data.temperatures_c, data.surface_faces,
                note="Exterior FEM surface · clipping reveals the shell only · use Section for interior temperatures"))

    def _draw_surface(self, _event=None):
        self._section_display = None
        data = self.result
        surface = data.surface_faces
        if len(surface) > 200_000:
            self._empty_view("The mesh has too many exterior faces for the native renderer. Use the exact section views.")
            self._show_status("3D display budget exceeded")
            return
        self.figure.clear()
        axes = self.figure.add_subplot(projection="3d")
        colors = ScalarMappable(norm=self._norm(), cmap="inferno")
        artist = Poly3DCollection(data.nodes_mm[surface],
                                  facecolors=colors.to_rgba(data.temperatures_c[surface].mean(axis=1)),
                                  edgecolors="none", linewidths=0)
        axes.add_collection3d(artist)
        low, high = data.bounds_mm
        span = high - low
        pad = span * .035
        axes.set_xlim(low[0] - pad[0], high[0] + pad[0])
        axes.set_ylim(high[1] + pad[1], low[1] - pad[1])
        axes.set_zlim(low[2] - pad[2], high[2] + pad[2])
        axes.set_box_aspect(span * [1, 1, 3 if self.depth_scale.GetValue() else 1])
        axes.set(xlabel="X (mm)", ylabel="Y (mm)", zlabel="Z (mm)")
        self.figure.colorbar(colors, ax=axes, label="Temperature (°C)", shrink=.72, pad=.08)
        self.canvas.draw_idle()
        self._show_status("Exterior mesh surfaces · drag to orbit")

    def _rescale_depth(self, _event):
        if self.mode.GetStringSelection() == "3D temperature":
            self._draw_surface()
        elif self._section_display is not None:
            self._section_display[0].set_aspect(3 if self.depth_scale.GetValue() else "equal")
            self.canvas.draw_idle()

    def _draw_section(self, _event=None):
        from .thermal_sections import section_triangles

        data = self.result
        axis = "xyz"[self.axis.GetSelection()]
        coordinate = self.position.GetValue()
        material_view = self.mode.GetStringSelection() == "Section materials"

        def section():
            return section_triangles(data.nodes_mm, data.tetrahedra, data.temperatures_c,
                                     axis, coordinate, material_ids=data.material_ids)

        self._start("section", "Intersecting the tetrahedra with the section plane…", section,
                    lambda clipped: self._present_section(clipped, axis, coordinate, material_view))

    def _present_section(self, clipped, axis, coordinate, material_view):
        points, triangles, values, materials = clipped
        if not len(triangles):
            self._empty_view("This plane does not intersect the modeled solids.")
            self._show_status("Plane outside solid support")
            return
        self.figure.clear()
        axes = self.figure.add_subplot()
        if material_view:
            ids, index = np.unique(materials, return_inverse=True)
            from matplotlib import colormaps

            swatches = colormaps["tab20"](np.linspace(0, 1, len(ids)))
            color = axes.tripcolor(points[:, 0], points[:, 1], triangles, facecolors=index,
                                   cmap=ListedColormap(swatches),
                                   norm=BoundaryNorm(np.arange(len(ids) + 1) - .5, len(ids)))
            title = "Mesh material" if self.result.material_names else "Mesh material ID"
            bar = self.figure.colorbar(color, ax=axes, label=title, ticks=np.arange(len(ids)))
            bar.ax.set_yticklabels([self._material_label(identity) for identity in ids])
        else:
            color = axes.tripcolor(points[:, 0], points[:, 1], triangles, values,
                                   cmap="inferno", norm=self._norm(), shading="gouraud")
            self.figure.colorbar(color, ax=axes, label="Temperature (°C)")
        remaining = [name for name in "XYZ" if name != axis.upper()]
        axes.set(xlabel=remaining[0] + " (mm)", ylabel=remaining[1] + " (mm)", aspect="equal",
                 title=f"{axis.upper()} = {coordinate:.4f} mm")
        if axis == "z":
            axes.invert_yaxis()
        elif self.depth_scale.GetValue():
            axes.set_aspect(3)
        self._section_display = (axes, points, triangles, values, materials)
        self.canvas.draw_idle()
        self._show_status("Exact tetrahedral section · click to probe")

    def _material_label(self, identity):
        names = self.result.material_names
        return names[identity] if names else str(identity)

    def _probe_section(self, event):
        if self._section_display is None:
            return
        axes, points, triangles, values, materials = self._section_display
        if event.inaxes is not axes or event.button != 1 or event.xdata is None or event.ydata is None:
            return
        vertices = points[triangles]
        origin, along, across = vertices[:, 0], vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]
        x, y = (np.array((event.xdata, event.ydata)) - origin).T
        determinant = along[:, 0] * across[:, 1] - along[:, 1] * across[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = (x * across[:, 1] - y * across[:, 0]) / determinant
            v = (along[:, 0] * y - along[:, 1] * x) / determinant
        hits = np.flatnonzero((u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9))
        if not len(hits):
            self.status.SetLabel("Probe outside modeled solid support.")
            return
        weights = np.column_stack((1 - u[hits] - v[hits], u[hits], v[hits]))
        samples = np.einsum("ij,ij->i", values[triangles[hits]], weights)
        if np.ptp(samples) > 1e-6:
            self.status.SetLabel("Multiple overlapping solid fields at this probe. Select a different section.")
            return
        sample = samples[0]
        labels = ("  ·  Material " + ", ".join(self._material_label(i) for i in np.unique(materials[hits]))
                  if materials is not None else "")
        self.status.SetLabel(f"Section probe  {event.xdata:.4f}, {event.ydata:.4f} mm  ·  {sample:.5g} °C" + labels)

    def _draw_profile(self, _event=None):
        identity, xy, depth, temperature, heat_depth, heat, lands = self.profiles[self.via.GetSelection()]
        self._section_display = None
        self.figure.clear()
        axes = self.figure.add_subplot()
        flux = axes.twiny()
        temp_line, = axes.plot(temperature, depth, color="#b33831", label="Mean wall temperature")
        heat_line = flux.stairs(heat, depth, orientation="horizontal", baseline=None,
                                color="#117386", label="Wall heat rate")
        flux.scatter(heat, heat_depth, color="#117386", s=12)
        axes.margins(x=.075)
        for label, value, z in lands:
            axes.plot([value], [z], marker="o", color="#53347b")
            axes.annotate(label, (value, z), xytext=(5, 4), textcoords="offset points", color="#53347b")
        axes.set(xlabel="Temperature (°C)", ylabel="Depth along modeled via (mm)")
        flux.set_xlabel("Axial wall heat rate (W) · positive toward increasing depth")
        axes.invert_yaxis()
        axes.grid(axis="y", alpha=.35)
        axes.legend((temp_line, heat_line), (temp_line.get_label(), heat_line.get_label()))
        self.canvas.draw_idle()
        self._show_status(f"Via {identity}  ·  X {xy[0]:.4f} mm, Y {xy[1]:.4f} mm")

    def _stop(self, _event):
        self._cancelled.set()
        self.status.SetLabel("Cancelling the coupled 3D solve…")

    def _destroyed(self, event):
        if event.GetEventObject() is self:
            self._closed = True
            self._cancelled.set()
        event.Skip()

    def _close(self, _event):
        self._closed = True
        self._cancelled.set()
        self.Destroy()

"""Saved and live workflows for the explicit lossy Quick SI channel."""
from copy import deepcopy
from math import sqrt, tau
from pathlib import Path
import sys
import threading

import wx

from wayricad_runtime.context import redact_error
from wayricad_runtime.editor_refresh import source_stamp
from wayricad_runtime.net_watch import NetWatch
from wayricad_runtime.readable_choice import ReadableChoice

from . import channel_study
from .channel_setup_ui import (edit_series, edit_sweep, linear_grid, pad_choice,
                               pad_inventory, selected_pad)
from .channel_views import ChannelBoard, FrequencyPlot
from .preview_kit import add_zoom_toolbar

_DEBOUNCE_MS = 260
_LIVE_INTERVAL_MS = 450


def _button(host, row, label, callback):
    control = wx.Button(host, label=label, style=wx.BU_EXACTFIT)
    control.Bind(wx.EVT_BUTTON, callback)
    row.Add(control, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
    return control


def _stage_rows(result):
    endpoints = result["endpoints"]
    source = dict(endpoints["source"], kind="source", label=f'1 · {result["source"]}')
    receiver = dict(endpoints["receiver"], kind="receiver", label=f'2 · {result["receiver"]}')
    return [source, *result["stages"], receiver]


def _item_ids(row):
    return row.get("item_ids") or ([row["item_id"]] if row.get("item_id") else [])


def _channel_watch_inputs(terminals, mapping, source, receiver, return_nets):
    """Resolve exact reviewed pads on every copper leg before starting a live job."""
    wanted = {source, receiver, *(pad for pair in mapping for pad in pair)}
    rows = [row for row in terminals if row["label"] in wanted]
    if len(rows) != len(wanted) or {row["label"] for row in rows} != wanted:
        raise ValueError("Every live channel port and mapped series pad needs a unique saved identity.")
    reviewed = {row["label"]: row["id"] for row in rows}
    nets = {row["net"] for row in rows} | set(return_nets)
    return tuple(sorted(nets - {""})), reviewed


def _format_complex(value):
    return "Undefined" if value is None else f"{value[0]:.6g}{value[1]:+.6g}j"


def _stage_evidence(stage, sample):
    lines = [stage["label"]]
    if stage.get("net"):
        lines.append(f'Net  {stage["net"]}')
    for key, label in (("kind", "Stage"), ("layer", "Copper layer"), ("status", "Extraction"),
                       ("end_layer", "Ending layer"), ("geometry", "Geometry"),
                       ("length_mm", "Length (mm)"), ("width_mm", "Width (mm)"),
                       ("copper_thickness_mm", "Copper thickness (mm)"),
                       ("copper_thickness_source", "Copper thickness source"),
                       ("stackup_source", "Stackup source"), ("reference_layer", "Reference layer(s)"),
                       ("reference_nets", "Covered reference layers and nets"),
                       ("dielectric_height_mm", "Dielectric height (mm)"),
                       ("relative_permittivity", "Relative permittivity"),
                       ("impedance_ohm", "Characteristic impedance (Ω)"),
                       ("position_mm", "Board coordinates (mm)")):
        value = stage.get(key)
        if value is not None and value != "":
            lines.append(f"{label}  {value:.6g}" if isinstance(value, float) else f"{label}  {value}")
    if stage["kind"] == "component":
        for role in ("input", "output"):
            pad = stage[role]
            lines.append(f'{role.title()}  {pad["pad"]} · {pad["net"]} · {pad["position_mm"]} mm')
        model = stage.get("model")
        if model:
            unit = {"R": "Ω", "C": "F", "L": "H"}[model["kind"]]
            lines.append(f'Entered {model["kind"]}  {model["value_si"]:.6g} {unit}')
            if "esr_ohm" in model:
                lines.append(f'Entered series R  {model["esr_ohm"]:.6g} Ω')
    elif stage.get("model"):
        lines.append(f'Extraction model  {stage["model"]}')
    if stage.get("via_geometry"):
        via = stage["via_geometry"]
        lines.extend((f'Physical barrel layers  {" → ".join(via["physical_layers"])}',
                      f'Traversed barrel  {via["connected_path_span"]}',
                      f'Remaining barrel  {via["remaining_barrel"]}'))
    model = stage.get("distributed_model")
    if model:
        frequency = sample["frequency_hz"] if sample is not None else 0.
        from .rlc_model import ac_resistance_per_m
        resistance = ac_resistance_per_m(frequency / 1e6, stage["width_mm"], stage["copper_thickness_mm"])
        capacitance = model["c_f_per_m"]
        inductance = model["l_h_per_m"]
        loss = model["effective_loss_tangent"]
        lines.extend(("", f'Per-unit-length model at {frequency / 1e6:.6g} MHz',
                      f'R  {resistance:.6g} Ω/m', f'L  {inductance:.6g} H/m',
                      f'G  {tau * frequency * capacitance * loss:.6g} S/m',
                      f'C  {capacitance:.6g} F/m', f'Assumed tanδ  {loss:.6g}',
                      f'Lossless L/C impedance  {sqrt(inductance / capacitance):.6g} Ω'))
    if _item_ids(stage):
        lines.extend(("", "Saved PCB UUIDs", *_item_ids(stage)))
    return lines


class ChannelFrame(wx.Frame):
    """One bounded extraction job and independent parameter-only recalculation."""

    def __init__(self, owner):
        super().__init__(owner, title="WayriCAD Quick SI · Lossy channel", size=owner.FromDIP((1180, 760)))
        self.SetMinSize(owner.FromDIP((900, 590)))
        self.owner = owner
        self._closed = False
        self._revision = 0
        self._active = False
        self._later = None
        self._cancel = None
        self._cache = None
        self._live_scope = None
        self._live_stamp = None
        self._live_stale_result = None
        self._live_recheck = False
        self._live_watch = None
        self._source_dirty = owner._source_dirty
        self.result = None
        self.rows = []
        self.selected = None
        self.sample = None
        self.components = []
        self.reference = owner.fields["reference"].GetValue() or "Auto"
        self.settings = dict(frequencies_hz=linear_grid(0, 1e9, 201), reference_ohm=50.,
                             source_ohm=None, load_ohm=None, loss_tangent=None)
        self.pads = pad_inventory(owner._setup_terminals)
        self._build()
        if owner.workspace.can_navigate:
            self._live_watch = NetWatch(self, self._read_live_stamp, self._live_ready,
                                        self._live_changed, self._live_failed,
                                        interval_ms=_LIVE_INTERVAL_MS, observed=self._live_observed, max_poll_duty=.25)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._destroyed)
        self.CentreOnParent()

    def _build(self):
        host = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        form = wx.BoxSizer(wx.HORIZONTAL)
        self.source = pad_choice(host, self.pads, self.owner.fields["start"].GetValue())
        self.receiver = pad_choice(host, self.pads, self.owner.fields["end"].GetValue())
        for label, control in (("Port 1 · source", self.source), ("Port 2 · receiver", self.receiver)):
            group = wx.BoxSizer(wx.VERTICAL)
            group.Add(wx.StaticText(host, label=label), 0, wx.BOTTOM, 3)
            group.Add(control, 0, wx.EXPAND)
            control.SetToolTip("Choose a uniquely named saved pad. Ctrl+F searches the full pad and net names.")
            control.Bind(wx.EVT_CHOICE, lambda _event: self._changed(topology=True))
            form.Add(group, 1, wx.EXPAND | wx.RIGHT, 8)
            if control is self.source:
                self.series = _button(host, form, "Series components…", self._edit_series)
        self.sweep = _button(host, form, "Frequency / models…", self._edit_sweep)
        self.pcb_pad = _button(host, form, "Pad from PCB…", self._pcb_pad_menu)
        layout.Add(form, 0, wx.EXPAND | wx.ALL, 8)

        actions = wx.WrapSizer(wx.HORIZONTAL)
        self.run = _button(host, actions, "Run channel", self._run)
        self.cancel = _button(host, actions, "Cancel", self._cancel_run)
        self.save = _button(host, actions, "Save channel…", self._save)
        self.load = _button(host, actions, "Open channel…", self._load)
        self.live = wx.CheckBox(host, label="Live routing")
        self.live.Show(self.owner.workspace.can_navigate)
        self.live.SetToolTip("Run once to watch the channel’s mapped nets and known returns as you edit copper. Save the PCB and switch to saved mode to export a channel.")
        self.live.Bind(wx.EVT_CHECKBOX, self._toggle_live)
        actions.Add(self.live, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.evidence_button = wx.ToggleButton(host, label="Evidence")
        self.evidence_button.SetToolTip("Show model evidence and cross-selection beside the main view.")
        actions.Add(self.evidence_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.status = wx.StaticText(host, style=wx.ST_ELLIPSIZE_END)
        self.status.SetMinSize((1, -1))
        actions.Add(self.status, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 3)
        layout.Add(actions, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        body = wx.SplitterWindow(host, style=wx.SP_LIVE_UPDATE)
        body.SetMinimumPaneSize(host.FromDIP(215))
        body.SetSashGravity(1.)
        tabs = wx.Notebook(body)
        board_tab = wx.Panel(tabs)
        board_page = wx.BoxSizer(wx.VERTICAL)
        self.canvas = ChannelBoard(board_tab, self._chart_stage)
        self.canvas.refit_on_resize = True
        board_page.Add(self.canvas, 1, wx.EXPAND)
        zoom = wx.WrapSizer(wx.HORIZONTAL)
        zoom.Add(wx.StaticText(board_tab, label="Copper layer"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.layer = ReadableChoice(board_tab, choices=["All layers"])
        self.layer.SetSelection(0)
        self.layer.Bind(wx.EVT_CHOICE, lambda _event: self.canvas.show_layer(
            self.layer.GetStringSelection() if self.layer.GetSelection() > 0 else None))
        zoom.Add(self.layer, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 12)
        zoom.Add(wx.StaticText(board_tab, label="Color by"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.colouring = wx.Choice(board_tab, choices=["Layer", "Model coverage", "Copper resistance"])
        self.colouring.SetSelection(0)
        self.colouring.SetToolTip("Copper resistance is the modeled contribution of each section at the pinned or hovered frequency, with DC used when no frequency is selected.")
        self.colouring.Bind(wx.EVT_CHOICE, lambda _event: self._colour_board())
        zoom.Add(self.colouring, 0, wx.ALIGN_CENTER_VERTICAL)
        def inspect_route(_event):
            from wayricad_runtime.inspect_3d import inspect_3d, route_scene
            def scene():
                data = route_scene([row for _, row in self.canvas.visible()], self.canvas.points)
                result = self.result or {}
                count = len(result.get("blockers") or [])
                if count:
                    data["note"] = f"Geometry only · {count} model blockers · " + data["note"]
                if result.get("source") and result.get("receiver"):
                    data["label"] = f"{result['source']} → {result['receiver']}"
                return data
            inspect_3d(board_tab, scene)
        _button(board_tab, zoom, "Inspect 3D…", inspect_route)
        board_page.Add(zoom, 0, wx.EXPAND | wx.TOP, 5)
        add_zoom_toolbar(board_tab, self.canvas, board_page)
        board_tab.SetSizer(board_page)
        tabs.AddPage(board_tab, "Board")

        response = wx.Panel(tabs)
        plot_layout = wx.BoxSizer(wx.VERTICAL)
        plot_form = wx.BoxSizer(wx.HORIZONTAL)
        self.plot_metric = wx.Choice(response, choices=FrequencyPlot.metrics)
        self.plot_metric.SetSelection(0)
        self.plot = FrequencyPlot(response, self._sample_selected)
        self.plot_metric.Bind(wx.EVT_CHOICE, lambda _event: self.plot.show_metric(self.plot_metric.GetSelection()))
        plot_form.Add(self.plot_metric, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 8)
        _button(response, plot_form, "Clear pins", self.plot.clear_pins)
        readout = wx.StaticText(response, label="Point to inspect a sample. Click to pin.", style=wx.ST_ELLIPSIZE_END)
        readout.SetMinSize((1, -1))
        plot_form.Add(readout, 1, wx.ALIGN_CENTER_VERTICAL)
        plot_layout.Add(plot_form, 0, wx.EXPAND | wx.ALL, 6)
        plot_layout.Add(self.plot, 1, wx.EXPAND)
        response.SetSizer(plot_layout)
        tabs.AddPage(response, "Frequency response")
        body.Initialize(tabs)

        evidence = wx.Panel(body)
        inspector = wx.BoxSizer(wx.VERTICAL)
        inspector.Add(wx.StaticText(evidence, label="Channel evidence"), 0, wx.BOTTOM, 4)
        self.stages = ReadableChoice(evidence, choices=["Review findings"])
        self.stages.SetSelection(0)
        self.stages.SetMinSize(host.FromDIP((195, -1)))
        self.stages.Bind(wx.EVT_CHOICE, lambda _event: self._choose_stage(self.stages.GetSelection() - 1))
        inspector.Add(self.stages, 0, wx.EXPAND | wx.BOTTOM, 5)
        self.details = wx.TextCtrl(evidence, style=wx.TE_MULTILINE | wx.TE_READONLY)
        self.details.SetMinSize(host.FromDIP((195, 145)))
        inspector.Add(self.details, 1, wx.EXPAND | wx.BOTTOM, 5)
        navigation = wx.BoxSizer(wx.HORIZONTAL)
        self.select = _button(evidence, navigation, "Select stage in PCB", self._select_pcb)
        inspector.Add(navigation, 0, wx.EXPAND)
        evidence.SetSizer(inspector)
        self._inspector_width = host.FromDIP(325)
        evidence.Hide()

        def toggle_evidence(event):
            if self.evidence_button.GetValue() and not body.IsSplit():
                evidence.Show()
                body.SplitVertically(tabs,evidence,-min(self._inspector_width,body.GetClientSize().width//2))
            elif body.IsSplit() and not self.evidence_button.GetValue():
                self._inspector_width = evidence.GetClientSize().width
                body.Unsplit(evidence)
                evidence.Hide()
            host.Layout()

        self.evidence_button.Bind(wx.EVT_TOGGLEBUTTON, toggle_evidence)
        layout.Add(body, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        host.SetSizer(layout)
        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(host, 1, wx.EXPAND)
        self.SetSizer(root)
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self)
        self._show_result(None, fit=True)
        self._status("Choose endpoints and enter an effective loss tangent, then run the saved channel.")

    def _status(self, text):
        self.status.SetLabel(text)
        self.status.SetToolTip(text)

    def _board_path(self):
        return str(self.owner.board.GetFileName())

    @property
    def live_monitoring(self):
        return self._live_watch is not None and self.live.GetValue() and self._active and not self._closed

    def _toggle_live(self, _event):
        self._cancel_run()
        self._cache = None
        self._show_result(None)
        self._status("Run channel to watch routing edits." if self.live.GetValue()
                     else "Run channel to analyze the saved PCB.")

    def _read_live_stamp(self):
        from wayricad_runtime.live_pcb import route_stamp
        scope = self._live_scope
        return route_stamp(scope[0], self.owner.workspace.origin, scope[1]) if scope else None

    def _live_ready(self):
        return (self.live_monitoring and self._live_scope is not None and not self._source_dirty
                and self._cancel is None and not self.owner._navigation_busy
                and not self.owner._busy and not self.owner._circuit_busy)

    def _clear_live_watch(self):
        if self._live_watch is not None:
            self._live_watch.disarm()
        self._live_scope = self._live_stamp = self._live_stale_result = None
        self._live_recheck = False

    def _live_observed(self, stale):
        if stale and self.result is not None:
            self._live_stale_result = self.result
            self._show_result(None)
            self._status("Live routing changed or could not be checked. Waiting for stable copper…")
        elif not stale and self._live_stale_result is not None:
            result, self._live_stale_result = self._live_stale_result, None
            self._show_result(result)
            self._status(self._result_status(result))
        elif not stale and self._live_recheck:
            self._live_recheck = False
            self._queue(delay=_LIVE_INTERVAL_MS)

    def _live_changed(self, _stamp):
        self._live_recheck = False
        self._live_stale_result = self._cache = None
        self.selected = None
        self._start()

    def _live_failed(self, error):
        self._cancel_run()
        self._status("Live channel watch paused. " + redact_error(error))

    def _controls(self):
        busy = self._cancel is not None
        live = self.live.GetValue()
        self.run.Enable(not busy and not self._source_dirty)
        self.cancel.Enable(busy or self.live_monitoring or bool(self._later and self._later.IsRunning()))
        self.save.Enable(self.result is not None and not live and not busy and not self._source_dirty)
        self.load.Enable(not live and not busy and not self._source_dirty)
        self.pcb_pad.Enable(not self._source_dirty and self.owner.workspace.can_navigate)
        ids = _item_ids(self.rows[self.selected]) if self.selected is not None else []
        self.select.Enable(bool(ids and self.result and not self._source_dirty
                                and self.owner.workspace.can_navigate))

    def _edit_series(self, _event):
        rows = edit_series(self, self.pads, self.components, channel_study.MAX_COMPONENTS)
        if rows is None or rows == self.components:
            return
        changed_mapping = self._mapping(rows) != self._mapping(self.components)
        self.components = rows
        self._update_series_button()
        self._changed(topology=changed_mapping)

    def _update_series_button(self):
        count = sum(row.get("enabled", True) for row in self.components)
        self.series.SetLabel(f"Series components ({count})…" if self.components else "Series components…")
        self.series.GetParent().Layout()

    @staticmethod
    def _mapping(rows):
        return tuple((row["input_pad"], row["output_pad"]) for row in rows if row.get("enabled", True))

    def _edit_sweep(self, _event):
        layers = ["Auto", *self.owner.engine.available_layers()]
        result = edit_sweep(self, layers, self.reference, self.settings)
        if result is not None and result != (self.reference, self.settings):
            previous = self.reference
            self.reference, self.settings = result
            self._changed(topology=previous != self.reference)

    def _changed(self, *, topology):
        self._revision += 1
        self._live_stale_result = None
        if topology:
            self._cache = None
            self._clear_live_watch()
            if self._cancel:
                self._cancel.set()
            self._show_result(None, fit=True)
        else:
            # Clear computed evidence immediately while retaining the camera and exact saved geometry.
            self._show_result(None, geometry=self._cache[1] if self._cache else None)
        self._status("Inputs changed. Updating channel…" if self._active else "Inputs changed. Run channel.")
        if self._active:
            self._queue()

    def _queue(self, delay=_DEBOUNCE_MS):
        if self._later:
            self._later.Stop()
        self._later = wx.CallLater(delay, self._start)
        self._controls()

    def _run(self, _event=None):
        self._active = True
        self._start()

    def _start(self):
        if self._later:
            self._later.Stop()
            self._later = None
        if self._closed or self._source_dirty or self._cancel is not None:
            self._controls()
            return
        path = self._board_path()
        source, receiver = selected_pad(self.source), selected_pad(self.receiver)
        if not source or not receiver or source == receiver:
            self._active = False
            self._clear_live_watch()
            self._status("Choose two distinct saved source and receiver pads.")
            self._controls()
            return
        fingerprints = self.owner._source_fingerprints
        live = self.live_monitoring
        mapping = self._mapping(self.components)
        stamp = source_stamp(path)
        key = (path, stamp, source, receiver, self.reference, mapping, live)
        cached = self._cache[1] if self._cache and self._cache[0] == key and not self._live_stale_result else None
        components, settings = deepcopy(self.components), deepcopy(self.settings)
        revision, reference = self._revision, self.reference
        captures = []
        nets, reviewed, endpoint_nets, origin = (), {}, {}, None
        if live:
            if self.owner._live_scope is not None:
                self._live_failed(ValueError("Cancel live net analysis in Quick SI first."))
                return
            from .copper_path import ground_name
            returns = {net for net in self.owner._net_names if ground_name(net)}
            returns.update(self.owner._review_return_nets())
            try:
                nets, reviewed = _channel_watch_inputs(self.owner._setup_terminals, mapping,
                                                        source, receiver, returns)
            except ValueError as error:
                self._live_failed(error)
                return
            endpoint_nets = {label: self.pads[label] for label in reviewed}
            origin = self.owner.workspace.origin
            self._live_scope = path, nets
            self._live_recheck = False
            if cached is not None:
                captures.append(self._live_stamp)
        self._live_stale_result = None
        self._show_result(None, geometry=cached)
        if cached:
            self._status("Updating frequency response…")
        else:
            self._status("Capturing live route geometry…" if live else "Extracting saved route geometry…")

        def work(cancel):
            from .service import run_job
            extraction = cached
            error = result = None
            cancelled = lambda: cancel.is_set() or revision != self._revision
            try:
                if extraction is None:
                    request = dict(mode="channel-extract", board_path=path,
                                   source_fingerprints=fingerprints,
                                   channel=dict(source=source, receiver=receiver, reference=reference,
                                                components=components))
                    if live:
                        from .live_screen import run_live_channel
                        request["live_channel_endpoint_nets"] = endpoint_nets
                        extraction = run_live_channel(request, origin, nets, reviewed, cancel.is_set, captures.append)
                    else:
                        extraction = run_job(request, cancelled=cancel.is_set, python=sys.executable,
                                             background=True)["extraction"]
                if extraction is not None and not cancelled():
                    result = channel_study.solve(extraction, components, cancelled=cancelled, **settings)
                if result is not None and live and not cancelled():
                    from wayricad_runtime.live_pcb import route_stamp
                    if route_stamp(path, origin, nets) != captures[-1]:
                        extraction = result = None
            except Exception as caught:
                error = caught
            return key, extraction, result, error

        self._launch(revision, stamp, work, captures=captures)

    def _launch(self, revision, stamp, operation, *, captures=()):
        cancel = self._cancel = threading.Event()
        self._controls()

        def worker():
            try:
                key, extraction, result, error = operation(cancel)
            except Exception as caught:
                key = extraction = result = None
                error = caught
            if not self._closed:
                try:
                    capture = captures[-1] if captures else None
                    wx.CallAfter(self._finished, cancel, revision, stamp, key, extraction, result, error, capture)
                except RuntimeError:
                    pass

        try:
            threading.Thread(target=worker, daemon=True, name="Quick SI lossy channel").start()
        except RuntimeError as error:
            self._cancel = None
            self._status(redact_error(error))
            self._controls()

    def _finished(self, cancel, revision, stamp, key, extraction, result, error, capture=None):
        if self._closed:
            return
        self._cancel = None
        if self._source_dirty:
            self._controls()
            return
        if source_stamp(self._board_path()) != stamp:
            self._active = False
            self._cache = None
            self._clear_live_watch()
            self._show_result(None, fit=True)
            self._status("Saved sources changed during this job. Review the current board context.")
            return
        if key and extraction is not None and not cancel.is_set():
            self._cache = key, extraction
            if capture:
                self._live_stamp = capture
        if revision != self._revision or cancel.is_set():
            if self._active and not (self._later and self._later.IsRunning()):
                self._queue(delay=1)
            self._controls()
            return
        live = self.live_monitoring
        if live and capture:
            self._live_stamp = capture
            self._live_watch.arm(capture)
        if error:
            if live:
                self._cache = None
            if live and not capture:
                self._live_failed(error)
            else:
                self._show_result(None, geometry=extraction)
                self._status(redact_error(error))
        elif live and result is None:
            self._cache = None
            self._status("Routing changed during analysis. Waiting for stable copper…")
            if capture:
                self._live_recheck = True
                self._live_watch.poll()
            else:
                self._queue(delay=_LIVE_INTERVAL_MS)
        elif result:
            if key is None:
                try:
                    self._restore_inputs(result)
                except (KeyError, TypeError, ValueError):
                    self._status("Saved channel setup could not be restored for this board.")
                    self._controls()
                    return
            self._show_result(result, fit=key is None or self.canvas.scene_bounds() is None)
            self._status(self._result_status(result))
        self._controls()

    @staticmethod
    def _result_status(result):
        scope = "Live" if result.get("live_editor_preview") else "Saved"
        if result.get("network"):
            return f'{scope} · Modeled · {len(result["network"]["samples"])} frequencies · budgets not evaluated'
        return f'{scope} · Blocked · {len(result["blockers"])} findings · open Channel evidence'

    def _cancel_run(self, _event=None):
        self._active = False
        self._revision += 1
        self._clear_live_watch()
        if self.live.GetValue():
            self._cache = None
            self._show_result(None)
        if self._later:
            self._later.Stop()
            self._later = None
        if self._cancel:
            self._cancel.set()
        self._status("Analysis cancelled. Run channel to resume.")
        self._controls()

    def invalidate_source(self):
        self._source_dirty = True
        self._cancel_run()
        self._cache = None
        self._show_result(None, fit=True)
        self._status("Saved PCB or rules changed. Wait for the current board context.")

    def refresh_source(self):
        self._source_dirty = False
        self.pads = pad_inventory(self.owner._setup_terminals)
        for control in (self.source, self.receiver):
            value = selected_pad(control)
            control.pad_names = list(self.pads)
            control.Set([f"{pad}   ·   {self.pads[pad]}" for pad in control.pad_names])
            control.SetSelection(control.pad_names.index(value) if value in self.pads else wx.NOT_FOUND)
        self._status("Saved board refreshed. Review the pad mappings and run the channel.")
        self._controls()

    def _destroyed(self, event):
        if event.GetEventObject() is self:
            self._closed = True
            if self._live_watch is not None:
                self._live_watch.stop()
            if self._later:
                self._later.Stop()
            if self._cancel:
                self._cancel.set()
        event.Skip()

    def _show_result(self, result, *, geometry=None, fit=False):
        self.result = result
        shown = result or geometry
        previous = self.selected
        self.rows = _stage_rows(shown) if shown else []
        self.selected = previous if previous is not None and not fit and previous < len(self.rows) else None
        self.sample = None
        self.canvas.show_stages(self.rows, fit=fit)
        self.canvas.set_highlight(self.selected)
        old_layer = self.layer.GetStringSelection()
        layers = ["All layers", *dict.fromkeys(row["layer"] for row in self.rows if row.get("layer"))]
        self.layer.Set(layers)
        self.layer.SetSelection(layers.index(old_layer) if old_layer in layers else 0)
        labels = [f'{stage["kind"].title()} · {stage["label"]}' for stage in self.rows]
        self.stages.Set(["Review findings", *labels])
        self.stages.SetSelection(0 if self.selected is None else self.selected + 1)
        self.plot.show_result((result or {}).get("network"))
        self._colour_board()
        self._refresh_evidence()
        self._controls()

    def _chart_stage(self, index):
        self.stages.SetSelection(index + 1)
        self._choose_stage(index)

    def _choose_stage(self, index):
        self.selected = index if 0 <= index < len(self.rows) else None
        self.canvas.set_highlight(self.selected)
        self._refresh_evidence()
        self._controls()

    def _sample_selected(self, index):
        if index != self.sample:
            self.sample = index
            self._colour_board()
            self._refresh_evidence()

    def _colour_board(self):
        choice = self.colouring.GetStringSelection()
        if choice != "Copper resistance":
            if choice != self.canvas.colouring:
                self.canvas.show_colouring(choice, {})
            return
        from .rlc_model import ac_resistance_per_m
        network = (self.result or {}).get("network") or {}
        frequency_mhz = network["samples"][self.sample]["frequency_hz"] / 1e6 if self.sample is not None else 0.
        resistance = {}
        for index, row in enumerate(self.rows):
            model = row.get("distributed_model")
            if model:
                resistance[index] = model["length_m"] * ac_resistance_per_m(
                    frequency_mhz, row["width_mm"], row["copper_thickness_mm"])
        self.canvas.show_colouring(choice, resistance)

    def _refresh_evidence(self):
        result = self.result or {}
        samples = (result.get("network") or {}).get("samples", ())
        sample = samples[self.sample] if self.sample is not None and self.sample < len(samples) else None
        if self.selected is not None:
            stage = self.rows[self.selected]
            lines = _stage_evidence(stage, sample)
            identifiers = set(_item_ids(stage))
            findings = dict.fromkeys(f'{row["message"]} {row["action"]}'
                                     for leg in result.get("legs", ())
                                     for row in leg["topology"].get("rlc_findings", ())
                                     if row.get("item_uuid") in identifiers)
            if findings:
                lines.extend(("", "Section findings", *findings))
        elif self.result:
            lines = ["Source  Live editor snapshot" if result.get("live_editor_preview") else "Source  Saved PCB",
                     f'Geometry  {result["coverage"].replace("_", " ")}',
                     f'Numerics  {result["numerical_status"].replace("_", " ")}',
                     f'Engineering  {result["engineering_verdict"].replace("_", " ")}',
                     f'Reference  {result["setup"]["reference_ohm"]:.6g} Ω, both ports',
                     f'Backend  {result["backend_version"]}',
                     f'Effective dielectric loss tangent  {result["setup"]["loss_tangent"] if result["setup"]["loss_tangent"] is not None else "Unspecified"}']
            if result.get("live_editor_preview"):
                nets = result.get("live_provenance", {}).get("watched_nets", ())
                lines.extend(("", "Watched copper nets", ", ".join(nets),
                              "Save the PCB and rerun in saved mode to export channel data."))
            if result.get("blockers"):
                lines.extend(("", "Required inputs / unsupported geometry", *result["blockers"]))
            diagnostics = (result.get("network") or {}).get("diagnostics", [])
            if diagnostics:
                lines.extend(("", "Numerical diagnostics", *diagnostics))
            lines.extend(("", "Model assumptions", *result.get("assumptions", [])))
        else:
            lines = ["Choose source and receiver, map any series pads, then set the frequency and model assumptions."]
        if sample:
            probe = [f'Probe  {sample["frequency_hz"] / 1e6:.8g} MHz']
            probe.extend(f'{name.upper()}  {_format_complex(sample.get(name))}' for name in ("s11", "s21", "s12", "s22"))
            if sample.get("loaded_transfer") is not None:
                probe.append("Loaded voltage ratio  " + _format_complex(sample["loaded_transfer"]))
            for key, label, unit, scale in (
                ("insertion_loss_db", "Insertion loss", "dB", 1.),
                ("return_loss_db", "Input return loss", "dB", 1.),
                ("output_return_loss_db", "Output return loss", "dB", 1.),
                ("phase_deg", "S21 phase", "°", 1.),
                ("group_delay_s", "Group delay", "ns", 1e9),
            ):
                value = sample.get(key)
                probe.append(f"{label}  {'Undefined' if value is None else f'{value * scale:.7g} {unit}'}")
            lines = [*probe, "", *lines]
        self.details.ChangeValue("\n".join(lines))

    def _pcb_pad_menu(self, _event):
        with wx.Menu() as menu:
            for label, control in (("Use selected pad as source", self.source),
                                   ("Use selected pad as receiver", self.receiver)):
                item = menu.Append(wx.ID_ANY, label)
                menu.Bind(wx.EVT_MENU, lambda _event, target=control: self._use_pcb_pad(target),
                          id=item.GetId())
            self.pcb_pad.PopupMenu(menu)

    def _use_pcb_pad(self, control):
        if self.owner._navigation_busy:
            self._status("Wait for the current PCB selection to finish.")
            return
        revision = self._revision

        def current():
            return not self._closed and revision == self._revision

        def apply(identifiers):
            if not current():
                return
            ids = {value.casefold() for value in identifiers}
            pads = [row["label"] for row in self.owner._setup_terminals
                    if row["id"].casefold() in ids and row["label"] in self.pads]
            if len(ids) != 1 or len(pads) != 1:
                self._status("Select one uniquely named pad in the originating PCB Editor.")
                return
            control.SetSelection(control.pad_names.index(pads[0]))
            self._changed(topology=True)

        self.owner._navigate("read", feedback=lambda message: self._status(message) if current() else None,
                             on_read=apply)

    def _select_pcb(self, _event):
        if self.result is None or self.selected is None:
            return
        if self.owner._navigation_busy:
            self._status("Wait for the current PCB selection to finish.")
            return
        if not self.result.get("live_editor_preview"):
            try:
                channel_study.require_current(self.result, self._board_path())
            except Exception as error:
                self.invalidate_source()
                self._status(redact_error(error))
                return
        revision = self._revision

        def feedback(message):
            if not self._closed and revision == self._revision:
                self._status(message)

        expected = None
        if self.result.get("live_editor_preview"):
            if not self._live_scope or not self._live_stamp:
                return
            expected = self._live_scope[1], self._live_stamp
        self.owner._navigate("select", identifiers=_item_ids(self.rows[self.selected]),
                             feedback=feedback, live_expected=expected)

    def _restore_inputs(self, result):
        start = self.source.pad_names.index(result["source"])
        end = self.receiver.pad_names.index(result["receiver"])
        reference = result["reference"]
        settings = dict(result["setup"])
        components = settings.pop("components")
        self._active = False
        self._cache = None
        self.source.SetSelection(start)
        self.receiver.SetSelection(end)
        self.reference = reference
        self.settings = settings
        self.components = components
        self._update_series_button()

    def _file_dialog(self, title, style):
        return wx.FileDialog(self, title, defaultDir=str(Path(self._board_path()).parent),
                             wildcard="Quick SI channel (*.json)|*.json", style=style)

    def _save(self, _event):
        if self.live.GetValue():
            return
        with self._file_dialog("Save channel evidence", wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK or not self.result:
                return
            try:
                channel_study.save(dialog.GetPath(), self.result)
                self._status("Saved channel evidence.")
            except Exception as error:
                self._status(redact_error(error))

    def _load(self, _event):
        if self.live.GetValue():
            return
        with self._file_dialog("Open channel evidence", wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            filename = dialog.GetPath()
        self._cancel_run()
        self._status("Verifying saved channel evidence…")
        path = self._board_path()

        def work(cancel):
            return None, None, channel_study.load(filename, path), None

        self._launch(self._revision, source_stamp(path), work)

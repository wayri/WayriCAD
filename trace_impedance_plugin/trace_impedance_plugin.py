"""wxPython UI for routed trace RLC and impedance analysis."""

from __future__ import annotations

import csv
import json
import math
import os
from pathlib import Path
from typing import Any, List, Optional

import pcbnew
import wx
from wayricad_runtime.readable_choice import ReadableChoice, ReadableComboBox
from wayricad_runtime.searchable_selection import searchable_row
from wayricad_runtime.saved_board import assert_current, provenance

from .bulk_ui import BulkController
from .measurement import PathMeasurement, TraceMeasurementEngine
from .origin_selection import OriginSelection, saved_pick
from .help_utils import open_help
from .selection_utils import pads_on_net, select_items
from .guided_ui import add_workflow
from . import rlc_model
from . import diff_pairs
from .preview_kit import PanZoomCanvas, add_zoom_toolbar, TEXT, pcb_select_items, pcb_highlight_net

LAYER_COLOURS = ("#e34a43", "#3fa56b", "#d4a62a", "#3399cc", "#a45ac7", "#d67142", "#4fb3bf")


class TraceImpedancePlugin(pcbnew.ActionPlugin):
    def defaults(self) -> None:
        self.name = "WayriCAD Trace RLC / Impedance Analyzer"
        self.category = "Analysis"
        self.description = "Measure routed net geometry and estimate RLC, impedance, vias, layers, and zones."
        self.show_toolbar_button = True
        self.icon_file_name = os.path.join(os.path.dirname(__file__), "resources", "icon-24.png")
        self.dark_icon_file_name = self.icon_file_name.replace("icon-24.png", "icon-dark-24.png")
        self.version = "4.8.5"

    def Run(self) -> None:
        try:
            board = pcbnew.GetBoard()
            if board is None or not hasattr(board, "GetFootprints"):
                raise RuntimeError("Open a PCB in PCB Editor first.")
            TraceFrame(None, board).Show()
        except Exception as exc:
            wx.MessageBox(str(exc), "WayriCAD Trace RLC / Impedance Analyzer", wx.OK | wx.ICON_ERROR)


from .saved_refresh import SavedRefreshMixin
from .route_watch import RouteWatchMixin


class TraceFrame(SavedRefreshMixin, RouteWatchMixin, wx.Frame):
    def __init__(self, parent: Any, board: Any, saved_board: bool = False) -> None:
        super().__init__(parent, title="WayriCAD Trace RLC / Impedance Analyzer", size=(1180, 760), style=wx.DEFAULT_FRAME_STYLE | wx.RESIZE_BORDER)
        self.SetMinSize(self.FromDIP((760, 520)))
        self.board = board
        self.saved_board = saved_board
        self.source_dirty = False
        self.origin_selection = OriginSelection(board.GetFileName()) if saved_board else None
        self.selection_worker = BulkController()
        self.engine = TraceMeasurementEngine(board)
        self.current: Optional[PathMeasurement] = None
        self.mate_result: Optional[PathMeasurement] = None
        self.last_selection_signature = ()
        self.selection_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_selection_timer, self.selection_timer)
        self._build_ui()
        if self.saved_board:
            self.init_route_watch()
        self._load_nets()
        self._load_stackup()
        self._terminal_changed()
        if self.saved_board:
            self.start_saved_refresh()
        else:
            self.selection_timer.Start(500)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.Bind(wx.EVT_WINDOW_DESTROY, self.on_destroy)
        self.Centre()
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self,Path(__file__).with_name('help.html'))
        from wayricad_runtime.layout import bind_navigation
        bind_navigation(self, self.focus_button, native_f11=True)

    def _build_ui(self) -> None:
        panel = wx.Panel(self); root = wx.BoxSizer(wx.VERTICAL)
        self.workflow = add_workflow(panel, root, "Trace RLC / Impedance Analyzer", "Choose a route and stackup context, preview measured geometry, then export the engineering estimate.", ("Configure path", "Review result", "Export"), help_handler=lambda event:open_help(self))
        self.workspace_splitter=wx.SplitterWindow(panel,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.workspace_splitter.SetMinimumPaneSize(self.FromDIP(190));self.workspace_splitter.SetSashGravity(0.)
        config_host=wx.ScrolledWindow(self.workspace_splitter,style=wx.VSCROLL|wx.HSCROLL)
        config_host.SetScrollRate(10,10);self.config_scroll=config_host
        config_box = wx.BoxSizer(wx.VERTICAL)
        config = wx.FlexGridSizer(0, 2, 6, 8)
        self.net = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.start = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.end = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.diff_net = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.frequency = wx.TextCtrl(config_host, value="100")
        self.reference = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.mode = ReadableChoice(config_host, choices=["Path (traces + vias + zones)", "Zone / plane"])
        self.mode.SetSelection(0)
        self.zone_layer = ReadableComboBox(config_host, style=wx.CB_READONLY)
        self.zone_options = []
        self.corridor_width = wx.TextCtrl(config_host, value="0.2")
        self.corridor_width.SetToolTip("Assumed current corridor width inside filled zone copper; does not modify the PCB.")
        for label, control in (("Mode", self.mode), ("Net", self.net), ("Start terminal", self.start), ("End terminal", self.end), ("Frequency (MHz)", self.frequency), ("Filled island", self.zone_layer)):
            config.Add(wx.StaticText(config_host, label=label), 0, wx.ALIGN_CENTER_VERTICAL); config.Add(searchable_row(control) if control in (self.net,self.start,self.end,self.zone_layer) else control, 1, wx.EXPAND)
        config.AddGrowableCol(1, 1)
        config_box.Add(config, 0, wx.EXPAND | wx.ALL, 4)
        self.net_search = wx.SearchCtrl(config_host, style=wx.TE_PROCESS_ENTER)
        self.net_search.SetDescriptiveText("Search nets by name; clear to show all")
        self.net_search.Bind(wx.EVT_TEXT, self._filter_nets)
        config_box.Add(self.net_search, 0, wx.EXPAND | wx.ALL, 4)
        self.pcb_pick = wx.Button(config_host, label="Use PCB selection")
        self.pcb_pick.SetToolTip("Select one net and up to two endpoint pads in PCB Editor. This sets inputs without running Analyze.")
        self.pcb_pick.Bind(wx.EVT_BUTTON, self.use_pcb_selection)
        self.pcb_pick.Enable(not self.saved_board or self.origin_selection.available)
        config_box.Add(self.pcb_pick, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)
        self.options = wx.CollapsiblePane(config_host, label="Reference and pair options", style=wx.CP_DEFAULT_STYLE | wx.CP_NO_TLW_RESIZE)
        options_panel = self.options.GetPane()
        self.diff_net.Reparent(options_panel)
        self.reference.Reparent(options_panel)
        self.corridor_width.Reparent(options_panel)
        self.auto_refresh = wx.CheckBox(options_panel, label="Follow PCB selection")
        self.auto_refresh.SetValue(False)
        if self.saved_board:
            self.auto_refresh.SetToolTip("Highlight selected copper in the current preview. Use PCB selection to set route inputs.")
        self.auto_refresh.Enable(not self.saved_board or self.origin_selection.available)
        self.auto_pair = wx.CheckBox(options_panel, label="Detect differential mate")
        self.auto_pair.SetValue(True)
        self.auto_pair.SetToolTip("Detect pair mates via _P/_N, +/-, _DP/_DM and P/N suffix patterns")
        advanced = wx.FlexGridSizer(0, 2, 6, 8)
        for label, control in (("Reference layer", self.reference), ("Differential mate", self.diff_net)):
            advanced.Add(wx.StaticText(options_panel, label=label), 0, wx.ALIGN_CENTER_VERTICAL); advanced.Add(searchable_row(control), 1, wx.EXPAND)
        advanced.Add(self.auto_refresh); advanced.Add(self.auto_pair)
        advanced.Add(wx.StaticText(options_panel, label="Zone current width (mm)"), 0, wx.ALIGN_CENTER_VERTICAL)
        advanced.Add(self.corridor_width, 1, wx.EXPAND)
        advanced.AddGrowableCol(1, 1)
        options_panel.SetSizer(advanced)
        config_box.Add(self.options, 0, wx.EXPAND | wx.ALL, 4)
        self.options.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED, lambda event:(config_host.Layout(),config_host.FitInside()))
        config_host.SetSizer(config_box);config_host.FitInside()
        self.net.Bind(wx.EVT_COMBOBOX, self._load_pads)
        self.mode.Bind(wx.EVT_CHOICE, self._mode_changed)
        self.zone_layer.Bind(wx.EVT_COMBOBOX, self._zone_changed)
        for control in (self.start, self.end):
            control.Bind(wx.EVT_COMBOBOX, self._terminal_changed)
        for control in (self.reference, self.diff_net):
            control.Bind(wx.EVT_COMBOBOX, self._terminal_changed)
        for control in (self.frequency, self.corridor_width):
            control.Bind(wx.EVT_TEXT, self._invalidate)
        self.measure_button = wx.Button(panel, label="Analyze")
        self.measure_button.Bind(wx.EVT_BUTTON, self.analyze)
        export = wx.Button(panel, label="Export CSV")
        self.export_button = export
        export.Disable()
        export.Bind(wx.EVT_BUTTON, self.export_csv)
        more = wx.Button(panel, label="More")
        more.Bind(wx.EVT_BUTTON, self._more)
        self.bulk_button = wx.Button(panel, label="Bundles…")
        self.bulk_button.Bind(wx.EVT_BUTTON, self.open_bulk)
        self.protocol_button=wx.Button(panel,label='Protocols…')
        self.protocol_button.Bind(wx.EVT_BUTTON,self.open_protocols)
        self.setup_button = wx.ToggleButton(panel, label="Setup", style=wx.BU_EXACTFIT)
        self.setup_button.SetValue(True)
        self.setup_button.SetToolTip("Show or hide path inputs without changing the analysis.")
        self.setup_button.Bind(wx.EVT_TOGGLEBUTTON, self._toggle_setup)
        self.focus_button = wx.ToggleButton(panel, label="Focus view", style=wx.BU_EXACTFIT)
        self.focus_button.SetToolTip("Expand the active view and restore the panels with F11.")
        self.focus_button.Bind(wx.EVT_TOGGLEBUTTON, self._focus_view)
        self.Bind(wx.EVT_CHAR_HOOK, self._focus_key)
        row = wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
        for button in (self.setup_button, self.focus_button, self.protocol_button,
                       self.bulk_button, self.measure_button, export, more):
            row.Add(button, 0, wx.ALL, self.FromDIP(4))
        if self.saved_board:
            self.watch_path = wx.CheckBox(panel, label="Live path analysis")
            self.watch_path.SetToolTip("Repeat the same path analysis in the background when its net or mate changes in the originating editor.")
            row.Insert(0, self.watch_path, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
        self.measure_button.SetDefault()
        root.Add(row, 0, wx.EXPAND | wx.LEFT, self.FromDIP(5))
        if self.saved_board:
            self.watch_status = wx.StaticText(panel, label="", style=wx.ST_ELLIPSIZE_END)
            self.watch_status.SetMinSize((1, -1))
            self.watch_status.SetLabel("Manual analysis uses the saved PCB. Live analysis follows the originating editor.")
            root.Add(self.watch_status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.summary = wx.StaticText(panel, label="Select a net and optional start/end pads.",
                                     style=wx.ST_ELLIPSIZE_END)
        self.summary.SetMinSize((1, -1))
        root.Add(self.summary, 0, wx.EXPAND | wx.ALL, 8)
        notebook = wx.Notebook(self.workspace_splitter)
        preview_page = wx.Panel(notebook)
        preview_sizer = wx.BoxSizer(wx.VERTICAL)
        self.route_splitter = wx.SplitterWindow(preview_page, style=wx.SP_LIVE_UPDATE | wx.SP_3D)
        self.route_splitter.SetMinimumPaneSize(self.FromDIP(80))
        self.route_splitter.SetSashGravity(1.)
        self.route_preview = RoutePreview(self.route_splitter, self.board)
        self.route_preview.SetMinSize((-1, self.FromDIP(100)))
        self.route_preview.on_pick = self._on_route_pick
        add_zoom_toolbar(preview_page, self.route_preview, preview_sizer)
        display=wx.BoxSizer(wx.HORIZONTAL)
        display.Add(wx.StaticText(preview_page,label='Colour geometry by'),0,wx.ALL|wx.ALIGN_CENTER_VERTICAL,5)
        self.route_colours=ReadableChoice(preview_page,choices=['Copper layer','DC resistance contribution','AC resistance contribution','Model coverage'])
        self.route_colours.SetSelection(0)
        self.route_colours.Bind(wx.EVT_CHOICE,lambda e:self.route_preview.set_colour_mode(self.route_colours.GetSelection()))
        display.Add(self.route_colours,0,wx.ALL,5)
        self.sections_button = wx.ToggleButton(preview_page, label="Sections", style=wx.BU_EXACTFIT)
        self.sections_button.SetToolTip("Show the linked route sections below the board.")
        self.sections_button.Bind(wx.EVT_TOGGLEBUTTON, self._toggle_sections)
        display.Add(self.sections_button,0,wx.ALL,5)
        preview_sizer.Add(display,0,wx.EXPAND)
        preview_sizer.Add(self.route_splitter, 1, wx.EXPAND)
        preview_page.SetSizer(preview_sizer)
        result_page = wx.Panel(notebook)
        result_sizer = wx.BoxSizer(wx.VERTICAL)
        stackup_page = wx.Panel(notebook)
        stackup_sizer = wx.BoxSizer(wx.VERTICAL)
        notes_page = wx.Panel(notebook)
        notes_sizer = wx.BoxSizer(wx.VERTICAL)
        model_page = wx.Panel(notebook)
        model_sizer = wx.BoxSizer(wx.VERTICAL)
        self.stackup_list = wx.ListCtrl(stackup_page, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, label in enumerate(("Layer", "Type", "Copper mm", "Dielectric mm", "Er", "Material")):
            self.stackup_list.InsertColumn(index, label, width=150 if index in (0, 5) else 105)
        stackup_sizer.Add(self.stackup_list, 1, wx.EXPAND | wx.ALL, 6)
        stackup_page.SetSizer(stackup_sizer)
        self.table = wx.ListCtrl(result_page, style=wx.LC_REPORT)
        for index, label in enumerate(("Metric", "Value")):
            self.table.InsertColumn(index, label, width=260 if index == 0 else 620)
        result_sizer.Add(self.table, 1, wx.EXPAND | wx.ALL, 6)
        self.sections = wx.ListCtrl(self.route_splitter, style=wx.LC_REPORT)
        self.sections.SetMinSize((-1, self.FromDIP(80)))
        for index, label in enumerate(("Section", "Layer / transition", "Reference", "Length mm", "R DC Ω", "R AC Ω", "L nH", "C pF", "Z₀ Ω")):
            self.sections.InsertColumn(index, label, width=135 if index < 3 else 88)
        self.route_splitter.Initialize(self.route_preview)
        self.sections.Hide()
        self.sections_height = self.FromDIP(125)
        self.sections.Bind(wx.EVT_LIST_ITEM_SELECTED,self._section_selected)
        self.sections.Bind(wx.EVT_LIST_ITEM_ACTIVATED,self.locate_section)
        self.sections.SetToolTip("Double-click a section to locate its copper item in PCB Editor.")
        result_page.SetSizer(result_sizer)
        self.notes = wx.TextCtrl(notes_page, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        notes_sizer.Add(self.notes, 1, wx.EXPAND | wx.ALL, 6)
        notes_page.SetSizer(notes_sizer)
        self.model_splitter = wx.SplitterWindow(model_page, style=wx.SP_LIVE_UPDATE | wx.SP_3D)
        self.model_splitter.SetMinimumPaneSize(self.FromDIP(120))
        self.model_splitter.SetSashGravity(1.)
        self.model_table = wx.ListCtrl(self.model_splitter, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        for index, label in enumerate(("Model quantity", "Value")):
            self.model_table.InsertColumn(index, label, width=280 if index == 0 else 300)
        self.sweep_canvas = SweepCanvas(self.model_splitter)
        self.model_splitter.Initialize(self.sweep_canvas)
        self.model_table.Hide()
        self.model_width = self.FromDIP(300)
        self.model_button = wx.ToggleButton(model_page, label="Model values", style=wx.BU_EXACTFIT)
        self.model_button.SetToolTip("Show the model quantities next to the plot.")
        self.model_button.Bind(wx.EVT_TOGGLEBUTTON, self._toggle_model_table)
        model_sizer.Add(self.model_button, 0, wx.ALL, self.FromDIP(4))
        model_sizer.Add(self.model_splitter, 1, wx.EXPAND)
        model_page.SetSizer(model_sizer)
        notebook.AddPage(preview_page, "Copper & sections")
        notebook.AddPage(result_page, "Results")
        notebook.AddPage(model_page, "RLC Model")
        from .cross_section_ui import CrossSectionPanel
        self.cross_section_panel = CrossSectionPanel(notebook)
        notebook.AddPage(self.cross_section_panel, "Line cross section")
        from .frequency_ui import FrequencyPanel
        self.frequency_panel=FrequencyPanel(notebook,self.board.GetFileName(),self.check_source)
        notebook.AddPage(self.frequency_panel,"AC / RLGC sweep")
        notebook.AddPage(stackup_page, "Board Stackup")
        notebook.AddPage(notes_page, "Engineering Notes")
        self.workspace_notebook = notebook
        self.setup_width = self.FromDIP(285)
        self.focus_panels = None
        self.workspace_splitter.SplitVertically(config_host, notebook, self.setup_width)
        root.Add(self.workspace_splitter, 1, wx.EXPAND | wx.ALL, self.FromDIP(4))
        panel.SetSizer(root)
        self._mode_changed(None)
        self.workflow.set_step(0, "Choose a net and two terminals. Auto reference searches ground copper by layer.")

    def _toggle_setup(self, event=None):
        show = self.setup_button.GetValue()
        if self.focus_panels is not None:
            self.focus_button.SetValue(False)
            self._focus_view()
        self._show_setup(show)

    def _toggle_sections(self, event=None):
        show = self.sections_button.GetValue()
        if self.focus_panels is not None:
            self.focus_button.SetValue(False)
            self._focus_view()
        self._show_sections(show)

    def _show_setup(self, show):
        split = self.workspace_splitter
        if show and not split.IsSplit():
            self.config_scroll.Show()
            width = min(self.setup_width, max(split.GetMinimumPaneSize(),
                                              split.GetClientSize().width * 2 // 5))
            split.SplitVertically(self.config_scroll, self.workspace_notebook, width)
        elif not show and split.IsSplit():
            self.setup_width = split.GetSashPosition()
            split.Unsplit(self.config_scroll)
        self.setup_button.SetValue(show)

    def _show_sections(self, show):
        split = self.route_splitter
        if show and not split.IsSplit():
            self.sections.Show()
            height = min(self.sections_height, max(split.GetMinimumPaneSize(),
                                                    split.GetClientSize().height // 3))
            split.SplitHorizontally(self.route_preview, self.sections, -height)
        elif not show and split.IsSplit():
            self.sections_height = split.GetClientSize().height - split.GetSashPosition()
            split.Unsplit(self.sections)
        self.sections_button.SetValue(show)

    def _toggle_model_table(self, event=None):
        show = self.model_button.GetValue()
        if self.focus_panels is not None:
            self.focus_button.SetValue(False)
            self._focus_view()
        self._show_model_table(show)

    def _show_model_table(self, show):
        split = self.model_splitter
        if show and not split.IsSplit():
            self.model_table.Show()
            width = min(self.model_width, max(split.GetMinimumPaneSize(),
                                               split.GetClientSize().width * 2 // 5))
            split.SplitVertically(self.sweep_canvas, self.model_table, -width)
        elif not show and split.IsSplit():
            self.model_width = split.GetClientSize().width - split.GetSashPosition()
            split.Unsplit(self.model_table)
        self.model_button.SetValue(show)

    def _focus_view(self, event=None):
        if self.focus_button.GetValue() and self.focus_panels is None:
            self.focus_panels = (self.workspace_splitter.IsSplit(), self.route_splitter.IsSplit(),
                                 self.model_splitter.IsSplit())
            self._show_setup(False)
            self._show_sections(False)
            self._show_model_table(False)
            self.focus_button.SetLabel("Restore panels")
        elif self.focus_panels is not None:
            setup, sections, model = self.focus_panels
            self.focus_panels = None
            self._show_setup(setup)
            self._show_sections(sections)
            self._show_model_table(model)
            self.focus_button.SetLabel("Focus view")
        self.focus_button.GetParent().Layout()

    def _focus_key(self, event):
        if event.GetKeyCode() == wx.WXK_F11:
            self.focus_button.SetValue(not self.focus_button.GetValue())
            self._focus_view()
        else:
            event.Skip()

    def open_protocols(self,_event=None):
        try:
            from .protocol_ui import create_protocol_frame
            create_protocol_frame(self).Show()
        except Exception as exc:wx.MessageBox(str(exc),'RLC protocol discovery',wx.OK|wx.ICON_ERROR,self)

    def open_bulk(self, _event: Any = None) -> None:
        from .bulk_ui import create_bulk_frame
        try:
            create_bulk_frame(self).Show()
        except Exception as exc:
            wx.MessageBox(str(exc), 'RLC all nets / bundles', wx.OK | wx.ICON_ERROR, self)

    def _mode_changed(self, _event: Any) -> None:
        zone = self.mode.GetSelection() == 1
        self.zone_layer.Enable(zone)
        self.diff_net.Enable(not zone)
        self.auto_pair.Enable(not zone)
        self.corridor_width.Enable(zone)
        if self.net.GetValue():
            self._zone_changed(None)

    def _zone_changed(self, _event: Any) -> None:
        self._invalidate(None)
        index = self.zone_layer.GetSelection()
        if self.mode.GetSelection() == 1:
            pads = self.engine.zone_terminals(self.zone_options[index]['id']) if index != wx.NOT_FOUND else []
        else:
            pads = self.engine.pads_for_net(self.net.GetValue())
        self.route_preview.clear_probes()
        previous = (self.start.GetValue(), self.end.GetValue())
        self.start.Clear(); self.end.Clear()
        self.start.AppendItems(pads); self.end.AppendItems(pads)
        if pads:
            self.start.SetValue(previous[0] if previous[0] in pads else pads[0])
            self.end.SetValue(previous[1] if previous[1] in pads and previous[1] != self.start.GetValue() else pads[-1])
        self._terminal_changed()
        if self.mode.GetSelection() == 1:
            self.summary.SetLabel(f"{len(pads)} terminals touch this filled island. R/L uses the assumed current width; C uses reference overlap.")

    def _invalidate(self, _event: Any, *, keep_watch: bool = False) -> None:
        self.export_button.Disable()
        if self.saved_board and self.watch_request is not None and not keep_watch:
            if self.source_dirty:
                return  # Snapshot reload restores and revalidates the exact watched setup.
            self.stop_watching_path("Settings changed. Enable live path analysis again to watch this setup.")
        if self.saved_board:
            self.watch_evidence = None
        if self.current is None:
            return
        self.current = self.mate_result = None
        self.table.DeleteAllItems(); self.sections.DeleteAllItems(); self.model_table.DeleteAllItems()
        self.notes.Clear()
        self.route_preview.show_measurement(None)
        self.route_preview.board = self.board
        self.sweep_canvas.curve = []; self.sweep_canvas.marker = None
        self.sweep_canvas.Refresh()
        self.frequency_panel.set_path(None)
        self.summary.SetLabel("Settings changed. Analyze the selected copper to refresh results.")

    def _more(self, _event: Any) -> None:
        menu = wx.Menu()
        actions = [("Help", lambda event: open_help(self))]
        if self.saved_board:
            actions.insert(0, ("Reload saved PCB", self.reload_source))
            if self.origin_selection.available and not self.source_dirty:
                actions.insert(0, ("Select net on PCB", self.select_net))
        if not self.saved_board:
            actions = [("Select net on PCB", self.select_net), ("Highlight net on PCB", self.highlight_net), ("Refresh stackup", self._load_stackup), *actions]
        for label, handler in actions:
            item = menu.Append(wx.ID_ANY, label)
            menu.Bind(wx.EVT_MENU, handler, item)
        self.PopupMenu(menu)
        menu.Destroy()

    def _load_nets(self) -> None:
        names = self.engine.net_names()
        self.all_net_names = names
        self.net.AppendItems(names); self.diff_net.Append("<none>"); self.diff_net.AppendItems(names)
        if names: self.net.SetSelection(0); self._load_pads(None)

    def _filter_nets(self, _event=None) -> None:
        current = self.net.GetValue()
        query = self.net_search.GetValue().casefold().strip()
        names = [name for name in self.all_net_names if query in name.casefold()]
        self.net.Clear()
        self.net.AppendItems(names)
        if current in names:
            self.net.SetSelection(names.index(current))
        elif names:
            self.net.SetSelection(0)
            self._load_pads(None)
        else:
            self.start.Clear()
            self.end.Clear()
            self.zone_layer.Clear()
            self._terminal_changed()

    def _load_stackup(self, _event: Any = None) -> None:
        previous_reference = self.reference.GetValue()
        if _event is not None:
            # The explicit Refresh action must reread the saved stackup and
            # invalidate a result computed from the old material geometry.
            self.engine._stackup_cache = None
            self._invalidate(None)
        layers = self.engine.stackup_layers()
        self.reference.Clear()
        reference_names = [layer.name for layer in layers if layer.name.endswith(".Cu") or "copper" in layer.kind.lower() or layer.kind == "routed"]
        self.reference.AppendItems(["Auto", *reference_names])
        selected = self.reference.FindString(previous_reference)
        self.reference.SetSelection(selected if selected != wx.NOT_FOUND else 0)
        self.reference.SetToolTip("Auto chooses ground copper per section. Choosing a layer explicitly overrides layer selection; see reference coverage in Notes.")
        self.stackup_list.DeleteAllItems()
        for layer in layers:
            index = self.stackup_list.InsertItem(self.stackup_list.GetItemCount(), layer.name)
            values = (layer.kind, f"{layer.thickness_mm:.4f}", f"{layer.dielectric_height_mm:.4f}", f"{layer.relative_permittivity:.4g}", layer.material)
            for column, value in enumerate(values, 1):
                self.stackup_list.SetItem(index, column, str(value))
        grounds = self.engine.ground_nets()
        self.summary.SetLabel(f"{len(reference_names)} copper layers · Ground candidates: {', '.join(grounds) or 'none detected'} · Reference: {self.reference.GetValue()}")

    def _load_pads(self, _event: Any) -> None:
        pads = self.engine.pads_for_net(self.net.GetValue())
        self.start.Clear(); self.end.Clear(); self.start.AppendItems(pads); self.end.AppendItems(pads)
        if pads: self.start.SetSelection(0); self.end.SetSelection(len(pads) - 1)
        self.zone_options = sorted(self.engine.zone_options(self.net.GetValue()), key=lambda row: row['area_mm2'], reverse=True)
        self.zone_layer.Clear()
        self.zone_layer.AppendItems([f"{row['layer']} · island {row['island'] + 1} · {row['area_mm2']:.2f} mm²" for row in self.zone_options])
        if self.zone_options:
            self.zone_layer.SetSelection(0)
        self._zone_changed(None)
        self._auto_mate()
        self._terminal_changed()

    def _auto_mate(self) -> None:
        """Fill the differential-mate combo automatically from pair patterns."""
        if not self.auto_pair.GetValue():
            return
        current = self.net.GetValue()
        names = self.all_net_names
        mate = diff_pairs.find_mate(current, names)
        rule = next((pair.rule for pair in diff_pairs.detect_pairs(names) if current in (pair.positive, pair.negative)), "")
        index = self.diff_net.FindString(mate) if mate else wx.NOT_FOUND
        if mate and index != wx.NOT_FOUND:
            self.diff_net.SetSelection(index)
            self.summary.SetLabel(f"Detected differential pair: {current} + {mate} ({rule}).")
        elif not self.auto_pair.GetValue():
            return
        else:
            self.diff_net.SetSelection(0)

    def _mate_net(self) -> str:
        value = self.diff_net.GetValue()
        return "" if (not value or value == "<none>" or value == self.net.GetValue()) else value

    def analyze(self, _event: Any) -> None:
        if self.saved_board and self.watch_request is not None:
            self.run_watched_path()
            return
        try:
            self.check_source()
            frequency = float(self.frequency.GetValue())
            self.mate_result = None
            if self.mode.GetSelection() == 1:
                index = self.zone_layer.GetSelection()
                if index == wx.NOT_FOUND:
                    raise ValueError("This net has no filled zone islands. Fill its zones in PCB Editor, then reopen the analyzer.")
                self.current = self.engine.measure_zone(self.net.GetValue(), self.start.GetValue(), self.end.GetValue(), self.zone_options[index]['id'], reference_layer=self.reference.GetValue(), frequency_mhz=frequency, corridor_width_mm=float(self.corridor_width.GetValue()))
            else:
                self.current = self.engine.measure(self.net.GetValue(), self.start.GetValue(), self.end.GetValue(), frequency, self.reference.GetValue())
            if self.mode.GetSelection() == 0:
                from .path_signal_models import review_path
                self.mate_result = review_path(self.engine, self.current, frequency,
                                               self.reference.GetValue(), self._mate_net())
            self.check_source()
            self._show(self.current)
            self.workflow.set_step(2, "Review geometry, per-section estimates and notes; export when ready." if self.saved_board else "Review route geometry, skew, and notes; cross-select or highlight the pair; then export if appropriate.")
        except Exception as exc:
            self._invalidate(None)
            wx.MessageBox(str(exc), "Trace analysis failed", wx.OK | wx.ICON_ERROR)

    def _on_route_pick(self, data: Any) -> None:
        """Click a preview segment: cross-select it and highlight its net."""
        if isinstance(data,tuple) and data[0]=='section' and self.current:
            for index,section in enumerate(self.current.segments):
                if section.get('item_uuid')==data[1]:
                    for row in range(self.sections.GetItemCount()):self.sections.Select(row,False)
                    self.sections.Select(index);self.sections.EnsureVisible(index)
                    break
            return
        if not isinstance(data, tuple) or len(data) < 2:
            return
        kind, net, _layer = (list(data) + ["", ""])[:3]
        if kind != "net" or not net:
            return
        if net in self.all_net_names:
            self.net_search.ChangeValue("")
            self.net.Clear()
            self.net.AppendItems(self.all_net_names)
            self.net.SetSelection(self.all_net_names.index(net))
            self._load_pads(None)
        if self.saved_board:
            self.summary.SetLabel(f"Selected {net} as the analysis input.")
            return
        items = [item for item in getattr(self.board, "GetTracks", lambda: [])() if str(getattr(item, "GetNetname", lambda: "")()) == net]
        pcb_select_items(items + pads_on_net(self.board, net))
        pcb_highlight_net(self.board, net)
        self.summary.SetLabel(f"Selected and highlighted {net} from the route preview.")

    def _section_selected(self,event):
        if self.current is None or event.GetIndex()>=len(self.current.segments):return
        section=self.current.segments[event.GetIndex()]
        self.route_preview.selected_uuid=section.get('item_uuid');self.route_preview.Refresh()
        self.summary.SetLabel(f"{section['kind']} on {section['layer']} · {section.get('length_mm',0):.3f} mm · R DC {section.get('resistance_ohm',0):.5g} Ω · R AC {section.get('resistance_ac_ohm',0):.5g} Ω · {section.get('model','Model unresolved')}")
        from .via_feedback import describe_via
        if detail:=describe_via(section):
            self.summary.SetLabel(self.summary.GetLabel()+'\n'+detail)
        self.summary.Wrap(max(500,self.GetClientSize().width-35))

    def locate_section(self, event):
        index = event.GetIndex()
        if not self.current or not 0 <= index < len(self.current.segments):
            return
        uid = self.current.segments[index].get("item_uuid")
        if not uid:
            return
        if self.saved_board:
            self._pcb_selection_task(lambda: self.origin_selection.locate([uid]),
                lambda result: self.summary.SetLabel(f"Selected the reviewed copper item in PCB Editor. Zoom: {result['focus']}."))
        else:
            select_items(self.board, [i for i in self.current.board_items if i.m_Uuid.AsString() == uid])

    def highlight_net(self, _event: Any = None) -> None:
        if self.saved_board:
            return
        nets = [self.net.GetValue()]
        mate = self._mate_net()
        if mate:
            nets.append(mate)
        done = []
        for name in nets:
            if name and pcb_highlight_net(self.board, name):
                done.append(name)
        targets = list(self.current.board_items) if self.current else []
        if self.mate_result:
            targets.extend(self.mate_result.board_items)
        if targets:
            pcb_select_items(targets + pads_on_net(self.board, nets[0]))
        if done:
            self.summary.SetLabel("Highlighted: " + " + ".join(done) + (" (differential pair)" if len(done) > 1 else "") + ".")
        else:
            self.summary.SetLabel("Highlight is not supported by this KiCad version; items were selected instead.")

    def select_net(self, _event: Any) -> None:
        net_name = self.net.GetValue()
        if self.saved_board:
            if not net_name:
                self.summary.SetLabel("Choose a saved net before selecting copper in PCB Editor.")
                return
            def finish(value):
                self.summary.SetLabel(f"Selected {value['count']} items on {net_name} in the originating PCB Editor.")
            self._pcb_selection_task(lambda: self.origin_selection.select_net(net_name), finish)
            return
        targets = list(pads_on_net(self.board, net_name))
        targets.extend(item for item in getattr(self.board, "GetTracks", lambda: [])() if str(getattr(item, "GetNetname", lambda: "")()) == net_name)
        count = select_items(self.board, targets)
        self.summary.SetLabel(f"Selected {count} pads/tracks on {net_name} in PCB Editor.")

    def _show(self, result: PathMeasurement, *, fit_view: bool = True) -> None:
        from .via_feedback import via_notes
        for note in via_notes(result):
            if note not in result.notes:result.notes.append(note)
        from_saved_board = not (self.saved_board and self.watch_evidence is not None)
        self.export_button.Enable(from_saved_board)
        self.frequency_panel.set_path(result.as_report(), allow_export=from_saved_board)
        self.table.DeleteAllItems()
        for key, value in result.as_dict().items():
            index = self.table.InsertItem(self.table.GetItemCount(), key); self.table.SetItem(index, 1, str(value))
        self.notes.SetValue("\n".join(result.notes))
        status = getattr(result, "status", "partial")
        self.summary.SetLabel(f"{result.net_name} · {status.upper()} · {result.length_mm:.3f} mm · {result.via_count} vias · {result.layer_changes} layer changes · reference {result.reference_layer or 'unavailable'}")
        self.summary.Wrap(max(500, self.GetClientSize().width - 35))
        self.sections.DeleteAllItems()
        for section in getattr(result, "segments", []):
            values = self._section_values(section)
            index = self.sections.GetItemCount()
            self.sections.InsertItem(index, f"{index + 1} · {values[0]}")
            for column, value in enumerate(values[1:], 1):
                self.sections.SetItem(index, column, value)
        index = self.zone_layer.GetSelection()
        selected_zone = self.zone_options[index] if self.mode.GetSelection() == 1 and index != wx.NOT_FOUND else None
        self.route_preview.show_measurement(result, self.mate_result, selected_zone, fit_view=fit_view)
        if self.saved_board and self.auto_refresh.GetValue():
            self.follow_selection(self.selection_follower.state.last or ())
        for key, value in _rf_summary(result).items():
            index = self.table.InsertItem(self.table.GetItemCount(), key)
            self.table.SetItem(index, 1, value)
        self._show_model(result)
        self.notes.SetValue("\n".join(result.notes))
        self.Layout()

    @staticmethod
    def _section_values(section: dict) -> list[str]:
        def number(key):
            value = section.get(key)
            return "—" if value is None else f"{value:.5g}" if isinstance(value, (float, int)) else str(value)
        layer = str(section.get("layer", "—"))
        if section.get("end_layer") and section["end_layer"] != layer:
            layer += " → " + str(section["end_layer"])
        reference = " / ".join(str(section[key]) for key in ("reference_net", "reference_layer") if section.get(key)) or "Unavailable"
        return [str(section.get("kind", "section")), layer, reference, *[number(key) for key in ("length_mm", "resistance_ohm", "resistance_ac_ohm", "inductance_nh", "capacitance_pf", "impedance_ohm")]]

    def _show_model(self, result: PathMeasurement) -> None:
        self.model_table.DeleteAllItems()
        models = " ".join(str(row.get("model", "")) for row in getattr(result, "segments", [])).lower()
        topology = "microstrip" if "microstrip" in models else "stripline"
        uniform = getattr(result, "impedance_valid", False)
        coverage = result.quantity_coverage()
        rows = (
            ("Topology", result.impedance_model or "-"),
            ("Average trace width", f"{result.average_width_mm:.4g} mm" if result.average_width_mm else "-"),
            ("Dielectric height to reference", f"{result.dielectric_height_mm:.4g} mm" if uniform and result.dielectric_height_mm else "See per-section reference geometry"),
            ("Width / height ratio", f"{result.width_to_height:.4g}" if uniform and result.width_to_height else "See sections"),
            ("Effective permittivity", f"{result.effective_permittivity:.4g}" if uniform and result.effective_permittivity else "See sections"),
            ("Characteristic impedance Z0", f"{result.impedance_ohm:.3g} ohm" if result.impedance_ohm and getattr(result, "impedance_valid", False) else "Unavailable; see section estimates and notes"),
            ("Capacitance (pF)", result.quantity_text(coverage, "capacitance_pf")),
            ("Inductance (nH)", result.quantity_text(coverage, "inductance_nh")),
            ("R DC (ohm)", result.quantity_text(coverage, "resistance_ohm")),
            ("R AC with skin effect (ohm)", result.quantity_text(coverage, "resistance_ac_ohm")),
            ("Propagation delay (ns)", result.quantity_text(coverage, "propagation_delay_ns")),
        )
        for key, value in rows:
            index = self.model_table.InsertItem(self.model_table.GetItemCount(), key)
            self.model_table.SetItem(index, 1, value)
        try:
            frequency = float(self.frequency.GetValue())
        except ValueError:
            frequency = 100.0
        self.sweep_canvas.configure_route(result, frequency, topology)

    def _selected_board_items(self) -> list[Any]:
        from itertools import chain

        pads = (pad for footprint in self.board.GetFootprints() for pad in footprint.Pads())
        tracks = getattr(self.board, 'GetTracks', lambda: ())()
        zones = getattr(self.board, 'Zones', lambda: ())()
        return [item for item in chain(pads, tracks, zones)
                if getattr(item, 'IsSelected', lambda: False)()]

    def _pcb_selection_task(self, operation, finish):
        if self.source_dirty or self.selection_worker.busy:
            return
        origin = self.origin_selection
        self.pcb_pick.Disable()
        self.summary.SetLabel("Reading the originating PCB Editor…")

        def complete(value, error):
            self.pcb_pick.Enable()
            if self.source_dirty or self.origin_selection is not origin:
                return
            if error:
                self.summary.SetLabel(error)
                return
            try:
                self.origin_selection.check_source()
                assert_current(self.board)
                finish(value)
            except Exception as exc:
                self.summary.SetLabel(str(exc))

        self.selection_worker.start(lambda _cancel, _progress: operation(), complete, wx.CallAfter)

    def use_pcb_selection(self, _event=None):
        if self.saved_board:
            self._pcb_selection_task(self.origin_selection.read, self._apply_pcb_selection)
        else:
            try:
                self._apply_pcb_selection([item.m_Uuid.AsString() for item in self._selected_board_items()])
            except ValueError as exc:
                self.summary.SetLabel(str(exc))

    def _terminal_changed(self, _event=None):
        self._invalidate(None)
        self.update_watch_controls()

    def _apply_pcb_selection(self, identifiers):
        net, pads = saved_pick(self.board, identifiers, route=True)
        if net not in self.all_net_names:
            raise ValueError("Selected net is not available in the saved route inventory.")
        if self.net.FindString(net, True) == wx.NOT_FOUND:
            self.net_search.ChangeValue("")
            self._filter_nets()
        self.mode.SetSelection(0)
        self._mode_changed(None)
        self.net.SetSelection(self.net.FindString(net, True))
        self._load_pads(None)
        # Missing endpoints stay unselected. A trace alone identifies its net
        # but does not identify the two electrical endpoints.
        self.start.SetSelection(wx.NOT_FOUND)
        self.end.SetSelection(wx.NOT_FOUND)
        if pads:
            self.start.SetSelection(self.start.FindString(pads[0], True))
        if len(pads) == 2:
            self.end.SetSelection(self.end.FindString(pads[1], True))
        self._terminal_changed()
        if len(pads) == 2:
            summary = f"PCB selection: {net} · {pads[0]} → {pads[1]}. Ready to analyze."
        else:
            summary = f"PCB selection: {net} · {len(pads)} endpoint pads. Choose the remaining endpoints."
        self.summary.SetLabel(summary)

    def _follow_toggled(self,event):
        if not self.auto_refresh.GetValue():
            self.follow_selection(())
        event.Skip()

    def on_selection_timer(self, _event: Any) -> None:
        if self.saved_board or not self.auto_refresh.GetValue():
            return
        signature = tuple(sorted(item.m_Uuid.AsString() for item in self._selected_board_items()))
        if signature == self.last_selection_signature:
            return
        self.last_selection_signature = signature
        if signature:
            try:
                self._apply_pcb_selection(signature)
            except ValueError as exc:
                self.summary.SetLabel(str(exc))

    def on_close(self, event: Any) -> None:
        self.stop_workers()
        event.Skip()

    def stop_workers(self):
        self.selection_timer.Stop()
        self.selection_worker.close()
        if self.saved_board:
            self.route_watch.stop()
            self.watch_worker.close()
            self.source_refresh.stop()
            self.selection_follower.stop()
            self.refresh_worker.close()

    def on_destroy(self, event: Any) -> None:
        if event.GetEventObject() is self:
            self.stop_workers()
        event.Skip()

    def export_csv(self, _event: Any) -> None:
        if not self.current:
            wx.MessageBox("Analyze copper first.", "WayriCAD", wx.OK | wx.ICON_INFORMATION); return
        source=Path(self.board.GetFileName()).resolve()
        with wx.FileDialog(self, "Export trace measurement", defaultDir=str(source.parent), defaultFile=source.stem+"-trace-rlc.csv", wildcard="CSV files (*.csv)|*.csv", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK: return
            target=Path(dialog.GetPath()).resolve()
            if target==source or target.suffix.lower()!=".csv":
                wx.MessageBox("Choose a separate .csv report.", "Export", parent=self); return
            try:
                self.check_source()
                if self.current is None:
                    raise ValueError("The result was cleared. Analyze the refreshed PCB before exporting.")
                row = self.current.as_dict()
                row.update(_rf_summary(self.current))
                for field in ('differential_pair', 'via_transition_models'):
                    if getattr(self.current, field, None):
                        row[field] = json.dumps(getattr(self.current, field), allow_nan=False)
                if self.saved_board and self.watch_evidence is not None:
                    raise ValueError("Save the board, turn off live path analysis and click Analyze before exporting.")
                evidence = provenance(self.board)
                if evidence is not None:
                    row['saved_board_provenance'] = json.dumps(evidence, sort_keys=True)
                with target.open("w", newline="", encoding="utf-8") as handle:
                    writer = csv.DictWriter(handle, fieldnames=list(row)); writer.writeheader(); writer.writerow(row)
            except (OSError, ValueError) as exc:
                wx.MessageBox(str(exc), "Export failed", parent=self); return
            self.workflow.set_step(3, "Validate critical results with a field solver or measurement before release.")


def _rf_summary(result):
    rows = {}
    pair = getattr(result, "differential_pair", {})
    if pair:
        rows["Differential mate"] = pair["mate_net"]
        if "length_skew_mm" in pair:
            rows["Intra-pair length skew"] = f"{pair['length_skew_mm']:.4f} mm"
        if pair.get("impedance_range_ohm"):
            low, high = pair["impedance_range_ohm"]
            rows["Differential impedance"] = (f"{low:.3g}–{high:.3g} Ω over "
                                                f"{pair['modeled_length_mm']:.3g} mm of supported overlap")
        else:
            rows["Differential impedance"] = pair["reason"]
        for index, section in enumerate(pair["sections"], 1):
            rows[f"Pair span {index} · {section['layer']}"] = (
                f"{section['differential_impedance_ohm']:.4g} Ω · gap {section['gap_mm']:.4g} mm"
                if section["status"] == "estimated" else section["reason"])
    for index, via in enumerate(getattr(result, "via_transition_models", ()), 1):
        rows[f"Via transition {index} · {via['start_layer']} → {via['end_layer']}"] = (
            f"{via['external_loop_inductance_nh']:.4g} nH external · "
            f"{via['interbarrel_capacitance_pf']:.4g} pF between barrels · antipad unavailable"
            if via["status"] == "estimate" else via["reason"])
    return rows


class RoutePreview(PanZoomCanvas):
    """Actual copper geometry, including filled islands, holes, pads and via drills."""

    def __init__(self, parent: Any, board: Any = None) -> None:
        super().__init__(parent, empty_text="Analyze copper to see its layers, filled zones and terminals.")
        self.board = board
        self.measurement = None
        self.segments = []
        self.copper = []
        self.vias = []
        self.terminals = []
        self.corridor = None
        self.colours = {}
        self.colour_mode=0;self.followed_ids=frozenset();self.selected_uuid=None;self.section_metrics={};self.metric_max={}

    def set_colour_mode(self,mode):
        self.colour_mode=mode
        maximum=self.metric_max.get('resistance_ohm' if mode==1 else 'resistance_ac_ohm',0)
        self.set_legend([(colour,layer) for layer,colour in self.colours.items()] if mode==0 else
            [('#b34c39',f'{maximum:.4g} Ω / item'),('#298fac','0 Ω / item')] if mode in (1,2) else
            [('#25855e','Modeled line'),('#c39236','Partial / unresolved')])
        self.Refresh()

    def item_colour(self,item,layer):
        if not self.colour_mode:return self.colours.get(layer,'#718096')
        section=self.section_metrics.get(str(item.m_Uuid.AsString()),{})
        if self.colour_mode==3:return '#25855e' if section.get('status')=='ok' else '#c39236'
        key='resistance_ohm' if self.colour_mode==1 else 'resistance_ac_ohm'
        maximum=self.metric_max.get(key,0)
        fraction=math.sqrt(max(0,section.get(key,0))/maximum) if maximum else 0
        return wx.Colour(round(41+138*fraction),round(143-67*fraction),round(172-115*fraction))

    @staticmethod
    def _point(point):
        # PCB coordinates increase downward; the shared chart canvas increases upward.
        return (float(point.x) / 1e6, -float(point.y) / 1e6)

    def status_for(self, world):
        return "" if world is None else f"{world[0]:.3f}, {-world[1]:.3f} mm"

    def fit(self) -> None:
        bounds = self.scene_bounds()
        size = self.GetClientSize()
        if bounds is None or min(size.width, size.height) < 50:
            return
        left, top, right, bottom = bounds
        self.scale = min((size.width - 48) / max(right-left, 1e-6), (size.height - 48) / max(bottom-top, 1e-6))
        self.center_x, self.center_y = (left+right)/2, (top+bottom)/2
        self.Refresh()

    @classmethod
    def _polygons(cls, polygons):
        def ring(chain):
            return [cls._point(chain.CPoint(i)) for i in range(chain.PointCount())]
        return [(ring(polygons.COutline(i)), [ring(polygons.CHole(i, h)) for h in range(polygons.HoleCount(i))]) for i in range(polygons.OutlineCount())]

    def _layer(self, number):
        try:
            # Stackup/measurement identities use canonical names even when the
            # board calls In8.Cu something like GND8.Cu.
            return str(pcbnew.LayerName(number))
        except Exception:
            return str(number)

    def show_measurement(self, result, mate=None, selected_zone=None, *, fit_view=True) -> None:
        self.measurement = result
        self.selected_uuid=None
        self.followed_ids=frozenset()
        self.section_metrics={}
        for measurement in (result,mate):
            for section in getattr(measurement,'segments',[]):
                uid=section.get('item_uuid')
                if uid:
                    previous=self.section_metrics.get(uid)
                    if previous:
                        previous['resistance_ohm']+=section.get('resistance_ohm',0)
                        previous['resistance_ac_ohm']+=section.get('resistance_ac_ohm',0)
                    else:self.section_metrics[uid]=dict(section)
        self.metric_max={key:max((row.get(key,0) for row in self.section_metrics.values()),default=0) for key in ('resistance_ohm','resistance_ac_ohm')}
        self.segments, self.copper, self.vias, self.terminals = [], [], [], []
        self.corridor = None
        for measurement, lane in ((result, 0), (mate, 1)):
            if measurement is None:
                continue
            items = list(measurement.board_items)
            if selected_zone and self.board is not None:
                # Retain the selected filled island as context when its terminals
                # cannot be connected; the status still reports incomplete.
                for zone in self.board.Zones():
                    if selected_zone['id'].startswith(str(zone.m_Uuid.AsString()) + ':') and zone not in items:
                        items.append(zone)
            for item in items:
                if hasattr(item, "GetFilledPolysList"):
                    for number in item.GetLayerSet().Seq():
                        if selected_zone and self._layer(number) != selected_zone['layer']:
                            continue
                        for island, (outer, holes) in enumerate(self._polygons(item.GetFilledPolysList(number))):
                            if selected_zone and island != selected_zone['island']:
                                continue
                            self.copper.append((outer, holes, self._layer(number), "zone", item.m_Uuid.AsString()))
                    continue
                if hasattr(item, "GetDrillValue"):
                    point = self._point(item.GetPosition())
                    self.vias.append((point, float(item.GetWidth(item.GetLayer())) / 1e6, float(item.GetDrillValue()) / 1e6, self._layer(item.GetLayer()), item))
                    continue
                if not hasattr(item, "GetStart"):
                    continue
                points = [self._point(item.GetStart()), self._point(item.GetEnd())]
                if hasattr(item, "GetMid"):
                    # The native center and signed arc angle preserve curved tracks.
                    try:
                        center = self._point(item.GetCenter())
                        angle = -float(item.GetArcAngle().AsRadians())
                        radius = math.dist(center, points[0])
                        start = math.atan2(points[0][1] - center[1], points[0][0] - center[0])
                        count = max(8, int(abs(angle) * 24))
                        points = [(center[0] + radius * math.cos(start + angle * i / count), center[1] + radius * math.sin(start + angle * i / count)) for i in range(count + 1)]
                    except (AttributeError, TypeError):
                        points.insert(1, self._point(item.GetMid()))
                self.segments.append((points, self._layer(item.GetLayer()), float(item.GetWidth()) / 1e6, lane, item))
            if self.board is not None:
                wanted = {measurement.start_pad, measurement.end_pad}
                for footprint in self.board.GetFootprints():
                    for pad in footprint.Pads():
                        label = f"{footprint.GetReference()}.{pad.GetNumber()}"
                        if label not in wanted or str(pad.GetNetname()) != measurement.net_name:
                            continue
                        self.terminals.append((self._point(pad.GetPosition()), label))
                        try:
                            for outer, holes in self._polygons(pad.GetEffectivePolygon(pad.GetLayer())):
                                self.copper.append((outer, holes, self._layer(pad.GetLayer()), "pad", pad.m_Uuid.AsString()))
                        except (AttributeError, TypeError):
                            pass
        layers = list(dict.fromkeys([row[1] for row in self.segments] + [row[2] for row in self.copper] + [row[3] for row in self.vias]))
        self.colours = {layer: LAYER_COLOURS[i % len(LAYER_COLOURS)] for i, layer in enumerate(layers)}
        legend = [(colour, layer) for layer, colour in self.colours.items()]
        if selected_zone and result is not None and result.zone_count and len(self.terminals) == 2:
            self.corridor = (self.terminals[0][0], self.terminals[1][0], result.average_width_mm)
            legend.append(("#245f91", "Assumed current corridor"))
        self.set_legend(legend)
        self.set_colour_mode(self.colour_mode)
        picks = [{"x": points[len(points)//2][0], "y": points[len(points)//2][1], "r": max(width, .3), "data": ("section",str(item.m_Uuid.AsString())), "marker": False} for points, layer, width, lane, item in self.segments]
        picks += [dict(x=point[0],y=point[1],r=max(width,.3),data=('section',str(item.m_Uuid.AsString())),marker=False) for point,width,drill,layer,item in self.vias]
        self.set_picks(picks)
        self.Refresh()
        if fit_view and self.scene_bounds():
            self.fit()

    def scene_bounds(self):
        points = [point for row in self.segments for point in row[0]]
        points += [point for outer, holes, layer, kind, uid in self.copper for point in outer]
        points += [row[0] for row in self.vias] + [row[0] for row in self.terminals]
        if not points:
            return None
        return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points))

    def draw_scene(self, gc, project) -> None:
        for outer, holes, layer, kind, uid in sorted(self.copper, key=lambda row: row[3] == "pad"):
            if not outer:
                continue
            path = gc.CreatePath()
            for ring in [outer, *holes]:
                if not ring:
                    continue
                path.MoveToPoint(*project(ring[0]))
                for point in ring[1:]:
                    path.AddLineToPoint(*project(point))
                path.CloseSubpath()
            colour = wx.Colour(self.colours.get(layer, "#718096"))
            fill = wx.Colour(colour.Red(), colour.Green(), colour.Blue(), 42 if kind == "zone" else 170)
            highlighted = uid in self.followed_ids or uid == self.selected_uuid
            gc.SetPen(wx.Pen("#ecb943" if highlighted else colour, 3 if highlighted else 1))
            gc.SetBrush(wx.Brush(fill))
            gc.DrawPath(path, wx.ODDEVEN_RULE)
        for points, layer, width, lane, item in self.segments:
            if item.m_Uuid.AsString() in self.followed_ids or item.m_Uuid.AsString() == self.selected_uuid:
                gc.SetPen(wx.Pen('#ecb943',max(5,round(width*self.scale)+5)));gc.StrokeLines([project(point) for point in points])
            gc.SetPen(wx.Pen(wx.Colour(self.item_colour(item,layer)), max(1, round(width * self.scale))))
            gc.StrokeLines([project(point) for point in points])
        for point, width, drill, layer, item in self.vias:
            x, y = project(point)
            diameter = max(2., width * self.scale)
            gc.SetPen(wx.Pen('#ecb943' if item.m_Uuid.AsString() in self.followed_ids or item.m_Uuid.AsString() == self.selected_uuid else wx.Colour(self.item_colour(item,layer)), 3))
            gc.SetBrush(wx.Brush(wx.Colour(self.item_colour(item,layer))))
            gc.DrawEllipse(x-diameter/2, y-diameter/2, diameter, diameter)
            diameter = max(1., drill * self.scale)
            gc.SetBrush(wx.Brush(wx.Colour("#f8fafc")))
            gc.DrawEllipse(x-diameter/2, y-diameter/2, diameter, diameter)
        if self.corridor:
            a, b, width = self.corridor
            gc.SetPen(wx.Pen(wx.Colour("#245f91"), max(2, round(width * self.scale)), wx.PENSTYLE_SHORT_DASH))
            gc.StrokeLine(*project(a), *project(b))
        gc.SetFont(wx.Font(9, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD), TEXT)
        for point, label in self.terminals:
            x, y = project(point)
            gc.DrawText(label, x+7, y-16)


class SweepCanvas(PanZoomCanvas):
    """Synthesis insight: characteristic impedance versus trace width."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent, empty_text="Analyze a route to explore Z0 across trace widths at this stackup.")
        self.curve: List[tuple] = []
        self.marker: Optional[tuple] = None

    def configure_route(self, result: PathMeasurement, frequency_mhz: float, topology: str) -> None:
        if not getattr(result, "impedance_valid", False) or not result.dielectric_height_mm or not result.relative_permittivity:
            self.curve = []
            self.marker = None
            self.empty_text = "No single uniform transmission-line model for this measurement. Review sections and assumptions."
            self.Refresh()
            return
        self.curve = rlc_model.z0_width_sweep(
            height_mm=result.dielectric_height_mm,
            copper_mm=result.copper_thickness_mm or 0.035,
            relative_permittivity=result.relative_permittivity,
            topology=topology,
        )
        self.marker = (result.average_width_mm or None, result.impedance_ohm or None)
        self.set_legend([("#3399cc", "Z0(width)")])
        self.Refresh()
        self.fit()

    def scene_bounds(self):
        if not self.curve:
            return None
        xs = [point[0] for point in self.curve]
        ys = [point[1] for point in self.curve]
        return (min(xs), max(min(ys), 0.0), max(xs), max(ys))

    def draw_scene(self, gc, project) -> None:
        if len(self.curve) < 2:
            return
        # Reference lines at common design targets.
        for target, colour in ((50.0, "#3fa56b"), (90.0, "#a45ac7"), (100.0, "#d67142")):
            gc.SetPen(wx.Pen(wx.Colour(colour), 1, wx.PENSTYLE_SHORT_DASH))
            left_x, right_x = self.curve[0][0], self.curve[-1][0]
            gc.StrokeLine(*project((left_x, target)), *project((right_x, target)))
            gc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL), TEXT)
            gc.DrawText(f"{target:g} ohm", *project((right_x, target)))
        gc.SetPen(wx.Pen(wx.Colour("#3399cc"), 2))
        points = [project(point) for point in self.curve]
        gc.StrokeLines(points)
        if self.marker and all(value is not None for value in self.marker):
            mx, my = project((float(self.marker[0]), float(self.marker[1])))
            gc.SetPen(wx.Pen(wx.Colour("#f4d48d"), 2))
            gc.SetBrush(wx.Brush(wx.Colour("#5c4a1e")))
            gc.DrawEllipse(mx - 6, my - 6, 12, 12)
            gc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL), "#f4d48d")
            gc.DrawText(f"route {self.marker[0]:.3g} mm -> {self.marker[1]:.3g} ohm", mx + 10, my - 16)

"""Native Quick PI window: saved copper, mesh and DC results in one workflow."""
from __future__ import annotations
import math
from pathlib import Path
import threading
import wx
from matplotlib.figure import Figure
from .plot_canvas import FigureCanvasWxAgg,NavigationToolbar2WxAgg

from .report import (METRICS,draw_view,layer_rows,write_report,via_markers,
                     inspection_record,probe_result,result_scale,validate_scale,
                     terminal_ids,metric_name,feasibility_text,sink_results_text)
import json

try:
    from wayricad_runtime.ui_chrome import icon_button, make_preset_bar
except Exception:
    icon_button = None
    make_preset_bar = None


def _make_button(parent, label, handler=None, *, art_name='run', tooltip='', primary=False):
    """Create an icon button when ui_chrome is available, falling back to wx.Button."""
    if icon_button is not None:
        try:
            return icon_button(parent, label, art_name=art_name, tooltip=tooltip,
                               handler=handler, primary=primary)
        except Exception:
            pass
    button = wx.Button(parent, label=label)
    if tooltip:
        button.SetToolTip(tooltip)
    if handler is not None:
        button.Bind(wx.EVT_BUTTON, handler)
    return button


def load_values(terminal,current,minimum='',maximum=''):
    """Validate editable sink fields; a blank voltage field is unbounded."""
    row={'terminal':terminal}
    for key,text in [('current_A',current),('min_voltage_V',minimum),('max_voltage_V',maximum)]:
        if key!='current_A' and not str(text).strip():continue
        try:value=float(text)
        except (ValueError,TypeError):raise ValueError('Sink current and voltage limits must be numbers.')
        if not math.isfinite(value) or (value<=0 if key=='current_A' else value<0):
            raise ValueError('Sink current must be positive; voltage limits must be nonnegative and finite.')
        row[key]=value
    if row.get('max_voltage_V',math.inf)<row.get('min_voltage_V',0):raise ValueError('Maximum sink voltage must be at least the minimum.')
    return row


class QuickPIFrame(wx.Frame):
    def __init__(self,parent,board_path):
        super().__init__(parent,title='WayriCAD Quick PI',size=(1180,800))
        self.SetMinSize((940,680));self.board_path=str(Path(board_path).resolve())
        self._archived_result=False
        self.bundle={};self.inventory={};self._busy=False;self._closed=False;self._closing=False
        self.last_electrothermal_result=None;self.last_transient_result=None
        self._series_request=None;self._extra_sinks=[]
        self._inspection=None;self._finding_rows=[];self._saved_source_current=True
        self._board_scene={};self._board_scene_hash=None
        self._cancel=threading.Event();self._terminals=[];self._layers=[];self._plot_keys={}
        self._history=[];self._history_index=0;self._completions=[];self._completion_prefix=None;self._completion_index=0
        panel=wx.Panel(self);self.main_panel=panel;root=wx.BoxSizer(wx.VERTICAL)
        title=wx.BoxSizer(wx.HORIZONTAL)
        label=wx.StaticText(panel,label='Quick PI · Copper and decoupling')
        font=label.GetFont();font.SetWeight(wx.FONTWEIGHT_BOLD);label.SetFont(font)
        title.Add(label,1,wx.ALIGN_CENTER_VERTICAL)
        filename=wx.StaticText(panel,label=Path(self.board_path).name);filename.SetToolTip(self.board_path)
        title.Add(filename,0,wx.ALIGN_CENTER_VERTICAL);root.Add(title,0,wx.EXPAND|wx.ALL,12)
        preset_names=['3.3V / 1A Logic','5V / 2A Bus','1.2V / 5A Core','12V / 3A Power']
        if make_preset_bar is not None:
            try:
                self.rail_preset_bar,self.rail_preset=make_preset_bar(panel,preset_names,self._apply_rail_preset,title='Rail Preset:')
            except Exception:
                self.rail_preset_bar=wx.BoxSizer(wx.HORIZONTAL)
                self.rail_preset_bar.Add(wx.StaticText(panel,label='Rail Preset:'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
                self.rail_preset=wx.Choice(panel,choices=preset_names)
                self.rail_preset.SetSelection(0)
                self.rail_preset.Bind(wx.EVT_CHOICE,lambda e:self._apply_rail_preset(self.rail_preset.GetStringSelection()))
                self.rail_preset_bar.Add(self.rail_preset,0)
        else:
            self.rail_preset_bar=wx.BoxSizer(wx.HORIZONTAL)
            self.rail_preset_bar.Add(wx.StaticText(panel,label='Rail Preset:'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
            self.rail_preset=wx.Choice(panel,choices=preset_names)
            self.rail_preset.SetSelection(0)
            self.rail_preset.Bind(wx.EVT_CHOICE,lambda e:self._apply_rail_preset(self.rail_preset.GetStringSelection()))
            self.rail_preset_bar.Add(self.rail_preset,0)
        root.Add(self.rail_preset_bar,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        form=wx.FlexGridSizer(2,6,7,10);form.AddGrowableCol(1,1);form.AddGrowableCol(3,1);form.AddGrowableCol(5,1)
        self.net=wx.ComboBox(panel,style=wx.CB_READONLY)
        self.net_search=wx.SearchCtrl(panel);self.net_search.SetDescriptiveText('Search net names…')
        root.Add(self.net_search,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        self.net_search.Bind(wx.EVT_TEXT,self._filter_nets)
        self.source=wx.Choice(panel);self.sink=wx.Choice(panel)
        self.voltage=wx.TextCtrl(panel,value='1');self.current=wx.TextCtrl(panel,value='1')
        self.operation_note=wx.StaticText(panel,label='Source voltage → sink current')
        for name,control in [('Net',self.net),('Source pad',self.source),('Sink pad',self.sink),
                             ('Source V',self.voltage),('Sink A',self.current),('',self.operation_note)]:
            form.Add(wx.StaticText(panel,label=name),0,wx.ALIGN_CENTER_VERTICAL);form.Add(control,1,wx.EXPAND)
        self.dc_form=form
        root.Add(form,0,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        loads=wx.BoxSizer(wx.HORIZONTAL)
        self.source_current_limit=wx.TextCtrl(panel,size=(85,-1));self.source_current_limit.SetHint('Unlimited')
        self.sink_min_voltage=wx.TextCtrl(panel,size=(85,-1));self.sink_min_voltage.SetHint('0 V')
        self.sink_max_voltage=wx.TextCtrl(panel,size=(85,-1));self.sink_max_voltage.SetHint('Unbounded')
        self.loads_button=wx.Button(panel,label='Additional sinks (0)…')
        for name,control in [('Source limit A',self.source_current_limit),('Sink min V',self.sink_min_voltage),('Sink max V',self.sink_max_voltage)]:
            loads.Add(wx.StaticText(panel,label=name),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
            loads.Add(control,0,wx.RIGHT,14)
        loads.AddStretchSpacer();loads.Add(self.loads_button,0)
        self.load_controls=loads;root.Add(loads,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,12)
        self.source_current_limit.SetToolTip('Constant-current demand is checked against this source budget. Blank means unlimited; zero supplies no current. An overload is infeasible, not a solved constant-current source response.')
        self.options=wx.CollapsiblePane(panel,label='Mesh and material options',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        pane=self.options.GetPane();grid=wx.FlexGridSizer(2,6,6,10)
        for col in (1,3,5):grid.AddGrowableCol(col,1)
        self.edge=wx.TextCtrl(pane,value='0.5');self.plating=wx.TextCtrl(pane,value='0.025')
        self.temperature=wx.TextCtrl(pane,value='20');self.ambient=wx.TextCtrl(pane,value='20')
        self.pulse=wx.TextCtrl(pane,value='1');self.limit=wx.TextCtrl(pane,value='150')
        for name,control in [('Mesh edge mm',self.edge),('Via plating mm',self.plating),('Copper °C',self.temperature),
                             ('Ambient °C',self.ambient),('Pulse seconds',self.pulse),('Screen limit °C',self.limit)]:
            grid.Add(wx.StaticText(pane,label=name),0,wx.ALIGN_CENTER_VERTICAL);grid.Add(control,1,wx.EXPAND)
        pane.SetSizer(grid);root.Add(self.options,0,wx.EXPAND|wx.ALL,12)
        viewer=wx.BoxSizer(wx.HORIZONTAL)
        viewer.Add(wx.StaticText(panel,label='Layer'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        self.layer=wx.Choice(panel);viewer.Add(self.layer,0,wx.RIGHT,16)
        viewer.Add(wx.StaticText(panel,label='Result'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        self.metric=wx.Choice(panel,choices=[value[0] for value in METRICS.values()]);self.metric.SetSelection(1)
        viewer.Add(self.metric,0,wx.RIGHT,12);self.mesh_count=wx.StaticText(panel,label='');viewer.Add(self.mesh_count,1,wx.ALIGN_CENTER_VERTICAL)
        self.dc_viewer=viewer
        root.Add(viewer,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        visibility=wx.BoxSizer(wx.HORIZONTAL)
        self.show_context=wx.CheckBox(panel,label='Board context');self.show_context.SetValue(True)
        self.show_copper=wx.CheckBox(panel,label='Copper geometry');self.show_copper.SetValue(True)
        self.show_overlay=wx.CheckBox(panel,label='Result overlay');self.show_overlay.SetValue(True)
        for control in (self.show_context,self.show_copper,self.show_overlay):
            visibility.Add(control,0,wx.RIGHT,14);control.Bind(wx.EVT_CHECKBOX,lambda event:self._draw(preserve=True))
        self.visibility_controls=visibility
        root.Add(visibility,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        self.splitter=wx.SplitterWindow(panel,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.splitter.SetMinimumPaneSize(self.FromDIP(240));self.splitter.SetSashGravity(1.)
        self.book=wx.Notebook(self.splitter);self.views=[]
        for name in ('Net','Mesh','Results'):
            page=wx.Panel(self.book);layout=wx.BoxSizer(wx.VERTICAL)
            figure=Figure(figsize=(9,5),dpi=100,facecolor='white');canvas=FigureCanvasWxAgg(page,wx.ID_ANY,figure)
            toolbar=NavigationToolbar2WxAgg(canvas);toolbar.Realize()
            canvas.Bind(wx.EVT_LEFT_DOWN,lambda event,index=len(self.views):self._probe_down(event,index))
            canvas.Bind(wx.EVT_LEFT_UP,lambda event,index=len(self.views):self._probe_up(event,index))
            canvas.Bind(wx.EVT_MOTION,lambda event,index=len(self.views):self._probe_hover(event,index))
            canvas.SetCursor(wx.Cursor(wx.CURSOR_CROSS))
            layout.Add(canvas,1,wx.EXPAND);layout.Add(toolbar,0,wx.EXPAND);page.SetSizer(layout)
            self.book.AddPage(page,name);self.views.append((figure,canvas,toolbar))
        # Archive/transient viewing has no native PCB dependency. Load the
        # optional saved-board placement panel only on its explicit action.
        self.decoupling=None
        self.decoupling_page=wx.Panel(self.book)
        decoupling_layout=wx.BoxSizer(wx.VERTICAL)
        self.decoupling_notice=wx.StaticText(self.decoupling_page,label='Load the saved PCB to review decoupling placement.')
        self.decoupling_load=wx.Button(self.decoupling_page,label='Load saved PCB for placement')
        self.decoupling_load.Bind(wx.EVT_BUTTON,self._load_decoupling)
        decoupling_layout.Add(self.decoupling_notice,0,wx.EXPAND|wx.ALL,12)
        decoupling_layout.Add(self.decoupling_load,0,wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        self.decoupling_page.SetSizer(decoupling_layout)
        self.book.AddPage(self.decoupling_page,"Decoupling placement")
        self._build_inspector()
        self.splitter.SplitVertically(self.book,self.inspector,790)
        root.Add(self.splitter,1,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        self.summary=wx.StaticText(panel,label='Choose a source and one or more sinks on one net. Enter source voltage, optional current budget and sink demands.')
        root.Add(self.summary,0,wx.EXPAND|wx.ALL,12)
        self.console=wx.CollapsiblePane(panel,label='Console',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        console_panel=self.console.GetPane();console_layout=wx.BoxSizer(wx.VERTICAL)
        self.console_log=wx.TextCtrl(console_panel,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,95))
        self.console_input=wx.TextCtrl(console_panel,style=wx.TE_PROCESS_ENTER)
        self.console_input.SetHint('help   ·   run pi <net> <source pad> <sink pad>   ·   Tab completes names')
        console_layout.Add(self.console_log,1,wx.EXPAND|wx.BOTTOM,5);console_layout.Add(self.console_input,0,wx.EXPAND)
        console_panel.SetSizer(console_layout);root.Add(self.console,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        self.status=wx.StaticText(panel,label='Reading the saved board…');root.Add(self.status,0,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        footer=wx.BoxSizer(wx.HORIZONTAL)
        self.help_button=wx.Button(panel,wx.ID_HELP,label='Help')
        self.help_button.Bind(wx.EVT_BUTTON,self.on_help)
        footer.Add(self.help_button,0,wx.RIGHT,8)
        self.more=wx.Button(panel,label='More…')
        self.preview=_make_button(panel,'Preview copper',art_name='preview')
        self.run=_make_button(panel,'Run analysis',art_name='run',primary=True)
        self.save_result_button=wx.Button(panel,label='Save result…')
        self.open_result_button=wx.Button(panel,label='Open result…')
        self.save_result_button.Bind(wx.EVT_BUTTON,self.on_save_result)
        self.open_result_button.Bind(wx.EVT_BUTTON,self.on_open_result)
        self.export=_make_button(panel,'Export report…',art_name='export')
        self.webview_3d=_make_button(panel,'3D WebView',self.on_open_3d_webview,art_name='preview',
            tooltip='Open hardware-accelerated KiCad WebView 3D with IR-drop & current-density overlay')
        self.cancel=wx.Button(panel,label='Cancel')
        self.gauge=wx.Gauge(panel,range=100,size=(140,-1))
        for control in (self.more,self.preview):footer.Add(control,0,wx.RIGHT,8)
        footer.Add(self.gauge,0,wx.ALIGN_CENTER_VERTICAL);footer.AddStretchSpacer()
        for control in (self.run,self.webview_3d,self.save_result_button,self.open_result_button,self.export,self.cancel):footer.Add(control,0,wx.LEFT,8)
        root.Add(footer,0,wx.EXPAND|wx.ALL,12);panel.SetSizer(root)
        self._controls=[self.net,self.source,self.sink,self.voltage,self.current,self.source_current_limit,self.sink_min_voltage,self.sink_max_voltage,self.loads_button,self.edge,self.plating,self.temperature,self.ambient,self.pulse,self.limit,self.more,self.layer,self.metric,self.field_style,self.console_input]
        self.net.Bind(wx.EVT_COMBOBOX,self._net_changed)
        for control in (self.source,self.sink):control.Bind(wx.EVT_CHOICE,self._invalidate)
        for control in (self.voltage,self.current,self.source_current_limit,self.sink_min_voltage,self.sink_max_voltage,self.edge,self.plating,self.temperature,self.ambient,self.pulse,self.limit):control.Bind(wx.EVT_TEXT,self._invalidate)
        self.loads_button.Bind(wx.EVT_BUTTON,self.on_loads)
        self.options.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda event:panel.Layout())
        self.console.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda event:panel.Layout())
        self.console_input.Bind(wx.EVT_TEXT_ENTER,self.on_console)
        self.console_input.Bind(wx.EVT_KEY_DOWN,self._console_key)
        self.layer.Bind(wx.EVT_CHOICE,lambda event:self._draw());self.metric.Bind(wx.EVT_CHOICE,lambda event:self._draw(preserve=True))
        self.book.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED,self._page_changed)
        self.preview.Bind(wx.EVT_BUTTON,self.preview_geometry);self.run.Bind(wx.EVT_BUTTON,lambda event:self._analyze('solve'))
        self.more.Bind(wx.EVT_BUTTON,self.on_more);self.export.Bind(wx.EVT_BUTTON,self.on_export)
        self.cancel.Bind(wx.EVT_BUTTON,self.on_cancel);self.Bind(wx.EVT_CLOSE,self.on_close)
        self.Bind(wx.EVT_ACTIVATE,self._activated)
        self.timer=wx.Timer(self);self.Bind(wx.EVT_TIMER,lambda event:self.gauge.Pulse() if self._busy else None,self.timer);self.timer.Start(120)
        self._buttons();self.Centre()
        wx.CallAfter(self._draw)
        wx.CallAfter(lambda:self.splitter.SetSashPosition(max(240,self.splitter.GetClientSize().width-self.FromDIP(360))))
        if Path(self.board_path).is_file():
            wx.CallAfter(self._inspect)
        else:
            self.status.SetLabel('Open a saved result to review it without a source PCB or solver.')

    def _apply_rail_preset(self,name):
        presets={
            '3.3V / 1A Logic':('3.3','1'),
            '5V / 2A Bus':('5','2'),
            '1.2V / 5A Core':('1.2','5'),
            '12V / 3A Power':('12','3'),
        }
        if name not in presets or self._busy or self._archived_result:
            return
        v,i=presets[name]
        self.voltage.ChangeValue(v)
        self.current.ChangeValue(i)
        self._invalidate()
        self.status.SetLabel(f'Applied rail preset: {name}. Click Run analysis to solve.')

    def _buttons(self):
        self.decoupling_load.Enable(not self._busy and not self._archived_result)
        if self.decoupling is not None:self.decoupling.Enable(not self._busy and not self._archived_result)
        if self._archived_result:self.decoupling_notice.SetLabel('Archived result: placement access is disabled. Reload the saved PCB before a new placement review.')
        placement=self.book.GetSelection()>=len(self.views)
        if placement and self.splitter.IsSplit():self.splitter.Unsplit(self.inspector)
        elif not placement and not self.splitter.IsSplit():
            self.inspector.Show();self.splitter.SplitVertically(self.book,self.inspector,max(240,self.splitter.GetClientSize().width-350))
        self.dc_form.ShowItems(not placement);self.dc_viewer.ShowItems(not placement)
        self.load_controls.ShowItems(not placement)
        self.visibility_controls.ShowItems(not placement)
        if hasattr(self,'rail_preset_bar'):self.rail_preset_bar.ShowItems(not placement)
        for window in (self.net_search,self.options,self.console,self.summary,self.preview,self.run,self.webview_3d,self.save_result_button,self.open_result_button,self.export,self.status):window.Show(not placement)
        self.main_panel.Layout()
        for control in self._controls:control.Enable(not self._busy)
        self.preview.Enable(not self._busy and not self._archived_result and bool(self.net.GetValue()))
        self.run.Enable(not self._busy and not self._archived_result and len(self._terminals)>1)
        self.save_result_button.Enable(not self._busy and bool(self.bundle.get("result")))
        self.open_result_button.Enable(not self._busy)
        self.export.Enable(not self._busy and bool(self.bundle.get('result')) and self._saved_source_current)
        self.cancel.Enable(self._busy);self.cancel.Show(not placement);self.gauge.Show(self._busy and not placement)
        self.more.SetLabel("Reload saved board" if placement else "More…")
        self.more.InvalidateBestSize();self.more.SetMinSize(self.more.GetBestSize());self.main_panel.Layout()
        if not self._busy:self.metric.Enable(self.book.GetSelection()==2)
        self.field_style.Enable(not self._busy and self.book.GetSelection()==2)
        current=bool(self.bundle.get('geometry')) and self._saved_source_current and not self._archived_result
        self.inspector_select.Enable(not self._busy and current and bool((self._inspection or {}).get('source_ids')))
        self.inspector_read.Enable(not self._busy and bool(self.bundle.get('geometry')) and self._saved_source_current and not self._archived_result)
        self.inspector_terminals.Enable(not self._busy and bool(self.bundle.get('geometry')) and self._saved_source_current and not self._archived_result)
        if self._series_request:
            self.source.Disable();self.sink.Disable();self.loads_button.Disable()
            self.preview.Enable(not self._busy and bool(self.bundle.get('geometry')))
        if self.book.GetSelection()>=len(self.views):
            for control in (self.net,self.source,self.sink,self.voltage,self.current,self.layer,self.metric,self.preview,self.run,self.export):control.Disable()

    def _build_inspector(self):
        self.inspector=wx.ScrolledWindow(self.splitter)
        self.inspector.SetScrollRate(0,12)
        layout=wx.BoxSizer(wx.VERTICAL)
        title=wx.StaticText(self.inspector,label='Inspect solved copper')
        font=title.GetFont();font.SetWeight(wx.FONTWEIGHT_BOLD);title.SetFont(font)
        layout.Add(title,0,wx.EXPAND|wx.ALL,8)
        self.model_basis=wx.TextCtrl(self.inspector,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,80))
        layout.Add(self.model_basis,0,wx.EXPAND|wx.LEFT|wx.RIGHT,8)
        self.field_style=wx.Choice(self.inspector,choices=['Smooth gradient','Solver cells'])
        self.field_style.SetSelection(0)
        self.field_style.SetToolTip('Smooth gradient uses the existing mesh. Potential uses nodal values; current, loss and risk use display interpolation. Probes and peaks retain solver cell values. Select Solver cells to inspect raw resolution.')
        layout.Add(self.field_style,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,8)
        scale=wx.BoxSizer(wx.HORIZONTAL)
        self.scale_mode=wx.Choice(self.inspector,choices=['Auto: selected layer','Shared: all layers','Manual: this metric'])
        self.scale_mode.SetSelection(0);scale.Add(self.scale_mode,1,wx.EXPAND)
        layout.Add(scale,0,wx.EXPAND|wx.ALL,8)
        limits=wx.BoxSizer(wx.HORIZONTAL)
        self.scale_min=wx.TextCtrl(self.inspector);self.scale_min.SetHint('Minimum')
        self.scale_max=wx.TextCtrl(self.inspector);self.scale_max.SetHint('Maximum')
        self.scale_apply=wx.Button(self.inspector,label='Set',style=wx.BU_EXACTFIT)
        limits.Add(self.scale_min,1,wx.RIGHT,4);limits.Add(self.scale_max,1,wx.RIGHT,4);limits.Add(self.scale_apply,0)
        self.scale_controls=limits
        layout.Add(limits,0,wx.EXPAND|wx.LEFT|wx.RIGHT,8)
        self.scale_unit=wx.StaticText(self.inspector,label='Scale units follow the selected result')
        layout.Add(self.scale_unit,0,wx.EXPAND|wx.ALL,8)
        self.inspector_views=wx.Notebook(self.inspector)
        findings_page=wx.Panel(self.inspector_views);findings_layout=wx.BoxSizer(wx.VERTICAL)
        self.finding_order=wx.Choice(findings_page,choices=['Highest current density','Highest volumetric heating'])
        self.finding_order.SetSelection(0);findings_layout.Add(self.finding_order,0,wx.EXPAND|wx.BOTTOM,5)
        self.findings=wx.ListCtrl(findings_page,style=wx.LC_REPORT|wx.LC_SINGLE_SEL,size=(-1,140))
        for index,(name,width) in enumerate([('Rank / copper',90),('Layer',85),('J A/mm²',90),('Heat W/mm³',95)]):
            self.findings.InsertColumn(index,name,width=width)
        findings_layout.Add(self.findings,1,wx.EXPAND);findings_page.SetSizer(findings_layout)
        self.inspector_views.AddPage(findings_page,'Hotspots')
        self.accounting_text=wx.TextCtrl(self.inspector_views,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,140))
        self.inspector_views.AddPage(self.accounting_text,'Layers / losses')
        layout.Add(self.inspector_views,1,wx.EXPAND|wx.ALL,8)
        self.inspection_text=wx.TextCtrl(self.inspector_views,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,140))
        self.inspector_views.AddPage(self.inspection_text,'Probe / object')
        actions=wx.BoxSizer(wx.HORIZONTAL)
        self.inspector_select=wx.Button(self.inspector,label='Select object in PCB')
        self.inspector_read=wx.Button(self.inspector,label='Read PCB selection')
        for button in (self.inspector_select,self.inspector_read):actions.Add(button,1,wx.RIGHT,4)
        layout.Add(actions,0,wx.EXPAND|wx.ALL,8)
        self.inspector_terminals=wx.Button(self.inspector,label='Select source and all sinks in PCB')
        layout.Add(self.inspector_terminals,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        self.inspector.SetSizer(layout)
        self.inspector.FitInside()
        self.scale_mode.Bind(wx.EVT_CHOICE,self._scale_changed)
        self.field_style.Bind(wx.EVT_CHOICE,lambda event:self._draw(preserve=True))
        self.scale_apply.Bind(wx.EVT_BUTTON,self._scale_changed)
        self.finding_order.Bind(wx.EVT_CHOICE,lambda event:self._update_inspector(True))
        self.findings.Bind(wx.EVT_LIST_ITEM_SELECTED,self._finding_selected)
        self.inspector_select.Bind(wx.EVT_BUTTON,self._select_inspected)
        self.inspector_read.Bind(wx.EVT_BUTTON,self._read_editor_selection)
        self.inspector_terminals.Bind(wx.EVT_BUTTON,self._select_terminals)

    def _snapshot_current(self):
        if getattr(self,"_archived_result",False):return True
        import hashlib
        geometry=self.bundle.get('geometry') or self.bundle.get('mesh',{}).get('geometry',{})
        expected=geometry.get('source_sha256')
        try:return not expected or hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest()==expected
        except OSError:return False

    def _activated(self,event):
        if event.GetActive() and not self._busy and not self._closed:self._draw(preserve=True)
        event.Skip()

    def _update_inspector(self,refresh_rows=False):
        geometry=self.bundle.get('geometry') or self.bundle.get('mesh',{}).get('geometry',{})
        result=self.bundle.get('result',{});self._saved_source_current=self._snapshot_current()
        sha=geometry.get('source_sha256','')
        state='Saved file changed: reload and rerun.' if not self._saved_source_current else 'Saved snapshot '+(sha[:12] if sha else '(not yet extracted)')
        if self._archived_result:state='Archived result '+sha[:12]+' · source not verified · PCB navigation disabled'
        basis='Explicit stackup override' if geometry.get('stackup_source')=='explicit_override' else 'Saved board stackup'
        warnings=self._board_scene.get('warnings',[])
        self.model_basis.SetValue(state+'\n2.5D DC conduction · '+basis+'\nNo AC, transient or thermal-field solve. Local peaks depend on mesh and contacts. Live unsaved edits are not included.'+
                                  ('\nDisplay geometry warnings: '+'; '.join(warnings) if warnings else ''))
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        self.scale_unit.SetLabel(metric_name(self.bundle,metric)+' · '+METRICS[metric][1])
        manual=self.scale_mode.GetSelection()==2
        self.scale_controls.ShowItems(manual)
        for control in (self.scale_min,self.scale_max,self.scale_apply):control.Enable(manual)
        if refresh_rows or not result or not self._saved_source_current:
            from .analytics import details_text
            self.accounting_text.SetValue('\n\n'.join(value for value in (feasibility_text(result),sink_results_text(result),details_text(result)) if value))
            self.findings.DeleteAllItems()
            key='hotspots_by_heating_density' if self.finding_order.GetSelection()==1 else 'hotspots_by_current_density'
            self._finding_rows=list(result.get('analytics',{}).get(key,[])) if self._saved_source_current else []
            for row in self._finding_rows:
                index=self.findings.InsertItem(self.findings.GetItemCount(),f"{row['rank']}. {row['kind']}")
                for column,value in enumerate([row['layer_name'],f"{row['current_density_A_mm2']:.5g}",f"{row['power_density_W_mm3']:.5g}"],1):
                    self.findings.SetItem(index,column,value)
        if not geometry or not self._saved_source_current:self._inspection=None
        row=self._inspection
        if row:
            number=lambda value,unit:'Unknown' if value is None else f'{value:.6g} {unit}'
            text=f"{row['kind']} {row['id']} · {row['layer_name']}\n"
            text+='XYZ: '+', '.join(f'{value:.6g}' for value in row['location_mm'])+' mm\n'
            text+=metric_name(self.bundle,row['metric'])+': '+number(row.get('value'),row['unit'])+'\n'
            text+='Current density: '+number(row.get('current_density_A_mm2'),'A/mm²')+'\nLoss: '+number(row.get('power_W'),'W')
            if row['kind']=='via':text+='\nBarrel current: '+number(row.get('current_A'),'A')
            if row['kind']=='object':text+='\nSaved object navigation only; no containing solved cell.'
            text+='\nExact saved object available.' if row.get('source_ids') else '\nMesh cell only; no exact PCB object identity.'
            self.inspection_text.SetValue(text)
        else:self.inspection_text.SetValue('Select a ranked hotspot or click solved copper. Empty space and drill holes have no copper result.\nHotspot heating is W/mm³; the loss map is W/mm².\nPulse risk is adiabatic and does not predict fusing.')
        self.inspector.Layout();self.inspector.FitInside();self._buttons()

    def _scale_limits(self,metric):
        mode=self.scale_mode.GetSelection()
        if mode==1:return result_scale(self.bundle,metric)
        if mode==2:
            setting=self.bundle.get('view_settings',{}).get('manual',{})
            if setting.get('metric')==metric:return tuple(setting['limits'])
        return None

    def _scale_changed(self,event=None):
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        if self.scale_mode.GetSelection()==2:
            try:limits=validate_scale(self.scale_min.GetValue(),self.scale_max.GetValue())
            except ValueError:
                limits=result_scale(self.bundle,metric)
                if limits is None:self.status.SetLabel('Run a solve before setting color limits.');return
                self.scale_min.ChangeValue(f'{limits[0]:.8g}');self.scale_max.ChangeValue(f'{limits[1]:.8g}')
                if event and event.GetEventObject() is self.scale_apply:
                    self.status.SetLabel('Invalid scale. Restored solved limits; minimum must be below maximum.');return
            self.bundle.setdefault('view_settings',{})['manual']={'metric':metric,'limits':list(limits)}
        self.bundle.setdefault('view_settings',{})['scale_mode']=self.scale_mode.GetSelection()
        self._draw(preserve=True)

    def _finding_selected(self,event):
        index=event.GetIndex()
        if not 0<=index<len(self._finding_rows):return
        row=self._finding_rows[index]
        metric='density' if self.finding_order.GetSelection()==0 else 'loss'
        self._choose_inspection(inspection_record(self.bundle,row['kind'],row['id'],metric),focus=True)

    def _choose_inspection(self,row,focus=False,switch_view=True):
        if row is None:return
        if row.get('location_mm') and not row.get('source_ids'):
            from wayricad_runtime.board_render import hit_test
            layer=row['layer'][0] if isinstance(row['layer'],list) else row['layer']
            net=None if self.bundle.get('request',{}).get('series') else self.bundle.get('geometry',{}).get('net')
            primitives=hit_test(self._board_scene,*row['location_mm'][:2],visible_layers=[layer],net=net)
            row['source_ids']=list(dict.fromkeys(item['uuid'] for item in primitives if item.get('uuid') and item.get('role') in ('track','pad','via')))
        self._inspection=row
        self.inspector_views.SetSelection(2)
        span=row['layer'] if isinstance(row['layer'],list) else [row['layer']]
        selection=next((index for index,value in enumerate(self._layers) if any(str(value['id'])==str(layer) for layer in span)),None)
        if selection is not None:self.layer.SetSelection(selection)
        if switch_view and self.bundle.get('result'):self.book.SetSelection(2)
        self._draw(preserve=not focus)
        if focus:
            figure,canvas,_=self.views[max(0,min(2,self.book.GetSelection()))];ax=figure.axes[0];x,y=row['location_mm'][:2]
            edge=float(self.bundle.get('request',{}).get('edge_mm',.5));radius=max(.25,edge*3)
            ax.set_xlim(x-radius,x+radius);ax.set_ylim(y+radius,y-radius);canvas.draw_idle()

    @staticmethod
    def _canvas_pixel(canvas,event):
        try:
            scale=float(canvas.GetContentScaleFactor())
            if not math.isfinite(scale) or scale<=0:scale=1.0
        except Exception:
            scale=1.0
        return (event.GetX()*scale,(canvas.GetClientSize().height-event.GetY())*scale)

    def _probe_hover(self,event,index):
        event.Skip()
        if event.Dragging() or index>=len(self.views) or not self.bundle.get('result'):return
        figure,canvas,toolbar=self.views[index]
        if getattr(toolbar,'mode','') or not figure.axes:return
        ax=figure.axes[0];pixel=self._canvas_pixel(canvas,event)
        if not ax.bbox.contains(*pixel):return
        x,y=ax.transData.inverted().transform(pixel);selected=self.layer.GetSelection()
        if selected<0:return
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        row=probe_result(self.bundle,self._layers[selected]['id'],x,y,metric)
        value=row.get('value') if row else None
        reading=f"{value:.6g} {row.get('unit','')}" if value is not None else 'No solved sample'
        self.status.SetLabel(f"Cursor {x:.3f}, {y:.3f} mm · {reading} · click to inspect")

    def _probe_down(self,event,index):
        self._probe_start=(index,event.GetX(),event.GetY());event.Skip()

    def _probe_up(self,event,index):
        start=getattr(self,'_probe_start',None);event.Skip()
        if not start or start[0]!=index or math.hypot(event.GetX()-start[1],event.GetY()-start[2])>4:return
        if index>=len(self.views) or not self.bundle.get('geometry'):return
        figure,canvas,toolbar=self.views[index]
        if getattr(toolbar,'mode','') or not figure.axes:return
        ax=figure.axes[0];pixel=self._canvas_pixel(canvas,event)
        if not ax.bbox.contains(*pixel):return
        x,y=ax.transData.inverted().transform(pixel)
        selected=self.layer.GetSelection()
        if selected<0:return
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        row=probe_result(self.bundle,self._layers[selected]['id'],x,y,metric)
        if row:self._choose_inspection(row,switch_view=False)
        else:
            from wayricad_runtime.board_render import hit_test
            hits=hit_test(self._board_scene,x,y,visible_layers=[self._layers[selected]['id']])
            primitive=next((item for item in hits if item.get('uuid') and item.get('role') in ('track','pad','via')),None)
            if primitive:self._choose_inspection(self._object_inspection(primitive,(x,y)),switch_view=False)
            else:self._inspection=None;self._draw(preserve=True);self.status.SetLabel('No solved copper or selectable saved object at this point on the selected layer.')

    def _object_inspection(self,primitive,location=None):
        points=primitive.get('points',[])
        if location is None:
            location=primitive.get('center') or [sum(point[axis] for point in points)/len(points) for axis in range(2)]
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        return {'kind':'object','id':primitive['uuid'],'layer':primitive['layer'],
                'layer_name':str(self._board_scene.get('layers',{}).get(primitive['layer'],primitive['layer'])),
                'location_mm':list(location),'metric':metric,'value':None,'unit':METRICS[metric][1],
                'source_ids':[primitive['uuid']],'current_density_A_mm2':None,'power_W':None}

    def _origin_sha(self):
        geometry=self.bundle.get('geometry') or self.bundle.get('mesh',{}).get('geometry',{})
        return geometry.get('source_sha256') or self.inventory.get('source_sha256')

    def _select_ids(self,identifiers):
        if self._archived_result:self.status.SetLabel('Archived result: PCB navigation is disabled. Reload the saved board for a new analysis.');return
        if not self._snapshot_current():self.status.SetLabel('Saved board changed. Reload and rerun before selecting.');return
        from .origin_selection import select_origin
        self._task(lambda:select_origin(self.board_path,identifiers,expected_sha256=self._origin_sha(),focus=True),
                   lambda count:self.status.SetLabel(f'Selected {count} exact saved objects in the originating PCB Editor.'),'Selecting reviewed objects in PCB Editor…')

    def _select_inspected(self,event=None):
        self._select_ids((self._inspection or {}).get('source_ids',[]))

    def _select_terminals(self,event=None):
        request=self.bundle.get('request',{});chosen=terminal_ids(request)
        geometry=self.bundle.get('geometry') or self.bundle.get('mesh',{}).get('geometry',{})
        self._select_ids([row['id'] for row in geometry.get('terminals',[]) if row['id'] in chosen or row.get('label') in chosen])

    def _read_editor_selection(self,event=None):
        if self._archived_result:self.status.SetLabel("Archived result: PCB navigation disabled.");return
        from .origin_selection import selected_origin_ids
        def finish(ids):
            chosen_nets={item.get('net') for item in self._board_scene.get('primitives',[]) if item.get('uuid') in ids and item.get('net')}
            if len(chosen_nets)==1:
                self.net_search.ChangeValue('');self.net.Set(self.inventory.get('nets',[]))
                self.net.SetValue(next(iter(chosen_nets)));self._net_changed()
            for barrel in self.bundle.get('mesh',{}).get('vias',[]):
                row=inspection_record(self.bundle,'via',barrel['id'])
                if row and set(row['source_ids']).intersection(ids):self._choose_inspection(row,focus=True);return
            primitive=next((item for item in self._board_scene.get('primitives',[]) if item.get('uuid') in ids and item.get('role') in ('track','pad','via')),None)
            if primitive:
                row=self._object_inspection(primitive)
                candidate=probe_result(self.bundle,primitive['layer'],*row['location_mm'][:2],list(METRICS)[max(0,self.metric.GetSelection())])
                if candidate:candidate['source_ids']=[primitive['uuid']];row=candidate
                self._choose_inspection(row,focus=True);return
            self.status.SetLabel('No extracted track, pad or via selected in the originating PCB Editor.')
        self._task(lambda:selected_origin_ids(self.board_path,expected_sha256=self._origin_sha()),finish,'Reading selection from originating PCB Editor…')

    def _task(self,operation,finished,message):
        if self._busy:return
        self._busy=True;self._cancel.clear();self.status.SetLabel(message);self._buttons();self.Layout()
        def worker():
            try:result=operation();error=None
            except Exception as exc:result=None;error=exc
            wx.CallAfter(self._finish,finished,result,error)
        threading.Thread(target=worker,name='WayriCAD Quick PI job',daemon=True).start()

    def _finish(self,finished,result,error):
        if self._closed:return
        self._busy=False
        if self._closing:self._end();return
        if error:
            self.status.SetLabel('Cancelled.' if self._cancel.is_set() else str(error))
            self._console_write('Error: '+str(error))
            self.status.Wrap(max(600,self.GetClientSize().width-32))
        else:finished(result)
        self._buttons();self.Layout()
        if self._closing:self._end()

    def _job(self,request,finished,message):
        if self._closed or self._closing:return
        from .service import run_job
        if request.get('action') in ('geometry','mesh','solve','converge'):
            self._inspection=None
            self.bundle.pop('result',None)
            self.bundle.pop('convergence',None)
            self.summary.SetLabel('Waiting for the current request. No current electrical result is available.')
            self._draw(preserve=True)
        self._console_write('Job: '+json.dumps(request,ensure_ascii=False))
        self._task(lambda:run_job(request,cancelled=self._cancel.is_set,timeout=300),finished,message)

    def _inspect(self):
        if self._closed or self._closing:return
        self._archived_result=False
        self._series_request=None;self._extra_sinks=[];self.loads_button.SetLabel('Additional sinks (0)…');self.bundle={}
        def finished(result):
            self._board_scene=result.get('board_scene') or self._read_saved_scene()
            self._board_scene_hash=result.get('source_sha256')
            if self.decoupling is not None:
                self.decoupling_page.GetSizer().Detach(self.decoupling)
                self.decoupling.Destroy();self.decoupling=None
            self.decoupling_notice.SetLabel('Saved board reloaded; load it before a fresh placement check.')
            self.decoupling_page.Layout()
            self.inventory=result;names=result.get('nets',[]);self.net.Set(names)
            if names:
                choice=next((n for n in names if n.startswith(('+','VCC','VDD'))),names[0]);self.net.SetValue(choice)
            self._set_terminals();self.status.SetLabel(f'{len(names)} saved nets. Choose source and sink terminals.')
            if names:wx.CallAfter(self.preview_geometry)
        self._job({'action':'inspect','board_path':self.board_path},finished,'Reading saved net names and pad terminals…')

    def _read_saved_scene(self):
        """Optional native context must not block numerical/archive workflows."""
        try:
            import pcbnew
            if not hasattr(pcbnew,'LoadBoard'):
                raise RuntimeError('This IPC runtime does not provide saved-board native rendering.')
            from wayricad_runtime.board_render import extract_board
            board=pcbnew.LoadBoard(self.board_path)
            if board is None:raise ValueError('No readable saved PCB for the full board context.')
            return extract_board(board)
        except (ImportError,RuntimeError,OSError,ValueError) as exc:
            return {'primitives':[], 'warnings':['Full board context unavailable: '+str(exc)]}

    def _load_decoupling(self,event=None):
        if self._busy or self._archived_result:
            self.decoupling_notice.SetLabel('Open the saved PCB workflow before loading placement data. Archived results do not enable PCB access.')
            return
        if self.decoupling is not None:
            self.decoupling_page.GetSizer().Detach(self.decoupling)
            self.decoupling.Destroy();self.decoupling=None
        try:
            import pcbnew
            if not hasattr(pcbnew,'LoadBoard'):
                raise ImportError('Saved-board native bindings are unavailable in this IPC runtime.')
            from .decoupling.pdn_decoupling_plugin import PdnFrame
            board=pcbnew.LoadBoard(self.board_path)
            if board is None:raise ValueError('Choose a readable saved PCB before loading decoupling placement.')
            self.decoupling=PdnFrame(self.decoupling_page,board)
            self.decoupling_page.GetSizer().Add(self.decoupling,1,wx.EXPAND)
            self.decoupling_notice.SetLabel('Placement review uses the saved PCB. Reload after saving board changes.')
            self.decoupling_load.SetLabel('Reload saved PCB for placement')
        except ImportError:
            self.decoupling_notice.SetLabel('Decoupling placement requires KiCad native PCB Python bindings. Use the KiCad 10 native runtime for this placement tool. Archive and transient studies remain available.')
        except (RuntimeError,OSError,ValueError) as exc:
            self.decoupling_notice.SetLabel(str(exc))
        self.decoupling_notice.Wrap(max(300,self.decoupling_page.GetClientSize().width-24))
        self.decoupling_page.Layout()

    def _set_terminals(self):
        net=self.net.GetValue();self._terminals=[t for t in self.inventory.get('terminals',[]) if t.get('net')==net]
        labels=[t.get('label',t['id']) for t in self._terminals]
        for control in (self.source,self.sink):control.Set(labels)
        if labels:self.source.SetSelection(0);self.sink.SetSelection(min(1,len(labels)-1))
        self._buttons()

    def _filter_nets(self,event=None):
        from wayricad_runtime.net_filter import filter_combo
        filter_combo(self.net,self.inventory.get('nets',[]),self.net_search.GetValue())
        self._net_changed()

    def _net_changed(self,event=None):
        self._series_request=None;self._extra_sinks=[];self.loads_button.SetLabel('Additional sinks (0)…');self.operation_note.SetLabel('Source voltage → sink current')
        self._inspection=None
        self.bundle={};self._set_terminals();self._plot_keys.clear();self._draw()
        self.status.SetLabel('Preview this net or run the analysis.')

    def _invalidate(self,event=None):
        self._inspection=None
        self.bundle.pop('convergence',None)
        self.bundle.pop('result',None);self._buttons();self.summary.SetLabel('Inputs changed. Run again to update the electrical results.')
        request=self.bundle.setdefault('request',{})
        for control,key in ((self.source,'source_terminal'),(self.sink,'sink_terminal')):
            if control.GetSelection()>=0:request[key]=self._terminals[control.GetSelection()]['id']
        if not self._series_request:
            request['sinks']=([{'terminal':request['sink_terminal']}] if request.get('sink_terminal') else [])+list(self._extra_sinks)
        metric_index=max(0,self.metric.GetSelection())
        self.metric.Set([metric_name(self.bundle,key) for key in METRICS]);self.metric.SetSelection(metric_index)
        self._draw(preserve=True)
        if event:event.Skip()

    def _request(self,action,require_terminals=True):
        if getattr(self,'_archived_result',False):raise ValueError("Reload the saved PCB before starting a new analysis.")
        def number(control,label,positive=False):
            try:value=float(control.GetValue())
            except ValueError:raise ValueError(label+' must be a number.')
            if not math.isfinite(value) or positive and value<=0:raise ValueError(label+' must be finite'+(' and positive.' if positive else '.'))
            return value
        request={'action':action,'board_path':self.board_path,'net':self.net.GetValue(),
                 'edge_mm':number(self.edge,'Mesh edge',True),'plating_mm':number(self.plating,'Via plating',True)}
        if require_terminals and not request['net']:raise ValueError('Choose a net.')
        if action=='solve':
            a,b=self.source.GetSelection(),self.sink.GetSelection()
            if require_terminals and (min(a,b)<0 or a==b):raise ValueError('Choose two different source and sink pads on this net.')
            if min(a,b)>=0:request.update(source_terminal=self._terminals[a]['id'],sink_terminal=self._terminals[b]['id'])
            request.update(source_voltage=number(self.voltage,'Source voltage'),sink_current=number(self.current,'Sink current',True),
                options={'temperature_c':number(self.temperature,'Copper temperature'),'ambient_c':number(self.ambient,'Ambient temperature'),
                         'temperature_limit_c':number(self.limit,'Temperature limit'),'pulse_duration_s':number(self.pulse,'Pulse duration',True)})
            if self.source_current_limit.GetValue().strip():
                limit=number(self.source_current_limit,'Source current limit')
                if limit<0:raise ValueError('Source current limit must be nonnegative.')
                request['source_current_limit']=limit
            primary=load_values(request.get('sink_terminal'),self.current.GetValue(),self.sink_min_voltage.GetValue(),self.sink_max_voltage.GetValue())
            if require_terminals and not self._series_request:
                sinks=[primary,*[dict(row) for row in self._extra_sinks]]
                identifiers=[row['terminal'] for row in sinks]
                if len(set(identifiers))!=len(identifiers):raise ValueError('Each sink pad may be used only once.')
                if request.get('source_terminal') in identifiers:raise ValueError('The source pad cannot also be a sink.')
                request.pop('sink_terminal',None);request.pop('sink_current',None);request['sinks']=sinks
            else:
                if self._extra_sinks:raise ValueError('Multisink console/series paths are not supported. Remove additional sinks before using a console path.')
                for source,target in [('min_voltage_V','sink_min_voltage'),('max_voltage_V','sink_max_voltage')]:
                    if source in primary:request[target]=primary[source]
        else:
            for control,key in ((self.source,'source_terminal'),(self.sink,'sink_terminal')):
                if control.GetSelection()>=0:request[key]=self._terminals[control.GetSelection()]['id']
            request['sinks']=([{'terminal':request['sink_terminal']}] if request.get('sink_terminal') else [])+list(self._extra_sinks)
        if require_terminals and self._series_request and action=='solve':
            for key in ('series','net','source_terminal','sink_terminal'):request[key]=self._series_request[key]
        return request

    def on_loads(self,event=None):
        """Edit additional constant-current sinks on the currently selected net."""
        if self._busy or self._series_request:return
        dialog=wx.Dialog(self,title='Quick PI · Additional sinks',size=(720,460),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        rows=[dict(row) for row in self._extra_sinks];labels={row['id']:row.get('label',row['id']) for row in self._terminals}
        layout=wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(dialog,label='The primary sink remains in the main window. All demands run together at the source voltage.'),0,wx.EXPAND|wx.ALL,10)
        table=wx.ListCtrl(dialog,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
        for index,(name,width) in enumerate([('Pad',210),('Demand A',110),('Min V',110),('Max V',110)]):table.InsertColumn(index,name,width=width)
        layout.Add(table,1,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        grid=wx.FlexGridSizer(2,4,6,10)
        for name in ('Sink pad','Current A','Minimum V (blank = 0)','Maximum V (blank = none)'):grid.Add(wx.StaticText(dialog,label=name))
        pad=wx.Choice(dialog,choices=[labels[row['id']] for row in self._terminals]);current=wx.TextCtrl(dialog,value='1')
        minimum=wx.TextCtrl(dialog);minimum.SetHint('0 V');maximum=wx.TextCtrl(dialog);maximum.SetHint('Unbounded')
        for control in (pad,current,minimum,maximum):grid.Add(control,1,wx.EXPAND)
        for column in range(4):grid.AddGrowableCol(column)
        layout.Add(grid,0,wx.EXPAND|wx.ALL,10)
        message=wx.StaticText(dialog,label='Select a row to edit it, or choose a pad and add a new sink.');layout.Add(message,0,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        buttons=wx.BoxSizer(wx.HORIZONTAL)
        add=wx.Button(dialog,label='Add sink');update=wx.Button(dialog,label='Update selected');remove=wx.Button(dialog,label='Remove selected')
        for button in (add,update,remove):buttons.Add(button,0,wx.RIGHT,8)
        layout.Add(buttons,0,wx.ALL,10);layout.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALIGN_RIGHT|wx.ALL,10);dialog.SetSizer(layout)
        def refresh():
            table.DeleteAllItems()
            for row in rows:
                index=table.InsertItem(table.GetItemCount(),labels.get(row['terminal'],row['terminal']))
                for column,key in enumerate(('current_A','min_voltage_V','max_voltage_V'),1):
                    table.SetItem(index,column,str(row.get(key,0 if key=='min_voltage_V' else 'Unbounded')))
        def selected(event):
            row=rows[event.GetIndex()];index=next((i for i,item in enumerate(self._terminals) if item['id']==row['terminal']),-1)
            pad.SetSelection(index);current.ChangeValue(str(row['current_A']));minimum.ChangeValue(str(row.get('min_voltage_V','')));maximum.ChangeValue(str(row.get('max_voltage_V','')))
        def save(edit=False):
            try:
                choice=pad.GetSelection();index=table.GetFirstSelected() if edit else -1
                if choice<0:raise ValueError('Choose a sink pad.')
                if edit and index<0:raise ValueError('Select a row to update.')
                identifier=self._terminals[choice]['id']
                excluded=[self._terminals[control.GetSelection()]['id'] for control in (self.source,self.sink) if control.GetSelection()>=0]
                if identifier in excluded:raise ValueError('Choose a pad different from the source and primary sink.')
                if any(row['terminal']==identifier for i,row in enumerate(rows) if i!=index):raise ValueError('This pad is already an additional sink.')
                row=load_values(identifier,current.GetValue(),minimum.GetValue(),maximum.GetValue())
                if edit:rows[index]=row
                else:rows.append(row)
                refresh();message.SetLabel('Sink demand updated. Apply with OK.');dialog.Layout()
            except ValueError as exc:message.SetLabel(str(exc));dialog.Layout()
        def delete(event):
            index=table.GetFirstSelected()
            if index>=0:rows.pop(index);refresh()
        add.Bind(wx.EVT_BUTTON,lambda event:save());update.Bind(wx.EVT_BUTTON,lambda event:save(True));remove.Bind(wx.EVT_BUTTON,delete)
        table.Bind(wx.EVT_LIST_ITEM_SELECTED,selected);refresh()
        if dialog.ShowModal()==wx.ID_OK:
            self._extra_sinks=rows;self.loads_button.SetLabel(f'Additional sinks ({len(rows)})…');self._invalidate()
        dialog.Destroy()

    def preview_geometry(self,event=None):self._analyze('geometry')

    def _analyze(self,action):
        if self._series_request and action in ('geometry','mesh'):
            if self.bundle.get('geometry'):
                self.book.SetSelection(0 if action=='geometry' else 1);self._draw()
            return
        try:request=self._request(action)
        except Exception as exc:self.status.SetLabel(str(exc));return
        def finished(result):self._accept_result(result,request,action)
        self._job(request,finished,{'geometry':'Reading actual copper geometry…','mesh':'Building and validating the copper mesh…','solve':'Meshing copper and solving DC current flow…'}[action])

    def _accept_result(self,result,request,action,archived=False):
        self._archived_result=archived
        self._inspection=None
        self.bundle=result;self.bundle.setdefault('request',request)
        geometry=result.get('geometry') or result.get('mesh',{}).get('geometry',{})
        expected=geometry.get('source_sha256')
        if archived:
            self._board_scene=result.get('board_scene',{})
            self._board_scene_hash=expected
        if not archived and expected and expected!=self._board_scene_hash:
            import hashlib
            scene=result.get('board_scene') or self._read_saved_scene()
            current=hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest()
            self._board_scene=scene if current==expected else {}
            self._board_scene_hash=current if current==expected else None
        if not archived:self.bundle['board_scene']=self._board_scene
        self._layers=list(layer_rows(result))
        self.layer.Set([row['name'] for row in self._layers])
        if self._layers:
            initial=next((index for index,row in enumerate(self._layers) if row.get('polygons') or
                          via_markers(result.get('mesh',{}),result.get('result',{}),result.get('geometry',{}),row['id'],'density')),0)
            self.layer.SetSelection(initial)
        mesh=result.get('mesh',{});self.mesh_count.SetLabel(f"{len(mesh.get('points_mm',[])):,} nodes · {len(mesh.get('triangles',[])):,} triangles" if mesh else '')
        for warning in result.get('geometry',{}).get('warnings',[]):self._console_write('Geometry: '+str(warning))
        self._plot_keys.clear();self.book.SetSelection(2 if action=='solve' else 1 if action=='mesh' else 0)
        if result.get('result'):
            r=result['result'];scope='Circuit' if request.get('series') else 'Copper'
            multisink=len(r.get('sinks',[]))>1
            ratio='Worst drop / total demand' if multisink else scope+' ΔV/I'
            state=r.get('feasibility',{}).get('status','Solved')
            demand=r.get('total_sink_current_A',r.get('sink_current_A',0))
            self.summary.SetLabel(f"{state} · {len(r.get('sinks',[])) or 1} sink(s), {demand:.4g} A total   |   ΔV {r['voltage_drop_V']*1000:.4g} mV   |   {ratio} {r['drop_over_current_ohm']*1000:.4g} mΩ   |   Loss {r['total_power_W']:.4g} W")
            self.status.SetLabel('Mesh convergence not verified. Pulse risk is an adiabatic screen; peaks depend on mesh size and exclude cooling/fuse-opening physics.')
            self._console_write(f"{state}: drop={r['voltage_drop_V']:.8g} V; {ratio}={r['drop_over_current_ohm']:.8g} ohm; power={r['total_power_W']:.8g} W; requested-load source V/I={r['V_over_I_ohm']:.8g} ohm")
            self._console_write(feasibility_text(r));self._console_write(sink_results_text(r))
            if r.get('negative_sink_voltage'):
                self.status.SetLabel('Requested current makes the sink voltage negative. Review source voltage and load. Mesh convergence is not verified.')
                self._console_write('Warning: the requested sink current exceeds the available source voltage for this resistive path.')
            if result.get('convergence'):
                from .convergence import summary
                self.status.SetLabel(summary(result['convergence'])+(' Sink voltage is negative; review the load.' if r.get('negative_sink_voltage') else ''))
                self.status.Wrap(max(600,self.GetClientSize().width-32))
                self.edge.ChangeValue(str(result['request']['edge_mm']))
                self._console_write(summary(result['convergence']))
            if r.get('feasibility',{}).get('feasible') is False:
                self.status.SetLabel(feasibility_text(r)+'\nMesh convergence does not establish load feasibility. See Layers / losses for every sink voltage and limit.')
                self.status.Wrap(max(600,self.GetClientSize().width-32))
            metric_index=max(0,self.metric.GetSelection())
            self.metric.Set([metric_name(self.bundle,key) for key in METRICS]);self.metric.SetSelection(metric_index)
        else:self.summary.SetLabel('Actual filled copper, pad contacts and via barrels. Pan and zoom to inspect the selected layer.');self.status.SetLabel('Preview ready.')
        self._update_inspector(True);self._draw()


    def _console_write(self,text):
        if not hasattr(self,'console_log') or self._closed:return
        self.console_log.AppendText(str(text).rstrip()+'\n')
        if self.console_log.GetLastPosition()>120000:
            self.console_log.SetValue(self.console_log.GetValue()[-90000:])
        self.console_log.ShowPosition(self.console_log.GetLastPosition())

    def _console_key(self,event):
        code=event.GetKeyCode()
        if code==wx.WXK_TAB:
            from .console import suggestions
            text=self.console_input.GetValue()
            if text not in self._completions:
                self._completion_prefix=text;self._completions=list(suggestions(text,self.inventory));self._completion_index=0
                if self._completions:self._console_write('Complete: '+' | '.join(self._completions[:12]))
            if self._completions:
                self.console_input.ChangeValue(self._completions[self._completion_index%len(self._completions)])
                self.console_input.SetInsertionPointEnd();self._completion_index+=1
            return
        if code in (wx.WXK_UP,wx.WXK_DOWN) and self._history:
            self._history_index=max(0,min(len(self._history),self._history_index+(-1 if code==wx.WXK_UP else 1)))
            self.console_input.ChangeValue(self._history[self._history_index] if self._history_index<len(self._history) else '')
            self.console_input.SetInsertionPointEnd();return
        event.Skip()

    def on_console(self,event=None):
        if self._busy:return
        line=self.console_input.GetValue().strip()
        if not line:return
        self._console_write('> '+line);self._history.append(line);self._history=self._history[-100:];self._history_index=len(self._history)
        self.console_input.ChangeValue('');self._completions=[]
        try:
            from .console import parse_command
            parsed=parse_command(line,self.inventory)
            if 'console_output' in parsed:self._console_write(parsed['console_output']);return
            request=self._request(parsed.get('action','solve'),require_terminals=False);request.update(parsed)
            request['board_path']=self.board_path
            self._series_request=request.copy() if request.get('series') else None
            if request.get('net') in self.inventory.get('nets',[]):
                self.net.SetValue(request['net']);self._set_terminals()
                for control,key in ((self.source,'source_terminal'),(self.sink,'sink_terminal')):
                    index=next((i for i,t in enumerate(self._terminals) if request.get(key) in (t['id'],t.get('label'))),None)
                    if index is not None:control.SetSelection(index)
            if self._series_request:
                self._terminals=[next(t for t in self.inventory['terminals'] if request[key] in (t['id'],t.get('label')))
                                 for key in ('source_terminal','sink_terminal')]
                labels=[t['label'] for t in self._terminals]
                self.source.Set(labels);self.sink.Set(labels);self.source.SetSelection(0);self.sink.SetSelection(1)
            self.operation_note.SetLabel('Console series circuit' if request.get('series') else 'Source voltage → sink current')
        except Exception as exc:self._console_write('Error: '+str(exc));return
        self.bundle={}
        self._job(request,lambda result:self._accept_result(result,request,request.get('action','solve')),'Running the console circuit in the isolated solver…')

    def _page_changed(self,event):
        self._draw();self._buttons();event.Skip()

    def _draw(self,preserve=False):
        if self._closed or not self or not self.views:return
        index=max(0,self.book.GetSelection())
        if index>=len(self.views):return
        figure,canvas,toolbar=self.views[index]
        selected=self.layer.GetSelection();layer=self._layers[selected]['id'] if 0<=selected<len(self._layers) else None
        metric=list(METRICS)[max(0,self.metric.GetSelection())]
        self.bundle.setdefault('view_settings',{})['scale_mode']=self.scale_mode.GetSelection()
        key=(index,str(layer));limits=None
        self.bundle['view_settings']['field_style']='cells' if self.field_style.GetSelection()==1 else 'smooth'
        if preserve and self._plot_keys.get(index)==key and figure.axes:limits=(figure.axes[0].get_xlim(),figure.axes[0].get_ylim())
        if self.scale_mode.GetSelection()==2:
            setting=self.bundle.get('view_settings',{}).get('manual',{})
            if setting.get('metric')!=metric:
                defaults=result_scale(self.bundle,metric)
                if defaults:
                    self.scale_min.ChangeValue(f'{defaults[0]:.8g}');self.scale_max.ChangeValue(f'{defaults[1]:.8g}')
                    self.bundle.setdefault('view_settings',{})['manual']={'metric':metric,'limits':list(defaults)}
        self._update_inspector()
        if not self._saved_source_current:
            figure.clear();ax=figure.add_subplot(111)
            ax.text(.5,.5,'Saved PCB changed. Reload and rerun before viewing results.',ha='center',va='center',transform=ax.transAxes)
            ax.set_axis_off();toolbar.update();canvas.draw_idle();return
        ax=draw_view(figure,self.bundle,('Net','Mesh','Results')[index],layer,metric,self._scale_limits(metric),self._inspection,
                     show_context=self.show_context.GetValue(),show_copper=self.show_copper.GetValue(),show_overlay=self.show_overlay.GetValue())
        result=self.bundle.get('result',{});analysis=result.get('analytics',{})
        row=next((item for item in analysis.get('layers',[]) if str(item['layer'])==str(layer)),None)
        if row:
            from .analytics import thickness_label
            losses=analysis['losses']
            self.summary.SetLabel(f"ΔV {result['voltage_drop_V']*1000:.4g} mV | Sheets {losses['planar_W']:.4g} W | Vias {losses['via_W']:.4g} W | Components {losses['component_W']:.4g} W\n"
                                  f"{row['name']}: {thickness_label(row)} copper | {row['area_mm2']:.4g} mm² | Layer loss {row['planar_power_W']:.4g} W · More → Layer details")
            self.summary.GetParent().Layout()
        if limits:ax.set_xlim(*limits[0]);ax.set_ylim(*limits[1])
        self._plot_keys[index]=key;toolbar.update();canvas.draw_idle()

    def on_help(self,event=None):
        import wx.html
        dialog=wx.Dialog(self,title='Quick PI · Help',size=(960,740),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        html=wx.html.HtmlWindow(dialog)
        html.LoadPage(str(Path(__file__).with_name('help.html')))
        layout=wx.BoxSizer(wx.VERTICAL);layout.Add(html,1,wx.EXPAND|wx.ALL,10)
        layout.Add(dialog.CreateButtonSizer(wx.CLOSE),0,wx.ALIGN_RIGHT|wx.ALL,10)
        dialog.SetSizer(layout);dialog.Bind(wx.EVT_BUTTON,lambda e:dialog.EndModal(wx.ID_CLOSE),id=wx.ID_CLOSE)
        dialog.ShowModal();dialog.Destroy()

    def on_more(self,event):
        if self.book.GetSelection()>=len(self.views):self._inspect();return
        menu=wx.Menu();mesh=menu.Append(wx.ID_ANY,'Generate mesh only');self.Bind(wx.EVT_MENU,lambda e:self._analyze('mesh'),mesh)
        transient=menu.Append(wx.ID_ANY,'Transient load-step study…')
        self.Bind(wx.EVT_MENU,self.on_transient,transient);transient.Enable(not self._busy)
        electrothermal=menu.Append(wx.ID_ANY,'Electrothermal study…')
        self.Bind(wx.EVT_MENU,self.on_electrothermal,electrothermal);electrothermal.Enable(not self._busy)
        details=menu.Append(wx.ID_ANY,'Layer thickness, losses and hotspots…');details.Enable(bool(self.bundle.get('result',{}).get('analytics')))
        self.Bind(wx.EVT_MENU,self.on_details,details)
        focus=menu.Append(wx.ID_ANY,'Zoom to circuit terminals');self.Bind(wx.EVT_MENU,self._focus_terminals,focus)
        refine=menu.Append(wx.ID_ANY,'Refine mesh and rerun (half edge length)')
        self.Bind(wx.EVT_MENU,self._refine,refine)
        study=menu.Append(wx.ID_ANY,'Check mesh convergence…');self.Bind(wx.EVT_MENU,self.on_convergence,study)
        study.Enable(len(self._terminals)>1)
        history=menu.Append(wx.ID_ANY,'View convergence plots…');history.Enable(bool(self.bundle.get('convergence')))
        self.Bind(wx.EVT_MENU,self.on_convergence_details,history)
        refresh=menu.Append(wx.ID_ANY,'Reload saved board');self.Bind(wx.EVT_MENU,lambda e:self._inspect(),refresh)
        self.PopupMenu(menu);menu.Destroy()

    def on_electrothermal(self,event=None):
        if self._archived_result:self.status.SetLabel('Reload the saved PCB before starting a new study.');return
        if self._busy:return
        if not self._snapshot_current():self.status.SetLabel('Saved PCB changed. Reload before opening electrothermal coupling.');return
        try:
            import hashlib
            from .electrothermal_ui import ElectrothermalStudyDialog,initial_studies
            from .service import run_job
            request=self._request('solve')
            sha=hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest()
            dialog=ElectrothermalStudyDialog(self,initial_studies(request,self._terminals),
                lambda payload,cancel:run_job(payload,cancelled=cancel),
                (FigureCanvasWxAgg,NavigationToolbar2WxAgg),self.board_path,sha)
            try:
                dialog.ShowModal()
                if getattr(dialog,'result',None):
                    self.last_electrothermal_result=dialog.result
            finally:dialog.Destroy()
        except (ValueError,OSError) as exc:self.status.SetLabel(str(exc))

    def on_transient(self,event=None):
        if self._archived_result:self.status.SetLabel('Reload the saved PCB before starting a new study.');return
        if self._busy:return
        if not self._snapshot_current():self.status.SetLabel('Saved board changed. Reload before opening a transient study.');return
        try:
            import hashlib
            from .transient_inputs import initial_study
            from .service import run_job
            from wayricad_runtime.transient_study_ui import TransientStudyDialog
            request=self._request('solve')
            if request.get('series'):raise ValueError('Select a net source and sinks for the transient setup; enter the explicit path R/L in the study.')
            sha=hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest()
            dialog=TransientStudyDialog(self,'pi',initial_study(request,self._terminals),
                lambda payload,cancel:run_job(payload,cancelled=cancel),
                (FigureCanvasWxAgg,NavigationToolbar2WxAgg),self.board_path,sha)
            try:
                dialog.ShowModal()
                if getattr(dialog,'result',None):
                    self.last_transient_result=dialog.result
            finally:dialog.Destroy()
        except (ValueError,OSError) as exc:self.status.SetLabel(str(exc))

    def on_convergence(self,event=None):
        if self._busy:return
        try:request=self._request('solve')
        except (ValueError,KeyError) as exc:self.status.SetLabel(str(exc));return
        dialog=wx.Dialog(self,title='Check mesh convergence',size=self.FromDIP((510,280)),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        box=wx.BoxSizer(wx.VERTICAL)
        note=wx.StaticText(dialog,label=f"Start at {request['edge_mm']:g} mm and halve mesh edge each level. The board, contacts and material inputs stay fixed. Cancellation and mesh limits remain active.");note.Wrap(self.FromDIP(465));box.Add(note,0,wx.ALL,12)
        form=wx.FlexGridSizer(2,2,10,12);form.Add(wx.StaticText(dialog,label='Refinement levels'))
        levels=wx.SpinCtrl(dialog,min=3,max=5,initial=4);form.Add(levels)
        form.Add(wx.StaticText(dialog,label='Final two changes, maximum %'));tolerance=wx.TextCtrl(dialog,value='1');form.Add(tolerance)
        box.Add(form,0,wx.ALL,12);box.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALIGN_RIGHT|wx.ALL,12);dialog.SetSizer(box)
        try:
            if dialog.ShowModal()!=wx.ID_OK:return
            from .convergence import assess
            value=float(tolerance.GetValue());assess([],value)
            request.update(action='converge',convergence_levels=levels.GetValue(),convergence_tolerance_percent=value)
        except ValueError as exc:self.status.SetLabel(str(exc));return
        finally:dialog.Destroy()
        def finished(bundle):
            self._accept_result(bundle,request,'solve')
            self.on_convergence_details()
        self._job(request,finished,'Running fixed-input refinement study; this takes several solves…')

    def on_convergence_details(self,event=None):
        study=self.bundle.get('convergence')
        if not study:return
        from .convergence import summary
        dialog=wx.Dialog(self,title='Quick PI · Mesh refinement evidence',size=self.FromDIP((1100,800)),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        box=wx.BoxSizer(wx.VERTICAL);label=wx.StaticText(dialog,label=summary(study));label.Wrap(self.FromDIP(1020));box.Add(label,0,wx.ALL,12)
        figure=Figure(figsize=(10,4),dpi=100);canvas=FigureCanvasWxAgg(dialog,wx.ID_ANY,figure)
        canvas.SetMinSize(self.FromDIP((-1,220)))
        samples=study['samples'];edges=[row['edge_mm'] for row in samples]
        for index,key,scale,title,unit in [(1,'voltage_drop_V',1000,'Terminal drop','mV'),(2,'peak_J_A_mm2',1,'Local peak — not certified','A/mm²')]:
            ax=figure.add_subplot(1,2,index);ax.plot(edges,[row[key]*scale for row in samples],'o-');ax.set_xscale('log',base=2);ax.invert_xaxis();ax.set_xlabel('Mesh edge (mm), finer →');ax.set_ylabel(unit);ax.set_title(title);ax.grid(True,alpha=.25)
        figure.tight_layout();box.Add(canvas,1,wx.EXPAND|wx.ALL,8)
        table=wx.ListCtrl(dialog,style=wx.LC_REPORT,size=self.FromDIP((-1,130)))
        for col,(name,width) in enumerate([('Edge mm',100),('Triangles',100),('Drop mV',120),('R mΩ',120),('Loss mW',120),('Sheet loss mW',130),('Peak J A/mm²',145)]):table.InsertColumn(col,name,width=self.FromDIP(width))
        for row in samples:
            values=[row['edge_mm'],row['triangles'],row['voltage_drop_V']*1000,row['resistance_ohm']*1000,row['power_W']*1000,row['sheet_power_W']*1000,row['peak_J_A_mm2']]
            i=table.InsertItem(table.GetItemCount(),f'{values[0]:.6g}')
            for col,value in enumerate(values[1:],1):table.SetItem(i,col,f'{value:.7g}')
        box.Add(table,0,wx.EXPAND|wx.ALL,8)
        evidence=study['criteria']+'\n'+'\n'.join(study['limitations'])
        if study.get('failure'):evidence+='\nStopped: '+str(study['failure'])
        box.Add(wx.TextCtrl(dialog,value=evidence,style=wx.TE_MULTILINE|wx.TE_READONLY,size=self.FromDIP((-1,110))),0,wx.EXPAND|wx.ALL,8)
        box.Add(dialog.CreateButtonSizer(wx.CLOSE),0,wx.ALIGN_RIGHT|wx.ALL,8);dialog.SetSizer(box)
        dialog.Bind(wx.EVT_BUTTON,lambda e:dialog.EndModal(wx.ID_CLOSE),id=wx.ID_CLOSE)
        canvas.draw();dialog.ShowModal();dialog.Destroy()

    def on_details(self,event=None):
        self.book.SetSelection(2);self._update_inspector(True)
        self.inspector_views.SetSelection(1);self.accounting_text.SetFocus();self.inspector.Scroll(0,0)

    def _focus_terminals(self,event=None):
        request=self.bundle.get('request',{});mesh=self.bundle.get('mesh',{})
        chosen=terminal_ids(request)
        for branch in request.get('series',[]):chosen.update((branch.get('from_pad'),branch.get('to_pad')))
        points=[]
        for terminal in self.bundle.get('geometry',{}).get('terminals',[]):
            if terminal.get('id') not in chosen and terminal.get('label') not in chosen:continue
            for polygons in terminal.get('polygons',{}).values():
                for polygon in polygons:points.extend(polygon['outer'])
        if not points:return
        xs=[p[0] for p in points];ys=[p[1] for p in points]
        pad=max(.5,max(max(xs)-min(xs),max(ys)-min(ys))*.2)
        if self.book.GetSelection()>=len(self.views):return
        figure,canvas,_=self.views[max(0,self.book.GetSelection())]
        if figure.axes:
            figure.axes[0].set_xlim(min(xs)-pad,max(xs)+pad)
            figure.axes[0].set_ylim(max(ys)+pad,min(ys)-pad);canvas.draw_idle()

    def _refine(self,event=None):
        try:
            value=float(self.edge.GetValue())/2
            if not math.isfinite(value) or value<=0:raise ValueError('Mesh edge must be positive.')
            self.edge.SetValue(f'{value:g}');self._analyze('solve')
        except Exception as exc:self.status.SetLabel(str(exc))

    def _open_archived_study(self,bundle):
        if 'electrothermal' in bundle:
            from .electrothermal_ui import ElectrothermalStudyDialog,initial_studies
            dialog=ElectrothermalStudyDialog(self,initial_studies({}),None,
                (FigureCanvasWxAgg,NavigationToolbar2WxAgg))
            dialog._finished(bundle,None)
            for control in (dialog.run,dialog.mode,dialog.setup,dialog.load,dialog.reset):control.Disable()
            dialog.status.SetLabel('Archived electrothermal result · source not verified · no solver rerun.')
        else:
            from wayricad_runtime.transient_study_ui import TransientStudyDialog
            dialog=TransientStudyDialog(self,'pi',bundle.get('request',{}).get('study',{}),None,
                (FigureCanvasWxAgg,NavigationToolbar2WxAgg))
            dialog.accept_archived(bundle)
        try:dialog.ShowModal()
        finally:dialog.Destroy()

    def on_save_result(self,event=None):
        if self._busy or not self.bundle.get('result'):return
        with wx.FileDialog(self,'Save complete Quick PI result',defaultFile='quick-pi-result.json',
                           wildcard='Result JSON (*.json)|*.json',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            path=dialog.GetPath()
        from wayricad_runtime.analysis_results import save_result
        try:
            save_result(path,self.bundle,'quick_pi')
            self.status.SetLabel('Saved complete numerical result: '+path)
        except (ValueError,OSError) as exc:self.status.SetLabel(str(exc))

    def on_open_result(self,event=None):
        if self._busy:return
        with wx.FileDialog(self,'Open saved Quick PI result',wildcard='Result JSON (*.json)|*.json',
                           style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            path=dialog.GetPath()
        from wayricad_runtime.analysis_results import load_result
        try:
            bundle=load_result(path,'quick_pi')
            if 'transient' in bundle or 'electrothermal' in bundle:
                self._open_archived_study(bundle)
                return
            self._accept_result(bundle,bundle.get('request',{}),'solve',archived=True)
            self.status.SetLabel('Opened archived result without rerunning the solver. PCB navigation disabled.')
        except (ValueError,OSError,KeyError,TypeError) as exc:self.status.SetLabel(str(exc))

    def on_export(self,event=None):
        if not self.bundle.get('result'):return
        if not self._snapshot_current():
            self.status.SetLabel('Saved board changed. Reload and rerun before exporting.');return
        with wx.FileDialog(self,'Export self-contained results',defaultDir=str(Path(self.board_path).parent),defaultFile=Path(self.board_path).stem+'-quick-pi.html',wildcard='HTML report (*.html)|*.html',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            path=dialog.GetPath()
        selected=self.layer.GetSelection();layer=self._layers[selected]['id'] if selected>=0 else None
        bundle=self.bundle
        self._task(lambda:write_report(path,bundle,layer),lambda result:self.status.SetLabel('Exported HTML maps and all-layer JSON: '+result['html']),
                   'Rendering the selected layer’s seven maps and exporting all numerical results…')

    def on_open_3d_webview(self, _event=None):
        if not self.board_path:
            wx.MessageBox('Load a saved board before opening 3D WebView.', 'WayriCAD Quick PI', wx.OK | wx.ICON_INFORMATION, self)
            return
        try:
            from wayricad_runtime.analysis_results import archive_result
            from wayricad_runtime.webview_3d import open_3d_analysis_window
            payload = archive_result(self.bundle, 'quick_pi') if self.bundle.get('result') else None
            extra = {}
            if getattr(self, 'last_electrothermal_result', None):
                extra['electrothermal_study'] = self.last_electrothermal_result
            if getattr(self, 'last_transient_result', None):
                extra['transient_study'] = self.last_transient_result
            if extra:
                if isinstance(payload, dict):
                    payload = dict(payload)
                    payload.update(extra)
                else:
                    payload = extra.get('electrothermal_study') or extra.get('transient_study')
            badges = {
                'Net': self.net.GetValue() if hasattr(self, 'net') else '',
                'Source (V)': self.voltage.GetValue().strip() if hasattr(self, 'voltage') else '',
                'Load (A)': self.current.GetValue().strip() if hasattr(self, 'current') else '',
                'Mode': '2.5D DC IR-Drop 3D',
            }
            open_3d_analysis_window(self, board_path=self.board_path, result_payload=payload,
                                    title='WayriCAD Quick PI — 3D KiCad WebView', profile_badges=badges)
        except Exception as exc:
            wx.MessageBox(str(exc), 'WayriCAD Quick PI 3D WebView', wx.OK | wx.ICON_ERROR, self)

    def on_cancel(self,event=None):
        self._cancel.set();self.status.SetLabel('Stopping the isolated worker…')

    def on_close(self,event):
        if self._busy:
            self._closing=True;self.on_cancel()
            if event.CanVeto():event.Veto()
            return
        self._end()

    def _end(self):
        self._closed=True;self.timer.Stop();self.Destroy()


MainFrame=QuickPIFrame

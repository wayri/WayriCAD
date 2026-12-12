"""Focused native route, timing and termination-screen workflow."""
from pathlib import Path
from types import SimpleNamespace
import threading
import sys
import copy
from datetime import datetime
from uuid import uuid4
from wayricad_runtime.ipc import read_snapshot
import wx
from wayricad_runtime.readable_choice import ReadableComboBox
from .measurement import TraceMeasurementEngine
from .quick_si import analyze


def _model_source_stamps(paths):
    """Cheap callback freshness check; the exporter validates full file hashes."""
    stamps={}
    for raw in set(paths):
        path=Path(raw).resolve(strict=True)
        info=path.stat()
        stamps[str(path)]=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
    return stamps


def reverse_selection_plan(current_net,net_pads,source,receiver):
    """Resolve a net and terminal roles without guessing signal direction."""
    names=set(net_pads)
    if not names:return None,'PCB selection has no connected net in this snapshot.'
    if current_net in names:net=current_net
    elif len(names)==1:net=next(iter(names))
    else:return None,'PCB selection contains multiple nets. Retain the current inputs or select one signal net explicitly.'
    pads=sorted(set(net_pads[net]));roles={}
    if net==current_net and len(pads)==2:
        if source in pads:roles={'start':source,'end':next(value for value in pads if value!=source)}
        elif receiver in pads:roles={'end':receiver,'start':next(value for value in pads if value!=receiver)}
    return {'net':net,'roles':roles,'pads':pads},('Pad direction is unresolved; choose Source and Receiver explicitly.' if pads and not roles else 'PCB selection mapped to the analysis view.')


def _board_terminals(board):
    rows = []
    for footprint in board.GetFootprints():
        reference = str(footprint.GetReference())
        owner = str(footprint.m_Uuid.AsString())
        for pad in footprint.Pads():
            net = str(pad.GetNetname())
            if net:
                rows.append(dict(label=reference+'.'+str(pad.GetNumber()), net=net,
                                 reference=reference, id=str(pad.m_Uuid.AsString()), footprint_uuid=owner))
    return rows


def _terminal_lists(rows, key):
    pads = {}
    for row in rows:
        pads.setdefault(row['net'], []).append(row['label'])
    return {net: sorted(labels, key=key) for net, labels in pads.items()}


def _route_endpoint_points(board, net, labels):
    """Find the two preview pads without enumerating every pad on the PCB."""
    points = {}
    remaining = set(labels)

    def inspect(footprint, names):
        reference = footprint.GetReference()
        for pad in footprint.Pads():
            name = reference + '.' + pad.GetNumber()
            if name in names and pad.GetNetname() == net:
                position = pad.GetPosition()
                points[name] = position.x / 1e6, position.y / 1e6
                remaining.discard(name)

    lookup = getattr(board, 'FindFootprintByReference', None)
    if callable(lookup):
        for label in dict.fromkeys(labels):
            reference, separator, _number = label.rpartition('.')
            if not separator:
                continue
            footprint = lookup(reference)
            if footprint is not None:
                inspect(footprint, {label})
    if remaining:
        for footprint in board.GetFootprints():
            prefix = footprint.GetReference() + '.'
            names = {label for label in remaining if label.startswith(prefix)}
            if names:
                inspect(footprint, names)
            if not remaining:
                break
    return [points[label] for label in labels if label in points]


class QuickSIPanel(wx.Panel):
    def __init__(self,parent,board,preview_class,saved_board=False,*,native_editor=False):
        super().__init__(parent);self.board=board;self.saved_board=saved_board;self.report=None;self.path=None
        self.native_editor = native_editor
        self._native_reviewed = None
        self._closed=False;self._busy=False;self._generation=0;self._job_serial=0;self._cancel=threading.Event();self._result_fingerprints=None
        self._navigation_busy=False;self._navigation_serial=0
        self._source_dirty=False;self._reloading=False;self._selection_index=None
        self._source_fingerprints=None;self.study_cases=[];self.study_report=None;self.crosstalk_pairs=[]
        self._circuit_generation=0;self._circuit_busy=False
        self._analysis_board=None
        self._live_watch=None
        self._live_electrical=None
        self._live_scope=None
        self._live_result_stamp=None
        self._channel=None
        if saved_board:
            from .service import source_fingerprints
            self._source_fingerprints=source_fingerprints(board.GetFileName())
        self.Bind(wx.EVT_WINDOW_DESTROY,self._destroyed)
        root=wx.BoxSizer(wx.VERTICAL)
        self.workspace_splitter=wx.SplitterWindow(self,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.workspace_splitter.SetMinimumPaneSize(self.FromDIP(250))
        self.workspace_splitter.SetSashGravity(0.)
        left=wx.ScrolledWindow(self.workspace_splitter,size=(340,-1));self.inputs=left;left.SetScrollRate(0,12);form=wx.BoxSizer(wx.VERTICAL)
        self.fields={}
        def row(name,label,value='',choices=None,parent=left,sizer=form):
            sizer.Add(wx.StaticText(parent,label=label),0,wx.TOP,7)
            control=ReadableComboBox(parent,choices=choices,value=value,style=wx.CB_READONLY) if choices is not None else wx.TextCtrl(parent,value=value)
            control.SetMinSize((1,-1))
            sizer.Add(control,0,wx.EXPAND|wx.TOP,3);self.fields[name]=control
            return control
        with read_snapshot(board):
            self.engine=TraceMeasurementEngine(board)
            return_terminals=_board_terminals(board)
            selected_ids={str(pad.m_Uuid.AsString()) for fp in board.GetFootprints() for pad in fp.Pads() if pad.IsSelected()}
            selected=[(row['net'],row['label']) for row in return_terminals if row['id'] in selected_ids]
            nets=sorted({terminal['net'] for terminal in return_terminals},key=self.engine._natural_key)
        self.setup_button=wx.Button(left,label='Set up path and response…')
        self.setup_button.SetToolTip('Review source/receiver, same-part pads, line assumptions and board RLC eye inputs together. No board changes.')
        self.setup_button.Bind(wx.EVT_BUTTON,self.setup_path);form.Add(self.setup_button,0,wx.EXPAND|wx.TOP,5)
        row('net','Net',choices=nets);self._net_names=nets
        self.net_search=wx.SearchCtrl(left);self.net_search.SetHint('Find net · DATA[0..7], *, ~ fuzzy');form.Add(self.net_search,0,wx.EXPAND|wx.TOP,5);self.net_search.Bind(wx.EVT_TEXT,self.filter_nets)
        pick=wx.Button(left,label='Select net on board');form.Add(pick,0,wx.EXPAND|wx.TOP,5);pick.Bind(wx.EVT_BUTTON,self.select_board_net)
        row('start','Source pad',choices=[]);row('end','Receiver pad',choices=[])
        with read_snapshot(board):
            layers=self.engine.available_layers()
        self._setup_terminals=return_terminals
        self._setup_pads=_terminal_lists(return_terminals,self.engine._natural_key)
        from .return_setup_ui import ReturnSetupPanel
        self.return_setup=ReturnSetupPanel(left,nets,return_terminals,layers,
            lambda:self.changed(None),lambda:(left.FitInside(),self.Layout()))
        self.return_nets=self.return_setup.nets;self.return_source=self.return_setup.source;self.return_sink=self.return_setup.sink
        self.fields['reference']=self.return_setup.reference
        form.Add(self.return_setup,0,wx.EXPAND|wx.TOP,5)

        ibis_pane=wx.CollapsiblePane(left,label='IBIS models for KiCad circuit export',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        from .ibis_ui import IbisPane
        self.ibis=IbisPane(ibis_pane.GetPane(),self._circuit_inputs_changed)
        ibis_layout=wx.BoxSizer(wx.VERTICAL);ibis_layout.Add(self.ibis,1,wx.EXPAND)
        ibis_pane.GetPane().SetSizer(ibis_layout);form.Add(ibis_pane,0,wx.EXPAND|wx.TOP,10)
        ibis_pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.FitInside(),self.Layout()))
        row('rise_ns','Driver rise time (ns)','1');row('source_ohm','Driver resistance (ohm)','20')
        pane=wx.CollapsiblePane(left,style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE,label='Line and load assumptions');details=wx.BoxSizer(wx.VERTICAL);host=pane.GetPane()
        for name,label,value in [('frequency_mhz','Frequency (MHz)','100'),('load_ohm','Load resistance (ohm; blank = open)',''),('z0_ohm','Assumed uniform Z0 (ohm; blank = geometry)',''),('epsilon_eff','Assumed effective Er (blank = stackup)','')]:row(name,label,value,parent=host,sizer=details)
        host.SetSizer(details);form.Add(pane,0,wx.EXPAND|wx.TOP,10);pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.FitInside(),self.Layout()))
        from wayricad_runtime.readable_choice import SearchableCheckListBox
        from wayricad_runtime.searchable_selection import searchable_row
        study_pane=wx.CollapsiblePane(left,label='Multi-net study',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        study_host=study_pane.GetPane();study_form=wx.BoxSizer(wx.VERTICAL)
        study_note=wx.StaticText(study_host,label='Choose nets, edit source/receiver assignments, then optionally configure directed local crosstalk pairs.');study_note.Wrap(295)
        study_form.Add(study_note,0,wx.EXPAND|wx.BOTTOM,5)
        self.study_nets=SearchableCheckListBox(study_host,choices=nets,size=(-1,130));study_form.Add(searchable_row(self.study_nets),0,wx.EXPAND)
        self.study_add=wx.Button(study_host,label='Add checked nets to study')
        self.study_edit=wx.Button(study_host,label='Edit study cases…')
        self.study_returns=wx.Button(study_host,label='Use this return setup for study cases')
        self.study_returns.SetToolTip('Apply selected return nets to every case. Optional per-case return pins are cleared so unrelated endpoint assumptions are not copied.')
        self.crosstalk_edit=wx.Button(study_host,label='Configure crosstalk pairs (optional)…')
        self.crosstalk_results=wx.Button(study_host,label='Review crosstalk results…');self.crosstalk_results.Disable()
        self.study_run=wx.Button(study_host,label='Run multi-net study')
        for control,handler in [(self.study_add,self._add_study_cases),(self.study_returns,self._apply_study_returns),(self.study_edit,self._edit_study_cases),(self.crosstalk_edit,self._edit_crosstalk),(self.study_run,self.run_study),(self.crosstalk_results,self._show_crosstalk)]:
            control.Bind(wx.EVT_BUTTON,handler);study_form.Add(control,0,wx.EXPAND|wx.TOP,5)
        study_host.SetSizer(study_form);form.Add(study_pane,0,wx.EXPAND|wx.TOP,10)
        study_pane.Show(not self.native_editor)
        study_pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.Layout(),left.FitInside(),self.Layout()))

        eye_pane=wx.CollapsiblePane(left,style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE,label='Board RLC eye (optional)');eye_form=wx.BoxSizer(wx.VERTICAL);eye_host=eye_pane.GetPane()
        self.eye_enabled=wx.CheckBox(eye_host,label='Simulate board RLC eye and step response')
        eye_form.Add(self.eye_enabled,0,wx.TOP,6)
        row('eye_bitrate_mbps','Bit rate (Mbps)','1000',parent=eye_host,sizer=eye_form)
        row('eye_swing_v','Source open-circuit swing (V)','1',parent=eye_host,sizer=eye_form)
        row('eye_load_pf','Receiver capacitance (pF; blank = 0)','',parent=eye_host,sizer=eye_form)
        self.fields['eye_bitrate_mbps'].SetToolTip('Actual NRZ data rate in Mbps. This is separate from the route evaluation frequency; it is not inferred from a protocol name.')
        self.fields['eye_load_pf'].SetToolTip('Explicit receiver input capacitance in pF. Blank means 0 pF; loading an IBIS model does not populate this separate linear channel input.')
        row('eye_via_l_nh','Reviewed loop L per via (nH)','',parent=eye_host,sizer=eye_form)
        row('eye_via_c_pf','Reviewed shunt C per via (pF)','',parent=eye_host,sizer=eye_form)
        self.fields['eye_via_l_nh'].SetToolTip('Required for routes with vias. Enter complete return-loop inductance, not isolated barrel partial inductance. The same reviewed equivalent is used for every traversed via.')
        self.fields['eye_via_c_pf'].SetToolTip('Required for routes with vias. Total shunt capacitance of the reviewed per-via pi model. Blank never means extracted zero.')
        eye_host.SetSizer(eye_form);form.Add(eye_pane,0,wx.EXPAND|wx.TOP,10)
        eye_pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.FitInside(),self.Layout()))
        self.eye_enabled.Bind(wx.EVT_CHECKBOX,self.changed)
        note=wx.StaticText(left,label='Board eye uses extracted section R/L/C, ideal reference and linear endpoints. Enter receiver C and reviewed via equivalents where needed. Skin/dielectric loss, IBIS, coupling and protocol signoff are not included.');note.Wrap(300);form.Add(note,0,wx.EXPAND|wx.TOP,10)
        self.run_button=wx.Button(left,label='Screen selected path');self.run_button.Bind(wx.EVT_BUTTON,self.run);form.Add(self.run_button,0,wx.EXPAND|wx.TOP,12)
        self.cancel_button=wx.Button(left,label='Cancel analysis');self.cancel_button.Disable();self.cancel_button.Bind(wx.EVT_BUTTON,self.cancel_run);form.Add(self.cancel_button,0,wx.EXPAND|wx.TOP,5)
        self.export=wx.Button(left,label='Save results / Pocket KiVi…');self.export.SetToolTip('Save the report, complete numerical JSON and a portable Pocket KiVi copy for verified saved-board results.');self.export.Disable();self.export.Bind(wx.EVT_BUTTON,self.export_report);form.Add(self.export,0,wx.EXPAND|wx.TOP,6)
        from wayricad_runtime.project_results_ui import add_project_results
        self.project_results=add_project_results(self,left,form,'quick-si',board.GetFileName(),
            lambda:[('SI route / eye',self.report if self._analysis_board is None else None),('Multi-net SI study',self.study_report)],
            certify=bool(saved_board),status=lambda text:self.status.SetLabel(text),module_file=__file__)
        from wayricad_runtime.project_setup_ui import add_project_setup
        from . import setup_state
        self.project_setup=add_project_setup(self,left,form,'quick-si',board.GetFileName(),
            lambda:setup_state.capture(self),lambda state:setup_state.restore(self,state),
            validate=lambda state:setup_state.validate(self,state),
            status=lambda text:self.status.SetLabel(text))
        self.blender=wx.Button(left,label='Blender…');self.blender.Disable();self.blender.Bind(wx.EVT_BUTTON,self.export_blender)
        self.blender.SetToolTip('Export current route evidence for Blender; no traveling-wave simulation is inferred.')
        form.Add(self.blender,0,wx.EXPAND|wx.TOP,6)
        self.export_circuit_button=wx.Button(left,label='Export KiCad circuit…');self.export_circuit_button.Disable()
        self.export_circuit_button.Bind(wx.EVT_BUTTON,lambda event:self._start_circuit_export(False));form.Add(self.export_circuit_button,0,wx.EXPAND|wx.TOP,6)
        self.run_ibis_button=wx.Button(left,label='Run IBIS transient…')
        self.run_ibis_button.Disable()
        self.run_ibis_button.Bind(wx.EVT_BUTTON,lambda event:self._start_circuit_export(False, run_native=True))
        form.Add(self.run_ibis_button,0,wx.EXPAND|wx.TOP,6)
        self.copy_circuit_button=wx.Button(left,label='Copy circuit…');self.copy_circuit_button.Disable()
        self.copy_circuit_button.SetToolTip('Create a model bundle, then copy KiCad schematic clipboard text.')
        self.copy_circuit_button.Bind(wx.EVT_BUTTON,lambda event:self._start_circuit_export(True));form.Add(self.copy_circuit_button,0,wx.EXPAND|wx.TOP,6)
        self.select_route_button=wx.Button(left,label='Select route in PCB');self.select_route_button.Disable()
        self.select_returns_button=wx.Button(left,label='Select return nets in PCB');self.select_returns_button.Disable()
        self.read_selection_button=wx.Button(left,label='Use PCB selection')
        for control,handler in [(self.select_route_button,self.select_route_in_pcb),(self.select_returns_button,self.select_returns_in_pcb),(self.read_selection_button,self.use_pcb_selection)]:
            control.Bind(wx.EVT_BUTTON,handler);form.Add(control,0,wx.EXPAND|wx.TOP,5)
        from .help_utils import open_help
        help_button=wx.Button(left,wx.ID_HELP,label='Help: Quick SI workflow')
        help_button.Bind(wx.EVT_BUTTON,lambda event:open_help(self));form.Add(help_button,0,wx.EXPAND|wx.TOP,8)
        thermal_study=wx.Button(left,label='3D conductor / thermal study')
        def open_thermal_study(event):
            from wayricad_runtime.thermoelectric_ui import open_study
            open_study(self)
        thermal_study.Bind(wx.EVT_BUTTON,open_thermal_study);form.Add(thermal_study,0,wx.EXPAND|wx.TOP,5)
        thermal_study.Show(not self.native_editor)
        left.SetSizer(form)
        self.results_splitter=wx.SplitterWindow(self.workspace_splitter,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.results_splitter.SetMinimumPaneSize(self.FromDIP(120));self.results_splitter.SetSashGravity(.7)
        view_host=wx.Panel(self.results_splitter);right=wx.BoxSizer(wx.VERTICAL);self.views=wx.Notebook(view_host)
        route=wx.Panel(self.views);route_sizer=wx.BoxSizer(wx.VERTICAL);self.preview=preview_class(route);self.preview.on_pick=self._pick_route_item
        self.preview.refit_on_resize=True;route_sizer.Add(self.preview,1,wx.EXPAND)
        from .preview_kit import add_zoom_toolbar
        add_zoom_toolbar(route,self.preview,route_sizer);route.SetSizer(route_sizer);self.views.AddPage(route,'Route')
        from .eye_ui import EyePanel
        self.eye_preview=EyePanel(self.views);self.views.AddPage(self.eye_preview,'Eye / step');right.Add(self.views,2,wx.EXPAND)
        self.study_choice=ReadableComboBox(view_host,choices=[],style=wx.CB_READONLY)
        self.study_choice.SetToolTip('Select one completed study case to inspect its own route, return audit and results.')
        self.study_choice.Hide();self.study_choice.Bind(wx.EVT_COMBOBOX,self._select_study_case)
        right.Add(self.study_choice,0,wx.EXPAND|wx.TOP,5)
        self.status=wx.StaticText(view_host,label='Choose the source and receiver, review the inputs, then screen the path.',style=wx.ST_ELLIPSIZE_END)
        self.status.SetMinSize((1,-1));right.Add(self.status,0,wx.EXPAND|wx.ALL,7)
        self.status.Bind(wx.EVT_ENTER_WINDOW,lambda event:(self.status.SetToolTip(self.status.GetLabel()),event.Skip()))
        self.results=wx.ListCtrl(self.results_splitter,style=wx.LC_REPORT);self.results.InsertColumn(0,'Measure',width=210);self.results.InsertColumn(1,'Result / evidence',width=620)
        self.results.SetMinSize((-1, 175))
        view_host.SetSizer(right)
        from .workspace_ui import Workspace
        self.workspace=Workspace(self,left,form,view_host,root)
        root.Add(self.workspace_splitter,1,wx.EXPAND|wx.ALL,8);self.SetSizer(root)
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self,Path(__file__).with_name('help.html'))
        from wayricad_runtime.layout import bind_navigation
        bind_navigation(self, self.workspace.focus)
        for name,control in self.fields.items():
            control.Bind(wx.EVT_COMBOBOX if isinstance(control,wx.ComboBox) else wx.EVT_TEXT,self.changed)
        self.fields['net'].Bind(wx.EVT_COMBOBOX,self.net_changed)
        counts={}
        for terminal in return_terminals:counts[terminal['net']]=counts.get(terminal['net'],0)+1
        with read_snapshot(board):
            selected_tracks=[track.GetNetname() for track in board.GetTracks() if track.IsSelected() and track.GetNetname()]
        candidate=next((name for name in nets if counts.get(name)==2),next((name for name in nets if counts.get(name,0)>=2),nets[0] if nets else ''))
        self.fields['net'].SetValue(selected[0][0] if selected else selected_tracks[0] if selected_tracks else candidate);self.net_changed(None)
        if selected:self.set_launch_selection({'net':selected[0][0],'pads':[label for net,label in selected if net==selected[0][0]]})
        left.FitInside()
        if self.native_editor:
            from .native_live_ui import NativeLiveWatch
            self._live_watch = NativeLiveWatch(self, self._native_revision, self._live_ready,
                                               self._live_net_changed, self._live_watch_failed,
                                               self._live_net_observed)
        if saved_board:
            if self.workspace.can_navigate:
                from wayricad_runtime.net_watch import NetWatch
                self._live_watch=NetWatch(self,self._read_live_stamp,self._live_ready,
                                          self._live_net_changed,self._live_watch_failed,
                                          interval_ms=450,observed=self._live_net_observed,
                                          sampled=self.workspace.live_feedback.observe_copper,max_poll_duty=.25)
            from wayricad_runtime.editor_refresh import SavedBoardRefresh
            self._source_refresh=SavedBoardRefresh(self,lambda:self.board.GetFileName(),
                self._saved_source_changed,self.reload_saved_pcb,
                lambda:not (self._closed or self._busy or self._circuit_busy or self._navigation_busy or self._reloading))

    def open_channel(self,event=None):
        if not self.saved_board or self._closed:
            return
        if not self._channel:
            from .channel_ui import ChannelFrame
            self._channel=ChannelFrame(self)
        self._channel.Show()
        self._channel.Raise()

    def _saved_source_changed(self):
        self._source_dirty=True
        if self._channel:
            self._channel.invalidate_source()
        self._selection_index=None
        self.workspace.selection_follower.state.reset()
        self.workspace.highlight_pcb_selection(())
        self.changed(None,preserve_watch=True)
        if self._live_watch is not None:self._live_watch.disarm()
        self.run_button.Disable()
        self.workspace.live_state('paused','Refreshing the saved PCB and rules.')
        self.status.SetLabel('Saved PCB or rules changed. Refreshing the board context…')

    def reload_saved_pcb(self,event=None):
        if not self.saved_board or self._closed or self._reloading:
            return
        if self._busy or self._navigation_busy or self._circuit_busy:
            self.status.SetLabel('Wait for the current operation before refreshing.')
            return
        if not self._source_dirty:
            self._saved_source_changed()
        from wayricad_runtime.editor_refresh import source_stamp
        path=str(self.board.GetFileName())
        stamp=source_stamp(path)
        self._reloading=True
        self.status.SetLabel('Refreshing saved PCB and rule settings…')

        def work():
            payload=error=None
            try:
                from .service import source_fingerprints
                from wayricad_runtime.saved_board import assert_current,load_board
                fingerprints=source_fingerprints(path)
                board=load_board(path)
                if board is None:
                    raise ValueError('KiCad could not load the saved PCB.')
                engine=TraceMeasurementEngine(board)
                rows=_board_terminals(board)
                layers=engine.available_layers()
                assert_current(board)
                if source_fingerprints(path)!=fingerprints or source_stamp(path)!=stamp:
                    raise ValueError('The saved inputs changed during refresh.')
                payload=(board,engine,rows,layers,fingerprints)
            except Exception as caught:
                error=caught
            if not self._closed:
                try:wx.CallAfter(self._saved_reload_finished,stamp,payload,error)
                except RuntimeError:pass

        threading.Thread(target=work,daemon=True,name='Quick SI saved-board refresh').start()

    def _saved_reload_finished(self,stamp,payload,error):
        if self._closed:
            return
        self._reloading=False
        from wayricad_runtime.editor_refresh import source_stamp
        if source_stamp(self.board.GetFileName())!=stamp:
            return  # The watcher queues the newer stable revision.
        if error is not None:
            from wayricad_runtime.context import redact_error
            self.status.SetLabel('Refresh failed: '+redact_error(error))
            return
        board,engine,rows,layers,fingerprints=payload
        old_net=self.fields['net'].GetValue()
        old_values={role:self.fields[role].GetValue() for role in ('start','end')}
        pads=_terminal_lists(rows,engine._natural_key)

        def exact_pad_id(terminals, label):
            matches=[row['id'] for row in terminals if row['net']==old_net and row['label']==label]
            return matches[0] if len(matches)==1 else None

        before={role:exact_pad_id(self._setup_terminals,label) for role,label in old_values.items()}
        removed_cases=bool(self.study_cases)
        self.Freeze()
        try:
            self.board,self.engine=board,engine
            self._setup_terminals,self._setup_pads=rows,pads
            self._net_names=sorted(pads,key=engine._natural_key)
            self._selection_index=None
            self._source_fingerprints=fingerprints
            self.study_cases=[];self.crosstalk_pairs=[]
            self.study_nets.Set(self._net_names)
            self.net_search.ChangeValue('')
            self.fields['net'].Set(self._net_names)
            if old_net in pads:self.fields['net'].SetValue(old_net)
            for role,label in old_values.items():
                control=self.fields[role]
                control.Set(pads.get(old_net,[]))
                if before[role] and before[role]==exact_pad_id(rows,label):
                    control.SetValue(label)
                else:
                    control.SetSelection(wx.NOT_FOUND)
            self.return_setup.set_inventory(self._net_names,rows,layers,
                self.fields['net'].GetValue(),self.fields['start'].GetValue(),self.fields['end'].GetValue())
            self._source_dirty=False
            if self._channel:
                self._channel.refresh_source()
            self.workspace.reset_selection_source()
            requirements = ('net',) if self.workspace.live_geometry.GetValue() else ('net', *old_values)
            resume_live = self._live_scope is not None and all(self.fields[role].GetValue() for role in requirements)
            self.changed(None,preserve_watch=resume_live)
            self.run_button.Enable()
            if resume_live:wx.CallAfter(self.run)
            message='Saved PCB refreshed. Review endpoints and run a fresh screen.'
            if removed_cases:message+=' Rebuild reviewed study cases for the new revision.'
            self.status.SetLabel(message)
        finally:
            self.Thaw()

    def setup_path(self,event=None):
        if self._closed or self._source_dirty:return
        from .setup_guide import setup_dialog
        selection=setup_dialog(self,self._setup_pads,self._setup_terminals,
            {key:self.fields[key].GetValue() for key in ('net','start','end')},
            {key:control.GetValue() for key,control in self.fields.items() if key not in ('net','start','end','reference')},
            self.eye_enabled.GetValue(),self.return_setup.selected_nets())
        if selection is None:return
        self.net_search.ChangeValue('');self.fields['net'].Set(self._net_names)
        self.fields['net'].SetValue(selection['net']);self.net_changed(None)
        for key in ('start','end'):self.fields[key].SetValue(selection[key])
        for key,value in selection['values'].items():self.fields[key].ChangeValue(value)
        self.eye_enabled.SetValue(selection['eye_enabled']);self.changed(None)
        self.status.SetLabel('Setup applied. Review return/IBIS inputs as needed, then screen the path.')
        if selection['run']:self.run()

    def _review_return_nets(self):
        if self.study_report and self.study_choice.GetSelection()!=wx.NOT_FOUND:
            return self.study_report['cases'][self.study_choice.GetSelection()].get('inputs',{}).get('return_nets',[])
        return [self.return_nets.GetString(i) for i in self.return_nets.GetCheckedItems()]

    def _add_study_cases(self,event=None):
        try:
            values=self._inputs()
            selected=[self.study_nets.GetString(i) for i in self.study_nets.GetCheckedItems()]
            if not selected:raise ValueError('Check at least one study net first.')
            existing={case['net'] for case in self.study_cases}
            selected=[net for net in selected if net not in existing]
            if len(self.study_cases)+len(selected)>64:raise ValueError('Use at most 64 cases per study.')
            for net in selected:
                current=net==self.fields['net'].GetValue()
                self.study_cases.append({'id':'case-'+str(len(self.study_cases)+1),'net':net,
                    'start':self.fields['start'].GetValue() if current else '',
                    'end':self.fields['end'].GetValue() if current else '',
                    'reference':self.fields['reference'].GetValue() or 'Auto','inputs':dict(values)})
            self.changed(None);self.study_edit.SetLabel('Edit study cases ('+str(len(self.study_cases))+')…')
            self.status.SetLabel('Study prepared. Edit all source/receiver pads; no direction is inferred for newly added nets.')
        except Exception as error:self.status.SetLabel(str(error))

    def _apply_study_returns(self,event=None):
        if not self.study_cases:
            self.status.SetLabel('Add the selected study nets first, then apply their return setup.');return
        try:
            from .return_case_setup import apply_return_nets
            self.study_cases=apply_return_nets(self.study_cases,self.return_setup.selected_nets())
            self.changed(None)
            self.status.SetLabel('Return settings applied to '+str(len(self.study_cases))+
                ' cases. Optional return pins cleared; edit only cases that need a different return.')
        except ValueError as error:self.status.SetLabel(str(error))

    def _edit_study_cases(self,event=None):
        if not self.study_cases:self._add_study_cases()
        if not self.study_cases:return
        import copy
        import wx.grid as gridlib
        from wayricad_runtime.layout import install_accessibility
        dialog=wx.Dialog(self,title='Quick SI · Explicit independent route cases',size=(1080,670),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        layout=wx.BoxSizer(wx.VERTICAL)
        note=wx.StaticText(dialog,label='Each row is independent. Start/end use Reference.Pad (inspect the net in the single-route form). Return nets are comma-separated; return pads belong to those nets. Blank source/receiver remains an explicit case error. Delete checked rows to remove cases.')
        note.Wrap(980);layout.Add(note,0,wx.EXPAND|wx.ALL,10)
        grid=gridlib.Grid(dialog);columns=['Remove','Case','Net','Source pad','Receiver pad','Reference','Rise ns','Frequency MHz','Driver Ω','Load Ω','Assumed Z0 Ω','Assumed Er','Return nets','Source return','Receiver return']
        grid.CreateGrid(len(self.study_cases),len(columns))
        for col,name in enumerate(columns):grid.SetColLabelValue(col,name);grid.SetColSize(col,140 if col not in (0,6,8,9,11) else 95)
        for row,case in enumerate(self.study_cases):
            inputs=case.get('inputs',{});roles=inputs.get('return_terminal_roles',{})
            values=['',case['id'],case['net'],case.get('start',''),case.get('end',''),case.get('reference','Auto'),
                    inputs.get('rise_ns',1),inputs.get('frequency_mhz',100),inputs.get('source_ohm',20),inputs.get('load_ohm'),inputs.get('z0_ohm'),inputs.get('epsilon_eff'),
                    ', '.join(inputs.get('return_nets',[])),roles.get('source',''),roles.get('load','')]
            for col,value in enumerate(values):grid.SetCellValue(row,col,'' if value is None else str(value))
            grid.SetCellEditor(row,0,gridlib.GridCellBoolEditor());grid.SetCellRenderer(row,0,gridlib.GridCellBoolRenderer())
        layout.Add(grid,1,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        layout.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALIGN_RIGHT|wx.ALL,10);dialog.SetSizer(layout)
        install_accessibility(dialog)
        try:
            if dialog.ShowModal()!=wx.ID_OK:return
            grid.SaveEditControlValue();cases=[]
            for row,original in enumerate(self.study_cases):
                cell=lambda col:grid.GetCellValue(row,col).strip()
                if cell(0)=='1':continue
                case=copy.deepcopy(original);case.update(id=cell(1),net=cell(2),start=cell(3),end=cell(4),reference=cell(5) or 'Auto')
                inputs=case['inputs']
                for col,key in [(6,'rise_ns'),(7,'frequency_mhz'),(8,'source_ohm'),(9,'load_ohm'),(10,'z0_ohm'),(11,'epsilon_eff')]:inputs[key]=float(cell(col)) if cell(col) else None
                returns=[value.strip() for value in cell(12).split(',') if value.strip()]
                for key in ('return_nets','return_terminal_roles','return_terminal_ids'):inputs.pop(key,None)
                if returns or cell(13) or cell(14):
                    roles={key:value for key,value in [('source',cell(13)),('load',cell(14))] if value}
                    inputs.update(return_nets=returns,return_terminal_roles=roles,return_terminal_ids=list(roles.values()))
                cases.append(case)
            if cases:
                from .study import cases_from_config
                cases_from_config({'cases':cases})
            self.study_cases=cases;self.changed(None);self.study_edit.SetLabel('Edit study cases ('+str(len(cases))+')…')
        except Exception as error:self.status.SetLabel('Study edit not applied: '+str(error))
        finally:dialog.Destroy()

    def _edit_crosstalk(self,event=None):
        if self.native_editor:
            return
        import copy
        import wx.grid as gridlib
        from .crosstalk import checked_pairs
        if len(self.study_cases)<2:
            self.status.SetLabel('Add and assign at least two route cases before choosing a directed crosstalk pair.');return
        dialog=wx.Dialog(self,title='Local crosstalk · Explicit aggressor and victim',size=(1090,560),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        layout=wx.BoxSizer(wx.VERTICAL)
        note=wx.StaticText(dialog,label='Local equal-width parallel sections only. saved-stripline checks the actual stackup and two filled bounding planes (Height/Er unused). homogeneous-plane is a what-if model requiring one plane, center-to-plane Height and Er. Four section ports match sqrt(Zeven × Zodd); route driver/load settings do not apply. Swing is open-circuit; rise is 10–90%.')
        note.Wrap(1020);layout.Add(note,0,wx.EXPAND|wx.ALL,10)
        columns=['Remove','Pair ID','Aggressor case','Victim case','Rise ns','Swing V','Model','Plane 1','Plane 2','Height mm','Er']
        grid=gridlib.Grid(dialog);grid.CreateGrid(max(1,len(self.crosstalk_pairs)),len(columns))
        for i,name in enumerate(columns):grid.SetColLabelValue(i,name);grid.SetColSize(i,125 if i in (1,2,3,6) else 95)
        ids=[case['id'] for case in self.study_cases]
        layers=[str(self.board.GetLayerName(layer)) for layer in self.board.GetEnabledLayers().CuStack()]
        def fill(row,pair):
            ref=pair.get('reference',{})
            values=['',pair.get('id','coupling-'+str(row+1)),pair.get('aggressor',''),pair.get('victim',''),pair.get('rise_ns',1),pair.get('swing_v',1),ref.get('model','saved-stripline'),ref.get('layer',''),ref.get('upper_layer',''),ref.get('height_mm',''),ref.get('epsilon_r','')]
            for col,value in enumerate(values):grid.SetCellValue(row,col,str(value))
            grid.SetCellEditor(row,0,gridlib.GridCellBoolEditor());grid.SetCellRenderer(row,0,gridlib.GridCellBoolRenderer())
            for col in (2,3):grid.SetCellEditor(row,col,gridlib.GridCellChoiceEditor(ids))
            grid.SetCellEditor(row,6,gridlib.GridCellChoiceEditor(['saved-stripline','homogeneous-plane']))
            for col in (7,8):grid.SetCellEditor(row,col,gridlib.GridCellChoiceEditor(layers))
        for row,pair in enumerate(self.crosstalk_pairs or [{}]):fill(row,pair)
        layout.Add(grid,1,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        add=wx.Button(dialog,label='Add directed pair')
        def add_row(event):
            if grid.GetNumberRows()<64:grid.AppendRows(1);fill(grid.GetNumberRows()-1,{})
        add.Bind(wx.EVT_BUTTON,add_row);layout.Add(add,0,wx.ALL,10)
        layout.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALIGN_RIGHT|wx.ALL,10);dialog.SetSizer(layout)
        try:
            if dialog.ShowModal()!=wx.ID_OK:return
            grid.SaveEditControlValue();pairs=[]
            for row in range(grid.GetNumberRows()):
                cell=lambda col:grid.GetCellValue(row,col).strip()
                if cell(0)=='1':continue
                ref={'model':cell(6),'layer':cell(7)}
                if cell(6)=='saved-stripline':ref['upper_layer']=cell(8)
                else:ref.update(height_mm=float(cell(9)),epsilon_r=float(cell(10)))
                pairs.append({'id':cell(1),'aggressor':cell(2),'victim':cell(3),'rise_ns':float(cell(4)),'swing_v':float(cell(5)),'reference':ref})
            self.crosstalk_pairs=checked_pairs({'crosstalk':pairs},self.study_cases)
            self.changed(None);self.crosstalk_edit.SetLabel('Configure crosstalk pairs ('+str(len(pairs))+')…')
            self.status.SetLabel('Directed local coupling inputs saved. Run the multi-net study to refresh all evidence.')
        except Exception as error:self.status.SetLabel('Crosstalk inputs not applied: '+str(error))
        finally:dialog.Destroy()

    def _show_crosstalk(self,event=None):
        if not self.study_report:return
        lines=['LOCAL COUPLED-SECTION SCREENING','Section peaks are not summed or cascaded into whole-route terminal waveforms.','']
        for pair in self.study_report.get('crosstalk',[]):
            lines.extend([pair['id']+' · '+pair['aggressor']+' → '+pair['victim']+' · '+pair['status'],
                          'Reference: '+str(pair['reference']),*pair['limitations']])
            for section in pair['sections']:
                peak=(f"< {section['next_numerical_resolution_v']*1000:.3g} mV numerical floor" if section['coupling_numerical_status']=='BELOW_NUMERICAL_FLOOR' else f"{section['next_peak_v']*1000:.4g} mV")
                lines.append(f"{section['layer']} · overlap {section['length_mm']:.6g} mm · gap {section['gap_mm']:.6g} mm · {section['direction']} direction · NEXT {peak} at victim {section['near_victim_role']} · FEXT 0 (ideal homogeneous model only) · delay {section['delay_ns']:.6g} ns · coupling refinement Δk={section['coupling_refinement_absolute']:.3g}")
            for role,coverage in pair.get('coverage',{}).items():
                lines.append(f"{role}: {coverage['supported_overlap_mm']:.6g} mm supported overlap / {coverage['route_length_mm']:.6g} mm route; {coverage['unmodeled_length_mm']:.6g} mm unmodeled.")
            lines.extend('Unresolved: '+entry['reason'] for entry in pair['unresolved'])
            lines.append('')
        dialog=wx.Dialog(self,title='Crosstalk results · Local assumptions and coverage',size=(1000,650),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        layout=wx.BoxSizer(wx.VERTICAL);text=wx.TextCtrl(dialog,value='\n'.join(lines),style=wx.TE_MULTILINE|wx.TE_READONLY|wx.HSCROLL)
        layout.Add(text,1,wx.EXPAND|wx.ALL,10);layout.Add(dialog.CreateButtonSizer(wx.OK),0,wx.ALIGN_RIGHT|wx.ALL,10);dialog.SetSizer(layout)
        dialog.ShowModal();dialog.Destroy()

    def run_study(self,event=None):
        if self.native_editor:
            self.status.SetLabel('Open standard Quick SI for multi-net studies.')
            return
        if self._busy or self._closed or self._circuit_busy or self._source_dirty:return
        self.changed(None)
        try:
            import copy
            from .study import cases_from_config,run_study
            config={'cases':copy.deepcopy(self.study_cases),'crosstalk':copy.deepcopy(self.crosstalk_pairs)};cases_from_config(config)
            if not self.saved_board:
                with wx.BusyCursor(),read_snapshot(self.board):report=run_study(self.board,config)
                self._show_study(report);return
            from .service import source_fingerprints,run_job
            fingerprints=source_fingerprints(self.board.GetFileName())
            from wayricad_runtime.saved_board import assert_current
            assert_current(self.board)
            if fingerprints!=self._source_fingerprints:raise ValueError('Saved PCB or rules changed. Wait for the saved PCB to refresh before running.')
            request={'mode':'study','board_path':self.board.GetFileName(),'source_fingerprints':fingerprints,'study':config}
            self._cancel=threading.Event();cancel=self._cancel;generation=self._generation;self._job_serial+=1;serial=self._job_serial
            self._busy=True;self.run_button.Disable();self.cancel_button.Enable();self._update_circuit_buttons();self.status.SetLabel('Screening routes, explicit returns and requested local coupling in one saved snapshot…')
            def work():
                payload=error=None
                try:payload=run_job(request,cancelled=cancel.is_set)
                except Exception as caught:error=caught
                if not self._closed:
                    try:wx.CallAfter(self._study_finished,serial,generation,request,payload,error)
                    except RuntimeError:pass
            self._worker_thread=threading.Thread(target=work,daemon=True,name='Quick SI study worker');self._worker_thread.start()
        except Exception as error:
            self._busy=False;self.run_button.Enable();self.cancel_button.Disable();self.status.SetLabel(str(error))

    def _study_finished(self,serial,generation,request,payload,error):
        if self._closed or serial!=self._job_serial:return
        self._busy=False;self.run_button.Enable();self.cancel_button.Disable()
        if generation!=self._generation:self.status.SetLabel('Study cancelled or inputs changed; rerun the study.');return
        if error is not None:self.status.SetLabel(str(error));return
        try:
            from .service import require_source
            require_source(request)
            from wayricad_runtime.saved_board import assert_current
            assert_current(self.board)
            if payload.get('source_fingerprints')!=request['source_fingerprints']:raise ValueError('Study result source does not match this request.')
            self._show_study(payload['study']);self._result_fingerprints=payload['source_fingerprints']
        except Exception as caught:self.changed(None);self.status.SetLabel(str(caught))

    def _show_study(self,report):
        self.study_report=report
        self.crosstalk_results.Enable(bool(report.get('crosstalk')))
        from .study_review import labels
        self.study_choice.Set(labels(report['cases']))
        self.study_choice.SetSelection(0);self.study_choice.Show();self.GetSizer().Layout()
        self._select_study_case();self.export.Enable()

    def _select_study_case(self,event=None):
        if not self.study_report or self.study_choice.GetSelection()==wx.NOT_FOUND:return
        self._circuit_generation+=1
        case=self.study_report['cases'][self.study_choice.GetSelection()]
        self.ibis.set_context(case.get('net',''),case.get('start',''),case.get('end',''))
        self.results.DeleteAllItems();self.report=None;self.path=None;self.eye_preview.show_result(None)
        self.views.SetPageText(1,'Eye / step');self.views.SetSelection(0)
        self.preview.show_result(SimpleNamespace(primary=None,mate=None))
        if 'report' in case:
            from .service import restore_path
            with read_snapshot(self.board):self._show_report(case['report'],restore_path(case,self.board),case.get('inputs',{}))
        else:
            row=self.results.InsertItem(0,case['id']+' · ERROR');self.results.SetItem(row,1,case.get('error','Unresolved case'))
            self.status.SetLabel('Case failed; other case results are retained. '+case.get('error',''));self._navigation_buttons()
            self.status.SetToolTip(self.status.GetLabel())
        self.export.Enable()
        self._update_circuit_buttons()
        if hasattr(self,'workspace'):self.workspace.refresh_summary()

    def return_nets_changed(self,event=None):
        self.return_setup._nets_changed(event)

    def select_board_net(self,event=None):
        import pcbnew
        from wayricad_runtime.preview import GeometryPreview
        board = self.board
        if self.native_editor:
            from .native_live_ui import current_board
            try:
                board = current_board(board)
            except ValueError as error:
                self.status.SetLabel(str(error))
                return
        dialog=wx.Dialog(self,title='Select a net on the PCB',size=(850,620),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        layout=wx.BoxSizer(wx.VERTICAL);view=GeometryPreview(dialog);layout.Add(view,1,wx.EXPAND|wx.ALL,8)
        layout.Add(wx.StaticText(dialog,label='Click a pad, via or track to choose its net. Drag to pan; wheel to zoom.'),0,wx.ALL,8)
        layout.Add(dialog.CreateButtonSizer(wx.CANCEL),0,wx.ALIGN_RIGHT|wx.ALL,8);dialog.SetSizer(layout)
        view.set_board(board,pcbnew)
        def selected(net,xy):
            self.net_search.ChangeValue('');self.fields['net'].Set(self._net_names)
            self.fields['net'].SetValue(net);self.net_changed(None)
            dialog.EndModal(wx.ID_OK)
        view.on_net_select=selected
        dialog.ShowModal();dialog.Destroy()

    def filter_nets(self,event=None):
        from wayricad_runtime.net_filter import filter_combo
        current=self.fields['net'].GetValue()
        filter_combo(self.fields['net'],self._net_names,self.net_search.GetValue())
        if self.fields['net'].GetValue()!=current:self.net_changed(None)

    def changed(self,event,*,preserve_watch=False,retain_route=False):
        if not preserve_watch:
            self._live_scope=None
            self._live_electrical=None
            self._native_reviewed=None
            if self._live_watch is not None:self._live_watch.disarm()
        self._generation+=1;self._cancel.set();self._result_fingerprints=None
        self._circuit_generation+=1
        self.study_report=None
        if hasattr(self,'crosstalk_results'):self.crosstalk_results.Disable()
        if hasattr(self,'study_choice'):self.study_choice.Clear();self.study_choice.Hide()
        self.report=None;self.path=None;self._live_result_stamp=None;self.export.Disable();self.results.DeleteAllItems()
        if not retain_route:
            self.preview.show_result(SimpleNamespace(primary=None,mate=None))
            self._analysis_board=None
        self.eye_preview.show_result(None)
        self.views.SetPageText(1,'Eye / step');self.views.SetSelection(0)
        self._update_circuit_buttons()
        if hasattr(self,'ibis'):
            self.ibis.set_context(self.fields['net'].GetValue(),self.fields['start'].GetValue(),self.fields['end'].GetValue())
        if hasattr(self,'return_setup'):
            self.return_setup.set_context(self.fields['net'].GetValue(),self.fields['start'].GetValue(),self.fields['end'].GetValue())
        self.status.SetLabel('Inputs changed; run a fresh screen before exporting.')
        self.status.SetToolTip(self.status.GetLabel())
        if hasattr(self,'workspace'):
            if not retain_route:
                self.workspace.live_state('idle',clear=True)
            self.workspace.refresh_summary()
        self._navigation_buttons()
        if event:event.Skip()

    def net_changed(self,event):
        if self.native_editor:
            from .native_live_ui import current_board
            try:
                current_board(self.board)
            except ValueError as error:
                self.status.SetLabel(str(error))
                return
        if self.saved_board:pads=self._setup_pads.get(self.fields['net'].GetValue(),[])
        else:
            with read_snapshot(self.board):pads=self.engine.pads_for_net(self.fields['net'].GetValue())
        for name in ('start','end'):self.fields[name].Clear();self.fields[name].AppendItems(pads)
        if pads:self.fields['start'].SetValue(pads[0]);self.fields['end'].SetValue(pads[-1])
        self.changed(None)

    def set_launch_selection(self,selection):
        net=selection.get('net','')
        with read_snapshot(self.board):names=self.engine.net_names()
        if net not in names:return
        self.fields['net'].SetValue(net);self.net_changed(None)
        with read_snapshot(self.board):pads=self.engine.pads_for_net(net)
        selected=[label for label in selection.get('pads',[]) if label in pads]
        if selected:self.fields['start'].SetValue(selected[0])
        if len(selected)>1:self.fields['end'].SetValue(selected[-1])
        elif selected and self.fields['end'].GetValue()==selected[0]:self.fields['end'].SetValue(next((p for p in pads if p!=selected[0]),selected[0]))

    def _navigation_buttons(self):
        ready=not self._closed and not self._navigation_busy and not self._source_dirty
        ready=ready and (not hasattr(self,'workspace') or self.workspace.can_navigate)
        live_current=self._analysis_board is None or self.workspace.live_feedback.is_current
        self.select_route_button.Enable(ready and live_current and self.path is not None and self.report is not None)
        self.select_returns_button.Enable(ready and bool(self._review_return_nets()))
        self.read_selection_button.Enable(ready)
        if hasattr(self,'workspace'):
            self.workspace.use_selection.Enable(ready and self.workspace.can_navigate)

    def _navigation_context(self):
        path=str(self.board.GetFileName())
        if not path:raise ValueError('Save the originating PCB before using cross-selection.')
        if self._source_dirty:raise ValueError('Wait for the saved PCB to refresh before using cross-selection.')
        expected=None
        if self.saved_board:
            from .service import source_fingerprints
            current=source_fingerprints(path)
            if current!=self._source_fingerprints:
                self.changed(None);raise ValueError('Saved sources changed. Wait for Quick SI to refresh before cross-selection.')
            expected=current[str(Path(path).resolve())]
        return path,expected

    def _navigate(self,action,identifiers=(),nets=(),*,feedback=None,on_read=None,live_expected=None):
        if self._closed or self._navigation_busy:return
        feedback=feedback or self.status.SetLabel
        if getattr(self, 'native_editor', False):
            self._native_navigate(action, identifiers, nets, feedback, on_read, live_expected)
            return
        try:path,expected=self._navigation_context()
        except Exception as error:feedback(str(error));return
        # Everything captured here is plain data; only IPC runs in this thread.
        identifiers=tuple(str(value) for value in identifiers);nets=tuple(str(value) for value in nets)
        origin=self.workspace.origin if hasattr(self,'workspace') else None
        self._navigation_busy=True;self._navigation_serial+=1;serial=self._navigation_serial;generation=self._generation
        self._navigation_buttons();feedback('Reading PCB selection…' if action.startswith('read') else 'Selecting reviewed items in the originating PCB Editor…')
        def work():
            payload=error=None
            try:
                from wayricad_runtime.analysis_selection import select_origin,selected_origin_ids
                if live_expected is not None:
                    from wayricad_runtime.live_pcb import route_stamp
                    watched, reviewed_stamp=live_expected
                    if not reviewed_stamp or route_stamp(path,origin,watched)!=reviewed_stamp:
                        raise ValueError('The editor route changed. Wait for the next live result before selecting this finding.')
                if action.startswith('read'):payload=selected_origin_ids(path,expected_sha256=expected,launch_context=origin)
                else:payload=select_origin(path,identifiers,nets=nets,expected_sha256=expected,focus=True,return_details=True,launch_context=origin)
            except Exception as caught:error=caught
            if not self._closed:
                try:wx.CallAfter(self._navigation_finished,serial,generation,action,payload,error,feedback,on_read)
                except RuntimeError:pass
        self._navigation_thread=threading.Thread(target=work,daemon=True,name='Quick SI PCB navigation')
        try:self._navigation_thread.start()
        except RuntimeError as error:
            self._navigation_busy=False;self._navigation_buttons();feedback(str(error))

    def _navigation_finished(self,serial,generation,action,payload,error,feedback=None,on_read=None):
        if self._closed or serial!=self._navigation_serial:return
        self._navigation_busy=False;self._navigation_buttons()
        if generation!=self._generation:return
        feedback=feedback or self.status.SetLabel
        if error is not None:
            from wayricad_runtime.context import redact_error
            feedback(redact_error(error));return
        try:
            self._navigation_context()
            if action=='read':(on_read or self._apply_pcb_selection)(payload)
            elif action.startswith('read:'):self._apply_pcb_selection(payload,role=action.split(':',1)[1])
            else:feedback(f"Selected {payload['count']} reviewed PCB items; focus {payload['focus']}.")
        except Exception as caught:feedback(str(caught))

    def _native_navigate(self, action, identifiers, nets, feedback, on_read, live_expected):
        from .native_live_ui import current_board
        from .preview_kit import pcb_select_items

        try:
            board = current_board(self.board)
            if live_expected is not None and self._native_revision() != live_expected[1]:
                raise ValueError('The originating PCB changed. Wait for the next live result.')
            footprints = list(board.GetFootprints())
            items = [*footprints, *(pad for fp in footprints for pad in fp.Pads()),
                     *board.GetTracks(), *board.Zones()]
            if action.startswith('read'):
                selected = [str(item.m_Uuid.AsString()) for item in items if item.IsSelected()]
                if action.startswith('read:'):
                    self._apply_pcb_selection(selected, role=action.split(':', 1)[1])
                else:
                    (on_read or self._apply_pcb_selection)(selected)
                return
            requested = {str(value).casefold() for value in identifiers}
            selected_nets = set(nets)
            exact = [item for item in items if str(item.m_Uuid.AsString()).casefold() in requested]
            if len(exact) != len(requested) or len({str(item.m_Uuid.AsString()).casefold() for item in exact}) != len(requested):
                raise ValueError('The reviewed PCB items no longer resolve uniquely.')
            if selected_nets:
                exact = [item for item in items if str(item.m_Uuid.AsString()).casefold() in requested
                         or getattr(item, 'GetNetname', lambda: None)() in selected_nets]
            count = pcb_select_items(exact)
            feedback(f'Selected {count} reviewed PCB items.')
        except (ValueError, RuntimeError, OSError) as error:
            feedback(str(error))

    def _navigate_route_items(self,identifiers):
        if getattr(self, 'native_editor', False) and self._analysis_board is not None:
            if self._live_result_stamp and self.workspace.live_feedback.is_current:
                self._navigate('select', identifiers=identifiers, live_expected=((), self._live_result_stamp))
            return
        if self._analysis_board is None:
            self._navigate('select',identifiers=identifiers)
        elif self.workspace.live_feedback.is_current and self._live_scope and self._live_result_stamp:
            live_expected=(self._live_scope[1],self._live_result_stamp)
            self._navigate('select',identifiers=identifiers,live_expected=live_expected)

    def select_route_in_pcb(self,event=None):
        if self.path is None or self.report is None:return
        ids=[str(item.m_Uuid.AsString()) for item in self.path.board_items]
        if not ids:self.status.SetLabel('No saved item UUIDs are available for this route.');return
        self._navigate_route_items(ids)

    def select_returns_in_pcb(self,event=None):
        nets=self._review_return_nets()
        if not nets:self.status.SetLabel('Choose explicit return nets first.');return
        self._navigate('select',nets=nets)

    def use_pcb_selection(self,event=None):self._navigate('read')

    def _pick_route_item(self,data):
        if not isinstance(data,tuple) or len(data)!=2 or data[1] is None:return
        self._navigate_route_items([str(data[1].m_Uuid.AsString())])

    def _apply_pcb_selection(self,identifiers,*,role=None):
        wanted={str(value).casefold() for value in identifiers}
        if not wanted:self.status.SetLabel('No PCB items are selected; inputs retained.');return
        snapshot=self._selection_index if self.saved_board else None
        if snapshot is None:
            index={};footprint_pads={}
            def add(item,net='',label=None):
                key=str(item.m_Uuid.AsString()).casefold()
                index.setdefault(key,[]).append((net,label))
                return key
            with read_snapshot(self.board):
                for footprint in self.board.GetFootprints():
                    owner=add(footprint)
                    footprint_pads[owner]=[add(pad,str(pad.GetNetname()),str(footprint.GetReference())+'.'+str(pad.GetNumber()))
                                           for pad in footprint.Pads()]
                for collection in (self.board.GetTracks(),self.board.Zones()):
                    for item in collection:add(item,str(item.GetNetname()))
            snapshot=(index,footprint_pads)
            if self.saved_board:self._selection_index=snapshot
        index,footprint_pads=snapshot
        if any(len(index.get(key,[]))!=1 for key in wanted):
            raise ValueError('PCB selection does not resolve uniquely in this saved snapshot. Save and refresh Quick SI; inputs retained.')
        if role:
            if len(wanted)!=1:
                self.status.SetLabel('Select exactly one connected pad in the PCB Editor for this endpoint.')
                return
            net,label=index[next(iter(wanted))][0]
            if not net or not label or self._setup_pads.get(net,[]).count(label)!=1:
                self.status.SetLabel('The selected item is not a uniquely identified saved pad.')
                return
            self._use_selected_endpoint(net,label,role)
            return
        expanded=wanted|{child for key in wanted for child in footprint_pads.get(key,[])}
        if any(len(index.get(key,[]))!=1 for key in expanded):
            raise ValueError('Selected footprint pads have ambiguous UUIDs in this snapshot; inputs retained.')
        net_pads={}
        for key in expanded:
            net,label=index[key][0]
            if net:net_pads.setdefault(net,[]).extend([label] if label is not None else [])
        previous=self.fields['net'].GetValue();source=self.fields['start'].GetValue();receiver=self.fields['end'].GetValue()
        plan,message=reverse_selection_plan(previous,net_pads,source,receiver)
        if plan is None:self.status.SetLabel(message);return
        if plan['net'] not in self._net_names:self.status.SetLabel('Selected net is absent from this snapshot; inputs retained.');return
        self.net_search.ChangeValue('');self.fields['net'].Set(self._net_names);self.fields['net'].SetValue(plan['net'])
        if plan['net']!=previous:
            self.net_changed(None)
            for name in ('start','end'):self.fields[name].SetSelection(wx.NOT_FOUND)
        else:self.changed(None)
        for name,value in plan['roles'].items():self.fields[name].SetValue(value)
        self.status.SetLabel(message+(' Selected pads: '+', '.join(plan['pads']) if plan['pads'] else ' No terminal direction was inferred from copper.'))

    def _use_selected_endpoint(self,net,label,role):
        previous=self.fields['net'].GetValue()
        other='end' if role=='start' else 'start'
        self.net_search.ChangeValue('')
        self.fields['net'].Set(self._net_names)
        self.fields['net'].SetValue(net)
        if net!=previous:
            self.net_changed(None)
            self.fields[other].SetSelection(wx.NOT_FOUND)
        if self.fields[other].GetValue()==label:
            self.fields[other].SetSelection(wx.NOT_FOUND)
        self.fields[role].SetValue(label)
        self.changed(None)
        self.status.SetLabel(('Source' if role=='start' else 'Receiver')+' selected from PCB: '+label+'.')

    def _destroyed(self,event):
        if event.GetEventObject() is self:
            follower=getattr(getattr(self,'workspace',None),'selection_follower',None)
            if follower is not None:follower.stop()
            refresh=getattr(self,'_source_refresh',None)
            if refresh is not None:refresh.stop()
            if self._live_watch is not None:self._live_watch.stop()
            self._closed=True;self._cancel.set();self._circuit_generation+=1
        event.Skip()

    def cancel_run(self,event=None):
        if self._circuit_busy:
            self._circuit_generation+=1
            self.cancel_button.Disable()
            self.status.SetLabel('Cancelling the circuit job…')
            return
        self.changed(None);self.status.SetLabel('Cancelling analysis…')

    def _inputs(self):
        values={key:(float(control.GetValue()) if control.GetValue().strip() else None) for key,control in self.fields.items() if key not in ('net','start','end','reference') and (self.eye_enabled.GetValue() or not key.startswith('eye_'))}
        selected_returns=[self.return_nets.GetString(i) for i in range(self.return_nets.GetCount()) if self.return_nets.IsChecked(i)]
        if selected_returns:
            values['return_nets']=selected_returns
            roles={role:(self.return_setup.terminal_value(c) if hasattr(self,'return_setup') else c.GetValue())
                   for role,c in [('source',self.return_source),('load',self.return_sink)] if c.GetValue()!='Not specified'}
            values['return_terminal_ids']=list(roles.values())
            values['return_terminal_roles']=roles
        if self.eye_enabled.GetValue() and values['eye_bitrate_mbps'] is None:raise ValueError('Enter a positive eye bit rate.')
        return values

    def toggle_live_analysis(self,event=None):
        self.changed(None)
        enabled = self.workspace.live_analysis.GetValue()
        self.workspace.live_geometry.Show(enabled and not self.native_editor)
        self.Layout()
        self.status.SetLabel('Choose a signal and run SI to begin live geometry.'
                             if enabled and self.workspace.live_geometry.GetValue() else
                             'Review the signal endpoints and run SI to begin live analysis.'
                             if enabled else 'Live analysis off. Run SI to screen the current editor.'
                             if self.native_editor else 'Live analysis off. Run SI for a saved result.')

    def _native_revision(self):
        from .native_live import board_revision
        from .native_live_ui import current_board

        return board_revision(current_board(self.board))

    def _run_native(self, values, live):
        from .live_screen import endpoint_ids, watched_nets
        from .native_live import board_revision, capture, screen
        from .native_live_ui import current_board

        board = current_board(self.board)
        request = {key: self.fields[key].GetValue() for key in ('net', 'start', 'end', 'reference')}
        request['board_path'] = board.GetFileName()
        request['inputs'] = values
        labels = (request['start'], request['end'])
        if not request['net'] or not all(labels) or labels[0] == labels[1]:
            raise ValueError('Choose distinct source and receiver pads on one signal net.')
        if self._native_reviewed is None:
            self._native_reviewed = endpoint_ids(board, request['net'], labels)
        reviewed = self._native_reviewed
        if len(reviewed) != len(labels):
            raise ValueError('Choose unambiguous source and receiver pads.')
        nets = watched_nets(request)
        self._live_scope = (request['board_path'], nets, request['net'])
        revision = board_revision(board)
        snapshot = capture(board, nets)
        if self._native_revision() != revision:
            raise ValueError('The editor changed during capture. Run again after the edit settles.')
        self._cancel = threading.Event()
        cancel = self._cancel
        self._job_serial += 1
        serial, generation = self._job_serial, self._generation
        self._busy=True;self.run_button.Disable();self.cancel_button.Enable();self._update_circuit_buttons()
        self.workspace.live_state('running')
        self.status.SetLabel('Screening captured editor copper in the background…')

        def work():
            answer = error = None
            try:
                if not cancel.is_set():
                    answer = screen(snapshot, request, reviewed)
            except Exception as caught:
                error = caught
            if not self._closed:
                try:
                    wx.CallAfter(self._native_finished, serial, generation, revision, values,
                                 answer, error, live)
                except RuntimeError:
                    pass

        self._worker_thread = threading.Thread(target=work, daemon=True, name='Quick SI native worker')
        self._worker_thread.start()

    def _native_finished(self, serial, generation, revision, values, answer, error, live):
        if self._closed or serial != self._job_serial:
            return
        self._busy=False;self.run_button.Enable();self.cancel_button.Disable()
        if generation != self._generation:
            self.status.SetLabel('Analysis cancelled or inputs changed; run a fresh screen.')
            return
        try:
            if self._native_revision() != revision:
                if live:
                    self._finish_live(values, None, None, revision)
                else:
                    self.workspace.live_state('paused')
                    self.status.SetLabel('The editor changed during analysis. Run SI to refresh.')
                return
        except (ValueError, RuntimeError, OSError) as caught:
            error = caught
        if live:
            self._finish_live(values, answer, error, revision)
        elif error is not None:
            self.status.SetLabel(str(error))
        elif answer is not None:
            self._finish_live(values, answer, None, revision)

    def _read_live_stamp(self):
        from wayricad_runtime.live_pcb import route_observation
        scope=self._live_scope
        if scope is None:return None
        path,nets,signal=scope
        return route_observation(path,self.workspace.origin,nets,signal)

    def _live_ready(self):
        return self._live_scope is not None and not (
            self._closed or self._busy or self._circuit_busy or self._navigation_busy or self._source_dirty)

    def _live_net_observed(self,pending):
        feedback=self.workspace.live_feedback
        if self.workspace.live_geometry.GetValue():
            if feedback.state == 'paused' and feedback.has_copper:
                self.workspace.live_state('geometry')
            return
        if pending and feedback.state in ('current','pending'):
            self.workspace.live_state('pending')
            self._navigation_buttons()
        elif not pending and self.report is not None and feedback.state in ('pending','paused'):
            self.workspace.live_state('current')
            self._navigation_buttons()

    def _live_net_changed(self,stamp):
        if self._live_ready():
            if self.native_editor and not self.workspace.live_analysis.GetValue():
                self.changed(None)
                self.workspace.live_state('paused', 'Board edited since the last screen.')
                self.status.SetLabel('The PCB changed. Run SI to screen the current copper.')
            elif self.workspace.live_geometry.GetValue():
                self.workspace.live_state('geometry')
            else:
                self.run(live_update=True)

    def _live_watch_failed(self,error):
        from wayricad_runtime.context import redact_error
        if self.native_editor:
            self.changed(None)
        self.workspace.live_state('paused',redact_error(error))
        self._navigation_buttons()
        self.status.SetLabel('Live route refresh paused: '+redact_error(error))

    def run(self,event=None,*,live_update=False):
        if self._busy or self._closed or self._circuit_busy or self._source_dirty:return
        live=self._live_watch is not None and self.workspace.live_analysis.GetValue()
        if live and getattr(self._channel,'live_monitoring',False):
            self.status.SetLabel('Stop the Lossy Channel monitor before starting live route screening.')
            return
        if live and not self.native_editor and self.workspace.live_geometry.GetValue():
            signal = self.fields['net'].GetValue()
            if not signal:
                self.status.SetLabel('Choose the signal net before starting live geometry.')
                return
            self.changed(None)
            self._live_scope = (self.board.GetFileName(), (signal,), signal)
            self.workspace.live_state('geometry')
            self.status.SetLabel('Watching current signal copper. Electrical screening is idle.')
            self._live_watch.arm()
            self._live_watch.poll()
            return
        self.changed(None,preserve_watch=live and live_update,
                     retain_route=live and live_update and self._analysis_board is not None)
        try:
            values=self._inputs()
            if self.native_editor:
                self._run_native(values, live)
                return
            if not self.saved_board:
                # Live SWIG/IPC board state is deliberately read only here on the
                # UI thread. Never substitute its saved file for unsaved edits.
                with wx.BusyCursor(),read_snapshot(self.board):
                    report,path=analyze(self.board,self.fields['net'].GetValue(),self.fields['start'].GetValue(),self.fields['end'].GetValue(),self.fields['reference'].GetValue(),**values)
                self._show_report(report,path,values)
                return
            from .service import source_fingerprints,run_job
            fingerprints=self._source_fingerprints
            if not live:
                from wayricad_runtime.saved_board import assert_current
                assert_current(self.board)
                if source_fingerprints(self.board.GetFileName())!=fingerprints:
                    raise ValueError('The saved PCB or project rules changed. Wait for the saved PCB to refresh before running.')
            request={'board_path':self.board.GetFileName(),'source_fingerprints':fingerprints,'net':self.fields['net'].GetValue(),
                     'start':self.fields['start'].GetValue(),'end':self.fields['end'].GetValue(),'reference':self.fields['reference'].GetValue(),'inputs':values}
            self._cancel=threading.Event();cancel=self._cancel;generation=self._generation;self._job_serial+=1;serial=self._job_serial
            nets=()
            origin=None
            reviewed={}
            if live:
                from .live_screen import watched_nets
                nets=watched_nets(request)
                if not (nets and request['net'] and request['start'] and request['end']):
                    raise ValueError('Choose a signal net, source and receiver before starting live analysis.')
                for label in (request['start'],request['end']):
                    ids=[row['id'] for row in self._setup_terminals if row['net']==request['net'] and row['label']==label]
                    if len(ids)!=1:raise ValueError('Choose unambiguous source and receiver pads for live analysis.')
                    reviewed[label]=ids[0]
                self._live_scope=(request['board_path'],nets,request['net'])
                origin=self.workspace.origin
                if self._live_electrical is None:
                    from .live_screen import LiveElectricalSession
                    self._live_electrical=LiveElectricalSession()
            session=self._live_electrical if live else None
            self._busy=True;self.run_button.Disable();self.cancel_button.Enable();self._update_circuit_buttons()
            if live:
                self.workspace.live_state('running')
            self.status.SetLabel('Screening live PCB in the background…' if live else
                                 'Screening saved PCB in a cancellable worker… You can change inputs or cancel.')
            def work():
                payload=error=None
                stamps=[]
                try:
                    if live:
                        from .live_screen import run_live_screen
                        payload=run_live_screen(request,origin,nets,reviewed,cancel.is_set,stamps.append,session=session)
                    else:
                        payload=run_job(request,cancelled=cancel.is_set)
                except Exception as caught:error=caught
                if not self._closed:
                    try:wx.CallAfter(self._finished,serial,generation,request,values,payload,error,live,stamps[0] if stamps else None)
                    except RuntimeError:pass  # The wx application has already shut down.
            self._worker_thread=threading.Thread(target=work,daemon=True,name='Quick SI saved worker');self._worker_thread.start()
        except Exception as error:
            self._busy=False;self.run_button.Enable();self.cancel_button.Disable();self.status.SetLabel(str(error))
            if live:
                self.workspace.live_state('paused',str(error))

    def _finished(self,serial,generation,request,values,payload,error,live=False,stamp=None):
        if self._closed or serial!=self._job_serial:return
        self._busy=False;self.run_button.Enable();self.cancel_button.Disable()
        if generation!=self._generation:
            self.status.SetLabel('Analysis cancelled or inputs changed; run a fresh screen.');return
        if live:
            self._finish_live(values,payload,error,stamp)
            return
        if error is not None:self.status.SetLabel(str(error));return
        try:
            from .service import require_source,restore_path
            require_source(request)
            if payload.get('source_fingerprints')!=request['source_fingerprints']:raise ValueError('Worker result source does not match this request.')
            path=restore_path(payload,self.board)
            with read_snapshot(self.board):self._show_report(payload['report'],path,values)
            self._result_fingerprints=payload['source_fingerprints']
        except Exception as caught:
            self.changed(None);self.status.SetLabel(str(caught))

    def _finish_live(self,values,payload,error,stamp,*,monitor=True):
        if monitor and stamp is not None:
            self._live_watch.arm(stamp)
        if error is not None:
            from wayricad_runtime.context import redact_error
            self.workspace.live_state('paused',redact_error(error))
            self.status.SetLabel('Live SI: '+redact_error(error))
            return
        if payload is None:
            self.workspace.live_state('pending')
            self.status.SetLabel('The watched copper changed during analysis. Waiting for the current route to settle…')
            self._live_watch.poll()
            return
        report,path,board=payload
        retain_camera=self._analysis_board is not None and bool(self.preview.tracks)
        self._analysis_board=board
        self._live_result_stamp=stamp
        try:
            self._show_report(report,path,values,preserve_camera=retain_camera)
        except Exception as caught:
            from wayricad_runtime.context import redact_error
            self.changed(None,preserve_watch=True)
            self.workspace.live_state('paused',redact_error(caught))
            self.status.SetLabel('Live SI preview failed: '+redact_error(caught))

    def _show_report(self,report,path,values,*,preserve_camera=False):
        camera=(self.preview.center_x,self.preview.center_y,self.preview.scale) if preserve_camera else None
        self.report=report;self.path=path;self.preview.show_result(SimpleNamespace(primary=path,mate=None))
        board=self._analysis_board if self._analysis_board is not None else self.board
        self.preview.route_endpoints=_route_endpoint_points(board,path.net_name,(path.start_pad,path.end_pad))
        for section in path.segments:
            if section.get('kind')=='zone' and 'start_mm' in section and 'end_mm' in section:
                self.preview.tracks.append((*section['start_mm'],*section['end_mm'],section['layer'],0,None))
        if camera is None:
            self.preview.fit()
        else:
            self.preview.center_x,self.preview.center_y,self.preview.scale=camera
        self.preview.Refresh()
        self.workspace.highlight_pcb_selection(self.workspace._follow_ids)
        rows=[('Line model','User assumptions' if values.get('z0_ohm') is not None or values.get('epsilon_eff') is not None else 'Board geometry / unresolved terms retained'),('Route',f'{path.net_name}: {path.start_pad} → {path.end_pad}'),('Length / geometry',f'{path.length_mm:.3f} mm; {path.track_count} tracks, {path.via_count} vias, {path.zone_count} zones')]
        intent = report.get('path', {}).get('routing_intent', {})
        if intent.get('profile_name'):
            rows.append(('KiCad tuning profile', intent['profile_name']))
            if intent.get('target_impedance_ohm') is not None:
                rows.append(('KiCad impedance target', f"{intent['target_impedance_ohm']:g} Ω · {intent['profile_type']}"))
            for layer in path.layers:
                refs = intent.get('layers', {}).get(layer, {}).get('reference_layers')
                if refs:
                    rows.append((f'{layer} declared reference', ', '.join(refs)))
        from .setup_guide import readiness_rows
        rows += readiness_rows(report)
        for key,label,unit in [('delay_ns','One-way delay',' ns'),('electrical_length_deg','Electrical length',' deg'),('delay_to_rise_ratio','Delay / rise time',''),('z0_ohm','Uniform Z0',' ohm'),('source_reflection','Source reflection Γ',''),('load_reflection','Load reflection Γ',''),('first_load_step_per_source_step','First load step / source step',''),('series_match_candidate_ohm','Series-match candidate',' ohm')]:
            value=report[key];rows.append((label,'Unknown / not applicable' if value is None else f'{value:.5g}'+unit))
        for endpoint,detail in report.get('endpoint_screen',{}).items():
            rows.append((endpoint.title()+' local line',f"{detail['z0_ohm']:.5g} ohm; local reflection {detail['reflection']:.5g} — {detail['basis']}"))
        summary=report.get('route_summary',{})
        for key,label,unit in [('resistance_dc_ohm','Path DC resistance',' ohm'),('resistance_ac_ohm','Path AC resistance',' ohm'),('modeled_impedance_length_mm','Length with section Z0 model',' mm'),('modeled_impedance_min_ohm','Modeled section Z0 minimum',' ohm'),('modeled_impedance_max_ohm','Modeled section Z0 maximum',' ohm')]:
            value=summary.get(key);rows.append((label,'Unresolved' if value is None else f'{value:.6g}'+unit))
        if report.get('return_path'):
            from wayricad_runtime.return_path import summary_text
            rows += [('Return-path review',line) for line in summary_text(report['return_path']).splitlines()]
        rows += [('Delay basis',report['delay_source']),('Z0 basis',report['z0_source'])]+[('Review',note) for note in report['notes']]
        if 'eye' in report:
            from .result_feedback import eye_feedback
            eye=report['eye'];self.eye_preview.show_result(eye)
            caption,tab=eye_feedback(eye);self.views.SetPageText(1,tab)
            if eye.get('status')=='UNAVAILABLE':
                rows.append(('Eye unavailable',eye['reason']))
                self.views.SetSelection(0)
            else:
                self.views.SetSelection(1)
                rows += [('Eye channel',caption),('Eye center opening',f"{eye['center_opening_v']:.5g} V (sampled, ideal clock)"),('Eye sampled voltage range',f"{eye['min_v']:.5g} to {eye['max_v']:.5g} V")]
                checks=eye.get('numerics',{})
                for key,label,unit in [('samples_per_ui','Eye samples per UI',''),('waveform_refinement_error_v','Eye refinement error',' V'),('waveform_tolerance_v','Eye refinement tolerance',' V'),('step_settling_error_v','Step settling error',' V')]:
                    if key in checks:rows.append((label,f"{checks[key]:.5g}"+unit))
                rows += [('Eye model',note) for note in eye['limitations']]
        for label,value in rows:index=self.results.InsertItem(self.results.GetItemCount(),label);self.results.SetItem(index,1,value)
        if self._analysis_board is not None:
            self.workspace.live_feedback.set_report(report)
            self.workspace.live_feedback.add_rows(self.results)
            self.Layout()
        status=report['status']+' — '+report['edge_screen']
        if 'eye' in report:
            status+=' · '+caption
            if eye.get('status')=='UNAVAILABLE':status+=': '+eye['reason']+' Open Setup / Details.'
        if self._analysis_board is not None:status='Live editor preview · '+status
        self.status.SetLabel(status);self.status.SetToolTip(status)
        self.export.Enable(self._analysis_board is None);self._navigation_buttons();self._update_circuit_buttons()
        if hasattr(self,'workspace'):self.workspace.refresh_summary()

    def export_report(self,event):
        if self._closed or self._busy or self._circuit_busy or self._analysis_board is not None:return
        if self.report is None and self.study_report is None:return
        source=Path(self.board.GetFileName())
        if self.saved_board:
            from .service import source_fingerprints
            if self._result_fingerprints!=source_fingerprints(source):
                self.changed(None);self.status.SetLabel('Saved sources changed; reopen Quick SI and rerun before export.');return
        from wayricad_runtime.report_dialog import choose_report_path, saved_report_message
        destination=choose_report_path(self,source.parent,source.stem+'-quick-si')
        if destination is None:return
        from .saved_results import write_results
        report=self.study_report or self.report
        study=self.study_report is not None
        fingerprints=dict(self._result_fingerprints) if self._result_fingerprints else None
        saved=bool(self.saved_board)
        def finished(result):
            self.status.SetLabel(saved_report_message(result)+(' (live source remains unverified)' if not saved else ''))
        self._blender_task(lambda:write_results(destination,report,board_path=source,
            fingerprints=fingerprints,saved=saved,study=study),finished,
            'Saving complete SI numerical results and report…',label='Save results')

    def _circuit_inputs_changed(self):
        # IBIS changes invalidate pending circuit output, but not PCB geometry.
        self._circuit_generation+=1
        if self.report is not None or self.study_report is not None:
            self.status.SetLabel('IBIS selection changed. Quick SI route results are retained; circuit export will use the reviewed models.')

    def _update_circuit_buttons(self):
        if not hasattr(self,'export_circuit_button'):return
        ready=self._analysis_board is None and not (self._closed or self._busy or self._circuit_busy) and (
            self.report is not None or bool(self.study_report and any('report' in case for case in self.study_report['cases'])))
        self.export_circuit_button.Enable(ready);self.copy_circuit_button.Enable(ready)
        self.run_ibis_button.Enable(ready and sys.platform=='win32')
        if hasattr(self,'blender'):self.blender.Enable(ready)

    def export_blender(self,event=None):
        if self._closed or self._busy or self._circuit_busy or self._analysis_board is not None:return
        bundle=self.study_report or self.report
        if not bundle:return
        if self.saved_board:
            from .service import source_fingerprints
            try:current=source_fingerprints(self.board.GetFileName())
            except (OSError,ValueError,RuntimeError) as exc:
                self.status.SetLabel('Cannot verify saved sources for Blender export: '+str(exc));return
            if self._result_fingerprints!=current:
                self.changed(None);self.status.SetLabel('Saved sources changed; reopen Quick SI and rerun before Blender export.');return
            bundle=dict(bundle)
            bundle['source_fingerprints']=dict(self._result_fingerprints)
        from wayricad_runtime.blender_ui import choose_export
        choose_export(self,bundle,'si',self._blender_task,self.status.SetLabel)

    def _blender_task(self,operation,finished,message,*,label='Blender export'):
        """Use the circuit-export worker gate without blocking native rendering."""
        if self._closed or self._busy or self._circuit_busy:return
        generation=self._generation
        self._circuit_busy=True;self.run_button.Disable();self._update_circuit_buttons();self.status.SetLabel(message)
        def deliver(answer,error):
            if self._closed:return
            self._circuit_busy=False;self.run_button.Enable(not self._busy);self._update_circuit_buttons()
            if error is not None:self.status.SetLabel(label+': '+str(error));return
            if generation!=self._generation:
                self.status.SetLabel(label+' represents the previous completed result; inputs changed during export.');return
            try:finished(answer)
            except Exception as exc:self.status.SetLabel(label+': '+str(exc))
        def work():
            answer=error=None
            try:answer=operation()
            except Exception as exc:error=exc
            if not self._closed:
                try:wx.CallAfter(deliver,answer,error)
                except RuntimeError:pass
        threading.Thread(target=work,daemon=True,name='Quick SI Blender export').start()

    def _circuit_cases(self):
        if not self.study_report:
            if self.report is None:return []
            path=self.report['path']
            return [{'id':path['net_name'],'net':path['net_name'],'start':path['start_pad'],
                     'end':path['end_pad'],'report':self.report}]
        completed=[case for case in self.study_report['cases'] if 'report' in case]
        if not completed:return []
        choices=[f"{case['id']} · {case['net']} · {case['start']} → {case['end']} · {case['status']}" for case in completed]
        failed=len(self.study_report['cases'])-len(completed)
        message='Check completed cases to include. Assign source and receiver IBIS models by selecting each case in the result dropdown first.'
        if failed:message+=f' {failed} failed case(s) have no completed report and cannot be exported.'
        dialog=wx.MultiChoiceDialog(self,message,'Choose KiCad circuit cases',choices)
        current=self.study_choice.GetSelection()
        if current!=wx.NOT_FOUND:
            chosen=self.study_report['cases'][current]
            if chosen in completed:dialog.SetSelections([completed.index(chosen)])
        try:
            if dialog.ShowModal()!=wx.ID_OK:return []
            return [completed[index] for index in dialog.GetSelections()]
        finally:dialog.Destroy()

    def _start_circuit_export(self,copy_to_clipboard,*,run_native=False):
        if self._closed or self._busy or self._circuit_busy:return
        try:
            if not self.saved_board:
                raise ValueError('Save the PCB and reopen Quick SI before circuit export; unsaved live geometry cannot be proven current.')
            from .service import source_fingerprints
            board_path=self.board.GetFileName()
            fingerprints=source_fingerprints(board_path)
            if self._result_fingerprints is None or fingerprints!=self._result_fingerprints or fingerprints!=self._source_fingerprints:
                raise ValueError('Saved PCB or rules changed since the route result. Refresh the saved PCB and rerun before circuit export.')
            cases=self._circuit_cases()
            if not cases:return
            records=[];missing=[]
            for case in cases:
                source=self.ibis.assignment(case['net'],'source',case['start'])
                sink=self.ibis.assignment(case['net'],'sink',case['end'])
                if not source or not sink:
                    missing.append(case['id']+': '+', '.join(name for name,assignment in
                                   (('source',source),('receiver',sink)) if not assignment))
                else:records.append({'id':case['id'],'report':copy.deepcopy(case['report']),
                                     'source':source,'sink':sink})
            if missing:
                raise ValueError('Assign exact source and receiver IBIS pins for every checked case. Select each case in the result dropdown: '+ '; '.join(missing))
            from .ibis_ui import circuit_options_dialog
            options=circuit_options_dialog(self,[record['report'] for record in records],
                                           [record['id'] for record in records])
            if options is None:return
            shunts=options.pop('shunt_capacitors_by_case',{})
            for record in records:record['shunt_capacitors']=shunts.get(record['id'],[])
            with wx.DirDialog(self,'Choose parent folder for a new SI circuit bundle',
                              defaultPath=str(Path(board_path).parent),style=wx.DD_DEFAULT_STYLE|wx.DD_DIR_MUST_EXIST) as dialog:
                if dialog.ShowModal()!=wx.ID_OK:return
                parent=Path(dialog.GetPath())
            destination=parent/('SI-circuit-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8])
            if source_fingerprints(board_path)!=fingerprints:
                raise ValueError('Saved PCB or rules changed while configuring export. Refresh the saved PCB and rerun.')
            model_stamps=_model_source_stamps(record[role]['path'] for record in records for role in ('source','sink'))
            generation=self._circuit_generation
            self._circuit_busy=True;self.cancel_button.Enable();self._update_circuit_buttons()
            self.status.SetLabel('Building the KiCad circuit and running nonlinear IBIS…' if run_native else
                                 'Building the KiCad circuit and bundling reviewed IBIS files…')

            def work():
                result=error=None
                try:
                    from .si_circuit import export_circuit
                    def guard():
                        if self._closed or generation!=self._circuit_generation:
                            raise ValueError('Circuit inputs changed during export.')
                        if source_fingerprints(board_path)!=fingerprints:
                            raise ValueError('Saved PCB or rules changed during circuit export.')
                    guard()
                    result=export_circuit(records,destination,options,guard=guard)
                    guard()
                    if run_native:
                        from .native_ibis import run_native as simulate
                        result['native_result']=simulate(result,cancelled=lambda:self._closed or generation!=self._circuit_generation)
                    guard()
                except Exception as caught:error=caught
                if not self._closed:
                    try:wx.CallAfter(self._circuit_finished,generation,fingerprints,model_stamps,destination,copy_to_clipboard,result,error)
                    except RuntimeError:pass

            threading.Thread(target=work,daemon=True,name='Quick SI circuit export').start()
        except Exception as error:
            self.status.SetLabel(str(error))

    def _show_ibis_waveforms(self, result):
        try:
            from matplotlib import colormaps
            from matplotlib.figure import Figure
            from wayricad_runtime.project_results_ui import _canvas_types
            Canvas, Toolbar = _canvas_types()
        except ImportError:
            self.status.SetLabel(self.status.GetLabel()+' · Matplotlib required for the in-app plot.')
            return

        frame=wx.Frame(self,title='Quick SI · IBIS transient',size=(1000,650))
        layout=wx.BoxSizer(wx.VERTICAL)
        panel=wx.Panel(frame)
        panel.SetSizer(layout)
        figure=Figure(layout='constrained')
        axes=figure.add_subplot()
        time_ns=[value*1e9 for value in result['time_s']]
        colors=colormaps['tab20']
        cases={case:index for index,case in enumerate(dict.fromkeys(row['case_id'] for row in result['waveforms']))}
        for row in result['waveforms']:
            axes.plot(time_ns,row['voltage_v'],color=colors(cases[row['case_id']] % 20),
                      linestyle='--' if row['role']=='sink' else '-',
                      label=row['case_id']+' · '+('Receiver' if row['role']=='sink' else 'Driver'))
        axes.set(xlabel='Time (ns)',ylabel='Pad voltage (V)')
        axes.grid(alpha=.25)
        axes.legend(fontsize='small')
        canvas=Canvas(panel,-1,figure)
        toolbar=Toolbar(canvas)
        if hasattr(toolbar,'Realize'):
            toolbar.Realize()
        layout.Add(toolbar,0,wx.EXPAND)
        layout.Add(canvas,1,wx.EXPAND)
        frame.Show()
        canvas.draw_idle()

    def _circuit_finished(self,generation,fingerprints,model_stamps,destination,copy_to_clipboard,result,error):
        if self._closed:return
        self._circuit_busy=False;self._update_circuit_buttons()
        if hasattr(self,'cancel_button') and not self._busy:
            self.cancel_button.Disable()
        if generation!=self._circuit_generation:
            self.status.SetLabel('Circuit job cancelled or superseded. Clipboard contents retained. Review any generated circuit bundle before reuse.')
            return
        if error:
            self.status.SetLabel('Circuit export failed: '+str(error));return
        try:
            from .service import source_fingerprints
            if source_fingerprints(self.board.GetFileName())!=fingerprints or self._result_fingerprints!=fingerprints:
                raise ValueError('Saved PCB or rules changed after circuit export; clipboard was not changed.')
            if _model_source_stamps(model_stamps)!=model_stamps:
                raise ValueError('IBIS model file changed after circuit export; clipboard was not changed. Reload the model and export again.')
            if 'native_result' in result:
                native=result['native_result']
                from .native_ibis import write_result
                waveform_path=write_result(result,native)
                self.status.SetLabel('Native IBIS transient solved · '+str(waveform_path))
                self._show_ibis_waveforms(native)
                return
            if copy_to_clipboard:
                if not wx.TheClipboard.Open():raise ValueError('Clipboard is busy; the circuit bundle was created but could not be copied.')
                try:
                    if not wx.TheClipboard.SetData(wx.TextDataObject(result['clipboard_text'])):
                        raise ValueError('Clipboard rejected the circuit text.')
                    wx.TheClipboard.Flush()
                finally:wx.TheClipboard.Close()
                message='KiCad circuit copied. Model bundle: '+str(destination)
            else:message='KiCad circuit bundle exported: '+str(result['schematic'])
            if result.get('shunt_capacitor_count'):
                message+=' · '+str(result['shunt_capacitor_count'])+' shunt capacitors; run the transient in KiCad.'
            self.status.SetLabel(message)
        except Exception as caught:self.status.SetLabel(str(caught))

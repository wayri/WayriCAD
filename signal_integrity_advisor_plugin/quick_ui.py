"""Focused native route, timing and termination-screen workflow."""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import math
import wx
from .measurement import TraceMeasurementEngine
from .quick_si import analyze,html_report
from .cli import write_report
from .section_inspector import (blocker_section_indices, coverage_text, hit_section,
                                quantity, section_details, section_identifiers,
                                section_indices_for_ids)


def inspector_preview(preview_class):
    """Add measured-section navigation to the existing native route canvas."""
    class SectionPreview(preview_class):
        def __init__(self, parent):
            super().__init__(parent)
            self.sections = []
            self.selected_sections = []
            self.on_section = None
            self.on_net = None
            self.board_scene = None
            self.show_board = self.show_route = self.show_section = True
            self.fit_scope = 'route'
            self.visible_layers = None
            self.copper_layer_name = None

        def section_visible(self, section):
            if self.copper_layer_name is None:return True
            if section.get('layer')==self.copper_layer_name or section.get('end_layer')==self.copper_layer_name:return True
            if section.get('kind')=='via' and self.board_scene:
                return any(row.get('uuid')==section.get('item_uuid') and row['layer'] in self.visible_layers
                           for row in self.board_scene['primitives'] if row['role']=='via')
            return False

        def scene_bounds(self):
            if self.fit_scope=='route' and self.tracks:
                return super().scene_bounds()
            return self.board_scene.get('bounds') if self.board_scene else super().scene_bounds()

        def has_content(self):
            return bool((self.show_board and self.board_scene and self.board_scene.get('primitives')) or
                        (self.show_route and self.tracks))

        def on_left_up(self, event):
            start = self._pan_start
            self._pan_start = self._pan_center = None
            self.SetCursor(wx.Cursor(wx.CURSOR_CROSS))
            position = event.GetPosition()
            if self.show_route and start is not None and math.hypot(position[0]-start[0], position[1]-start[1]) < 4:
                candidates=[(index,section) for index,section in enumerate(self.sections) if self.section_visible(section)]
                hit = hit_section([section for index,section in candidates], self.project, position)
                if hit is not None and self.on_section:
                    self.on_section(candidates[hit][0])
                    return
            if start is not None and math.hypot(position[0]-start[0],position[1]-start[1])<4 and self.board_scene and self.on_net:
                from wayricad_runtime.board_render import hit_test
                hits=hit_test(self.board_scene,*self.unproject(*position),visible_layers=self.visible_layers)
                net=next((item.get('net') for item in hits if item.get('net')),None)
                if net:self.on_net(net);return
            event.Skip()

        def draw_scene(self, gc, project):
            if self.show_board and self.board_scene:
                from wayricad_runtime.board_render import draw_wx
                draw_wx(gc,self.board_scene,project,visible_layers=self.visible_layers,alpha=.45,scale=self.scale)
            if self.show_route:
                tracks=self.tracks
                if self.copper_layer_name is not None:
                    visible_ids={section.get('item_uuid') for section in self.sections if self.section_visible(section)}
                    self.tracks=[track for track in tracks if track[4]==self.copper_layer_name or
                                 (track[6] is not None and str(track[6].m_Uuid.AsString()) in visible_ids)]
                try:super().draw_scene(gc, project)
                finally:self.tracks=tracks
            if not self.show_section:return
            gc.SetPen(wx.Pen(wx.Colour('#ffbc36'), 7))
            gc.SetBrush(wx.TRANSPARENT_BRUSH)
            for index in self.selected_sections:
                section = self.sections[index]
                if not self.section_visible(section):continue
                if 'start_mm' not in section or 'end_mm' not in section:
                    continue
                start, end = project(section['start_mm']), project(section['end_mm'])
                if start == end:
                    gc.DrawEllipse(start[0]-10, start[1]-10, 20, 20)
                else:
                    gc.StrokeLine(*start, *end)
                if index==self.selected_sections[0]:
                    gc.SetFont(self.GetFont(),wx.Colour('#805500'))
                    gc.DrawText(f"Section {index+1} · {quantity(section.get('length_mm'),'mm')}",
                                (start[0]+end[0])/2+10,(start[1]+end[1])/2-18)
    return SectionPreview


def _make_icon_button(parent, label, *, art_name='run', tooltip='', handler=None, primary=False):
    """Use shared icon_button chrome with a safe wx.Button fallback."""
    try:
        from wayricad_runtime.ui_chrome import icon_button
        return icon_button(parent, label, art_name=art_name, tooltip=tooltip, handler=handler, primary=primary)
    except Exception:
        btn = wx.Button(parent, label=label)
        if tooltip:
            btn.SetToolTip(tooltip)
        if handler is not None:
            btn.Bind(wx.EVT_BUTTON, handler)
        return btn


QUICK_SI_PRESETS = (
    ('CMOS 3.3V (1 ns)', {'rise_ns': '1', 'source_ohm': '20', 'z0_ohm': ''}),
    ('SPI / QSPI (0.5 ns)', {'rise_ns': '0.5', 'source_ohm': '22', 'z0_ohm': '50'}),
    ('USB 2.0 HS (90 Ω)', {'rise_ns': '0.5', 'source_ohm': '45', 'z0_ohm': '90'}),
    ('PCIe / SerDes (85 Ω)', {'rise_ns': '0.1', 'source_ohm': '42.5', 'z0_ohm': '85'}),
    ('DDR4 (50 Ω)', {'rise_ns': '0.2', 'source_ohm': '34', 'z0_ohm': '50'}),
)


class QuickSIPanel(wx.Panel):
    def __init__(self,parent,board,preview_class,saved_board=False):
        super().__init__(parent);self.board=board;self.saved_board=saved_board;self.report=None;self.path=None
        self.sections=[];self.findings=[];self.selected_sections=[];self._selecting=False
        self.reopened=False;self.result_source=None
        source=Path(board.GetFileName())
        self.snapshot_sha256=hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
        root=wx.BoxSizer(wx.VERTICAL)
        main=wx.SplitterWindow(self,style=wx.SP_LIVE_UPDATE);main.SetMinimumPaneSize(260)
        left=wx.ScrolledWindow(main,size=(330,-1));left.SetScrollRate(0,12);form=wx.BoxSizer(wx.VERTICAL)
        self.fields={}
        def row(name,label,value='',choices=None,parent=left,sizer=form):
            sizer.Add(wx.StaticText(parent,label=label),0,wx.TOP,7)
            control=wx.ComboBox(parent,choices=choices,value=value,style=wx.CB_READONLY) if choices is not None else wx.TextCtrl(parent,value=value)
            sizer.Add(control,0,wx.EXPAND|wx.TOP,3);self.fields[name]=control
            return control
        self.engine=TraceMeasurementEngine(board)
        nets=self.engine.net_names()
        self.net_search=wx.SearchCtrl(left);self.net_search.SetDescriptiveText('Search net names…')
        form.Add(self.net_search,0,wx.EXPAND|wx.TOP,7)
        self.net_search.Bind(wx.EVT_TEXT,self.filter_nets)
        row('net','Net',choices=nets);row('start','Source pad',choices=[]);row('end','Receiver pad',choices=[])
        preset_lbl=wx.StaticText(left,label='Signal quick presets')
        preset_font=preset_lbl.GetFont();preset_font.SetWeight(wx.FONTWEIGHT_BOLD);preset_lbl.SetFont(preset_font)
        form.Add(preset_lbl,0,wx.TOP,9)
        preset_bar=wx.WrapSizer(wx.HORIZONTAL)
        for preset_name,preset_values in QUICK_SI_PRESETS:
            pbtn=wx.Button(left,label=preset_name,style=wx.BU_EXACTFIT)
            pbtn.SetToolTip(f"Rise {preset_values['rise_ns']} ns · R_src {preset_values['source_ohm']} Ω · Z0 {preset_values['z0_ohm'] or 'geometry'}")
            pbtn.Bind(wx.EVT_BUTTON,lambda evt,n=preset_name,v=preset_values:self.apply_quick_preset(n,v))
            preset_bar.Add(pbtn,0,wx.RIGHT|wx.BOTTOM,4)
        form.Add(preset_bar,0,wx.EXPAND|wx.TOP,3)
        row('rise_ns','Driver rise time (ns)','1');row('source_ohm','Driver resistance (ohm)','20')
        pane=wx.CollapsiblePane(left,label='Line and load assumptions');details=wx.BoxSizer(wx.VERTICAL);host=pane.GetPane()
        for name,label,value in [('frequency_mhz','Frequency (MHz)','100'),('load_ohm','Load resistance (ohm; blank = open)',''),('z0_ohm','Assumed uniform Z0 (ohm; blank = geometry)',''),('epsilon_eff','Assumed effective Er (blank = stackup)','')]:row(name,label,value,parent=host,sizer=details)
        row('reference','Reference layer','Auto',['Auto']+self.engine.available_layers(),host,details)
        host.SetSizer(details);form.Add(pane,0,wx.EXPAND|wx.TOP,10);pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.FitInside(),self.Layout()))
        eye_pane=wx.CollapsiblePane(left,label='Illustrative eye (optional)');eye_form=wx.BoxSizer(wx.VERTICAL);eye_host=eye_pane.GetPane()
        self.eye_enabled=wx.CheckBox(eye_host,label='Generate ideal NRZ eye and step response')
        eye_form.Add(self.eye_enabled,0,wx.TOP,6)
        row('eye_bitrate_mbps','Bit rate (Mbps)','1000',parent=eye_host,sizer=eye_form)
        row('eye_swing_v','Source open-circuit swing (V)','1',parent=eye_host,sizer=eye_form)
        eye_host.SetSizer(eye_form);form.Add(eye_pane,0,wx.EXPAND|wx.TOP,10)
        eye_pane.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(left.FitInside(),self.Layout()))
        self.eye_enabled.Bind(wx.EVT_CHECKBOX,self.changed)
        note=wx.StaticText(left,label='Inputs are assumptions. The optional eye uses a uniform lossless line, ideal clock and resistive endpoints. No IBIS, coupling or protocol signoff.');note.Wrap(300);form.Add(note,0,wx.EXPAND|wx.TOP,10)
        run=_make_icon_button(left,'Screen selected path',art_name='run',handler=self.run,primary=True);form.Add(run,0,wx.EXPAND|wx.TOP,12)
        self.export=_make_icon_button(left,'Export local HTML report',art_name='export',handler=self.export_report);self.export.Disable();form.Add(self.export,0,wx.EXPAND|wx.TOP,6)
        self.webview_3d=_make_icon_button(left,'Open 3D WebView',art_name='preview',tooltip='Open hardware-accelerated KiCad WebView 3D with signal & return-path overlay',handler=self.open_3d_webview);form.Add(self.webview_3d,0,wx.EXPAND|wx.TOP,6)
        self.save_result_button=wx.Button(left,label='Save numerical result');self.save_result_button.Disable()
        self.save_result_button.Bind(wx.EVT_BUTTON,self.save_result);form.Add(self.save_result_button,0,wx.EXPAND|wx.TOP,6)
        open_button=wx.Button(left,label='Open saved result');open_button.Bind(wx.EVT_BUTTON,self.open_result)
        form.Add(open_button,0,wx.EXPAND|wx.TOP,6)
        left.SetSizer(form)
        workspace=wx.SplitterWindow(main,style=wx.SP_LIVE_UPDATE);workspace.SetMinimumPaneSize(160)
        self.views=wx.Notebook(workspace)
        route=wx.Panel(self.views);route_sizer=wx.BoxSizer(wx.VERTICAL);self.preview=inspector_preview(preview_class)(route);route_sizer.Add(self.preview,1,wx.EXPAND)
        self.preview.on_section=self.select_section
        self.preview.on_net=lambda net:self.set_launch_selection({'net':net,'pads':[]})
        from wayricad_runtime.board_render import extract_board
        self.preview.board_scene=extract_board(board)
        self.copper_layer_ids=[int(layer) for layer in board.GetEnabledLayers().CuStack()]
        layers=self.preview.board_scene['layers']
        layer_row=wx.BoxSizer(wx.HORIZONTAL);layer_row.Add(wx.StaticText(route,label='Copper layer'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
        self.layer_selector=wx.Choice(route,choices=['All copper']+[layers[layer] for layer in self.copper_layer_ids])
        self.layer_selector.SetSelection(0);self.layer_selector.Bind(wx.EVT_CHOICE,self.layer_changed)
        layer_row.Add(self.layer_selector,0,wx.RIGHT,8)
        layer_row.Add(wx.StaticText(route,label='Layer filters affect the PCB base and route highlights.'),0,wx.ALIGN_CENTER_VERTICAL)
        route_sizer.Add(layer_row,0,wx.EXPAND|wx.ALL,5)
        overlays=wx.BoxSizer(wx.HORIZONTAL)
        self.overlay_controls={}
        for name,label in [('show_board','PCB geometry'),('show_route','Route overlay'),('show_section','Selected sections')]:
            control=wx.CheckBox(route,label=label);control.SetValue(True);self.overlay_controls[name]=control
            control.Bind(wx.EVT_CHECKBOX,self.overlay_changed);overlays.Add(control,0,wx.RIGHT,8)
        for label,scope in [('Fit PCB','board'),('Fit route','route')]:
            button=wx.Button(route,label=label);button.Bind(wx.EVT_BUTTON,lambda event,scope=scope:self.fit_preview(scope));overlays.Add(button,0,wx.RIGHT,5)
        route_sizer.Add(overlays,0,wx.EXPAND|wx.ALL,5)
        warnings=self.preview.board_scene.get('warnings',[])
        if warnings:
            warning=wx.StaticText(route,label='PCB preview limitations: '+'; '.join(map(str,warnings)))
            warning.Wrap(650);route_sizer.Add(warning,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,5)
        from .preview_kit import add_zoom_toolbar
        add_zoom_toolbar(route,self.preview,route_sizer);route.SetSizer(route_sizer);self.views.AddPage(route,'Route')
        from .eye_ui import EyePanel
        self.eye_preview=EyePanel(self.views);self.views.AddPage(self.eye_preview,'Eye / step')
        inspector=wx.Panel(workspace);right=wx.BoxSizer(wx.VERTICAL)
        self.status=wx.StaticText(inspector,label='Choose the source and receiver, review the inputs, then screen the path.');right.Add(self.status,0,wx.EXPAND|wx.ALL,5)
        self.coverage=wx.StaticText(inspector,label='No current result. Unknown values remain unknown.');right.Add(self.coverage,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,5)
        actions=wx.BoxSizer(wx.HORIZONTAL)
        self.read_selection=wx.Button(inspector,label='Read PCB selection');self.read_selection.Bind(wx.EVT_BUTTON,self.read_pcb_selection);actions.Add(self.read_selection,0,wx.RIGHT,5)
        self.focus_selection=wx.Button(inspector,label='Focus selected section in PCB');self.focus_selection.Bind(wx.EVT_BUTTON,self.focus_pcb_selection);self.focus_selection.Disable();actions.Add(self.focus_selection,0,wx.RIGHT,5)
        right.Add(actions,0,wx.EXPAND|wx.ALL,5)
        self.inspector_split=wx.SplitterWindow(inspector,style=wx.SP_LIVE_UPDATE);self.inspector_split.SetMinimumPaneSize(80)
        self.result_tabs=wx.Notebook(self.inspector_split)
        self.results=wx.ListCtrl(self.result_tabs,style=wx.LC_REPORT);self.results.InsertColumn(0,'Measure',width=210);self.results.InsertColumn(1,'Result / evidence',width=620);self.result_tabs.AddPage(self.results,'Summary')
        self.section_table=wx.ListCtrl(self.result_tabs,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
        for index,(label,width) in enumerate([('Section',75),('Kind / layer',160),('Length (mm)',95),('Reference',140),('Model coverage',120),('Z0 (ohm)',100)]):self.section_table.InsertColumn(index,label,width=width)
        self.section_table.Bind(wx.EVT_LIST_ITEM_SELECTED,self.section_selected);self.result_tabs.AddPage(self.section_table,'Sections')
        self.finding_table=wx.ListCtrl(self.result_tabs,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
        for index,(label,width) in enumerate([('Finding',225),('Scope',150),('Missing evidence / next action',540)]):self.finding_table.InsertColumn(index,label,width=width)
        self.finding_table.Bind(wx.EVT_LIST_ITEM_SELECTED,self.finding_selected);self.result_tabs.AddPage(self.finding_table,'Findings')
        self.detail=wx.TextCtrl(self.inspector_split,value='Select a route section or finding to inspect its evidence.',style=wx.TE_MULTILINE|wx.TE_READONLY)
        self.inspector_split.SplitHorizontally(self.result_tabs,self.detail,150);self.inspector_split.SetSashGravity(.55)
        right.Add(self.inspector_split,1,wx.EXPAND);inspector.SetSizer(right)
        workspace.SplitHorizontally(self.views,inspector,340);workspace.SetSashGravity(.55)
        main.SplitVertically(left,workspace,330);main.SetSashGravity(0)
        root.Add(main,1,wx.EXPAND|wx.ALL,8);self.SetSizer(root)
        for name,control in self.fields.items():
            control.Bind(wx.EVT_COMBOBOX if isinstance(control,wx.ComboBox) else wx.EVT_TEXT,self.changed)
        self.fields['net'].Bind(wx.EVT_COMBOBOX,self.net_changed)
        selected=[];counts={}
        for fp in board.GetFootprints():
            for pad in fp.Pads():
                net=pad.GetNetname();counts[net]=counts.get(net,0)+1
                if pad.IsSelected():selected.append((net,fp.GetReference()+'.'+pad.GetNumber()))
        selected_tracks=[track.GetNetname() for track in board.GetTracks() if track.IsSelected() and track.GetNetname()]
        candidate=next((name for name in nets if counts.get(name)==2),next((name for name in nets if counts.get(name,0)>=2),nets[0] if nets else ''))
        self.fields['net'].SetValue(selected[0][0] if selected else selected_tracks[0] if selected_tracks else candidate);self.net_changed(None)
        if selected:self.set_launch_selection({'net':selected[0][0],'pads':[label for net,label in selected if net==selected[0][0]]})
        left.FitInside()
        wx.CallAfter(self.preview.fit)

    def overlay_changed(self,event):
        for name,control in self.overlay_controls.items():setattr(self.preview,name,control.GetValue())
        self.preview.Refresh()

    def layer_changed(self,event):
        if self.preview.board_scene is None:return
        selected=self.layer_selector.GetSelection()
        if selected<=0:
            self.preview.visible_layers=None;self.preview.copper_layer_name=None
        else:
            layer=self.copper_layer_ids[selected-1];name=self.preview.board_scene['layers'][layer]
            opposing='B.' if name.startswith('F.') else 'F.' if name.startswith('B.') else None
            context={key for key,label in self.preview.board_scene['layers'].items()
                     if key not in self.copper_layer_ids and (opposing is None or not label.startswith(opposing))}
            self.preview.visible_layers=context|{layer};self.preview.copper_layer_name=name
        self.preview.Refresh()

    def fit_preview(self,scope):
        self.preview.fit_scope=scope;self.preview.fit()

    def changed(self,event):
        if self.reopened:
            from wayricad_runtime.board_render import extract_board
            self.preview.board_scene=extract_board(self.board)
            self.read_selection.Enable()
        self.reopened=False;self.result_source=None;self.save_result_button.Disable()
        self.report=None;self.path=None;self.export.Disable();self.results.DeleteAllItems();self.preview.show_result(SimpleNamespace(primary=None,mate=None))
        self.sections=[];self.findings=[];self.selected_sections=[];self.preview.sections=[];self.preview.selected_sections=[]
        self.section_table.DeleteAllItems();self.finding_table.DeleteAllItems();self.focus_selection.Disable()
        self.detail.ChangeValue('Select a route section or finding after screening.');self.coverage.SetLabel('STALE / cleared: inputs changed. Rerun to review fresh evidence.')
        self.eye_preview.show_result(None)
        self.status.SetLabel('Inputs changed; run a fresh screen before exporting.')
        if event:event.Skip()

    def filter_nets(self,event=None):
        from wayricad_runtime.net_filter import filter_combo
        filter_combo(self.fields['net'],self.engine.net_names(),self.net_search.GetValue())
        self.net_changed(None)
        self.changed(None)

    def net_changed(self,event):
        pads=self.engine.pads_for_net(self.fields['net'].GetValue())
        for name in ('start','end'):self.fields[name].Clear();self.fields[name].AppendItems(pads)
        if pads:self.fields['start'].SetValue(pads[0]);self.fields['end'].SetValue(pads[-1])
        self.changed(None)

    def set_launch_selection(self,selection):
        net=selection.get('net','')
        if net not in self.engine.net_names():return
        self.net_search.ChangeValue('');self.fields['net'].Set(self.engine.net_names())
        self.fields['net'].SetValue(net);self.net_changed(None)
        pads=self.engine.pads_for_net(net);selected=[label for label in selection.get('pads',[]) if label in pads]
        if selected:self.fields['start'].SetValue(selected[0])
        if len(selected)>1:self.fields['end'].SetValue(selected[-1])
        elif selected and self.fields['end'].GetValue()==selected[0]:self.fields['end'].SetValue(next((p for p in pads if p!=selected[0]),selected[0]))

    def run(self,event):
        self.changed(None)
        try:
            self.check_snapshot()
            values={key:(float(control.GetValue()) if control.GetValue().strip() else None) for key,control in self.fields.items() if key not in ('net','start','end','reference') and (self.eye_enabled.GetValue() or not key.startswith('eye_'))}
            if self.eye_enabled.GetValue() and values['eye_bitrate_mbps'] is None:raise ValueError('Enter a positive eye bit rate.')
            with wx.BusyCursor():
                report,path=analyze(self.board,self.fields['net'].GetValue(),self.fields['start'].GetValue(),self.fields['end'].GetValue(),self.fields['reference'].GetValue(),**values)
            from .saved_result import numerical_provenance
            report=numerical_provenance(report)
            report.update(board=str(Path(self.board.GetFileName())),board_sha256=self.snapshot_sha256)
            self.report=report;self.path=path;self.preview.show_result(SimpleNamespace(primary=path,mate=None))
            pads={fp.GetReference()+'.'+pad.GetNumber():pad for fp in self.board.GetFootprints() for pad in fp.Pads() if pad.GetNetname()==path.net_name}
            self.preview.route_endpoints=[(pads[label].GetPosition().x/1e6,pads[label].GetPosition().y/1e6) for label in (path.start_pad,path.end_pad) if label in pads]
            for section in path.segments:
                if section.get('kind')=='zone' and 'start_mm' in section and 'end_mm' in section:
                    self.preview.tracks.append((*section['start_mm'],*section['end_mm'],section['layer'],0,None))
            self.preview.fit();self.preview.Refresh()
            rows=[('Line model','User assumptions' if values['z0_ohm'] is not None or values['epsilon_eff'] is not None else 'Board geometry / unresolved terms retained'),('Route',f'{path.net_name}: {path.start_pad} → {path.end_pad}'),('Length / geometry',f'{path.length_mm:.3f} mm; {path.track_count} tracks, {path.via_count} vias, {path.zone_count} zones')]
            for key,label,unit in [('delay_ns','One-way delay',' ns'),('electrical_length_deg','Electrical length',' deg'),('delay_to_rise_ratio','Delay / rise time',''),('z0_ohm','Uniform Z0',' ohm'),('source_reflection','Source reflection Γ',''),('load_reflection','Load reflection Γ',''),('first_load_step_per_source_step','First load step / source step',''),('series_match_candidate_ohm','Series-match candidate',' ohm')]:
                value=report[key];rows.append((label,'Unknown / not applicable' if value is None else f'{value:.5g}'+unit))
            rows += [('Delay basis',report['delay_source']),('Z0 basis',report['z0_source'])]+[('Review',note) for note in report['notes']]
            if 'eye' in report:
                eye=report['eye'];self.eye_preview.show_result(eye);self.views.SetSelection(1)
                if eye.get('status')=='UNAVAILABLE':rows.append(('Eye unavailable',eye['reason']))
                else:
                    rows += [('Eye center opening',f"{eye['center_opening_v']:.5g} V (sampled, ideal clock)"),('Eye sampled voltage range',f"{eye['min_v']:.5g} to {eye['max_v']:.5g} V")]
                    rows += [('Eye model',note) for note in eye['limitations']]
            for label,value in rows:index=self.results.InsertItem(self.results.GetItemCount(),label);self.results.SetItem(index,1,value)
            self.populate_inspector(report,path)
            if 'eye' in report:self.views.SetSelection(1)
            self.status.SetLabel(report['status']+' — '+report['edge_screen']);self.export.Enable();self.save_result_button.Enable()
        except Exception as exc:self.status.SetLabel(str(exc));wx.MessageBox(str(exc),'Quick SI',wx.OK|wx.ICON_ERROR,self)

    def check_snapshot(self):
        """Do not silently rehash a new file as the source of an old in-memory board."""
        if self.snapshot_sha256 is None:
            return
        source=Path(self.board.GetFileName())
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest()!=self.snapshot_sha256:
            self.changed(None)
            self.preview.board_scene=None;self.preview.empty_text='Saved PCB changed. Reopen Quick SI to load fresh geometry.';self.preview.Refresh()
            self.coverage.SetLabel('STALE: saved PCB changed. Save/refill and reopen Quick SI.')
            raise RuntimeError('Saved PCB changed since opening this snapshot. Save/refill and reopen Quick SI.')

    def populate_inspector(self,report,path):
        self.sections=list(path.segments);self.findings=list(report.get('blockers',[]))
        self.preview.sections=self.sections
        # Measured pieces retain routed arc subdivisions and zone corridors;
        # drawing only each original object's endpoint chord would hide them.
        items={str(item.m_Uuid.AsString()):item for item in path.board_items}
        self.preview.tracks=[(*section['start_mm'],*section['end_mm'],section.get('layer','unknown'),0,items.get(section.get('item_uuid')))
                             for section in self.sections if 'start_mm' in section and 'end_mm' in section]
        self.preview.fit_scope='route'
        self.preview.fit()
        self.coverage.SetLabel(coverage_text(report)+' | Saved snapshot; unsaved editor changes unverified');self.coverage.Wrap(max(300,self.GetClientSize().width-350))
        for index,section in enumerate(self.sections):
            row=self.section_table.InsertItem(index,str(index+1))
            values=[section.get('kind','unknown')+' / '+section.get('layer','unknown'),quantity(section.get('length_mm')),
                    section.get('reference_layer') or 'Unknown',section.get('status','unknown'),quantity(section.get('impedance_ohm'))]
            for column,value in enumerate(values,1):self.section_table.SetItem(row,column,value)
        for index,blocker in enumerate(self.findings):
            row=self.finding_table.InsertItem(index,blocker.get('code','REVIEW'))
            indices=blocker_section_indices(blocker,self.sections)
            scope=('Section '+', '.join(str(i+1) for i in indices)) if indices else ('No section match' if blocker.get('item_uuid') else 'Whole route')
            self.finding_table.SetItem(row,1,scope)
            self.finding_table.SetItem(row,2,blocker.get('message','')+' Next: '+blocker.get('action',''))
        if self.sections:self.select_section(0)
        elif self.findings:self.show_finding(0)
        self.Layout()

    def highlight_sections(self,indices):
        self.selected_sections=list(indices);self.preview.selected_sections=list(indices);self.preview.Refresh()
        self.focus_selection.Enable(bool(section_identifiers(self.sections,indices)) and self.editor_actions_allowed())

    def editor_actions_allowed(self):
        if not self.reopened:return True
        from .saved_result import board_matches
        return bool(self.snapshot_sha256 and self.report.get('board_sha256')==self.snapshot_sha256
                    and board_matches(self.report,self.board.GetFileName()))

    def select_section(self,index):
        if self.report is None or not 0<=index<len(self.sections):return
        self.highlight_sections([index]);self.result_tabs.SetSelection(1)
        self._selecting=True
        try:
            selected=self.section_table.GetFirstSelected()
            if selected!=-1 and selected!=index:self.section_table.Select(selected,False)
            self.section_table.Select(index);self.section_table.EnsureVisible(index)
        finally:self._selecting=False
        related=[blocker for blocker in self.findings if index in blocker_section_indices(blocker,self.sections)]
        self.detail.ChangeValue(section_details(self.sections[index],index,related,self.report))
        self.views.SetSelection(0)

    def section_selected(self,event):
        if not self._selecting:self.select_section(event.GetIndex())

    def show_finding(self,index):
        if self.report is None or not 0<=index<len(self.findings):return
        finding=self.findings[index];indices=blocker_section_indices(finding,self.sections)
        self.highlight_sections(indices)
        scope='Sections '+', '.join(str(i+1) for i in indices) if indices else 'Whole route; no exact section is identified.'
        details=[finding.get('code','REVIEW')+': '+finding.get('message',''),scope,'Next: '+finding.get('action','')]
        if indices:details+=['',section_details(self.sections[indices[0]],indices[0],[finding],self.report)]
        self.detail.ChangeValue('\n'.join(details));self.views.SetSelection(0)

    def finding_selected(self,event):
        self.show_finding(event.GetIndex())

    def focus_pcb_selection(self,event):
        if self.report is None:return
        if not self.editor_actions_allowed():
            self.status.SetLabel('Saved result does not match this PCB; local navigation remains available.');return
        identifiers=section_identifiers(self.sections,self.selected_sections)
        if not identifiers:return
        try:
            self.check_snapshot()
            from .origin_selection import select_origin
            count=select_origin(self.board,identifiers,expected_sha256=self.snapshot_sha256,focus=True)
            self.status.SetLabel(f'Selected {count} reviewed PCB object(s); requested focus in the originating editor.')
        except Exception as exc:self.status.SetLabel('PCB focus unavailable: '+str(exc))

    def read_pcb_selection(self,event):
        if not self.editor_actions_allowed():
            self.status.SetLabel('Saved result does not match this PCB; local navigation remains available.');return
        try:
            self.check_snapshot()
            from .origin_selection import selected_origin_ids
            identifiers=selected_origin_ids(self.board,expected_sha256=self.snapshot_sha256)
            wanted={str(value).casefold() for value in identifiers}
            indices=section_indices_for_ids(self.sections,identifiers)
            if indices:
                self.select_section(indices[0]);self.highlight_sections(indices)
                self.status.SetLabel(f'PCB selection matches {len(indices)} route section(s). First match shown in the inspector.')
                return
            # Read exact saved object IDs to seed setup; never infer by proximity.
            nets=set();pads=[]
            for footprint in self.board.GetFootprints():
                for pad in footprint.Pads():
                    if str(pad.m_Uuid.AsString()).casefold() in wanted:
                        nets.add(pad.GetNetname());pads.append(footprint.GetReference()+'.'+pad.GetNumber())
            for item in self.board.GetTracks():
                if str(item.m_Uuid.AsString()).casefold() in wanted:nets.add(item.GetNetname())
            nets.discard('')
            if len(nets)==1:
                self.set_launch_selection({'net':next(iter(nets)),'pads':pads})
                self.status.SetLabel('PCB selection loaded into setup. Review endpoints and screen the path.')
            else:self.status.SetLabel('PCB selection has no exact route match or does not identify one saved signal net.')
        except Exception as exc:self.status.SetLabel('Read PCB selection unavailable: '+str(exc))

    def apply_quick_preset(self, name, values):
        for key, value in values.items():
            if key in self.fields:
                self.fields[key].SetValue(str(value))
        self.status.SetLabel(f"Preset applied: {name} (rise {values['rise_ns']} ns, R_src {values['source_ohm']} Ω, Z0 {values['z0_ohm'] or 'geometry'}).")

    def open_3d_webview(self, _event=None):
        board_path = None
        if getattr(self, 'reopened', False) and isinstance(getattr(self, 'report', None), dict):
            board_path = self.report.get('board') or None
        if not board_path:
            board_path = getattr(self, 'board_path', None)
        if not board_path and hasattr(self, 'board') and hasattr(self.board, 'GetFileName'):
            board_path = self.board.GetFileName()
        if not board_path:
            wx.MessageBox('Save the PCB file before opening 3D WebView.', 'WayriCAD Quick SI', wx.OK | wx.ICON_INFORMATION, self)
            return
        try:
            from wayricad_runtime.analysis_results import archive_result
            from wayricad_runtime.webview_3d import open_3d_analysis_window
            payload = None
            if getattr(self, 'report', None):
                try:
                    payload = dict(archive_result(self.report, 'quick_si'))
                except Exception:
                    payload = dict(self.report)
                payload['sections'] = list(self.sections)
                payload['findings'] = list(self.findings)
            net_control = self.fields.get('net')
            net_name = net_control.GetValue() if net_control is not None else ''
            badges = {
                'Signal Net': net_name,
                'Status': (self.report or {}).get('status', 'Preview'),
                'Mode': 'Signal & Return-Path 3D',
            }
            open_3d_analysis_window(self, board_path=board_path, result_payload=payload,
                                    title='WayriCAD Quick SI — 3D KiCad WebView', profile_badges=badges)
        except Exception as exc:
            wx.MessageBox(str(exc), 'WayriCAD Quick SI 3D WebView', wx.OK | wx.ICON_ERROR, self)

    def export_report(self,event):
        if self.report is None:return
        try:
            if not self.reopened:self.check_snapshot()
        except Exception as exc:self.status.SetLabel(str(exc));return
        source=self.result_source or Path(self.board.GetFileName())
        with wx.FileDialog(self,'Export Quick SI report',defaultDir=str(source.parent),defaultFile=source.stem+'-quick-si.html',wildcard='HTML report (*.html)|*.html',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            try:
                if self.report.get('schema')=='wayricad.illustrative-eye/v1':
                    from .eye_view import standalone_html
                    rendered=standalone_html(self.report)
                else:rendered=html_report(self.report)
                from .cli import write_paired_report
                write_paired_report(dialog.GetPath(),self.report,source,lambda report:rendered)
            except Exception as exc:wx.MessageBox(str(exc),'Report export failed',wx.OK|wx.ICON_ERROR,self)

    def save_result(self,event):
        if self.report is None:return
        source=self.result_source or Path(self.board.GetFileName())
        with wx.FileDialog(self,'Save complete Quick SI result',defaultFile=source.stem+'-quick-si.json',wildcard='JSON result (*.json)|*.json',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            try:
                if not self.reopened:self.check_snapshot()
                from .cli import save_numerical_result
                save_numerical_result(dialog.GetPath(),self.report,source)
            except Exception as exc:wx.MessageBox(str(exc),'Result save failed',wx.OK|wx.ICON_ERROR,self)

    def open_result(self,event):
        with wx.FileDialog(self,'Open saved Quick SI result',wildcard='JSON result (*.json)|*.json',style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            try:
                from wayricad_runtime.analysis_results import load_result
                self.show_saved_result(load_result(dialog.GetPath(),tool='quick_si'),dialog.GetPath())
            except Exception as exc:wx.MessageBox(str(exc),'Result open failed',wx.OK|wx.ICON_ERROR,self)

    def show_saved_result(self,report,source):
        """Display stored route/eye samples; never call a measurement or solver."""
        from .saved_result import restored_path
        if report.get('schema') not in ('wayricad.quick-si/v1','wayricad.illustrative-eye/v1'):
            raise ValueError('Open route or illustrative eye results here; use the CLI for suite/network reports.')
        self.changed(None);self.report=report;self.path=restored_path(report)
        self.reopened=True;self.result_source=Path(source)
        self.preview.board_scene=None;self.preview.visible_layers=None;self.preview.copper_layer_name=None
        self.layer_selector.SetSelection(0)
        if self.path is not None:
            self.preview.show_result(SimpleNamespace(primary=self.path,mate=None))
            self.populate_inspector(report,self.path)
        for key in ('status','delay_ns','z0_ohm','source_reflection','load_reflection','center_opening_v'):
            if key in report:
                row=self.results.InsertItem(self.results.GetItemCount(),key)
                self.results.SetItem(row,1,quantity(report[key]))
        eye=report if report.get('schema')=='wayricad.illustrative-eye/v1' else report.get('eye')
        self.eye_preview.show_result(eye)
        if eye:self.views.SetSelection(1)
        self.coverage.SetLabel('Reopened stored numerical evidence; no PCB read or solver run. '+coverage_text(report) if self.path else 'Reopened illustrative eye; no PCB provenance claimed.')
        self.status.SetLabel('Saved result: '+report.get('status','UNKNOWN'))
        self.export.Enable();self.save_result_button.Enable()
        self.read_selection.Enable(self.editor_actions_allowed())
        self.preview.Refresh()

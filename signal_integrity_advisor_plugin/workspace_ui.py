"""Viewport-first Quick SI controls without changing analysis state."""
import wx


class Workspace:
    """Keep setup, results and file actions reachable beside the full-size route."""
    def __init__(self, panel, inputs, form, view_host, layout):
        self.panel, self.inputs, self.view_host = panel, inputs, view_host
        inputs.SetMinSize((1,1));inputs.SetScrollRate(10,12)
        self.input_width = panel.FromDIP(330)
        self.result_height = panel.FromDIP(200)
        self.focused = False
        self.saved_visibility = (False, False)
        header = wx.Panel(panel)
        row = wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
        self.setup = self._button(header, row, 'Setup', self.toggle_setup, toggle=True,
                                  tip='Show editable inputs, returns, IBIS models and multi-net studies')
        for control, label in ((panel.setup_button, 'Set up path…'),
                               (panel.run_button, 'Run SI'), (panel.cancel_button, 'Cancel')):
            form.Detach(control); control.Reparent(header); control.SetLabel(label)
            control.SetMinSize((-1, header.FromDIP(28)))
            row.Add(control, 0, wx.RIGHT | wx.BOTTOM, 5)
        panel.run_button.SetBitmap(wx.ArtProvider.GetBitmap(wx.ART_GO_FORWARD, wx.ART_BUTTON, (16,16)))
        self.details = self._button(header, row, 'Details', self.toggle_details, toggle=True,
                                    tip='Show or hide the complete results and evidence table')
        self.fit = self._button(header, row, 'Fit', self.fit_view, tip='Fit the route to its original extents')
        self.focus = self._button(header, row, 'Focus view', self.focus_view, toggle=True,
                                  tip='Temporarily hide panels; restore their previous sizes and visibility')
        self.pcb = self._button(header,row,'PCB',self.show_pcb,
                               tip='Read the originating editor selection or select this route and return nets')
        self.use_selection = self._button(header,row,'Use PCB selection',panel.use_pcb_selection,
                                         tip='Read the exact selected net and pads from the originating editor')
        self.follow = wx.CheckBox(header,label='Follow PCB')
        from wayricad_runtime.context import LaunchContext
        self.origin=LaunchContext.capture()
        self.can_navigate=panel.native_editor or bool(self.origin.socket and self.origin.token)
        self.follow.Enable(self.can_navigate and panel.saved_board)
        self.follow.SetValue(self.follow.IsEnabled())
        self.use_selection.Enable(self.can_navigate)
        if not self.can_navigate:
            self.use_selection.SetToolTip('Launch Quick SI from the originating PCB Editor to use its selection.')
        self.follow.SetToolTip('Highlight exact selected copper on the displayed route. Use PCB selection to change the setup.')
        row.Add(self.follow,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT|wx.BOTTOM,5)
        self.files = self._button(header, row, 'Files', self.show_files,
                                  tip='Save/load setup or results; export reports, Blender or a KiCad circuit')
        self.channel = self._button(header, row, 'Lossy channel…', panel.open_channel,
                                    tip='Model a saved copper channel with explicit series component pads.')
        self.channel.Enable(panel.saved_board)
        self._button(header, row, 'Help', self.show_help)
        header.SetSizer(row)
        layout.Add(header, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        summary_row = wx.BoxSizer(wx.HORIZONTAL)
        self.summary = wx.StaticText(panel, style=wx.ST_ELLIPSIZE_MIDDLE)
        self.summary.SetMinSize((1,-1))
        summary_row.Add(self.summary,1,wx.ALIGN_CENTER_VERTICAL)
        self.live_analysis=wx.CheckBox(panel,label='Live net analysis')
        self.live_analysis.Show(panel.native_editor or (self.can_navigate and panel.saved_board))
        self.live_analysis.SetToolTip(
            'Run SI once, then refresh the electrical screen after an edit in this PCB Editor.'
            if panel.native_editor else
            'Run SI once, then rerun this path after a change to signal or return copper in the originating PCB Editor.')
        self.live_analysis.Bind(wx.EVT_CHECKBOX,panel.toggle_live_analysis)
        summary_row.Add(self.live_analysis,0,wx.ALIGN_CENTER_VERTICAL|wx.LEFT,12)
        self.live_geometry = wx.CheckBox(panel, label='Geometry only')
        self.live_geometry.Hide()
        self.live_geometry.SetToolTip('Watch track length, width and vias without taking electrical snapshots.')
        self.live_geometry.Bind(wx.EVT_CHECKBOX, panel.toggle_live_analysis)
        summary_row.Add(self.live_geometry, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)
        layout.Add(summary_row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
        from .live_feedback_ui import LiveFeedbackBar
        self.live_feedback = LiveFeedbackBar(panel, self.show_live_findings)
        layout.Add(self.live_feedback, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        panel.results.Bind(wx.EVT_LIST_ITEM_SELECTED, self.select_live_finding)
        panel.results.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.locate_live_finding)
        # These existing controllers own enable/disable and error handling.
        # Their commands stay visible in Files instead of consuming the sidebar.
        for control in (panel.export, panel.blender, panel.export_circuit_button, panel.copy_circuit_button,
                        panel.select_route_button,panel.select_returns_button,panel.read_selection_button):
            form.Detach(control); control.Hide()
        for controller in (panel.project_setup,panel.project_results):
            controller.save.Hide();controller.load.Hide()
        panel.results_splitter.Initialize(view_host);panel.results.Hide()
        panel.workspace_splitter.Initialize(panel.results_splitter);inputs.Hide()
        panel.workspace_splitter.SetMinimumPaneSize(panel.FromDIP(220))
        panel.workspace_splitter.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGING,self.limit_setup)
        panel.workspace_splitter.Bind(wx.EVT_SIZE,self.resized)
        panel.results_splitter.Bind(wx.EVT_SIZE,self.resized)
        self.refresh_summary()
        from wayricad_runtime.selection_follow import SelectionFollower
        self._selection_reader=None
        self._follow_ids=()
        self.selection_follower=SelectionFollower(panel,self.follow,lambda:self._selection_reader.read(),
            self.highlight_pcb_selection,
            lambda: not (panel._closed or panel._busy or panel._navigation_busy
                         or panel._circuit_busy or panel._source_dirty)
                    and bool(self._selection_reader and self._selection_reader.available),
            self._follow_failed,include_empty=True)
        self.follow.Bind(wx.EVT_CHECKBOX,self._clear_when_disabled)
        self.reset_selection_source()

    def highlight_pcb_selection(self, identifiers):
        self._follow_ids=tuple(identifiers)
        show=getattr(self.panel.preview,'set_editor_selection',None)
        if show is not None:show(self._follow_ids)

    def _clear_when_disabled(self,event):
        if not self.follow.GetValue():self.highlight_pcb_selection(())
        event.Skip()

    def reset_selection_source(self):
        from pathlib import Path
        from wayricad_runtime.analysis_selection import SavedSelectionReader
        board_path=self.panel.board.GetFileName()
        if self.panel.saved_board and self.can_navigate and board_path:
            path=Path(board_path).resolve()
            fingerprint=self.panel._source_fingerprints.get(str(path))
            self._selection_reader=SavedSelectionReader(path,expected_sha256=fingerprint,
                expected_fingerprints=self.panel._source_fingerprints,launch_context=self.origin)
        else:
            self._selection_reader=None
        self.selection_follower.state.reset()
        self.highlight_pcb_selection(())

    def _follow_failed(self,error):
        from wayricad_runtime.analysis_selection import SavedSelectionChanged
        from wayricad_runtime.context import redact_error
        if isinstance(error,SavedSelectionChanged):
            self.follow.SetValue(True)
            self.panel._saved_source_changed()
            refresh=getattr(self.panel,'_source_refresh',None)
            if refresh is not None:
                refresh.state.pending=True
        else:
            self.highlight_pcb_selection(())
            self.panel.status.SetLabel('PCB follow paused: '+redact_error(error))

    @staticmethod
    def _button(parent, row, label, callback, *, toggle=False, tip=''):
        control=(wx.ToggleButton if toggle else wx.Button)(parent,label=label,style=wx.BU_EXACTFIT)
        control.SetMinSize((-1,parent.FromDIP(28)))
        if tip:control.SetToolTip(tip)
        control.Bind(wx.EVT_TOGGLEBUTTON if toggle else wx.EVT_BUTTON,callback)
        row.Add(control,0,wx.RIGHT|wx.BOTTOM,5)
        return control

    def refresh_summary(self):
        values={key:self.panel.fields[key].GetValue() for key in ('net','start','end')}
        from .result_feedback import summary_text
        live=self.panel._analysis_board is not None
        message,tooltip=summary_text(values,self.panel.report,saved_board=self.panel.saved_board and not live)
        if live:
            message+=' · Live editor preview'
            tooltip+='\nLive editor preview. Turn off Live net analysis and run against the saved PCB to export.'
        self.summary.SetLabel(message);self.summary.SetToolTip(tooltip)

    def live_state(self, state, explanation=None, *, clear=False):
        enabled = self.live_analysis.IsShown() and self.live_analysis.GetValue()
        if clear:
            self.live_feedback.clear()
        self.live_feedback.set_state(state, explanation)
        self.live_feedback.Show(enabled)
        if state != "current":
            self._mark_finding(None)
        self.panel.Layout()

    def _mark_finding(self, finding):
        mark = getattr(self.panel.preview, "set_finding", None)
        if mark is not None:
            mark(finding)

    def show_live_findings(self, event=None):
        if not self.live_feedback.findings or not self.live_feedback.is_current:
            return
        self.toggle_details(show=True)
        table = self.panel.results
        table.Select(0)
        table.Focus(0)
        table.EnsureVisible(0)
        self._mark_finding(self.live_feedback.findings[0])
        table.SetFocus()

    def select_live_finding(self, event):
        finding = self.live_feedback.finding(event.GetIndex())
        self._mark_finding(finding)
        table = self.panel.results
        if finding:
            message = table.GetItemText(event.GetIndex(), 1)
            hint = "\nDouble-click to select the finding copper in PCB Editor." if finding.get("item_uuid") else ""
            table.SetToolTip(message + hint)
        else:
            table.SetToolTip("")
        event.Skip()

    def locate_live_finding(self, event):
        finding = self.live_feedback.finding(event.GetIndex())
        if finding and finding.get("item_uuid"):
            self.panel._navigate_route_items([finding["item_uuid"]])
        event.Skip()

    def setup_limit(self):
        width=self.panel.workspace_splitter.GetClientSize().width
        return max(self.panel.FromDIP(220),round(width*.3))

    def toggle_setup(self,event=None,*,show=None):
        split=self.panel.workspace_splitter;current=split.IsSplit()
        show=not current if show is None else bool(show)
        if show and not current:
            self.inputs.Show()
            split.SplitVertically(self.inputs,self.panel.results_splitter,min(self.input_width,self.setup_limit()))
            self.inputs.Layout();self.inputs.FitInside()
        elif current and not show:
            self.input_width=split.GetSashPosition();split.Unsplit(self.inputs)
        self.setup.SetValue(show);self.panel.Layout()
        self.panel.preview.Refresh()

    def details_limit(self):
        height=self.panel.results_splitter.GetClientSize().height
        return max(self.panel.FromDIP(120),round(height*.28))

    def toggle_details(self,event=None,*,show=None):
        split=self.panel.results_splitter;current=split.IsSplit()
        show=not current if show is None else bool(show)
        if show and not current:
            self.panel.results.Show()
            height=split.GetClientSize().height
            wanted=min(self.result_height,self.details_limit())
            split.SplitHorizontally(self.view_host,self.panel.results,height-wanted-split.GetSashSize())
            split.SetSashGravity(1.)
        elif current and not show:
            self.result_height=split.GetClientSize().height-split.GetSashPosition()
            split.Unsplit(self.panel.results)
        self.details.SetValue(show);self.panel.Layout()
        self.panel.preview.Refresh()

    def focus_view(self,event=None):
        if not self.focused:
            self.saved_visibility=(self.panel.workspace_splitter.IsSplit(),self.panel.results_splitter.IsSplit())
            self.toggle_setup(show=False);self.toggle_details(show=False)
            self.focused=True;self.focus.SetLabel('Restore panels')
        else:
            self.toggle_setup(show=self.saved_visibility[0]);self.toggle_details(show=self.saved_visibility[1])
            self.focused=False;self.focus.SetLabel('Focus view')
        from wayricad_runtime.visual_feedback import decorate_button
        decorate_button(self.focus,role='focus')
        self.focus.SetValue(self.focused);self.panel.Layout()

    def fit_view(self,event=None):
        if self.panel.views.GetSelection()==0:self.panel.preview.fit()
        else:self.panel.eye_preview.Refresh()  # Eye/step already fits the available panel.

    def limit_setup(self,event):
        event.SetSashPosition(min(event.GetSashPosition(),self.setup_limit()));event.Skip()

    def resized(self,event):
        if not getattr(self,'_resize_pending',False):
            self._resize_pending=True
            wx.CallAfter(self._limit_after_layout)
        event.Skip()

    def _limit_after_layout(self):
        self._resize_pending=False
        if not self.panel or self.panel.IsBeingDeleted():return
        split=self.panel.workspace_splitter
        if split.IsSplit() and split.GetSashPosition()>self.setup_limit():
            split.SetSashPosition(self.setup_limit())
        results = self.panel.results_splitter
        if results.IsSplit():
            minimum = results.GetClientSize().height - results.GetSashSize() - self.details_limit()
            if results.GetSashPosition() < minimum:
                results.SetSashPosition(minimum)

    def show_help(self,event=None):
        from .help_utils import open_help
        open_help(self.panel)

    def show_files(self,event=None):
        panel=self.panel
        choices=[('Save setup…',panel.project_setup.on_save,None),('Load setup…',panel.project_setup.on_load,None),
                 ('Save results…',panel.project_results.on_save,None),('Load results…',panel.project_results.on_load,None),
                 ('Export HTML / PDF report…',panel.export_report,panel.export),
                 ('Export to Blender…',panel.export_blender,panel.blender),
                 ('Export KiCad circuit…',lambda event:panel._start_circuit_export(False),panel.export_circuit_button),
                 ('Copy KiCad circuit…',lambda event:panel._start_circuit_export(True),panel.copy_circuit_button)]
        with wx.Menu() as menu:
            for label,callback,control in choices:
                item=menu.Append(wx.ID_ANY,label)
                if control is not None:item.Enable(control.IsEnabled())
                menu.Bind(wx.EVT_MENU,callback,id=item.GetId())
            self.files.PopupMenu(menu)

    def show_pcb(self,event=None):
        panel=self.panel
        with wx.Menu() as menu:
            choices=[('Use PCB selection',panel.use_pcb_selection,panel.read_selection_button),
                     ('Use selected pad as Source',lambda event:panel._navigate('read:start'),panel.read_selection_button),
                     ('Use selected pad as Receiver',lambda event:panel._navigate('read:end'),panel.read_selection_button),
                     ('Choose net on board…',panel.select_board_net,None),
                     ('Select route in PCB',panel.select_route_in_pcb,panel.select_route_button),
                     ('Select return nets in PCB',panel.select_returns_in_pcb,panel.select_returns_button)]
            for label,callback,control in choices:
                item=menu.Append(wx.ID_ANY,label)
                if control is not None:item.Enable(control.IsEnabled())
                menu.Bind(wx.EVT_MENU,callback,id=item.GetId())
            if panel.saved_board:
                item=menu.Append(wx.ID_ANY,'Refresh saved PCB')
                item.Enable(not (panel._busy or panel._reloading))
                menu.Bind(wx.EVT_MENU,panel.reload_saved_pcb,id=item.GetId())
            self.pcb.PopupMenu(menu)

"""Minimal native UI: choose scope, preview, apply; details stay on demand."""
from pathlib import Path
from copy import deepcopy
from .options_ui import OptionsDialog
import pcbnew
import wx
from .placement import DEFAULTS, plan, apply, text_geometry, polygons, item_id, _net_ownership, _state, _texts, fingerprint, board_identity
try:
    from .wayricad_runtime.layout import bind_viewport_focus
    from .wayricad_runtime.editor_refresh import SavedBoardRefresh, source_stamp
except ImportError:
    from wayricad_runtime.layout import bind_viewport_focus
    from wayricad_runtime.editor_refresh import SavedBoardRefresh, source_stamp


class LabelPreview(wx.Panel):
    def __init__(self,parent,board):
        self.source_guard=lambda:True
        super().__init__(parent,style=wx.BORDER_SIMPLE)
        self._geometry_plan=None;self._glyphs={};self.board=board;self.preview=None;self.back=False;self.zoom=1.;self.pan=[0.,0.];self.drag=None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetToolTip('Wheel: zoom. Drag: pan. Double-click: fit. Boxes show checked native text envelopes; teal marks proposed labels and guides.')
        self.Bind(wx.EVT_PAINT,self.paint);self.Bind(wx.EVT_SIZE,lambda e:(self.Refresh(),e.Skip()))
        self.Bind(wx.EVT_MOUSEWHEEL,self.wheel);self.Bind(wx.EVT_LEFT_DOWN,self.down)
        self.Bind(wx.EVT_LEFT_UP,self.up);self.Bind(wx.EVT_MOTION,self.motion)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST,lambda e:setattr(self,'drag',None))
        self.Bind(wx.EVT_LEFT_DCLICK,self.fit)
    def fit(self,event=None):self.zoom=1.;self.pan=[0.,0.];self.Refresh()
    def wheel(self,event):self.zoom=max(.2,min(20,self.zoom*(1.2 if event.GetWheelRotation()>0 else 1/1.2)));self.Refresh()
    def down(self,event):self.drag=event.GetPosition();self.CaptureMouse()
    def up(self,event):
        self.drag=None
        if self.HasCapture():self.ReleaseMouse()
    def motion(self,event):
        if self.drag is not None and event.Dragging():
            point=event.GetPosition();self.pan[0]+=point.x-self.drag.x;self.pan[1]+=point.y-self.drag.y;self.drag=point;self.Refresh()
    def paint(self,event):
        self.draw(wx.AutoBufferedPaintDC(self),self.GetClientSize())
    def draw(self,dc,size):
        dc.SetBackground(wx.Brush('#f3f7f8'));dc.Clear()
        if not self.source_guard():
            dc.DrawText('The originating board was closed or replaced. Reopen this plugin.',12,12);return
        box=self.board.GetBoardEdgesBoundingBox();w,h=size
        if box.GetWidth()<=0 or box.GetHeight()<=0:return
        inset=min(self.FromDIP(44),max(self.FromDIP(16),min(w,h)*.075))
        scale=min(max(1,w-inset)/box.GetWidth(),max(1,h-inset)/box.GetHeight())*self.zoom
        cx=(box.GetLeft()+box.GetRight())/2;cy=(box.GetTop()+box.GetBottom())/2
        def point(x,y):return (round(w/2+(-1 if self.back else 1)*(x-cx)*scale+self.pan[0]),round(h/2+(y-cy)*scale+self.pan[1]))
        def rectangle(b,colour,fill=None):
            a=point(b.GetLeft(),b.GetTop());z=point(b.GetRight(),b.GetBottom())
            dc.SetPen(wx.Pen(colour,1));dc.SetBrush(wx.Brush(fill) if fill else wx.TRANSPARENT_BRUSH)
            dc.DrawRectangle(min(a[0],z[0]),min(a[1],z[1]),max(1,abs(z[0]-a[0])),max(1,abs(z[1]-a[1])))
        outline=pcbnew.SHAPE_POLY_SET()
        if self.board.GetBoardPolygonOutlines(outline,False):
            dc.SetPen(wx.Pen('#405665',2));dc.SetBrush(wx.TRANSPARENT_BRUSH)
            for i in range(outline.OutlineCount()):
                ring=outline.COutline(i);dc.DrawLines([point(ring.CPoint(j).x,ring.CPoint(j).y) for j in range(ring.PointCount())]+[point(ring.CPoint(0).x,ring.CPoint(0).y)])
                for k in range(outline.HoleCount(i)):
                    ring=outline.CHole(i,k);dc.DrawLines([point(ring.CPoint(j).x,ring.CPoint(j).y) for j in range(ring.PointCount())]+[point(ring.CPoint(0).x,ring.CPoint(0).y)])
        gc=wx.GraphicsContext.Create(dc)
        if self._geometry_plan is not self.preview:
            self._glyphs={};self._geometry_plan=self.preview
        def draw_native(text,state,colour):
            if not gc:return
            key=(item_id(text),text.GetShownText(False),state)
            if key not in self._glyphs:
                _,shape=text_geometry(text,state,pcbnew)
                self._glyphs[key]=polygons(shape)
            gc.SetPen(wx.TRANSPARENT_PEN);gc.SetBrush(wx.Brush(colour))
            path=gc.CreatePath()
            for outer,holes in self._glyphs[key]:
                for ring in [outer,*holes]:
                    if not ring:continue
                    path.MoveToPoint(*point(*ring[0]))
                    for vertex in ring[1:]:path.AddLineToPoint(*point(*vertex))
                    path.CloseSubpath()
            gc.DrawPath(path,wx.ODDEVEN_RULE)
        silk=pcbnew.B_SilkS if self.back else pcbnew.F_SilkS
        mask=pcbnew.B_Mask if self.back else pcbnew.F_Mask
        moving={item_id(c.item) for c in self.preview.changes} if self.preview else set()
        unresolved=getattr(self.preview,'unresolved_ids',set()) if self.preview else set()
        if self.preview:
            moving.update(key for c in self.preview.changes for key in getattr(c,'suppressed_item_ids',()))
        for drawing in self.board.GetDrawings():
            if drawing.GetLayer()==silk and isinstance(drawing,pcbnew.PCB_SHAPE) and drawing.GetShape()==pcbnew.SHAPE_T_SEGMENT:
                dc.SetPen(wx.Pen('#82969d',max(1,round(drawing.GetWidth()*scale))));a,b=drawing.GetStart(),drawing.GetEnd();dc.DrawLine(*point(a.x,a.y),*point(b.x,b.y))
            if drawing.GetLayer()==silk and isinstance(drawing,pcbnew.PCB_TEXT) and item_id(drawing) not in moving:
                colour='#c52c36' if item_id(drawing) in unresolved else '#82969d'
                rectangle(drawing.GetBoundingBox(),colour);draw_native(drawing,_state(drawing),colour)
        for fp in self.board.GetFootprints():
            if fp.IsFlipped()==self.back:
                hull=fp.GetBoundingHull()
                dc.SetPen(wx.Pen('#9babb2'));dc.SetBrush(wx.TRANSPARENT_BRUSH)
                for i in range(hull.OutlineCount()):
                    ring=hull.COutline(i);pts=[point(ring.CPoint(j).x,ring.CPoint(j).y) for j in range(ring.PointCount())]
                    if pts:dc.DrawLines(pts+[pts[0]])
            for pad in fp.Pads():
                if pad.IsOnLayer(mask):rectangle(pad.GetBoundingBox(),'#ad8639','#e8d5a6')
            for text in [*fp.GetFields(),*[g for g in fp.GraphicalItems() if isinstance(g,pcbnew.PCB_TEXT)]]:
                if text.GetLayer()==silk and text.IsVisible() and item_id(text) not in moving:
                    colour='#c52c36' if item_id(text) in unresolved else '#82969d'
                    rectangle(text.GetBoundingBox(),colour);draw_native(text,_state(text),colour)
        if self.preview:
            for change in self.preview.changes:
                if change.item.GetLayer()!=silk:continue
                rectangle(change.box,'#008a7d','#e2f4ef')
                draw_native(getattr(change,'preview_item',None) or change.item,change.after,'#00685f')
                guide=getattr(change,'leader_path',())
                if not guide and change.leader:
                    x1,y1,x2,y2,stroke,layer=change.leader;guide=((x1,y1),(x2,y2))
                if guide:
                    stroke=change.leader[4] if change.leader else change.thickness
                    dc.SetPen(wx.Pen('#008a7d',max(1,round(stroke*scale))))
                    for a,b in zip(guide,guide[1:]):dc.DrawLine(*point(*a),*point(*b))
        if gc:gc.Flush()
        dc.SetFont(wx.Font(wx.FontInfo(10)));dc.SetTextForeground('#405665')
        dc.DrawText('Bottom view' if self.back else 'Top view',12,10)
        dc.DrawText('Teal: checked labels / guides    Red: unresolved originals    Gold: pads    Grey: preserved text',12,h-25)


class SilkscreenFrame(wx.Frame):
    def __init__(self,parent,board,board_guard=None):
        self.board_guard=board_guard or (lambda:True)
        super().__init__(parent,title='WayriCAD Silkscreen Label Placer',size=(1100,760))
        self.SetMinSize((850,600));self.board=board;self.settings=deepcopy(DEFAULTS);self.preview=None;self.transactions=[];self.redos=[]
        self.busy=False;self._detail_ids={};self._editor_selection=None
        # Preserve existing net-label presentation when reopening the tool.
        # Only infer exact owned references; do not guess the previous scope.
        try:owned=_net_ownership(board,pcbnew)
        except ValueError:owned={}  # Preview reports invalid ownership before writes.
        if owned:
            escape=lambda ref:''.join({'*':'[*]','?':'[?]','[':'[[]',']':'[]]'}.get(c,c) for c in ref)
            self.settings['testpoint_net_names']=True
            self.settings['testpoint_pattern']=','.join(escape(row[0].GetText()) for _,row in sorted(owned.items()))
        panel=wx.Panel(self);root=wx.BoxSizer(wx.VERTICAL)
        root.AddSpacer(self.FromDIP(8))
        row=wx.BoxSizer(wx.HORIZONTAL);row.Add(wx.StaticText(panel,label='Place labels for'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        self.scope=wx.Choice(panel,choices=['All eligible references','Problem references only','Selected references'])
        selected=any(f.IsSelected() or any(p.IsSelected() for p in f.Pads()) for f in board.GetFootprints())
        self.scope.SetSelection(2 if selected else 0)
        self.scope.SetToolTip('All eligible references checks both sides. Problem references limits work to labels the planner flags. Selected references includes selected footprints and footprints containing selected pads.')
        row.Add(self.scope,0,wx.RIGHT,10)
        self.text_scope=wx.Choice(panel,choices=['References only (R1, C1…)','Custom text selection (Options)'])
        self.text_scope.SetSelection(0)
        self.text_scope.SetToolTip('References only preserves manually entered board text, footprint text and value fields. They still block placement. Custom selection uses the text categories in Options.')
        options=wx.Button(panel,label='Options…');row.Add(options,0)
        row.AddStretchSpacer();self.side=wx.Choice(panel,choices=['Top view','Bottom view']);self.side.SetSelection(0);row.Add(self.side,0,wx.RIGHT,8)
        fit=wx.Button(panel,label='Fit',size=(55,-1));row.Add(fit,0,wx.RIGHT,6)
        self.viewport_focus=focus=wx.ToggleButton(panel,label='Focus view',style=wx.BU_EXACTFIT)
        row.Add(focus,0)
        root.Add(row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        text_row=wx.BoxSizer(wx.HORIZONTAL)
        text_row.Add(wx.StaticText(panel,label='Text to arrange'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        text_row.Add(self.text_scope,0,wx.RIGHT,8)
        root.Add(text_row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,12)
        self.review_splitter=wx.SplitterWindow(panel,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.canvas=LabelPreview(self.review_splitter,board);self.canvas.source_guard=self.board_guard;self.canvas.SetMinSize((280,180))
        self.review_splitter.Initialize(self.canvas);self.review_splitter.SetMinimumPaneSize(100);self.review_splitter.SetSashGravity(1)
        root.Add(self.review_splitter,1,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        self.status=wx.StaticText(panel,label='Preview visible reference labels. Hidden and locked items stay untouched.');root.Add(self.status,0,wx.EXPAND|wx.ALL,12)
        self.details=wx.CollapsiblePane(panel,label='Review details');self.list=wx.ListCtrl(self.review_splitter,style=wx.LC_REPORT)
        self.list.InsertColumn(0,'Label',width=150);self.list.InsertColumn(1,'Result',width=730);self.list.SetMinSize((180,100))
        self.list.Hide();self.details.GetPane().SetSizer(wx.BoxSizer(wx.VERTICAL));root.Add(self.details,0,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        bind_viewport_focus(focus, ((self.review_splitter,self.list),),panel_controls=(self.details,))
        self.details.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,self.toggle_details)
        self.list.Bind(wx.EVT_MOTION,self.detail_tooltip)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED,self.locate_label)
        buttons=wx.BoxSizer(wx.HORIZONTAL);help_button=wx.Button(panel,label='Help');buttons.Add(help_button,0)
        self.generated_button=wx.Button(panel,label='Generated objects…');buttons.Add(self.generated_button,0,wx.LEFT,8)
        self.undo_button=wx.Button(panel,label='Undo');self.redo_button=wx.Button(panel,label='Redo');buttons.Add(self.undo_button,0,wx.LEFT,8);buttons.Add(self.redo_button,0,wx.LEFT,8)
        buttons.AddStretchSpacer();preview_button=wx.Button(panel,label='Preview');self.apply_button=wx.Button(panel,label='Apply labels')
        buttons.Add(preview_button,0,wx.RIGHT,8);buttons.Add(self.apply_button,0);root.Add(buttons,0,wx.EXPAND|wx.ALL,12)
        panel.SetSizer(root);self.apply_button.Disable();self.undo_button.Disable();self.redo_button.Disable()
        options.Bind(wx.EVT_BUTTON,self.options);self.scope.Bind(wx.EVT_CHOICE,self.invalidate)
        self.text_scope.Bind(wx.EVT_CHOICE,self.invalidate)
        self.side.Bind(wx.EVT_CHOICE,lambda e:(setattr(self.canvas,'back',self.side.GetSelection()==1),self.canvas.Refresh()))
        fit.Bind(wx.EVT_BUTTON,self.canvas.fit);preview_button.Bind(wx.EVT_BUTTON,self.on_preview)
        self.apply_button.Bind(wx.EVT_BUTTON,self.on_apply);self.undo_button.Bind(wx.EVT_BUTTON,self.undo);self.redo_button.Bind(wx.EVT_BUTTON,self.redo)
        help_button.Bind(wx.EVT_BUTTON,lambda e:wx.LaunchDefaultBrowser(Path(__file__).with_name('help.html').as_uri()))
        self.generated_button.Bind(wx.EVT_BUTTON,self.on_generated_objects)
        self.Bind(wx.EVT_HELP,lambda e:wx.LaunchDefaultBrowser(Path(__file__).with_name('help.html').as_uri()))
        area=wx.Display(self).GetClientArea()
        self.SetSize((min(self.GetSize().width,area.width-24),min(self.GetSize().height,area.height-32)))
        self.CentreOnScreen()
        self.saved_refresh=SavedBoardRefresh(self,board.GetFileName(),self._invalidate_saved,
                                             self._refresh_saved,lambda:not self.busy)
        self.Bind(wx.EVT_ACTIVATE,self._check_live_board)

    def _editor_board(self):
        if not self.board_guard():
            return None
        current=pcbnew.GetBoard()
        return current if current is not None and board_identity(current)==board_identity(self.board) else None

    def locate_label(self,event):
        try:
            current=self._editor_board()
            if current is None:
                raise ValueError('Open Silkscreen Label Placer from the originating PCB Editor.')
            identifier=self._detail_ids.get(event.GetIndex())
            targets=[(shape,fp) for shape,fp,_ in _texts(current,pcbnew) if item_id(shape)==identifier]
            if len(targets)!=1:
                raise ValueError('This row has no exact label identity in the current PCB.')
            shape,footprint=targets[0]
            pcbnew.FocusOnItem(footprint if footprint is not None else shape)
            self.status.SetLabel('Located the reviewed label in the originating PCB Editor.')
        except Exception as error:
            self.status.SetLabel(str(error))

    def _invalidate_saved(self):
        self.invalidate()
        self.status.SetLabel('Saved PCB or rules changed. Previous label placement is unavailable.')

    def _refresh_saved(self):
        if self.board_guard():
            self.canvas.Refresh()
            self.status.SetLabel('PCB context refreshed. Preview with the current label settings.')

    def _check_live_board(self,event):
        event.Skip()
        if not event.GetActive() or self.busy or self._editor_board() is None:
            return
        selected=frozenset(item_id(item) for item in pcbnew.GetCurrentSelection())
        changed_selection=self._editor_selection is not None and selected!=self._editor_selection
        self._editor_selection=selected
        if self.preview is not None and (fingerprint(self.board,pcbnew)!=self.preview.source_fingerprint
                                         or changed_selection and self.scope.GetSelection()==2):
            self._invalidate_saved()
            self._refresh_saved()
        if not self._detail_ids or not selected:
            return
        owners={item_id(fp) for fp in self.board.GetFootprints()
                if item_id(fp) in selected or any(item_id(pad) in selected for pad in fp.Pads())}
        text_ids={item_id(shape) for shape,fp,_ in _texts(self.board,pcbnew)
                  if item_id(shape) in selected or (fp is not None and item_id(fp) in owners)}
        rows=[row for row,identifier in self._detail_ids.items() if identifier in text_ids]
        if len(rows)==1:
            self.list.Select(rows[0])
            self.list.EnsureVisible(rows[0])

    def toggle_details(self,event):
        if self.details.IsExpanded():
            if not self.review_splitter.IsSplit():
                self.list.Show();self.review_splitter.SplitHorizontally(self.canvas,self.list,-self.FromDIP(128))
        elif self.review_splitter.IsSplit():self.review_splitter.Unsplit(self.list)
        self.Layout()
    def detail_tooltip(self,event):
        row,_=self.list.HitTest(event.GetPosition())
        text=(self.list.GetItemText(row)+'\n'+self.list.GetItemText(row,1)) if row>=0 else ''
        if text!=getattr(self,'_detail_tooltip',''):
            self._detail_tooltip=text;self.list.SetToolTip(text)
        event.Skip()
    def require_board(self):
        if not self.board_guard():raise ValueError('The originating board was closed or replaced. Reopen this plugin.')
    def current_settings(self):
        scope=self.scope.GetSelection()
        settings=dict(self.settings,selected_only=scope==2,problem_only=scope==1)
        if self.text_scope.GetSelection()==0:
            settings.update(references=True,values=False,board_text=False)
        return settings
    def invalidate(self,event=None):
        self.preview=None;self.canvas.preview=None;self.apply_button.Disable();self.canvas.Refresh()
        self._detail_ids.clear();self.list.DeleteAllItems()
        self.status.SetLabel('Settings changed. Preview again before applying.')
    def options(self,event):
        dialog=OptionsDialog(self,self.settings)
        try:
            while dialog.ShowModal()==wx.ID_OK:
                try:
                    self.settings=dialog.result()
                    if self.settings['values'] or self.settings['board_text'] or not self.settings['references']:
                        self.text_scope.SetSelection(1)
                    self.invalidate();break
                except ValueError as exc:wx.MessageBox(str(exc),'Label options',wx.OK|wx.ICON_ERROR,parent=dialog)
        finally:dialog.Destroy()
    def on_preview(self,event=None):
        self.invalidate();self.busy=True
        try:
            self.require_board()
            self.status.SetLabel('Checking text, pads, holes and guide lines…');self.status.Update()
            progress=wx.GenericProgressDialog('Arrange silkscreen labels','Preparing geometry…',maximum=100,parent=self,style=wx.PD_AUTO_HIDE|wx.PD_APP_MODAL|wx.PD_CAN_ABORT|wx.PD_ELAPSED_TIME)
            def advance(done,total,label):
                if not self.board_guard():return False
                keep_going,_=progress.Update(min(99,round(100*done/max(1,total))),str(label))
                return keep_going
            try:
                stamp=source_stamp(self.board.GetFileName())
                with wx.BusyCursor():candidate=plan(self.board,pcbnew,self.current_settings(),progress=advance)
                self.require_board()
                if source_stamp(self.board.GetFileName())!=stamp:
                    raise ValueError('Saved PCB or rules changed during preview. Preview again.')
                self.preview=candidate
                if self._editor_board() is not None:
                    self._editor_selection=frozenset(item_id(item) for item in pcbnew.GetCurrentSelection())
            finally:progress.Destroy()
            self.canvas.preview=self.preview
            gaps={row['id']:row.get('courtyard_gap_mm') for row in getattr(self.preview,'outcomes',[])}
            for change in self.preview.changes:
                row=self.list.InsertItem(self.list.GetItemCount(),change.label);styles=', '.join(name for name,on in zip(('bold','italic','knockout'),change.after[7:10]) if on)
                self._detail_ids[row]=item_id(change.item)
                gap=gaps.get(item_id(change.item))
                self.list.SetItem(row,1,f'{pcbnew.ToMM(change.after[4]):.2f} mm · {change.after[2]:g}°'+(' · '+styles if styles else '')+(' · guide line' if change.leader else '')+(f' · courtyard gap {gap:.2f} mm' if gap is not None else ''))
            for outcome in getattr(self.preview,'outcomes',[]):
                if outcome['status']=='UNCHANGED':
                    row=self.list.InsertItem(self.list.GetItemCount(),outcome['label'])
                    self._detail_ids[row]=outcome['id']
                    self.list.SetItem(row,1,'Checked; existing placement retained.')
            for label in self.preview.rejected:
                row=self.list.InsertItem(self.list.GetItemCount(),'Unresolved');self.list.SetItem(row,0,str(label[0]));self.list.SetItem(row,1,str(label[1]))
            for label in self.preview.skipped:
                row=self.list.InsertItem(self.list.GetItemCount(),'Preserved');self.list.SetItem(row,0,str(label[0]));self.list.SetItem(row,1,str(label[1]))
            leaders=sum(bool(c.leader) for c in self.preview.changes)
            guide_note=' Guide allowance reached; review Options.' if self.preview.stats.get('guide_budget_limited') else ''
            self.status.SetLabel(f"{self.preview.stats.get('placed',len(self.preview.changes))}/{self.preview.stats.get('eligible',len(self.preview.changes)+len(self.preview.rejected))} labels placed · {len(self.preview.changes)} changes · {self.preview.stats.get('guides',leaders)} guides · {len(self.preview.rejected)} unresolved. Review, then Apply."+guide_note)
            self.apply_button.Enable(bool(self.preview.changes));self.canvas.Refresh()
        except Exception as exc:self.status.SetLabel(str(exc))
        finally:self.busy=False
    def on_apply(self,event=None):
        try:
            self.require_board()
            if self.preview is None:raise ValueError('Create a preview first.')
            if self.preview.settings!=self.current_settings():raise ValueError('Settings changed. Preview again.')
            transaction=apply(self.board,pcbnew,self.preview);self.transactions.append(transaction);self.redos=[]
            count=len(self.preview.changes);unresolved=len(self.preview.rejected)
            # Retain the reviewed geometry and unresolved originals for visual
            # inspection. It cannot be applied twice; a new preview is required.
            self.preview=None;self.apply_button.Disable();self.canvas.Refresh()
            self.undo_button.Enable(True);self.redo_button.Disable()
            pcbnew.Refresh();self.status.SetLabel(f'Applied {count} labels · {unresolved} unresolved originals remain unchanged (red). Review details and run KiCad DRC before saving.')
        except Exception as exc:
            self.apply_button.Disable();self.status.SetLabel(str(exc));wx.MessageBox(str(exc),'Labels not applied',wx.OK|wx.ICON_ERROR)
    def undo(self,event=None):
        if not self.transactions:return
        try:
            self.require_board()
            transaction=self.transactions[-1];transaction.undo();self.transactions.pop();self.redos.append(transaction);self.invalidate()
            self.undo_button.Enable(bool(self.transactions));self.redo_button.Enable(True);pcbnew.Refresh();self.status.SetLabel('Restored the previous labels and removed their guide lines.')
        except Exception as exc:wx.MessageBox(str(exc),'Undo failed',wx.OK|wx.ICON_ERROR)
    def redo(self,event=None):
        if not self.redos:return
        try:
            self.require_board()
            transaction=self.redos[-1];transaction.redo();self.redos.pop();self.transactions.append(transaction);self.invalidate()
            self.undo_button.Enable(True);self.redo_button.Enable(bool(self.redos));pcbnew.Refresh();self.status.SetLabel('Reapplied the reviewed labels and guide lines.')
        except Exception as exc:wx.MessageBox(str(exc),'Redo failed',wx.OK|wx.ICON_ERROR)

    def cleanup_verified_leaders(self,reviewed_audit,confirmed=False):
        """Apply only verified groups in an unchanged audit, preserving text."""
        from . import lifecycle
        self.require_board()
        if not confirmed:raise ValueError('Confirm removal of the reviewed verified leaders first.')
        current=lifecycle.audit(self.board,pcbnew)
        if current.source_fingerprint!=reviewed_audit.source_fingerprint:
            raise ValueError('Board changed after the audit. Review generated objects again.')
        group_ids=reviewed_audit.as_dict()['cleanup_group_ids']
        if not group_ids:raise ValueError('The audit found no verified generated leaders to remove.')
        preview=lifecycle.plan_cleanup(self.board,pcbnew,group_ids)
        if preview.source_fingerprint!=reviewed_audit.source_fingerprint:
            raise ValueError('Board changed after the audit. Review generated objects again.')
        transaction=lifecycle.apply_cleanup(self.board,pcbnew,preview)
        self.transactions.append(transaction);self.redos=[]
        self.invalidate();self.undo_button.Enable(True);self.redo_button.Disable()
        pcbnew.Refresh()
        self.status.SetLabel(f'Removed {len(group_ids)} verified guide group(s); label text was retained. Use Undo to restore them.')
        return transaction

    def on_generated_objects(self,event=None):
        from . import lifecycle
        try:
            self.require_board();report=lifecycle.audit(self.board,pcbnew)
        except Exception as exc:
            wx.MessageBox(str(exc),'Generated-object audit failed',wx.OK|wx.ICON_ERROR,parent=self);return
        dialog=wx.Dialog(self,title='Generated silkscreen objects',size=(760,430),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        root=wx.BoxSizer(wx.VERTICAL)
        note=wx.StaticText(dialog,label='Read-only ownership audit. Uncertain and legacy artwork is listed for review and cannot be removed here. Cleanup removes verified guide strokes and retains label text.')
        note.Wrap(710);root.Add(note,0,wx.EXPAND|wx.ALL,10)
        findings=wx.ListCtrl(dialog,style=wx.LC_REPORT|wx.BORDER_SUNKEN)
        findings.InsertColumn(0,'Kind',width=100);findings.InsertColumn(1,'Status',width=130);findings.InsertColumn(2,'Details',width=500)
        for finding in report.findings:
            row=findings.InsertItem(findings.GetItemCount(),str(finding.get('kind','unknown')))
            findings.SetItem(row,1,str(finding.get('status','unknown')))
            findings.SetItem(row,2,str(finding.get('reason') or finding.get('group') or 'Managed annotation; text retained.'))
        if not report.findings:
            row=findings.InsertItem(0,'None');findings.SetItem(row,1,'clean');findings.SetItem(row,2,'No generated-object findings.')
        root.Add(findings,1,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        buttons=wx.BoxSizer(wx.HORIZONTAL);remove=wx.Button(dialog,label='Remove verified leaders')
        group_ids=report.as_dict()['cleanup_group_ids'];remove.Enable(bool(group_ids));buttons.Add(remove,0,wx.RIGHT,8)
        close=wx.Button(dialog,id=wx.ID_CLOSE,label='Close');buttons.Add(close,0)
        root.Add(buttons,0,wx.ALIGN_RIGHT|wx.ALL,10);dialog.SetSizer(root)
        def confirm_cleanup(_event):
            count=len(group_ids)
            answer=wx.MessageBox(f'Remove {count} verified generated leader group(s)? The associated label text will be retained. This action can be undone.',
                                 'Confirm generated leader cleanup',wx.YES_NO|wx.NO_DEFAULT|wx.ICON_QUESTION,parent=dialog)
            if answer!=wx.YES:return
            try:self.cleanup_verified_leaders(report,confirmed=True)
            except Exception as exc:
                wx.MessageBox(str(exc),'Generated-object cleanup failed',wx.OK|wx.ICON_ERROR,parent=dialog);return
            dialog.EndModal(wx.ID_OK)
        remove.Bind(wx.EVT_BUTTON,confirm_cleanup);close.Bind(wx.EVT_BUTTON,lambda _event:dialog.EndModal(wx.ID_CANCEL))
        try:dialog.ShowModal()
        finally:dialog.Destroy()

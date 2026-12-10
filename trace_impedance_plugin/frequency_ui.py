"""Compact native AC-loss sweep and export for reviewed copper geometry."""
import csv
import math
from pathlib import Path
import wx
from .frequency_analysis import sweep


class FrequencyPanel(wx.Panel):
    def __init__(self,parent,board_path=None,check_source=None):
        self.check_source=check_source
        super().__init__(parent);self.board_path=Path(board_path).resolve() if board_path else None;self.path=None;self.result=None;self.hover=None;self.allow_export=True
        s=wx.BoxSizer(wx.VERTICAL);controls=wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
        self.lo=wx.TextCtrl(self,value='0.001',size=(90,-1));self.hi=wx.TextCtrl(self,value='1000',size=(90,-1))
        for label,control in [('Start MHz',self.lo),('Stop MHz',self.hi)]:
            candidate=wx.BoxSizer(wx.HORIZONTAL)
            candidate.Add(wx.StaticText(self,label=label),0,wx.ALL|wx.ALIGN_CENTER_VERTICAL,5)
            candidate.Add(control,0,wx.ALL,5)
            controls.Add(candidate,0)
            control.Bind(wx.EVT_TEXT,self.invalidate)
        button=wx.Button(self,label='Sweep reviewed path');button.Bind(wx.EVT_BUTTON,self.run);controls.Add(button,0,wx.ALL,5)
        self.export=wx.Button(self,label='Export CSV');self.export.Disable();self.export.Bind(wx.EVT_BUTTON,self.save);controls.Add(self.export,0,wx.ALL,5)
        s.Add(controls,0,wx.EXPAND)
        line_controls = wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
        self.section = wx.SpinCtrl(self, min=1, max=1, initial=1, size=(72, -1))
        self.loss_tangent = wx.TextCtrl(self, size=(90, -1))
        self.loss_tangent.SetHint('Optional')
        self.loss_tangent.SetToolTip('Enter the effective loss tangent for this uniform section. Use 0 only for an explicitly lossless dielectric.')
        self.metric = wx.Choice(self, choices=('Path AC resistance', 'Section characteristic impedance', 'Section propagation loss'))
        self.metric.SetSelection(0)
        self.target = wx.TextCtrl(self, size=(90, -1))
        self.target.SetHint('Optional')
        self.tolerance = wx.TextCtrl(self, value='10', size=(65, -1))
        for label, control in (('Section #', self.section), ('Effective tanδ', self.loss_tangent),
                               ('Target Ω', self.target), ('Tolerance %', self.tolerance)):
            candidate=wx.BoxSizer(wx.HORIZONTAL)
            candidate.Add(wx.StaticText(self, label=label), 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 5)
            candidate.Add(control, 0, wx.ALL, 5)
            line_controls.Add(candidate,0)
        self.section.Bind(wx.EVT_TEXT, self.invalidate)
        self.section.Bind(wx.EVT_SPINCTRL, self.invalidate)
        self.loss_tangent.Bind(wx.EVT_TEXT, self.invalidate)
        self.target.Bind(wx.EVT_TEXT, self.invalidate)
        self.tolerance.Bind(wx.EVT_TEXT, self.invalidate)
        self.metric.Bind(wx.EVT_CHOICE, self._metric_changed)
        self.metric.Disable()
        s.Add(line_controls, 0, wx.EXPAND)
        s.Add(self.metric, 0, wx.ALL, 5)
        self.canvas=wx.Panel(self);self.canvas.SetBackgroundStyle(wx.BG_STYLE_PAINT);self.canvas.Bind(wx.EVT_PAINT,self.paint);self.canvas.Bind(wx.EVT_SIZE,lambda e:(self.canvas.Refresh(),e.Skip()));s.Add(self.canvas,1,wx.EXPAND)
        self.canvas.Bind(wx.EVT_MOTION,self.inspect)
        self.canvas.Bind(wx.EVT_LEAVE_WINDOW,self.leave)
        self.status=wx.StaticText(self,style=wx.ST_ELLIPSIZE_END)
        self.status.SetMinSize((1,-1));s.Add(self.status,0,wx.EXPAND|wx.LEFT|wx.RIGHT,5)
        details=wx.CollapsiblePane(self,label='Model notes',style=wx.CP_NO_TLW_RESIZE)
        pane=details.GetPane();notes_layout=wx.BoxSizer(wx.VERTICAL)
        self.notes=wx.TextCtrl(pane,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,95))
        notes_layout.Add(self.notes,1,wx.EXPAND);pane.SetSizer(notes_layout)
        details.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda event:(self.Layout(),event.Skip()))
        s.Add(details,0,wx.EXPAND|wx.ALL,5);self.SetSizer(s)

    def invalidate(self,event=None):
        self.result=None;self.hover=None;self.export.Disable();self.canvas.SetToolTip('');self.canvas.Refresh()
        self.metric.Disable()
        self.status.SetLabel('')
        self.status.SetToolTip('')
        if event:event.Skip()

    def set_path(self,path,*,allow_export=True):
        self.allow_export=allow_export
        self.path = path
        sections = path.get('segments', []) if path else []
        self.section.SetRange(1, max(1, len(sections)))
        self.section.SetValue(1)
        self.loss_tangent.ChangeValue('')
        self.target.ChangeValue('')
        self.metric.SetSelection(0)
        self.invalidate()
        self.status.SetLabel('')
        self.notes.SetValue('Run an AC resistance sweep, or enter effective tanδ and select a numbered copper row for distributed RLGC.')

    def run(self,event=None):
        self.invalidate()
        try:
            if self.check_source:self.check_source()
            if not self.path:raise ValueError('Analyze a connected path first.')
            loss_tangent = self.loss_tangent.GetValue().strip()
            settings = {}
            if loss_tangent:
                settings = dict(section_number=self.section.GetValue(), effective_loss_tangent=float(loss_tangent))
            target = self.target.GetValue().strip()
            if target:
                settings.update(target_ohm=float(target), tolerance_pct=float(self.tolerance.GetValue()))
            self.result = sweep(self.path, float(self.lo.GetValue()), float(self.hi.GetValue()), **settings)
            if settings:
                self.metric.Enable()
                if self.metric.GetSelection() == 0:
                    self.metric.SetSelection(1)
            else:
                self.metric.SetSelection(0)
            self.notes.SetValue('\n'.join(self.result['notes']));self.export.Enable(self.allow_export);self.canvas.Refresh()
        except (ValueError,KeyError) as exc:
            self.notes.SetValue(str(exc))
            self.status.SetLabel(str(exc))
            self.status.SetToolTip(str(exc))

    def _metric_changed(self, event):
        self.hover = None
        self.canvas.SetToolTip('')
        self.canvas.Refresh()

    def inspect(self,event):
        if self.result:
            width=self.canvas.GetClientSize().width
            if width>180:
                rows=self.result['rows']
                hover = round(max(0, min(1, (event.GetX()-65)/(width-90))) * (len(rows)-1))
                if hover == self.hover:
                    event.Skip()
                    return
                self.hover = hover
                row = rows[hover]
                self.canvas.SetToolTip(f"{row['frequency_mhz']:.5g} MHz\nOne-face R: {row['resistance_one_face_ohm']:.6g} Ω\nTwo-face R: {row['resistance_two_faces_ohm']:.6g} Ω\nSkin depth: {row['skin_depth_um']:.5g} µm")
                if 'line_z0_real_ohm' in row:
                    target_status = row.get('line_target_status')
                    budget = f'\n{target_status.replace("_", " ").capitalize()}' if target_status else ''
                    self.canvas.SetToolTip(f"{row['frequency_mhz']:.5g} MHz\n"
                        f"Section Z₀: {row['line_z0_real_ohm']:.6g} {row['line_z0_imag_ohm']:+.6g}j Ω\n"
                        f"Propagation loss: {row['line_propagation_loss_db']:.6g} dB\n"
                        f"R: {row['line_resistance_ohm_per_m']:.6g} Ω/m  G: {row['line_conductance_s_per_m']:.6g} S/m\n"
                        f"L: {row['line_inductance_h_per_m']:.6g} H/m  C: {row['line_capacitance_f_per_m']:.6g} F/m" + budget)
                self.canvas.Refresh()
        event.Skip()

    def leave(self,event):
        self.hover=None;self.canvas.Refresh();event.Skip()

    def paint(self,event):
        dc=wx.AutoBufferedPaintDC(self.canvas);dc.SetBackground(wx.Brush('#fafcfe'));dc.Clear();dc.SetTextForeground('#20303c')
        if not self.result:dc.DrawText('Frequency-dependent resistance: run a sweep to view the curves.',15,15);return
        rows=self.result['rows'];w,h=self.canvas.GetClientSize()
        if w<180 or h<130:return
        x0,x1=map(math.log10,(rows[0]['frequency_mhz'],rows[-1]['frequency_mhz']))
        metric = self.metric.GetSelection()
        if metric == 1:
            label = f"Section {self.result['distributed_line']['section_number']} · |Z₀| (Ω)"
            curves = [('line_z0_magnitude_ohm', '#267ab0')]
        elif metric == 2:
            label = f"Section {self.result['distributed_line']['section_number']} · propagation loss (dB)"
            curves = [('line_propagation_loss_db', '#267ab0')]
        else:
            label = 'Path R AC (Ω)   blue: one face   green: two faces'
            curves = [('resistance_one_face_ohm','#267ab0'), ('resistance_two_faces_ohm','#2d9470')]
        metric_key = curves[0][0]
        ymax=max(row[metric_key] for row in rows)*1.1 or 1
        x=lambda v:65+(math.log10(v)-x0)/(x1-x0)*(w-90)
        y=lambda v:h-35-v/ymax*(h-75)
        dc.DrawText(label,65,8)
        for i in range(5):
            freq=10**(x0+(x1-x0)*i/4);value=ymax*i/4
            dc.SetPen(wx.Pen('#dde5eb'));dc.DrawLine(int(x(freq)),40,int(x(freq)),h-35);dc.DrawLine(65,int(y(value)),w-25,int(y(value)))
            dc.DrawText(f'{freq:.3g}',int(x(freq)-14),h-29);dc.DrawText(f'{value:.3g}',4,int(y(value)-7))
        for key,color in curves:
            dc.SetPen(wx.Pen(color,2));dc.DrawLines([wx.Point(round(x(r['frequency_mhz'])),round(y(r[key]))) for r in rows])
        if self.hover is not None:
            row=rows[self.hover];px=round(x(row['frequency_mhz']))
            dc.SetPen(wx.Pen('#718096',1,wx.PENSTYLE_SHORT_DASH));dc.DrawLine(px,40,px,h-35)
            dc.SetBrush(wx.Brush('#267ab0'));dc.DrawCircle(px,round(y(row[metric_key])),4)
        dc.DrawText('Frequency (MHz), logarithmic',65,h-15)

    def save(self,event):
        if self.result is None or not self.allow_export:return
        with wx.FileDialog(self,'Export AC sweep',defaultDir=str(self.board_path.parent) if self.board_path else '',defaultFile=(self.board_path.stem if self.board_path else 'WayriCAD')+'-rlc-ac.csv',wildcard='CSV (*.csv)|*.csv',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            target=Path(dialog.GetPath())
            if target.suffix.lower()!='.csv':wx.MessageBox('Choose a separate .csv report.','Export',parent=self);return
            try:
                if self.check_source:self.check_source()
                if self.result is None:raise ValueError('The result was cleared. Run a new sweep before exporting.')
                with target.open('w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.DictWriter(stream,fieldnames=list(self.result['rows'][0]));writer.writeheader();writer.writerows(self.result['rows'])
            except (OSError, ValueError) as exc:wx.MessageBox(str(exc),'Export failed',parent=self)

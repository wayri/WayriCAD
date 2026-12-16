"""Three-axis small-signal winding design and review."""
from dataclasses import asdict
from .placement import validate_placement
import json
import math
from pathlib import Path

import wx

from .transducers import Inputs, MODES, design, report, sweep
from .planar_magnetics_plugin import MagneticsFrame, ReviewedGeometry


class Plot(wx.Panel):
    def __init__(self,parent):
        super().__init__(parent)
        self.data = None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT,self.paint)
        self.Bind(wx.EVT_SIZE,lambda event:self.Refresh())

    def paint(self,event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush('#102532'))
        dc.Clear()
        dc.SetTextForeground('#e5eff4')
        w,h = self.GetClientSize()
        if not self.data or min(w,h)<120:
            dc.DrawText('Review to update geometry and response',12,12)
            return
        coil,series = self.data
        d = coil.inputs
        side = min(w*.42,h-65)
        scale = side/d.diameter_mm
        def pt(x,y):
            return round(12+x*scale),round((h-side)/2+y*scale)
        dc.DrawText('Front  /  Back  /  Vias' if coil.vias else 'Front copper',12,8)
        for s in reversed(coil.segments):
            dc.SetPen(wx.Pen('#faad52' if s.layer==0 else '#55cbef',max(1,round(scale*s.width_mm))))
            dc.DrawLine(*pt(s.x1_mm,s.y1_mm),*pt(s.x2_mm,s.y2_mm))
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.SetBrush(wx.Brush('#ebf5eb'))
        for v in coil.vias:
            dc.DrawCircle(*pt(v.x_mm,v.y_mm),max(2,round(scale*max(.3,.9*d.width_mm))))
        start,end = coil.segments[0],coil.segments[-1]
        dc.DrawText('A',*pt(start.x1_mm,start.y1_mm))
        dc.DrawText('B',*pt(end.x2_mm,end.y2_mm))
        dc.DrawText(f'{d.diameter_mm:g} mm   /   {len(coil.vias)} vias',12,h-dc.GetTextExtent("mm").height-6)
        line=dc.GetTextExtent('Frequency (Hz)').height
        left,right,top,bottom = round(w*.52),w-18,2*line+18,h-2*line-16
        if bottom<=top:return
        unit = ('V/A','V/uT','m/V')[MODES.index(d.mode)]
        dc.DrawText(f'Gain per axis ({unit})',left,8)
        values = [math.log10(rows[0]['gain']) for _,rows in series]
        lo,hi = min(values),max(values)
        span = max(hi-lo,.01)
        points = [(round(left+(right-left)*i/80),round(bottom-(bottom-top)*(v-lo)/span))
                  for i,v in enumerate(values)]
        dc.SetPen(wx.Pen('#416173'))
        for i in range(5):
            x = points[i*20][0]
            dc.DrawLine(x,top,x,bottom)
            label = f'{series[i*20][0]:.3g}'
            dc.DrawText(label,min(w-dc.GetTextExtent(label).width,x-10),bottom+3)
        dc.DrawText('Frequency (Hz)   /   log axes',left,h-line-5)
        dc.DrawText(f'{10**hi:.3g}',left,top-line)
        dc.DrawText(f'{10**lo:.3g}',left-dc.GetTextExtent(f'{10**lo:.3g}').width-6,bottom-line)
        dc.SetPen(wx.Pen('#59dbba',2))
        dc.DrawLines(points)
        dc.SetBrush(wx.Brush('#fff4b8'))
        dc.DrawCircle(*points[40],5)


class TransducerDialog(ReviewedGeometry, wx.Dialog):
    group_prefix = MagneticsFrame.group_prefix
    _persistent_groups = MagneticsFrame._persistent_groups
    _group_items = MagneticsFrame._group_items

    def __init__(self,parent):
        super().__init__(parent,title='Sensing and speaker coils',size=(1130,740),
                         style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.SetMinSize((740,520))
        self.board = parent.board
        self.undo_stack,self.redo_stack = parent.undo_stack,parent.redo_stack
        self.result = None
        self.preview_items = []
        root = wx.BoxSizer(wx.VERTICAL)
        split = wx.SplitterWindow(self,style=wx.SP_LIVE_UPDATE)
        split.SetMinimumPaneSize(240)
        rail = wx.ScrolledWindow(split)
        rail.SetScrollRate(8,12)
        form = wx.BoxSizer(wx.VERTICAL)
        self.shape = wx.Choice(rail,choices=list(MODES))
        self.shape.SetMinSize((1,-1))
        self.shape.SetSelection(0)
        form.Add(self.shape,0,wx.EXPAND|wx.ALL,8)
        self.fields,self.rows = {},{}
        defaults = asdict(Inputs())
        defaults.update(x=0,y=0,z=1,origin_x=20,origin_y=20)
        for key,label in [('diameter_mm','Outer diameter (mm)'),('turns','Turns'),
                          ('width_mm','Trace width (mm)'),('gap_mm','Spacing (mm)'),
                          ('copper_um','Copper (um)'),('aperture_mm','Clear bore (mm)'),
                          ('height_mm','Layer separation (mm)'),('plating_um','Via plating (um)'),
                          ('load_ohm','Load (ohm)'),('force_factor_tm','Force factor BL (Tm)'),
                          ('mass_g','Moving mass (g)'),('spring_n_m','Stiffness (N/m)'),
                          ('damping_ns_m','Damping (Ns/m)'),('frequency_hz','Study frequency (Hz)'),
                          ('x','X'),('y','Y'),('z','Z'),('origin_x','PCB left X (mm)'),
                          ('origin_y','PCB top Y (mm)')]:
            section = {'diameter_mm':'Winding geometry','load_ohm':'Electrical load',
                       'frequency_hz':'Operating point','x':'Axis excitation','origin_x':'PCB position'}.get(key)
            if section:
                text=wx.StaticText(rail,label=section)
                text.SetFont(text.GetFont().Bold())
                form.Add(text,0,wx.ALL,6)
            row = wx.BoxSizer(wx.HORIZONTAL)
            name = wx.StaticText(rail,label=label)
            field = wx.TextCtrl(rail,value=str(defaults[key]),size=self.FromDIP((86,-1)))
            row.Add(name,1,wx.ALIGN_CENTER_VERTICAL)
            row.Add(field)
            form.Add(row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,6)
            self.rows[key] = (name,field)
            self.fields[key] = field
            field.Bind(wx.EVT_TEXT,self.invalidate)
        form.Add(wx.StaticText(rail,label='PCB winding net'),0,wx.LEFT,6)
        self.net = wx.ComboBox(rail,choices=['<no net>']+parent._nets(),style=wx.CB_READONLY)
        self.net.SetMinSize((1,-1))
        self.net.SetSelection(0)
        form.Add(self.net,0,wx.EXPAND|wx.ALL,6)
        self.net.Bind(wx.EVT_COMBOBOX,self.invalidate)
        self.shape.Bind(wx.EVT_CHOICE,self.mode)
        rail.SetSizer(form)
        self.rail = rail
        main = wx.Panel(split)
        view = wx.BoxSizer(wx.VERTICAL)
        self.note = wx.StaticText(main,label='')
        view.Add(self.note,0,wx.EXPAND|wx.ALL,6)
        self.plot = Plot(main)
        view.Add(self.plot,1,wx.EXPAND)
        self.metrics = wx.StaticText(main,label='')
        view.Add(self.metrics,0,wx.EXPAND|wx.ALL,6)
        self.table = wx.ListCtrl(main,style=wx.LC_REPORT,size=self.FromDIP((-1,96)))
        view.Add(self.table,0,wx.EXPAND)
        main.SetSizer(view)
        split.SetSashGravity(0.)
        split.SplitVertically(rail,main,self.FromDIP(330))
        root.Add(split,1,wx.EXPAND|wx.ALL,8)
        self.status = wx.StaticText(self,label='')
        root.Add(self.status,0,wx.EXPAND|wx.LEFT,10)
        actions = wx.WrapSizer(flags=wx.REMOVE_LEADING_SPACES)
        for label,action in [('Review response',self.review),('Export JSON',self.export),
                             ('Apply one winding',self.apply),('Undo last apply',self.undo),
                             ('Redo',self.redo),('Close',lambda e:self.EndModal(wx.ID_CLOSE))]:
            button = wx.Button(self,label=label)
            button.Bind(wx.EVT_BUTTON,action)
            actions.Add(button,0,wx.ALL,4)
            if action==self.apply:
                self.apply_button=button
            if action==self.export:
                self.export_button=button
        root.Add(actions,0,wx.EXPAND|wx.ALL,4)
        self.SetSizer(root)
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self)
        self.mode(None)
        self.CentreOnParent()

    def invalidate(self,event):
        self.result = self.plot.data = None
        self.plot.Refresh()
        self.metrics.SetLabel('')
        self.table.ClearAll()
        self.apply_button.Disable()
        self.export_button.Disable()
        self.status.SetLabel('Inputs changed. Review before applying.')

    def mode(self,event):
        index = self.shape.GetSelection()
        for key in self.fields:
            visible = True
            if key in ('aperture_mm','height_mm','plating_um'):
                visible = index==0
            if key in ('mass_g','spring_n_m','damping_ns_m','force_factor_tm'):
                visible = index==2
            if key=='load_ohm':
                visible = index!=2
            for ctrl in self.rows[key]:
                ctrl.Show(visible)
        for key in 'xyz':
            self.rows[key][0].SetLabel(f"{key.upper()} RMS ({('A','uT','V')[index]})")
        self.note.SetLabel('Three independent coil normals. Each Apply places one flat winding.\n'+(
            'Centered current. Provide the bore and compensating return separately.',
            'Uniform field. Route the return radially to preserve effective area.',
            'Calibrated BL and back EMF. Linear displacement only, no acoustic SPL.')[index]+
            '\nLow-frequency model. AC copper loss and self-resonance omitted.')
        self.fields['turns'].ChangeValue('24' if index==0 else '10')
        self.rail.Layout()
        self.rail.FitInside()
        self.Layout()
        self.review(None)

    def review(self,event):
        self.invalidate(None)
        try:
            values = {k:(int if k=='turns' else float)(f.GetValue())
                      for k,f in self.fields.items() if f.IsShown()}
            xyz = tuple(values.pop(k) for k in 'xyz')
            if any(abs(v)>2000 or not math.isfinite(v) for v in
                   [values.pop('origin_x'),values.pop('origin_y')]):
                raise ValueError('Origin must be within 2000 mm.')
            index = self.shape.GetSelection()
            coil = design(Inputs(mode=MODES[index],xyz=xyz,**values))
            series = sweep(coil)
            self._capture_review()
        except (ValueError,ArithmeticError,TypeError) as exc:
            self.status.SetLabel(str(exc))
            return
        self.result = coil
        self.plot.data = coil,series
        self.plot.Refresh()
        metric = (f'M {coil.mutual_h*1e9:.4g} nH' if index==0 else
                  f'Area {coil.area_turn_m2:.4g} m²-turn' if index==1 else
                  f'Free resonance {coil.mechanical_hz:.4g} Hz')
        self.metrics.SetLabel(f'{metric}   /   L {coil.inductance_h*1e6:.4g} uH   /   R {coil.resistance_ohm:.4g} ohm')
        for i,title in enumerate(('Axis','Stroke (um)' if index==2 else 'Load (mV)','Phase (°)',
                                  'Current (mA)','Loss (mW)','|Z| (ohm)','Force (N)' if index==2 else 'Open (mV)')):
            self.table.InsertColumn(i,title,width=self.table.GetTextExtent(title).width+self.FromDIP(20))
        for i,row in enumerate(series[40][1]):
            self.table.InsertItem(i,row['axis'])
            for j,v in enumerate((row['output_rms']*(1e6 if index==2 else 1e3),row['phase_deg'],
                                  row['current_a']*1e3,row['copper_w']*1e3,row['impedance_ohm'],
                                  row['force_n'] if index==2 else row['open_circuit_v']*1e3),1):
                self.table.SetItem(i,j,'—' if v is None else f'{v:.5g}')
        self.apply_button.Enable()
        self.export_button.Enable()
        self.status.SetLabel(f'RMS at {coil.inputs.frequency_hz:g} Hz. Connect terminals A and B after placement and check DRC.')
        self.Layout()

    def _make_items(self):
        return MagneticsFrame._make_items(self)

    def _new_group(self,items,name=''):
        import pcbnew
        validate_placement(self.board,items,pcbnew)
        return super()._new_group(items,name)

    def apply(self,event):
        self.commit(event)
        if self._review_board is None:
            self.apply_button.Disable()

    def export(self,event):
        with wx.FileDialog(self,'Export winding and RMS sweep',wildcard='JSON (*.json)|*.json',
                           style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal()==wx.ID_OK:
                try:
                    Path(dlg.GetPath()).write_text(json.dumps(report(self.result),indent=2,allow_nan=False),encoding='utf8')
                except (ValueError,OSError) as exc:
                    self._report_error(exc)

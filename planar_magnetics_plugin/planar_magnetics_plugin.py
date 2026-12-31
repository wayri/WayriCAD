from __future__ import annotations
from wayricad_runtime.help import open_help as open_native_help

import csv
import json
import math
import os
import webbrowser
from dataclasses import asdict
from pathlib import Path

import pcbnew
import wx

from .analysis import CORE_CATALOG, CoilSpec, MagneticsEngine, MagneticResult, MotionSpec, load_core_catalog, save_core_catalog
from .guided_ui import add_workflow
from .placement import validate_placement


VERSION="3.4.0";LAYER_COLORS=("#c43c35","#2b8cbe","#3a9d5d","#9b59b6","#d68b28","#455a73")
def point(x,y):return pcbnew.VECTOR2I(pcbnew.FromMM(x),pcbnew.FromMM(y))
def copper_layer(index,count,total_layers=None):
    if index<=0:return int(pcbnew.F_Cu)
    if total_layers==2 and index==1:return int(pcbnew.B_Cu)
    if index>=count-1:return int(pcbnew.B_Cu)
    return int(getattr(pcbnew, f"In{index}_Cu"))


class MagneticPreview(wx.Panel):
    def __init__(self,parent):
        super().__init__(parent,style=wx.BORDER_SIMPLE);self.SetMinSize((-1,330));self.SetBackgroundStyle(wx.BG_STYLE_PAINT);self.result=None;self.zoom=1.0;self.phase=0.0;self.animate=False;self.Bind(wx.EVT_PAINT,self.paint);self.Bind(wx.EVT_MOUSEWHEEL,self.wheel);self.timer=wx.Timer(self);self.Bind(wx.EVT_TIMER,self.tick,self.timer);self.Bind(wx.EVT_SIZE,self._on_size);self.Bind(wx.EVT_ERASE_BACKGROUND,self._on_erase)
        self.pan=(0,0);self.drag=None
        self.Bind(wx.EVT_LEFT_DOWN,self.pan_start);self.Bind(wx.EVT_LEFT_UP,self.pan_end)
        self.Bind(wx.EVT_MOTION,self.pan_move);self.Bind(wx.EVT_LEFT_DCLICK,self.fit)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST,lambda event:setattr(self,'drag',None))
    def pan_start(self,event):self.drag=event.GetPosition();self.CaptureMouse()
    def pan_end(self,event):
        self.drag=None
        if self.HasCapture():self.ReleaseMouse()
    def pan_move(self,event):
        if self.drag is not None and event.Dragging():
            point=event.GetPosition();self.pan=(self.pan[0]+point.x-self.drag.x,self.pan[1]+point.y-self.drag.y);self.drag=point;self._repaint()
    def fit(self,event=None):self.zoom=1.;self.pan=(0,0);self._repaint()
    def _on_size(self,event):self._repaint();event.Skip()
    def _on_erase(self,_event):pass
    def _repaint(self):self.Refresh();self.Update()
    def show_result(self,result):self.result=result;self._repaint()
    def wheel(self,e):self.zoom=max(.5,min(5,self.zoom*(1.12 if e.GetWheelRotation()>0 else .89)));self._repaint()
    def set_animation(self,enabled):
        self.animate=enabled
        if enabled:self.timer.Start(45)
        else:self.timer.Stop()
        self._repaint()
    def tick(self,_e):self.phase=(self.phase+.12)%(2*math.pi);self.Refresh()
    def paint(self,_e):
        dc=wx.AutoBufferedPaintDC(self);dc.SetBackground(wx.Brush("#f7f9fb"));dc.Clear();w,h=self.GetClientSize()
        if not self.result:dc.SetTextForeground("#52616b");dc.DrawLabel("Analyze a winding to preview copper, vias, field contours, and actuator motion.",wx.Rect(10,10,w-20,h-20),wx.ALIGN_CENTER);return
        spec=self.result.spec;margin=35;scale=min((w-2*margin)/spec.outer_width_mm,(h-2*margin)/spec.outer_height_mm)*self.zoom;ox=(w-spec.outer_width_mm*scale)/2+self.pan[0];oy=(h-spec.outer_height_mm*scale)/2+self.pan[1];project=lambda x,y:(int(ox+x*scale),int(oy+(spec.outer_height_mm-y)*scale))
        cx,cy=project(spec.outer_width_mm/2,spec.outer_height_mm/2)
        for ring in (range(5,0,-1) if self.animate else ()):
            strength=max(0.08,min(1.0,self.result.field_center_mt/100));color=wx.Colour(65,int(120+80*strength),int(190+40*(1-strength)));dc.SetPen(wx.Pen(color,1));radius=int(min(spec.outer_width_mm,spec.outer_height_mm)*scale*(.08+ring*.10));dc.DrawEllipse(cx-radius,cy-radius,2*radius,2*radius)
        for segment in self.result.segments:dc.SetPen(wx.Pen(LAYER_COLORS[segment.layer%len(LAYER_COLORS)],max(2,int(segment.width_mm*scale))));dc.DrawLine(*project(segment.x1_mm,segment.y1_mm),*project(segment.x2_mm,segment.y2_mm))
        for via in self.result.vias:
            radius=max(.6,spec.trace_width_mm*1.8)*scale/2;drill=max(.3,spec.trace_width_mm*.7)*scale/2
            dc.SetBrush(wx.Brush("#ac7c26"));dc.SetPen(wx.Pen("#674d00",1));dc.DrawCircle(*project(via.x_mm,via.y_mm),max(1,round(radius)))
            dc.SetBrush(wx.Brush("#f7f9fb"));dc.SetPen(wx.TRANSPARENT_PEN);dc.DrawCircle(*project(via.x_mm,via.y_mm),max(1,round(drill)))
        if self.animate:
            if self.result.dynamics and self.result.dynamics.samples:
                sample=self.result.dynamics.samples[int(self.phase/(2*math.pi)*len(self.result.dynamics.samples))%len(self.result.dynamics.samples)]
                normalized=sample.displacement_m/max(self.result.dynamics.peak_displacement_m,1e-15)
                displacement=normalized*min(h*.16,70)
            else:displacement=math.sin(self.phase)*self.result.travel_mm*scale
            dc.SetBrush(wx.Brush("#758493"));dc.SetPen(wx.Pen("#263744",2));dc.DrawRoundedRectangle(int(cx-26),int(cy-12-displacement),52,24,5);dc.SetTextForeground("#ffffff");dc.DrawText("Mover",int(cx-20),int(cy-8-displacement))
        dc.SetTextForeground("#263744");dc.DrawText(f"{self.result.inductance_uh:.2f} uH | {self.result.resistance_ac_ohm:.3f} ohm AC | Q {self.result.quality_factor:.1f} | {self.result.field_center_mt:.2f} mT | Wheel: zoom · Drag: pan · Double-click: fit",12,10)


class MotionPlot(wx.Panel):
    COLORS=("#237c73","#d15b45","#5577aa","#8d62a8")
    def __init__(self,parent):
        super().__init__(parent,style=wx.BORDER_SIMPLE);self.SetMinSize((-1,280));self.SetBackgroundStyle(wx.BG_STYLE_PAINT);self.dynamics=None;self.Bind(wx.EVT_PAINT,self.paint);self.Bind(wx.EVT_SIZE,self._on_size);self.Bind(wx.EVT_ERASE_BACKGROUND,self._on_erase)
    def _on_size(self,event):self.Refresh();self.Update();event.Skip()
    def _on_erase(self,_event):pass
    def show(self,dynamics):self.dynamics=dynamics;self.Refresh();self.Update()
    def paint(self,_event):
        dc=wx.AutoBufferedPaintDC(self);bg=wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW);fg=wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT);dc.SetBackground(wx.Brush(bg));dc.Clear();w,h=self.GetClientSize()
        if not self.dynamics or not self.dynamics.samples:dc.SetTextForeground(fg);dc.DrawLabel("Run the coupled simulation to view position, speed, acceleration, and force.",wx.Rect(8,8,w-16,h-16),wx.ALIGN_CENTER);return
        samples=self.dynamics.samples;left,right,top,bottom=62,18,32,30;plot_w=max(1,w-left-right);lane_h=max(38,(h-top-bottom)//4)
        series=(("Position",lambda s:s.displacement_m,"m"),("Speed",lambda s:s.velocity_m_s,"m/s"),("Acceleration",lambda s:s.acceleration_m_s2,"m/s2"),("Force / torque",lambda s:s.force_n,"N or N m"))
        tmax=max(samples[-1].time_s,1e-15);dc.SetTextForeground(fg)
        for lane,(label,getter,unit) in enumerate(series):
            y0=top+lane*lane_h;values=[getter(s) for s in samples];peak=max(max(abs(v) for v in values),1e-30)
            dc.SetPen(wx.Pen("#9aa7b2",1));dc.DrawLine(left,y0+lane_h//2,w-right,y0+lane_h//2)
            dc.DrawText(f"{label}\n{peak:.3g} {unit}",4,y0+3);points=[]
            for sample,value in zip(samples,values):
                x=left+sample.time_s/tmax*plot_w;y=y0+lane_h/2-value/peak*(lane_h*.38);points.append(wx.Point(int(x),int(y)))
            dc.SetPen(wx.Pen(self.COLORS[lane],2))
            if len(points)>1:dc.DrawLines(points)
        dc.DrawText(f"0 s",left,h-22);dc.DrawText(f"{tmax:.4g} s",max(left,w-right-75),h-22)


class PlanarMagneticsPlugin(pcbnew.ActionPlugin):
    def defaults(self):self.name="WayriCAD Planar Magnetics & Actuator Workbench";self.category="PCB Engineering";self.description="Design PCB inductors, transformers, motors, actuators, and magnetic torquers.";self.show_toolbar_button=True;self.icon_file_name=os.path.join(os.path.dirname(__file__),"resources","icon-24.png");self.dark_icon_file_name=self.icon_file_name.replace("icon-24.png", "icon-dark-24.png");self.version=VERSION
    def Run(self):
        board=pcbnew.GetBoard()
        if board is None:wx.MessageBox("Open a PCB first.",self.name,wx.OK|wx.ICON_ERROR);return
        MagneticsFrame(None,board).Show()


try:
    from .wayricad_runtime.generated import ReviewedGeometry
except ImportError:
    from wayricad_runtime.generated import ReviewedGeometry


MAGNETICS_PRESETS = {
    "10 µH Power Inductor": {
        "shape": "Rectangular spiral",
        "connection": "Series",
        "core": "Planar E 18 - N87",
        "fields": {"width": "18", "height": "18", "turns": "6", "trace": "0.5", "spacing": "0.2",
                   "copper": "70", "layers": "2", "frequency": "200", "current": "1.5",
                   "voltage": "12", "secondary": "0", "secondary_layers": "1", "coupling": "0.90"},
    },
    "1:1 Planar Transformer": {
        "shape": "Rectangular spiral",
        "connection": "Series",
        "core": "Planar E 22 - 3C95",
        "fields": {"width": "22", "height": "22", "turns": "6", "trace": "0.45", "spacing": "0.2",
                   "copper": "70", "layers": "2", "frequency": "250", "current": "1.0",
                   "voltage": "24", "secondary": "6", "secondary_layers": "2", "coupling": "0.96"},
    },
    "13.56 MHz NFC Coil": {
        "shape": "Rectangular spiral",
        "connection": "Series",
        "core": "Air / no core",
        "fields": {"width": "45", "height": "30", "turns": "5", "trace": "0.4", "spacing": "0.4",
                   "copper": "35", "layers": "1", "frequency": "13560", "current": "0.1",
                   "voltage": "3.3", "secondary": "0", "secondary_layers": "1", "coupling": "0.90"},
    },
    "Voice-Coil Actuator": {
        "shape": "Circular spiral",
        "connection": "Series",
        "core": "Air / no core",
        "actuator": "Voice coil",
        "fields": {"width": "28", "height": "28", "turns": "10", "trace": "0.35", "spacing": "0.2",
                   "copper": "35", "layers": "2", "frequency": "10", "current": "0.5",
                   "voltage": "5", "secondary": "0", "secondary_layers": "1", "coupling": "0.90"},
    },
}


class MagneticsFrame(ReviewedGeometry, wx.Frame):
    group_prefix = 'WayriCAD Planar Magnetics Commit'
    def __init__(self,parent,board):
        super().__init__(parent,title="WayriCAD Planar Magnetics & Actuator Workbench",size=(1320,880));self.SetIcon(wx.Icon(str(Path(__file__).with_name("resources") / "icon-48.png"), wx.BITMAP_TYPE_PNG));self.SetMinSize((1080,740));self.board=board;self.catalog=dict(CORE_CATALOG);self.result=None;self.preview_items=[];self.undo_stack=[];self.redo_stack=[];self._build();self.undo_stack=self._persistent_groups();self.Bind(wx.EVT_CLOSE,self.on_close);self.Centre()
    def _build(self):
        p=wx.Panel(self);root=wx.BoxSizer(wx.VERTICAL);self.guide=add_workflow(p,root,"Planar Magnetics and Actuator Workbench","Generate multilayer/via-connected windings, apply core and frequency models, inspect fields and motion, then commit only reviewed copper.",("Winding","Model","Field and motion","PCB commit"),lambda e:open_native_help(self,Path(__file__).with_name("help.html")));self.tabs=wx.Notebook(p);self.tabs.AddPage(self.design_page(self.tabs),"Winding and Core");self.tabs.AddPage(self.model_page(self.tabs),"LCR / Parasitics");self.tabs.AddPage(self.actuator_page(self.tabs),"Field and Actuator");root.Add(self.tabs,1,wx.EXPAND|wx.ALL,8);p.SetSizer(root)
    def design_page(self,parent):
        try:
            from .wayricad_runtime.ui import form_page, field, choice, more_button
        except ImportError:
            from wayricad_runtime.ui import form_page, field, choice, more_button
        panel=wx.Panel(parent);page_root=wx.BoxSizer(wx.VERTICAL)
        try:
            from .wayricad_runtime.ui_chrome import icon_button, make_preset_bar
        except ImportError:
            try:
                from wayricad_runtime.ui_chrome import icon_button, make_preset_bar
            except ImportError:
                icon_button=None;make_preset_bar=None
        preset_names=list(MAGNETICS_PRESETS)
        icon_path=Path(__file__).with_name("resources")/"icon-24.png"
        if make_preset_bar is not None:
            preset_bar,self.preset_choice=make_preset_bar(panel,preset_names,self._apply_preset,title="Quick Preset:",icon_path=icon_path)
            page_root.Add(preset_bar,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,12)
        else:
            preset_bar=wx.BoxSizer(wx.HORIZONTAL)
            preset_bar.Add(wx.StaticText(panel,label="Quick Preset:"),0,wx.RIGHT|wx.ALIGN_CENTER_VERTICAL,6)
            self.preset_choice=wx.Choice(panel,choices=preset_names);self.preset_choice.SetSelection(0)
            self.preset_choice.Bind(wx.EVT_CHOICE,lambda evt:self._apply_preset(self.preset_choice.GetStringSelection()))
            preset_bar.Add(self.preset_choice,0,wx.RIGHT|wx.ALIGN_CENTER_VERTICAL,8)
            page_root.Add(preset_bar,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,12)
        root=wx.BoxSizer(wx.HORIZONTAL)
        controls=wx.Notebook(panel);controls.SetMinSize((330,-1))
        geometry,_,grid=form_page(controls,"Winding")
        drive,drive_layout,drive_grid=form_page(controls,"Drive")
        placement,_,placement_grid=form_page(controls,"Placement")
        self.fields={}
        self.shape=choice(geometry,grid,"Shape",["Rectangular spiral","Circular spiral"])
        groups=((geometry,grid,(("Width (mm)","width",35),("Height (mm)","height",35),("Turns / layer","turns",8),
                               ("Trace width (mm)","trace",0.5),("Spacing (mm)","spacing",0.25),("Copper (µm)","copper",35),
                               ("Primary layers","layers",2))),
                (drive,drive_grid,(("Frequency (kHz)","frequency",100),("Current (A)","current",0.5),("Voltage (V)","voltage",5),
                                   ("Secondary turns","secondary",0),("Secondary layers","secondary_layers",1),("Coupling","coupling",0.90))),
                (placement,placement_grid,(("Origin X (mm)","origin_x",20),("Origin Y (mm)","origin_y",20))))
        for page,form,entries in groups:
            for label,key,value in entries:self.fields[key]=field(page,form,label,value)
        self.connection=choice(geometry,grid,"Connection",["Series","Parallel"])
        self.core=choice(drive,drive_grid,"Core",sorted(self.catalog));self.core.SetValue("Air / no core")
        drive_layout.Add(more_button(drive,[("Edit custom core…",self.edit_core),("Inspect STEP core…",self.inspect_step_core),("Current / saturation sweep…",self.core_sweep),("Axisymmetric field…",self.axisymmetric_field),("Motor winding / EMF…",self.motor_workbench),("Import cores…",self.load_cores),("Export cores…",self.save_cores)],"Core tools…"),0,wx.ALL,12)
        nets=["<no net>"]+self._nets()
        self.net=choice(placement,placement_grid,"Primary net",nets)
        self.secondary_net=choice(placement,placement_grid,"Secondary net",nets)
        root.Add(controls,0,wx.EXPAND|wx.ALL,12)
        right=wx.BoxSizer(wx.VERTICAL);self.preview=MagneticPreview(panel);right.Add(self.preview,1,wx.EXPAND)
        actions=wx.BoxSizer(wx.HORIZONTAL)
        def _mk_btn(label,handler,art_name,tooltip="",primary=False):
            if icon_button is not None:
                return icon_button(panel,label,art_name=art_name,tooltip=tooltip,handler=handler,primary=primary)
            btn=wx.Button(panel,label=label);btn.Bind(wx.EVT_BUTTON,handler)
            if tooltip:btn.SetToolTip(tooltip)
            return btn
        preview_btn=_mk_btn("Preview",self.analyze,"preview","Analyze winding geometry and electrical model",primary=True)
        preview_btn.SetDefault();actions.Add(preview_btn,0,wx.RIGHT,6)
        view3d_btn=_mk_btn("3D View",self.open_3d_view,"run","Open the unified dark 3D field & transient viewer")
        actions.Add(view3d_btn,0,wx.RIGHT,6)
        apply_btn=_mk_btn("Apply to PCB",self.commit,"apply","Commit reviewed winding copper and vias to the PCB")
        actions.Add(apply_btn,0,wx.RIGHT,6)
        actions.Add(more_button(panel,[("Review placement",self.show_pcb),("Clear placement",self.clear_preview),
                                      ("Undo last apply",self.undo),("Redo",self.redo),
                                      ("Equivalent model & report…",self.equivalent_model),
                                      ("Export JSON…",self.export_json),("Export geometry CSV…",self.export_csv)]))
        right.Add(actions,0,wx.TOP,10)
        self.status=wx.StaticText(panel,label="Configure the winding, then preview.");right.Add(self.status,0,wx.TOP,8)
        root.Add(right,1,wx.EXPAND|wx.ALL,12);page_root.Add(root,1,wx.EXPAND);panel.SetSizer(page_root);return panel
    def model_page(self,parent):
        p=wx.Panel(parent);root=wx.BoxSizer(wx.VERTICAL);self.results=wx.ListCtrl(p,style=wx.LC_REPORT);self.results.InsertColumn(0,"Metric",width=270);self.results.InsertColumn(1,"Result",width=250);self.results.InsertColumn(2,"Model / review note",width=680);root.Add(self.results,1,wx.EXPAND|wx.ALL,10);p.SetSizer(root);return p
    def actuator_page(self,parent):
        p=wx.Panel(parent);root=wx.BoxSizer(wx.HORIZONTAL);rail=wx.ScrolledWindow(p,style=wx.VSCROLL);rail.SetMinSize((390,-1));rail.SetScrollRate(0,12);rs=wx.BoxSizer(wx.VERTICAL)
        concept=wx.StaticBoxSizer(wx.VERTICAL,rail,"Actuator and drive");cp=concept.GetStaticBox();grid=wx.FlexGridSizer(0,2,6,8);grid.AddGrowableCol(1,1)
        self.actuator=wx.Choice(cp,choices=["Voice coil","Linear solenoid","PCB coil motor","PCB magnetic torquer"]);self.actuator.SetSelection(0)
        self.external=wx.TextCtrl(cp,value="50");self.drive_mode=wx.Choice(cp,choices=["Voltage step","Voltage sine","Current step","Current sine"]);self.drive_mode.SetSelection(0)
        for label,control in (("Actuator concept",self.actuator),("External field (uT)",self.external),("Drive waveform",self.drive_mode)):grid.Add(wx.StaticText(cp,label=label),0,wx.ALIGN_CENTER_VERTICAL);grid.Add(control,1,wx.EXPAND)
        concept.Add(grid,1,wx.EXPAND|wx.ALL,8);rs.Add(concept,0,wx.EXPAND|wx.ALL,8)
        mechanics=wx.StaticBoxSizer(wx.VERTICAL,rail,"Mechanical model");mp=mechanics.GetStaticBox();g=wx.FlexGridSizer(0,2,6,8);g.AddGrowableCol(1,1);self.motion_fields={}
        for label,key,value in (("Moving mass (ng)","mass_ng","1000000"),("Spring stiffness (N/m)","spring","1"),("Mechanical Q","mech_q","20"),("Damping (N s/m, 0=Q)","damping","0"),("Initial magnetic gap (um)","gap_um","500"),("Travel limit (um or urad)","stroke_um","1000"),("Opposing load (uN)","load_un","0"),("Static friction (uN)","friction_un","0"),("Drive frequency (Hz)","drive_hz","100"),("Duration (ms)","duration_ms","20"),("Requested step (us)","step_us","2"),("Temperature (K)","temperature","293.15"),("Rotor inertia (kg m2)","inertia","1e-10"),("Angular stiffness (N m/rad)","angular_stiffness","0")):
            control=wx.TextCtrl(mp,value=value);self.motion_fields[key]=control;g.Add(wx.StaticText(mp,label=label),0,wx.ALIGN_CENTER_VERTICAL);g.Add(control,1,wx.EXPAND)
        mechanics.Add(g,1,wx.EXPAND|wx.ALL,8);preset=wx.BoxSizer(wx.HORIZONTAL);macro=wx.Button(mp,label="Macro Preset");macro.Bind(wx.EVT_BUTTON,lambda e:self._motion_preset(False));nano=wx.Button(mp,label="Nano Screening Preset");nano.Bind(wx.EVT_BUTTON,lambda e:self._motion_preset(True));preset.Add(macro,1,wx.RIGHT,6);preset.Add(nano,1);mechanics.Add(preset,0,wx.EXPAND|wx.ALL,8);rs.Add(mechanics,0,wx.EXPAND|wx.LEFT|wx.RIGHT,8)
        run=wx.Button(rail,label="Run Coupled Motion Simulation");run.SetDefault();run.Bind(wx.EVT_BUTTON,self.run_dynamics);rs.Add(run,0,wx.EXPAND|wx.ALL,8);rail.SetSizer(rs);rail.FitInside();root.Add(rail,0,wx.EXPAND|wx.ALL,8)
        right=wx.BoxSizer(wx.VERTICAL);toolbar=wx.BoxSizer(wx.HORIZONTAL);self.animate=wx.ToggleButton(p,label="Animate Simulated Motion");self.animate.Bind(wx.EVT_TOGGLEBUTTON,lambda e:self.preview.set_animation(self.animate.GetValue()));toolbar.Add(self.animate,0,wx.RIGHT,8);export=wx.Button(p,label="Export Motion CSV...");export.Bind(wx.EVT_BUTTON,self.export_motion);toolbar.Add(export);right.Add(toolbar,0,wx.BOTTOM,8)
        self.motion_plot=MotionPlot(p);right.Add(self.motion_plot,1,wx.EXPAND|wx.BOTTOM,8);self.actuator_results=wx.ListCtrl(p,style=wx.LC_REPORT|wx.LC_HRULES|wx.LC_VRULES);self.actuator_results.InsertColumn(0,"Quantity",width=250);self.actuator_results.InsertColumn(1,"Estimate",width=220);self.actuator_results.InsertColumn(2,"Interpretation",width=520);right.Add(self.actuator_results,1,wx.EXPAND);root.Add(right,1,wx.EXPAND|wx.ALL,10);p.SetSizer(root);return p
    def _nets(self):
        try:return sorted(str(n) for n in self.board.GetNetsByName().keys() if str(n))
        except Exception:return []
    def _parse_float(self,key,label,fields=None):
        src=fields if fields is not None else self.fields
        raw=src[key].GetValue().strip()
        try:value=float(raw)
        except ValueError as exc:raise ValueError(f"Invalid number for '{label}': {raw!r}. Enter a valid numeric value.") from exc
        if not math.isfinite(value):raise ValueError(f"'{label}' must be a finite number, got {raw!r}.")
        return value
    def _parse_int(self,key,label,fields=None):
        src=fields if fields is not None else self.fields
        raw=src[key].GetValue().strip()
        try:value=float(raw)
        except ValueError as exc:raise ValueError(f"Invalid integer for '{label}': {raw!r}. Enter a whole number.") from exc
        if not math.isfinite(value) or value!=int(value):raise ValueError(f"'{label}' must be a whole number, got {raw!r}.")
        return int(value)
    def _apply_preset(self,name):
        preset=MAGNETICS_PRESETS.get(name)
        if not preset:return
        for key,value in preset["fields"].items():
            if key in self.fields:self.fields[key].SetValue(value)
        if "shape" in preset and self.shape.FindString(preset["shape"])!=wx.NOT_FOUND:
            self.shape.SetStringSelection(preset["shape"])
        if "connection" in preset and self.connection.FindString(preset["connection"])!=wx.NOT_FOUND:
            self.connection.SetStringSelection(preset["connection"])
        if "core" in preset and preset["core"] in self.catalog:
            self.core.SetValue(preset["core"])
        if "actuator" in preset and hasattr(self,"actuator") and self.actuator.FindString(preset["actuator"])!=wx.NOT_FOUND:
            self.actuator.SetStringSelection(preset["actuator"])
        self.status.SetLabel(f"Loaded preset: {name}. Click Preview to analyze.")
    def _spec(self):
        return CoilSpec(
            shape=self.shape.GetStringSelection(),
            outer_width_mm=self._parse_float('width','Width (mm)'),
            outer_height_mm=self._parse_float('height','Height (mm)'),
            turns=self._parse_int('turns','Turns / layer'),
            trace_width_mm=self._parse_float('trace','Trace width (mm)'),
            spacing_mm=self._parse_float('spacing','Spacing (mm)'),
            copper_um=self._parse_float('copper','Copper (µm)'),
            layers=self._parse_int('layers','Primary layers'),
            layer_connection=self.connection.GetStringSelection(),
            frequency_khz=self._parse_float('frequency','Frequency (kHz)'),
            current_a=self._parse_float('current','Current (A)'),
            voltage_v=self._parse_float('voltage','Voltage (V)'),
            core_name=self.core.GetValue(),
            secondary_turns=self._parse_int('secondary','Secondary turns'),
            secondary_layers=self._parse_int('secondary_layers','Secondary layers'),
            coupling=self._parse_float('coupling','Coupling'),
            external_field_ut=self._parse_float('external','External field (uT)',fields={'external':self.external}),
        )
    def _motion_spec(self):
        mf=self.motion_fields
        return MotionSpec(
            moving_mass_kg=self._parse_float('mass_ng','Moving mass (ng)',mf)*1e-12,
            spring_n_m=self._parse_float('spring','Spring stiffness (N/m)',mf),
            mechanical_q=self._parse_float('mech_q','Mechanical Q',mf),
            damping_ns_m=self._parse_float('damping','Damping (N s/m)',mf),
            initial_gap_m=self._parse_float('gap_um','Initial magnetic gap (um)',mf)*1e-6,
            stroke_limit_m=self._parse_float('stroke_um','Travel limit (um or urad)',mf)*1e-6,
            load_force_n=self._parse_float('load_un','Opposing load (uN)',mf)*1e-6,
            static_friction_n=self._parse_float('friction_un','Static friction (uN)',mf)*1e-6,
            drive_mode=self.drive_mode.GetStringSelection(),
            drive_frequency_hz=self._parse_float('drive_hz','Drive frequency (Hz)',mf),
            duration_s=self._parse_float('duration_ms','Duration (ms)',mf)*1e-3,
            time_step_s=self._parse_float('step_us','Requested step (us)',mf)*1e-6,
            temperature_k=self._parse_float('temperature','Temperature (K)',mf),
            rotor_inertia_kg_m2=self._parse_float('inertia','Rotor inertia (kg m2)',mf),
            angular_stiffness_nm_rad=self._parse_float('angular_stiffness','Angular stiffness (N m/rad)',mf),
        )
    def _motion_preset(self,nano):
        values={"mass_ng":"1","spring":"0.1","mech_q":"100","damping":"0","gap_um":"0.5","stroke_um":"0.2","load_un":"0","friction_un":"0","drive_hz":"100000","duration_ms":"0.2","step_us":"0.001","temperature":"293.15","inertia":"1e-24","angular_stiffness":"1e-12"} if nano else {"mass_ng":"1000000","spring":"1","mech_q":"20","damping":"0","gap_um":"500","stroke_um":"1000","load_un":"0","friction_un":"0","drive_hz":"100","duration_ms":"20","step_us":"2","temperature":"293.15","inertia":"1e-10","angular_stiffness":"0"}
        for key,value in values.items():self.motion_fields[key].SetValue(value)
        self.status.SetLabel("Nanoscale screening preset loaded; process-calibrated multiphysics validation is mandatory." if nano else "Macro-scale actuator preset loaded.")
    def analyze(self,_e):
        try:self._calculate(0);self._capture_review()
        except Exception as exc:wx.MessageBox(str(exc),"Magnetics analysis failed",wx.OK|wx.ICON_ERROR)
    def run_dynamics(self,_e):
        try:self._calculate(2)
        except Exception as exc:wx.MessageBox(str(exc),"Motion simulation failed",wx.OK|wx.ICON_ERROR)
    def _calculate(self,tab):
        self.clear_preview(None)
        self.result=MagneticsEngine.analyze(self._spec(),self.catalog,self.actuator.GetStringSelection())
        # Winding review must not depend on an unrelated mechanical time span.
        # Small coils can require far more integration steps than the default
        # actuator settings allow. Run that bounded solver only on its own action.
        if tab==2:
            MagneticsEngine.simulate_dynamics(self.result,self._motion_spec(),self.actuator.GetStringSelection())
        self.preview.show_result(self.result)
        self.motion_plot.show(self.result.dynamics)
        self._fill_results();self.tabs.SetSelection(tab)
        detail=(f"{len(self.result.dynamics.samples)} motion samples. {self.result.dynamics.validity}."
                if self.result.dynamics else "Run Coupled Motion Simulation for actuator results.")
        self.status.SetLabel(f"Analyzed {len(self.result.segments)} segments. PCB unchanged. {detail}")
        self.guide.set_step(2,"Review winding geometry and electrical results; run motion analysis when needed.")
    def _fill(self,table,rows):
        table.DeleteAllItems()
        for row in rows:i=table.InsertItem(table.GetItemCount(),row[0]);table.SetItem(i,1,row[1]);table.SetItem(i,2,row[2])
    def _fill_results(self):
        r=self.result;rows=[("Conductor length",f"{r.conductor_length_mm:.2f} mm","Includes approximate via barrel length"),("DC resistance",f"{r.resistance_dc_ohm:.5f} ohm","Copper bulk resistivity"),("AC resistance",f"{r.resistance_ac_ohm:.5f} ohm",f"First-order skin/proximity at {r.spec.frequency_khz:g} kHz"),("Inductance",f"{r.inductance_uh:.3f} uH",f"{r.core.name}; reduced-order winding/core model"),("Parasitic capacitance",f"{r.capacitance_pf:.2f} pF","Geometry-based estimate"),("Self resonance",f"{r.self_resonance_mhz:.3f} MHz","L-C estimate; stay well below for lumped operation"),("Quality factor",f"{r.quality_factor:.2f}","omega L / Rac"),("Copper loss",f"{r.copper_loss_w:.4f} W","I^2 Rac"),("Core loss",f"{r.core_loss_w:.4f} W","Catalog Steinmetz-like estimate"),("Saturation current",f"{r.saturation_current_a:.3f} A","Gap/core reluctance estimate")]
        if r.core.family!='Air' and r.core.loss_k==0:
            rows=[('Core loss','Uncharacterized','Supply calibrated loss coefficients; zero coefficient is not zero physical loss') if row[0]=='Core loss' else row for row in rows]
        if r.spec.secondary_turns:rows.extend((("Secondary inductance",f"{r.secondary_inductance_uh:.3f} uH","Turns-ratio estimate"),("Mutual inductance",f"{r.mutual_inductance_uh:.3f} uH",f"k={r.spec.coupling:g}"),("Turns ratio",f"1:{r.turns_ratio:.3f}","Primary effective turns to secondary")))
        self._fill(self.results,rows)
        d=r.dynamics
        motion_rows=[("Circuit field",f"{r.field_center_mt:.3f} mT","1D circuit; no spatial field solution")]
        if d:
            unit="rad" if d.mode=="Rotary" else "m"
            motion_rows.extend([
                ("Model validity",d.validity,"Read every warning before using results"),
                ("Peak force / torque",f"{d.peak_force_n:.6g} {'N m' if d.mode=='Rotary' else 'N'}","Position-dependent coupled estimate"),
                ("Force / torque constant",f"{d.force_constant_n_a:.6g} {'N m/A' if d.mode=='Rotary' else 'N/A'}","Local linearized transduction constant"),
                ("Force gradient",f"{d.force_gradient_n_m:.6g} N/m","Central difference at the initial position"),
                ("Peak acceleration",f"{d.peak_acceleration_m_s2:.6g} {unit}/s2","Includes spring, damping, load, and stiction inputs"),
                ("Peak speed",f"{d.peak_speed_m_s:.6g} {unit}/s","Coupled electrical-mechanical trajectory"),
                ("Peak travel",f"{d.peak_displacement_m:.6g} {unit}","Hard travel stop enforced"),
                ("Final position",f"{d.final_displacement_m:.6g} {unit}","At simulation end"),
                ("Mechanical resonance",f"{d.natural_frequency_hz:.6g} Hz","sqrt(k/m) or rotary equivalent"),
                ("Mechanical damping",f"{d.damping_ns_m:.6g} {'N m s/rad' if d.mode=='Rotary' else 'N s/m'}","Explicit value or derived from Q"),
                ("2% settling time","Not settled" if d.settling_time_s is None else f"{d.settling_time_s:.6g} s","Within simulated duration and travel clamp"),
                ("Thermal force noise",f"{d.thermal_force_noise_n_sqrt_hz:.6g} N/sqrt(Hz)","One-sided lumped viscous-damping estimate"),
                ("Brownian displacement RMS",f"{d.brownian_displacement_rms_m:.6g} {unit}","sqrt(kB T / k); excludes readout and surface noise"),
            ])
            motion_rows.extend((f"Warning {index}",warning,"Requires engineering disposition") for index,warning in enumerate(d.warnings,1))
        motion_rows.append(("Required validation","Coupled FEA + process data + prototype","Especially mandatory for MEMS/NEMS and nanoscale travel"))
        self._fill(self.actuator_results,motion_rows)
    def load_cores(self,_e):
        with wx.FileDialog(self,"Import core catalog",wildcard="JSON (*.json)|*.json",style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as d:
            if d.ShowModal()!=wx.ID_OK:return
            try:self.catalog=load_core_catalog(d.GetPath())
            except (OSError,ValueError,TypeError) as exc:
                wx.MessageBox(str(exc),'Core import failed',wx.OK|wx.ICON_ERROR,parent=self);return
            self.core.SetItems(sorted(self.catalog));self.core.SetValue("Air / no core")
    def edit_core(self,_e):
        from .core_ui import CoreEditor
        with CoreEditor(self,self.catalog.get(self.core.GetValue(),CORE_CATALOG['Air / no core'])) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            self.catalog[dialog.result.name]=dialog.result;self.core.SetItems(sorted(self.catalog));self.core.SetValue(dialog.result.name)
    def inspect_step_core(self,_e):
        from .core_ui import StepCoreDialog
        with wx.FileDialog(self,'Inspect STEP core',wildcard='STEP (*.step;*.stp)|*.step;*.stp',style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as file_dialog:
            if file_dialog.ShowModal()!=wx.ID_OK:return
            path=file_dialog.GetPath()
        with StepCoreDialog(self,path) as dialog:dialog.ShowModal()
    def core_sweep(self,_e):
        from .core_ui import CoreSweep
        try:
            spec=self._spec();turns=spec.turns*spec.layers if spec.layer_connection=='Series' else spec.turns
            if spec.core_name not in self.catalog:raise ValueError('Select a core first')
            with CoreSweep(self,self.catalog[spec.core_name],turns,spec.current_a) as dialog:dialog.ShowModal()
        except (TypeError,ValueError) as exc:wx.MessageBox(str(exc),'Core sweep failed',wx.OK|wx.ICON_ERROR,parent=self)
    def axisymmetric_field(self,_e):
        from .axisymmetric_ui import FieldDialog
        with FieldDialog(self) as dialog:dialog.ShowModal()
    def save_cores(self,_e):
        with wx.FileDialog(self,"Export core catalog",wildcard="JSON (*.json)|*.json",style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal()==wx.ID_OK:save_core_catalog(d.GetPath(),self.catalog)
    def _make_items(self):
        if not self.result:return []
        ox=self._parse_float('origin_x','Origin X (mm)');oy=self._parse_float('origin_y','Origin Y (mm)');items=[];net=None
        secondary_net=None
        if self.net.GetValue()!="<no net>":
            try:net=self.board.GetNetsByName()[self.net.GetValue()]
            except Exception:pass
        if self.secondary_net.GetValue()!="<no net>":
            try:secondary_net=self.board.GetNetsByName()[self.secondary_net.GetValue()]
            except Exception:pass
        copper=max(1,int(getattr(self.board,"GetCopperLayerCount",lambda:2)()))
        required=self.result.spec.layers+(self.result.spec.secondary_layers if self.result.spec.secondary_turns else 0)
        if required>copper:raise ValueError(f"The windings require {required} copper layers, but this PCB exposes {copper}.")
        for s in self.result.segments:
            track=pcbnew.PCB_TRACK(self.board);track.SetStart(point(ox+s.x1_mm,oy+s.y1_mm));track.SetEnd(point(ox+s.x2_mm,oy+s.y2_mm));track.SetWidth(pcbnew.FromMM(s.width_mm));track.SetLayer(copper_layer(s.layer,copper,total_layers=required));selected_net=secondary_net if s.winding=="Secondary" else net
            if selected_net is not None:track.SetNet(selected_net)
            items.append(track)
        outer_layers={int(pcbnew.F_Cu),int(pcbnew.B_Cu)}
        for v in self.result.vias:
            via=pcbnew.PCB_VIA(self.board);via.SetPosition(point(ox+v.x_mm,oy+v.y_mm));via.SetWidth(pcbnew.FromMM(max(.6,self.result.spec.trace_width_mm*1.8)));via.SetDrill(pcbnew.FromMM(max(.3,self.result.spec.trace_width_mm*.7)))
            la=copper_layer(v.from_layer,copper,total_layers=required);lb=copper_layer(v.to_layer,copper,total_layers=required)
            via.SetViaType(pcbnew.VIATYPE_THROUGH if {la,lb} == outer_layers else (pcbnew.VIATYPE_BLIND if {la,lb} & outer_layers else pcbnew.VIATYPE_BURIED))
            via.SetLayerPair(la,lb)
            selected_net=secondary_net if v.winding=="Secondary" else net
            if selected_net is not None:via.SetNet(selected_net)
            items.append(via)
        validate_placement(self.board,items,pcbnew)
        if hasattr(pcbnew,"Refresh"):pcbnew.Refresh()
        return items
    def _new_group(self, items, name=""):
        validate_placement(self.board,items,pcbnew)
        return super()._new_group(items,name)

    def _persistent_groups(self):
        return [g for g in getattr(self.board,"Groups",lambda:[])() if str(getattr(g,"GetName",lambda:"")()).startswith("WayriCAD Planar Magnetics Commit")]
    def _group_items(self,group):
        for name in ("GetItems","GetBoardItems"):
            try:return list(getattr(group,name)())
            except Exception:pass
        return []
    def open_3d_view(self,_event=None):
        board_path=self.board.GetFileName() if hasattr(self.board,"GetFileName") else None
        payload={"magnetic_result":asdict(self.result)} if self.result is not None else None
        try:
            from wayricad_runtime.webview_3d import open_3d_analysis_window
            open_3d_analysis_window(self,board_path=board_path,result_payload=payload,
                                    title="WayriCAD Quick Magnetics — 3D View",
                                    profile_badges={"Mode":"Winding & Core 3D"})
        except Exception as exc:
            wx.MessageBox(str(exc),"WayriCAD Quick Magnetics 3D View",wx.OK|wx.ICON_ERROR,self)
    def export_json(self,_e):
        if not self.result:return
        with wx.FileDialog(self,"Export magnetic model",wildcard="JSON (*.json)|*.json",style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal()==wx.ID_OK:Path(d.GetPath()).write_text(json.dumps(asdict(self.result),indent=2),encoding="utf-8")
    def equivalent_model(self,_e):
        if not self.result:self.analyze(None)
        if not self.result:return
        from .equivalent_ui import EquivalentDialog
        with EquivalentDialog(self,self.result,self.board.GetFileName()) as dialog:dialog.ShowModal()
    def motor_workbench(self,_e):
        from .motor_ui import MotorDialog
        with MotorDialog(self,self.board.GetFileName()) as dialog:dialog.ShowModal()
    def export_csv(self,_e):
        if not self.result:return
        with wx.FileDialog(self,"Export winding geometry",wildcard="CSV (*.csv)|*.csv",style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal()!=wx.ID_OK:return
            with open(d.GetPath(),"w",newline="",encoding="utf-8") as h:w=csv.writer(h);w.writerow(("winding","layer","x1_mm","y1_mm","x2_mm","y2_mm","width_mm"));w.writerows((s.winding,s.layer,s.x1_mm,s.y1_mm,s.x2_mm,s.y2_mm,s.width_mm) for s in self.result.segments)
    def export_motion(self,_e):
        if not self.result or not self.result.dynamics:return
        with wx.FileDialog(self,"Export actuator motion",wildcard="CSV (*.csv)|*.csv",style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal()!=wx.ID_OK:return
            with open(d.GetPath(),"w",newline="",encoding="utf-8") as h:
                writer=csv.writer(h);writer.writerow(("time_s","displacement_m_or_rad","velocity_m_s_or_rad_s","acceleration_m_s2_or_rad_s2","current_a","force_n_or_torque_nm"))
                writer.writerows((s.time_s,s.displacement_m,s.velocity_m_s,s.acceleration_m_s2,s.current_a,s.force_n) for s in self.result.dynamics.samples)
    def on_close(self,event):self.preview.set_animation(False);self.clear_preview(None);event.Skip()

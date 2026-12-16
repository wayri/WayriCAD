"""Native detached winding designer."""
from pathlib import Path
import json
import threading
import wx
from .design import PRESETS, preset, layout
from .study import _evaluate, inspect_field
from .export import text, export
from .report import summary

from .viewport import View


class Window(wx.Frame):
    def __init__(self, parent=None):
        super().__init__(parent,title="WayriCAD Quick Magnetics · engineering preview",size=(1400,900))
        self.SetSize(wx.Size(min(self.FromDIP(1500),wx.GetDisplaySize().width-45),min(self.FromDIP(990),wx.GetDisplaySize().height-95)))
        panel = wx.Panel(self)
        root = wx.BoxSizer(wx.VERTICAL)
        panel.SetSizer(root)
        from wayricad_runtime.layout import install_accessibility
        install_accessibility(self)
        bar = wx.WrapSizer(wx.HORIZONTAL)
        root.Add(bar,0,wx.EXPAND|wx.ALL,6)
        choices = wx.Choice(panel,choices=list(PRESETS))
        choices.SetSelection(0)
        choices.Bind(wx.EVT_CHOICE,lambda e:self.load(preset(e.GetSelection())))
        bar.Add(choices,0,wx.RIGHT,6)
        for label,action in [("New stack",self.wizard),("Open study", self.open_file),("Save",self.save_file),("Run", self.run),
                             ("Inspect 3D",self.inspect_stack),("Export coupons",self.output),("EMerge H field",self.field)]:
            button = wx.Button(panel,label=label,style=wx.BU_EXACTFIT)
            if label=="Inspect 3D":self.view_button = button
            icon={"Inspect 3D":wx.ART_FIND,"New stack":wx.ART_NEW,"Open study":wx.ART_FILE_OPEN,"Save":wx.ART_FILE_SAVE,
                  "Run":wx.ART_GO_FORWARD,"Export coupons":wx.ART_FOLDER,"EMerge H field":wx.ART_FIND}[label]
            bitmap=wx.ArtProvider.GetBitmap(icon,wx.ART_BUTTON,panel.FromDIP(wx.Size(16,16)))
            if bitmap.IsOk():
                button.SetBitmap(bitmap)
            if label=="Run":
                button.SetFont(button.GetFont().Bold())
            button.Bind(wx.EVT_BUTTON,action)
            bar.Add(button,0,wx.RIGHT,4)
            if label=="Export coupons":
                self.export = button
            if label=="Run":
                self.run_button = button
        split = wx.SplitterWindow(panel,style=wx.SP_LIVE_UPDATE)
        root.Add(split,1,wx.EXPAND|wx.ALL,6)
        left = wx.Notebook(split)
        form = wx.ScrolledWindow(left)
        form.SetScrollRate(0,10)
        form.SetSizer(wx.BoxSizer(wx.VERTICAL))
        left.AddPage(form,"Dimensions")
        self.edit = wx.TextCtrl(left,style=wx.TE_MULTILINE|wx.TE_DONTWRAP)
        left.AddPage(self.edit,"Stack & paths · JSON")
        from .routing import SHAPES
        self.shape=wx.Choice(form,choices=list(SHAPES))
        self.auto=wx.CheckBox(form,label="Screen 3C95 core assemblies")
        self.auto.Bind(wx.EVT_CHECKBOX,self.invalidate)
        self.shape.Bind(wx.EVT_CHOICE,self.change_contour)
        for ctrl in (wx.StaticText(form,label="Winding contour"),self.shape,self.auto):
            form.Sizer.Add(ctrl,0,wx.EXPAND|wx.ALL,5)
        self.live=wx.CheckBox(form,label="Live electrical updates")
        self.live.SetValue(True)
        self.review=wx.CheckBox(form,label="Operating corners · E32 forward")
        self.rank=wx.Button(form,label="Compare 24 forward designs…")
        self.rank.Bind(wx.EVT_BUTTON,self.compare_designs)
        form.Sizer.Add(self.rank,0,wx.EXPAND|wx.ALL,5)
        self.advanced=wx.Button(form,label="AC, ferrite, EMI and published cases…")
        self.advanced.Bind(wx.EVT_BUTTON,self.study_options)
        form.Sizer.Add(self.advanced,0,wx.EXPAND|wx.ALL,5)
        self.advanced_save=wx.Button(form,label="Save advanced results…")
        self.advanced_save.Disable()
        self.advanced_save.Bind(wx.EVT_BUTTON,lambda e:self.choose(
            lambda p:p.write_text(text(self.advanced_data),encoding="utf-8"),save=True))
        form.Sizer.Add(self.advanced_save,0,wx.EXPAND|wx.ALL,5)
        self.field_button=wx.Button(form,label="3D field section…")
        self.field_button.Bind(wx.EVT_BUTTON,self.field_section)
        form.Sizer.Add(self.field_button,0,wx.EXPAND|wx.ALL,5)
        self.heat=wx.CheckBox(form,label="Include QuickTherm · 25 °C ambient")
        self.film=wx.TextCtrl(form,value="150")
        for ctrl in (self.live,self.review,self.heat):
            form.Sizer.Add(ctrl,0,wx.ALL,5)
            ctrl.Bind(wx.EVT_CHECKBOX,self.invalidate)
        form.Sizer.Add(wx.StaticText(form,label="Effective cooling per face · W/m²K"),0,wx.LEFT,7)
        form.Sizer.Add(self.film,0,wx.EXPAND|wx.ALL,5)
        self.film.Bind(wx.EVT_TEXT,self.invalidate)
        self.hf=wx.CheckBox(form,label="Harmonic sharing + solder heat")
        self.hf.Bind(wx.EVT_CHECKBOX,self.invalidate)
        form.Sizer.Add(self.hf,0,wx.ALL,5)
        self.cool={}
        for key,label in (("collector_cm2","Passive area · cm² (0 for bare)"),
                          ("core_clamp_K_W","Core clamp · K/W (blank for none)"),
                          ("terminal_joint_mohm","External solder · mΩ per terminal")):
            form.Sizer.Add(wx.StaticText(form,label=label),0,wx.LEFT|wx.TOP,7)
            self.cool[key]=wx.TextCtrl(form)
            self.cool[key].Bind(wx.EVT_TEXT,self.invalidate)
            form.Sizer.Add(self.cool[key],0,wx.EXPAND|wx.LEFT|wx.RIGHT,7)
        self.air_button=wx.Button(form,label="3D cooling · air / vacuum…")
        self.air_button.Bind(wx.EVT_BUTTON,self.air_study)
        form.Sizer.Add(self.air_button,0,wx.ALL|wx.EXPAND,5)
        self.polygon={}
        grid=wx.FlexGridSizer(cols=2,hgap=6,vgap=3)
        grid.AddGrowableCol(1)
        for key,label in [("sides","Sides · 5–48"),("aspect","Height / width"),
                          ("rotation_deg","Rotation · °"),("corner_cut","Corner cut · 0–0.45")]:
            ctrl=wx.TextCtrl(form)
            self.polygon[key]=ctrl
            ctrl.Bind(wx.EVT_TEXT,self.invalidate)
            grid.Add(wx.StaticText(form,label=label),0,wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl,1,wx.EXPAND)
        form.Sizer.Add(grid,0,wx.EXPAND|wx.ALL,6)
        self.power=wx.TextCtrl(form)
        self.power.Bind(wx.EVT_TEXT,self.invalidate)
        form.Sizer.Add(wx.StaticText(form,label="Forward output · W"),0,wx.LEFT|wx.TOP,7)
        form.Sizer.Add(self.power,0,wx.EXPAND|wx.LEFT|wx.RIGHT,7)
        form.Sizer.Add(wx.StaticText(form,label="Vias per layer transition"),0,wx.LEFT|wx.TOP,7)
        self.bank=wx.Choice(form,choices=["1 · single","2 · pair","4 · square","6 · 3 × 2"])
        form.Sizer.Add(self.bank,0,wx.EXPAND|wx.LEFT|wx.RIGHT,7)
        self.bank.Bind(wx.EVT_CHOICE,self.invalidate)
        self.pin_mode=wx.CheckBox(form,label="Copper rods in plated holes")
        self.pin_mode.Bind(wx.EVT_CHECKBOX,self.invalidate)
        self.find_bank=wx.Button(form,label="Optimize transitions…")
        self.find_bank.Bind(wx.EVT_BUTTON,self.optimize_bank)
        self.details=wx.CheckBox(form,label="Mesh individual contacts on Run")
        self.details.Bind(wx.EVT_CHECKBOX,self.invalidate)
        for item in (self.pin_mode,self.find_bank,self.details):
            form.Sizer.Add(item,0,wx.EXPAND|wx.ALL,5)
        self.fields = {}
        for key,label in [("diameter_mm","Winding width · mm"),("hole_mm","Core opening width · mm"),("slot_height_mm","Slot height · mm (optional)"),
                          ("width_mm","Copper width · mm"),("space_mm","Turn gap · mm"),("drill_mm","Drill · mm"),("plating_mm","Barrel plating · mm"),
                          ("bank_target_A_mm2","Screening target · A/mm²"),
                          ("rod_mm","Rod diameter · mm"),("joint_mohm","Solder per face · mΩ"),
                          ("frequency_kHz","Switching · kHz"),("temperature_C","Copper · °C"),
                          ("step_V","Pulse and interface step · V"),("rise_ns","Edge time · ns"),
                          ("field_T","Radial field · T (optional)"),
                          ("si_reference_mm","SI plane height · mm (optional)")]:
            form.Sizer.Add(wx.StaticText(form,label=label),0,wx.LEFT|wx.TOP,7)
            ctrl = wx.TextCtrl(form)
            self.fields[key] = ctrl
            form.Sizer.Add(ctrl,0,wx.EXPAND|wx.LEFT|wx.RIGHT,7)
            ctrl.Bind(wx.EVT_TEXT,self.invalidate)
        self.edit.Bind(wx.EVT_TEXT,self.invalidate)
        self.left=left
        pulse=wx.ScrolledWindow(left)
        pulse.SetScrollRate(0,10)
        pulse.SetSizer(wx.BoxSizer(wx.VERTICAL))
        left.AddPage(pulse,"Pulse")
        link=wx.ScrolledWindow(left)
        link.SetScrollRate(0,10)
        link.SetSizer(wx.BoxSizer(wx.VERTICAL))
        left.AddPage(link,"Link")
        self.link_fields={}
        self.link_mode=wx.Choice(link,choices=["Air-core spirals","Differential plates"])
        self.link_mode.Bind(wx.EVT_CHOICE,self.invalidate)
        link.Sizer.Add(self.link_mode,0,wx.EXPAND|wx.ALL,6)
        msg=wx.StaticText(link,label="First layer drives the others. Example 2,1,3. Edit span, track width and spacing in Dimensions.")
        msg.Wrap(242)
        link.Sizer.Add(msg,0,wx.ALL,6)
        for key,label in [("layers","Physical layers · TX, RX…"),("count","Board copper layers"),
                          ("turns","Turns per spiral"),("gap","Dielectric gap · mm"),("er","Relative permittivity"),
                          ("mV","Drive amplitude · mV"),("frequency","Rate · kHz"),("rise","Full edge time · ns"),
                          ("duty_pct","Pulse duty · %"),("source_ohm","Source · Ω"),("load_ohm","Each receiver · Ω"),
                          ("input_pF","Each input · pF"),("threshold_mV","Peak threshold · mV")]:
            link.Sizer.Add(wx.StaticText(link,label=label),0,wx.LEFT|wx.TOP,6)
            ctrl=wx.TextCtrl(link)
            ctrl.Bind(wx.EVT_TEXT,self.invalidate)
            self.link_fields[key]=ctrl
            link.Sizer.Add(ctrl,0,wx.EXPAND|wx.LEFT|wx.RIGHT,6)
        self.pulse_fields={}
        hint=wx.StaticText(pulse,label="Choose a Pulse template above.\nSet amplitude, edge and frequency in Dimensions. Widths use half height.")
        hint.Wrap(245)
        pulse.Sizer.Add(hint,0,wx.ALL,7)
        for key,label in [("width_ns","Positive width · ns"),("reset_V","Negative reset magnitude · V"),
                          ("reset_ns","Reset width · ns"),("dead_ns","Delay before reset · ns"),
                          ("source_ohm","Driver resistance · Ω"),("load_ohm","Secondary load · Ω"),
                          ("load_pF","Total output capacitance · pF"),("leak_nH","Primary leakage · nH"),
                          ("AL_nH","Core AL · nH/turn²"),("area_mm2","Core area · mm²"),("limit_mT","Peak flux limit · mT")]:
            pulse.Sizer.Add(wx.StaticText(pulse,label=label),0,wx.LEFT|wx.TOP,7)
            ctrl=wx.TextCtrl(pulse)
            self.pulse_fields[key]=ctrl
            ctrl.Bind(wx.EVT_TEXT,self.invalidate)
            pulse.Sizer.Add(ctrl,0,wx.EXPAND|wx.LEFT|wx.RIGHT,7)
        self.balance=wx.Button(pulse,label="Balance reset volt-seconds")
        self.balance.Bind(wx.EVT_BUTTON,self.balance_reset)
        pulse.Sizer.Add(self.balance,0,wx.ALL|wx.EXPAND,7)
        right = wx.SplitterWindow(split,style=wx.SP_LIVE_UPDATE)
        top = wx.Panel(right)
        top.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.selector = wx.Choice(top)
        self.selector.Bind(wx.EVT_CHOICE,self.show_layer)
        controls=wx.WrapSizer(wx.HORIZONTAL)
        top.Sizer.Add(controls,0,wx.EXPAND|wx.BOTTOM,5)
        self.selector.SetMinSize((180,-1))
        controls.Add(self.selector,0,wx.RIGHT,5)
        for mode in ("Stack","Top","Side","Fit"):
            button=wx.Button(top,label=mode,style=wx.BU_EXACTFIT)
            button.Bind(wx.EVT_BUTTON,lambda e,k=mode:self.select_camera(k))
            controls.Add(button,0,wx.RIGHT,3)
        controls.Add(wx.StaticText(top,label="Spread"),0,wx.ALIGN_CENTER_VERTICAL|wx.LEFT,5)
        self.spread=wx.Slider(top,value=64,minValue=0,maxValue=140,size=(100,-1))
        self.spread.Bind(wx.EVT_SLIDER,self.spread_stack)
        controls.Add(self.spread,0,wx.ALIGN_CENTER_VERTICAL)
        self.focus_button=wx.ToggleButton(top,label="Focus",style=wx.BU_EXACTFIT)
        self.focus_button.Bind(wx.EVT_TOGGLEBUTTON,self.focus_workspace)
        controls.Add(self.focus_button,0,wx.LEFT,3)
        self.workspace=split,right,top
        self.view = View(top)
        self.view.on_pick=self.pick_layer
        top.Sizer.Add(self.view,1,wx.EXPAND)
        self.scope=wx.Panel(top)
        self.scope.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.scope.Bind(wx.EVT_PAINT,self.paint_pulse)
        self.scope.Bind(wx.EVT_SIZE,lambda e:self.scope.Refresh(False))
        top.Sizer.Add(self.scope,1,wx.EXPAND)
        self.scope.Hide()
        self.results = wx.TextCtrl(right,style=wx.TE_MULTILINE|wx.TE_READONLY)
        right.SetMinimumPaneSize(80)
        right.SplitHorizontally(top,self.results,-150)
        right.SetSashGravity(1)
        split.SetMinimumPaneSize(165)
        split.SplitVertically(left,right,self.FromDIP(305))
        self.CreateStatusBar()
        self.Bind(wx.EVT_CHAR_HOOK,self.focus_key)
        self.field_windows=[]
        self.generation = 0
        self.focus_section=None
        self.busy=False
        self.pending=None
        self.cached_key=None
        self.timer=wx.Timer(self)
        self.Bind(wx.EVT_TIMER,self.run,self.timer)
        from ..workstation import menu_bar
        from wayricad_runtime.help import open_help
        menu_bar(self, [
            ("&File", [("New stack…\tCtrl+N","add",self.wizard),
                       ("Open study…\tCtrl+O","open",self.open_file),
                       ("Save study…\tCtrl+S","save",self.save_file),
                       ("Export coupons…","report",lambda _: self.output(None) if self.export.IsEnabled() else None),
                       ("Close\tCtrl+W","cancel",lambda _: self.Close())]),
            ("&View", [("Dimensions","settings",lambda _:left.SetSelection(0)),
                       ("Stack and paths","edit",lambda _:left.SetSelection(1)),
                       ("Inspect 3D","layers",self.inspect_stack)]),
            ("&Simulation", [("Cooling and vacuum…","probe",self.air_study), ("Run study\tF5","run",self.run),
                             ("Compare forward designs…","validate",lambda _:self.compare_designs(None) if self.rank.IsEnabled() else None),
                             ("Static field…","probe",lambda _:self.field_section(None) if self.field_button.IsEnabled() else None),
                             ("Import EMerge H field…","open",self.field)]),
            ("&Help", [("Stack designer guide","help",lambda _:open_help(self,Path(__file__).with_name('help.html')))])])
        self.load(preset())

    def inspect_stack(self,event=None):
        if self.view.data is None:
            self.SetStatusText("Run the current design to inspect it.")
            return
        from wayricad_runtime.inspect_3d import inspect_3d
        from ..workstation import winding_scene
        inspect_3d(self, lambda:winding_scene(self.used))

    def focus_key(self,e):
        if e.KeyCode==wx.WXK_F11:
            self.focus_button.SetValue(not self.focus_button.Value)
            self.focus_workspace(None)
        else:
            e.Skip()

    def focus_workspace(self,event):
        split,right,top=self.workspace
        self.Freeze()
        try:
            if self.focus_button.Value:
                self.sashes=split.GetSashPosition(),right.GetSashPosition()
                right.Unsplit(self.results)
                split.Unsplit(self.left)
                self.focus_button.SetLabel("Restore")
            else:
                self.left.Show()
                self.results.Show()
                split.SplitVertically(self.left,right,self.sashes[0])
                right.SplitHorizontally(top,self.results,self.sashes[1])
                self.focus_button.SetLabel("Focus")
            self.Layout()
        finally:
            self.Thaw()
        self.view.Refresh(False)

    def spread_stack(self,event):
        self.view.space=self.spread.Value/100
        if self.view.data and self.view.data[2] is not None or self.scope.IsShown():
            self.pick_layer(None)
        if self.spread.Value and abs(self.view.tilt)>1.50:
            self.view.camera("Stack")
        self.view.Refresh(False)

    def pick_layer(self,k):
        if not self.selector.Count or k not in self.keys:
            return
        self.selector.SetSelection(self.keys.index(k))
        self.show_layer(True)

    def select_camera(self,key):
        if self.scope.IsShown() or key=="Stack":
            self.pick_layer(None)
        self.view.camera(key)

    def wizard(self,event):
        from .design import allocate
        with wx.Dialog(self,title="Build a winding stack") as dialog:
            outer = wx.BoxSizer(wx.VERTICAL)
            dialog.SetSizer(outer)
            form = wx.FlexGridSizer(cols=2,hgap=14,vgap=9)
            outer.Add(form,0,wx.ALL,14)
            kind = wx.Choice(dialog,choices=["Transformer","Inductor","Actuator"])
            kind.SetSelection(0)
            layers = wx.SpinCtrl(dialog,min=1,max=32,initial=8)
            strands = wx.SpinCtrl(dialog,min=1,max=16,initial=1)
            turns = wx.SpinCtrl(dialog,min=1,max=64,initial=2)
            amps = wx.TextCtrl(dialog,value="1")
            second = wx.TextCtrl(dialog,value="1")
            flex = wx.CheckBox(dialog,label="Polyimide flex")
            transpose = wx.CheckBox(dialog,label="Rotate parallel paths")
            for label,ctrl in [("Application",kind),("Copper layers",layers),("Parallel paths",strands),
                               ("Turns per layer",turns),("Drive RMS · A",amps),("Secondary RMS · A",second),
                               ("Material",flex),("Transposition",transpose)]:
                form.Add(wx.StaticText(dialog,label=label),0,wx.ALIGN_CENTER_VERTICAL)
                form.Add(ctrl)
            outer.Add(wx.StaticText(dialog,label="Starts a new air-core study with equal sections.\nEdit individual turns and boards in Stack & paths."),0,wx.ALL,12)
            outer.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALL|wx.ALIGN_RIGHT,10)
            dialog.Fit()
            while dialog.ShowModal()==wx.ID_OK:
                try:
                    self.load(allocate(kind.StringSelection,layers.Value,strands.Value,turns.Value,
                                       flex.Value,transpose.Value,float(amps.Value),float(second.Value)))
                    return
                except ValueError as exc:
                    wx.MessageBox(str(exc),"Stack dimensions",parent=self)

    def balance_reset(self,event):
        try:
            p=self.pulse_fields
            magnitude=float(self.fields["step_V"].Value)*float(p["width_ns"].Value)/float(p["reset_ns"].Value)
            p["reset_V"].SetValue(f"{magnitude:.12g}")
        except (ValueError,ZeroDivisionError):
            self.SetStatusText("Enter valid amplitude and positive widths before balancing.")

    def paint_pulse(self,event):
        dc=wx.AutoBufferedPaintDC(self.scope)
        dc.SetBackground(wx.Brush("#f5f8fc"))
        dc.Clear()
        if self.link_result:
            from .link_view import graph
            graph(dc,self.link_result,*self.scope.GetClientSize())
            return
        if not self.pulse_result:
            return
        t=self.pulse_result["trace"]
        w,h=self.scope.GetClientSize()
        if w<170 or h<160:
            return
        dc.SetTextForeground("#12344b")
        dc.DrawText("Blue source   /   Orange first   /   Teal periodic",8,4)
        for i,keys in enumerate([["source_V","first_V","output_V"],["first_mT","periodic_mT"]]):
            high=max(max(t[k]) for k in keys)
            low=min(min(t[k]) for k in keys)
            top=32+i*(h-50)//2
            height=(h-50)//2-12
            y=lambda v:top+int((high-v)*height/(high-low))
            unit=" V" if i==0 else " mT"
            for v in (low,high):
                dc.DrawText(f"{v:.3g}"+unit,3,y(v)-8)
            dc.SetPen(wx.Pen("#b6c5d1"))
            dc.DrawLine(82,y(0),w-10,y(0))
            for key,color in zip(keys,["#4272c5","#e48222","#007b75"][-len(keys):]):
                dc.SetPen(wx.Pen(color,2))
                dc.DrawLines([(82+int((w-92)*x/t["time_ns"][-1]),y(v)) for x,v in zip(t["time_ns"],t[key])])
        dc.DrawText(f'0 to {t["time_ns"][-1]:.4g} ns',w//2-44,h-21)

    def change_contour(self,event):
        self.show_polygon()
        self.invalidate(event)

    def show_polygon(self):
        for ctrl in self.polygon.values():
            ctrl.Enable(self.shape.StringSelection=="Polygon")

    def invalidate(self, event=None):
        self.timer.Stop()
        for window in self.field_windows:
            if window and not window.IsBeingDeleted():
                window.Destroy()
        self.field_windows.clear()
        self.generation += 1
        self.advanced_save.Disable()
        self.advanced_data=None
        self.view_button.Disable()
        self.export.Disable()
        self.results.Clear()
        self.link_result=None
        self.pulse_result=None
        self.scope.Refresh(False)
        if self.selector.Count and self.selector.Selection>=0:
            self.focus_section=self.keys[self.selector.Selection] if self.selector.Selection<len(self.keys) else "pulse"
        self.selector.Clear()
        self.view.data=None
        self.view.hit=None
        self.view.Refresh()
        if event is not None and self.live.Value:
            self.timer.StartOnce(160)
            self.SetStatusText("Refreshing winding study…")
        else:
            self.SetStatusText("Run to update geometry and results")

    def study_options(self,event):
        from . import advanced
        try:
            d=self.inputs()
        except Exception as exc:
            self.SetStatusText(str(exc))
            return
        options=advanced.templates(d)
        with wx.Dialog(self,title="Research studies · E32 paired or published EI38",size=(640,575),
                       style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER) as dialog:
            box=wx.BoxSizer(wx.VERTICAL)
            dialog.SetSizer(box)
            select=wx.Choice(dialog,choices=["3D copper current · opposed 1 A RMS","Six-node capacitance",
                "Common-mode spectrum · assumed fixture","Nonlinear ferrite · synthetic default",
                "EI38 publication · independent of current design"])
            select.SetSelection(0)
            editor=wx.TextCtrl(dialog,style=wx.TE_MULTILINE|wx.TE_DONTWRAP)
            hint=wx.StaticText(dialog,label="Edit JSON assumptions below. Ferrite needs a measured table for material predictions.\nVoltage order is start, midpoint, end for primary then secondary.")
            def load(e=None):
                editor.ChangeValue(text(options[list(options)[select.Selection]]))
            select.Bind(wx.EVT_CHOICE,load)
            load()
            for item in (select,hint,editor):
                box.Add(item,int(item==editor),wx.EXPAND|wx.ALL,8)
            box.Add(dialog.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.EXPAND|wx.ALL,8)
            dialog.Layout()
            if dialog.ShowModal()!=wx.ID_OK:
                return
            kind=list(options)[select.Selection]
            try:
                cfg=json.loads(editor.Value)
            except ValueError as exc:
                self.SetStatusText(str(exc))
                return
        token=self.generation
        self.advanced.Disable()
        self.advanced_save.Disable()
        self.SetStatusText("Computing "+kind+" · results will appear below the winding")
        def finish(value,error):
            if not self:
                return
            self.advanced.Enable()
            if token!=self.generation:
                return
            self.advanced_data=value
            self.advanced_save.Enable(value is not None)
            self.results.Value=error if error else advanced.summary(value)
            self.SetStatusText(error or "Advanced results ready · screening only")
        def worker():
            try:
                wx.CallAfter(finish,advanced.run(d,kind,cfg),"")
            except Exception as exc:
                wx.CallAfter(finish,None,str(exc))
        threading.Thread(target=worker,daemon=True).start()

    def field_section(self,event):
        choices=["Balanced leakage","Primary only","Secondary only","Tied-winding capacitance"]
        with wx.SingleChoiceDialog(self,"E32 paired · 0.6 mm preview · check mesh before use","Static field",choices) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:
                return
            mode=("balanced","primary","secondary","electric")[dlg.GetSelection()]
        try:
            d=self.inputs()
        except Exception as exc:
            self.SetStatusText(str(exc))
            return
        token=self.generation
        self.field_button.Disable()
        self.SetStatusText("Computing 3D static field…")

        def done(result,arrays,error):
            if not self:
                return
            self.field_button.Enable()
            if self.generation!=token:
                return
            if error:
                self.SetStatusText(error)
                return
            from .field_view import show
            show(self,result,arrays,token)
            self.SetStatusText("Static field preview ready · verify mesh and material assumptions")

        def work():
            try:
                from .fields3d import solve3d
                data={}
                result=solve3d(d,.6,mode=mode,capture=data)
                wx.CallAfter(done,result,data,"")
            except Exception as exc:
                wx.CallAfter(done,None,None,str(exc))
        threading.Thread(target=work,daemon=True).start()

    def compare_designs(self,event):
        token=self.generation
        self.rank.Disable()
        self.SetStatusText("Comparing 48 → 12 V templates across load, input and build tolerances…")

        def done(rows,error):
            if not self:
                return
            self.rank.Enable()
            if token!=self.generation:
                return
            if error:
                self.SetStatusText(error)
                return
            labels=[]
            for row in rows:
                w=row["worst"]
                state=", ".join(row["blockers"]) or ("Pareto" if row["pareto"] else "Eligible")
                labels.append(f'{row["style"]}  {row["design"]["boards"][0]["copper_um"]} µm   ·   {w["loss_W"]:.2f} W   ·   {w["leakage_nH"]:.1f} nH   ·   {w["efficiency"]:.2%}   ·   {state}')
            self.SetStatusText("Comparison complete · screening only")
            with wx.SingleChoiceDialog(self,"Worst total loss, leakage and efficiency. OK replaces current inputs.\nBlocked designs remain available for inspection.","200 W forward templates",labels) as dialog:
                if dialog.ShowModal()==wx.ID_OK and self.generation==token:
                    self.review.SetValue(True)
                    self.load(rows[dialog.GetSelection()]["design"])

        def work():
            try:
                from .robust import compare
                wx.CallAfter(done,compare(),"")
            except Exception as exc:
                wx.CallAfter(done,[],str(exc))
        threading.Thread(target=work,daemon=True).start()

    def load(self,d):
        d=dict(d)
        d.setdefault("slot_height_mm",None)
        d.setdefault("bank_target_A_mm2",35.)
        self.pin_mode.SetValue(bool(d.get("rod_mm") or d.get("stack_pins")))
        d.setdefault("rod_mm",d.get("pin_mm",.25) if len(d["boards"])>1 else .25)
        d.setdefault("joint_mohm",d.get("contact_mohm",.1) if len(d["boards"])>1 else .1)
        self.pin_mode.Enable(d.get("drive")!="coupler")
        self.find_bank.Enable(d.get("drive")=="forward")
        self.hf.Enable(self.find_bank.Enabled)
        self.hf.Value=bool(d.pop("harmonic_contacts",False))
        self.film.ChangeValue(str(d.pop("film_h",8 if self.hf.Value else 150)))
        for key,default in (("collector_cm2",0),("core_clamp_K_W",""),("terminal_joint_mohm",.1)):
            self.cool[key].ChangeValue(str(d.pop(key,default)))
        self.details.Enable(self.find_bank.Enabled)
        if not self.find_bank.Enabled:
            self.details.SetValue(False)
        for key in self.fields:
            if key not in d:
                raise ValueError(f"Missing setting {key}")
        rest=dict(d)
        profile=rest.pop("polygon",dict(sides=8,aspect=1.0,rotation_deg=0,corner_cut=0))
        if rest.get("shape","Circle") not in self.shape.Items:
            raise ValueError("Unknown contour")
        enabled=rest.get("drive")=="pulse"
        pulse=rest.pop("pulse",{})
        for key,ctrl in self.pulse_fields.items():
            ctrl.ChangeValue(str(pulse.get(key,"")))
            ctrl.Enable(enabled)
        self.balance.Enable(enabled)
        for item in (self.heat,self.review,self.auto):
            item.Enable(not enabled)
        if enabled:
            self.heat.SetValue(False)
            self.review.SetValue(False)
            self.left.SetSelection(2)
        elif self.left.Selection==2:
            self.left.SetSelection(0)
        is_link=rest.get("drive")=="coupler"
        self.bank.SetSelection((1,2,4,6).index(rest.pop("via_count",1)))
        self.bank.Enable(not is_link and len(rest["boards"])==1)
        self.link_mode.Enable(is_link)
        for ctrl in self.link_fields.values():
            ctrl.Enable(is_link)
        for item in (self.shape,self.advanced,self.field_button):
            item.Enable(not is_link)
        for key in ("step_V","rise_ns","frequency_kHz","hole_mm","slot_height_mm","field_T","si_reference_mm"):
            self.fields[key].Enable(not is_link)
        if is_link:
            for item in (self.auto,self.heat,self.review):
                item.SetValue(False)
                item.Disable()
            self.left.SetSelection(3)
            q=rest.pop("link")
            b=rest["boards"][0]
            self.link_mode.SetSelection(int(q["mode"]=="capacitive"))
            params=dict(q,count=b["layers"],gap=b["gap_mm"],er=b["er"],
                        mV=d["step_V"]*1000,frequency=d["frequency_kHz"],rise=d["rise_ns"],
                        layers=",".join(map(str,q["layers"])))
            for k,ctrl in self.link_fields.items():
                ctrl.ChangeValue(str(params[k]))
            rest["boards"]=[{k:v for k,v in b.items() if k not in ("layers","gap_mm","er")}]
        elif self.left.Selection==3:
            self.left.SetSelection(0)
        self.power.ChangeValue(str(rest.pop("output_W","")))
        self.power.Enable(rest.get("drive")=="forward")
        self.shape.SetStringSelection(rest.pop("shape","Circle"))
        self.auto.SetValue(rest.pop("auto_core",False))
        for key,ctrl in self.polygon.items():
            ctrl.ChangeValue(str(profile[key]))
        self.show_polygon()
        for key,ctrl in self.fields.items():
            value=rest.pop(key)
            ctrl.ChangeValue("" if value is None else str(value))
        self.edit.ChangeValue(text(rest))
        self.view.camera("Stack")
        self.invalidate()
        self.focus_section=None
        self.run()

    def inputs(self):
        d=json.loads(self.edit.Value)
        if self.bank.Selection>0:
            d["via_count"]=(1,2,4,6)[self.bank.Selection]
        if d.get("drive")=="pulse":
            d["pulse"]={key:float(ctrl.Value) for key,ctrl in self.pulse_fields.items()}
        if self.power.Enabled:
            if self.hf.Value:
                d["harmonic_contacts"]=True
            d["film_h"]=float(self.film.Value)
            for key,ctrl in self.cool.items():
                if ctrl.Value.strip():
                    d[key]=float(ctrl.Value)
            d["output_W"]=float(self.power.Value)
        d.update(shape=self.shape.StringSelection,auto_core=self.auto.Value)
        if d["shape"]=="Polygon":
            d["polygon"]={k:(int if k=="sides" else float)(v.Value) for k,v in self.polygon.items()}
        if self.auto.Value and d.get("core") is None:
            raise ValueError("Choose a transformer template or specify core pulse duty in Stack & paths.")
        for key,ctrl in self.fields.items():
            d[key]=float(ctrl.Value) if ctrl.Value.strip() else None
        if self.pin_mode.Value and not d.get("rod_mm"):
            raise ValueError("Enter a positive rod diameter")
        d.pop("stack_pins",None)
        if not self.pin_mode.Value:
            d.pop("rod_mm")
            d.pop("joint_mohm")
        elif len(d["boards"])>1:
            d.update(stack_pins=True,pin_mm=d.pop("rod_mm"),contact_mohm=d.pop("joint_mohm"))
        if d.get("drive")=="coupler":
            c={k:v.Value.strip() for k,v in self.link_fields.items()}
            d["step_V"]=float(c.pop("mV"))/1000
            d["frequency_kHz"]=float(c.pop("frequency"))
            d["rise_ns"]=float(c.pop("rise"))
            d["boards"][0].update(layers=int(c.pop("count")),gap_mm=float(c.pop("gap")),er=float(c.pop("er")))
            layers=[int(v) for v in c.pop("layers").split(",")]
            turns=int(c.pop("turns"))
            d["link"]=dict(mode=("magnetic","capacitive")[self.link_mode.Selection],
                           layers=layers,turns=turns,**{k:float(v) for k,v in c.items()})
        return d

    def show_layer(self,event=None):
        plot=self.selector.Selection>=len(self.keys) and (self.pulse_result is not None or self.link_result is not None)
        self.scope.Show(plot)
        self.view.Show(not plot)
        self.view.GetParent().Layout()
        if plot:
            self.focus_section="pulse"
            self.scope.Refresh(False)
            return
        if self.selector.Count and self.selector.Selection>=0:
            self.focus_section=self.keys[self.selector.Selection]
            if event is not None:
                self.view.camera("Stack" if self.focus_section is None else "Top")
            self.view.data=self.d,self.used,self.focus_section
            self.view.Refresh()

    def air_study(self,event):
        if not self.air_button.IsEnabled():
            return
        if self.busy or not self.export.Enabled:
            self.SetStatusText("Run the winding study first and wait for it to finish")
            return
        if self.d.get("rod_mm") or self.d.get("drive")!="forward":
            self.SetStatusText("Choose 200 W · E32 air cooling · plated pair")
            return
        from .cool_dialog import Cooling, viewer
        with Cooling(self) as dialog:
            while dialog.ShowModal()==wx.ID_OK:
                try:
                    options=dialog.options()
                    break
                except Exception as exc:
                    wx.MessageBox(str(exc),"Check cooling inputs",parent=self)
            else:
                return
        mount,size=options["mount"],options["board"]
        self.last_air=None
        self.cool_html=None
        scene={}
        if getattr(self,"cool_frame",None):
            self.cool_frame.Destroy()
        token=self.generation
        design=self.d
        self.air_button.Disable()
        self.SetStatusText("Starting cooling solve · changing the design cancels this run")
        def update(text):
            if self and token==self.generation:
                self.SetStatusText(text)
        def progress(e):
            if self.generation!=token:
                raise ValueError("Design changed")
            wx.CallAfter(update,f'Cooling · step {e["step"]} · {e["peak_C"]:.1f} °C · balance {e["error_W"]:.3f} W')
        def done(case,error):
            if not self:
                return
            self.air_button.Enable()
            if token!=self.generation:
                return
            if error:
                update(error)
                return
            try:
                if options["host"]:
                    options["host"].verify()
            except Exception as exc:
                update(str(exc))
                return
            self.last_air=case
            self.cool_host=options["host"]
            self.cool_html=scene["html"]
            try:
                self.cool_frame=viewer(self,self.cool_html)
                self.field_windows.append(self.cool_frame)
            except Exception as exc:
                wx.MessageBox(f"Export cooling.html to view in a browser. {exc}","3D view",parent=self)
            flag="Converged" if case["converged"] else "NOT CONVERGED"
            lines=[f'{flag} · {mount} · {case["environment"]} · peak {case["peak_C"]:.2f} °C',
                   f'Radiation {case["last"]["radiation_W"]:.3f} W · convection {case["last"]["convection_W"]:.3f} W']
            if case.get("baseline"):
                lines.append(f'Edge pair {case["baseline"]["peak_C"]:.2f} °C · conduction {case["last"]["conduction_W"]:.3f} W')
                for c in case["last"]["contacts"]:
                    lines.append(f'{c["surface"]} · local XY {c["xyz_mm"][0]:.2f}, {c["xyz_mm"][1]:.2f} mm · {c["W"]:.3f} W')
            lines.extend(f"{name}   {temp:.2f} °C" for name,temp in case["peak_by_material"].items())
            lines.extend(f'{j["terminal"]} {j["side"]}   {j["C"]:.2f} °C' for j in case["joints"])
            self.results.Value="\n".join(lines)+"\n\n"+summary(self.view.result)
            update(lines[0])
        def worker():
            try:
                from .conjugate import run
                case=run(design,**options,progress=progress,scene=scene)
                wx.CallAfter(done,case,None)
            except Exception as exc:
                wx.CallAfter(done,None,str(exc))
        threading.Thread(target=worker,daemon=True).start()

    def optimize_bank(self,event):
        from .transfers import optimize,describe
        try:
            design=self.inputs()
        except Exception as exc:
            self.results.Value=str(exc)
            return
        token=self.generation
        self.find_bank.Disable()
        self.SetStatusText("Comparing bank layouts with Quick PI…")
        def finish(result,error):
            if not self:
                return
            self.find_bank.Enable(self.power.Enabled)
            if token!=self.generation:
                return
            if error:
                self.SetStatusText(error)
                return
            best,ranking=result
            note="Above target · review required" if ranking["above_target"] else "Within screening target only"
            body=describe(best,ranking["finalists"][0])+f'\n{ranking["feasible"]} feasible layouts · {note}\nApply to this study?'
            self.SetStatusText(note)
            if wx.MessageBox(body,"Quick PI · transition comparison",wx.YES_NO|wx.ICON_INFORMATION,self)==wx.YES and self.generation==token:
                self.details.SetValue(True)
                self.load(best)
        def search():
            try:
                result=optimize(design,lambda:token!=self.generation)
                wx.CallAfter(finish,result,None)
            except Exception as exc:
                wx.CallAfter(finish,None,str(exc))
        threading.Thread(target=search,daemon=True).start()

    def run(self,event=None):
        self.invalidate()
        try:
            d=self.inputs()
            film=float(self.film.Value) if self.heat.Value else None
        except Exception as exc:
            self.results.Value=str(exc)
            return
        self.SetStatusText("Solving electrical study…")
        token=self.generation
        self.pending=(token,d,film,self.review.Value,self.details.Value or self.hf.Value)
        if not self.busy:
            self.start_latest()

    def start_latest(self):
        token,d,film,review,detail=self.pending
        self.pending=None
        if token!=self.generation:
            return
        self.busy=True

        def display(geometry,value):
            if not self or token!=self.generation:
                return
            self.d,self.used=d,geometry[0]
            self.view.result=value
            self.last_transfer=value.get("transfer")
            self.last_heat=None
            self.last_air=None
            self.keys=[None]+sorted(self.used)
            self.selector.Set(["All segments"]+[f'{k} · PCB {self.used[k]["board"]+1} / L{self.used[k]["layer"]+1} · {self.used[k]["name"]}' for k in self.keys[1:]])
            self.link_result=value.get("link")
            self.pulse_result=value.get("pulse")
            if self.link_result:
                for idx,k in enumerate(self.keys[1:],1):
                    self.selector.SetString(idx,f'L{k+1} · {self.used[k]["name"]}')
                self.selector.Append("Received pulses and frequency response")
            pos=self.keys.index(self.focus_section) if self.focus_section in self.keys else 0
            if self.link_result and self.focus_section=="pulse":
                pos=len(self.keys)
            if self.pulse_result:
                self.selector.Append("Pulse waveforms · voltage and flux")
                if self.focus_section in (None,"pulse"):
                    pos=len(self.keys)
            self.selector.SetSelection(pos)
            self.show_layer()
            self.results.Value=summary(value)
            self.corners=value.get("envelope")
            self.digest=value["input_sha256"]
            self.view_button.Enable()
            self.export.Enable()
            self.SetStatusText(value["status"] if film is None else "QuickTherm · solving fixed-power heat flow…")

        def finish(message,heat):
            if not self:
                return
            self.busy=False
            if token==self.generation and message:
                self.last_heat=heat
                self.results.AppendText(message)
                self.SetStatusText(message.splitlines()[-1])
            if self.pending:
                self.start_latest()

        def worker():
            message=""
            t=None
            try:
                # Only non-geometric inputs can reuse a previously validated layout.
                key=json.dumps({k:v for k,v in d.items() if k not in
                               ("output_W","output_V","harmonics","current_ramp_ns","core","auto_core","pulse")},
                               sort_keys=True,allow_nan=False)
                if key!=self.cached_key:
                    self.geometry=layout(d)
                    self.cached_key=key
                if token!=self.generation:
                    return
                value=_evaluate(d,self.geometry)
                if review and token==self.generation:
                    from .robust import envelope
                    try:
                        value["envelope"]=envelope(d,value)
                    except ValueError as exc:
                        value["corner_error"]=str(exc)
                local=None
                if detail and token==self.generation:
                    from .transfers import resolve
                    local=resolve(d,value,.04,harmonic=d.get("harmonic_contacts",False))
                    value["transfer"]=local
                    local["target_A_mm2"]=d["bank_target_A_mm2"]
                wx.CallAfter(display,self.geometry,value)
                if film is not None and token==self.generation:
                    from .thermal import solve
                    t=solve(d,value,h=film,spreader_cm2=d.get("collector_cm2",0),transfer=local)
                    t["input_sha256"]=value["input_sha256"]
                    message=f'\n\nQuickTherm · 25 °C ambient · h {film:g} W/m²K · fixed loss\nEstimated peak {t["peak_C"]:.1f} °C · screening only'
                    if t["banks"]:
                        message+=f' · hottest bank {max(p["T_C"] for p in t["banks"]):.1f} °C'
                    if t["joints"]:
                        hot=max(t["joints"],key=lambda j:j["T_C"])
                        message+=f'\nHottest joint {hot["id"]} · {hot["face"]} · {hot["T_C"]:.2f} °C · {hot["W"]*1000:.4f} mW'
            except Exception as exc:
                message="\n"+str(exc)
            finally:
                wx.CallAfter(finish,message,t)
        threading.Thread(target=worker,daemon=True).start()

    def choose(self, action, save=False, folder=False):
        flags = wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT if save else wx.FD_OPEN|wx.FD_FILE_MUST_EXIST
        with (wx.DirDialog(self,"Choose parent for new study folder") if folder else
              wx.FileDialog(self,wildcard="JSON (*.json)|*.json",style=flags)) as dlg:
            if dlg.ShowModal()==wx.ID_OK:
                try:
                    action(Path(dlg.Path))
                except Exception as exc:
                    wx.MessageBox(str(exc),"Quick Magnetics",wx.OK|wx.ICON_ERROR,self)

    def open_file(self,event):
        self.choose(lambda p:self.load(json.loads(p.read_text(encoding="utf-8-sig"))))

    def save_file(self,event):
        self.choose(lambda p:p.write_text(text(self.inputs()),encoding="utf-8"),save=True)

    def output(self,event):
        def write(path):
            target = path/("magnetics-"+self.digest[:10])
            if self.last_air and self.cool_host:
                self.cool_host.verify()
            export(self.inputs(),target,self.digest)
            if self.last_air:
                (target/"cooling.html").write_text(self.cool_html,encoding="utf-8")
                (target/("vacuum.json" if self.last_air.get("environment")=="vacuum" else "air.json")).write_text(text(self.last_air),encoding="utf-8")
            if self.last_transfer:
                (target/"transfer.json").write_text(text(self.last_transfer),encoding="utf-8")
            if self.last_heat:
                (target/"thermal.json").write_text(text(self.last_heat),encoding="utf-8")
            if self.corners:
                (target/"corners.json").write_text(text(self.corners),encoding="utf-8")
            self.SetStatusText(str(target))
        self.choose(write,folder=True)

    def field(self,event):
        def read(path):
            if path.stat().st_size > 64*1024*1024:
                raise ValueError("Select a field JSON under 64 MiB")
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            peak = inspect_field(raw.get("field",raw))
            wx.MessageBox(f'Independent field sample · {path.name}\n{peak["peak_sample_A_m"]:.5g} A/m at {peak["xyz_mm"]} mm',
                          "Quick EMerge · imported H plane",parent=self)
        self.choose(read)


class QuickMagnetics:
    def Run(self):
        self.frame = Window()
        self.frame.Show()

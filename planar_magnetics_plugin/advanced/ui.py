"""Native detached winding designer."""
from pathlib import Path
import json
import threading
import wx
from .design import PRESETS, preset, layout
from .study import _evaluate, inspect_field
from .export import text, export
from .report import summary

COLORS = ["#39d6c1","#ffb452","#a999ff","#66c5ff"]


class View(wx.Panel):
    def __init__(self, parent):
        super().__init__(parent)
        self.data = None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self.draw)

    def draw(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        self.render(dc, *self.GetClientSize())

    def render(self, dc, width, height):
        dc.SetBackground(wx.Brush("#102232"))
        dc.Clear()
        if not self.data:
            return
        design, used, layer = self.data
        gc = wx.GraphicsContext.Create(dc)
        dia = design["diameter_mm"]
        names = [v["name"] for v in design["windings"]]
        xmin,ymin = [min(a[c] for a in used.values()) for c in ("x","y")]
        zmin = min(a["z"] for a in used.values())
        xs,ys = [],[]
        lines = []
        for k, a in sorted(used.items(),key=lambda item:item[1]["z"],reverse=True):
            if layer is not None and layer!=k:
                continue
            dz = (a["z"]-zmin)*dia*.38 if layer is None else 0
            pts = [(a["x"]-xmin+x,(a["y"]-ymin+y)*(.48 if layer is None else 1)+dz) for x,y in a["points"]]
            xs.extend(x for x,y in pts)
            ys.extend(y for x,y in pts)
            lines.append((COLORS[names.index(a["name"])%4],pts))
        scale = max(.01,min((width-50)/(max(xs)-min(xs)+design["width_mm"]),
                             (height-72)/(max(ys)-min(ys)+design["width_mm"])))
        dx,dy = (width-(min(xs)+max(xs))*scale)/2,(height-(min(ys)+max(ys))*scale)/2
        for color,pts in lines:
            xy = [(dx+x*scale,dy+y*scale) for x,y in pts]
            gc.SetPen(wx.Pen("#102232",max(2,int(scale*design["width_mm"])+2)))
            gc.StrokeLines(xy)
            gc.SetPen(wx.Pen(color,max(1,int(scale*design["width_mm"]))))
            gc.StrokeLines(xy)
            gc.SetPen(wx.Pen("#e8edf2",1))
            gc.SetBrush(wx.Brush("#112632"))
            radius=max(2,scale*design["drill_mm"]/2)
            for u,v in (xy[0],xy[-1]):
                gc.DrawEllipse(u-radius,v-radius,2*radius,2*radius)
        if layer is not None:
            a=used[layer]
            cx=dx+scale*(a["x"]-xmin+dia/2)
            cy=dy+scale*(a["y"]-ymin+dia/2)
            hw=design["hole_mm"]*scale/2
            hh=(design.get("slot_height_mm") or design["hole_mm"])*scale/2
            gc.SetPen(wx.Pen("#92a8b5",1))
            gc.SetBrush(wx.Brush("#091924"))
            shape=gc.DrawRectangle if design.get("slot_height_mm") else gc.DrawEllipse
            shape(cx-hw,cy-hh,hw*2,hh*2)
        dc.SetTextForeground("#e0ebf3")
        dc.DrawText("Exploded stack · depth exaggerated" if layer is None else f"Section {layer} · top view",12,9)
        x = 12
        for i,name in enumerate(names):
            dc.SetTextForeground(COLORS[i%4])
            dc.DrawText(name,x,height-26)
            x += dc.GetTextExtent(name)[0]+22


class Window(wx.Frame):
    def __init__(self, parent=None):
        super().__init__(parent,title="Quick Magnetics · Stack designer · detached coupons",size=(1140,790))
        self.SetSize(wx.Size(min(self.FromDIP(1140),wx.GetDisplaySize().width-50),min(self.FromDIP(790),wx.GetDisplaySize().height-90)))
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
        choices.SetMinSize((self.FromDIP(210),-1))
        bar.Add(choices,0,wx.RIGHT,6)
        for label,action in [("New stack",self.wizard),("Open study", self.open_file),("Save",self.save_file),("Run", self.run),
                             ("Inspect 3D",self.inspect_stack),("Export coupons",self.output),("EMerge H field",self.field)]:
            button = wx.Button(panel,label=label)
            button.Bind(wx.EVT_BUTTON,action)
            bar.Add(button,0,wx.RIGHT,4)
            if label=="Inspect 3D":
                self.view_button = button
            if label=="Export coupons":
                self.export = button
            if label=="Run":
                self.run_button = button
        split = wx.SplitterWindow(panel,style=wx.SP_LIVE_UPDATE)
        root.Add(split,1,wx.EXPAND|wx.ALL,6)
        left = wx.Notebook(split)
        form = wx.ScrolledWindow(left)
        form.SetScrollRate(10,10)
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
        self.fields = {}
        for key,label in [("diameter_mm","Winding width · mm"),("hole_mm","Core opening width · mm"),("slot_height_mm","Slot height · mm (optional)"),
                          ("width_mm","Copper width · mm"),("space_mm","Turn gap · mm"),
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
        right = wx.SplitterWindow(split,style=wx.SP_LIVE_UPDATE)
        top = wx.Panel(right)
        top.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.selector = wx.Choice(top)
        self.selector.Bind(wx.EVT_CHOICE,self.show_layer)
        top.Sizer.Add(self.selector,0,wx.EXPAND|wx.BOTTOM,4)
        self.view = View(top)
        top.Sizer.Add(self.view,1,wx.EXPAND)
        self.results = wx.TextCtrl(right,style=wx.TE_MULTILINE|wx.TE_READONLY)
        right.SetMinimumPaneSize(80)
        right.SplitHorizontally(top,self.results,-self.FromDIP(205))
        right.SetSashGravity(1)
        split.SetMinimumPaneSize(165)
        split.SplitVertically(left,right,self.FromDIP(305))
        self.CreateStatusBar()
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
            ("&Simulation", [("Run study\tF5","run",self.run),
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
        self.view_button.Disable()
        self.export.Disable()
        self.results.Clear()
        if self.selector.Count and self.selector.Selection>=0:
            self.focus_section=self.keys[self.selector.Selection]
        self.selector.Clear()
        self.view.data=None
        self.view.Refresh()
        if event is not None and self.live.Value:
            self.timer.StartOnce(160)
            self.SetStatusText("Refreshing winding study…")
        else:
            self.SetStatusText("Run to update geometry and results")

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
        for key in self.fields:
            if key not in d:
                raise ValueError(f"Missing setting {key}")
        rest=dict(d)
        profile=rest.pop("polygon",dict(sides=8,aspect=1.0,rotation_deg=0,corner_cut=0))
        if rest.get("shape","Circle") not in self.shape.Items:
            raise ValueError("Unknown contour")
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
        self.invalidate()
        self.focus_section=None
        self.run()

    def inputs(self):
        d=json.loads(self.edit.Value)
        if self.power.Enabled:
            d["output_W"]=float(self.power.Value)
        d.update(shape=self.shape.StringSelection,auto_core=self.auto.Value)
        if d["shape"]=="Polygon":
            d["polygon"]={k:(int if k=="sides" else float)(v.Value) for k,v in self.polygon.items()}
        if self.auto.Value and d.get("core") is None:
            raise ValueError("Choose a transformer template or specify core pulse duty in Stack & paths.")
        for key,ctrl in self.fields.items():
            d[key]=float(ctrl.Value) if ctrl.Value.strip() else None
        return d

    def show_layer(self,event=None):
        if self.selector.Count and self.selector.Selection>=0:
            self.focus_section=self.keys[self.selector.Selection]
            self.view.data=self.d,self.used,self.focus_section
            self.view.Refresh()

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
        self.pending=(token,d,film,self.review.Value)
        if not self.busy:
            self.start_latest()

    def start_latest(self):
        token,d,film,review=self.pending
        self.pending=None
        if token!=self.generation:
            return
        self.busy=True

        def display(geometry,value):
            if not self or token!=self.generation:
                return
            self.d,self.used=d,geometry[0]
            self.keys=[None]+sorted(self.used)
            self.selector.Set(["All segments"]+[f'{k} · PCB {self.used[k]["board"]+1} / L{self.used[k]["layer"]+1} · {self.used[k]["name"]}' for k in self.keys[1:]])
            self.selector.SetSelection(self.keys.index(self.focus_section) if self.focus_section in self.keys else 0)
            self.show_layer()
            self.results.Value=summary(value)
            self.corners=value.get("envelope")
            self.digest=value["input_sha256"]
            self.view_button.Enable()
            self.export.Enable()
            self.SetStatusText(value["status"] if film is None else "QuickTherm · solving fixed-power heat flow…")

        def finish(message):
            if not self:
                return
            self.busy=False
            if token==self.generation and message:
                self.results.AppendText(message)
                self.SetStatusText(message.splitlines()[-1])
            if self.pending:
                self.start_latest()

        def worker():
            message=""
            try:
                # Only non-geometric inputs can reuse a previously validated layout.
                key=json.dumps({k:v for k,v in d.items() if k not in
                               ("output_W","output_V","harmonics","current_ramp_ns","core","auto_core")},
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
                wx.CallAfter(display,self.geometry,value)
                if film is not None and token==self.generation:
                    from .thermal import solve
                    t=solve(d,value,h=film)
                    message=f'\n\nQuickTherm · 25 °C ambient · h {film:g} W/m²K · fixed loss\nEstimated peak {t["peak_C"]:.1f} °C · screening only'
            except Exception as exc:
                message="\n"+str(exc)
            finally:
                wx.CallAfter(finish,message)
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
            export(self.inputs(),target,self.digest)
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

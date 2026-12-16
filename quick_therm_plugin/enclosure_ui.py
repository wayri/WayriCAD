"""Detached cooling runs from a saved QuickTherm study."""
import hashlib
from pathlib import Path
import threading
import wx

from .enclosure import run, snapshot, export


def configure(parent, study, ambient):
    with wx.Dialog(parent,title="QuickTherm · Enclosure cooling") as box:
        root=wx.BoxSizer(wx.VERTICAL)
        def add(widget):
            root.Add(widget,0,wx.EXPAND|wx.ALL,box.FromDIP(7))
        parts=study["sources"]
        heading=wx.StaticText(box,label=f"{len(parts)} sources · {sum(p['power_w'] for p in parts):.4g} W · horizontal PCB")
        heading.SetFont(heading.GetFont().Bold())
        add(heading)
        env=wx.RadioBox(box,label="Heat rejection",choices=["Sealed still air","Vacuum + chassis"])
        add(env)
        rad=wx.CheckBox(box,label="Include projected radiation")
        rad.SetValue(True)
        add(rad)
        grid=wx.FlexGridSizer(0,2,box.FromDIP(6),box.FromDIP(10))
        grid.AddGrowableCol(1)
        fields={}
        for key,label,value in [
            ("ambient","Walls and chassis (°C)",ambient),
            ("pitch","Grid pitch (1.25–4 mm)",2),
            ("planes","Equivalent 35 µm copper planes",2),
            ("resistance","Fallback package to PCB (K/W)",10),
            ("budget","Two contacts combined (W/K)",.5)]:
            grid.Add(wx.StaticText(box,label=label),0,wx.ALIGN_CENTER_VERTICAL)
            fields[key]=wx.TextCtrl(box,value=str(value))
            grid.Add(fields[key],1,wx.EXPAND)
        root.Add(grid,0,wx.EXPAND|wx.ALL,box.FromDIP(9))
        fields["budget"].Disable()
        env.Bind(wx.EVT_RADIOBOX,lambda e: fields["budget"].Enable(bool(env.Selection)))
        info=wx.StaticText(box,label="Independent steady estimate using the last run’s part powers and board resistances. "
            "One grid cell through the PCB and package height. Excludes detailed copper, STEP, heatsinks, fixtures and copper losses. "
            "Vacuum compares pairs of nominal 5 mm chassis contacts.")
        info.Wrap(box.FromDIP(430))
        add(info)
        buttons=box.CreateStdDialogButtonSizer(wx.OK|wx.CANCEL)
        box.FindWindow(wx.ID_OK).SetLabel("Run enclosure")
        root.Add(buttons,0,wx.EXPAND|wx.ALL,box.FromDIP(9))
        box.SetSizerAndFit(root)
        while box.ShowModal()==wx.ID_OK:
            try:
                return dict(vacuum=bool(env.Selection),radiate=rad.Value,
                            **{key:float(ctrl.Value) for key,ctrl in fields.items() if ctrl.Enabled})
            except ValueError:
                wx.MessageBox("Enter numeric values in the indicated units.","Cooling",parent=parent)


def launch(parent, ambient):
    from wayricad_runtime.enclosure.viewer import viewer
    bundle=parent.thermal_bundle
    path=Path(parent.board_path)
    study=snapshot(bundle)

    def verify():
        if (parent.thermal_bundle is not bundle or parent._busy or not study["source_sha256"]
                or hashlib.sha256(path.read_bytes()).hexdigest()!=study["source_sha256"]):
            raise ValueError("The saved board or result changed. Run QuickTherm again.")
    verify()
    options=configure(parent,study,ambient)
    if not options:
        return
    scene={}
    state={"message":"Preparing package and board cells…"}
    cancel=threading.Event()
    def progress(row):
        if cancel.is_set():
            raise InterruptedError()
        label="Contact pair" if options["vacuum"] else "Air step"
        state["message"]=f"{label} {row['step']} · peak {row['peak_C']:.2f} °C · balance {row['error_W']:.3g} W"
    def worker():
        try:
            state["case"]=run(study,**options,scene=scene,progress=progress)
        except Exception as exc:
            state["error"]=str(exc)
    job=threading.Thread(target=worker,daemon=True)
    with wx.ProgressDialog("QuickTherm · Enclosure","Preparing heat sources and enclosure boundaries…",parent=parent,
                           style=wx.PD_APP_MODAL|wx.PD_CAN_ABORT|wx.PD_ELAPSED_TIME) as dialog:
        job.start()
        while job.is_alive():
            if not dialog.Pulse(state["message"])[0]:
                cancel.set()
                return
            job.join(.08)
    if "error" in state:
        raise ValueError(state["error"])
    verify()
    case=state["case"]
    label="Balanced" if case["converged"] else "NOT CONVERGED"
    parent.status.SetLabel(f"Enclosure · {label} · {case['peak_C']:.2f} °C · {case['last']['error_W']:.4g} W imbalance")
    def save(_):
        try:
            verify()
            with wx.DirDialog(parent,"Choose a parent folder for the cooling study",defaultPath=str(path.parent)) as dlg:
                if dlg.ShowModal()!=wx.ID_OK:
                    return
                import tempfile
                folder=Path(tempfile.mkdtemp(prefix="QuickTherm-enclosure-",dir=dlg.GetPath()))
                export(folder,study,case,scene)
                parent.status.SetLabel("Saved "+str(folder))
        except (ValueError,OSError) as exc:
            wx.MessageBox(str(exc),"Enclosure export",parent=parent)
    win=viewer(parent,scene["html"],title="QuickTherm · Enclosure snapshot · "+label)
    bar=wx.MenuBar()
    menu=wx.Menu()
    item=menu.Append(wx.ID_SAVE,"Save study and report…\tCtrl+S")
    bar.Append(menu,"&File")
    win.SetMenuBar(bar)
    win.Bind(wx.EVT_MENU,save,item)
    parent._enclosure_window=win

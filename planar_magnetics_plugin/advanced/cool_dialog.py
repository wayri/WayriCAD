"""Mounting inputs and a local, run-specific WebGL view."""
import tempfile
from pathlib import Path
import wx


class Cooling(wx.Dialog):
    def __init__(self,parent):
        super().__init__(parent,title="Cooling · E32 assembly")
        outer=wx.BoxSizer(wx.VERTICAL)
        self.SetSizer(outer)
        grid=wx.FlexGridSizer(cols=2,hgap=14,vgap=9)
        grid.AddGrowableCol(1)
        outer.Add(grid,0,wx.ALL|wx.EXPAND,16)
        def row(title,control):
            grid.Add(wx.StaticText(self,label=title),0,wx.ALIGN_CENTER_VERTICAL)
            grid.Add(control,1,wx.EXPAND)
            return control
        def choice(title,items):
            control=row(title,wx.Choice(self,choices=items))
            control.Selection=0
            return control
        def field(title,value):
            return row(title,wx.TextCtrl(self,value=value))
        self.mount=choice("Mount",["Integrated windings","Surface mount","Through hole"])
        self.env=choice("Environment",["Natural convection","Vacuum"])
        self.file=row("Saved base (optional)",wx.FilePickerCtrl(self,wildcard="KiCad board (*.kicad_pcb)|*.kicad_pcb",
                     style=wx.FLP_OPEN|wx.FLP_FILE_MUST_EXIST|wx.FLP_USE_TEXTCTRL,size=(360,-1)))
        self.xy=field("Centre X,Y (mm)","")
        self.xy.SetHint("Blank uses outline centre")
        self.size=field("Fallback square (mm)","80")
        self.planes=field("35 µm plane equivalents","2")
        self.temp=field("Walls / chassis (°C)","25")
        self.rad=row("Radiation",wx.CheckBox(self,label="Exchange with enclosure"))
        self.rad.Value=True
        self.budget=field("Two contacts total (W/K)","0.5")
        self.clip=field("Core to card (K/W)","5")
        self.strap=row("Vacuum search",wx.CheckBox(self,label="Allow insulated chassis straps on ferrite"))
        def toggle(e=None):
            for c in [self.budget,self.clip,self.strap]:
                c.Enable(self.env.Selection==1)
        toggle()
        self.env.Bind(wx.EVT_CHOICE,toggle)
        note=wx.StaticText(self,label="Imports outline, cutouts and thickness only. Enter effective spreading copper.\nVacuum compares pairs of 5 mm contacts at fixed total conductance.\nCheck physical fit, insulation and contact resistance separately.")
        outer.Add(note,0,wx.LEFT|wx.RIGHT,16)
        outer.Add(self.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.EXPAND|wx.ALL,15)
        self.FindWindow(wx.ID_OK).SetLabel("Run cooling")
        self.Fit()
        self.CentreOnParent()

    def options(self):
        from .host import Host
        xy=self.xy.Value.strip()
        center=None
        if xy:
            x,y=map(float,xy.split(","))
            center=(x,y)
        host=Host(self.file.Path,center) if self.file.Path else None
        if center and not host:
            raise ValueError("Choose a saved board to set the centre")
        vacuum=bool(self.env.Selection)
        return dict(mount=("integrated","smd","tht")[self.mount.Selection],
                    board=host.size if host else float(self.size.Value),planes=float(self.planes.Value),
                    ambient=float(self.temp.Value),host=host,vacuum=vacuum,radiate=self.rad.Value,
                    budget=float(self.budget.Value) if vacuum else .5,clip=float(self.clip.Value) if vacuum else 5.,
                    strap=vacuum and self.strap.Value)


from wayricad_runtime.enclosure.viewer import viewer

"""Orthographic inspection of the generated copper, entirely in native wx."""
import math
import numpy as np
import wx
from .routing import bank_sites

PALETTE=("#65dcc9","#ffb466","#9cbaff","#fa8da5","#c1a6ff","#cde38a")
INK="#dbe8f1"
MUTED="#97adbf"


class View(wx.Panel):
    def __init__(self,parent):
        super().__init__(parent,style=wx.WANTS_CHARS)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetBackgroundColour("#0c1723")
        self.data=None
        self.result={}
        self.pivot=None
        self.zoom=1.
        self.pan=np.zeros(2)
        self.drag=None
        self.hit=None
        self.pick=[]
        self.tags=[]
        self.space=.64
        self.yaw=-.52
        self.tilt=.37
        self.on_pick=lambda k:None
        self.Bind(wx.EVT_PAINT,self.draw)
        self.Bind(wx.EVT_SIZE,lambda event:self.Refresh(False))
        self.Bind(wx.EVT_MOUSEWHEEL,self.wheel)
        self.Bind(wx.EVT_MOTION,self.motion)
        self.Bind(wx.EVT_LEAVE_WINDOW,lambda e:self.hover(None))
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST,lambda e:self.release())
        for event in [wx.EVT_LEFT_DOWN,wx.EVT_MIDDLE_DOWN,wx.EVT_RIGHT_DOWN]:
            self.Bind(event,self.down)
        for event in [wx.EVT_LEFT_UP,wx.EVT_MIDDLE_UP,wx.EVT_RIGHT_UP]:
            self.Bind(event,self.up)
        self.Bind(wx.EVT_LEFT_DCLICK,lambda e:self.camera("Fit"))
        self.Bind(wx.EVT_KEY_DOWN,self.key)

    def key(self,e):
        if e.KeyCode==wx.WXK_ESCAPE:
            self.on_pick(None)
        elif e.KeyCode==ord("F"):
            self.camera("Fit")
        else:
            e.Skip()

    def camera(self,mode):
        if mode=="Top":
            self.yaw,self.tilt=0,math.pi/2
        elif mode=="Stack":
            self.yaw,self.tilt=-.52,.37
        elif mode=="Side":
            self.yaw,self.tilt=0,.035
        self.zoom=1.
        self.pan[:]=0
        self.hit=None
        self.Refresh(False)

    def wheel(self,e):
        if not self.data:
            return
        old=self.zoom
        self.zoom=max(.25,min(16,old*1.16**max(-5,min(5,e.WheelRotation/max(1,e.WheelDelta)))))
        p=np.array(tuple(e.Position))-(self.pivot if self.pivot is not None else np.array(tuple(self.GetClientSize()))/2)
        self.pan=p-(p-self.pan)*self.zoom/old
        self.hit=None
        self.Refresh(False)

    def down(self,e):
        if self.data:
            self.SetFocus()
            p=np.array(tuple(e.Position))
            self.drag=(p,self.yaw,self.tilt,self.pan.copy(),e.LeftDown() and not e.ShiftDown())
            if not self.HasCapture():
                self.CaptureMouse()

    def release(self):
        self.drag=None
        if self.HasCapture():
            self.ReleaseMouse()

    def up(self,e):
        if self.drag is None:
            return
        p=np.array(tuple(e.Position))
        click=self.drag[-1] and np.linalg.norm(p-self.drag[0])<4
        self.release()
        if click and self.data:
            k=self.nearest(*p)
            if k is not None or self.data[2] is not None:
                self.hit=None
                self.on_pick(k if self.data[2] is None else None)

    def hover(self,k):
        if self.hit!=k:
            self.hit=k
            self.SetCursor(wx.Cursor(wx.CURSOR_HAND if k is not None else wx.CURSOR_ARROW))
            self.Refresh(False)

    def motion(self,e):
        if not self.data:
            return
        if self.drag is None:
            self.hover(self.nearest(*e.Position))
            return
        p,a,b,pan,orbit=self.drag
        delta=np.array(tuple(e.Position))-p
        if orbit:
            self.yaw=a+delta[0]*.009
            self.tilt=np.clip(b-delta[1]*.008,-math.pi/2,math.pi/2)
        else:
            self.pan=pan+delta
        self.hit=None
        self.Refresh(False)

    def nearest(self,x,y):
        for k,rect in self.tags:
            if rect.Contains(int(x),int(y)):
                return k
        if y<34 or y>=self.ClientSize.height-49:
            return None
        for k,origin,inv,paths in reversed(self.pick):
            u=inv@(np.array([x,y])-origin)
            for width,pts in paths:
                a=pts[:-1]
                v=pts[1:]-a
                t=np.clip(np.sum((u-a)*v,axis=1)/np.maximum(1e-16,np.sum(v*v,axis=1)),0,1)
                if np.min(np.sum((a+t[:,None]*v-u)**2,axis=1))<(width/2+3*np.linalg.norm(inv[:,0]))**2:
                    return k
        return None

    def draw(self,event):
        dc=wx.AutoBufferedPaintDC(self)
        self.render(dc,*self.GetClientSize())

    def render(self,dc,w,h):
        self.pick=[]
        self.tags=[]
        dc.SetBackground(wx.Brush("#0c1723"))
        dc.Clear()
        if w<125 or h<100:
            return
        gc=wx.GraphicsContext.Create(dc)
        font=self.GetFont()
        def text(x,y,value,color=INK,strong=False):
            gc.SetFont(font.Bold() if strong else font,wx.Colour(color))
            gc.DrawText(value,x,y)
        if not self.data:
            text(16,15,"Waiting for a valid winding study",MUTED)
            return
        d,used,layer=self.data
        keys=sorted(used,key=lambda k:used[k]["z"])
        if self.hit not in keys:
            self.hit=None
        dia=d["diameter_mm"]
        selection=layer if layer is not None else self.hit
        names=list(dict.fromkeys(a["name"] for a in used.values()))
        colors={k:PALETTE[names.index(used[k]["name"])%len(PALETTE)] for k in keys}
        rows=[layer] if layer is not None else keys
        columns={}
        for k in rows:
            a=used[k]
            columns[k]=[(size,np.array(pts,float)) for size,pts in a.get("traces",[(d["width_mm"],a["points"])])]
            if "ports" in a:
                for p,port in zip([a["points"][0],a["points"][-1]],a["ports"]):
                    if not port and d.get("via_count",1)>1:
                        columns[k].extend((d["drill_mm"]+.5,np.array([p,q])) for q in bank_sites(d,p))
        rot=self.yaw
        sin=math.sin(self.tilt)
        if abs(sin)<.025:
            sin=math.copysign(.025,sin)
        A=np.array([[math.cos(rot),-math.sin(rot)],[sin*math.sin(rot),sin*math.cos(rot)]])
        tagh=max(24,dc.GetCharHeight()+9)
        labelw=116 if w>=530 and len(keys)*tagh<h-96 else 0
        spread=dia*self.space*.34*math.cos(self.tilt)
        bounds=[]
        offsets={}
        for i,k in enumerate(rows):
            a=used[k]
            off=A@np.array([a["x"],a["y"]])+[0,math.cos(self.tilt)*a["z"]+spread*i]
            offsets[k]=off
            for size,path in columns[k]:
                xy=path@A.T+off
                bounds.extend([xy.min(axis=0)-size*.55,xy.max(axis=0)+size*.55])
        lo=np.min(bounds,axis=0)
        hi=np.max(bounds,axis=0)
        scale=max(.001,min((w-labelw-38)/(hi[0]-lo[0]),(h-98)/(hi[1]-lo[1])))*self.zoom
        self.pivot=np.array([w+labelw,h-12])/2
        shift=(self.pivot+self.pan)-(lo+hi)/2*scale
        M=A*scale
        inv=np.linalg.inv(M)
        gc.SetPen(wx.Pen("#152537",1))
        for x in range(int(w/2)%36,w,36):
            gc.StrokeLine(x,0,x,h)
        for y in range(int(h/2)%36,h,36):
            gc.StrokeLine(0,y,w,y)
        gc.PushState()
        gc.Clip(0,34,w,h-83)
        for k in (reversed(rows) if sin>0 else rows):
            a=used[k]
            origin=shift+scale*offsets[k]
            self.pick.append((k,origin,inv,columns[k]))
            gc.PushState()
            gc.ConcatTransform(gc.CreateMatrix(M[0,0],M[1,0],M[0,1],M[1,1],*origin))
            focus=selection is None or selection==k
            base=wx.Colour(colors[k])
            def tint(bright):
                return wx.Colour(*(min(255,int(v*bright*(1 if focus else .33))) for v in base.Get()[:3]))
            def stroke(col,thickness):
                gc.SetPen(gc.CreatePen(wx.GraphicsPenInfo(col).Width(float(thickness)).Cap(wx.CAP_ROUND).Join(wx.JOIN_ROUND)))
            if d.get("drive")!="coupler":
                stroke("#456279" if focus else "#283948",.08)
                gc.SetBrush(wx.Brush(wx.Colour(17,35,52,125)))
                rw=d["hole_mm"]
                rh=d.get("slot_height_mm") or rw
                draw=gc.DrawRectangle if d.get("slot_height_mm") else gc.DrawEllipse
                draw((dia-rw)/2,(dia-rh)/2,rw,rh)
            for width,pts in columns[k]:
                values=pts.tolist()
                for factor,col in [(1.09,"#091421"),(1,tint(.84)),(.80,tint(1.04))]:
                    stroke(col,width*factor)
                    gc.StrokeLines(values)
            gc.SetBrush(wx.Brush("#0a1520"))
            stroke(tint(1.2),.12)
            for p,port in zip([a["points"][0],a["points"][-1]],a.get("ports",(True,True))):
                for x,y in ([p] if port else bank_sites(d,p)):
                    radius=d["drill_mm"]/2
                    gc.DrawEllipse(x-radius,y-radius,radius*2,radius*2)
            gc.PopState()
            if layer is not None and self.zoom>=2.5:
                for bank in self.result.get("transfer",{}).get("banks",[]):
                    if k not in map(int,bank["id"].split("->")):
                        continue
                    for point,amps in zip(bank["sites_mm"],bank.get("hf",{}).get("site_rms_A",bank["site_A"])):
                        px,py=origin+M@(np.array(point)-100)
                        if 0<px<w and 35<py<h-49:
                            gc.SetPen(wx.TRANSPARENT_PEN)
                            gc.SetBrush(wx.Brush("#142637"))
                            gc.DrawRoundedRectangle(px-26,py-10,52,20,4)
                            text(px-23,py-8,f"{amps:.2f} A",INK,True)
        gc.PopState()
        def box(x,y,width,height,fill):
            gc.SetPen(wx.TRANSPARENT_PEN)
            gc.SetBrush(wx.Brush(fill))
            gc.DrawRoundedRectangle(x,y,width,height,5)
        if labelw:
            for i,k in enumerate(keys):
                y=(h-len(keys)*tagh)//2+i*tagh
                a=used[k]
                self.tags.append((k,wx.Rect(10,y,labelw-10,tagh)))
                box(10,y,labelw-10,tagh-3,"#30475b" if k==selection else "#182939")
                box(15,y+5,4,tagh-13,colors[k])
                text(26,y+3,f'L{a["layer"]+1}   {a["name"][:6]}',colors[k],k==selection)
        box(0,0,w,34,"#122234")
        text(14,7,("Winding stack" if layer is None else "Layer detail")+f"    /    {len(keys)} sections",INK,True)
        if w>385:
            text(w-135,7,f"{self.zoom:.2f}×   ·   {math.degrees(self.tilt):.0f}°",MUTED)
        box(0,h-49,w,49,"#122234")
        if selection is not None:
            a=used[selection]
            name=a["name"]
            label=f'Board {a["board"]+1}   /   L{a["layer"]+1}   /   {name}     {a["t"]*1000:g} µm Cu'
            if "length" in a:
                label+=f'    {a["length"]:.2f} mm   ·   {a["turns"]} turns'
            if "ports" in a and not all(a["ports"]):
                label+=f'    {d.get("via_count",1)}× vias'
            if name in self.result.get("windings",{}):
                winding=self.result["windings"][name]
                label+=f'    {winding["ohm"]*1000:.3g} mΩ winding'
            for row in self.result.get("link",{}).get("outputs",[]):
                if row["name"]==name:
                    label+=f'    {row["pulse_peak_mV"]:.3g} mV pulse peak'
            text(12,h-46,label,colors[selection],True)
        else:
            text(12,h-46,"Select a trace or layer to inspect it    ·    Esc restores the stack",INK)
        text(12,h-24,"Drag to rotate    /    Shift + drag to pan    /    Wheel to zoom    /    F to fit",MUTED)
        gc.Flush()

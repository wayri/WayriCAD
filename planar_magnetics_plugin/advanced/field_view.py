"""Inspect physical cuts through an immutable field snapshot."""
def show(parent,result,data,token):
    import wx
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    title=f'{result["mode"]} · {result["value"]:.3g} {result["units"]} · linear 3D screen'
    win=wx.Frame(parent,title=title,size=(900,680))
    win.SetSizer(wx.BoxSizer(wx.VERTICAL))
    choice=wx.Choice(win,choices=["XY · through stack","XZ · along board","YZ · across board"])
    choice.Selection=0
    figure=Figure(layout="constrained")
    canvas=wx.Panel(win)
    backend=FigureCanvasAgg(figure)
    canvas.SetBackgroundStyle(wx.BG_STYLE_PAINT)
    slide=wx.Slider(win)
    from ..workstation import field_scene
    from wayricad_runtime.inspect_3d import inspect_3d
    inspect_button = wx.Button(win,label="Inspect 3D field…")
    def open_view(event):
        if parent and token == parent.generation:
            inspect_3d(win, lambda:field_scene(result,data))
    inspect_button.Bind(wx.EVT_BUTTON, open_view)
    for item in (choice,inspect_button,canvas,slide):
        win.Sizer.Add(item,int(item==canvas),wx.EXPAND|wx.ALL,5)
    status=win.CreateStatusBar()

    def draw(event=None):
        i,j,k=[(0,1,2),(0,2,1),(1,2,0)][choice.Selection]
        x,y,z=[data["xyz"[a]] for a in (i,j,k)]
        if event is None or event.GetEventObject()==choice:
            slide.SetRange(0,len(z)-1)
            slide.SetValue(len(z)//2)
        figure.clear()
        ax=figure.subplots()
        v=np.take(data["magnitude"],slide.Value,axis=k).T
        im=ax.pcolormesh(x,y,v,shading="nearest",cmap="inferno",vmin=0,vmax=max(1e-12,v.max()))
        if k==2:
            ax.set_aspect("equal")
        ax.set(xlabel="xyz"[i]+" (mm)",ylabel="xyz"[j]+" (mm)",title=f'{"xyz"[k]} = {z[slide.Value]:.3f} mm · slice scale')
        figure.colorbar(im,ax=ax,label=result["field_units"])
        canvas.Refresh(False)
    def paint(event):
        dc=wx.AutoBufferedPaintDC(canvas)
        width,height=canvas.GetClientSize()
        if min(width,height)<80:
            return
        figure.set_size_inches(width/figure.dpi,height/figure.dpi)
        backend.draw()
        rgb=np.asarray(backend.buffer_rgba())[:,:,:3].copy()
        bmp=wx.Bitmap.FromBuffer(rgb.shape[1],rgb.shape[0],rgb.tobytes())
        dc.DrawBitmap(bmp,0,0)
    canvas.Bind(wx.EVT_PAINT,paint)
    canvas.Bind(wx.EVT_SIZE,lambda e:canvas.Refresh(False))
    def hover(e):
        if e.inaxes==figure.axes[0] and e.xdata is not None:
            i,j,k=[(0,1,2),(0,2,1),(1,2,0)][choice.Selection]
            pos=[0,0,0]
            pos[k]=slide.Value
            for axis,value in [(i,e.xdata),(j,e.ydata)]:
                pos[axis]=np.argmin(abs(data["xyz"[axis]]-value))
            status.SetStatusText("  ".join(f"{a} {data[a][idx]:.3f} mm" for a,idx in zip("xyz",pos))+
                                 f'    {data["magnitude"][tuple(pos)]:.5g} {result["field_units"]}')
    from matplotlib.backend_bases import MouseEvent
    canvas.Bind(wx.EVT_MOTION,lambda e:hover(MouseEvent("motion_notify_event",backend,e.X,canvas.GetClientSize().height-e.Y)))
    parent.field_windows.append(win)
    choice.Bind(wx.EVT_CHOICE,draw)
    slide.Bind(wx.EVT_SLIDER,draw)
    draw()
    win.Show()
    return win

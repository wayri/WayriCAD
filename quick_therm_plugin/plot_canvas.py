"""wx/Agg plots also work with KiCad builds lacking optional wx.svg binaries."""
try:
    from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg,NavigationToolbar2WxAgg
except (ImportError,ModuleNotFoundError):
    import math
    import wx
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    class FigureCanvasWxAgg(wx.Panel,FigureCanvasAgg):
        """Agg pixels in a native wx panel with pan, zoom and image export."""
        def __init__(self,parent,identifier,figure):
            wx.Panel.__init__(self,parent,identifier,style=wx.BORDER_NONE)
            FigureCanvasAgg.__init__(self,figure)
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            self._bitmap=None;self._pending=False;self._closed=False;self._drag=None
            self.Bind(wx.EVT_PAINT,self._paint);self.Bind(wx.EVT_SIZE,self._resize)
            self.Bind(wx.EVT_MOUSEWHEEL,self._wheel);self.Bind(wx.EVT_LEFT_DOWN,self._down)
            self.Bind(wx.EVT_MOTION,self._motion);self.Bind(wx.EVT_LEFT_UP,self._up)
            self.Bind(wx.EVT_LEFT_DCLICK,lambda event:self.home())
            self.Bind(wx.EVT_RIGHT_DOWN,self._right_down);self.Bind(wx.EVT_RIGHT_UP,self._right_up)
            self.Bind(wx.EVT_WINDOW_DESTROY,self._destroy)

        def _destroy(self,event):
            if event.GetEventObject() is self:self._closed=True
            event.Skip()

        def _scale_factor(self):
            try:
                scale=float(self.GetContentScaleFactor())
                return scale if math.isfinite(scale) and scale>0 else 1.0
            except Exception:
                return 1.0

        def draw(self):
            self._pending=False
            if self._closed:return
            width,height=self.GetClientSize()
            if width<2 or height<2:return
            scale=self._scale_factor()
            if hasattr(self,'_set_device_pixel_ratio'):
                self._set_device_pixel_ratio(scale)
            dpi=self.figure.dpi
            self.figure.set_size_inches((width*scale)/dpi,(height*scale)/dpi,forward=False)
            FigureCanvasAgg.draw(self)
            rgba=self.buffer_rgba();self._bitmap=wx.Bitmap.FromBufferRGBA(rgba.shape[1],rgba.shape[0],bytes(rgba))
            if hasattr(self._bitmap,'SetScaleFactor'):
                try:self._bitmap.SetScaleFactor(scale)
                except Exception:pass
            self.Refresh(False)

        def draw_idle(self,*args,**kwargs):
            if not self._pending and not self._closed:
                self._pending=True;wx.CallAfter(self.draw)

        def _paint(self,event):
            dc=wx.AutoBufferedPaintDC(self);dc.SetBackground(wx.Brush('white'));dc.Clear()
            if self._bitmap:dc.DrawBitmap(self._bitmap,0,0)

        def _resize(self,event):self.draw_idle();event.Skip()

        def _axes(self):return self.figure.axes[0] if self.figure.axes else None

        def _coordinate(self,event):
            axes=self._axes()
            if axes is None:return None
            scale=self._scale_factor()
            pixel=(event.GetX()*scale,(self.GetClientSize().height-event.GetY())*scale)
            if not axes.bbox.contains(*pixel):return None
            return axes.transData.inverted().transform(pixel)

        def _mouse(self,name,event,button=None,step=0):
            from matplotlib.backend_bases import MouseEvent
            scale=self._scale_factor()
            mouse=MouseEvent(name,self,event.GetX()*scale,(self.GetClientSize().height-event.GetY())*scale,
                             button=button,step=step,guiEvent=event)
            self.callbacks.process(name,mouse)

        def _down(self,event):
            axes=self._axes()
            coordinate=self._coordinate(event)
            if coordinate is not None:
                if hasattr(axes,'get_zlim'):
                    self._drag=('orbit',(event.GetX(),event.GetY()),axes.azim,axes.elev)
                else:self._drag=('pan',coordinate,axes.get_xlim(),axes.get_ylim())
                if not self.HasCapture():self.CaptureMouse()
            self._mouse('button_press_event',event,1)

        def _right_down(self,event):
            axes=self._axes()
            if axes is not None and hasattr(axes,'get_zlim'):
                self._drag=('3dpan',(event.GetX(),event.GetY()),axes.get_xlim(),axes.get_ylim(),axes.get_zlim())
                if not self.HasCapture():self.CaptureMouse()
            self._mouse('button_press_event',event,3)

        def _motion(self,event):
            if self._drag is not None and event.Dragging():
                axes=self._axes();kind=self._drag[0]
                if kind=='orbit':
                    _,(x,y),azim,elev=self._drag
                    axes.view_init(elev=elev+(event.GetY()-y)*.4,azim=azim-(event.GetX()-x)*.4)
                elif kind=='3dpan':
                    _,(x,y),xlim,ylim,zlim=self._drag
                    width,height=self.GetClientSize()
                    azim=math.radians(getattr(axes,'azim',-60.0))
                    elev=math.radians(getattr(axes,'elev',28.0))
                    ux,uy,uz=-math.sin(azim),math.cos(azim),0.0
                    vx=-math.cos(azim)*math.sin(elev)
                    vy=-math.sin(azim)*math.sin(elev)
                    vz=math.cos(elev)
                    du=(event.GetX()-x)/max(width,1)
                    dv=-(event.GetY()-y)/max(height,1)
                    dx=(du*ux+dv*vx)*(xlim[1]-xlim[0])
                    dy=(du*uy+dv*vy)*(ylim[1]-ylim[0])
                    dz=(du*uz+dv*vz)*(zlim[1]-zlim[0])
                    axes.set_xlim(xlim[0]-dx,xlim[1]-dx)
                    axes.set_ylim(ylim[0]-dy,ylim[1]-dy)
                    axes.set_zlim(zlim[0]-dz,zlim[1]-dz)
                else:
                    coordinate=self._coordinate(event)
                    if coordinate is not None:
                        _,previous,xlim,ylim=self._drag;dx,dy=coordinate-previous
                        axes.set_xlim(xlim[0]-dx,xlim[1]-dx);axes.set_ylim(ylim[0]-dy,ylim[1]-dy)
                self.draw_idle()
                if hasattr(axes,'get_zlim'):return
            self._mouse('motion_notify_event',event)

        def _up(self,event):
            self._drag=None
            if self.HasCapture():self.ReleaseMouse()
            self._mouse('button_release_event',event,1);event.Skip()

        def _right_up(self,event):
            self._drag=None
            if self.HasCapture():self.ReleaseMouse()
            self._mouse('button_release_event',event,3);event.Skip()

        def _wheel(self,event):
            step=1 if event.GetWheelRotation()>0 else -1
            self.zoom(.8 if step>0 else 1.25,self._coordinate(event))
            self._mouse('scroll_event',event,step=step)

        def zoom(self,factor,center=None):
            axes=self._axes()
            if axes is None:return
            xlim,ylim=axes.get_xlim(),axes.get_ylim()
            if hasattr(axes,'get_zlim'):
                for getter,setter in ((axes.get_xlim,axes.set_xlim),(axes.get_ylim,axes.set_ylim),(axes.get_zlim,axes.set_zlim)):
                    low,high=getter();mid=(low+high)/2;setter(mid+(low-mid)*factor,mid+(high-mid)*factor)
                self.draw_idle();return
            x,y=center if center is not None else ((xlim[0]+xlim[1])/2,(ylim[0]+ylim[1])/2)
            axes.set_xlim(*[x+(value-x)*factor for value in xlim]);axes.set_ylim(*[y+(value-y)*factor for value in ylim]);self.draw_idle()

        def home(self):
            axes=self._axes()
            if axes is not None and hasattr(axes,'_wayricad_home'):
                xlim,ylim=axes._wayricad_home;axes.set_xlim(*xlim);axes.set_ylim(*ylim)
                if hasattr(axes,'get_zlim') and hasattr(axes,'_wayricad_home3d'):
                    zlim,elev,azim=axes._wayricad_home3d;axes.set_zlim(*zlim);axes.view_init(elev=elev,azim=azim)
                self.draw_idle()

    class NavigationToolbar2WxAgg(wx.Panel):
        def __init__(self,canvas):
            super().__init__(canvas.GetParent())
            self.canvas=canvas;sizer=wx.BoxSizer(wx.HORIZONTAL)
            for label,callback in [('Fit',lambda e:canvas.home()),('Zoom +',lambda e:canvas.zoom(.8)),('Zoom −',lambda e:canvas.zoom(1.25)),('Save image…',self.save)]:
                button=wx.Button(self,label=label,style=wx.BU_EXACTFIT);button.Bind(wx.EVT_BUTTON,callback);sizer.Add(button,0,wx.RIGHT,6)
            sizer.Add(wx.StaticText(self,label='Drag to pan · wheel to zoom · double-click to fit'),1,wx.ALIGN_CENTER_VERTICAL|wx.LEFT,12)
            self.SetSizer(sizer)

        def Realize(self):self.Layout()
        def update(self):pass

        def save(self,event=None):
            with wx.FileDialog(self,'Save plot',defaultFile='QuickTherm.png',wildcard='PNG image (*.png)|*.png',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
                if dialog.ShowModal()==wx.ID_OK:self.canvas.figure.savefig(dialog.GetPath(),dpi=160,facecolor='white')

        def save_figure(self,*args,**kwargs):
            return self.save()

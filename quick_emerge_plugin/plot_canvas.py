"""Native WxAgg where available, Agg bridge for KiCad without wx.svg."""
try:
    from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg, NavigationToolbar2WxAgg
except ImportError:
    import wx
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backend_bases import MouseEvent, KeyEvent, NavigationToolbar2

    class FigureCanvasWxAgg(wx.Panel, FigureCanvasAgg):
        def __init__(self, parent, identifier, figure):
            wx.Panel.__init__(self, parent, identifier)
            FigureCanvasAgg.__init__(self, figure)
            self._pending = False
            self._image = None
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            self.Bind(wx.EVT_PAINT, self._paint)
            self.Bind(wx.EVT_SIZE, self._resize)
            for event, name, button in (
                (wx.EVT_LEFT_DOWN, 'button_press_event', 1),
                (wx.EVT_LEFT_DCLICK, 'button_press_event', 1),
                (wx.EVT_LEFT_UP, 'button_release_event', 1),
                (wx.EVT_MIDDLE_DOWN, 'button_press_event', 2),
                (wx.EVT_MIDDLE_UP, 'button_release_event', 2),
                (wx.EVT_RIGHT_DOWN, 'button_press_event', 3),
                (wx.EVT_RIGHT_UP, 'button_release_event', 3),
                (wx.EVT_MOTION, 'motion_notify_event', None),
                (wx.EVT_MOUSEWHEEL, 'scroll_event', None)):
                self.Bind(event, lambda e,n=name,b=button: self._mouse(e,n,b))
            self.Bind(wx.EVT_CHAR, self._key)

        def _key(self, event):
            code = event.GetUnicodeKey()
            if code != wx.WXK_NONE and 0 < code < 0x110000:
                KeyEvent('key_press_event', self, key=chr(code).lower(), guiEvent=event)._process()
            event.Skip()

        def _mouse(self, e, name, button):
            if name == 'button_press_event':
                self.SetFocus()
            step = e.GetWheelRotation()/max(e.GetWheelDelta(),1) if name == 'scroll_event' else 0
            MouseEvent(name, self, e.GetX(), self.GetClientSize().height-e.GetY(), button=button,
                       step=step, dblclick=e.ButtonDClick(), key='shift' if e.ShiftDown() else None,
                       guiEvent=e)._process()
            e.Skip()

        def _resize(self, event):
            self.draw_idle()
            event.Skip()

        def draw_idle(self):
            if self and not self._pending:
                self._pending = True
                wx.CallAfter(self._flush)

        def _flush(self):
            if self and self._pending and not self.IsBeingDeleted():
                self.draw()

        def draw(self):
            self._pending = False
            w,h = self.GetClientSize()
            if min(w,h) <= 1:
                return
            self.figure.set_size_inches(w/self.figure.dpi, h/self.figure.dpi, forward=False)
            FigureCanvasAgg.draw(self)
            rgba = self.buffer_rgba()
            self._image = wx.Bitmap.FromBufferRGBA(rgba.shape[1], rgba.shape[0], rgba)
            self.Refresh(False)

        def _paint(self, event):
            dc = wx.AutoBufferedPaintDC(self)
            dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
            dc.Clear()
            if self._image:
                dc.DrawBitmap(self._image, 0, 0)

    class NavigationToolbar2WxAgg(wx.Panel, NavigationToolbar2):
        def __init__(self, canvas):
            wx.Panel.__init__(self, canvas.GetParent())
            NavigationToolbar2.__init__(self, canvas)

        def Realize(self):
            self.Layout()

        def save_figure(self, *args):
            with wx.FileDialog(self.canvas, 'Save viewport', wildcard='PNG (*.png)|*.png',
                               style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    self.canvas.figure.savefig(dialog.GetPath(), dpi=160)

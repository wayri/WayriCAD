"""GUI-thread revision watch and entry point for the native Quick SI action."""
from __future__ import annotations

import wx

def current_board(expected):
    """Resolve the editor-owned board again before using a modeless action."""
    import pcbnew

    active = pcbnew.GetBoard()
    try:
        same_board = active is not None and int(active.this) == int(expected.this)
    except (AttributeError, TypeError, ValueError):
        same_board = False
    if not same_board:
        raise ValueError("The originating PCB Editor changed boards. Reopen Quick SI Native Live.")
    return active


class NativeLiveWatch:
    """Only read editor objects on KiCad's wx thread."""

    def __init__(self, owner, read, ready, changed, failed, observed):
        self._read, self._ready = read, ready
        self._changed, self._failed, self._observed = changed, failed, observed
        self._timer = wx.Timer(owner)
        self._armed = False
        self._baseline = None
        owner.Bind(wx.EVT_TIMER, self.poll, self._timer)

    def arm(self, baseline=None):
        self._armed = True
        self._baseline = baseline
        self._timer.Start(35)

    def disarm(self):
        self._timer.Stop()
        self._armed = False
        self._baseline = None

    def stop(self):
        self.disarm()

    def poll(self, _event=None):
        if not self._armed or not self._ready():
            return
        try:
            stamp = self._read()
        except (ValueError, RuntimeError, OSError) as error:
            self.disarm()
            self._failed(error)
            return
        if stamp is None:
            return
        if self._baseline is None:
            self._baseline = stamp
        if stamp != self._baseline:
            # The native timestamp identifies a board commit. A second
            # polling sample would delay this atomic editor-thread capture.
            self._baseline = stamp
            self._observed(True)
            self._changed(stamp)
        else:
            self._observed(False)


def _editor_parent(board):
    """Embedded KiCad can expose wx.AppConsole rather than wx.App."""
    get_parent = getattr(board, "GetParentWindow", None)
    if callable(get_parent):
        try:
            parent = get_parent()
        except (AttributeError, TypeError, RuntimeError):
            parent = None
        if isinstance(parent, wx.TopLevelWindow) and parent:
            return parent
        if isinstance(parent, wx.Window) and parent:
            top = wx.GetTopLevelParent(parent)
            if isinstance(top, wx.TopLevelWindow) and top:
                return top
    get_top = getattr(wx.GetApp(), "GetTopWindow", None)
    if callable(get_top):
        top = get_top()
        if isinstance(top, wx.TopLevelWindow) and top:
            return top
    return None


def open_native_quick_si(board):
    """Open the regular route workspace without starting a second editor."""
    from .quick_ui import QuickSIPanel
    from .signal_integrity_advisor_plugin import RoutePreview

    editor = _editor_parent(board)
    frame = wx.Frame(editor, title="WayriCAD Quick SI — Native Live", size=(1120, 760))
    frame.SetMinSize((720, 520))
    layout = wx.BoxSizer(wx.VERTICAL)
    panel = QuickSIPanel(frame, board, RoutePreview, native_editor=True)
    layout.Add(panel, 1, wx.EXPAND | wx.ALL, 6)
    frame.SetSizer(layout)
    if editor is None:
        frame.Centre()
    else:
        frame.CentreOnParent()
    frame.Show()
    return frame

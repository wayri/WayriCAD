"""Shared icon-based preset-first UI helpers for WayriCAD wxPython dialogs.

Provides compact, high-DPI-friendly icon action buttons, a 1-click Preset Bar
('Tune & Run'), non-blocking inline status banners, and collapsible Advanced
sections without adding external GUI dependencies.
"""
from __future__ import annotations
from pathlib import Path


def _art_id(wx, name: str):
    mapping = {
        'run': getattr(wx, 'ART_GO_FORWARD', None),
        'preview': getattr(wx, 'ART_FIND', None),
        'apply': getattr(wx, 'ART_TICK_MARK', None),
        'export': getattr(wx, 'ART_FILE_SAVE_AS', None),
        'open': getattr(wx, 'ART_FILE_OPEN', None),
        'refresh': getattr(wx, 'ART_REDO', None),
        'reset': getattr(wx, 'ART_UNDO', None),
        'help': getattr(wx, 'ART_HELP', None),
        'info': getattr(wx, 'ART_INFORMATION', None),
        'warn': getattr(wx, 'ART_WARNING', None),
        'error': getattr(wx, 'ART_ERROR', None),
        'settings': getattr(wx, 'ART_LIST_VIEW', None),
    }
    return mapping.get(name, getattr(wx, 'ART_EXECUTABLE_FILE', None))


def load_icon_bitmap(wx, icon_path=None, *, art_name: str = 'run', size: int = 16):
    """Return a crisp wx.Bitmap from a PNG file or wx.ArtProvider fallback."""
    if icon_path:
        path = Path(icon_path)
        if path.is_file():
            try:
                image = wx.Image(str(path), wx.BITMAP_TYPE_ANY)
                if image.IsOk():
                    image = image.Scale(size, size, wx.IMAGE_QUALITY_HIGH)
                    return wx.Bitmap(image)
            except Exception:
                pass
    art = _art_id(wx, art_name)
    if art is not None:
        try:
            bmp = wx.ArtProvider.GetBitmap(art, wx.ART_BUTTON, (size, size))
            if bmp and bmp.IsOk():
                return bmp
        except Exception:
            pass
    return wx.NullBitmap


def icon_button(parent, label: str, *, art_name: str = 'run', icon_path=None,
                tooltip: str = '', handler=None, primary: bool = False):
    """Create a wx.Button with a left-aligned icon and optional tooltip."""
    import wx
    btn = wx.Button(parent, label=label)
    bmp = load_icon_bitmap(wx, icon_path, art_name=art_name, size=16)
    if bmp and bmp.IsOk():
        try:
            btn.SetBitmap(bmp, wx.LEFT)
            btn.SetBitmapMargins((4, 2))
        except Exception:
            pass
    if primary:
        try:
            font = btn.GetFont()
            font.SetWeight(wx.FONTWEIGHT_BOLD)
            btn.SetFont(font)
        except Exception:
            pass
    if tooltip:
        btn.SetToolTip(tooltip)
    if handler is not None:
        btn.Bind(wx.EVT_BUTTON, handler)
    return btn


def make_status_banner(parent, initial_text: str = ''):
    """Create a non-blocking inline status banner (panel + setter)."""
    import wx
    panel = wx.Panel(parent)
    row = wx.BoxSizer(wx.HORIZONTAL)
    icon_ctrl = wx.StaticBitmap(panel, bitmap=load_icon_bitmap(wx, art_name='info', size=16))
    text_ctrl = wx.StaticText(panel, label=initial_text)
    row.Add(icon_ctrl, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 6)
    row.Add(text_ctrl, 1, wx.TOP | wx.BOTTOM | wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 6)
    panel.SetSizer(row)
    panel.Hide()

    def set_status(message: str, level: str = 'info'):
        if not message:
            panel.Hide()
        else:
            palette = {
                'info': wx.Colour(232, 242, 252),
                'warn': wx.Colour(255, 244, 214),
                'error': wx.Colour(253, 232, 232),
                'ok': wx.Colour(230, 246, 234),
            }
            art = {'info': 'info', 'warn': 'warn', 'error': 'error', 'ok': 'apply'}.get(level, 'info')
            panel.SetBackgroundColour(palette.get(level, palette['info']))
            bmp = load_icon_bitmap(wx, art_name=art, size=16)
            if bmp and bmp.IsOk():
                icon_ctrl.SetBitmap(bmp)
            text_ctrl.SetLabel(message)
            text_ctrl.Wrap(max(360, parent.GetClientSize().width - 60))
            panel.Show()
        parent.Layout()

    panel.set_status = set_status
    return panel


def make_preset_bar(parent, presets, on_select, *, title: str = 'Preset:', icon_path=None):
    """Create an icon-badged 1-click preset selector bar ('Tune & Run')."""
    import wx
    bar = wx.BoxSizer(wx.HORIZONTAL)
    if icon_path:
        bmp = load_icon_bitmap(wx, icon_path, art_name='settings', size=20)
        if bmp and bmp.IsOk():
            bar.Add(wx.StaticBitmap(parent, bitmap=bmp), 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 6)
    lbl = wx.StaticText(parent, label=title)
    try:
        f = lbl.GetFont()
        f.SetWeight(wx.FONTWEIGHT_BOLD)
        lbl.SetFont(f)
    except Exception:
        pass
    bar.Add(lbl, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 6)
    choice = wx.Choice(parent, choices=list(presets))
    if presets:
        choice.SetSelection(0)
    choice.Bind(wx.EVT_CHOICE, lambda evt: on_select(choice.GetStringSelection()))
    bar.Add(choice, 0, wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, 8)
    return bar, choice

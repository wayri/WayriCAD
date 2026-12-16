"""Compact, local command ribbon. Keep the original widgets as the source of state."""
import wx

from .visual_feedback import action_role, bitmap, decorate_button


GROUPS = {
    'File': ('open', 'save', 'import', 'report'),
    'Analyze': ('preview', 'run', 'validate', 'refresh', 'cancel'),
    'Edit': ('edit', 'add', 'copy', 'undo', 'redo', 'clear', 'reset', 'select'),
    'View': ('settings', 'search', 'fit', 'focus', 'probe', 'zoom', 'layers', 'panels', 'help'),
}


def heading(parent, layout, title, hint):
    row = wx.BoxSizer(wx.HORIZONTAL)
    icon = wx.StaticBitmap(parent, bitmap=bitmap('layers',parent,12))
    row.Add(icon,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,parent.FromDIP(7))
    name = wx.StaticText(parent,label=title)
    name.SetFont(name.GetFont().Bold())
    row.Add(name,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,parent.FromDIP(14))
    note = wx.StaticText(parent,label=hint,style=wx.ST_ELLIPSIZE_END)
    note.SetMinSize((1,-1))
    note.SetToolTip(hint)
    row.Add(note,1,wx.ALIGN_CENTER_VERTICAL)
    layout.Add(row,0,wx.EXPAND|wx.ALL,parent.FromDIP(9))


def descendants(root):
    for child in root.GetChildren():
        if child.IsTopLevel() or isinstance(child, Ribbon):
            continue
        yield child
        yield from descendants(child)


def pane_width(total, minimum, scale):
    """Logical pixels. Leave at least half the split for its main view."""
    return max(minimum, min(round(scale * total), 430, total // 2))


def resize_panes(frame, fraction):
    for pane in descendants(frame):
        if not isinstance(pane, wx.SplitterWindow) or not pane.IsSplit():
            continue
        if pane.GetSplitMode() != wx.SPLIT_VERTICAL or not pane.IsShownOnScreen():
            continue
        width = pane.ToDIP(pane.GetClientSize()).width
        minimum = pane.ToDIP(pane.GetMinimumPaneSize())
        if width < max(520, 2*minimum):
            continue
        # Preserve the dock side and leave balanced comparisons untouched.
        ratio = pane.GetSashPosition()/pane.GetClientSize().width
        if .44 <= ratio <= .56 and not hasattr(pane, '_wayri_right'):
            continue
        right = getattr(pane, '_wayri_right', ratio > .5)
        pane._wayri_right = right
        target = pane_width(width, max(minimum, 220), fraction)
        pane.SetSashPosition(pane.FromDIP(width-target if right else target))
        pane.UpdateSize()


def invoke(control, label):
    # An asynchronous solve or a page change may have invalidated a menu item.
    if not control or control.IsBeingDeleted() or not control.IsShownOnScreen():
        return
    if not control.IsEnabled() or control.GetLabelText().strip() != label:
        return
    event = wx.CommandEvent(wx.EVT_BUTTON.typeId, control.GetId())
    event.SetEventObject(control)
    control.ProcessWindowEvent(event)


class Ribbon(wx.Panel):
    def __init__(self, parent, frame):
        super().__init__(parent, name='Workspace commands')
        self.frame = frame
        self.inline = getattr(frame, '_wayri_command_row', None) is not None
        self.Bind(wx.EVT_PAINT, self.paint)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.SetSizer(row)
        self.buttons = {}
        for name, role in [('Commands','layers'), ('File','open'), ('Analyze','run'),
                           ('Edit','edit'), ('View','layers'), ('Panels','panels'), ('Find','search')]:
            button = wx.Button(self, label=name, style=wx.BU_EXACTFIT)
            decorate_button(button, role)
            button.SetToolTip('Find a control without running it' if name=='Find' else
                              'Show '+name.lower()+' commands for this workspace')
            button.Bind(wx.EVT_BUTTON, lambda e, key=name: self.popup(key))
            self.buttons[name] = button
            row.Add(button, 0, wx.ALL, self.FromDIP(3))
        self.SetMinSize((1, row.GetMinSize().height))
        self.compact = None
        self.available = set()
        self.palette()
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self.palette)
        self.Bind(wx.EVT_SIZE, self.reflow)
        self.Bind(wx.EVT_DPI_CHANGED, self.page_changed)
        self.sync()
        frame.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.page_changed)
        frame.Bind(wx.EVT_SHOW, self.page_changed)

    def page_changed(self, event):
        event.Skip()
        if not getattr(self, '_pending', False):
            self._pending = True
            wx.CallAfter(self.sync)

    def sync(self):
        if not self or self.IsBeingDeleted() or not self.frame or self.frame.IsBeingDeleted():
            return
        self._pending = False
        available = {'Find'}
        for control in descendants(self.frame):
            if not control.IsShownOnScreen():
                continue
            if isinstance(control, wx.Notebook):
                available.add('View')
            if isinstance(control, wx.SplitterWindow) and control.GetSplitMode()==wx.SPLIT_VERTICAL:
                available.add('Panels')
            if isinstance(control, wx.Button) and not isinstance(control, wx.BitmapButton):
                role = action_role(control.GetLabelText())
                available.update(title for title,roles in GROUPS.items() if role in roles)
        if self.available != available:
            self.available = available
            self.compact = None
        self.reflow()
        minimum = self.GetSizer().GetMinSize()
        self.SetMinSize((minimum.width if self.inline else 1, minimum.height))

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(self.GetBackgroundColour()))
        dc.Clear()
        width, height = self.GetClientSize()
        dc.SetPen(wx.Pen(wx.Colour('#149786'), self.FromDIP(2)))
        dc.DrawLine(0, height-1, width, height-1)

    def palette(self, event=None):
        face = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)
        tint = (35, 170, 160) if face.GetLuminance() < .45 else (26, 113, 159)
        self.SetBackgroundColour(wx.Colour(*(int(.91*v+.09*t) for v,t in zip(face.Get(),tint))))
        self.Refresh(False)
        if event:
            event.Skip()

    def reflow(self, event=None):
        needed = sum(b.GetEffectiveMinSize().width+self.FromDIP(6)
                     for name,b in self.buttons.items() if name in self.available)
        compact = self.inline or self.GetClientSize().width < max(needed, self.FromDIP(360))
        if compact != self.compact:
            self.compact = compact
            for name,button in self.buttons.items():
                button.Show(name=='Commands' if compact else name in self.available)
            self.Layout()
        if event:
            event.Skip()

    def find(self):
        from .layout import ControlFinder
        with ControlFinder(self.frame) as dialog:
            target = dialog.target() if dialog.ShowModal()==wx.ID_OK else None
        if target and target.IsEnabled() and target.IsShownOnScreen():
            target.SetFocus()

    def popup(self, group):
        if group=='Find':
            self.find()
            return
        menu = wx.Menu()
        callbacks = {}

        def add(label, role, callback, enabled=True):
            item = menu.Append(wx.ID_ANY, label.replace('&','&&'))
            image = bitmap(role,self)
            if image.IsOk():
                item.SetBitmap(image)
            item.Enable(enabled)
            callbacks[item.GetId()] = callback

        if group=='Commands':
            add('Find a control', 'search', self.find)
        controls = [c for c in descendants(self.frame) if c.IsShownOnScreen()]
        for title,roles in GROUPS.items():
            if group not in (title,'Commands'):
                continue
            start = len(callbacks)
            if title=='View':
                for book in controls:
                    if isinstance(book, wx.Notebook):
                        for i in range(book.GetPageCount()):
                            page = book.GetPage(i)
                            def jump(b=book, p=page):
                                if b and p and b.IsShownOnScreen() and b.IsEnabled() and b.FindPage(p)>=0:
                                    b.SetSelection(b.FindPage(p))
                            add('Go to '+book.GetPageText(i), 'layers', jump, book.IsEnabled())
            for button in controls:
                if not isinstance(button, wx.Button) or isinstance(button, wx.BitmapButton):
                    continue
                label = button.GetLabelText().strip()
                role = action_role(label)
                if role not in roles or not label or button.GetId() in (wx.ID_OK,wx.ID_CANCEL,wx.ID_CLOSE):
                    continue
                add(label, role, lambda b=button,l=label: invoke(b,l),button.IsEnabled())
            if len(callbacks)==start and group==title:
                add('No matching actions in this view', 'info', None, False)
        if group in ('Commands','Panels') and 'Panels' in self.available:
            if callbacks:
                menu.AppendSeparator()
            for name,fraction in [('Compact',.21),('Balanced',.28),('Wide',.37)]:
                add(name+' side panels','panels',lambda f=fraction:resize_panes(self.frame,f),
                    any(isinstance(c,wx.SplitterWindow) and c.IsSplit() and
                        c.GetSplitMode()==wx.SPLIT_VERTICAL for c in controls))
        try:
            choice = self.buttons[group].GetPopupMenuSelectionFromUser(menu)
        finally:
            menu.Destroy()
        if self and not self.IsBeingDeleted() and callbacks.get(choice):
            callbacks[choice]()


def install(frame):
    if getattr(frame,'_wayri_ribbon',None):
        return
    for host in [frame, *frame.GetChildren()]:
        if host is not frame and (not isinstance(host,wx.Panel) or isinstance(host,wx.SplitterWindow)):
            continue
        box = host.GetSizer()
        if isinstance(box,wx.BoxSizer) and box.GetOrientation()==wx.VERTICAL:
            ribbon = Ribbon(host,frame)
            if ribbon.inline:
                frame._wayri_command_row.Insert(1,ribbon,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
            else:
                box.Insert(0,ribbon,0,wx.EXPAND)
            frame._wayri_ribbon = ribbon
            host.Layout()
            return

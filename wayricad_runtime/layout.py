"""Opt-in native reading, scrolling and display-fit helpers; no editor writes."""
from pathlib import Path
import sys

import wx


def filter_names(names, query):
    """Keep literal bus indices. Glob terms match whole names, commas mean OR."""
    from .net_filter import bus_matcher
    from fnmatch import fnmatchcase
    terms = [part.strip().casefold() for part in query.split(',') if part.strip()]
    if not terms:
        return list(names)
    queries = [(term, bus_matcher(term)) for term in terms]
    def matches(value):
        for term, bus in queries:
            if bus:
                if bus(value):
                    return True
            elif '*' in term or '?' in term:
                if fnmatchcase(value, term.replace('[', '[[]')):
                    return True
            elif term in value:
                return True
        return False
    return [name for name in names if matches(name.casefold())]


def relayout(window):
    """Recompute expanded content and every enclosing scrollable viewport."""
    while window is not None:
        window.Layout()
        if isinstance(window, wx.ScrolledWindow):
            window.FitInside()
        if isinstance(window, wx.TopLevelWindow):
            break
        window = window.GetParent()


def bind_viewport_focus(button, panes, *, panel_controls=()):
    """Temporarily hide visible splitter panes and restore their docked sizes."""
    saved = []
    disabled = []
    label = button.GetLabel()

    def toggle(event):
        focused = button.GetValue()
        if focused:
            for control in panel_controls:
                if control.IsEnabled():
                    control.Disable()
                    disabled.append(control)
            for splitter, pane in reversed(panes):
                if not splitter.IsSplit():
                    continue
                first, second = splitter.GetWindow1(), splitter.GetWindow2()
                vertical = splitter.GetSplitMode() == wx.SPLIT_VERTICAL
                size = splitter.GetClientSize()
                total = size.width if vertical else size.height
                sash = splitter.GetSashPosition()
                offset = sash if pane is first else total - sash
                saved.append((splitter, pane, first, second, vertical, offset))
                splitter.Unsplit(pane)
        else:
            for splitter, pane, first, second, vertical, offset in reversed(saved):
                if splitter.IsSplit():
                    continue
                window = splitter.GetClientSize()
                total = window.width if vertical else window.height
                minimum = splitter.GetMinimumPaneSize()
                desired = offset if pane is first else total - offset
                position = max(minimum, min(desired, total - minimum - splitter.GetSashSize()))
                pane.Show()
                split = splitter.SplitVertically if vertical else splitter.SplitHorizontally
                split(first, second, position)
            saved.clear()
            for control in disabled:
                control.Enable()
            disabled.clear()
        button.SetLabel('Exit focus' if focused else label)
        relayout(button.GetParent())

    button.SetToolTip('Temporarily hide setup and review panes to enlarge the viewport.')
    button.Bind(wx.EVT_TOGGLEBUTTON, toggle)
    bind_navigation(wx.GetTopLevelParent(button), button)


def bind_navigation(root, focus, *, native_f11=False, tables=()):
    """Find visible controls on demand. Jumping never invokes a command."""
    for table in tables:
        _attach_table(table)
    if getattr(focus, '_navigation_bound', False):
        return
    focus._navigation_bound = True
    install_accessibility(root)
    tip = focus.GetToolTipText() or 'Toggle focus view'
    focus.SetToolTip(tip + '\nF11 toggles focus. Right-click or Ctrl+Shift+P to find controls.')

    def navigate(event):
        dialog = ControlFinder(root)
        try:
            target = dialog.target() if dialog.ShowModal() == wx.ID_OK else None
        finally:
            dialog.Destroy()
        if target and target.IsShownOnScreen() and target.IsEnabled():
            target.SetFocus()

    def key(event):
        code = event.GetKeyCode()
        if not focus or not focus.IsShownOnScreen():
            event.Skip()
        elif code == ord('P') and event.CmdDown() and event.ShiftDown():
            navigate(event)
        elif not native_f11 and code == wx.WXK_F11 and not event.HasAnyModifiers() and focus.IsEnabled():
            if not event.IsAutoRepeat():
                focus.SetValue(not focus.GetValue())
                toggle = wx.CommandEvent(wx.EVT_TOGGLEBUTTON.typeId, focus.GetId())
                toggle.SetEventObject(focus)
                toggle.SetInt(int(focus.GetValue()))
                focus.ProcessWindowEvent(toggle)
        else:
            event.Skip()

    focus.Bind(wx.EVT_CONTEXT_MENU, navigate)
    wx.GetTopLevelParent(root).Bind(wx.EVT_CHAR_HOOK, key)


class ControlFinder(wx.Dialog):
    """Transient keyboard navigation for the current workspace."""
    def __init__(self, root):
        super().__init__(wx.GetTopLevelParent(root), title='Find a control',
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.SetSize(self.FromDIP((570, 420)))
        self.entries = []
        def collect(parent):
            caption = ''
            for item in parent.GetChildren():
                if isinstance(item, wx.TopLevelWindow) or not item.IsShownOnScreen() or not item.IsEnabled():
                    continue
                if isinstance(item, wx.StaticText):
                    caption = item.GetLabelText().strip().rstrip(':')
                    continue
                if isinstance(item, (wx.Button, wx.CheckBox, wx.ToggleButton, wx.RadioButton)):
                    label = item.GetLabelText()
                elif isinstance(item, (wx.Choice, wx.ComboBox, wx.TextCtrl, wx.SpinCtrl, wx.SpinCtrlDouble)):
                    label = caption if len(caption) <= 80 else ''
                    if not label and isinstance(item, wx.TextCtrl):
                        label = item.GetHint()
                else:
                    caption = ''
                    collect(item)
                    continue
                if label:
                    hint = item.GetToolTipText().split('\n')[0]
                    self.entries.append((label, hint, item))
                caption = ''

        collect(root)
        layout = wx.BoxSizer(wx.VERTICAL)
        self.search = wx.SearchCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.search.SetDescriptiveText('Find a visible action, field or option')
        self.results = wx.ListBox(self, style=wx.LB_HSCROLL)
        self.hint = wx.StaticText(self, style=wx.ST_NO_AUTORESIZE, size=(-1, self.FromDIP(48)))
        for child, weight in ((self.search, 0), (self.results, 1), (self.hint, 0)):
            layout.Add(child, weight, wx.EXPAND | wx.ALL, self.FromDIP(6))
        layout.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 8)
        self.go = self.FindWindow(wx.ID_OK)
        self.go.SetLabel('Go to control')
        self.go.SetDefault()
        self.SetSizer(layout)
        self.Layout()
        self.search.Bind(wx.EVT_TEXT, self.filter)
        self.search.Bind(wx.EVT_TEXT_ENTER, self.accept)
        self.results.Bind(wx.EVT_LISTBOX, self.describe)
        self.results.Bind(wx.EVT_LISTBOX_DCLICK, self.accept)
        self.Bind(wx.EVT_CHAR_HOOK, self.keyboard)
        self.filter()
        self.search.SetFocus()
        self.CentreOnParent()
        fit_to_display(self)

    def keyboard(self, event):
        code = event.GetKeyCode()
        if code in (wx.WXK_UP, wx.WXK_DOWN) and self.matches:
            self.results.SetSelection((self.results.GetSelection() + (1 if code == wx.WXK_DOWN else -1)) % len(self.matches))
            self.describe()
        elif code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and wx.Window.FindFocus() in (self.search, self.results):
            self.accept()
        else:
            event.Skip()

    def accept(self, event=None):
        if self.target():
            self.EndModal(wx.ID_OK)

    def target(self):
        index = self.results.GetSelection()
        return self.matches[index][2] if index != wx.NOT_FOUND else None

    def describe(self, event=None):
        hint = self.matches[self.results.GetSelection()][1] if self.target() else 'No matching controls'
        self.hint.SetLabelText(hint or 'Enter moves keyboard focus to this control.')
        self.hint.Wrap(max(100, self.GetClientSize().width - self.FromDIP(20)))

    def filter(self, event=None):
        words = self.search.GetValue().casefold().split()
        self.matches = [entry for entry in self.entries if all(word in ' '.join(entry[:2]).casefold() for word in words)]
        self.SetTitle(f'Find a control  ·  {len(self.matches)} of {len(self.entries)}')
        self.results.Set([label for label, _, _ in self.matches])
        self.go.Enable(bool(self.matches))
        if self.matches:
            self.results.SetSelection(0)
        self.describe()


def fit_to_display(frame):
    """Keep initial native windows and their minimum sizes inside the work area."""
    index = wx.Display.GetFromWindow(frame)
    area = wx.Display(max(0, index)).GetClientArea()
    margin = frame.FromDIP(16)
    available = max(300, area.width-2*margin), max(240, area.height-2*margin)
    minimum = frame.GetMinSize()
    frame.SetMinSize((min(max(-1, minimum.width), available[0]),
                      min(max(-1, minimum.height), available[1])))
    size = frame.GetSize()
    if size.width > available[0] or size.height > available[1]:
        frame.SetSize((min(size.width, available[0]), min(size.height, available[1])))
    point = frame.GetPosition(); size = frame.GetSize()
    frame.Move((max(area.x, min(point.x, area.GetRight()-size.width+1)),
                max(area.y, min(point.y, area.GetBottom()-size.height+1))))


def full_item_text(control, row, column):
    """Avoid wxMSW's fixed 512-character ListCtrl retrieval buffer."""
    text = control.GetItemText(row, column)
    # Windows limits UTF-16 units, so a clipped supplementary character
    # can leave a lone surrogate even when Python's character count is short.
    if sys.platform != 'win32' or len(text) < 256 or len(text.encode('utf-16-le', errors='surrogatepass'))//2 < 511:
        return text
    import ctypes
    from ctypes import wintypes
    class Item(ctypes.Structure):
        _fields_ = [('mask',wintypes.UINT),('iItem',ctypes.c_int),('iSubItem',ctypes.c_int),
                    ('state',wintypes.UINT),('stateMask',wintypes.UINT),('pszText',wintypes.LPWSTR),
                    ('cchTextMax',ctypes.c_int),('iImage',ctypes.c_int),('lParam',ctypes.c_ssize_t),
                    ('iIndent',ctypes.c_int),('iGroupId',ctypes.c_int),('cColumns',wintypes.UINT),
                    ('puColumns',ctypes.POINTER(wintypes.UINT)),('piColFmt',ctypes.POINTER(ctypes.c_int)),
                    ('iGroup',ctypes.c_int)]
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = (wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM)
    send.restype = ctypes.c_ssize_t
    for capacity in (1024,4096,16384,65536,262144):
        buffer = ctypes.create_unicode_buffer(capacity)
        item = Item(); item.iSubItem = column
        item.pszText = ctypes.cast(buffer,wintypes.LPWSTR); item.cchTextMax = capacity
        count = send(control.GetHandle(),0x1000+115,row,ctypes.addressof(item))
        if count < capacity-1:
            return buffer.value
    raise ValueError('This cell exceeds the 262,143-character reader limit; use the exported report.')


def table_data(control, *, selected_only=False):
    """Return headers, values and original selection indices, even for a subset."""
    if isinstance(control, wx.ListCtrl):
        count = control.GetColumnCount()
        headers = [control.GetColumn(i).GetText() for i in range(count)]
        selected = []
        row = control.GetFirstSelected()
        while row != -1:
            selected.append(row); row = control.GetNextSelected(row)
        indices = selected if selected_only else range(control.GetItemCount())
        rows = [[full_item_text(control, row, col) for col in range(count)] for row in indices]
        return headers, rows, selected
    from wx import grid
    if isinstance(control, grid.Grid):
        headers = [control.GetColLabelValue(i) for i in range(control.GetNumberCols())]
        selected = list(control.GetSelectedRows())
        if not selected and control.GetGridCursorRow() >= 0:
            selected = [control.GetGridCursorRow()]
        indices = selected if selected_only else range(control.GetNumberRows())
        rows = [[control.GetCellValue(r, c) for c in range(len(headers))] for r in indices]
        return headers, rows, selected
    from wx import dataview as dv
    if isinstance(control, dv.DataViewCtrl):
        model = control.GetModel()
        if not hasattr(model, 'GetCount') or not hasattr(model, 'GetValueByRow'):
            raise ValueError('This hierarchical view supplies its own item inspector.')
        columns = list(control.GetColumns())
        headers = [column.GetTitle() for column in columns]
        selected = [model.GetRow(item) for item in control.GetSelections()]
        indices = selected if selected_only else range(model.GetCount())
        rows = [[str(model.GetValueByRow(row, column.GetModelColumn())) for column in columns]
                for row in indices]
        return headers, rows, selected
    raise ValueError('This control is not a supported table.')


def row_text(headers, row):
    return '\n\n'.join((header or f'Column {i+1}') + ':\n' + str(value)
                       for i, (header, value) in enumerate(zip(headers, row)))


class TableReader(wx.Dialog):
    """Resizable searchable full-text view of an immutable table snapshot."""
    def __init__(self, parent, headers, rows, selected=()):
        super().__init__(parent, title='WayriCAD — Read table details', size=(920, 650),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.headers, self.rows = headers, rows
        self.keys = ['\n'.join(map(str, row)).casefold() for row in rows]
        self.indices = []
        self.previous = ''
        root = wx.BoxSizer(wx.VERTICAL)
        self.count = wx.StaticText(self)
        self.count.SetFont(self.GetFont().Bold())
        root.Add(self.count, 0, wx.ALL, 10)
        self.search = wx.SearchCtrl(self); self.search.SetDescriptiveText('Match words across columns')
        root.Add(self.search, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        split = wx.SplitterWindow(self, style=wx.SP_LIVE_UPDATE | wx.SP_3D)
        split.SetMinimumPaneSize(self.FromDIP(140)); split.SetSashGravity(.25)
        class Results(wx.ListCtrl):
            def OnGetItemText(inner, index, column):
                if not 0 <= index < len(self.indices):
                    return ''
                row = self.indices[index]
                return str(row+1) if column == 0 else ' · '.join(map(str, self.rows[row]))[:120]

        self.list = Results(split, style=wx.LC_REPORT | wx.LC_VIRTUAL | wx.LC_SINGLE_SEL)
        self.list.InsertColumn(0, 'Row', width=self.FromDIP(64))
        self.list.InsertColumn(1, 'Values', width=self.FromDIP(430))
        self.text = wx.TextCtrl(split, style=wx.TE_MULTILINE | wx.TE_READONLY)
        split.SplitVertically(self.list, self.text, self.FromDIP(250))
        root.Add(split, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        close = wx.Button(self, wx.ID_CLOSE, 'Close')
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.copy = wx.Button(self, label='Copy matching rows')
        self.copy.Bind(wx.EVT_BUTTON, self.copy_matches)
        actions.Add(self.copy)
        actions.AddStretchSpacer()
        actions.Add(close)
        root.Add(actions, 0, wx.ALL | wx.EXPAND, 10)
        self.SetSizer(root); self.SetMinSize(self.FromDIP((480, 320)))
        self.Layout()
        split.SetSashPosition(min(self.FromDIP(250), max(self.FromDIP(140), split.GetClientSize().width//3)))
        close.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(wx.ID_CLOSE))
        self.search.Bind(wx.EVT_TEXT, self.filter)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.choose)
        self.filter()
        if selected and selected[0] in self.indices:
            index = self.indices.index(selected[0])
            self.list.Select(index)
            self.list.EnsureVisible(index)
            self.choose()
        fit_to_display(self)

    def copy_matches(self, event):
        import csv
        import io
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter='\t', lineterminator='\n')
        writer.writerow(self.headers)
        writer.writerows(self.rows[index] for index in self.indices)
        if not wx.TheClipboard.Open():
            wx.MessageBox('Clipboard is busy. Try again.', 'Copy table', parent=self)
            return
        try:
            if not wx.TheClipboard.SetData(wx.TextDataObject(buffer.getvalue())):
                wx.MessageBox('Could not copy these rows.', 'Copy table', parent=self)
        finally:
            wx.TheClipboard.Close()

    def filter(self, event=None):
        needle = self.search.GetValue().casefold()
        index = self.list.GetFirstSelected()
        old = self.indices[index] if index >= 0 else None
        candidates = self.indices if self.previous and needle.startswith(self.previous) else range(len(self.rows))
        words = needle.split()
        if len(words) > 1:
            self.indices = [i for i in candidates if all(word in self.keys[i] for word in words)]
        else:
            term = words[0] if words else ''
            self.indices = [i for i in candidates if term in self.keys[i]]
        self.copy.Enable(bool(self.indices))
        self.previous = needle
        self.count.SetLabel(f'{len(self.indices):,} of {len(self.rows):,} rows  ·  Select a row for full values')
        self.list.SetItemCount(len(self.indices))
        self.list.Refresh(False)
        if self.indices:
            index = self.indices.index(old) if old in self.indices else 0
            self.list.Select(index)
            self.list.EnsureVisible(index)
            self.choose()
        else:
            self.text.SetValue('No matching rows.')

    def choose(self, event=None):
        i = self.list.GetFirstSelected()
        if 0 <= i < len(self.indices):
            self.text.SetValue(row_text(self.headers, self.rows[self.indices[i]]))


def read_table(control):
    try:
        headers, rows, selected = table_data(control)
    except ValueError as exc:
        wx.MessageBox(str(exc), 'Read table', wx.OK | wx.ICON_INFORMATION, control)
        return
    dialog = TableReader(wx.GetTopLevelParent(control), headers, rows, selected)
    try:
        dialog.ShowModal()
    finally:
        dialog.Destroy()


def _attach_table(control):
    if getattr(control, '_wayricad_reader', False):
        return
    control._wayricad_reader = True
    hint = 'Ctrl+Shift+Enter: read full table values. Ctrl+C: copy selected rows.'
    old = control.GetToolTipText()
    control.SetToolTip((old+'\n' if old else '')+hint)
    def key(event):
        if event.ControlDown() and event.ShiftDown() and event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            read_table(control); return
        if event.ControlDown() and event.GetKeyCode() == ord('C'):
            try:
                headers, rows, selected = table_data(control, selected_only=True)
            except ValueError as exc:
                wx.MessageBox(str(exc), 'Copy table', wx.OK | wx.ICON_INFORMATION, control)
                return
            if selected and wx.TheClipboard.Open():
                try:
                    text = '\t'.join(headers)+'\n'+'\n'.join('\t'.join(map(str, row)) for row in rows)
                    wx.TheClipboard.SetData(wx.TextDataObject(text))
                finally:
                    wx.TheClipboard.Close()
                return
        event.Skip()
    control.Bind(wx.EVT_KEY_DOWN, key)


def install_accessibility(frame, help_path=None):
    """Install reading shortcuts and scrolling fixes after a form is constructed."""
    frame = wx.GetTopLevelParent(frame)
    if help_path and not getattr(frame, '_wayricad_help_shortcut', False):
        frame._wayricad_help_shortcut = True
        path = Path(help_path)
        def help_key(event):
            if event.GetKeyCode() == wx.WXK_F1:
                from .help import open_help
                open_help(frame, path); return
            event.Skip()
        frame.Bind(wx.EVT_CHAR_HOOK, help_key)
    if getattr(frame, '_wayricad_accessibility_pending', False):
        return
    frame._wayricad_accessibility = True
    frame._wayricad_accessibility_pending = True
    def configure():
        try:
            if not frame or frame.IsBeingDeleted(): return
        except RuntimeError:
            return
        from wx import grid
        from wx import dataview as dv
        from .visual_feedback import decorate_button
        frame._wayricad_accessibility_pending = False
        def walk(window):
            if isinstance(window, (wx.Button, wx.ToggleButton)):
                decorate_button(window)
            if isinstance(window, (wx.ListCtrl, grid.Grid)):
                _attach_table(window)
            elif isinstance(window, dv.DataViewCtrl):
                model = window.GetModel()
                if hasattr(model, 'GetCount') and hasattr(model, 'GetValueByRow'):
                    _attach_table(window)
            if isinstance(window, wx.CollapsiblePane) and not getattr(window, '_wayricad_relayout', False):
                window._wayricad_relayout = True
                def changed(event):
                    relayout(event.GetEventObject()); event.Skip()
                window.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED, changed)
            for child in window.GetChildren(): walk(child)
            # A late icon can change a control's minimum without resizing its
            # parent. Reflow nested toolbars, not only the top-level frame.
            if window.GetSizer() is not None:
                window.Layout()
                if isinstance(window,wx.ScrolledWindow):window.FitInside()
        walk(frame)
        if isinstance(frame, wx.Frame) or getattr(frame, '_wayri_workspace', False):
            from .ribbon import install
            install(frame)
        relayout(frame)
        fit_to_display(frame)
    wx.CallAfter(configure)

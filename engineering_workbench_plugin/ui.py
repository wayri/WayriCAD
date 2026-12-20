"""Local saved-design reviews with explicit setup and report export."""
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import wx
import wx.html

from .registry import OPERATIONS, LABELS, SCHEMATIC_ACTIONS, review
from .report import export_report, export_candidate, render_html


def _discover_context(editor):
    context = {'board_path': None, 'schematic_path': None, 'project_dir': None, 'netlist_path': None}
    try:
        if editor == 'schematic':
            from wayricad_runtime.schematic_session import originating_schematic_path
            sch = originating_schematic_path()
            context['schematic_path'] = sch
            context['project_dir'] = sch.parent
            board = sch.with_suffix('.kicad_pcb')
            if board.is_file():
                context['board_path'] = board
        else:
            board = None
            try:
                from wayricad_runtime.context import saved_board
                board = saved_board()
            except Exception:
                try:
                    import pcbnew
                    live = pcbnew.GetBoard()
                    filename = live.GetFileName() if live is not None and hasattr(live, 'GetFileName') else ''
                    if filename:
                        candidate = Path(filename).resolve()
                        if candidate.is_file():
                            board = candidate
                except Exception:
                    board = None
            if board is not None:
                context['board_path'] = board
                context['project_dir'] = board.parent
                sch = board.with_suffix('.kicad_sch')
                if sch.is_file():
                    context['schematic_path'] = sch
        if context['project_dir'] is not None:
            stem = (context['board_path'] or context['schematic_path']).stem
            xml = context['project_dir'] / f'{stem}.xml'
            if xml.is_file():
                context['netlist_path'] = xml
    except Exception:
        pass
    return context


class Workbench(wx.Frame):
    def __init__(self, editor):
        super().__init__(None, title='WayriCAD Engineering Workbench — Development', size=(1120, 800))
        self.editor = editor
        self._auto_context = _discover_context(editor)
        self.report = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.CreateStatusBar()
        panel = wx.Panel(self)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(panel, label='Engineering reviews of saved designs'), 0, wx.ALL, 12)
        layout.Add(wx.StaticText(panel, label='Save the complete project first. Reports do not include unsaved editor changes. Sources are never edited.'), 0, wx.LEFT | wx.RIGHT, 12)
        self.names = sorted(OPERATIONS, key=lambda name: (name not in SCHEMATIC_ACTIONS if editor == 'schematic' else name in SCHEMATIC_ACTIONS, LABELS[name]))
        self.choice = wx.Choice(panel, choices=[LABELS[k] for k in self.names])
        self.choice.SetSelection(0)
        layout.Add(self.choice, 0, wx.EXPAND | wx.ALL, 12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(panel, label='Workflow setup (optional JSON)'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        self.setup = wx.FilePickerCtrl(panel, wildcard='Workflow setup (*.json)|*.json', style=wx.FLP_OPEN | wx.FLP_FILE_MUST_EXIST | wx.FLP_USE_TEXTCTRL)
        row.Add(self.setup, 1, wx.EXPAND)
        self.run = wx.Button(panel, label='Run review')
        row.Add(self.run, 0, wx.LEFT, 10)
        layout.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.view = wx.html.HtmlWindow(panel)
        layout.Add(self.view, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.export = wx.Button(panel, label='Export report…')
        self.candidate = wx.Button(panel, label='Export native candidate…')
        guide = wx.Button(panel, label='Workflow guide')
        buttons.Add(self.export, 0, wx.RIGHT, 8)
        buttons.Add(self.candidate, 0, wx.RIGHT, 8)
        buttons.Add(guide)
        layout.Add(buttons, 0, wx.ALL, 12)
        panel.SetSizer(layout)
        self.choice.Bind(wx.EVT_CHOICE, self.invalidate)
        self.setup.Bind(wx.EVT_FILEPICKER_CHANGED, self.invalidate)
        self.run.Bind(wx.EVT_BUTTON, self.start)
        self.export.Bind(wx.EVT_BUTTON, self.save_report)
        self.candidate.Bind(wx.EVT_BUTTON, self.save_candidate)
        guide.Bind(wx.EVT_BUTTON, lambda event: self.show_guide())
        self.Bind(wx.EVT_CLOSE, self.close)
        self.invalidate()

    def invalidate(self, event=None):
        self.report = None
        self.export.Enable(False)
        self.candidate.Enable(False)
        title = LABELS[self.names[self.choice.GetSelection()]]
        setup_path = self.setup.GetPath().strip() if hasattr(self, 'setup') else ''
        source = self._auto_context.get('schematic_path' if self.editor == 'schematic' else 'board_path')
        if setup_path:
            hint = f'Using custom workflow setup <code>{setup_path}</code>. Click <b>Run review</b> to inspect saved files.'
        elif source is not None:
            hint = f'Ready to run with auto-generated default setup for <code>{source.name}</code>, or browse a custom workflow JSON.'
        else:
            hint = 'Choose a workflow setup JSON and run a review, or launch from a saved KiCad project. The guide documents required evidence and limitations.'
        self.view.SetPage(f'<h2>{title}</h2><p>{hint}</p>')
        self.SetStatusText('Saved-file review; no source writes')

    def show_guide(self):
        self.view.LoadPage(str(Path(__file__).with_name('help.html')))

    def _default_request(self, operation):
        context = self._auto_context
        if context.get('board_path') is None and context.get('schematic_path') is None:
            context = _discover_context(self.editor)
            self._auto_context = context
        board = context.get('board_path')
        sch = context.get('schematic_path')
        netlist = context.get('netlist_path')
        if operation == 'zone-doctor':
            if board is None:
                raise ValueError('Open a saved PCB in KiCad or browse a workflow setup JSON file.')
            return {'board_path': str(board)}
        if operation == 'revision-review':
            if board is None:
                raise ValueError('Open a saved PCB in KiCad or browse a workflow setup JSON file.')
            return {'before': str(board), 'after': str(board)}
        if operation == 'pcb-change-guardian':
            if board is None:
                raise ValueError('Open a saved PCB in KiCad or browse a workflow setup JSON file.')
            return {'before_board_path': str(board), 'after_board_path': str(board)}
        if operation == 'board-assembly':
            if board is None:
                raise ValueError('Open a saved PCB in KiCad or browse a workflow setup JSON file.')
            return {'manifest': {'boards': [{'id': board.stem, 'board_path': str(board)}], 'mates': []}}
        if operation == 'signal-channel-manager':
            if board is None:
                raise ValueError('Open a saved PCB in KiCad or browse a workflow setup JSON file.')
            from .pcb.reviews import _read as read_pcb
            parsed = read_pcb(str(board))
            by_net = {}
            for (ref, pad_num), pads in parsed['pads'].items():
                if len(pads) == 1 and pads[0]['net']:
                    by_net.setdefault(pads[0]['net'], []).append({'reference': ref, 'pad': pad_num})
            channels = [
                {'name': f'Auto ({net})', 'start': endpoints[0], 'end': endpoints[1]}
                for net, endpoints in sorted(by_net.items())
                if len(endpoints) >= 2
            ][:3]
            if not channels:
                raise ValueError('No multi-pad named nets were found for automatic channel defaults; browse a setup JSON specifying channels.')
            return {'board_path': str(board), 'channels': channels}
        if operation == 'schematic-change-review':
            if sch is None:
                raise ValueError('Open a saved schematic in KiCad or browse a workflow setup JSON file.')
            req = {'before': str(sch), 'after': str(sch)}
            if netlist is not None:
                req['before_netlist'] = str(netlist)
                req['after_netlist'] = str(netlist)
            return req
        raise ValueError(f'{LABELS.get(operation, operation)} requires operation-specific inputs; browse a workflow setup JSON file.')

    def start(self, event):
        self.invalidate()
        operation = self.names[self.choice.GetSelection()]
        try:
            setup_path = self.setup.GetPath().strip()
            if setup_path:
                request = json.loads(Path(setup_path).read_text(encoding='utf-8-sig'))
            else:
                request = self._default_request(operation)
        except (OSError, ValueError) as exc:
            wx.MessageBox(str(exc), 'Choose a valid workflow setup', wx.OK | wx.ICON_ERROR)
            return
        self.run.Enable(False)
        self.choice.Enable(False)
        self.setup.Enable(False)
        self.SetStatusText('Reviewing saved evidence…')
        self.pending = self.worker.submit(review, operation, request)
        wx.CallLater(100, self.poll)

    def poll(self):
        if not self.pending.done():
            wx.CallLater(100, self.poll)
            return
        try:
            self.report = self.pending.result()
            self.view.SetPage(render_html(self.report))
            self.export.Enable(True)
            self.candidate.Enable(isinstance(self.report.get('candidate_text'), str))
            self.SetStatusText('Review complete — inspect limitations and unknowns')
        except Exception as exc:
            self.SetStatusText('Review failed; sources were not edited')
            wx.MessageBox(str(exc), 'Engineering review', wx.OK | wx.ICON_ERROR)
        finally:
            self.run.Enable(True)
            self.choice.Enable(True)
            self.setup.Enable(True)
            self.pending = None

    def save_report(self, event):
        with wx.FileDialog(self, 'Create a new review report', wildcard='HTML report (*.html)|*.html|JSON report (*.json)|*.json', style=wx.FD_SAVE) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.write(dialog.GetPath(), 'json' if dialog.GetFilterIndex() == 1 else 'html')

    def save_candidate(self, event):
        suffix = self.report.get('candidate_suffix', '.kicad_sym') if self.report else '.kicad_sym'
        label = 'KiCad schematic' if suffix == '.kicad_sch' else 'KiCad symbol library'
        with wx.FileDialog(self, 'Create a separate native candidate', wildcard=f'{label} (*{suffix})|*{suffix}', style=wx.FD_SAVE) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.write(dialog.GetPath(), 'candidate')

    def write(self, path, kind):
        try:
            if kind == 'candidate':
                export_candidate(path, self.report)
            else:
                export_report(path, self.report, format=kind)
        except (OSError, ValueError) as exc:
            wx.MessageBox(str(exc), 'Export was not written', wx.OK | wx.ICON_ERROR)

    def close(self, event):
        if self.pending is not None:
            self.SetStatusText('Wait for the current review before closing')
            event.Veto()
            return
        self.worker.shutdown(wait=False)
        self.Destroy()


def main(editor='pcb'):
    from wayricad_runtime.loading import ensure_wx_app
    app = ensure_wx_app(wx)
    frame = Workbench(editor)
    frame.Show()
    app.MainLoop()
    return 0

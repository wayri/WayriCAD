"""Native desktop graph editor. Polling recalculates; writes remain explicit."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import json
import os
import wx
from matplotlib.figure import Figure
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg, NavigationToolbar2WxAgg

from .engine import KINDS, parse_value
from .catalogue import PLOTS, GRID_KINDS
from .examples import example
from .render import draw, png, symbol_graphics
from .workspace import Workspace


def assignments(text):
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, separator, expression = line.partition('=')
        if not separator or not name.strip() or not expression.strip() or name.strip() in result:
            raise ValueError('Use one unique name = expression per line.')
        result[name.strip()] = expression.strip()
    return result


class Frame(wx.Frame):
    def __init__(self, source=None, live=None):
        super().__init__(None, title='WayriCAD Graph Studio — beta', size=(1240, 830))
        self.workspace = None
        self.live = live
        self.graph = example()
        self.result = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.generation = 0
        self.last_signature = None
        self.native_specs = None
        self.closing = False
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        top = wx.BoxSizer(wx.HORIZONTAL)
        for label, callback in [('Open schematic', self.open_file), ('New', self.new),
                                ('Duplicate', self.duplicate), ('Remove', self.remove),
                                ('Save candidate…', self.export), ('Credits / help', self.help)]:
            button = wx.Button(panel, label=label)
            button.Bind(wx.EVT_BUTTON, callback)
            top.Add(button, 0, wx.RIGHT, 5)
        outer.Add(top, 0, wx.ALL, 10)
        self.mode = wx.StaticText(panel, label='KiCad 10: saved-file mode · Open a schematic to bind component values.')
        outer.Add(self.mode, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        split = wx.SplitterWindow(panel)
        left = wx.ScrolledWindow(split)
        left.SetScrollRate(0, 12)
        form = wx.BoxSizer(wx.VERTICAL)
        self.graph_list = wx.Choice(left)
        self.graph_list.Bind(wx.EVT_CHOICE, self.select)
        form.Add(self.graph_list, 0, wx.EXPAND | wx.BOTTOM, 8)
        self.fields = {}
        def field(key, label, value='', choices=None, multiline=False):
            form.Add(wx.StaticText(left, label=label), 0, wx.TOP, 7)
            control = (wx.Choice(left, choices=choices) if choices else
                       wx.TextCtrl(left, value=str(value), style=wx.TE_MULTILINE if multiline else 0,
                                   size=(-1, 78) if multiline else wx.DefaultSize))
            if choices:
                control.SetStringSelection(str(value))
            self.fields[key] = control
            control.Bind(wx.EVT_CHOICE if choices else wx.EVT_TEXT, self.invalidate)
            form.Add(control, 0, wx.EXPAND | wx.TOP, 3)
        field('title', 'Title')
        field('family', 'Plot family', 'Engineering', sorted({p['family'] for p in PLOTS.values()}))
        field('kind', 'Plot style', 'line', sorted(KINDS))
        self.fields['family'].Bind(wx.EVT_CHOICE, self.change_family)
        self.fields['kind'].Bind(wx.EVT_CHOICE, self.change_kind)
        self.kind_description = wx.StaticText(left, label='')
        form.Add(self.kind_description, 0, wx.EXPAND | wx.TOP, 5)
        field('start', 'Sweep start (SI)', 1)
        field('stop', 'Sweep stop (SI)', 1000000)
        field('points', 'Samples (2–10000)', 400)
        field('scale', 'Sweep spacing', 'log', ['linear', 'log'])
        field('xlabel', 'X axis label', 'Frequency (Hz)')
        field('ylabel', 'Y axis label', 'Response')
        field('width', 'Symbol width (30–250 mm)', 100)
        field('height', 'Symbol height (25–180 mm)', 60)
        field('variables', 'Variables: name = equation (SI units)', multiline=True)
        field('traces', 'Traces: legend = equation; use R1, C1, x / f / t', multiline=True)
        self.watch = wx.CheckBox(left, label='Recalculate when component values change')
        self.watch.SetValue(True)
        form.Add(self.watch, 0, wx.TOP, 10)
        self.auto_apply = wx.CheckBox(left, label='Refresh inserted live graphs automatically')
        self.auto_apply.Enable(live is not None)
        form.Add(self.auto_apply, 0, wx.TOP, 5)
        for label, callback in [('Recalculate / run', self.calculate), ('Insert / update live graph', self.apply),
                                ('Plot settings / trace channels…', self.plot_setup), ('Example for this style', self.load_example),
                                ('Use current 3D view', self.capture_view),
                                ('Simulation setup…', self.simulation_setup), ('Export symbol library…', self.export_library), ('Export PNG…', self.export_png)]:
            button = wx.Button(left, label=label)
            button.Bind(wx.EVT_BUTTON, callback)
            if label == 'Insert / update live graph':
                button.Enable(live is not None)
            form.Add(button, 0, wx.EXPAND | wx.TOP, 7)
        self.values = wx.StaticText(left, label='')
        form.Add(self.values, 0, wx.EXPAND | wx.TOP, 10)
        left.SetSizer(form)
        right = wx.Panel(split)
        chart_layout = wx.BoxSizer(wx.VERTICAL)
        self.figure = Figure(figsize=(8, 5), dpi=100)
        self.canvas = FigureCanvasWxAgg(right, -1, self.figure)
        chart_layout.Add(self.canvas, 1, wx.EXPAND)
        chart_layout.Add(NavigationToolbar2WxAgg(self.canvas), 0, wx.EXPAND)
        right.SetSizer(chart_layout)
        split.SplitVertically(left, right, 350)
        split.SetMinimumPaneSize(280)
        outer.Add(split, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        panel.SetSizer(outer)
        self.CreateStatusBar()
        self.Bind(wx.EVT_CLOSE, self.close)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.tick, self.timer)
        self.timer.Start(800)
        self.fill(self.graph)
        if source:
            resolved = self._resolve_schematic_source(source)
            if resolved:
                self.load(resolved)
        elif live is None:
            auto_source = self._discover_project_schematic()
            if auto_source:
                try:
                    self.load(auto_source)
                except Exception as exc:
                    self.SetStatusText(f'Could not auto-load {auto_source.name}: {exc}')

    @staticmethod
    def _resolve_schematic_source(source):
        path = Path(source)
        if path.suffix.lower() in ('.kicad_pcb', '.kicad_pro'):
            candidate = path.with_suffix('.kicad_sch')
            if candidate.is_file():
                return candidate
        return path

    @staticmethod
    def _discover_project_schematic():
        if not os.environ.get('KICAD_API_SOCKET', '').strip():
            return None
        try:
            from wayricad_runtime.context import connect, saved_board
            client = connect(editor='pcb', timeout_ms=1500)
            try:
                board_path = saved_board(client)
            finally:
                connection = getattr(getattr(client, '_client', None), '_conn', None)
                if connection is not None:
                    connection.close()
        except Exception:
            return None
        candidate = board_path.with_suffix('.kicad_sch')
        if candidate.is_file():
            return candidate
        projects = list(board_path.parent.glob('*.kicad_pro'))
        if len(projects) == 1:
            pro_sch = projects[0].with_suffix('.kicad_sch')
            if pro_sch.is_file():
                return pro_sch
        schematics = list(board_path.parent.glob('*.kicad_sch'))
        if len(schematics) == 1 and schematics[0].is_file():
            return schematics[0]
        return None

    def guarded(self, operation):
        try:
            return operation()
        except Exception as exc:
            self.invalidate()
            self.SetStatusText(str(exc))
            wx.MessageBox(str(exc), 'Graph Studio', wx.OK | wx.ICON_ERROR, self)

    def invalidate(self, event=None):
        self.generation += 1
        self.result = None
        self.last_signature = None
        self.figure.clear()
        self.canvas.draw_idle()
        self.SetStatusText('Inputs changed — recalculate to refresh the preview.')
        if event:
            event.Skip()

    def fill(self, graph):
        self.graph = deepcopy(graph)
        info = PLOTS[graph['kind']]
        self.set_family(info['family'], graph['kind'])
        self.kind_description.SetLabel(info['description'])
        self.kind_description.Wrap(315)
        for name in ('title', 'kind', 'xlabel', 'ylabel'):
            value = graph.get(name, '')
            control = self.fields[name]
            if isinstance(control, wx.Choice):
                control.SetStringSelection(value)
            else:
                control.ChangeValue(value)
        for name in ('start', 'stop', 'points'):
            self.fields[name].ChangeValue(str(graph['x'][name]))
        self.fields['scale'].SetStringSelection(graph['x'].get('scale', 'linear'))
        self.fields['width'].ChangeValue(str(graph.get('width', 100)))
        self.fields['height'].ChangeValue(str(graph.get('height', 60)))
        self.fields['variables'].ChangeValue('\n'.join(f'{k} = {v}' for k, v in graph.get('variables', {}).items()))
        self.fields['traces'].ChangeValue('\n'.join(f"{t.get('label', 'trace')} = {t['expression']}" for t in graph['traces']))
        self.invalidate()

    def spec(self):
        graph = deepcopy(self.graph)
        for name in ('title', 'xlabel', 'ylabel'):
            graph[name] = self.fields[name].GetValue()
        graph['kind'] = self.fields['kind'].GetStringSelection()
        graph['x'] = {name: parse_value(self.fields[name].GetValue()) for name in ('start', 'stop')}
        graph['x'].update(points=int(self.fields['points'].GetValue()), scale=self.fields['scale'].GetStringSelection())
        graph['variables'] = assignments(self.fields['variables'].GetValue())
        parsed = assignments(self.fields['traces'].GetValue())
        previous = {t.get('label', 'trace'): t for t in graph.get('traces', [])}
        old = graph.get('traces', [])
        graph['traces'] = [dict(previous.get(k, old[i] if len(old) == len(parsed) else {}), label=k, expression=v)
                           for i, (k, v) in enumerate(parsed.items())]
        graph.update({name: float(self.fields[name].GetValue()) for name in ('width', 'height')})
        return graph

    def set_family(self, family, kind=None):
        self.fields['family'].SetStringSelection(family)
        choices = sorted(k for k, info in PLOTS.items() if info['family'] == family)
        self.fields['kind'].Set(choices)
        self.fields['kind'].SetStringSelection(kind if kind in choices else choices[0])

    def change_family(self, event=None):
        self.set_family(self.fields['family'].GetStringSelection())
        self.change_kind()

    def change_kind(self, event=None):
        def operation():
            graph = self.spec()
            info = PLOTS[graph['kind']]
            old_options = graph.get('options', {})
            graph['options'] = {key: old_options.get(key, value) for key, value in info.get('options', {}).items()}
            if graph['kind'] in GRID_KINDS:
                graph['x']['points'] = min(40, graph['x']['points'])
            for trace in graph['traces']:
                main = trace['expression']
                defaults = {'x_expression': 'x', 'z_expression': '0', 'v_expression': '0',
                            'lower_expression': '(' + main + ')-0.1', 'upper_expression': '(' + main + ')+0.1',
                            'error_expression': '0.1'}
                for channel in info.get('trace_fields', []):
                    trace.setdefault(channel, defaults.get(channel, main))
            self.fill(graph)
        self.guarded(operation)

    def load_example(self, event=None):
        def operation():
            graph = self.spec()
            replacement = example(graph['kind'])
            replacement.update({key: graph[key] for key in ('id', 'image_uuid', 'width', 'height', 'anchor') if key in graph})
            self.fill(replacement)
        self.guarded(operation)

    def plot_setup(self, event=None):
        from .plot_settings import setup
        def operation():
            result = setup(self, self.spec())
            if result is not None:
                self.fill(result)
        self.guarded(operation)

    def capture_view(self, event=None):
        def operation():
            if not self.figure.axes or self.figure.axes[0].name != '3d' or self.result is None:
                raise ValueError('Recalculate a 3D plot and rotate its preview first.')
            axis = self.figure.axes[0]
            elevation = float(axis.elev)
            if not -90 <= elevation <= 90:
                raise ValueError('Use Plot settings to select an elevation between -90 and 90 degrees.')
            graph = self.spec()
            graph.setdefault('options', {}).update(elevation=elevation, azimuth=(float(axis.azim)+180) % 360 - 180)
            self.fill(graph)
            self.submit()
        self.guarded(operation)

    def remember(self):
        graph = self.spec()
        if self.workspace:
            graph = self.workspace.put(graph)
        self.graph = graph
        return graph

    def list_graphs(self):
        self.graph_list.Set([g.get('title', 'Graph') for g in self.workspace.graphs] if self.workspace else [])
        if self.workspace and self.graph.get('id'):
            for i, g in enumerate(self.workspace.graphs):
                if g['id'] == self.graph['id']:
                    self.graph_list.SetSelection(i)

    def load(self, source):
        self.workspace = Workspace(source)
        if self.live:
            self.workspace.variables = self.live.values()
            self.workspace.graphs = self.live.specs()
            self.native_specs = deepcopy(self.workspace.graphs)
            self.workspace.simulator = self.live.simulate
        self.fill(self.workspace.graphs[0] if self.workspace.graphs else example())
        self.list_graphs()
        self.mode.SetLabel(('KiCad 11 live equations · SPICE requires saved-file action' if self.live else 'Saved schematic · Save in KiCad to trigger recalculation') + ' · ' + self.workspace.source.name)
        self.values.SetLabel('Part variables: ' + ', '.join(sorted(self.workspace.variables)) +
                            ('\nNonnumeric values skipped: ' + ', '.join(self.workspace.skipped) if self.workspace.skipped else ''))

    def open_file(self, event):
        if self.live:
            wx.MessageBox('Close and relaunch Graph Studio from the desired schematic editor to change the live document.', parent=self)
            return
        with wx.FileDialog(self, 'Open saved schematic', wildcard='KiCad schematic|*.kicad_sch', style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.guarded(lambda: self.load(dialog.GetPath()))

    def new(self, event):
        if self.guarded(self.remember) is None:
            return
        self.fill(example())
        self.list_graphs()

    def duplicate(self, event):
        def operation():
            graph = self.remember()
            graph = deepcopy(graph)
            graph.pop('id', None)
            graph.pop('image_uuid', None)
            graph['title'] += ' copy'
            self.fill(graph)
        self.guarded(operation)

    def select(self, event):
        index = self.graph_list.GetSelection()
        selected = self.workspace.graphs[index]['id']
        def operation():
            self.remember()
            self.fill(next(g for g in self.workspace.graphs if g['id'] == selected))
            self.list_graphs()
        self.guarded(operation)

    def remove(self, event):
        def operation():
            if self.graph.get('id') and self.workspace:
                if self.live:
                    self.live.remove(self.graph['id'])
                self.workspace.delete(self.graph['id'])
            self.fill(self.workspace.graphs[0] if self.workspace and self.workspace.graphs else example())
            self.list_graphs()
        self.guarded(operation)

    def calculate(self, event=None):
        self.guarded(self.submit)

    def submit(self):
        if self.pending:
            return
        graph = self.remember()
        if not self.workspace:
            from .engine import evaluate_plot
            operation = lambda: evaluate_plot(graph, {})
            variables = {}
        else:
            if not self.live:
                self.workspace.refresh_values()
            variables = self.live.values() if self.live else dict(self.workspace.variables)
            batch = self.live.specs() if self.live and self.auto_apply.GetValue() else []
            def operation():
                result = self.workspace.evaluate(graph, variables)
                refresh = []
                for inserted in batch:
                    updated = graph if inserted['id'] == graph.get('id') else inserted
                    evaluated = result if updated is graph else self.workspace.evaluate(updated, variables)
                    refresh.append((updated, evaluated))
                if refresh:
                    result['_refresh'] = refresh
                return result
        signature = json.dumps([graph, variables], sort_keys=True)
        self.pending = (self.pool.submit(operation), self.generation, deepcopy(graph), signature)
        self.SetStatusText('Running simulation…' if graph.get('simulation') else 'Recalculating…')

    def tick(self, event):
        if self.pending:
            future, generation, graph, signature = self.pending
            if not future.done():
                return
            self.pending = None
            if generation != self.generation:
                return
            try:
                result = future.result()
                refresh = result.pop('_refresh', [])
                if self.workspace:
                    if not self.live:
                        self.workspace.refresh_values()
                        authoritative = next((g for g in self.workspace.graphs if g.get('id') == graph.get('id')), None)
                        if authoritative is not None and authoritative != graph:
                            self.fill(authoritative)
                            return
                    variables = self.live.values() if self.live else self.workspace.variables
                    if self.live and self.live.specs() != self.native_specs:
                        self.invalidate()
                        return
                    if json.dumps([graph, variables], sort_keys=True) != signature:
                        self.invalidate()
                        return
                self.result = result
                self.last_signature = signature
                draw(result, self.figure)
                self.canvas.draw_idle()
                self.list_graphs()
                self.SetStatusText('Current · ' + ('saved-circuit SPICE simulation' if graph.get('simulation') else 'equation evaluation'))
                if self.auto_apply.GetValue() and self.live:
                    for updated, evaluated in refresh:
                        expected = next((g for g in self.native_specs if g['id'] == updated['id']), None)
                        self.live.upsert(updated, symbol_graphics(evaluated, updated.get('width', 100), updated.get('height', 60)), expected_values=variables, expected_spec=expected)
                    self.native_specs = deepcopy(self.live.specs())
            except Exception as exc:
                self.invalidate()
                self.watch.SetValue(False)
                self.auto_apply.SetValue(False)
                self.SetStatusText('Refresh stopped: ' + str(exc))
            return
        if self.watch.GetValue() and self.workspace:
            try:
                if self.live:
                    specs = self.live.specs()
                    changed = specs != self.native_specs
                    if changed:
                        self.native_specs = deepcopy(specs)
                        selected = self.graph.get('id')
                        self.workspace.graphs = deepcopy(specs)
                        self.fill(next((g for g in specs if g['id'] == selected), specs[0] if specs else example()))
                        self.list_graphs()
                else:
                    changed = self.workspace.refresh_values()
                    if changed and self.graph.get('id'):
                        updated = next((g for g in self.workspace.graphs if g['id'] == self.graph['id']), None)
                        if updated is not None and updated != self.graph:
                            self.fill(updated)
                values = self.live.values() if self.live else self.workspace.variables
                signature = json.dumps([self.spec(), values], sort_keys=True)
                if changed or signature != self.last_signature:
                    self.submit()
            except Exception as exc:
                self.invalidate()
                self.watch.SetValue(False)
                self.SetStatusText('Refresh stopped: ' + str(exc))

    def apply(self, event):
        def operation():
            self.verify_preview()
            graph = self.remember()
            variables = self.live.values()
            if self.live.specs() != self.native_specs:
                raise ValueError('Graph fields changed in KiCad. Refresh the preview before inserting.')
            if json.dumps([graph, variables], sort_keys=True) != self.last_signature:
                raise ValueError('Part values or graph fields changed since preview. Recalculate before inserting.')
            expected = next((g for g in self.native_specs if g['id'] == graph.get('id')), None)
            self.live.upsert(graph, symbol_graphics(self.result, graph.get('width', 100), graph.get('height', 60)), expected_values=variables, expected_spec=expected)
            self.native_specs = deepcopy(self.live.specs())
            self.auto_apply.SetValue(True)
            self.SetStatusText('Inserted / updated in KiCad. Native Undo is available; save the schematic to persist.')
        self.guarded(operation)

    def verify_preview(self):
        if self.result is None:
            raise ValueError('Recalculate before exporting or inserting the plot.')
        if self.workspace:
            if not self.live:
                self.workspace.refresh_values()
                current = next((g for g in self.workspace.graphs if g.get('id') == self.graph.get('id')), None)
                if current is not None and current != self.graph:
                    raise ValueError('Graph fields changed since preview. Recalculate before exporting.')
            elif self.live.specs() != self.native_specs:
                raise ValueError('Graph fields changed since preview. Recalculate before exporting.')
            values = self.live.values() if self.live else self.workspace.variables
        else:
            values = {}
        if json.dumps([self.spec(), values], sort_keys=True) != self.last_signature:
            raise ValueError('Part values or graph fields changed since preview. Recalculate before exporting.')

    def export(self, event):
        def operation():
            if not self.workspace:
                raise ValueError('Open a saved schematic first.')
            if self.live:
                raise ValueError('Save live graphs with KiCad Save. For a separate candidate, open the desired saved sheet in the saved-file action.')
            self.remember()
            with wx.FileDialog(self, 'Save separate schematic candidate', wildcard='KiCad schematic|*.kicad_sch', style=wx.FD_SAVE) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    self.workspace.candidate(dialog.GetPath())
                    self.SetStatusText('Candidate saved. Review it in KiCad; the source schematic is unchanged.')
        self.guarded(operation)

    def export_png(self, event):
        def operation():
            self.verify_preview()
            with wx.FileDialog(self, 'Export plot', wildcard='PNG image|*.png', style=wx.FD_SAVE) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    with Path(dialog.GetPath()).open('xb') as output:
                        output.write(png(self.result))
        self.guarded(operation)

    def export_library(self, event):
        def operation():
            self.verify_preview()
            from .schematic import export_library
            graph = self.spec()
            with wx.FileDialog(self, 'Export native graph symbol library', wildcard='KiCad symbol library|*.kicad_sym', style=wx.FD_SAVE) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    export_library(graph, symbol_graphics(self.result, graph.get('width', 100), graph.get('height', 60)), dialog.GetPath())
                    self.SetStatusText('Library saved. Add it to the project symbol library table, then use KiCad Add Symbol.')
        self.guarded(operation)

    def simulation_setup(self, event):
        from .simulation_ui import setup
        def operation():
            if not self.workspace:
                raise ValueError('Open a saved schematic first.')
            graph = self.remember()
            result = setup(self, graph, self.workspace.executables)
            if result is not None:
                self.fill(result)
        self.guarded(operation)

    def help(self, event):
        import webbrowser
        webbrowser.open((Path(__file__).parent / 'help.html').as_uri())

    def close(self, event):
        self.timer.Stop()
        self.closing = True
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.Destroy()


def main(source=None, live=None):
    app = wx.GetApp() or wx.App(False)
    frame = Frame(source, live)
    frame.Show()
    app.MainLoop()
    return 0

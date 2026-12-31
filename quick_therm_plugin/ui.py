"""Native QuickTherm workspace with scoped inputs, board views and evidence."""

from __future__ import annotations

import json
import hashlib
import math
from pathlib import Path
import re
import threading

import wx
from matplotlib.figure import Figure

from .plot_canvas import FigureCanvasWxAgg, NavigationToolbar2WxAgg

try:
    from wayricad_runtime.ui_chrome import icon_button, make_preset_bar
except Exception:
    icon_button = None
    make_preset_bar = None


def _make_button(parent, label, handler=None, *, art_name='run', tooltip='', primary=False):
    """Create an icon button when ui_chrome is available, falling back to wx.Button."""
    if icon_button is not None:
        try:
            return icon_button(parent, label, art_name=art_name, tooltip=tooltip,
                               handler=handler, primary=primary)
        except Exception:
            pass
    button = wx.Button(parent, label=label)
    if tooltip:
        button.SetToolTip(tooltip)
    if handler is not None:
        button.Bind(wx.EVT_BUTTON, handler)
    return button


def _natural_ref_key(ref):
    """Order U* ICs/regulators first, then Q*, numerically by reference index."""
    match = re.match(r'^([A-Za-z_]+)(\d+)(.*)$', str(ref))
    tier = 0 if str(ref)[:1].upper() == 'U' else 1
    if match:
        return (tier, match.group(1).upper(), int(match.group(2)), match.group(3))
    return (tier, str(ref).upper(), 0, '')


def _footprint_power_map(board_path, power_field):
    """Read non-zero mapped power_w values from saved footprint properties without pcbnew."""
    if not power_field or not board_path:
        return {}
    path = Path(board_path)
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return {}
    if '(kicad_pcb' not in text[:256]:
        return {}
    from wayricad_runtime.schematic_sexpr import parse
    from .quick_therm import parse_field_quantity

    powers = {}
    depth = 0
    i = 0
    n = len(text)
    fp_start = None
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == '\\':
                    i += 1
                i += 1
            i += 1
            continue
        if c in '#;' and depth == 0:
            j = text.find('\n', i)
            i = n if j < 0 else j + 1
            continue
        if c == '(':
            if depth == 1 and (text.startswith('(footprint', i) or text.startswith('(module', i)):
                fp_start = i
            depth += 1
        elif c == ')':
            depth -= 1
            if depth == 1 and fp_start is not None:
                chunk = text[fp_start:i + 1]
                fp_start = None
                try:
                    node = parse(chunk)
                    ref = ''
                    raw_power = None
                    for prop in node.nodes('property'):
                        key = prop.val(1)
                        if key == 'Reference':
                            ref = prop.val(2)
                        elif key == power_field:
                            raw_power = prop.val(2)
                    if not ref:
                        for fp_text in node.nodes('fp_text'):
                            if fp_text.val(1) == 'reference':
                                ref = fp_text.val(2)
                                break
                    if ref and raw_power is not None and str(raw_power).strip():
                        val = parse_field_quantity(raw_power, 'power_w')
                        if val > 0:
                            powers[ref] = val
                except Exception:
                    pass
        i += 1
    return powers


def _ranked_findings(bundle):
    """Keep unknown temperatures out of the hottest-known ranking."""
    result = bundle.get('quick_therm', {})
    missing = sorted(result.get('coverage', {}).get('excluded', []), key=lambda row: row['reference'])
    hottest = sorted((row for row in result.get('components', []) if row.get('junction_c') is not None),
                     key=lambda row: (-row['junction_c'], row['reference']))
    return missing, hottest


def _component_evidence(bundle, item, row):
    """Build readable selection evidence without inventing missing inputs."""
    result = bundle['quick_therm']
    network = bundle.get('thermal_network') or {}
    model = next((entry for entry in network.get('components', []) if entry['reference'] == item['reference']), {})
    fmt = lambda value, unit: 'unknown' if value is None else f'{value:.5g} {unit}'
    lines = [item['reference'] + ' · ' + item.get('side', 'unknown') + ' side',
             'Footprint UUID: ' + item['id'],
             'Position mm: ' + str(item.get('position_mm') or 'unknown'),
             'Saved footprint bounds mm: ' + str(item.get('bbox_mm') or 'unknown'), '',
             'INPUTS · '+result.get('input_source', 'saved board fields')]
    lines.extend(f'{key} ← {value}' for key, value in result.get('field_map', {}).items())
    if row:
        lines.extend(['', 'COMPONENT INPUTS / JUNCTION ESTIMATE' if bundle.get('calculix_manifest') else 'LUMPED COMPONENT SCREEN',
                      'Power: ' + fmt(row.get('power_w'), 'W'),
                      'Total path resistance: ' + fmt(row.get('resistance_k_per_w'), 'K/W'),
                      'Junction estimate: ' + fmt(row.get('junction_c'), '°C'),
                      'Rise above ambient: ' + fmt(row.get('rise_above_ambient_k'), 'K')])
        if row.get('heat_path') == 'heatsink':
            lines.append('Heat path: junction → case → contact → virtual sink → environment')
            lines.extend(f'{key}: {value}' for key, value in row.get('heatsink', {}).items())
        elif bundle.get('calculix_manifest'):
            lines.append('Heat path: solved board site + explicit RθJB; unknown without that package path')
        else:
            lines.append('Heat path: junction → ambient via supplied RθJA' if result.get('environment') == 'air'
                         else 'Heat path: junction → shared board → environment')
    else:
        lines.extend(['', 'INPUTS TO RESOLVE · temperature unknown', *item.get('issues', ['Excluded from solve'])])
    lines.extend(['', 'BOUNDARY CONDITIONS',
                  f"Environment: {result.get('environment', 'unknown')}",
                  'Ambient: ' + fmt(result.get('ambient_c'), '°C')])
    if result.get('vacuum_board_to_environment_k_per_w') is not None:
        lines.append('Board → environment: ' + fmt(result['vacuum_board_to_environment_k_per_w'], 'K/W'))
    if network:
        lines.extend(['', 'APPROXIMATE BOARD / LAYER SOLUTION',
                      'Board site: ' + fmt(model.get('board_site_c'), '°C'),
                      'Model junction: ' + fmt(model.get('junction_c'), '°C'),
                      'Virtual sink: ' + fmt(model.get('sink_c'), '°C'),
                      'A missing model junction requires an explicit component heat path.'])
        if model.get('source_distribution'):
            lines.append('Heat injection: '+model['source_distribution'])
        field=bundle.get('request',{}).get('thermal_network_component_field')
        if field:lines.append('Model RθJB saved field: '+field)
        lines.extend(f'{key}: {value}' for key, value in network.get('settings', {}).items())
        for mount in network.get('mounts', []):
            lines.append(f"Fixture {mount['id']}: {fmt(mount.get('temperature_c'), '°C')} · flux {fmt(mount.get('heat_flux_w'), 'W')}")
    lines.extend(['', 'MODEL ASSUMPTIONS', *result.get('assumptions', []), *network.get('assumptions', []),
                  'Junction contours interpolate component estimates; they are not board surface temperatures.'])
    return '\n'.join(lines)


def _parse_sink_areas(text, references):
    """Map one or more virtual sinks to explicit exposed areas in mm²."""
    references = set(references)
    if not references:
        return {}
    text = str(text).strip()
    if len(references) == 1 and "=" not in text:
        area = float(text)
        if not math.isfinite(area) or area <= 0:
            raise ValueError("Sink exposed area must be positive.")
        return {next(iter(references)): area}
    areas = {}
    for item in text.replace(";", ",").split(","):
        if not item.strip():
            continue
        if "=" not in item:
            raise ValueError("Use REF=area pairs, e.g. U1=1200, U2=800.")
        ref, value = (part.strip() for part in item.split("=", 1))
        if ref in areas or ref not in references:
            raise ValueError("Unknown or duplicate heatsink reference: " + ref)
        area = float(value)
        if not math.isfinite(area) or area <= 0:
            raise ValueError(ref + ": exposed area must be positive.")
        areas[ref] = area
    if set(areas) != references:
        raise ValueError("Enter exposed area for each sink: " + ", ".join(sorted(references - set(areas))))
    return areas


class QuickThermFrame(wx.Frame):
    def __init__(self, parent, board_path):
        super().__init__(parent, title="WayriCAD QuickTherm", size=(1380, 900))
        icons = wx.IconBundle()
        for size in (24, 48, 96):
            path = Path(__file__).with_name("resources") / f"icon-{size}.png"
            if path.is_file():
                icons.AddIcon(wx.Icon(str(path), wx.BITMAP_TYPE_PNG))
        if icons.GetIcon(wx.Size(48, 48)).IsOk():
            self.SetIcons(icons)
        self.SetMinSize((1120, 720))
        self.board_path = str(Path(board_path).resolve())
        self._archived_result = False
        self.thermal_bundle = {}
        self.last_transient_result = None
        self.inventory = {}
        self.virtual_heatsinks = {}
        self.manual_values = {}
        self._solver_config = wx.Config('WayriCAD QuickTherm')
        self._thermal_generation = 0
        self._thermal_run_generation = None
        self._thermal_export_path = None
        self._thermal_source_stat = None
        self._thermal_trace_selected = None
        self._thermal_trace_net = None
        self._thermal_default_view = True
        self._busy = False
        self._closed = False
        self._cancel = threading.Event()
        self.main_panel = wx.Panel(self)
        root = wx.BoxSizer(wx.VERTICAL)
        title = wx.BoxSizer(wx.HORIZONTAL)
        heading = wx.StaticText(self.main_panel, label="QuickTherm · Saved-board thermal screening")
        font = heading.GetFont()
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        heading.SetFont(font)
        title.Add(heading, 1, wx.ALIGN_CENTER_VERTICAL)
        filename = wx.StaticText(self.main_panel, label=Path(self.board_path).name)
        filename.SetToolTip(self.board_path)
        title.Add(filename, 0, wx.ALIGN_CENTER_VERTICAL)
        root.Add(title, 0, wx.EXPAND | wx.ALL, 12)
        self.book = wx.Notebook(self.main_panel)
        self._build_thermal_page()
        root.Add(self.book, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        self.status = wx.StaticText(self.main_panel, label="Reading saved PCB…")
        root.Add(self.status, 0, wx.EXPAND | wx.ALL, 12)
        footer = wx.BoxSizer(wx.HORIZONTAL)
        self.reload = _make_button(self.main_panel, "Reload saved PCB", lambda event: self._inspect(), art_name='refresh')
        footer.Add(self.reload, 0, wx.RIGHT, 8)
        self.help_button = wx.Button(self.main_panel, wx.ID_HELP, label="Help")
        self.help_button.Bind(wx.EVT_BUTTON, self.on_help)
        footer.Add(self.help_button, 0, wx.RIGHT, 8)
        self.cancel = wx.Button(self.main_panel, label="Cancel")
        self.cancel.Bind(wx.EVT_BUTTON, self.on_cancel)
        footer.Add(self.cancel, 0, wx.RIGHT, 8)
        footer.AddStretchSpacer()
        self.close_button = wx.Button(self.main_panel, wx.ID_CLOSE, label="Close")
        self.close_button.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        footer.Add(self.close_button, 0)
        root.Add(footer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.main_panel.SetSizer(root)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self._thermal_source_timer=wx.Timer(self)
        self.Bind(wx.EVT_TIMER,self._thermal_check_source,self._thermal_source_timer)
        self._thermal_source_timer.Start(2000)
        self._buttons()
        self.Centre()
        wx.CallAfter(self._thermal_workspace_layout)
        wx.CallAfter(self._inspect)

    def _thermal_workspace_layout(self):
        if self._closed:return
        self.therm_splitter.SetSashPosition(385)
        self.therm_result_splitter.SetSashPosition(round(self.therm_result_splitter.GetClientSize().height*.62))
        self.therm_detail_splitter.SetSashPosition(round(self.therm_detail_splitter.GetClientSize().width*.6))

    def _buttons(self):
        self.reload.Enable(not self._busy)
        self.therm_run.Enable(not self._busy and not self._archived_result)
        self.therm_transient.Enable(not self._busy and not self._archived_result)
        self.therm_whole_board.Enable(not self._busy and not self._archived_result)
        self.therm_save_result.Enable(not self._busy and bool(self.thermal_bundle.get("quick_therm")))
        self.therm_open_result.Enable(not self._busy)
        self.therm_export.Enable(not self._busy and bool(self.thermal_bundle.get("quick_therm")))
        if hasattr(self, 'therm_webview_3d'):
            self.therm_webview_3d.Enable(not self._busy and bool(self.board_path))
        self.therm_sink_button.Enable(not self._busy)
        self.therm_manual_button.Enable(not self._busy and self.therm_input_mode.GetSelection()==0)
        self.therm_input_mode.Enable(not self._busy)
        self.therm_sync.Enable(not self._busy and bool(self.thermal_bundle) and not self._archived_result)
        self.cancel.Enable(self._busy)
        if not self._busy:
            self._therm_controls()

    def _task(self, operation, finished, message="Working…"):
        if self._busy or self._closed:
            return
        self._busy = True
        self._cancel.clear()
        self.status.SetLabel(message)
        self._buttons()

        def worker():
            try:
                answer, error = operation(), None
            except Exception as exc:
                answer, error = None, exc
            wx.CallAfter(self._finish, finished, answer, error)

        threading.Thread(target=worker, name="WayriCAD QuickTherm job", daemon=True).start()

    def _finish(self, finished, answer, error):
        if self._closed:
            return
        self._busy = False
        if error:
            message = "Cancelled." if self._cancel.is_set() else str(error)
            self.status.SetLabel(message)
            self.therm_status.SetLabel(message)
        else:
            try:
                finished(answer)
                self.status.SetLabel("Ready.")
            except Exception as exc:
                self.status.SetLabel(str(exc))
                self.therm_status.SetLabel(str(exc))
        self._buttons()

    def _job(self, request, finished, message):
        from .service import run_job

        self._task(lambda: run_job(request, cancelled=self._cancel.is_set), finished, message)

    def _inspect(self):
        self._archived_result=False
        same_board = getattr(self, '_inventory_board_path', None) == self.board_path
        controls = {'power_w': self.therm_power, 'theta_ja_air_k_per_w': self.therm_ja,
                    'theta_jb_k_per_w': self.therm_jb, 'theta_jc_k_per_w': self.therm_jc}
        previous = {key: control.GetValue() for key, control in controls.items()} if same_board else {}
        previous_model = self.therm_model_jb.GetValue() if same_board else ''
        selected = {self.therm_refs.GetString(i) for i in range(self.therm_refs.GetCount())
                    if self.therm_refs.IsChecked(i)} if same_board else set()
        self.inventory={}
        self._invalidate_thermal()

        def loaded(inventory):
            self.inventory = inventory
            self._inventory_board_path = self.board_path
            fields = ["", *inventory.get("field_names", [])]
            from .quick_therm import restored_field_mapping
            mapping = restored_field_mapping(fields[1:], previous)
            for key, choice in controls.items():
                choice.Set(fields)
                choice.SetValue(mapping[key])
            self.therm_model_jb.Set(fields)
            self.therm_model_jb.SetValue(previous_model if previous_model in fields else mapping['theta_jb_k_per_w'])
            refs = inventory.get("component_references", [])
            self.therm_refs.Set(refs)
            auto_note = None
            if same_board:
                checked_refs = {ref for ref in refs if ref in selected}
            else:
                powered_refs = self._nonzero_power_refs(inventory, mapping.get("power_w", ""))
                checked_refs = {ref for ref in refs if ref in powered_refs}
                if checked_refs:
                    auto_note = (
                        f"{len(refs)} components · auto-selected {len(checked_refs)} "
                        f"part(s) with mapped power > 0 ({mapping['power_w']}). Click Run QuickTherm or adjust scope."
                    )
                else:
                    ic_refs = sorted(
                        (ref for ref in refs if ref[:1].upper() in ("U", "Q")),
                        key=_natural_ref_key,
                    )[:3]
                    if ic_refs:
                        checked_refs = set(ic_refs)
                        auto_note = (
                            f"{len(refs)} components · no non-zero mapped power found yet; "
                            f"auto-selected {', '.join(ic_refs)}. Map power/Rθ fields or use Manual values, then click Run QuickTherm."
                        )
                    elif len(refs) == 1:
                        checked_refs = set(refs)
            for i, ref in enumerate(refs):
                self.therm_refs.Check(i, ref in checked_refs)
            self._therm_mount_candidates = inventory.get("mounting_holes", [])
            self.therm_mounts.Set([
                f"{row['reference']}.{row['pad_number'] or '?'} · {row['net'] or 'no net'} · "
                f"{'PTH' if row['plated'] else 'NPTH'} · Ø{row['drill_mm']:.3g} mm"
                for row in self._therm_mount_candidates
            ])
            self.virtual_heatsinks = {
                ref: sink for ref, sink in self.virtual_heatsinks.items() if ref in refs
            }
            self.manual_values = {ref: values for ref, values in self.manual_values.items()
                                  if same_board and ref in refs}
            self.therm_status.SetLabel(auto_note or f"{len(refs)} components. Review saved field mappings or choose manual values; select dissipating parts.")
            self.therm_revision.SetLabel('Saved source ' + inventory.get('source_sha256', '')[:12] + ' · no current result · export unavailable')
            self._thermal_update_layers()
            self._thermal_source_current()
            wx.CallAfter(self._draw_thermal_if_open)

        self._job({"action": "inspect", "board_path": self.board_path}, loaded,
                  "Reading saved footprint fields and mounting holes…")

    def _nonzero_power_refs(self, inventory, power_field):
        from .quick_therm import parse_field_quantity
        found = set()
        raw_map = inventory.get("component_powers")
        if isinstance(raw_map, dict):
            for ref, raw in raw_map.items():
                try:
                    if raw is not None and str(raw).strip() and parse_field_quantity(raw, "power_w") > 0:
                        found.add(ref)
                except ValueError:
                    pass
            return found
        raw_rows = inventory.get("components")
        if isinstance(raw_rows, list):
            for row in raw_rows:
                if not isinstance(row, dict):
                    continue
                ref = row.get("reference")
                raw = row.get("power_w", (row.get("values") or {}).get("power_w"))
                if ref and raw is not None:
                    try:
                        if parse_field_quantity(raw, "power_w") > 0:
                            found.add(ref)
                    except ValueError:
                        pass
            return found
        return set(_footprint_power_map(self.board_path, power_field))

    def _draw_thermal_if_open(self):
        if not self._closed and self:
            self._draw_thermal()

    def on_save_result(self,event=None):
        if self._busy or not self.thermal_bundle.get('quick_therm'):return
        with wx.FileDialog(self,'Save complete QuickTherm result',defaultFile='quick-therm-result.json',
                           wildcard='Result JSON (*.json)|*.json',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            path=dialog.GetPath()
        from wayricad_runtime.analysis_results import save_result
        try:
            save_result(path,self.thermal_bundle,'quick_therm')
            self.therm_status.SetLabel('Saved complete numerical result: '+path)
        except (ValueError,OSError) as exc:self.therm_status.SetLabel(str(exc))

    def on_open_result(self,event=None):
        if self._busy:return
        with wx.FileDialog(self,'Open saved QuickTherm result',wildcard='Result JSON (*.json)|*.json',
                           style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            path=dialog.GetPath()
        from wayricad_runtime.analysis_results import load_result
        try:
            bundle=load_result(path,'quick_therm')
            if 'transient' in bundle:
                from wayricad_runtime.transient_study_ui import TransientStudyDialog
                dialog=TransientStudyDialog(self,'thermal',bundle.get('request',{}).get('study',{}),None,
                    (FigureCanvasWxAgg,NavigationToolbar2WxAgg))
                dialog.accept_archived(bundle)
                try:dialog.ShowModal()
                finally:dialog.Destroy()
                return
            self._accept_therm(bundle,archived=True)
            self.therm_status.SetLabel('Opened archived result without rerunning the solver. PCB navigation disabled.')
        except (ValueError,OSError,KeyError,TypeError) as exc:self.therm_status.SetLabel(str(exc))

    def on_export_diagnostic(self, kind="quick_therm"):
        if not self.thermal_bundle.get("quick_therm"):
            return
        if not self._archived_result and not self._thermal_source_current():
            return
        name = Path(self.board_path).stem + "-quick-therm.html"
        with wx.FileDialog(self, "Export QuickTherm evidence",
                           defaultDir=str(Path(self.board_path).parent), defaultFile=name,
                           wildcard="HTML report (*.html)|*.html",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            path = dialog.GetPath()
        from .report import write_report

        bundle = self.thermal_bundle
        def exported(result):
            if self.thermal_bundle is bundle:
                self._thermal_export_path = result['html']
                self.therm_revision.SetLabel('Saved source ' + bundle.get('source_sha256', '')[:12] + (' · archived result · exported HTML + JSON' if self._archived_result else ' · current result · exported HTML + JSON'))
                self.therm_revision.SetToolTip(result['html'])
                self.therm_status.SetLabel('Exported ' + result['html'])
        self._task(lambda: write_report(path, bundle), exported,
                   "Writing local HTML and JSON evidence…")

    def on_help(self, event=None):
        import wx.html

        dialog = wx.Dialog(self, title="QuickTherm · Help", size=(960, 740),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        browser = wx.html.HtmlWindow(dialog)
        browser.LoadPage(str(Path(__file__).with_name("QUICK_THERM_USER_GUIDE.html")))
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(browser, 1, wx.EXPAND | wx.ALL, 10)
        layout.Add(dialog.CreateButtonSizer(wx.CLOSE), 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        dialog.SetSizer(layout)
        dialog.Bind(wx.EVT_BUTTON, lambda evt: dialog.EndModal(wx.ID_CLOSE), id=wx.ID_CLOSE)
        dialog.ShowModal()
        dialog.Destroy()

    def on_cancel(self, event=None):
        self._cancel.set()
        self.status.SetLabel("Cancelling the worker…")

    def on_close(self, event):
        self._cancel.set()
        self._closed = True
        self._thermal_source_timer.Stop()
        self.Destroy()

    def _build_thermal_page(self):
        container=wx.Panel(self.book)
        outer=wx.BoxSizer(wx.VERTICAL)
        self.therm_splitter=wx.SplitterWindow(container,style=wx.SP_LIVE_UPDATE)
        self.therm_splitter.SetMinSize((1,1))
        self.therm_splitter.SetMinimumPaneSize(300)
        page=wx.ScrolledWindow(self.therm_splitter,style=wx.VSCROLL)
        self._therm_input_page=page
        page.SetScrollRate(0,10)
        layout=wx.BoxSizer(wx.VERTICAL)
        setup_title=wx.StaticText(page,label='Study inputs')
        setup_title.SetFont(setup_title.GetFont().Bold())
        layout.Add(setup_title,0,wx.ALL,10)
        note=wx.StaticText(page,label='QuickTherm · map saved power or enter component values. Air and vacuum support lumped estimates. Forced air, potting and sealed require a board model and explicit surface boundaries.')
        note.Wrap(335);layout.Add(note,0,wx.EXPAND|wx.ALL,10)
        form=wx.FlexGridSizer(0,2,7,10)
        form.AddGrowableCol(1,1)
        self.therm_input_mode=wx.Choice(page,choices=['Manual component values','Saved PCB footprint fields'])
        self.therm_input_mode.SetSelection(1)
        self.therm_power=wx.ComboBox(page,style=wx.CB_READONLY)
        self.therm_ja=wx.ComboBox(page,style=wx.CB_READONLY)
        self.therm_jb=wx.ComboBox(page,style=wx.CB_READONLY)
        self.therm_jc=wx.ComboBox(page,style=wx.CB_READONLY)
        self.therm_env=wx.Choice(page,choices=['Air','Vacuum','Forced air','Potting','Sealed']);self.therm_env.SetSelection(0)
        self.therm_ambient=wx.TextCtrl(page,value='20')
        self.therm_board_r=wx.TextCtrl(page,value='');self.therm_board_r.SetHint('Vacuum parts without heatsinks')
        for name,ctrl in [('Component inputs',self.therm_input_mode),('Dissipation field',self.therm_power),('RθJA field',self.therm_ja),('RθJB field',self.therm_jb),
                          ('RθJC field · heatsinks',self.therm_jc),
                          ('Environment',self.therm_env),('Ambient °C',self.therm_ambient),('Board to environment K/W',self.therm_board_r)]:
            form.Add(wx.StaticText(page,label=name),0,wx.ALIGN_CENTER_VERTICAL);form.Add(ctrl,1,wx.EXPAND)
        layout.Add(form,0,wx.EXPAND|wx.ALL,10)
        self.therm_manual_button=wx.Button(page,label='Enter component values…')
        self.therm_manual_button.Bind(wx.EVT_BUTTON,self.on_manual_setup)
        layout.Add(self.therm_manual_button,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
        self.therm_input_mode.Bind(wx.EVT_CHOICE,self._input_mode_changed)
        self.therm_model=wx.CollapsiblePane(page,label='Optional board model / boundaries',
                                           style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        model_pane=self.therm_model.GetPane();model_grid=wx.FlexGridSizer(0,2,6,9)
        model_grid.AddGrowableCol(1,1)
        self.therm_model_enabled=wx.CheckBox(model_pane,label='Include board model')
        self.therm_model_kind=wx.Choice(model_pane,choices=['Thin sheet (screening)','Copper layers + vertical paths',
                                                         'CalculiX 3D conduction (external)'])
        self.therm_model_kind.SetSelection(0)
        self.therm_k=wx.TextCtrl(model_pane,value='0.3');self.therm_k.SetToolTip('Assumed effective in-plane conductivity W/(m·K); check against your stackup.')
        self.therm_dielectric_k=wx.TextCtrl(model_pane,value='')
        self.therm_dielectric_k.SetHint('Measured W/m·K')
        self.therm_copper_k=wx.TextCtrl(model_pane,value='385')
        self.therm_ccx_mesh=wx.TextCtrl(model_pane,value='0.5')
        self.therm_ccx_bottom=wx.TextCtrl(model_pane,value='')
        self.therm_ccx_bottom.SetHint('Explicit lower-face °C')
        self.therm_ccx_executable=wx.TextCtrl(model_pane,value=self._solver_config.Read('calculix_executable',''))
        self.therm_ccx_executable.SetHint('Blank: WAYRICAD_CCX or PATH')
        self.therm_plating=wx.TextCtrl(model_pane,value='')
        self.therm_plating.SetHint('Fabrication value, mm')
        self.therm_blur=wx.Choice(model_pane,choices=['0 · exact cell occupancy','0.5 cell','1 cell'])
        self.therm_blur.SetSelection(0)
        self.therm_model_jb=wx.ComboBox(model_pane,style=wx.CB_READONLY)
        self.therm_emissivity=wx.TextCtrl(model_pane,value='0.9')
        self.therm_air_board=wx.TextCtrl(model_pane,value='0')
        self.therm_air_sink=wx.TextCtrl(model_pane,value='0')
        self.therm_boundary_h=wx.TextCtrl(model_pane,value='')
        self.therm_boundary_temp=wx.TextCtrl(model_pane,value='')
        self.therm_potting_k=wx.TextCtrl(model_pane,value='')
        self.therm_potting_depth=wx.TextCtrl(model_pane,value='')
        self.therm_spatial_transient=wx.CheckBox(model_pane,label='Time-varying layered board solve')
        self.therm_transient_duration=wx.TextCtrl(model_pane,value='')
        self.therm_transient_step=wx.TextCtrl(model_pane,value='')
        self.therm_transient_dielectric_capacity=wx.TextCtrl(model_pane,value='')
        self.therm_transient_copper_capacity=wx.TextCtrl(model_pane,value='')
        self.therm_transient_events=wx.TextCtrl(model_pane,value='')
        self.therm_transient_events.SetHint('Optional JSON power_events; blank retains constant power')
        self.therm_spatial_transient.Bind(wx.EVT_CHECKBOX,self._therm_model_changed)
        self.therm_grid=wx.SpinCtrl(model_pane,min=12,max=80,initial=48,size=(80,-1))
        self.therm_sink_area=wx.TextCtrl(model_pane,value='');self.therm_sink_area.SetHint('One: 1200 · multiple: U1=1200, U2=800')
        model_grid.Add(self.therm_model_enabled,0,wx.ALIGN_CENTER_VERTICAL)
        model_grid.Add(wx.StaticText(model_pane,label='Saved thickness used'),0,wx.ALIGN_CENTER_VERTICAL)
        model_grid.Add(wx.StaticText(model_pane,label='Steady-state approximation; no CFD'),0,wx.ALIGN_CENTER_VERTICAL)
        model_grid.AddSpacer(1)
        for label,control in [('In-plane board k W/m·K',self.therm_k),('Board emissivity 0–1',self.therm_emissivity),
                              ('Model junction-to-board RθJB field',self.therm_model_jb),
                              ('Explicit surface h W/m²·K',self.therm_boundary_h),
                              ('Sealed air / potting outer °C',self.therm_boundary_temp),
                              ('Potting k W/m·K',self.therm_potting_k),
                              ('Potting depth per face mm',self.therm_potting_depth),
                              ('Board airflow m/s',self.therm_air_board),('Sink airflow m/s',self.therm_air_sink),
                              ('Mesh cells · long axis',self.therm_grid),
                              ('Sink exposed area mm² by part',self.therm_sink_area),
                              ('Spatial transient',self.therm_spatial_transient),
                              ('Duration s',self.therm_transient_duration),
                              ('Time step s',self.therm_transient_step),
                              ('Dielectric heat capacity J/m³·K',self.therm_transient_dielectric_capacity),
                              ('Copper heat capacity J/m³·K',self.therm_transient_copper_capacity),
                              ('Power events JSON',self.therm_transient_events),
                              ('Board model',self.therm_model_kind),
                              ('Dielectric k W/m·K (layers / CalculiX)',self.therm_dielectric_k),
                              ('Copper k W/m·K (layers / CalculiX)',self.therm_copper_k),
                              ('Via plating mm (layered)',self.therm_plating),
                              ('Copper simplification (layered)',self.therm_blur),
                              ('Gmsh mesh size mm (CalculiX)',self.therm_ccx_mesh),
                              ('Lower-face temperature °C (CalculiX)',self.therm_ccx_bottom),
                              ('CalculiX ccx executable',self.therm_ccx_executable)]:
            model_grid.Add(wx.StaticText(model_pane,label=label),0,wx.ALIGN_CENTER_VERTICAL)
            model_grid.Add(control,1,wx.EXPAND)
        model_layout=wx.BoxSizer(wx.VERTICAL);model_layout.Add(model_grid,0,wx.EXPAND)
        solver_row=wx.BoxSizer(wx.HORIZONTAL)
        self.therm_ccx_browse=wx.Button(model_pane,label='Locate ccx…')
        self.therm_ccx_check=wx.Button(model_pane,label='Check ccx')
        solver_row.Add(self.therm_ccx_browse,0,wx.RIGHT,6);solver_row.Add(self.therm_ccx_check)
        model_layout.Add(solver_row,0,wx.TOP,6)
        self.therm_ccx_status=wx.StaticText(model_pane,label='CalculiX also needs Gmsh. No vias, drilled holes, mounts, heatsinks, convection or radiation; lower face is isothermal.')
        self.therm_ccx_status.Wrap(330)
        model_layout.Add(self.therm_ccx_status,0,wx.EXPAND|wx.TOP,6)
        self.therm_ccx_browse.Bind(wx.EVT_BUTTON,self.on_calculix_browse)
        self.therm_ccx_check.Bind(wx.EVT_BUTTON,self.on_calculix_check)
        mount_row=wx.BoxSizer(wx.VERTICAL)
        self.therm_mounts=wx.CheckListBox(model_pane,size=(300,80))
        self._therm_mount_candidates=[]
        mount_row.Add(self.therm_mounts,1,wx.EXPAND|wx.RIGHT,8)
        mount_fields=wx.FlexGridSizer(0,2,4,6)
        self.therm_mount_temp=wx.TextCtrl(model_pane,value='10')
        self.therm_mount_r=wx.TextCtrl(model_pane,value='0')
        self.therm_mount_mechanical=wx.CheckBox(model_pane,label='NPTH mechanical fixture contact')
        self.therm_mount_mechanical.SetToolTip('Explicitly declare a mechanical fixture contacting selected unplated holes; no copper connection is inferred.')
        for label,ctrl in [('Fixture temperature °C',self.therm_mount_temp),('Contact resistance K/W',self.therm_mount_r)]:
            mount_fields.Add(wx.StaticText(model_pane,label=label),0,wx.ALIGN_CENTER_VERTICAL)
            mount_fields.Add(ctrl,1,wx.EXPAND)
        mount_fields.AddGrowableCol(1,1);mount_row.Add(mount_fields,1,wx.EXPAND)
        mount_note=wx.StaticText(model_pane,label='Fixed-temperature contacts: select exact saved holes. NPTH requires explicit mechanical contact evidence.')
        mount_note.Wrap(330)
        model_layout.Add(mount_note,0,wx.TOP|wx.BOTTOM,6)
        model_layout.Add(mount_row,0,wx.EXPAND)
        model_layout.Add(self.therm_mount_mechanical,0,wx.TOP,5)
        model_pane.SetSizer(model_layout);layout.Add(self.therm_model,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
        self.therm_model.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED,lambda e:(page.FitInside(),page.Layout()))
        self._therm_controls()
        scope=wx.BoxSizer(wx.HORIZONTAL)
        scope.Add(wx.StaticText(page,label='Dissipating parts in scope'),1,wx.ALIGN_CENTER_VERTICAL)
        for label,method in [('All',True),('Clear',False)]:
            button=wx.Button(page,label=label,style=wx.BU_EXACTFIT)
            button.Bind(wx.EVT_BUTTON,lambda e,checked=method:self._check_thermal_refs(checked))
            scope.Add(button,0,wx.LEFT,5)
        layout.Add(scope,0,wx.EXPAND|wx.ALL,10)
        self.therm_refs=wx.CheckListBox(page,size=(-1,150))
        layout.Add(self.therm_refs,0,wx.EXPAND|wx.LEFT|wx.RIGHT,10)
        self.therm_sink_button=wx.Button(page,label='Virtual heatsinks…')
        self.therm_sink_button.Bind(wx.EVT_BUTTON,self.on_virtual_heatsinks)
        layout.Add(self.therm_sink_button,0,wx.EXPAND|wx.ALL,10)
        page.SetSizer(layout);page.FitInside()

        workspace=wx.Panel(self.therm_splitter)
        work=wx.BoxSizer(wx.VERTICAL)
        preset_names=['Natural Air 25°C','Forced Air 2 m/s','Sealed Enclosure','Vacuum + Mounts','Potted']
        if make_preset_bar is not None:
            try:
                preset_bar,self.therm_preset=make_preset_bar(workspace,preset_names,self._apply_thermal_preset,title='Thermal Preset:')
                work.Add(preset_bar,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,8)
            except Exception:
                self.therm_preset=None
        else:
            preset_bar=wx.BoxSizer(wx.HORIZONTAL)
            preset_bar.Add(wx.StaticText(workspace,label='Thermal Preset:'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
            self.therm_preset=wx.Choice(workspace,choices=preset_names)
            self.therm_preset.SetSelection(0)
            self.therm_preset.Bind(wx.EVT_CHOICE,lambda e:self._apply_thermal_preset(self.therm_preset.GetStringSelection()))
            preset_bar.Add(self.therm_preset,0)
            work.Add(preset_bar,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.TOP,8)
        actions=wx.WrapSizer(wx.HORIZONTAL)
        self.therm_run=_make_button(workspace,'Run QuickTherm',self.on_quick_therm,art_name='run',primary=True)
        self.therm_whole_board=_make_button(workspace,'Whole-board study…',self.on_whole_board_setup,art_name='preview',
            tooltip='Review the existing conduction model, materials and cooling boundaries. A junction contour alone does not predict temperatures across the board.')
        self.therm_transient=wx.Button(workspace,label='Transient power steps…')
        self.therm_transient.Bind(wx.EVT_BUTTON,self.on_transient)
        self.therm_save_result=_make_button(workspace,'Save result…',self.on_save_result,art_name='export')
        self.therm_open_result=_make_button(workspace,'Open result…',self.on_open_result,art_name='open')
        self.therm_export=_make_button(workspace,'Export report…',lambda e:self.on_export_diagnostic('quick_therm'),art_name='export')
        self.therm_webview_3d=_make_button(workspace,'3D WebView',self.on_open_3d_webview,art_name='preview')
        self.therm_webview_3d.SetToolTip('Open hardware-accelerated KiCad WebView 3D with thermal & airflow overlay')
        self.therm_sync=_make_button(workspace,'Read PCB selection',self._sync_thermal_selection,art_name='refresh')
        for button in (self.therm_run,self.therm_whole_board,self.therm_transient,self.therm_webview_3d,self.therm_save_result,self.therm_open_result,self.therm_export,self.therm_sync):actions.Add(button,0,wx.RIGHT|wx.BOTTOM,7)
        work.Add(actions,0,wx.EXPAND|wx.ALL,8)
        self.therm_revision=wx.StaticText(workspace,label='No saved source loaded · no current result · export unavailable')
        work.Add(self.therm_revision,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        switch=wx.BoxSizer(wx.HORIZONTAL)
        self.therm_mode=wx.Choice(workspace,choices=['Top-side map','Bottom-side map','Top-side contour','Bottom-side contour',
                                               'Top board model','Bottom board model','3D overview','Temperature chart'])
        self.therm_mode.SetSelection(0)
        switch.Add(self.therm_mode,1,wx.RIGHT,8)
        switch.Add(wx.StaticText(workspace,label='3D azimuth / elevation'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4)
        self.therm_azim=wx.SpinCtrl(workspace,min=-180,max=180,initial=-60,size=(70,-1))
        self.therm_elev=wx.SpinCtrl(workspace,min=5,max=85,initial=28,size=(65,-1))
        switch.Add(self.therm_azim,0,wx.RIGHT,4);switch.Add(self.therm_elev,0)
        work.Add(switch,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        time_row=wx.BoxSizer(wx.HORIZONTAL)
        self.therm_frame_label=wx.StaticText(workspace,label='Steady state')
        self.therm_frame_slider=wx.Slider(workspace,value=0,minValue=0,maxValue=1)
        self.therm_frame_slider.Enable(False)
        self.therm_frame_slider.Bind(wx.EVT_SLIDER,lambda e:self._draw_thermal())
        time_row.Add(self.therm_frame_label,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
        time_row.Add(self.therm_frame_slider,1,wx.EXPAND)
        work.Add(time_row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        scale_row=wx.BoxSizer(wx.HORIZONTAL)
        self.therm_metric=wx.Choice(workspace,choices=['Temperature °C','Rise above ambient K'])
        self.therm_metric.SetSelection(0)
        self.therm_scale=wx.Choice(workspace,choices=['Auto · shared sides/layers','Auto · visible side/layer','Manual range'])
        self.therm_scale.SetSelection(0)
        self.therm_scale_min=wx.TextCtrl(workspace,value='20',size=(65,-1))
        self.therm_scale_max=wx.TextCtrl(workspace,value='100',size=(65,-1))
        for control in (self.therm_metric,self.therm_scale):scale_row.Add(control,1,wx.RIGHT,6)
        scale_row.Add(wx.StaticText(workspace,label='Range'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4)
        scale_row.Add(self.therm_scale_min,0,wx.RIGHT,4);scale_row.Add(self.therm_scale_max,0)
        work.Add(scale_row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        self.therm_view_note=wx.StaticText(workspace,label='Select a marker or result to inspect its heat path. Gray markers have no mapped junction estimate.')
        scene_row=wx.BoxSizer(wx.HORIZONTAL)
        self.therm_show_board=wx.CheckBox(workspace,label='PCB geometry');self.therm_show_board.SetValue(True)
        self.therm_show_results=wx.CheckBox(workspace,label='Thermal overlay');self.therm_show_results.SetValue(True)
        self.therm_highlight_copper=wx.CheckBox(workspace,label='Highlight selected copper');self.therm_highlight_copper.SetValue(True)
        self.therm_copper_layer=wx.Choice(workspace,choices=['Follow view side','All PCB layers'])
        self.therm_copper_layer.SetSelection(0)
        for control in (self.therm_show_board,self.therm_show_results,self.therm_highlight_copper):
            scene_row.Add(control,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,8)
            control.Bind(wx.EVT_CHECKBOX,lambda e:self._draw_thermal())
        scene_row.Add(self.therm_copper_layer,1)
        self.therm_copper_layer.Bind(wx.EVT_CHOICE,lambda e:self._draw_thermal())
        work.Add(scene_row,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        work.Add(self.therm_view_note,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        self.therm_result_splitter=wx.SplitterWindow(workspace,style=wx.SP_LIVE_UPDATE)
        self.therm_result_splitter.SetMinSize((1,300))
        self.therm_result_splitter.SetMinimumPaneSize(130)
        viewport=wx.Panel(self.therm_result_splitter);visual=wx.BoxSizer(wx.VERTICAL)
        self.therm_figure=Figure(figsize=(8,4),dpi=100)
        self.therm_canvas=FigureCanvasWxAgg(viewport,wx.ID_ANY,self.therm_figure)
        self.therm_canvas.mpl_connect('button_release_event',self._thermal_plot_clicked)
        visual.Add(self.therm_canvas,1,wx.EXPAND)
        self.therm_toolbar=NavigationToolbar2WxAgg(self.therm_canvas)
        self.therm_toolbar.Realize();visual.Add(self.therm_toolbar,0,wx.EXPAND)
        viewport.SetSizer(visual)
        lower=wx.SplitterWindow(self.therm_result_splitter,style=wx.SP_LIVE_UPDATE)
        self.therm_detail_splitter=lower
        lower.SetMinSize((1,150))
        lower.SetMinimumPaneSize(180)
        self.therm_findings_book=wx.Notebook(lower)
        self.therm_table=wx.ListCtrl(self.therm_findings_book,style=wx.LC_REPORT)
        for i,(name,width) in enumerate([('Reference',90),('Side',55),('Heat path',120),('Power W',85),('Rθ K/W',85),
                                         ('Junction °C',100),('Rise K',80),('Board site °C',105),('Sink °C',90),
                                         ('Model Tj °C',105),('X mm',70),('Y mm',70),('Status',250)]):
            self.therm_table.InsertColumn(i,name,width=width)
        self.therm_findings_book.AddPage(self.therm_table,'Components')
        self.therm_missing=wx.ListCtrl(self.therm_findings_book,style=wx.LC_REPORT)
        self.therm_missing.InsertColumn(0,'Reference',width=85)
        self.therm_missing.InsertColumn(1,'Inputs to resolve · temperature unknown',width=460)
        self.therm_findings_book.AddPage(self.therm_missing,'Inputs to resolve')
        self.therm_hottest=wx.ListCtrl(self.therm_findings_book,style=wx.LC_REPORT)
        for i,(label,width) in enumerate([('Rank',45),('Reference',85),('Junction °C',105),('Rise K',85),('Power W',85)]):
            self.therm_hottest.InsertColumn(i,label,width=width)
        self.therm_findings_book.AddPage(self.therm_hottest,'Hottest known')
        details_panel=wx.Panel(lower);details_layout=wx.BoxSizer(wx.VERTICAL)
        details_layout.Add(wx.StaticText(details_panel,label='Selected component · heat path and assumptions'),0,wx.ALL,6)
        self.therm_details=wx.TextCtrl(details_panel,value='Select a map marker, component row or ranked finding.',
                                     style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_DONTWRAP)
        details_layout.Add(self.therm_details,1,wx.EXPAND|wx.ALL,6);details_panel.SetSizer(details_layout)
        lower.SplitVertically(self.therm_findings_book,details_panel,480);lower.SetSashGravity(.6)
        self.therm_result_splitter.SplitHorizontally(viewport,lower,390)
        self.therm_result_splitter.SetSashGravity(.7)
        work.Add(self.therm_result_splitter,1,wx.EXPAND|wx.LEFT|wx.RIGHT,8)
        self.therm_analytics=wx.StaticText(workspace,label='Run QuickTherm to see junction analytics and coverage.')
        work.Add(self.therm_analytics,0,wx.EXPAND|wx.ALL,8)
        self._thermal_rows=[];self._thermal_selected=None;self._thermal_sort=(5,True)
        self.therm_mode.Bind(wx.EVT_CHOICE,self._thermal_mode_changed)
        self.therm_azim.Bind(wx.EVT_SPINCTRL,lambda e:self._draw_thermal())
        self.therm_elev.Bind(wx.EVT_SPINCTRL,lambda e:self._draw_thermal())
        self.therm_table.Bind(wx.EVT_LIST_ITEM_SELECTED,self._thermal_table_selected)
        self.therm_table.Bind(wx.EVT_LIST_COL_CLICK,self._thermal_sort_clicked)
        self.therm_status=wx.StaticText(workspace,label='Map fields and choose the components to include.')
        work.Add(self.therm_status,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        for label in (self.therm_revision,self.therm_analytics,self.therm_status,self.therm_view_note):
            label.SetMinSize((1,-1))
        workspace.SetSizer(work)
        self.therm_splitter.SplitVertically(page,workspace,385)
        self.therm_splitter.SetSashGravity(0)
        outer.Add(self.therm_splitter,1,wx.EXPAND);container.SetSizer(outer)
        for ctrl in (self.therm_metric,self.therm_scale):ctrl.Bind(wx.EVT_CHOICE,self._thermal_scale_changed)
        for ctrl in (self.therm_scale_min,self.therm_scale_max):ctrl.Bind(wx.EVT_TEXT,self._thermal_scale_changed)
        self._thermal_scale_changed()
        self.therm_missing.Bind(wx.EVT_LIST_ITEM_SELECTED,lambda e:self._thermal_finding_selected(e,True))
        self.therm_hottest.Bind(wx.EVT_LIST_ITEM_SELECTED,lambda e:self._thermal_finding_selected(e,False))
        for ctrl in (self.therm_power,self.therm_ja,self.therm_jb,self.therm_jc):ctrl.Bind(wx.EVT_COMBOBOX,self._invalidate_thermal)
        self.therm_env.Bind(wx.EVT_CHOICE,self._invalidate_thermal)
        for ctrl in (self.therm_ambient,self.therm_board_r):ctrl.Bind(wx.EVT_TEXT,self._invalidate_thermal)
        for ctrl in (self.therm_k,self.therm_emissivity,self.therm_air_board,self.therm_air_sink,self.therm_sink_area,
                     self.therm_dielectric_k,self.therm_copper_k,self.therm_plating,self.therm_mount_temp,self.therm_mount_r,
                     self.therm_ccx_mesh,self.therm_ccx_bottom,self.therm_ccx_executable,
                     self.therm_boundary_h,self.therm_boundary_temp,self.therm_potting_k,self.therm_potting_depth,
                     self.therm_transient_duration,self.therm_transient_step,self.therm_transient_dielectric_capacity,
                     self.therm_transient_copper_capacity,self.therm_transient_events):ctrl.Bind(wx.EVT_TEXT,self._invalidate_thermal)
        self.therm_model_jb.Bind(wx.EVT_COMBOBOX,self._invalidate_thermal)
        self.therm_grid.Bind(wx.EVT_SPINCTRL,self._invalidate_thermal)
        self.therm_model_enabled.Bind(wx.EVT_CHECKBOX,self._therm_model_changed)
        self.therm_model_kind.Bind(wx.EVT_CHOICE,self._therm_model_changed)
        self.therm_blur.Bind(wx.EVT_CHOICE,self._invalidate_thermal)
        self.therm_mounts.Bind(wx.EVT_CHECKLISTBOX,self._invalidate_thermal)
        self.therm_mount_mechanical.Bind(wx.EVT_CHECKBOX,self._invalidate_thermal)
        self.therm_refs.Bind(wx.EVT_CHECKLISTBOX,self._invalidate_thermal)
        self.book.AddPage(container,'QuickTherm')


    def _apply_thermal_preset(self,name):
        if self._busy or self._archived_result:
            return
        if name=='Natural Air 25°C':
            self.therm_env.SetSelection(0)
            self.therm_ambient.ChangeValue('25')
            self.therm_air_board.ChangeValue('0')
            self.therm_air_sink.ChangeValue('0')
            self.therm_model_enabled.SetValue(False)
        elif name=='Forced Air 2 m/s':
            self.therm_env.SetSelection(2)
            self.therm_ambient.ChangeValue('25')
            self.therm_model_enabled.SetValue(True)
            self.therm_boundary_h.ChangeValue('25')
            self.therm_air_board.ChangeValue('2')
            self.therm_air_sink.ChangeValue('2')
        elif name=='Sealed Enclosure':
            self.therm_env.SetSelection(4)
            self.therm_ambient.ChangeValue('40')
            self.therm_model_enabled.SetValue(True)
            self.therm_boundary_h.ChangeValue('5')
            self.therm_boundary_temp.ChangeValue('50')
            self.therm_air_board.ChangeValue('0')
            self.therm_air_sink.ChangeValue('0')
        elif name=='Vacuum + Mounts':
            self.therm_env.SetSelection(1)
            self.therm_ambient.ChangeValue('20')
            self.therm_model_enabled.SetValue(True)
            self.therm_model_kind.SetSelection(1)
            self.therm_emissivity.ChangeValue('0.85')
            self.therm_air_board.ChangeValue('0')
            self.therm_air_sink.ChangeValue('0')
        elif name=='Potted':
            self.therm_env.SetSelection(3)
            self.therm_ambient.ChangeValue('25')
            self.therm_model_enabled.SetValue(True)
            self.therm_boundary_temp.ChangeValue('25')
            self.therm_potting_k.ChangeValue('1.5')
            self.therm_potting_depth.ChangeValue('5')
            self.therm_air_board.ChangeValue('0')
            self.therm_air_sink.ChangeValue('0')
        else:
            return
        self._therm_controls()
        self._invalidate_thermal()
        self.therm_status.SetLabel(f'Applied preset: {name}. Review fields and click Run QuickTherm.')

    def _therm_controls(self):
        env_idx=self.therm_env.GetSelection()
        vacuum=env_idx==1
        is_potting=env_idx==3
        no_airflow=env_idx in (1,3)
        manual=self.therm_input_mode.GetSelection()==0
        selected=self.therm_model_kind.GetSelection() if self.therm_model_enabled.GetValue() else -1
        calculix=selected==2
        self.therm_power.Enable(not manual)
        self.therm_ja.Enable(not manual and not vacuum and not calculix);self.therm_jb.Enable(not manual and vacuum and not calculix)
        self.therm_jc.Enable(not manual and bool(self.virtual_heatsinks) and not calculix)
        self.therm_manual_button.Enable(manual and not self._busy)
        self.therm_board_r.Enable(vacuum and not calculix)
        layered=selected==1
        self.therm_spatial_transient.Enable(layered and not self._busy)
        for ctrl in (self.therm_transient_duration,self.therm_transient_step,self.therm_transient_dielectric_capacity,
                     self.therm_transient_copper_capacity,self.therm_transient_events):
            ctrl.Enable(layered and self.therm_spatial_transient.GetValue() and not self._busy)
        self.therm_boundary_h.Enable(env_idx in (2,4) and selected in (0,1) and not self._busy)
        self.therm_boundary_temp.Enable(env_idx in (3,4) and selected in (0,1) and not self._busy)
        for ctrl in (self.therm_potting_k,self.therm_potting_depth):
            ctrl.Enable(is_potting and selected in (0,1) and not self._busy)
        self.therm_k.Enable(selected==0 and not self._busy)
        for ctrl in (self.therm_dielectric_k,self.therm_copper_k):ctrl.Enable(selected in (1,2) and not self._busy)
        for ctrl in (self.therm_emissivity,self.therm_grid,self.therm_sink_area):ctrl.Enable(selected in (0,1) and not self._busy)
        for ctrl in (self.therm_air_board,self.therm_air_sink):ctrl.Enable(selected in (0,1) and not no_airflow and not self._busy)
        if hasattr(self,'therm_sink_button'):self.therm_sink_button.Enable(not calculix and not self._busy)
        for ctrl in (self.therm_plating,self.therm_blur,
                     self.therm_mounts,self.therm_mount_temp,self.therm_mount_r,self.therm_mount_mechanical):
            ctrl.Enable(layered and not self._busy)
        for ctrl in (self.therm_ccx_mesh,self.therm_ccx_bottom,self.therm_ccx_executable,self.therm_ccx_browse,self.therm_ccx_check):
            ctrl.Enable(calculix and not self._busy)

    def on_calculix_browse(self,event=None):
        with wx.FileDialog(self,'Select CalculiX ccx executable',style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as picker:
            if picker.ShowModal()!=wx.ID_OK:return
            self.therm_ccx_executable.SetValue(picker.GetPath())
        self.on_calculix_check()

    def on_calculix_check(self,event=None):
        from .thermal_calculix import find_calculix
        try:solver=find_calculix(self.therm_ccx_executable.GetValue().strip() or None)
        except ValueError as exc:self.therm_ccx_status.SetLabel(str(exc));return False
        if not solver:
            self.therm_ccx_status.SetLabel('CalculiX ccx is missing. Locate its executable or add it to PATH. Gmsh is also required.');return False
        self.therm_ccx_status.SetLabel('Located '+Path(solver).name+' · Gmsh and supported geometry are checked when the worker runs.')
        self._solver_config.Write('calculix_executable',self.therm_ccx_executable.GetValue().strip());self._solver_config.Flush()
        return True


    def _input_mode_changed(self,event=None):
        self._therm_controls()
        self._invalidate_thermal(event)

    def on_manual_setup(self,event=None):
        references=[self.therm_refs.GetString(i) for i in range(self.therm_refs.GetCount()) if self.therm_refs.IsChecked(i)]
        if not references:
            self.therm_status.SetLabel('Select at least one dissipating component before entering values.')
            return False
        from .manual_setup import ManualThermalDialog
        environment=('air','vacuum','forced_air','potting','sealed')[self.therm_env.GetSelection()]
        power_only=(self.therm_model_enabled.GetValue() and self.therm_model_kind.GetSelection()==2) or self.therm_env.GetSelection()>1
        with ManualThermalDialog(self,references,'air' if self.therm_env.GetSelection()>1 else environment,
                                 set(references)&set(self.virtual_heatsinks),self.manual_values,power_only=power_only) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return False
            for ref, values in dialog.values.items():
                if power_only and 'theta_jb_k_per_w' not in values:
                    self.manual_values.setdefault(ref,{}).pop('theta_jb_k_per_w',None)
                self.manual_values.setdefault(ref,{}).update(values)
        self._invalidate_thermal()
        self.therm_status.SetLabel(f'Explicit {"power" if power_only else "power and Rθ"} entered for {len(references)} selected component(s). Run QuickTherm to see the estimate.')
        return True

    def _therm_model_changed(self,event):
        self._therm_controls()
        self._invalidate_thermal(event)
        if self.therm_model_enabled.GetValue() and self.therm_model_kind.GetSelection()==2:self.on_calculix_check()

    def on_whole_board_setup(self,event=None):
        """Expose the existing physical study inputs without extrapolating junctions."""
        if self._busy:return
        changed=not self.therm_model_enabled.GetValue()
        self.therm_model_enabled.SetValue(True)
        self.therm_model.Collapse(False)
        self._therm_controls()
        if changed:self._invalidate_thermal()
        # This explicit request prefers the resulting board field. A subsequent
        # deliberate view selection still overrides the automatic preference.
        self._thermal_default_view=True
        page=self._therm_input_page
        page.Layout();page.FitInside()
        point=page.CalcUnscrolledPosition(self.therm_model.GetPosition())
        page.Scroll(0,max(0,point.y//10))
        focus=(self.therm_k if self.therm_model_kind.GetSelection()==0 else self.therm_dielectric_k)
        focus.SetFocus()
        self.therm_status.SetLabel('Whole-board setup: review material conductivity, saved thickness and cooling/fixture boundaries; include every actual heat source, then Run QuickTherm. Existing values are retained, not inferred from the contour.')


    def on_virtual_heatsinks(self,event=None):
        from .virtual_heatsink_editor import VirtualHeatsinkDialog
        references=[self.therm_refs.GetString(i) for i in range(self.therm_refs.GetCount())]
        if not references:
            self.therm_status.SetLabel('Load a saved board with footprints before assigning virtual heatsinks.');return
        updated=VirtualHeatsinkDialog(self,references,self.virtual_heatsinks).show()
        if updated is not None:
            self.virtual_heatsinks=updated;self._therm_controls();self._invalidate_thermal()
            self.therm_status.SetLabel(f'{len(updated)} virtual heatsink assignment(s). Map RθJC and rerun QuickTherm.')


    def _check_thermal_refs(self,checked):
        for index in range(self.therm_refs.GetCount()):self.therm_refs.Check(index,checked)
        self._invalidate_thermal()


    def _invalidate_thermal(self,event=None):
        self._thermal_generation+=1
        self.thermal_bundle={};self.therm_table.DeleteAllItems();self.therm_figure.clear()
        self._thermal_rows=[];self._thermal_selected=None;self.therm_analytics.SetLabel('Run QuickTherm to see min, max, mean, median and coverage.')
        self._thermal_trace_selected=None;self._thermal_trace_net=None
        self.therm_missing.DeleteAllItems();self.therm_hottest.DeleteAllItems()
        self.therm_findings_book.SetPageText(1,'Inputs to resolve (0)')
        self.therm_findings_book.SetPageText(2,'Hottest known (0)')
        self.therm_details.ChangeValue('Inputs changed. Run QuickTherm to inspect current component evidence.')
        self._thermal_export_path=None
        self._thermal_source_stat=None
        self.therm_revision.SetLabel('Inputs stale · previous preview cleared · export unavailable')
        self.therm_revision.SetToolTip('Run again using the current saved board and study inputs.')
        self._draw_thermal();self.therm_canvas.draw_idle();self.therm_status.SetLabel('Inputs changed. Run QuickTherm to update the estimate.')
        self._buttons()
        if event:event.Skip()


    def _thermal_source_current(self):
        if getattr(self,"_archived_result",False):
            self.therm_status.SetLabel('Archived result: source not verified; PCB navigation disabled.')
            return False
        expected=self.thermal_bundle.get('source_sha256') or self.inventory.get('source_sha256')
        try:
            current=hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest()
            stat=Path(self.board_path).stat()
        except OSError:
            current=None
        if not expected or current!=expected:
            self.inventory.pop('board_scene',None)
            self._invalidate_thermal()
            self.therm_revision.SetLabel('Saved source changed or unavailable · preview cleared · export unavailable')
            self.therm_status.SetLabel('Reload the saved PCB and rerun QuickTherm before export or PCB navigation.')
            return False
        self._thermal_source_stat=(stat.st_mtime_ns,stat.st_size)
        return True


    def _thermal_check_source(self,event=None):
        if self._archived_result or not (self.thermal_bundle or self.inventory.get('board_scene')) or self._closed:return
        try:
            stat=Path(self.board_path).stat()
            revision=(stat.st_mtime_ns,stat.st_size)
        except OSError:
            revision=None
        if revision!=self._thermal_source_stat:self._thermal_source_current()


    def on_quick_therm(self,event=None):
        if self._archived_result:self.therm_status.SetLabel("Reload the saved PCB before starting a new analysis.");return
        if self._busy:return
        environment=('air','vacuum','forced_air','potting','sealed')[self.therm_env.GetSelection()]
        references=[self.therm_refs.GetString(i) for i in range(self.therm_refs.GetCount()) if self.therm_refs.IsChecked(i)]
        sinks={ref:self.virtual_heatsinks[ref] for ref in references if ref in self.virtual_heatsinks}
        unsinked=set(references)-set(sinks)
        field=self.therm_jb if environment=='vacuum' else self.therm_ja
        kind='theta_jb_k_per_w' if environment=='vacuum' else 'theta_ja_air_k_per_w'
        manual=self.therm_input_mode.GetSelection()==0
        calculix=self.therm_model_enabled.GetValue() and self.therm_model_kind.GetSelection()==2
        power_only=calculix or environment in ('forced_air','potting','sealed')
        if environment in ('forced_air','potting','sealed') and not self.therm_model_enabled.GetValue():
            self.therm_status.SetLabel('Enable a board model and explicit boundary values for this environment.');return
        if not references:
            self.therm_status.SetLabel('Select at least one dissipating component before running QuickTherm.');return
        if manual:
            if any('power_w' not in self.manual_values.get(ref,{}) or
                   (not power_only and ('theta_jc_k_per_w' if ref in sinks else kind) not in self.manual_values.get(ref,{}))
                   for ref in references):
                if not self.on_manual_setup():return
        elif not self.therm_power.GetValue() or (not power_only and ((unsinked and not field.GetValue()) or (sinks and not self.therm_jc.GetValue()))):
            self.therm_status.SetLabel('Map saved power and Rθ fields, or choose Manual component values and enter them.');return
        try:
            request={'action':'quick_therm','board_path':self.board_path,'environment':environment,
                     'ambient_c':float(self.therm_ambient.GetValue()),'references':references,
                     'expected_source_sha256':self.inventory.get('source_sha256'),'heatsinks':sinks}
            if manual:
                request['input_mode']='manual'
                request['manual_values']={ref:dict(self.manual_values[ref]) for ref in references}
            else:
                request['input_mode']='fields'
                request['field_map']={'power_w':self.therm_power.GetValue()}
                if field.GetValue():request['field_map'][kind]=field.GetValue()
                if sinks:request['field_map']['theta_jc_k_per_w']=self.therm_jc.GetValue()
            if environment=='vacuum' and unsinked and not calculix:
                request['vacuum_board_to_environment_k_per_w']=float(self.therm_board_r.GetValue())
        except ValueError as exc:self.therm_status.SetLabel('Enter valid ambient and board-to-environment values: '+str(exc));return
        if self.therm_model_enabled.GetValue():
            try:
                if calculix:
                    if sinks:raise ValueError('CalculiX does not model virtual heatsinks. Remove assignments or use another board model.')
                    if any(self.therm_mounts.IsChecked(i) for i in range(self.therm_mounts.GetCount())):
                        raise ValueError('CalculiX does not model selected fixture contacts. Switch to the layered model to clear them, or run that model.')
                    request['thermal_model_kind']='calculix'
                    request['calculix_settings']={'gmsh_mesh_size_mm':float(self.therm_ccx_mesh.GetValue()),
                        'bottom_temperature_c':float(self.therm_ccx_bottom.GetValue()),
                        'dielectric_k_w_mk':float(self.therm_dielectric_k.GetValue()),
                        'copper_k_w_mk':float(self.therm_copper_k.GetValue())}
                    selected=self.therm_ccx_executable.GetValue().strip()
                    if selected:request['calculix_executable']=selected
                    settings={}
                else:
                    settings={'board_k_w_mk':float(self.therm_k.GetValue()),
                          'board_emissivity':float(self.therm_emissivity.GetValue()),
                          'board_airflow_m_s':float(self.therm_air_board.GetValue()),
                          'sink_airflow_m_s':float(self.therm_air_sink.GetValue()),
                          'grid_cells_long_axis':self.therm_grid.GetValue()}
                if environment in ('forced_air','sealed'):
                    settings['board_h_w_m2k']=float(self.therm_boundary_h.GetValue())
                if environment in ('potting','sealed'):
                    settings['boundary_temperature_c']=float(self.therm_boundary_temp.GetValue())
                if environment=='potting':
                    settings['potting_k_w_mk']=float(self.therm_potting_k.GetValue())
                    settings['potting_thickness_mm']=float(self.therm_potting_depth.GetValue())
                if sinks:
                    settings['sink_exposed_area_mm2']=_parse_sink_areas(self.therm_sink_area.GetValue(),sinks)
                if self.therm_model_kind.GetSelection()==1:
                    request['thermal_model_kind']='multilayer'
                    settings.update({'dielectric_k_w_mk':float(self.therm_dielectric_k.GetValue()),
                                     'copper_k_w_mk':float(self.therm_copper_k.GetValue()),
                                     'via_plating_mm':float(self.therm_plating.GetValue()),
                                     'copper_blur_cells':(0,.5,1)[self.therm_blur.GetSelection()],
                                     'mount_boundaries':[{'id':self._therm_mount_candidates[i]['id'],
                                         'temperature_c':float(self.therm_mount_temp.GetValue()),
                                         'contact_r_k_w':float(self.therm_mount_r.GetValue()),
                                         'mechanical_contact':self.therm_mount_mechanical.GetValue() and not self._therm_mount_candidates[i]['plated']}
                                         for i in range(self.therm_mounts.GetCount()) if self.therm_mounts.IsChecked(i)]})
                if self.therm_spatial_transient.GetValue():
                    if self.therm_model_kind.GetSelection()!=1:raise ValueError('Spatial transient requires the copper-layer board model.')
                    settings['transient']={'duration_s':float(self.therm_transient_duration.GetValue()),
                        'step_s':float(self.therm_transient_step.GetValue()),
                        'dielectric_volumetric_capacity_J_m3K':float(self.therm_transient_dielectric_capacity.GetValue()),
                        'copper_volumetric_capacity_J_m3K':float(self.therm_transient_copper_capacity.GetValue())}
                    if self.therm_transient_events.GetValue().strip():
                        settings['transient']['power_events']=json.loads(self.therm_transient_events.GetValue())
                request['thermal_network_settings']=settings
                if self.therm_model_jb.GetValue():request['thermal_network_component_field']=self.therm_model_jb.GetValue()
            except ValueError as exc:
                self.therm_status.SetLabel('Enter numeric thermal material, plating, contact and airflow values: '+str(exc));return
        self._invalidate_thermal()
        self._thermal_run_generation=self._thermal_generation
        self.therm_revision.SetLabel('Analysis running · no current result · export unavailable')
        self.therm_figure.clear();self.therm_canvas.draw_idle();self.therm_analytics.SetLabel('Analysis running…')
        self.therm_status.SetLabel('Preparing the explicit power sources and external CalculiX board model…' if calculix else
                                  'Running the explicit manual component thermal screen…' if manual else
                                  'Reading mapped fields and running the lumped thermal screen…')
        self._job(request,self._accept_therm,'Running QuickTherm on the saved board…')


    def on_transient(self,event=None):
        if self._busy or not self._thermal_source_current():return
        from .transient_inputs import initial_study
        from .service import run_job
        from wayricad_runtime.transient_study_ui import TransientStudyDialog
        try:
            dialog=TransientStudyDialog(self,'thermal',initial_study(self.thermal_bundle,float(self.therm_ambient.GetValue())),
                lambda payload,cancel:run_job(payload,cancelled=cancel),
                (FigureCanvasWxAgg,NavigationToolbar2WxAgg),self.board_path,
                hashlib.sha256(Path(self.board_path).read_bytes()).hexdigest())
            try:
                dialog.ShowModal()
                if getattr(dialog,'result',None):
                    self.last_transient_result=dialog.result
            finally:dialog.Destroy()
        except (ValueError,OSError) as exc:self.therm_status.SetLabel(str(exc))

    def _accept_therm(self,bundle,archived=False):
        if not archived and self._thermal_run_generation!=self._thermal_generation:
            self.therm_status.SetLabel('Inputs changed during analysis. Result discarded; run again.')
            return
        self._archived_result=archived
        self.thermal_bundle=bundle;result=bundle['quick_therm']
        if not archived and not self._thermal_source_current():return
        self.therm_revision.SetLabel('Saved source '+bundle.get('source_sha256','')[:12]+(' · archived result · source not verified' if archived else ' · current result · not exported'))
        self.therm_revision.SetToolTip('SHA-256: '+bundle.get('source_sha256','')+'\nSaved file revision; unsaved PCB edits require Save and Reload.')
        self._thermal_update_layers()
        network=bundle.get('thermal_network') or {}
        original_mode=self.therm_mode.GetStringSelection()
        modes=['Top-side map','Bottom-side map','Top-side contour','Bottom-side contour',
               'Top board model','Bottom board model','3D overview','Temperature chart']
        modes.extend('Layer model: '+layer['name'] for layer in network.get('layers',[]))
        self.therm_mode.Set(modes)
        view=bundle.get('board_thermal_view',{})
        from .thermal_plot import default_thermal_mode
        if self._thermal_default_view or original_mode not in modes:
            original_mode=default_thermal_mode(view,network,'bottom' if 'Bottom' in original_mode else 'top')
        self.therm_mode.SetStringSelection(original_mode)
        solved={row['reference']:row for row in result['components']}
        self._thermal_rows=[(item,solved.get(item['reference'])) for item in view.get('components',[]) if item.get('in_scope')]
        self._populate_thermal_table();self._populate_thermal_findings();self._draw_thermal()
        self.therm_details.ChangeValue('Select a component to inspect its mapped inputs, heat path, boundary conditions and assumptions.')
        stats=view.get('analytics',{});temperature=stats.get('temperature_c',{})
        def fmt(key):return '—' if temperature.get(key) is None else f"{temperature[key]:.3g} °C"
        self.therm_analytics.SetLabel('Estimated junctions  ·  Min '+fmt('min')+'  ·  Max '+fmt('max')+
            '  ·  Mean '+fmt('mean')+'  ·  Median '+fmt('median')+
            f"  ·  Power {stats.get('power_w',{}).get('source_total' if bundle.get('calculix_manifest') else 'solved_total',0):.3g} W"+
            '  ·  Hottest known '+str(stats.get('hottest_reference') or '—')+
            f"  ·  Coverage {result['coverage']['solved']}/{result['coverage']['scoped']}")
        coverage=result['coverage'];board=f" · board {result['board_c']:.4g} °C" if result.get('board_c') is not None else ''
        network=bundle.get('thermal_network')
        if network:
            balance=network['heat_balance']
            if network.get('layers'):
                layers=network['layers'];lo=min(row['sampled_min_c'] for row in layers)
                hi=max(row['sampled_max_c'] for row in layers)
                board+=(f" · {len(layers)} surface/layer fields {lo:.3g}–{hi:.3g} °C"+
                        (f" · lower-face outflow {balance['bottom_outflow_w']:.3g} W" if 'bottom_outflow_w' in balance else
                         f" · fixture flux {balance.get('mount_flux_w',0):.3g} W")+
                        f" · heat residual {balance['residual_w']:.3g} W")
            else:
                field=network['board_field']
                board+=(f" · modeled board {field['sampled_min_c']:.3g}–{field['sampled_max_c']:.3g} °C"
                        f" · {field['active_cells']} cells · heat residual {balance['residual_w']:.3g} W")
        self.therm_status.SetLabel(f"{coverage['solved']}/{coverage['scoped']} selected components solved{board}. "
            +('Incomplete mapped fields; inspect the report.' if coverage['excluded'] else
              'CalculiX board field; package junctions need explicit RθJB. Inspect assumptions.' if bundle.get('calculix_manifest') else
              'Layer-resolved steady-state screen; inspect assumptions.' if (network or {}).get('layers') else
              'Board model is a thin-sheet screen, not CFD.' if network else
              'Lumped steady-state screen; not a board temperature field.'))
        self._buttons()


    def _populate_thermal_findings(self):
        missing,hottest=_ranked_findings(self.thermal_bundle)
        self._thermal_missing_refs=[row['reference'] for row in missing]
        self._thermal_hottest_refs=[row['reference'] for row in hottest]
        self.therm_missing.DeleteAllItems();self.therm_hottest.DeleteAllItems()
        for row in missing:
            index=self.therm_missing.InsertItem(self.therm_missing.GetItemCount(),row['reference'])
            self.therm_missing.SetItem(index,1,'; '.join(row.get('issues',[])) or 'Missing mapped inputs')
        for rank,row in enumerate(hottest,1):
            index=self.therm_hottest.InsertItem(self.therm_hottest.GetItemCount(),str(rank))
            values=[row['reference'],f"{row['junction_c']:.5g}",
                    '—' if row.get('rise_above_ambient_k') is None else f"{row['rise_above_ambient_k']:.5g}",
                    '—' if row.get('power_w') is None else f"{row['power_w']:.5g}"]
            for col,value in enumerate(values,1):self.therm_hottest.SetItem(index,col,value)
        self.therm_findings_book.SetPageText(1,f'Inputs to resolve ({len(missing)})')
        self.therm_findings_book.SetPageText(2,f'Hottest known ({len(hottest)})')


    def _thermal_finding_selected(self,event,missing):
        refs=self._thermal_missing_refs if missing else self._thermal_hottest_refs
        if 0<=event.GetIndex()<len(refs):
            reference=refs[event.GetIndex()]
            pair=next((pair for pair in self._thermal_rows if pair[0]['reference']==reference),None)
            if pair and pair[0]['id']!=self._thermal_selected:self._thermal_choose(pair[0]['id'])


    def _populate_thermal_table(self):
        self.therm_table.DeleteAllItems();column,descending=self._thermal_sort
        network={row['reference']:row for row in (self.thermal_bundle.get('thermal_network') or {}).get('components',[])}
        def cells(pair):
            item,row=pair;xy=item.get('position_mm') or [None,None]
            model=network.get(item['reference'],{})
            num=lambda value:'—' if value is None else f'{value:.5g}'
            path=('Board site + RθJB' if self.thermal_bundle.get('calculix_manifest') else
                  'Virtual heatsink' if row.get('heat_path')=='heatsink' else
                  ('RθJA air' if self.thermal_bundle['quick_therm']['environment']=='air' else 'Shared board')) if row else '—'
            return [item['reference'],item.get('side','—'),path,num(row.get('power_w') if row else None),
                    num(row.get('resistance_k_per_w') if row else None),num(row.get('junction_c') if row else None),
                    num(row.get('rise_above_ambient_k') if row else None),num(model.get('board_site_c')),
                    num(model.get('sink_c')),num(model.get('junction_c')),num(xy[0]),num(xy[1]),
                    ('Solved' if row.get('junction_c') is not None else 'Junction unknown · declare RθJB') if row else
                    '; '.join(item.get('issues',[])) or 'Excluded']
        known=[pair for pair in self._thermal_rows if cells(pair)[column]!='—']
        unknown=[pair for pair in self._thermal_rows if cells(pair)[column]=='—']
        known.sort(key=lambda pair:float(cells(pair)[column]) if column in (3,4,5,6,7,8,9,10,11)
                   else cells(pair)[column],reverse=descending)
        self._thermal_rows=known+unknown
        for item,row in self._thermal_rows:
            values=cells((item,row));index=self.therm_table.InsertItem(self.therm_table.GetItemCount(),values[0])
            for col,value in enumerate(values[1:],1):self.therm_table.SetItem(index,col,value)
            if item['id']==self._thermal_selected:self.therm_table.Select(index)


    def _thermal_scale_changed(self,event=None):
        manual=self.therm_scale.GetSelection()==2
        self.therm_scale_min.Enable(manual);self.therm_scale_max.Enable(manual)
        self._draw_thermal()
        if event:event.Skip()


    def _thermal_scene(self):
        return self.thermal_bundle.get('board_scene') or self.inventory.get('board_scene')


    def _thermal_update_layers(self):
        original=self.therm_copper_layer.GetStringSelection()
        scene=self._thermal_scene() or {}
        layers=scene.get('layers',{})
        names=list(dict.fromkeys(layers.values()))
        choices=['Follow view side','All PCB layers',*names]
        self.therm_copper_layer.Set(choices)
        self.therm_copper_layer.SetStringSelection(original if original in choices else choices[0])


    def _thermal_mode_changed(self,event=None):
        self._thermal_default_view=False
        self._draw_thermal()
        if event:event.Skip()


    def _thermal_visible_layers(self):
        scene=self._thermal_scene() or {}
        choice=self.therm_copper_layer.GetStringSelection()
        if choice=='All PCB layers':return None
        mode=self.therm_mode.GetStringSelection()
        layer_name=mode.partition('Layer model: ')[2]
        bottom='Bottom' in mode or layer_name.startswith('B.')
        prefix='B.' if bottom else 'F.'
        if choice=='Follow view side':
            return [int(key) for key,name in scene.get('layers',{}).items()
                    if name.startswith(prefix) or name in ('Edge.Cuts',layer_name)]
        return [int(key) for key,name in scene.get('layers',{}).items()
                if name==choice or name=='Edge.Cuts']


    def _thermal_copper_highlights(self):
        if not self.therm_highlight_copper.GetValue():return (),()
        scene=self._thermal_scene() or {}
        ids={self._thermal_trace_selected} if self._thermal_trace_selected else set()
        nets={self._thermal_trace_net} if self._thermal_trace_net else set()
        if self._thermal_selected and not self._thermal_trace_selected:
            ids.add(self._thermal_selected)
            for primitive in scene.get('primitives',[]):
                if primitive.get('parent_uuid')==self._thermal_selected:
                    ids.add(primitive.get('uuid'))
                    if primitive.get('net'):nets.add(primitive['net'])
        return tuple(ids),tuple(nets)


    def _draw_thermal(self):
        scene=self._thermal_scene()
        if not self.thermal_bundle and not scene:return
        from .thermal_plot import draw_thermal_view
        metric='rise' if self.therm_metric.GetSelection()==1 else 'temperature'
        scale=('shared','visible','manual')[self.therm_scale.GetSelection()]
        try:
            bounds=(float(self.therm_scale_min.GetValue()),float(self.therm_scale_max.GetValue())) if scale=='manual' and self.therm_show_results.GetValue() and self.thermal_bundle else None
            ids,nets=self._thermal_copper_highlights()
            view=self.thermal_bundle.get('board_thermal_view',{})
            frames=self.thermal_bundle.get('thermal_network',{}).get('transient',{}).get('frames',[]) if self.thermal_bundle.get('thermal_network') else []
            self.therm_frame_slider.Enable(bool(frames))
            frame_index=None
            if frames:
                self.therm_frame_slider.SetRange(0,max(1,len(frames)-1))
                frame_index=min(self.therm_frame_slider.GetValue(),len(frames)-1)
                self.therm_frame_label.SetLabel('Time '+str(frames[frame_index].get('time_s','unknown'))+' s')
            else:self.therm_frame_label.SetLabel('Steady state')
            draw_thermal_view(self.therm_figure,view,
                          self.therm_mode.GetStringSelection(),self._thermal_selected,
                          self.thermal_bundle.get('thermal_network'),self.therm_azim.GetValue(),self.therm_elev.GetValue(),
                          metric=metric,ambient_c=self.thermal_bundle.get('quick_therm',{}).get('ambient_c',20),scale=scale,bounds=bounds,
                          pcb_scene=scene,show_board=self.therm_show_board.GetValue(),
                          show_results=self.therm_show_results.GetValue() and bool(self.thermal_bundle),
                          visible_layers=self._thermal_visible_layers(),highlight_ids=ids,highlight_nets=nets,frame_index=frame_index)
        except ValueError as exc:
            self.therm_figure.clear();self.therm_canvas.draw_idle()
            self.therm_view_note.SetLabel('Scale unavailable: '+str(exc));return
        mode=self.therm_mode.GetStringSelection()
        board='board model' in mode.lower() or mode.startswith('Layer model: ') or (mode=='3D overview' and self.thermal_bundle.get('thermal_network'))
        note=('Approximate solved board/layer field · gray markers are navigation only.' if board else
              'Partial junction interpolation · component anchor hull only; not a board surface field.\nBlank regions are unknown · Whole-board study… opens materials and boundaries.' if 'contour' in mode.lower() else
              'Lumped junction estimates · gray markers have unknown temperatures.')
        if not board and mode.endswith('-side map') and self.thermal_bundle:
            from .thermal_plot import default_thermal_mode
            side='bottom' if 'Bottom' in mode else 'top'
            available=default_thermal_mode(view,self.thermal_bundle.get('thermal_network'),side)
            field=view.get('fields_by_side',{}).get(side,view.get('field',{}))
            note+=' · Choose '+available+' for a gradient.' if available!=mode else ' · Point estimates only: '+str(field.get('reason') or 'no supported continuous field.')
        if not self.therm_show_results.GetValue() or not self.thermal_bundle:
            note='Saved PCB geometry · thermal overlay hidden · copper highlights indicate electrical net membership.'
        if scene and scene.get('warnings'):note+=f" · {len(scene['warnings'])} display warning(s)"
        self.therm_view_note.SetLabel(note)
        self.therm_view_note.SetToolTip(note+'\nShared scales compare the same physical quantity across sides/layers. Manual ranges use displayed °C or K units.'+
                                      '\nDisplay geometry tessellation: 0.01 mm; this is not the thermal mesh.\n'+
                                      '\n'.join((scene or {}).get('warnings',[])))
        self.therm_toolbar.update()
        self.therm_canvas.draw_idle()


    def _thermal_sort_clicked(self,event):
        column=event.GetColumn();previous,descending=self._thermal_sort
        self._thermal_sort=(column,not descending if column==previous else column in (3,4,5,6,7,8,9,10,11))
        self._populate_thermal_table()


    def _thermal_choose(self,identifier,from_editor=False):
        for index,(item,row) in enumerate(self._thermal_rows):
            if item['id']==identifier:
                self._thermal_selected=identifier
                self._thermal_trace_selected=None;self._thermal_trace_net=None
                mode=self.therm_mode.GetStringSelection()
                bottom=item.get('side')=='bottom'
                if self._thermal_default_view and mode not in ('3D overview','Temperature chart'):
                    from .thermal_plot import default_thermal_mode
                    self.therm_mode.SetStringSelection(default_thermal_mode(self.thermal_bundle.get('board_thermal_view',{}),
                                                                          self.thermal_bundle.get('thermal_network'),
                                                                          'bottom' if bottom else 'top'))
                elif bottom and mode.startswith('Top'):self.therm_mode.SetStringSelection(mode.replace('Top','Bottom',1))
                elif not bottom and mode.startswith('Bottom'):self.therm_mode.SetStringSelection(mode.replace('Bottom','Top',1))
                elif mode.startswith(('Layer model: F.','Layer model: B.')):
                    layers=(self.thermal_bundle.get('thermal_network') or {}).get('layers',[])
                    if layers:self.therm_mode.SetStringSelection('Layer model: '+layers[-1 if bottom else 0]['name'])
                self.therm_details.ChangeValue(_component_evidence(self.thermal_bundle,item,row))
                self.therm_table.Select(index);self.therm_table.EnsureVisible(index);self._draw_thermal()
                if not from_editor and self._thermal_source_current():self._task(lambda:self._select_thermal_in_editor(identifier),
                    lambda answer:self.therm_status.SetLabel('Selected '+item['reference']+' in PCB Editor; focus '+answer['focus']+'.'))
                return


    def _thermal_table_selected(self,event):
        index=event.GetIndex()
        if 0<=index<len(self._thermal_rows):
            identifier=self._thermal_rows[index][0]['id']
            if identifier!=self._thermal_selected:self._thermal_choose(identifier)


    def _thermal_plot_clicked(self,event):
        if event.button!=1:return
        if getattr(self.therm_toolbar,'mode',None):return
        mode=self.therm_mode.GetStringSelection()
        if not (self.thermal_bundle or self._thermal_scene()) or event.inaxes is None or event.inaxes is not self.therm_figure.axes[0] or event.xdata is None:return
        ax=event.inaxes;points=[]
        if mode=='Temperature chart':
            rows=sorted((item for item in self.thermal_bundle.get('board_thermal_view',{}).get('components',[])
                         if item.get('solved')),key=lambda item:item['junction_c'])
            index=round(event.ydata) if event.ydata is not None else -1
            if 0<=index<len(rows):self._thermal_choose(rows[index]['id'])
            return
        if mode=='3D overview':
            from mpl_toolkits.mplot3d import proj3d
            thickness=self.thermal_bundle.get('board_thermal_view',{}).get('board_thickness_mm') or 1.6
            for item,_ in self._thermal_rows:
                if item.get('position_mm'):
                    x,y=item['position_mm'];z=thickness+.8 if item.get('top_side') else -.8
                    px,py,_=proj3d.proj_transform(x,y,z,ax.get_proj())
                    sx,sy=ax.transData.transform((px,py))
                    points.append(((sx-event.x)**2+(sy-event.y)**2,item['id']))
            if points:
                distance,identifier=min(points)
                if distance<=15**2:self._thermal_choose(identifier)
            return
        for item,_ in self._thermal_rows:
            layer_name=mode.partition('Layer model: ')[2]
            if item.get('position_mm') and (layer_name and not layer_name.startswith(('F.','B.')) or
                item.get('side')==('bottom' if 'Bottom' in mode or layer_name.startswith('B.') else 'top')):
                x,y=ax.transData.transform(item['position_mm']);distance=(x-event.x)**2+(y-event.y)**2
                points.append((distance,item['id']))
        if points:
            distance,identifier=min(points)
            if distance<=14**2:self._thermal_choose(identifier);return
        self._thermal_copper_clicked(event)


    def _thermal_copper_clicked(self,event):
        scene=self._thermal_scene()
        if not scene or not self.therm_show_board.GetValue() or event.ydata is None:return
        from wayricad_runtime.board_render import hit_test
        hits=hit_test(scene,event.xdata,event.ydata,visible_layers=self._thermal_visible_layers())
        if not hits:return
        if not self._archived_result and not self._thermal_source_current():return
        priority={'pad':0,'track':1,'via':2,'zone':3}
        item=min(hits,key=lambda row:priority.get(row['role'],4))
        reference=item.get('reference')
        if reference:
            pair=next((pair for pair in self._thermal_rows if pair[0]['reference']==reference),None)
            if pair:self._thermal_choose(pair[0]['id']);return
        self._thermal_trace_selected=item['uuid'];self._thermal_trace_net=item.get('net')
        layer=scene.get('layers',{}).get(item['layer'],scene.get('layers',{}).get(str(item['layer']),str(item['layer'])))
        self.therm_details.ChangeValue('\n'.join([
            'SAVED PCB COPPER · '+item['role'],
            'UUID: '+item['uuid'],'Electrical net: '+str(item.get('net') or 'unconnected'),
            'Layer: '+layer,'Reference: '+str(reference or '—'),'',
            'Amber highlights show this copper item and its electrical net on visible layers.',
            'Electrical net membership does not establish a thermal contact or an isothermal region.',
            'Display tessellation: 0.01 mm. This geometry is not thermal solver input.']))
        self._draw_thermal()
        self.therm_status.SetLabel('Selected saved '+item['role']+' · '+str(item.get('net') or 'no net')+' · '+layer+'.')


    def _select_thermal_in_editor(self,identifier):
        if self._archived_result:raise ValueError('Archived result cannot navigate the PCB Editor.')
        from .thermal_selection import select_origin_component
        return select_origin_component(self.board_path,identifier,
            expected_sha256=self.thermal_bundle.get('source_sha256'))


    def on_open_3d_webview(self, _event=None):
        if not self.board_path:
            wx.MessageBox('Save or load a board before opening 3D WebView.', 'WayriCAD QuickTherm', wx.OK | wx.ICON_INFORMATION, self)
            return
        try:
            from wayricad_runtime.analysis_results import archive_result
            from wayricad_runtime.webview_3d import open_3d_analysis_window
            payload = archive_result(self.thermal_bundle, 'quick_therm') if self.thermal_bundle.get('quick_therm') else None
            if getattr(self, 'last_transient_result', None):
                if isinstance(payload, dict):
                    payload = dict(payload)
                    payload['transient_study'] = self.last_transient_result
                else:
                    payload = self.last_transient_result
            env_name = self.therm_env.GetStringSelection() if hasattr(self, 'therm_env') else ''
            board_air = self.therm_air_board.GetValue().strip() if hasattr(self, 'therm_air_board') else ''
            sink_air = self.therm_air_sink.GetValue().strip() if hasattr(self, 'therm_air_sink') else ''
            if board_air and sink_air and board_air != sink_air:
                airflow = f'Board {board_air} / Sink {sink_air}'
            else:
                airflow = board_air or sink_air
            ambient = self.therm_ambient.GetValue().strip() if hasattr(self, 'therm_ambient') else ''
            badges = {
                'Environment': env_name,
                'Airflow (m/s)': airflow or 'Natural',
                'Ambient (°C)': ambient,
                'Mode': 'Thermal + Airflow 3D',
            }
            open_3d_analysis_window(self, board_path=self.board_path, result_payload=payload,
                                    title='WayriCAD QuickTherm — 3D KiCad WebView', profile_badges=badges)
        except Exception as exc:
            wx.MessageBox(str(exc), 'WayriCAD QuickTherm 3D WebView', wx.OK | wx.ICON_ERROR, self)

    def _sync_thermal_selection(self,event=None):
        if not self.thermal_bundle:return
        if not self._thermal_source_current():return
        from .thermal_selection import selected_origin_component_ids
        self._task(lambda:selected_origin_component_ids(self.board_path,
            expected_sha256=self.thermal_bundle.get('source_sha256')),
            lambda ids:self._thermal_choose(ids[0],from_editor=True) if ids else self.therm_status.SetLabel('No scoped footprint selected in PCB Editor.'))

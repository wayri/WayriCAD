"""Project-scoped, read-only WayriCAD tools for local MCP clients."""
from __future__ import annotations

import argparse
from collections import OrderedDict
from functools import wraps
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Lock
from typing import Any, Literal
from uuid import uuid4


_MAX_BOARD = 128 * 1024 * 1024
_MAX_RESULT = 64 * 1024 * 1024
_MAX_SETTINGS = 8 * 1024 * 1024
_CACHED_RUNS = 2
_NATIVE_TOOLS = {
    'quick-therm': ['inspect_thermal_board', 'run_thermal', 'probe_thermal'],
    'quick-pi': ['run_pi', 'probe_pi_report'],
    'signal-integrity': ['screen_signal_route'],
    'trace-impedance': ['analyze_trace_route'],
}
_METRICS = Literal['drop', 'voltage', 'density', 'flow', 'loss', 'risk', 'melt', 'resistance', 'voltage_pct', 'drop_pct']


def _number(value, name, low, high):
    if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be a finite number from {low} to {high}.')
    return float(value)


def _text(value, name, limit=256):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f'{name} must be a nonempty string of up to {limit} characters.')
    return value


def _page(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name} must be an integer from {low} to {high}.')
    return value


def _load(path, limit=_MAX_RESULT):
    if path.stat().st_size > limit:
        raise ValueError('JSON input exceeds the configured size limit.')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('JSON input exceeds the configured size limit.')
    from .project_results import _decode

    return _decode(data.removeprefix(b'\xef\xbb\xbf'))


def _sha(path, limit):
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        while block := stream.read(1024 * 1024):
            size += len(block)
            if size > limit:
                raise ValueError(f'{path.suffix} exceeds the saved-source size limit.')
            digest.update(block)
    return digest.hexdigest()


def list_tools(tool: str | None = None) -> dict[str, Any]:
    """Discover suite tools and distinguish MCP operations from CLI discovery."""
    from .tool_cli import catalogue, tool_id
    payload = catalogue()
    only = tool_id(tool) if tool is not None else None
    return {
        'schema': 'wayricad.mcp-catalogue/v1',
        'tools': [
            {**row, 'mcp_operations': list(_NATIVE_TOOLS.get(row['id'], []))}
            for row in payload['tools'] if only is None or row['id'] == only
        ],
        'aliases': payload['aliases'],
    }


class ProjectTools:
    """Operate on saved files in one startup-authorized project root."""

    def __init__(self, project_root, *, timeout=120, native_python=None, worker=None):
        self.root = Path(project_root).expanduser().resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError('Project root must be an existing directory.')
        self.timeout = _number(timeout, 'Timeout in seconds', 1, 300)
        self._python = Path(native_python).expanduser().resolve(strict=True) if native_python else None
        self._worker = worker
        self._jobs = Lock()
        self._runs = OrderedDict()
        self._cache_lock = Lock()

    def _file(self, value, suffix):
        path = Path(_text(value, 'Project path', 4096)).expanduser()
        candidate = (self.root / path).resolve(strict=True)
        if not candidate.is_relative_to(self.root) or not candidate.is_file() or candidate.suffix.lower() != suffix:
            raise ValueError(f'Choose an existing {suffix} file inside the allowed project root.')
        return candidate

    def _fingerprints(self, board):
        paths = (board, board.with_suffix('.kicad_pro'), board.with_suffix('.kicad_dru'))
        hashes = {}
        for path in paths:
            resolved = path.resolve(strict=False)
            if not resolved.is_relative_to(self.root):
                raise ValueError('Saved board or rule sidecar resolves outside the allowed project root.')
            if path.exists() and not path.is_file():
                raise ValueError('Saved board sidecars must be regular files.')
            hashes[str(path)] = _sha(resolved, _MAX_BOARD if path == board else _MAX_SETTINGS) if path.is_file() else None
        return hashes

    def _evidence(self, board, fingerprints):
        return {Path(path).relative_to(self.root).as_posix(): digest for path, digest in fingerprints.items()
                if path == str(board) or digest is not None}

    def _native_worker(self, operation, request):
        from .analysis_process import wait_for_worker, worker_options, stop_worker
        from .runtime_setup import child_environment, native_python

        native = self._python or native_python()
        if not native:
            raise RuntimeError('Configure KiCad 10 native Python or supply --native-python at server startup.')
        script = Path(__file__).with_name('mcp_worker.py')
        command = [str(native), '-I', '-B', str(script)]
        with tempfile.TemporaryDirectory(prefix='wayricad-mcp-') as folder:
            source = Path(folder)/'input.json'
            target = Path(folder)/'output.json'
            source.write_text(json.dumps({'operation': operation, 'request': request}, allow_nan=False), encoding='utf-8')
            environment = child_environment()
            for key in ('KICAD_API_SOCKET', 'KICAD_API_TOKEN', 'KICAD_TOKEN'):
                environment.pop(key, None)
            try:
                from anyio.from_thread import check_cancelled
            except ImportError:
                check_cancelled = None

            def cancelled():
                if check_cancelled:
                    try:
                        check_cancelled()
                    except RuntimeError:
                        # Direct callers need no AnyIO worker token.
                        pass
                return False

            process = subprocess.Popen(
                [*command, str(source), str(target)],
                env=environment, cwd=folder, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **worker_options())
            try:
                wait_for_worker(process, self.timeout, cancelled=cancelled,
                                cancel_message='MCP analysis cancelled.',
                                timeout_message='Native analysis exceeded the MCP time budget.')
            finally:
                if process.poll() is None:
                    stop_worker(process)
            if not target.is_file():
                raise RuntimeError('Native analysis produced no result. Check the prepared KiCad interpreter.')
            result = _load(target)
            if process.returncode or 'error' in result:
                raise RuntimeError(str(result.get('error', 'Native analysis failed.'))[:1000])
            return result

    def _analyze(self, board_path, operation, request):
        board = self._file(board_path, '.kicad_pcb')
        if not self._jobs.acquire(blocking=False):
            raise RuntimeError('A native analysis is already running on this server.')
        try:
            before = self._fingerprints(board)
            payload = {'board_path': str(board), 'source_fingerprints': before,
                       'expected_source_sha256': before[str(board)], **request}
            result = (self._worker or self._native_worker)(operation, payload)
            if self._fingerprints(board) != before:
                raise ValueError('Saved board or project rules changed during analysis. Rerun against the new revision.')
            if not isinstance(result, dict) or 'error' in result:
                raise RuntimeError('Native analysis did not return a readable report.')
        finally:
            self._jobs.release()
        return board, before, result

    def inspect_thermal_board(self, board_path: str, reference_prefix: str = '',
                              offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """Read saved footprints, thermal input fields, and fixed-temperature regions."""
        _page(offset, 'Offset', 0, 1_000_000)
        _page(limit, 'Page size', 1, 100)
        if reference_prefix:
            _text(reference_prefix, 'Reference prefix')
        board, hashes, result = self._analyze(board_path, 'thermal', {'action': 'inspect'})
        rows = [row for row in result['components']
                if row['reference'].casefold().startswith(reference_prefix.casefold())]
        return {'schema': 'wayricad.mcp-thermal-board/v1', 'source': self._evidence(board, hashes),
                'components': rows[offset:offset+limit], 'total_matching_components': len(rows),
                'offset': offset, 'thermal_stackup': result['thermal_stackup'],
                'field_names': result['field_names'][:100], 'layers': result['layers'],
                'fixed_zone_candidates': result.get('fixed_zone_candidates', [])[:100],
                'fixed_zone_count': len(result.get('fixed_zone_candidates', [])),
                'mounting_hole_candidates': result.get('mounting_holes', [])[:100]}

    def run_thermal(self, board_path: str, components: dict[str, dict],
                    ambient_c: float, dielectric_k_w_mk: float, board_h_w_m2k: float,
                    board_emissivity: float, via_plating_mm: float, grid_cells: int = 32,
                    copper_k_w_mk: float = 385.) -> dict[str, Any]:
        """Solve steady multilayer QuickTherm with explicit power, materials and cooling."""
        if not isinstance(components, dict) or not 1 <= len(components) <= 32:
            raise ValueError('Supply 1–32 powered footprint references and their explicit parameters.')
        manual, limits = {}, {}
        for ref, values in components.items():
            _text(ref, 'Footprint reference', 64)
            if not isinstance(values, dict) or set(values) - {'power_w', 'theta_jb_k_per_w', 'maximum_c'}:
                raise ValueError('Component input needs power_w, optional theta_jb_k_per_w and maximum_c.')
            manual[ref] = {'power_w': _number(values.get('power_w'), f'{ref} power (W)', 0, 1000)}
            if 'theta_jb_k_per_w' in values:
                manual[ref]['theta_jb_k_per_w'] = _number(values['theta_jb_k_per_w'], f'{ref} RθJB (K/W)', 0, 1e5)
            if 'maximum_c' in values:
                limits[ref] = {'maximum_c': _number(values['maximum_c'], f'{ref} maximum °C', -273.15, 1500)}
        if not any(row['power_w'] for row in manual.values()):
            raise ValueError('At least one component must dissipate positive power.')
        request = {
            'action': 'quick_therm', 'input_mode': 'manual', 'board_power_only': True,
            'environment': 'air', 'thermal_model_kind': 'multilayer',
            'ambient_c': _number(ambient_c, 'Ambient (°C)', -100, 400),
            'references': sorted(manual), 'manual_values': manual, 'manual_temperature_limits': limits,
            'thermal_network_settings': {
                'dielectric_k_w_mk': _number(dielectric_k_w_mk, 'Laminate conductivity (W/m/K)', 0.01, 100),
                'copper_k_w_mk': _number(copper_k_w_mk, 'Copper conductivity (W/m/K)', 1, 1000),
                'board_h_w_m2k': _number(board_h_w_m2k, 'Convection (W/m²/K)', 0, 1000),
                'board_emissivity': _number(board_emissivity, 'Emissivity', 0, 1),
                'via_plating_mm': _number(via_plating_mm, 'Via plating (mm)', 0.001, 1),
                'grid_cells_long_axis': _page(grid_cells, 'Grid cells', 24, 80),
            },
        }
        if not (board_h_w_m2k or board_emissivity):
            raise ValueError('An air model without fixtures needs nonzero convection or radiation.')
        board, hashes, result = self._analyze(board_path, 'thermal', request)
        if result.get('source_sha256') != hashes[str(board)]:
            raise ValueError('The thermal result does not match the current source PCB.')
        run_id = uuid4().hex
        with self._cache_lock:
            self._runs[run_id] = (board, hashes, result)
            while len(self._runs) > _CACHED_RUNS:
                self._runs.popitem(last=False)
        network = result.get('thermal_network') or {}
        return {'schema': 'wayricad.mcp-thermal-run/v1', 'run_id': run_id,
                'source': self._evidence(board, hashes),
                'components': network.get('components', []), 'heat_balance': network.get('heat_balance'),
                'temperature_limits': result.get('temperature_limits'),
                'settings': request['thermal_network_settings'],
                'assumptions': network.get('assumptions', [])}

    def probe_thermal(self, board_path: str, run_id: str | None = None,
                      report_path: str | None = None, reference: str | None = None,
                      x_mm: float | None = None, y_mm: float | None = None,
                      side: Literal['top', 'bottom'] = 'top', frame: int | None = None,
                      layer: str | None = None) -> dict[str, Any]:
        """Read an exact footprint or board-surface sample from a matching solved snapshot."""
        if bool(run_id) == bool(report_path):
            raise ValueError('Specify exactly one thermal run_id or saved report_path.')
        if reference is not None and (x_mm is not None or y_mm is not None):
            raise ValueError('Specify either a component reference or a complete XY probe.')
        board = self._file(board_path, '.kicad_pcb')
        before = self._fingerprints(board)
        if run_id:
            if not re.fullmatch('[0-9a-f]{32}', run_id):
                raise ValueError('Invalid thermal run ID.')
            with self._cache_lock:
                record = self._runs.get(run_id)
                if record is None:
                    raise ValueError('Thermal run not retained. Rerun the study or choose a saved report.')
                self._runs.move_to_end(run_id)
            source, fingerprints, result = record
            if source != board or fingerprints != before:
                raise ValueError('The retained thermal run belongs to a different saved board revision.')
        else:
            result = self._read_report(report_path, board, before, thermal=True)
        view = result.get('board_thermal_view')
        network = result.get('thermal_network')
        if not isinstance(view,dict) or not isinstance(network,dict):
            raise ValueError('This thermal result has no physical board field.')
        from quick_therm_plugin.thermal_review import cursor_readout, transient_frame_network

        if frame is not None:
            frames = (network.get('transient') or {}).get('frames') or []
            _page(frame, 'Frame index', 0, len(frames)-1)
            network = transient_frame_network(network, frame)
        if reference is not None:
            _text(reference, 'Footprint reference', 64)
            matches = [part for part in view.get('components', []) if part.get('reference') == reference]
            if len(matches) != 1:
                raise ValueError('The saved result must identify one footprint with this reference.')
            footprint = matches[0]
            x_mm, y_mm = footprint['position_mm']
            side = footprint['side']
        if side not in ('top', 'bottom'):
            raise ValueError('Use top or bottom for the board surface.')
        x = _number(x_mm, 'X (mm)', -1e5, 1e5)
        y = _number(y_mm, 'Y (mm)', -1e5, 1e5)
        if layer is not None:
            _text(layer, 'Thermal layer', 64)
        probe = cursor_readout(view, network, x, y, side, layer=layer,
                               component_id=footprint['id'] if reference is not None else None,
                               limits=result.get('temperature_limits'))
        component = probe.get('component')
        if self._fingerprints(board) != before:
            raise ValueError('Saved board or project rules changed during the probe.')
        return {'schema': 'wayricad.mcp-thermal-probe/v1', 'source': self._evidence(board, before),
                'board_surface': probe, 'component': component, 'time_s': network.get('display_time_s'),
                'revision_scope': 'retained board and rule hashes' if run_id else 'saved report PCB hash'}

    def _read_report(self, report_path, board, fingerprints, *, thermal=False):
        result = _load(self._file(report_path, '.json'))
        geometry = result.get('geometry')
        report_sha = result.get('source_sha256') or (geometry.get('source_sha256') if isinstance(geometry,dict) else None)
        if report_sha != fingerprints[str(board)]:
            raise ValueError('The saved report does not match the current PCB SHA-256.')
        # Reports need the PCB match even if they did not retain project sidecars.
        source = result.get('source_fingerprints')
        if source is not None and source != fingerprints:
            raise ValueError('Saved report rule fingerprints differ from the current project revision.')
        if thermal and not isinstance(result.get('quick_therm'), dict):
            raise ValueError('Choose a complete QuickTherm result JSON.')
        return result

    def run_pi(self, board_path: str, net: str, source: str, source_voltage_v: float,
               loads_a: dict[str, float], mesh_edge_mm: float = .5,
               plating_mm: float = .025, copper_temperature_c: float = 20.,
               mesh_backend: Literal['auto', 'vtk', 'gmsh'] = 'auto') -> dict[str, Any]:
        """Solve saved one-net 2.5D DC copper with constant-current sinks and an ideal external return."""
        if not isinstance(loads_a, dict) or not 1 <= len(loads_a) <= 16:
            raise ValueError('Supply 1–16 distinct sink terminals and their currents in amperes.')
        source = _text(source, 'Source terminal', 128)
        if source in loads_a:
            raise ValueError('The source cannot also be a sink.')
        if mesh_backend not in ('auto', 'vtk', 'gmsh'):
            raise ValueError('Choose an available 2.5D mesh backend.')
        request = {
            'action': 'solve', 'net': _text(net, 'Exact net name', 512),
            'source_terminal': source,
            'source_voltage': _number(source_voltage_v, 'Source voltage (V)', .001, 5000),
            'sinks': [{'terminal': _text(terminal, 'Sink terminal', 128),
                       'current_A': _number(amps, 'Sink current (A)', 1e-9, 1000)}
                      for terminal, amps in loads_a.items()],
            'model_dimension': '2.5d', 'mesh_backend': mesh_backend, 'max_cells': 100_000,
            'edge_mm': _number(mesh_edge_mm, 'Mesh edge (mm)', .05, 5.),
            'plating_mm': _number(plating_mm, 'Plating (mm)', .001, 1.),
            'options': {'temperature_c': _number(copper_temperature_c, 'Copper temperature (°C)', -100, 400)},
        }
        board, hashes, output = self._analyze(board_path, 'pi', request)
        if output['geometry'].get('source_sha256') != hashes[str(board)]:
            raise ValueError('The PI result does not match the current source PCB.')
        result = output['result']
        summary = {key: value for key, value in result.items() if not isinstance(value, (list, dict))}
        return {'schema': 'wayricad.mcp-pi-run/v1', 'source': self._evidence(board, hashes),
                'net': net, 'source_terminal': source, 'source_voltage_v': source_voltage_v,
                'mesh_cell_count': len(output['mesh']['triangles']), 'settings': {
                    'mesh_edge_mm': mesh_edge_mm, 'plating_mm': plating_mm,
                    'copper_temperature_c': copper_temperature_c, 'mesh_backend': mesh_backend},
                'sinks': result['sinks'], 'summary': summary, 'feasibility': result.get('feasibility'),
                'return_model': 'ideal external return; no board return solved'}

    def probe_pi_report(self, board_path: str, report_path: str, layer: str, x_mm: float, y_mm: float,
                        metric: _METRICS = 'density') -> dict[str, Any]:
        """Read a saved Quick PI triangle or barrel at board coordinates."""
        board = self._file(board_path, '.kicad_pcb')
        before = self._fingerprints(board)
        result = self._read_report(report_path, board, before)
        x = _number(x_mm, 'X (mm)', -1e5, 1e5)
        y = _number(y_mm, 'Y (mm)', -1e5, 1e5)
        from quick_pi_plugin.report import METRICS, probe_result

        if metric not in METRICS:
            raise ValueError('Choose a supported Quick PI metric.')
        geometry = result.get('geometry') or result.get('mesh', {}).get('geometry') or {}
        matches = [row for row in geometry.get('layers', []) if layer in (str(row['id']),row.get('name'))]
        if len(matches) != 1 or not isinstance(result.get('mesh'),dict):
            raise ValueError('Choose one layer from the report and supply a complete PI mesh result.')
        record = probe_result(result, matches[0]['id'], x, y, metric)
        if self._fingerprints(board) != before:
            raise ValueError('Saved board or project rules changed during the probe.')
        return {'schema': 'wayricad.mcp-pi-probe/v1', 'source': self._evidence(board, before),
                'record': record, 'status': 'SAMPLE' if record else 'NO_COPPER_AT_POINT',
                'revision_scope': 'saved report PCB hash'}

    def _route(self, operation, board_path, net, start, end, reference, frequency_mhz):
        request = {key: _text(value, key, 512) for key, value in
                   [('net',net),('start',start),('end',end),('reference',reference)]}
        if start == end:
            raise ValueError('Choose different origin and destination terminals.')
        request['frequency_mhz'] = _number(frequency_mhz, 'Frequency (MHz)', 0.001, 1e6)
        board, hashes, result = self._analyze(board_path, operation, request)
        return {'schema': 'wayricad.mcp-route/v1', 'source': self._evidence(board, hashes), 'result': result}

    def screen_signal_route(self, board_path: str, net: str, start: str, end: str,
                            reference: str = 'Auto', frequency_mhz: float = 100.) -> dict[str, Any]:
        """Run a Quick SI saved-board endpoint screen with explicit REF.PAD terminals."""
        return self._route('signal', board_path, net, start, end, reference, frequency_mhz)

    def analyze_trace_route(self, board_path: str, net: str, start: str, end: str,
                            reference: str = 'Auto', frequency_mhz: float = 100.) -> dict[str, Any]:
        """Run Trace RLC on a saved route and return skin, reference and via model evidence."""
        return self._route('trace', board_path, net, start, end, reference, frequency_mhz)


def _public(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (OSError, KeyError, TypeError, ValueError, RuntimeError, TimeoutError, ImportError) as exc:
            if isinstance(exc, OSError) and not isinstance(exc, TimeoutError):
                error = 'Saved project file access failed inside the configured scope.'
            elif isinstance(exc, (KeyError, TypeError)):
                error = 'The request or saved result has an invalid field.'
            else:
                error = str(exc)[:1000]
            return {'schema': 'wayricad.mcp-error/v1', 'status': 'ERROR', 'error': error}
    return call


def create_server(project_root, *, timeout=120, native_python=None):
    try:
        from mcp.server import MCPServer
        from mcp.types import ToolAnnotations
    except ImportError as exc:
        raise RuntimeError('Install the optional MCP SDK in a Python 3.11+ environment: wayricad[mcp].') from exc

    tools = ProjectTools(project_root, timeout=timeout, native_python=native_python)
    server = MCPServer('WayriCAD Project Analysis', instructions=(
        'Read-only inspection of saved KiCad projects. Use list_tools to discover GUI/CLI guidance. '
        'Choose exact board, layer, terminal or component identities from saved project data.'))
    annotations = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    for function in (list_tools, tools.inspect_thermal_board, tools.run_thermal,
                     tools.probe_thermal, tools.run_pi, tools.probe_pi_report,
                     tools.screen_signal_route, tools.analyze_trace_route):
        server.tool(annotations=annotations)(_public(function))
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', required=True, type=Path)
    parser.add_argument('--native-python', type=Path, help='Prepared KiCad 10 Python if automatic discovery is unsuitable.')
    parser.add_argument('--timeout', type=float, default=120, help='Maximum time per native call, up to 300 seconds.')
    args = parser.parse_args(argv)
    try:
        server = create_server(args.project_root, timeout=args.timeout, native_python=args.native_python)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f'{exc}\n')
    server.run()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

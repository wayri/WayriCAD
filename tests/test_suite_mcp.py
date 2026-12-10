import hashlib
import json
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, get_type_hints

import pytest

from wayricad_runtime.mcp_server import ProjectTools, create_server, list_tools


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    board = root / 'example.kicad_pcb'
    board.write_text('(kicad_pcb fixture)', encoding='utf-8')
    return root, board


def test_catalogue_has_aliases_and_distinguishes_available_mcp_tools():
    rows = {row['id']: row for row in list_tools()['tools']}
    assert len(rows) >= 27
    assert list_tools('quick-si')['tools'] == [rows['signal-integrity']]
    assert rows['quick-therm']['mcp_operations'] == ['inspect_thermal_board', 'run_thermal', 'probe_thermal']
    assert rows['fanout-generator']['mcp_operations'] == []


def test_mcp_registers_typed_read_only_tools(monkeypatch, project):
    class MockServer:
        def __init__(self, name, instructions):
            self.tools = {}

        def tool(self, *, annotations):
            def register(func):
                self.tools[func.__name__] = func, annotations
                return func
            return register

    sdk = ModuleType('mcp')
    server_module = ModuleType('mcp.server')
    server_module.MCPServer = MockServer
    types_module = ModuleType('mcp.types')
    types_module.ToolAnnotations = SimpleNamespace
    for module in (sdk, server_module, types_module):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    server = create_server(project[0])
    assert set(server.tools) == {
        'list_tools', 'inspect_thermal_board', 'run_thermal', 'probe_thermal',
        'run_pi', 'probe_pi_report', 'screen_signal_route', 'analyze_trace_route',
    }
    assert all(hints.read_only_hint and not hints.open_world_hint for _, hints in server.tools.values())
    assert all(get_type_hints(handler)['return'] == dict[str, Any] for handler, _ in server.tools.values())
    assert server.tools['list_tools'][0]('not-registered')['status'] == 'ERROR'


def test_paths_and_wrong_revision_do_not_reach_engines(project):
    root, board = project
    outside = root.parent / 'private.kicad_pcb'
    outside.write_text(board.read_text(encoding='utf-8'), encoding='utf-8')

    def unexpected(*_):
        pytest.fail('Unsafe request reached a native worker')

    tools = ProjectTools(root, worker=unexpected)
    with pytest.raises(ValueError, match='allowed project root'):
        tools.inspect_thermal_board('../private.kicad_pcb')
    (root / 'report.json').write_text(json.dumps({'source_sha256': '0' * 64}), encoding='utf-8')
    with pytest.raises(ValueError, match='does not match'):
        tools.probe_pi_report(board.name, 'report.json', 'F.Cu', 0., 0.)


def test_route_discards_result_when_rules_change(project):
    root, board = project

    def analyze(operation, request):
        assert operation == 'signal'
        assert request['net'] == 'PWR'
        assert request['expected_source_sha256'] == hashlib.sha256(board.read_bytes()).hexdigest()
        board.with_suffix('.kicad_dru').write_text('(version 1)', encoding='utf-8')
        return {'verdict': 'SCREENED'}

    tools = ProjectTools(root, worker=analyze)
    with pytest.raises(ValueError, match='changed during analysis'):
        tools.screen_signal_route(board.name, 'PWR', 'J1.1', 'U1.1')
    assert not tools._jobs.locked()


def test_thermal_requires_reviewed_source_and_field_dict(project):
    root, board = project

    def solve(operation, request):
        assert operation == 'thermal'
        assert request['manual_values']['U1']['theta_jb_k_per_w'] == 10
        return {'source_sha256': request['expected_source_sha256'],
                'thermal_network': {'components': [{'reference': 'U1', 'power_w': .25}]},
                'board_thermal_view': {'components': []}}

    tools = ProjectTools(root, worker=solve)
    settings = (25., .30, 8., .85, .025)
    result = tools.run_thermal(board.name, {'U1': {'power_w': .25, 'theta_jb_k_per_w': 10}}, *settings)
    assert result['components'] == [{'reference': 'U1', 'power_w': .25}]
    with pytest.raises(ValueError, match='different saved board revision'):
        board.write_text('(kicad_pcb edited)', encoding='utf-8')
        tools.probe_thermal(board.name, run_id=result['run_id'], x_mm=1., y_mm=1.)
    with pytest.raises(ValueError, match='Grid cells'):
        tools.run_thermal(board.name, {'U1': {'power_w': .25}}, *settings, grid_cells=23)


def test_pi_probe_uses_contained_triangle(project):
    pytest.importorskip('numpy')
    root, board = project
    data = {
        'source_sha256': hashlib.sha256(board.read_bytes()).hexdigest(),
        'geometry': {'net': 'PWR', 'layers': [{'id': 0, 'name': 'F.Cu'}]},
        'mesh': {'points_mm': [[0, 0], [1, 0], [0, 1]], 'triangles': [[0, 1, 2]], 'triangle_layer': [0]},
        'result': {'cell_J_A_mm2': [[3., 4.]], 'cell_power_W': [.01],
                   'cell_centroid_mm': [[1/3, 1/3]], 'cell_thermal': [{}]},
    }
    (root / 'pi.json').write_text(json.dumps(data), encoding='utf-8')
    tools = ProjectTools(root)
    assert tools.probe_pi_report(board.name, 'pi.json', 'F.Cu', 2., 2.)['status'] == 'NO_COPPER_AT_POINT'

    hit = tools.probe_pi_report(board.name, 'pi.json', 'F.Cu', .2, .2)
    assert hit['status'] == 'SAMPLE'
    assert hit['record']['value'] == 5.
    assert hit['record']['net'] == 'PWR'


def test_saved_report_rejects_duplicate_json_fields(project):
    root, board = project
    (root / 'pi.json').write_text('{"geometry": {}, "geometry": {}}', encoding='utf-8')
    with pytest.raises(ValueError, match='duplicate JSON keys'):
        ProjectTools(root).probe_pi_report(board.name, 'pi.json', 'F.Cu', 0., 0.)


def test_pi_solve_reuses_bounded_single_net_model(project):
    root, board = project

    def solve(operation, request):
        assert operation == 'pi'
        assert request['model_dimension'] == '2.5d'
        assert request['max_cells'] == 100_000
        assert request['sinks'] == [{'terminal': 'J2.1', 'current_A': .1},
                                    {'terminal': 'J2.2', 'current_A': .15}]
        return {'geometry': {'source_sha256': request['expected_source_sha256']},
                'mesh': {'triangles': [[0, 1, 2]]},
                'result': {'sinks': [{'label': 'J2.1'}, {'label': 'J2.2'}],
                           'cell_J_A_mm2': [[3, 4]]}}

    tools = ProjectTools(root, worker=solve)
    result = tools.run_pi(board.name, 'PWR', 'J1.1', 1.8, {'J2.1': .1, 'J2.2': .15})
    assert result['mesh_cell_count'] == 1
    assert 'no board return solved' in result['return_model']
    assert 'cell_J_A_mm2' not in result['summary']
    with pytest.raises(ValueError, match='cannot also be a sink'):
        tools.run_pi(board.name, 'PWR', 'J1.1', 1.8, {'J1.1': .1})
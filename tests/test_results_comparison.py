from copy import deepcopy
import json
from pathlib import Path

import pytest

from wayricad_runtime.results_comparison import compare_runs


def saved(name):
    path = Path(__file__).resolve().parents[1] / 'docs/examples/pocket-kivi' / (name + '.pocket-kivi.json')
    bundle = json.loads(path.read_bytes())
    return dict(bundle=bundle, receipt=dict(plugin=name.removesuffix('-transient'),
                source_path=bundle['source_path'], source_sha256=bundle['source_sha256'], source_state='current'))


@pytest.mark.parametrize('name', ['quick-pi', 'quick-si', 'quick-therm', 'quick-therm-transient'])
def test_comparison_has_zero_delta_for_identical_runs_and_rejects_unverified(name):
    a = saved(name)
    b = deepcopy(a)
    _, rows = compare_runs(a, b)
    assert rows and all(row[-1] == 0 for row in rows)
    assert a == b
    b['receipt']['source_sha256'] = None
    with pytest.raises(ValueError, match='verified'):
        compare_runs(a, b)


def test_dc_detects_changed_group_and_reports_revision_and_missing_data():
    a = saved('quick-pi')
    b = deepcopy(a)
    b['receipt'].update(source_sha256='a' * 64, source_state='stale')
    b['bundle']['result']['voltage_drop_V'] += .001
    b['bundle']['result']['conductor_power_W'] = None
    message, rows = compare_runs(a, b)
    assert 'digest changed' in message and 'stale' in message
    values = {row[0]: row[1:] for row in rows}
    assert values['Voltage drop'][0] == 'mV'
    assert values['Voltage drop'][-1] == pytest.approx(1)
    assert values['Copper loss'][-2:] == (None, None)
    b['bundle']['terminal_units']['loads'][0]['terminals'].append('extra-pad')
    with pytest.raises(ValueError, match='groups'):
        compare_runs(a, b)


def test_si_preserves_direction_and_frequency():
    a = saved('quick-si')
    b = deepcopy(a)
    b['bundle']['delay_ns'] += .05
    assert next(r for r in compare_runs(a, b)[1] if r[0] == 'One-way delay')[-1] == pytest.approx(50)
    b['bundle']['inputs']['frequency_mhz'] += 10
    with pytest.raises(ValueError, match='frequencies'):
        compare_runs(a, b)
    b = deepcopy(a)
    binding = b['bundle']['endpoint_bindings']
    binding['source'], binding['sink'] = binding['sink'], binding['source']
    with pytest.raises(ValueError, match='bindings'):
        compare_runs(a, b)


def test_thermal_requires_same_frame_time_and_unambiguous_component_identity():
    a = saved('quick-therm-transient')
    b = deepcopy(a)
    b['bundle']['thermal_network']['transient']['frames'][-1]['time_s'] += 1
    with pytest.raises(ValueError, match='time points'):
        compare_runs(a, b)
    a = saved('quick-therm')
    b = deepcopy(a)
    parts = b['bundle']['thermal_network']['components']
    parts.append(parts[0])
    with pytest.raises(ValueError, match='Ambiguous'):
        compare_runs(a, b)


def test_voltage_margins_and_transient_overshoot():
    a = saved('quick-pi')
    b = deepcopy(a)
    sink = b['bundle']['result']['sinks'][0]
    sink['min_voltage_V'] = sink['voltage_V'] + .005
    rows = compare_runs(a, b)[1]
    assert next(r for r in rows if r[0].endswith(' min margin'))[3] == pytest.approx(-5)
    a = saved('quick-therm-transient')
    b = deepcopy(a)
    frames = b['bundle']['thermal_network']['transient']['frames']
    frames[1]['temperatures_c'][0] = 200
    values = {r[0]: r[3] for r in compare_runs(a, b)[1]}
    assert values['Peak across saved frames'] == 200
    assert values['First sampled peak time'] == frames[1]['time_s']
    frames[1]['time_s'] = frames[0]['time_s']
    with pytest.raises(ValueError, match='unordered'):
        compare_runs(a, b)

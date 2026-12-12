"""Read-only comparisons of certified saved runs. No solver or editor dependencies."""
import math


def _number(value, scale=1):
    if type(value) not in (float, int):
        return None
    try:
        value = float(value) * scale
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _identity(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Missing model, endpoint or scope identity.')
    return value


def _index(entries, field):
    result = {}
    for entry in entries:
        key = _identity(entry[field])
        if key in result:
            raise ValueError(f'Ambiguous {field} {key}.')
        result[key] = entry
    if not result:
        raise ValueError('No endpoints to compare.')
    return result


def _pads(values):
    keys = tuple(sorted(_identity(item) for item in values))
    if not isinstance(values, list) or not keys or len(set(keys)) != len(keys):
        raise ValueError('Missing or ambiguous pad membership.')
    return keys


def _extract(plugin, bundle):
    metrics = {}

    def add(data, field, name, unit, scale=1, member=None):
        metrics[member, field] = (name, unit, _number(data.get(field), scale))

    if plugin == 'quick-pi':
        units, dc = bundle['terminal_units'], bundle['result']
        if dc.get('frequency_dependent'):
            raise ValueError('Select a DC run.')
        net = _identity(bundle['request']['net'])
        model = _identity(dc['model'])
        source = _pads(units['source_terminals'])
        groups = _index(units['loads'], 'id')
        sinks = _index(dc['sinks'], 'id')
        if groups.keys() != sinks.keys():
            raise ValueError('Unmatched DC load groups.')
        add(dc, 'source_voltage_V', 'Source voltage', 'V')
        add(dc, 'source_current_A', 'Source current', 'A')
        add(dc, 'voltage_drop_V', 'Voltage drop', 'mV', 1000)
        add(dc, 'conductor_power_W', 'Copper loss', 'mW', 1000)
        add(dc, 'via_power_W', 'Via loss', 'mW', 1000)
        add(dc, 'planar_power_W', 'Planar copper loss', 'mW', 1000)
        add(dc, 'component_power_W', 'Component loss', 'mW', 1000)
        add(dc, 'max_current_density_A_mm2', 'Peak current density', 'A/mm²')
        add(dc, 'current_balance_error_A', 'Current imbalance', 'mA', 1000)
        members = set(source)
        for key, sink in sinks.items():
            pads = _pads(groups[key]['terminals'])
            if members.intersection(pads):
                raise ValueError('Overlapping DC terminal groups.')
            members.update(pads)
            label = _identity(sink['label'])
            add(sink, 'current_A', label + ' current', 'A', member=pads)
            add(sink, 'voltage_V', label + ' voltage', 'V', member=pads)
            add(sink, 'voltage_drop_V', label + ' drop', 'mV', 1000, pads)
            voltage = _number(sink.get('voltage_V'))
            for side, sign in (('min', 1), ('max', -1)):
                bound = _number(sink.get(side + '_voltage_V'))
                margin = None if voltage is None or bound is None else sign * (voltage - bound)
                field = side + '_margin'
                add({field: margin}, field, f'{label} {side} margin', 'mV', 1000, pads)
        return (model, net, source), f'{net} · {model}', metrics

    if plugin == 'quick-si':
        if bundle['status'] != 'SCREENED' or bundle.get('blockers'):
            raise ValueError('Choose two screened SI routes without blockers.')
        binding, path = bundle['endpoint_bindings'], bundle['path']
        route = tuple(_identity(binding[k]) for k in ('net_name', 'source', 'sink'))
        if route != (path['net_name'], path['start_pad'], path['end_pad']):
            raise ValueError('SI endpoint bindings disagree with the measured route.')
        frequency = _number(bundle['inputs']['frequency_mhz'])
        if frequency is None:
            raise ValueError('Missing SI frequency.')
        add(path, 'length_mm', 'Route length', 'mm')
        add(path, 'via_count', 'Vias', 'count')
        add(path, 'average_width_mm', 'Average width', 'mm')
        add(path, 'layer_changes', 'Layer changes', 'count')
        add(bundle, 'delay_to_rise_ratio', 'Delay / rise time', 'ratio')
        add(bundle, 'series_match_candidate_ohm', 'Series match candidate', 'Ω')
        add(bundle, 'first_load_step_per_source_step', 'First load step / source step', 'ratio')
        add(bundle, 'delay_ns', 'One-way delay', 'ps', 1000)
        add(bundle, 'round_trip_ns', 'Round trip', 'ps', 1000)
        add(bundle, 'electrical_length_deg', 'Electrical length', '°')
        add(bundle, 'z0_ohm', 'Line impedance', 'Ω')
        add(bundle, 'source_reflection', 'Source reflection', 'ratio')
        add(bundle, 'load_reflection', 'Load reflection', 'ratio')
        for field, name, unit in [('rise_ns', 'Rise time', 'ns'), ('source_ohm', 'Driver', 'Ω'),
                                  ('load_ohm', 'Receiver', 'Ω'), ('assumed_epsilon_eff', 'Effective permittivity', 'ratio')]:
            add(bundle['inputs'], field, name, unit)
        info = f'{route[0]} · {route[1]} → {route[2]} · {frequency:g} MHz · screening only'
        return (route, frequency, _identity(bundle['delay_source']), _identity(bundle['z0_source'])), info, metrics

    if plugin == 'quick-therm':
        network = bundle['thermal_network']
        if network['status'] != 'converged':
            raise ValueError('Only converged thermal networks can be compared.')
        model = _identity(network['model'])
        components = _index(network['components'], 'reference')
        transient = network.get('transient')
        if transient is not None:
            if transient['status'] != 'completed':
                raise ValueError('Incomplete transient.')
            peak = peak_time = previous = None
            for frame in transient['frames']:
                stamp = _number(frame['time_s'])
                values = frame['temperatures_c']
                if (stamp is None or stamp < 0 or (previous is not None and stamp <= previous)
                        or not values or any(_number(v) is None for v in values)):
                    raise ValueError('Incomplete or unordered thermal frames.')
                previous = stamp
                hottest = max(values)
                if peak is None or hottest > peak:
                    peak, peak_time = hottest, stamp
            add({'maximum': peak}, 'maximum', 'Peak across saved frames', '°C')
            add({'when': peak_time}, 'when', 'First sampled peak time', 's')
            final = transient['frames'][-1]
            time = _number(final['time_s'])
            values = final['temperatures_c']
            add({'peak': max(values)}, 'peak', 'Final frame peak', '°C')
            add(transient, 'max_energy_residual_w', 'Maximum energy residual', 'mW', 1000)
            return (model, _identity(transient['model']), time, frozenset(components), tuple(f['time_s'] for f in transient['frames'])), f'Transient · final frame {time:g} s', metrics
        add(network, 'ambient_c', 'Ambient', '°C')
        for ref, part in components.items():
            add(part, 'power_w', ref + ' dissipation', 'W', member=ref)
            add(part, 'board_site_c', ref + ' board site', '°C', member=ref)
            add(part, 'source_peak_c', ref + ' source peak', '°C', member=ref)
            add(part, 'junction_peak_proxy_c', ref + ' junction proxy', '°C', member=ref)
        return (model,), model, metrics
    raise ValueError('This plugin does not support run comparison.')


def compare_runs(baseline, opened):
    """Return display context and named values in baseline, open, delta order."""
    a, b = baseline['receipt'], opened['receipt']
    if a['plugin'] != b['plugin']:
        raise ValueError('Choose the same plugin.')
    if not a.get('source_path') or a['source_path'] != b.get('source_path') or not all(
            r.get('source_sha256') for r in (a, b)):
        raise ValueError('Choose verified archives with the same project-relative board path.')
    try:
        before, _, left = _extract(a['plugin'], baseline['bundle'])
        after, caption, right = _extract(b['plugin'], opened['bundle'])
    except (KeyError, TypeError, AttributeError, IndexError) as exc:
        raise ValueError('Unsupported study or incomplete model and endpoint data.') from exc
    if before != after or left.keys() != right.keys():
        raise ValueError('Different models, nets, endpoints, groups, frequencies or time points.')
    rows = []
    for key, (label, unit, new) in right.items():
        old_label, _, old = left[key]
        if old_label != label:
            label = f'{old_label} → {label}'
        if old is None and new is None:
            continue
        delta = None if old is None or new is None else _number(new - old)
        rows.append((label, unit, old, new, delta))
    if not rows or not any(row[-1] is not None for row in rows):
        raise ValueError('No common finite metrics.')
    revision = 'Same board digest' if a['source_sha256'] == b['source_sha256'] else 'Board digest changed'
    def provenance(r):
        return f"{r.get('producer_version') or 'unknown version'} ({r['source_state']})"
    return (f"{caption}\n{a['source_path']} · {revision} · {provenance(a)} → {provenance(b)}"
            "\nStored values only. Check settings and assumptions before attributing changes to layout.", rows)

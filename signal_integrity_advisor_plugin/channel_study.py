"""Read-only saved-board assembly for the Quick SI frequency-domain channel."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path

from .channel_model import BACKEND_VERSION, solve_channel
from .service import bind_saved_result, require_source, source_fingerprints
from wayricad_runtime.saved_board import assert_current, load_board

SCHEMA = 'wayricad.quick-si.channel/v1'
MAX_COMPONENTS = 32
MAX_SECTIONS = 512
MAX_WORK = 250_000
MAX_BYTES = 16 * 1024 * 1024
ASSUMPTIONS = (
    'Per-section L/C from Trace RLC quasi-TEM microstrip or centered stripline '
    'with geometrically covered, ideal reference copper. Automatic reference choices '
    'use saved fill geometry and net naming; review the electrical return.',
    'Signal copper R(f) from Trace RLC wide-sheet skin diffusion with one-face '
    'excitation and bulk copper resistivity at the model reference temperature.',
    'Explicit effective loss tangent, G(f) = 2π f C tanδ; a single value for all sections.',
    'Pad, bend and component-launch discontinuities, reference-conductor loss, '
    'roughness, proximity and coupling are outside this model. No return impedance is inferred.',
    'Series parts use the entered models. No values or parasitics are imported from footprints.',
)


def _check_cancel(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('Quick SI channel cancelled.')


def _mapping(components):
    if not isinstance(components, (list, tuple)) or len(components) > MAX_COMPONENTS:
        raise ValueError(f'Provide at most {MAX_COMPONENTS} ordered series components.')
    mapping = []
    for row in components:
        if not isinstance(row, dict) or type(row.get('enabled', True)) is not bool:
            raise ValueError('A series row must be an object with a boolean enabled flag.')
        if row.get('enabled', True):
            first, second = row.get('input_pad'), row.get('output_pad')
            if any(not isinstance(pad, str) or not pad or '.' not in pad for pad in (first, second)):
                raise ValueError('Enabled series rows need input and output REF.PAD identifiers.')
            if first == second:
                raise ValueError('Choose distinct pads for each series component.')
            mapping.append((first, second))
    return mapping


def require_current(result, board_path):
    fingerprints = source_fingerprints(board_path)
    if fingerprints != result.get('source_fingerprints'):
        raise ValueError('Saved PCB or project rules changed. Extract the channel again.')
    path = str(Path(board_path).resolve())
    if result.get('source_path') != path or result.get('source_sha256') != fingerprints[path]:
        raise ValueError('The channel belongs to a different saved PCB.')
    record = result.get('saved_board_provenance')
    if record is not None:
        from wayricad_runtime.saved_board import cache_identity

        _, converter = cache_identity(path)
        if (not isinstance(record, dict) or converter is None
                or converter[:2] != (record.get('converter_path'), record.get('converter_sha256'))):
            raise ValueError('The analysis CLI changed. Extract the channel again.')
    return fingerprints


def _pad_index(board):
    pads = defaultdict(list)
    counts = defaultdict(int)
    terminals = defaultdict(set)
    for footprint in board.GetFootprints():
        reference = str(footprint.GetReference())
        footprint_id = str(footprint.m_Uuid.AsString())
        for pad in footprint.Pads():
            net = str(pad.GetNetname())
            number = str(pad.GetNumber())
            if not number:
                continue
            terminals[footprint_id].add(number)
            if not net:
                continue
            position = pad.GetPosition()
            key = f'{reference}.{number}'
            counts[net] += 1
            pads[key].append(dict(pad=key, net=net, item_id=str(pad.m_Uuid.AsString()),
                                  footprint_id=footprint_id,
                                  position_mm=[position.x / 1e6, position.y / 1e6]))
    return pads, counts, terminals


def require_pad_bindings(board, reviewed, reviewed_nets, channel):
    expected = {channel['source'], channel['receiver'],
                *(pad for pair in _mapping(channel['components']) for pad in pair)}
    if (not isinstance(reviewed, dict) or set(reviewed) != expected
            or not isinstance(reviewed_nets, dict) or set(reviewed_nets) != expected):
        raise ValueError('Review each source, receiver and series pad on the saved PCB.')
    index, _, _ = _pad_index(board)
    for label, item_id in reviewed.items():
        matches = index.get(label, [])
        if (len(matches) != 1 or not isinstance(item_id, str)
                or matches[0]['item_id'].casefold() != item_id.casefold()
                or matches[0]['net'] != reviewed_nets[label]):
            raise ValueError(f'{label} changed identity or net in KiCad. Save and review the endpoint or series mapping.')


def _route(board, engine, counts, start, end, reference):
    from .circuit_scope import circuit_topology

    net = start['net']
    label = f"{start['pad']} → {end['pad']}"
    if net != end['net']:
        return [], [f"{label}: {net} and {end['net']} need an explicit series connection."], {}
    path = engine.measure(net, start['pad'], end['pad'], 0., reference, saved_snapshot=True)
    topology = circuit_topology(board, path, counts[net])
    blockers = [f"{label}: {note}" for note in topology['notes']]
    blockers.extend(f"{label}: {row['code']} · {row['message']} {row['action']}"
                    for row in path.blockers if row['code'] != 'NONUNIFORM_IMPEDANCE')
    stages = []
    for section in path.segments:
        values = dict(section)
        kind = 'line' if section['kind'] == 'track' else section['kind']
        identifier = section.get('item_uuid')
        values.update(kind=kind, net=net, label=f"{net} · {section['layer']}",
                      item_ids=[identifier] if identifier else [],
                      input_pad=start['pad'], output_pad=end['pad'],
                      stackup_source=path.stackup_source)
        if kind != 'line' or section.get('status') != 'ok':
            blockers.append(f"{label}: {values['label']} ({identifier}) has no supported line model.")
        elif not section.get('reference_layer') or any(
            not isinstance(section.get(field), (float, int)) or
            not math.isfinite(section[field]) or section[field] <= 0
            for field in ('length_mm', 'width_mm', 'copper_thickness_mm', 'inductance_nh', 'capacitance_pf')
        ):
            blockers.append(f"{label}: {values['label']} ({identifier}) has incomplete line inputs.")
        elif section.get('copper_thickness_source') != 'saved_stackup':
            blockers.append(f"{label}: save the copper thickness of {section['layer']} in the PCB stackup.")
        stages.append(values)

    topology['rlc_findings'] = path.blockers
    return stages, blockers, topology


def extract_board(board, board_path, fingerprints, source, receiver, components,
                  reference='Auto', *, cancelled=None):
    """Assemble complete, simple copper legs using one native board load."""
    from .measurement import TraceMeasurementEngine

    mapping = _mapping(components)
    identifiers = [source, *(pad for pair in mapping for pad in pair), receiver]
    if any(not isinstance(pad, str) or not pad for pad in identifiers):
        raise ValueError('Choose source and receiver pads.')
    if len(set(identifiers)) != len(identifiers):
        raise ValueError('Each series traversal pad and endpoint must occur once.')
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError('Choose Auto or a saved reference copper layer.')
    _check_cancel(cancelled)
    index, counts, terminals = _pad_index(board)
    pads = []
    for identifier in identifiers:
        matches = index.get(identifier, [])
        if len(matches) != 1:
            raise ValueError(f'{identifier}: expected one uniquely named, net-connected saved pad; found {len(matches)}.')
        pads.append(matches[0])
    engine = TraceMeasurementEngine(board)
    if reference != 'Auto' and reference not in engine.available_layers():
        raise ValueError(f'Reference layer {reference} is not enabled in the saved PCB.')
    stages, blockers, legs = [], [], []
    seen_nets = set()
    for first, second in zip(pads[::2], pads[1::2]):
        _check_cancel(cancelled)
        if first['net'] in seen_nets:
            blockers.append(f"{first['net']} is traversed more than once; a repeated or branched net needs an explicit circuit.")
        seen_nets.add(first['net'])
        sections, problems, topology = _route(board, engine, counts, first, second, reference)
        stages.extend(sections)
        blockers.extend(problems)
        legs.append(dict(source=first, receiver=second, topology=topology))
        pair_index = len(legs) - 1
        if pair_index >= len(mapping):
            continue
        left, right = pads[2 * pair_index + 1:2 * pair_index + 3]
        if left['footprint_id'] != right['footprint_id']:
            blockers.append(f"{left['pad']} → {right['pad']}: series pads must belong to the same physical footprint.")
        elif len(terminals[left['footprint_id']]) != 2:
            blockers.append(f"{left['pad']} → {right['pad']}: this footprint has more than two numbered terminals.")
        if left['net'] == right['net']:
            blockers.append(f"{left['pad']} → {right['pad']}: the same net on both pads does not establish an isolated series element.")
        stages.append(dict(kind='component', label=f"{left['pad']} → {right['pad']}",
                           input=left, output=right, input_pad=left['pad'], output_pad=right['pad'],
                           start_mm=left['position_mm'], end_mm=right['position_mm'],
                           item_ids=[left['item_id'], right['item_id']]))
    if len(stages) > MAX_SECTIONS:
        blockers.append(f'The channel exceeds the {MAX_SECTIONS}-stage model budget.')
    # Cascading assumes a single ideal return node. A change of reference net
    # is a required transition model, even where forward copper stays on one layer.
    references = {net for stage in stages for net in stage.get('reference_nets', {}).values() if net}
    if len(references) > 1:
        blockers.append('Different reference nets require a reviewed return transition model.')
    _check_cancel(cancelled)
    assert_current(board)
    require_source(dict(board_path=board_path, source_fingerprints=fingerprints))
    return bind_saved_result(dict(source=source, receiver=receiver, reference=reference,
                                  mapping=[list(pair) for pair in mapping], stages=stages, legs=legs,
                                  endpoints=dict(source=pads[0], receiver=pads[-1]),
                                  blockers=list(dict.fromkeys(blockers))),
                             board_path, fingerprints, board=board)


def extract(board_path, source, receiver, components, reference='Auto', *, cancelled=None):
    """Load a saved PCB without consulting or changing live editor state."""
    import pcbnew

    _check_cancel(cancelled)
    fingerprints = source_fingerprints(board_path)
    board = load_board(str(Path(board_path).resolve()), pcbnew=pcbnew)
    if board is None:
        raise ValueError('KiCad could not load the saved PCB.')
    return extract_board(board, board_path, fingerprints, source, receiver, components,
                         reference, cancelled=cancelled)


def solve(extraction, components, frequencies_hz, *, reference_ohm=50, source_ohm=None,
          load_ohm=None, loss_tangent=None, cancelled=None):
    """Recompute the model without a native board load or geometry extraction."""
    from .rlc_model import ac_resistance_per_m

    mapping = _mapping(components)
    if [list(pair) for pair in mapping] != extraction['mapping']:
        raise ValueError('Series pad mapping changed. Extract the channel again.')
    _check_cancel(cancelled)
    if not isinstance(frequencies_hz, (list, tuple, range)) or not 1 <= len(frequencies_hz) <= 4096:
        raise ValueError('Provide between 1 and 4096 channel frequency samples.')
    frequencies = list(frequencies_hz)
    if (any(type(f) not in (int, float) or not math.isfinite(f) or f < 0 for f in frequencies)
            or any(b <= a for a, b in zip(frequencies, frequencies[1:]))):
        raise ValueError('Channel frequency samples must be finite, nonnegative and strictly increasing.')
    if len(frequencies) * len(extraction['stages']) > MAX_WORK:
        raise ValueError('Reduce the frequency or stage count to at most 250,000 stage samples.')
    for name, value in (('Reference resistance', reference_ohm),
                        ('Source resistance', source_ohm), ('Load resistance', load_ohm)):
        if name != 'Reference resistance' and value is None:
            continue
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{name} must be finite and positive.')
    if (source_ohm is None) != (load_ohm is None):
        raise ValueError('Enter both source and load resistance to compute loaded transfer.')
    enabled = iter(row for row in components if row.get('enabled', True))
    blockers = list(extraction['blockers'])
    if loss_tangent is None:
        blockers.append('Enter a reviewed effective dielectric loss tangent, including explicit 0 for a lossless dielectric.')
    elif (type(loss_tangent) not in (int, float) or not math.isfinite(loss_tangent)
          or not 0 <= loss_tangent <= 1):
        raise ValueError('Effective dielectric loss tangent must be finite and between 0 and 1.')
    stages, numerical = [], []
    for original in extraction['stages']:
        _check_cancel(cancelled)
        stage = dict(original)
        stages.append(stage)
        if stage['kind'] == 'component':
            row = next(enabled)
            model = {key: row[key] for key in ('kind', 'value_si', 'esr_ohm')
                     if row.get(key) is not None}
            if model.get('kind') not in ('R', 'C', 'L'):
                raise ValueError(f"{stage['label']}: choose an R, C or L series model.")
            for name, value in (('value', model.get('value_si')), ('ESR', model.get('esr_ohm', 0))):
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError(f"{stage['label']}: {name} must be finite and nonnegative.")
            stage['model'] = model
            numerical.append(model)
        elif not blockers:
            length = stage['length_mm'] * 1e-3
            capacitance = stage['capacitance_pf'] * 1e-12 / length
            stage['distributed_model'] = dict(
                length_m=length, l_h_per_m=stage['inductance_nh'] * 1e-9 / length,
                c_f_per_m=capacitance, effective_loss_tangent=loss_tangent,
                r_dc_ohm_per_m=stage['resistance_ohm'] / length)
            numerical.append(dict(
                kind='line', length_m=length, l_h_per_m=stage['distributed_model']['l_h_per_m'],
                c_f_per_m=capacitance,
                r_ohm_per_m=[ac_resistance_per_m(f / 1e6, stage['width_mm'],
                                                stage['copper_thickness_mm']) for f in frequencies],
                g_s_per_m=[math.tau * f * capacitance * loss_tangent for f in frequencies]))
    setup = dict(components=list(components), frequencies_hz=frequencies, reference_ohm=reference_ohm,
                 source_ohm=source_ohm, load_ohm=load_ohm, loss_tangent=loss_tangent)
    network = None
    numerical_error = None
    if not blockers:
        try:
            network = solve_channel(numerical, frequencies, reference_ohm=reference_ohm,
                                    source_ohm=source_ohm, load_ohm=load_ohm,
                                    cancelled=cancelled)
        except ValueError as error:
            numerical_error = str(error)
            blockers.append(numerical_error)
    _check_cancel(cancelled)
    return dict(extraction, schema=SCHEMA, backend_version=BACKEND_VERSION, stages=stages,
                setup=setup, assumptions=list(ASSUMPTIONS), blockers=blockers, network=network,
                coverage='incomplete' if extraction['blockers'] else 'supported_geometry',
                numerical_status='completed' if network is not None else 'failed' if numerical_error else 'not_run',
                engineering_verdict='not_evaluated',
                status='modeled' if network is not None else 'blocked')


def _digest(result):
    encoded = json.dumps(result, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def save(path, result, *, protected=()):
    from wayricad_runtime.thermoelectric_study import save_document

    if result.get('live_editor_preview'):
        raise ValueError('Save the PCB and rerun the channel in Saved PCB mode before exporting.')
    if Path(path).suffix.lower() != '.json' or result.get('schema') != SCHEMA:
        raise ValueError('Use a separate Quick SI channel .json file.')
    require_current(result, result['source_path'])
    text = json.dumps(dict(result=result, sha256=_digest(result)), indent=2, allow_nan=False) + '\n'
    if len(text.encode()) > MAX_BYTES:
        raise ValueError('Quick SI channel result exceeds 16 MiB.')
    save_document(path, text, sources=[*result['source_fingerprints'], *protected])


def load(path, board_path):
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Quick SI channel result exceeds 16 MiB.')
    envelope = json.loads(path.read_text(encoding='utf-8-sig'))
    result = envelope.get('result') if isinstance(envelope, dict) else None
    if (not isinstance(result, dict) or result.get('schema') != SCHEMA
            or result.get('backend_version') != BACKEND_VERSION
            or envelope.get('sha256') != _digest(result)):
        raise ValueError('Invalid, changed or incompatible Quick SI channel result.')
    require_current(result, board_path)
    return result

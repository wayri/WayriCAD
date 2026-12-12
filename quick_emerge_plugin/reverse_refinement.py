"""Budgeted template tuning and fixed-reference mesh comparison."""
import math

from .model import config_digest, validate_config


def target_index(c, target):
    count = c['points']
    if target == 0:
        return count // 2
    step = (c['f_stop_hz'] - c['f_start_hz']) / (count - 1)
    if not c['f_start_hz'] <= target <= c['f_stop_hz']:
        raise ValueError('Target must lie inside the frequency sweep')
    index = round((target - c['f_start_hz']) / step)
    nearest = c['f_start_hz'] + index * step
    if not math.isclose(nearest, target, rel_tol=1e-12):
        raise ValueError(f'Target must be a sweep sample. Nearest sample is {nearest:.12g} Hz')
    return index


def _matrix(c, result):
    ports = 1 if c['mode'] == 'patch' else 2
    keys = sorted(f'S{i+1}{j+1}' for i in range(ports) for j in range(ports))
    data = result['s_parameters']
    grid = result['frequencies_hz']
    step = (c['f_stop_hz'] - c['f_start_hz']) / (c['points'] - 1)
    if (result['port_count'] != ports or sorted(data) != keys or len(grid) != c['points']
            or any(not math.isclose(f, c['f_start_hz'] + i * step, rel_tol=1e-12)
                   for i, f in enumerate(grid))
            or any(len(data[key]) != len(grid) for key in keys)):
        raise ValueError('Incomplete or inconsistent refinement sweep')
    values = [complex(*pair) for key in keys for pair in data[key]]
    if not all(math.isfinite(abs(v)) for v in values):
        raise ValueError('Nonfinite refinement response')
    return values


def _dimensions(low, high, start, scores, budget):
    for x in (start, low, high, (low + high) / 2):
        if len(scores) < budget and low <= x <= high and x not in scores:
            yield x
    while len(scores) < budget:
        ordered = sorted(scores)
        intervals = [(a, b) for a, b in zip(ordered, ordered[1:]) if a < (a+b)/2 < b]
        if not intervals:
            break
        a, b = min(intervals, key=lambda v: (min(scores[v[0]], scores[v[1]]), v[0]-v[1]))
        yield (a + b) / 2


def refine(c, solve, progress, qualifying=False):
    a = c['advanced']
    goal = a['optimization_goal']
    tune = goal != 'coarsen_mesh'
    key = a['optimize_parameter'] if tune else 'mesh_edge_mm'
    index = target_index(c, a['target_hz']) if tune else None
    base = dict(c, advanced=dict(a, study='driven'))
    samples = []

    def run(candidate, stage):
        progress(f"{stage} solve {len(samples)+1}, {key}={candidate[key]:g} mm, "
                 f"mesh edge {candidate['mesh_edge_mm']:g} mm", flush=True)
        result = solve(candidate, progress, qualifying=qualifying)
        if config_digest(result['config']) != config_digest(candidate):
            raise ValueError('Refinement returned a different configuration')
        matrix = _matrix(candidate, result)
        tets = result['discretization']['tetrahedra']
        if type(tets) is not int or tets <= 0:
            raise ValueError('Invalid mesh count')
        row = dict(stage=stage, dimension_mm=candidate[key] if tune else None,
                   mesh_edge_mm=candidate['mesh_edge_mm'], tetrahedra=tets,
                   max_delta_s=None, decision='reference')
        if tune:
            magnitude = abs(matrix[index])
            loss = -20 * math.log10(magnitude) if magnitude else None
            row.update(s11_magnitude=magnitude, return_loss_db=loss,
                       target_met=loss is None or loss >= a['target_return_loss_db'])
        samples.append(row)
        return result, matrix, row

    if tune:
        low, high = a['optimize_min_mm'], a['optimize_max_mm']
        for x in (low, high):
            validate_config(dict(base, **{key: x}))
        scores = {}
        for x in _dimensions(low, high, c[key], scores, a['optimize_evaluations']):
            trial, matrix, row = run(dict(base, **{key: x}), 'Geometry')
            row['decision'] = 'sampled'
            if not scores or row['s11_magnitude'] < min(scores.values()):
                selected, reference, winner = trial, matrix, row
            scores[x] = row['s11_magnitude']
        winner['decision'] = 'reference'
    else:
        selected, reference, winner = run(base, 'Baseline')

    initial = winner
    grid = selected['frequencies_hz']
    if goal != 'target_match':
        for i in range(1, a['mesh_trials'] + 1):
            edge = c['mesh_edge_mm'] * a['mesh_edge_factor'] ** i
            trial, matrix, row = run(dict(selected['config'], mesh_edge_mm=edge), 'Coarsen')
            if trial['frequencies_hz'] != grid:
                raise ValueError('Mesh comparison requires identical frequency samples')
            row['max_delta_s'] = max(abs(x-y) for x, y in zip(reference, matrix))
            if row['max_delta_s'] > a['mesh_delta_s']:
                row['decision'] = 'complex S limit exceeded'
                break
            if tune and (not row['target_met'] and (initial['target_met'] or
                         row['s11_magnitude'] > initial['s11_magnitude'])):
                row['decision'] = 'match degraded below target'
                break
            if row['tetrahedra'] >= winner['tetrahedra']:
                row['decision'] = 'no mesh saving'
                continue
            row['decision'] = 'within limit'
            selected, winner = trial, row

    winner['decision'] = 'selected'
    evidence = dict(goal=goal, parameter=key, samples=samples, best_config=selected['config'],
                    best_dimension_mm=selected['config'][key], selected_index=samples.index(winner),
                    saved_tetrahedra=initial['tetrahedra'] - winner['tetrahedra'],
                    mesh_delta_limit=a['mesh_delta_s'] if goal != 'target_match' else None)
    if tune:
        evidence.update(target_hz=grid[index], target_return_loss_db=a['target_return_loss_db'],
                        target_met=winner['target_met'])
    selected.update(config=c, config_sha256=config_digest(c), optimization=evidence)
    selected['assumptions'].append(
        'Budgeted template samples only. Mesh comparison against the initial mesh at the same '
        'geometry bounds sampled complex S changes only. Field accuracy and convergence are unverified.')
    return selected


def summary_rows(opt):
    chosen = opt['samples'][opt['selected_index']]
    rows = [('Refinement', opt['goal'].replace('_', ' ').title(), f"{len(opt['samples'])} solves")]
    if 'target_met' in opt:
        loss = chosen['return_loss_db']
        rows.extend([
            (opt['parameter'], f"{chosen['dimension_mm']:.7g}", 'mm'),
            ('Target met' if opt['target_met'] else 'Target missed',
             'Zero reflection' if loss is None else f'{loss:.5g} dB',
             f"Required {opt['target_return_loss_db']:g} dB at {opt['target_hz']:.10g} Hz")])
    if opt['mesh_delta_limit'] is not None:
        rows.extend([
            ('Selected mesh edge', f"{chosen['mesh_edge_mm']:.7g} mm",
             f"{chosen['tetrahedra']} tetrahedra, {opt['saved_tetrahedra']} saved"),
            ('Max complex S change', chosen['max_delta_s'] if chosen['max_delta_s'] is not None else 'Reference retained',
             f"Limit {opt['mesh_delta_limit']:g} across all samples")])
    return rows


def validate_selection(c, result):
    """Check displayed geometry and match against the selected driven response."""
    a = c['advanced']
    opt = result.get('optimization', {})
    if opt.get('goal') != a['optimization_goal']:
        raise ValueError('Missing or inconsistent refinement evidence')
    i = opt['selected_index']
    if type(i) is not int or not 0 <= i < len(opt['samples']):
        raise ValueError('Invalid refinement selection')
    row = opt['samples'][i]
    expected = dict(c, advanced=dict(a, study='driven'), mesh_edge_mm=row['mesh_edge_mm'])
    if opt['goal'] != 'coarsen_mesh':
        key = a['optimize_parameter']
        expected[key] = row['dimension_mm']
        index = target_index(c, a['target_hz'])
        magnitude = abs(_matrix(c, result)[index])
        loss = -20 * math.log10(magnitude) if magnitude else None
        met = loss is None or loss >= a['target_return_loss_db']
        if (opt['parameter'] != key or not a['optimize_min_mm'] <= expected[key] <= a['optimize_max_mm']
                or opt['target_hz'] != result['frequencies_hz'][index]
                or opt['target_return_loss_db'] != a['target_return_loss_db']
                or opt['target_met'] != met or row['return_loss_db'] != loss):
            raise ValueError('Selected response does not match refinement evidence')
    mesh = opt['goal'] != 'target_match'
    limit = a['mesh_delta_s'] if mesh else None
    reference = [r for r in opt['samples'] if r['decision'] == 'reference']
    if opt['mesh_delta_limit'] != limit:
        raise ValueError('Different mesh error budget')
    if row['stage'] == 'Coarsen':
        if (not mesh or len(reference) != 1 or not 0 <= row['max_delta_s'] <= limit
                or reference[0]['mesh_edge_mm'] != c['mesh_edge_mm']
                or reference[0]['dimension_mm'] != row['dimension_mm']
                or reference[0]['tetrahedra'] - row['tetrahedra'] != opt['saved_tetrahedra']
                or opt['saved_tetrahedra'] <= 0
                or not any(math.isclose(row['mesh_edge_mm'], c['mesh_edge_mm'] * a['mesh_edge_factor'] ** j,
                                        rel_tol=1e-12) for j in range(1, a['mesh_trials'] + 1))):
            raise ValueError('Selected mesh violates the refinement budget')
    elif row['mesh_edge_mm'] != c['mesh_edge_mm'] or opt['saved_tetrahedra'] != 0:
        raise ValueError('Inconsistent baseline mesh')
    if (row['decision'] != 'selected' or row['tetrahedra'] != result['discretization']['tetrahedra']
            or config_digest(expected) != config_digest(opt['best_config'])):
        raise ValueError('Selected mesh or geometry does not match refinement evidence')

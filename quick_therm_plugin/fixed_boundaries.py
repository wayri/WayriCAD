"""Isothermal board contours and saved filled-zone contacts."""
from bisect import bisect_left, bisect_right
import math

EDGE_LABELS = {
    'outer': 'All exterior edges',
    'left': 'Left outline edge (minimum X)',
    'right': 'Right outline edge (maximum X)',
    'top': 'Top outline edge (minimum Y)',
    'bottom': 'Bottom outline edge (maximum Y)',
    'cutouts': 'All interior cutout edges',
}
_TOL_MM = 1e-9


def targets(rows):
    """Validate and canonicalize user-defined fixed temperature targets."""
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError('Use at most 128 fixed-temperature boundary records.')
    output = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Each fixed-temperature boundary must be a mapping.')
        kind = row.get('kind')
        temp = row.get('temperature_c')
        if type(temp) not in (int, float) or not math.isfinite(temp) or temp < -273.15:
            raise ValueError('Enter a finite boundary temperature at or above absolute zero.')
        if (kind == 'edge' and set(row) == {'kind', 'target', 'temperature_c'}
                and isinstance(row.get('target'), str) and row['target'] in EDGE_LABELS):
            key = 'edge:' + row['target']
        elif (kind == 'zone' and set(row) == {'kind', 'zone_id', 'layer_id', 'temperature_c'}
              and isinstance(row.get('zone_id'), str) and row['zone_id']
              and type(row.get('layer_id')) is int):
            key = f"zone:{row['zone_id']}:{row['layer_id']}"
        else:
            raise ValueError('Use a supported outline edge or an exact saved zone UUID and copper layer.')
        if key in seen:
            raise ValueError('Duplicate fixed-temperature boundary: ' + key)
        output.append((key, {**row, 'temperature_c': float(temp)}))
        seen.add(key)
    return output


def _edge_segments(geometry, target):
    outline = geometry['outline']
    rings = ([hole for contour in outline for hole in contour.get('holes_mm', ())]
             if target == 'cutouts' else [contour['outer_mm'] for contour in outline])
    side = {'left': (0, 0), 'right': (0, 2), 'top': (1, 1), 'bottom': (1, 3)}.get(target)
    for ring in rings:
        for first, second in zip(ring, [*ring[1:], ring[0]]):
            if first == second:
                continue
            if side:
                axis, extent = side
                limit = geometry['bbox_mm'][extent]
                if abs(first[axis]-limit) > _TOL_MM or abs(second[axis]-limit) > _TOL_MM:
                    continue
            yield first, second


def _length_in_cell(first, second, x0, y0, x1, y1):
    """Clip the line parameter to a cell and exclude point-only contacts."""
    low, high = 0., 1.
    for axis, lower, upper in ((0, x0, x1), (1, y0, y1)):
        start = first[axis]
        delta = second[axis]-start
        if not delta:
            if not lower-_TOL_MM <= start <= upper+_TOL_MM:
                return 0.
            continue
        a, b = sorted(((lower-start)/delta, (upper-start)/delta))
        low, high = max(low, a), min(high, b)
        if high <= low:
            return 0.
    return (high-low)*math.dist(first, second)


def _candidate_cells(box, x_edges, y_edges, by_cell):
    x0, y0, x1, y1 = box
    left = max(0, bisect_left(x_edges, x0-_TOL_MM)-1)
    right = min(len(x_edges)-1, bisect_right(x_edges, x1+_TOL_MM))
    top = max(0, bisect_left(y_edges, y0-_TOL_MM)-1)
    bottom = min(len(y_edges)-1, bisect_right(y_edges, y1+_TOL_MM))
    for j in range(top, bottom):
        for i in range(left, right):
            ci = by_cell.get((i, j))
            if ci is not None:
                yield ci, (x_edges[i], y_edges[j], x_edges[i+1], y_edges[j+1])


def map_boundaries(rows, geometry, layers, cells, x_edges, y_edges, by_cell, polygon_fraction):
    """Return actual finite-volume nodes touched by declared physical geometry."""
    zones = {(zone['id'], zone['layer_id']): zone for zone in geometry.get('boundary_zones', ())}
    layer_indices = {layer['id']: li for li, layer in enumerate(layers)}
    mapped = []
    for key, row in targets(rows):
        selected = set()
        if row['kind'] == 'edge':
            label = EDGE_LABELS[row['target']]
            for a, b in _edge_segments(geometry, row['target']):
                box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
                selected.update(ci for ci, bounds in _candidate_cells(box, x_edges, y_edges, by_cell)
                                if _length_in_cell(a, b, *bounds) > _TOL_MM)
            indices = [li*len(cells)+ci for li in range(len(layers)) for ci in sorted(selected)]
        else:
            zone = zones.get((row['zone_id'], row['layer_id']))
            if zone is None or row['layer_id'] not in layer_indices:
                raise ValueError(f"{key}: selected filled copper zone and layer do not exist in the saved board.")
            label = zone['label']
            for polygon in zone['polygons_mm']:
                x, y = zip(*polygon['outer'])
                for ci, bounds in _candidate_cells((min(x), min(y), max(x), max(y)), x_edges, y_edges, by_cell):
                    if ci not in selected and polygon_fraction(polygon, *bounds) > 1e-10:
                        selected.add(ci)
            li = layer_indices[row['layer_id']]
            indices = [li*len(cells)+ci for ci in sorted(selected)]
        if not indices:
            raise ValueError(f'{label}: no cells contact the declared boundary. Refine the mesh or choose another target.')
        mapped.append({**row, 'id': key, 'label': label, 'node_indices': indices})
    return mapped


def resolve_fluxes(boundaries, mounts, temperatures, residual, resolve_mount_fluxes):
    """Count a shared nodal reaction once and leave individual attribution null."""
    if not boundaries:
        return resolve_mount_fluxes(mounts, temperatures, residual), 0.
    # Reuse the physical fixture residual, including an overlap with a selected pad.
    node_rows = {}
    for row in boundaries:
        node_rows[row['id']] = [
            {'id': row['id'], 'node_index': node, 'temperature_c': row['temperature_c'], 'contact_r_k_w': 0.}
            for node in row.pop('node_indices')
        ]
    contacts = [item for group in node_rows.values() for item in group]
    combined = resolve_mount_fluxes([*mounts, *contacts], temperatures, residual)
    unshared_mounts = math.fsum(item['heat_flux_w'] for item in mounts if item['heat_flux_w'] is not None)
    for row in boundaries:
        group = node_rows[row['id']]
        row['cell_count'] = len(group)
        row['shared_cell_count'] = sum(item['heat_flux_w'] is None for item in group)
        row['heat_flux_w'] = (None if row['shared_cell_count'] else
                              math.fsum(item['heat_flux_w'] for item in group))
    # Boundary total includes any shared reactions. Mount-only shared reactions
    # should remain in the mount subtotal rather than transfer to this subtotal.
    unshared_mounts += math.fsum(item['shared_cell_heat_flux_w'] for item in mounts
                                if item.get('shared_contact_ids')
                                and item['id'] == item['shared_contact_ids'][0]
                                and not any(key in node_rows for key in item['shared_contact_ids']))
    return unshared_mounts, combined-unshared_mounts

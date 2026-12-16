"""Temperature display on saved board cells and placed STEP meshes."""
import numpy as np


def board_snapshot(view, network):
    from .thermal_mesh import board_tiles
    from .thermal_plot import _clipped_field_faces, _field_planes, field_available
    from wayricad_runtime.inspect_3d import field_scene

    network = network or {}
    thickness = float(view.get('board_thickness_mm') or 0)
    if not np.isfinite(thickness) or thickness <= 0:
        raise ValueError('The board has no saved positive thickness.')
    vertices, values, triangles, groups = [], [], [], []
    tiles = board_tiles(view)

    def add(points, faces, temps, label):
        start = len(vertices)
        if start + len(points) > 500000 or len(triangles) + len(faces) > 400000:
            raise ValueError('The scene exceeds the interactive budget. Choose fewer STEP parts or a coarser display mesh.')
        vertices.extend(points)
        triangles.extend((np.asarray(faces, dtype=int) + start).tolist())
        values.extend(temps)
        groups.append([len(triangles), label])

    for plane in _field_planes(view, network, thickness):
        if not field_available(plane['field']):
            continue
        faces, temps = _clipped_field_faces(plane['field'], plane['z_mm'], tiles)
        points, indices, scalars = [], [], []
        for face, temp in zip(faces, temps):
            if len(face) < 3:
                continue
            offset = len(points)
            points.extend(face)
            indices.extend((offset, offset+i, offset+i+1) for i in range(1,len(face)-1))
            scalars.extend([temp]*len(face))
        if points:
            add(points, indices, scalars, plane['source'])

    models = view.get('component_models', {}).get('components', {})
    solved = {row['reference']:row for row in network.get('components', [])}
    shown = 0
    for item in view.get('components', []):
        ref = item['reference']
        solid = models.get(ref)
        state = solved.get(ref, {}) if network else item
        temp = state.get('component_temperature_c', state.get('junction_c'))
        if not solid or temp is None or not np.isfinite(temp):
            continue
        points = solid['vertices_mm']
        faces = np.asarray(solid['triangles'])
        if (faces.ndim != 2 or faces.shape[1] != 3 or not len(faces)
                or faces.dtype.kind not in 'iu' or faces.min()<0 or faces.max()>=len(points)):
            raise ValueError(f'Invalid STEP indices on {ref}.')
        add(points, faces, [temp]*len(points), ref+' · STEP · component estimate')
        shown += 1
    time = network.get('display_time_s')
    note = (f'{time:g} s · ' if time is not None else '') + (
        f'{shown} of {len(view.get("components", []))} parts shown · STEP uses one temperature per part · missing data omitted')
    if not vertices:
        raise ValueError('Load a solved board field or temperature results with placed STEP geometry first.')
    scene = field_scene('Temperature (°C)', vertices, values, triangles, note=note)
    scene.update(groups=groups)
    return scene

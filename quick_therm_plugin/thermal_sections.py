"""Exact plane intersections of linear tetrahedral thermal fields."""
from __future__ import annotations

import numpy as np


_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))


def section_triangles(nodes_mm, tetrahedra, temperatures_c, axis, position_mm, *, material_ids=None):
    """Return in-plane vertices, triangles, nodal °C and optional triangle materials.

    The coordinates are (Y,Z) for X-normal, (X,Z) for Y-normal and (X,Y) for
    Z-normal cuts. Empty space remains unmeshed. Temperatures are linear on
    the tetrahedral edges and through each resulting triangle.
    """
    xyz = np.asarray(nodes_mm, dtype=float)
    tets = np.asarray(tetrahedra)
    temp = np.asarray(temperatures_c, dtype=float)
    materials = None if material_ids is None else np.asarray(material_ids)
    if axis not in ("x", "y", "z") or not np.isfinite(position_mm):
        raise ValueError("Choose an X, Y or Z plane at a finite coordinate.")
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or temp.shape != (len(xyz),)
            or tets.ndim != 2 or tets.shape[1] != 4 or tets.dtype.kind not in "iu"
            or (tets.size and (np.min(tets) < 0 or np.max(tets) >= len(xyz)))
            or (materials is not None and materials.shape != (len(tets),))):
        raise ValueError("Invalid section mesh or field.")
    if not np.all(np.isfinite(xyz)) or not np.all(np.isfinite(temp)):
        raise ValueError("Section geometry and temperatures must be finite.")
    normal = "xyz".index(axis)
    plane = tuple(i for i in range(3) if i != normal)
    offsets = xyz[:, normal]-position_mm
    distances = offsets[tets]
    candidates = np.flatnonzero((distances.min(axis=1) <= 0) & (distances.max(axis=1) >= 0))
    points, values, faces, groups = [], [], [], []
    points_by_edge = {}
    seen_faces = set()

    def intersection(first, second):
        first, second = sorted((int(first), int(second)))
        key = first, second
        index = points_by_edge.get(key)
        if index is None:
            ratio = 0.0 if first == second else offsets[first]/(offsets[first]-offsets[second])
            point = xyz[first]+ratio*(xyz[second]-xyz[first])
            index = len(points)
            points_by_edge[key] = index
            points.append((point[plane[0]], point[plane[1]]))
            values.append(temp[first]+ratio*(temp[second]-temp[first]))
        return index

    for cell in candidates:
        tet = tets[cell]
        distances = offsets[tet]
        polygon = [intersection(node, node) for node, distance in zip(tet, distances) if distance == 0]
        polygon.extend(intersection(tet[i], tet[j]) for i, j in _EDGES
                       if (distances[i] < 0 < distances[j]) or (distances[j] < 0 < distances[i]))
        if len(polygon) < 3:
            continue
        contour = np.asarray([points[index] for index in polygon])
        delta = contour-contour.mean(axis=0)
        order = np.argsort(np.arctan2(delta[:, 1], delta[:, 0]))
        polygon = [polygon[i] for i in order]
        for index in range(1, len(polygon)-1):
            face = polygon[0], polygon[index], polygon[index+1]
            key = tuple(sorted(face))
            if key not in seen_faces:
                seen_faces.add(key)
                faces.append(face)
                if materials is not None:
                    groups.append(materials[cell])

    if faces:
        selected, remap = np.unique(np.asarray(faces), return_inverse=True)
        return (np.asarray(points)[selected], remap.reshape(-1, 3),
                np.asarray(values)[selected], None if materials is None else np.asarray(groups))
    return (np.empty((0, 2)), np.empty((0, 3), dtype=int),
            np.empty(0), None if materials is None else materials[:0])

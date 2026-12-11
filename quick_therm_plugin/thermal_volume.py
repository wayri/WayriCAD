"""Steady 3D conduction for reviewed tetrahedra and discrete thermal contacts.

Coordinates are mm. Conductivity, power and contact conductance are SI.
Each contact uses one reciprocal conductance between existing mesh nodes.
"""
from __future__ import annotations

import time

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve


def solve_volume(nodes_mm, tetrahedra, conductivity_w_mk, loads_w,
                 fixed_nodes, fixed_c, link_nodes, link_w_k):
    started = time.perf_counter()
    xyz = np.asarray(nodes_mm, dtype=float)*1e-3
    tets = np.asarray(tetrahedra)
    conductivity = np.asarray(conductivity_w_mk, dtype=float)
    loads = np.asarray(loads_w, dtype=float)
    anchors = np.asarray(fixed_nodes)
    temperatures = np.asarray(fixed_c, dtype=float)
    links = np.asarray(link_nodes)
    conductance = np.asarray(link_w_k, dtype=float)
    if xyz.ndim != 2 or xyz.shape[1] != 3:
        raise ValueError("Invalid solid thermal node coordinates.")
    size = len(xyz)
    indexed = ((tets, 4), (links, 2))
    if (xyz.shape != (size, 3) or not np.all(np.isfinite(xyz)) or size > 300_000
            or any(array.ndim != 2 or array.shape[1] != width or array.dtype.kind not in "iu" or len(array) > 1_200_000
                   or np.any(array < 0) or np.any(array >= size) for array, width in indexed)
            or not 1 <= len(tets) <= 1_200_000):
        raise ValueError("Invalid or over-budget solid thermal mesh.")
    if (conductivity.shape != (len(tets),) or not np.all(np.isfinite(conductivity) & (conductivity > 0))
            or conductance.shape != (len(links),) or not np.all(np.isfinite(conductance) & (conductance > 0))
            or np.any(links[:, 0] == links[:, 1])
            or loads.shape != (size,) or not np.all(np.isfinite(loads))):
        raise ValueError("Invalid conductivity, nodal load or thermal contact.")
    if (anchors.ndim != 1 or anchors.dtype.kind not in "iu" or not 1 <= len(anchors) < size
            or np.any(anchors < 0) or np.any(anchors >= size)
            or len(np.unique(anchors)) != len(anchors)
            or temperatures.shape != anchors.shape or not np.all(np.isfinite(temperatures) & (temperatures >= -273.15))):
        raise ValueError("Invalid fixed-temperature nodes.")
    delta = xyz[tets[:, 1:]] - xyz[tets[:, :1]]
    volume = np.abs(np.linalg.det(delta))/6
    if not np.all(np.isfinite(volume) & (volume > 1e-22)):
        raise ValueError("Solid thermal mesh contains a degenerate tetrahedron.")
    gradients = np.linalg.inv(delta).transpose(0, 2, 1)
    gradients = np.concatenate((-gradients.sum(axis=1, keepdims=True), gradients), axis=1)
    local = (conductivity*volume)[:, None, None]*(gradients @ gradients.transpose(0, 2, 1))
    row = np.repeat(tets, 4, axis=1).ravel()
    col = np.tile(tets, (1, 4)).ravel()
    i, j = links.T
    row = np.concatenate((row, i, j, i, j))
    col = np.concatenate((col, i, j, j, i))
    values = np.concatenate((local.ravel(), conductance, conductance, -conductance, -conductance))
    adjacency = coo_matrix((np.ones(len(row), dtype=bool), (row, col)), shape=(size, size)).tocsr()
    count, components = connected_components(adjacency, directed=False)
    if len(np.unique(components[anchors])) != count:
        raise ValueError("Every conducting region needs a prescribed temperature or a linked heat rejection path.")
    matrix = coo_matrix((values, (row, col)), shape=(size, size)).tocsr()
    free = np.setdiff1d(np.arange(size), anchors)
    field = np.zeros(size)
    reference = float(temperatures[0])
    field[anchors] = temperatures-reference
    free_matrix = matrix[free][:, free]
    rhs = loads[free]-matrix[free][:, anchors]@field[anchors]
    solve_started = time.perf_counter()
    field[free] = spsolve(free_matrix, rhs, permc_spec="MMD_AT_PLUS_A")
    elapsed = time.perf_counter()-solve_started
    residual = matrix@field-loads
    outflow = float(-residual[anchors].sum())
    tolerance = max(1e-7, 1e-7*float(np.abs(loads).sum()))
    if (not np.all(np.isfinite(field)) or np.min(field+reference) < -273.15
            or np.max(np.abs(residual[free])) > tolerance
            or abs(outflow-loads.sum()) > tolerance):
        raise ValueError("3D thermal solve failed its residual or heat-balance check.")
    return field+reference, {
        "assembly_s": solve_started-started, "solve_s": elapsed,
        "input_w": float(loads.sum()), "rejected_w": outflow,
        "balance_w": outflow-float(loads.sum()),
        "largest_free_residual_w": float(np.max(np.abs(residual[free]))),
    }



def solve_mesh_file(source, output=None):
    """Run a reviewed mesh without editing it or replacing existing evidence."""
    import hashlib
    import os
    from zipfile import BadZipFile, ZipFile

    if source.suffix.lower() != ".npz" or (output and output.suffix.lower() != ".npz"):
        raise ValueError("Coupled mesh studies use NPZ input and output files.")
    if output and output.exists():
        raise FileExistsError("Choose a new coupled mesh result file.")
    fields = ("nodes_mm", "tetrahedra", "conductivity_w_mk", "loads_w",
              "fixed_nodes", "fixed_c", "link_nodes", "link_w_k")
    def digest_stream(stream):
        stream.seek(0)
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024**2), b""):
            digest.update(block)
        stream.seek(0)
        return digest.hexdigest()

    with source.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        identity = digest_stream(stream)
        try:
            with ZipFile(stream) as archive:
                entries = archive.infolist()
                if len(entries) > 16 or sum(item.file_size for item in entries) > 192*1024**2:
                    raise ValueError("Coupled mesh archive exceeds its input budget.")
                if len({item.filename for item in entries}) != len(entries):
                    raise ValueError("Coupled mesh archive contains duplicate fields.")
        except BadZipFile as exc:
            raise ValueError("Coupled mesh input must be a valid NPZ archive.") from exc
        stream.seek(0)
        with np.load(stream, allow_pickle=False) as mesh:
            if set(fields)-set(mesh.files):
                raise ValueError("Coupled mesh archive is missing required arrays.")
            values, evidence = solve_volume(*(mesh[field] for field in fields))
        if digest_stream(stream) != identity or not os.path.samestat(opened, source.stat()):
            raise ValueError("Coupled mesh input changed during the solve. Reopen it and run again.")
    if output:
        with output.open("xb") as destination:
            np.savez_compressed(destination, temperatures_c=values, mesh_sha256=identity)
    return {**evidence, "nodes":len(values), "min_c":float(values.min()),
            "max_c":float(values.max()), "mesh_sha256":identity}

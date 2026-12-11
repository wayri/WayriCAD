
"""Bounded, source-bound readout for coupled tetrahedral thermal studies."""

from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import tempfile
from zipfile import BadZipFile, ZipFile

import numpy as np


@contextmanager
def _snapshot(path, budget):
    path = Path(path)
    if path.suffix.lower() != ".npz":
        raise ValueError("Use a coupled mesh or result in NPZ format.")
    with path.open("rb") as stream:
        try:
            with ZipFile(stream) as archive:
                entries = archive.infolist()
                if len(entries) > 32 or sum(item.file_size for item in entries) > budget:
                    raise ValueError("The coupled mesh archive exceeds its display input budget.")
                if len({item.filename for item in entries}) != len(entries):
                    raise ValueError("The coupled mesh archive contains duplicate fields.")
        except BadZipFile as exc:
            raise ValueError("The coupled mesh must be a valid NPZ archive.") from exc
        stream.seek(0)
        before = path.stat()
        digest = hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _stream_hash(stream)
        stream.seek(0)
        with np.load(stream, allow_pickle=False) as archive:
            yield archive, digest
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("The source file changed while reading it. Reload both files.")


def _stream_hash(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def exterior_faces(nodes, tets):
    """Return outward boundary triangles, with no synthetic hull over gaps."""
    boundary = tets[:, [[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]]]
    vectors = nodes[tets[:, 1:]] - nodes[tets[:, :1]]
    volume6 = np.einsum("ij,ij->i", vectors[:, 0], np.cross(vectors[:, 1], vectors[:, 2]))
    if not np.all(np.isfinite(volume6)) or np.any(volume6 == 0):
        raise ValueError("A coupled mesh tetrahedron has no physical volume.")
    reverse = volume6 < 0
    boundary[reverse] = boundary[reverse][:, :, [0, 2, 1]]
    boundary = boundary.reshape(-1, 3)
    _, first, count = np.unique(np.sort(boundary, axis=1), axis=0, return_index=True, return_counts=True)
    if np.any(count > 2):
        raise ValueError("The volume mesh has overlapping or non-manifold boundary faces.")
    faces = boundary[first[count == 1]]
    if not len(faces):
        raise ValueError("The volume mesh does not have a displayable exterior.")
    return faces


@dataclass
class CoupledResult:
    mesh_path: Path
    mesh_sha256: str
    nodes_mm: np.ndarray
    tetrahedra: np.ndarray
    temperatures_c: np.ndarray
    material_ids: np.ndarray | None
    material_names: tuple[str, ...]
    surface_faces: np.ndarray
    bounds_mm: np.ndarray
    color_range_c: tuple[float, float]
    evidence: dict

    @property
    def has_materials(self):
        return self.material_ids is not None


def read_coupled_result(mesh_path, result_path, *, evidence=None):
    """Load a saved result only against the exact corresponding mesh bytes."""
    mesh_path = Path(mesh_path).resolve()
    with _snapshot(mesh_path, 192 * 1024**2) as (mesh, digest):
        if not {"nodes_mm", "tetrahedra"}.issubset(mesh.files):
            raise ValueError("The coupled mesh needs nodes_mm and tetrahedra arrays.")
        nodes = np.asarray(mesh["nodes_mm"], dtype=float)
        tets = mesh["tetrahedra"]
        material = mesh["material_ids"] if "material_ids" in mesh.files else None
        names = mesh["material_names"] if "material_names" in mesh.files else None
        if (nodes.ndim != 2 or nodes.shape[1] != 3 or not 4 <= len(nodes) <= 300_000
                or not np.all(np.isfinite(nodes))):
            raise ValueError("The coupled mesh needs bounded finite 3D node coordinates.")
        if (tets.ndim != 2 or tets.shape[1] != 4 or not 1 <= len(tets) <= 1_200_000
                or tets.dtype.kind not in "iu" or np.any(tets < 0) or np.any(tets >= len(nodes))):
            raise ValueError("The coupled mesh needs valid zero-based four-node tetrahedra.")
        if material is not None and (material.shape != (len(tets),) or material.dtype.kind not in "iu"):
            raise ValueError("The material_ids array needs one integer label per tetrahedron.")
        if names is not None and (names.ndim != 1 or names.dtype.kind != "U"
                                  or not 1 <= len(names) <= 128 or names.dtype.itemsize > 256
                                  or material is None or np.any(material < 0) or np.any(material >= len(names))
                                  or any(not name.strip() for name in names)):
            raise ValueError("Named mesh materials require a display name for every indexed material.")
        material_names = () if names is None else tuple(names.tolist())
    with _snapshot(result_path, 16 * 1024**2) as (saved, _):
        if not {"mesh_sha256", "temperatures_c"}.issubset(saved.files):
            raise ValueError("Open a QuickTherm result with mesh identity and nodal temperatures.")
        identity = saved["mesh_sha256"]
        if identity.ndim != 0 or identity.dtype.kind != "U" or identity.item() != digest:
            raise ValueError("The temperatures belong to a different coupled mesh. Open its exact input NPZ.")
        values = np.asarray(saved["temperatures_c"], dtype=float)
        if values.shape != (len(nodes),) or not np.all(np.isfinite(values) & (values >= -273.15)):
            raise ValueError("The coupled result needs one valid temperature per mesh node.")
        if evidence is None and "evidence_json" in saved.files:
            metadata = saved["evidence_json"]
            if metadata.ndim != 0 or metadata.dtype.kind != "U" or metadata.itemsize > 65536:
                raise ValueError("The coupled result has invalid evidence metadata.")
            evidence = json.loads(metadata.item())
        if evidence is None:
            evidence = {}
        if not isinstance(evidence, dict):
            raise ValueError("The coupled result needs an evidence object.")
    physical_nodes = np.unique(tets)
    physical_xyz = nodes[physical_nodes]
    field = values[physical_nodes]
    return CoupledResult(mesh_path, digest, nodes, tets, values, material, material_names, exterior_faces(nodes, tets),
                         np.stack((physical_xyz.min(axis=0), physical_xyz.max(axis=0))),
                         (float(field.min()), float(field.max())), evidence)


def run_coupled_mesh(mesh_path, cancelled):
    """Run the normal private-runtime backend, then inspect the bound result."""
    from .service import run_job

    mesh_path = Path(mesh_path).resolve()
    with tempfile.TemporaryDirectory(prefix="wayricad-coupled-thermal-") as scratch:
        output = Path(scratch) / "temperatures.npz"
        request = {"action": "coupled_mesh", "mesh_path": str(mesh_path), "result_path": str(output)}
        evidence = run_job(request, cancelled=cancelled)
        if cancelled():
            raise InterruptedError("Coupled 3D solve cancelled.")
        return read_coupled_result(mesh_path, output, evidence=evidence)


def save_coupled_result(path, result):
    path = Path(path)
    if path.suffix.lower() != ".npz":
        raise ValueError("Save the coupled result as NPZ.")
    metadata = json.dumps(result.evidence, allow_nan=False, sort_keys=True)
    with path.open("xb") as stream:
        np.savez_compressed(stream, temperatures_c=result.temperatures_c,
                            mesh_sha256=result.mesh_sha256, evidence_json=metadata)


def _finite_vector(source, size=None):
    values = np.asarray(source, dtype=float)
    if values.ndim != 1 or (size is not None and len(values) != size) or not np.all(np.isfinite(values)):
        raise ValueError("A via profile has an invalid coordinate or result vector.")
    return values


def read_via_profiles(path, mesh_sha256):
    """Bind detailed barrel profiles to the same conformal analysis mesh."""
    path = Path(path)
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Via profile evidence exceeds 16 MiB.")
    with path.open("r", encoding="utf-8-sig") as stream:
        source = json.load(stream)
    if not isinstance(source, dict) or source.get("mesh_sha256") != mesh_sha256:
        raise ValueError("The via profiles belong to a different coupled mesh.")
    profiles = source.get("via_profiles")
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("The result contains no via profiles.")
    result = []
    ids = set()
    for row in profiles:
        if not isinstance(row, Mapping) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise ValueError("Each via profile needs a saved identifier.")
        identity = row["id"]
        if identity in ids:
            raise ValueError("The via profile contains a repeated identifier.")
        ids.add(identity)
        position = _finite_vector(row.get("position_mm"), 2)
        depth = _finite_vector(row.get("depth_mm"))
        temperature = _finite_vector(row.get("wall_mean_temperature_c"), len(depth))
        if len(depth) < 2 or np.any(np.diff(depth) <= 0) or np.any(temperature < -273.15):
            raise ValueError("Via depth must increase and temperatures must be physically valid.")
        heat_depth = _finite_vector(row.get("axial_heat_depth_mm"), len(depth) - 1)
        heat = _finite_vector(row.get("axial_wall_heat_w"), len(heat_depth))
        if np.any(heat_depth <= depth[:-1]) or np.any(heat_depth >= depth[1:]):
            raise ValueError("Via heat-flow samples must lie within their depth intervals.")
        lands = []
        for land in row.get("land_layers", []):
            if not isinstance(land, Mapping):
                raise ValueError("Via land data must be a list of records.")
            label = str(land.get("name", land.get("id", "Land")))
            xy = _finite_vector([land.get("mean_temperature_c"), land.get("depth_mm")], 2)
            if xy[0] < -273.15 or xy[1] < depth[0] or xy[1] > depth[-1]:
                raise ValueError("Via land samples must be within the modeled wall depth.")
            lands.append((label, float(xy[0]), float(xy[1])))
        caps = row.get("caps", {})
        if not isinstance(caps, Mapping) or set(caps) - {"top", "bottom"}:
            raise ValueError("Via cap samples require named top or bottom faces.")
        for side, sample in caps.items():
            if not isinstance(sample, Mapping):
                raise ValueError("Via cap samples require dimensions and temperatures.")
            thickness, inner, outer = _finite_vector(
                [sample.get("thickness_mm"), sample.get("inner_mean_temperature_c"),
                 sample.get("outer_mean_temperature_c")], 3)
            if thickness <= 0 or min(inner, outer) < -273.15:
                raise ValueError("Via cap samples need positive thickness and valid temperatures.")
            start, offset = (depth[0], -thickness) if side == "top" else (depth[-1], thickness)
            lands.append((f"{side.title()} cap inner", inner, start))
            lands.append((f"{side.title()} cap outer", outer, start+offset))
        result.append((identity, position, depth, temperature, heat_depth, heat, lands))
    return result

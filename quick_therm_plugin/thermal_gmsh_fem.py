"""Conformal unstructured Gmsh 2D/2.5D Finite Element thermal solver for QuickTherm.

Replaces stair-stepped rectangular grids with true conformal Gmsh triangular
elements matching exact polygon board outlines, circular/slotted cutouts,
mounting holes, and adaptive local mesh refinement around heat-dissipating
components. Solves the Galerkin P1 finite element system with exact conduction,
convection, Newton-linearized Stefan-Boltzmann radiation, isothermal/Robin
mounts, copper Joule heat sources, transient Backward-Euler mission profiles,
and exact thermal coupling matrix (theta_JA / Psi_ij).
"""
from __future__ import annotations

import math
from typing import Mapping

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix, diags
from scipy.sparse.linalg import spsolve

from .thermal_coupling import compute_coupling_matrix
from .transient_profiles import build_profile_schedule

SIGMA = 5.670374419e-8


def gmsh_available() -> bool:
    """Return True if the Gmsh Python API is importable."""
    try:
        import gmsh  # noqa: F401
        return True
    except Exception:
        return False


def _clean_ring(ring: list[list[float]]) -> list[tuple[float, float]]:
    pts = [(float(p[0]), float(p[1])) for p in ring]
    if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-7:
        pts.pop()
    dedup = []
    for p in pts:
        if not dedup or math.hypot(p[0] - dedup[-1][0], p[1] - dedup[-1][1]) > 1e-6:
            dedup.append(p)
    if len(dedup) < 3:
        raise ValueError("Board outline ring requires at least 3 distinct vertices.")
    return dedup


def mesh_board_gmsh(
    outline_mm: list[list[float]],
    *,
    holes_mm: list[list[list[float]]] | None = None,
    drills_mm: list[dict] | None = None,
    refinement_points_mm: list[tuple[float, float, float]] | None = None,
    mesh_size_mm: float = 2.5,
    min_mesh_size_mm: float | None = None,
) -> dict:
    """Generate a conformal unstructured 2D triangular mesh with Gmsh.

    Args:
      outline_mm: Outer board polygon [[x, y], ...] in mm.
      holes_mm: Optional list of interior cutout polygons [[[x, y], ...]].
      drills_mm: Optional list of circular mounting holes [{"x_mm", "y_mm", "radius_mm"}].
      refinement_points_mm: Optional list of (x_mm, y_mm, radius_mm) hotspots for
        adaptive local Gmsh Distance+Threshold refinement.
      mesh_size_mm: Background element size in mm.
      min_mesh_size_mm: Minimum refined element size near hotspots/holes (defaults to mesh_size_mm / 3).

    Returns:
      {"points_mm": [[x, y], ...], "triangles": [[i, j, k], ...],
       "node_count": int, "triangle_count": int, "mesher": "gmsh",
       "mesh_size_mm": float, "min_mesh_size_mm": float}
    """
    try:
        import gmsh
    except Exception as exc:
        raise RuntimeError(
            "Gmsh Python API is not installed in this environment. "
            "Install 'gmsh' (or run under KiCad's bundled Python) for conformal FEM meshing."
        ) from exc

    outer = _clean_ring(outline_mm)
    h_max = max(0.15, float(mesh_size_mm))
    h_min = max(0.08, float(min_mesh_size_mm) if min_mesh_size_mm is not None else h_max / 3.0)

    own_init = not gmsh.isInitialized()
    if own_init:
        gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.Verbosity", 1)
        gmsh.model.add("wayricad_thermal_fem")
        occ = gmsh.model.occ

        def add_poly_surface(pts: list[tuple[float, float]]) -> int:
            pt_tags = [occ.addPoint(x, y, 0.0) for x, y in pts]
            line_tags = [
                occ.addLine(pt_tags[i], pt_tags[(i + 1) % len(pt_tags)])
                for i in range(len(pt_tags))
            ]
            loop = occ.addCurveLoop(line_tags)
            return occ.addPlaneSurface([loop])

        base_surf = add_poly_surface(outer)
        cut_tools: list[tuple[int, int]] = []
        for hole in holes_mm or []:
            try:
                cut_tools.append((2, add_poly_surface(_clean_ring(hole))))
            except ValueError:
                continue
        for dr in drills_mm or []:
            r = float(dr.get("radius_mm") or (float(dr.get("drill_mm", 0.0)) * 0.5))
            if r >= 0.15:
                disk = occ.addDisk(float(dr["x_mm"]), float(dr["y_mm"]), 0.0, r, r)
                cut_tools.append((2, disk))

        if cut_tools:
            occ.cut([(2, base_surf)], cut_tools, removeObject=True, removeTool=True)
        occ.synchronize()

        gmsh.option.setNumber("Mesh.MeshSizeMin", h_min)
        gmsh.option.setNumber("Mesh.MeshSizeMax", h_max)
        gmsh.option.setNumber("Mesh.Algorithm", 6)  # Frontal-Delaunay for high-quality isotropic triangles

        # Adaptive local refinement around hotspots & mounting holes
        ref_tags = []
        for rx, ry, _rad in (refinement_points_mm or []):
            ref_tags.append(gmsh.model.geo.addPoint(float(rx), float(ry), 0.0))
        if ref_tags:
            gmsh.model.geo.synchronize()
            f_dist = gmsh.model.mesh.field.add("Distance")
            gmsh.model.mesh.field.setNumbers(f_dist, "PointsList", ref_tags)
            f_thresh = gmsh.model.mesh.field.add("Threshold")
            gmsh.model.mesh.field.setNumber(f_thresh, "InField", f_dist)
            gmsh.model.mesh.field.setNumber(f_thresh, "SizeMin", h_min)
            gmsh.model.mesh.field.setNumber(f_thresh, "SizeMax", h_max)
            gmsh.model.mesh.field.setNumber(f_thresh, "DistMin", max(1.5, h_max * 0.8))
            gmsh.model.mesh.field.setNumber(f_thresh, "DistMax", max(5.0, h_max * 3.5))
            gmsh.model.mesh.field.setAsBackgroundMesh(f_thresh)

        gmsh.model.mesh.generate(2)
        node_tags, node_coords, _ = gmsh.model.mesh.getNodes()
        elem_types, _elem_tags, elem_node_tags = gmsh.model.mesh.getElements(2)

        tag_to_idx: dict[int, int] = {}
        points: list[list[float]] = []
        for idx, tag in enumerate(node_tags):
            tag_to_idx[int(tag)] = idx
            points.append([
                round(float(node_coords[3 * idx]), 5),
                round(float(node_coords[3 * idx + 1]), 5),
            ])

        triangles: list[list[int]] = []
        for etype, conn in zip(elem_types, elem_node_tags):
            if int(etype) == 2:  # 3-node P1 triangle
                for i in range(0, len(conn), 3):
                    triangles.append([
                        tag_to_idx[int(conn[i])],
                        tag_to_idx[int(conn[i + 1])],
                        tag_to_idx[int(conn[i + 2])],
                    ])

        if not triangles:
            raise RuntimeError("Gmsh generated zero 2D triangles for the supplied board outline.")

        # Compact unused nodes (e.g. standalone refinement points)
        used = sorted({v for tri in triangles for v in tri})
        remap = {old: new for new, old in enumerate(used)}
        compact_pts = [points[i] for i in used]
        compact_tris = [[remap[a], remap[b], remap[c]] for a, b, c in triangles]

        return {
            "points_mm": compact_pts,
            "triangles": compact_tris,
            "node_count": len(compact_pts),
            "triangle_count": len(compact_tris),
            "mesher": "gmsh",
            "mesh_size_mm": h_max,
            "min_mesh_size_mm": h_min,
        }
    finally:
        if own_init:
            gmsh.finalize()


def _assemble_p1_fem(
    points_mm: np.ndarray,
    triangles: np.ndarray,
    *,
    thickness_m: float,
    k_eff_w_mk: float | np.ndarray,
) -> tuple[csr_matrix, np.ndarray, np.ndarray, np.ndarray]:
    """Assemble exact P1 triangle stiffness matrix K (W/K) and lumped nodal areas (m²)."""
    pts_m = points_mm * 1e-3
    n = len(pts_m)
    m = len(triangles)
    if np.ndim(k_eff_w_mk) == 0:
        k_tri = np.full(m, float(k_eff_w_mk), dtype=float)
    else:
        k_tri = np.asarray(k_eff_w_mk, dtype=float)

    p0 = pts_m[triangles[:, 0]]
    p1 = pts_m[triangles[:, 1]]
    p2 = pts_m[triangles[:, 2]]
    x0, y0 = p0[:, 0], p0[:, 1]
    x1, y1 = p1[:, 0], p1[:, 1]
    x2, y2 = p2[:, 0], p2[:, 1]

    area = 0.5 * np.abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
    valid = area > 1e-16
    if not np.all(valid):
        area = np.where(valid, area, 1e-16)

    # Gradients of P1 hat functions: b_i = y_j - y_k, c_i = x_k - x_j
    b = np.stack([y1 - y2, y2 - y0, y0 - y1], axis=1)
    c = np.stack([x2 - x1, x0 - x2, x1 - x0], axis=1)
    coeff = (k_tri * thickness_m) / (4.0 * area)

    rows = []
    cols = []
    vals = []
    for a_idx in range(3):
        for b_idx in range(3):
            rows.append(triangles[:, a_idx])
            cols.append(triangles[:, b_idx])
            vals.append(coeff * (b[:, a_idx] * b[:, b_idx] + c[:, a_idx] * c[:, b_idx]))

    K = coo_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(n, n),
    ).tocsr()

    node_area = np.zeros(n, dtype=float)
    third_area = area / 3.0
    for a_idx in range(3):
        np.add.at(node_area, triangles[:, a_idx], third_area)

    centroids_mm = (points_mm[triangles[:, 0]] + points_mm[triangles[:, 1]] + points_mm[triangles[:, 2]]) / 3.0
    return K, node_area, area, centroids_mm


def solve_gmsh_fem(
    mesh: Mapping,
    *,
    components: list[dict],
    thickness_mm: float = 1.6,
    k_eff_w_mk: float = 22.0,
    ambient_c: float = 25.0,
    h_top_w_m2k: float = 10.0,
    h_bot_w_m2k: float = 10.0,
    emissivity: float = 0.85,
    mount_boundaries: list[dict] | None = None,
    copper_loss_sources: list[dict] | None = None,
    compute_coupling: bool = True,
) -> dict:
    """Solve steady-state Galerkin P1 FEM thermal field on an unstructured Gmsh mesh.

    Supports conduction, top/bottom convection, Newton-linearized radiation,
    isothermal/Robin mounting holes, component footprints, and Joule I²R sources.
    """
    pts = np.asarray(mesh["points_mm"], dtype=float)
    tris = np.asarray(mesh["triangles"], dtype=int)
    n = len(pts)
    thickness_m = max(1e-5, float(thickness_mm) * 1e-3)
    K, node_area, _tri_area, _centroids = _assemble_p1_fem(
        pts, tris, thickness_m=thickness_m, k_eff_w_mk=k_eff_w_mk
    )

    h_total = max(0.0, float(h_top_w_m2k)) + max(0.0, float(h_bot_w_m2k))
    eps = max(0.0, min(1.0, float(emissivity)))
    t_amb_c = float(ambient_c)
    t_amb_k = t_amb_c + 273.15

    # Map component power onto mesh nodes inside each component bbox (or nearest node)
    q_comp = np.zeros(n, dtype=float)
    comp_weights: dict[str, np.ndarray] = {}
    for comp in components:
        ref = str(comp["reference"])
        pw = float(comp.get("power_w", 0.0))
        bbox = comp.get("bbox_mm")
        pos = comp.get("position_mm")
        if bbox and len(bbox) == 4:
            x0, y0, x1, y1 = map(float, bbox)
            mask = (pts[:, 0] >= x0) & (pts[:, 0] <= x1) & (pts[:, 1] >= y0) & (pts[:, 1] <= y1)
            cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        elif pos and len(pos) >= 2:
            cx, cy = float(pos[0]), float(pos[1])
            mask = np.zeros(n, dtype=bool)
        else:
            continue
        w = np.zeros(n, dtype=float)
        if np.any(mask):
            w[mask] = node_area[mask]
        else:
            nearest = int(np.argmin((pts[:, 0] - cx) ** 2 + (pts[:, 1] - cy) ** 2))
            w[nearest] = 1.0
        w /= float(np.sum(w))
        comp_weights[ref] = w
        if pw > 0:
            q_comp += pw * w

    # Map optional Auto Joule copper I²R sources onto nearest mesh nodes
    q_joule = np.zeros(n, dtype=float)
    for src in copper_loss_sources or []:
        pw = float(src.get("power_w", 0.0))
        if pw <= 0:
            continue
        poly = src.get("polygon_mm")
        if poly:
            cx = sum(float(p[0]) for p in poly) / len(poly)
            cy = sum(float(p[1]) for p in poly) / len(poly)
            nearest = int(np.argmin((pts[:, 0] - cx) ** 2 + (pts[:, 1] - cy) ** 2))
            q_joule[nearest] += pw

    q_total = q_comp + q_joule

    # Robin mount boundaries (contact conductance G_m = 1 / R_contact)
    g_mount = np.zeros(n, dtype=float)
    rhs_mount = np.zeros(n, dtype=float)
    for mb in mount_boundaries or []:
        mx, my = float(mb["x_mm"]), float(mb["y_mm"])
        rad = max(0.5, float(mb.get("radius_mm", 2.0)))
        t_mount = float(mb.get("temperature_c", t_amb_c))
        r_contact = max(1e-4, float(mb.get("contact_r_k_w", 2.0)))
        g_val = 1.0 / r_contact
        d2 = (pts[:, 0] - mx) ** 2 + (pts[:, 1] - my) ** 2
        mask = d2 <= (rad * 1.35) ** 2
        if not np.any(mask):
            idx = int(np.argmin(d2))
            g_mount[idx] += g_val
            rhs_mount[idx] += g_val * t_mount
        else:
            count = float(np.sum(mask))
            g_mount[mask] += g_val / count
            rhs_mount[mask] += (g_val / count) * t_mount

    # Newton-Raphson solve for conduction + convection + radiation + mounts
    T = np.full(n, t_amb_c, dtype=float)
    g_conv = h_total * node_area
    rad_coeff = 2.0 * eps * SIGMA * node_area  # top + bottom exposed faces

    for _it in range(30):
        T_k = T + 273.15
        q_rad = rad_coeff * (T_k ** 4 - t_amb_k ** 4)
        dq_rad_dT = 4.0 * rad_coeff * (T_k ** 3)
        res = K.dot(T) + g_conv * (T - t_amb_c) + q_rad + g_mount * T - rhs_mount - q_total
        if float(np.max(np.abs(res))) < 1e-11:
            break
        J = K + diags(g_conv + dq_rad_dT + g_mount, format="csr")
        dT = spsolve(J, -res)
        T = T + dT
        if float(np.max(np.abs(dT))) < 1e-9:
            break

    # Exact global energy balance
    T_k = T + 273.15
    conv_w = float(np.sum(g_conv * (T - t_amb_c)))
    rad_w = float(np.sum(rad_coeff * (T_k ** 4 - t_amb_k ** 4)))
    mount_w = float(np.sum(g_mount * T - rhs_mount))
    input_w = float(np.sum(q_total))
    residual_w = input_w - (conv_w + rad_w + mount_w)

    # Component site temperatures
    comp_results = []
    for comp in components:
        ref = str(comp["reference"])
        w = comp_weights.get(ref)
        site_c = float(np.dot(w, T)) if w is not None else t_amb_c
        comp_results.append({
            "reference": ref,
            "power_w": float(comp.get("power_w", 0.0)),
            "board_site_c": round(site_c, 4),
            "rise_k": round(site_c - t_amb_c, 4),
        })

    # Optional linearized thermal coupling matrix (theta_JA & Psi_ij)
    coupling = None
    if compute_coupling and comp_weights:
        dq_rad_dT = 4.0 * rad_coeff * ((T + 273.15) ** 3)
        J_lin = K + diags(g_conv + dq_rad_dT + g_mount, format="csr")
        coupling = compute_coupling_matrix(J_lin, comp_weights)

    return {
        "model": "Gmsh Conformal Unstructured P1 FEM (2.5D)",
        "mesher": mesh.get("mesher", "gmsh"),
        "node_count": n,
        "triangle_count": len(tris),
        "ambient_c": t_amb_c,
        "min_c": round(float(np.min(T)), 4),
        "max_c": round(float(np.max(T)), 4),
        "mean_c": round(float(np.mean(T)), 4),
        "components": comp_results,
        "coupling_matrix": coupling,
        "heat_balance": {
            "input_w": round(input_w, 6),
            "component_input_w": round(float(np.sum(q_comp)), 6),
            "copper_loss_input_w": round(float(np.sum(q_joule)), 6),
            "convection_w": round(conv_w, 6),
            "radiation_w": round(rad_w, 6),
            "mount_flux_w": round(mount_w, 6),
            "residual_w": residual_w,
        },
        "fem_mesh": {
            "points_mm": mesh["points_mm"],
            "triangles": mesh["triangles"],
            "vertex_temperatures_c": [round(float(v), 4) for v in T],
        },
    }


def extract_component_pads_and_models(
    board_path: str | Path,
    references: list[str] | set[str] | None = None,
) -> list[dict]:
    """Read component footprints, exact solder pad areas/locations, and 3D STEP model paths.

    Pure-Python S-expr reader (read-only, no pcbnew required). Computes global
    pad coordinates and exact pad area (mm²) for rect, roundrect, circle, and
    oval SMD/THT pads so solder-pad thermal resistances are derived automatically.
    """
    import os
    from pathlib import Path
    import re

    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Saved board not found: {path}")
    text = path.read_text(encoding="utf-8", errors="ignore")
    ref_filter = {str(r) for r in references} if references is not None else None
    env_vars = {
        "KIPRJMOD": str(path.parent),
        "KICAD10_3DMODEL_DIR": os.environ.get("KICAD10_3DMODEL_DIR", r"C:\Program Files\KiCad\10.0\share\kicad\3dmodels"),
        "KICAD9_3DMODEL_DIR": os.environ.get("KICAD9_3DMODEL_DIR", r"C:\Program Files\KiCad\9.0\share\kicad\3dmodels"),
        "KICAD8_3DMODEL_DIR": os.environ.get("KICAD8_3DMODEL_DIR", r"C:\Program Files\KiCad\8.0\share\kicad\3dmodels"),
    }

    def _resolve_model(raw_path: str) -> str | None:
        expanded = raw_path
        for k, v in env_vars.items():
            expanded = expanded.replace(f"${{{k}}}", v)
        p = Path(expanded)
        if not p.is_absolute():
            p = (path.parent / p).resolve()
        if p.is_file() and p.suffix.lower() in (".step", ".stp"):
            return str(p)
        # Try .step sibling if .wrl was referenced
        for ext in (".step", ".stp"):
            alt = p.with_suffix(ext)
            if alt.is_file():
                return str(alt)
        return None

    results: list[dict] = []
    for block in text.split("\n  (footprint ")[1:]:
        chunk = block[:24000]
        m_ref = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', chunk) or re.search(
            r'\(fp_text\s+reference\s+"([^"]+)"', chunk
        )
        if not m_ref:
            continue
        ref = m_ref.group(1).strip()
        if not ref or (ref_filter is not None and ref not in ref_filter):
            continue
        m_at = re.search(r"\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)(?:\s+(-?[0-9.]+))?", chunk)
        if not m_at:
            continue
        fx, fy = float(m_at.group(1)), float(m_at.group(2))
        ang_deg = float(m_at.group(3) or 0.0)
        ang = math.radians(-ang_deg)  # KiCad footprint rotation convention
        ca, sa = math.cos(ang), math.sin(ang)
        m_layer = re.search(r'\(layer\s+"([^"]+)"\)', chunk)
        side = "bottom" if m_layer and m_layer.group(1).startswith("B.") else "top"

        pads: list[dict] = []
        pad_pattern = re.compile(
            r'\(pad\s+"([^"]*)"\s+(\S+)\s+(\S+)[\s\S]{0,220}?\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)[^)]*\)[\s\S]{0,120}?\(size\s+([0-9.]+)\s+([0-9.]+)\)'
        )
        for pm in pad_pattern.finditer(chunk):
            pnum, ptype, pshape = pm.group(1), pm.group(2), pm.group(3)
            lx, ly = float(pm.group(4)), float(pm.group(5))
            sx, sy = float(pm.group(6)), float(pm.group(7))
            gx = fx + lx * ca - ly * sa
            gy = fy + lx * sa + ly * ca
            if pshape == "circle":
                area_mm2 = math.pi * (0.5 * sx) * (0.5 * sy)
            elif pshape == "oval":
                r = 0.5 * min(sx, sy)
                area_mm2 = math.pi * r * r + abs(sx - sy) * min(sx, sy)
            else:
                area_mm2 = sx * sy
            if area_mm2 > 1e-4:
                pads.append({
                    "number": pnum,
                    "type": ptype,
                    "shape": pshape,
                    "x_mm": round(gx, 4),
                    "y_mm": round(gy, 4),
                    "size_mm": [sx, sy],
                    "area_mm2": round(area_mm2, 5),
                })

        if pads:
            xs = [p["x_mm"] for p in pads]
            ys = [p["y_mm"] for p in pads]
            bbox = [min(xs) - 0.6, min(ys) - 0.6, max(xs) + 0.6, max(ys) + 0.6]
        else:
            bbox = [fx - 2.0, fy - 2.0, fx + 2.0, fy + 2.0]

        step_path = None
        m_mod = re.search(r'\(model\s+"([^"]+)"', chunk)
        if m_mod:
            step_path = _resolve_model(m_mod.group(1))

        results.append({
            "reference": ref,
            "position_mm": [fx, fy],
            "rotation_deg": ang_deg,
            "side": side,
            "bbox_mm": bbox,
            "height_mm": 2.2 if ref.startswith("U") else 1.4,
            "pads": pads,
            "total_pad_area_mm2": round(sum(p["area_mm2"] for p in pads), 5),
            "step_model_path": step_path,
        })
    return results


def mesh_component_3d_gmsh(
    comp: Mapping,
    *,
    z_base_mm: float,
    mesh_size_mm: float = 2.0,
) -> dict:
    """Generate a 3D P1 tetrahedral mesh for a component (STEP model or 3D package solid)."""
    import gmsh

    bbox = comp.get("bbox_mm")
    if not bbox or len(bbox) != 4:
        px, py = comp.get("position_mm") or (0.0, 0.0)
        bbox = [px - 2.0, py - 2.0, px + 2.0, py + 2.0]
    x0, y0, x1, y1 = map(float, bbox)
    w, h = max(0.8, x1 - x0), max(0.8, y1 - y0)
    z_h = max(0.6, float(comp.get("height_mm", 1.8)))
    step_path = comp.get("step_model_path")
    step_used = False

    own_init = not gmsh.isInitialized()
    if own_init:
        gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.Verbosity", 1)
        gmsh.model.add(f"comp_{comp.get('reference', 'U')}")
        occ = gmsh.model.occ

        vol_tags = []
        if step_path:
            try:
                imported = occ.importShapes(str(step_path))
                vols = [dimtag for dimtag in imported if dimtag[0] == 3]
                if vols:
                    occ.synchronize()
                    xmin, ymin, zmin, xmax, ymax, zmax = occ.getBoundingBox(vols[0][0], vols[0][1])
                    cx_m, cy_m = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
                    cx_t, cy_t = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
                    occ.translate(vols, cx_t - cx_m, cy_t - cy_m, z_base_mm - zmin)
                    occ.synchronize()
                    vol_tags = vols
                    step_used = True
            except Exception:
                vol_tags = []

        if not vol_tags:
            box = occ.addBox(x0, y0, z_base_mm, w, h, z_h)
            occ.synchronize()
            vol_tags = [(3, box)]

        h_elem = max(0.35, min(float(mesh_size_mm), max(w, h, z_h) * 0.45))
        gmsh.option.setNumber("Mesh.MeshSizeMin", h_elem * 0.5)
        gmsh.option.setNumber("Mesh.MeshSizeMax", h_elem)
        gmsh.model.mesh.generate(3)

        node_tags, node_coords, _ = gmsh.model.mesh.getNodes()
        tag_to_idx: dict[int, int] = {}
        points: list[list[float]] = []
        for idx, tag in enumerate(node_tags):
            tag_to_idx[int(tag)] = idx
            points.append([
                round(float(node_coords[3 * idx]), 5),
                round(float(node_coords[3 * idx + 1]), 5),
                round(float(node_coords[3 * idx + 2]), 5),
            ])

        tets: list[list[int]] = []
        etypes3, _, econns3 = gmsh.model.mesh.getElements(3)
        for et, conn in zip(etypes3, econns3):
            if int(et) == 4:  # 4-node P1 tetrahedron
                for i in range(0, len(conn), 4):
                    tets.append([tag_to_idx[int(conn[i + k])] for k in range(4)])

        surf_tris: list[list[int]] = []
        etypes2, _, econns2 = gmsh.model.mesh.getElements(2)
        for et, conn in zip(etypes2, econns2):
            if int(et) == 2:  # 3-node surface triangle
                for i in range(0, len(conn), 3):
                    surf_tris.append([tag_to_idx[int(conn[i + k])] for k in range(3)])

        if not tets:
            raise RuntimeError(f"Gmsh generated zero 3D tetrahedra for {comp.get('reference')}.")

        return {
            "reference": str(comp.get("reference", "U")),
            "points_mm": points,
            "tetrahedra": tets,
            "surface_triangles": surf_tris,
            "step_model_used": step_used,
            "z_base_mm": z_base_mm,
        }
    finally:
        if own_init:
            gmsh.finalize()


def _assemble_3d_tet_stiffness(
    points_mm: np.ndarray,
    tets: np.ndarray,
    k_pkg_w_mk: float,
) -> tuple[csr_matrix, np.ndarray]:
    """Assemble exact 3D P1 tetrahedral conduction stiffness matrix K (W/K) and nodal volumes (m³)."""
    pts_m = points_mm * 1e-3
    n = len(pts_m)
    m = len(tets)
    rows, cols, vals = [], [], []
    node_vol = np.zeros(n, dtype=float)
    for e in range(m):
        idx = tets[e]
        coords = pts_m[idx]  # (4, 3)
        M = np.ones((4, 4), dtype=float)
        M[:, 1:] = coords
        det = float(np.linalg.det(M))
        vol = abs(det) / 6.0
        if vol <= 1e-18:
            continue
        invM = np.linalg.inv(M)
        grads = invM[1:, :].T  # (4, 3) gradients of N_0..N_3
        ke = (k_pkg_w_mk * vol) * (grads @ grads.T)
        for a in range(4):
            node_vol[idx[a]] += vol * 0.25
            for b in range(4):
                rows.append(idx[a])
                cols.append(idx[b])
                vals.append(ke[a, b])
    K = coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsr()
    return K, node_vol


def solve_3d_assembly_gmsh_fem(
    board_mesh: Mapping,
    *,
    components: list[dict],
    thickness_mm: float = 1.6,
    k_board_w_mk: float = 22.0,
    k_pkg_w_mk: float = 3.5,
    k_solder_w_mk: float = 58.0,
    solder_thickness_mm: float = 0.10,
    ambient_c: float = 25.0,
    h_top_w_m2k: float = 10.0,
    h_bot_w_m2k: float = 10.0,
    h_pkg_w_m2k: float = 10.0,
    emissivity: float = 0.85,
    mount_boundaries: list[dict] | None = None,
    copper_loss_sources: list[dict] | None = None,
    comp_mesh_size_mm: float = 2.5,
) -> dict:
    """Monolithic coupled 3D Component + Automatic Solder-Pad + Conformal Board Gmsh FEM solver.

    Physics:
      1. Heat Q_part is generated INSIDE each 3D component's tetrahedral die core.
      2. Heat conducts through the 3D Gmsh-meshed component body (STEP or package solid).
      3. Automatic solder-pad interface conductance G_pad = (k_solder * A_pad) / t_solder
         couples each component's bottom pad nodes directly to the conformal board mesh nodes.
      4. Heat spreads through the conformal Gmsh PCB mesh (plus optional Auto Joule copper I²R)
         and rejects to ambient via board/package convection, radiation, and mounting holes.
    """
    b_pts = np.asarray(board_mesh["points_mm"], dtype=float)
    b_tris = np.asarray(board_mesh["triangles"], dtype=int)
    n_board = len(b_pts)
    thickness_m = max(1e-5, float(thickness_mm) * 1e-3)
    K_board, b_node_area, _, _ = _assemble_p1_fem(
        b_pts, b_tris, thickness_m=thickness_m, k_eff_w_mk=k_board_w_mk
    )

    # Mesh each 3D component and record global DOF offset
    comp_meshes: list[dict] = []
    comp_Ks: list[csr_matrix] = []
    comp_offsets: list[int] = []
    offset = n_board
    z_board_top = float(thickness_mm)
    t_solder_m = max(1e-6, float(solder_thickness_mm) * 1e-3)
    k_solder = max(0.1, float(k_solder_w_mk))

    for comp in components:
        cm = mesh_component_3d_gmsh(
            comp,
            z_base_mm=z_board_top + float(solder_thickness_mm),
            mesh_size_mm=comp_mesh_size_mm,
        )
        c_pts = np.asarray(cm["points_mm"], dtype=float)
        c_tets = np.asarray(cm["tetrahedra"], dtype=int)
        k_part = float(comp.get("k_pkg_w_mk", k_pkg_w_mk))
        K_c, c_vol = _assemble_3d_tet_stiffness(c_pts, c_tets, k_part)
        cm["_pts_np"] = c_pts
        cm["_vol_np"] = c_vol
        comp_meshes.append(cm)
        comp_Ks.append(K_c)
        comp_offsets.append(offset)
        offset += len(c_pts)

    n_total = offset
    # Assemble block-diagonal conduction matrix [K_board, K_c0, K_c1, ...]
    all_rows, all_cols, all_vals = [], [], []
    b_coo = K_board.tocoo()
    all_rows.append(b_coo.row)
    all_cols.append(b_coo.col)
    all_vals.append(b_coo.data)
    for K_c, off in zip(comp_Ks, comp_offsets):
        c_coo = K_c.tocoo()
        all_rows.append(c_coo.row + off)
        all_cols.append(c_coo.col + off)
        all_vals.append(c_coo.data)

    # Stamp automatic solder-pad thermal resistances G_pad between 3D component nodes and board nodes
    solder_links: list[list[tuple[int, int, float]]] = []  # per component: [(c_dof, b_dof, G_pad)]
    solder_summary: list[dict] = []
    q_total = np.zeros(n_total, dtype=float)
    g_conv = np.zeros(n_total, dtype=float)
    rad_coeff = np.zeros(n_total, dtype=float)

    eps = max(0.0, min(1.0, float(emissivity)))
    t_amb_c = float(ambient_c)
    t_amb_k = t_amb_c + 273.15
    g_conv[:n_board] = (max(0.0, float(h_top_w_m2k)) + max(0.0, float(h_bot_w_m2k))) * b_node_area
    rad_coeff[:n_board] = 2.0 * eps * SIGMA * b_node_area

    die_weights: list[np.ndarray] = []
    for comp, cm, off in zip(components, comp_meshes, comp_offsets):
        c_pts = cm["_pts_np"]
        n_c = len(c_pts)
        pw = float(comp.get("power_w", 0.0))

        # 1) Inject heat INSIDE the 3D component's internal die core (center XY, lower-mid Z)
        z_min_c, z_max_c = float(np.min(c_pts[:, 2])), float(np.max(c_pts[:, 2]))
        cx_c = float(np.mean(c_pts[:, 0]))
        cy_c = float(np.mean(c_pts[:, 1]))
        cz_die = z_min_c + 0.35 * (z_max_c - z_min_c)
        d2_die = (c_pts[:, 0] - cx_c) ** 2 + (c_pts[:, 1] - cy_c) ** 2 + (c_pts[:, 2] - cz_die) ** 2
        k_die = max(1, min(6, n_c // 4))
        die_idx = np.argsort(d2_die)[:k_die]
        w_die = np.zeros(n_c, dtype=float)
        w_die[die_idx] = 1.0 / len(die_idx)
        die_weights.append(w_die)
        if pw > 0:
            q_total[off + die_idx] += pw / len(die_idx)

        # 2) Top-surface convection & radiation on the 3D package exterior
        top_mask = c_pts[:, 2] >= (z_max_c - 0.12 * max(0.2, z_max_c - z_min_c))
        top_nodes = np.where(top_mask)[0]
        if len(top_nodes) > 0:
            bbox = comp.get("bbox_mm") or [cx_c - 2, cy_c - 2, cx_c + 2, cy_c + 2]
            top_area_m2 = max(1e-7, (float(bbox[2]) - float(bbox[0])) * (float(bbox[3]) - float(bbox[1])) * 1e-6)
            a_per = top_area_m2 / len(top_nodes)
            g_conv[off + top_nodes] += max(0.0, float(h_pkg_w_m2k)) * a_per
            rad_coeff[off + top_nodes] += eps * SIGMA * a_per

        # 3) Automatic solder-pad coupling G_pad = (k_solder * A_pad) / t_solder
        pads = comp.get("pads") or []
        if not pads:
            # Fallback single virtual pad if footprint had no pad list
            bbox = comp.get("bbox_mm") or [cx_c - 2, cy_c - 2, cx_c + 2, cy_c + 2]
            pads = [{
                "number": "EP",
                "x_mm": cx_c,
                "y_mm": cy_c,
                "area_mm2": max(1.0, (float(bbox[2]) - float(bbox[0])) * (float(bbox[3]) - float(bbox[1])) * 0.25),
            }]

        bot_mask = c_pts[:, 2] <= (z_min_c + 0.20 * max(0.2, z_max_c - z_min_c))
        bot_candidates = np.where(bot_mask)[0]
        if len(bot_candidates) == 0:
            bot_candidates = np.arange(n_c)

        links_for_comp: list[tuple[int, int, float]] = []
        total_g_pad = 0.0
        total_area_mm2 = 0.0
        for pad in pads:
            area_mm2 = max(1e-4, float(pad.get("area_mm2", 0.5)))
            px, py = float(pad["x_mm"]), float(pad["y_mm"])
            g_pad = (k_solder * (area_mm2 * 1e-6)) / t_solder_m
            total_g_pad += g_pad
            total_area_mm2 += area_mm2
            # Nearest bottom component node & nearest board mesh node under this exact pad
            c_sub = c_pts[bot_candidates]
            c_local = int(bot_candidates[int(np.argmin((c_sub[:, 0] - px) ** 2 + (c_sub[:, 1] - py) ** 2))])
            b_idx = int(np.argmin((b_pts[:, 0] - px) ** 2 + (b_pts[:, 1] - py) ** 2))
            c_dof = off + c_local
            links_for_comp.append((c_dof, b_idx, g_pad))
            all_rows.append(np.array([c_dof, b_idx, c_dof, b_idx], dtype=int))
            all_cols.append(np.array([c_dof, b_idx, b_idx, c_dof], dtype=int))
            all_vals.append(np.array([g_pad, g_pad, -g_pad, -g_pad], dtype=float))

        solder_links.append(links_for_comp)
        solder_summary.append({
            "pad_count": len(pads),
            "total_pad_area_mm2": round(total_area_mm2, 4),
            "solder_r_eff_k_per_w": round(1.0 / total_g_pad, 4) if total_g_pad > 0 else None,
        })

    # Optional copper Joule heating on board nodes
    q_joule_total = 0.0
    for src in copper_loss_sources or []:
        pw = float(src.get("power_w", 0.0))
        if pw <= 0:
            continue
        poly = src.get("polygon_mm")
        if poly:
            cx = sum(float(p[0]) for p in poly) / len(poly)
            cy = sum(float(p[1]) for p in poly) / len(poly)
            nearest = int(np.argmin((b_pts[:, 0] - cx) ** 2 + (b_pts[:, 1] - cy) ** 2))
            q_total[nearest] += pw
            q_joule_total += pw

    # Robin mount boundaries on board nodes
    g_mount = np.zeros(n_total, dtype=float)
    rhs_mount = np.zeros(n_total, dtype=float)
    for mb in mount_boundaries or []:
        mx, my = float(mb["x_mm"]), float(mb["y_mm"])
        rad = max(0.5, float(mb.get("radius_mm", 2.0)))
        t_mount = float(mb.get("temperature_c", t_amb_c))
        g_val = 1.0 / max(1e-4, float(mb.get("contact_r_k_w", 2.0)))
        d2 = (b_pts[:, 0] - mx) ** 2 + (b_pts[:, 1] - my) ** 2
        mask = d2 <= (rad * 1.35) ** 2
        if not np.any(mask):
            idx = int(np.argmin(d2))
            g_mount[idx] += g_val
            rhs_mount[idx] += g_val * t_mount
        else:
            cnt = float(np.sum(mask))
            g_mount[:n_board][mask] += g_val / cnt
            rhs_mount[:n_board][mask] += (g_val / cnt) * t_mount

    K_global = coo_matrix(
        (np.concatenate(all_vals), (np.concatenate(all_rows), np.concatenate(all_cols))),
        shape=(n_total, n_total),
    ).tocsr()

    # Monolithic coupled Newton-Raphson solve across board + all 3D component tetrahedra
    T = np.full(n_total, t_amb_c, dtype=float)
    for _it in range(30):
        T_k = T + 273.15
        q_rad = rad_coeff * (T_k ** 4 - t_amb_k ** 4)
        dq_rad = 4.0 * rad_coeff * (T_k ** 3)
        res = K_global.dot(T) + g_conv * (T - t_amb_c) + q_rad + g_mount * T - rhs_mount - q_total
        if float(np.max(np.abs(res))) < 1e-11:
            break
        J = K_global + diags(g_conv + dq_rad + g_mount, format="csr")
        dT = spsolve(J, -res)
        T = T + dT
        if float(np.max(np.abs(dT))) < 1e-9:
            break

    T_board = T[:n_board]
    T_k = T + 273.15
    board_conv_w = float(np.sum(g_conv[:n_board] * (T_board - t_amb_c)))
    board_rad_w = float(np.sum(rad_coeff[:n_board] * (T_k[:n_board] ** 4 - t_amb_k ** 4)))
    pkg_conv_w = float(np.sum(g_conv[n_board:] * (T[n_board:] - t_amb_c)))
    pkg_rad_w = float(np.sum(rad_coeff[n_board:] * (T_k[n_board:] ** 4 - t_amb_k ** 4)))
    mount_w = float(np.sum(g_mount * T - rhs_mount))
    input_w = float(np.sum(q_total))
    residual_w = input_w - (board_conv_w + board_rad_w + pkg_conv_w + pkg_rad_w + mount_w)

    comp_results = []
    comp_3d_meshes = []
    for comp, cm, off, links, ssum, w_die in zip(components, comp_meshes, comp_offsets, solder_links, solder_summary, die_weights):
        n_c = len(cm["points_mm"])
        T_c = T[off:off + n_c]
        heat_to_board_w = sum(g_pad * (T[c_dof] - T[b_dof]) for c_dof, b_dof, g_pad in links)
        board_under_c = (
            sum(g_pad * T[b_dof] for _, b_dof, g_pad in links) / sum(g_pad for _, _, g_pad in links)
            if links else t_amb_c
        )
        junction_c = float(np.max(T_c))
        case_c = float(np.mean(T_c))
        comp_results.append({
            "reference": str(comp["reference"]),
            "power_w": float(comp.get("power_w", 0.0)),
            "junction_c": round(junction_c, 4),
            "case_c": round(case_c, 4),
            "board_site_c": round(float(board_under_c), 4),
            "heat_to_board_w": round(float(heat_to_board_w), 5),
            "step_model_used": cm["step_model_used"],
            "tet_count": len(cm["tetrahedra"]),
            **ssum,
        })
        comp_3d_meshes.append({
            "reference": str(comp["reference"]),
            "points_mm": cm["points_mm"],
            "surface_triangles": cm["surface_triangles"],
            "vertex_temperatures_c": [round(float(v), 4) for v in T_c],
            "step_model_used": cm["step_model_used"],
        })

    return {
        "model": "Gmsh 3D Coupled Component + Automatic Solder-Pad + Conformal PCB FEM",
        "mesher": "gmsh",
        "board_node_count": n_board,
        "board_triangle_count": len(b_tris),
        "total_dof_count": n_total,
        "ambient_c": t_amb_c,
        "board_min_c": round(float(np.min(T_board)), 4),
        "board_max_c": round(float(np.max(T_board)), 4),
        "peak_junction_c": round(float(np.max(T)), 4),
        "solder_assumptions": {
            "k_solder_w_mk": k_solder,
            "solder_thickness_mm": float(solder_thickness_mm),
            "formula": "R_pad = t_solder / (k_solder * A_pad)",
        },
        "components": comp_results,
        "heat_balance": {
            "input_w": round(input_w, 6),
            "component_input_w": round(input_w - q_joule_total, 6),
            "copper_loss_input_w": round(q_joule_total, 6),
            "board_convection_w": round(board_conv_w, 6),
            "board_radiation_w": round(board_rad_w, 6),
            "package_convection_w": round(pkg_conv_w, 6),
            "package_radiation_w": round(pkg_rad_w, 6),
            "mount_flux_w": round(mount_w, 6),
            "residual_w": residual_w,
        },
        "fem_mesh": {
            "points_mm": board_mesh["points_mm"],
            "triangles": board_mesh["triangles"],
            "vertex_temperatures_c": [round(float(v), 4) for v in T_board],
        },
        "component_3d_meshes": comp_3d_meshes,
    }

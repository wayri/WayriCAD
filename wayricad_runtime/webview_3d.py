"""Unified dark glassmorphic 3D field & transient viewer for WayriCAD plugins.

Provides the sleek full-bleed dark HUD aesthetic across QuickTherm, Quick PI,
Quick SI, Trace RLC, Quick Magnetics, and Heater Designer with:
  - Crisp feature distinction (board rim, beveled 3D parts, edge outlines,
    copper geometry, iso-value contour lines, labels, floor grid, RGB triad)
  - Floating telemetry card (peak/min/energy balance) + pinned 3D probe readout
  - Camera presets (Fit/Iso/Top/Bottom/Side), Depth exaggeration, Section clip
  - Palette switcher (Plasma, Inferno, Viridis, Turbo) + AirSlice/Contacts layers
  - Built-in Transient Simulation scrubber with Play/Pause, Step, Speed, Loop,
    Lock-Scale, and live sparkline time-series curve
  - One-click switch to vendored offline KiCad WebView 1.2.2 (WebGL2 PCB/3D)
    served over LocalHtmlServer (avoids WebView2's ~2 MiB SetPage limit)
"""
from __future__ import annotations

import base64
import html
import json
import math
from pathlib import Path
import re
import webbrowser

from .local_webview import LocalHtmlServer, try_new_webview


def find_kicad_webview_js(extra_roots=()) -> Path | None:
    """Locate the vendored kicad-webview.min.js asset without network access."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent / "vendor" / "kicad-webview" / "kicad-webview.min.js",
        here.parent.parent / "portable_web_export_plugin" / "vendor" / "kicad-webview" / "kicad-webview.min.js",
    ]
    for root in extra_roots:
        if root:
            candidates.append(Path(root) / "vendor" / "kicad-webview" / "kicad-webview.min.js")
    for path in candidates:
        if path.is_file():
            return path
    return None


def _json_script(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _parse_pcb_geometry_light(board_path: str | Path | None) -> dict:
    """Lightweight pure-Python S-expr reader for Edge.Cuts, footprints, and tracks."""
    empty = {"outline": [], "parts": [], "tracks": [], "thickness_mm": 1.6}
    if not board_path:
        return empty
    path = Path(board_path)
    if not path.is_file():
        return empty
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return empty

    thickness = 1.6
    m_thick = re.search(r"\(thickness\s+([0-9.]+)\)", text)
    if m_thick:
        try:
            thickness = max(0.2, min(8.0, float(m_thick.group(1))))
        except ValueError:
            pass

    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for m in re.finditer(
        r"\(gr_line\s+\(start\s+(-?[0-9.]+)\s+(-?[0-9.]+)\)\s+\(end\s+(-?[0-9.]+)\s+(-?[0-9.]+)\).*?\(layer\s+\"Edge\.Cuts\"\)",
        text,
        re.S,
    ):
        segs.append(((float(m.group(1)), float(m.group(2))), (float(m.group(3)), float(m.group(4)))))
    for m in re.finditer(
        r"\(gr_rect\s+\(start\s+(-?[0-9.]+)\s+(-?[0-9.]+)\)\s+\(end\s+(-?[0-9.]+)\s+(-?[0-9.]+)\).*?\(layer\s+\"Edge\.Cuts\"\)",
        text,
        re.S,
    ):
        x0, y0, x1, y1 = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        segs.extend([
            ((x0, y0), (x1, y0)),
            ((x1, y0), (x1, y1)),
            ((x1, y1), (x0, y1)),
            ((x0, y1), (x0, y0)),
        ])

    outline: list[list[float]] = []
    if segs:
        xs = [p[0] for seg in segs for p in seg]
        ys = [p[1] for seg in segs for p in seg]
        outline = [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]

    tracks = []
    for m in re.finditer(
        r"\(segment\s+\(start\s+(-?[0-9.]+)\s+(-?[0-9.]+)\)\s+\(end\s+(-?[0-9.]+)\s+(-?[0-9.]+)\)\s+\(width\s+([0-9.]+)\)\s+\(layer\s+\"([^\"]+)\"\)",
        text,
    ):
        if len(tracks) >= 1200:
            break
        tracks.append({
            "a": [float(m.group(1)), float(m.group(2))],
            "b": [float(m.group(3)), float(m.group(4))],
            "w": float(m.group(5)),
            "layer": m.group(6),
        })

    parts = []
    for idx, block in enumerate(text.split("\n  (footprint ")[1:]):
        if idx >= 180:
            break
        chunk = block[:3500]
        m_at = re.search(r"\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)", chunk)
        if not m_at:
            continue
        x, y = float(m_at.group(1)), float(m_at.group(2))
        m_ref = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', chunk) or re.search(
            r'\(fp_text\s+reference\s+"([^"]+)"', chunk
        )
        ref = m_ref.group(1) if m_ref else f"P{idx + 1}"
        m_layer = re.search(r'\(layer\s+"([^"]+)"\)', chunk)
        side = "bottom" if m_layer and m_layer.group(1).startswith("B.") else "top"
        # Derive compact package size from courtyard/pads when present
        pad_xy = [(float(px), float(py)) for px, py in re.findall(r"\(pad\s+\"[^\"]*\"[\s\S]{0,120}?\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)", chunk)]
        if pad_xy:
            w = max(2.2, min(28.0, (max(p[0] for p in pad_xy) - min(p[0] for p in pad_xy)) + 1.4))
            h = max(2.2, min(28.0, (max(p[1] for p in pad_xy) - min(p[1] for p in pad_xy)) + 1.4))
        else:
            w, h = 4.0, 4.0
        parts.append({
            "ref": ref,
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "z": 1.6 if ref.startswith("U") else (2.4 if ref.startswith("J") else 0.9),
            "side": side,
        })

    return {"outline": outline, "parts": parts, "tracks": tracks, "thickness_mm": thickness}


def _finite(val, default=None):
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _grid_to_field(grid: dict, name: str, unit: str, z: float = 0.0) -> dict | None:
    xs = grid.get("x_centers_mm") or []
    ys = grid.get("y_centers_mm") or []
    vals = grid.get("values_c") or grid.get("values") or []
    if not xs or not ys or not vals:
        return None
    ny, nx = len(vals), len(vals[0]) if vals else 0
    if nx < 2 or ny < 2:
        return None
    x_min, x_max = float(min(xs)), float(max(xs))
    y_min, y_max = float(min(ys)), float(max(ys))
    if x_max <= x_min or y_max <= y_min:
        return None
    # Upsample coarse grids bilinearly so thermal gradients and contours look crisp & defined
    target = max(24, min(44, max(nx, ny) * 4))
    tx = target if nx < target else nx
    ty = target if ny < target else ny
    rx = [x_min + (x_max - x_min) * (i / max(1, tx - 1)) for i in range(tx)]
    ry = [y_min + (y_max - y_min) * (j / max(1, ty - 1)) for j in range(ty)]

    def sample(x: float, y: float):
        fx = (x - x_min) / (x_max - x_min) * (nx - 1)
        fy = (y - y_min) / (y_max - y_min) * (ny - 1)
        i0 = max(0, min(nx - 2, int(math.floor(fx))))
        j0 = max(0, min(ny - 2, int(math.floor(fy))))
        u = max(0.0, min(1.0, fx - i0))
        v = max(0.0, min(1.0, fy - j0))
        corners = [
            _finite(vals[j0][i0]),
            _finite(vals[j0][i0 + 1]),
            _finite(vals[j0 + 1][i0]),
            _finite(vals[j0 + 1][i0 + 1]),
        ]
        if any(c is None for c in corners):
            valid = [c for c in corners if c is not None]
            return sum(valid) / len(valid) if valid else None
        top = corners[0] * (1.0 - u) + corners[1] * u
        bot = corners[2] * (1.0 - u) + corners[3] * u
        return top * (1.0 - v) + bot * v

    upsampled = []
    for y in ry:
        row = []
        for x in rx:
            s = sample(x, y)
            row.append(round(s, 4) if s is not None else None)
        upsampled.append(row)

    # Also build edge extents so the board surface fills the full PCB cleanly
    dx = (xs[1] - xs[0]) * 0.5 if len(xs) > 1 else 0.0
    dy = (ys[1] - ys[0]) * 0.5 if len(ys) > 1 else 0.0
    x_edges = grid.get("x_edges_mm")
    y_edges = grid.get("y_edges_mm")
    if x_edges and len(x_edges) >= 2:
        rx = [x_edges[0] + (x_edges[-1] - x_edges[0]) * (i / max(1, tx - 1)) for i in range(tx)]
    elif dx > 0:
        lo, hi = x_min - dx, x_max + dx
        rx = [lo + (hi - lo) * (i / max(1, tx - 1)) for i in range(tx)]
    if y_edges and len(y_edges) >= 2:
        ry = [y_edges[0] + (y_edges[-1] - y_edges[0]) * (j / max(1, ty - 1)) for j in range(ty)]
    elif dy > 0:
        lo, hi = y_min - dy, y_max + dy
        ry = [lo + (hi - lo) * (j / max(1, ty - 1)) for j in range(ty)]

    return {
        "kind": "grid",
        "name": name,
        "unit": unit,
        "z": z,
        "xs": [round(x, 4) for x in rx],
        "ys": [round(y, 4) for y in ry],
        "values": upsampled,
        "source_cells": f"{nx}×{ny}",
    }


def extract_scene_data(
    *,
    board_path: str | Path | None = None,
    result_payload: dict | None = None,
    title: str = "WayriCAD 3D Field Viewer",
    profile_badges: dict[str, str] | None = None,
) -> dict:
    """Normalize any WayriCAD solver result + PCB into a unified 3D HUD scene."""
    payload = result_payload or {}
    badges = {str(k): str(v) for k, v in (profile_badges or {}).items() if v not in (None, "")}
    pcb = _parse_pcb_geometry_light(board_path)

    tool = "WAYRICAD"
    subtitle = "3D Preview"
    unit = ""
    palette = "inferno"
    summary_lines: list[str] = []
    fields: list[dict] = []
    parts: list[dict] = list(pcb["parts"])
    outline: list[list[float]] = list(pcb["outline"])
    contacts: list[dict] = []
    frames: list[dict] = []
    time_unit = "s"
    environment = badges.get("Environment", "")
    ambient_c = _finite(badges.get("Ambient (°C)"), 25.0)
    air_slice_supported = False
    model_note = "Read-only visualization · offline"
    thickness = pcb["thickness_mm"]

    # 1. QuickTherm steady-state field + heat balance + components
    tn = payload.get("thermal_network") or {}
    btv = payload.get("board_thermal_view") or {}
    qt = payload.get("quick_therm") or {}
    if tn or btv or qt:
        tool = "QUICKTHERM"
        subtitle = "Temperature (°C)"
        unit = "°C"
        palette = "inferno"
        env_raw = str(tn.get("environment") or qt.get("environment") or environment or "air").lower()
        environment = env_raw
        ambient_c = _finite(tn.get("ambient_c", qt.get("ambient_c")), ambient_c or 25.0)
        air_slice_supported = "vacuum" not in env_raw

        if btv.get("outline"):
            first = btv["outline"][0].get("outer_mm") or []
            if len(first) >= 3:
                outline = [[float(p[0]), float(p[1])] for p in first]
        if btv.get("components"):
            parts = []
            for comp in btv["components"]:
                bbox = comp.get("bbox_mm")
                pos = comp.get("position_mm") or [0, 0]
                if bbox and len(bbox) == 4:
                    x0, y0, x1, y1 = map(float, bbox)
                    w, h = max(1.6, x1 - x0), max(1.6, y1 - y0)
                    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                else:
                    cx, cy = float(pos[0]), float(pos[1])
                    w, h = 4.0, 4.0
                parts.append({
                    "ref": str(comp.get("reference") or comp.get("id") or "U"),
                    "x": cx,
                    "y": cy,
                    "w": w,
                    "h": h,
                    "z": 1.8 if str(comp.get("reference", "")).startswith("U") else 1.1,
                    "side": comp.get("side") or "top",
                    "temp": _finite(comp.get("junction_c") or comp.get("body_c") or comp.get("board_site_c")),
                    "power_w": _finite(comp.get("power_w")),
                })

        if tn.get("fem_mesh") and tn["fem_mesh"].get("points_mm") and tn["fem_mesh"].get("triangles"):
            fm = tn["fem_mesh"]
            fields.append({
                "kind": "trimesh",
                "name": "Gmsh Conformal FEM (°C)",
                "unit": "°C",
                "z": thickness,
                "points": fm["points_mm"],
                "triangles": fm["triangles"],
                "vertex_values": fm.get("vertex_temperatures_c") or [],
                "component_3d_meshes": tn.get("component_3d_meshes") or [],
                "source_cells": f"{len(fm['triangles'])} Gmsh tri",
            })
        if tn.get("board_field"):
            f = _grid_to_field(tn["board_field"], "Board temperature", "°C", z=thickness)
            if f:
                fields.append(f)
        for li, layer in enumerate(tn.get("layers") or []):
            z_off = thickness * (1.0 - li / max(1, len(tn["layers"]) - 1)) if len(tn["layers"]) > 1 else thickness
            f = _grid_to_field(layer, f"Layer: {layer.get('name', li)}", "°C", z=z_off)
            if f:
                fields.append(f)

        hb = tn.get("heat_balance") or {}
        if hb:
            hb_map = (
                ("Input", ("input_W", "input_w")),
                ("Convection", ("convection_W", "board_convection_w", "convection_w")),
                ("Radiation", ("radiation_W", "board_radiation_w", "radiation_w")),
                ("Conduction", ("conduction_W", "conduction_w")),
                ("Mounts", ("mounting_W", "mount_flux_w", "mounting_w")),
            )
            for label, keys in hb_map:
                val = next((_finite(hb.get(k)) for k in keys if _finite(hb.get(k)) is not None), None)
                if val is not None:
                    summary_lines.append(f"{label}: {val:.3f} W")
        if tn.get("model"):
            summary_lines.append(str(tn["model"]))
        summary_lines.append(f"Environment: {env_raw} · Ambient {ambient_c:.1f} °C")
        model_note = "Rasterized board field · interpolated contours · no CFD signoff"

        # Mounting / chassis contacts (explicitly extracted if present)
        for mc in tn.get("contacts") or tn.get("mounting_holes") or tn.get("mounts") or []:
            px = _finite(mc.get("x_mm") or (mc.get("position_mm") or [None])[0])
            py = _finite(mc.get("y_mm") or (mc.get("position_mm") or [None, None])[1])
            if px is not None and py is not None:
                contacts.append({
                    "x": px,
                    "y": py,
                    "r": _finite(mc.get("radius_mm"), 2.2),
                    "label": str(mc.get("name") or "Contact"),
                    "w": _finite(mc.get("power_W") or mc.get("flux_w")),
                })

        # Multilayer spatial transient frames (if present inside thermal_network)
        ml_tr = tn.get("transient") or {}
        if isinstance(ml_tr.get("frames"), list) and ml_tr["frames"]:
            for fi, fr in enumerate(ml_tr["frames"]):
                t_val = _finite(fr.get("time_s"), float(fi))
                peak_c = _finite(fr.get("max_c") or fr.get("peak_c"), ambient_c)
                min_c = _finite(fr.get("min_c"), ambient_c)
                mean_c = _finite(fr.get("mean_c"), (peak_c + min_c) * 0.5)
                frames.append({
                    "t": round(t_val, 4),
                    "label": f"t = {t_val:.2f} s",
                    "peak": round(peak_c, 4),
                    "min": round(min_c, 4),
                    "mean": round(mean_c, 4),
                    "part_temps": {},
                })

    # 2. QuickTherm / generic transient RC series (direct or merged via transient_study)
    tr = payload.get("transient") or {}
    if not tr and isinstance(payload.get("transient_study"), dict):
        ts = payload["transient_study"]
        tr = ts.get("transient") if isinstance(ts.get("transient"), dict) else ts
    if tr and isinstance(tr.get("times_s"), list) and tr.get("components"):
        tool = "QUICKTHERM" if tool == "WAYRICAD" else tool
        subtitle = "Transient Temperature (°C)"
        unit = "°C"
        palette = "inferno"
        time_unit = "s"
        ambient_c = _finite(tr.get("ambient_c"), 25.0)
        air_slice_supported = True
        times = [float(t) for t in tr["times_s"]]
        tr_comps = tr["components"]
        # Ensure we have a board outline & part positions even for standalone RC transient JSON
        if not outline:
            outline = [[0.0, 0.0], [80.0, 0.0], [80.0, 56.0], [0.0, 56.0]]
        x0, x1 = min(p[0] for p in outline), max(p[0] for p in outline)
        y0, y1 = min(p[1] for p in outline), max(p[1] for p in outline)
        by_ref = {p["ref"]: p for p in parts}
        for idx, tc in enumerate(tr_comps):
            ref = str(tc.get("reference") or tc.get("id") or f"U{idx + 1}")
            if ref not in by_ref:
                fx = (idx + 1) / (len(tr_comps) + 1)
                part = {
                    "ref": ref,
                    "x": x0 + (x1 - x0) * fx,
                    "y": (y0 + y1) * 0.5,
                    "w": max(6.0, (x1 - x0) * 0.12),
                    "h": max(6.0, (y1 - y0) * 0.14),
                    "z": 2.2,
                    "side": "top",
                    "power_w": _finite(tc.get("step_power_W")),
                }
                parts.append(part)
                by_ref[ref] = part
        # Build per-timestep synthetic thermal diffusion field anchored to exact solved RC temperatures
        nx, ny = 28, 22
        xs = [x0 + (x1 - x0) * (i / (nx - 1)) for i in range(nx)]
        ys = [y0 + (y1 - y0) * (j / (ny - 1)) for j in range(ny)]
        sigma = max(4.0, math.hypot(x1 - x0, y1 - y0) * 0.16)
        for ti, t in enumerate(times):
            part_temps = {}
            peak_t = ambient_c
            min_t = ambient_c
            for tc in tr_comps:
                ref = str(tc.get("reference") or tc.get("id"))
                series = tc.get("temperature_c") or []
                val = _finite(series[ti] if ti < len(series) else series[-1] if series else ambient_c, ambient_c)
                part_temps[ref] = val
                peak_t = max(peak_t, val)
            grid_vals = []
            for y in ys:
                row = []
                for x in xs:
                    temp = ambient_c
                    for ref, val in part_temps.items():
                        p = by_ref[ref]
                        d2 = (x - p["x"]) ** 2 + (y - p["y"]) ** 2
                        spread = math.exp(-d2 / (2.0 * sigma * sigma))
                        # Diffusion radius grows gently with time for intuitive visual rise
                        rise = (val - ambient_c) * spread
                        temp = max(temp, ambient_c + rise)
                    row.append(round(temp, 4))
                grid_vals.append(row)
            min_t = min(v for r in grid_vals for v in r)
            frames.append({
                "t": round(t, 4),
                "label": f"t = {t:.2f} {time_unit}",
                "peak": round(peak_t, 4),
                "min": round(min_t, 4),
                "mean": round(sum(v for r in grid_vals for v in r) / (nx * ny), 4),
                "part_temps": {k: round(v, 3) for k, v in part_temps.items()},
                "values": grid_vals,
            })
        if not fields and frames:
            fields.append({
                "kind": "grid",
                "name": "RC Transient Field",
                "unit": "°C",
                "z": thickness,
                "xs": [round(x, 4) for x in xs],
                "ys": [round(y, 4) for y in ys],
                "values": frames[-1]["values"],
                "source_cells": f"{nx}×{ny}",
            })
        summary_lines.append(f"Transient RC · {len(times)} frames (0–{times[-1]:.1f} s)")
        summary_lines.append(f"Ambient: {ambient_c:.1f} °C · {len(tr_comps)} source(s)")
        for tc in tr_comps[:3]:
            eb = tc.get("energy_balance") or {}
            if eb.get("input_J") is not None:
                summary_lines.append(f"{tc.get('reference', 'U1')}: {eb['input_J']:.1f} J in · τ={tc.get('time_constant_s', 0):.1f} s")
        model_note = "RC transient node temperatures (spatial plume illustrative) · offline"

    # 3. Quick PI triangle mesh (Voltage, Current Density, Power)
    mesh = payload.get("mesh") or {}
    res = payload.get("result") or {}
    if mesh.get("points_mm") and mesh.get("triangles"):
        tool = "QUICK PI"
        subtitle = "Voltage (V)"
        unit = "V"
        palette = "viridis"
        pts = [[float(p[0]), float(p[1])] for p in mesh["points_mm"]]
        tris = [[int(t[0]), int(t[1]), int(t[2])] for t in mesh["triangles"]]
        pot = res.get("potential_V")
        j_cell = res.get("cell_J_A_mm2")
        p_cell = res.get("cell_power_W")
        if pot and len(pot) == len(pts):
            fields.append({
                "kind": "trimesh",
                "name": "Voltage (V)",
                "unit": "V",
                "z": thickness,
                "points": pts,
                "triangles": tris,
                "vertex_values": [round(float(v), 6) for v in pot],
                "source_cells": f"{len(tris)} tri",
            })
        def _scalar(val):
            if isinstance(val, (list, tuple)):
                nums = [_finite(x) for x in val]
                nums = [x for x in nums if x is not None]
                return round(math.sqrt(sum(x * x for x in nums)), 5) if nums else 0.0
            f = _finite(val)
            return round(f, 5) if f is not None else 0.0

        if j_cell and len(j_cell) == len(tris):
            fields.append({
                "kind": "trimesh",
                "name": "Current density (A/mm²)",
                "unit": "A/mm²",
                "z": thickness,
                "points": pts,
                "triangles": tris,
                "cell_values": [_scalar(v) for v in j_cell],
                "source_cells": f"{len(tris)} tri",
            })
        if p_cell and len(p_cell) == len(tris):
            fields.append({
                "kind": "trimesh",
                "name": "Loss density (W)",
                "unit": "W",
                "z": thickness,
                "points": pts,
                "triangles": tris,
                "cell_values": [_scalar(v) for v in p_cell],
                "source_cells": f"{len(tris)} tri",
            })
        if not outline and pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            outline = [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]
        vdrop = _finite(res.get("voltage_drop_V"))
        tpow = _finite(res.get("total_power_W"))
        maxj = _finite(res.get("max_current_density_A_mm2"))
        if vdrop is not None:
            summary_lines.append(f"Voltage drop: {vdrop*1000:.2f} mV")
        if maxj is not None:
            summary_lines.append(f"Max J: {maxj:.2f} A/mm²")
        if tpow is not None:
            summary_lines.append(f"Copper loss: {tpow:.3f} W")
        feas = (res.get("feasibility") or {}).get("status")
        if feas:
            summary_lines.append(f"Status: {feas}")
        summary_lines.append(f"{len(tris):,} exterior triangles · 2.5D DC")
        if res.get("model"):
            summary_lines.append(str(res["model"]))
        # Extract 3D via barrels
        for v in mesh.get("vias") or []:
            vx, vy = _finite(v.get("x_mm")), _finite(v.get("y_mm"))
            if vx is not None and vy is not None:
                contacts.append({"x": vx, "y": vy, "r": max(0.35, _finite(v.get("drill_mm"), 0.4)), "label": str(v.get("id") or "Via"), "w": None})
        model_note = "Fixed-temperature DC conduction mesh · offline"

    # 3a. Standalone or merged Quick PI electrothermal coupled thermal layers
    et = payload.get("electrothermal") or {}
    if isinstance(et, dict) and et:
        et_layers = (et.get("thermal") or {}).get("layers") or []
        for li, layer in enumerate(et_layers):
            z_off = thickness * (1.0 - li / max(1, len(et_layers) - 1)) if len(et_layers) > 1 else thickness
            f = _grid_to_field(layer, f"Electrothermal: {layer.get('name', li)}", "°C", z=z_off)
            if f:
                fields.append(f)
        if tool == "WAYRICAD" and et_layers:
            tool = "QUICK PI"
            subtitle = "Electrothermal (°C)"
            unit = "°C"
            palette = "inferno"
        if et.get("status"):
            summary_lines.append(f"Electrothermal: {et['status']}")
        hot_drop = _finite((et.get("hot") or {}).get("voltage_drop_V"))
        if hot_drop is not None:
            summary_lines.append(f"Hot IR drop: {hot_drop * 1000:.2f} mV")

    # 3b. Quick SI / Quick RLGC routed copper segments & findings
    si_sections = payload.get("sections") or (payload.get("trace_rlc") or {}).get("sections") or []
    if si_sections and isinstance(si_sections, list):
        is_rlc = "trace_rlc" in payload
        tool = "QUICKRLCG" if is_rlc else "QUICK SI"
        subtitle = "Trace Impedance & RLC (Ω)" if is_rlc else "Signal & Return Path (Ω)"
        unit = "Ω"
        palette = "viridis" if is_rlc else "turbo"
        segs = []
        for sec in si_sections:
            a = sec.get("start_mm") or sec.get("start")
            b = sec.get("end_mm") or sec.get("end")
            if not (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) >= 2 and len(b) >= 2):
                continue
            val = _finite(sec.get("z0_ohm") or sec.get("impedance_ohm") or sec.get("r_ac_ohm") or sec.get("r_dc_ohm"), 50.0)
            layer = str(sec.get("layer") or "F.Cu")
            z_seg = 0.04 if layer.startswith("B.") else thickness + 0.05
            segs.append({"a": [float(a[0]), float(a[1]), z_seg], "b": [float(b[0]), float(b[1]), z_seg], "v": val, "label": layer})
        if segs:
            fields.append({"kind": "segments", "name": "Section Z0 / R (Ω)", "unit": "Ω", "z": thickness, "segments": segs, "source_cells": f"{len(segs)} segs"})
            if not outline:
                xs = [p for s in segs for p in (s["a"][0], s["b"][0])]
                ys = [p for s in segs for p in (s["a"][1], s["b"][1])]
                pad = max(5.0, (max(xs) - min(xs) + max(ys) - min(ys)) * 0.15)
                outline = [[min(xs) - pad, min(ys) - pad], [max(xs) + pad, min(ys) - pad], [max(xs) + pad, max(ys) + pad], [min(xs) - pad, max(ys) + pad]]
        rep = payload.get("trace_rlc") or payload
        for k, lbl, u in (("z0_ohm", "Z0", "Ω"), ("r_dc_ohm", "R_dc", "Ω"), ("r_ac_ohm", "R_ac", "Ω"), ("l_nh", "L", "nH"), ("c_pf", "C", "pF"), ("delay_ps", "Delay", "ps")):
            v = _finite(rep.get(k))
            if v is not None:
                summary_lines.append(f"{lbl}: {v:.3f} {u}")
        if rep.get("status"):
            summary_lines.append(f"Screen: {rep['status']}")
        model_note = "Saved copper route screening · offline"

    # 3c. Quick Magnetics multilayer spiral coil & actuator dynamics
    mag = payload.get("magnetic_result") or {}
    if mag and isinstance(mag, dict):
        tool = "QUICK MAGNETICS"
        subtitle = "Multilayer Coil & Field"
        unit = "mT"
        palette = "plasma"
        raw_segs = mag.get("segments") or []
        segs = []
        layers_seen = sorted({int(s.get("layer", 0)) for s in raw_segs if isinstance(s, dict)}) or [0]
        for s in raw_segs:
            if not isinstance(s, dict):
                continue
            x0, y0 = _finite(s.get("x1_mm") if "x1_mm" in s else (s.get("start") or [None])[0]), _finite(s.get("y1_mm") if "y1_mm" in s else (s.get("start") or [None, None])[1])
            x1, y1 = _finite(s.get("x2_mm") if "x2_mm" in s else (s.get("end") or [None])[0]), _finite(s.get("y2_mm") if "y2_mm" in s else (s.get("end") or [None, None])[1])
            if None in (x0, y0, x1, y1):
                continue
            li = int(s.get("layer", 0))
            frac = layers_seen.index(li) / max(1, len(layers_seen) - 1) if len(layers_seen) > 1 else 0.0
            z_seg = thickness * (1.0 - frac) + 0.06
            segs.append({"a": [x0, y0, z_seg], "b": [x1, y1, z_seg], "v": float(li + 1), "label": f"L{li}"})
        if segs:
            fields.append({"kind": "segments", "name": "Coil Winding Layer", "unit": "layer", "z": thickness, "segments": segs, "source_cells": f"{len(segs)} segs"})
            xs = [p for s in segs for p in (s["a"][0], s["b"][0])]
            ys = [p for s in segs for p in (s["a"][1], s["b"][1])]
            pad = max(4.0, (max(xs) - min(xs)) * 0.18)
            outline = [[min(xs) - pad, min(ys) - pad], [max(xs) + pad, min(ys) - pad], [max(xs) + pad, max(ys) + pad], [min(xs) - pad, max(ys) + pad]]
        for k, lbl, u in (("inductance_uh", "L", "µH"), ("resistance_dc_ohm", "R_dc", "Ω"), ("resistance_ac_ohm", "R_ac", "Ω"), ("q_factor", "Q", ""), ("self_resonance_mhz", "SRF", "MHz"), ("peak_flux_density_mt", "B_peak", "mT")):
            v = _finite(mag.get(k))
            if v is not None:
                summary_lines.append(f"{lbl}: {v:.3f} {u}".strip())
        dyn = mag.get("dynamics") or {}
        for si, sample in enumerate(dyn.get("samples") or []):
            t_val = _finite(sample.get("time_s"), float(si))
            disp = _finite(sample.get("displacement_mm"), 0.0)
            frames.append({"t": round(t_val, 5), "label": f"t = {t_val*1000:.2f} ms", "peak": round(disp, 4), "min": 0.0, "mean": round(disp, 4), "part_temps": {}})
        model_note = "Planar magnetics multilayer coil & dynamics · offline"

    # 4. Generic history[] transient snapshots (supports electrothermal / custom tools)
    if not frames and isinstance(payload.get("history"), list) and payload["history"]:
        hist = payload["history"]
        for hi, item in enumerate(hist):
            t_val = _finite(item.get("time_s") or item.get("t"), float(hi))
            temps = item.get("temperatures_c") or {}
            vals = [_finite(v) for v in temps.values() if _finite(v) is not None]
            if vals:
                frames.append({
                    "t": round(t_val, 4),
                    "label": f"t = {t_val:.2f} s",
                    "peak": round(max(vals), 4),
                    "min": round(min(vals), 4),
                    "mean": round(sum(vals) / len(vals), 4),
                    "part_temps": {str(k): round(float(v), 3) for k, v in temps.items() if _finite(v) is not None},
                })

    # 5. Default outline fallback if empty
    if not outline:
        if parts:
            xs = [p["x"] for p in parts]
            ys = [p["y"] for p in parts]
            outline = [[min(xs) - 8, min(ys) - 8], [max(xs) + 8, min(ys) - 8], [max(xs) + 8, max(ys) + 8], [min(xs) - 8, max(ys) + 8]]
        else:
            outline = [[0.0, 0.0], [100.0, 0.0], [100.0, 70.0], [0.0, 70.0]]

    # 6. Identify tool title from badges/title if not set by payload
    if tool == "WAYRICAD":
        low = title.lower()
        if "therm" in low:
            tool, subtitle, unit, palette = "QUICKTHERM", "Thermal Preview", "°C", "inferno"
            air_slice_supported = True
        elif "pi" in low:
            tool, subtitle, unit, palette = "QUICK PI", "PDN / IR-Drop", "V", "viridis"
        elif "si" in low:
            tool, subtitle, unit, palette = "QUICK SI", "Signal & Return Path", "ns", "turbo"
        elif "rlc" in low or "impedance" in low:
            tool, subtitle, unit, palette = "QUICKRLCG", "Trace Impedance", "Ω", "viridis"
        elif "magnet" in low:
            tool, subtitle, unit, palette = "QUICK MAGNETICS", "Winding Stack", "mT", "plasma"
        elif "heater" in low:
            tool, subtitle, unit, palette = "HEATER DESIGNER", "Resistive Heater", "°C", "inferno"
            air_slice_supported = True

    if not summary_lines:
        summary_lines = [f"{k}: {v}" for k, v in list(badges.items())[:5]] or [f"{len(parts)} components detected"]

    return {
        "title": title,
        "tool": tool,
        "subtitle": subtitle,
        "unit": unit,
        "palette": palette,
        "badges": badges,
        "summary": summary_lines,
        "note": model_note,
        "outline": outline,
        "thickness_mm": thickness,
        "parts": parts,
        "tracks": pcb["tracks"],
        "contacts": contacts,
        "fields": fields,
        "frames": frames,
        "time_unit": time_unit,
        "ambient_c": ambient_c,
        "air_slice_supported": air_slice_supported,
        "board_name": Path(board_path).name if board_path else "",
    }


def build_3d_analysis_html(
    *,
    board_path: str | Path | None = None,
    result_payload: dict | None = None,
    title: str = "WayriCAD 3D Analysis Viewer",
    profile_badges: dict[str, str] | None = None,
    extra_roots=(),
) -> str:
    """Compose the unified full-bleed dark 3D field & transient HTML viewer.

    Keeps full KiCad WebView 1.2.2 integration (WayriCADResultsViewer + WebGL2 PCB)
    behind the instant 'KiCad WebView PCB' view toggle so initial launch is fast
    and crisp while retaining every 3D PCB capability.
    """
    scene = extract_scene_data(
        board_path=board_path,
        result_payload=result_payload,
        title=title,
        profile_badges=profile_badges,
    )
    js_path = find_kicad_webview_js(extra_roots)
    has_kicad_webview = bool(js_path is not None and board_path and Path(board_path).is_file())
    board_b64 = ""
    if has_kicad_webview:
        board_b64 = base64.b64encode(Path(board_path).read_bytes()).decode("ascii")
    viewer_js = js_path.read_text(encoding="utf-8").replace("</script", "<\\/script") if has_kicad_webview else ""

    scene_json = _json_script(scene)
    payload_json = _json_script(result_payload) if result_payload is not None else "null"
    board_b64_json = _json_script(board_b64)
    board_name_json = _json_script(scene["board_name"])
    safe_title = html.escape(title)
    kwv_btn = '<button id="btn-kwv" class="pill-btn" title="Switch to hardware-accelerated KiCad WebView 1.2.2 3D PCB">KiCad 3D PCB</button>' if has_kicad_webview else ""
    kwv_script = f"<script>{viewer_js}</script>" if has_kicad_webview else ""

    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; worker-src blob:; connect-src blob: data:; object-src 'none'; base-uri 'none'; form-action 'none'">
<title>{safe_title}</title>
<style>
:root{{
  color-scheme:dark;
  --bg:#0b131e;--bg2:#0e1826;--hud:rgba(15,25,38,0.84);--hud-solid:#0f1926;
  --border:rgba(125,160,200,0.22);--border-hi:rgba(75,224,192,0.55);
  --text:#e9f1fb;--muted:#8fa5bf;--accent:#3cd6b8;--accent-blue:#3d8bff;--hot:#ff8c42;
}}
*{{box-sizing:border-box;user-select:none}}
html,body{{height:100vh;width:100vw;margin:0;overflow:hidden;background:radial-gradient(circle at 55% 42%,#152438 0%,#0b131e 70%);color:var(--text);font:12.5px/1.38 "Segoe UI",system-ui,-apple-system,sans-serif}}
body{{display:grid;grid-template-rows:46px 1fr 28px}}
header{{display:flex;align-items:center;gap:8px;padding:0 12px;background:rgba(10,17,27,0.94);border-bottom:1px solid var(--border);z-index:20;overflow-x:auto}}
.brand{{display:flex;align-items:center;gap:7px;white-space:nowrap;margin-right:4px}}
.brand b{{font-size:13px;letter-spacing:0.06em;color:#fff}}
.brand span{{color:var(--muted);font-size:12px}}
.brand .sep{{color:#49617d}}
.grp{{display:flex;align-items:center;gap:4px;white-space:nowrap}}
button,select{{background:rgba(24,38,56,0.88);color:var(--text);border:1px solid var(--border);border-radius:7px;padding:4px 9px;font:inherit;font-size:12px;cursor:pointer;transition:border-color .15s,background .15s}}
button:hover,select:hover{{border-color:rgba(145,190,235,0.55);background:rgba(34,52,76,0.95)}}
button.active,.pill-btn.active{{background:var(--accent-blue);border-color:#69a6ff;color:#fff}}
button.accent{{border-color:var(--border-hi);color:#aef5e6}}
input[type=range]{{accent-color:var(--accent);height:4px;cursor:pointer}}
.spacer{{flex:1}}
main{{position:relative;min-height:0;min-width:0;overflow:hidden}}
#field-canvas{{display:block;width:100%;height:100%;cursor:grab}}
#field-canvas:active{{cursor:grabbing}}
#kwv-wrap{{position:absolute;inset:0;display:none;background:#0b0e13;z-index:5}}
#kwv-wrap.open{{display:block}}
#kwv-host{{width:100%;height:100%}}
.hud-card{{position:absolute;background:var(--hud);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border:1px solid var(--border);border-radius:10px;padding:10px 13px;box-shadow:0 10px 30px rgba(0,0,0,0.42);z-index:10;pointer-events:auto}}
#stats-card{{top:12px;left:12px;min-width:210px;max-width:300px}}
.peak-val{{font-size:18px;font-weight:700;color:var(--accent);letter-spacing:-0.01em;margin-bottom:4px}}
.stat-line{{color:#cbd9ea;font-size:11.5px;line-height:1.45}}
.stat-line.muted{{color:var(--muted)}}
#probe-chip{{position:absolute;top:12px;left:50%;transform:translateX(-50%);background:rgba(13,26,38,0.88);border:1px solid rgba(60,214,184,0.42);border-radius:8px;padding:5px 12px;font-size:11.5px;color:#dffbf5;white-space:nowrap;z-index:11;display:none;box-shadow:0 6px 20px rgba(0,0,0,0.38)}}
#probe-chip.show{{display:block}}
#layers-card{{top:12px;right:12px;min-width:170px;display:flex;flex-direction:column;gap:6px}}
.layers-title{{font-size:10.5px;letter-spacing:0.08em;text-transform:uppercase;color:var(--muted);margin-bottom:2px;font-weight:600}}
.chk{{display:flex;align-items:center;gap:6px;font-size:11.8px;color:#d6e4f2;cursor:pointer}}
.chk input{{accent-color:var(--accent);margin:0}}
#legend-card{{bottom:14px;left:12px;min-width:220px}}
#legend-card.with-tr{{bottom:84px}}
.cbar-title{{display:flex;justify-content:space-between;font-size:11.5px;color:#dce8f5;margin-bottom:5px;font-weight:600}}
.cbar{{height:8px;border-radius:4px;border:1px solid rgba(255,255,255,0.18)}}
.cbar-ticks{{display:flex;justify-content:space-between;font-size:10.5px;color:var(--muted);margin-top:4px;font-variant-numeric:tabular-nums}}
.feat-dots{{display:flex;gap:10px;flex-wrap:wrap;margin-top:7px;padding-top:6px;border-top:1px solid rgba(255,255,255,0.08);font-size:10.5px;color:#b8cbe0}}
.dot{{display:inline-flex;align-items:center;gap:4px}}
.dot i{{display:inline-block;width:8px;height:8px;border-radius:2px}}
#transient-bar{{position:absolute;bottom:12px;left:12px;right:12px;display:none;align-items:center;gap:10px;padding:8px 12px;z-index:12}}
#transient-bar.show{{display:flex}}
#tr-spark{{width:160px;height:36px;border-radius:5px;background:rgba(8,14,22,0.72);border:1px solid rgba(125,160,200,0.18);flex:0 0 auto}}
#tr-slider{{flex:1;min-width:120px}}
.tr-time{{font-variant-numeric:tabular-nums;font-weight:600;color:#fff;min-width:108px;font-size:12px}}
footer{{display:flex;justify-content:space-between;align-items:center;padding:0 12px;background:rgba(9,15,24,0.96);border-top:1px solid var(--border);font-size:11px;color:var(--muted)}}
</style></head><body>
<header>
  <div class="brand"><b id="brand-tool">WAYRICAD</b><span class="sep">/</span><span id="brand-sub">3D View</span></div>
  <div class="grp">
    <select id="field-select" title="Switch displayed physical quantity"></select>
    <select id="palette-select" title="Color palette">
      <option value="inferno">Inferno</option>
      <option value="plasma">Plasma</option>
      <option value="viridis">Viridis</option>
      <option value="turbo">Turbo</option>
    </select>
  </div>
  <div class="grp">
    <button id="v-fit">Fit</button>
    <button id="v-iso" class="active">Iso</button>
    <button id="v-top">Top</button>
    <button id="v-bot">Bottom</button>
    <button id="v-side">Side</button>
  </div>
  <div class="grp">
    <span style="color:var(--muted);font-size:11.5px">Depth</span>
    <select id="depth-select"><option value="1">1×</option><option value="2" selected>2×</option><option value="3">3×</option><option value="5">5×</option><option value="10">10×</option><option value="20">20×</option></select>
    <select id="clip-axis"><option value="none">Whole</option><option value="x">Cut X</option><option value="y">Cut Y</option><option value="z">Cut Z</option></select>
    <input id="clip-slider" type="range" min="0.05" max="1" step="0.01" value="1" style="width:76px;display:none">
  </div>
  <div class="grp">
    <button id="btn-peak" class="accent">Peak</button>
    <button id="btn-min">Min</button>
    <button id="btn-clear">Clear pin</button>
  </div>
  <div class="spacer"></div>
  <div class="grp">{kwv_btn}</div>
</header>
<main>
  <canvas id="field-canvas"></canvas>
  <div id="probe-chip"></div>
  <aside id="stats-card" class="hud-card">
    <div id="peak-val" class="peak-val">—</div>
    <div id="stats-lines"></div>
  </aside>
  <aside id="layers-card" class="hud-card">
    <div class="layers-title">Display &amp; Features</div>
    <label class="chk"><input type="checkbox" id="chk-contours" checked> Iso-contours</label>
    <label class="chk"><input type="checkbox" id="chk-edges" checked> Crisp edges &amp; rim</label>
    <label class="chk"><input type="checkbox" id="chk-parts" checked> 3D Parts</label>
    <label class="chk"><input type="checkbox" id="chk-labels" checked> Part labels</label>
    <label class="chk"><input type="checkbox" id="chk-grid" checked> Floor grid &amp; axes</label>
    <label class="chk" id="lbl-air"><input type="checkbox" id="chk-air" checked> AirSlice plume</label>
    <label class="chk" id="lbl-contacts"><input type="checkbox" id="chk-contacts" checked> Contacts / mounts</label>
    <label class="chk" id="lbl-tracks"><input type="checkbox" id="chk-tracks" checked> Copper tracks</label>
  </aside>
  <aside id="legend-card" class="hud-card">
    <div class="cbar-title"><span id="cbar-label">Value</span><span id="cbar-cells"></span></div>
    <div id="cbar-grad" class="cbar"></div>
    <div id="cbar-ticks" class="cbar-ticks"></div>
    <div class="feat-dots">
      <span class="dot"><i style="background:#3cd6b8"></i>PCB rim</span>
      <span class="dot"><i style="background:#7fa8d4"></i>Parts</span>
      <span class="dot"><i style="background:#ff9f40"></i>Peak/Pin</span>
      <span class="dot" id="dot-air"><i style="background:#9d4edd"></i>AirSlice</span>
    </div>
  </aside>
  <section id="transient-bar" class="hud-card">
    <button id="tr-prev" title="Previous frame">⏮</button>
    <button id="tr-play" class="active" style="min-width:66px">▶ Play</button>
    <button id="tr-next" title="Next frame">⏭</button>
    <span id="tr-time" class="tr-time">t = 0.00 s</span>
    <input id="tr-slider" type="range" min="0" max="1" step="1" value="0">
    <canvas id="tr-spark" width="320" height="72"></canvas>
    <select id="tr-speed" title="Playback speed"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="4">4×</option></select>
    <label class="chk"><input type="checkbox" id="tr-lock" checked> Lock scale</label>
    <label class="chk"><input type="checkbox" id="tr-loop" checked> Loop</label>
  </section>
  <div id="kwv-wrap"><div id="kwv-host"></div></div>
</main>
<footer>
  <span id="hint">Drag to orbit · Shift-drag / Right-drag to pan · Wheel to zoom · Click to pin probe · Space to play/pause</span>
  <span id="model-note">Offline · WayriCAD 3D Field Viewer · KiCad WebView 1.2.2</span>
</footer>
{kwv_script}
<script>
const SCENE = {scene_json};
const RAW_PAYLOAD = {payload_json};
const BOARD_NAME = {board_name_json};
const BOARD_B64 = {board_b64_json};

const PALETTES = {{
  inferno: [[0,[0,0,4]],[0.14,[27,12,65]],[0.28,[74,12,107]],[0.42,[120,28,109]],[0.57,[165,44,96]],[0.71,[207,68,70]],[0.85,[247,130,36]],[1,[252,255,164]]],
  plasma:  [[0,[13,8,135]],[0.2,[83,2,163]],[0.4,[156,23,158]],[0.6,[204,71,120]],[0.8,[240,148,79]],[1,[240,249,33]]],
  viridis: [[0,[68,1,84]],[0.2,[59,82,139]],[0.4,[33,145,140]],[0.6,[94,201,98]],[0.85,[200,224,32]],[1,[253,231,37]]],
  turbo:   [[0,[48,18,59]],[0.18,[65,69,171]],[0.36,[40,162,235]],[0.54,[72,226,120]],[0.72,[210,224,52]],[0.88,[251,126,33]],[1,[122,4,3]]]
}};

function samplePalette(name, t) {{
  const stops = PALETTES[name] || PALETTES.inferno;
  t = Math.max(0, Math.min(1, t));
  for (let i = 1; i < stops.length; i++) {{
    if (t <= stops[i][0]) {{
      const [t0, c0] = stops[i-1], [t1, c1] = stops[i];
      const u = (t - t0) / Math.max(1e-6, t1 - t0);
      return [Math.round(c0[0]+(c1[0]-c0[0])*u), Math.round(c0[1]+(c1[1]-c0[1])*u), Math.round(c0[2]+(c1[2]-c0[2])*u)];
    }}
  }}
  return stops[stops.length-1][1];
}}
function palCss(name, t, a=1) {{
  const [r,g,b] = samplePalette(name, t);
  return a < 1 ? `rgba(${{r}},${{g}},${{b}},${{a}})` : `rgb(${{r}},${{g}},${{b}})`;
}}
function palGradient(name) {{
  const stops = PALETTES[name] || PALETTES.inferno;
  return `linear-gradient(90deg,${{stops.map(([p,[r,g,b]])=>`rgb(${{r}},${{g}},${{b}}) ${{(p*100).toFixed(0)}}%`).join(',')}})`;
}}

const canvas = document.getElementById('field-canvas');
const ctx = canvas.getContext('2d');
document.getElementById('brand-tool').textContent = SCENE.tool || 'WAYRICAD';
document.getElementById('brand-sub').textContent = SCENE.subtitle || '3D View';
document.getElementById('model-note').textContent = SCENE.note || 'Offline · WayriCAD 3D';
const palSel = document.getElementById('palette-select');
palSel.value = SCENE.palette || 'inferno';

const fieldSel = document.getElementById('field-select');
if (SCENE.fields.length) {{
  SCENE.fields.forEach((f, i) => {{
    const o = document.createElement('option');
    o.value = i; o.textContent = f.name;
    fieldSel.appendChild(o);
  }});
}} else {{
  const o = document.createElement('option');
  o.value = -1; o.textContent = '3D Board Outline';
  fieldSel.appendChild(o);
}}

document.getElementById('lbl-air').style.display = SCENE.air_slice_supported ? 'flex' : 'none';
document.getElementById('dot-air').style.display = SCENE.air_slice_supported ? 'inline-flex' : 'none';
document.getElementById('lbl-contacts').style.display = SCENE.contacts.length ? 'flex' : 'none';
document.getElementById('lbl-tracks').style.display = SCENE.tracks.length ? 'flex' : 'none';

const outline0 = SCENE.outline;
const _minDim = Math.min(
  Math.max(...outline0.map(p=>p[0])) - Math.min(...outline0.map(p=>p[0])),
  Math.max(...outline0.map(p=>p[1])) - Math.min(...outline0.map(p=>p[1]))
);
const _defaultDepth = _minDim < 6 ? 1.0 : 2.0;
document.getElementById('depth-select').value = String(_defaultDepth);

const state = {{
  fieldIdx: SCENE.fields.length ? 0 : -1,
  palette: palSel.value,
  yaw: -0.78,
  pitch: 0.54,
  zoom: 1.0,
  panX: 0, panY: 0,
  depth: _defaultDepth,
  clipAxis: 'none',
  clipFrac: 1.0,
  contours: true,
  edges: true,
  parts: true,
  labels: true,
  grid: true,
  air: SCENE.air_slice_supported,
  contacts: true,
  tracks: true,
  pin: null,
  hover: null,
  frameIdx: Math.max(0, SCENE.frames.length - 1),
  playing: false,
  speed: 1.0,
  loop: true,
  lockScale: true,
  kwvOpen: false,
  kwvReady: false,
}};

const outline = SCENE.outline;
const bx0 = Math.min(...outline.map(p=>p[0])), bx1 = Math.max(...outline.map(p=>p[0]));
const by0 = Math.min(...outline.map(p=>p[1])), by1 = Math.max(...outline.map(p=>p[1]));
const bcx = (bx0+bx1)*0.5, bcy = (by0+by1)*0.5, bcz = (SCENE.thickness_mm || 1.6)*0.5;
const span = Math.max(12, Math.hypot(bx1-bx0, by1-by0));

// Compute global range across all transient frames if available
let globalMin = 0, globalMax = 1;
if (SCENE.frames.length) {{
  globalMin = Math.min(...SCENE.frames.map(f=>f.min));
  globalMax = Math.max(...SCENE.frames.map(f=>f.peak));
}}

function activeField() {{
  if (state.fieldIdx < 0 || !SCENE.fields[state.fieldIdx]) return null;
  const f = SCENE.fields[state.fieldIdx];
  if (SCENE.frames.length && f.kind === 'grid' && SCENE.frames[state.frameIdx]?.values) {{
    return {{ ...f, values: SCENE.frames[state.frameIdx].values }};
  }}
  return f;
}}

function fieldStats(f) {{
  if (!f) return {{ min: 0, max: 1, peakPt: null, minPt: null }};
  if (SCENE.frames.length && state.lockScale && f.kind === 'grid') {{
    const fr = SCENE.frames[state.frameIdx];
    const pts = findGridExtrema(f);
    return {{ min: globalMin, max: Math.max(globalMin + 1e-6, globalMax), peakVal: fr.peak, minVal: fr.min, peakPt: pts.peakPt, minPt: pts.minPt }};
  }}
  if (f.kind === 'grid') {{
    const pts = findGridExtrema(f);
    return {{ min: pts.min, max: Math.max(pts.min + 1e-6, pts.max), peakVal: pts.max, minVal: pts.min, peakPt: pts.peakPt, minPt: pts.minPt }};
  }}
  if (f.kind === 'trimesh') {{
    let mn = Infinity, mx = -Infinity, minPt = null, peakPt = null;
    if (f.vertex_values) {{
      f.vertex_values.forEach((v, i) => {{
        if (!Number.isFinite(v)) return;
        const p = f.points[i];
        if (v < mn) {{ mn = v; minPt = [p[0], p[1], f.z, v]; }}
        if (v > mx) {{ mx = v; peakPt = [p[0], p[1], f.z, v]; }}
      }});
    }} else if (f.cell_values) {{
      f.cell_values.forEach((v, i) => {{
        if (!Number.isFinite(v)) return;
        const t = f.triangles[i];
        const cx = (f.points[t[0]][0]+f.points[t[1]][0]+f.points[t[2]][0])/3;
        const cy = (f.points[t[0]][1]+f.points[t[1]][1]+f.points[t[2]][1])/3;
        if (v < mn) {{ mn = v; minPt = [cx, cy, f.z, v]; }}
        if (v > mx) {{ mx = v; peakPt = [cx, cy, f.z, v]; }}
      }});
    }}
    if (!Number.isFinite(mn)) {{ mn = 0; mx = 1; }}
    return {{ min: mn, max: Math.max(mn + 1e-9, mx), peakVal: mx, minVal: mn, peakPt, minPt }};
  }}
  if (f.kind === 'segments') {{
    let mn = Infinity, mx = -Infinity, minPt = null, peakPt = null;
    (f.segments || []).forEach(s => {{
      if (!Number.isFinite(s.v)) return;
      const cx = (s.a[0]+s.b[0])*0.5, cy = (s.a[1]+s.b[1])*0.5, cz = (s.a[2]+s.b[2])*0.5;
      if (s.v < mn) {{ mn = s.v; minPt = [cx, cy, cz, s.v]; }}
      if (s.v > mx) {{ mx = s.v; peakPt = [cx, cy, cz, s.v]; }}
    }});
    if (!Number.isFinite(mn)) {{ mn = 0; mx = 1; }}
    return {{ min: mn, max: Math.max(mn + 1e-6, mx), peakVal: mx, minVal: mn, peakPt, minPt }};
  }}
  return {{ min: 0, max: 1, peakPt: null, minPt: null }};
}}

function findGridExtrema(f) {{
  let mn = Infinity, mx = -Infinity, minPt = null, peakPt = null;
  for (let j = 0; j < f.ys.length; j++) {{
    for (let i = 0; i < f.xs.length; i++) {{
      const v = f.values[j]?.[i];
      if (v == null || !Number.isFinite(v)) continue;
      if (v < mn) {{ mn = v; minPt = [f.xs[i], f.ys[j], f.z, v]; }}
      if (v > mx) {{ mx = v; peakPt = [f.xs[i], f.ys[j], f.z, v]; }}
    }}
  }}
  if (!Number.isFinite(mn)) {{ mn = 0; mx = 1; }}
  return {{ min: mn, max: mx, minPt, peakPt }};
}}

function fmt(v, unit) {{
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  const s = a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(3) : v.toFixed(5);
  return unit ? `${{s}} ${{unit}}` : s;
}}

let viewW = 1, viewH = 1, dpr = 1;
function project(x, y, z) {{
  const dx = x - bcx, dy = y - bcy, dz = (z - bcz) * state.depth;
  const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw);
  const cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
  const rx = -sy * dx + cy * dy;
  const ry = cy * dx + sy * dy;
  const rz = dz;
  const depthCam = ry * cp - rz * sp + span * 2.15;
  const vy = ry * sp + rz * cp;
  const fov = Math.min(viewW, viewH) * 1.48 * state.zoom;
  const persp = fov / Math.max(span * 0.25, depthCam);
  return {{ sx: viewW * 0.5 + state.panX + rx * persp, sy: viewH * 0.52 + state.panY - vy * persp, z: depthCam }};
}}

function clipPass(x, y, z) {{
  if (state.clipAxis === 'none') return true;
  if (state.clipAxis === 'x') return x <= bx0 + (bx1 - bx0) * state.clipFrac + 1e-6;
  if (state.clipAxis === 'y') return y <= by0 + (by1 - by0) * state.clipFrac + 1e-6;
  if (state.clipAxis === 'z') return z <= (SCENE.thickness_mm + 4) * state.clipFrac + 1e-6;
  return true;
}}

function drawPoly(pts, fill, stroke, lw=1) {{
  if (!pts.length) return;
  ctx.beginPath();
  ctx.moveTo(pts[0].sx, pts[0].sy);
  for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].sx, pts[i].sy);
  ctx.closePath();
  if (fill) {{ ctx.fillStyle = fill; ctx.fill(); }}
  if (stroke) {{ ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }}
}}

function drawBox3D(x, y, w, h, z0, z1, fillTop, fillSide, edgeCol, lw=1.0) {{
  const hw = w * 0.5, hh = h * 0.5;
  const c = [
    [x-hw, y-hh, z0], [x+hw, y-hh, z0], [x+hw, y+hh, z0], [x-hw, y+hh, z0],
    [x-hw, y-hh, z1], [x+hw, y-hh, z1], [x+hw, y+hh, z1], [x-hw, y+hh, z1],
  ].map(p => project(p[0], p[1], p[2]));
  const faces = [
    {{ idx: [0,1,5,4], fill: fillSide, z: (c[0].z+c[1].z+c[4].z+c[5].z)*0.25 }},
    {{ idx: [1,2,6,5], fill: fillSide, z: (c[1].z+c[2].z+c[5].z+c[6].z)*0.25 }},
    {{ idx: [2,3,7,6], fill: fillSide, z: (c[2].z+c[3].z+c[6].z+c[7].z)*0.25 }},
    {{ idx: [3,0,4,7], fill: fillSide, z: (c[3].z+c[0].z+c[7].z+c[4].z)*0.25 }},
    {{ idx: [4,5,6,7], fill: fillTop,  z: (c[4].z+c[5].z+c[6].z+c[7].z)*0.25 }},
  ];
  faces.sort((a,b)=>b.z-a.z);
  for (const f of faces) drawPoly(f.idx.map(i=>c[i]), f.fill, state.edges ? edgeCol : null, lw);
  return project(x, y, z1 + 0.35);
}}

// Crisp marching-squares iso-contour segments across a grid cell
function drawContoursGrid(f, mn, mx) {{
  const levels = 8;
  ctx.strokeStyle = 'rgba(255,255,255,0.28)';
  ctx.lineWidth = 0.85;
  ctx.beginPath();
  for (let l = 1; l < levels; l++) {{
    const iso = mn + (mx - mn) * (l / levels);
    for (let j = 0; j < f.ys.length - 1; j++) {{
      for (let i = 0; i < f.xs.length - 1; i++) {{
        const v00 = f.values[j][i], v10 = f.values[j][i+1], v11 = f.values[j+1][i+1], v01 = f.values[j+1][i];
        if (v00==null || v10==null || v11==null || v01==null) continue;
        const x0 = f.xs[i], x1 = f.xs[i+1], y0 = f.ys[j], y1 = f.ys[j+1];
        if (!clipPass((x0+x1)*0.5, (y0+y1)*0.5, f.z)) continue;
        const pts = [];
        const interp = (a,b,va,vb) => {{
          if ((va < iso && vb < iso) || (va >= iso && vb >= iso)) return;
          const u = (iso - va) / (vb - va || 1e-9);
          pts.push([a[0]+(b[0]-a[0])*u, a[1]+(b[1]-a[1])*u]);
        }};
        interp([x0,y0],[x1,y0],v00,v10);
        interp([x1,y0],[x1,y1],v10,v11);
        interp([x1,y1],[x0,y1],v11,v01);
        interp([x0,y1],[x0,y0],v01,v00);
        if (pts.length >= 2) {{
          const a = project(pts[0][0], pts[0][1], f.z + 0.04);
          const b = project(pts[1][0], pts[1][1], f.z + 0.04);
          ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
        }}
      }}
    }}
  }}
  ctx.stroke();
}}

function draw() {{
  dpr = window.devicePixelRatio || 1;
  viewW = canvas.clientWidth || 1200;
  viewH = canvas.clientHeight || 720;
  if (canvas.width !== Math.round(viewW * dpr) || canvas.height !== Math.round(viewH * dpr)) {{
    canvas.width = Math.round(viewW * dpr);
    canvas.height = Math.round(viewH * dpr);
  }}
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, viewW, viewH);

  const f = activeField();
  const st = fieldStats(f);
  const unit = f ? f.unit : SCENE.unit;
  const mn = st.min, mx = st.max;

  // Update HUD stats & colorbar
  const peakDisplay = st.peakVal != null ? st.peakVal : mx;
  document.getElementById('peak-val').textContent = f
    ? (unit === 'V' ? `${{fmt(st.minVal != null ? st.minVal : mn, unit)}} min` : `${{fmt(peakDisplay, unit)}} peak`)
    : SCENE.tool;
  const statsEl = document.getElementById('stats-lines');
  const lines = [...SCENE.summary];
  if (SCENE.frames.length) {{
    const fr = SCENE.frames[state.frameIdx];
    lines.unshift(`Frame ${{state.frameIdx+1}}/${{SCENE.frames.length}} · ${{fr.label}} · Mean ${{fmt(fr.mean, unit)}}`);
  }}
  statsEl.innerHTML = lines.slice(0, 6).map((l, i)=>`<div class="stat-line${{i>2?' muted':''}}">${{l.replace(/</g,'&lt;')}}</div>`).join('');

  document.getElementById('cbar-label').textContent = f ? f.name : '3D Geometry';
  document.getElementById('cbar-cells').textContent = f ? (f.source_cells || '') : `${{SCENE.parts.length}} parts`;
  document.getElementById('cbar-grad').style.background = palGradient(state.palette);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(u => {{
    const v = mn + (mx - mn) * u;
    return `<span>${{Math.abs(v)>=10?v.toFixed(1):v.toFixed(3)}}</span>`;
  }}).join('');
  document.getElementById('cbar-ticks').innerHTML = ticks;
  document.getElementById('legend-card').classList.toggle('with-tr', SCENE.frames.length > 0);

  // 1. Subtle floor reference grid + RGB axes triad
  if (state.grid) {{
    const pad = Math.max(12, span * 0.16);
    const gx0 = Math.floor((bx0 - pad) / 10) * 10, gx1 = Math.ceil((bx1 + pad) / 10) * 10;
    const gy0 = Math.floor((by0 - pad) / 10) * 10, gy1 = Math.ceil((by1 + pad) / 10) * 10;
    ctx.strokeStyle = 'rgba(110,145,185,0.12)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = gx0; x <= gx1; x += 10) {{
      const a = project(x, gy0, -0.6), b = project(x, gy1, -0.6);
      ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
    }}
    for (let y = gy0; y <= gy1; y += 10) {{
      const a = project(gx0, y, -0.6), b = project(gx1, y, -0.6);
      ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
    }}
    ctx.stroke();
    // Axes triad anchored at board corner
    const al = Math.max(6, Math.min(18, span * 0.11));
    const azLen = Math.max(3, Math.min(12, span * 0.08)) / Math.max(0.5, state.depth);
    const o = project(bx0, by0, -0.4);
    const ax = project(bx0 + al, by0, -0.4), ay = project(bx0, by0 + al, -0.4), az = project(bx0, by0, -0.4 + azLen);
    [['#ff6b6b', ax, 'X'], ['#4be0c0', ay, 'Y'], ['#5aa9ff', az, 'Z']].forEach(([col, end, lbl]) => {{
      ctx.strokeStyle = col; ctx.lineWidth = 1.8;
      ctx.beginPath(); ctx.moveTo(o.sx, o.sy); ctx.lineTo(end.sx, end.sy); ctx.stroke();
      ctx.fillStyle = col; ctx.font = '600 10px system-ui'; ctx.fillText(lbl, end.sx + 3, end.sy + 3);
    }});
  }}

  // 2. Extruded PCB substrate slab with crisp rim edges
  const th = SCENE.thickness_mm || 1.6;
  drawBox3D(bcx, bcy, bx1 - bx0, by1 - by0, 0, th, 'rgba(26,56,48,0.86)', 'rgba(20,42,38,0.92)', 'rgba(60,214,184,0.55)', 1.2);

  // 3. Copper tracks (crisp feature layer)
  if (state.tracks && SCENE.tracks.length) {{
    ctx.lineWidth = 1.25;
    for (const tr of SCENE.tracks) {{
      const z = tr.layer.startsWith('B.') ? 0.02 : th + 0.02;
      if (!clipPass(tr.a[0], tr.a[1], z)) continue;
      ctx.strokeStyle = tr.layer.startsWith('B.') ? 'rgba(92,166,245,0.48)' : 'rgba(225,130,98,0.52)';
      const a = project(tr.a[0], tr.a[1], z), b = project(tr.b[0], tr.b[1], z);
      ctx.beginPath(); ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy); ctx.stroke();
    }}
  }}

  // 4. Primary 3D Scalar Field (Grid or Triangle Mesh)
  if (f && f.kind === 'grid') {{
    const cells = [];
    for (let j = 0; j < f.ys.length - 1; j++) {{
      for (let i = 0; i < f.xs.length - 1; i++) {{
        const v00 = f.values[j][i], v10 = f.values[j][i+1], v11 = f.values[j+1][i+1], v01 = f.values[j+1][i];
        const valid = [v00,v10,v11,v01].filter(v=>v!=null&&Number.isFinite(v));
        if (!valid.length) continue;
        const cx = (f.xs[i]+f.xs[i+1])*0.5, cy = (f.ys[j]+f.ys[j+1])*0.5;
        if (!clipPass(cx, cy, f.z)) continue;
        const avg = valid.reduce((a,b)=>a+b,0)/valid.length;
        const u = (avg - mn) / Math.max(1e-9, mx - mn);
        const p = [
          project(f.xs[i], f.ys[j], f.z + 0.03),
          project(f.xs[i+1], f.ys[j], f.z + 0.03),
          project(f.xs[i+1], f.ys[j+1], f.z + 0.03),
          project(f.xs[i], f.ys[j+1], f.z + 0.03),
        ];
        cells.push({{ p, col: palCss(state.palette, u, 0.94), z: (p[0].z+p[1].z+p[2].z+p[3].z)*0.25 }});
      }}
    }}
    cells.sort((a,b)=>b.z-a.z);
    for (const c of cells) drawPoly(c.p, c.col, c.col, 0.35);
    if (state.contours) drawContoursGrid(f, mn, mx);
  }} else if (f && f.kind === 'trimesh') {{
    const tris = [];
    for (let ti = 0; ti < f.triangles.length; ti++) {{
      const [i0, i1, i2] = f.triangles[ti];
      const p0 = f.points[i0], p1 = f.points[i1], p2 = f.points[i2];
      const cx = (p0[0]+p1[0]+p2[0])/3, cy = (p0[1]+p1[1]+p2[1])/3;
      if (!clipPass(cx, cy, f.z)) continue;
      const v = f.vertex_values
        ? (f.vertex_values[i0]+f.vertex_values[i1]+f.vertex_values[i2])/3
        : f.cell_values[ti];
      const u = (v - mn) / Math.max(1e-9, mx - mn);
      const pr = [project(p0[0],p0[1],f.z+0.04), project(p1[0],p1[1],f.z+0.04), project(p2[0],p2[1],f.z+0.04)];
      tris.push({{ pr, col: palCss(state.palette, u, 0.96), z: (pr[0].z+pr[1].z+pr[2].z)/3 }});
    }}
    tris.sort((a,b)=>b.z-a.z);
    for (const t of tris) drawPoly(t.pr, t.col, state.edges ? 'rgba(255,255,255,0.10)' : t.col, 0.5);
  }} else if (f && f.kind === 'segments') {{
    const segs = [];
    for (const s of (f.segments || [])) {{
      const cx = (s.a[0]+s.b[0])*0.5, cy = (s.a[1]+s.b[1])*0.5, cz = (s.a[2]+s.b[2])*0.5;
      if (!clipPass(cx, cy, cz)) continue;
      const u = (s.v - mn) / Math.max(1e-9, mx - mn);
      const pa = project(s.a[0], s.a[1], s.a[2]);
      const pb = project(s.b[0], s.b[1], s.b[2]);
      segs.push({{ pa, pb, col: palCss(state.palette, u, 0.98), z: (pa.z+pb.z)*0.5 }});
    }}
    segs.sort((a,b)=>b.z-a.z);
    ctx.lineCap = 'round';
    for (const s of segs) {{
      ctx.strokeStyle = 'rgba(0,0,0,0.45)'; ctx.lineWidth = 6.0;
      ctx.beginPath(); ctx.moveTo(s.pa.sx, s.pa.sy); ctx.lineTo(s.pb.sx, s.pb.sy); ctx.stroke();
      ctx.strokeStyle = s.col; ctx.lineWidth = 3.6;
      ctx.beginPath(); ctx.moveTo(s.pa.sx, s.pa.sy); ctx.lineTo(s.pb.sx, s.pb.sy); ctx.stroke();
    }}
  }}

  // 5. Vertical AirSlice thermal plume (properly scaled inside viewport)
  if (state.air && SCENE.air_slice_supported && f && f.kind === 'grid' && st.peakPt) {{
    const py = st.peakPt[1];
    const hMax = Math.max(12, Math.min(34, span * 0.25)) / Math.max(0.5, state.depth);
    const rows = 14, cols = f.xs.length;
    const jNear = f.ys.reduce((best, y, idx) => Math.abs(y-py) < Math.abs(f.ys[best]-py) ? idx : best, 0);
    const quads = [];
    for (let r = 0; r < rows - 1; r++) {{
      const z0 = th + 0.1 + hMax * (r / (rows - 1));
      const z1 = th + 0.1 + hMax * ((r + 1) / (rows - 1));
      const decay = Math.exp(-2.3 * (r / rows));
      for (let i = 0; i < cols - 1; i++) {{
        const v0 = f.values[jNear]?.[i];
        const v1 = f.values[jNear]?.[i+1];
        if (v0 == null || v1 == null) continue;
        const base = (v0 + v1) * 0.5;
        const amb = SCENE.ambient_c ?? mn;
        const airT = amb + (base - amb) * decay;
        const u = (airT - mn) / Math.max(1e-9, mx - mn);
        const alpha = 0.18 + 0.44 * u;
        const p = [
          project(f.xs[i], py, z0),
          project(f.xs[i+1], py, z0),
          project(f.xs[i+1], py, z1),
          project(f.xs[i], py, z1),
        ];
        quads.push({{ p, col: palCss(state.palette, u, alpha) }});
      }}
    }}
    for (const q of quads) drawPoly(q.p, q.col, null, 0);
    if (state.edges) {{
      const c0 = project(f.xs[0], py, th+0.1), c1 = project(f.xs[cols-1], py, th+0.1);
      const c2 = project(f.xs[cols-1], py, th+0.1+hMax), c3 = project(f.xs[0], py, th+0.1+hMax);
      drawPoly([c0,c1,c2,c3], null, 'rgba(186,128,255,0.42)', 1.0);
    }}
  }}

  // 6. Chassis / mounting contacts
  if (state.contacts && SCENE.contacts.length) {{
    for (const mc of SCENE.contacts) {{
      const p = project(mc.x, mc.y, th + 0.08);
      ctx.beginPath(); ctx.arc(p.sx, p.sy, 7, 0, Math.PI*2);
      ctx.fillStyle = 'rgba(20,30,45,0.85)'; ctx.fill();
      ctx.strokeStyle = '#3cd6b8'; ctx.lineWidth = 2; ctx.stroke();
    }}
  }}

  // 7. Distinct beveled 3D component packages with crisp edges & thermal tinting
  if (state.parts && SCENE.parts.length) {{
    const fr = SCENE.frames.length ? SCENE.frames[state.frameIdx] : null;
    const sorted = SCENE.parts.map(p => ({{ p, d: project(p.x, p.y, th).z }})).sort((a,b)=>b.d-a.d);
    const labelQueue = [];
    for (const {{ p }} of sorted) {{
      if (!clipPass(p.x, p.y, th)) continue;
      const tVal = fr?.part_temps?.[p.ref] ?? p.temp;
      let topCol = 'rgba(105,126,150,0.86)', sideCol = 'rgba(66,82,102,0.92)', edgeCol = 'rgba(218,234,250,0.68)';
      if (tVal != null && Number.isFinite(tVal)) {{
        const u = (tVal - mn) / Math.max(1e-9, mx - mn);
        topCol = palCss(state.palette, u, 0.96);
        sideCol = palCss(state.palette, Math.max(0, u - 0.14), 0.94);
        edgeCol = 'rgba(255,255,255,0.85)';
      }}
      const z0 = p.side === 'bottom' ? -p.z : th;
      const z1 = p.side === 'bottom' ? 0 : th + p.z;
      const anchor = drawBox3D(p.x, p.y, p.w, p.h, z0, z1, topCol, sideCol, edgeCol, 1.15);
      if (state.labels && (p.ref.startsWith('U') || p.ref.startsWith('J') || p.ref.startsWith('Q') || tVal != null || SCENE.parts.length <= 16)) {{
        labelQueue.push({{ text: tVal != null ? `${{p.ref}} · ${{fmt(tVal, unit)}}` : p.ref, sx: anchor.sx, sy: anchor.sy }});
      }}
    }}
    ctx.font = '600 10.5px "Segoe UI",system-ui';
    for (const lbl of labelQueue.slice(0, 18)) {{
      const tw = ctx.measureText(lbl.text).width + 10;
      ctx.fillStyle = 'rgba(11,19,30,0.84)';
      ctx.strokeStyle = 'rgba(125,165,205,0.5)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(lbl.sx - tw*0.5, lbl.sy - 18, tw, 16, 4); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#edf5ff';
      ctx.fillText(lbl.text, lbl.sx - tw*0.5 + 5, lbl.sy - 6.5);
    }}
  }}

  // 8. Pinned 3D probe marker
  if (state.pin) {{
    const pp = project(state.pin[0], state.pin[1], state.pin[2] + 0.15);
    ctx.beginPath(); ctx.arc(pp.sx, pp.sy, 6.5, 0, Math.PI*2);
    ctx.fillStyle = '#ffffff'; ctx.fill();
    ctx.strokeStyle = '#ff6b3d'; ctx.lineWidth = 2.5; ctx.stroke();
    const chip = document.getElementById('probe-chip');
    chip.textContent = `Pinned · ${{state.pinLabel || 'Sample'}} · ${{fmt(state.pin[3], unit)}} · (${{state.pin[0].toFixed(2)}}, ${{state.pin[1].toFixed(2)}}, ${{state.pin[2].toFixed(2)}}) mm`;
    chip.classList.add('show');
  }} else {{
    document.getElementById('probe-chip').classList.remove('show');
  }}

  if (SCENE.frames.length) drawSparkline();
}}

// Transient simulation sparkline & controls
function drawSparkline() {{
  const sc = document.getElementById('tr-spark');
  const sctx = sc.getContext('2d');
  const w = sc.width, h = sc.height;
  sctx.clearRect(0, 0, w, h);
  const frames = SCENE.frames;
  if (frames.length < 2) return;
  const lo = Math.min(...frames.map(f=>f.min));
  const hi = Math.max(lo + 1e-6, ...frames.map(f=>f.peak));
  const px = i => 8 + (w - 16) * (i / (frames.length - 1));
  const py = v => h - 8 - (h - 16) * ((v - lo) / (hi - lo));
  // Mean band
  sctx.strokeStyle = 'rgba(130,170,210,0.45)'; sctx.lineWidth = 1.6;
  sctx.beginPath(); frames.forEach((f,i)=>i?sctx.lineTo(px(i),py(f.mean)):sctx.moveTo(px(i),py(f.mean))); sctx.stroke();
  // Peak curve
  sctx.strokeStyle = '#3cd6b8'; sctx.lineWidth = 2.4;
  sctx.beginPath(); frames.forEach((f,i)=>i?sctx.lineTo(px(i),py(f.peak)):sctx.moveTo(px(i),py(f.peak))); sctx.stroke();
  // Playhead
  const cx = px(state.frameIdx);
  sctx.strokeStyle = '#ff9f40'; sctx.lineWidth = 2;
  sctx.beginPath(); sctx.moveTo(cx, 2); sctx.lineTo(cx, h - 2); sctx.stroke();
  sctx.beginPath(); sctx.arc(cx, py(frames[state.frameIdx].peak), 4, 0, Math.PI*2);
  sctx.fillStyle = '#ff9f40'; sctx.fill();
}}

if (SCENE.frames.length) {{
  const bar = document.getElementById('transient-bar');
  const slider = document.getElementById('tr-slider');
  const timeEl = document.getElementById('tr-time');
  const playBtn = document.getElementById('tr-play');
  bar.classList.add('show');
  slider.max = String(SCENE.frames.length - 1);
  slider.value = String(state.frameIdx);
  timeEl.textContent = SCENE.frames[state.frameIdx].label;

  let timer = null;
  function setFrame(idx) {{
    state.frameIdx = Math.max(0, Math.min(SCENE.frames.length - 1, idx));
    slider.value = String(state.frameIdx);
    timeEl.textContent = SCENE.frames[state.frameIdx].label;
    draw();
  }}
  function togglePlay() {{
    state.playing = !state.playing;
    playBtn.textContent = state.playing ? '❚❚ Pause' : '▶ Play';
    if (timer) {{ clearInterval(timer); timer = null; }}
    if (state.playing) {{
      timer = setInterval(() => {{
        let next = state.frameIdx + 1;
        if (next >= SCENE.frames.length) {{
          if (state.loop) next = 0;
          else {{ state.playing = false; playBtn.textContent = '▶ Play'; clearInterval(timer); timer = null; return; }}
        }}
        setFrame(next);
      }}, Math.max(80, Math.round(550 / state.speed)));
    }}
  }}
  playBtn.onclick = togglePlay;
  document.getElementById('tr-prev').onclick = () => setFrame(state.frameIdx - 1);
  document.getElementById('tr-next').onclick = () => setFrame(state.frameIdx + 1);
  slider.oninput = e => setFrame(parseInt(e.target.value, 10));
  document.getElementById('tr-speed').onchange = e => {{ state.speed = parseFloat(e.target.value); if (state.playing) {{ togglePlay(); togglePlay(); }} }};
  document.getElementById('tr-lock').onchange = e => {{ state.lockScale = e.target.checked; draw(); }};
  document.getElementById('tr-loop').onchange = e => {{ state.loop = e.target.checked; }};
  window.addEventListener('keydown', e => {{ if (e.code === 'Space') {{ e.preventDefault(); togglePlay(); }} }});
}}

// Pointer controls (orbit / pan / zoom / click-to-pin)
let drag = null;
canvas.onpointerdown = e => {{ drag = {{ x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey, moved: false }}; canvas.setPointerCapture(e.pointerId); }};
canvas.oncontextmenu = e => e.preventDefault();
canvas.onpointermove = e => {{
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.hypot(dx, dy) > 2) drag.moved = true;
  if (drag.pan) {{ state.panX += dx; state.panY += dy; }}
  else {{ state.yaw -= dx * 0.008; state.pitch = Math.max(-1.52, Math.min(1.52, state.pitch + dy * 0.008)); }}
  drag.x = e.clientX; drag.y = e.clientY;
  draw();
}};
canvas.onpointerup = e => {{
  if (drag && !drag.moved) {{
    // Pin nearest grid sample or part center
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const f = activeField();
    let best = null, bd = 26;
    if (f && f.kind === 'grid') {{
      for (let j = 0; j < f.ys.length; j += 2) {{
        for (let i = 0; i < f.xs.length; i += 2) {{
          const v = f.values[j]?.[i]; if (v == null) continue;
          const p = project(f.xs[i], f.ys[j], f.z);
          const d = Math.hypot(p.sx - mx, p.sy - my);
          if (d < bd) {{ bd = d; best = [f.xs[i], f.ys[j], f.z, v]; }}
        }}
      }}
    }}
    if (best) {{ state.pin = best; state.pinLabel = 'Surface interpolation'; draw(); }}
  }}
  drag = null;
}};
canvas.onwheel = e => {{ e.preventDefault(); state.zoom = Math.max(0.25, Math.min(12, state.zoom * Math.exp(-e.deltaY * 0.0012))); draw(); }};

// Toolbar bindings
fieldSel.onchange = e => {{ state.fieldIdx = parseInt(e.target.value, 10); state.pin = null; draw(); }};
palSel.onchange = e => {{ state.palette = e.target.value; draw(); }};
document.getElementById('depth-select').onchange = e => {{ state.depth = parseFloat(e.target.value); draw(); }};
document.getElementById('clip-axis').onchange = e => {{
  state.clipAxis = e.target.value;
  document.getElementById('clip-slider').style.display = state.clipAxis === 'none' ? 'none' : 'inline-block';
  draw();
}};
document.getElementById('clip-slider').oninput = e => {{ state.clipFrac = parseFloat(e.target.value); draw(); }};
[['chk-contours','contours'],['chk-edges','edges'],['chk-parts','parts'],['chk-labels','labels'],['chk-grid','grid'],['chk-air','air'],['chk-contacts','contacts'],['chk-tracks','tracks']].forEach(([id,key]) => {{
  const el = document.getElementById(id); if (el) el.onchange = e => {{ state[key] = e.target.checked; draw(); }};
}});
function setCam(id, yaw, pitch, zoom=1.0) {{
  state.yaw = yaw; state.pitch = pitch; state.zoom = zoom; state.panX = 0; state.panY = 0;
  ['v-fit','v-iso','v-top','v-bot','v-side'].forEach(b=>document.getElementById(b).classList.toggle('active', b===id));
  draw();
}}
document.getElementById('v-fit').onclick = () => setCam('v-fit', -0.78, 0.54, 1.0);
document.getElementById('v-iso').onclick = () => setCam('v-iso', -0.78, 0.54, 1.0);
document.getElementById('v-top').onclick = () => setCam('v-top', 0.0, 1.50, 1.0);
document.getElementById('v-bot').onclick = () => setCam('v-bot', 0.0, -1.50, 1.0);
document.getElementById('v-side').onclick = () => setCam('v-side', -Math.PI/2, 0.05, 1.0);
document.getElementById('btn-peak').onclick = () => {{ const st = fieldStats(activeField()); if (st.peakPt) {{ state.pin = st.peakPt; state.pinLabel = 'Displayed peak'; draw(); }} }};
document.getElementById('btn-min').onclick = () => {{ const st = fieldStats(activeField()); if (st.minPt) {{ state.pin = st.minPt; state.pinLabel = 'Displayed minimum'; draw(); }} }};
document.getElementById('btn-clear').onclick = () => {{ state.pin = null; draw(); }};

// Lazy-init KiCad WebView 1.2.2 WebGL2 PCB view on demand
const kwvBtn = document.getElementById('btn-kwv');
if (kwvBtn) {{
  kwvBtn.onclick = async () => {{
    state.kwvOpen = !state.kwvOpen;
    kwvBtn.classList.toggle('active', state.kwvOpen);
    document.getElementById('kwv-wrap').classList.toggle('open', state.kwvOpen);
    kwvBtn.textContent = state.kwvOpen ? 'Back to 3D Field' : 'KiCad 3D PCB';
    if (state.kwvOpen && !state.kwvReady && typeof KiCadWebView !== 'undefined') {{
      state.kwvReady = true;
      const bytes = Uint8Array.from(atob(BOARD_B64), c => c.charCodeAt(0));
      const v = new KiCadWebView.Viewer('#kwv-host', {{ theme: 'dark', inspectOnSelect: false }});
      await v.loadFiles([{{ path: BOARD_NAME || 'board.kicad_pcb', bytes }}], {{ view: '3d' }});
    }}
  }};
}}

new ResizeObserver(draw).observe(canvas);
draw();
</script></body></html>'''


def open_3d_analysis_window(
    parent,
    *,
    board_path: str | Path | None = None,
    result_payload: dict | None = None,
    title: str = "WayriCAD 3D Analysis Viewer",
    profile_badges: dict[str, str] | None = None,
    extra_roots=(),
):
    """Open the unified dark 3D field & transient viewer in wx.Frame (or browser fallback)."""
    document = build_3d_analysis_html(
        board_path=board_path,
        result_payload=result_payload,
        title=title,
        profile_badges=profile_badges,
        extra_roots=extra_roots,
    )
    server = LocalHtmlServer(document)
    try:
        import wx
        frame = wx.Frame(parent, title=title, size=(1280, 800))
        view, _reason = try_new_webview(frame)
        if view is not None:
            sizer = wx.BoxSizer(wx.VERTICAL)
            sizer.Add(view, 1, wx.EXPAND)
            frame.SetSizer(sizer)
            frame._local_html_server = server
            frame.Bind(wx.EVT_CLOSE, lambda evt: (server.close(), evt.Skip()))
            frame.Show()
            view.LoadURL(server.url)
            return frame
        frame.Destroy()
    except Exception:
        pass
    webbrowser.open(server.url)
    return server

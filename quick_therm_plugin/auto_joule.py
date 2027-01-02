"""Single-click & forget copper Joule heating discovery and Quick PI integration.

Automatically discovers candidate power rails and source/sink pad pairs from a
saved .kicad_pcb (without requiring pcbnew), solves 2.5D DC conductor I²R losses
via Quick PI on the exact source-SHA256-bound board, validates energy balance
with copper_loss_import.import_losses, and merges multi-rail heat sources into
QuickTherm's multilayer steady and spatial-transient thermal models.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re
from typing import Callable

from .copper_loss_import import import_losses

POWER_NET_PATTERNS = (
    re.compile(r"^[+-]?\d+(?:[._vV]\d+)?[vV]?$"),
    re.compile(r"(?:^|[/_-])(vcc|vdd|vin|vout|vbus|vbat|vsys|vcore|vddio|avdd|dvdd|pwr|power|rail|gnd|pgnd|agnd|dgnd)(?:$|[/_0-9-])", re.I),
    re.compile(r"^[+-]\d+(?:\.\d+)?[vV]"),
)

SOURCE_REF_PREFIXES = ("J", "P", "X", "CN", "TB", "BT", "F", "U", "VR", "REG", "PS")
SINK_REF_PREFIXES = ("U", "Q", "M", "IC", "D", "LED", "L", "R", "J")


def _is_power_net(name: str) -> bool:
    clean = str(name or "").strip()
    if not clean:
        return False
    return any(pat.search(clean) for pat in POWER_NET_PATTERNS)


def _guess_nominal_voltage(net_name: str) -> float:
    low = str(net_name or "").lower()
    if "gnd" in low:
        return 0.0
    m = re.search(r"(\d+)[._v](\d+)", low)
    if m:
        val = float(f"{m.group(1)}.{m.group(2)}")
        if 0.5 <= val <= 60.0:
            return val
    m = re.search(r"(?:^|[+/_\s-])(\d+(?:\.\d+)?)v(?:$|[/_ \t-])", low)
    if m:
        val = float(m.group(1))
        if 0.5 <= val <= 60.0:
            return val
    return 3.3


def _ref_prefix(ref: str) -> str:
    m = re.match(r"^([A-Za-z]+)", str(ref or ""))
    return m.group(1).upper() if m else ""


def discover_power_rails(board_path: str | Path, *, max_rails: int = 12) -> list[dict]:
    """Scan a saved .kicad_pcb read-only and rank power rails with candidate terminals.

    Returns a deterministic list of dicts:
      {
        "net": str,
        "estimated_voltage_V": float,
        "suggested_current_A": float,
        "pad_count": int,
        "segment_count": int,
        "suggested_source": str | None,
        "suggested_sink": str | None,
        "terminals": list[str],
      }
    """
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Saved board not found: {path}")
    text = path.read_text(encoding="utf-8", errors="ignore")

    net_id_to_name: dict[int, str] = {}
    for m in re.finditer(r'\(net\s+(\d+)\s+"([^"]+)"\)', text):
        nid = int(m.group(1))
        if nid > 0 and m.group(2):
            net_id_to_name[nid] = m.group(2)

    seg_counts: dict[str, int] = {}
    for m in re.finditer(r"\(segment[\s\S]{0,240}?\(net\s+(\d+)\)", text):
        name = net_id_to_name.get(int(m.group(1)))
        if name:
            seg_counts[name] = seg_counts.get(name, 0) + 1

    net_pads: dict[str, list[tuple[str, float, float]]] = {}
    for block in text.split("\n  (footprint ")[1:]:
        chunk = block[:6000]
        m_ref = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', chunk) or re.search(
            r'\(fp_text\s+reference\s+"([^"]+)"', chunk
        )
        if not m_ref:
            continue
        ref = m_ref.group(1).strip()
        if not ref or "*" in ref:
            continue
        m_at = re.search(r"\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)", chunk)
        fx, fy = (float(m_at.group(1)), float(m_at.group(2))) if m_at else (0.0, 0.0)
        for pm in re.finditer(r'\(pad\s+"([^"]+)"[\s\S]{0,300}?\(net\s+(\d+)\s+"([^"]*)"\)', chunk):
            pad_num = pm.group(1)
            net_name = pm.group(3) or net_id_to_name.get(int(pm.group(2)), "")
            if not net_name:
                continue
            net_pads.setdefault(net_name, []).append((f"{ref}.{pad_num}", fx, fy))

    candidates: list[dict] = []
    for net_name, pads in net_pads.items():
        if len(pads) < 2 or not _is_power_net(net_name):
            continue
        # Deduplicate terminals preserving order
        seen = set()
        uniq = []
        for term, x, y in pads:
            if term not in seen:
                seen.add(term)
                uniq.append((term, x, y))
        if len(uniq) < 2:
            continue
        # Choose source (prefer connector/regulator) and farthest sink (prefer IC/MOSFET)
        src = min(
            uniq,
            key=lambda row: (
                0 if _ref_prefix(row[0].split(".")[0]) in SOURCE_REF_PREFIXES else 1,
                row[0],
            ),
        )
        remaining = [row for row in uniq if row[0] != src[0]]
        sink = max(
            remaining,
            key=lambda row: (
                1 if _ref_prefix(row[0].split(".")[0]) in SINK_REF_PREFIXES else 0,
                math.hypot(row[1] - src[1], row[2] - src[2]),
            ),
        )
        v_est = _guess_nominal_voltage(net_name)
        candidates.append({
            "net": net_name,
            "estimated_voltage_V": v_est,
            "suggested_current_A": 1.0 if v_est <= 3.3 else 2.0,
            "pad_count": len(uniq),
            "segment_count": seg_counts.get(net_name, 0),
            "suggested_source": src[0],
            "suggested_sink": sink[0],
            "terminals": [row[0] for row in uniq[:40]],
        })

    candidates.sort(key=lambda r: (-r["segment_count"], -r["pad_count"], r["net"]))
    return candidates[:max_rails]


def merge_imported_losses(imported_list: list[dict], source_sha256: str) -> dict:
    """Merge validated Quick PI copper loss imports from one or more power rails."""
    if not imported_list:
        raise ValueError("At least one solved power rail is required for copper Joule heating.")
    merged_sources: list[dict] = []
    merged_pkg_losses: list[dict] = []
    total_input_w = 0.0
    total_pkg_w = 0.0
    total_comp_excluded_w = 0.0
    ref_layers = None
    for idx, item in enumerate(imported_list):
        if item.get("source_sha256") != source_sha256:
            raise ValueError("All merged Joule-heating rails must share the exact same saved PCB SHA-256.")
        if ref_layers is None:
            ref_layers = item.get("layers")
        for src in item.get("sources") or []:
            row = dict(src)
            row["id"] = f"rail{idx}:{row['id']}"
            merged_sources.append(row)
        merged_pkg_losses.extend(item.get("package_joule_losses") or [])
        total_input_w += float(item.get("input_w", 0.0))
        total_pkg_w += float(item.get("package_joule_input_w", 0.0))
        total_comp_excluded_w += float(item.get("component_power_excluded_w", 0.0))
    if len(merged_sources) > 50000:
        raise ValueError("Merged multi-rail Joule losses exceed 50,000 sources; increase Quick PI mesh edge_mm.")
    return {
        "sources": merged_sources,
        "source_sha256": source_sha256,
        "input_w": math.fsum(float(s["power_w"]) for s in merged_sources),
        "package_joule_losses": merged_pkg_losses,
        "package_joule_input_w": total_pkg_w,
        "component_power_excluded_w": total_comp_excluded_w,
        "layers": ref_layers or [],
        "rail_count": len(imported_list),
        "meaning": (
            f"Auto-coupled Quick PI 2.5D DC copper I²R Joule heating across {len(imported_list)} "
            "power rail(s); fixed-operating-point conductor losses bound to saved PCB SHA-256."
        ),
    }


def solve_and_merge_rails(
    board_path: str | Path,
    source_sha256: str,
    rails: list[dict],
    *,
    solver: Callable[[dict], dict] | None = None,
) -> dict:
    """Solve each requested power rail via Quick PI and return merged QuickTherm copper losses."""
    if not rails:
        raise ValueError("Specify at least one power rail (net, source_terminal, sink_terminal, sink_current).")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Saved board not found: {path}")
    actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_sha != source_sha256:
        raise ValueError("Saved PCB SHA-256 changed before Auto Joule Heating solve.")
    if solver is None:
        from quick_pi_plugin.service import execute as pi_execute
        solver = pi_execute

    imported: list[dict] = []
    rail_summaries: list[dict] = []
    for rail in rails:
        net = str(rail.get("net") or "").strip()
        src = str(rail.get("source_terminal") or "").strip()
        sink = str(rail.get("sink_terminal") or "").strip()
        current = float(rail.get("sink_current", 1.0))
        voltage = float(rail.get("source_voltage", _guess_nominal_voltage(net) or 3.3))
        if not net or not src or not sink:
            raise ValueError("Each auto_joule_rails entry requires net, source_terminal, and sink_terminal.")
        if not math.isfinite(current) or current <= 0:
            raise ValueError(f"Rail {net}: sink_current must be finite and positive.")
        req = {
            "action": "solve",
            "board_path": str(path),
            "source_sha256": source_sha256,
            "net": net,
            "source_terminal": src,
            "sink_terminal": sink,
            "source_voltage": voltage,
            "sink_current": current,
        }
        if rail.get("edge_mm") is not None:
            req["edge_mm"] = float(rail["edge_mm"])
        bundle = solver(req)
        loss_data = import_losses(bundle, source_sha256)
        imported.append(loss_data)
        res = bundle.get("result") or {}
        rail_summaries.append({
            "net": net,
            "source_terminal": src,
            "sink_terminal": sink,
            "sink_current_A": current,
            "voltage_drop_V": res.get("voltage_drop_V"),
            "conductor_power_W": loss_data["input_w"],
            "max_current_density_A_mm2": res.get("max_current_density_A_mm2"),
        })

    merged = merge_imported_losses(imported, source_sha256)
    merged["rail_summaries"] = rail_summaries
    return merged

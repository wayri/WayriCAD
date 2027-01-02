"""Zero-dependency stdio MCP server for the WayriCAD Antigravity plugin.

Exposes all WayriCAD Quick Suite solvers (QuickTherm steady & transient RC,
Quick PI DC & coupled electrothermal, Quick SI, Quick RLGC, Quick Magnetics,
Heater Designer), Manufacturing Readiness, Constraint Studio detection, BOM
Studio review, Portable Web Export, allowlisted CLI runners, read-only board
inspection, and the offline WayriCAD 3D HUD MCP App (ui://wayricad/inspector.html).
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import uuid

# Ensure repository root is importable when launched directly from integrations/antigravity/
_HERE = Path(__file__).resolve()
for _cand in (_HERE.parents[3], _HERE.parents[2], _HERE.parents[1]):
    if (_cand / "wayricad_runtime").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

APP_URI = "ui://wayricad/inspector.html"
MAX_RESULT_BYTES = 900_000  # stay safely below Antigravity's 1 MiB CallToolResult cap
SERVER_INFO = {"name": "wayricad_mcp", "version": "5.7.0"}

# In-memory cache of full solver payloads keyed by result_id for 3D HUD rendering
_RESULTS_CACHE: dict[str, dict] = {}
_LAST_RESULT_ID: str | None = None

THERM_PRESETS = {
    "natural_air": {"environment": "air", "ambient_c": 25.0, "board_airflow_m_s": 0.0, "sink_airflow_m_s": 0.0},
    "forced_air": {"environment": "forced_air", "ambient_c": 25.0, "board_airflow_m_s": 2.0, "sink_airflow_m_s": 2.0},
    "sealed": {"environment": "sealed", "ambient_c": 35.0, "board_airflow_m_s": 0.0, "sink_airflow_m_s": 0.0},
    "vacuum": {"environment": "vacuum", "ambient_c": 25.0, "board_airflow_m_s": 0.0, "sink_airflow_m_s": 0.0},
    "potting": {"environment": "potting", "ambient_c": 25.0, "potting_k_w_mk": 0.8, "potting_depth_mm": 5.0},
}

THERM_TRANSIENT_PRESETS = {
    "step_100s": {"kind": "step", "duration_s": 100.0, "timestep_s": 2.0, "ambient_c": 25.0},
    "pulse_10s": {"kind": "pulse", "duration_s": 25.0, "timestep_s": 0.5, "pulse_start_s": 1.0, "pulse_duration_s": 5.0, "peak_multiplier": 3.0, "base_multiplier": 0.2, "ambient_c": 25.0},
    "pwm_50pct": {"kind": "pwm", "duration_s": 60.0, "timestep_s": 0.5, "period_s": 10.0, "duty_cycle": 0.5, "peak_multiplier": 2.0, "base_multiplier": 0.1, "ambient_c": 25.0},
    "mission_boot_burst_sleep": {"kind": "mission", "duration_s": 120.0, "timestep_s": 1.0, "ambient_c": 25.0},
    "ramp_soak": {"kind": "ramp_soak", "duration_s": 120.0, "timestep_s": 2.0, "ramp_up_s": 20.0, "soak_s": 60.0, "ramp_down_s": 20.0, "peak_multiplier": 1.5, "ambient_c": 25.0},
}

PI_PRESETS = {
    "logic_3v3": {"source_voltage": 3.3, "sink_current": 1.0},
    "bus_5v": {"source_voltage": 5.0, "sink_current": 2.0},
    "core_1v2": {"source_voltage": 1.2, "sink_current": 5.0},
    "power_12v": {"source_voltage": 12.0, "sink_current": 3.0},
}

ET_PRESETS = {
    "fr4_natural_air": {"dielectric_k_w_mk": 0.3, "board_h_w_m2k": 10.0, "board_emissivity": 0.85, "ambient_c": 25.0},
    "fr4_forced_air": {"dielectric_k_w_mk": 0.3, "board_h_w_m2k": 35.0, "board_emissivity": 0.85, "ambient_c": 25.0},
    "vacuum": {"dielectric_k_w_mk": 0.3, "board_h_w_m2k": 0.0, "board_emissivity": 0.85, "ambient_c": 25.0},
}

SI_PRESETS = {
    "cmos_3v3": {"rise_time_ns": 1.0, "target_z0_ohm": 50.0},
    "spi_qspi": {"rise_time_ns": 0.5, "target_z0_ohm": 50.0},
    "usb2_hs": {"rise_time_ns": 0.4, "target_z0_ohm": 90.0},
    "pcie_gen3": {"rise_time_ns": 0.08, "target_z0_ohm": 85.0},
    "ddr4": {"rise_time_ns": 0.12, "target_z0_ohm": 50.0},
}

RLC_PRESETS = {
    "se_50": {"target_z0_ohm": 50.0, "frequency_mhz": 100.0},
    "diff_90_usb": {"target_z0_ohm": 90.0, "frequency_mhz": 240.0},
    "diff_100_eth": {"target_z0_ohm": 100.0, "frequency_mhz": 125.0},
    "diff_85_pcie": {"target_z0_ohm": 85.0, "frequency_mhz": 4000.0},
}

MAG_PRESETS = {
    "power_inductor_10uh": {
        "shape": "Rectangular spiral", "outer_width_mm": 22.0, "outer_height_mm": 22.0,
        "turns": 10, "trace_width_mm": 0.55, "spacing_mm": 0.25, "copper_um": 70.0,
        "layers": 2, "frequency_khz": 250.0, "current_a": 1.5,
    },
    "planar_transformer_1to1": {
        "shape": "Rectangular spiral", "outer_width_mm": 26.0, "outer_height_mm": 26.0,
        "turns": 8, "secondary_turns": 8, "trace_width_mm": 0.5, "spacing_mm": 0.25,
        "copper_um": 35.0, "layers": 2, "secondary_layers": 2, "frequency_khz": 200.0, "current_a": 1.0,
    },
    "nfc_13_56mhz": {
        "shape": "Rectangular spiral", "outer_width_mm": 40.0, "outer_height_mm": 30.0,
        "turns": 4, "trace_width_mm": 0.6, "spacing_mm": 0.4, "copper_um": 35.0,
        "layers": 1, "frequency_khz": 13560.0, "current_a": 0.25,
    },
    "voice_coil": {
        "shape": "Circular spiral", "outer_width_mm": 20.0, "outer_height_mm": 20.0,
        "turns": 12, "trace_width_mm": 0.25, "spacing_mm": 0.15, "copper_um": 35.0,
        "layers": 2, "frequency_khz": 1.0, "current_a": 0.5,
    },
}

HEATER_PRESETS = {
    "serpentine_12v": {"width_mm": 80.0, "height_mm": 50.0, "trace_width_mm": 0.5, "spacing_mm": 0.5, "copper_um": 35.0, "voltage_v": 12.0, "layers": 1, "pattern": "Serpentine"},
    "compact_5v": {"width_mm": 40.0, "height_mm": 30.0, "trace_width_mm": 0.35, "spacing_mm": 0.35, "copper_um": 35.0, "voltage_v": 5.0, "layers": 1, "pattern": "Serpentine"},
    "high_power_24v": {"width_mm": 100.0, "height_mm": 60.0, "trace_width_mm": 0.6, "spacing_mm": 0.5, "copper_um": 70.0, "voltage_v": 24.0, "layers": 2, "pattern": "Serpentine"},
}

ALLOWED_CLI_MODULES = {
    "extract_pins": "extract_pins_plugin.cli",
    "jobs": "wayricad_runtime.jobs",
    "copper": "copper_balancer_plugin.cli",
    "mechanical": "mechanical_check_plugin.cli",
    "library": "embed_3d_plugin.__main__",
    "engineering": "engineering_workbench_plugin.cli",
    "graph": "graph_studio_plugin.cli",
}


def _has_mod(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _store_result(tool: str, payload: dict, board_path: str | None = None, badges: dict | None = None) -> str:
    global _LAST_RESULT_ID
    rid = f"{tool}-{uuid.uuid4().hex[:8]}"
    _RESULTS_CACHE[rid] = {
        "tool": tool,
        "payload": payload,
        "board_path": board_path,
        "badges": badges or {},
    }
    if len(_RESULTS_CACHE) > 32:
        oldest = next(iter(_RESULTS_CACHE))
        if oldest != rid:
            _RESULTS_CACHE.pop(oldest, None)
    _LAST_RESULT_ID = rid
    return rid


def _bounded_json(obj: dict) -> dict:
    encoded = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) <= MAX_RESULT_BYTES:
        return obj
    trimmed = dict(obj)
    trimmed["truncated"] = True
    trimmed["note"] = "Large raw arrays omitted to stay under 1 MiB MCP CallToolResult cap; use result_id with wayricad_open_3d_hud."
    for key in ("mesh", "thermal_network", "segments", "sections", "fields", "components"):
        if key in trimmed and isinstance(trimmed[key], (dict, list)):
            trimmed[key] = f"<{len(trimmed[key])} items omitted; cached under result_id>"
    return trimmed


def _tool_capabilities(_args: dict) -> dict:
    plugins = [
        "quick_therm_plugin", "quick_pi_plugin", "signal_integrity_advisor_plugin",
        "trace_impedance_plugin", "planar_magnetics_plugin", "heater_designer_plugin",
        "bom_studio_plugin", "protocol_constraint_composer_plugin", "manufacturing_readiness_plugin",
        "copper_balancer_plugin", "mechanical_check_plugin", "embed_3d_plugin",
        "extract_pins_plugin", "harness_workbench_plugin", "fanout_generator_plugin",
        "via_stitching_plugin", "bulk_label_editor_plugin", "portable_web_export_plugin",
        "engineering_workbench_plugin", "graph_studio_plugin",
    ]
    return {
        "server": SERVER_INFO,
        "python": sys.version.split()[0],
        "runtime": {
            "wayricad_runtime": _has_mod("wayricad_runtime"),
            "numpy": _has_mod("numpy"),
            "scipy": _has_mod("scipy"),
            "matplotlib": _has_mod("matplotlib"),
            "networkx": _has_mod("networkx"),
            "kicad_python": _has_mod("kipy"),
            "pcbnew": _has_mod("pcbnew"),
        },
        "plugins": {p: _has_mod(p) for p in plugins},
        "allowlisted_clis": sorted(ALLOWED_CLI_MODULES.keys()),
        "mcp_app_uri": APP_URI,
    }


def _tool_list_presets(_args: dict) -> dict:
    return {
        "quick_therm": THERM_PRESETS,
        "quick_therm_transient": THERM_TRANSIENT_PRESETS,
        "quick_pi": PI_PRESETS,
        "quick_pi_electrothermal": ET_PRESETS,
        "quick_si": SI_PRESETS,
        "quick_rlc": RLC_PRESETS,
        "quick_magnetics": MAG_PRESETS,
        "heater_designer": HEATER_PRESETS,
    }


def _tool_inspect_board(args: dict) -> dict:
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    sha = _sha256_file(path)
    from wayricad_runtime.webview_3d import _parse_pcb_geometry_light
    geom = _parse_pcb_geometry_light(path)
    text = path.read_text(encoding="utf-8", errors="ignore")
    nets = sorted({m.group(1) for m in re.finditer(r'\(net\s+\d+\s+"([^"]+)"\)', text) if m.group(1)})
    layers = sorted({m.group(1) for m in re.finditer(r'\(\d+\s+"([^"]+)"\s+(?:signal|power|mixed)', text)})
    return {
        "board_path": str(path),
        "source_sha256": sha,
        "thickness_mm": geom["thickness_mm"],
        "outline_vertices": len(geom["outline"]),
        "track_count_sampled": len(geom["tracks"]),
        "component_count": len(geom["parts"]),
        "components_sample": [p["ref"] for p in geom["parts"][:50]],
        "copper_layers": layers,
        "net_count": len(nets),
        "nets_sample": nets[:60],
        "read_only": True,
    }


def _tool_discover_power_rails(args: dict) -> dict:
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    sha = _sha256_file(path)
    from quick_therm_plugin.auto_joule import discover_power_rails
    rails = discover_power_rails(path, max_rails=int(args.get("max_rails", 12)))
    return {
        "board_path": str(path),
        "source_sha256": sha,
        "rail_count": len(rails),
        "rails": rails,
        "read_only": True,
    }


def _tool_quick_therm(args: dict) -> dict:
    preset_name = str(args.get("preset") or "natural_air")
    preset = dict(THERM_PRESETS.get(preset_name, THERM_PRESETS["natural_air"]))
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required for QuickTherm board analysis.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    from quick_therm_plugin.service import execute
    req = {
        "action": "quick_therm",
        "board_path": str(path),
        "expected_source_sha256": before,
        "environment": args.get("environment", preset["environment"]),
        "ambient_c": float(args.get("ambient_c", preset["ambient_c"])),
        "input_mode": "manual",
        "manual_values": args.get("manual_values") or {
            ref: {"power_w": float(pw)} for ref, pw in (args.get("power_map") or {}).items()
        },
        "thermal_network_settings": {
            "board_airflow_m_s": float(args.get("board_airflow_m_s", preset.get("board_airflow_m_s", 0.0))),
            "sink_airflow_m_s": float(args.get("sink_airflow_m_s", preset.get("sink_airflow_m_s", 0.0))),
        },
    }
    if args.get("auto_joule_rails"):
        req["auto_joule_rails"] = list(args["auto_joule_rails"])
    if args.get("transient_profile"):
        req["transient_profile"] = dict(args["transient_profile"])
    bundle = execute(req)
    if _sha256_file(path) != before:
        raise RuntimeError("Board changed during QuickTherm read-only solve.")
    rid = _store_result("quick_therm", bundle, str(path), {"Preset": preset_name, "Environment": req["environment"]})
    qt = bundle.get("quick_therm") or {}
    tn = bundle.get("thermal_network") or {}
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "preset": preset_name,
        "environment": req["environment"],
        "ambient_c": req["ambient_c"],
        "coverage": qt.get("coverage"),
        "heat_balance": tn.get("heat_balance"),
        "auto_joule": bundle.get("auto_joule"),
        "components": qt.get("components", [])[:25],
        "model_status": "2.5D/multilayer thermal network with optional auto-coupled 2.5D Joule heating (no CFD signoff)",
    })


def _tool_quick_therm_transient(args: dict) -> dict:
    from quick_therm_plugin.transient_profiles import PROFILE_PRESETS, solve_rc_profile
    preset_name = str(args.get("preset") or "mission_boot_burst_sleep")
    profile = dict(PROFILE_PRESETS.get(preset_name, PROFILE_PRESETS["step_100s"]))
    if isinstance(args.get("profile"), dict):
        profile.update(args["profile"])
    if args.get("duration_s") is not None:
        profile["duration_s"] = float(args["duration_s"])
    if args.get("timestep_s") is not None:
        profile["timestep_s"] = float(args["timestep_s"])
    ambient_c = float(args.get("ambient_c", 25.0))
    raw_comps = args.get("components") or [
        {"reference": "U1", "step_power_W": 2.0, "r_th_k_per_w": 18.0, "c_th_j_per_k": 1.6, "max_temperature_c": 105.0}
    ]
    payload = solve_rc_profile(raw_comps, profile, ambient_c=ambient_c, max_frames=int(args.get("max_frames", 45)))
    tr = payload["transient"]
    board_path = args.get("board_path")
    rid = _store_result("quick_therm_transient", payload, board_path, {"Preset": preset_name, "Profile": tr["profile"]["kind"], "Ambient (C)": str(ambient_c)})
    return _bounded_json({
        "result_id": rid,
        "preset": preset_name,
        "profile_kind": tr["profile"]["kind"],
        "average_multiplier": tr["profile"]["average_multiplier"],
        "ambient_c": ambient_c,
        "duration_s": tr["duration_s"],
        "frames": len(tr["times_s"]),
        "peak_temperature_c": tr["peak_temperature_c"],
        "components": [
            {
                "reference": c["reference"],
                "tau_s": c["time_constant_s"],
                "peak_c": c["peak_temperature_c"],
                "time_to_peak_s": c["time_to_peak_s"],
                "final_c": c["final_temperature_c"],
                "margin_k": c["margin_k"],
                "exceeded_duration_s": c["exceeded_duration_s"],
                "input_J": c["energy_balance"]["input_J"],
            }
            for c in tr["components"]
        ],
        "model_status": "Exact knot-integrated multi-component RC transient mission profile (spatial plume in 3D HUD is illustrative)",
    })


def _tool_quick_pi(args: dict) -> dict:
    preset_name = str(args.get("preset") or "logic_3v3")
    preset = dict(PI_PRESETS.get(preset_name, PI_PRESETS["logic_3v3"]))
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required for Quick PI analysis.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    from quick_pi_plugin.service import execute
    req = {
        "action": "solve",
        "board_path": str(path),
        "source_sha256": before,
        "net": str(args["net"]),
        "source_terminal": str(args["source_terminal"]),
        "sink_terminal": str(args["sink_terminal"]),
        "source_voltage": float(args.get("source_voltage", preset["source_voltage"])),
        "sink_current": float(args.get("sink_current", preset["sink_current"])),
    }
    bundle = execute(req)
    if _sha256_file(path) != before:
        raise RuntimeError("Board changed during Quick PI read-only solve.")
    rid = _store_result("quick_pi", bundle, str(path), {"Net": req["net"], "Preset": preset_name})
    res = bundle.get("result") or {}
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "preset": preset_name,
        "net": req["net"],
        "voltage_drop_V": res.get("voltage_drop_V"),
        "max_current_density_A_mm2": res.get("max_current_density_A_mm2"),
        "total_power_W": res.get("total_power_W"),
        "feasibility": res.get("feasibility"),
        "model_status": "2.5D DC IR-drop conduction model",
    })


def _tool_quick_pi_electrothermal(args: dict) -> dict:
    preset_name = str(args.get("preset") or "fr4_natural_air")
    preset = dict(ET_PRESETS.get(preset_name, ET_PRESETS["fr4_natural_air"]))
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required for Quick PI electrothermal analysis.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    from quick_pi_plugin.service import execute
    study = {
        "electrical": {
            "net": str(args["net"]),
            "source_terminal": str(args["source_terminal"]),
            "sink_terminal": str(args["sink_terminal"]),
            "source_voltage": float(args.get("source_voltage", 3.3)),
            "sink_current": float(args.get("sink_current", 1.0)),
        },
        "thermal_settings": {
            "ambient_c": float(args.get("ambient_c", preset["ambient_c"])),
            "dielectric_k_w_mk": float(args.get("dielectric_k_w_mk", preset["dielectric_k_w_mk"])),
            "copper_k_w_mk": 385.0,
            "via_plating_mm": 0.025,
            "grid_cells_long_axis": int(args.get("grid_cells_long_axis", 32)),
            "board_h_w_m2k": float(args.get("board_h_w_m2k", preset["board_h_w_m2k"])),
            "board_emissivity": float(args.get("board_emissivity", preset["board_emissivity"])),
        },
        "coupling": {"material_temperature_range_c": [-40.0, 150.0], "temperature_cap_c": 105.0},
    }
    bundle = execute({"action": "electrothermal", "mode": "steady", "study": study, "board_path": str(path), "source_sha256": before})
    if _sha256_file(path) != before:
        raise RuntimeError("Board changed during electrothermal read-only solve.")
    rid = _store_result("quick_pi_electrothermal", bundle, str(path), {"Net": args["net"], "Preset": preset_name})
    et = bundle.get("electrothermal") or {}
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "preset": preset_name,
        "status": et.get("status"),
        "converged": et.get("converged"),
        "cold_voltage_drop_V": (et.get("cold") or {}).get("voltage_drop_V"),
        "hot_voltage_drop_V": (et.get("hot") or {}).get("voltage_drop_V"),
        "model_status": "Coupled 2.5D DC-thermal iteration (not full 3D AC PDN)",
    })


def _tool_quick_si(args: dict) -> dict:
    preset_name = str(args.get("preset") or "cmos_3v3")
    preset = dict(SI_PRESETS.get(preset_name, SI_PRESETS["cmos_3v3"]))
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required for Quick SI screening.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    from signal_integrity_advisor_plugin.cli import execute
    req = {
        "board_path": str(path),
        "source_sha256": before,
        "net": str(args["net"]),
        "rise_time_ns": float(args.get("rise_time_ns", preset["rise_time_ns"])),
        "target_z0_ohm": float(args.get("target_z0_ohm", preset["target_z0_ohm"])),
    }
    report = execute(req)
    rid = _store_result("quick_si", report, str(path), {"Net": req["net"], "Preset": preset_name})
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "preset": preset_name,
        "net": req["net"],
        "status": report.get("status"),
        "summary": report.get("summary"),
        "findings_count": len(report.get("findings") or []),
        "model_status": "Saved copper route screening (not full-wave 3D EM signoff)",
    })


def _tool_quick_rlc(args: dict) -> dict:
    preset_name = str(args.get("preset") or "se_50")
    preset = dict(RLC_PRESETS.get(preset_name, RLC_PRESETS["se_50"]))
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required for Quick RLGC analysis.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    from trace_impedance_plugin.cli import analyze
    req = {
        "board_path": str(path),
        "source_sha256": before,
        "net": str(args["net"]),
        "frequency_mhz": float(args.get("frequency_mhz", preset["frequency_mhz"])),
    }
    report = analyze(req)
    rid = _store_result("quick_rlc", {"trace_rlc": report}, str(path), {"Net": req["net"], "Preset": preset_name})
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "preset": preset_name,
        "net": req["net"],
        "z0_ohm": report.get("z0_ohm"),
        "r_dc_ohm": report.get("r_dc_ohm"),
        "r_ac_ohm": report.get("r_ac_ohm"),
        "l_nh": report.get("l_nh"),
        "c_pf": report.get("c_pf"),
        "delay_ps": report.get("delay_ps"),
        "model_status": "Analytical/EMerge quasi-static line model",
    })


def _tool_quick_magnetics(args: dict) -> dict:
    preset_name = str(args.get("preset") or "power_inductor_10uh")
    params = dict(MAG_PRESETS.get(preset_name, MAG_PRESETS["power_inductor_10uh"]))
    for key in (
        "shape", "outer_width_mm", "outer_height_mm", "turns", "trace_width_mm",
        "spacing_mm", "copper_um", "layers", "layer_connection", "frequency_khz",
        "current_a", "voltage_v", "secondary_turns", "secondary_layers", "coupling",
    ):
        if key in args and args[key] is not None:
            params[key] = args[key]
    from planar_magnetics_plugin.analysis import CoilSpec, MagneticsEngine
    spec = CoilSpec(**params)
    res = MagneticsEngine.analyze(spec)
    res_dict = asdict(res)
    rid = _store_result("quick_magnetics", {"magnetic_result": res_dict}, None, {"Preset": preset_name})
    return _bounded_json({
        "result_id": rid,
        "preset": preset_name,
        "inductance_uh": res_dict.get("inductance_uh"),
        "resistance_dc_ohm": res_dict.get("resistance_dc_ohm"),
        "resistance_ac_ohm": res_dict.get("resistance_ac_ohm"),
        "q_factor": res_dict.get("q_factor"),
        "self_resonance_mhz": res_dict.get("self_resonance_mhz"),
        "peak_flux_density_mt": res_dict.get("peak_flux_density_mt"),
        "segment_count": len(res_dict.get("segments") or []),
        "model_status": "Planar magnetics analytical winding estimator",
    })


def _tool_heater_designer(args: dict) -> dict:
    preset_name = str(args.get("preset") or "serpentine_12v")
    params = dict(HEATER_PRESETS.get(preset_name, HEATER_PRESETS["serpentine_12v"]))
    for key in ("width_mm", "height_mm", "trace_width_mm", "spacing_mm", "copper_um", "voltage_v", "layers", "pattern"):
        if key in args and args[key] is not None:
            params[key] = args[key]
    from heater_designer_plugin.analysis import HeaterEngine, HeaterSpec, ThermalSpec
    spec = HeaterSpec(**params)
    heater = HeaterEngine.generate(spec)
    t_spec = ThermalSpec(ambient_c=float(args.get("ambient_c", 25.0)))
    thermal = HeaterEngine.simulate(heater, t_spec)
    h_dict = asdict(heater)
    t_dict = asdict(thermal)
    temps_2d = t_dict.get("temperatures_c") or []
    ny = len(temps_2d)
    nx = len(temps_2d[0]) if ny else 0
    board_field = None
    if nx >= 2 and ny >= 2:
        xs = [spec.width_mm * (i + 0.5) / nx for i in range(nx)]
        ys = [spec.height_mm * (j + 0.5) / ny for j in range(ny)]
        board_field = {"x_centers_mm": xs, "y_centers_mm": ys, "values_c": temps_2d}
    rid = _store_result(
        "heater_designer",
        {
            "quick_therm": {"environment": "air", "ambient_c": t_spec.ambient_c},
            "thermal_network": {
                "environment": "air",
                "ambient_c": t_spec.ambient_c,
                "model": f"PCB Heater {spec.pattern} Â· {h_dict.get('power_w', 0):.2f} W",
                "board_field": board_field,
            },
        },
        None,
        {"Preset": preset_name, "Voltage (V)": str(params["voltage_v"])},
    )
    return _bounded_json({
        "result_id": rid,
        "preset": preset_name,
        "resistance_cold_ohm": h_dict.get("resistance_ohm"),
        "power_w": h_dict.get("power_w"),
        "current_a": h_dict.get("current_a"),
        "watts_per_cm2": h_dict.get("watts_per_cm2"),
        "minimum_c": t_dict.get("minimum_c"),
        "average_c": t_dict.get("average_c"),
        "steady_temp_c": t_dict.get("maximum_c"),
        "uniformity_c": t_dict.get("uniformity_c"),
        "segment_count": len(h_dict.get("segments") or []),
        "model_status": "Analytical PCB/foil resistive heater 2D steady thermal estimator",
    })


def _tool_manufacturing_readiness(args: dict) -> dict:
    board_path = args.get("board_path")
    if not board_path:
        raise ValueError("board_path is required.")
    path = Path(board_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Board file not found: {path}")
    before = _sha256_file(path)
    proj_path = Path(args["project_path"]).resolve() if args.get("project_path") else path.with_suffix(".kicad_pro")
    proj_bytes = proj_path.read_bytes() if proj_path.is_file() else b"{}"
    from manufacturing_readiness_plugin.analysis import FabricatorProfile, audit_metrics, saved_metrics
    metrics = saved_metrics(path.read_bytes(), proj_bytes)
    profile = FabricatorProfile()
    checks = audit_metrics(metrics, profile)
    return _bounded_json({
        "board_path": str(path),
        "source_sha256": before,
        "metrics": asdict(metrics),
        "checks": [asdict(c) for c in checks],
        "model_status": "Saved-file DFM screening (does not replace native KiCad DRC or fab CAM review)",
    })


def _tool_constraint_detect(args: dict) -> dict:
    nets = list(args.get("nets") or [])
    board_path = args.get("board_path")
    sha = None
    if board_path and not nets:
        info = _tool_inspect_board({"board_path": board_path})
        nets = info["nets_sample"]
        sha = info["source_sha256"]
    from protocol_constraint_composer_plugin.analysis import detect_protocols, generate_rules
    assignments = detect_protocols(nets)
    rules_text = generate_rules(assignments) if assignments else ""
    return _bounded_json({
        "source_sha256": sha,
        "net_count_scanned": len(nets),
        "assignments": [asdict(a) for a in assignments[:60]],
        "rules_preview_lines": len(rules_text.splitlines()),
        "rules_preview": rules_text[:4000],
        "model_status": "Read-only protocol detection & rule preview (no .kicad_dru modified)",
    })


def _tool_bom_review(args: dict) -> dict:
    project_dir = args.get("project_dir")
    if not project_dir:
        raise ValueError("project_dir is required.")
    root = Path(project_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Project directory not found: {root}")
    sch_files = sorted(str(p.name) for p in root.glob("*.kicad_sch"))
    pcb_files = sorted(str(p.name) for p in root.glob("*.kicad_pcb"))
    return {
        "project_dir": str(root),
        "schematics": sch_files,
        "boards": pcb_files,
        "bom_studio_available": _has_mod("bom_studio_plugin"),
        "note": "Use BOM Studio CLI or KiCad plugin UI for full supplier-reviewed staging and export.",
    }


def _tool_portable_web_export(args: dict) -> dict:
    board_path = args.get("board_path")
    output_html = args.get("output_html")
    if not board_path or not output_html:
        raise ValueError("board_path and output_html are required.")
    src = Path(board_path).resolve()
    dst = Path(output_html).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Board file not found: {src}")
    before = _sha256_file(src)
    from portable_web_export_plugin.exporter import export_html
    result = export_html(src, dst)
    if _sha256_file(src) != before:
        raise RuntimeError("Source board changed during Portable Web Export.")
    return {
        "board_path": str(src),
        "source_sha256": before,
        "output_html": str(dst),
        "size_bytes": dst.stat().st_size if dst.is_file() else 0,
        "summary": str(result) if not isinstance(result, dict) else result,
    }


def _tool_cli_runner(args: dict) -> dict:
    tool_key = str(args.get("tool") or "")
    module = ALLOWED_CLI_MODULES.get(tool_key)
    if not module:
        raise ValueError(f"Unsupported CLI tool {tool_key!r}. Allowed: {sorted(ALLOWED_CLI_MODULES.keys())}")
    cli_args = [str(a) for a in (args.get("args") or ["--help"])]
    proc = subprocess.run(
        [sys.executable, "-m", module, *cli_args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {
        "tool": tool_key,
        "module": module,
        "returncode": proc.returncode,
        "stdout": proc.stdout[:12000],
        "stderr": proc.stderr[:4000],
    }


def _tool_list_cached_results(_args: dict) -> dict:
    return {
        "last_result_id": _LAST_RESULT_ID,
        "results": [
            {"result_id": rid, "tool": entry["tool"], "board_path": entry["board_path"], "badges": entry["badges"]}
            for rid, entry in _RESULTS_CACHE.items()
        ],
    }


def _tool_open_3d_hud(args: dict) -> dict:
    from wayricad_runtime.webview_3d import extract_scene_data
    rid = args.get("result_id") or _LAST_RESULT_ID
    cached = _RESULTS_CACHE.get(rid) if rid else None
    board_path = args.get("board_path") or (cached["board_path"] if cached else None)
    payload = args.get("result_payload") or (cached["payload"] if cached else {})
    badges = args.get("profile_badges") or (cached["badges"] if cached else {})
    title = str(args.get("title") or (f"WayriCAD â€” {cached['tool']}" if cached else "WayriCAD 3D HUD"))
    scene = extract_scene_data(
        board_path=board_path,
        result_payload=payload,
        title=title,
        profile_badges=badges,
    )
    if len(scene.get("tracks") or []) > 400:
        scene["tracks"] = scene["tracks"][:400]
    return {
        "result_id": rid,
        "tool": scene["tool"],
        "subtitle": scene["subtitle"],
        "fields_count": len(scene.get("fields") or []),
        "frames_count": len(scene.get("frames") or []),
        "scene": scene,
    }


TOOLS = [
    {
        "name": "wayricad_capabilities",
        "title": "Probe WayriCAD Capabilities",
        "description": "Check installed WayriCAD plugins (all 20), Python scientific stack, allowlisted CLIs, and MCP App status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "wayricad_list_presets",
        "title": "List Quick Suite Presets",
        "description": "Return all built-in tune-and-run presets across QuickTherm, Quick PI, Quick SI, Quick RLGC, Quick Magnetics, and Heater Designer.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "wayricad_inspect_board",
        "title": "Inspect Saved KiCad Board",
        "description": "Read-only inspection of a saved .kicad_pcb file (SHA-256, thickness, outline, copper layers, components, nets).",
        "inputSchema": {
            "type": "object",
            "properties": {"board_path": {"type": "string", "description": "Absolute path to a saved .kicad_pcb file."}},
            "required": ["board_path"],
        },
    },
    {
        "name": "wayricad_discover_power_rails",
        "title": "Discover Power Rails for Auto Joule Heating",
        "description": "Scan a saved .kicad_pcb (read-only) to auto-discover power rails and suggested source/sink pads for 1-click copper Joule heating.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "max_rails": {"type": "integer", "default": 12},
            },
            "required": ["board_path"],
        },
    },
    {
        "name": "wayricad_quick_therm",
        "title": "Run QuickTherm Thermal Analysis",
        "description": "Run a preset-driven QuickTherm steady or spatial-transient study with optional 1-click Auto Joule Heating rails (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(THERM_PRESETS.keys())},
                "power_map": {"type": "object", "additionalProperties": {"type": "number"}},
                "auto_joule_rails": {"type": "array", "items": {"type": "object"}},
                "transient_profile": {"type": "object"},
                "ambient_c": {"type": "number"},
                "board_airflow_m_s": {"type": "number"},
                "sink_airflow_m_s": {"type": "number"},
            },
            "required": ["board_path"],
        },
    },
    {
        "name": "wayricad_quick_therm_transient",
        "title": "Run QuickTherm Transient Profile Study",
        "description": "Solve a Step, Surge Pulse, PWM Duty-Cycle, Ramp-Soak, or Multi-Phase Mission Profile transient thermal study with T_Jmax margin analysis and 3D HUD playback.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": sorted(THERM_TRANSIENT_PRESETS.keys())},
                "profile": {"type": "object"},
                "board_path": {"type": "string"},
                "duration_s": {"type": "number"},
                "timestep_s": {"type": "number"},
                "ambient_c": {"type": "number"},
                "components": {"type": "array", "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "wayricad_quick_pi",
        "title": "Run Quick PI IR-Drop Analysis",
        "description": "Run a 2.5D DC Power Integrity IR-drop and copper-loss analysis on a saved KiCad PCB net.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(PI_PRESETS.keys())},
                "net": {"type": "string"},
                "source_terminal": {"type": "string"},
                "sink_terminal": {"type": "string"},
                "source_voltage": {"type": "number"},
                "sink_current": {"type": "number"},
            },
            "required": ["board_path", "net", "source_terminal", "sink_terminal"],
        },
    },
    {
        "name": "wayricad_quick_pi_electrothermal",
        "title": "Run Quick PI Electrothermal Study",
        "description": "Run a coupled 2.5D steady-state DC electrothermal study on a saved KiCad PCB net.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(ET_PRESETS.keys())},
                "net": {"type": "string"},
                "source_terminal": {"type": "string"},
                "sink_terminal": {"type": "string"},
                "source_voltage": {"type": "number"},
                "sink_current": {"type": "number"},
                "ambient_c": {"type": "number"},
            },
            "required": ["board_path", "net", "source_terminal", "sink_terminal"],
        },
    },
    {
        "name": "wayricad_quick_si",
        "title": "Run Quick SI Signal Screening",
        "description": "Screen a saved KiCad PCB signal net for impedance, return-path discontinuities, and rise-time margins.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(SI_PRESETS.keys())},
                "net": {"type": "string"},
                "rise_time_ns": {"type": "number"},
                "target_z0_ohm": {"type": "number"},
            },
            "required": ["board_path", "net"],
        },
    },
    {
        "name": "wayricad_quick_rlc",
        "title": "Run Quick RLGC Trace Impedance",
        "description": "Compute section-by-section RLGC, characteristic impedance Z0, and propagation delay for a KiCad net.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(RLC_PRESETS.keys())},
                "net": {"type": "string"},
                "frequency_mhz": {"type": "number"},
            },
            "required": ["board_path", "net"],
        },
    },
    {
        "name": "wayricad_quick_magnetics",
        "title": "Run Quick Magnetics Planar Estimator",
        "description": "Analyze a planar PCB inductor, transformer, NFC coil, or voice-coil actuator (no board file required).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": sorted(MAG_PRESETS.keys())},
                "shape": {"type": "string"},
                "outer_width_mm": {"type": "number"},
                "outer_height_mm": {"type": "number"},
                "turns": {"type": "integer"},
                "trace_width_mm": {"type": "number"},
                "spacing_mm": {"type": "number"},
                "copper_um": {"type": "number"},
                "layers": {"type": "integer"},
                "frequency_khz": {"type": "number"},
                "current_a": {"type": "number"},
            },
        },
    },
    {
        "name": "wayricad_heater_designer",
        "title": "Run PCB / Foil Heater Designer",
        "description": "Generate a serpentine/zone PCB heater trace and estimate steady-state power, current, and temperature.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": sorted(HEATER_PRESETS.keys())},
                "width_mm": {"type": "number"},
                "height_mm": {"type": "number"},
                "trace_width_mm": {"type": "number"},
                "spacing_mm": {"type": "number"},
                "copper_um": {"type": "number"},
                "voltage_v": {"type": "number"},
                "layers": {"type": "integer"},
                "ambient_c": {"type": "number"},
            },
        },
    },
    {
        "name": "wayricad_manufacturing_readiness",
        "title": "Audit Manufacturing Readiness",
        "description": "Audit a saved .kicad_pcb + .kicad_pro against fabricator DFM rules (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "project_path": {"type": "string"},
            },
            "required": ["board_path"],
        },
    },
    {
        "name": "wayricad_constraint_detect",
        "title": "Detect Protocol Constraints",
        "description": "Auto-detect high-speed and power protocol net classes and preview custom DRC rules (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "nets": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "wayricad_bom_review",
        "title": "Inspect Project BOM Readiness",
        "description": "Inspect KiCad project schematics/boards for BOM Studio readiness (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {"project_dir": {"type": "string"}},
            "required": ["project_dir"],
        },
    },
    {
        "name": "wayricad_portable_web_export",
        "title": "Export Offline KiCad WebView HTML",
        "description": "Build a self-contained offline HTML viewer for a saved .kicad_pcb using vendored KiCad WebView.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "output_html": {"type": "string"},
            },
            "required": ["board_path", "output_html"],
        },
    },
    {
        "name": "wayricad_cli_runner",
        "title": "Run Allowlisted WayriCAD CLI",
        "description": "Invoke an allowlisted WayriCAD CLI module (extract_pins, jobs, copper, mechanical, library, engineering, graph).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": sorted(ALLOWED_CLI_MODULES.keys())},
                "args": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["tool"],
        },
    },
    {
        "name": "wayricad_open_3d_hud",
        "title": "WayriCAD 3D HUD",
        "description": "Open the offline interactive WayriCAD 3D HUD MCP App for the latest or specified Quick Suite result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "result_id": {"type": "string", "description": "Optional result_id from a Quick Suite tool call."},
                "board_path": {"type": "string"},
                "title": {"type": "string"},
            },
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "aux_pane", "title": "WayriCAD 3D HUD", "hideFloatingComposer": True},
                ]
            },
        },
    },
    {
        "name": "wayricad_list_cached_results",
        "title": "List Cached 3D HUD Results",
        "description": "App-only helper returning cached Quick Suite result IDs for switching views inside the 3D HUD.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]

_HANDLERS = {
    "wayricad_capabilities": _tool_capabilities,
    "wayricad_list_presets": _tool_list_presets,
    "wayricad_inspect_board": _tool_inspect_board,
    "wayricad_discover_power_rails": _tool_discover_power_rails,
    "wayricad_quick_therm": _tool_quick_therm,
    "wayricad_quick_therm_transient": _tool_quick_therm_transient,
    "wayricad_quick_pi": _tool_quick_pi,
    "wayricad_quick_pi_electrothermal": _tool_quick_pi_electrothermal,
    "wayricad_quick_si": _tool_quick_si,
    "wayricad_quick_rlc": _tool_quick_rlc,
    "wayricad_quick_magnetics": _tool_quick_magnetics,
    "wayricad_heater_designer": _tool_heater_designer,
    "wayricad_manufacturing_readiness": _tool_manufacturing_readiness,
    "wayricad_constraint_detect": _tool_constraint_detect,
    "wayricad_bom_review": _tool_bom_review,
    "wayricad_portable_web_export": _tool_portable_web_export,
    "wayricad_cli_runner": _tool_cli_runner,
    "wayricad_open_3d_hud": _tool_open_3d_hud,
    "wayricad_list_cached_results": _tool_list_cached_results,
}


def handle_request(req: dict) -> dict | None:
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "resources/list":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "resources": [
                    {
                        "uri": APP_URI,
                        "name": "WayriCAD 3D HUD",
                        "mimeType": "text/html;profile=mcp-app",
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        }
    if method == "resources/read":
        uri = params.get("uri")
        if uri != APP_URI:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Unknown resource: {uri}"}}
        html_text = (_HERE.parent / "inspector.html").read_text(encoding="utf-8")
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "contents": [
                    {
                        "uri": APP_URI,
                        "mimeType": "text/html;profile=mcp-app",
                        "text": html_text,
                        "_meta": {"ui": {"prefersBorder": False}},
                    }
                ]
            },
        }
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = _HANDLERS.get(name)
        if handler is None:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
        try:
            structured = handler(arguments)
            summary_text = json.dumps(
                {k: v for k, v in structured.items() if k != "scene"},
                ensure_ascii=False,
                indent=2,
            )
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": summary_text}],
                    "structuredContent": structured,
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": f"Error in {name}: {exc}"}],
                    "isError": True,
                },
            }
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=True) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

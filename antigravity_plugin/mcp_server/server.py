"""Zero-dependency stdio MCP server for the WayriCAD Antigravity plugin.

Exposes the 5 Quick Suite solvers (QuickTherm, Quick PI, Quick SI, Quick RLGC,
Quick Magnetics), read-only saved-board inspection, runtime capability probing,
and the offline WayriCAD 3D HUD MCP App (ui://wayricad/inspector.html).
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import uuid

# Ensure repository root is importable when launched directly from antigravity_plugin/
_HERE = Path(__file__).resolve()
_REPO_CANDIDATES = [_HERE.parents[2], _HERE.parents[1]]
for _cand in _REPO_CANDIDATES:
    if (_cand / "wayricad_runtime").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

APP_URI = "ui://wayricad/inspector.html"
MAX_RESULT_BYTES = 900_000  # stay safely below Antigravity's 1 MiB CallToolResult cap
SERVER_INFO = {"name": "wayricad_mcp", "version": "3.5.0"}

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
    if len(_RESULTS_CACHE) > 24:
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
    for key in ("mesh", "thermal_network", "segments", "sections", "fields"):
        if key in trimmed and isinstance(trimmed[key], (dict, list)):
            trimmed[key] = f"<{len(trimmed[key])} items omitted; cached under result_id>"
    return trimmed


def _tool_capabilities(_args: dict) -> dict:
    return {
        "server": SERVER_INFO,
        "python": sys.version.split()[0],
        "packages": {
            "wayricad_runtime": _has_mod("wayricad_runtime"),
            "quick_therm_plugin": _has_mod("quick_therm_plugin"),
            "quick_pi_plugin": _has_mod("quick_pi_plugin"),
            "signal_integrity_advisor_plugin": _has_mod("signal_integrity_advisor_plugin"),
            "trace_impedance_plugin": _has_mod("trace_impedance_plugin"),
            "planar_magnetics_plugin": _has_mod("planar_magnetics_plugin"),
            "numpy": _has_mod("numpy"),
            "scipy": _has_mod("scipy"),
            "matplotlib": _has_mod("matplotlib"),
            "pcbnew": _has_mod("pcbnew"),
        },
        "presets": {
            "quick_therm": sorted(THERM_PRESETS.keys()),
            "quick_magnetics": sorted(MAG_PRESETS.keys()),
        },
        "mcp_app_uri": APP_URI,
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
    import re
    nets = sorted({m.group(1) for m in re.finditer(r'\(net\s+\d+\s+"([^"]+)"\)', text) if m.group(1)})
    layers = sorted({m.group(1) for m in re.finditer(r'\(\d+\s+"([^"]+)"\s+(?:signal|power|mixed)', text)})
    return {
        "board_path": str(path),
        "source_sha256": sha,
        "thickness_mm": geom["thickness_mm"],
        "outline_vertices": len(geom["outline"]),
        "component_count": len(geom["parts"]),
        "components_sample": [p["ref"] for p in geom["parts"][:40]],
        "copper_layers": layers,
        "net_count": len(nets),
        "nets_sample": nets[:60],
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
        "action": "analyze",
        "board_path": str(path),
        "source_sha256": before,
        "environment": args.get("environment", preset["environment"]),
        "ambient_c": float(args.get("ambient_c", preset["ambient_c"])),
        "manual_values": args.get("manual_values") or {
            ref: {"power_w": float(pw)} for ref, pw in (args.get("power_map") or {}).items()
        },
        "thermal_network_settings": {
            "board_airflow_m_s": float(args.get("board_airflow_m_s", preset.get("board_airflow_m_s", 0.0))),
            "sink_airflow_m_s": float(args.get("sink_airflow_m_s", preset.get("sink_airflow_m_s", 0.0))),
        },
    }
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
        "components": qt.get("components", [])[:25],
        "model_status": "2.5D/multilayer thermal network (no CFD signoff)",
    })


def _tool_quick_pi(args: dict) -> dict:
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
        "source_voltage": float(args.get("source_voltage", 3.3)),
        "sink_current": float(args.get("sink_current", 1.0)),
    }
    bundle = execute(req)
    if _sha256_file(path) != before:
        raise RuntimeError("Board changed during Quick PI read-only solve.")
    rid = _store_result("quick_pi", bundle, str(path), {"Net": req["net"], "Source (V)": str(req["source_voltage"]), "Load (A)": str(req["sink_current"])})
    res = bundle.get("result") or {}
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "net": req["net"],
        "voltage_drop_V": res.get("voltage_drop_V"),
        "max_current_density_A_mm2": res.get("max_current_density_A_mm2"),
        "total_power_W": res.get("total_power_W"),
        "feasibility": res.get("feasibility"),
        "model_status": "2.5D DC IR-drop conduction model",
    })


def _tool_quick_si(args: dict) -> dict:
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
        "rise_time_ns": float(args.get("rise_time_ns", 1.0)),
        "target_z0_ohm": float(args.get("target_z0_ohm", 50.0)),
    }
    report = execute(req)
    rid = _store_result("quick_si", report, str(path), {"Net": req["net"], "Rise (ns)": str(req["rise_time_ns"])})
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
        "net": req["net"],
        "status": report.get("status"),
        "summary": report.get("summary"),
        "findings_count": len(report.get("findings") or []),
        "model_status": "Saved copper route screening (not full-wave 3D EM signoff)",
    })


def _tool_quick_rlc(args: dict) -> dict:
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
        "frequency_mhz": float(args.get("frequency_mhz", 100.0)),
    }
    report = analyze(req)
    rid = _store_result("quick_rlc", {"trace_rlc": report}, str(path), {"Net": req["net"], "Freq (MHz)": str(req["frequency_mhz"])})
    return _bounded_json({
        "result_id": rid,
        "source_sha256": before,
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


def _tool_open_3d_hud(args: dict) -> dict:
    from wayricad_runtime.webview_3d import extract_scene_data
    rid = args.get("result_id") or _LAST_RESULT_ID
    cached = _RESULTS_CACHE.get(rid) if rid else None
    board_path = args.get("board_path") or (cached["board_path"] if cached else None)
    payload = args.get("result_payload") or (cached["payload"] if cached else {})
    badges = args.get("profile_badges") or (cached["badges"] if cached else {})
    title = str(args.get("title") or (f"WayriCAD — {cached['tool']}" if cached else "WayriCAD 3D HUD"))
    scene = extract_scene_data(
        board_path=board_path,
        result_payload=payload,
        title=title,
        profile_badges=badges,
    )
    # Trim oversized raw track arrays if needed to keep structuredContent comfortably under 1 MiB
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
        "description": "Check installed WayriCAD modules, Python scientific stack, available Quick Suite presets, and MCP App status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "wayricad_inspect_board",
        "title": "Inspect Saved KiCad Board",
        "description": "Read-only inspection of a saved .kicad_pcb file (SHA-256, outline, stackup layers, components, nets).",
        "inputSchema": {
            "type": "object",
            "properties": {"board_path": {"type": "string", "description": "Absolute path to a saved .kicad_pcb file."}},
            "required": ["board_path"],
        },
    },
    {
        "name": "wayricad_quick_therm",
        "title": "Run QuickTherm Thermal Analysis",
        "description": "Run a preset-driven QuickTherm steady-state thermal study on a saved KiCad PCB (read-only).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "board_path": {"type": "string"},
                "preset": {"type": "string", "enum": sorted(THERM_PRESETS.keys())},
                "power_map": {"type": "object", "additionalProperties": {"type": "number"}},
                "ambient_c": {"type": "number"},
                "board_airflow_m_s": {"type": "number"},
                "sink_airflow_m_s": {"type": "number"},
            },
            "required": ["board_path"],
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
                "net": {"type": "string"},
                "source_terminal": {"type": "string"},
                "sink_terminal": {"type": "string"},
                "source_voltage": {"type": "number", "default": 3.3},
                "sink_current": {"type": "number", "default": 1.0},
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
                "net": {"type": "string"},
                "rise_time_ns": {"type": "number", "default": 1.0},
                "target_z0_ohm": {"type": "number", "default": 50.0},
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
                "net": {"type": "string"},
                "frequency_mhz": {"type": "number", "default": 100.0},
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
]

_HANDLERS = {
    "wayricad_capabilities": _tool_capabilities,
    "wayricad_inspect_board": _tool_inspect_board,
    "wayricad_quick_therm": _tool_quick_therm,
    "wayricad_quick_pi": _tool_quick_pi,
    "wayricad_quick_si": _tool_quick_si,
    "wayricad_quick_rlc": _tool_quick_rlc,
    "wayricad_quick_magnetics": _tool_quick_magnetics,
    "wayricad_open_3d_hud": _tool_open_3d_hud,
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
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

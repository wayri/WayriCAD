"""Analyze a saved KiCad PCB with QuickTherm; never modify the board."""

import argparse
import json
import sys
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path, nargs='?')
    parser.add_argument('--coupled-mesh', type=Path, help='Solve a reviewed steady 3D tetrahedral thermal mesh (NPZ). Use --output for new nodal temperature evidence.')
    parser.add_argument('--via-coupon', type=Path, help='Solve a reviewed explicit via geometry and construction JSON. Use --output for a new results directory.')
    parser.add_argument('--thermoelectric-3d',type=Path,help='Explicit shared 3D solid current/heat study JSON; separate from reduced-order board analysis.')
    parser.add_argument('--transient', type=Path, help='Explicit independent thermal R/C power-step JSON; optional board supplies saved-file provenance. Returns 4 for temperature-limit violations.')
    parser.add_argument("--config", type=Path, help="Reviewed JSON analysis settings for jobsets")
    from .thermal_environments import ENVIRONMENTS
    parser.add_argument("--environment", choices=ENVIRONMENTS)
    parser.add_argument("--power-field")
    parser.add_argument("--theta-ja-field")
    parser.add_argument("--theta-jb-field")
    parser.add_argument("--theta-jc-field")
    parser.add_argument("--heatsinks", type=Path, help="JSON mapping of reference to virtual heatsink")
    parser.add_argument("--thermal-refs", nargs="+", help="Dissipating component references")
    parser.add_argument("--temp-min-field", help="Saved footprint field for minimum junction °C")
    parser.add_argument("--temp-max-field", help="Saved footprint field for maximum junction °C")
    parser.add_argument("--probe", action="append", default=[], metavar="LABEL:X,Y:SIDE",
                        help="Virtual probe at board millimetres; SIDE is top or bottom")
    parser.add_argument("--require-limits-pass", action="store_true",
                        help="Exit nonzero unless every scoped component limit passes")
    parser.add_argument("--board-rtheta", type=float, help="Vacuum board-to-environment K/W")
    parser.add_argument("--ambient", type=float)
    parser.add_argument("--output", type=Path, help="JSON result")
    parser.add_argument("--html", type=Path, help="Self-contained HTML and companion JSON")
    parser.add_argument('--extended-report-snapshots',action='store_true',
                        help='Also render static 3D, contours and every computed layer; large boards may take substantially longer. Interactive views and full JSON are always retained.')
    parser.add_argument("--calculix-dir", type=Path,
                        help="New directory retaining Gmsh/CalculiX input and result evidence")
    parser.add_argument("--run-calculix", action="store_true",
                        help="Run ccx and import checked board temperatures")
    parser.add_argument('--no-solver-install', action='store_true',
                        help='Disable first-run CalculiX download; require an existing solver.')
    parser.add_argument("--calculix-exe", type=Path,
                        help="Explicit ccx executable; otherwise discover it on PATH")
    parser.add_argument("--timeout", type=float, default=1800.0)
    meshing = parser.add_mutually_exclusive_group()
    meshing.add_argument('--mesh-mode',choices=('auto','manual'),help='Override mesh_mode in --config thermal_network_settings; auto uses geometry-based sizing, not a convergence guarantee.')
    meshing.add_argument('--auto-mesh',dest='mesh_mode',action='store_const',const='auto',help='Enable automatic sizing in --config thermal_network_settings.')
    args = parser.parse_args(argv)
    if args.via_coupon:
        words = sys.argv[1:] if argv is None else argv
        if args.board or not args.output or any(word.split('=')[0] not in {'--via-coupon', '--output'}
                                                for word in words if word.startswith('--')):
            parser.error("Via coupon studies require --via-coupon and --output with a new directory.")
        try:
            from .via_coupon_study import run_via_coupon
            print(json.dumps(run_via_coupon(args.via_coupon, args.output), indent=2, allow_nan=False))
            return 0
        except (KeyError, TypeError, ValueError, RuntimeError, OSError, ImportError) as exc:
            print(json.dumps({"error": str(exc)}))
            return 2
    if args.coupled_mesh:
        words = sys.argv[1:] if argv is None else argv
        if args.board or any(word.split('=')[0] not in {'--coupled-mesh','--output'}
                             for word in words if word.startswith('--')):
            parser.error("Coupled mesh studies accept only --coupled-mesh and --output.")
        try:
            from .thermal_volume import solve_mesh_file
            print(json.dumps(solve_mesh_file(args.coupled_mesh, args.output), indent=2, allow_nan=False))
            return 0
        except (ValueError, RuntimeError, OSError, ImportError) as exc:
            print(json.dumps({"error":str(exc)}))
            return 2
    if args.thermoelectric_3d:
        words=list(sys.argv[1:] if argv is None else argv)
        allowed={'--thermoelectric-3d','--output','--html'}
        if args.board or any(word.split('=')[0] not in allowed for word in words if word.startswith('--')):
            parser.error('3D solid studies cannot combine with board/thermal analysis options.')
        from wayricad_runtime.thermoelectric_study import cli
        command=[str(args.thermoelectric_3d)]
        if args.output:command+=['--output',str(args.output)]
        if args.html:command+=['--html',str(args.html)]
        return cli(command)
    if args.transient:
        try:
            from wayricad_runtime.transient_study import transient_cli
            from .service import run_job
            options = {word.split('=')[0] for word in (argv if argv is not None else sys.argv[1:]) if word.startswith('--')}
            return transient_cli(args, run_job, forbidden=bool(options-{'--transient','--output','--html','--timeout'}))
        except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
            print(json.dumps({'error': str(exc)}))
            return 2
    if not args.board:
        parser.error('Supply a saved board or use --transient STUDY.json.')
    try:
        board = args.board.resolve()
        for output in (args.output, args.html, args.calculix_dir):
            if output and output.resolve() == board:
                raise ValueError("Output must not overwrite the source PCB.")
        if args.config:
            if any((args.environment, args.power_field, args.theta_ja_field, args.theta_jb_field,
                    args.theta_jc_field, args.heatsinks, args.thermal_refs, args.board_rtheta,
                    args.ambient is not None, args.temp_min_field, args.temp_max_field, args.probe)):
                raise ValueError("Use either --config or individual thermal inputs.")
            if args.config.stat().st_size > 262144:
                raise ValueError("QuickTherm config exceeds 256 KiB.")
            settings = json.loads(args.config.read_text(encoding="utf-8"))
            allowed = {"environment", "ambient_c", "field_map", "references", "heatsinks",
                       "vacuum_board_to_environment_k_per_w", "thermal_network_settings",
                       "thermal_network_component_field", "thermal_model_kind", "mesh_acceptance",
                       "limit_fields", "probes", "calculix_settings", "calculix_auto_install", "transient_settings",
                       "input_mode", "manual_values", "manual_temperature_limits", "board_power_only"}
            if not isinstance(settings, dict) or set(settings) - allowed:
                raise ValueError("QuickTherm config has unsupported settings.")
            if settings.get('input_mode', 'fields') not in ('fields', 'manual'):
                raise ValueError('QuickTherm config input_mode must be fields or manual.')
            if settings.get('input_mode') == 'manual':
                if not isinstance(settings.get('manual_values'), dict) or not settings['manual_values']:
                    raise ValueError('Manual QuickTherm config needs nonempty manual_values keyed by reference.')
                if not isinstance(settings.get('references'), list) or not settings['references']:
                    raise ValueError('Manual QuickTherm config needs an explicit nonempty references list.')
            elif not isinstance(settings.get("field_map"), dict) or not settings["field_map"].get("power_w"):
                raise ValueError("QuickTherm config must map a power_w footprint field.")
            request = {"action": "quick_therm", "board_path": str(board), **settings}
            request.setdefault("environment", "air")
            request.setdefault("ambient_c", 20.0)
        else:
            from .thermal_environments import SPATIAL_ONLY_ENVIRONMENTS
            if args.environment in SPATIAL_ONLY_ENVIRONMENTS:
                raise ValueError("Use --config for expanded environments with explicit multilayer boundary settings.")
            if not args.power_field:
                raise ValueError("Map --power-field or provide --config.")
            environment = args.environment or "air"
            heatsinks = {}
        if not args.config and args.heatsinks:
            if args.heatsinks.stat().st_size > 262144:
                raise ValueError("Virtual heatsink JSON exceeds 256 KiB.")
            heatsinks = json.loads(args.heatsinks.read_text(encoding="utf-8"))
            if not isinstance(heatsinks, dict):
                raise ValueError("Virtual heatsinks must be keyed by component reference.")
        if not args.config:
            if heatsinks and not args.theta_jc_field:
                raise ValueError("Map --theta-jc-field for virtual heatsinks.")
            field = args.theta_ja_field if environment == "air" else args.theta_jb_field
            if not field and not (heatsinks and args.thermal_refs and set(args.thermal_refs) <= set(heatsinks)):
                raise ValueError("Map RÎ¸JA/RÎ¸JB for components without heatsinks.")
            field_map = {"power_w": args.power_field}
            if field:
                key = "theta_ja_air_k_per_w" if environment == "air" else "theta_jb_k_per_w"
                field_map[key] = field
            if args.theta_jc_field:
                field_map["theta_jc_k_per_w"] = args.theta_jc_field
            probes = []
            for index, raw in enumerate(args.probe, 1):
                try:
                    label, coordinates, side = raw.split(":")
                    x, y = coordinates.split(",")
                    probes.append({"label": label or f"P{index}", "x_mm": float(x),
                                   "y_mm": float(y), "side": side})
                except (ValueError, TypeError) as exc:
                    raise ValueError("Use --probe LABEL:X,Y:top or LABEL:X,Y:bottom.") from exc
            request = {
                "action": "quick_therm", "board_path": str(board),
                "environment": environment, "ambient_c": 20.0 if args.ambient is None else args.ambient,
                "field_map": field_map, "heatsinks": heatsinks,
                "references": args.thermal_refs,
                "vacuum_board_to_environment_k_per_w": args.board_rtheta,
                "limit_fields": {key: name for key, name in (("minimum_c", args.temp_min_field),
                                                            ("maximum_c", args.temp_max_field)) if name},
                "probes": probes,
            }
        if args.mesh_mode:
            if not args.config or not isinstance(request.get('thermal_network_settings'),dict):
                raise ValueError('--mesh-mode requires --config with thermal_network_settings for a board model.')
            if request.get('thermal_model_kind')=='calculix' and args.mesh_mode=='auto':
                raise ValueError('CalculiX mesh size is manual; automatic rectilinear sizing applies to thin-sheet/multilayer modes.')
            request['thermal_network_settings']['mesh_mode']=args.mesh_mode
        if args.html:
            request["html_output"] = str(args.html.resolve())
        if args.extended_report_snapshots:
            request['report_options']={'extended_snapshots':True}
        if args.calculix_dir:
            request["calculix_export_dir"] = str(args.calculix_dir.resolve())
        if args.run_calculix:
            request["calculix_run"] = True
        if args.calculix_exe:
            request["calculix_executable"] = str(args.calculix_exe.resolve())
        if args.no_solver_install:
            request['calculix_auto_install'] = False
        if request.get("calculix_export_dir") and not isinstance(request.get("calculix_settings"), dict):
            raise ValueError("--calculix-dir needs calculix_settings in --config.")
        if request.get("calculix_settings") and not request.get("calculix_export_dir") and request.get("thermal_model_kind") != "calculix":
            raise ValueError("calculix_settings needs --calculix-dir or thermal_model_kind=calculix.")
        if args.run_calculix and not args.calculix_dir and request.get("thermal_model_kind") != "calculix":
            raise ValueError("--run-calculix needs --calculix-dir or thermal_model_kind=calculix.")
        from .service import run_job

        result = run_job(request, timeout=args.timeout)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        print(json.dumps(result, indent=2, allow_nan=False))
        return 3 if args.require_limits_pass and result.get("temperature_limits", {}).get("status") != "PASS" else 0
    except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Read-only saved-board inspection and thermal analysis in a bounded worker."""

import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import time


def run_job(request, cancelled=None, timeout=1800, progress=None):
    if not math.isfinite(float(timeout)) or float(timeout) <= 0:
        raise ValueError("Worker timeout must be finite and positive.")
    if cancelled and cancelled():
        raise InterruptedError("QuickTherm cancelled before starting the worker.")
    from wayricad_runtime.runtime_setup import (
        REQUIREMENTS_QUICK_THERM, child_environment, ensure_runtime,
    )
    from wayricad_runtime.analysis_process import wait_for_worker, worker_options, stop_worker

    requirements = {name: spec for name, spec in REQUIREMENTS_QUICK_THERM.items()
                    if name != "kipy"}
    if (request.get("thermal_model_kind") == "calculix" or
            request.get("calculix_export_dir") or request.get("calculix_run")):
        import shutil
        if not shutil.which("gmsh"):
            requirements["gmsh"] = "gmsh>=4.11,<5"
    if (request.get("thermal_network_settings") or {}).get("step_component_models"):
        requirements["gmsh"] = "gmsh>=4.11,<5"
    python = ensure_runtime(requirements)
    with tempfile.TemporaryDirectory(prefix="wayricad-quick-therm-") as temporary:
        root = Path(temporary)
        source, target = root / "request.json", root / "response.json"
        payload = dict(request, _emit_progress=bool(progress))
        source.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
        log_path = root / "worker.log"
        environment = child_environment()
        environment['WAYRICAD_ANALYSIS_SCRATCH'] = str(root)
        with log_path.open("w+", encoding="utf-8") as log:
            process = subprocess.Popen(
                [str(python), "-I", str(Path(__file__).with_name("quickmain.py")),
                 "--worker", str(source), str(target)],
                env=environment, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log,
                **worker_options(),
            )
            progress_offset = 0

            def read_progress():
                nonlocal progress_offset
                if progress is None:
                    return
                with log_path.open("r", encoding="utf-8", errors="replace") as reader:
                    reader.seek(progress_offset)
                    while True:
                        line = reader.readline()
                        if not line or not line.endswith("\n"):
                            break
                        progress_offset = reader.tell()
                        if line.startswith("WAYRICAD_PROGRESS "):
                            try:
                                progress(json.loads(line[len("WAYRICAD_PROGRESS "):]))
                            except Exception:
                                pass
            try:
                wait_for_worker(process, timeout, cancelled=cancelled, progress=read_progress,
                                cancel_message="QuickTherm cancelled. No PCB files were changed.",
                                timeout_message="QuickTherm exceeded its time budget. Review mesh resolution and progress before retrying.")
                read_progress()
            finally:
                if process.poll() is None:
                    stop_worker(process)
            log.seek(0)
            details = log.read()[-4000:]
            if not target.is_file():
                raise RuntimeError("QuickTherm worker did not produce a result. " + details)
            try:
                result = json.loads(target.read_text(encoding="utf-8-sig"))
            except (ValueError, OSError) as exc:
                raise RuntimeError("QuickTherm worker returned incomplete output. " + details) from exc
            if not isinstance(result, dict):
                raise RuntimeError("QuickTherm worker returned an invalid result object. " + details)
            if result.get("error"):
                raise ValueError(result["error"])
            if process.returncode:
                raise RuntimeError("QuickTherm worker failed: " + details)
            if request.get('action')=='quick_therm' and request.get('load_step_models'):
                from .component_models import load_component_models
                try:
                    models=load_component_models(request['board_path'],result['source_sha256'],cancelled,progress,
                                                 references=request.get('step_display_references'),
                                                 priority_references=request.get('step_priority_references', ()))
                except (InterruptedError,ValueError):
                    raise
                except (RuntimeError,OSError,TimeoutError) as exc:
                    models={'components':{},'coverage':{'loaded':[],'missing':[]},
                            'diagnostic':str(exc)}
                result['board_thermal_view']['component_models']=models
            return result


def execute(request):
    """Return a source-hashed inventory or a scoped thermal result."""
    if request.get("action") == "coupled_mesh":
        from .thermal_volume import solve_mesh_file
        return solve_mesh_file(Path(request["mesh_path"]), Path(request["result_path"]))
    if request.get('action') == 'transient':
        from .transient import solve_transient
        from wayricad_runtime.transient_study import execute_study
        return execute_study(request, solve_transient)
    def emit_progress(stage, completed, total, elapsed, eta):
        if request.get("_emit_progress"):
            print("WAYRICAD_PROGRESS " + json.dumps({
                "stage": stage, "completed": completed, "total": total,
                "percent": 100*completed/total if total else 100,
                "elapsed_s": elapsed, "eta_s": eta}, allow_nan=False), flush=True)

    if request.get("action") == "coupled_transient":
        from .thermal_transient import run_saved_board_transient

        return run_saved_board_transient(request)
    import pcbnew

    path = Path(request["board_path"]).resolve()
    if not path.is_file() or path.suffix.lower() != ".kicad_pcb":
        raise ValueError("Choose a saved KiCad PCB.")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    if request.get("expected_source_sha256") and request["expected_source_sha256"] != before:
        raise ValueError("The saved PCB changed since it was loaded. Reload it and review the thermal inputs.")
    from wayricad_runtime.saved_board import assert_current, load_board, provenance
    board = load_board(str(path), pcbnew=pcbnew)
    if board is None:
        raise ValueError("KiCad could not load this PCB.")
    evidence = provenance(board)
    source_evidence = {'saved_board_provenance': evidence} if evidence is not None else {}
    action = request.get("action", "inspect")
    if action == "inspect":
        from .quick_therm import _footprint_properties

        footprints = list(board.GetFootprints())
        components = [fp for fp in footprints if str(fp.GetReference()).strip() and "*" not in str(fp.GetReference())]
        properties = {fp.m_Uuid.AsString(): _footprint_properties(fp) for fp in components}
        field_names = sorted({name for values in properties.values() for name in values})
        mounting_holes = []
        for fp in footprints:
            for pad in fp.Pads():
                if pad.GetAttribute() not in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                    continue
                drill = pcbnew.ToMM(pad.GetDrillSize().x)
                if drill <= 0:
                    continue
                mounting_holes.append({
                    "id": pad.m_Uuid.AsString(), "reference": fp.GetReference(),
                    "pad_number": str(pad.GetNumber()), "net": str(pad.GetNetname()),
                    "plated": pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH,
                    "drill_mm": drill,
                })
        try:
            from .board_geometry import stackup
            stackup(board,pcbnew,path.read_text(encoding='utf-8-sig'))
            thermal_stackup={'available':True,'reason':'Explicit saved stackup'}
        except (ValueError,AttributeError) as exc:
            thermal_stackup={'available':False,'reason':str(exc)}
        from .thermal_geometry import filled_zone_rows
        fixed_zone_candidates = sorted((row for _, row in filled_zone_rows(board, footprints)),
                                       key=lambda row: (row["label"], row["id"]))
        if hashlib.sha256(path.read_bytes()).hexdigest() != before:
            raise ValueError("The board changed during inspection. Reload and run again.")
        assert_current(board)
        return {
            'layers':[{'id':int(layer),'name':board.GetLayerName(layer)}
                      for layer in board.GetEnabledLayers().CuStack()] if hasattr(board,'GetEnabledLayers') else [],
            "component_references": sorted(fp.GetReference() for fp in components),
            "components": sorted(({
                "reference": str(fp.GetReference()), "value": str(fp.GetValue()),
                "id": fp.m_Uuid.AsString(),
                "side": "bottom" if fp.IsFlipped() else "top",
                "x_mm": pcbnew.ToMM(fp.GetPosition().x),
                "y_mm": pcbnew.ToMM(fp.GetPosition().y),
                "properties": properties[fp.m_Uuid.AsString()],
            } for fp in components), key=lambda row: row["reference"]),
            "field_names": field_names, "mounting_holes": mounting_holes,
            "fixed_zone_candidates": fixed_zone_candidates,
            'thermal_stackup':thermal_stackup,
            "source_sha256": before,
            **source_evidence,
        }
    if action != "quick_therm":
        raise ValueError("Unknown QuickTherm action: " + str(action))

    # Single-click & forget Auto Joule Heating: solve requested power rails via Quick PI
    # on this exact source_sha256-bound board and inject validated copper I²R losses.
    auto_joule_summary = None
    if request.get("auto_joule_rails"):
        from .auto_joule import solve_and_merge_rails
        merged_joule = solve_and_merge_rails(path, before, list(request["auto_joule_rails"]))
        request = dict(request)
        net_cfg = dict(request.get("thermal_network_settings") or {})
        existing_sources = list(net_cfg.get("copper_loss_sources") or [])
        net_cfg["copper_loss_sources"] = existing_sources + list(merged_joule["sources"])
        net_cfg["copper_loss_binding"] = merged_joule
        request["thermal_network_settings"] = net_cfg
        request["thermal_model_kind"] = "multilayer"
        auto_joule_summary = {
            "rail_count": merged_joule["rail_count"],
            "total_conductor_power_W": merged_joule["input_w"],
            "rails": merged_joule.get("rail_summaries", []),
            "meaning": merged_joule["meaning"],
        }

    # High-level transient thermal profile (step / pulse / pwm / mission / ramp_soak)
    if request.get("transient_profile"):
        from .transient_profiles import build_profile_schedule
        sched = build_profile_schedule(request["transient_profile"])
        request = dict(request)
        t_cfg = dict(request.get("transient_settings") or {})
        t_cfg.setdefault("duration_s", sched["duration_s"])
        t_cfg.setdefault("timestep_s", sched["timestep_s"])
        t_cfg["schedule_interpolation"] = sched["schedule_interpolation"]
        refs = list(request.get("references") or (request.get("manual_values") or {}).keys())
        if refs and "power_schedules" not in t_cfg:
            t_cfg["power_schedules"] = {ref: sched["points"] for ref in refs}
        request["transient_settings"] = t_cfg
        request["thermal_model_kind"] = "multilayer"

    if request.get("thermal_model_kind", "thin_sheet") not in ("thin_sheet", "multilayer", "calculix"):
        raise ValueError("Choose a supported QuickTherm board model; unknown models are not substituted.")
    network_settings = request.get("thermal_network_settings") or {}
    if "rejection_paths" in network_settings and request.get("thermal_model_kind") != "multilayer":
        raise ValueError("External heat-rejection switches require the multilayer thermal board model.")
    fixed_boundary_rows = network_settings.get("fixed_temperature_boundaries", [])
    if "fixed_temperature_boundaries" in network_settings:
        from .fixed_boundaries import targets
        targets(fixed_boundary_rows)
        if request.get("thermal_model_kind") != "multilayer":
            raise ValueError("Fixed-temperature outline and zone boundaries require the multilayer board model.")
    storage=network_settings.get('component_storage',{})
    step_models = {}
    if "step_component_models" in network_settings:
        from .step_packages import normalize_models
        step_models = normalize_models(network_settings["step_component_models"])
    if step_models:
        if request.get("thermal_model_kind") != "multilayer" or request.get("transient_settings") is not None:
            raise ValueError("STEP package conduction requires the steady multilayer board model.")
        if request.get("heatsinks"):
            raise ValueError("STEP packages require board contacts. Remove virtual sinks from this study.")
    from wayricad_runtime.package_conduction import normalize_paths
    contacts = normalize_paths((request.get('thermal_network_settings') or {}).get('package_conduction', []), physics='thermal')
    if contacts and request.get('thermal_model_kind') != 'multilayer':
        raise ValueError('Physical lead/solder contacts require the multilayer thermal board model.')
    if storage and request.get('thermal_model_kind')!='multilayer':
        raise ValueError('Component thermal storage requires the multilayer board model.')

    from .quick_therm import analyze_board, analyze_manual_board, analyze_power_sources
    from .thermal_board_view import build_board_thermal_view
    from .thermal_environments import SPATIAL_ONLY_ENVIRONMENTS

    options = dict(environment=request["environment"], ambient_c=request.get("ambient_c", 20.0),
                   references=request.get("references"),
                   vacuum_board_to_environment_k_per_w=request.get("vacuum_board_to_environment_k_per_w"),
                   heatsinks=request.get("heatsinks"))
    copper_sources=(request.get('thermal_network_settings') or {}).get('copper_loss_sources',[])
    spatial_power_only = (bool(storage) or bool(step_models) or bool(copper_sources) or request.get("transient_settings") is not None or
                          request["environment"] in SPATIAL_ONLY_ENVIRONMENTS or
                          (request["environment"] == "vacuum" and
                           request.get("thermal_model_kind") == "multilayer"))
    if spatial_power_only and request.get("thermal_network_settings") is None:
        raise ValueError("Expanded environment and transient models need thermal_network_settings.")
    if spatial_power_only and request.get("thermal_model_kind") != "multilayer":
        raise ValueError("Expanded environment and transient models require multilayer board mode.")
    if request.get("transient_settings") is not None and request.get("mesh_acceptance") is not None:
        raise ValueError("Run transient spatial refinement as separate explicit grid analyses.")
    from .mesh_sizing import mesh_mode
    if (mesh_mode(request.get('thermal_network_settings') or {}) == 'auto' and
            request.get('thermal_model_kind') == 'calculix'):
        raise ValueError('CalculiX mesh sizing remains manual; automatic sizing requires thin-sheet or multilayer mode.')
    board_power_only = bool(request.get("board_power_only"))
    if board_power_only and (request.get("thermal_network_settings") is None or request.get("heatsinks")):
        raise ValueError("Power-only board inputs need a physical board model without virtual heatsinks.")
    if request.get("thermal_model_kind") == "calculix" or spatial_power_only or board_power_only:
        result = analyze_power_sources(
            board, environment=request["environment"],
            ambient_c=request.get("ambient_c", 20.0),
            references=request.get("references"),
            field_map=request.get("field_map"),
            manual_values=request.get("manual_values") if request.get("input_mode") == "manual" else None,
            allow_empty=bool(copper_sources))
        if result["coverage"]["excluded"]:
            raise ValueError("Board field needs valid power for every selected component: " +
                             ", ".join(row["reference"] for row in result["coverage"]["excluded"]))
        if request.get('heatsinks'):
            from .quick_therm import _normalize_heatsinks,_footprint_properties,parse_field_quantity
            base_environment='vacuum' if request['environment']=='vacuum' else 'air'
            normalized=_normalize_heatsinks(request['heatsinks'],base_environment)
            if set(normalized)-set(request.get('references') or []):
                raise ValueError('Heatsink references must be selected heat sources.')
            footprints={fp.GetReference():fp for fp in board.GetFootprints()}
            theta_key='theta_sa_vacuum_k_per_w' if base_environment=='vacuum' else 'theta_sa_air_k_per_w'
            for row in result['components']:
                ref=row['reference']
                if ref not in normalized:continue
                if ref in storage:
                    path_r=parse_field_quantity(storage[ref]['resistance_k_per_w'],'theta_jc_k_per_w')
                else:
                    raw=(request.get('manual_values') or {}).get(ref,{}).get('theta_jc_k_per_w')
                    if raw is None:
                        name=(request.get('field_map') or {}).get('theta_jc_k_per_w')
                        raw=_footprint_properties(footprints[ref]).get(name)
                    if raw is None:raise ValueError(ref+': enter RthetaJC for the virtual heatsink or an explicit RC contact path.')
                    path_r=parse_field_quantity(raw,'theta_jc_k_per_w')+normalized[ref]['contact_k_per_w']
                row.update(heat_path='heatsink',heatsink=normalized[ref],
                           resistance_k_per_w=path_r+normalized[ref][theta_key])
            result['board_path_power_w']=math.fsum(row['power_w'] for row in result['components'] if row['heat_path']=='board')
    elif request.get("input_mode") == "manual":
        result = analyze_manual_board(board, request.get("manual_values"), **options)
    else:
        result = analyze_board(board, request["field_map"], **options)
    if request.get('input_mode') == 'manual':
        import copy
        result['manual_values'] = copy.deepcopy(request.get('manual_values', {}))
        result.setdefault('input_source', 'Explicit QuickTherm component inputs')
    if request.get("component_input_sources"):
        import copy
        result['component_input_sources'] = copy.deepcopy(request['component_input_sources'])
        result["input_source"] = "scanned footprint fields with explicit QuickTherm overrides"
        for row in result["components"]:
            sources = request["component_input_sources"].get(row["reference"], {})
            row["source_fields"] = {key: source.get("field") if source.get("source") == "Saved field"
                                    else "QuickTherm override" for key, source in sources.items()}
    view = build_board_thermal_view(board, result)
    thermal_network = None
    calculix_manifest = None
    geometry = None

    def export_calculix(snapshot):
        from .thermal_calculix import prepare_calculix, run_calculix
        from contextlib import ExitStack
        import tempfile

        settings = request.get("calculix_settings")
        if not isinstance(settings, dict):
            raise ValueError("CalculiX export needs explicit calculix_settings.")
        with ExitStack() as stack:
            directory = request.get("calculix_export_dir")
            if not directory:
                directory = str(Path(stack.enter_context(
                    tempfile.TemporaryDirectory(prefix="wayricad-therm-"))) / "candidate")
            manifest = prepare_calculix(snapshot, view, result, settings, directory)
            field = None
            if request.get("calculix_run") or request.get("thermal_model_kind") == "calculix":
                if manifest["status"] != "deck_ready":
                    raise ValueError("CalculiX mesh preparation failed: " +
                                     manifest.get("diagnostic", manifest["status"]))
                from .thermal_calculix import find_calculix
                executable = find_calculix(request.get("calculix_executable"))
                if not executable and request.get('calculix_auto_install', True):
                    from .solver_setup import ensure_calculix
                    started = time.monotonic()
                    executable = ensure_calculix(progress=lambda done, total:
                        emit_progress('Preparing verified CalculiX solver', done, total,
                                      time.monotonic()-started, None))
                manifest = run_calculix(directory, ccx=executable,
                                        display_grid_mm=settings.get("display_grid_mm"))
                if manifest["status"] != "solved":
                    raise ValueError("CalculiX result unavailable: " +
                                     manifest.get("diagnostic", manifest["status"]))
                field = json.loads((Path(directory)/manifest["field_file"]).read_text(encoding="utf-8"))
            if not request.get("calculix_export_dir"):
                manifest.pop("field_file", None)
                manifest.pop("result_file", None)
                manifest["artifacts_retained"] = False
            return manifest, field

    if request.get("calculix_run") and not request.get("calculix_export_dir") and request.get("thermal_model_kind") != "calculix":
        raise ValueError("CalculiX execution needs an export directory.")
    if request.get("thermal_model_kind") == "calculix" and request.get("thermal_network_settings") is None:
        raise ValueError("CalculiX board mode needs thermal_network_settings.")
    if request.get("thermal_network_settings") is not None:
        settings = dict(request["thermal_network_settings"])
        adhesives = {}
        if step_models:
            selected = {row["reference"] for row in result["components"] if row.get("heat_path") == "board"}
            if set(step_models)-selected:
                raise ValueError("STEP packages must identify selected board heat sources: "+
                                 ", ".join(sorted(set(step_models)-selected)))
            from .step_packages import bind_board_contacts
            adhesives = bind_board_contacts(settings, step_models, contacts)
        if request.get("transient_settings") is not None:
            settings["transient_settings"] = request["transient_settings"]
        settings["board_thickness_mm"] = view.get("board_thickness_mm")
        board_field = request.get("thermal_network_component_field")
        missing = []
        if board_field:
            from .quick_therm import _footprint_properties, parse_field_quantity

            footprints = {fp.GetReference(): fp for fp in board.GetFootprints()}
            resistances = {}
            for row in result["components"]:
                if row["heat_path"] != "board":
                    continue
                raw = _footprint_properties(footprints[row["reference"]]).get(board_field)
                if raw is None or not str(raw).strip():
                    missing.append(row["reference"])
                    continue
                resistances[row["reference"]] = parse_field_quantity(raw, "theta_jb_k_per_w")
            settings["component_to_board_k_per_w"] = resistances
        elif request.get("input_mode") == "manual":
            from .quick_therm import parse_field_quantity

            settings["component_to_board_k_per_w"] = {
                ref: parse_field_quantity(values["theta_jb_k_per_w"], "theta_jb_k_per_w")
                for ref, values in request.get("manual_values", {}).items()
                if "theta_jb_k_per_w" in values}
        sink_resistances = {}
        sink_key = ("theta_sa_vacuum_k_per_w" if request["environment"] == "vacuum"
                    else "theta_sa_air_k_per_w")
        for row in result["components"]:
            if row["heat_path"] == "heatsink":
                sink_resistances[row["reference"]] = (
                    row["resistance_k_per_w"] - row["heatsink"][sink_key]
                )
        if sink_resistances:
            settings["component_to_sink_k_per_w"] = sink_resistances
        if request.get("thermal_model_kind") in ("multilayer", "calculix"):
            from .thermal_geometry import collect_thermal_geometry

            geometry = collect_thermal_geometry(
                board, path, contact_pads=settings.get("source_contact_pad_numbers"),
                package_contacts=[item['definition'] for item in contacts],
                **({'adhesives': adhesives} if adhesives else {}),
                **({'fixed_boundaries': fixed_boundary_rows} if fixed_boundary_rows else {}),
                progress=emit_progress)
            step_pad_uuids = {}
            if step_models:
                sides={part["reference"]: part["side"] for part in view["components"]
                       if part["reference"] in step_models}
                for ref, model in step_models.items():
                    side = sides.get(ref)
                    if side not in ("top","bottom"):
                        raise ValueError(f"{ref}: saved board side is unavailable for the STEP package contact.")
                    if model.get('contact_mode') == 'physical':
                        continue
                    layer_id=geometry["layers"][0 if side=="top" else -1]["id"]
                    matches={contact["pad_uuid"] for contact in geometry["source_contacts"]
                             if contact["reference"]==ref
                             and contact["pad_number"]==model["contact_pad_number"]
                             and contact["layer_id"]==layer_id}
                    if len(matches)!=1:
                        raise ValueError(f"{ref}: STEP package needs one unambiguous saved pad on its mounting side.")
                    step_pad_uuids[ref]=next(iter(matches))
            if settings.get('copper_loss_sources') or settings.get('package_joule_losses'):
                from .copper_loss_import import validate_layer_binding
                binding=request.get('copper_loss_binding') or {}
                if binding.get('source_sha256')!=before:
                    raise ValueError('Copper loss input is not bound to this saved board.')
                if request.get('thermal_model_kind')!='multilayer':
                    raise ValueError('Copper loss transfer requires multilayer mode.')
                validate_layer_binding(binding,geometry)
            if request.get("thermal_model_kind") == "calculix":
                calculix_manifest, thermal_network = export_calculix(geometry)
                thermal_network["settings"] = dict(request["calculix_settings"])
                thermal_network["assumptions"] = list(calculix_manifest.get("limitations", []))
                from .thermal_review import cursor_readout

                components = []
                for part in view.get("components", []):
                    if not part.get("position_mm") or not part.get("on_board", True):
                        continue
                    x, y = part["position_mm"]
                    site = cursor_readout(view, thermal_network, x, y, part["side"])["temperature_c"]
                    power = next((row["power_w"] for row in result["components"]
                                  if row["reference"] == part["reference"]), 0)
                    rjb = settings.get("component_to_board_k_per_w", {}).get(part["reference"])
                    components.append({"reference": part["reference"], "board_site_c": site,
                                       "junction_c": site + power*rjb if site is not None and rjb is not None else None,
                                       "junction_method": "board site + declared RthetaJB" if rjb is not None else "unknown"})
                thermal_network["components"] = components
                modeled = {row["reference"]: row for row in components}
                for row in result["components"]:
                    junction = modeled[row["reference"]]["junction_c"]
                    if junction is not None:
                        row["junction_c"] = junction
                        row["rise_above_ambient_k"] = junction-result["ambient_c"]
                        row["rise_local_k"] = row["power_w"] * settings["component_to_board_k_per_w"][row["reference"]]
                        row["resistance_k_per_w"] = settings["component_to_board_k_per_w"][row["reference"]]
                result["coverage"]["solved"] = sum(row["junction_c"] is not None for row in result["components"])
                result["assumptions"].append("Modeled junctions use the solved board site plus declared RÎ¸JB; others remain unknown.")
                view = build_board_thermal_view(board, result)
            elif request.get("calculix_export_dir"):
                calculix_manifest, _ = export_calculix(geometry)
            if request.get("thermal_model_kind") == "calculix":
                # The checked external field is already the board model.
                pass
            elif request.get("mesh_acceptance") is not None:
                from .thermal_multilayer import solve_multilayer_thermal_convergence
                thermal_network = solve_multilayer_thermal_convergence(
                    geometry, view, result, settings, request["mesh_acceptance"],
                    progress=emit_progress)
            else:
                from .thermal_multilayer import solve_multilayer_thermal
                thermal_network = solve_multilayer_thermal(
                    geometry, view, result, settings, progress=emit_progress)
        else:
            from .thermal_network import solve_thermal_network

            thermal_network = solve_thermal_network(view, result, settings)
        if step_models:
            from .step_packages import annotate_step_temperatures, solve_step_package
            started = time.monotonic()
            emit_progress("STEP package conduction", 0, len(step_models), 0., None)
            packages = {}
            for index, (ref, model) in enumerate(step_models.items(),1):
                try:
                    packages[ref] = solve_step_package(model)
                    if ref in step_pad_uuids:
                        packages[ref]["contact_pad_uuid"] = step_pad_uuids[ref]
                except (ValueError,OSError) as exc:
                    raise ValueError(f"{ref}: {exc}") from exc
                elapsed=time.monotonic()-started
                emit_progress("STEP package conduction", index, len(step_models), elapsed,
                              elapsed*(len(step_models)-index)/index)
            annotate_step_temperatures(thermal_network, packages)
        thermal_network["junction_mapping"] = {
            "board_field": board_field,
            "board_references_with_field": sorted(settings.get("component_to_board_k_per_w", {})),
            "board_references_missing_field": missing,
            "sink_references_from_explicit_rtheta_jc_and_contact": sorted(sink_resistances),
        }
        if (board_power_only or storage or step_models) and request.get("thermal_model_kind") != "calculix":
            modeled = {row["reference"]: row for row in thermal_network.get("components", [])}
            for row in result["components"]:
                model=modeled.get(row['reference'],{})
                junction = model.get("junction_c")
                if model.get('storage_node') is not None or model.get("step_package"):
                    row.update({key:model.get(key) for key in ('junction_c','body_c','component_temperature_c','temperature_kind','component_model')})
                if junction is not None:
                    resistance = model.get('resistance_k_per_w',settings.get('component_to_board_k_per_w',{}).get(row['reference']))
                    row.update(junction_c=junction, resistance_k_per_w=resistance,
                               rise_above_ambient_k=junction-result["ambient_c"],
                               rise_local_k=((junction-model['board_site_c']) if model.get('component_model') == 'physical_1d_package_contacts' else model['contact_heat_w']*resistance
                                             if model.get('storage_node') is not None
                                             else row["power_w"]*resistance))
            result["coverage"]["solved"] = sum(row["junction_c"] is not None for row in result["components"])
            result["assumptions"].append("Explicit component RC nodes store heat; body temperature does not establish junction temperature. Other package junctions use modeled board sites plus declared RthetaJB; missing paths remain unknown.")
            view = build_board_thermal_view(board, result)
    if request.get("calculix_export_dir") and calculix_manifest is None:
        from .thermal_geometry import collect_thermal_geometry

        geometry = collect_thermal_geometry(board, path, progress=emit_progress)
        calculix_manifest, imported = export_calculix(geometry)
        if imported is not None:
            thermal_network = imported
            thermal_network["settings"] = dict(request["calculix_settings"])
            thermal_network["assumptions"] = list(calculix_manifest.get("limitations", []))
    from .thermal_review import evaluate_limits, sample_probes

    limits = evaluate_limits(board, result, request.get("limit_fields"),
                             request.get("manual_temperature_limits"))
    probes = sample_probes(view, thermal_network, request.get("probes"))
    if hashlib.sha256(path.read_bytes()).hexdigest() != before:
        raise ValueError("The board changed during QuickTherm analysis. Reload and run again.")
    assert_current(board)

    return {
        "quick_therm": result, "board_thermal_view": view,
        "thermal_network": thermal_network,
        "auto_joule": auto_joule_summary,
        "calculix": calculix_manifest,
        "request": {key: value for key, value in request.items() if key != "_emit_progress"},
        "temperature_limits": limits, "probes": probes,
        "source_sha256": before,
        **source_evidence,
    }

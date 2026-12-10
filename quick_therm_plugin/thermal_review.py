"""Evaluate mapped temperature limits and read-only virtual board probes."""

from __future__ import annotations

import math
import re
from bisect import bisect_right


_TEMPERATURE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(°?C|K)?\s*$")


def parse_temperature(value):
    """Return an absolute Celsius temperature from a saved footprint field."""
    match = _TEMPERATURE.fullmatch(str(value))
    if not match:
        raise ValueError("Expected a temperature in °C or K.")
    result = float(match.group(1))
    if match.group(2) == "K":
        result -= 273.15
    if not math.isfinite(result) or result < -273.15:
        raise ValueError("Temperature must be finite and at least absolute zero.")
    return result


def evaluate_limits(board, thermal, field_map, manual_limits=None):
    """Check solved junctions against each part's mapped minimum/maximum fields."""
    from .quick_therm import _footprint_properties

    field_map = dict(field_map or {})
    manual_limits = dict(manual_limits or {})
    if any(not isinstance(values, dict) or set(values) - {"minimum_c", "maximum_c"}
           for values in manual_limits.values()):
        raise ValueError("Explicit limits need minimum_c and/or maximum_c per reference.")
    if set(field_map) - {"minimum_c", "maximum_c"}:
        raise ValueError("Only minimum_c and maximum_c may be mapped as limits.")
    if any(not isinstance(name, str) or not name.strip() for name in field_map.values()):
        raise ValueError("Temperature limit fields need nonempty saved property names.")
    footprints = {fp.GetReference(): fp for fp in board.GetFootprints()}
    solved = {row["reference"]: row for row in thermal["components"]}
    references = thermal.get("references") or sorted(solved)
    rows = []
    for reference in references:
        fields = _footprint_properties(footprints[reference])
        issues = []
        bounds = {}
        overrides = manual_limits.get(reference, {})
        for key in set(field_map) | set(overrides):
            name = field_map.get(key, key)
            raw = overrides[key] if key in overrides else fields.get(name)
            if raw is None or not str(raw).strip():
                issues.append(f"Missing {name} ({key})")
                continue
            try:
                bounds[key] = parse_temperature(raw)
            except ValueError as exc:
                issues.append(f"{name}: {exc}")
        value = solved.get(reference, {}).get("junction_c")
        if value is None:
            issues.append("Component temperature unresolved")
        if not field_map and not overrides:
            issues.append("No temperature-limit fields mapped")
        if (bounds.get("minimum_c") is not None and bounds.get("maximum_c") is not None
                and bounds["minimum_c"] > bounds["maximum_c"]):
            issues.append("Minimum limit exceeds maximum limit")
        failures = []
        if value is not None and not issues:
            if "minimum_c" in bounds and value < bounds["minimum_c"]:
                failures.append("Below minimum")
            if "maximum_c" in bounds and value > bounds["maximum_c"]:
                failures.append("Above maximum")
        status = "UNKNOWN" if issues else "FAIL" if failures else "PASS"
        rows.append({"reference": reference, "junction_c": value,
                     "minimum_c": bounds.get("minimum_c"), "maximum_c": bounds.get("maximum_c"),
                     "status": status, "issues": issues + failures})
    counts = {status: sum(row["status"] == status for row in rows)
              for status in ("PASS", "FAIL", "UNKNOWN")}
    overall = "FAIL" if counts["FAIL"] else "UNKNOWN" if counts["UNKNOWN"] else "PASS"
    return {"status": overall, "field_map": field_map, "manual_limits": manual_limits,
            "counts": counts, "rows": rows}


def _field_at(view, network, side, layer, field_mode):
    network = network or {}
    layers = network.get("layers") or []
    if layer is not None:
        selected = next((field for field in layers if field.get("name") == layer), None)
        field = selected or {"status": "unavailable", "reason": f"No modeled field on {layer}"}
        return field, "layered_board_model", f"{layer} layer model"
    if field_mode != "junction":
        if layers:
            field = layers[0 if side == "top" else -1]
            return field, "layered_board_model", field["name"] + " layer model"
        if network.get("board_field"):
            return network["board_field"], "thin_sheet_board_model", "thin-sheet board model"
    field = view.get("fields_by_side", {}).get(side) or view.get("field", {})
    return field, "component_junction_interpolation", (
        "steady screening junction interpolation" if network.get("display_time_s") is not None
        else "junction interpolation")


def _sample_field(field, x, y):
    xs, ys, values = (field.get("x_centers_mm", []), field.get("y_centers_mm", []),
                      field.get("values_c", []))
    if field.get("status", "available") != "available" or not xs or not ys or not values:
        return {"field_reason": field.get("reason") or "No supported thermal field at this position"}

    def locate(axis, coordinate, centers):
        edges = field.get(axis + "_edges_mm")
        if edges and len(edges) == len(centers)+1:
            index = len(centers)-1 if coordinate == edges[-1] else bisect_right(edges, coordinate)-1
            return (index if 0 <= index < len(centers) else None), edges
        return min(range(len(centers)), key=lambda i: abs(centers[i]-coordinate)), None

    if field.get("support_hull_mm"):
        from .thermal_board_view import _inside

        if not _inside((x, y), field["support_hull_mm"]):
            return {"field_reason": "Outside the junction interpolation support"}
    i, xe = locate("x", x, xs)
    j, ye = locate("y", y, ys)
    if i is None or j is None or j >= len(values) or i >= len(values[j]):
        return {"field_reason": "Outside modeled cell coverage"}
    value = values[j][i]
    if value is None or not math.isfinite(float(value)):
        return {"field_reason": "Outside modeled or interpolated cell coverage"}
    return {"temperature_c": float(value), "cell_center_mm": [xs[i], ys[j]],
            "cell_bounds_mm": [xe[i], ye[j], xe[i+1], ye[j+1]] if xe is not None and ye is not None else None,
            "field_method": "containing cell" if xe is not None and ye is not None else "nearest sample"}


class ThermalProbeIndex:
    """Index saved drill contours and component IDs for repeated hover queries."""

    _bucket_mm = 2.

    def __init__(self, view):
        self.view = view
        self.components = {part["id"]: part for part in view.get("components", [])}
        self._drill_buckets = {}
        self._large_drills = []
        for drill in view.get("drills", []):
            ring = drill["contour_mm"]
            if not ring:
                continue
            xs, ys = zip(*ring)
            left, top = self._bucket(min(xs), min(ys))
            right, bottom = self._bucket(max(xs), max(ys))
            if (right-left+1)*(bottom-top+1) > 64:
                self._large_drills.append(drill)
                continue
            for i in range(left, right+1):
                for j in range(top, bottom+1):
                    self._drill_buckets.setdefault((i, j), []).append(drill)

    def _bucket(self, x, y):
        return math.floor(x / self._bucket_mm), math.floor(y / self._bucket_mm)

    def nearby_drills(self, x, y):
        from itertools import chain

        return chain(self._drill_buckets.get(self._bucket(x, y), ()), self._large_drills)


def _inside_board(view, x, y, index):
    from .thermal_board_view import _on_board, _inside

    drills = index.nearby_drills(x, y) if index is not None and index.view is view else view.get("drills", [])
    return (view.get("outline_status") == "valid"
            and _on_board((x, y), view.get("outline", []))
            and not any(_inside((x,y), drill["contour_mm"]) for drill in drills))


def _board_readout(view, network, x, y, side, layer, field_mode, index=None):
    x, y = float(x), float(y)
    if side not in ("top", "bottom") or not all(map(math.isfinite, (x, y))):
        raise ValueError("Probe needs finite coordinates and a top/bottom side.")
    if layer is not None and (not isinstance(layer, str) or not layer.strip()):
        raise ValueError("Probe layer must be a nonempty layer name.")
    if field_mode not in ("auto", "junction") or (field_mode == "junction" and layer is not None):
        raise ValueError("Probe field mode must be auto or junction, with layer selection in auto mode.")
    on_board = _inside_board(view, x, y, index)
    result = {"x_mm": x, "y_mm": y, "side": side, "on_board": on_board,
              "temperature_c": None, "field_source": None, "field_layer": layer,
              "field_z_mm": None, "field_method": None, "field_reason": None,
              "field_kind": None, "cell_center_mm": None, "cell_bounds_mm": None,
              "display_time_s": (network or {}).get("display_time_s")}
    if not on_board:
        result["field_reason"] = "Outside a verified board outline or inside a drilled void"
        return result
    field, source, label = _field_at(view, network, side, layer, field_mode)
    result.update(field_source=label, field_kind=source,
                  field_layer=field.get("name", layer), field_z_mm=field.get("z_mm"))
    result.update(_sample_field(field, x, y))
    return result


def sample_probes(view, network, definitions, *, index=None):
    """Sample the named or visible field and retain the original probe location."""
    definitions = list(definitions or [])
    if len(definitions) > 256:
        raise ValueError("At most 256 thermal probes are supported.")
    labels = set()
    rows = []
    for number, probe in enumerate(definitions, 1):
        if not isinstance(probe, dict):
            raise ValueError("Each probe must be an object with x_mm, y_mm and side.")
        label = str(probe.get("label") or f"P{number}").strip()
        side = str(probe.get("side", "top")).lower()
        if not label or label in labels:
            raise ValueError("Probe labels must be nonempty and unique.")
        labels.add(label)
        try:
            x, y = float(probe["x_mm"]), float(probe["y_mm"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Probe x_mm and y_mm must be finite numbers.") from exc
        layer, mode = probe.get("layer"), probe.get("field_mode", "auto")
        field = _board_readout(view, network, x, y, side, layer, mode, index)
        rows.append({"label": label, "x_mm": x, "y_mm": y, "side": side,
                     "layer": layer, "field_mode": mode,
                     "temperature_c": field["temperature_c"],
                     "status": "ESTIMATE" if field["temperature_c"] is not None else "UNKNOWN",
                     "source": field["field_kind"], "field_layer": field["field_layer"],
                     "field_z_mm": field["field_z_mm"], "method": field["field_method"],
                     "cell_center_mm": field["cell_center_mm"], "cell_bounds_mm": field["cell_bounds_mm"],
                     "display_time_s": field["display_time_s"], "reason": field["field_reason"]})
    return rows


def _component_details(part, network, limits):
    reference = part["reference"]
    network = network or {}
    model = next((row for row in network.get("components", []) if row["reference"] == reference), None)
    results = model if model is not None else part
    resistance = None if results.get("package_contacts") else results.get("resistance_k_per_w")
    check = next((row for row in (limits or {}).get("rows", []) if row["reference"] == reference), None)
    return {"reference": reference, "id": part["id"], "side": part.get("side"),
            "value": part.get("value"), "position_mm": part.get("position_mm"),
            "power_w": results.get("power_w"),
            "junction_c": results.get("junction_c"),
            "screening_junction_c": part.get("junction_c") if "display_time_s" not in network else None,
            "model_junction_c": model.get("junction_c") if model is not None else None,
            "body_c": results.get("body_c") if "body_c" in results else
                results.get("component_temperature_c") if results.get("temperature_kind") == "body" else None,
            "board_site_c": results.get("board_site_c"), "sink_c": results.get("sink_c"),
            "step_face_c": (results.get("step_package") or {}).get("face_temperature_c"),
            "source_peak_c": results.get("source_peak_c"), "heat_path": results.get("heat_path"),
            "resistance_k_per_w": resistance,
            "component_model": results.get("component_model") or results.get("junction_model"),
            "temperature_kind": results.get("temperature_kind"),
            "limit_status": frame_limit_status(check, results.get("junction_c")) if check else None,
            "minimum_c": check.get("minimum_c") if check else None,
            "maximum_c": check.get("maximum_c") if check else None,
            "issues": list(part.get("issues", [])),
            "display_time_s": network.get("display_time_s")}


def component_context(view, network, reference, *, limits=None):
    """Return temperatures and setup evidence for an exact footprint reference."""
    part = next((item for item in view.get("components", []) if item.get("reference") == reference), None)
    return _component_details(part, network, limits) if part else None


def cursor_readout(view, network, x_mm, y_mm, side, *,
                   layer=None, component_id=None, limits=None, field_mode="auto", pick_component=True,
                   index=None):
    """Inspect the sampled board cell and optionally the exact rendered part."""
    if index is not None and index.view is not view:
        index = None
    output = _board_readout(view, network, x_mm, y_mm, side, layer, field_mode, index)
    output.update(reference=None, component_id=None, junction_c=None, model_junction_c=None, component=None)
    if component_id is not None:
        part = (index.components.get(component_id) if index is not None else
                next((row for row in view.get("components", []) if row.get("id") == component_id), None))
    else:
        part = None
        if pick_component and output["on_board"]:
            x, y = output["x_mm"], output["y_mm"]
            nearest = math.inf
            for candidate in view.get("components", []):
                if candidate.get("side") != side or not candidate.get("position_mm"):
                    continue
                px, py = candidate["position_mm"]
                distance = (x-px)**2+(y-py)**2
                bbox = candidate.get("bbox_mm")
                hit = (bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]) if bbox and len(bbox) == 4 else distance <= 1.
                if hit and distance < nearest:
                    nearest, part = distance, candidate
    if part:
        details = _component_details(part, network, limits)
        output.update(reference=details["reference"], component_id=details["id"],
                      junction_c=(details["junction_c"] if details["display_time_s"] is not None else part.get("junction_c")),
                      model_junction_c=details["model_junction_c"],
                      component=details)
    return output


def cursor_text(info):
    """Readable two-line hover status shared by the two native workspaces."""
    side = info["side"].title()
    if info.get("display_time_s") is not None:
        side += f" · t {info['display_time_s']:.4g} s"
    if info["temperature_c"] is None:
        field = info["field_reason"]
        if info.get("field_source"):
            field = info["field_source"] + " · " + field
    else:
        field = f"{info['field_source']} {info['temperature_c']:.2f} °C · {info['field_method']}"
        if info.get("cell_center_mm"):
            x, y = info["cell_center_mm"]
            field += f" ({x:.2f}, {y:.2f} mm)"
    text = f"{side} · X {info['x_mm']:.2f} mm · Y {info['y_mm']:.2f} mm · {field}"
    part = info.get("component")
    if part is None:
        return text
    identity = part["reference"] + (" " + part["value"] if part.get("value") else "")
    details = [identity, part["side"] or "side unknown"]
    for name, label, unit in (("power_w","P","W"),("junction_c","Tj","°C"),("body_c","body","°C"),
                              ("step_face_c","STEP face","°C"),("board_site_c","board contact","°C"),
                              ("sink_c","sink","°C")):
        if part.get(name) is not None:
            details.append(f"{label} {part[name]:.3g} {unit}")
    if part["junction_c"] is None:
        details.append("Tj unknown")
    if part.get("heat_path"):
        details.append(str(part["heat_path"]))
    if part.get("resistance_k_per_w") is not None:
        details.append(f"Rθ {part['resistance_k_per_w']:.3g} K/W")
    if part.get("limit_status"):
        details.append("Tj limit " + part["limit_status"])
    return text + "\n" + " · ".join(details)


def board_point_from_3d(axes, pixel_x, pixel_y, board_z_mm):
    """Intersect a Matplotlib screen ray with the saved board's XY plane.

    Return None for an edge-on ray. This is a viewing projection only; no PCB
    geometry is transformed or rewritten. Coordinates and plane height use mm.
    """
    import numpy as np
    from mpl_toolkits.mplot3d import proj3d

    px, py = axes.transData.inverted().transform((pixel_x, pixel_y))
    inverse = np.linalg.inv(axes.get_proj())
    near = np.asarray(proj3d.inv_transform(px, py, -1., inverse), dtype=float).reshape(3)
    far = np.asarray(proj3d.inv_transform(px, py, 1., inverse), dtype=float).reshape(3)
    direction = far - near
    if not np.all(np.isfinite(direction)) or abs(direction[2]) < 1e-10:
        return None
    point = near + direction * ((board_z_mm - near[2]) / direction[2])
    return (float(point[0]), float(point[1])) if np.all(np.isfinite(point)) else None


def transient_frame_network(network, index):
    """Return a display-only network for a stored time frame, without mutation."""
    import copy
    transient = network.get('transient') or {}
    frame = transient['frames'][index]
    spatial = transient['spatial_index']; temperatures = frame['temperatures_c']
    result = copy.deepcopy({key:value for key,value in network.items() if key != "transient"})
    cells = spatial['cells']; count = spatial['active_cells_per_layer']
    nx, ny = len(spatial['x_centers_mm']), len(spatial['y_centers_mm'])
    for layer_index, layer in enumerate(result['layers']):
        values = [[None for _ in range(nx)] for _ in range(ny)]
        for cell_index, (i,j) in enumerate(cells):
            values[j][i] = temperatures[layer_index*count+cell_index]
        layer['values_c'] = values
        known=[value for row in values for value in row if value is not None]
        layer['sampled_min_c']=min(known) if known else None
        layer['sampled_max_c']=max(known) if known else None
    result['display_time_s'] = frame['time_s']
    schedules=transient.get('power_schedules',{})
    def multiplier(identity):
        points=schedules.get(identity)
        if not points:return 1.
        if transient.get('schedule_interpolation','linear')=='step':
            import bisect
            return points[max(0,bisect.bisect_right([p[0] for p in points],frame['time_s'])-1)][1]
        import numpy as np
        return float(np.interp(frame['time_s'],[p[0] for p in points],[p[1] for p in points]))
    originals={row['reference']:row for row in result.get('components',[])}
    components=[]
    for definition in transient.get('components',[]):
        reference=definition['reference'];row=originals.get(reference,{'reference':reference})
        contact=sum(temperatures[node]*weight for node,weight in definition['nodes'])
        points=schedules.get(reference)
        if points:
            if transient.get('schedule_interpolation','linear')=='step':
                import bisect
                scale=points[max(0,bisect.bisect_right([p[0] for p in points],frame['time_s'])-1)][1]
            else:
                import numpy as np
                scale=float(np.interp(frame['time_s'],[point[0] for point in points],[point[1] for point in points]))
        else:scale=1.
        power=definition['power_w']*scale;resistance=definition.get('junction_resistance_k_per_w')
        row.update(board_site_c=None if row.get('heat_path') == 'heatsink' else contact,power_w=power)
        row['source_peak_c']=max(temperatures[node] for node,_ in definition['nodes'])
        row.pop('source_peak_cell',None)
        row['junction_peak_proxy_c']=None
        if definition.get('storage_node') is not None:
            value=temperatures[definition['storage_node']];kind=definition['temperature_kind']
            physical=definition.get('package_contacts',[])
            if physical:
                import copy
                physical=copy.deepcopy(physical)
                for path in physical:
                    path['board_face_c']=sum(temperatures[node]*weight for node,weight in path['nodes'])
                    path['package_c']=value
                    scale=multiplier(path.get('joule_source_id'))
                    conduction=(value-path['board_face_c'])/path['thermal_resistance_k_per_w']
                    path['heat_flow_from_package_w']=conduction-path.get('joule_into_package_w',0)*scale
                    path['heat_flow_to_board_w']=conduction+path.get('joule_into_board_w',0)*scale
                    if path.get('electrical_joule_heat_w') is not None:
                        path['electrical_joule_heat_w']*=scale
                row['package_contacts']=physical
                contact_heat=sum(path['heat_flow_from_package_w'] for path in physical)
            else:
                contact_heat=(value-contact)/definition['resistance_k_per_w']
            row.update(component_temperature_c=value,temperature_kind=kind,
                       body_c=value if kind=='body' else None,
                       junction_c=value if kind=='junction' else None,
                       contact_heat_w=contact_heat,
                       junction_model='Explicit lumped '+kind+' RC node; no internal solid gradient')
            if definition.get('exposed_area_mm2') is not None:
                area=definition['exposed_area_mm2']*1e-6;ambient=result['ambient_c']
                row['convection_w']=area*definition['h_w_m2k']*(value-ambient)
                row['radiation_w']=area*definition['emissivity']*5.670374419e-8*((value+273.15)**4-(ambient+273.15)**4)
        else:
            row.update(junction_c=None if resistance is None else contact+power*resistance,
                       resistance_k_per_w=resistance,
                       junction_model='Massless package offset from transient contact; no die heat capacity')
        row['sink_c']=contact if row.get('heat_path') == 'heatsink' or row.get('sink_c') is not None else None
        components.append(row)
    result['components']=components
    if result.get('package_conduction'):
        result['package_conduction']=[path for row in components for path in row.get('package_contacts',[])]
    result['heat_balance_meaning']='Steady-state reference balance; frame heat storage and interval balances are in transient.energy_balance.'
    return result


def frame_view(view, network):
    """Copy footprint annotations to the selected result time without stale Tj."""
    import copy
    result={**view,"components":[dict(part) for part in view.get("components",[])]}
    if 'display_time_s' not in (network or {}):return result
    components={row['reference']:row for row in network.get('components',[])}
    for part in result.get('components',[]):
        row=components.get(part['reference'],{})
        part.update(junction_c=row.get('junction_c'),power_w=row.get('power_w'),solved=row.get('junction_c') is not None,
                    component_temperature_c=row.get('component_temperature_c'),temperature_kind=row.get('temperature_kind'))
    return result


def frame_limit_status(row, temperature):
    """Re-evaluate already parsed bounds against the selected time's junction."""
    if temperature is None or row.get('issues') and row.get('status')=='UNKNOWN':return 'UNKNOWN'
    low,high=row.get('minimum_c'),row.get('maximum_c')
    if low is None and high is None:return 'UNKNOWN'
    if low is not None and high is not None and low>high:return 'UNKNOWN'
    return 'FAIL' if (low is not None and temperature<low or high is not None and temperature>high) else 'PASS'

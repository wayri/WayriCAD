"""Projected coupled-trace sections and bounded two-barrel transition estimates."""
from __future__ import annotations

from collections import defaultdict
import math

from .copper_path import IU, ground_name, point, via_layers
from .diff_pairs import find_mate
from .emerge_lines import ETA0, edge_coupled_stripline, stripline
from .rlc_model import C_LIGHT, EPS0, MU0
from wayricad_runtime.project_routing_intent import profile_reference_matches, reference_preference


def microstrip_odd_mode(width, gap, height, er, copper=0.):
    """Quasi-static Kirschning–Jansen odd mode with finite foil, open air above."""
    u, g, t = width / height, gap / height, copper / height
    if not .1 <= u <= 10 or not .1 <= g <= 10 or not 1 <= er <= 18:
        raise ValueError("Coupled microstrip geometry is outside the supported model range.")
    if not 0 <= t <= min(.25, .3 * u, .3 * g):
        raise ValueError("Microstrip foil exceeds one quarter of dielectric height or 30% of width/gap.")

    # The uncoupled, zero-thickness line sets the normalization. The finite
    # coupon uses different effective widths for odd and even field solutions.
    strip_factor = 6 + (math.tau - 6) * math.exp(-(30.666 / u)**.7528)
    z_air = ETA0 / math.tau * math.log(strip_factor / u + math.hypot(1, 2 / u))
    a = 1 + math.log((u**4 + (u / 52)**2) / (u**4 + .432)) / 49 + math.log1p((u / 18.1)**3) / 18.7
    b = .564 * ((er - .9) / (er + 3))**.053
    dielectric_floor = (er + 1) / 2
    single_er = dielectric_floor + (er - 1) / 2 * (1 + 10 / u)**(-a * b)
    even_u = odd_u = u
    if t:
        transition = 1 / (1 + math.exp(-100 * (u - 1 / math.tau)))
        broadening = 1.25 * t / math.pi * (1 + math.log((2 + (2 * math.tau * u - 2) * transition) / t))
        coupled_extra = t / (g * er)
        even_u = u + broadening * (1 - .5 * math.exp(-.69 * broadening / coupled_extra))
        odd_u = even_u + coupled_extra
    odd_b = .747 * er / (.15 + er)
    odd_c = odd_b - (odd_b - .207) * math.exp(-.414 * odd_u)
    odd_d = .593 + .694 * math.exp(-.562 * odd_u)
    fill = math.exp(-odd_c * g**odd_d) - (2 * math.log(2) / math.pi) * t / math.sqrt(odd_u)
    odd_a = .7287 * (single_er - dielectric_floor) * -math.expm1(-.179 * odd_u)
    effective_er = single_er + (dielectric_floor + odd_a - single_er) * fill

    q1 = .8695 * even_u**.194
    q2 = 1 + .7519 * g + .189 * g**2.31
    q3 = .1975 + (16.6 + (8.4 / g)**6)**-.387 + math.log(g**10 / (1 + (g / 3.4)**10)) / 241
    q4 = 2 * q1 / (q2 * (math.exp(-g) * even_u**q3 + (2 - math.exp(-g)) * even_u**-q3))
    q5 = 1.794 + 1.14 * math.log1p(.638 / (g + .517 * g**2.43))
    q6 = .2305 + math.log(g**10 / (1 + (g / 5.8)**10)) / 281.3 + math.log1p(.598 * g**1.154) / 5.1
    q7 = (10 + 190 * g**2) / (1 + 82.3 * g**3)
    q8 = math.exp(-6.5 - .95 * math.log(g) - (g / .15)**5)
    q9 = math.log(q7) * (q8 + 1 / 16.5)
    q10 = q4 - q5 / q2 * odd_u**(q6 * odd_u**-q9)
    impedance = z_air / (1 - z_air * q10 / ETA0) / math.sqrt(effective_er)
    if not math.isfinite(impedance) or impedance <= 0 or not 1 <= effective_er <= er:
        raise ValueError("Coupled microstrip modal parameters are outside the physical range.")
    return impedance, effective_er


def stripline_odd_mode(width, gap, plane_spacing, copper, er):
    """Cohn static edge-coupled stripline with a bounded finite-thickness correction."""
    thin_odd = edge_coupled_stripline(width, gap, plane_spacing, er) / 2
    if copper == 0:
        return thin_odd
    ratio = copper / plane_spacing
    if not 0 < ratio <= .25 or width / (plane_spacing - copper) < .35 or gap < copper:
        raise ValueError("Finite stripline needs t/b ≤ 0.25, w/(b−t) ≥ 0.35 and gap ≥ t.")
    # One-edge capacitance normalized by dielectric permittivity, Cohn (1954).
    offset = ratio / (1 - ratio)
    fringe_thin = 2 * math.log(2) / math.pi
    fringe = (2 * (1 + offset) * math.log(2 + offset)
              - offset * math.log(offset * (2 + offset))) / math.pi
    eta = ETA0 / math.sqrt(er)
    # Two ground faces and two free edges contribute to the isolated strip.
    isolated_delta = 2 / eta * (2 * width / plane_spacing * offset + fringe - fringe_thin)
    if gap >= 5 * copper:
        thin_single = stripline(width, plane_spacing, 0., er)[0]
        odd_admittance = (1 / thin_single + isolated_delta
                          + fringe / fringe_thin * (1 / thin_odd - 1 / thin_single))
    else:
        # Cohn (1955), close-gap edge coupling replaces the free-edge term.
        odd_admittance = 1 / thin_odd + isolated_delta + 2 / eta * (copper / gap - fringe + fringe_thin)
    if not math.isfinite(odd_admittance) or odd_admittance <= 0:
        raise ValueError("Finite stripline modal parameters are outside the physical range.")
    return 1 / odd_admittance


def two_barrel_model(length, spacing, barrel_diameter, er, frequency_mhz):
    """External TEM terms for uniform parallel round barrels in a dielectric."""
    if not all(math.isfinite(v) and v > 0 for v in (length, spacing, barrel_diameter, er)):
        raise ValueError("Barrel geometry and dielectric must be positive and finite.")
    if spacing <= barrel_diameter or length < 3 * spacing:
        raise ValueError("The two-barrel model needs separated barrels and at least three spacings of common length.")
    meters = length / 1000
    if frequency_mhz * 1e6 * meters * math.sqrt(er) / C_LIGHT > .1:
        raise ValueError("The barrel is longer than a tenth of a wavelength at this frequency.")
    shape = math.acosh(spacing / barrel_diameter)
    return dict(external_loop_inductance_nh=MU0 / math.pi * shape * meters * 1e9,
                interbarrel_capacitance_pf=math.pi * EPS0 * er / shape * meters * 1e12,
                barrel_characteristic_impedance_ohm=math.sqrt(MU0 / (EPS0 * er)) / math.pi * shape)


def review_path(engine, path, frequency, reference="Auto", mate_net=None, mate_pads=None):
    """Attach optional local RF estimates without changing qualified path totals."""
    geometry = engine._geometry()
    path.via_transition_models = _via_models(geometry, path, frequency, reference)
    if mate_net is None:
        mate_net = find_mate(path.net_name, engine.net_names())
    if not mate_net or mate_net == path.net_name:
        return None
    starts = geometry.pads(mate_net)
    if mate_pads is None:
        # A uniquely routed two-terminal mate is the only inferred path.
        mates = list(starts)
        if len(mates) != 2 or any(len(items) != 1 for items in starts.values()):
            path.differential_pair = dict(mate_net=mate_net, status="unavailable", sections=[],
                                          reason="Select mate endpoints explicitly in the CLI for this topology.")
            return None
        mate_pads = tuple(sorted(mates))
    mate = engine.measure(mate_net, *mate_pads, frequency, reference, saved_snapshot=True)
    path.differential_pair = _pair_model(engine._geometry(), path, mate, frequency, reference)
    return mate


def _is_unambiguous(path):
    return path.status in ("ok", "partial") and not any(
        path.route_topology.get(key) for key in ("branched", "alternate_paths"))


def _parallel_overlap(a, b):
    px, py = a["start_mm"]
    qx, qy = a["end_mm"]
    length = math.hypot(qx - px, qy - py)
    if length <= .002:
        return None
    ux, uy = (qx - px) / length, (qy - py) / length
    def project(pos):
        x, y = pos[0] - px, pos[1] - py
        return x * ux + y * uy, -x * uy + y * ux
    (s0, t0), (s1, t1) = map(project, (b["start_mm"], b["end_mm"]))
    if abs(t1 - t0) > min(.002, .002 * abs(s1 - s0)):
        return None
    low, high = max(0., min(s0, s1)), min(length, max(s0, s1))
    if high - low < .01:
        return None
    separation = abs((t0 + t1) / 2)
    gap = separation - (a["width_mm"] + b["width_mm"]) / 2
    if gap <= .002 or separation > 10:
        return None
    offset = (t0 + t1) / 4
    ends = [(round((px + t * ux - offset * uy) * IU), round((py + t * uy + offset * ux) * IU))
            for t in (low, high)]
    mate_interval = sorted(((low - s0) / (s1 - s0), (high - s0) / (s1 - s0)))
    return ends, gap, separation, (low / length, high / length), mate_interval


def _has_other_copper(geometry, layer, roi, ignored):
    box = roi.BBox()
    polys = [row["poly"] for row in geometry.islands if row["layer"] == layer
             and box.Intersects(row["poly"].BBox())]
    items = list(geometry._lateral_drawings.get(layer, ()))
    items.extend(item for item in geometry.board.GetTracks() if item.IsOnLayer(layer))
    for footprint in geometry.board.GetFootprints():
        if box.Intersects(footprint.GetBoundingBox()):
            items.extend(pad for pad in footprint.Pads() if pad.IsOnLayer(layer))
            items.extend(shape for shape in footprint.GraphicalItems() if shape.IsOnLayer(layer)
                         and hasattr(shape, "TransformShapeToPolygon"))
    for item in items:
        if str(item.m_Uuid.AsString()) in ignored or not box.Intersects(item.GetBoundingBox()):
            continue
        polygon = geometry.pcb.SHAPE_POLY_SET()
        try:
            item.TransformShapeToPolygon(polygon, layer, 0, 1000, geometry.pcb.ERROR_OUTSIDE)
        except (TypeError, RuntimeError):
            return True   # Geometry in range without an inspectable copper outline.
        polys.append(polygon)
    for polygon in polys:
        overlap = geometry.pcb.SHAPE_POLY_SET(polygon)
        overlap.BooleanIntersection(roi)
        if overlap.Area() > 4:
            return True
    return False


def _material(geometry, layers):
    stack = geometry.engine.stackup_layers()
    names = [row.name for row in stack]
    indices = [names.index(layer) for layer in layers]
    left, right = min(indices), max(indices)
    er = [row.relative_permittivity for row in stack[left+1:right] if not row.name.endswith(".Cu")]
    if not er or min(er) < 1 or not all(math.isfinite(v) for v in er) or max(er) - min(er) > .01 * min(er):
        raise ValueError("A homogeneous saved dielectric is required by this model.")
    return sum(er) / len(er)


def _straight_runs(path):
    """Combine adjacent, exactly collinear same-width copper into a uniform run."""
    runs = []
    previous = None
    for section in path.segments:
        if section.get("geometry") != "straight" or section["kind"] != "track":
            previous = None
            continue
        start, end = section["start_mm"], section["end_mm"]
        if (previous is not None and previous["layer"] == section["layer"]
                and previous["width_mm"] == section["width_mm"]
                and math.dist(previous["end_mm"], start) <= 2e-6):
            a, b = previous["start_mm"], previous["end_mm"]
            dx, dy = b[0] - a[0], b[1] - a[1]
            ex, ey = end[0] - start[0], end[1] - start[1]
            product = math.hypot(dx, dy) * math.hypot(ex, ey)
            if product and dx * ex + dy * ey > 0 and abs(dx * ey - dy * ex) < 5e-5 * product:
                previous["end_mm"] = end
                previous["item_uuids"].append(section["item_uuid"])
                continue
        previous = dict(section, item_uuids=[section["item_uuid"]])
        runs.append(previous)
    return runs


def _pair_model(geometry, path, mate, frequency, reference):
    report = dict(mate_net=mate.net_name, primary_pads=[path.start_pad, path.end_pad],
                  mate_pads=[mate.start_pad, mate.end_pad], sections=[], status="unavailable",
                  scope="Local quasi-static odd-mode estimate of straight pair overlap")
    if not _is_unambiguous(path) or not _is_unambiguous(mate):
        report["reason"] = "Both routed paths must be connected and unbranched."
        return report
    report["length_skew_mm"] = abs(path.length_mm - mate.length_mm)
    a_rows, b_rows = _straight_runs(path), _straight_runs(mate)
    if len(a_rows) * len(b_rows) > 50000:
        report["reason"] = "Pair matching exceeds the 50,000 projected-section comparison budget."
        return report
    layer_map = {geometry.engine._layer_name(l): l for l in geometry.layers}
    candidates = []
    intervals = (defaultdict(list), defaultdict(list))
    for i, a in enumerate(a_rows):
        for j, b in enumerate(b_rows):
            if a["layer"] != b["layer"]:
                continue
            if (overlap := _parallel_overlap(a, b)) is None:
                continue
            key = len(candidates)
            candidates.append((a, b, overlap))
            intervals[0][i].append((*overlap[3], key))
            intervals[1][j].append((*overlap[4], key))
    if len(candidates) > 128:
        report["reason"] = "Pair matching exceeds the 128 overlap model budget."
        return report
    ambiguous = set()
    for index in intervals:
        for ranges in index.values():
            previous_end, previous_key = -1, None
            for start, end, key in sorted(ranges):
                if start < previous_end - 1e-8:
                    ambiguous.update((key, previous_key))
                if end > previous_end:
                    previous_end, previous_key = end, key
    for index, (a, b, overlap) in enumerate(candidates):
        ends, gap, separation, _, _ = overlap
        length = math.dist(*ends) / IU
        layer = layer_map[a["layer"]]
        width = a["width_mm"]
        row = dict(layer=a["layer"], item_uuids=[*a["item_uuids"], *b["item_uuids"]], gap_mm=gap,
                   overlap_length_mm=length, differential_impedance_ohm=None, status="unavailable",
                   centerline_mm=[[coordinate / IU for coordinate in end] for end in ends])
        report["sections"].append(row)
        try:
            if index in ambiguous:
                raise ValueError("Several route sections overlap this span. Pair assignment is ambiguous.")
            if abs(width - b["width_mm"]) > 1e-6:
                raise ValueError("Equal-width conductors are required.")
            if a.get("copper_thickness_source") != "saved_stackup":
                raise ValueError("Saved copper thickness is required.")
            primary = getattr(path, 'routing_intent', {})
            secondary = getattr(mate, 'routing_intent', {})
            preferred = reference_preference(primary, a['layer'], reference)
            other = reference_preference(secondary, b['layer'], reference)
            if preferred and other and set(preferred) != set(other):
                raise ValueError('The two KiCad tuning profiles declare different reference planes.')
            if preferred or other:
                row['declared_reference_layers'] = list(preferred or other)
                refs = profile_reference_matches(geometry, layer, *ends, separation+width, path.net_name, preferred or other)
            else:
                refs = geometry.reference(layer, *ends, separation + width, "Auto", path.net_name, all_matches=True)
            outer = layer in (geometry.layers[0], geometry.layers[-1])
            count = 1 if outer else 2
            if (len(refs) != count or len({ref[3]["net"] for ref in refs}) != 1
                    or refs[0][3]["net"] == mate.net_name
                    or reference not in ("Auto", "", None) and reference not in {ref[1] for ref in refs}):
                raise ValueError("Continuous common named-ground reference fill is missing across the pair.")
            heights = [ref[0] for ref in refs]
            height = min(heights)
            if height <= 0 or max(heights) > 1.01 * height:
                raise ValueError("Saved, centered reference spacing is required.")
            names = [ref[1] for ref in refs]
            er = _material(geometry, names + [a["layer"]])
            copper = a["copper_thickness_mm"]
            if length < 3 * height:
                raise ValueError("Paired overlap is too short relative to dielectric height.")
            transverse_m = max(sum(heights), separation + width) / 1000
            if frequency * 1e6 * transverse_m * math.sqrt(er) / C_LIGHT > .1:
                raise ValueError("Pair cross section exceeds a tenth of a wavelength in the saved dielectric.")
            # Inspect the uniform interior. Adjacent turns and pad launches are
            # outside the claimed model, including the trimmed end regions.
            margin = min(height, length / 4)
            a_xy, b_xy = ends
            trim = [(round(a_xy[k] + (b_xy[k] - a_xy[k]) * margin / length),
                     round(b_xy[k] - (b_xy[k] - a_xy[k]) * margin / length)) for k in (0, 1)]
            interior = list(zip(*trim))
            roi = geometry.corridor(*interior, separation + width + 6 * height)
            if _has_other_copper(geometry, layer, roi, row["item_uuids"]):
                raise ValueError("Nearby copper within three dielectric heights needs an explicit field model.")
            if outer:
                odd, effective_er = microstrip_odd_mode(width, gap, height, er, copper)
                model = "Kirschning–Jansen coupled microstrip with finite foil"
            else:
                odd, effective_er = stripline_odd_mode(width, gap, sum(heights) + copper, copper, er), er
                model = "Cohn centered edge-coupled stripline with finite copper thickness"
            row.update(status="estimated", differential_impedance_ohm=2 * odd, odd_mode_ohm=odd,
                       odd_mode_effective_er=effective_er, model=model, reference_layers=names,
                       reference_net=refs[0][3]["net"], relative_permittivity=er,
                       copper_thickness_mm=copper, dielectric_heights_mm=heights,
                       modeled_length_mm=length - 2 * margin)
            contexts = [ctx for ctx in (primary, secondary) if ctx.get('profile_type') == 'differential']
            targets = {ctx['target_impedance_ohm'] for ctx in contexts if ctx.get('target_impedance_ohm')}
            gaps = {desired_gap for ctx in contexts if (desired_gap := ctx.get('layers', {}).get(a['layer'], {}).get('gap_mm'))}
            if len(targets) == 1:
                target = next(iter(targets))
                row.update(target_impedance_ohm=target, impedance_delta_percent=(2*odd-target)/target*100)
            if len(gaps) == 1:
                target_gap = next(iter(gaps))
                row.update(preferred_gap_mm=target_gap, gap_delta_mm=row['gap_mm']-target_gap)
        except ValueError as error:
            row["reason"] = str(error)
    modeled = [row for row in report["sections"] if row["status"] == "estimated"]
    if modeled:
        impedance = [row["differential_impedance_ohm"] for row in modeled]
        report.update(status="partial", modeled_length_mm=sum(row["modeled_length_mm"] for row in modeled),
                      impedance_range_ohm=[min(impedance), max(impedance)])
    else:
        report["reason"] = "No paired section meets the supported line and reference conditions."
    return report


def _local_plane(geometry, track, origin, trace_layer, reference):
    """Sample the routed lead away from the signal antipad and retain its island."""
    ends = [tuple(round(value * IU) for value in track[key]) for key in ("start_mm", "end_mm")]
    near, far = sorted(ends, key=lambda end: math.dist(end, origin))
    if math.dist(near, origin) > 10:
        raise ValueError("The straight lead does not meet the via center.")
    length = math.dist(near, far)
    distance = max(.2, track["width_mm"]) * IU
    if length < 2 * distance:
        raise ValueError("A longer straight routed lead is needed to check local reference coverage.")
    lead = tuple(tuple(round(v + (w - v) * fraction / length) for v, w in zip(near, far))
                 for fraction in (distance, min(3 * distance, length)))
    declared = track.get('declared_reference_layers', ())
    if reference in ('Auto', '', None) and declared:
        if len(declared) != 1:
            raise ValueError('This via model needs one declared reference on each routed lead.')
        reference = declared[0]
    matches = geometry.reference(trace_layer, *lead, track["width_mm"], reference, track.get("net", ""),
                                 all_matches=True)
    if len(matches) != 1 or not ground_name(matches[0][3]["net"]):
        raise ValueError("Each routed lead needs one verified local named-ground reference island.")
    return matches[0]


def _via_models(geometry, path, frequency, reference):
    sections = path.segments
    if not any(row["kind"] == "via" for row in sections):
        return []
    tracks = [(str(item.m_Uuid.AsString()), item) for item in geometry.board.GetTracks()
              if isinstance(item, geometry.pcb.PCB_VIA)]
    stack = {geometry.engine._layer_name(layer): layer for layer in geometry.layers}
    barrel_by_id = dict(tracks)
    reports = []
    for index, section in enumerate(sections):
        if section["kind"] != "via":
            continue
        identity = section["item_uuid"]
        row = dict(item_uuid=identity, start_layer=section["layer"], end_layer=section["end_layer"],
                   status="unavailable", external_loop_inductance_nh=None, interbarrel_capacitance_pf=None,
                   antipad_capacitance_pf=None)
        reports.append(row)
        try:
            adjacent = sections[index - 1] if index else {}, sections[index + 1] if index + 1 < len(sections) else {}
            model = section["via_geometry"]
            if (not _is_unambiguous(path) or model.get("remaining_barrel") or model.get("via_type") == "microvia"
                    or not all(adj.get("kind") == "track" and adj.get("geometry") == "straight"
                               for adj in adjacent)):
                raise ValueError("An unbranched full barrel with straight routed leads is required.")
            via = barrel_by_id[identity]
            physical = via_layers(via, geometry.layers)
            origin = point(via.GetPosition())
            local = [_local_plane(geometry, dict(track, net=path.net_name), origin, stack[track["layer"]], reference)
                     for track in adjacent]
            (_, ref_a, _, island_a), (_, ref_b, _, island_b) = local
            net_a = island_a["net"]
            if ref_a == ref_b or net_a != island_b["net"]:
                raise ValueError("Both distinct reference planes must use the same named-ground net.")
            end_a, end_b = stack[ref_a], stack[ref_b]
            if end_a not in physical or end_b not in physical:
                raise ValueError("The saved reference planes must lie within the routed barrel.")
            drill = section["drill_mm"]
            length = geometry.engine.via_span_mm(end_a, end_b)
            er = _material(geometry, (ref_a, ref_b))
            connected = []
            for candidate_id, other in tracks:
                if other.GetNetname() != net_a or not math.isclose(
                        other.GetDrillValue() / IU, drill, abs_tol=1e-6, rel_tol=0.):
                    continue
                destination = point(other.GetPosition())
                spacing = math.dist(origin, destination) / IU
                if not drill < spacing <= length / 3:
                    continue
                try:
                    if via_layers(other, geometry.layers) != physical:
                        continue
                except ValueError:
                    continue
                covered = []
                for island, layer in ((island_a, end_a), (island_b, end_b)):
                    pad = geometry.pcb.SHAPE_POLY_SET()
                    if not other.IsOnLayer(layer):
                        continue
                    try:
                        other.TransformShapeToPolygon(pad, layer, 0, 1000, geometry.pcb.ERROR_INSIDE)
                    except (TypeError, RuntimeError):
                        continue
                    covered.append(pad.BBox().Intersects(island["poly"].BBox())
                                   and geometry.overlap(pad, island) > 1e-8)
                if len(covered) == 2 and all(covered):
                    connected.append((spacing, candidate_id))
            if len(connected) != 1:
                raise ValueError("A unique equal-span return via connected to both saved reference fills is required.")
            spacing, return_id = connected[0]
            terms = two_barrel_model(length, spacing, drill + 2 * section["plating_mm"], er, frequency)
            row.update(terms, status="estimate", return_via_uuid=return_id, return_net=net_a,
                       reference_layers=[ref_a, ref_b], spacing_mm=spacing, length_mm=length,
                       remaining_launch_and_end_effects="unavailable", relative_permittivity=er,
                       model="Homogeneous, equal-diameter two-wire TEM terms between reference planes")
        except (ValueError, KeyError) as error:
            row["reason"] = str(error)
    return reports

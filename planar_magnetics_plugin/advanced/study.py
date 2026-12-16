"""Reduced winding screens. No hardware approval or isolation inference."""
import math
import json
import hashlib
from .design import analysis, axisymmetric, solver, crosstalk, field_vectors, layout, check, positive


def dc(d, used, paths, current):
    mesh = dict(points_mm=[], triangles=[], triangle_thickness_mm=[], vias=[], lumped_branches=[])
    ends, starts, links = [], [], []
    w = d["width_mm"]
    for path in paths:
        for i, k in enumerate(path):
            a = used[k]
            n = len(mesh["points_mm"])
            # Unroll each constant-width spiral into an equivalent uniform strip.
            mesh["points_mm"].extend([[x, y, a["z"]] for x in (0, a["length"]) for y in (0, w)])
            mesh["triangles"].extend([[n, n+2, n+1], [n+1, n+2, n+3]])
            mesh["triangle_thickness_mm"].extend([a["t"]]*2)
            if not i:
                starts.extend([n, n+1])
                continue
            b = used[path[i-1]]
            terminals = dict(id=f"{path[i-1]}->{k}", top_nodes=[n-2, n-1], bottom_nodes=[n, n+1])
            dx, dy = [b["points"][-1][j]+b[c]-a["points"][0][j]-a[c] for j, c in enumerate("xy")]
            dz = abs(a["z"]-b["z"])
            aligned = math.hypot(dx, dy) < 1e-6
            if aligned and a["board"] == b["board"]:
                for barrel in range(d.get("via_count",1)):
                    entry=dict(terminals)
                    if barrel:
                        entry["id"]+=f"#{barrel+1}"
                    mesh["vias"].append(dict(**entry, length_mm=dz, drill_mm=d["drill_mm"],
                                         plating_mm=d["plating_mm"]))
                    if d.get("rod_mm"):
                        from .transfers import joint
                        mesh["lumped_branches"].append(dict(entry,id="rod:"+entry["id"],resistance_ohm=joint(d,dz)))
                kind = "via"
            else:
                kind = "pin" if aligned else "jumper"
                area = math.pi*d["pin_mm"]**2/4
                rho = 1.724e-8*(1+.00393*(d["temperature_C"]-20))
                resistance = rho*1000*(dz+math.hypot(dx, dy))/area + .002*d["contact_mohm"]
                mesh["lumped_branches"].append(dict(**terminals, resistance_ohm=resistance))
            links.append(dict(id=terminals["id"], kind=kind, span_mm=dz, lateral_mm=math.hypot(dx, dy)))
        ends.extend([n+2, n+3])
    r = solver.solve(mesh, starts, ends, sink_current=current, options={"temperature_c":d["temperature_C"]})
    for link in links:
        v = next(item for item in r["vias"]+r["components"] if item["id"] == link["id"])
        amps = v["current_A"]
        link.update(A=amps, W=amps**2*v["resistance_ohm"],
                    J_A_mm2=v.get("current_density_A_mm2", abs(amps)*4/(math.pi*d["pin_mm"]**2)))
        if link["kind"]=="via":
            barrels=[t for t in r["vias"] if t["id"].split("#")[0]==link["id"]]
            rods=[t for t in r["components"] if t["id"].split("#")[0]=="rod:"+link["id"]]
            link.update(rod_A=[t["current_A"] for t in rods],via_count=len(barrels),barrel_A=[t["current_A"] for t in barrels],
                        A=sum(t["current_A"] for t in barrels+rods),
                        W=sum(t["current_A"]**2*t["resistance_ohm"] for t in barrels+rods))
    currents = []
    offset = 0
    for path in paths:
        currents.append(math.hypot(*r["cell_J_A_mm2"][offset])*used[path[0]]["t"]*w)
        offset += 2*len(path)
    return dict(ohm=r["drop_over_current_ohm"], watts=r["total_power_W"], paths=paths,
                path_A=currents, contacts=links, balance_A=r["current_balance_error_A"],
                energy_error=r["energy_relative_error"])


def overlap(d, a, b, samples):
    if "steps" in a:
        from .routing import overlap_area
        return overlap_area(d,a,b)
    # Polar quadrature of the common area between spiral strips, ignoring edge fringing.
    w, pitch = d["width_mm"], d["width_mm"]+d["space_mm"]
    area = 0
    for j in range(samples):
        f = (j+.5)/samples
        for turn in range(min(a["turns"], b["turns"])):
            ra, rb = [d["diameter_mm"]/2-pitch*(turn+(1-f if t["mirrored"] else f)) for t in (a,b)]
            # Include overlap with the next turn of either spiral as well.
            for x, y in [(ra, rb)] + ([(ra-pitch, rb)] if turn+1<a["turns"] else []) + (
                    [(ra, rb-pitch)] if turn+1<b["turns"] else []):
                area += max(0, min(x,y)**2-(max(x,y)-w)**2)
    return math.pi*area/samples


def interfaces(d, used, layers):
    result = []
    for xy in sorted({(a["x"],a["y"]) for a in layers}):
        column = sorted((i for i in used if (used[i]["x"],used[i]["y"])==xy), key=lambda i:used[i]["z"])
        for i, j in zip(column,column[1:]):
            a,b = used[i],used[j]
            if a["name"] == b["name"]:
                continue
            dist = b["z"]-a["z"]-(a["t"]+b["t"])/2
            same = a["board"]==b["board"]
            medium = d["boards"][a["board"]] if same else d["separator"]
            check((same and j==i+1) or (not same and a["layer"]==d["boards"][a["board"]]["layers"]-1
                  and b["layer"]==0), "Mixed or skipped dielectric stack. Define adjacent facing layers.")
            positive(medium["er"], dist)
            limit = medium["limit_V_mm"]
            if limit is not None:
                positive(limit)
            area = overlap(d,a,b,256)
            pf = analysis.EPS0*1e9*medium["er"]*area/dist
            result.append(dict(layers=[i,j], material=medium["material"], gap_mm=dist, pF=pf,
                               area_mm2=area, field_V_mm=d["step_V"]/dist,
                               strength_ratio=None if limit is None else limit*dist/d["step_V"],
                               edge_mA=pf*d["step_V"]/d["rise_ns"]))
    return result


def study(d):
    return _evaluate(d,layout(d))


def _evaluate(d,geometry, *, screening=False):
    if d.get("drive")=="coupler":
        from .coupler import evaluate
        return evaluate(d,geometry)
    if d.get("drive")=="pulse":
        from .pulse import evaluate
        return evaluate(d,geometry)
    used, paths, layers = geometry
    from .loss import copper, select, ferrite
    from .routing import routed
    windings = {}
    if d.get("drive")=="forward" and len(paths)==2:
        positive(d["output_W"],d["output_V"],d["core"]["duty"])
        p,s = d["windings"]
        duty=d["core"]["duty"]
        target=d["step_V"]*duty*sum(s["turns"])/sum(p["turns"])
        check(math.isclose(target,d["output_V"],rel_tol=1e-5),
              f"Ideal forward voltage is {target:.4g} V. Check turns, duty or output voltage.")
        ramp=d.get("current_ramp_ns",0)*d["frequency_kHz"]*1e-6
        check(0<=ramp<min(duty,1-duty),"Current ramp exceeds the available pulse interval")
        pulse=math.sqrt(duty-ramp/3)
        rms=[d["output_W"]/d["step_V"]/duty*pulse, d["output_W"]/target*pulse]
    else:
        rms=[c["rms_A"] for c in d["windings"]]
    for coil in d["windings"]:
        name = coil["name"]
        windings[name] = dc(d, used, paths[name], rms[len(windings)])
        windings[name]["turns"] = sum(coil["turns"])
    first = next(iter(windings.values()))
    core = d["core"]
    options,metal=[],None
    if core:
        check(core.get("k") is None or core.get("AL_nH") is not None,
              "Supply a paired measured AL when specifying coupling")
    if d.get("auto_core"):
        check(core is not None, "Specify a pulse duty and a core profile")
        options=select(d,first["turns"])
        choice=next((item for item in options if not item["blockers"]),None)
        if choice:
            metal=ferrite(d,choice,first["turns"])
            metal["assembly"]=choice["name"]
            core=dict(core,area_mm2=choice["area_mm2"],AL_nH=core.get("AL_nH") or choice["AL_nH"])
        else:
            core=None
    if core is not None:
        positive(core["area_mm2"],core["duty"])
        check(core["duty"] <= 1, "Duty exceeds one")
        first["swing_mT"] = 1e6*d["step_V"]*core["duty"]/(first["turns"]*core["area_mm2"]*d["frequency_kHz"])
        check(core["k"] is None or core["AL_nH"] is not None, "Specify AL before using k")
        if core["AL_nH"] is not None:
            positive(core["AL_nH"])
            first["L_uH"] = first["turns"]**2*core["AL_nH"]/1000
            if core["k"] is not None:
                check(len(windings)==2 and 0 < core["k"] <= 1, "k needs a two-winding model and 0 < k ≤ 1")
                first["shorted_secondary_uH"] = first["L_uH"]*(1-core["k"]**2)
    if d["field_T"] is not None:
        check(d.get("shape","Circle")=="Circle","Uniform radial force currently requires circular turns")
        positive(d["field_T"])
        for name, coils in paths.items():
            # RMS force for a uniform radial field along all tangential turns.
            def active(a):
                return math.pi*a["turns"]*(d["diameter_mm"]-d["width_mm"]-
                                           a["turns"]*(d["width_mm"]+d["space_mm"]))
            windings[name]["force_N"] = d["field_T"]*.001*sum(
                amps*sum(active(used[k]) for k in path) for amps,path in zip(windings[name]["path_A"],coils))
    si = None
    if d["si_reference_mm"] is not None:
        positive(d["si_reference_mm"])
        candidates = [a for a in used.values() if a["turns"]>1]
        check(candidates, "Quick SI requires adjacent turns")
        a = candidates[0]
        er = d["boards"][a["board"]]["er"]
        modes = crosstalk.coupled_modes(d["width_mm"],d["space_mm"],d["si_reference_mm"],er,a["t"])
        length = a["length"]/a["turns"]
        step = crosstalk.matched_step(modes["z_even_ohm"],modes["z_odd_ohm"],
                                      length*math.sqrt(er)/299.792458,d["rise_ns"],d["step_V"])
        si = dict(winding=a["name"], parallel_mm=length, modes=modes, next_V=step["next_peak_v"])
    digest = hashlib.sha256(json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest()
    ac=copper(d,used,windings)
    if ac["harmonics"]>1:
        coarse=copper(dict(d,harmonics=ac["harmonics"]//2),used,windings)
        ac["half_grid_W"]=coarse["copper_W"]
        ac["harmonic_change"]=abs(ac["copper_W"]-coarse["copper_W"])/ac["copper_W"]
    if screening:
        return ac,metal,windings
    extra={}
    if (metal and metal["within_screen"] and d.get("drive")=="forward" and len(paths)==2
            and len(d["boards"])==1 and len(used)==len(layers) and d.get("harmonics",0)>1):
        from .coupled import coupled
        extra["coupled"]=coupled(d,used,windings,metal)
    return dict(**extra,core_options=options, ferrite=metal,ac=ac,routed=routed(d),
                air_reference=air_reference(d,used,paths), input_sha256=digest, windings=windings, interfaces=interfaces(d,used,layers),
                si_straight_reference=si, status="Screening only · run native DRC and check winding isolation")


def inspect_field(field):
    """Read Quick EMerge complex H samples without assigning them to a different design."""
    import numpy as np
    check(math.isfinite(field["z_mm"]) and 0<len(field["x_mm"])*len(field["y_mm"])<=500000,
          "Select a finite H plane with at most 500,000 samples")
    data = field_vectors.sample_vectors(field, "H magnitude", limit=len(field["x_mm"])*len(field["y_mm"]))
    check(len(data["magnitudes"])==len(field["x_mm"])*len(field["y_mm"]), "Missing H samples")
    quadrature = field_vectors.sample_vectors(field, "H magnitude", phase_deg=90,
                                               limit=len(data["magnitudes"]))
    norms = np.hypot(data["magnitudes"],quadrature["magnitudes"])
    i = np.argmax(norms)
    return dict(peak_sample_A_m=float(norms[i]), xyz_mm=data["positions"][i].tolist())

def air_reference(d, used, paths):
    """Uniform current blocks for contiguous coaxial coils. Refuse interleaved volumes."""
    if d.get("shape","Circle")!="Circle" or d["core"] or len(paths)>2 or len({(a["x"],a["y"]) for a in used.values()})!=1:
        return None
    volumes = []
    for branches in paths.values():
        group = [used[k] for path in branches for k in path]
        lo,hi = min(a["z"]-a["t"]/2 for a in group), max(a["z"]+a["t"]/2 for a in group)
        turns = max(a["turns"] for a in group)
        outer = d["diameter_mm"]/2
        volumes.append(dict(winding_inner_mm=outer-turns*(d["width_mm"]+d["space_mm"])-d["width_mm"],
                            winding_outer_mm=outer,winding_height_mm=hi-lo,z_offset_mm=(hi+lo)/2,
                            turns=sum(used[k]["turns"] for k in branches[0])))
    center = volumes[0].pop("z_offset_mm")
    if len(volumes)==2:
        volumes[1]["z_offset_mm"] -= center
        if abs(volumes[1]["z_offset_mm"]) <= sum(v["winding_height_mm"] for v in volumes)/2:
            return None
    samples = []
    for cells in (56,104):
        spec = axisymmetric.AxisymmetricSpec(**volumes[0], radial_cells=cells, axial_cells=2*cells)
        if len(volumes)==1:
            samples.append(dict(L_uH=axisymmetric.solve(spec)["inductance_h"]*1e6))
        else:
            model = axisymmetric.solve_coupled(spec,volumes[1])
            samples.append(dict(L_uH=model["L_matrix_H"][0][0]*1e6,k=model["k"],
                                leakage_uH=model["primary_short_circuit_leakage_H"]*1e6,
                                M_uH=model["mutual_H"]*1e6))
    return dict(coarse=samples[0],fine=samples[1],relative_change={
        key:abs(value-samples[0][key])/max(abs(value),1e-30) for key,value in samples[1].items()})

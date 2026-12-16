"""Detached design definition. All distances are mm unless named otherwise."""
import math
from pathlib import Path

if (Path(__file__).parent / "_engines").is_dir():
    from .. import analysis, axisymmetric
    from ._engines import solver, crosstalk, field_vectors
else:  # Source development only
    from .. import analysis, axisymmetric
    from quick_pi_plugin import solver
    from signal_integrity_advisor_plugin import crosstalk
    from quick_emerge_plugin import field_vectors


def check(condition, message):
    if not condition:
        raise ValueError(message)


def positive(*args):
    check(all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in args),
          f"Expected finite positive values, got {args}")


def board(n, x=0, z=0, material="FR4"):
    return dict(material=material, x=x, y=0, z=z, layers=n, copper_um=70,
                gap_mm=0.16, er=4.1, limit_V_mm=None)


def winding(name, amps, rows, turns, transpose=False):
    return dict(name=name, rms_A=amps, rows=rows, turns=turns, transpose=transpose)


PRESETS = ("200 W forward · 5:4", "Stacked transformer", "Transposed inductor",
           "Flex actuator", "Side-by-side coils", "Coupled air coils",
           "200 W · split primary 5:4", "200 W · parallel 4:4 · 175 µm",
           "200 W · parallel 4:4 · 200 µm", "Programmable octagon", "200 W · paired 4:4 · 200 µm",
           "200 W · paired 4:4 · 175 µm", "Pulse · 1:1", "Pulse · 2:1", "Pulse · 1:2", "Coreless · magnetic", "Coreless · capacitive",
           "Magnetic · 3 receivers", "Capacitive · 3 receivers", "200 W · passive 2:2 · PTH rods","200 W · E32 air cooling · plated pair")


def preset(index=0):
    if index==20:
        d=preset(19)
        d.pop("rod_mm")
        return d
    if index==19:
        d=dict(preset(11),frequency_kHz=375,width_mm=3.,plating_mm=.05,drill_mm=.7,rod_mm=.55,
               joint_mohm=.1,via_count=2,bank_axis="transverse",harmonic_contacts=True)
        for coil in d["windings"]:
            coil["turns"]=[1,1]
            coil["rms_A"]=d["output_W"]/d["output_V"]*math.sqrt(d["core"]["duty"]-d["current_ramp_ns"]*d["frequency_kHz"]*1e-6/3)
        return d
    if 15<=index<=18:
        from .coupler import template
        return template(index in (15,17),index>=17)
    if index in (12,13,14):
        from .pulse import template
        return template(index)
    if index==11:
        from .optimize import candidate
        return candidate("paired",2.,175)
    if index==10:
        from .optimize import candidate
        return candidate("paired",2.,200)
    if index in (6,7,8):
        from .optimize import candidate
        return candidate("split-primary" if index==6 else "parallel",2.,175 if index==7 else 200)
    if index==9:
        d=preset(2)
        d.update(shape="Polygon",diameter_mm=32,
                 polygon=dict(sides=8,aspect=1.15,rotation_deg=0,corner_cut=0.))
        return d
    d = dict(schema=1, diameter_mm=27, hole_mm=10, width_mm=1.2, space_mm=.35,
             frequency_kHz=200, temperature_C=100, step_V=48, rise_ns=10,
             drill_mm=.35, plating_mm=.025, pin_mm=.6, contact_mohm=.3,
             separator=dict(material="film", er=3, limit_V_mm=None),
             boards=[board(8)], windings=[
                 winding("P", 4.2, [[0], [1], [6], [7]], [2, 1, 1, 1]),
                 winding("S", 9.4, [[2, 4], [3, 5]], [2, 2])],
             core=dict(area_mm2=130, duty=.3125, AL_nH=None, k=None),
             si_reference_mm=None, field_T=None)
    if index == 0:
        d.update(via_count=2,shape="Tall rectangle",diameter_mm=22.8,hole_mm=7.4,slot_height_mm=21.6,
                 drive="forward",current_ramp_ns=12.5,harmonics=512,output_W=200,output_V=12,auto_core=True, flux_limit_mT=160)
        pulse_rms=math.sqrt(.3125-d["current_ramp_ns"]*d["frequency_kHz"]*1e-6/3)
        d["windings"][0]["rms_A"]=200/48/.3125*pulse_rms
        d["windings"][1]["rms_A"]=200/12*pulse_rms
    if index == 1:
        d.update(boards=[board(2), board(2, z=.8), board(2, z=1.6)],
                 windings=[winding("P", 3, [[0], [1], [4], [5]], [2]*4),
                           winding("S", 8, [[2], [3]], [2, 2])])
    elif index == 2:
        d.update(boards=[board(4)], windings=[winding("L", 5, [[0, 1], [2, 3]], [2, 2], True)],
                 core=None)
    elif index == 3:
        flex = board(2, material="polyimide flex")
        flex.update(copper_um=18, gap_mm=.05, er=3.4)
        d.update(boards=[flex], windings=[winding("A", .3, [[0], [1]], [5, 5])],
                 width_mm=.75, space_mm=.25, drill_mm=.32, core=None, field_T=.1)
    elif index == 4:
        d.update(boards=[board(2), board(2, x=35)],
                 windings=[winding("A", 1, [[0], [1]], [2, 2]),
                           winding("B", 1, [[2], [3]], [2, 2])], core=None)
    elif index == 5:
        d.update(boards=[board(2),board(2,z=1)],
                 windings=[winding("P", 1, [[0], [1]], [2, 2]),
                           winding("S", 1, [[2], [3]], [2, 2])], core=None)
    return d


def layout(d):
    if d.get("drive")=="coupler":
        from .coupler import geometry
        return geometry(d)
    from .routing import routed
    count=d.get("via_count",1)
    check(type(count) is int and count in (1,2,4,6),"Use 1, 2, 4 or 6 vias per transition")
    check(count==1 or routed(d),"Via banks require a single routed board with shaped or multilayer windings")
    check(d.get("bank_axis","x") in ("x","y","transverse") and 0<=d.get("bank_extra_mm",0)<=.4,"Invalid bank spacing or axis")
    if d.get("rod_mm"):
        check(routed(d) and "joint_mohm" in d,"Specify a routed board and solder joint mΩ per face")
        from .transfers import joint
        joint(d,0)
    check(d["schema"] == 1, "Unknown design format")
    dia, w, gap = d["diameter_mm"], d["width_mm"], d["space_mm"]
    check(dia <= 1000 and w>=.001 and gap>=.001, 'Use a diameter up to 1000 mm and width and gap of at least 1 µm')
    positive(dia, w, gap, d["hole_mm"], d["frequency_kHz"], d["step_V"],
             d["rise_ns"], d["pin_mm"], d["drill_mm"], d["plating_mm"])
    check(0 <= d["contact_mohm"] < 1e6 and -100 <= d["temperature_C"] <= 250,
          "Check contact resistance or copper temperature")
    check(1 <= len(d["boards"]) <= 16 and d["windings"], "Specify boards and windings")
    layers, solids = [], []
    for i, b in enumerate(d["boards"]):
        n, t = b["layers"], b["copper_um"] / 1000
        positive(t, b["gap_mm"], b["er"])
        check(type(n) is int and 1 <= n <= 32 and isinstance(b["material"],str) and b["material"].strip(), "Use 1–32 layers with named dielectric")
        x, y, z = b["x"], b["y"], b["z"]
        check(all(math.isfinite(v) for v in (x, y, z)), "Invalid segment position")
        end = z + n*t + (n-1)*b["gap_mm"]
        for a, c, lo, hi in solids:
            check(abs(x-a) >= dia+4 or abs(y-c) >= dia+4 or end < lo or z > hi,
                  "Board volumes touch or overlap. Define a positive separator gap.")
        solids.append((x, y, z, end))
        for j in range(n):
            layers.append(dict(board=i, layer=j, x=x, y=y, t=t,
                               z=z+t/2+j*(t+b["gap_mm"])))
    check(len(layers) <= 96, "Study limit is 96 copper layers")
    used, paths = {}, {}
    for coil in d["windings"]:
        name, rows, turns = coil["name"], coil["rows"], coil["turns"]
        positive(coil["rms_A"])
        check(isinstance(name, str) and name.strip() and name not in paths and
              len(rows) == len(turns) > 0 and rows[0], "Unique winding, rows and turns required")
        count = len(rows[0])
        check(type(coil["transpose"]) is bool and ((count > 1 and len(rows)>1) or not coil["transpose"]),
              "Transposition requires parallel paths")
        paths[name] = [[] for _ in range(count)]
        for j, (row, nt) in enumerate(zip(rows, turns)):
            check(len(row) == count and type(nt) is int and 1 <= nt <= 64, "Check path count or turns")
            check(dia - 2*(nt*(w+gap)+w+gap) > d["hole_mm"], "Winding too close to core hole")
            spec = analysis.CoilSpec(shape="Circular spiral", outer_width_mm=dia,
                                     outer_height_mm=dia, turns=nt, trace_width_mm=w, spacing_mm=gap)
            segments = analysis.MagneticsEngine._circular(spec, 0)
            pts = [(segments[0].x1_mm, segments[0].y1_mm)] + [(s.x2_mm, s.y2_mm) for s in segments]
            # Reverse both handedness and travel to keep magnetic polarity additive.
            if j % 2:
                pts = [(x, dia-y) for x, y in reversed(pts)]
            for strand in range(count):
                key = row[(strand + (j if coil["transpose"] else 0)) % count]
                check(type(key) is int and 0 <= key < len(layers) and key not in used,
                      f"Invalid or reused layer {key}")
                paths[name][strand].append(key)
                a = layers[key]
                used[key] = dict(**a, name=name, strand=strand, turns=nt, mirrored=bool(j % 2),
                                 points=pts, length=sum(s.length_mm for s in segments))
    from .routing import route
    route(d,used,paths)
    if d.get("stack_pins"):
        # Dedicated tab outside the winding envelope. Only one axial transfer
        # on aligned, two-sided spiral segments is supported.
        pairs=[(i,j) for branches in paths.values() for path in branches for i,j in zip(path,path[1:])
               if used[i]["board"]!=used[j]["board"]]
        check(len(pairs)==1 and all(b["layers"]==2 and b["x"]==b["y"]==0 for b in d["boards"]),
              "Stack pin requires one axial transfer on aligned two-sided boards")
        i,j=pairs[0]
        check(0<d["pin_mm"]<=1 and w<=2 and gap<=.8,"Stack tab supports rods up to 1 mm and traces up to 2 mm")
        for k,end in ((i,-1),(j,0)):
            a=used[k]
            p=a["points"][end]
            check(math.dist(p,(dia-w/2,dia/2))<1e-6,"Stack pin requires matching outer terminals")
            a["stack_pin"]=end
            a["length"]+=dia+2.5-p[0]
            a["points"]=list(a["points"])
            a["points"].insert(len(a["points"]) if end==-1 else 0,(dia+2.5,dia/2))
    return used, paths, layers

def allocate(kind, layers, strands, turns, flex, transpose, amps, secondary_A):
    """Generate equal series sections per parallel path, one winding per layer."""
    check(kind in ("Transformer","Inductor","Actuator"), "Unknown device")
    groups = 2 if kind == "Transformer" else 1
    check(1 <= layers <= 32 and strands >= 1 and layers % (groups*strands) == 0,
          "Layer count must divide evenly between windings and parallel paths")
    check(not transpose or (strands>1 and layers//(groups*strands)>=2),
          "Transposition needs two parallel paths and two series sections per path")
    positive(amps,secondary_A,turns)
    d = preset(3 if flex else 2)
    b = d["boards"][0]
    b["layers"] = layers
    d.update(boards=[b], core=None, field_T=None, windings=[])
    span = layers//groups
    for i in range(groups):
        keys = list(range(i*span,(i+1)*span))
        rows = [keys[j:j+strands] for j in range(0,span,strands)]
        name = ("P","S")[i] if groups==2 else kind[0]
        d["windings"].append(winding(name,secondary_A if i else amps,rows,[turns]*len(rows),transpose))
    layout(d)
    return d

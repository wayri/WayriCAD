"""Write fresh, detached KiCad 10 copper coupons. Never open the user's PCB."""
import json
import tempfile
from pathlib import Path
from .design import layout, check
from .study import study
from .routing import routed, connections, frame, edge_allowance


def text(data):
    return json.dumps(data, indent=2, allow_nan=False, ensure_ascii=False)


def coupon(d, used, r, index):
    b = d["boards"][index]
    n = b["layers"]
    check(n == 1 or n % 2 == 0, "KiCad export needs even layer counts or one active face")
    dia, w = d["diameter_mm"], d["width_mm"]
    names = ["F.Cu"]+[f"In{i}.Cu" for i in range(1,n-1)]+["B.Cu"]
    ids = [0]+[2*i+2 for i in range(1,n-1)]+[2]
    lines = ['(kicad_pcb (version 20240108) (generator "quick_magnetics")',
             f'(general (thickness {max(n,2)*b["copper_um"]/1000+(max(n,2)-1)*b["gap_mm"]:.6f}))',
             '(layers']
    lines.extend(f'({key} "{name}" signal)' for key,name in zip(ids,names))
    lines.extend(['(25 "Edge.Cuts" user))', '(setup (stackup'])
    for i,name in enumerate(names):
        if i:
            lines.append(f'(layer "dielectric {i}" (type "core") (thickness {b["gap_mm"]:.6f}) '
                         f'(material {json.dumps(b["material"],ensure_ascii=False)}) (epsilon_r {b["er"]:.6f}))')
        lines.append(f'(layer "{name}" (type "copper") (thickness {b["copper_um"]/1000:.6f}))')
    lines.append('))')
    center = 100+dia/2
    if "link" in r:
        from .coupler import metal
        lines.append(f'(gr_rect (start 97 97) (end {103+dia} {103+dia}) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))')
        return "\n".join(lines+metal(d,used,names)+[")"])
    if routed(d):
        x,y,_=frame(d)
        x+=w/2+.7
        y+=edge_allowance(d)
        edge=f'gr_rect (start {center-x} {center-y}) (end {center+x} {center+y})'
    else:
        edge=f'gr_rect (start 98 98) (end {102+dia+(3 if d.get("stack_pins") else 0)} {102+dia})'
    hole=f'gr_circle (center {center} {center}) (end {center+d["hole_mm"]/2} {center})'
    if d.get("slot_height_mm"):
        x,y=d["hole_mm"]/2,d["slot_height_mm"]/2
        hole=f'gr_rect (start {center-x} {center-y}) (end {center+x} {center+y})'
    for shape in (edge,hole):
        lines.append(f'({shape} (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))')
    local = {i:a for i,a in used.items() if a["board"]==index}
    check(local, "An empty segment has no copper to export")
    nets = {i:i+1 for i in local}
    vias, joined = [], set()
    if routed(d):
        copper,nets=connections(d,local)
        lines.extend(copper)
    else:
        for winding in r["windings"].values():
            for link in winding["contacts"]:
                i,j = map(int, link["id"].split("->"))
                if i in local and n==2 and link["kind"]=="via":
                    size = d["drill_mm"]+.4
                    check(size<=w, "Enlarge copper width or reduce via size for two-face export")
                    nets[j]=nets[i]
                    joined.update([(i,1),(j,0)])
                    x,y = local[i]["points"][-1]
                    vias.append(f'(via (at {100+x:.6f} {100+y:.6f}) (size {size}) '
                                f'(drill {d["drill_mm"]}) (layers "F.Cu" "B.Cu") (net {nets[i]}))')
        for key in sorted(set(nets.values())):
            lines.append(f'(net {key} "Section_{key-1}")')
    if d.get("stack_pins"):
        point=f"(at {102.5+dia} {100+dia/2})"
        ends=[k for k in used if "stack_pin" in used[k]]
        zs=[used[k]["z"] for k in ends]
        if not any(k in local for k in ends) and min(zs)<b["z"]<max(zs):
            size=d["pin_mm"]+1.2
            lines.append(f'(footprint "RodClearance" (layer "F.Cu") {point} (attr exclude_from_bom exclude_from_pos_files) '
                         f'(pad "" np_thru_hole circle (at 0 0) (size {size} {size}) (drill {size}) (layers "*.Cu" "*.Mask")))')
    for i,a in local.items():
        side = names[a["layer"]]
        if not routed(d) and side in ("F.Cu", "B.Cu"):
            for end, (x,y) in enumerate([a["points"][0],a["points"][-1]]):
                if a.get("stack_pin")==-end:
                    drill=d["pin_mm"]+.15
                    size=drill+.6
                    lines.append(f'(footprint "StackRod" (layer "F.Cu") (at {100+x:.6f} {100+y:.6f}) '
                                 f'(property "Reference" "JP1" (at 0 0) (layer "F.Fab") (hide yes)) (attr through_hole) '
                                 f'(pad "1" thru_hole circle (at 0 0) (size {size} {size}) (drill {drill}) '
                                 f'(layers "*.Cu" "*.Mask") (net {nets[i]} "Section_{nets[i]-1}")))')
                    continue
                if (i,end) in joined:
                    continue
                lines.append(f'(footprint "SpiralContact" (layer "{side}") (at {100+x:.6f} {100+y:.6f}) '
                             f'(property "Reference" "TP{i*2+1+end}" (at 0 0) (layer "F.Fab") (hide yes)) '
                             f'(attr smd exclude_from_pos_files exclude_from_bom) '
                             f'(pad "1" smd circle (at 0 0) (size {w} {w}) (layers "{side}" "{side[0]}.Mask") '
                             f'(net {nets[i]} "Section_{nets[i]-1}")))')
        for (x,y),(u,v) in zip(a["points"],a["points"][1:]):
            lines.append(f'(segment (start {100+x:.6f} {100+y:.6f}) (end {100+u:.6f} {100+v:.6f}) '
                         f'(width {w}) (layer "{names[a["layer"]]}") (net {nets[i]}))')
    return "\n".join(lines+vias+[')'])


def export(d, directory, expected=None):
    r = study(d)
    if expected is not None:
        check(r["input_sha256"] == expected, "Design changed. Run again before exporting.")
    used, _, _ = layout(d)
    files = {f"segment-{i+1}.kicad_pcb":coupon(d,used,r,i) for i in range(len(d["boards"]))}
    terminals = {k:dict(board=a["board"]+1, layer=a["layer"]+1, winding=a["name"],
                        endpoints_mm=[[100+x,100+y] for x,y in (a["points"][0],a["points"][-1])])
                 for k,a in used.items()}
    files.update({"study.json":text(d), "results.json":text(r), "terminals.json":text(terminals)})
    if "link" in r:
        from .coupler import exports
        files.update(exports(d,r["link"]))
    if "pulse" in r:
        from .pulse import waveform_svg
        trace=r["pulse"]["trace"]
        files["pulse.csv"]=",".join(trace)+"\n"+"".join(",".join(f"{v:.12g}" for v in row)+"\n" for row in zip(*trace.values()))
        files["pulse.svg"]=waveform_svg(r["pulse"])
    directory = Path(directory)
    check(not directory.exists(), "Choose a new output directory")
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)/"study"
        stage.mkdir()
        for name, body in files.items():
            (stage/name).write_text(body,encoding="utf-8")
        stage.rename(directory)
    return r

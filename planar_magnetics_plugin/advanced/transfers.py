"""Meshed winding transfers. Local DC at operating RMS current, dimensions in mm."""
import math
import numpy as np
from .design import solver,check,layout,positive
from .routing import bank_sites,distances


def joint(d,span):
    """Parallel path through two stubs, surface solder joints and a copper rod."""
    rod=d.get("rod_mm",0)
    if not rod:
        return None
    positive(rod,d["joint_mohm"])
    check(rod+.1<=d["drill_mm"]+1e-9,"Allow at least 0.10 mm diametral rod clearance")
    b=d["boards"][0]
    depth=b["layers"]*b["copper_um"]/1000+(b["layers"]-1)*b["gap_mm"]
    area=math.pi*d["plating_mm"]*(d["drill_mm"]+d["plating_mm"])
    rho=1.724e-5*(1+.00393*(d["temperature_C"]-20))
    return rho*(depth/(math.pi*rod**2/4)+max(0,depth-span)/area)+.002*d["joint_mohm"]


def patch(d,used,c,step,save=None,weights=None):
    i,j=map(int,c["id"].split("->"))
    a,b=used[i],used[j]
    center=np.array(a["points"][-1])
    sites=np.array(bank_sites(d,center))-center
    w=d["width_mm"]
    drill=d["drill_mm"]
    current=abs(c["A"])
    positive(current)
    check(.019<=step<=.14 and .2<=drill<=1.2 and .5<=w<=4,"Transition mesh supports 0.2–1.2 mm drills and 0.5–4 mm traces")
    check(np.allclose(center,b["points"][0]),"Misaligned transition")
    mesh=dict(points_mm=[],triangles=[],triangle_thickness_mm=[],vias=[],lumped_branches=[])
    ports=[]
    holes=[]
    lengths=[]
    for side,(layer,p) in enumerate(((a,a["points"][-2]),(b,b["points"][1]))):
        lead=p-center
        length=float(np.linalg.norm(lead))
        axis=lead/length
        lengths.append(length)
        check(length>max(sites@axis)+(drill+.5)/2+2*step,"Need a longer straight lead for contact analysis")
        # Square cells split on the diagonal. Use distinct equipotential contacts
        # on the exposed bore perimeter of each layer.
        r=math.ceil((max(length,w)+w/2+1)/step)
        check(r<=460,"Transition too large for the local mesh")
        x=np.arange(-r,r+1)
        ij=np.stack(np.meshgrid(x,x),axis=-1).reshape(-1,2)
        xy=(ij+.5)*step
        along=xy@axis
        inside=(distances(xy,np.zeros(2),lead)<=w/2)&(along<length)
        for site in sites:
            if np.linalg.norm(site)>0:
                inside|=distances(xy,np.zeros(2),site)<=(drill+.5)/2
            else:
                inside|=np.linalg.norm(xy,axis=1)<=(drill+.5)/2
        for site in sites:
            inside&=np.linalg.norm(xy-site,axis=1)>=drill/2
        grid=ij[inside,None,:]+np.array([[0,0],[1,0],[1,1],[0,1]])
        pts,cells=np.unique(grid.reshape(-1,2),axis=0,return_inverse=True)
        pts=pts*step
        off=len(mesh["points_mm"])
        tri=cells.reshape(-1,4)[:,[[0,1,2],[0,2,3]]].reshape(-1,3)+off
        mesh["points_mm"].extend(np.c_[pts,np.full(len(pts),layer["z"])].tolist())
        mesh["triangles"].extend(tri.tolist())
        mesh["triangle_thickness_mm"].extend([layer["t"]]*len(tri))
        ports.append((np.flatnonzero(pts@axis>=length-step*.6)+off).tolist())
        holes.append([(np.flatnonzero(np.linalg.norm(pts-site,axis=1)<=drill/2+.72*step)+off).tolist()
                      for site in sites])
    extra=joint(d,c["span_mm"])
    for k,(u,v) in enumerate(zip(*holes)):
        check(u and v,"Unresolved hole perimeter")
        contact=dict(id=str(k),top_nodes=u,bottom_nodes=v)
        mesh["vias"].append(dict(**contact,length_mm=c["span_mm"],drill_mm=drill,plating_mm=d["plating_mm"]))
        if extra:
            mesh["lumped_branches"].append(dict(**contact,resistance_ohm=extra))
    result=solver.solve(mesh,*ports,sink_current=current,options={"temperature_c":d["temperature_C"]})
    barrel=np.array([v["current_A"] for v in result["vias"]])
    pins=np.array([v["current_A"] for v in result["components"]]) if extra else np.zeros(len(barrel))
    flow=barrel+pins
    check(min(flow)>0 and abs(flow.sum()-current)<1e-7*max(1,current) and result["energy_relative_error"]<1e-7,
          "Local transfer failed conservation")
    density=np.linalg.norm(result["cell_J_A_mm2"],axis=1)
    watts=np.array(result["cell_power_W"])
    check(np.isfinite(density).all(),"Disconnected copper in local mesh")
    points=np.asarray(mesh["points_mm"])
    tri=np.asarray(mesh["triangles"])
    mid=points[tri].mean(axis=1)
    peak=int(np.argmax(density))
    if save is not None:
        np.savez_compressed(save,points=points,triangles=tri,J=density,watts=watts,sites=sites,flow=flow)
    area=math.pi*d["plating_mm"]*(drill+d["plating_mm"])
    row=dict(id=c["id"],current_A=current,site_A=flow.tolist(),barrel_A=barrel.tolist(),rod_A=pins.tolist(),
                sites_mm=(sites+center+100).tolist(),peak_barrel_J=float(max(barrel)/area),
                lead_lengths_mm=lengths,lead_W=[float(watts[np.isclose(mid[:,2],q["z"])].sum()) for q in (a,b)],
                axial_W=[float(v["power_W"]+pin**2*(extra or 0)) for v,pin in zip(result["vias"],pins)],
                p99_J=float(np.percentile(density,99)),peak_J=float(density[peak]),
                peak_xy_mm=(mid[peak,:2]+center+100).tolist(),peak_section=int(i if np.isclose(mid[peak,2],a["z"]) else j),
                uniform_J=current/(w*a["t"]),power_W=result["total_power_W"],
                imbalance=float(max(flow)*len(flow)/current-1),energy_error=result["energy_relative_error"],
                residual_A=abs(float(flow.sum())-current),step_mm=step)


    if weights is not None:
        from .contact_ac import evaluate
        row["hf"]=evaluate(d,mesh,ports,holes,sites,c,row,weights)
    return row


def resolve(d,r,step=.05,output=None,harmonic=False):
    import hashlib,json
    check(r["input_sha256"]==hashlib.sha256(json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest(),
          "Recompute the winding study before comparing banks")
    used=layout(d)[0]
    spectra={}
    if harmonic:
        from .contact_ac import spectrum
        check("coupled" in r,"Harmonic contacts require a coupled forward design")
        spectra=spectrum(d,r,used)
    banks=[]
    for winding in r["windings"].values():
        for c in winding["contacts"]:
            check(c["kind"]=="via","Meshed transfers require a single routed board")
            banks.append(patch(d,used,c,step,None if output is None else output/f"bank-{len(banks)}.npz",spectra.get(c["id"])))
    check(banks,"No interlayer transitions")
    hf={}
    if harmonic:
        hf=dict(harmonic_W=sum(b["hf"]["local_W"] for b in banks),
                harmonic_J=max(b["hf"]["peak_barrel_J"] for b in banks),
                harmonic_imbalance=max(max(b["hf"]["site_rms_A"])/np.mean(b["hf"]["site_rms_A"])-1 for b in banks))
    return dict(**hf,input_sha256=r["input_sha256"],banks=banks,peak_barrel_J=max(b["peak_barrel_J"] for b in banks),
                p99_J=max(b["p99_J"] for b in banks),local_W=sum(b["power_W"] for b in banks),
                peak_imbalance=max(b["imbalance"] for b in banks),step_mm=step)

def optimize(d,stop=lambda:False):
    """Bounded discrete search. Density targets guide ranking, never certification."""
    from .study import study
    check(d.get("drive")=="forward" and len(d["boards"])==1,"Choose a single-board forward winding")
    target=d.get("bank_target_A_mm2",35.)
    positive(target)
    options=[]
    errors=[]
    drills=(.30,.35,.45,.55,.60)
    if d.get("rod_mm"):
        drills=sorted({v for v in (*drills,d["drill_mm"]) if v>=d["rod_mm"]+.1-1e-9})
    def rank(trial,result):
        limit=max(result.get("harmonic_J",result["peak_barrel_J"]),result["p99_J"])/target
        penalty=.001*trial["via_count"]*(trial["drill_mm"]+.5)**2
        return (max(0,limit-1),result.get("harmonic_W",result["local_W"])*(1+result.get("harmonic_imbalance",result["peak_imbalance"])*.25)+penalty)
    for drill in drills:
        for count,axis,extra in [(2,"x",0),(2,"transverse",0),(2,"y",0),(4,"x",0),(4,"x",.2),(6,"x",0)]:
            if stop():
                raise ValueError("Selection changed")
            trial=dict(d,via_count=count,drill_mm=drill,bank_axis=axis,bank_extra_mm=extra)
            try:
                r=study(trial)
                result=resolve(trial,r,.08,harmonic=d.get("harmonic_contacts",False))
            except ValueError as exc:
                errors.append(str(exc))
                continue
            score=rank(trial,result)
            options.append((score,trial,result))
    check(options,"No feasible via layout. "+(errors[0] if errors else "No transitions"))
    options.sort(key=lambda v:v[0])
    refined=[]
    for _,trial,_ in options[:3]:
        if stop():
            raise ValueError("Selection changed")
        result=resolve(trial,study(trial),.04,harmonic=d.get("harmonic_contacts",False))
        score=rank(trial,result)
        refined.append((score,trial,result))
    refined.sort(key=lambda t:t[0])
    score,best,_=refined[0]
    return best,dict(feasible=len(options),rejected=errors,above_target=bool(score[0]),target_A_mm2=target,
                     finalists=[dict(count=t["via_count"],drill_mm=t["drill_mm"],axis=t["bank_axis"],
                                     extra_mm=t["bank_extra_mm"],score=s,**v) for s,t,v in refined])


def describe(d,transfer):
    lines=[f'{d["via_count"]} × {d["drill_mm"]:g} mm · {d.get("bank_axis","x")} · pitch {d["drill_mm"]+.55+d.get("bank_extra_mm",0):g} mm',
           f'Local RMS/DC · {transfer["local_W"]*1000:.2f} mW · barrel max {transfer["peak_barrel_J"]:.1f} A/mm² · sheet P99 {transfer["p99_J"]:.1f} A/mm²']
    if "harmonic_W" in transfer:
        lines.append(f'Harmonic · {transfer["harmonic_W"]*1000:.2f} mW · barrel max {transfer["harmonic_J"]:.1f} A/mm²')
    for row in transfer["banks"]:
        lines.append(row["id"]+"   "+" / ".join(f"{v:.3f}" for v in row.get("hf",{}).get("site_rms_A",row["site_A"]))+" A per site")
    return "\n".join(lines)

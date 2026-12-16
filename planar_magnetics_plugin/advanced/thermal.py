"""QuickTherm substrate FEM with discrete axial conductor and barrel links."""
import itertools
import math
import numpy as np
from pathlib import Path
from scipy.spatial import cKDTree
from .design import layout,check,positive
from .routing import frame,routed

if (Path(__file__).parent/"_engines").is_dir():
    from ._engines.thermal_volume import solve_volume
else:
    from quick_therm_plugin.thermal_volume import solve_volume


def solve(d,r,pitch_mm=1.25,h=150,ambient=25,spreader_cm2=0.,contact_K_W=2.5,save=None):
    """Independent fixed-power sensitivity. h is an effective film coefficient on each face."""
    import hashlib,json
    check(r["input_sha256"]==hashlib.sha256(json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest(),
          "Recompute electrical results for this study")
    positive(h,pitch_mm)
    check(routed(d) and d.get("slot_height_mm") and 0.75<=pitch_mm<=3,
          "Use a routed slotted board with 0.75–3 mm grid")
    b=d["boards"][0]
    n=b["layers"]
    check(2<=n<=12 and b["material"]=="FR4","Thermal screen supports 2–12 FR4 layers")
    used,_,_=layout(d)
    width=d["width_mm"]
    rx,ry,_=frame(d)
    def axis(outer,inner):
        check(outer>inner>0 and outer<=60,"Thermal board size exceeds screen")
        edges=[-outer,-inner,inner,outer]
        return np.unique(np.concatenate([np.linspace(a,b,math.ceil((b-a)/pitch_mm)+1)
                                         for a,b in zip(edges,edges[1:])]))
    hx,hy=d["hole_mm"]/2,d["slot_height_mm"]/2
    xs=axis(rx+width/2+.7,hx)
    ys=axis(ry+4.5,hy)
    check(n*len(xs)*len(ys)<33000,"Coarsen the thermal grid")
    # Laminate gap coordinates. Copper thickness enters axial sheet and via links.
    grid={}
    points=[]
    loads=[]
    links=[]
    conductance=[]
    tets=[]
    def node(p):
        points.append(p)
        loads.append(0.)
        return len(points)-1
    def link(i,j,g):
        links.append((i,j))
        conductance.append(g)
    bath=node((0,0,-1))
    for i,x in enumerate(xs):
        for j,y in enumerate(ys):
            if abs(x)<hx and abs(y)<hy:
                continue
            for k in range(n):
                grid[i,j,k]=node((x,y,k*b["gap_mm"]))
    faces=[]
    mounts=[]
    check(math.isfinite(spreader_cm2) and 0<=spreader_cm2<=2000,"Invalid external cooling area")
    positive(contact_K_W)
    perms=list(itertools.permutations(((1,0,0),(0,1,0),(0,0,1))))
    for i,x in enumerate(xs[:-1]):
        for j,y in enumerate(ys[:-1]):
            if abs((x+xs[i+1])/2)<hx and abs((y+ys[j+1])/2)<hy:
                continue
            area=(xs[i+1]-x)*(ys[j+1]-y)*1e-6
            for k in (0,n-1):
                for di,dj in itertools.product((0,1),repeat=2):
                    idx=grid[i+di,j+dj,k]
                    # One insulated heat collector under both terminal wings.
                    if spreader_cm2 and k==n-1 and abs((y+ys[j+1])/2)>12:
                        mounts.append((idx,area/4))
                    else:
                        link(idx,bath,h*area/4)
                    if abs(x)<10 and abs(y)<11:
                        faces.append((idx,area/4))
            for k in range(n-1):
                for a,c,_ in perms:
                    q=(i+a[0],j+a[1],k+a[2])
                    tets.append((grid[i,j,k],grid[q],grid[q[0]+c[0],q[1]+c[1],q[2]+c[2]],grid[i+1,j+1,k+1]))
    if spreader_cm2:
        sink=node((0,0,-2))
        area=sum(a for _,a in mounts)
        check(area>0,"No contact area")
        for idx,part in mounts:
            link(idx,sink,part/(contact_K_W*area))
        link(sink,bath,h*spreader_cm2*1e-4)
    core=(r.get("ferrite") or {}).get("core_W") or 0
    total_area=sum(v for _,v in faces)
    check(not core or total_area>0,"Missing thermal contact region")
    for idx,area in faces:
        loads[idx]+=core*area/total_area
    keys=[q for q in grid if q[2]==0]
    tree=cKDTree([(xs[i],ys[j]) for i,j,_ in keys])
    def near(p,k):
        i,j,_=keys[tree.query(p)[1]]
        return grid[i,j,k]
    copper=390
    rho=1.724e-8*(1+.00393*(d["temperature_C"]-20))
    ends={}
    samples={}
    for part in r["ac"]["sections"]:
        k=part["section"]
        a=used[k]
        amps=r["windings"][a["name"]]["path_A"][a["strand"]]
        power=amps**2*rho*1e3*a["length"]/(width*a["t"])+part["skin_extra_W"]+(part["proximity_W"] or 0)
        if "coupled" in r:
            power=r["coupled"]["strip_W"][k]
        xy=np.array(a["points"])-d["diameter_mm"]/2
        arc=np.r_[0,np.cumsum(np.linalg.norm(np.diff(xy,axis=0),axis=1))]
        arclength=np.linspace(0,arc[-1],math.ceil(arc[-1]/(pitch_mm*.6))+1)
        length=arclength[1]
        offsets=np.linspace(-.4,.4,5)*width
        prior=None
        samples[k]=[]
        for step,s in enumerate(arclength):
            i=min(np.searchsorted(arc,s,side="right")-1,len(xy)-2)
            unit=(xy[i+1]-xy[i])/(arc[i+1]-arc[i])
            pos=xy[i]+unit*(s-arc[i])
            node_id=node((*pos,k*b["gap_mm"]))
            samples[k].append(node_id)
            fraction=.5 if step in (0,len(arclength)-1) else 1
            if fraction==.5:
                ends[k,int(step!=0)]=node_id
            loads[node_id]+=power*fraction*length/arc[-1]
            if prior is not None:
                link(prior,node_id,copper*width*a["t"]*.001/length)
            # Bonded trace strip. Average over width. A short, high-conductance
            # contact keeps different turns distinct at coarse substrate resolution.
            for shift in offsets:
                dest=near(pos+shift*np.array([-unit[1],unit[0]]),k)
                link(node_id,dest,2*.3*width*length*fraction*.001/(b["gap_mm"]*len(offsets)))
            prior=node_id
    for winding in r["windings"].values():
        for c in winding["contacts"]:
            i,j=map(int,c["id"].split("->"))
            check(c["kind"]=="via","Thermal screen requires barrel connections")
            u,v=ends[i,1],ends[j,0]
            barrel=math.pi*d["plating_mm"]*(d["drill_mm"]+d["plating_mm"])
            link(u,v,copper*barrel*.001/c["span_mm"])
            joule=r["coupled"]["via_W"][c["id"]] if "coupled" in r else c["W"]
            loads[u]+=joule/2
            loads[v]+=joule/2
    check(math.isclose(sum(loads),r.get("coupled",r["ac"])["copper_W"]+core,rel_tol=1e-7),"Heat mapping mismatch")
    temp,stats=solve_volume(points,tets,[.3]*len(tets),loads,[bath],[ambient],links,conductance)
    layers=[dict(section=k,peak_C=float(np.max(temp[ids])),mean_C=float(np.mean(temp[ids]))) for k,ids in samples.items()]
    if save:
        np.savez_compressed(save,xyz=np.array(points),temp=temp,paths=np.array([i for k in sorted(samples) for i in samples[k]]),
                            sections=np.array([k for k in sorted(samples) for i in samples[k]]))
    return dict(spreader_cm2=spreader_cm2,contact_K_W=contact_K_W if spreader_cm2 else None,
                sink_C=float(temp[sink]) if spreader_cm2 else None,pitch_mm=pitch_mm,h_W_m2K=h,ambient_C=ambient,peak_C=float(temp.max()),
                nodes=len(points),tetrahedra=len(tets),layers=layers,balance=stats,
                model="Fixed losses at input temperature. FR4 substrate FEM, axial strips, barrel links, core heat on central faces.")

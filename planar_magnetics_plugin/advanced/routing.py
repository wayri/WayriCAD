"""One section per layer. Place axial terminals outside the swept winding band."""
import math
from functools import lru_cache
import numpy as np

SHAPES = {"Circle": (1,2), "Ellipse": (1.35,2), "Oblong": (1.8,2),
          "Square": (1,0), "Rectangle": (1.6,0), "Tall rectangle": (2,0),
          "Soft square": (1,3), "Squircle": (1,4), "Rounded square": (1,8),
          "Rounded rectangle": (1.5,6), "Wide oval": (1.25,3), "Long oval": (2,4)}
SHAPES.update({f"{n}-gon": (1,-n) for n in range(5,25)})


SHAPES["Polygon"]=(1,-8)


def frame(d):
    shape = d.get("shape","Circle")
    if shape=="Polygon":
        p=d["polygon"]
        n=p["sides"]
        if type(n) is not int or not 5<=n<=48 or not 1<=p["aspect"]<=3 or not 0<=p["corner_cut"]<=.45:
            raise ValueError("Use 5–48 sides, aspect 1–3 and corner cut 0–0.45")
        if not math.isfinite(p["rotation_deg"]):
            raise ValueError("Invalid polygon rotation")
        x=(d["diameter_mm"]-d["width_mm"])/2
        return x,x*p["aspect"],-n
    if shape not in SHAPES:
        raise ValueError("Unknown winding shape")
    aspect, exponent = SHAPES[shape]
    x = (d["diameter_mm"]-d["width_mm"])/2
    return x,x*aspect,exponent


def outline(t, exponent):
    theta = math.tau*t
    x,y = math.sin(theta),-math.cos(theta)
    if exponent == 0:
        norm = max(abs(x),abs(y))
    elif exponent < 0:
        step = math.tau/-exponent
        norm = math.cos((theta+step/2)%step-step/2)
        x *= math.cos(step/2)
        if int(-exponent)%2 and y>0:
            y *= math.cos(step/2)
    else:
        norm = (abs(x)**exponent+abs(y)**exponent)**(1/exponent)
    return x/norm, y/norm


def polygon(p):
    # Clip each vertex symmetrically along its incident edges, then intersect
    # rays with the resulting convex polygon. Retain the exact corner angles.
    n=p["sides"]
    angle=math.radians(p["rotation_deg"])
    theta=(np.arange(n)+.5)*math.tau/n+angle
    xy=np.stack([np.sin(theta),-np.cos(theta)],axis=1)
    c=p["corner_cut"]
    if c:
        xy=np.stack([(1-c)*xy+c*np.roll(xy,1,axis=0),
                     (1-c)*xy+c*np.roll(xy,-1,axis=0)],axis=1).reshape(-1,2)
    xy/=np.abs(xy).max(axis=0)
    phases=np.arctan2(xy[:,0],-xy[:,1])%math.tau
    t=np.unique(np.round(np.r_[np.linspace(0,1,97),phases/math.tau],10))
    t=t[np.r_[True,np.diff(t)>1e-5]]
    t[-1]=1
    v=np.stack((np.sin(t*math.tau),-np.cos(t*math.tau)),axis=1)
    edge=np.roll(xy,-1,axis=0)-xy
    normals=np.column_stack((edge[:,1],-edge[:,0]))
    points=v/((v@normals.T)/(xy*normals).sum(axis=1)).max(axis=1)[:,None]
    return list(zip(t,points))


def routed(d):
    return len(d["boards"])==1 and (d["boards"][0]["layers"]>2 or d.get("shape","Circle")!="Circle")


def outer_lead(d):
    w=d["width_mm"]
    return max(2.5,w+.3)+(.3 if d.get("via_count")==2 and w>=1.8 else 0)


def edge_allowance(d):
    radius=(d["drill_mm"]+.5)/2
    if d.get("via_count") in (4,6) or d.get("bank_axis") in ("y","transverse"):
        radius+=(d["drill_mm"]+.55+d.get("bank_extra_mm",0))/2
    return max(4.5,outer_lead(d)+max(d["width_mm"]/2,radius)+.7)


def route(d, used, paths):
    if not routed(d):
        if d.get("shape","Circle")!="Circle":
            raise ValueError("Noncircular routing currently requires one board")
        return
    if len(paths)>2:
        raise ValueError("Two terminal banks available. Split additional windings onto another board.")
    rx,ry,e = frame(d)
    width, gap = d["width_mm"],d["space_mm"]
    count = max(a["turns"] for a in used.values())
    inward = count*(width+gap+(.55 if e==-5 else .24))
    outline_pts=polygon(d["polygon"]) if d.get("shape")=="Polygon" else None
    pitch=max(2.3,1.33*width)
    if d.get("via_count",1)>1:
        pitch+= (d["drill_mm"]+.55)*(.58 if d["via_count"]==2 else 2.15 if d["via_count"]==6 else 1.45)
    lead=max(2.5,width+.3)
    hole_y = d.get("slot_height_mm") or d["hole_mm"]
    if (not 0<hole_y<ry*2 or rx-inward < d["hole_mm"]/2+width/2+gap or
            ry-inward < hole_y/2+width/2+gap+lead):
        raise ValueError("Enlarge the winding outline for inner barrels and core clearance")
    for bank, (name, branches) in enumerate(paths.items()):
        sign = 1 if bank==0 else -1
        center = d["diameter_mm"]/2
        stations = [[],[]]
        links = {}
        for s,path in enumerate(branches):
            for j in range(len(path)+1):
                key = ("port",int(j!=0)) if j in (0,len(path)) else (s,j)
                links[s,j]=key
                if key not in stations[j%2]:
                    stations[j%2].append(key)
        def terminal(s,j):
            group = stations[j%2]
            dx = (group.index(links[s,j])-(len(group)-1)/2)*pitch
            y = ry-inward-lead if j%2 else ry+outer_lead(d)
            return center+sign*dx, center-sign*y
        for s,path in enumerate(branches):
            for j,k in enumerate(path):
                a=used[k]
                steps = int(-e*8 if e<0 else 96)
                if outline_pts: steps=len(outline_pts)-1
                n = a["turns"]*steps
                pts = [terminal(s,j)]
                for i in range(n+1):
                    f=i/n
                    if outline_pts:
                        turn,pos=divmod(i,steps)
                        t,(x,y)=outline_pts[pos]
                        f=(turn+t)/a["turns"]
                    else:
                        x,y = outline(i/steps,e)
                    delta = inward*(1-f if j%2 else f)
                    pts.append((center+sign*x*(rx-delta),center+sign*y*(ry-delta)))
                pts.append(terminal(s,j+1))
                a.update(points=pts,length=sum(map(math.dist,pts,pts[1:])),steps=steps,
                         ports=(j==0,j==len(path)-1))
    verify(d,used)


def distances(p, v, w):
    delta = w-v
    f = np.clip(((p-v)*delta).sum(axis=-1)/(delta*delta).sum(axis=-1),0,1)
    return np.linalg.norm(p-v-delta*f[...,None],axis=-1)


def bank_sites(d,p):
    count=d.get("via_count",1)
    if count==1:
        return [tuple(p)]
    half=(d["drill_mm"]+.55+d.get("bank_extra_mm",0))/2
    if count==2 and d.get("bank_axis")=="transverse":
        center=d["diameter_mm"]/2
        outer=abs(p[1]-center)>frame(d)[1]
        dy=math.copysign(outer_lead(d) if outer else max(2.5,d["width_mm"]+.3),center-p[1])
        if not outer:
            dy=-dy
        dx=center-p[0]
        scale=half/math.hypot(dx,dy)
        return [(p[0]+t*dy*scale,p[1]-t*dx*scale) for t in (-1,1)]
    if count==6:
        return [(p[0]+x*half,p[1]+y*half) for x in (-2,0,2) for y in (-1,1)]
    if count==2 and d.get("bank_axis","x")=="y":
        return [(p[0],p[1]+dy) for dy in (-half,half)]
    return [(p[0]+dx,p[1]+dy) for dy in ([0] if count==2 else [-half,half])
            for dx in [-half,half]]


def check_banks(d,used,nodes,radius):
    ports={tuple(a["points"][e]) for a in used.values()
           for e,external in zip((0,-1),a["ports"]) if external}
    center=d["diameter_mm"]/2
    opening=np.array([d["hole_mm"],d.get("slot_height_mm") or d["hole_mm"]])/2
    gap=d["space_mm"]
    w=d["width_mm"]
    # Enclose each entire fan, including both layers of joining copper.
    envelopes=[]
    for p in nodes:
        sites=[p] if p in ports else bank_sites(d,p)
        half=np.max(abs(np.array(sites)-p),axis=0)
        for q,h in envelopes:
            if np.linalg.norm(np.maximum(abs(np.subtract(p,q))-h-half,0))<2*radius+gap:
                raise ValueError("Via banks overlap. Increase spacing or reduce the bank size.")
        envelopes.append((p,half))
        if p in ports:
            continue
        corner=np.maximum(abs(np.array(p)-center)-half,0)
        dist=np.linalg.norm(np.maximum(corner-opening,0)) if d.get("slot_height_mm") else np.linalg.norm(corner)-opening[0]
        if dist<radius+gap:
            raise ValueError("Via bank enters the core clearance. Enlarge the window margin.")
        for k,a in used.items():
            pts=np.array(a["points"])
            sub=pts[int(tuple(pts[0])==p):-1 if tuple(pts[-1])==p else None]
            # Distance from each segment to the bank rectangle via a bounded
            # set of samples with a Lipschitz margin covering the gaps.
            span=np.linalg.norm(half)
            nearby=distances(p,sub[:-1],sub[1:])<span+w/2+radius+gap
            for x,y in zip(sub[:-1][nearby],sub[1:][nearby]):
                n=max(1,math.ceil(math.dist(x,y)/.025))
                delta=np.maximum(abs(np.linspace(x,y,n+1)-p)-half,0)
                if np.linalg.norm(delta,axis=1).min()<w/2+radius+gap+math.dist(x,y)/(2*n):
                    raise ValueError(f"Via bank near section {k}. Increase the terminal spacing.")


def verify(d, used):
    """Guard nonlocal same-net contacts that native clearance DRC may omit."""
    w = d["width_mm"]
    margin = d["space_mm"]
    radius = (d["drill_mm"]+.5)/2
    nodes = sorted(set(p for a in used.values() for p in [a["points"][0],a["points"][-1]]))
    if d.get('via_count',1)>1:
        check_banks(d,used,nodes,radius)
    for i,p in enumerate(nodes):
        if any(math.dist(p,q)<2*radius+margin for q in nodes[:i]):
            raise ValueError("Terminal bank is too crowded")
    rx,ry,_=frame(d)
    for k,a in used.items():
        pts=np.array(a["points"])
        delta=abs(pts-d["diameter_mm"]/2)
        if delta[:,0].max()>rx+.00001 or delta[:,1].max()>ry+outer_lead(d)+.01:
            raise ValueError("Terminal bank or polygon exceeds outline. Enlarge the board.")
        center=d["diameter_mm"]/2
        slot=d.get("slot_height_mm")
        def clearance(coords):
            delta=coords-center
            if not slot:
                return np.linalg.norm(delta,axis=-1)-d["hole_mm"]/2
            return np.linalg.norm(np.maximum(abs(delta)-[d["hole_mm"]/2,slot/2],0),axis=-1)
        if clearance(np.array(nodes)).min()<radius+margin:
            raise ValueError("Barrel inside core clearance")
        if clearance(np.vstack([pts,(pts[:-1]+pts[1:])/2])).min()<w/2+margin:
            raise ValueError("Contour is too close to the core. Increase winding size or change the opening.")
        for p in nodes:
            subset=pts[1 if tuple(pts[0])==p else 0:-1 if tuple(pts[-1])==p else None]
            if distances(p,subset[:-1],subset[1:]).min()<w/2+radius+margin:
                raise ValueError(f"Barrel near section {k}. Reduce the number of paths or width.")
        # Adjacent wraps are monotone in angle. Compare both endpoint projections.
        steps=a["steps"]
        for shift in range(steps//2,min(len(pts)-1,steps*3//2+1)):
            left,right=pts[:-shift],pts[shift:]
            if min(distances(left[:-1],right[:-1],right[1:]).min(),
                   distances(right[1:],left[:-1],left[1:]).min()) < w+margin:
                raise ValueError(f"Section {k} has insufficient turn clearance")


def overlap_area(d,a,b):
    return _area(d["diameter_mm"],d["width_mm"],frame(d),tuple(a["points"]),tuple(b["points"]))


@lru_cache(maxsize=128)
def _area(dia,width,dimensions,path_a,path_b):
    """Raster strip intersections on a shared, bounded, deterministic Cartesian grid."""
    from scipy.ndimage import distance_transform_edt
    x,y,_=dimensions
    pitch=max(.04,(max(x,y)+5)/650)
    size=2*int((max(x,y)+5)/pitch)+1
    def mask(item):
        grid=np.ones((size,size),dtype=bool)
        for u,v in zip(item,item[1:]):
            points=np.linspace(u,v,max(2,math.ceil(math.dist(u,v)/pitch*2)))
            ij=np.rint((points-dia/2)/pitch).astype(int)+size//2
            grid[ij[:,0],ij[:,1]]=False
        return distance_transform_edt(grid)<=width/2/pitch
    return float(np.sum(mask(path_a)&mask(path_b))*pitch*pitch)


def connections(d, local):
    nets={a["name"]:i+1 for i,a in enumerate(d["windings"])}
    lines=[f'(net {n} "Winding_{n}")' for n in nets.values()]
    seen=set()
    rods=0
    for k,a in local.items():
        n=nets[a["name"]]
        for end, (x,y) in enumerate((a["points"][0],a["points"][-1])):
            if not a["ports"][end] and d.get("via_count",1)>1:
                layer=a["layer"]
                layer_name="F.Cu" if layer==0 else ("B.Cu" if layer==d["boards"][0]["layers"]-1 else f"In{layer}.Cu")
                for u,v in bank_sites(d,(x,y)):
                    lines.append(f'(segment (start {100+x:.6f} {100+y:.6f}) (end {100+u:.6f} {100+v:.6f}) '
                                 f'(width {d["drill_mm"]+.5}) (layer "{layer_name}") (net {n}))')
            if (x,y) in seen:
                continue
            seen.add((x,y))
            at=f'(at {100+x:.6f} {100+y:.6f})'
            size=d["drill_mm"]+.5
            if a["ports"][end]:
                lines.append(f'(footprint "WindingPort" (layer "F.Cu") {at} '
                             f'(property "Reference" "J{n}{end+1}" (at 0 0) (layer "F.Fab") (hide yes)) '
                             f'(attr through_hole exclude_from_pos_files exclude_from_bom) '
                             f'(pad "1" thru_hole circle (at 0 0) (size {size} {size}) (drill {d["drill_mm"]}) '
                             f'(layers "*.Cu" "*.Mask") (net {n} "Winding_{n}")))')
            else:
                for u,v in bank_sites(d,(x,y)):
                    if d.get("rod_mm"):
                        rods+=1
                        lines.append(f'(footprint "ThroughRod" (layer "F.Cu") (at {100+u:.6f} {100+v:.6f}) '
                                     f'(property "Reference" "JP{rods}" (at 0 0) (layer "F.Fab") (hide yes)) '
                                     f'(attr through_hole) (pad "1" thru_hole circle (at 0 0) (size {size} {size}) '
                                     f'(drill {d["drill_mm"]}) (layers "*.Cu" "*.Mask") (net {n} "Winding_{n}")))')
                        continue
                    lines.append(f'(via (at {100+u:.6f} {100+v:.6f}) (size {size}) (drill {d["drill_mm"]}) '
                             f'(layers "F.Cu" "B.Cu") (net {n}))')
    return lines,{k:nets[a["name"]] for k,a in local.items()}

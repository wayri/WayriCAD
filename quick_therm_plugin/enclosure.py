"""Steady enclosure screen. Distances in mm, power in W and resistance in K/W."""
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import label
from scipy.spatial import cKDTree

from wayricad_runtime.enclosure import check


def snapshot(bundle):
    view = bundle.get("board_thermal_view", {})
    sources = []
    for row in view.get("components", []):
        if not row.get("in_scope"):
            continue
        ref = row["reference"]
        power = row.get("power_w")
        check(power is not None and np.isfinite(power) and power >= 0, f"{ref}: enter component watts and rerun.")
        if not power:
            continue
        check(row.get("on_board"), f"{ref}: source must be on the saved PCB.")
        sources.append({key: row[key] for key in ("reference", "bbox_mm", "position_mm", "side", "power_w")})
        if row.get("heat_path") == "board" and row.get("resistance_k_per_w"):
            sources[-1]["board_k_w"] = row["resistance_k_per_w"]
    check(sources and view.get("outline"), "Run QuickTherm with component power and a closed PCB outline first.")
    return dict(source_sha256=bundle.get("source_sha256"), outline=view["outline"],
                thickness_mm=view.get("board_thickness_mm"), sources=sources)


class Board:
    board_only = True
    fillets = ()

    def __init__(self, study, pitch, planes, resistance):
        from matplotlib.path import Path as Polygon
        self.pitch = pitch
        self.thick = float(study.get("thickness_mm") or 0)
        check(.1 <= self.thick <= 6 and 0 <= planes <= 64 and 0 < resistance <= 10000,
              "Check saved thickness, equivalent copper and package resistance.")
        polygons = study["outline"]
        vertices = np.vstack([part["outer_mm"] for part in polygons])
        self.origin = (vertices.min(0)+vertices.max(0))/2
        self.board = float(np.ptp(vertices,axis=0).max())
        check(6 <= self.board <= 400, "Supported board span is 6–400 mm.")
        radius = int(np.ceil(self.board/2/pitch))
        check(radius <= 60, "Choose a coarser grid (at most 120 cells across).")
        self.axis = np.arange(-radius,radius+1)*pitch
        x,y = np.meshgrid(self.axis,self.axis,indexing="ij")
        points = np.column_stack((x.ravel(),y.ravel())) + self.origin
        inside = np.zeros(len(points),bool)
        for part in polygons:
            mask = Polygon(part["outer_mm"]).contains_points(points)
            for hole in part.get("holes_mm",[]):
                mask &= ~Polygon(hole).contains_points(points)
            inside |= mask
        inside = inside.reshape(x.shape)
        check(label(inside)[1]==1, "Grid must resolve one connected PCB. Check outline and pitch.")
        indices = np.full((*x.shape,3),-1,int)
        indices[:,:,1][inside] = np.arange(inside.sum())
        xyz = list(zip(x[inside],y[inside],np.zeros(inside.sum())))
        loads = [0.]*len(xyz)
        codes = [2]*len(xyz)
        self.edges,self.g = [],[]
        # Sheet conductance of one square, FR4 plus equivalent continuous 35 um planes.
        check(planes*.035 <= self.thick, "Equivalent copper exceeds board thickness.")
        g = (.3*(self.thick-planes*.035)+390*planes*.035)*.001
        for axis in (0,1):
            ix = np.moveaxis(indices[:,:,1],axis,0)
            pairs = np.column_stack((ix[:-1].ravel(),ix[1:].ravel()))
            for a,b in pairs[np.all(pairs>=0,axis=1)]:
                self.edge(a,b,g)
        self.parts = []
        for source in study["sources"]:
            ref = source["reference"]
            watts = float(source["power_w"])
            theta = float(source.get("board_k_w",resistance))
            check(np.isfinite(watts) and watts>0 and 0<theta<=10000 and source["side"] in ("top","bottom"),
                  f"{ref}: check power, contact resistance and side.")
            lo,hi = np.asarray(source["bbox_mm"],float).reshape(2,2)-self.origin
            pos = np.asarray(source["position_mm"],float)-self.origin
            check(np.all(hi>lo) and np.all((pos>=lo)&(pos<=hi)), f"{ref}: check package bounds.")
            footprint = inside & (x>=lo[0]) & (x<=hi[0]) & (y>=lo[1]) & (y<=hi[1])
            if not footprint.any():
                distance = np.where(inside,np.hypot(x-pos[0],y-pos[1]),np.inf)
                check(distance.min()<=pitch, f"{ref}: outside grid.")
                footprint.flat[distance.argmin()]=True
            layer = 2 if source["side"]=="top" else 0
            check(np.all(indices[:,:,layer][footprint]<0),f"{ref}: package overlap. Refine grid or check bounds.")
            idx = len(xyz)
            indices[:,:,layer][footprint] = idx
            xyz.append((*pos,(layer-1)*pitch))
            loads.append(watts)
            codes.append(1)
            pads = indices[:,:,1][footprint]
            for pad in pads:
                self.edge(idx,pad,1/(theta*len(pads)))
            self.parts.append((idx,pads,dict(source,board_k_w=theta,grid_cells=len(pads))))
        check(self.parts, "At least one dissipating part is required.")
        self.xyz,self.heat,self.code = map(np.asarray,(xyz,loads,codes))
        self.ry = self.board/2
        self.result = {"input_sha256":hashlib.sha256(json.dumps(study,sort_keys=True,allow_nan=False).encode()).hexdigest()}
        mat = np.where(indices<0,0,self.code[indices])
        edges = np.r_[self.axis-pitch/2,self.axis[-1]+pitch/2]
        self.cells = ([edges,edges,np.arange(-1.5,2)*pitch],indices,mat)
        self.trees = {}
        for code in (1,2):
            ix = np.where(mat==code)
            coords = np.column_stack((self.axis[ix[0]],self.axis[ix[1]],(ix[2]-1)*pitch))
            self.trees[code] = (cKDTree(coords),indices[ix])

    def edge(self,a,b,g):
        self.edges.append((a,b))
        self.g.append(g)

    def regions(self,x,y,z):
        i,j,k = (np.rint(v/self.pitch).astype(int)+off for v,off in
                 zip((x,y,z),(len(self.axis)//2,len(self.axis)//2,1)))
        result = np.zeros(x.shape,int)
        mask = (i>=0)&(j>=0)&(i<len(self.axis))&(j<len(self.axis))&(k>=0)&(k<3)
        result[mask] = self.cells[2][i[mask],j[mask],k[mask]]
        return result

    def annotate(self,case,T):
        case.update(model="Horizontal equivalent PCB sheet and isothermal footprint envelopes, one cell high. "
                    "Projected radiation. No resolved pads, vias, STEP, heatsinks or trace losses.",
                    mount="PCB",origin_mm=self.origin.tolist(),air_pitch=self.pitch,
                    parts=[dict(row,package_C=float(T[idx]),board_C=float(T[pads].mean()),
                                to_board_W=float((T[idx]-T[pads].mean())/row["board_k_w"]))
                           for idx,pads,row in self.parts],
                    peak_by_material={"packages":float(T[self.code==1].max()),"PCB":float(T[self.code==2].max())})
        case.pop("clip_K_W",None)
        for row in case["history"]:
            for contact in row.get("contacts",[]):
                contact["board_xy_mm"]=(self.origin+contact["xyz_mm"][:2]).tolist()


def run(study, *, vacuum=False, radiate=True, ambient=25., pitch=2., planes=2.,
        resistance=10., budget=.5, steps=16000, progress=None, scene=None, save=None):
    from wayricad_runtime.enclosure.coupling import solve
    check(1.25<=pitch<=4 and 0<=ambient<=60 and 200<=steps<=24000, "Check pitch, ambient and iteration limit.")
    body=Board(study,pitch,planes,resistance)
    side=2*int(np.ceil((body.board/2+16)/pitch))+1
    check(vacuum or side**2*(int(np.ceil(28/pitch))+int(np.ceil(44/pitch))+1)<=550000,
          "Air domain too large. Increase pitch.")
    case=solve(body,"integrated",body.board,planes,pitch,pitch,ambient,radiate,steps,save,
               progress,16,None,vacuum,budget,5.,scene,False)
    case["source_sha256"]=study.get("source_sha256")
    case["settings"]=dict(vacuum=vacuum, radiate=radiate, ambient=ambient, pitch=pitch,
                          planes=planes, resistance=resistance, budget=budget, steps=steps)
    return case


def main():
    import argparse
    parser=argparse.ArgumentParser(description="Screen a QuickTherm board study in an enclosure")
    parser.add_argument("study",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--vacuum",action="store_true")
    parser.add_argument("--no-radiation",action="store_true")
    for option,value in [("ambient",25.),("pitch",2.),("planes",2.),("resistance",10.),("budget",.5)]:
        parser.add_argument("--"+option,type=float,default=value)
    args=parser.parse_args()
    data=json.loads(args.study.read_bytes())
    study=snapshot(data) if "board_thermal_view" in data else data
    args.output.mkdir(parents=True,exist_ok=False)
    scene={}
    case=run(study,vacuum=args.vacuum,radiate=not args.no_radiation,ambient=args.ambient,
             pitch=args.pitch,planes=args.planes,resistance=args.resistance,budget=args.budget,
             scene=scene,save=args.output/"field.npz")
    export(args.output,study,case,scene)
    print(f"Peak {case['peak_C']:.2f} °C · converged {case['converged']}")
    return 0 if case["converged"] else 2


def export(folder,study,case,scene):
    for name,value in (("study",study),("cooling",case)):
        (folder/(name+".json")).write_text(json.dumps(value,allow_nan=False,indent=2),encoding="utf-8")
    (folder/"cooling.html").write_text(scene["html"],encoding="utf-8")


if __name__=="__main__":
    raise SystemExit(main())

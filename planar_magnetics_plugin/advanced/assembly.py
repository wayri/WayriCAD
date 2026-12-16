"""E32+PLT nominal geometry and conjugate conduction. Dimensions in mm."""
import math
import numpy as np
from scipy.spatial import cKDTree
from .design import layout,check
from .routing import frame,edge_allowance
from .study import study
from .transfers import resolve


class Assembly:
    def __init__(self,d,mount,board=80.,planes=2.,pitch=1.5,host=None,vacuum=False):
        self.host=host
        self.vacuum=vacuum
        self.depth=host.thickness if host else 1.6
        check(mount in ("smd","tht","integrated"),"Choose smd, tht or integrated")
        check(64<=board<=160 and .9<=pitch<=2.5 and .25<=planes<=4,"Check host dimensions and copper coverage")
        check(d["boards"][0]["layers"]==8 and d["shape"]=="Tall rectangle" and d.get("drive")=="forward",
              "Airflow study requires the eight-layer E32 forward example")
        check(not d.get("rod_mm"),"Clear Copper rods for the plated-only CFD model")
        check(d["hole_mm"]==7.4 and d["slot_height_mm"]==21.6 and d["diameter_mm"]==22.8 and
              (.5 if mount=="integrated" else .6)<=d["drill_mm"]<=.8 and d["plating_mm"]>0 and 0<=d.get("terminal_joint_mohm",.1)<10,
              "Use the 200 W E32 coupon with 0.60–0.80 mm finished bores and known terminal resistance")
        self.mount=mount
        self.d=d
        self.board=board
        self.planes=planes
        self.xyz=[]
        self.heat=[]
        self.code=[]
        self.edges=[]
        self.g=[]
        self.pitch=pitch
        self.fillets=[]
        self.result=study(d)
        r=self.result
        check(r.get("ferrite",{}).get("assembly","").startswith("E32"),"E32 core required")
        self.local=resolve(d,r,.06,harmonic=True)
        b=d["boards"][0]
        self.thick=8*b["copper_um"]*.001+7*b["gap_mm"]
        self.rx,self.ry,_=frame(d)
        self.rx+=d["width_mm"]/2+.7
        self.ry+=edge_allowance(d)
        self.integrated=mount=="integrated"
        check(self.thick<=2.73 and self.thick>1.6,"Check stack clearance in the E32 window")
        if host:
            if self.integrated:
                check(abs(self.thick-host.thickness)<.05 and host.info["copper_layers"]==8,
                      "Integrated windings require a matching eight-layer stack thickness")
            X,Y=np.meshgrid(np.linspace(-17,17,69),np.linspace(-self.ry-1,self.ry+1,121))
            check(host.contains(X,Y).all(),"Move the centre to clear the base edges and cutouts")
        self.make_solids()
        self.winding()
        self.xyz=np.array(self.xyz)
        self.code=np.array(self.code)
        self.heat=np.array(self.heat)

    def node(self,p,code,w=0):
        self.xyz.append(p)
        self.heat.append(w)
        self.code.append(code)
        return len(self.xyz)-1

    def edge(self,i,j,g):
        if i!=j:
            self.edges.append((i,j))
            self.g.append(g)

    def regions(self,x,y,z):
        X,Y,Z=abs(x),abs(y),abs(z)
        cut=(X<3.7)&(Y<10.8)
        wings=(X>12.25)&(X<16.55)&(Y<10.8)
        card=(X<self.rx)&(Y<self.ry)&np.logical_not(cut)
        host=self.host.contains(x,y) if self.host else (X<self.board/2)&(Y<self.board/2)
        # E32 E half below, plate above. Nominal 3.18 mm winding window.
        ferrite=(X<15.875)&(Y<10.16)&(z>=-4.76)&(z<4.77)&((Z>=1.59)|(X<3.175)|(X>12.45))
        if self.integrated:
            slab=np.where(host&np.logical_not(cut|wings)&(Z<=self.thick/2),np.where(card,1,2),0)
        else:
            slab=np.where(card&(Z<=self.thick/2),1,np.where(host&(z<=-7)&(z>=-7.-self.depth),2,0))
        return np.where(ferrite,3,slab)

    def make_solids(self):
        # Body-fitted cell faces on the slots, yokes, post and board surfaces.
        def axis(stops):
            return np.unique(np.concatenate([np.linspace(a,b,max(1,math.ceil((b-a)/self.pitch))+1)
                for a,b in zip(stops,stops[1:])]))
        def sym(stops):
            a=axis(sorted(set([0,*stops,self.board/2])))
            return np.r_[-a[:0:-1],a]
        t=self.thick/2
        axes=[sym([3.175,3.7,self.rx,12.25,12.45,15.875,16.55]),
              sym([10.16,10.8,self.ry]),np.array([-7.-self.depth,-7.,-4.76,-3.17,-1.59,-t,0.,t,1.59,3.18,4.77])]
        centers=[(a[:-1]+a[1:])/2 for a in axes]
        widths=[np.diff(a) for a in axes]
        pos=np.meshgrid(*centers,indexing="ij")
        reg=self.regions(*pos)
        ids=np.full(reg.shape,-1,int)
        volume=[]
        for ijk in zip(*np.nonzero(reg)):
            c=reg[ijk]
            ids[ijk]=self.node([v[ijk] for v in pos],c)
            volume.append(np.prod([w[i] for w,i in zip(widths,ijk)]) if c==3 else 0.)
        self.cells=(axes,ids,reg)
        power=self.result["ferrite"]["core_W"]
        self.heat=(np.asarray(volume)*power/sum(volume)).tolist()
        def k(code,axis):
            if code==3:
                return 4.
            if axis==2:
                return .30
            # Fractional coverage equivalent of 35 µm copper planes in a
            # host, divided into electrically isolated spreading regions.
            return .30+(390*.035*self.planes/(self.thick if self.integrated else self.depth) if code==2 else 0.)
        for a in range(3):
            for idx in zip(*np.nonzero(reg)):
                dest=list(idx)
                j=idx[a]
                dest[a]+=1
                if j+1>=reg.shape[a]:
                    continue
                dest=tuple(dest)
                i1,i2=ids[idx],ids[dest]
                if i2<0 or (a==2 and j in (0,1)):
                    continue
                area=math.prod(w[i] for b,(w,i) in enumerate(zip(widths,idx)) if b!=a)
                R=widths[a][j]/(2*k(reg[idx],a))+widths[a][j+1]/(2*k(reg[dest],a))
                self.edge(i1,i2,area*.001/R)
        # Sealed winding-to-yoke gaps, conduction through still air.
        for start,end in [] if self.vacuum else [(3,5),(6,8)]:
            for x,y in zip(*np.where((reg[:,:,start]>0)&(reg[:,:,end]>0)&(reg[:,:,start+1]==0))):
                A=widths[0][x]*widths[1][y]
                self.edge(ids[x,y,start],ids[x,y,end],.001*A/((1.59-t)/.026+(.5*t)/.30+.8/4))
        self.trees={}
        for code in (1,2,3):
            sel=np.flatnonzero(np.array(self.code)==code)
            self.trees[code]=(cKDTree(np.asarray(self.xyz)[sel]),sel)
        self.body_count=len(self.xyz)

    def near(self,c,p):
        tree,ids=self.trees[c]
        return ids[tree.query(p)[1]]

    def winding(self):
        d=self.d
        b=d["boards"][0]
        w=d["width_mm"]
        t=b["copper_um"]*.001
        def z(i):
            return self.thick/2-t/2-i*(b["gap_mm"]+t)
        used,paths,_=layout(d)
        powers=np.array(self.result["coupled"]["strip_W"])
        terminal={}
        for bank in self.local["banks"]:
            h=bank["hf"]
            for side,i in enumerate(map(int,bank["id"].split("->"))):
                powers[i]+=h["lead_W"][side]-h["base_W"][side]
        for i,a in used.items():
            xy=np.array(a["points"])-d["diameter_mm"]/2
            arc=np.r_[0,np.cumsum(np.linalg.norm(np.diff(xy,axis=0),axis=1))]
            s=np.linspace(0,arc[-1],math.ceil(arc[-1]/.55)+1)
            xy=np.array([np.interp(s,arc,p) for p in xy.T]).T
            ds=s[1]
            for j,(x,y) in enumerate(xy):
                l=ds*(.5 if j==0 or j==len(s)-1 else 1.)
                n=self.node([x,y,z(i)],4,powers[i]*l/arc[-1])
                if j>0:
                    self.edge(n,n-1,.39*t*w/ds)
                if j in (0,len(s)-1):
                    terminal[i,int(j>0)]=n
                v=xy[min(j+1,len(s)-1)]-xy[max(j-1,0)]
                normal=np.array([-v[1],v[0]])/np.linalg.norm(v)
                for dp in (-.33,0,.33):
                    u,v=xy[j]+normal*w*dp
                    dest=self.near(1,[u,v,z(i)])
                    self.edge(n,dest,.0003*w*l/(3*(abs(self.xyz[dest][2]-z(i))+.12)))
        barrel=math.pi*(d["drill_mm"]+d["plating_mm"])*d["plating_mm"]
        for row in self.local["banks"]:
            i,j=map(int,row["id"].split("->"))
            for site,power in zip(row["sites_mm"],row["hf"]["axial_W"]):
                x,y=np.array(site)-100-d["diameter_mm"]/2
                n=self.node([x,y,(z(i)+z(j))/2],5,power)
                for end in (terminal[i,1],terminal[j,0]):
                    self.edge(n,end,.39*barrel*2/abs(z(i)-z(j)))
        # Four distinct pins. Surface mount uses copper posts ending in
        # a solder foot, THT uses a plated bore through the host.
        rho=1.724e-5*(1+.00393*(d["temperature_C"]-20))
        for name,groups in paths.items():
            amps=sum(self.result["windings"][name]["path_A"])
            for e in (0,1):
                ends=[terminal[path[-e],e] for path in groups]
                x,y,_=self.xyz[ends[0]]
                hub=self.node([x,y,0],5)
                for idx in ends:
                    self.edge(hub,idx,.39*barrel/max(.1,abs(self.xyz[idx][2])))
                if self.integrated:
                    # Copper feed through the continuous base board on two
                    # dedicated layers. No daughter-board joints.
                    dest=self.near(2,[x,math.copysign(self.ry+.6,y),0])
                    length=abs(self.xyz[dest][1]-y)
                    self.edge(hub,dest,.39*w*2*t/length)
                    self.heat[hub]+=amps**2*rho*length/(2*w*t)
                    continue
                top=-self.thick/2
                tht=self.mount=="tht"
                radius=.25
                area=math.pi*radius**2
                bottom=-7.-self.depth if tht else -6.88
                last=hub
                # Split copper pin into axial volumes with annular fillets.
                for step,h in enumerate(np.linspace(top,bottom,9)):
                    length=abs(h-self.xyz[last][2])
                    # Stepped pin shoulder below the module and 0.50 mm tip in the 0.70 mm bore.
                    area=math.pi*(radius if step==0 else .45)**2
                    n=self.node([x,y,h],6,amps**2*rho*length/area)
                    self.edge(last,n,.39*area/length)
                    last=n
                    if step not in (0,8):
                        continue
                    heat=amps**2*d.get("terminal_joint_mohm",.1)*.001
                    face=top if step==0 else (-7.-self.depth if tht else -7.)
                    r0=radius if step==0 else .45
                    self.fillet(x,y,face,r0,n,hub if step==0 else None,tht,
                                heat,name+str(e+1),step)

    def fillet(self,x,y,z,r0,pin,hub,tht,heat,name,step):
        # Tapered annular sectors around a wetted post. Radial conduction
        # to the pin, axial conduction to the pad, and azimuthal neighbours.
        sign=-1 if hub is not None or tht else 1
        height=.32 if hub is not None else .45
        levels=4
        count=12
        dz=height/levels
        outer=.60 if hub is not None else 1.05
        prev=None
        volume=[]
        ids=[]
        if hub is None:
            pad=self.node([x,y,z],5)
            for depth in ([-7-.75*self.depth,-7-.25*self.depth] if tht else [-7-.25*self.depth]):
                dest=self.near(2,[x,y,depth])
                if tht:
                    # Host plated sleeve and solder column in parallel.
                    cond=(.39*math.pi*1.14*.04+.05*math.pi*(.55**2-.45**2))/abs(z-depth)
                else:
                    cond=.0003*math.pi*outer**2/(self.depth/4)+.39*.07*2
                self.edge(pad,dest,cond)
            if not tht:
                self.edge(pin,pad,.05*math.pi*r0**2/.12)
        else:
            pad=self.node([x,y,z],5)
            self.edge(pad,hub,.39*math.pi*(self.d["drill_mm"]+self.d["plating_mm"])*self.d["plating_mm"]/abs(z))
        for l in range(levels):
            r=r0+(outer-r0)*(1-(l+.5)/levels)
            R=(r+r0)/2
            area=math.pi*(r*r-r0*r0)/count
            row=[]
            for j in range(count):
                angle=2*math.pi*j/count
                idx=self.node([x+R*math.cos(angle),y+R*math.sin(angle),z+sign*(l+.5)*dz],7)
                self.edge(pin,idx,.05*dz*math.tau*r0/count/(R-r0))
                self.edge(pad if prev is None else prev[j],idx,.05*area/(dz if l else dz/2))
                ids.append(idx)
                volume.append(area*dz)
                row.append(idx)
            for j in range(count):
                self.edge(row[j-1],row[j],.05*dz*(r-r0)/(math.tau*R/count))
            prev=row
        for idx,weight in zip(ids,volume):
            self.heat[idx]+=heat*weight/sum(volume)
        self.fillets.append((name,step,ids))

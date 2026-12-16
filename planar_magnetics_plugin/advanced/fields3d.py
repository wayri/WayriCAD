"""3D magnetostatic and electrostatic finite volumes for the E32 comparison coupon.

Coordinates in mm. Edge integrals in A or V, permeance in H or F.
Natural (zero normal flux) outer boundary. Linear materials only.
"""
import math
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import cg
from scipy.ndimage import convolve1d
from .design import check,layout
from .routing import frame, bank_sites


def gradient_system(shape,weights,impressed,fixed,values):
    ids=np.arange(math.prod(shape),dtype=np.int32).reshape(shape)
    A=sparse.csr_matrix((ids.size,ids.size))
    rhs=np.zeros(shape)
    for axis,(w,q) in enumerate(zip(weights,impressed)):
        left,right=sides(axis)
        off=sparse.csr_matrix((-w.ravel(),(ids[left].ravel(),ids[right].ravel())),shape=A.shape)
        A=A+off+off.T
        rhs[left]-=w*q
        rhs[right]+=w*q
    A.setdiag(-np.asarray(A.sum(axis=1)).ravel())
    free=~fixed.ravel()
    b=(rhs.ravel()-A@values.ravel())[free]
    M=A[free][:,free].tocsr()
    del A
    try:
        from pyamg import smoothed_aggregation_solver
        pre=smoothed_aggregation_solver(M,max_coarse=60).aspreconditioner()
    except ImportError:
        pre=sparse.diags(1/M.diagonal())
    import inspect
    tol="rtol" if "rtol" in inspect.signature(cg).parameters else "tol"
    x,info=cg(M,b,M=pre,maxiter=3000,**{tol:1e-9})
    check(info==0,"Field solve did not converge. Coarsen mesh or enable PyAMG.")
    res=np.linalg.norm(M@x-b)/max(np.linalg.norm(b),np.finfo(float).tiny)
    check(res<1e-8,"Field residual exceeds threshold")
    values[~fixed]=x
    drops=[q-np.diff(values,axis=i) for i,q in enumerate(impressed)]
    energy=sum(np.sum(w*drop**2) for w,drop in zip(weights,drops))
    return drops,float(energy),float(res)


def sides(axis):
    def side(sl):
        return tuple(sl if axis==i else slice(None) for i in range(3))
    return side(slice(None,-1)),side(slice(1,None))


def edges(widths,material):
    result=[]
    for k,width in enumerate(widths):
        a,b=sides(k)
        r=width/material
        area=widths[(k+1)%3]*widths[(k+2)%3]
        result.append(.002*area/np.maximum(r[a]+r[b],1e-30))
    return result


def winding(path,x,y):
    # Signed number of turns enclosing each cell, including the terminal closure.
    result=np.zeros((x.size,y.size))
    for (u,v),(s,t) in zip(path,path[1:]):
        if t==v:
            continue
        sel=(y>=min(v,t))&(y<max(v,t))
        result[:,sel]+=np.sign(t-v)*(x[:,None]<(u+(y[sel]-v)*(s-u)/(t-v)))
    return result


def box(width,pitch):
    a=width/(2*pitch)
    x=np.arange(-math.ceil(a),math.ceil(a)+1)
    return np.maximum(0,np.minimum(x+.5,a)-np.maximum(x-.5,-a))/(2*a)


def solve3d(d,pitch=.65,sub=1,margin=8.,mur=1800.,save=None,mode="balanced",capture=None,terminal=None,relative_mu=None):
    """Unit primary current opposed by equal secondary, or one volt between equipotential coils."""
    check(mode in ("balanced","primary","secondary","electric"),"Unknown field excitation")
    check(.24<=pitch<=1 and sub in (1,2,3) and 4<=margin<=24 and 1<=mur<=6000,"Outside mesh controls")
    from .design import preset
    ref=preset(11)
    check(all(d[k]==ref[k] for k in ("windings","width_mm","diameter_mm","hole_mm","slot_height_mm","shape","space_mm","drill_mm"))
          and len(d["boards"])==1 and d["boards"][0]["layers"]==8,"Use paired E32 preset 11")
    used=layout(d)[0]
    b=d["boards"][0]
    t=b["copper_um"]*.001
    g=b["gap_mm"]
    thick=8*t+7*g
    check(2.98>thick and 1<=b["er"]<=12,"Check stack height or dielectric")
    def axis(radius):
        m=math.ceil((radius+margin)/pitch)
        return (np.arange(-m,m)+.5)*pitch
    x,y=axis(16),axis(26)
    dz=np.array([t/sub if i%2==0 else g/sub for i in range(15) for _ in range(sub)])
    outside=np.r_[(2.98-thick)/2,np.full(4,.8),np.full(math.ceil(margin/1.5),margin/math.ceil(margin/1.5))]
    dz=np.r_[outside[::-1],dz,outside]
    z=dz.cumsum()-dz.sum()/2-dz/2
    shape=(len(x),len(y),len(z))
    check(math.prod(shape)<=1800000,"Mesh budget exceeded")
    X,Y,Z=np.ix_(x,y,z)
    width=[np.array(pitch),np.array(pitch),dz[None,None,:]]
    rx,ry,_=frame(d)
    mask=(abs(X)<rx+d["width_mm"]/2+.7)&(abs(Y)<ry+4.5)&((abs(X)>d["hole_mm"]/2)|(abs(Y)>d["slot_height_mm"]/2))
    board=mask&(abs(Z)<thick/2)
    # Simplified rectangular E32 yokes and posts. No fillets, clamps or gap.
    core=(abs(Y)<10)&(abs(X)<16)&(abs(Z)<4.69)&((abs(Z)>1.49)|(abs(X)<3.24)|(abs(X)>12.45))
    check(not np.any(core&board),"Ferrite intersects board")
    fixed=np.zeros(shape,bool)
    values=np.zeros(shape)
    q=[np.zeros(tuple(n-int(i==j) for i,n in enumerate(shape))) for j in range(3)]
    electric=mode=="electric"
    identity=np.zeros(shape,bool)
    for layer,a in used.items():
        path=np.array(a["points"])-d["diameter_mm"]/2
        start=len(outside)+layer*2*sub
        if electric:
            from scipy.spatial import cKDTree
            arc=np.r_[0,np.cumsum(np.linalg.norm(np.diff(path,axis=0),axis=1))]
            along=np.linspace(0,arc[-1],math.ceil(arc[-1]/.025)+1)
            tree=cKDTree(np.column_stack([np.interp(along,arc,v) for v in path.T]))
            dist,idx=tree.query(np.stack(np.meshgrid(x,y,indexing="ij"),axis=-1))
            metal=np.zeros(shape,bool)
            metal[:,:,start:start+sub]=(dist[:,:,None]<=d["width_mm"]/2)
            banks=[[p] if port else bank_sites(d,p) for p,port in zip(path[[0,-1]],a["ports"])]
            for u,v in (p for sites in banks for p in sites):
                metal|=((X-u)**2+(Y-v)**2<=((d["drill_mm"]+.5)/2)**2)&(abs(Z)<thick/2)
            check(not np.any(metal&fixed&(identity!=float(a["name"]=="P"))),"Electrode intersection")
            if terminal is None:
                values[metal]=float(a["name"]=="P")
            else:
                first=(0 if a["name"]=="P" else 3)+int(layer%4 in (2,3))
                v0,v1=terminal[first:first+2]
                trace=v0+(v1-v0)*along[idx]/arc[-1]
                values[metal]=np.broadcast_to(trace[:,:,None],shape)[metal]
                for (u,v),potential in ((p,t) for sites,t in zip(banks,(v0,v1)) for p in sites):
                    barrel=((X-u)**2+(Y-v)**2<=((d["drill_mm"]+.5)/2)**2)&(abs(Z)<thick/2)
                    values[barrel]=potential
            identity[metal]=a["name"]=="P"
            fixed|=metal
            continue
        amp={"balanced":1 if a["name"]=="P" else -1,"primary":int(a["name"]=="P"),"secondary":int(a["name"]=="S")}[mode]/2
        # Close projections along the terminal line. Vertical curtains cancel
        # artificial leads and restore the axial via currents between layers.
        line=path[0,1] if abs(path[0,1])>20 else path[-1,1]
        poly=np.vstack([path,[path[-1,0],line],[path[0,0],line],path[0]])
        stream=winding(poly,x,y)
        for k in range(start,start+sub):
            q[2][:,:,k-1:k+1]+=stream[:,:,None]*amp/(2*sub)
            for (u,v),sign in [(path[0],-1),(path[-1],1)]:
                sel=(y>=min(v,line))&(y<max(v,line))
                ix=int(np.argmin(abs(x[:-1]+pitch/2-u)))
                q[0][ix,sel,:k]+=sign*np.sign(line-v)*amp/sub
    if electric:
        material=np.where(board,b["er"],1.)
        material[fixed]=np.inf
        weights=edges(width,material)
        for i,w in enumerate(weights):
            a,c=sides(i)
            check(not np.any(fixed[a]&fixed[c]&(identity[a]!=identity[c])),"Unresolved dielectric gap")
            w[fixed[a]&fixed[c]]=0
        unit=8.8541878128e-12
    else:
        material=np.where(core,mur,1.)
        if relative_mu is not None:
            material[core]=relative_mu
        weights=edges(width,material)
        fixed[0,0,0]=True
        for i in (0,2):
            for axis_id in (0,1):
                q[i]=convolve1d(q[i],box(d["width_mm"],pitch),axis=axis_id,mode="constant")
        unit=4e-7*math.pi
    drops,energy,res=gradient_system(shape,weights,q,fixed,values)
    field=[]
    for axis_id,(w,drop) in enumerate(zip(weights,drops)):
        density=w*drop/(1e-6*width[(axis_id+1)%3]*width[(axis_id+2)%3])
        if electric:
            # Node potentials are defined at conductor surfaces.
            a,c=sides(axis_id)
            density/=np.minimum(material[a],material[c])
        else:
            density*=unit
        pads=[(0,0)]*3
        pads[axis_id]=(1,1)
        density=np.pad(density,pads,mode="edge")
        field.append((density[sides(axis_id)[0]]+density[sides(axis_id)[1]])*.5)
    magnitude=np.linalg.norm(field,axis=0)
    if electric:
        magnitude[fixed]=0
    if capture is not None:
        capture.update(x=x,y=y,z=z,magnitude=magnitude)
        if terminal is not None:
            capture["basis"]=np.concatenate([(drop*np.sqrt(w*unit*1e12)).ravel() for w,drop in zip(weights,drops)])
        if relative_mu is not None:
            capture.update(B_core=magnitude[core],volume=np.broadcast_to(pitch**2*width[2]*1e-9,shape)[core])
    if save:
        np.savez_compressed(save,x=x,y=y,z=z,field=np.asarray(field,dtype=np.float32),core=core,board=board,metal=fixed if electric else np.zeros_like(fixed))
    return dict(mode=mode,pitch_mm=pitch,sub=sub,margin_mm=margin,mu_r=mur,shape=shape,relative_residual=res,
                value=energy*unit*(1e12 if electric else 1e9),units="pF" if electric else "nH",
                maximum=float(magnitude.max()),field_units="V/m per V" if electric else "T/A")

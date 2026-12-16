"""Vacuum, fixed external thermal conductance distributed between two mounting pads."""
from itertools import combinations
import numpy as np
from scipy.sparse import coo_matrix,diags
from scipy.sparse.linalg import splu
from . import check


def optimize(body,rad,ambient,budget,clip,progress,strap):
    check(.001<=budget<=100 and .05<=clip<=500,"Check contact W/K and core-to-card K/W")
    # Two parallel clamp paths, each twice the total thermal resistance.
    for sign in (() if getattr(body,"board_only",False) else (-1,1)):
        body.edge(body.near(3,[sign*14,0,0]),body.near(1,[sign*10,0,0]),.5/clip)
    # Sample opposing edges and exposed lands just outside the module.
    ids=np.flatnonzero(body.code==2)
    xy=body.xyz[ids,:2]
    sites=[]
    for x,y in [(1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1),(1,-1),(-1,1)]:
        target=np.where(np.array([x,y])>0,xy.max(0)-2,xy.min(0)+2)*np.abs([x,y])
        for pt in (target,np.array([x*19.,y*(body.ry+3)])):
            ix=ids[np.argmin(np.linalg.norm(xy-pt,axis=1))]
            if all(np.linalg.norm(body.xyz[ix,:2]-body.xyz[t,:2])>5 for t in sites):
                sites.append(ix)
    check(len(sites)>=2,"No distinct contact locations")
    if strap and not getattr(body,"board_only",False):
        for sign in (-1,1):
            sites.append(body.near(3,[sign*10,0,4.77]))
    # Anchor one mount for the reference inverse. Rank updates move both
    # contacts without refactoring or leaving an artificial heat path.
    n=len(body.xyz)
    i,j=np.array(body.edges).T
    g=np.array(body.g)
    K=coo_matrix((-np.r_[g,g],(np.r_[i,j],np.r_[j,i])),shape=(n,n)).tocsc()
    K+=diags(np.bincount(np.r_[i,j],weights=np.r_[g,g],minlength=n))
    T0=ambient+273.15
    slope=4*(T0+10)**3*rad
    G=budget/2
    # Fixed 5 mm square footprints. Use the area-weighted mean surface
    # temperature and distribute the corresponding flux by overlap area.
    axes,index,regions=body.cells
    weights=[]
    for site in sites:
        x,y,z=body.xyz[site]
        layer=np.argwhere(index==site)[0,2]
        def overlap(edges,c):
            return np.maximum(0,np.minimum(edges[1:],c+2.5)-np.maximum(edges[:-1],c-2.5))
        area=np.outer(overlap(axes[0],x),overlap(axes[1],y))
        mask=(area>0)&(regions[:,:,layer]==body.code[site])
        col=np.zeros(n)
        col[index[:,:,layer][mask]]=area[mask]/area[mask].sum()
        weights.append(col)
    W=np.array(weights).T
    ref=np.flatnonzero(W[:,0])
    Kref=coo_matrix((G*np.outer(W[ref,0],W[ref,0]).ravel(),
                     (np.repeat(ref,len(ref)),np.tile(ref,len(ref)))),shape=(n,n))
    solve=splu((K+diags(slope)+Kref).tocsc(),permc_spec="MMD_AT_PLUS_A").solve
    base=solve(body.heat)
    R=np.column_stack([solve(w) for w in weights])
    pairs=list(combinations(range(len(sites)),2))
    pairs.sort(key=lambda p:(any(body.code[sites[j]]==3 for j in p),body.xyz[sites[p[1]],0]-body.xyz[sites[p[0]],0]))
    trials=[]
    best=None
    for step,pair in enumerate(pairs):
        delta=np.zeros(len(sites))
        delta[0]=-G
        delta[list(pair)]+=G
        sel=np.flatnonzero(delta)
        U=W[:,sel]
        B=R[:,sel]
        A=np.diag(1/delta[sel])+U.T@B
        def update(t):
            return t-B@np.linalg.solve(A,U.T@t)
        T=update(base)
        for iteration in range(25):
            q=rad*((T+T0)**4-T0**4)
            err=K@T+q-body.heat
            points=[sites[p] for p in pair]
            watts=G*(W[:,pair].T@T)
            err+=W[:,pair]@watts
            if np.linalg.norm(err,1)<1e-6:
                break
            T=update(solve(body.heat+slope*T-q))
        else:
            raise ValueError("Vacuum balance unresolved. Increase contact conductance or refine the mesh")
        contacts=[dict(surface="ferrite" if body.code[idx]==3 else "base",xyz_mm=body.xyz[idx].tolist(),W=float(power),C=float(ambient+power/G)) for idx,power in zip(points,watts)]
        row=dict(peak_C=float(ambient+max(T)),contacts=contacts,radiation_W=float(q.sum()),
                 step=step+1,error_W=float(err.sum()),residual_W=float(abs(err).sum()),convection_W=0.,
                 conduction_W=float(sum(watts)))
        trials.append(row)
        if best is None or row["peak_C"]<best["peak_C"]:
            best=row
            result=T.copy()+ambient
        if progress and step%5==0:
            progress(row)
    return result,dict(last=best,history=trials,baseline=trials[0],contact_W_K=budget,
                       allow_core_strap=strap,clip_K_W=clip,converged=True,air_cells=0,
                       model="Vacuum. Two 5 mm square (clipped to material) mean-temperature chassis links at wall temperature. Core clip to winding card. Fixed losses. Projected radiation optional.")

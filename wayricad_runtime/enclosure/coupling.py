"""Steady air and radiation coupling for the board and E32 models."""
import numpy as np
from scipy.sparse import coo_matrix,diags
from scipy.sparse.linalg import splu

from .air import Air
from . import check


def solve(body,mount,board,planes,pitch,solid,ambient,radiate,steps,save,progress,margin,host,vacuum,budget,clip,scene,strap):
    # Isothermal still enclosure, gravity along negative z.
    check(vacuum or mount=="integrated" or pitch<=2.5 and abs(pitch*round((-7-body.depth/2)/pitch)+7+body.depth/2)<=.8,
          "Use 2 or 1.6 mm air cells to resolve the host board")
    a=np.arange(-np.ceil((board/2+margin)/pitch),np.ceil((board/2+margin)/pitch)+1)*pitch
    z=np.arange(-np.ceil((margin+12)/pitch),np.ceil((margin+28)/pitch)+1)*pitch
    xyz=np.stack(np.meshgrid(a,a,z,indexing="ij"),axis=-1)
    reg=body.regions(*np.moveaxis(xyz,-1,0))
    # Rasterise a host thinner than an air cell on the nearest plane.
    if mount!="integrated":
        idx=np.argmin(abs(z+7+body.depth/2))
        reg[:,:,idx]=np.where(host.contains(a[:,None],a[None,:]) if host else (abs(a[:,None])<board/2)&(abs(a[None,:])<board/2),2,0)
    mask=(reg!=0).astype(np.int8)
    for side in [0,-1]:
        mask[side,:,:]=2
        mask[:,side,:]=2
        mask[:,:,side]=2
    air=None if vacuum else Air(mask,pitch,g=9.81/(ambient+283))
    coord=xyz.reshape(-1,3)
    mapping=np.full(reg.size,-1,int)
    for code in (1,2,3):
        ix=np.flatnonzero(reg.ravel()==code)
        if not len(ix):
            continue
        tree,ids=body.trees[code]
        mapping[ix]=ids[tree.query(coord[ix])[1]]
    # Six projected directions. Opposing faces exchange radiation internally.
    wall=[]
    env=[]
    pairs=[]
    for axis,k in enumerate((len(a)*len(z),len(z),1)):
        vol=np.moveaxis(np.arange(reg.size).reshape(reg.shape),axis,-1)
        for line in vol.reshape(-1,vol.shape[-1]):
            solid_ix=np.flatnonzero(mapping[line]>=0)
            if not len(solid_ix):
                continue
            env.extend(mapping[line[solid_ix[[0,-1]]]])
            for j in np.flatnonzero(np.diff(solid_ix)>1):
                pairs.append(mapping[line[solid_ix[j:j+2]]])
        if vacuum:
            continue
        for delta in (k,-k):
            ix=np.flatnonzero(mapping>=0)
            ix=ix[air.mask[ix+delta]==0]
            wall.extend(zip(mapping[ix],ix+delta))
    env=np.asarray(env)
    check(env.size>0, "No exposed surfaces resolved. Reduce the cell pitch.")

    area=(pitch*.001)**2
    ka=.0265
    mass=2*ka*pitch*.001
    K0=ambient+273.15
    eps=np.choose(body.code,[0,.9,.9,.85,.75,.4,.4,.3]) if radiate else np.zeros(len(body.xyz))
    sigma=5.670374419e-8
    ref=4*sigma*(K0+14)**3*area
    for i,j in pairs:
        if radiate and i!=j:
            body.edge(i,j,ref/(1/eps[i]+1/eps[j]-1))
    n=len(body.heat)
    def summed(ix,vals):
        return np.bincount(ix,weights=vals,minlength=n)
    i,j=np.asarray(body.edges).T
    g=np.asarray(body.g)
    rad=summed(env,eps[env])*sigma*area
    if vacuum:
        from .vacuum import optimize
        T,case=optimize(body,rad,ambient,budget,clip,progress,strap)
        if save:
            np.savez_compressed(save,xyz=body.xyz,temp=T,code=body.code)
    else:
        hot,fluid=np.array(wall).T
        diag=summed(i,g)+summed(j,g)+summed(hot,np.full(len(hot),mass))+rad*ref/(sigma*area)
        M=coo_matrix((-np.r_[g,g],(np.r_[i,j],np.r_[j,i])),shape=(n,n)).tocsc()+diags(diag)
        inverse=splu(M.tocsc(),permc_spec="MMD_AT_PLUS_A").solve
        T=np.full(n,15.)
        cell=np.flatnonzero(mapping>=0)
        load=float(body.heat.sum())
        history=[]
        air.t[cell]=T[mapping[cell]]
        for k in range(steps//100):
            stats=air.run(100)
            conv=summed(hot,air.t[fluid]*mass)
            old=T
            T=inverse(body.heat+conv+rad*(ref/(sigma*area)*T-((T+K0)**4-K0**4)))
            air.t[cell]=T[mapping[cell]]
            radiation=float(rad@((T+K0)**4-K0**4))
            qair=float(mass*np.sum(T[hot]-air.t[fluid]))
            qwall=0.
            for stride in air.stride:
                for sign in (-1,1):
                    ix=air.active[air.mask[air.active+sign*stride]==2]
                    qwall+=mass*air.t[ix].sum()
            change=float(np.max(abs(T-old)))
            entry=dict(step=100*(k+1),peak_C=float(T.max()+ambient),delta_C=change,
                       radiation_W=radiation,convection_W=qair,wall_W=float(qwall),
                       error_W=float(load-radiation-qwall),**stats)
            history.append(entry)
            if progress and k%5==0:
                progress(entry)
            if k>8 and change<.025 and abs(entry["error_W"])<load*.01 and stats["relative_motion"]<.015 and stats["rms_divergence"]<.002:
                break
        T+=ambient
        if save:
            np.savez_compressed(save,xyz=body.xyz,temp=T,code=body.code,a=a,z=z,air=air.t.reshape(reg.shape)+ambient,
                                reg=reg,velocity=air.u.reshape((3,)+reg.shape))
        case=dict(model="Nominal horizontal E32, still air in an isothermal box. Projected radiation; fixed material temperatures. No forced cooling.",
                    mount=mount,board_mm=board,plane_equivalent_35um=planes,solid_pitch=solid,air_pitch=pitch,
                    air_cells=len(air.active),solid_nodes=n,ambient_C=ambient,radiation=radiate,margin_mm=margin,
                    load_W=load,history=history,peak_C=float(max(T)),last=entry,
                    converged=bool(change<.025 and abs(entry["error_W"])<load*.01 and stats["relative_motion"]<.015 and stats["rms_divergence"]<.002)
        )
    case.update(environment="vacuum" if vacuum else "air",mount=mount,board_mm=board,
                plane_equivalent_35um=planes,solid_pitch=solid,solid_nodes=n,ambient_C=ambient,
                radiation=radiate,load_W=float(body.heat.sum()),peak_C=float(max(T)),
                base=host.info if host else None,
                peak_by_material={name:float(T[body.code==i].max()) for i,name in enumerate(
                    ("","laminate","base","ferrite","winding","barrel","pin","solder")) if i in body.code},
                joints=[dict(terminal=name,side="host" if side else "module",C=float(max(T[ids])),min_C=float(min(T[ids]))) for name,side,ids in body.fillets],
                input_sha256=body.result["input_sha256"])


    if hasattr(body,"annotate"):
        body.annotate(case,T)
    if host:
        host.verify()
    if scene is not None:
        from .cool_scene import render
        scene["html"]=render(body,T,case,None if vacuum else (a,z,reg,air.t.reshape(reg.shape)+ambient))
    return case

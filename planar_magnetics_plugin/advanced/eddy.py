"""Magnetoquasistatic volume-current network. RMS phasors, air background."""
import numpy as np
from scipy import sparse,fft
from scipy.sparse.linalg import splu,LinearOperator,gmres
from .design import check,layout,preset


def mesh(d,nw,nt,step):
    used=layout(d)[0]
    ref=preset(11)
    check(not d.get("rod_mm"),"Eddy model does not resolve soldered rods")
    check(all(d[k]==ref[k] for k in ("windings","width_mm","diameter_mm","hole_mm","slot_height_mm","shape","space_mm","drill_mm","boards")),
          "Use the paired 175 µm E32 geometry")
    xsection=d["width_mm"]/nw
    thick=.175/nt
    # Nodes 0/1 primary terminals, 2/3 secondary terminals. 4..11 internal via ends.
    nodes=12
    links=[]
    connections={}
    for k,a in used.items():
        path=np.array(a["points"])-11.4
        arc=np.r_[0,np.cumsum(np.linalg.norm(np.diff(path,axis=0),axis=1))]
        edges=np.linspace(0,arc[-1],int(np.ceil(arc[-1]/step))+1)
        lengths=np.diff(edges)
        n=len(lengths)
        part=0 if k%4 in (0,3) else 2
        first=k%4<2
        via=4+2*(k//4*2+part//2)
        pins=[part,via] if first else [via+1,part+1]
        pos=np.column_stack([np.interp(edges,arc,v) for v in path.T])
        normal=np.gradient(pos,axis=0)[:,::-1]*[-1,1]
        normal/=np.linalg.norm(normal,axis=1)[:,None]
        xy=pos[:,None,:]+normal[:,None,:]*((np.arange(nw)+.5-nw/2)*xsection)[None,:,None]
        xyz=np.zeros((n+1,nw,nt,3))
        xyz[:,:,:,:2]=xy[:,:,None,:]
        xyz[:,:,:,2]=a["z"]+(np.arange(nt)+.5-nt/2)*thick
        ids=np.arange((n+1)*nw*nt).reshape(n+1,nw,nt)+nodes
        nodes+=ids.size-2*nw*nt
        ids-=nw*nt
        ids[0]=pins[0]
        ids[-1]=pins[1]
        connections[via+int(not first)]=np.r_[path[-1 if first else 0],a["z"]]
        # Conformal strips, using centreline length for each parallel lane.
        for axis,area in enumerate([xsection*thick,thick*lengths[0],xsection*lengths[0]]):
            sl=[slice(None) if axis==0 else slice(1,-1),slice(None),slice(None)]
            sl[axis]=slice(None,-1)
            l=tuple(sl)
            sl[axis]=slice(1,None)
            r=tuple(sl)
            vec=xyz[r]-xyz[l]
            size=vec.shape[:-1]
            lengths_eff=np.full(size,[lengths[0],xsection,thick][axis])
            links.append((ids[l].ravel(),ids[r].ravel(),((xyz[r]+xyz[l])/2).reshape(-1,3),
                          vec.reshape(-1,3),lengths_eff.ravel()/area,np.full(vec[...,0].size,k)))
    for i in range(4,12,2):
        a,b=connections[i],connections[i+1]
        check(np.linalg.norm(a[:2]-b[:2])<1e-6,"Via endpoint mismatch")
        area=d.get("via_count",1)*np.pi*(d["drill_mm"]+d["plating_mm"])*d["plating_mm"]
        links.append(([i],[i+1],[(a+b)/2],[b-a],[np.linalg.norm(a-b)/area],[-1]))
    u,v,centres,vec,ratio,layers=[np.concatenate(a) for a in zip(*links)]
    rho=1.724e-8*(1+.00393*(d["temperature_C"]-20))
    inc=sparse.csr_matrix((np.tile([1.,-1.],len(u)),(np.column_stack([u,v]).ravel(),np.repeat(np.arange(len(u)),2))),
                          shape=(nodes,len(u)))
    return inc,centres,vec,ratio*rho*1e3,layers


def kernel(centres,vectors,pitch):
    # Adjoint trilinear deposition/interpolation preserves reciprocity.
    from itertools import product
    scale=np.array([pitch,pitch,.335/2])
    points=(centres-centres.min(axis=0))/scale
    base=np.floor(points).astype(int)
    frac=points-base
    size=base.max(axis=0)+2
    padded=tuple(fft.next_fast_len(2*s) for s in size)
    shape=tuple(size)
    active=tuple(slice(0,s) for s in size)
    v=np.arange(len(base))
    data=[]
    for corner in product([0,1],repeat=3):
        weight=np.prod(np.where(corner,frac,1-frac),axis=1)
        data.append((weight,np.ravel_multi_index((base+corner).T,shape),v))
    w,i,j=map(np.concatenate,zip(*data))
    P=sparse.csr_matrix((w,(i,j)),shape=(np.prod(size),len(base)))
    coords=np.ix_(*[np.minimum(np.arange(n),n-np.arange(n))*s for n,s in zip(padded,scale)])
    dist2=sum(x*x for x in coords)
    # Regularized Green function in mm. Quasi-static, no ferrite images.
    spec=fft.rfftn(1e-10/np.sqrt(dist2+(.25*pitch)**2)).real
    def apply(current):
        field=P@(vectors*current[:,None])
        for axis in range(3):
            a=field[:,axis].reshape(shape)
            b=fft.rfftn(a,s=padded)
            field[:,axis]=fft.irfftn(b*spec,s=padded)[active].ravel()
        return np.einsum("ij,ij->i",P.T@field,vectors)
    return apply


def redistribute(d,freq,nw=3,nt=2,step=.9,pitch=.75,save=None):
    check(0<=freq<=1e6 and nw in (2,3,4,5) and nt in (2,3) and .5<=step<=1.5 and .4<=pitch<=1,"Outside AC solver budget")
    A,pos,vec,R,layers=mesh(d,nw,nt,step)
    rows=np.r_[0,2,4:A.shape[0]]
    incidence=A[rows]
    scale=1/np.sqrt(R)
    B=incidence.multiply(scale).tocsr()
    solve=splu((B@B.T).tocsc()).solve
    drive=np.zeros(A.shape[0])
    drive[:4]=[1,-1,-1,1]
    dc=B.T@solve(drive[rows])
    def project(x):
        return x-B.T@solve(B@x)
    count=[]
    j=dc.astype(complex)
    if freq:
        L=kernel(pos,vec,pitch)
        def react(x):
            return project(2*np.pi*freq*scale*L(scale*x))
        def product(x):
            return x+1j*react(x.real)-react(x.imag)
        import inspect
        tol="rtol" if "rtol" in inspect.signature(gmres).parameters else "tol"
        op=LinearOperator((len(dc),)*2,matvec=product,dtype=complex)
        correction,info=gmres(op,-1j*react(dc),restart=28,maxiter=12,callback=count.append,
                               callback_type="pr_norm",**{tol:1e-6})
        check(info==0,"AC network did not converge")
        j+=correction
        residual=np.linalg.norm(product(j)-dc)/np.linalg.norm(j)
        check(residual<1e-4,"AC KVL residual")
    else:
        residual=0.
    current=j*scale
    kcl=np.max(abs(A@current-drive))
    loss=abs(j)**2
    check(kcl<1e-6 and loss.sum()>=dc@dc*(1-1e-6),"AC conservation failure")
    if save:
        np.savez_compressed(save,mid_mm=pos,segment_mm=vec,I_rms_A=current,power_W=loss,section=layers)
    return dict(frequency_Hz=freq,dc_mohm=float(dc@dc*1000),ac_mohm=float(loss.sum()*1000),
                loss_ratio=float(loss.sum()/(dc@dc)),KCL_A=float(kcl),relative_residual=float(residual),
                iterations=len(count),branches=len(j),width_cells=nw,depth_cells=nt,step_mm=step,green_pitch_mm=pitch,
                section_mW=[float(1000*loss[layers==i].sum()) for i in range(8)],
                via_mW=float(loss[layers<0].sum()*1000),
                scope="Opposed 1 A RMS. 3D foil lattice, equipotential terminal sections, lumped axial barrels, air Green function. No ferrite feedback or displacement current.")

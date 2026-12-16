"""Reduced harmonic contact model. RMS, mm and ohms. No capacitive return or full-wave solve."""
import math
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu
from scipy.special import ive
from .design import check
from .coupled import MU0,channel


def sheet(mesh,ports,holes,face):
    """Resistance matrix in squares, relative to a grounded cut on one face."""
    xyz=np.asarray(mesh["points_mm"])
    triangles=np.asarray(mesh["triangles"])
    tri=triangles[xyz[triangles[:,0],2]==xyz[ports[face][0],2]]
    # Each right isosceles triangle contributes two half-square conductances.
    labels=np.arange(len(xyz))
    for group in holes[face]+[ports[face]]:
        labels[group]=group[0]
    ids,t=np.unique(labels[tri],return_inverse=True)
    t=t.reshape(-1,3)
    t[1::2]=t[1::2][:,[0,2,1]]
    u=t[:,[0,1]].ravel()
    v=t[:,[1,2]].ravel()
    m=len(ids)
    matrix=coo_matrix((np.repeat([.5,.5,-.5,-.5],len(u)),(np.r_[u,v,u,v],np.r_[u,v,v,u])),shape=(m,m)).tocsc()
    ref=np.searchsorted(ids,ports[face][0])
    keep=np.arange(m)!=ref
    contacts=np.searchsorted(ids[keep],[h[0] for h in holes[face]])
    rhs=np.zeros((m-1,len(contacts)))
    rhs[contacts,np.arange(len(contacts))]=1
    z=splu(matrix[keep][:,keep],permc_spec="MMD_AT_PLUS_A").solve(rhs)[contacts]
    check(np.linalg.eigvalsh(z).min()>0,"Nonpassive sheet reduction")
    return z


def slab(q):
    out=np.ones_like(q,dtype=complex)
    out[1:]=q[1:]/np.tanh(q[1:])
    return out


def partial(sites,span,radius):
    """Parallel finite filaments, external partial L only. Self radius regularization."""
    s=np.asarray(sites)*1e-3
    r=np.linalg.norm(s[:,None]-s[None,:],axis=-1)
    np.fill_diagonal(r,radius*1e-3)
    length=span*1e-3
    L=MU0/(2*np.pi)*(length*np.arcsinh(length/r)-np.hypot(length,r)+r)
    check(np.linalg.eigvalsh(L).min()>0,"Invalid axial partial inductance matrix")
    return L


def spectrum(d,r,used):
    ch=channel(d,used,r["windings"],d["frequency_kHz"],d["temperature_C"])
    n=np.arange(d["harmonics"]+1)
    duty=d["core"]["duty"]
    ramp=d.get("current_ramp_ns",0)*d["frequency_kHz"]*1e-6
    weights=2*(d["output_W"]/d["step_V"]*np.sinc(n*duty)*np.sinc(n*ramp))**2
    weights[0]*=.5
    out={}
    j=0
    for coil in r["windings"].values():
        for path in coil["paths"]:
            for a,b in zip(path,path[1:]):
                out[f"{a}->{b}"]=weights*abs(ch["I"][:,j])**2
            j+=1
    return out


def evaluate(d,mesh,ports,holes,sites,c,row,weights):
    n=len(sites)
    freq=np.arange(len(weights))*d["frequency_kHz"]*1000
    omega=2*np.pi*freq
    rho=1.724e-8*(1+.00393*(d["temperature_C"]-20))
    gamma=np.sqrt(1j*omega*MU0/rho)
    b=d["boards"][0]
    t=b["copper_um"]*1e-6
    coat=d["plating_mm"]*1e-3
    span=c["span_mm"]
    area=np.pi*(d["drill_mm"]+d["plating_mm"])*d["plating_mm"]
    foil=slab(gamma*t/2)
    square=rho/t*foil
    sides=np.array([sheet(mesh,ports,holes,i) for i in range(2)])
    barrel=rho*1000*span/area*slab(gamma*coat/2)
    rod_fraction=np.zeros_like(barrel)
    rod=np.zeros_like(barrel)
    contact=0.
    if d.get("rod_mm"):
        radius=d["rod_mm"]*.0005
        depth=b["layers"]*t+(b["layers"]-1)*b["gap_mm"]*.001
        contact=d["joint_mohm"]*.001
        x=gamma*radius
        ratio=np.ones_like(x)
        ratio[1:]=x[1:]*ive(0,x[1:])/(2*ive(1,x[1:]))
        # Outer joints and two barrel stubs in series, coaxial internal flux.
        internal=MU0/(2*np.pi)*depth*math.log(d["drill_mm"]/d["rod_mm"])
        rod=rho*depth/(np.pi*radius**2)*ratio+2*contact+1j*omega*internal
        rod+=barrel*(depth*1000/span-1)
        rod_fraction=barrel/(rod+barrel)
    axial=barrel*(1-rod_fraction)
    inductance=partial(sites,span,d["drill_mm"]/2+d["plating_mm"])
    Z=square[:,None,None]*sides.sum(axis=0)+axial[:,None,None]*np.eye(n)+1j*omega[:,None,None]*inductance
    flow=np.linalg.solve(Z,np.ones((len(freq),n,1),complex))[:,:,0]
    flow/=flow.sum(axis=1,keepdims=True)
    dc_error=float(np.max(abs(flow[0]*row["current_A"]-row["site_A"])))
    check(dc_error<1e-6,"Condensed DC and Quick PI disagree")
    squared=abs(flow)**2
    via2=squared*abs(1-rod_fraction[:,None])**2
    pin2=squared*abs(rod_fraction[:,None])**2
    sheet_w=np.einsum("fi,kij,fj->fk",flow.conj(),sides,flow).real*square.real[:,None]
    via_w=via2*barrel.real[:,None]
    pin_w=pin2*rod.real[:,None]
    power=sheet_w.sum(axis=1)+(via_w+pin_w).sum(axis=1)
    phasor=np.einsum("fi,fij,fj->f",flow.conj(),Z,flow)
    check(np.allclose(phasor.real,power,rtol=1e-8,atol=1e-12),"Harmonic power mismatch")
    check(np.max(abs(flow.sum(axis=1)-1))<1e-9,"Harmonic current balance failed")
    # Replace the uniform lead skin term in QuickTherm, retaining external proximity.
    lengths=np.array(row["lead_lengths_mm"])
    base=lengths/d["width_mm"]*(weights@square.real)
    total=float(weights@power)
    pick=[i for i in (0,1,3,9,31,127,511) if i<len(weights)]
    return dict(site_rms_A=np.sqrt(weights@squared).tolist(),barrel_rms_A=np.sqrt(weights@via2).tolist(),
                rod_rms_A=np.sqrt(weights@pin2).tolist(),joint_W_each=(contact*(weights@pin2)).tolist(),
                axial_W=(weights@(via_w+pin_w)).tolist(),lead_W=(weights@sheet_w).tolist(),base_W=base.tolist(),
                local_W=total,dc_error_A=dc_error,peak_barrel_J=float(np.sqrt(weights@via2).max()/area),
                change_half=abs(1-float(weights[:len(weights)//2+1]@power[:len(weights)//2+1])/total),
                harmonics=[dict(Hz=float(freq[k]),branch_rms_A=float(math.sqrt(weights[k])),
                                share_real=flow[k].real.tolist(),share_imag=flow[k].imag.tolist(),
                                rod_fraction_abs=float(abs(rod_fraction[k]))) for k in pick])

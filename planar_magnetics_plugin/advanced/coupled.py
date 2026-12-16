"""Balanced excitation, 1D magnetic window and reciprocal foil diffusion.

All phasors RMS. Positive primary current enters the dotted terminal.
Secondary branch variables are positive outwards, so sheet MMFs oppose.
"""
import math
import numpy as np
from .design import check

MU0=4e-7*math.pi


def channel(d,used,windings,frequency,temp,thickness_scale=1.,gap_scale=1.):
    """Unit primary current, constrained branch currents at DC and each harmonic."""
    layers=sorted(used)
    coils=list(windings.values())
    ratio=coils[0]["turns"]/coils[1]["turns"]
    counts=[len(c["paths"]) for c in coils]
    check(sum(counts)<=12 and len(layers)==d["boards"][0]["layers"],"Full window required")
    branches=sum(counts)
    basis=np.zeros((len(layers),branches))
    unit=np.zeros(branches)
    null=[]
    vias=[]
    j=0
    for side,coil in enumerate(coils):
        start=j
        for path in coil["paths"]:
            unit[j]=(ratio if side else 1)/counts[side]
            for k in path:
                basis[k,j]=(-1 if side else 1)*used[k]["turns"]
            for a,b in zip(path,path[1:]):
                vias.append((f"{a}->{b}",j,(a,b)))
            if j>start:
                null.append(np.eye(branches)[j]-np.eye(branches)[start])
            j+=1
    net=basis.sum(axis=0)
    check(abs(net@unit)<1e-10 and all(abs(net@v)<1e-10 for v in null),
          "Parallel branches must have equal turns")
    turns=np.abs(basis).sum(axis=1)
    sheet=basis/turns[:,None]
    after=basis.cumsum(axis=0)
    mid=(after-.5*basis)/turns[:,None]
    b=d["boards"][0]
    t=b["copper_um"]*1e-6*np.broadcast_to(thickness_scale,(len(layers),))
    check(np.all(t>0) and gap_scale>0,"Invalid layer build")
    depths=np.cumsum(t)-t/2+np.arange(len(t))*b["gap_mm"]*.001*gap_scale
    gap=b["gap_mm"]*.001*gap_scale
    width=d["width_mm"]*.001
    length=np.array([used[k]["length"] for k in layers])*.001
    rho=1.724e-8*(1+.00393*(temp-20))
    R=rho*length/(t*width)
    barrel=d.get("via_count",1)*math.pi*d["plating_mm"]*(d["drill_mm"]+d["plating_mm"])*1e-6
    rv=np.array([rho*abs(depths[a]-depths[b])/barrel for _,_,(a,b) in vias])
    if d.get("rod_mm"):
        from .transfers import joint
        rods=np.array([joint(dict(d,temperature_C=temp),abs(depths[a]-depths[b])*1000)
                       for _,_,(a,b) in vias])/d.get("via_count",1)
        rv=1/(1/rv+1/rods)
    V=np.eye(branches)[[j for _,j,_ in vias]]
    # Inner products give the terminal impedance via complex power.
    space=MU0*gap*length.sum()/turns.sum()/(max(turns)*(width+d["space_mm"]*.001))
    Zgap=space*(after[:-1].T@after[:-1])
    Zvia=V.T@(rv[:,None]*V)
    omega=math.tau*frequency*1000*np.arange(d["harmonics"]+1)
    z=np.sqrt(1j*omega*MU0/rho)[:,None]*t/2
    F=np.ones_like(z)
    F[1:]=z[1:]/np.tanh(z[1:])
    G=4*z*np.tanh(z)
    Z=Zvia+1j*omega[:,None,None]*Zgap
    Z+=sheet.T@((R*F)[:,:,None]*sheet)+mid.T@((R*G)[:,:,None]*mid)
    currents=np.broadcast_to(unit,(len(z),branches)).astype(complex).copy()
    if null:
        B=np.array(null).T
        system=B.T@Z
        rhs=-(system@unit)
        response=np.linalg.solve(system@B,rhs[...,None])[...,0]
        currents+=response@B.T
        check(np.max(abs(np.einsum("nij,nj->ni",system,currents)))<1e-7,"Branch KVL residual")
    check(np.max(abs(currents@net))<1e-8,"Ampere-turn imbalance")
    strip=R*(F.real*abs(currents@sheet.T)**2+G.real*abs(currents@mid.T)**2)
    holes=rv*abs(currents@V.T)**2
    port=np.einsum("ni,nij,nj->n",currents.conj(),Z,currents)
    check(np.allclose(port.real,strip.sum(axis=1)+holes.sum(axis=1),atol=1e-10) and
          np.all(port.real>0),"Foil power balance failed")
    return dict(unit=unit,via_ids=[v[0] for v in vias],I=currents,strip=strip,holes=holes,
                port=port,leak_H=float(port[1].imag/omega[1]))


def pulse(d,ch,vin,watts,freq):
    p,s=d["windings"]
    ratio=sum(p["turns"])/sum(s["turns"])
    duty=ratio*d["output_V"]/vin
    ramp=d.get("current_ramp_ns",0)*freq*1e-6
    check(0<=ramp<min(duty,1-duty),"Pulse does not fit period")
    n=np.arange(len(ch["I"]))
    peak=watts/d["output_V"]/ratio
    weights=2*(peak*duty*np.sinc(n*duty)*np.sinc(n*ramp))**2
    weights[0]*=.5
    full=peak**2*(duty-ramp/3)
    path_rms=np.sqrt(weights@abs(ch["I"])**2)
    section=weights@ch["strip"]
    vias=weights@ch["holes"]
    total=float(section.sum()+vias.sum())
    half=len(n)//2+1
    return dict(copper_W=total,strip_W=section.tolist(),via_W=dict(zip(ch["via_ids"],vias.tolist())),
                rms_A=path_rms.tolist(),peak_branch_factor=float(max(path_rms/(math.sqrt(weights.sum())*ch["unit"]))),
                harmonic_change=abs(1-float(weights[:half]@ch["port"].real[:half])/total),
                unresolved_i2_fraction=max(0.,1-weights.sum()/full),
                duty=duty,leak_nH=ch["leak_H"]*1e9)


def coupled(d,used,windings,metal):
    ch=channel(d,used,windings,d["frequency_kHz"],d["temperature_C"])
    r=pulse(d,ch,d["step_V"],d["output_W"],d["frequency_kHz"])
    primary=next(iter(windings.values()))
    check(abs(ch["port"][0].real-sum(v["watts"] for v in windings.values())/
              sum(primary["path_A"])**2)<1e-8,"Quick PI and branch network DC disagree")
    # Standard series leakage / shunt magnetizing equivalent at the fundamental.
    r["equivalent_k"]=1/math.sqrt(1+ch["leak_H"]/(metal["incremental_uH"]*1e-6))
    r["transformer_efficiency"]=d["output_W"]/(d["output_W"]+metal["core_W"]+r["copper_W"])
    return r

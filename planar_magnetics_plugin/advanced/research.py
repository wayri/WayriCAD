"""Distributed winding voltage bases and terminal displacement currents."""
import numpy as np
from .fields3d import solve3d
from .design import check

PORTS=["P start","P midpoint","P end","S start","S midpoint","S end"]


def capacitance(d,pitch=.6,sub=1):
    check(pitch>=.36,"Six-node extraction requires 0.36 mm or coarser")
    basis=[]
    residuals=[]
    for v in np.eye(6)[:-1]:
        state={}
        r=solve3d(d,pitch,sub,mode="electric",terminal=v,capture=state)
        residuals.append(r["relative_residual"])
        basis.append(state["basis"])
    # A uniform shift has no field. The last basis follows from gauge invariance.
    basis.append(-sum(basis))
    mat=np.array([[a@b for a in basis] for b in basis])
    tied=np.r_[np.ones(3),np.zeros(3)]
    direct=solve3d(d,pitch,sub,mode="electric")["value"]
    check(abs(tied@mat@tied-direct)<1e-5 and np.linalg.eigvalsh(mat).min()>-1e-6,
          "Capacitance energy or tied-port check failed")
    return dict(ports=PORTS,matrix_pF=mat.tolist(),tied_pF=float(tied@mat@tied),
                independent_tied_pF=direct,max_residual=max(residuals),pitch_mm=pitch,sub=sub,
                scope="Linear voltage along each layer. Parallel midpoint voltages assumed equal. Closed electrostatic domain.")


def ferrite(d,table,frequency,peak_A,pitch=.6,sub=1):
    """Peak-amplitude fixed point for real secant permeability. Loss is perturbative."""
    f=np.asarray(table["Hz"],float)
    b=np.asarray(table["T"],float)
    mu=np.asarray(table["mu"],float)
    tan=np.asarray(table["tan_delta"],float)
    check(f.ndim==b.ndim==1 and min(len(f),len(b))>=2 and (np.diff(f)>0).all()
          and (np.diff(b)>0).all() and f[0]>0 and b[0]==0 and f[0]<=frequency<=f[-1]
          and 0<peak_A<=10 and mu.shape==tan.shape==(len(f),len(b))
          and np.all((mu>=1)&(mu<=6000)) and np.all((tan>=0)&(tan<=.15))
          and bool(table["source"]) and np.isfinite(table["temperature_C"])
          and all(np.isfinite(a).all() for a in [f,b,mu,tan]),"Invalid material or outside measured range")
    def line(a):
        return [np.interp(np.log(frequency),np.log(f),col) for col in a.T]
    mc,tc=line(mu),line(tan)
    check(np.all(np.diff(b/mc)>0),"Nonmonotone B/H curve")
    current=mc[0]
    history=[]
    for i in range(24):
        state={}
        r=solve3d(d,pitch,sub,mode="primary",capture=state,relative_mu=current)
        B=state["B_core"]*peak_A
        check(B.max()<=b[-1],"Core field exceeds supplied material data")
        target=np.interp(B,b,mc)
        error=float(np.max(abs(target/current-1)))
        history.append(error)
        if error<.002:
            loss=np.pi*frequency*B**2*np.interp(B,b,tc)/(4e-7*np.pi*current)
            return dict(peak_T=float(B.max()),loss_W=float(loss@state["volume"]),
                        L_secant_uH=r["value"]*.001,iterations=history,frequency_Hz=frequency,
                        peak_excitation_A=peak_A,material=table,pitch_mm=pitch,sub=sub,
                        scope="Primary sinusoid, open secondary. Local amplitude-dependent permeability. First-order loss, no hysteresis trajectory.")
        current=.45*current+.55*target
    raise ValueError("Nonlinear permeability did not converge")

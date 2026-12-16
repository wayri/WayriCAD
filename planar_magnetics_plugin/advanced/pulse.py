"""Linear pulse transformer, exact piecewise-linear state propagation."""
import math
import numpy as np
from scipy.linalg import expm
from .design import check,positive


def template(index):
    from .design import preset
    d=preset(11)
    for k in ("current_ramp_ns","harmonics","output_W","output_V"):
        del d[k]
    p,s={12:(2,2),13:(2,1),14:(1,2)}[index]
    d["windings"][0]["turns"]=[p,p]
    d["windings"][1]["turns"]=[s,s]
    d.update(drive="pulse",frequency_kHz=200,step_V=10,rise_ns=20,temperature_C=25,
             auto_core=False,core=None,pulse=dict(width_ns=500,reset_ns=500,reset_V=10,dead_ns=200,
                source_ohm=10,load_ohm=100,load_pF=100,leak_nH=50,AL_nH=8750,area_mm2=119,
                limit_mT=160))
    return d


def simulate(d,rp,rs,resolution=1):
    q=d["pulse"]
    check(len(d["windings"])==2 and d.get("core") is None and not d.get("auto_core"),
          "Pulse mode uses the explicit AL and core area in Pulse settings. Disable automatic core selection.")
    positive(d["frequency_kHz"],d["rise_ns"],d["step_V"],rp,rs)
    for key in ("width_ns","source_ohm","load_ohm","load_pF","leak_nH","AL_nH","area_mm2","limit_mT"):
        positive(q[key])
    for key in ("dead_ns","reset_V","reset_ns"):
        check(math.isfinite(q[key]) and q[key]>=0,"Use nonnegative reset magnitude, duration and dead time")
    np_,ns=[sum(w["turns"]) for w in d["windings"]]
    n=np_/ns
    period=1e6/d["frequency_kHz"]
    edge=d["rise_ns"]
    high=q["width_ns"]
    reset=q["reset_ns"]
    vin=d["step_V"]
    neg=q["reset_V"]
    check(high>edge and (reset>edge or reset==neg==0),"Widths are measured at half height and must exceed the edge time. Use two zeros for no reset.")
    parts=[(edge,0,vin),(high-edge,vin,vin),(edge,vin,0),(q["dead_ns"],0,0)]
    if reset:
        parts.extend([(edge,0,-neg),(reset-edge,-neg,-neg),(edge,-neg,0)])
    remain=period-sum(p[0] for p in parts)
    check(remain>=-1e-8,"Positive pulse, edges, dead time and reset must fit one period")
    parts.append((max(0.,remain),0,0))
    # State [primary A, magnetizing A, secondary V]. Time in ns.
    lm=q["AL_nH"]*np_**2
    lk=q["leak_nH"]
    load=q["load_ohm"]
    cap=q["load_pF"]*.001
    resistance=rp+q["source_ohm"]
    sec=n*n*rs
    A=np.array([[-(resistance+sec)/lk,sec/lk,-n/lk],
                [sec/lm,-sec/lm,n/lm],[n/cap,-n/cap,-1/(load*cap)]])
    check(np.isfinite(A).all() and max(abs(A.ravel()))<1e6 and period<1e9,"Unreasonable pulse parameters")
    # Augment with source voltage and its slope. Each interval is affine.
    G=np.zeros((5,5))
    G[:3,:3]=A
    G[0,3]=1/lk
    G[3,4]=1
    cycle=np.eye(4)
    steps=[]
    poles=np.linalg.eigvals(A)
    osc=max(abs(poles.imag))
    # Keep the rapid part until all oscillatory modes have decayed by exp(-16).
    fast=max([16/-z.real for z in poles if abs(z.imag)>0]+[0.])
    for duration,start,end in parts:
        if not duration:
            continue

        slope=(end-start)/duration
        M=expm(G*duration)
        cycle=np.vstack((np.column_stack((M[:3,:3],M[:3,3:]@[start,slope])),[0,0,0,1]))@cycle
        initial=min(fast,duration)
        for length,offset,rate in [(initial,0,osc),(duration-initial,initial,0)]:
            if length>0:
                count=max(48,math.ceil(length*rate*10),math.ceil(1024*length/period))*resolution
                check(count<=80000,"Time resolution exceeds budget. Reduce pulse period or oscillation frequency.")
                steps.append((length,start+slope*offset,slope,count,expm(G*(length/count))))
    lhs=np.eye(3)-cycle[:3,:3]
    check(np.linalg.cond(lhs)<1e12,"Ill-conditioned periodic state")
    steady=np.linalg.solve(lhs,cycle[:3,3])
    state=np.column_stack([np.zeros(3),steady])
    samples=[state.copy()]
    times=[0.]
    volt=[0.]
    for duration,start,slope,count,M in steps:
        z=np.vstack([state,[start]*2,[slope]*2])
        t=times[-1]
        for j in range(1,count+1):
            z=M@z
            samples.append(z[:3])
            times.append(t+j*duration/count)
            volt.append(z[3,0])
        state=z[:3]
    check(np.allclose(state[:,1],steady,rtol=1e-6,atol=1e-8),"Periodic state did not close")
    time=np.array(times)
    ip,im,vo=np.array(samples).transpose(1,0,2)
    flux=im*lm/(np_*q["area_mm2"])
    isec=n*(ip-im)
    def mean(x):
        return float(np.sum((x[1:]+x[:-1])*.5*np.diff(time))/period)
    def rms(x):
        return math.sqrt(mean(x[:,1]**2))
    target=vin/n*load/(load+rs+resistance/n**2)
    def crossing(value):
        idx=np.flatnonzero((vo[:,1]>=value)&(time<=high))
        if len(idx)==0 or idx[0]==0:
            return None
        j=idx[0]
        return float(time[j-1]+(time[j]-time[j-1])*(value-vo[j-1,1])/(vo[j,1]-vo[j-1,1]))
    t10,t90=crossing(.1*target),crossing(.9*target)
    head,tail=np.interp([edge+.1*(high-edge),high-.1*(high-edge)],time,vo[:,1])
    budget=vin*high-neg*reset
    peak=float(np.max(abs(flux)))
    warnings=[]
    if abs(budget)>1e-6*vin*high:
        warnings.append("Unbalanced drive volt-seconds · check reset and DC bias")
    if peak>=q["limit_mT"]:
        warnings.append("Flux limit exceeded · linear predictions unreliable")
    if t10 is None or t90 is None:
        warnings.append("No resolved 10–90% transition within the pulse")
    loss=mean(ip[:,1]**2)*resistance+mean(isec[:,1]**2)*rs+mean(vo[:,1]**2)/load
    power=mean(np.asarray(volt)*ip[:,1])
    check(power>0 and abs(loss-power)/power<.005,"Time sampling fails power balance")
    return dict(turns=[np_,ns],Lm_uH=lm*.001,target_V=target,period_ns=period,
                primary_rms_A=rms(ip),secondary_rms_A=rms(isec),
                positive_Vus=vin*high*.001,residual_Vus=budget*.001,
                rise_ns=None if t10 is None or t90 is None else t90-t10,
                droop_pct=float(100*(head-tail)/head) if head>.05*target else None,
                overshoot_pct=float(100*(vo[time<=high,1].max()/target-1)),
                min_V=float(vo[:,1].min()),max_V=float(vo[:,1].max()),peak_mT=peak,
                first_end_mT=float(flux[-1,0]),bias_mT=mean(flux[:,1]),
                power_residual_fraction=abs(loss-power)/power,flags=warnings,
                trace=dict(time_ns=times,source_V=volt,first_V=vo[:,0].tolist(),output_V=vo[:,1].tolist(),
                           primary_A=ip[:,1].tolist(),secondary_A=isec[:,1].tolist(),
                           first_mT=flux[:,0].tolist(),periodic_mT=flux[:,1].tolist()))


def evaluate(d,geometry):
    import json,hashlib
    from .study import dc,interfaces
    from .routing import routed
    used,paths,layers=geometry
    check(len(paths)==2 and routed(d),"Pulse analysis requires two routed windings on one PCB")
    names=[w["name"] for w in d["windings"]]
    ohms=[dc(d,used,paths[name],1.)["ohm"] for name in names]
    result=simulate(d,*ohms)
    winds={}
    for name,w,key in zip(names,d["windings"],("primary_rms_A","secondary_rms_A")):
        winds[name]=dict(dc(d,used,paths[name],result[key]),turns=sum(w["turns"]))
    return dict(windings=winds,pulse=result,routed=True,
                interfaces=interfaces(d,used,layers),core_options=[],ferrite=None,air_reference=None,
                si_straight_reference=None,input_sha256=hashlib.sha256(json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest(),
                status=" · ".join(result["flags"]) or "Linear pulse study · verify core, load and isolation")


def describe(p):
    def fmt(x):
        return "unresolved" if x is None else f"{x:.3g}"
    return [f'PULSE   ·   {p["turns"][0]}:{p["turns"][1]} turns   ·   Lm {p["Lm_uH"]:.3g} µH',
            f'Output {p["min_V"]:.3g} to {p["max_V"]:.3g} V    10–90% {fmt(p["rise_ns"])} ns    droop {fmt(p["droop_pct"])}%',
            f'Positive {p["positive_Vus"]:.4g} V·µs    net {p["residual_Vus"]:.4g} V·µs    peak |B| {p["peak_mT"]:.3g} mT',
            *p["flags"],"Linear RLC · explicit leakage and effective load C · no isolation rating",""]



def waveform_svg(p):
    t=p["trace"]
    parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 660" font-family="sans-serif" fill="#163044">',
           '<rect width="1080" height="660" fill="#f5f8fb"/>',
           f'<text x="44" y="46" font-weight="bold" font-size="25">Pulse transformer   /   {p["turns"][0]}:{p["turns"][1]} turns</text>',
           '<text x="44" y="78">Linear RLC model   ·   Blue source   ·   Orange first cycle   ·   Teal periodic</text>']
    for j,(label,keys) in enumerate([("Voltage (V)",["source_V","first_V","output_V"]),
                                     ("Flux density (mT)",["first_mT","periodic_mT"])]):
        y=125+260*j
        low=min(min(t[k]) for k in keys)
        high=max(max(t[k]) for k in keys)
        def ordinate(v):
            return y+188*(high-v)/(high-low)
        parts.append(f'<text x="90" y="{y-12}" font-weight="bold">{label}</text><rect x="90" y="{y}" width="948" height="188" fill="white"/>')
        for val in (high,0.,low):
            f=ordinate(val)
            parts.append(f'<path d="M90 {f}h948" stroke="#d3e0e9"/><text x="82" y="{f+4}" text-anchor="end">{val:.3g}</text>')
        for k in keys:
            color={"source_V":"#4272c5","first_V":"#e48222","output_V":"#007b75","first_mT":"#e48222","periodic_mT":"#007b75"}[k]
            points=" ".join(f"{90+948*x/p['period_ns']:.2f},{ordinate(v):.2f}" for x,v in zip(t["time_ns"],t[k]))
            parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.6" points="{points}"/>')
    for i in range(6):
        parts.append(f'<text x="{90+i*189.6}" y="600" text-anchor="middle">{p["period_ns"]*i/5:.4g}</text>')
    parts.append('<text x="485" y="630">Time (ns)</text></svg>')
    return "".join(parts)

"""Coreless differential weak-signal links. Geometry in mm, circuit in SI."""
import hashlib
import json
import math
import numpy as np
from scipy.special import ellipk,ellipe
from .design import board,check,positive


def template(magnetic=True,multi=False):
    b=board(4 if multi else 2)
    b.update(copper_um=35,gap_mm=.20)
    return dict(schema=1,drive="coupler",shape="Circle",diameter_mm=16.,width_mm=.25,space_mm=.25,
                drill_mm=.35,hole_mm=0.,plating_mm=.025,temperature_C=25.,frequency_kHz=1000.,
                rise_ns=20.,step_V=.010,field_T=None,si_reference_mm=None,core=None,auto_core=False,
                boards=[b],windings=[],link=dict(mode="magnetic" if magnetic else "capacitive",
                layers=[1,2,3,4] if multi else [1,2],turns=7,source_ohm=50.,load_ohm=10000.,
                input_pF=5.,duty_pct=50.,threshold_mV=1.))


def geometry(d):
    q=d["link"]
    mag=q["mode"]=="magnetic"
    check(mag or q["mode"]=="capacitive","Choose magnetic or capacitive")
    check(d.get("schema")==1 and d.get("core") is None and not d.get("auto_core")
          and not d["windings"] and len(d["boards"])==1 and d["shape"]=="Circle",
          "Use a coreless single-board link template")
    b=d["boards"][0]
    check(b["x"]==b["y"]==b["z"]==0,"Use local board coordinates")
    n=b["layers"]
    ids=q["layers"]
    check(type(n) is int and 2<=n<=32 and n%2==0 and isinstance(ids,list) and 2<=len(ids)<=6
          and all(type(i) is int and 1<=i<=n for i in ids) and len(set(ids))==len(ids),
          "Use 2–6 distinct physical layers from an even copper stack. First layer transmits.")
    dia,w,gap=d["diameter_mm"],d["width_mm"],d["space_mm"]
    t=b["copper_um"]*.001
    positive(t,b["er"],b["gap_mm"],dia,w,gap,d["drill_mm"])
    check(10<=dia<=60 and .15<=w<=.6 and .2<=gap<=2 and .25<=d["drill_mm"]<=.5
          and .01<=t<=.105 and .04<=b["gap_mm"]<=3 and 1<=b["er"]<=15 and
          -40<=d["temperature_C"]<=150,"Check link dimensions, stack or temperature")
    turns=q["turns"]
    check(type(turns) is int and 1<=turns<=32,"Use an integer turn count from 1 to 32")
    r=dia/2
    pitch=w+gap
    used={}
    for j,layer in enumerate(ids):
        if mag:
            # Rotate feed positions so each terminal barrel stays clear of every other winding.
            theta=np.linspace(0,2*np.pi*turns,128*turns+1)
            radius=r-w/2-pitch*theta/(2*np.pi)
            check(radius[-1]>=2.55,"Increase diameter or reduce turns to leave space for inner contacts")
            angle=theta+2*np.pi*j/len(ids)
            xy=np.column_stack([np.cos(angle),np.sin(angle)])
            points=np.vstack([xy[0]*(r+1.05),xy*radius[:,None],xy[-1]*(radius[-1]-1.05)])+r
            traces=[(w,points.tolist())]
            ports=[points[0].tolist(),points[-1].tolist()]
        else:
            # Two broadside capsules. The second electrode is the independent return.
            plate=dia*.4
            y=r+1.45*(j-(len(ids)-1)/2)
            traces=[]
            ports=[]
            for sign in (-1,1):
                x=r+sign*dia*.25
                pad=[r+sign*(r+1.05),y]
                ports.append(pad)
                traces.extend([(plate,[[x,dia*.25],[x,dia*.75]]),(w,[[x,y],pad])])
        used[layer-1]=dict(name="TX" if not j else "RX"+str(j),layer=layer-1,board=0,x=0,y=0,
                           z=t/2+(layer-1)*(t+b["gap_mm"]),t=t,ports=ports,traces=traces,points=ports)
    return used,{},[]


def metal(d,used,names):
    lines=[]
    mag=d["link"]["mode"]=="magnetic"
    for j,(k,a) in enumerate(used.items()):
        def net(end):
            return j+1 if mag else 2*j+1+end
        def name(end):
            return a["name"] if mag else a["name"]+("_P" if end==0 else "_N")
        for end in range(1 if mag else 2):
            lines.append(f'(net {net(end)} "{name(end)}")')
        for end,(x,y) in enumerate(a["ports"]):
            lines.append(f'(footprint "CouplerPort" (layer "F.Cu") (at {100+x:.7f} {100+y:.7f}) '
                         f'(property "Reference" "J{j+1}{end+1}" (at 0 0) (layer "F.Fab") (hide yes)) '
                         '(attr through_hole exclude_from_pos_files exclude_from_bom) '
                         f'(pad "1" thru_hole circle (at 0 0) (size 0.95 0.95) (drill {d["drill_mm"]}) '
                         f'(layers "*.Cu" "*.Mask") (net {net(end)} "{name(end)}")))')
        for i,(width,points) in enumerate(a["traces"]):
            if not mag and i%2==0:
                # An electrode is an area of copper, not a dangling wide trace.
                poly=[]
                for (x,y),start in zip(points,[math.pi,0]):
                    for theta in np.linspace(start,start+math.pi,49):
                        poly.append(f"(xy {100+x+width*.5*math.cos(theta):.7f} {100+y+width*.5*math.sin(theta):.7f})")
                pts=" ".join(poly)
                lines.append(f'(zone (net {net(i//2)}) (net_name "{name(i//2)}") (layer "{names[k]}") '
                             '(hatch edge 0.5) (connect_pads yes (clearance 0.2)) (min_thickness 0.1) (filled_areas_thickness no) '
                             '(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.3)) '
                             f'(polygon (pts {pts})) (filled_polygon (layer "{names[k]}") (pts {pts})))')
                continue
            for (x,y),(u,v) in zip(points,points[1:]):
                lines.append(f'(segment (start {100+x:.7f} {100+y:.7f}) (end {100+u:.7f} {100+v:.7f}) '
                             f'(width {width:.7f}) (layer "{names[k]}") (net {net(i//2)}))')
    return lines


def inductance(d,z):
    # Neumann integral for coaxial circular filaments; geometric mean distance for strip self terms.
    w=d["width_mm"]
    r=(d["diameter_mm"]-w)/2-(np.arange(d["link"]["turns"])+.5)*(w+d["space_mm"])
    def mutual(h):
        a,b=r[:,None],r[None,:]
        sep=np.where(np.eye(len(r),dtype=bool)&(h==0),.22313*w,h)
        m=4*a*b/((a+b)**2+sep**2)
        return float(np.sum(4e-10*np.pi*np.sqrt(a*b/m)*((2-m)*ellipk(m)-2*ellipe(m))))
    matrix=np.array([[mutual(abs(a-b)) for b in z] for a in z])
    check(np.linalg.eigvalsh(matrix).min()>0,"Winding spacing outside filament model. Increase dielectric gap.")
    return matrix


def circuit(d,used):
    b=d["boards"][0]
    q=d["link"]
    n=len(used)
    z=np.array([a["z"] for a in used.values()])
    cap=np.zeros((n,n))
    L=R=None
    if q["mode"]=="magnetic":
        L=inductance(d,z)
        path=np.array(next(iter(used.values()))["traces"][0][1])
        rho=1.724e-8*(1+.00393*(d["temperature_C"]-20))
        R=np.eye(n)*rho*1e6*np.linalg.norm(np.diff(path,axis=0),axis=1).sum()/(b["copper_um"]*d["width_mm"])
    else:
        dia=d["diameter_mm"]
        area=dia**2*(.4*.5+np.pi*.2**2)
        order=np.argsort(z)
        for i,j in zip(order,order[1:]):
            c=8.8541878128e-15*b["er"]*area/(abs(z[i]-z[j])-b["copper_um"]*.001)
            v=np.eye(n)[i]-np.eye(n)[j]
            cap+=.5*c*np.outer(v,v)
    return R,L,cap


def response(freq,q,R,L,C):
    n=len(C)
    omega=2j*np.pi*np.asarray(freq)[:,None,None]
    adm=omega*C
    if L is not None:
        adm+=np.linalg.inv(R+omega*L)
    term=np.array([1/q["source_ohm"]]+[1/q["load_ohm"]]*(n-1))
    adm+=np.diag(term)+omega*np.diag([0]+[q["input_pF"]*1e-12]*(n-1))
    return (np.linalg.inv(adm)[:,:,0]*term[0])


def evaluate(d,geometry):
    q=d["link"]
    used=geometry[0]
    f=d["frequency_kHz"]*1e3
    v=d["step_V"]
    duty=q["duty_pct"]*.01
    ramp=d["rise_ns"]*1e-9*f
    positive(f,v,q["load_ohm"],q["source_ohm"],q["input_pF"],q["threshold_mV"])
    check(100<=f<=1e8 and 0<ramp<min(duty,1-duty) and v<=1 and
          1<=q["source_ohm"]<=1e8 and 1<=q["load_ohm"]<=1e9,"Check frequency, width, edge, impedance or drive (up to 1 V)")
    R,L,C=circuit(d,used)
    n=np.arange(1,513)
    transfer=response(n*f,q,R,L,C)
    # Zero DC transfer at receivers. Periodic finite-rise pulses centered at half the high interval.
    spectrum=v*duty*np.sinc(n*duty)*np.sinc(n*ramp)*np.exp(-1j*np.pi*n*(duty+ramp))
    waveform=np.fft.irfft(np.pad(transfer.T*spectrum,((0,0),(1,0))),n=4096,axis=1)*4096
    axis=np.geomspace(max(1.,f/100),min(1e9,f*100),181)
    sweep=response(axis,q,R,L,C)
    outputs=[]
    for j,a in enumerate(list(used.values())[1:],1):
        peak=float(np.max(abs(waveform[j]))*1000)
        outputs.append(dict(name=a["name"],layer=a["layer"]+1,sine_mV=float(abs(transfer[0,j])*v*1000),
                     phase_deg=float(np.angle(transfer[0,j],deg=True)),pulse_peak_mV=peak,
                     margin_mV=peak-q["threshold_mV"],pulse_mV=(waveform[j]*1000).tolist(),
                     gain_dB=(20*np.log10(np.maximum(abs(sweep[:,j]),1e-15))).tolist()))
    link=dict(mode=q["mode"],layers=q["layers"],frequency_Hz=f,source_mV=v*1000,
              sweep_Hz=axis.tolist(),outputs=outputs,period_ns=1e9/f,
              L_nH=None if L is None else (L*1e9).tolist(),R_ohm=None if R is None else float(R[0,0]),
              differential_pF=None if L is not None else (C*1e12).tolist(),
              threshold_mV=q["threshold_mV"],limited_edge=ramp*512<2)
    return dict(link=link,windings={},routed=True,input_sha256=hashlib.sha256(
                json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest(),
                status="Small-signal screen · verify bandwidth, noise and isolation")



def describe(link):
    out=[f'CORELESS   ·   {link["mode"]}   ·   {link["source_mV"]:.4g} mV   ·   {link["frequency_Hz"]/1e6:g} MHz',
         f'TX L{link["layers"][0]}   ·   sine peak / phase / pulse |peak| / margin to {link["threshold_mV"]:g} mV']
    for a in link["outputs"]:
        out.append(f'{a["name"]} L{a["layer"]}    {a["sine_mV"]:.4g} mV    {a["phase_deg"]:.1f}°    {a["pulse_peak_mV"]:.4g} mV    {a["margin_mV"]:+.3g} mV')
    if link["L_nH"] is not None:
        out.append(f'Coil {link["L_nH"][0][0]:.3g} nH    {link["R_ohm"]:.4g} Ω DC    mutual to receivers (nH)  '+
                   " / ".join(f"{x:.3g}" for x in link["L_nH"][0][1:]))
    else:
        out.append("Adjacent electrode pairs only · separate differential returns")
    if link["limited_edge"]:
        out.append("Edge unresolved within 512 harmonics")
    return "\n".join(out+["Idealized modes · no receiver noise, isolation or bandwidth qualification"])


def exports(d,link):
    a=link["outputs"]
    count=len(a[0]["pulse_mV"])
    def csv(key,axis,label):
        header=",".join([label]+[x["name"] for x in a])
        return header+"\n"+"".join(",".join(f"{v:.10g}" for v in row)+"\n" for row in zip(axis,*(x[key] for x in a)))
    return {"signal.csv":csv("pulse_mV",np.arange(count)*link["period_ns"]/count,"time_ns / mV"),
            "gain.csv":csv("gain_dB",link["sweep_Hz"],"Hz / dB")}

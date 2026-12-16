"""3C95 screening at 100 °C and infinite-foil harmonic loss. SI units internally."""
import math
from functools import lru_cache
from .design import check, positive
from .routing import frame, routed

# FERROXCUBE E32/6/20/R with recessed plate, E43/10/28 with matching half.
# Effective area, minimum area, path, volume, nominal AL, pole limits, window.
CATALOG = [
    ("E32/6/20/R + PLT32/20/3.2/R",130,119,35.1,4560,8750,6.48,20.73,24.9,2.98),
    ("E43/10/28 + E43/10/28",229,229,61.1,13900,9700,8.3,28.5,34.7,10.54),
]


def select(d,turns):
    b = d["boards"][0]
    height = b["layers"]*b["copper_um"]*.001+(b["layers"]-1)*b["gap_mm"]
    limit = d.get("flux_limit_mT",160)
    positive(limit)
    options = []
    for name,ae,amin,le,ve,al,pole,depth,span,window in CATALOG:
        swing = d["step_V"]*d["core"]["duty"]*1e6/(d["frequency_kHz"]*turns*amin)
        reasons=[]
        if swing>limit:
            reasons.append("minimum-area flux swing")
        if height+.25>window:
            reasons.append("stack height")
        if len(d["boards"])!=1 or not routed(d) or not d.get("slot_height_mm"):
            reasons.append("requires one slotted winding board")
        elif d["hole_mm"] < pole+.5 or d["slot_height_mm"] < depth+.5:
            reasons.append("centre post clearance")
        if d["diameter_mm"]+1.4+.4>span:
            reasons.append("board width")
        options.append(dict(name=name,area_mm2=ae,minimum_mm2=amin,path_mm=le,volume_mm3=ve,
                            AL_nH=al, worst_swing_mT=swing, blockers=reasons))
    return options


def ferrite(d, choice, turns):
    """Anhysteretic surrogate. Refer nonlinear excess MMF to nominal assembly AL."""
    core = d["core"]
    duty = core["duty"]
    reset = core.get("reset_fraction",duty)
    positive(reset)
    check(duty+reset<=1, "Reset and on-time exceed a period")
    f = d["frequency_kHz"]*1000
    area = choice["area_mm2"]*1e-6
    swing = d["step_V"]*duty/(turns*area*f)
    bias = core.get("start_mT",0)*.001
    peak = max(abs(bias),abs(bias+swing))
    check(math.isfinite(peak),"Check flux offset")
    mu = 4e-7*math.pi*5000
    # Steep monotone knee, constrained by typical 410 mT at 1200 A/m.
    coefficient = (1200-.410/mu)/.410**10
    length = choice["path_mm"]*.001
    al = core["AL_nH"] if core.get("AL_nH") is not None else choice["AL_nH"]
    positive(al)
    mmf = area*peak/(al*1e-9) + length*coefficient*peak**10
    slope = area/(al*1e-9)+length*10*coefficient*peak**9
    in_range = peak<=.410 and 100000<=f<=400000
    out=dict(temperature_C=100, peak_mT=peak*1000, L0_uH=turns**2*al*.001,
             incremental_uH=turns**2*area/slope*1e6 if in_range else None,
             exciting_peak_A=mmf/turns if in_range else None,
             assumed_reset_V=d["step_V"]*duty/reset, within_screen=in_range)
    # Normalize iGSE to a sinusoid. Exponents are assumptions, not measured fits.
    alpha,beta = core.get("alpha",1.5),core.get("beta",2.5)
    check(1<alpha<3 and alpha<=beta<=4, "Check Steinmetz exponents")
    mean_cos = math.gamma((alpha+1)/2)/(math.sqrt(math.pi)*math.gamma(1+alpha/2))
    ratio = (duty**(1-alpha)+reset**(1-alpha))/(math.pi**alpha*mean_cos)
    out.update(alpha=alpha,beta=beta,core_W=(
        290000*choice["volume_mm3"]*1e-9*(f/100000)**alpha*(swing/.4)**beta*ratio
        if in_range else None))
    return out


def foil(x):
    """Dimensionless skin and external-field terms. x = foil thickness / (2 skin depths)."""
    if x<.002:
        return 1+4*x**4/45,16*x**4/3
    if x>25:
        return x,4*x
    a=2*x
    return (x*(math.sinh(a)+math.sin(a))/(math.cosh(a)-math.cos(a)),
            4*x*(math.sinh(a)-math.sin(a))/(math.cosh(a)+math.cos(a)))


def copper(d,used,windings):
    pulse = d.get("drive")=="forward" and len(windings)==2
    duty = d["core"]["duty"] if pulse else 1
    ramp=d.get("current_ramp_ns",0)*d["frequency_kHz"]*1e-6 if pulse else 0
    rms2=duty-ramp/3
    harmonics = d.get("harmonics",64) if pulse else 1
    check(type(harmonics) is int and 1<=harmonics<=512,"Use 1–512 harmonics")
    rho = 1.724e-8*(1+.00393*(d["temperature_C"]-20))
    data=[]
    for k,a in sorted(used.items()):
        amps=windings[a["name"]]["path_A"][a["strand"]]
        sense=1 if a["name"]==next(iter(windings)) else -1
        data.append((k,a,amps,sense*amps*a["turns"]))
    # Cumulative opposing sheet MMF is meaningful only for a balanced forward pair.
    balanced = (pulse and len(windings)==2 and len(d["boards"])==1 and
                abs(sum(row[3] for row in data))<1e-6*max(abs(row[3]) for row in data))
    results=[]
    prior=0
    for k,a,amps,mmf in data:
        resistance=rho*1000*a["length"]/(d["width_mm"]*a["t"])
        field=(prior+mmf/2)/mmf if balanced else 0
        prior+=mmf
        excess,factor,weight_sum=spectrum(harmonics,duty,ramp,rms2,pulse,rho,d["frequency_kHz"],a["t"])
        proximity=factor*field**2
        base=amps**2*resistance
        results.append(dict(section=k,winding=a["name"],skin_extra_W=base*excess,
                            proximity_W=base*proximity if balanced else None))
    dc=sum(w["watts"] for w in windings.values())
    skin=sum(r["skin_extra_W"] for r in results)
    prox=sum(r["proximity_W"] for r in results) if balanced else None
    return dict(dc_RMS_W=dc,skin_extra_W=skin,proximity_W=prox,copper_W=dc+skin+(prox or 0),
                harmonics=harmonics,drive="forward pulse" if pulse else "sine sensitivity",
                omitted_mean_square_fraction=max(0,1-duty*duty/rms2-weight_sum) if pulse else 0,sections=results)


@lru_cache(maxsize=256)
def spectrum(harmonics,duty,ramp,rms2,pulse,rho,frequency,thickness):
    excess=proximity=weight_sum=0
    for n in range(1,harmonics+1):
        arg=math.pi*n*ramp
        sinc=math.sin(arg)/arg if arg else 1
        weight=2*(sinc*math.sin(math.pi*n*duty))**2/(rms2*(math.pi*n)**2) if pulse else 1
        delta=math.sqrt(rho/(math.pi*frequency*1000*n*4e-7*math.pi))
        skin,external=foil(.0005*thickness/delta)
        weight_sum+=weight
        excess+=weight*(skin-1)
        proximity+=weight*external
    return excess,proximity,weight_sum

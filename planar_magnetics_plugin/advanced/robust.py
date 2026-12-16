"""Operating-envelope comparison for the eight-layer 48 V to 12 V forward family."""
from itertools import product
import math
from .coupled import channel,pulse
from .design import check,layout
from .loss import ferrite,select
from .optimize import candidate
from .study import study

DEFAULTS=dict(inputs_V=[40,48,56],loads_W=[50,100,200],frequencies_kHz=[180,200,220],
              copper_C=[25,100],build_fraction=.05,al_fraction=.25,
              max_branch_factor=1.10,max_overlap_pF=250,min_reset_reserve=.1,
              min_efficiency=.95,fit_allowance_mm=.25)


def envelope(d,r,limits=None):
    """Re-regulate to 12 V at every input and assume an equal-voltage reset winding."""
    import hashlib,json
    check(hashlib.sha256(json.dumps(d,sort_keys=True,allow_nan=False).encode()).hexdigest()==r["input_sha256"],
          "Stale results")
    cfg=dict(DEFAULTS,**(limits or {}))
    check(set(cfg)==set(DEFAULTS),"Unknown operating limit")
    axes=[cfg[k] for k in ("inputs_V","loads_W","frequencies_kHz","copper_C")]
    check(all(isinstance(a,list) and 1<=len(a)<=12 for a in axes) and
          math.prod(map(len,axes))<=512 and all(math.isfinite(v) for a in axes for v in a),
          "Use finite grids, up to 512 operating conditions")
    check(min(axes[0])>0 and min(axes[1])>0 and min(axes[2])>=100 and max(axes[2])<=400 and
          min(axes[3])>=-40 and max(axes[3])<=150,"Outside operating screen")
    check(all(math.isfinite(cfg[k]) and cfg[k]>=0 for k in list(DEFAULTS)[4:]) and
          cfg["build_fraction"]<.5 and cfg["al_fraction"]<1,"Invalid tolerance or target")
    check("coupled" in r and r["ferrite"]["assembly"].startswith("E32") and
          d["boards"][0]["layers"]==8,"Choose a supported eight-layer E32 forward study")
    used=layout(d)[0]
    coils=list(r["windings"].values())
    turns=coils[0]["turns"]
    ratio=turns/coils[1]["turns"]
    core=select(d,turns)[0]
    lo=1-cfg["build_fraction"]
    thick=2-lo
    b=d["boards"][0]
    fit=2.98-(8*b["copper_um"]*.001+7*b["gap_mm"])*thick
    cap=sum(x["pF"] for x in r["interfaces"])/lo
    rows=[]
    builds=[("thin",lo,lo),("thick",thick,thick)]
    if any(len(coil["paths"])>1 for coil in coils):
        for phase in (0,1):
            foil=[lo if (used[i]["strand"]+phase)%2 else thick for i in range(8)]
            builds.append(("mismatch"+str(phase),foil,1.))
    for f,temp,(case,foil,scale) in product(axes[2],axes[3],builds):
        ch=channel(d,used,r["windings"],f,temp,foil,scale)
        for vin,power in product(*axes[:2]):
            s=pulse(d,ch,vin,power,f)
            duty=s["duty"]
            check(2*duty<=1,"Equal-voltage reset is impossible at this input")
            drive=dict(d,step_V=vin,frequency_kHz=f,core=dict(d["core"],duty=duty,reset_fraction=duty,
                       AL_nH=(d["core"].get("AL_nH") or core["AL_nH"])*(1-cfg["al_fraction"])))
            m=ferrite(drive,core,turns)
            check(m["within_screen"],"Outside nonlinear core screen")
            total=m["core_W"]+s["copper_W"]
            rows.append(dict(V=vin,W=power,kHz=f,copper_C=temp,build=case,scale=scale,duty=duty,
                    copper_W=s["copper_W"],core_W=m["core_W"],loss_W=total,efficiency=power/(power+total),
                    leakage_nH=s["leak_nH"],equivalent_k=1/math.sqrt(1+s["leak_nH"]*.001/m["incremental_uH"]),
                    flux_mT=vin*duty*1e6/(turns*core["minimum_mm2"]*f),
                    reset_reserve=1-2*duty,branch_factor=s["peak_branch_factor"],
                    half_grid_change=s["harmonic_change"]))
    minima=("equivalent_k","efficiency","reset_reserve")
    worst={key:(min if key in minima else max)(a[key] for a in rows) for key in
           (*minima,"branch_factor","leakage_nH","flux_mT","loss_W","half_grid_change")}
    worst.update(window_remaining_mm=fit,overlap_pF=cap)
    findings=[]
    for key,limit,lower in (("efficiency",cfg["min_efficiency"],True),
            ("reset_reserve",cfg["min_reset_reserve"],True),("branch_factor",cfg["max_branch_factor"],False),
            ("window_remaining_mm",cfg["fit_allowance_mm"],True),("overlap_pF",cfg["max_overlap_pF"],False),
            ("flux_mT",d["flux_limit_mT"],False)):
        if (worst[key]<limit if lower else worst[key]>limit):
            findings.append(key)
    return dict(limits=cfg,worst=worst,blockers=findings,corners=rows,
                worst_loss=max(rows,key=lambda row:row["loss_W"]),input_sha256=r["input_sha256"],
                scope="Sensitivity only. Ideal regulation and equal reset. No controller or hardware verdict.")


def frontier(entries):
    eligible=[row for row in entries if not row["blockers"]]
    keys=["loss_W","leakage_nH","branch_factor","overlap_pF"]
    def vector(row):
        w=row["worst"]
        return [w[k] for k in keys]+[1-w["efficiency"],1-w["equivalent_k"],-w["window_remaining_mm"]]
    for row in entries:
        x=vector(row)
        row["pareto"]=not row["blockers"] and not any(
            all(a<=b for a,b in zip(vector(other),x)) and any(a<b for a,b in zip(vector(other),x))
            for other in eligible)
    # Equal weight normalized regret in loss, leakage, worst efficiency and imbalance.
    if eligible:
        for row in eligible:
            def regret(key):
                vals=[a["worst"][key] for a in eligible]
                frac=(row["worst"][key]-min(vals))/max(1e-9,max(vals)-min(vals))
                if max(vals)-min(vals)<1e-9:
                    return 0
                return 1-frac if key=="efficiency" else frac
            row["regret"]=sum(regret(k) for k in ("loss_W","leakage_nH","efficiency","branch_factor"))/4
    return sorted(entries,key=lambda row:(not row["pareto"],row.get("regret",2),row["worst"]["loss_W"]))


def compare(limits=None):
    entries=[]
    for style in ("original","split-primary","split-secondary","paired","parallel","transposed","alternating","sandwich"):
        for um in (140,175,200):
            d=candidate(style,3. if style in ("alternating","sandwich") else 2.,um)
            r=study(d)
            e=envelope(d,r,limits)
            e["corner_count"]=len(e.pop("corners"))
            entries.append(dict(e,style=style,design=d,nominal=r["coupled"]))
    return frontier(entries)

"""Shared bounded study entry for CLI and native preview."""
import hashlib
import json
from .design import check
from .research import capacitance,ferrite
from .emission import compare,paper,spectrum
from .eddy import redistribute
from .published import reconstruct


def templates(d):
    return {
        "copper":dict(freq=d["frequency_kHz"]*1000,nw=3,nt=2,step=.9,pitch=.75),
        "matrix":dict(pitch=.6,sub=1),
        "emissions":dict(pitch=.6,sub=1,delta_V=[d["step_V"],d["step_V"]/2,0,0,0,0],
                         delay_ns=[0]*6,rise_ns=d["rise_ns"],receiver_ohm=50,return_nH=100,wire_m=.1,
                         distance_m=10,harmonics=250),
        "ferrite":dict(frequency=d["frequency_kHz"]*1000,peak_A=.26,pitch=.8,sub=1,
                       table=dict(Hz=[1e5,3e5],T=[0,.1,.25,.5],mu=[[2000,1900,1500,600],[1850,1700,1200,450]],
                                  tan_delta=[[.01]*4,[.03]*4],temperature_C=100,
                                  source="Synthetic regression material. Not 3C95.")),
        "publication":dict(pitch=.5)
    }


def run(d,kind,settings=None,folder=None):
    check(d.get("drive")!="pulse" or kind!="emissions","The EMI pulse-train fixture excludes reset. Use the forward template.")
    defaults=templates(d)[kind]
    check(settings is None or isinstance(settings,dict) and set(settings)<=set(defaults),"Unknown study options")
    opts={**defaults,**(settings or {})}
    payload=dict(study=kind,settings=opts,design=d if kind!="publication" else None,version=1)
    signature=hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest()
    if kind=="matrix":
        result=capacitance(d,**opts)
    elif kind=="copper":
        result=redistribute(d,save=folder/"currents.npz" if folder else None,**opts)
    elif kind=="ferrite":
        result=ferrite(d,**opts)
    elif kind=="emissions":
        m=capacitance(d,opts["pitch"],opts["sub"])
        result=spectrum(m,d["frequency_kHz"]*1000,duty=d["core"]["duty"],
                        **{k:v for k,v in opts.items() if k not in ("pitch","sub")})
        result["matrix"]=m
    else:
        result=paper()
        for row in result["cases"].values():
            model=reconstruct(row["order"],opts["pitch"])
            observed={k:v["reference"] for k,v in row["estimate"].items()}
            row.update(field=model,comparison=compare(observed,{k:model[k] for k in observed}))
    return dict(payload,sha256=signature,result=result)


def summary(data):
    r=data["result"]
    kind=data["study"]
    if kind=="matrix":
        labels="    ".join(r["ports"])
        rows=["  ".join(f"{x:8.2f}" for x in row) for row in r["matrix_pF"]]
        return "\n".join([f'Tied {r["tied_pF"]:.2f} pF  ·  Energy matrix (pF)',labels,*rows,r["scope"]])
    if kind=="copper":
        return (f'{r["frequency_Hz"]/1000:g} kHz   ·   DC {r["dc_mohm"]:.3f} mΩ   ·   AC {r["ac_mohm"]:.3f} mΩ'
                f'   ·   ratio {r["loss_ratio"]:.3f}\nLayer loss at 1 A RMS (mW)   '+
                " / ".join(f'{x:.2f}' for x in r["section_mW"])+f'\n{r["scope"]}')
    if kind=="ferrite":
        return (f'{r["material"]["source"]}\nPeak {r["peak_T"]:.4f} T   ·   {r["loss_W"]:.4f} W'
                f'   ·   {r["L_secant_uH"]:.2f} µH\n{r["scope"]}')
    if kind=="emissions":
        rows=sorted(r["harmonics"],key=lambda a:-a["A_rms"])[:5]
        field=max((a["V_m_rms"] for a in r["harmonics"] if a["V_m_rms"] is not None),default=None)
        return "\n".join([f'CM band {r["band_A_rms"]*1000:.4g} mA RMS · assumed pulse inputs',
              *[f'{a["Hz"]/1e6:.3f} MHz    {a["V_rms"]*1000:.4g} mV RMS' for a in rows],
              "No valid far-field bins" if field is None else f'Largest valid broadside line {field*1e6:.4g} µV/m',
              r["scope"]])
    rows=[r["source"],"Reconstructed EI38 versus published measurements"]
    for name,row in r["cases"].items():
        rows.extend(f'{name}  {k}  {x["model"]:.3f} vs {x["reference"]:.3f}   {x["error_pct"]:+.1f}%'
                    for k,x in row["comparison"].items())
    return "\n".join(rows+[r["assumptions"]])

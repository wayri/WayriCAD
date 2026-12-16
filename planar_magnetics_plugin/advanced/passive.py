"""Natural convection sensitivity with a lumped isolated collector."""
import math
from .design import check,preset
from .study import study
from .thermal import solve


def cooling(d,area=0,h=5,ambient=25,contact=2.5,pitch=1.6,save=None):
    check(math.isfinite(ambient) and 0<=ambient<=100 and 1<=h<=25,"Check passive conditions")
    temperature=100.
    history=[]
    for _ in range(12):
        local=dict(d,temperature_C=temperature)
        r=study(local)
        check("coupled" in r,"Requires coupled foil model")
        result=solve(local,r,pitch,h,ambient,area,contact,save)
        peak=result["peak_C"]
        history.append(dict(assumed_C=temperature,peak_C=peak,loss_W=result["balance"]["input_w"]))
        if abs(peak-temperature)<.15 or peak>150:
            break
        temperature=peak
    return dict(result,steps=history,converged=peak<=150 and abs(peak-temperature)<.15 and len(history)<12,
                limit_exceeded=peak>150,source=study(d)["input_sha256"],
                scope="Peak drives uniform copper resistivity. Core at 100 °C. Assumed air film, no radiation. External area is effective exposed area.")


def bank(power,cell_limit=200):
    check(1<=power<=5000 and 1<=cell_limit<=200,"Use 1–5000 W total, 1–200 W per E32 cell")
    count=math.ceil(power/cell_limit)
    d=dict(preset(11),output_W=power/count)
    r=study(d)
    per=r["coupled"]["copper_W"]+r["ferrite"]["core_W"]
    return dict(cell=d,cells=count,cell_loss_W=per,total_loss_W=per*count,total_output_W=power,
                total_secondary_A=power/12,transformer_efficiency=power/(power+per*count),
                scope="Ideal equal sharing of independent 48-to-12 V forward cells. No bus, interaction, light-load mode or thermal rating.")

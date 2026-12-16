"""Bounded 48 V / 12 V design comparison. Confirm finalists using full geometry and PI."""
import math
from .design import preset, winding, layout
from .study import _evaluate


def candidate(style,width,um):
    d=preset(0)
    d["boards"][0]["copper_um"]=um
    d["width_mm"]=width
    if style=="original":
        return d
    ip,isec=[a["rms_A"] for a in d["windings"]]
    p=[[0],[2],[4],[6]]
    s=[[1],[3],[5],[7]]
    turns=[1]*4
    if style=="split-secondary":
        d["windings"][0]["rows"]=p
        d["windings"][1]["rows"]=[[1,5],[3,7]]
        return d
    if style=="split-primary":
        d["windings"]=[winding("P",ip,[[0,4],[2,6],[3,7]],[2,1,2]),
                       winding("S",isec,[[1],[5]],[2,2])]
        return d
    if style=="paired":
        p,s,turns=[[0,4],[3,7]],[[1,5],[2,6]],[2,2]
    elif style in ("parallel","transposed"):
        p,s,turns=[[0,4],[2,6]],[[1,5],[3,7]],[2,2]
    elif style=="sandwich":
        p,s=[[0],[3],[4],[7]],[[1],[2],[5],[6]]
    elif style!="alternating":
        raise ValueError("Unknown architecture")
    d["core"]["duty"]=.25
    amps=200/12*math.sqrt(.25-12.5*200e-6/3)
    d["windings"]=[winding("P",amps,p,turns,style=="transposed"),
                   winding("S",amps,s,turns,style=="transposed")]
    return d


def sweep():
    for style in ("original","split-secondary","split-primary","parallel","transposed","alternating","sandwich","paired"):
        for width in (1.2,1.6,1.9,2.,2.2,2.6,2.8,3.,3.2,3.4):
            for um in (70,105,140,175,200):
                d=candidate(style,width,um)
                try:
                    shape=layout(d)
                except ValueError:
                    break
                ac,model,windings=_evaluate(d,shape,screening=True)
                if model is None or not model["within_screen"]:
                    continue
                yield dict(style=style,width=width,um=um,duty=d["core"]["duty"],
                           copper_W=ac["copper_W"],base_W=ac["dc_RMS_W"],
                           core_W=model["core_W"],total_W=ac["copper_W"]+model["core_W"])

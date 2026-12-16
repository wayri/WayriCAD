"""Steady air and radiation coupling for the nominal E32 assembly."""
from .assembly import Assembly
from wayricad_runtime.enclosure.coupling import solve
from .design import check


def run(d,mount,board=80.,planes=2.,pitch=2.,solid=1.5,ambient=25.,radiate=True,
        steps=16000,save=None,progress=None,margin=16,host=None,vacuum=False,budget=.5,clip=5.,scene=None,strap=False):
    if host:
        host.verify()
        board=host.size
    check(1.25<=pitch<=3 and 0<=ambient<=60 and 12<=margin<=40 and 200<=steps<=24000,
          "Check air pitch, chamber, ambient or iteration budget")
    body=Assembly(d,mount,board,planes,solid,host,vacuum)
    return solve(body,mount,board,planes,pitch,solid,ambient,radiate,steps,save,progress,margin,host,vacuum,budget,clip,scene,strap)

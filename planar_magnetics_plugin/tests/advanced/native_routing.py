"""Run with KiCad 10 Python and kicad-cli. No host board is modified."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import pcbnew
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.export import export


def verify(folder, index):
    d=preset(index)
    r=export(d,folder)
    path=folder/"segment-1.kicad_pcb"
    digest=lambda:hashlib.sha256(path.read_bytes()).hexdigest()
    initial=digest()
    drc=folder/"drc.json"
    subprocess.run([str(Path(sys.executable).with_name("kicad-cli.exe")),"pcb","drc","--format","json",
                    "--output",str(drc),str(path)],check=True)
    results=json.loads(drc.read_text(encoding="utf-8"))
    assert not results["violations"] and not results["unconnected_items"],results
    board=pcbnew.LoadBoard(str(path))
    graph=board.GetConnectivity()
    n=board.GetCopperLayerCount()
    assert n==d["boards"][0]["layers"]
    layer={v:i+1 for i,v in enumerate([0]+list(range(4,2*n,2))+[2])}
    pairs=[]
    for v in board.GetTracks():
        if v.GetClass()=="PCB_VIA":
            pairs.append(sorted({layer[t.GetLayer()] for t in graph.GetConnectedTracks(v)}))
    expected=([[1,2],[2,7],[7,8],[3,4],[5,6]] if index==0 else [[1,4],[2,3]])
    if index==6:
        expected=[[1,3],[3,4],[5,7],[7,8],[2,6]]
    if index in (7,8):
        expected=[[1,3],[5,7],[2,4],[6,8]]
    if index in (10,11,12,13,14):
        expected=[[1,4],[5,8],[2,3],[6,7]]
    assert sorted(pairs)==sorted(expected*d.get('via_count',1)),pairs
    pins=[]
    for p in board.GetPads():
        seen=list(graph.GetConnectedItems(p))
        assert {a.GetNetname() for a in seen}=={p.GetNetname()}
        assert sum(a.GetClass()=="PAD" for a in seen)==2
        assert len(seen)==2+sum(a.GetNetname()==p.GetNetname() for a in board.GetTracks())
        attached=sorted(layer[t.GetLayer()] for t in graph.GetConnectedTracks(p))
        pins.append([p.GetNetname(),attached])
    contacts={0:[[[1],[8]],[[3,5],[4,6]]],2:[[[1,2],[3,4]]],
              6:[[[1,5],[4,8]],[[2],[6]]],
              7:[[[1,5],[3,7]],[[2,6],[4,8]]],
              8:[[[1,5],[3,7]],[[2,6],[4,8]]]}
    contacts[10]=[[[1,5],[4,8]],[[2,6],[3,7]]]
    for key in (11,12,13,14):
        contacts[key]=contacts[10]
    assert sorted(pins)==sorted([[f"Winding_{i+1}",v] for i,pair in enumerate(contacts[index]) for v in pair]),pins
    assert digest()==initial
    evidence=dict(kicad=pcbnew.GetBuildVersion(),sha256=initial,via_pairs=pairs,ports=pins,
                  input_sha256=r["input_sha256"],copper_layers=n,violations=0,opens=0)
    (folder/"native.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8")
    print(evidence)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Native assertions require standard Python mode")
    for index,label in [(0,"forward"),(2,"transposed"),(6,"split"),(7,"parallel175"),(8,"parallel200"),(10,"paired"),(11,"paired175"),(12,"pulse11"),(13,"pulse21"),(14,"pulse12")]:
        verify(Path(sys.argv[1])/label,index)

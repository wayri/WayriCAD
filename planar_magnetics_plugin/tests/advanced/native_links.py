"""Generate coreless examples and verify port separation before and after native refill."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import pcbnew
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.export import export


def verify(folder,d):
    result=export(d,folder)
    path=folder/"segment-1.kicad_pcb"
    initial=hashlib.sha256(path.read_bytes()).hexdigest()
    mag=d["link"]["mode"]=="magnetic"
    for refilled in (False,True):
        source=path if not refilled else folder/"refilled.kicad_pcb"
        if refilled:
            source.write_bytes(path.read_bytes())
        report=folder/("refill.json" if refilled else "drc.json")
        subprocess.run([str(Path(sys.executable).with_name("kicad-cli.exe")),"pcb","drc","--format","json",
                        "--output",str(report),*(["--refill-zones","--save-board"] if refilled else []),str(source)],check=True)
        data=json.loads(report.read_text(encoding="utf-8"))
        assert not data["violations"] and not data["unconnected_items"],data
        b=pcbnew.LoadBoard(str(source))
        g=b.GetConnectivity()
        pads=list(b.GetPads())
        layers=d["link"]["layers"]
        assert len(pads)==2*len(layers)
        assert not list(b.GetDrawings())[1:] and b.GetCopperLayerCount()==d["boards"][0]["layers"]
        counts={}
        for pad in pads:
            ref=pad.GetParentFootprint().GetReference()
            i=int(ref[1])-1
            label=("TX" if i==0 else "RX"+str(i))+("" if mag else ("_P" if ref[2]=="1" else "_N"))
            assert pad.GetNetname()==label
            connected=list(g.GetConnectedItems(pad))
            assert {a.GetNetname() for a in connected}=={label}
            assert len(connected)==sum(a.GetNetname()==label for a in [*pads,*b.GetTracks(),*b.Zones()])
            assert sum(a.GetClass()=="PAD" for a in connected)==(2 if mag else 1)
            assert sum(a.GetClass()=="ZONE" for a in connected)==(0 if mag else 1)
            layer=layers[i]
            name="F.Cu" if layer==1 else "B.Cu" if layer==b.GetCopperLayerCount() else f"In{layer-1}.Cu"
            assert all(b.GetLayerName(a.GetLayer())==name for a in connected if a.GetClass()!="PAD")
            counts[label]=len(connected)
    assert initial==hashlib.sha256(path.read_bytes()).hexdigest()
    evidence=dict(kicad=pcbnew.GetBuildVersion(),sha256=initial,input_sha256=result["input_sha256"],
                  connected_item_counts=counts,port_layers=layers,refill_verified=True)
    (folder/"native.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    for i in range(15,19):
        verify(Path(sys.argv[1])/str(i),preset(i))

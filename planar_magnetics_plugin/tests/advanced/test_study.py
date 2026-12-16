import math
import tempfile
import unittest
from pathlib import Path
from planar_magnetics_plugin.advanced.design import allocate, layout, preset, PRESETS
from planar_magnetics_plugin.advanced.study import study, inspect_field, overlap
from planar_magnetics_plugin.advanced.export import export


class Screens(unittest.TestCase):
    def test_presets_and_conservation(self):
        for i in range(len(PRESETS)):
            with self.subTest(i=i):
                d = preset(i)
                r = study(d)
                for coil in d["windings"]:
                    w = r["windings"][coil["name"]]
                    amps=coil["rms_A"]
                    if d.get("drive")=="pulse":
                        amps=r["pulse"]["primary_rms_A" if coil["name"]=="P" else "secondary_rms_A"]
                    self.assertAlmostEqual(sum(w["path_A"]),amps,places=8)
                    self.assertAlmostEqual(w["watts"],w["ohm"]*amps**2,places=9)
                    self.assertLess(w["energy_error"],1e-8)
                    self.assertLess(w["balance_A"],1e-8)
                if i==5:
                    a = r["air_reference"]["fine"]
                    self.assertAlmostEqual(a["leakage_uH"],a["L_uH"]*(1-a["k"]**2))
                    self.assertTrue(0<a["k"]<1)

    def test_resistance_and_flux(self):
        d = preset()
        d["windings"] = [dict(name="P",rows=[[0]],turns=[2],rms_A=1,transpose=False)]
        d["auto_core"]=False  # isolate the specified area from the catalogue flux limit
        d["temperature_C"]=20
        w = study(d)["windings"]["P"]
        length = layout(d)[0][0]["length"]
        self.assertAlmostEqual(w["ohm"],1.724e-8*length*.001/(1.2e-3*70e-6),places=10)
        self.assertAlmostEqual(w["swing_mT"],48*.3125/(200000*2*130e-6)*1000)
        d["windings"][0].update(rows=[[0],[1]],turns=[2,2])
        d["via_count"]=1  # single-barrel analytical reference
        v = study(d)["windings"]["P"]["contacts"][0]
        self.assertAlmostEqual(v["J_A_mm2"],1/(math.pi*.025*(.35+.025)),places=6)

    def test_stacked_pin_and_field(self):
        d = preset(1)
        d["separator"]["limit_V_mm"]=1000
        r = study(d)
        self.assertEqual(r["windings"]["P"]["contacts"][1]["kind"],"pin")
        a = r["interfaces"][0]
        d["boards"][1]["z"] += .5
        d["boards"][2]["z"] += 1
        b = study(d)["interfaces"][0]
        self.assertAlmostEqual(a["pF"],2*b["pF"])
        self.assertAlmostEqual(a["strength_ratio"]*2,b["strength_ratio"])
        self.assertAlmostEqual(a["field_V_mm"],96)

    def test_transpose_and_geometry(self):
        d = allocate("Inductor",4,2,2,False,True,5,1)
        used, paths,_ = layout(d)
        self.assertEqual(paths["I"],[[0,3],[1,2]])
        self.assertGreater(overlap(d,used[0],used[1],256),0)
        # The exact polar reference applies to concentric unshifted legacy strips.
        simple = dict(turns=2,mirrored=False)
        self.assertAlmostEqual(overlap(d,simple,simple,256),
                               math.pi*1.2*2*(27-1.2-2*1.55))
        d["windings"][0]["rows"][1][0]=0
        with self.assertRaises(ValueError):
            layout(d)
        with self.assertRaises(ValueError):
            allocate("Transformer",3,1,2,False,False,1,1)

    def test_invalid_stack(self):
        d=preset(1)
        d["boards"][1]["z"]=.1
        with self.assertRaises(ValueError):
            study(d)
        d=preset()
        d["core"]["k"]=.9
        with self.assertRaises(ValueError):
            study(d)

    def test_si_and_field(self):
        d=preset()
        d["si_reference_mm"]=.3
        self.assertGreater(study(d)["si_straight_reference"]["next_V"],0)
        plane=lambda x:[[x,x],[x,x]]
        field=dict(x_mm=[0,1],y_mm=[0,1],z_mm=2,h_real_a_m=[plane(3),plane(0),plane(0)],
                   h_imag_a_m=[plane(0),plane(4),plane(0)])
        self.assertAlmostEqual(inspect_field(field)["peak_sample_A_m"],5)
        field["h_real_a_m"][0][0][0]=None
        with self.assertRaises(ValueError):
            inspect_field(field)

    def test_detached(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"new"
            d=preset()
            with self.assertRaises(ValueError):
                export(d,out,"stale")
            self.assertFalse(out.exists())
            export(d,out)
            self.assertEqual(len(list(out.glob("*.kicad_pcb"))),1)
            with self.assertRaises(ValueError):
                export(d,out)

import unittest
from planar_magnetics_plugin.advanced.design import layout,preset
from planar_magnetics_plugin.advanced.study import study
from planar_magnetics_plugin.advanced.thermal import solve


class DesignChecks(unittest.TestCase):
    def test_paired(self):
        d=preset(10)
        r=study(d)
        self.assertLess(r["ac"]["copper_W"],2.6)
        self.assertLess(r["ac"]["harmonic_change"],.005)
        self.assertAlmostEqual(sum(r["windings"]["P"]["path_A"]),sum(r["windings"]["S"]["path_A"]))
        self.assertEqual(r["windings"]["P"]["paths"],[[0,3],[4,7]])
        self.assertLess(sum(c["pF"] for c in r["interfaces"]),220)
        self.assertAlmostEqual(r["windings"]["P"]["swing_mT"],115.3846153846)
        t=solve(d,r,pitch_mm=2)
        self.assertLess(abs(t["balance"]["balance_w"]),1e-7)
        self.assertAlmostEqual(t["balance"]["input_w"],r["coupled"]["copper_W"]+r["ferrite"]["core_W"])
        d["output_W"]=150
        with self.assertRaises(ValueError):
            solve(d,r)

    def test_custom_contour(self):
        d=preset(9)
        initial=layout(d)[0][0]["points"]
        d["polygon"].update(rotation_deg=10,corner_cut=.12,aspect=1.4)
        self.assertNotEqual(layout(d)[0][0]["points"],initial)
        d["polygon"]["sides"]=60
        with self.assertRaises(ValueError):
            layout(d)

    def test_winding_power(self):
        d=preset(6)
        full=study(d)
        d["output_W"]=100
        half=study(d)
        self.assertAlmostEqual(full["ac"]["copper_W"],half["ac"]["copper_W"]*4)
        self.assertAlmostEqual(full["ferrite"]["core_W"],half["ferrite"]["core_W"])

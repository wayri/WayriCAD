"""Independent checks for copper routing, nonlinear screening and harmonic limits."""
import math
import unittest
from planar_magnetics_plugin.advanced.design import preset, layout
from planar_magnetics_plugin.advanced.routing import SHAPES
from planar_magnetics_plugin.advanced.loss import foil, select, ferrite
from planar_magnetics_plugin.advanced.study import study


class Routed(unittest.TestCase):
    def test_contours(self):
        d=preset(2)
        self.assertGreaterEqual(len(SHAPES),32)
        for shape in SHAPES:
            if shape=="Polygon":
                d=preset(9)
            with self.subTest(shape=shape):
                d["shape"]=shape
                used,paths,_=layout(d)
                self.assertEqual(paths["L"],[[0,3],[1,2]])
                for path in paths["L"]:
                    a,b=[used[k]["points"] for k in path]
                    self.assertEqual(a[-1],b[0])
                    for pts in (a,b):
                        phases=[math.atan2(y-d["diameter_mm"]/2,x-d["diameter_mm"]/2) for x,y in pts[1:-1]]
                        turns=sum(math.remainder(v-u,math.tau) for u,v in zip(phases,phases[1:]))
                        self.assertAlmostEqual(turns/math.tau,2)
                self.assertEqual(used[0]["points"][0],used[1]["points"][0])
                self.assertNotEqual(used[0]["points"][-1],used[1]["points"][-1])

    def test_core_fit(self):
        d=preset()
        first,second=select(d,5)
        self.assertFalse(first["blockers"])
        self.assertIn("centre post clearance",second["blockers"])
        self.assertAlmostEqual(first["worst_swing_mT"],126.05042016806723)
        d.update(diameter_mm=31,hole_mm=9.2,slot_height_mm=29.6)
        self.assertIn("board width",select(d,5)[0]["blockers"])
        self.assertFalse(select(d,5)[1]["blockers"])
        d["boards"][0]["gap_mm"]=2
        self.assertTrue(all(c["blockers"] for c in select(d,5)))

    def test_foil_limits(self):
        self.assertEqual(foil(0),(1,0))
        self.assertEqual(foil(40),(40,160))
        self.assertAlmostEqual(foil(.1)[0],1+4*.1**4/45,places=8)
        self.assertAlmostEqual(foil(.1)[1],16*.1**4/3,places=6)

    def test_ferrite_knee(self):
        d=preset()
        c=select(d,5)[0]
        base=ferrite(d,c,5)
        d["core"]["start_mT"]=250
        high=ferrite(d,c,5)
        self.assertLess(high["incremental_uH"],base["incremental_uH"])
        self.assertGreater(high["exciting_peak_A"],base["exciting_peak_A"])
        d["core"]["start_mT"]=350
        self.assertIsNone(ferrite(d,c,5)["incremental_uH"])

    def test_pulse(self):
        d=preset()
        r=study(d)
        ac=r["ac"]
        self.assertGreater(ac["copper_W"],ac["dc_RMS_W"])
        self.assertLess(ac["harmonic_change"],.002)
        self.assertAlmostEqual(r["windings"]["P"]["swing_mT"],115.3846153846)
        self.assertAlmostEqual(r["windings"]["P"]["path_A"][0]*5,
                               sum(r["windings"]["S"]["path_A"])*4)
        d["output_V"]=15
        with self.assertRaises(ValueError):
            study(d)

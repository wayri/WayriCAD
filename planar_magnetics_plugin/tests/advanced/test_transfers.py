import unittest

from planar_magnetics_plugin.advanced.design import preset, layout
from planar_magnetics_plugin.advanced.study import study
from planar_magnetics_plugin.advanced.transfers import resolve
from planar_magnetics_plugin.advanced.export import coupon


class Transfers(unittest.TestCase):
    def test_independent_bores(self):
        d=dict(preset(11),via_count=6,drill_mm=.55)
        r=study(d)
        a=resolve(d,r,.08)
        b=resolve(d,r,.05)
        self.assertLess(abs(a["local_W"]/b["local_W"]-1),.05)
        for row in b["banks"]:
            self.assertEqual(len(row["site_A"]),6)
            self.assertAlmostEqual(sum(row["site_A"]),row["current_A"])
            self.assertGreater(row["imbalance"],.1)
            self.assertLess(row["energy_error"],1e-7)
        with self.assertRaisesRegex(ValueError,"Recompute"):
            resolve(dict(d,via_count=2),r)
        d["output_W"]=100
        self.assertAlmostEqual(resolve(d,study(d),.08)["local_W"],a["local_W"]/4,places=7)

    def test_rods(self):
        d=dict(preset(11),drill_mm=.55,rod_mm=.4,joint_mohm=.1)
        r=study(d)
        row=resolve(d,r,.07)["banks"][0]
        self.assertGreater(min(row["rod_A"]),0)
        self.assertAlmostEqual(sum(row["rod_A"]+row["barrel_A"]),row["current_A"])
        self.assertEqual(coupon(d,layout(d)[0],r,0).count('footprint "ThroughRod"'),8)
        with self.assertRaises(ValueError):
            layout(dict(d,rod_mm=.54))

    def test_stack(self):
        d=dict(preset(1),stack_pins=True)
        used=layout(d)[0]
        r=study(d)
        boards=[coupon(d,used,r,j) for j in range(3)]
        self.assertEqual([p.count("StackRod") for p in boards],[1,0,1])
        self.assertIn("np_thru_hole",boards[1])
        d["boards"][2]["x"]=1
        with self.assertRaises(ValueError):
            layout(d)

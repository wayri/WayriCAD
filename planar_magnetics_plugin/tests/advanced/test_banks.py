import unittest

from planar_magnetics_plugin.advanced.design import preset, layout
from planar_magnetics_plugin.advanced.export import coupon
from planar_magnetics_plugin.advanced.study import study


class Banks(unittest.TestCase):
    def test_physical_and_electrical_counts(self):
        losses=[]
        for count in (1,2,4):
            d=dict(preset(11),via_count=count)
            r=study(d)
            board=coupon(d,layout(d)[0],r,0)
            self.assertEqual(board.count("(via "),4*count)
            loss=0.
            for w in r["windings"].values():
                self.assertLess(w["energy_error"],1e-8)
                for c in w["contacts"]:
                    self.assertEqual(len(c["barrel_A"]),count)
                    for a in c["barrel_A"]:
                        self.assertAlmostEqual(a,c["A"]/count)
                    loss+=c["W"]
            losses.append(loss*count)
        for x in losses:
            self.assertAlmostEqual(x,losses[0],places=9)

    def test_reject_conflicts(self):
        with self.assertRaisesRegex(ValueError,"Via bank"):
            layout(dict(preset(6),via_count=4))
        for n in (0,3,True,10):
            with self.assertRaises(ValueError):
                layout(dict(preset(11),via_count=n))

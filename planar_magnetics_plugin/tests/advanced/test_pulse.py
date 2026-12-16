import unittest
import numpy as np
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.pulse import simulate
from planar_magnetics_plugin.advanced.study import study


class PulseTests(unittest.TestCase):
    def test_ratios_and_refinement(self):
        for i,turns in [(12,[4,4]),(13,[4,2]),(14,[2,4])]:
            d=preset(i)
            r=study(d)
            a=r["pulse"]
            b=simulate(d,*(w["ohm"] for w in r["windings"].values()),resolution=2)
            self.assertEqual(a["turns"],turns)
            self.assertEqual(a["flags"],[])
            self.assertLess(a["power_residual_fraction"],1e-4)
            self.assertAlmostEqual(a["peak_mT"],b["peak_mT"],delta=.01)
            self.assertAlmostEqual(a["rise_ns"],b["rise_ns"],delta=.03)
            self.assertAlmostEqual(a["primary_rms_A"],b["primary_rms_A"],delta=1e-5)
            self.assertAlmostEqual(a["trace"]["periodic_mT"][0],a["trace"]["periodic_mT"][-1],places=7)

    def test_unbalanced_dc(self):
        d=preset(12)
        d["pulse"].update(reset_ns=0,reset_V=0,limit_mT=20)
        r=simulate(d,.1,.2)
        # At DC the magnetizing branch shorts, so all average current flows through Lm.
        expected=1./10.1*140000/(4*119)
        self.assertAlmostEqual(r["bias_mT"],expected,delta=.002)
        self.assertEqual(r["residual_Vus"],5)
        self.assertEqual(len(r["flags"]),2)

    def test_reversed_reset(self):
        d=preset(12)
        d["pulse"].update(reset_V=5,reset_ns=1000)
        r=simulate(d,.1,.2)
        self.assertAlmostEqual(r["bias_mT"],0,delta=.001)
        self.assertFalse(r["flags"])

    def test_limits(self):
        for fields in (dict(reset_ns=6000),dict(load_pF=0),dict(source_ohm=-1),
                       dict(width_ns=10),dict(reset_ns=0,reset_V=1),dict(area_mm2=float("nan"))):
            d=preset(12)
            d["pulse"].update(fields)
            with self.assertRaises(ValueError):
                simulate(d,.1,.2)

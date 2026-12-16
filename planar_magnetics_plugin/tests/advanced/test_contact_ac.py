import unittest
import numpy as np
from planar_magnetics_plugin.advanced.contact_ac import partial, slab
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.study import study
from planar_magnetics_plugin.advanced.transfers import resolve
from planar_magnetics_plugin.advanced.thermal import solve


class ContactSpectrum(unittest.TestCase):
    def test_reciprocity(self):
        m=partial([[0,0],[1,0],[3,0]],1.,.3)
        np.testing.assert_allclose(m,m.T)
        self.assertGreater(m[0,1],m[0,2])
        self.assertGreater(np.linalg.eigvalsh(m).min(),0)
        self.assertAlmostEqual(slab(np.array([0,1e-7+1e-7j]))[1].real,1.)

    def test_passive(self):
        d=dict(preset(19),core_clamp_K_W=3)
        r=study(d)
        t=resolve(d,r,.08,harmonic=True)
        self.assertLess(t["harmonic_imbalance"],.025)
        for row in t["banks"]:
            b=row["hf"]
            self.assertLess(b["dc_error_A"],1e-6)
            self.assertLess(b["change_half"],.001)
            self.assertAlmostEqual(sum(b["lead_W"]+b["axial_W"]),b["local_W"])
            self.assertGreater(b["harmonics"][0]["rod_fraction_abs"],b["harmonics"][-1]["rod_fraction_abs"])
            for a,w in zip(b["rod_rms_A"],b["joint_W_each"]):
                self.assertAlmostEqual(w,a*a*.0001,places=10)
        result=solve(d,r,2.,8,25,120,transfer=t)
        self.assertEqual(len(result["joints"]),20)
        self.assertLess(abs(result["balance"]["balance_w"]),1e-8)
        self.assertTrue(result["core_C"]>25)
        self.assertGreater(result["peak_C"],result["sink_C"])

    def test_unbalanced_bank(self):
        d=dict(preset(11),via_count=6,drill_mm=.55)
        t=resolve(d,study(d),.08,harmonic=True)
        self.assertGreater(t["harmonic_imbalance"],.6)
        h=t["banks"][0]["hf"]
        self.assertFalse(np.any(h["rod_rms_A"]))
        self.assertFalse(np.allclose(h["harmonics"][0]["share_real"],h["harmonics"][2]["share_real"]))

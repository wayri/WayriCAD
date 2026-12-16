import unittest
import numpy as np
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.research import ferrite
from planar_magnetics_plugin.advanced.emission import spectrum,paper
from planar_magnetics_plugin.advanced.advanced import templates,run,summary
from planar_magnetics_plugin.advanced.study import study


class ResearchTests(unittest.TestCase):
    def test_copper_matches_independent_dc(self):
        d=preset(11)
        a=run(d,"copper",{"freq":0})
        r=study(d)
        self.assertAlmostEqual(a["result"]["dc_mohm"],sum(w["ohm"] for w in r["windings"].values())*1000,places=5)
        self.assertIn("DC",summary(a))

    def test_ac_power_and_kcl(self):
        r=run(preset(11),"copper",{"nw":2,"step":1.5,"pitch":1.})["result"]
        self.assertAlmostEqual(sum(r["section_mW"])+r["via_mW"],r["ac_mohm"],places=6)
        self.assertLess(r["KCL_A"],1e-6)
        self.assertGreater(r["loss_ratio"],1)

    def test_emission(self):
        v=np.array([1,0,0,-1,0,0])
        m={"matrix_pF":np.outer(v,v)*100}
        common=spectrum(m,200000,[1]*6)
        self.assertEqual(common["band_A_rms"],0)
        r=spectrum(m,200000,[1,0,0,0,0,0],.5,10,return_nH=0,harmonics=250)
        w=2*np.pi*200000
        expected=2**.5/np.pi*np.sinc(.002)*w*1e-10/abs(1+1j*w*1e-10*50)
        self.assertAlmostEqual(r["harmonics"][0]["A_rms"],expected,places=10)
        self.assertIsNone(r["harmonics"][0]["V_m_rms"])
        self.assertEqual(r["harmonics"][1]["A_rms"],0)
        self.assertGreater(r["valid_far_field_lines"],0)

    def test_reject_extrapolation(self):
        d=preset(11)
        cfg=templates(d)["ferrite"]
        cfg["frequency"]=900000
        with self.assertRaises(ValueError):
            ferrite(d,**cfg)
        with self.assertRaises(ValueError):
            run(d,"matrix",{"unrecognized":0})

    def test_reference(self):
        c=paper()["cases"]
        self.assertLess(c["PT-B"]["estimate"]["leak_uH"]["model"],c["PT-B*"]["estimate"]["leak_uH"]["model"])
        self.assertGreater(c["PT-B"]["estimate"]["C_pF"]["model"],c["PT-B*"]["estimate"]["C_pF"]["model"])
        self.assertLess(c["PT-B*"]["estimate"]["C_pF"]["error_pct"],-50)

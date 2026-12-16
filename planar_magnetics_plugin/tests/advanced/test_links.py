import math
import unittest
import numpy as np
from planar_magnetics_plugin.advanced.design import preset,layout
from planar_magnetics_plugin.advanced.coupler import circuit,response
from planar_magnetics_plugin.advanced.study import study


class Links(unittest.TestCase):
    def test_two_plate_series(self):
        d=preset(16)
        q=d["link"]
        R,L,C=circuit(d,layout(d)[0])
        w=2j*math.pi*1e6
        area=math.pi*.0032**2+.008*.0064
        single=8.8541878128e-12*4.1*area/.0002
        zl=1/(1/10000+w*5e-12)
        expected=zl/(50+2/(w*single)+zl)
        self.assertAlmostEqual(response([1e6],q,R,L,C)[0,1],expected,places=11)
        self.assertEqual(response([0],q,R,L,C)[0,1],0)

    def test_two_coil_impedance(self):
        d=preset(15)
        R,L,C=circuit(d,layout(d)[0])
        w=2j*math.pi*1e6
        Z=R+w*L
        zl=1/(1/10000+w*5e-12)
        expected=Z[1,0]*zl/((50+Z[0,0])*(zl+Z[1,1])-Z[0,1]**2)
        self.assertAlmostEqual(response([1e6],d["link"],R,L,C)[0,1],expected,places=11)
        self.assertEqual(response([0],d["link"],R,L,C)[0,1],0)
        self.assertGreater(L[0,0],L[0,1])

    def test_middle_drive_and_scaling(self):
        for index in (17,18):
            d=preset(index)
            d["link"]["layers"]=[2,1,3]
            a=study(d)["link"]["outputs"]
            self.assertAlmostEqual(a[0]["sine_mV"],a[1]["sine_mV"])
            d["step_V"]=.0001
            b=study(d)["link"]["outputs"]
            self.assertAlmostEqual(a[0]["pulse_peak_mV"],100*b[0]["pulse_peak_mV"])
            d["link"]["layers"]=[2,2]
            with self.assertRaises(ValueError):
                layout(d)

    def test_loading_and_isolation(self):
        for i in (17,18):
            d=preset(i)
            a=study(d)["link"]["outputs"]
            d["link"]["load_ohm"]=10
            self.assertLess(study(d)["link"]["outputs"][0]["sine_mV"],a[0]["sine_mV"])
            d["core"]={}
            with self.assertRaises(ValueError):
                study(d)

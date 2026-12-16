import unittest
from importlib.util import find_spec
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.assembly import Assembly
from planar_magnetics_plugin.advanced.air import benchmark
from planar_magnetics_plugin.advanced.conjugate import run


class AirTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("numba"),"optional numba runtime")
    def test_cavity(self):
        a=benchmark(16)
        b=benchmark(32)
        self.assertLess(abs(b["Nu"]-2.243),abs(a["Nu"]-2.243))
        self.assertLess(abs(b["Nu"]/2.243-1),.02)
        self.assertLess(b["rms_divergence"],1e-5)

    def test_mounts(self):
        for m in ("integrated","smd","tht"):
            a=Assembly(preset(20),m,pitch=2)
            self.assertEqual(len(a.fillets),0 if m=="integrated" else 8)
            self.assertTrue(min(a.g)>0)
            self.assertTrue(1.7<a.heat.sum()<2.1)
            self.assertEqual(a.regions(14,0,0),3)
            self.assertEqual(a.regions(0,0,0),3)
            self.assertEqual(a.regions(7,0,0),1)
            self.assertEqual(a.regions(30,0,0 if m=="integrated" else -7.8),2)
        with self.assertRaises(ValueError):
            Assembly(preset(19),"smd")

    @unittest.skipUnless(find_spec("numba"),"optional numba runtime")
    def test_partial(self):
        r=run(preset(20),"integrated",64,2,2,2,steps=200,radiate=False)
        self.assertFalse(r["converged"])
        self.assertEqual(r["last"]["radiation_W"],0)

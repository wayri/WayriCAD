import unittest
from planar_magnetics_plugin.advanced.design import preset
from planar_magnetics_plugin.advanced.conjugate import run


class Vacuum(unittest.TestCase):
    def test_heat_balance(self):
        for radiation in (False,True):
            case=run(preset(20),"tht",board=64,solid=2.5,vacuum=True,
                     radiate=radiation,strap=True)
            best=case["last"]
            self.assertLessEqual(best["peak_C"],case["baseline"]["peak_C"])
            self.assertEqual(case["air_cells"],0)
            self.assertEqual(best["convection_W"],0.)
            self.assertEqual(len(best["contacts"]),2)
            self.assertLess(best["residual_W"],1e-6)
            self.assertAlmostEqual(case["load_W"],best["conduction_W"]+best["radiation_W"],places=5)
            if not radiation:
                self.assertEqual(best["radiation_W"],0.)
            else:
                self.assertGreater(best["radiation_W"],0.)

    def test_missing_contact(self):
        with self.assertRaisesRegex(ValueError,"contact"):
            run(preset(20),"integrated",solid=2.5,vacuum=True,budget=0)

import unittest
from quick_therm_plugin.enclosure import run, snapshot


class EnclosureTests(unittest.TestCase):
    def setUp(self):
        self.board=dict(outline=[dict(outer_mm=[[0,0],[36,0],[36,32],[0,32]],holes_mm=[])],
                        thickness_mm=1.6,sources=[dict(reference="U1",bbox_mm=[12,10,19,18],
                        position_mm=[15,14],power_w=.5,side="top")])

    def test_vacuum(self):
        scene={}
        case=run(self.board,vacuum=True,radiate=False,budget=.25,scene=scene)
        self.assertTrue(case['converged'])
        self.assertAlmostEqual(.5,case["last"]["conduction_W"],places=6)
        self.assertEqual(case["last"]["radiation_W"],0)
        self.assertEqual(len(case["last"]["contacts"]),2)
        self.assertAlmostEqual(case["parts"][0]["package_C"]-case["parts"][0]["board_C"],5,places=5)
        self.assertIn("QuickTherm",scene["html"])
        self.assertNotIn("Quick Magnetics",scene["html"])
        self.assertLess(run(self.board,vacuum=True,budget=.25)["peak_C"],case["peak_C"])

    def test_unresolved_overlap(self):
        self.board["sources"]*=2
        with self.assertRaisesRegex(ValueError,"overlap"):
            run(self.board,vacuum=True)

    def test_missing_power(self):
        with self.assertRaisesRegex(ValueError,"U1"):
            snapshot(dict(board_thermal_view=dict(components=[dict(reference="U1",in_scope=True)])))

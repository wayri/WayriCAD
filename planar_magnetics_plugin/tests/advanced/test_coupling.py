import unittest
import numpy as np
from planar_magnetics_plugin.advanced.coupled import channel, MU0
from planar_magnetics_plugin.advanced.design import preset,layout
from planar_magnetics_plugin.advanced.optimize import candidate
from planar_magnetics_plugin.advanced.robust import envelope,frontier
from planar_magnetics_plugin.advanced.study import study


class Coupling(unittest.TestCase):
    def test_equal_parallel(self):
        d=preset(11)
        r=study(d)
        ch=channel(d,layout(d)[0],r["windings"],200,100)
        np.testing.assert_allclose(ch["I"][:,:2].sum(axis=1),1,atol=1e-10)
        np.testing.assert_allclose(ch["I"][:,2:].sum(axis=1),1,atol=1e-10)
        np.testing.assert_allclose(ch["I"],.5,atol=1e-9)
        self.assertLess(r["coupled"]["harmonic_change"],.002)
        c=channel(d,layout(d)[0],r["windings"],200,100,[.95]*4+[1.05]*4)
        self.assertGreater(abs(c["I"][0,0]-.5),.01)
        self.assertGreater(abs(c["I"][0,0]-c["I"][1,0]),.001)

    def test_sheet_energy(self):
        d=candidate("sandwich",3.,175)
        r=study(d)
        used=layout(d)[0]
        ch=channel(d,used,r["windings"],.0001,100)
        # Four gaps with one ampere-turn, eight foils with linear field ramps.
        length=sum(row["length"] for row in used.values())*.001
        expected=MU0*length*(.16/(2*(3+d["space_mm"]))+.175/9)
        self.assertAlmostEqual(ch["leak_H"]/expected,1,places=6)
        self.assertAlmostEqual(r["coupled"]["copper_W"],r["ac"]["copper_W"],delta=.001)

    def test_screen(self):
        d=preset(11)
        r=study(d)
        e=envelope(d,r)
        self.assertEqual(len(e["corners"]),216)
        self.assertFalse(e["blockers"])
        self.assertAlmostEqual(e["worst"]["reset_reserve"],.4)
        other=preset(10)
        o=envelope(other,study(other))
        self.assertIn("window_remaining_mm",o["blockers"])
        self.assertIs(frontier([o,e])[0],e)
        for args in ({"inputs_V":[20]},{"bad":1},{"build_fraction":.6}):
            with self.assertRaises(ValueError):
                envelope(d,r,args)
        with self.assertRaises(ValueError):
            envelope(other,r)

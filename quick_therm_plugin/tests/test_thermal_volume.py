"""Analytical checks for the coupled tetrahedral conduction kernel."""
import unittest

import numpy as np

from quick_therm_plugin.thermal_volume import solve_volume


class VolumeConductionTests(unittest.TestCase):
    def test_linear_field_and_discrete_thermal_contact(self):
        # A tetrahedron with one apex and a fixed planar base. Its apex
        # conductance is k*base_area/(3*height). A second node adds 2 K/W.
        xyz = [[0,0,0], [1,0,0], [0,1,0], [0,0,1], [0,0,2]]
        temperatures, audit = solve_volume(
            xyz, [[0,1,2,3]], [6000], [0,0,0,0,1], [0,1,2], [20,20,20], [[3,4]], [.5])
        np.testing.assert_allclose(temperatures, [20,20,20,21,23], atol=1e-12)
        self.assertAlmostEqual(audit["rejected_w"], 1)

    def test_disconnected_node_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Every conducting region"):
            solve_volume([[0,0,0],[1,0,0],[0,1,0],[0,0,1],[0,0,2]],
                         [[0,1,2,3]], [1], [0]*5, [0], [20],
                         np.empty((0,2),dtype=int), [])

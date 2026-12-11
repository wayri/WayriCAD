"""Analytical cuts through a tetrahedral temperature field."""
import unittest

import numpy as np

from quick_therm_plugin.thermal_sections import section_triangles


class ThermalSectionTests(unittest.TestCase):
    def test_exact_interpolation_and_empty_plane(self):
        xyz = np.array([[0,0,0], [1,0,0], [0,1,0], [0,0,1]])
        temp = 20+xyz@np.array([1,2,3])
        xy, faces, values, ids = section_triangles(
            xyz, [[0,1,2,3]], temp, "x", .25, material_ids=[3])
        self.assertEqual(faces.shape, (1,3))
        np.testing.assert_allclose(values, 20.25+2*xy[:,0]+3*xy[:,1])
        np.testing.assert_array_equal(ids, [3])
        self.assertEqual(section_triangles(xyz, [[0,1,2,3]], temp, "z", 2)[1].size, 0)

    def test_plane_on_shared_face_is_drawn_once(self):
        xyz = [[0,0,0], [1,0,0], [0,1,0], [0,0,1], [0,0,-1]]
        _, faces, _, _ = section_triangles(xyz, [[0,1,2,3],[0,2,1,4]], [1]*5, "z", 0)
        self.assertEqual(len(faces), 1)

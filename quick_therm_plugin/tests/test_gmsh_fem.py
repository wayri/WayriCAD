"""Analytical & conformance tests for the native Gmsh Unstructured FEM thermal solver."""
from __future__ import annotations

import math
import unittest

from quick_therm_plugin.thermal_gmsh_fem import (
    gmsh_available,
    mesh_board_gmsh,
    solve_gmsh_fem,
)


class GmshThermalFemTests(unittest.TestCase):
    def test_conformal_mesh_with_circular_hole_and_energy_balance(self):
        if not gmsh_available():
            self.skipTest("Gmsh Python API is not installed in this portable Python environment.")

        # L-shaped board with a circular mounting hole (impossible to conform on rectangular grid!)
        outline = [[0, 0], [60, 0], [60, 25], [35, 25], [35, 45], [0, 45]]
        drills = [{"x_mm": 10.0, "y_mm": 10.0, "radius_mm": 2.5}]
        mesh = mesh_board_gmsh(
            outline,
            drills_mm=drills,
            refinement_points_mm=[(20.0, 20.0, 4.0)],
            mesh_size_mm=4.0,
            min_mesh_size_mm=1.2,
        )
        self.assertGreater(mesh["node_count"], 50)
        self.assertGreater(mesh["triangle_count"], 80)

        # Verify NO mesh node falls strictly inside the circular mounting hole
        for x, y in mesh["points_mm"]:
            self.assertGreaterEqual(math.hypot(x - 10.0, y - 10.0), 2.45)

        res = solve_gmsh_fem(
            mesh,
            components=[
                {"reference": "U1", "power_w": 2.0, "bbox_mm": [16, 16, 24, 24]},
                {"reference": "U2", "power_w": 1.0, "bbox_mm": [42, 8, 50, 16]},
            ],
            thickness_mm=1.6,
            k_eff_w_mk=25.0,
            ambient_c=25.0,
            h_top_w_m2k=12.0,
            h_bot_w_m2k=12.0,
            emissivity=0.85,
            mount_boundaries=[{"x_mm": 10.0, "y_mm": 10.0, "radius_mm": 2.5, "temperature_c": 25.0, "contact_r_k_w": 5.0}],
        )
        hb = res["heat_balance"]
        self.assertAlmostEqual(hb["input_w"], 3.0, places=6)
        self.assertLess(abs(hb["residual_w"]), 1e-8)
        self.assertGreater(res["max_c"], 25.0)
        # Coupling matrix reciprocity Psi_12 == Psi_21
        cm = res["coupling_matrix"]
        self.assertEqual(cm["references"], ["U1", "U2"])
        self.assertAlmostEqual(cm["matrix_k_per_w"][0][1], cm["matrix_k_per_w"][1][0], places=3)

    def test_pure_1d_analytical_uniform_flux_solution(self):
        """Uniform flux on adiabatic-edge plate with convection h must equal T_amb + P / (2*h*A)."""
        if not gmsh_available():
            self.skipTest("Gmsh Python API is not installed in this portable Python environment.")

        # 50 mm x 40 mm plate, A = 0.002 m^2, h_top = h_bot = 10 W/m^2K, eps = 0
        # Uniform 2.0 W across entire plate -> exact T = 25 + 2 / (2 * 10 * 0.002) = 75.0 C everywhere!
        outline = [[0, 0], [50, 0], [50, 40], [0, 40]]
        mesh = mesh_board_gmsh(outline, mesh_size_mm=6.0)
        res = solve_gmsh_fem(
            mesh,
            components=[{"reference": "PLATE", "power_w": 2.0, "bbox_mm": [-1, -1, 51, 41]}],
            thickness_mm=1.6,
            k_eff_w_mk=20.0,
            ambient_c=25.0,
            h_top_w_m2k=10.0,
            h_bot_w_m2k=10.0,
            emissivity=0.0,
        )
        self.assertAlmostEqual(res["min_c"], 75.0, places=3)
        self.assertAlmostEqual(res["max_c"], 75.0, places=3)
        self.assertAlmostEqual(res["heat_balance"]["convection_w"], 2.0, places=6)

    def test_3d_coupled_component_solder_pad_heat_transfer_to_board(self):
        """Heat generated inside 3D meshed component must flow across automatic solder pads into conformal PCB."""
        if not gmsh_available():
            self.skipTest("Gmsh Python API is not installed in this portable Python environment.")
        from quick_therm_plugin.thermal_gmsh_fem import solve_3d_assembly_gmsh_fem

        outline = [[0, 0], [50, 0], [50, 40], [0, 40]]
        board_mesh = mesh_board_gmsh(outline, refinement_points_mm=[(25.0, 20.0, 5.0)], mesh_size_mm=4.0, min_mesh_size_mm=1.5)
        comp = {
            "reference": "U1",
            "power_w": 2.0,
            "position_mm": [25.0, 20.0],
            "bbox_mm": [21.0, 16.0, 29.0, 24.0],
            "height_mm": 2.0,
            "pads": [
                {"number": "EP", "x_mm": 25.0, "y_mm": 20.0, "area_mm2": 16.0},
                {"number": "1", "x_mm": 22.0, "y_mm": 17.0, "area_mm2": 1.0},
                {"number": "2", "x_mm": 28.0, "y_mm": 23.0, "area_mm2": 1.0},
            ],
        }
        res = solve_3d_assembly_gmsh_fem(
            board_mesh,
            components=[comp],
            thickness_mm=1.6,
            k_board_w_mk=25.0,
            k_pkg_w_mk=5.0,
            k_solder_w_mk=58.0,
            solder_thickness_mm=0.10,
            ambient_c=25.0,
            h_top_w_m2k=12.0,
            h_bot_w_m2k=12.0,
            h_pkg_w_m2k=12.0,
            emissivity=0.85,
            comp_mesh_size_mm=2.5,
        )
        hb = res["heat_balance"]
        self.assertAlmostEqual(hb["input_w"], 2.0, places=6)
        self.assertLess(abs(hb["residual_w"]), 1e-8)
        u1 = res["components"][0]
        # Die junction > case > board_site > ambient (physical heat flow direction!)
        self.assertGreater(u1["junction_c"], u1["board_site_c"])
        self.assertGreater(u1["board_site_c"], 25.0)
        # Majority of heat must flow through the solder pads into the board
        self.assertGreater(u1["heat_to_board_w"], 1.5)
        self.assertEqual(u1["pad_count"], 3)
        self.assertAlmostEqual(u1["total_pad_area_mm2"], 18.0, places=3)
        self.assertGreater(u1["tet_count"], 10)
        self.assertEqual(len(res["component_3d_meshes"]), 1)


if __name__ == "__main__":
    unittest.main()

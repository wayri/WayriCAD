"""Conservation and geometry sensitivity checks for the multilayer screen."""
from __future__ import annotations

import copy
import math
import unittest

from quick_therm_plugin.thermal_multilayer import (
    _plated_wall_stencil, _source_weights, solve_multilayer_thermal,
    solve_multilayer_thermal_convergence,
)


def rectangle(x0=0, x1=12):
    return {"outer": [[x0, 0], [x1, 0], [x1, 12], [x0, 12]], "holes": []}


def inputs(environment="air"):
    shape = rectangle()
    geometry = {
        "outline_status": "valid", "outline": [{"outer_mm": shape["outer"], "holes_mm": []}],
        "bbox_mm": [0, 0, 12, 12],
        "layers": [
            {"id": 0, "name": "F.Cu", "z_mm": .0175, "thickness_mm": .035, "polygons_mm": [shape]},
            {"id": 31, "name": "B.Cu", "z_mm": 1.5825, "thickness_mm": .035, "polygons_mm": [shape]},
        ],
        "barrels": [], "mounting_holes": [{"id": "MH1", "x_mm": 6, "y_mm": 6, "plated": True}],
    }
    view = {"components": [{"reference": "U1", "position_mm": [6, 6],
                            "bbox_mm": [5, 5, 7, 7], "side": "top", "on_board": True}]}
    result = {"ambient_c": 20, "environment": environment,
              "components": [{"reference": "U1", "power_w": 1, "heat_path": "board"}]}
    settings = {"dielectric_k_w_mk": .3, "via_plating_mm": .025,
                "grid_cells_long_axis": 24, "board_emissivity": .85}
    return geometry, view, result, settings


class MultilayerThermalTests(unittest.TestCase):
    def test_outline_and_copper_overlaps_share_reactions_and_reject_conflicts(self):
        geometry, view, result, settings = inputs('vacuum')
        zone={'id':'plane1','layer_id':0,'label':'Top fixture plane','polygons_mm':[rectangle(0,3)]}
        geometry['boundary_zones']=[zone]
        rows = [{'kind':'edge','target':'left','temperature_c':20},
                {'kind':'zone','zone_id':'plane1','layer_id':0,'temperature_c':20}]
        settings.update(board_emissivity=0,fixed_temperature_boundaries=rows)
        solved=solve_multilayer_thermal(geometry,view,result,settings)
        self.assertAlmostEqual(solved['heat_balance']['prescribed_boundary_flux_w'],1,places=7)
        self.assertEqual(solved['heat_balance']['mount_flux_w'],0)
        self.assertEqual([row['shared_cell_count'] for row in solved['fixed_temperature_boundaries']],[24,24])
        self.assertTrue(all(row['heat_flux_w'] is None for row in solved['fixed_temperature_boundaries']))
        self.assertTrue(all(line[0]==20 for layer in solved['layers'] for line in layer['values_c']))
        self.assertGreater(solved['layers'][0]['sampled_max_c'],20)
        rows[1]['temperature_c']=21
        with self.assertRaisesRegex(ValueError,'Conflicting fixture temperatures'):
            solve_multilayer_thermal(geometry,view,result,settings)
        rows[1]['zone_id']='missing'
        with self.assertRaisesRegex(ValueError,'do not exist'):
            solve_multilayer_thermal(geometry,view,result,settings)

    def test_shared_ideal_contacts_conserve_heat_without_inventing_individual_flux(self):
        from wayricad_runtime.thermal_multilayer import solve_multilayer_thermal as shared_solve
        for solver in (solve_multilayer_thermal, shared_solve):
            geometry, view, result, settings = inputs('vacuum')
            geometry['mounting_holes'].append(dict(geometry['mounting_holes'][0], id='MH2'))
            settings.update(board_emissivity=0, mount_boundaries=[
                dict(id=identifier, temperature_c=20, contact_r_k_w=0)
                for identifier in ('MH1', 'MH2')])
            solved = solver(geometry, view, result, settings)
            self.assertAlmostEqual(solved['heat_balance']['mount_flux_w'], 1, places=5)
            self.assertLess(abs(solved['heat_balance']['residual_w']), 1e-5)
            for mount in solved['mounts']:
                self.assertIsNone(mount['heat_flux_w'])
                self.assertAlmostEqual(mount['shared_cell_heat_flux_w'], 1, places=5)
                self.assertEqual(mount['shared_contact_ids'], ['MH1', 'MH2'])
            settings['mount_boundaries'][1]['temperature_c'] = 30
            with self.assertRaisesRegex(ValueError, 'Conflicting fixture temperatures'):
                solver(geometry, view, result, settings)

    def test_radiation_newton_overshoot_does_not_reject_valid_equilibrium(self):
        geometry, view, result, settings = inputs("vacuum")
        settings.update(board_h_w_m2k=0, board_emissivity=.85)
        # Equal uniform heating of both faces gives an isothermal analytical
        # reference: P = emissivity * sigma * area * (T_K**4 - ambient_K**4).
        view["components"][0]["bbox_mm"] = [0, 0, 12, 12]
        second = copy.deepcopy(view["components"][0])
        second.update(reference="U2", side="bottom")
        view["components"].append(second)
        result["components"][0]["power_w"] = 50
        result["components"].append(
            {"reference": "U2", "power_w": 50, "heat_path": "board"})
        expected = (100/(.85*5.670374419e-8*2*.012*.012)+293.15**4)**.25-273.15
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertEqual(solved["status"], "converged")
        for part in solved["components"]:
            self.assertAlmostEqual(part["board_site_c"], expected, places=6)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-7)

    def test_drill_stencil_keeps_partial_boundary_cell_power(self):
        contact = {"outer": [[.2, 0], [2.36, 0], [2.36, 1], [.2, 1]],
                   "holes": [[[1.2, .2], [1.8, .2], [1.8, .8], [1.2, .8]]]}
        weights, mode, area, _, moved = _source_weights(
            {"reference": "U1", "bbox_mm": [.2, 0, 2.36, 1]},
            [(0, 0), (1, 0), (2, 0)], [.5, 1.5, 2.5], [.5],
            [0, 1, 2, 3], [0, 1], [contact],
            [{"x_mm": 1.5, "y_mm": .5, "drill_mm": .8}])
        self.assertEqual(mode, "saved_pad_copper_polygon_annulus_stencil")
        self.assertAlmostEqual(area, 1.8)
        self.assertAlmostEqual(moved, .64)
        self.assertEqual(len(weights), 2)
        self.assertAlmostEqual(sum(weight for _, weight in weights), 1)
        self.assertAlmostEqual(dict(weights)[2], .36/1.8)

    def test_unresolved_annulus_proxy_preserves_power(self):
        contact = {"outer": [[1.2, 0], [1.8, 0], [1.8, 1], [1.2, 1]],
                   "holes": [[[1.4, .3], [1.6, .3], [1.6, .7], [1.4, .7]]]}
        weights, mode, area, _, moved = _source_weights(
            {"reference": "U1", "bbox_mm": [1.2, 0, 1.8, 1]},
            [(0, 0), (1, 0), (2, 0)], [.5, 1.5, 2.5], [.5],
            [0, 1, 2, 3], [0, 1], [contact],
            [{"x_mm": 1.5, "y_mm": .5, "drill_mm": .4}])
        self.assertEqual(mode, "saved_pad_copper_polygon_unresolved_annulus_proxy")
        self.assertAlmostEqual(area, .52)
        self.assertAlmostEqual(moved, area)
        self.assertAlmostEqual(sum(weight for _, weight in weights), 1)
        self.assertNotIn(1, dict(weights))

    def test_narrow_copper_strip_survives_half_cell_phase_shift(self):
        geometry, view, result, settings = inputs()
        settings.update(board_h_w_m2k=50, board_emissivity=0, copper_blur_cells=1)
        counts = []
        for center_y in (6, 6.25):
            shifted = copy.deepcopy(geometry)
            strip = {"outer": [[0, center_y-.03], [12, center_y-.03],
                               [12, center_y+.03], [0, center_y+.03]], "holes": []}
            for layer in shifted["layers"]:
                layer["polygons_mm"] = [strip]
            solved = solve_multilayer_thermal(shifted, view, result, settings)
            counts.append(solved["mesh"]["copper_lateral_edges"])
            self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)
        self.assertGreater(min(counts), 0)

    def test_source_aligned_refinement_resolves_small_footprint_and_balances(self):
        geometry, view, result, settings = inputs()
        view["components"][0]["bbox_mm"] = [6.18, 6.18, 6.32, 6.32]
        coarse = solve_multilayer_thermal(geometry, view, result, settings)
        settings["source_refinement_factor"] = 2
        refined = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertGreater(refined["components"][0]["source_cells"],
                           coarse["components"][0]["source_cells"])
        self.assertGreater(refined["mesh"]["active_cells_per_layer"],
                           coarse["mesh"]["active_cells_per_layer"])
        self.assertLess(abs(refined["heat_balance"]["residual_w"]), 1e-6)

    def test_mesh_acceptance_rejects_change_and_underresolved_source(self):
        geometry, view, result, settings = inputs()
        acceptance = {"grid_cells_long_axis": [24, 48],
                      "maximum_change_c": 0, "minimum_source_cells": 1}
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings, acceptance)
        self.assertEqual(output["mesh_acceptance"]["status"], "FAIL")
        self.assertGreater(output["mesh_acceptance"]["maximum_change_c"], 0)
        acceptance["maximum_change_c"] = 1e9
        acceptance["minimum_source_cells"] = 1000
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings, acceptance)
        self.assertEqual(output["mesh_acceptance"]["status"], "FAIL")
        self.assertEqual(output["mesh_acceptance"]["underresolved_sources"], ["U1"])
        acceptance["minimum_source_cells"] = 1
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings, acceptance)
        self.assertEqual(output["mesh_acceptance"]["status"], "PASS")
        acceptance["maximum_field_change_c"] = .1
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings, acceptance)
        self.assertEqual(output["mesh_acceptance"]["status"], "FAIL")
        self.assertGreater(output["mesh_acceptance"]["maximum_field_change_c"], .1)

    def test_phase_sensitivity_is_reported_and_can_fail_the_gate(self):
        geometry, view, result, settings = inputs()
        settings.update(board_h_w_m2k=50, board_emissivity=0)
        acceptance = {"grid_cells_long_axis": [24, 48],
                      "maximum_change_c": 1e9, "minimum_source_cells": 1,
                      "phase_offset_fraction": [.5, .5],
                      "maximum_field_change_c": 0}
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings, acceptance)
        phase = output["mesh_acceptance"]["phase_sensitivity"]
        self.assertEqual(phase["status"], "FAIL")
        self.assertGreater(phase["maximum_field_change_c"], 0)

    def test_subcell_contact_does_not_pass_on_four_tiny_overlaps(self):
        geometry, view, result, settings = inputs()
        settings.update(board_h_w_m2k=50, board_emissivity=0)
        view["components"][0]["bbox_mm"] = [5.999, 5.999, 6.001, 6.001]
        result["components"][0]["power_w"] = .1
        output = solve_multilayer_thermal_convergence(
            geometry, view, result, settings,
            {"grid_cells_long_axis": [48, 80], "maximum_change_c": 1,
             "minimum_source_cells": 4})
        part = output["components"][0]
        self.assertEqual(part["source_cells"], 4)
        self.assertLess(part["effective_source_cells"], .001)
        self.assertEqual(output["mesh_acceptance"]["status"], "FAIL")
        self.assertEqual(output["mesh_acceptance"]["underresolved_sources"], ["U1"])

    def test_selected_saved_pad_contact_excludes_drilled_copper_void(self):
        geometry, view, result, settings = inputs()
        view["components"][0]["bbox_mm"] = [5, 5, 7, 7]
        geometry["source_contacts"] = [{
            "reference": "U1", "pad_number": "2", "layer_id": 0,
            "net": "DRAIN", "polygons_mm": [{
                "outer": [[5, 5], [7, 5], [7, 7], [5, 7]],
                "holes": [[[5.5, 5.5], [6.5, 5.5], [6.5, 6.5], [5.5, 6.5]]],
            }],
        }]
        settings["source_contact_pad_numbers"] = {"U1": "2"}
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        part = solved["components"][0]
        self.assertEqual(part["source_distribution"], "saved_pad_copper_polygon")
        self.assertEqual(part["source_pad_number"], "2")
        self.assertEqual(part["source_net"], "DRAIN")
        self.assertAlmostEqual(part["source_contact_area_mm2"], 3)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)
        settings["source_contact_pad_numbers"] = {"U1": "3"}
        with self.assertRaisesRegex(ValueError, "no saved copper contact"):
            solve_multilayer_thermal(geometry, view, result, settings)

    def test_annulus_source_stencil_avoids_drilled_cell_centers(self):
        geometry, view, result, settings = inputs()
        hole = [[6+.15*math.cos(2*math.pi*k/32),
                 6+.15*math.sin(2*math.pi*k/32)] for k in range(32)]
        geometry["barrels"] = [{"id": "V1", "x_mm": 6, "y_mm": 6,
                                 "drill_mm": .3, "span_layers": [0, 31],
                                 "outer_diameters_mm": {"0": .6, "31": .6}}]
        geometry["source_contacts"] = [{
            "reference": "U1", "pad_number": "2", "layer_id": 0,
            "net": "DRAIN", "polygons_mm": [{
                "outer": [[5, 5], [7, 5], [7, 7], [5, 7]],
                "holes": [hole],
            }],
        }]
        settings.update(source_contact_pad_numbers={"U1": "2"},
                        grid_cells_long_axis=80)
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        part = solved["components"][0]
        self.assertGreater(part["source_drill_redistributed_mm2"], 0)
        self.assertEqual(part["source_peak_cell"]["center_in_drill_id"], None)
        self.assertGreater(solved["mesh"]["barrel_stencil_edges"],
                           solved["mesh"]["via_vertical_edges"])
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)

    def test_drill_center_peak_is_flagged_not_physical_hotspot(self):
        geometry, view, result, settings = inputs()
        geometry["barrels"] = [{"id": "D1", "x_mm": 6, "y_mm": 6,
                                 "drill_mm": .3, "span_layers": [0, 31]}]
        view["components"][0]["bbox_mm"] = [5.999, 5.999, 6.001, 6.001]
        settings.update(grid_cells_long_axis=80, board_h_w_m2k=50,
                        board_emissivity=0)
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertEqual(solved["components"][0]["source_peak_cell"]["center_in_drill_id"],
                         "D1")
        accepted = solve_multilayer_thermal_convergence(
            geometry, view, result, settings,
            {"grid_cells_long_axis": [48, 80], "maximum_change_c": 1e9,
             "minimum_source_cells": 1})
        self.assertIn("source:U1", accepted["mesh_acceptance"]["drill_center_peaks"])
        self.assertEqual(accepted["mesh_acceptance"]["status"], "FAIL")

    def test_subcell_plated_wall_wraps_bore_without_contaminating_joule_map(self):
        geometry, view, result, settings = inputs()
        land = {"outer": [[6.13, 6.13], [6.37, 6.13], [6.37, 6.37], [6.13, 6.37]],
                "holes": []}
        geometry["barrels"] = [{"id": "V1", "kind": "via", "x_mm": 6.25, "y_mm": 6.25,
                                 "drill_mm": .152, "span_layers": [0, 31],
                                 "outer_diameters_mm": {"0": .24, "31": .24},
                                 "land_polygons_mm": {"0": [land], "31": [land]}}]
        settings["via_construction"] = {"V1": {"plating_mm": .025}}
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertEqual(solved["mesh"]["unresolved_barrel_stencils"], 0)
        self.assertEqual(solved["mesh"]["subcell_barrel_stencils"], 1)
        self.assertEqual(solved["mesh"]["barrel_stencil_edges"], 1)
        self.assertGreater(solved["via_construction"][0]["segments"][0]["top_to_bottom_heat_w"], 0)
        self.assertAlmostEqual(solved["heat_balance"]["residual_w"], 0, places=7)
        settings["copper_loss_sources"] = [
            {"id": "copper:via:V1:0-31", "barrel_id": "V1", "top_layer": 0, "bottom_layer": 31, "power_w": .2}]
        with self.assertRaisesRegex(ValueError, "resolved barrel contact"):
            solve_multilayer_thermal(geometry, view, result, settings)

    def test_subcell_wall_checks_actual_coverage_and_conserves_weights(self):
        via = {"x_mm": 1, "y_mm": 1, "drill_size_mm": [.35, .8], "drill_angle_deg": 37}
        edges = [0, 1, 2]
        active = {(0,0): 0, (1,0): 1, (0,1): 2, (1,1): 3}
        stencil = _plated_wall_stencil(via, .025, edges, edges, active)
        self.assertEqual(len(stencil), 4)
        self.assertAlmostEqual(math.fsum(weight for _, weight in stencil), 1, places=14)
        self.assertAlmostEqual(dict(stencil)[0], dict(stencil)[3], places=13)
        self.assertAlmostEqual(dict(stencil)[1], dict(stencil)[2], places=13)
        del active[(1,1)]
        self.assertEqual(_plated_wall_stencil(via, .025, edges, edges, active), [])

    def test_air_energy_conservation_and_distinct_layer_field(self):
        geometry, view, result, settings = inputs()
        events = []
        solved = solve_multilayer_thermal(
            geometry, view, result, settings,
            progress=lambda stage, completed, total, elapsed, eta:
            events.append((stage, completed, total, elapsed, eta)))
        self.assertEqual(solved["status"], "converged")
        self.assertEqual(len(solved["layers"]), 2)
        self.assertAlmostEqual(solved["heat_balance"]["input_w"], 1)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)
        self.assertGreater(solved["layers"][0]["sampled_max_c"],
                           solved["layers"][1]["sampled_max_c"])
        self.assertIsNone(solved["components"][0]["junction_c"])
        self.assertIn(("copper rasterization", 0), [(e[0], e[1]) for e in events])
        self.assertTrue(any(e[0] == "copper rasterization" and e[1] == e[2]
                            for e in events))
        self.assertTrue(any(e[0] == "thermal solve" and e[1] == 1 for e in events))

    def test_via_reduces_hotspot_against_bottom_fixture(self):
        geometry, view, result, settings = inputs("vacuum")
        settings.update(board_emissivity=0, mount_boundaries=[
            {"id": "MH1", "side": "bottom", "temperature_c": 20, "contact_r_k_w": 0}])
        plain = solve_multilayer_thermal(geometry, view, result, settings)
        geometry["barrels"] = [{"id": "V1", "kind": "via", "net": "GND",
                                 "x_mm": 6, "y_mm": 6, "drill_mm": .3,
                                 "span_layers": [0, 31], "contact_layers": [0, 31]}]
        with_via = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertGreater(plain["components"][0]["board_site_c"],
                           with_via["components"][0]["board_site_c"])
        self.assertEqual(with_via["mesh"]["via_vertical_edges"], 1)
        self.assertAlmostEqual(with_via["mounts"][0]["heat_flux_w"], 1, places=5)
        self.assertLess(abs(with_via["heat_balance"]["residual_w"]), 1e-6)

    def test_declared_via_construction_matches_parallel_axial_reference(self):
        geometry, view, result, settings = inputs("vacuum")
        geometry["barrels"] = [{"id": "via-1", "kind": "via", "x_mm": 6, "y_mm": 6,
                                 "drill_mm": .3, "span_layers": [0, 31]}]
        settings.update(board_emissivity=0, mount_boundaries=[
            {"id": "MH1", "side": "bottom", "temperature_c": 20, "contact_r_k_w": 0}])
        hollow = solve_multilayer_thermal(geometry, view, result, settings)
        settings["via_construction"] = {"via-1": {"plating_mm": .025, "fill_k_w_mk": 385}}
        filled = solve_multilayer_thermal(geometry, view, result, settings)
        row = filled["via_construction"][0]
        expected = 385*math.pi*(.175e-3)**2/1.565e-3
        self.assertAlmostEqual(row["axial_conductance_w_k"], expected, places=13)
        self.assertGreater(row["segments"][0]["top_to_bottom_heat_w"], 0)
        self.assertLess(filled["components"][0]["board_site_c"], hollow["components"][0]["board_site_c"])
        self.assertAlmostEqual(filled["heat_balance"]["residual_w"], 0, places=7)
        settings["via_construction"] = {"stale-via": {"fill_k_w_mk": 385}}
        with self.assertRaisesRegex(ValueError, "existing saved via ID"):
            solve_multilayer_thermal(geometry, view, result, settings)

    def test_through_plane_conductivity_controls_fixed_face_slab(self):
        geometry, view, result, settings = inputs("vacuum")
        for layer in geometry["layers"]:
            layer["polygons_mm"] = []
        view["components"][0]["bbox_mm"] = geometry["bbox_mm"]
        geometry["boundary_zones"] = [
            {"id": "fixed", "layer_id": 31, "label": "Bottom fixture", "polygons_mm": [rectangle()]}]
        settings.update(dielectric_through_k_w_mk=.5, board_emissivity=0,
                        fixed_temperature_boundaries=[
                            {"kind": "zone", "zone_id": "fixed", "layer_id": 31, "temperature_c": 20}])
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        expected_rise = 1.53e-3/(.5*(12e-3)**2)
        self.assertAlmostEqual(solved["layers"][0]["sampled_max_c"], 20+expected_rise, places=8)
        self.assertAlmostEqual(solved["heat_balance"]["prescribed_boundary_flux_w"], 1, places=8)

    def test_four_layer_barrel_connects_all_adjacent_stackup_intervals(self):
        geometry, view, result, settings = inputs("vacuum")
        geometry["layers"].insert(1, {"id": 1, "name": "In1.Cu", "z_mm": .4,
                                      "thickness_mm": .035, "polygons_mm": []})
        geometry["layers"].insert(2, {"id": 2, "name": "In2.Cu", "z_mm": 1.0,
                                      "thickness_mm": .035, "polygons_mm": []})
        geometry["barrels"] = [{"id": "V1", "x_mm": 6, "y_mm": 6,
                                 "drill_mm": .3, "span_layers": [0, 1, 2, 31],
                                 "contact_layers": [0, 31]}]
        settings.update(board_emissivity=0, mount_boundaries=[
            {"id": "MH1", "side": "bottom", "temperature_c": 20, "contact_r_k_w": 0}])
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertEqual(len(solved["layers"]), 4)
        self.assertEqual(solved["mesh"]["via_vertical_edges"], 3)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)

    def test_virtual_sink_node_and_optional_board_shunt(self):
        geometry, view, result, settings = inputs()
        view["components"].append({"reference": "U2", "position_mm": [8, 8],
                                   "bbox_mm": [7, 7, 9, 9], "side": "top", "on_board": True})
        result["components"].append({"reference": "U2", "power_w": 2, "heat_path": "heatsink"})
        settings.update(sink_exposed_area_mm2={"U2": 5000}, component_to_sink_k_per_w={"U2": 2})
        independent = solve_multilayer_thermal(geometry, view, result, settings)
        sink = next(row for row in independent["components"] if row["reference"] == "U2")
        self.assertAlmostEqual(sink["junction_c"], sink["sink_c"]+4)
        self.assertGreater(independent["heat_balance"]["sink_convection_w"]+
                           independent["heat_balance"]["sink_radiation_w"], 0)
        self.assertLess(abs(independent["heat_balance"]["residual_w"]), 1e-6)
        settings["sink_to_board_k_per_w"] = {"U2": 1}
        coupled = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertLess(abs(coupled["heat_balance"]["residual_w"]), 1e-6)
        self.assertNotAlmostEqual(coupled["components"][0]["board_site_c"],
                                  independent["components"][0]["board_site_c"], places=2)

    def test_virtual_sink_requires_exposed_area(self):
        geometry, view, result, settings = inputs()
        result["components"][0]["heat_path"] = "heatsink"
        with self.assertRaisesRegex(ValueError, "sink_exposed_area_mm2"):
            solve_multilayer_thermal(geometry, view, result, settings)

    def test_sink_only_vacuum_keeps_unpowered_board_at_ambient(self):
        geometry, view, result, settings = inputs("vacuum")
        result["components"][0]["heat_path"] = "heatsink"
        settings.update(board_emissivity=0, sink_emissivity=.85,
                        sink_exposed_area_mm2={"U1": 5000},
                        component_to_sink_k_per_w={"U1": 2})
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertEqual(solved["mesh"]["unexcited_regions_anchored_at_ambient"], 1)
        self.assertAlmostEqual(solved["layers"][0]["sampled_max_c"], 20)
        self.assertGreater(solved["components"][0]["sink_c"], 20)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)

    def test_finite_contact_mount_flux_is_signed(self):
        geometry, view, result, settings = inputs("vacuum")
        settings.update(board_emissivity=0, mount_boundaries=[
            {"id": "MH1", "temperature_c": 20, "contact_r_k_w": 3}])
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        self.assertAlmostEqual(solved["mounts"][0]["heat_flux_w"], 1, places=5)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)
        settings["board_emissivity"] = .85
        settings["mount_boundaries"][0]["temperature_c"] = 400
        solved = solve_multilayer_thermal(geometry, view, result, settings)
        # With another loss route, a hot fixture can inject heat into the board.
        self.assertLess(solved["mounts"][0]["heat_flux_w"], 0)

    def test_supersampling_does_not_bridge_separate_copper_islands(self):
        geometry, view, result, settings = inputs()
        islands = [rectangle(0, 5.8), rectangle(6.2, 12)]
        geometry["layers"][0]["polygons_mm"] = islands
        geometry["layers"][1]["polygons_mm"] = islands
        settings["copper_blur_cells"] = 1
        split = solve_multilayer_thermal(geometry, view, result, settings)
        full = copy.deepcopy(geometry)
        full["layers"][0]["polygons_mm"] = [rectangle()]
        full["layers"][1]["polygons_mm"] = [rectangle()]
        joined = solve_multilayer_thermal(full, view, result, settings)
        self.assertGreater(joined["mesh"]["copper_lateral_edges"],
                           split["mesh"]["copper_lateral_edges"])
        self.assertGreater(split["components"][0]["board_site_c"],
                           joined["components"][0]["board_site_c"])

    def test_mesh_refinement_stabilizes_source_temperature(self):
        geometry, view, result, settings = inputs()
        values = []
        for resolution in (24, 36, 48):
            settings["grid_cells_long_axis"] = resolution
            solved = solve_multilayer_thermal(geometry, view, result, settings)
            values.append(solved["components"][0]["board_site_c"])
            self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-6)
        self.assertLess(abs(values[2]-values[1]), abs(values[1]-values[0]))
        self.assertLess(abs(values[2]-values[1])/values[2], .01)

    def test_missing_material_and_vacuum_convection_rejected(self):
        geometry, view, result, settings = inputs("vacuum")
        del settings["dielectric_k_w_mk"]
        with self.assertRaises(ValueError):
            solve_multilayer_thermal(geometry, view, result, settings)
        settings["dielectric_k_w_mk"] = .3
        settings["board_h_w_m2k"] = 1
        with self.assertRaises(ValueError):
            solve_multilayer_thermal(geometry, view, result, settings)

    def test_npth_requires_explicit_mechanical_contact(self):
        geometry, view, result, settings = inputs("vacuum")
        geometry["mounting_holes"][0]["plated"] = False
        settings.update(board_emissivity=0, mount_boundaries=[
            {"id": "MH1", "temperature_c": 20, "contact_r_k_w": 0}])
        with self.assertRaisesRegex(ValueError, "NPTH"):
            solve_multilayer_thermal(geometry, view, result, settings)
        settings["mount_boundaries"][0]["mechanical_contact"] = True
        self.assertEqual(solve_multilayer_thermal(geometry, view, result, settings)["status"], "converged")


if __name__ == "__main__":
    unittest.main()

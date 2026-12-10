"""Checks for field-mapped limits and non-extrapolating thermal probes."""

import unittest

from quick_therm_plugin.thermal_review import (
    ThermalProbeIndex, component_context, cursor_readout, cursor_text, evaluate_limits, parse_temperature, sample_probes,
)


class Footprint:
    def __init__(self, reference, fields):
        self.reference = reference
        self.fields = fields

    def GetReference(self):
        return self.reference

    def GetFieldsText(self):
        return self.fields


class Board:
    def GetFootprints(self):
        return [Footprint("U1", {"Tmin": "0 °C", "Tmax": "80 °C"}),
                Footprint("U2", {"Tmin": "20 °C", "Tmax": "30 °C"}),
                Footprint("U3", {"Tmin": "20 °C"})]


class ReviewTests(unittest.TestCase):
    def test_manual_limits_override_saved_evidence_and_explicit_blank_is_unknown(self):
        thermal={"references":["U1","U2"],"components":[
            {"reference":"U1","junction_c":90},{"reference":"U2","junction_c":35}]}
        result=evaluate_limits(Board(),thermal,{"maximum_c":"Tmax"},
            {"U1":{"maximum_c":100},"U2":{"maximum_c":None}})
        self.assertEqual([row['status'] for row in result['rows']],['PASS','UNKNOWN'])
        self.assertEqual(result['rows'][0]['maximum_c'],100)
        self.assertIsNone(result['rows'][1]['maximum_c'])

    def test_manual_limits_without_saved_mapping(self):
        thermal={"references":["U1"],"components":[{"reference":"U1","junction_c":90}]}
        self.assertEqual(evaluate_limits(Board(),thermal,{},
            {"U1":{"minimum_c":0,"maximum_c":80}})['status'],'FAIL')
    def test_temperature_units_and_limits_are_per_component(self):
        self.assertAlmostEqual(parse_temperature("300 K"), 26.85)
        thermal = {"references": ["U1", "U2", "U3"],
                   "components": [{"reference": "U1", "junction_c": 40},
                                  {"reference": "U2", "junction_c": 35},
                                  {"reference": "U3", "junction_c": 25}]}
        result = evaluate_limits(Board(), thermal, {"minimum_c": "Tmin", "maximum_c": "Tmax"})
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual([row["status"] for row in result["rows"]], ["PASS", "FAIL", "UNKNOWN"])
        self.assertEqual(result["counts"], {"PASS": 1, "FAIL": 1, "UNKNOWN": 1})

    def test_probe_uses_board_model_and_rejects_outside(self):
        view = {"outline_status": "valid", "outline": [{"outer_mm": [[0, 0], [10, 0], [10, 10], [0, 10]], "holes_mm": []}]}
        network = {"board_field": {"x_centers_mm": [2.5, 7.5], "y_centers_mm": [2.5, 7.5],
                                   "values_c": [[30, 35], [32, 36]]}}
        result = sample_probes(view, network, [{"label": "TP1", "x_mm": 2, "y_mm": 2, "side": "top"},
                                                {"label": "TP2", "x_mm": 11, "y_mm": 5, "side": "bottom"}])
        self.assertEqual(result[0]["temperature_c"], 30)
        self.assertEqual(result[0]["source"], "thin_sheet_board_model")
        self.assertEqual(result[1]["status"], "UNKNOWN")

    def test_cursor_uses_true_cell_edges_and_component_hit(self):
        view = {"outline_status": "valid", "outline": [{
            "outer_mm": [[0, 0], [10, 0], [10, 10], [0, 10]], "holes_mm": []}],
            "components": [{"id": "u1", "reference": "U1", "side": "top",
                            "position_mm": [3, 3], "bbox_mm": [2, 2, 4, 4],
                            "junction_c": 54}]}
        network = {"components": [{"reference": "U1", "junction_c": 56}], "layers": [
            {"name": "F.Cu", "x_centers_mm": [1, 5], "y_centers_mm": [2, 7],
             "x_edges_mm": [0, 2, 10], "y_edges_mm": [0, 4, 10],
             "values_c": [[31, 35], [33, 37]]},
            {"name": "B.Cu", "x_centers_mm": [1, 5], "y_centers_mm": [2, 7],
             "x_edges_mm": [0, 2, 10], "y_edges_mm": [0, 4, 10],
             "values_c": [[28, 29], [30, 31]]}]}
        top = cursor_readout(view, network, 2.5, 3, "top")
        self.assertEqual(top["temperature_c"], 35)
        self.assertEqual(top["field_source"], "F.Cu layer model")
        self.assertEqual(top["junction_c"], 54)
        self.assertEqual(top["model_junction_c"], 56)
        self.assertEqual(top["component_id"], "u1")
        bottom = cursor_readout(view, network, 2.5, 3, "bottom")
        self.assertEqual(bottom["temperature_c"], 29)
        self.assertIsNone(bottom["junction_c"])
        self.assertFalse(cursor_readout(view, network, 11, 3, "top")["on_board"])


    def test_named_field_and_pin_use_exact_same_cell_even_at_shared_edge(self):
        view = {"outline_status": "valid", "outline": [{
            "outer_mm": [[0, 0], [10, 0], [10, 10], [0, 10]], "holes_mm": []}],
            "drills": [{"contour_mm": [[5, 5], [6, 5], [6, 6], [5, 6]]}]}
        field = {"name": "In1.Cu", "z_mm": 0.27,
                 "x_centers_mm": [1, 6], "y_centers_mm": [1, 6],
                 "x_edges_mm": [0, 2, 10], "y_edges_mm": [0, 2, 10],
                 "values_c": [[31, 35], [33, None]]}
        network = {"display_time_s": 0.1, "layers": [
            {**field, "name": "F.Cu", "values_c": [[41, 45], [43, 40]]}, field]}
        info = cursor_readout(view, network, 2, 1, "top", layer="In1.Cu")
        pin = sample_probes(view, network, [{"x_mm": 2, "y_mm": 1, "layer": "In1.Cu"}])[0]
        for key in ("temperature_c", "field_layer", "field_z_mm", "cell_center_mm",
                    "cell_bounds_mm", "display_time_s"):
            self.assertEqual(info[key], pin[key])
        self.assertEqual(info["temperature_c"], 35)
        self.assertEqual(info["cell_center_mm"], [6, 1])
        self.assertEqual(info["cell_bounds_mm"], [2, 0, 10, 2])
        self.assertEqual(info["field_z_mm"], 0.27)
        self.assertEqual(info["field_method"], "containing cell")
        self.assertEqual(cursor_readout(view, network, 2, 1, "top")["temperature_c"], 45)
        self.assertIsNone(cursor_readout(view, network, 2, 1, "top", layer="B.Cu")["temperature_c"])
        self.assertFalse(cursor_readout(view, network, 5.5, 5.5, "top")["on_board"])
        index = ThermalProbeIndex(view)
        for x, y in ((2, 1), (5.5, 5.5), (7, 7), (12, 7)):
            self.assertEqual(cursor_readout(view, network, x, y, "top", layer="In1.Cu"),
                             cursor_readout(view, network, x, y, "top", layer="In1.Cu", index=index))
        unknown = cursor_readout(view, network, 7, 7, "top", layer="In1.Cu")
        self.assertTrue(unknown["on_board"])
        self.assertIsNone(unknown["temperature_c"])

    def test_exact_projected_part_distinguishes_body_from_unknown_junction(self):
        view = {"outline_status": "valid", "outline": [{
            "outer_mm": [[0, 0], [10, 0], [10, 10], [0, 10]], "holes_mm": []}],
            "components": [
                {"id": "u1", "reference": "U1", "position_mm": [3, 3], "side": "top", "junction_c": 99},
                {"id": "u2", "reference": "U2", "position_mm": [8, 8], "side": "bottom",
                 "value": "Thermal pad", "junction_c": 54}]}
        network = {"display_time_s": 0.2, "components": [{
            "reference": "U2", "temperature_kind": "body", "component_temperature_c": 41.3,
            "junction_c": None, "board_site_c": 38.1, "power_w": 0.75, "heat_path": "board"}]}
        check = {"rows": [{"reference": "U2", "maximum_c": 80, "status": "PASS"}]}
        info = cursor_readout(view, network, 3, 3, "top", component_id="u2", limits=check)
        self.assertEqual(info["component"], component_context(view, network, "U2", limits=check))
        self.assertEqual(info["component"]["body_c"], 41.3)
        self.assertEqual(info["component"]["board_site_c"], 38.1)
        self.assertEqual(info["component"]["limit_status"], "UNKNOWN")
        self.assertIsNone(info["junction_c"])
        self.assertIn("body 41.3 °C", cursor_text(info))
        self.assertIn("Tj unknown", cursor_text(info))
        self.assertIsNone(cursor_readout(view, network, 3, 3, "top", pick_component=False)["component"])


if __name__ == "__main__":
    unittest.main()

"""Regression tests for shared runtime 3D/WebView, IPC arc tessellation, and bootstrap fixes."""
from __future__ import annotations

import math
from types import SimpleNamespace
import unittest
import urllib.request

from wayricad_runtime.ipc import polygon_points
from wayricad_runtime.local_webview import LocalHtmlServer


class RuntimeImprovementsTests(unittest.TestCase):
    def test_local_html_server_serves_large_documents_over_loopback(self):
        payload = "<!doctype html><html><body>" + ("X" * (2_500_000)) + "</body></html>"
        server = LocalHtmlServer(payload)
        try:
            with urllib.request.urlopen(server.url, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read().decode("utf-8")
                self.assertEqual(len(body), len(payload))
            updated_url = server.update("<html>updated</html>")
            self.assertNotEqual(updated_url, server.url + "_different")
            with urllib.request.urlopen(updated_url, timeout=5) as resp:
                self.assertEqual(resp.read().decode("utf-8"), "<html>updated</html>")
        finally:
            server.close()

    def test_ipc_polygon_points_tessellates_curved_arc_nodes(self):
        r = 10_000_000  # 10 mm in nm
        mid_coord = int(round(r * math.sqrt(0.5)))
        arc = SimpleNamespace(
            start=SimpleNamespace(x=r, y=0),
            mid=SimpleNamespace(x=mid_coord, y=mid_coord),
            end=SimpleNamespace(x=0, y=r),
        )
        nodes = [
            SimpleNamespace(has_arc=False, point=SimpleNamespace(x=0, y=0)),
            SimpleNamespace(has_arc=False, point=SimpleNamespace(x=r, y=0)),
            SimpleNamespace(has_arc=True, arc=arc),
            SimpleNamespace(has_arc=False, point=SimpleNamespace(x=0, y=r)),
        ]
        poly = SimpleNamespace(outline=SimpleNamespace(nodes=nodes), holes=[])
        outline, holes = polygon_points(poly)
        self.assertEqual(holes, [])
        self.assertGreater(len(outline), 6)
        self.assertIn((0, 0), outline)
        self.assertIn((r, 0), outline)
        self.assertIn((0, r), outline)
        # All tessellated arc points should lie on radius r within 2000 nm
        arc_pts = [pt for pt in outline if pt[0] > 0 and pt[1] > 0]
        self.assertTrue(arc_pts)
        for x, y in arc_pts:
            self.assertAlmostEqual(math.hypot(x, y), r, delta=2000)

    def test_bootstrap_maps_quick_therm_profile(self):
        from pathlib import Path
        source = Path(__file__).resolve().parents[1] / "wayricad_runtime" / "bootstrap.py"
        text = source.read_text(encoding="utf-8")
        self.assertIn("quick-therm", text)

    def test_webview_3d_builds_offline_html_with_results_viewer(self):
        import json
        import tempfile
        from pathlib import Path
        from wayricad_runtime.webview_3d import build_3d_analysis_html, extract_scene_data
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / "demo.kicad_pcb"
            pcb.write_text("(kicad_pcb (version 20240108))\n", encoding="utf-8")
            doc = build_3d_analysis_html(
                board_path=pcb,
                result_payload={"quick_therm": {"environment": "air", "ambient_c": 25.0}},
                title="QuickTherm 3D Test",
                profile_badges={"Airflow (m/s)": "1.5"},
            )
            self.assertIn("WayriCADResultsViewer", doc)
            self.assertIn("connect-src blob: data:", doc)
            self.assertIn("Iso-contours", doc)
            self.assertIn("AirSlice plume", doc)
            self.assertIn("KiCadWebView.Viewer", doc)
        # Verify transient RC & Quick PI vector-valued J fields extract cleanly
        tr = json.loads((root / "docs" / "examples" / "analysis-results" / "quick-therm-rc.json").read_text(encoding="utf-8"))
        tr_scene = extract_scene_data(result_payload=tr, title="QuickTherm Transient")
        self.assertEqual(len(tr_scene["frames"]), 7)
        self.assertTrue(tr_scene["air_slice_supported"])
        pi = json.loads((root / "docs" / "examples" / "analysis-results" / "quick-pi-strip.json").read_text(encoding="utf-8"))
        pi_scene = extract_scene_data(result_payload=pi, title="Quick PI")
        self.assertGreaterEqual(len(pi_scene["fields"]), 2)
        self.assertFalse(pi_scene["air_slice_supported"])

    def test_webview_3d_extracts_all_quick_suite_payloads(self):
        from wayricad_runtime.webview_3d import extract_scene_data

        # QuickTherm lowercase heat_balance + mounts + merged transient_study
        qt_scene = extract_scene_data(
            result_payload={
                "quick_therm": {"environment": "air", "ambient_c": 25.0},
                "thermal_network": {
                    "heat_balance": {"input_w": 2.5, "board_convection_w": 1.8, "board_radiation_w": 0.4, "mount_flux_w": 0.3},
                    "mounts": [{"x_mm": 5.0, "y_mm": 5.0, "name": "M1", "flux_w": 0.3}],
                },
                "transient_study": {
                    "transient": {
                        "ambient_c": 25.0,
                        "times_s": [0.0, 10.0, 20.0],
                        "components": [{"reference": "U1", "temperature_c": [25.0, 40.0, 52.0]}],
                    }
                },
            },
            title="QuickTherm Combined",
        )
        self.assertEqual(qt_scene["tool"], "QUICKTHERM")
        self.assertTrue(any("Input: 2.500 W" in line for line in qt_scene["summary"]))
        self.assertEqual(len(qt_scene["contacts"]), 1)
        self.assertEqual(len(qt_scene["frames"]), 3)

        # Quick SI / Quick RLGC routed copper segments
        rlc_scene = extract_scene_data(
            result_payload={
                "trace_rlc": {
                    "z0_ohm": 50.2,
                    "r_dc_ohm": 0.12,
                    "l_nh": 14.5,
                    "c_pf": 5.8,
                    "sections": [
                        {"start_mm": [0.0, 0.0], "end_mm": [10.0, 0.0], "z0_ohm": 50.2, "layer": "F.Cu"},
                        {"start_mm": [10.0, 0.0], "end_mm": [10.0, 10.0], "z0_ohm": 49.8, "layer": "B.Cu"},
                    ],
                }
            },
            title="Quick RLGC",
        )
        self.assertEqual(rlc_scene["tool"], "QUICKRLCG")
        self.assertEqual(rlc_scene["fields"][0]["kind"], "segments")
        self.assertEqual(len(rlc_scene["fields"][0]["segments"]), 2)

        # Quick Magnetics multilayer spiral coil + actuator dynamics (asdict(MagneticResult) shape)
        mag_scene = extract_scene_data(
            result_payload={
                "magnetic_result": {
                    "inductance_uh": 10.4,
                    "resistance_dc_ohm": 0.35,
                    "q_factor": 24.0,
                    "self_resonance_mhz": 42.5,
                    "segments": [
                        {"layer": 0, "x1_mm": 0.0, "y1_mm": 0.0, "x2_mm": 8.0, "y2_mm": 0.0},
                        {"layer": 1, "x1_mm": 8.0, "y1_mm": 0.0, "x2_mm": 8.0, "y2_mm": 8.0},
                    ],
                    "dynamics": {
                        "samples": [
                            {"time_s": 0.0, "current_A": 0.0, "displacement_mm": 0.0},
                            {"time_s": 0.01, "current_A": 1.2, "displacement_mm": 0.4},
                        ]
                    },
                }
            },
            title="Quick Magnetics",
        )
        self.assertEqual(mag_scene["tool"], "QUICK MAGNETICS")
        self.assertEqual(mag_scene["fields"][0]["kind"], "segments")
        self.assertEqual(len(mag_scene["frames"]), 2)
        self.assertTrue(any("L: 10.400 µH" in line for line in mag_scene["summary"]))

        # Standalone Quick PI electrothermal coupled grid
        et_scene = extract_scene_data(
            result_payload={
                "electrothermal": {
                    "status": "converged",
                    "hot": {"voltage_drop_V": 0.045},
                    "thermal": {
                        "layers": [
                            {
                                "name": "F.Cu",
                                "x_centers_mm": [0.0, 10.0],
                                "y_centers_mm": [0.0, 10.0],
                                "values_c": [[30.0, 35.0], [32.0, 42.0]],
                            }
                        ]
                    },
                }
            },
            title="Quick PI Electrothermal",
        )
        self.assertEqual(et_scene["tool"], "QUICK PI")
        self.assertEqual(len(et_scene["fields"]), 1)
        self.assertTrue(any("Hot IR drop: 45.00 mV" in line for line in et_scene["summary"]))


if __name__ == "__main__":
    unittest.main()

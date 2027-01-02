"""Analytical and contract tests for Next-Gen QuickTherm capabilities:
- Single-click & forget Auto Joule Heating discovery & multi-rail loss merging
- Transient thermal profiles (Step, Pulse, PWM, Mission, Ramp-Soak) + T_Jmax margins
- Thermal coupling matrix (theta_JA and mutual Psi_ij reciprocity)
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
from scipy.sparse import csr_matrix

from quick_therm_plugin.auto_joule import discover_power_rails, solve_and_merge_rails
from quick_therm_plugin.thermal_coupling import compute_coupling_matrix
from quick_therm_plugin.transient_profiles import (
    PROFILE_PRESETS,
    build_profile_schedule,
    solve_rc_profile,
)


SAMPLE_PCB = """(kicad_pcb (version 20240108)
  (net 0 "")
  (net 1 "+3V3")
  (net 2 "GND")
  (net 3 "SDA")
  (footprint "Connector:PinHeader" (at 5 10)
    (property "Reference" "J1")
    (pad "1" thru_hole circle (at 0 0) (net 1 "+3V3"))
    (pad "2" thru_hole circle (at 2.54 0) (net 2 "GND"))
  )
  (footprint "Package_QFP:LQFP-48" (at 45 25)
    (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (net 1 "+3V3"))
    (pad "2" smd rect (at 1 0) (net 2 "GND"))
    (pad "3" smd rect (at 2 0) (net 3 "SDA"))
  )
  (segment (start 5 10) (end 45 25) (width 0.8) (layer "F.Cu") (net 1))
  (segment (start 7.54 10) (end 46 25) (width 0.8) (layer "B.Cu") (net 2))
)
"""


class NextGenThermalTests(unittest.TestCase):
    def test_discover_power_rails_and_merge_auto_joule_losses(self):
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / "power_demo.kicad_pcb"
            pcb.write_text(SAMPLE_PCB, encoding="utf-8")
            sha = hashlib.sha256(pcb.read_bytes()).hexdigest()

            rails = discover_power_rails(pcb)
            nets = [r["net"] for r in rails]
            self.assertIn("+3V3", nets)
            self.assertIn("GND", nets)
            self.assertNotIn("SDA", nets)
            r3v3 = next(r for r in rails if r["net"] == "+3V3")
            self.assertEqual(r3v3["suggested_source"], "J1.1")
            self.assertEqual(r3v3["suggested_sink"], "U1.1")
            self.assertAlmostEqual(r3v3["estimated_voltage_V"], 3.3, places=2)

            # Mock a valid Quick PI 2.5D bundle and verify exact multi-rail energy conservation
            def fake_pi_solver(req):
                p_tri = 0.25 if req["net"] == "+3V3" else 0.15
                return {
                    "source_sha256": sha,
                    "geometry": {
                        "source_sha256": sha,
                        "layers": [{"id": 0, "name": "F.Cu", "z_mm": 0.0175, "thickness_mm": 0.035}],
                    },
                    "mesh": {
                        "points_mm": [[0.0, 0.0, 0.0175], [10.0, 0.0, 0.0175], [0.0, 10.0, 0.0175]],
                        "triangles": [[0, 1, 2]],
                        "triangle_thickness_mm": [0.035],
                        "vias": [],
                    },
                    "result": {
                        "model": "2.5D DC conduction",
                        "feasibility": {"operating_point_valid": True},
                        "cell_power_W": [p_tri],
                        "cell_layer": [0],
                        "vias": [],
                        "conductor_power_W": p_tri,
                        "voltage_drop_V": 0.05,
                        "max_current_density_A_mm2": 12.4,
                    },
                }

            merged = solve_and_merge_rails(
                pcb,
                sha,
                [
                    {"net": "+3V3", "source_terminal": "J1.1", "sink_terminal": "U1.1", "sink_current": 2.0},
                    {"net": "GND", "source_terminal": "J1.2", "sink_terminal": "U1.2", "sink_current": 2.0},
                ],
                solver=fake_pi_solver,
            )
            self.assertEqual(merged["rail_count"], 2)
            self.assertAlmostEqual(merged["input_w"], 0.40, places=9)
            self.assertEqual(len(merged["sources"]), 2)
            self.assertEqual(len(merged["rail_summaries"]), 2)

    def test_transient_profiles_energy_conservation_and_margins(self):
        # Verify all presets build valid strictly increasing schedules
        for name, preset in PROFILE_PRESETS.items():
            sched = build_profile_schedule(preset)
            pts = sched["points"]
            self.assertGreaterEqual(len(pts), 2, name)
            self.assertTrue(all(b[0] > a[0] for a, b in zip(pts, pts[1:])), name)

        # PWM 50% duty cycle with peak=2.0, base=0.0 must have exact average multiplier = 1.0
        pwm = build_profile_schedule({"kind": "pwm", "duration_s": 40.0, "period_s": 10.0, "duty_cycle": 0.5, "peak_multiplier": 2.0, "base_multiplier": 0.0})
        self.assertAlmostEqual(pwm["average_multiplier"], 1.0, places=6)

        # Solve mission profile and check exact energy input and T_Jmax margin detection
        res = solve_rc_profile(
            [{"reference": "U1", "step_power_W": 2.0, "r_th_k_per_w": 25.0, "c_th_j_per_k": 1.0, "max_temperature_c": 100.0}],
            PROFILE_PRESETS["mission_boot_burst_sleep"],
            ambient_c=25.0,
        )
        tr = res["transient"]
        u1 = tr["components"][0]
        # Expected energy: 2W * (10*1.4 + 20*2.5 + 50*1.0 + 40*0.15) = 2 * 120 = 240 J
        self.assertAlmostEqual(u1["energy_balance"]["input_J"], 240.0, places=2)
        self.assertGreater(u1["peak_temperature_c"], 100.0)
        self.assertLess(u1["margin_k"], 0.0)
        self.assertGreater(u1["exceeded_duration_s"], 0.0)

    def test_thermal_coupling_matrix_analytical_reciprocity(self):
        # 2-node thermal network:
        # Node 0 to ambient: G0 = 0.05 W/K; Node 1 to ambient: G1 = 0.10 W/K; Coupling G01 = 0.05 W/K
        # K = [[0.10, -0.05], [-0.05, 0.15]]; det = 0.015 - 0.0025 = 0.0125
        # K^-1 = [[12.0, 4.0], [4.0, 8.0]] K/W
        K = csr_matrix(np.array([[0.10, -0.05], [-0.05, 0.15]]))
        res = compute_coupling_matrix(K, {"U1": np.array([1.0, 0.0]), "U2": np.array([0.0, 1.0])})
        self.assertAlmostEqual(res["self_theta_ja_k_per_w"]["U1"], 12.0, places=4)
        self.assertAlmostEqual(res["self_theta_ja_k_per_w"]["U2"], 8.0, places=4)
        # Exact reciprocity: Psi_12 == Psi_21 == 4.0 K/W
        self.assertAlmostEqual(res["matrix_k_per_w"][0][1], 4.0, places=4)
        self.assertAlmostEqual(res["matrix_k_per_w"][1][0], 4.0, places=4)


if __name__ == "__main__":
    unittest.main()

"""Independent circuit and propagation checks for the calculated two-port."""
import cmath
import json
import math
import unittest

from signal_integrity_advisor_plugin.channel_model import solve_channel


def line(z=50, length=1, alpha=0):
    # Distortionless line, v=2e8 m/s, gamma=alpha+j omega/v.
    return dict(kind="line", length_m=length, r_ohm_per_m=alpha*z,
                l_h_per_m=z/2e8, g_s_per_m=alpha/z, c_f_per_m=1/(2e8*z))


def part(kind, value, **kwargs):
    return dict(kind=kind, value_si=value, **kwargs)


def run_network(stages, grid=(0,), ref=50):
    result = solve_channel(stages, grid, reference_ohm=ref, source_ohm=31, load_ohm=73)
    json.dumps(result, allow_nan=False)
    return result["samples"]


class ChannelTests(unittest.TestCase):
    def near(self, actual, expected, tol=2e-12):
        self.assertLessEqual(abs(complex(*actual)-expected), tol)

    def test_matched_lines(self):
        for alpha in (0, 0.18):
            for row in run_network([line(alpha=alpha)], [0, 8e6, 29e6, 60e6, 104e6, 128e6]):
                expected = cmath.exp(-alpha-1j*math.tau*row["frequency_hz"]/2e8)
                self.near(row["s11"], 0)
                self.near(row["s22"], 0)
                self.near(row["s21"], expected)
                self.near(row["s12"], expected)
                self.assertAlmostEqual(row["group_delay_s"], 5e-9, delta=1e-20)
                self.assertAlmostEqual(row["insertion_loss_db"], 20*alpha/math.log(10))
                self.assertAlmostEqual(row["max_power_gain"], math.exp(-2*alpha))

    def test_series_elements_and_reference(self):
        f = 3e7
        w = math.tau*f
        for stage, z in [(part("R", 20), 20), (part("R", 0), 0),
                         (part("C", 2e-12, esr_ohm=3), 3-1j/(w*2e-12)),
                         (part("L", 5e-9), 1j*w*5e-9),
                         (part("L", 0, esr_ohm=2), 2)]:
            for ref in (35, 50, 75):
                row = run_network([stage], [f], ref)[0]
                self.near(row["s11"], z/(2*ref+z))
                self.near(row["s21"], 2*ref/(2*ref+z))
                self.near(row["loaded_transfer"], 73/(31+z+73))
                self.assertIsNone(row["group_delay_s"])
        self.near(run_network([part("L", 1)])[0]["s21"], 1)

    def test_dc_opens_and_isolated_islands(self):
        stages = [part("C", 1e-9), line(), part("C", 0)]
        for row in run_network(stages, [0, 1e6]):
            self.assertTrue(row["analytical_open"])
            if row["frequency_hz"] == 0:
                self.near(row["s11"], 1)
            else:
                # An open at the far end still presents the stub and capacitor.
                w = math.tau*row["frequency_hz"]
                zin = -1j*(50/math.tan(w/2e8) + 1/(w*1e-9))
                self.near(row["s11"], (zin-50)/(zin+50))
            self.near(row["s21"], 0)
            self.near(row["loaded_transfer"], 0)
            for field in ("phase_deg", "insertion_loss_db", "group_delay_s"):
                self.assertIsNone(row[field])
        dc = run_network([line() | {"r_ohm_per_m": 10}])[0]
        self.near(dc["loaded_transfer"], 73/114)

    def test_split_reversal_and_lossless_power(self):
        a, b = line(32), line(83)
        f = [32e6]
        full = run_network([a, b], f)[0]
        split = run_network([line(32, .25), line(32, .75), b], f)[0]
        reverse = run_network([b, a], f)[0]
        for key in ("s11", "s21", "s12", "s22", "loaded_transfer"):
            self.near(split[key], complex(*full[key]))
        self.near(reverse["s11"], complex(*full["s22"]))
        self.near(reverse["s21"], complex(*full["s12"]))
        self.assertGreater(abs(complex(*reverse["s11"])-complex(*full["s11"])), .1)
        self.assertAlmostEqual(sum(abs(complex(*full[k]))**2 for k in ("s11", "s21")), 1)
        self.assertAlmostEqual(full["max_power_gain"], 1)
        self.assertLess(full["reciprocity_error"], 1e-13)

    def test_large_finite_terminations_and_cancellation(self):
        net = solve_channel([part("R", 0)], [0.], reference_ohm=1e308,
                            source_ohm=1e308, load_ohm=1e308)
        self.near(net["samples"][0]["loaded_transfer"], .5)
        with self.assertRaises(InterruptedError):
            solve_channel([line()], [0.], reference_ohm=50., cancelled=lambda: True)

    def test_loaded_quarter_wave(self):
        # At lambda/4, Vin=j Zc Iout and Iin=j Vout/Zc.
        row = run_network([line(75), part("R", 11)], [50e6])[0]
        self.near(row["loaded_transfer"], 73/(1j*(75+31*84/75)))
        self.assertLessEqual(row["max_power_gain"], 1+1e-12)

    def test_alias_and_attenuation(self):
        for row in run_network([line()], [0, 200e6]):
            self.assertIsNone(row["group_delay_s"])
        row = run_network([line(alpha=600)])[0]
        self.assertAlmostEqual(complex(*row["s21"]).real/math.exp(-600), 1, places=11)
        with self.assertRaisesRegex(ValueError, "underflow"):
            run_network([line(alpha=400), line(alpha=400)])
        with self.assertRaisesRegex(ValueError, "underflow"):
            run_network([line(alpha=900)])

    def test_rejections(self):
        for stages in ([], [{}], [part("via", 2)], [part("R", True)], [part("C", -1)],
                       [part("L", 0, esr_ohm=None)], [line(length=0)],
                       [line() | {"c_f_per_m": 0}], [line() | {"g_s_per_m": [1, 2]}],
                       [line() | {"r_ohm_per_m": math.inf}]):
            with self.subTest(stages=stages), self.assertRaises(ValueError):
                run_network(stages)
        for grid in ([], [-1], [math.nan], [1, 1], [2, 1]):
            with self.assertRaises(ValueError):
                run_network([line()], grid)
        for kwargs in (dict(reference_ohm=0), dict(reference_ohm=50, source_ohm=1),
                       dict(reference_ohm=50, source_ohm=0, load_ohm=10)):
            with self.assertRaises(ValueError):
                solve_channel([line()], [0], **kwargs)

    def test_independent_telegrapher_matrix_exponential(self):
        try:
            import numpy as np
            from scipy.linalg import expm
        except ImportError:
            self.skipTest("Optional independent SciPy oracle unavailable")
        grid = [0, 3e6, 7e7, 4e8]
        r, g = [1, 2, 4, 7], [0, .001, .003, .009]
        a = line(40, .12) | {"r_ohm_per_m": r, "g_s_per_m": g}
        rows = run_network([a, part("L", 3e-9), line(82, .19)], grid)
        for i, row in enumerate(rows):
            jw = 1j*math.tau*grid[i]
            first = expm(.12*np.array([[0, r[i]+jw*40/2e8], [g[i]+jw/(40*2e8), 0]]))
            last = expm(.19*np.array([[0, jw*82/2e8], [jw/(82*2e8), 0]]))
            chain = first @ [[1, jw*3e-9], [0, 1]] @ last
            v, current = chain @ [73, 1]
            self.near(row["loaded_transfer"], 73/(v+31*current))
            # Solve V1,I1 = chain @ (V2,-I2) for each incident wave.
            u, h = np.array([1, 1/50]), np.array([1, -1/50])
            scattering = np.linalg.solve(np.column_stack((h, -chain@u)),
                                         np.column_stack((-u, chain@h)))
            for j, key in enumerate(("s11", "s12", "s21", "s22")):
                self.near(row[key], scattering.flat[j])
            peak = np.linalg.svd(scattering, compute_uv=False)[0]**2
            self.assertAlmostEqual(row["max_power_gain"], peak, delta=2e-12)
            self.assertLessEqual(peak, 1+2e-12)

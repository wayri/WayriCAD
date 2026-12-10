import math
import unittest
from trace_impedance_plugin.rlc_model import slab_skin_factor,via_barrel,ac_resistance_per_m
from trace_impedance_plugin.frequency_analysis import sweep

class FrequencyTests(unittest.TestCase):
    def test_dc_and_skin_asymptotes(self):
        self.assertEqual(slab_skin_factor(0,.035),1)
        self.assertAlmostEqual(slab_skin_factor(.000001,.035),1,places=8)
        one=slab_skin_factor(10000,.035,1);two=slab_skin_factor(10000,.035,2)
        self.assertAlmostEqual(one/two,2,places=6)
        self.assertAlmostEqual(slab_skin_factor(40000,.035)/one,2,places=6)

    def test_via_ac_resistance_increases_and_dc_preserved(self):
        dc=via_barrel(1.6,.3);ac=via_barrel(1.6,.3,frequency_mhz=1000)
        self.assertEqual(dc['resistance_ohm'],dc['resistance_ac_ohm'])
        self.assertEqual(dc['resistance_ohm'],ac['resistance_ohm'])
        self.assertGreater(ac['resistance_ac_ohm'],ac['resistance_ohm'])

    def test_sweep_includes_vias_and_keeps_unknown_inductance(self):
        via=via_barrel(1.6,.3)
        path={'segments':[dict(kind='via',length_mm=1.6,plating_mm=.025,**{k:via[k] for k in ('resistance_ohm','inductance_nh')})]}
        result=sweep(path,1,1000,5)
        self.assertAlmostEqual(result['rows'][-1]['resistance_one_face_ohm'],via_barrel(1.6,.3,frequency_mhz=1000)['resistance_ac_ohm'])
        path['segments'][0]['inductance_nh']=None
        self.assertIsNone(sweep(path)['rows'][0]['series_magnitude_ohm'])

    def test_bad_frequency_and_workload_rejected(self):
        for kwargs in ({'minimum_mhz':0},{'maximum_mhz':math.inf},{'points':1000}):
            with self.assertRaises(ValueError):sweep({'segments':[]},**kwargs)
        for value in (-1,math.nan,math.inf):
            with self.assertRaises(ValueError):slab_skin_factor(value,.035)

    def test_transition_is_smooth_not_skin_depth_cutoff(self):
        values=[ac_resistance_per_m(f,.3,.035) for f in (.01,.1,1,10,100)]
        self.assertEqual(values,sorted(values))
        self.assertGreater(values[1],values[0])


class DistributedFrequencyTests(unittest.TestCase):
    def setUp(self):
        self.section = dict(kind='track', status='ok', geometry='straight', layer='F.Cu',
                            reference_layer='In1.Cu', item_uuid='resolved-track',
                            length_mm=100., width_mm=.25, copper_thickness_mm=.035,
                            resistance_ohm=0.2, inductance_nh=25., capacitance_pf=10.)

    def test_distortionless_line_has_exact_real_impedance_and_propagation(self):
        from trace_impedance_plugin.frequency_analysis import _distributed_row

        # Independent Heaviside condition R/L=G/C=k. V and I both see the
        # same damping constant k and the line impedance remains sqrt(L/C).
        inductance, capacitance, rate = 250e-9, 100e-12, 1e7
        frequency = 100.
        omega = math.tau * frequency * 1e6
        line = dict(length_m=.1, inductance_h_per_m=inductance, capacitance_f_per_m=capacitance,
                    effective_loss_tangent=rate / omega, section_number=1, item_uuid='track',
                    layer='F.Cu', reference_layer='In1.Cu')
        row = _distributed_row(frequency, rate * inductance, line)
        self.assertAlmostEqual(row['line_z0_real_ohm'], 50., places=12)
        self.assertAlmostEqual(row['line_z0_imag_ohm'], 0., places=12)
        self.assertAlmostEqual(row['line_phase_rad_per_m'], omega / 2e8, places=12)
        self.assertAlmostEqual(row['line_propagation_loss_db'], 20 * math.log10(math.exp(rate * .1 / 2e8)))

    def test_loss_and_section_identity_without_changing_existing_copper_results(self):
        path = {'segments': [self.section]}
        legacy = sweep(path, 10, 100, 3)
        lossless = sweep(path, 10, 100, 3, section_number=1, effective_loss_tangent=0.)
        lossy = sweep(path, 10, 100, 3, section_number=1, effective_loss_tangent=.02)
        self.assertNotIn('distributed_line', legacy)
        self.assertEqual(lossy['distributed_line']['item_uuid'], 'resolved-track')
        for before, without, with_loss in zip(legacy['rows'], lossless['rows'], lossy['rows']):
            self.assertEqual({key: with_loss[key] for key in before}, before)
            self.assertEqual(without['line_conductance_s_per_m'], 0.)
            self.assertGreater(without['line_propagation_loss_db'], 0.)
            self.assertGreater(with_loss['line_propagation_loss_db'], without['line_propagation_loss_db'])
            self.assertEqual(with_loss['line_item_uuid'], 'resolved-track')
            self.assertAlmostEqual(with_loss['line_conductance_s_per_m'],
                                   math.tau * with_loss['frequency_mhz'] * 1e6 * 100e-12 * .02)

    def test_unmodeled_sections_and_missing_inputs_are_not_estimated(self):
        for section in (dict(self.section, kind='zone'), dict(self.section, status='partial'),
                        dict(self.section, geometry='arc'), dict(self.section, inductance_nh=None)):
            with self.assertRaisesRegex(ValueError, 'straight, modeled track'):
                sweep({'segments': [section]}, section_number=1, effective_loss_tangent=.02)
        for section_number, loss_tangent in ((0, .02), (2, .02), (1, None), (1, -1), (1, math.nan)):
            with self.assertRaises(ValueError):
                sweep({'segments': [self.section]}, section_number=section_number, effective_loss_tangent=loss_tangent)

    def test_impedance_target_keeps_section_and_path_verdicts_independent(self):
        path = {'status': 'partial', 'segments': [self.section]}
        settings = dict(section_number=1, effective_loss_tangent=.01)
        passing = sweep(path, 100, 1000, 3, target_ohm=50., tolerance_pct=5., **settings)
        failing = sweep(path, 100, 1000, 3, target_ohm=40., tolerance_pct=5., **settings)
        self.assertEqual(passing['status'], 'PARTIAL')
        self.assertEqual(passing['section_impedance_screening']['status'], 'within_sampled_target')
        self.assertEqual(failing['section_impedance_screening']['outside_samples'], 3)
        self.assertEqual(len({row['line_target_status'] for row in failing['rows']}), 1)
        self.assertEqual(failing['rows'][0]['line_target_status'], 'outside_target')
        with self.assertRaisesRegex(ValueError, 'Specify a reviewed track section'):
            sweep(path, target_ohm=50.)
        with self.assertRaisesRegex(ValueError, 'positive finite'):
            sweep(path, target_ohm=50., tolerance_pct=100., **settings)

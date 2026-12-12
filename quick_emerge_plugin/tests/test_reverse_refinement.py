import unittest
from unittest.mock import patch

from quick_emerge_plugin.advanced_studies import solve_optimization
from quick_emerge_plugin.model import config_digest, validate_config
from quick_emerge_plugin.reporting import build_html_report, validate_report_result
from quick_emerge_plugin.tests.test_reporting import fixture
from pathlib import Path


def study(goal='target_then_coarsen', **kwargs):
    return validate_config(dict(mode='pcb_line', points=3, line_width_mm=2,
                                advanced=dict(study='optimization', optimization_goal=goal,
                                              optimize_evaluations=3, **kwargs)))


def simulate(config, modify=None):
    def solve(c, *args, **kwargs):
        result = fixture(Path(__file__).parent / 'fixtures/region_coupon.kicad_pcb')
        result.update(config=c, config_sha256=config_digest(c),
                      discretization=dict(tetrahedra=round(2000/c['mesh_edge_mm'])))
        result['s_parameters']['S11'][1] = [(c['line_width_mm']-2)**2/10, 0]
        if modify:
            modify(c, result)
        return result
    with patch('quick_emerge_plugin.backend.solve', solve):
        return solve_optimization(config, {}, lambda *args, **kwargs: None)


class ReverseTests(unittest.TestCase):
    def test_defaults_and_bounds(self):
        self.assertEqual(config_digest({}), '591bbd556cc398004eddaaa91c7eb3834bd5b7ff81d60addb668d7a362d4c1fe')
        for args in (dict(mesh_trials=6), dict(mesh_edge_factor=1), dict(target_hz=1.57e9),
                     dict(target_hz=2e9), dict(mesh_delta_s=0)):
            with self.assertRaises(ValueError):
                study(**args)

    def test_complex_drift_uses_original_and_all_ports(self):
        def drift(c, r):
            r['s_parameters']['S21'][2] = [.79, -.09 + .015 * round((c['mesh_edge_mm']-2)/.8)]
        result = simulate(study(), drift)
        opt = result['optimization']
        self.assertEqual(len(opt['samples']), 5)
        self.assertAlmostEqual(opt['best_config']['mesh_edge_mm'], 2.7)
        self.assertEqual(opt['best_dimension_mm'], 2)
        self.assertTrue(opt['target_met'])
        self.assertAlmostEqual(opt['samples'][-1]['max_delta_s'], .03)
        self.assertIn('Reverse refinement', build_html_report(result, include_figures=False))
        selected = opt['samples'][opt['selected_index']]
        delta = selected['max_delta_s']
        selected['max_delta_s'] = .8
        with self.assertRaises(ValueError):
            validate_report_result(result)
        selected['max_delta_s'] = delta
        opt['best_config']['line_width_mm'] = 3
        with self.assertRaises(ValueError):
            validate_report_result(result)

    def test_target_miss_and_regression(self):
        def miss(c, r):
            r['s_parameters']['S11'][1] = [.2, 0]
        opt = simulate(study('target_match'), miss)['optimization']
        self.assertFalse(opt['target_met'])
        self.assertEqual(len(opt['samples']), 3)
        def slip(c, r):
            r['s_parameters']['S11'][1] = [.17 if c['mesh_edge_mm'] == 2 else .18, 0]
        opt = simulate(study(), slip)['optimization']
        self.assertTrue(opt['target_met'])
        self.assertEqual(opt['saved_tetrahedra'], 0)

    def test_no_saving_or_incomplete_matrix(self):
        def same(c, r):
            r['discretization']['tetrahedra'] = 500
        self.assertEqual(simulate(study('coarsen_mesh'), same)['optimization']['selected_index'], 0)
        for modify in (lambda c, r: r['s_parameters'].pop('S22'),
                       lambda c, r: r['frequencies_hz'].pop(),
                       lambda c, r: r['s_parameters']['S11'].__setitem__(1, [float('nan'), 0])):
            with self.assertRaises(ValueError):
                simulate(study(), modify)

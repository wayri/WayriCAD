"""Contract checks for source-bound Quick SI routing feedback."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from signal_integrity_advisor_plugin import cli, routing_feedback
from signal_integrity_advisor_plugin.routing_feedback import build


class RoutingFeedbackTests(unittest.TestCase):
    def report(self):
        return dict(status='SCREENED', terminal_count=2, circuit_topology=dict(complete=True),
                    inputs=dict(rise_ns=.1), delay_ns=.3,
                    delay_source='Complete modeled routed sections and board stackup',
                    path=dict(status='ok', net_name='DATA', segments=[
                        dict(kind='track', status='ok', impedance_ohm=60., layer='F.Cu',
                             item_uuid='track-a', start_mm=[0., 0.], end_mm=[1., 0.])
                    ]))

    def test_explicit_budget_reports_native_target_and_values(self):
        result = build(self.report(), source=dict(mode='saved_pcb'), target_ohm=50.)
        self.assertEqual(result['budgets']['status'], 'outside')
        self.assertEqual(result['engineering_verdict'], 'not_evaluated')
        self.assertEqual(result['findings'][0]['item_uuid'], 'track-a')
        self.assertEqual(result['findings'][0]['end_mm'], [1., 0.])
        self.assertEqual(result['findings'][0]['measured_ohm'], 60.)
        self.assertEqual(result['findings'][0]['suggested_width_direction'], 'widen')
        self.assertAlmostEqual(result['budgets']['worst_modeled_impedance_margin_ohm'], -5.)

    def test_assumed_delay_and_partial_geometry_cannot_clear_budget(self):
        report = self.report()
        report['delay_source'] = 'User-assumed effective permittivity'
        result = build(report, source={}, max_delay_ns=.2)
        self.assertEqual(result['budgets']['status'], 'undetermined')
        self.assertEqual(result['findings'], [])
        report['circuit_topology']['complete'] = False
        result = build(report, source={}, target_ohm=60.)
        self.assertEqual(result['coverage_status'], 'incomplete')
        self.assertEqual(result['budgets']['status'], 'undetermined')

    def test_return_transition_remains_visible_with_zero_aggregate_unknowns(self):
        report = self.report()
        report['return_path'] = dict(unknown_count=0, unresolved_transition_count=1,
                                     transitions=[dict(status='UNKNOWN', signal_via_id='via-a',
                                                       position_mm=[1., 0.], signal_layers=['F.Cu', 'B.Cu'])])
        result = build(report, source={}, target_ohm=60.)
        self.assertEqual(result['budgets']['status'], 'undetermined')
        self.assertEqual(result['findings'][0]['item_uuid'], 'via-a')
        self.assertEqual(result['findings'][0]['code'], 'RETURN_TRANSITION_UNRESOLVED')

    def test_persistent_protocol_reuses_one_session_and_recovers_from_bad_request(self):
        args = cli.parser().parse_args([
            'route-feedback', 'example.kicad_pcb', '--net', 'DATA', '--start', 'J1.1',
            '--end', 'U1.1', '--live', '--session', '--source-uuid', 'source',
            '--receiver-uuid', 'receiver',
        ])
        incoming = io.StringIO('\n'.join(('{"id":"first"}', 'invalid',
                                           '{"id":2,"expect_stamp":"stamp"}')))
        outgoing = io.StringIO()
        with (patch('sys.stdin', incoming), contextlib.redirect_stdout(outgoing),
              patch.object(routing_feedback, 'command', return_value={'analysis_status': 'SCREENED'}) as run):
            self.assertEqual(cli._feedback_session(args), 0)
        first, invalid, second = map(json.loads, outgoing.getvalue().splitlines())
        self.assertEqual((first['id'], second['id']), ('first', 2))
        self.assertIn('error', invalid)
        self.assertEqual(run.call_count, 2)
        self.assertIs(run.call_args_list[0].kwargs['session'], run.call_args_list[1].kwargs['session'])
        self.assertEqual(run.call_args_list[1].args[0].expect_stamp, 'stamp')

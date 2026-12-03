"""Native saved-board proof for explicit Quick SI series traversal."""
import hashlib
from pathlib import Path
import tempfile
import unittest

try:
    import pcbnew as pcb
except ImportError:
    pcb = None

from signal_integrity_advisor_plugin import channel_study


@unittest.skipIf(pcb is None, 'Native KiCad required')
class ChannelStudyTests(unittest.TestCase):
    def setUp(self):
        from signal_integrity_advisor_plugin.tests.test_board_eye_native import NativeBoardEyeTests

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'channel.kicad_pcb'
        self.fixture = NativeBoardEyeTests()
        self.fixture.source = self.path

    def series_board(self, *, stub=False, gap=False):
        board = self.fixture.make_board(stub=stub)
        point = self.fixture.point
        signal = board.FindNet('DATA')
        receiver = pcb.NETINFO_ITEM(board, 'OUTPUT', 3)
        board.Add(receiver)
        board.FindFootprintByReference('U2').Pads()[0].SetNet(receiver)
        for track in board.GetTracks():
            x = track.GetStart().x
            if x == pcb.FromMM(25) and track.GetEnd().x == pcb.FromMM(45):
                track.SetEnd(point(32, 10))
            elif x == pcb.FromMM(45):
                track.SetStart(point(34 if not gap else 37, 10))
                track.SetNet(receiver)
        footprint = pcb.FOOTPRINT(board)
        footprint.SetReference('X1')
        footprint.SetPosition(point(33, 10))
        board.Add(footprint)
        for number, net, x in [('1', signal, 32), ('2', receiver, 34)]:
            pad = pcb.PAD(footprint)
            pad.SetNumber(number)
            pad.SetAttribute(pcb.PAD_ATTRIB_SMD)
            pad.SetShape(pcb.PAD_SHAPE_CIRCLE)
            pad.SetSize(point(.6, .6))
            layers = pcb.LSET()
            layers.AddLayer(pcb.F_Cu)
            pad.SetLayerSet(layers)
            pad.SetPosition(point(x, 10))
            pad.SetNet(net)
            footprint.Add(pad)
        pcb.SaveBoard(str(self.path), board)

    def test_reviewed_cross_net_r_c_l_and_reload(self):
        self.series_board()
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        model = dict(input_pad='X1.1', output_pad='X1.2', kind='R', value_si=25.)
        extraction = channel_study.extract(self.path, 'U1.1', 'U2.1', [model])
        self.assertFalse(extraction['blockers'], extraction['blockers'])
        self.assertEqual([stage['kind'] for stage in extraction['stages']],
                         ['line', 'line', 'component', 'line'])
        self.assertEqual([stage.get('net') for stage in extraction['stages']],
                         ['DATA', 'DATA', None, 'OUTPUT'])
        resistance = sum(row.get('resistance_ohm', 0) for row in extraction['stages'])
        for kind, value in [('R', 25.), ('C', 2e-11), ('L', 3e-9)]:
            with self.subTest(kind=kind):
                part = dict(model, kind=kind, value_si=value)
                result = channel_study.solve(extraction, [part], [0., 1e7, 2e7],
                                             loss_tangent=.015, source_ohm=50., load_ohm=50.)
                self.assertEqual(result['status'], 'modeled', result['blockers'])
                network = result['network']
                expected = 0. if kind == 'C' else 50 / (100 + resistance + (value if kind == 'R' else 0.))
                self.assertAlmostEqual(network['samples'][0]['loaded_transfer'][0], expected, places=13)
                self.assertGreater(abs(complex(*network['samples'][1]['s21'])), 0)
                output = self.path.with_suffix('.json')
                channel_study.save(output, result)
                self.assertEqual(channel_study.load(output, self.path), result)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)
        self.path.with_suffix('.kicad_dru').write_text('(version 1)\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'changed'):
            channel_study.load(output, self.path)

    def test_live_binding_rejects_a_different_net_with_unchanged_uuid(self):
        self.series_board()
        board = pcb.LoadBoard(str(self.path))
        part = dict(input_pad='X1.1', output_pad='X1.2', kind='R', value_si=25.)
        channel = dict(source='U1.1', receiver='U2.1', components=[part])
        index, _, _ = channel_study._pad_index(board)
        labels = ('U1.1', 'X1.1', 'X1.2', 'U2.1')
        reviewed = {label: index[label][0]['item_id'] for label in labels}
        nets = {label: index[label][0]['net'] for label in labels}
        channel_study.require_pad_bindings(board, reviewed, nets, channel)
        pad = board.FindFootprintByReference('U1').Pads()[0]
        pad.SetNet(board.FindNet('OUTPUT'))
        with self.assertRaisesRegex(ValueError, 'changed identity or net'):
            channel_study.require_pad_bindings(board, reviewed, nets, channel)

    def test_branched_disconnected_and_via_routes_stay_blocked(self):
        part = dict(input_pad='X1.1', output_pad='X1.2', kind='R', value_si=10.)
        for options, token in [({'stub': True}, 'ROUTE_AMBIGUOUS'), ({'gap': True}, 'ROUTE_DISCONNECTED')]:
            with self.subTest(options=options):
                self.series_board(**options)
                result = channel_study.extract(self.path, 'U1.1', 'U2.1', [part])
                self.assertIn(token, '\n'.join(result['blockers']))
                self.assertIsNone(channel_study.solve(result, [part], [0.], loss_tangent=0.)['network'])
        self.fixture.make_board(vias=True)
        result = channel_study.extract(self.path, 'U1.1', 'U2.1', [])
        self.assertIn('VIA_DISCONTINUITY_UNMODELED', '\n'.join(result['blockers']))

    def test_unreviewed_loss_and_stale_mapping_are_explicit(self):
        self.fixture.make_board()
        direct = channel_study.extract(self.path, 'U2.1', 'U1.1', [])
        self.assertEqual(direct['stages'][0]['start_mm'], [65., 10.])
        self.assertEqual(direct['stages'][-1]['end_mm'], [5., 10.])
        report = channel_study.solve(direct, [], [0., 1e7])
        self.assertEqual(report['numerical_status'], 'not_run')
        self.assertIn('dielectric loss tangent', report['blockers'][0])
        with self.assertRaisesRegex(ValueError, 'mapping changed'):
            channel_study.solve(direct, [dict(input_pad='U1.1', output_pad='U2.1')], [1e7])

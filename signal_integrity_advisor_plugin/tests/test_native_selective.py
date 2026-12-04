"""Equivalence and lifetime tests for the exact native selective board."""
from pathlib import Path
import tempfile
import unittest

try:
    import pcbnew as pcb
except ImportError:
    pcb = None

from signal_integrity_advisor_plugin import native_live
from signal_integrity_advisor_plugin.live_screen import endpoint_ids
from signal_integrity_advisor_plugin.quick_si import analyze


@unittest.skipIf(pcb is None, 'Native KiCad required')
class NativeSelectiveTests(unittest.TestCase):
    def setUp(self):
        from signal_integrity_advisor_plugin.tests.test_board_eye_native import NativeBoardEyeTests

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.fixture = NativeBoardEyeTests()
        self.fixture.source = Path(folder.name) / 'selective.kicad_pcb'
        self.request = dict(net='DATA', start='U1.1', end='U2.1', reference='Auto',
                            inputs=dict(return_nets=['GND'], frequency_mhz=800.))

    def compare(self, source, snapshot):
        reviewed = endpoint_ids(source, 'DATA', ('U1.1', 'U2.1'))
        actual, route, detached = native_live.screen(snapshot, self.request, reviewed)
        expected, original_path = analyze(source, 'DATA', 'U1.1', 'U2.1', **self.request['inputs'])
        self.assertEqual({key: actual[key] for key in expected}, expected)
        self.assertEqual([str(item.m_Uuid.AsString()) for item in route.board_items],
                         [str(item.m_Uuid.AsString()) for item in original_path.board_items])
        self.assertNotEqual(int(detached.this), int(source.this))
        return actual

    def test_copper_context_return_vias_and_exact_stackup_survive_capture(self):
        board = self.fixture.make_board(vias=True)
        point = self.fixture.point
        line = pcb.PCB_SHAPE(board)
        line.SetShape(pcb.SHAPE_T_SEGMENT)
        line.SetStart(point(6, 10.4))
        line.SetEnd(point(20, 10.4))
        line.SetWidth(pcb.FromMM(.16))
        line.SetLayer(pcb.F_Cu)
        board.Add(line)
        original = self.fixture.source.read_bytes()
        snapshot = native_live.capture(board, ('DATA', 'GND'))
        report = self.compare(board, snapshot)
        self.assertEqual(self.fixture.source.read_bytes(), original)
        self.assertGreater(report['path']['via_count'], 0)
        self.assertIn('LATERAL_COPPER_UNMODELED', {row['code'] for row in report['blockers']})

    def test_detached_track_keeps_original_revision_after_an_edit(self):
        board = self.fixture.make_board()
        snapshot = native_live.capture(board, ('DATA', 'GND'))
        original = self.compare(board, snapshot)
        track = next(item for item in board.GetTracks() if item.GetNetname() == 'DATA')
        track.SetWidth(track.GetWidth() * 2)
        revised = self.compare(board, native_live.capture(board, ('DATA', 'GND')))
        self.assertNotEqual(original['route_summary']['resistance_dc_ohm'],
                            revised['route_summary']['resistance_dc_ohm'])
        still_original, _, _ = native_live.screen(
            snapshot, self.request, endpoint_ids(board, 'DATA', ('U1.1', 'U2.1')))
        self.assertEqual(still_original, original)

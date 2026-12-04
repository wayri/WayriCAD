"""Live electrical reuse is checked against a fresh native PCB load."""
from pathlib import Path
import tempfile
import unittest

from signal_integrity_advisor_plugin.live_electrical_cache import ElectricalCache, partition

try:
    import pcbnew as pcb
except ImportError:
    pcb = None


class SnapshotPartitionTests(unittest.TestCase):
    def test_changes_outside_routing_invalidate_context(self):
        header = b'(kicad_pcb\n\t(version 20260206)\n'
        track = b'\t(segment\n\t\t(net "DATA")\n\t\t(uuid "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")\n\t)\n'
        zone = b'\t(zone\n\t\t(net "GND")\n\t)\n'
        before = header + track + zone + b')\n'
        route = partition(before, ('DATA',))
        self.assertIsNotNone(route)
        self.assertEqual(route[2][0][2], track)
        wider = before.replace(b'\t\t(net "DATA")', b'\t\t(width 0.2)\n\t\t(net "DATA")')
        self.assertEqual(partition(wider, ('DATA',))[0], route[0])
        self.assertIsNotNone(route[3])
        self.assertEqual(partition(wider, ('DATA',), route[3]), partition(wider, ('DATA',)))
        # A context object appearing inside the previous routing window
        # must not be mistaken for a changed trace.
        drawing = b'\t(gr_line\n\t\t(layer "F.Cu")\n\t)\n'
        inserted = header + drawing + track + zone + b')\n'
        rescanned = partition(inserted, ('DATA',), route[3])
        self.assertEqual(rescanned, partition(inserted, ('DATA',)))
        self.assertNotEqual(rescanned[0], route[0])
        self.assertNotEqual(partition(before.replace(b'GND', b'AGND'), ('DATA',))[0], route[0])
        self.assertIsNone(partition(before.replace(b'"DATA"', b'1'), ('DATA',)))


@unittest.skipIf(pcb is None, 'Native KiCad required')
class NativeReuseTests(unittest.TestCase):
    def setUp(self):
        from signal_integrity_advisor_plugin.tests.test_board_eye_native import NativeBoardEyeTests

        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'context.kicad_pcb'
        builder = NativeBoardEyeTests()
        builder.source = self.path
        builder.make_board()
        # Serialize through the native formatter after embedding fixture stackup.
        pcb.SaveBoard(str(self.path), pcb.LoadBoard(str(self.path)))

    def test_width_and_moved_endpoint_match_fresh_native_analysis(self):
        from signal_integrity_advisor_plugin.quick_si import _analyze

        cache = ElectricalCache()
        base = self.path.read_bytes()
        self.assertIsNotNone(partition(base, ('DATA', 'GND')))
        snapshots = [
            (base, 'full_snapshot'),
            (base.replace(b'(width 0.2)', b'(width 0.27)', 1), 'reused_native_context'),
            (base.replace(b'(end 25 10)', b'(end 25 11)').replace(b'(start 25 10)', b'(start 25 11)'),
             'reused_native_context'),
            (base.replace(b'(end 25 10)', b'(end 24 10)', 1), 'reused_native_context'),
            (base.replace(b'(epsilon_r 4.2)', b'(epsilon_r 4.1)', 1), 'full_snapshot'),
        ]
        arguments = dict(return_nets=['GND'], rise_ns=.2, frequency_mhz=800.)
        for index, (data, expected) in enumerate(snapshots):
            with self.subTest(index=index):
                case = self.path.with_name(f'revision-{index}.kicad_pcb')
                case.write_bytes(data)
                new_board, engine, reused = cache.prepare(case, ('DATA', 'GND'), 'test-fixture')
                self.assertEqual(reused, expected)
                self.assertEqual(case.read_bytes(), data)
                report, path = _analyze(new_board, 'DATA', 'U1.1', 'U2.1', _engine=engine, **arguments)
                fresh, fresh_path = _analyze(pcb.LoadBoard(str(case)), 'DATA', 'U1.1', 'U2.1', **arguments)
                self.assertEqual(report, fresh)
                self.assertEqual([str(i.m_Uuid.AsString()) for i in path.board_items],
                                 [str(i.m_Uuid.AsString()) for i in fresh_path.board_items])

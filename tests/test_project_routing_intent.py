"""Native tuning-profile reference and constraint checks shared by both analyzers."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from trace_impedance_plugin.tests import test_via_geometry as fixture
from wayricad_runtime.project_routing_intent import ProjectRoutingIntent


def project(reference):
    return {
        'board': {'design_settings': {'rules': {'min_track_width': .18}}},
        'net_settings': {
            'meta':{'version':4},
            'classes': [{'name':'Default'}, {'name':'Fast', 'priority':1, 'tuning_profile':'High speed'}],
            'netclass_patterns': [{'pattern':'SIG*', 'netclass':'Fast'}],
        },
        'tuning_profiles': {'tuning_profiles_impedance_geometric': [{
            'profile_name':'High speed', 'type':0, 'target_impedance': 50,
            'frequency':1e9, 'enable_time_domain_tuning':True,
            'layer_entries':[{'signal_layer':'F.Cu','top_reference_layer':'UNDEFINED',
                              'bottom_reference_layer':reference,'width':250000,'delay':6000000}],
        }]},
    }


class WidthConstraintTests(unittest.TestCase):
    def test_last_supported_rule_wins_and_unresolved_override_stays_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            board = Path(folder)/'board.kicad_pcb'
            board.with_suffix('.kicad_pro').write_text(json.dumps(project('In1.Cu')))
            rules = board.with_suffix('.kicad_dru')
            text = """(version 1)
(rule "class width" (condition "A.hasNetclass('Fast')") (layer "F.Cu")
 (constraint track_width (min 0.22mm) (max 11mil)))
(rule "local preferred width" (condition "A.NetName == 'SIG'") (layer "F.Cu")
 (constraint track_width (min 0.23mm) (opt 0.25mm)))
"""
            rules.write_text(text)
            source = ProjectRoutingIntent(SimpleNamespace(GetFileName=lambda: str(board)))
            intent = source.for_net('SIG')
            self.assertEqual(intent['profile_name'], 'High speed')
            f_cu = source.width_constraint(intent,'SIG','F.Cu')
            self.assertEqual(f_cu, dict(status='resolved', rule='local preferred width', min_mm=.23, opt_mm=.25))
            self.assertEqual(source.width_constraint(intent,'SIG','B.Cu'), {})
            rules.write_text(text + '(rule "complex" (condition "A.intersectsArea(\'RF\')") (constraint track_width (min 0.19mm)))')
            self.assertEqual(source.width_constraint(intent,'SIG','F.Cu')['status'],'requires_native_drc')


@unittest.skipIf(fixture.pcbnew is None, 'Installed KiCad Python required')
class NativeProfileTests(unittest.TestCase):
    def test_shared_measurement_verifies_profile_fill_and_honors_manual_override(self):
        from signal_integrity_advisor_plugin.quick_si import screen
        from signal_integrity_advisor_plugin.measurement import TraceMeasurementEngine as SIEngine

        pcb = fixture.pcbnew
        native = fixture.NativeGeometryTests()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'board.kicad_pcb'
            board, net = native.board()
            ground = pcb.NETINFO_ITEM(board,'GND')
            board.Add(ground)
            native.pad(board,net,'J1',2,5,pcb.F_Cu)
            native.pad(board,net,'J2',8,5,pcb.F_Cu)
            native.track(board,net,(2000000,5000000),(8000000,5000000),pcb.F_Cu)
            native.zone(board,ground,[(0,0,12,12)],pcb.In1_Cu)
            board.SetFileName(str(path))
            pcb.SaveBoard(str(path),board)
            native_bytes = path.read_bytes()
            saved = path.with_suffix('.kicad_pro')
            data=project('In1.Cu')
            data['net_settings']['netclass_patterns']=[{'pattern':'SI[G]', 'netclass':'Fast'}]
            saved.write_text(json.dumps(data))
            loaded=pcb.LoadBoard(str(path))
            native_intent=ProjectRoutingIntent(loaded).for_net('SIG')
            self.assertEqual(native_intent['assignment_source'],'KiCad effective netclass')
            self.assertEqual(native_intent['profile_netclass'],'Fast')
            saved.write_text(json.dumps(project('In1.Cu')))
            for engine_type in (type(native.engine(board)), SIEngine):
                engine = engine_type(board)
                engine._stackup_cache = native.engine(board)._stackup_cache
                result = engine.measure('SIG','J1.1','J2.1')
                row = result.segments[0]
                self.assertEqual(row['reference_layer'],'In1.Cu')
                self.assertEqual(row['reference_selection_source'],'kicad_tuning_profile')
                self.assertEqual(row['routing_intent']['preferred_width_mm'],.25)
                self.assertAlmostEqual(row['routing_intent']['configured_tuning_delay_ns'],.036)
                self.assertIsNotNone(row['impedance_ohm'])
                self.assertEqual(result.routing_intent['target_impedance_ohm'],50.)
            saved.write_text(json.dumps(project('B.Cu')))
            result = engine.measure('SIG','J1.1','J2.1')
            self.assertIn('PROFILE_REFERENCE_MISSING', [row['code'] for row in result.blockers])
            self.assertIsNone(screen(result)['z0_ohm'])
            self.assertEqual(engine.measure('SIG','J1.1','J2.1',reference_layer='In1.Cu').segments[0]['reference_layer'],'In1.Cu')
            self.assertEqual(path.read_bytes(),native_bytes)

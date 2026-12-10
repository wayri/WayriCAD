"""Independent line examples and supported native two-barrel extraction."""
import math
import unittest

from trace_impedance_plugin.measurement import StackupLayer
from trace_impedance_plugin.path_signal_models import microstrip_odd_mode, review_path, stripline_odd_mode, two_barrel_model
from trace_impedance_plugin.tests import test_via_geometry as native


class ModelTests(unittest.TestCase):
    def test_steer_alumina_example(self):
        z_odd, er_odd = microstrip_odd_mode(.5, .25, .5, 10)
        self.assertAlmostEqual(z_odd, 37., delta=.6)
        self.assertAlmostEqual(er_odd, 5.82, delta=.16)
        self.assertLess(microstrip_odd_mode(.5, .125, .5, 10)[0], z_odd)

    def test_microstrip_foil_correction_moves_odd_impedance_and_has_limits(self):
        thin = microstrip_odd_mode(.4, .2, .25, 4.2)[0]
        finite, effective_er = microstrip_odd_mode(.4, .2, .25, 4.2, .035)
        self.assertLess(finite, thin)
        self.assertGreater(finite, thin * .95)
        self.assertTrue(1 < effective_er < 4.2)
        with self.assertRaisesRegex(ValueError, "foil"):
            microstrip_odd_mode(.4, .08, .25, 4.2, .035)

    def test_cohn_zero_thickness_and_finite_wide_and_narrow_gap(self):
        # Independently evaluated with scipy.special.ellipk and Cohn's
        # normalized fringe-capacitance relations.
        cases = ((.2, .5, 0., 73.750902447776),
                 (.2, .512, .012, 71.755713553770),
                 (.08, .52, .035, 54.583606201207))
        for gap, spacing, copper, expected in cases:
            with self.subTest(gap=gap, copper=copper):
                self.assertAlmostEqual(2 * stripline_odd_mode(.35, gap, spacing, copper, 4.2), expected, places=8)

    def test_two_barrel_tem_external_terms(self):
        # acosh(1.25) = ln(2), yielding a simple independent analytic reference.
        model = two_barrel_model(1.5, .375, .3, 4.0, 100)
        self.assertAlmostEqual(model["external_loop_inductance_nh"], .6 * math.log(2), places=7)
        self.assertAlmostEqual(model["interbarrel_capacitance_pf"], .24078, places=4)
        self.assertAlmostEqual(model["barrel_characteristic_impedance_ohm"], 41.56, places=2)
        for args in ((1., .375, .3, 4., 100), (1.5, .375, .3, 4., 20000)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                two_barrel_model(*args)


@unittest.skipIf(native.pcbnew is None, "Native KiCad Python required")
class NativeModelTests(unittest.TestCase):
    def test_pair_uses_actual_gap_and_rejects_third_copper(self):
        pcb = native.pcbnew
        fixture = native.NativeGeometryTests()
        board, primary = fixture.board()
        primary.SetNetname("DATA_P")
        mate = pcb.NETINFO_ITEM(board, "DATA_N")
        ground = pcb.NETINFO_ITEM(board, "GND")
        for net in (mate, ground):
            board.Add(net)
        for net, tag, y in ((primary, "P", 5.), (mate, "N", 5.6)):
            for label, x in ((tag+"1", 2.), (tag+"2", 8.)):
                pad = fixture.pad(board, net, label, x, y, pcb.F_Cu)
                pad.SetSize(pcb.VECTOR2I(200000, 200000))
            split = 4300000 if tag == "P" else 5700000
            for a, b in ((2000000, split), (split, 8000000)):
                fixture.track(board, net, (a, round(y*1e6)), (b, round(y*1e6)), pcb.F_Cu)
            for item in board.GetTracks():
                if item.GetNetname() == net.GetNetname():
                    item.SetWidth(400000)
        fixture.zone(board, ground, [(0, 0, 12, 12)], pcb.In1_Cu)
        engine = fixture.engine(board)
        engine._stackup_cache[0] = StackupLayer('F.Cu', 'copper', .035)
        engine._stackup_cache[1] = StackupLayer('D1', 'core', .25, .25, 4.2)
        for third in (False, True):
            if third:
                fixture.track(board, ground, (3000000, 4500000), (7000000, 4500000), pcb.F_Cu)
            result = engine.measure('DATA_P', 'P1.1', 'P2.1')
            mate_path = review_path(engine, result, 100)
            self.assertEqual(mate_path.net_name, 'DATA_N')
            evidence = result.as_report()["differential_pair"]
            self.assertEqual(len(evidence["sections"]), 1)
            section = evidence["sections"][0]
            if third:
                self.assertIsNone(section["differential_impedance_ohm"])
                self.assertIn("Nearby copper", section["reason"])
            else:
                self.assertEqual(evidence["status"], "partial", evidence)
                self.assertEqual(len(section["item_uuids"]), 4)
                self.assertAlmostEqual(section["gap_mm"], .2)
                self.assertAlmostEqual(evidence["modeled_length_mm"], 5.5)
                self.assertGreater(section["differential_impedance_ohm"], 60)
                self.assertLess(section["differential_impedance_ohm"], 110)

    def test_centered_stripline_uses_two_verified_adjacent_planes(self):
        pcb = native.pcbnew
        fixture = native.NativeGeometryTests()
        board, primary = fixture.board()
        primary.SetNetname("DATA_P")
        mate = pcb.NETINFO_ITEM(board, "DATA_N")
        ground = pcb.NETINFO_ITEM(board, "GND")
        for net in (mate, ground):
            board.Add(net)
        for net, tag, y in ((primary, "P", 5.), (mate, "N", 5.55)):
            for label, x in ((tag+"1", 2.), (tag+"2", 8.)):
                pad = fixture.pad(board, net, label, x, y, pcb.In1_Cu)
                pad.SetSize(pcb.VECTOR2I(200000, 200000))
            fixture.track(board, net, (2000000, round(y*1e6)), (8000000, round(y*1e6)), pcb.In1_Cu)
            next(item for item in board.GetTracks() if item.GetNetname() == net.GetNetname()).SetWidth(350000)
        for layer in (pcb.F_Cu, pcb.In2_Cu):
            fixture.zone(board, ground, [(0, 0, 12, 12)], layer)
        engine = fixture.engine(board)
        stack = engine._stackup_cache
        stack[2] = StackupLayer('In1.Cu', 'copper', .012)
        stack[1] = StackupLayer('D1', 'core', .25, .25, 4.2)
        stack[3] = StackupLayer('D2', 'core', .25, .25, 4.2)
        result = engine.measure('DATA_P', 'P1.1', 'P2.1')
        review_path(engine, result, 100)
        section, = result.differential_pair["sections"]
        self.assertEqual(section["status"], "estimated", section)
        self.assertEqual(section["reference_layers"], ["F.Cu", "In2.Cu"])
        self.assertAlmostEqual(section["differential_impedance_ohm"], 71.755713553770, places=8)

    def test_via_uses_actual_return_plane_contact_and_keeps_antipad_unresolved(self):
        pcb = native.pcbnew
        fixture = native.NativeGeometryTests()
        board, primary = fixture.board()
        ground = pcb.NETINFO_ITEM(board, 'GND')
        board.Add(ground)
        fixture.pad(board, primary, 'J1', 2, 5, pcb.F_Cu)
        fixture.pad(board, primary, 'J2', 8, 5, pcb.B_Cu)
        fixture.track(board, primary, (2000000, 5000000), (5000000, 5000000), pcb.F_Cu)
        fixture.track(board, primary, (5000000, 5000000), (8000000, 5000000), pcb.B_Cu)
        def add_via(net, y):
            via = pcb.PCB_VIA(board)
            via.SetNet(net)
            via.SetViaType(pcb.VIATYPE_THROUGH)
            via.SetLayerPair(pcb.F_Cu, pcb.B_Cu)
            via.SetPosition(pcb.VECTOR2I(5000000, round(y*1e6)))
            via.SetWidth(180000)
            via.SetDrill(100000)
            board.Add(via)
            return via
        add_via(primary, 5.)
        for layer in (pcb.In1_Cu, pcb.In2_Cu):
            # No saved copper at the via hole. The left/right arms still
            # have solid coverage around each modeled start/end lead.
            fixture.zone(board, ground, [(0, 0, 4.87, 12), (5.13, 0, 12, 12),
                                         (4.87, 5.13, 5.13, 12)], layer)
            zone = list(board.Zones())[-1]
            polygons = zone.GetFilledPolysList(layer)
            polygons.Simplify()
            zone.SetFilledPolysList(layer, polygons)
        engine = fixture.engine(board)
        for with_return in (False, True):
            if with_return:
                return_via = add_via(ground, 5.24)
            result = engine.measure('SIG', 'J1.1', 'J2.1')
            review_path(engine, result, 100, mate_net='')
            self.assertEqual(result.status, 'partial')
            row, = result.via_transition_models
            self.assertIsNone(row["antipad_capacitance_pf"])
            if with_return:
                self.assertEqual(row["status"], "estimate", row)
                self.assertEqual(row["reference_layers"], ["In1.Cu", "In2.Cu"])
                self.assertEqual(row["return_via_uuid"], str(return_via.m_Uuid.AsString()))
                self.assertAlmostEqual(row["spacing_mm"], .24)
                self.assertGreater(row["external_loop_inductance_nh"], 0)
            else:
                self.assertEqual(row["status"], "unavailable")
                self.assertIn("unique", row["reason"])

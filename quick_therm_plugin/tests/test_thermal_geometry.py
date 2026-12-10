"""Native saved-board thermal geometry: copper, barrels and mounting holes."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import pcbnew as p
except ImportError:
    p = None

from quick_therm_plugin.thermal_geometry import collect_thermal_geometry
from quick_therm_plugin.thermal_multilayer import solve_multilayer_thermal
from quick_therm_plugin.thermal_multilayer import _polygon_contains


FIXTURE = (Path(__file__).resolve().parents[2] / "mechanical_check_plugin" /
           "tests" / "fixtures" / "validation-fixture.kicad_pcb")
STACKUP = '''(stackup
  (layer "F.Cu" (type "copper") (thickness 0.035))
  (layer "dielectric 1" (type "core") (thickness 1.53) (material "FR4"))
  (layer "B.Cu" (type "copper") (thickness 0.035)))'''


@unittest.skipIf(p is None, "Requires native KiCad pcbnew polygon geometry")
class ThermalGeometryTests(unittest.TestCase):
    def test_low_pressure_cli_solve_preserves_saved_board(self):
        import contextlib
        from io import StringIO
        from quick_therm_plugin.cli import main

        config = self.path.parent / "low-pressure.json"
        config.write_text(json.dumps({
            "environment": "low_pressure",
            "input_mode": "manual",
            "references": ["C1"],
            "manual_values": {"C1": {"power_w": 0.2}},
            "thermal_model_kind": "multilayer",
            "thermal_network_settings": {
                "ambient_pressure_pa": 1500, "board_h_w_m2k": 2,
                "dielectric_k_w_mk": 0.3, "copper_k_w_mk": 385,
                "via_plating_mm": 0.025, "grid_cells_long_axis": 24,
                "rejection_paths": {"radiation": False, "fixtures": False},
            },
        }), encoding="utf-8")
        before = self.path.read_bytes()
        with contextlib.redirect_stdout(StringIO()) as output:
            self.assertEqual(main([str(self.path), "--config", str(config)]), 0, output.getvalue())
        bundle = json.loads(output.getvalue())
        network = bundle["thermal_network"]
        self.assertEqual(network["environment"], "low_pressure")
        self.assertEqual(network["settings"]["ambient_pressure_pa"], 1500)
        self.assertAlmostEqual(network["heat_balance"]["convection_w"], 0.2, places=6)
        self.assertEqual(network["heat_balance"]["radiation_w"], 0)
        self.assertEqual(network["heat_balance"]["mount_flux_w"], 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_physical_contacts_bind_each_saved_pad_face_and_solve(self):
        from quick_therm_plugin.service import execute
        fp=next(item for item in self.board.GetFootprints() if item.GetReference()=='C1')
        layer=p.B_Cu if fp.IsFlipped() else p.F_Cu
        pads=list(fp.Pads())
        paths=[{'id':'C1-'+str(pad.GetNumber()),'reference':'C1','pad_number':str(pad.GetNumber()),
                'layer_id':layer,'pad_uuid':pad.m_Uuid.AsString(),
                'segments':[{'shape':'cylinder','length_mm':.15,'diameter_mm':.2,
                    'k_w_mk':50,'rho_ohm_m':1.3e-7,'material':'explicit illustrative test solder'}]}
               for pad in pads if pad.IsOnLayer(layer)]
        self.assertEqual(len(paths),2)
        before=self.path.read_bytes()
        geometry=collect_thermal_geometry(self.board,self.path,package_contacts=paths)
        contacts=[row for row in geometry['source_contacts'] if row['reference']=='C1']
        self.assertEqual({row['pad_uuid'] for row in contacts},{row['pad_uuid'] for row in paths})
        self.assertEqual({row['layer_id'] for row in contacts},{layer})
        inventory=execute({'action':'inspect','board_path':str(self.path)})
        self.assertIn({'name':'F.Cu','id':p.F_Cu},inventory['layers'])
        self.assertIn({'name':'B.Cu','id':p.B_Cu},inventory['layers'])
        request={'action':'quick_therm','board_path':str(self.path),'environment':'air','ambient_c':20,
            'references':['C1'],'input_mode':'manual','manual_values':{'C1':{'power_w':.2}},
            'thermal_model_kind':'multilayer','thermal_network_settings':{
                'dielectric_k_w_mk':.3,'copper_k_w_mk':385,'via_plating_mm':.025,
                'grid_cells_long_axis':24,'board_emissivity':.9,'package_conduction':paths,
                'component_storage':{'C1':{'temperature_kind':'body','resistance_k_per_w':0,'capacity_j_k':.2}}},
            'transient_settings':{'duration_s':.5,'timestep_s':.05,'initial_c':20,
                'copper_volumetric_capacity_j_m3k':3.45e6,'dielectric_volumetric_capacity_j_m3k':1.8e6}}
        bundle=execute(request);network=bundle['thermal_network']
        self.assertEqual(len(network['package_conduction']),2)
        self.assertAlmostEqual(network['heat_balance']['input_w'],.2,12)
        self.assertLess(abs(network['heat_balance']['residual_w']),1e-4)
        self.assertLess(network['transient']['max_energy_residual_w'],1e-7)
        self.assertGreater(network['components'][0]['body_c'],20)
        self.assertIsNone(network['components'][0]['junction_c'])
        self.assertEqual(self.path.read_bytes(),before)
        for model in ('thin_sheet','calculix'):
            with self.subTest(model=model),self.assertRaisesRegex(ValueError,'multilayer'):
                execute({**request,'thermal_model_kind':model})

    def test_smd_contact_subtracts_separate_thermal_via_drill(self):
        footprint = next(fp for fp in self.board.GetFootprints()
                         if fp.GetReference() == "C1")
        pad = next(item for item in footprint.Pads() if item.IsOnLayer(p.F_Cu))
        self.assertEqual(pad.GetAttribute(), p.PAD_ATTRIB_SMD)
        via = p.PCB_VIA(self.board)
        via.SetPosition(pad.GetPosition())
        via.SetWidth(p.FromMM(.5))
        via.SetDrill(p.FromMM(.3))
        via.SetViaType(p.VIATYPE_THROUGH)
        via.SetLayerPair(p.F_Cu, p.B_Cu)
        self.board.Add(via)
        geometry = collect_thermal_geometry(
            self.board, self.path, contact_pads={"C1": str(pad.GetNumber())})
        contact = next(row for row in geometry["source_contacts"]
                       if row["reference"] == "C1" and row["layer_id"] == p.F_Cu)
        center = [p.ToMM(pad.GetPosition().x), p.ToMM(pad.GetPosition().y)]
        self.assertTrue(contact["polygons_mm"])
        self.assertFalse(any(_polygon_contains(center, polygon)
                             for polygon in contact["polygons_mm"]))

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        source = FIXTURE.read_text(encoding="utf-8")
        self.path = Path(self.folder.name) / "thermal-test.kicad_pcb"
        self.path.write_text(source.replace("(setup\n", "(setup\n" + STACKUP + "\n", 1), encoding="utf-8")
        self.board = p.LoadBoard(str(self.path))

    def test_saved_copper_stackup_mounting_holes_and_hash(self):
        geometry = collect_thermal_geometry(self.board, self.path)
        self.assertEqual(geometry["source_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(geometry["bbox_mm"], [0., 0., 60., 40.])
        self.assertEqual([layer["name"] for layer in geometry["layers"]], ["F.Cu", "B.Cu"])
        self.assertEqual([layer["thickness_mm"] for layer in geometry["layers"]], [.035, .035])
        holes = {hole["reference"]: hole for hole in geometry["mounting_holes"]}
        self.assertTrue(holes["H1"]["plated"])
        self.assertEqual(holes["H1"]["contact_evidence"], "flashed_plated_land")
        self.assertFalse(holes["H1"]["plane_connection_verified"])
        self.assertFalse(holes["H2"]["plated"])
        self.assertEqual(holes["H2"]["flashed_copper_layers"], [])
        self.assertTrue(any(barrel["kind"] == "plated_pad" for barrel in geometry["barrels"]))
        self.assertTrue(any(layer["polygons_mm"] for layer in geometry["layers"]))
        json.dumps(geometry, allow_nan=False)

    def test_explicit_stackup_required(self):
        self.path.write_bytes(FIXTURE.read_bytes())
        self.board = p.LoadBoard(str(self.path))
        with self.assertRaisesRegex(ValueError, "stackup"):
            collect_thermal_geometry(self.board, self.path)

    def test_saved_zone_and_outline_dirichlet_conditions(self):
        from quick_therm_plugin.service import execute
        from quick_therm_plugin.thermal_board_view import _outline

        contours, issue = _outline(self.board)
        self.assertIsNone(issue)
        points = contours[0]['outer_mm']
        x0 = min(point[0] for point in points)
        y0 = min(point[1] for point in points)
        x1 = max(point[0] for point in points)
        y1 = max(point[1] for point in points)
        polygon = p.SHAPE_POLY_SET()
        polygon.NewOutline()
        for x, y in ((x0+.5,y0+.5),(x1-.5,y0+.5),(x1-.5,y1-.5),(x0+.5,y1-.5)):
            polygon.Append(p.FromMM(x),p.FromMM(y))
        zone = p.ZONE(self.board)
        zone.SetLayer(p.F_Cu)
        zone.SetZoneName('Fixture copper')
        zone.Outline().Append(polygon)
        zone.SetFilledPolysList(p.F_Cu,polygon)
        zone.SetIsFilled(True)
        self.board.Add(zone)
        p.SaveBoard(str(self.path),self.board)
        original = self.path.read_text(encoding='utf-8')
        if '(stackup' not in original:
            self.path.write_text(original.replace('(setup', '(setup '+STACKUP, 1),encoding='utf-8')
        before = self.path.read_bytes()
        uid = zone.m_Uuid.AsString()
        request = {'action':'quick_therm','board_path':str(self.path),'environment':'vacuum',
                   'references':['C1'],'input_mode':'manual','manual_values':{'C1':{'power_w':.2}},
                   'thermal_model_kind':'multilayer','thermal_network_settings':{
                       'dielectric_k_w_mk':.3,'via_plating_mm':.025,'grid_cells_long_axis':24,
                       'board_emissivity':0,
                       'fixed_temperature_boundaries':[
                           {'kind':'edge','target':'outer','temperature_c':20.},
                           {'kind':'zone','zone_id':uid,'layer_id':p.F_Cu,'temperature_c':20.}]}}
        inventory = execute({'action':'inspect','board_path':str(self.path)})
        self.assertEqual(inventory['fixed_zone_candidates'][0]['id'],uid)
        network = execute(request)['thermal_network']
        self.assertEqual(network['status'],'converged')
        self.assertAlmostEqual(network['heat_balance']['prescribed_boundary_flux_w'],.2,places=7)
        self.assertEqual(network['heat_balance']['mount_flux_w'],0)
        self.assertEqual(network['layers'][0]['sampled_max_c'],20.)
        self.assertEqual(self.path.read_bytes(),before)

    def test_step_package_slab_and_selected_saved_pad(self):
        try:
            import gmsh
        except (ImportError,OSError):
            self.skipTest('Gmsh STEP runtime unavailable')
        from quick_therm_plugin.service import execute
        from quick_therm_plugin.step_packages import solve_step_package

        step = self.path.parent/'analytical-slab.step'
        gmsh.initialize(interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal',0)
            gmsh.model.add('slab')
            gmsh.model.occ.addBox(0,0,0,2,2,1)
            gmsh.model.occ.synchronize()
            gmsh.write(str(step))
        finally:
            gmsh.finalize()
        body = step.read_bytes()
        before = self.path.read_bytes()
        part = next(fp for fp in self.board.GetFootprints() if fp.GetReference()=='C1')
        pad = next(pad for pad in part.Pads() if pad.IsOnLayer(p.B_Cu if part.IsFlipped() else p.F_Cu))
        model = {'file':str(step),'sha256':hashlib.sha256(body).hexdigest(),
                 'conductivity_w_m_k':10.,'mesh_mm':.25,'contact_r_k_per_w':1.,
                 'contact_pad_number':str(pad.GetNumber()),'contact_face':'min_z'}
        coarse = solve_step_package(model)
        fine_model = dict(model,mesh_mm=.125)
        fine = solve_step_package(fine_model)
        analytical = (.001 / (2*10*4e-6))
        self.assertLess(abs(fine['peak_body_to_face_k_per_w']-analytical),.1)
        self.assertLess(abs(fine['peak_body_to_face_k_per_w']-analytical),
                        abs(coarse['peak_body_to_face_k_per_w']-analytical))
        self.assertAlmostEqual(fine['unit_heat_outflow_w'],1.,places=10)
        request = {'action':'quick_therm','board_path':str(self.path),'environment':'vacuum',
                   'references':['C1'],'input_mode':'manual','manual_values':{'C1':{'power_w':.2}},
                   'thermal_model_kind':'multilayer','thermal_network_settings':{
                       'dielectric_k_w_mk':.3,'via_plating_mm':.025,'grid_cells_long_axis':24,
                       'board_emissivity':0,'step_component_models':{'C1':fine_model},
                       'fixed_temperature_boundaries':[{'kind':'edge','target':'outer','temperature_c':20.}]}}
        bundle = execute(request)
        network = bundle['thermal_network']
        self.assertAlmostEqual(network['heat_balance']['prescribed_boundary_flux_w'],.2,places=7)
        part = network['components'][0]
        self.assertEqual(part['source_pad_number'],str(pad.GetNumber()))
        solid = part['step_package']
        self.assertEqual(solid['contact_pad_uuid'],pad.m_Uuid.AsString())
        self.assertAlmostEqual(solid['face_temperature_c']-part['board_site_c'],.2,places=8)
        self.assertAlmostEqual(solid['peak_body_temperature_c']-solid['face_temperature_c'],
                               .2*fine['peak_body_to_face_k_per_w'],places=8)
        self.assertIsNone(part['junction_c'])
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(step.read_bytes(),body)
        settings = request['thermal_network_settings']
        physical = dict(model, contact_mode='physical')
        del physical['contact_pad_number'], physical['contact_r_k_per_w']
        settings['step_component_models']['C1'] = physical
        footprint = next(fp for fp in self.board.GetFootprints() if fp.GetReference()=='C1')
        settings['package_conduction'] = [
            {'id':'C1-'+str(pin.GetNumber()), 'reference':'C1', 'pad_number':str(pin.GetNumber()),
             'layer_id':footprint.GetLayer(), 'pad_uuid':pin.m_Uuid.AsString(),
             'segments':[{'shape':'cylinder','length_mm':.2,'diameter_mm':.1,'k_w_mk':50}]}
            for pin in footprint.Pads()]
        for adhesive in (False, True):
            if adhesive:
                physical['adhesive'] = dict(width_mm=.3,height_mm=.3,thickness_mm=.05,conductivity_w_m_k=1.5)
            solved = execute(request)['thermal_network']
            package = solved['components'][0]['step_package']
            self.assertEqual(len(package['contact_ids']),len(settings['package_conduction'])+int(adhesive))
            self.assertAlmostEqual(package['net_heat_from_face_w'],.2,places=7)
            # C2's adjacent pad masks 0.20 mm of the 0.30 mm patch width.
            self.assertAlmostEqual(package['adhesive_area_mm2'],.10*.30 if adhesive else 0.,places=6)
            self.assertAlmostEqual(solved['heat_balance']['prescribed_boundary_flux_w'],.2,places=7)
            self.assertAlmostEqual(package['peak_body_temperature_c']-package['face_temperature_c'],
                                   .2*coarse['peak_body_to_face_k_per_w'],places=6)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(step.read_bytes(),body)
        step.write_bytes(body+b'\n/* changed */\n')
        with self.assertRaisesRegex(ValueError,'STEP package changed'):
            execute(request)

    def test_unfilled_zone_rejected(self):
        net = p.NETINFO_ITEM(self.board, "GND")
        self.board.Add(net)
        zone = p.ZONE(self.board)
        zone.SetLayer(p.F_Cu)
        zone.SetNet(net)
        self.board.Add(zone)
        with self.assertRaisesRegex(ValueError, "unfilled"):
            collect_thermal_geometry(self.board, self.path)

    def test_via_span_and_filled_zone_copper(self):
        net = p.NETINFO_ITEM(self.board, "GND")
        self.board.Add(net)
        via = p.PCB_VIA(self.board)
        via.SetPosition(p.VECTOR2I(p.FromMM(28), p.FromMM(22)))
        via.SetWidth(p.FromMM(1.0))
        via.SetDrill(p.FromMM(.4))
        via.SetViaType(p.VIATYPE_THROUGH)
        via.SetLayerPair(p.F_Cu, p.B_Cu)
        via.SetNet(net)
        self.board.Add(via)
        polygon = p.SHAPE_POLY_SET()
        polygon.NewOutline()
        for x, y in ((25, 19), (31, 19), (31, 25), (25, 25)):
            polygon.Append(p.FromMM(x), p.FromMM(y))
        zone = p.ZONE(self.board)
        zone.SetLayer(p.F_Cu)
        zone.SetNet(net)
        zone.Outline().Append(polygon)
        zone.SetFilledPolysList(p.F_Cu, polygon)
        zone.SetIsFilled(True)
        self.board.Add(zone)
        geometry = collect_thermal_geometry(self.board, self.path)
        barrel = next(item for item in geometry["barrels"] if item["id"] == via.m_Uuid.AsString())
        self.assertEqual(barrel["span_layers"], [p.F_Cu, p.B_Cu])
        self.assertEqual(barrel["contact_layers"], [p.F_Cu, p.B_Cu])
        self.assertEqual(barrel["drill_mm"], .4)
        self.assertEqual(geometry["counts"]["zones"], 1)
        self.assertTrue(geometry["layers"][0]["polygons_mm"])

    def test_mismatched_saved_source_rejected(self):
        other = Path(self.folder.name) / "other.kicad_pcb"
        other.write_bytes(self.path.read_bytes())
        with self.assertRaisesRegex(ValueError, "does not match"):
            collect_thermal_geometry(self.board, other)

    def test_native_geometry_solves_with_selected_plated_mount(self):
        geometry = collect_thermal_geometry(self.board, self.path)
        mount = next(row for row in geometry["mounting_holes"] if row["reference"] == "H1")
        from quick_therm_plugin.service import execute
        inventory = execute({"action": "inspect", "board_path": str(self.path)})
        self.assertIn(mount["id"], {row["id"] for row in inventory["mounting_holes"]})
        view = {"components": [{"reference": "U1", "side": "top", "position_mm": [30, 20],
                                 "on_board": True}]}
        result = {"environment": "air", "ambient_c": 20,
                  "components": [{"reference": "U1", "power_w": 1, "heat_path": "board"}]}
        solved = solve_multilayer_thermal(geometry, view, result, {
            "dielectric_k_w_mk": .3, "via_plating_mm": .025,
            "grid_cells_long_axis": 24, "board_emissivity": .9,
            "mount_boundaries": [{"id": mount["id"], "temperature_c": 10,
                                  "contact_r_k_w": 1}],
        })
        self.assertEqual(solved["status"], "converged")
        self.assertEqual(len(solved["layers"]), 2)
        self.assertGreater(solved["heat_balance"]["mount_flux_w"], 0)
        self.assertLess(abs(solved["heat_balance"]["residual_w"]), 1e-4)

    def test_saved_board_quicktherm_service_layered_path(self):
        from quick_therm_plugin.service import execute
        source = next(fp for fp in self.board.GetFootprints() if fp.GetReference() == "C1")
        source.SetField("Power_W", "1")
        source.SetField("Theta_JA", "40")
        p.SaveBoard(str(self.path), self.board)
        inventory = execute({"action": "inspect", "board_path": str(self.path)})
        mount = next(row for row in inventory["mounting_holes"] if row["reference"] == "H1")
        bundle = execute({"action": "quick_therm", "board_path": str(self.path),
            "environment": "air", "ambient_c": 20, "references": ["C1"],
            "field_map": {"power_w": "Power_W", "theta_ja_air_k_per_w": "Theta_JA"},
            "thermal_model_kind": "multilayer", "thermal_network_settings": {
                "dielectric_k_w_mk": .3, "via_plating_mm": .025,
                "grid_cells_long_axis": 24, "mount_boundaries": [{"id": mount["id"],
                    "temperature_c": 10, "contact_r_k_w": 1}]}})
        network = bundle["thermal_network"]
        self.assertEqual(network["status"], "converged")
        self.assertEqual(len(network["layers"]), 2)
        self.assertEqual(bundle["source_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_native_worker_reports_progress_and_preserves_source(self):
        from quick_therm_plugin.service import run_job
        source = next(fp for fp in self.board.GetFootprints() if fp.GetReference() == "C1")
        source.SetField("Power_W", "1")
        source.SetField("Theta_JA", "40")
        p.SaveBoard(str(self.path), self.board)
        before = self.path.read_bytes()
        events = []
        request = {"action": "quick_therm", "board_path": str(self.path),
                   "environment": "air", "ambient_c": 20, "references": ["C1"],
                   "field_map": {"power_w": "Power_W",
                                 "theta_ja_air_k_per_w": "Theta_JA"},
                   "thermal_model_kind": "multilayer", "thermal_network_settings": {
                       "dielectric_k_w_mk": .3, "via_plating_mm": .025,
                       "grid_cells_long_axis": 24}}
        with patch("wayricad_runtime.runtime_setup.ensure_runtime",
                   return_value=sys.executable), patch(
                       "wayricad_runtime.runtime_setup.child_environment",
                       return_value=dict(os.environ)):
            bundle = run_job(request, progress=events.append, timeout=60)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(bundle["thermal_network"]["status"], "converged")
        self.assertTrue(any(event["stage"] == "copper rasterization" for event in events))
        self.assertTrue(all(0 <= event["percent"] <= 100 for event in events))


if __name__ == "__main__":
    unittest.main()

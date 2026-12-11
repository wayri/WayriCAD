
"""Native and portable checks for the reviewed coupled mesh workflow."""
from pathlib import Path
import hashlib
import importlib.util
import json
import tempfile
import time
from types import SimpleNamespace
import unittest

import numpy as np

from quick_therm_plugin.coupled_mesh_results import (
    exterior_faces, read_coupled_result, read_via_profiles, save_coupled_result,
)


def write_inputs(root):
    nodes = np.array([[0., 0., 0.], [2., 0., 0.], [0., 2., 0.],
                      [0., 0., 1.], [0., 0., -1.], [0., 0., -20.]])
    tets = np.array([[0, 1, 2, 3], [0, 1, 2, 4]])
    source = root / "input.npz"
    np.savez(source, nodes_mm=nodes, tetrahedra=tets, material_ids=np.array([7, 9]),
             conductivity_w_mk=np.ones(2), loads_w=np.array([0., 0., 0., .01, 0., 0.]),
             fixed_nodes=np.array([5]), fixed_c=np.array([25.]),
             link_nodes=np.array([[4, 5]]), link_w_k=np.array([1.]))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    result = root / "result.npz"
    values = np.array([30., 33., 35., 40., 26., 25.])
    np.savez(result, temperatures_c=values, mesh_sha256=digest)
    profiles = root / "via-profiles.json"
    profiles.write_text(json.dumps({"mesh_sha256": digest, "via_profiles": [{
        "id": "TEST-VIA", "position_mm": [1., 1.], "depth_mm": [0., .4, .8],
        "wall_mean_temperature_c": [40., 39., 37.], "axial_heat_depth_mm": [.2, .6],
        "axial_wall_heat_w": [.01, .009], "land_layers": [
            {"id": "1", "name": "F.Cu", "depth_mm": 0., "mean_temperature_c": 40.}
        ],
    }]}), encoding="utf-8")
    return source, result, profiles, digest


class CoupledMeshEvidenceTests(unittest.TestCase):
    def test_surface_and_result_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            mesh, temperatures, _, digest = write_inputs(root)
            bound = read_coupled_result(mesh, temperatures, evidence={"solve_s": .02, "balance_w": 0.0})
            self.assertEqual(bound.mesh_sha256, digest)
            self.assertEqual(len(bound.surface_faces), 6)
            self.assertEqual(bound.color_range_c, (26., 40.))
            np.testing.assert_array_equal(bound.bounds_mm, [[0., 0., -1.], [2., 2., 1.]])
            self.assertTrue(bound.has_materials)
            output = root / "saved.npz"
            save_coupled_result(output, bound)
            reread = read_coupled_result(mesh, output)
            self.assertEqual(reread.evidence, bound.evidence)
            np.testing.assert_array_equal(reread.temperatures_c, bound.temperatures_c)
            with self.assertRaises(FileExistsError):
                save_coupled_result(mesh, bound)
            self.assertEqual(hashlib.sha256(mesh.read_bytes()).hexdigest(), digest)
            np.savez(output, temperatures_c=bound.temperatures_c, mesh_sha256="0" * 64)
            with self.assertRaisesRegex(ValueError, "different coupled mesh"):
                read_coupled_result(mesh, output)
            with self.assertRaises(ValueError):
                exterior_faces(bound.nodes_mm, np.array([[0, 1, 1, 3]]))

    def test_via_profiles_bind_and_cover_depth(self):
        with tempfile.TemporaryDirectory() as folder:
            _, _, profiles, digest = write_inputs(Path(folder))
            entry, = read_via_profiles(profiles, digest)
            self.assertEqual(entry[0], "TEST-VIA")
            np.testing.assert_array_equal(entry[2], [.0, .4, .8])
            np.testing.assert_array_equal(entry[4], [.2, .6])
            self.assertEqual(entry[-1], [("F.Cu", 40., 0.)])
            with self.assertRaisesRegex(ValueError, "different coupled mesh"):
                read_via_profiles(profiles, "0" * 64)
            edited = json.loads(profiles.read_text(encoding="utf-8"))
            edited["via_profiles"][0]["axial_heat_depth_mm"] = [.2, .9]
            profiles.write_text(json.dumps(edited), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "depth intervals"):
                read_via_profiles(profiles, digest)


@unittest.skipUnless(importlib.util.find_spec("wx"), "wxPython required")
class NativeCoupledMeshTests(unittest.TestCase):
    def test_open_solve_slice_probe_and_via_profile(self):
        import wx
        from quick_therm_plugin.coupled_mesh_ui import CoupledMeshFrame

        app = wx.GetApp() or wx.App(False)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            mesh, _, profiles, digest = write_inputs(root)
            frame = CoupledMeshFrame(None, root / "placeholder.kicad_pcb")

            def wait():
                deadline = time.monotonic() + 25.
                while frame._operation and time.monotonic() < deadline:
                    app.Yield(True)
                    time.sleep(.02)
                self.assertIsNone(frame._operation)

            try:
                frame._choose = lambda *args, **kwargs: mesh
                frame._open_mesh(None)
                self.assertTrue(frame.solve.IsEnabled())
                frame._solve(None)
                wait()
                self.assertIsNotNone(frame.result, frame.status.GetLabel())
                self.assertEqual(frame.result.mesh_sha256, digest)
                self.assertGreater(frame.result.color_range_c[1], 25.)
                self.assertIn("Heat residual", frame.status.GetLabel())
                frame.mode.SetStringSelection("Section temperature")
                frame.axis.SetSelection(0)
                frame._set_section_range()
                frame.position.SetValue(.25)
                frame._change_mode(None)
                wait()
                self.assertIsNotNone(frame._section_display, frame.status.GetLabel())
                axes = frame._section_display[0]
                frame._probe_section(SimpleNamespace(inaxes=axes, button=1, xdata=.2, ydata=.2))
                self.assertIn("Section probe", frame.status.GetLabel())
                frame.mode.SetStringSelection("Section materials")
                frame._change_mode(None)
                wait()
                self.assertEqual(frame.figure.axes[1].get_ylabel(), "Mesh material ID")
                frame._choose = lambda *args, **kwargs: profiles
                frame._open_profiles(None)
                wait()
                self.assertEqual(frame.mode.GetStringSelection(), "Via profile")
                self.assertIn("TEST-VIA", frame.status.GetLabel())
                self.assertEqual(len(frame.figure.axes), 2)
                self.assertTrue(frame.figure.axes[0].yaxis_inverted())
                frame.canvas.draw()
                self.assertEqual(hashlib.sha256(mesh.read_bytes()).hexdigest(), digest)
            finally:
                frame.Destroy()
                app.Yield(True)

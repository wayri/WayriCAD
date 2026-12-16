"""Native Quick Magnetics navigation and displayed coordinate contracts."""
import unittest
from unittest.mock import patch

try:
    import pcbnew
    import wx
except ImportError:
    wx = None


@unittest.skipUnless(wx, "KiCad Python with wx required")
class WorkstationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import planar_magnetics_plugin.advanced.ui  # Load before creating an app outside PCB Editor.
        cls.app = wx.GetApp() or wx.App(False)

    def test_side_tools_menu_and_shared_stack_window(self):
        from planar_magnetics_plugin.planar_magnetics_plugin import MagneticsFrame
        from planar_magnetics_plugin.advanced.ui import Window
        board = pcbnew.BOARD()
        frame = MagneticsFrame(None, board)
        try:
            frame.Show()
            self.app.Yield()
            self.assertEqual(frame.GetMenuBar().GetMenuCount(), 7)
            self.assertTrue(frame.tool_rail.IsShownOnScreen())
            with patch.object(Window, 'run'):
                study = frame.open_studio()
                self.assertIs(study, frame.open_studio())
                self.assertIs(study.GetParent(), frame)
                self.assertFalse(study.view_button.IsEnabled())
                self.assertFalse(study.export.IsEnabled())
                self.assertEqual(study.GetMenuBar().GetMenuCount(), 4)
            self.assertFalse(list(board.GetTracks()))
        finally:
            frame.Destroy()
            self.app.Yield()

    def test_stack_retains_offsets_and_does_not_join_sections(self):
        from planar_magnetics_plugin.workstation import winding_scene
        row = dict(name="Primary", board=1, layer=2, x=8, y=-1, z=.345, points=[[1,2],[3,4]])
        scene = winding_scene({"a":row, "b":dict(row, z=.765)})
        self.assertTrue(scene["physicalDepth"])
        self.assertEqual(len(scene["paths"]), 2)
        self.assertEqual(scene["paths"][0]["points"], [[9,1,.345],[11,3,.345]])
        self.assertEqual(scene["paths"][1]["points"][0][-1], .765)

    def test_field_mapping_keeps_peak_and_excludes_unknowns(self):
        import numpy as np
        from planar_magnetics_plugin.workstation import field_scene
        values = np.zeros((51,51,51))
        values[0,0,0] = np.nan
        values[33,22,11] = 42.
        scene = field_scene(dict(mode="balanced",field_units="T/A"),
                            dict(x=np.arange(51), y=np.arange(51)*2, z=np.arange(51)*3, magnitude=values))
        self.assertLessEqual(len(scene["values"]), 100000)
        i = scene["values"].index(42.) * 3
        self.assertEqual(scene["xyz"][i:i+3], [33.,44.,33.])
        self.assertNotIn([0.,0.,0.], np.array(scene['xyz']).reshape(-1,3).tolist())

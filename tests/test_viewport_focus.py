"""Focus view enlarges a native preview and restores the user's docked panes."""
import unittest

try:
    import wx
except ImportError:
    wx = None


@unittest.skipIf(wx is None, 'Requires wxPython')
class ViewportFocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.App.Get() or wx.App(False)

    def test_nested_docks_restore_sizes_and_camera(self):
        from wayricad_runtime.layout import bind_viewport_focus
        from wayricad_runtime.preview import GeometryPreview

        frame = wx.Frame(None, size=(1000, 700))
        panel = wx.Panel(frame)
        sizer = wx.BoxSizer(wx.VERTICAL)
        focus = wx.ToggleButton(panel, label='Focus view')
        details_toggle = wx.ToggleButton(panel, label='Details')
        details_toggle.Disable()
        sizer.Add(focus)
        sizer.Add(details_toggle)
        workspace = wx.SplitterWindow(panel)
        setup = wx.Panel(workspace)
        details = wx.SplitterWindow(workspace)
        canvas = GeometryPreview(details)
        table = wx.Panel(details)
        for splitter in (workspace, details):
            splitter.SetMinimumPaneSize(90)
        details.SetSashGravity(1)
        workspace.SplitVertically(setup, details, 280)
        details.SplitHorizontally(canvas, table, -145)
        sizer.Add(workspace, 1, wx.EXPAND)
        panel.SetSizer(sizer)
        bind_viewport_focus(focus, ((workspace, setup), (details, table)),
                            panel_controls=(details_toggle,))

        def toggle(active):
            focus.SetValue(active)
            focus.ProcessWindowEvent(wx.CommandEvent(wx.EVT_TOGGLEBUTTON.typeId, focus.GetId()))
            self.app.Yield()

        try:
            frame.Show()
            self.app.Yield()
            normal = canvas.GetClientSize()
            sizes = setup.GetSize().width, table.GetSize().height
            canvas.zoom = 2.5
            canvas.pan = [12., 20.]
            toggle(True)
            self.assertFalse(workspace.IsSplit())
            self.assertFalse(details.IsSplit())
            self.assertGreater(canvas.GetClientSize().width, normal.width + 220)
            self.assertGreater(canvas.GetClientSize().height, normal.height + 100)
            self.assertEqual((canvas.zoom, canvas.pan), (2.5, [12., 20.]))
            toggle(False)
            self.assertTrue(workspace.IsSplit())
            self.assertTrue(details.IsSplit())
            self.assertAlmostEqual(setup.GetSize().width, sizes[0], delta=2)
            self.assertAlmostEqual(table.GetSize().height, sizes[1], delta=2)
            self.assertFalse(details_toggle.IsEnabled())

            details.Unsplit(table)
            toggle(True)
            toggle(False)
            self.assertTrue(workspace.IsSplit())
            self.assertFalse(details.IsSplit())
        finally:
            frame.Destroy()
            self.app.Yield()

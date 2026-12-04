"""Native resize and independent form-scroll regression."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
try:
    import wx,pcbnew
    from signal_integrity_advisor_plugin.quick_ui import QuickSIPanel
    from signal_integrity_advisor_plugin.signal_integrity_advisor_plugin import RoutePreview
except ImportError:
    wx=None
_app=None

@unittest.skipIf(wx is None,'native KiCad wx runtime required')
class ResizableWorkspaceTests(unittest.TestCase):
    def test_resize_and_scroll(self):
        global _app
        _app=wx.GetApp() or wx.App(False)
        frame=wx.Frame(None,size=(1000,740))
        panel=QuickSIPanel(frame,pcbnew.BOARD(),RoutePreview)
        layout=wx.BoxSizer(wx.VERTICAL);layout.Add(panel,1,wx.EXPAND);frame.SetSizer(layout)
        try:
            frame.Maximize(False);frame.SetSize((1000,740));frame.Show();frame.Layout();_app.Yield()
            self.assertFalse(panel.workspace_splitter.IsSplit())
            self.assertFalse(panel.results_splitter.IsSplit())
            panel.workspace.toggle_setup(show=True)
            panel.workspace.toggle_details(show=True)
            frame.Layout();_app.Yield()
            for splitter in (panel.workspace_splitter,panel.results_splitter):
                before=splitter.GetSashPosition();splitter.SetSashPosition(before+25)
                self.assertNotEqual(splitter.GetSashPosition(),before)
                self.assertGreater(splitter.GetWindow1().GetSize().width,0)
                self.assertGreater(splitter.GetWindow2().GetSize().height,0)
            form=panel.inputs
            for child in form.GetChildren():
                if isinstance(child,wx.CollapsiblePane):child.Collapse(False)
            form.Layout();form.FitInside()
            self.assertGreaterEqual(form.GetVirtualSize().height,form.GetClientSize().height)
            if form.GetVirtualSize().height>form.GetClientSize().height:
                form.Scroll(0,9999);self.assertGreater(form.GetViewStart()[1],0)
            panel.workspace.toggle_details(show=False)
            panel.workspace.toggle_setup(show=False)
            self.assertFalse(panel.workspace_splitter.IsSplit())
            self.assertFalse(panel.results_splitter.IsSplit())
        finally:
            frame.Destroy();_app.Yield()


    def test_native_manual_edit_invalidates_result_without_rerunning(self):
        for continuous in (False, True):
            with self.subTest(continuous=continuous):
                panel = Mock(
                    native_editor=True,
                    workspace=SimpleNamespace(
                        live_analysis=SimpleNamespace(GetValue=lambda: continuous),
                        live_geometry=SimpleNamespace(GetValue=lambda: False),
                        live_state=Mock(),
                    ),
                )
                panel._live_ready.return_value = True
                QuickSIPanel._live_net_changed(panel, 42)
                if continuous:
                    panel.run.assert_called_once_with(live_update=True)
                    panel.changed.assert_not_called()
                else:
                    panel.changed.assert_called_once_with(None)
                    panel.workspace.live_state.assert_called_once_with(
                        'paused', 'Board edited since the last screen.')
                    panel.run.assert_not_called()

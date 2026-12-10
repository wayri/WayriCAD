"""Native resize and independent form-scroll regression."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
try:
    import wx,pcbnew
    from trace_impedance_plugin.trace_impedance_plugin import TraceFrame
except ImportError:
    wx=None
_app=None

@unittest.skipIf(wx is None,'native KiCad wx runtime required')
class ResizableWorkspaceTests(unittest.TestCase):
    def test_compact_board_and_focus_restore(self):
        global _app
        _app=wx.GetApp() or wx.App(False)
        frame=TraceFrame(None,pcbnew.BOARD(),saved_board=True)
        try:
            frame.SetSize((820,600));frame.Show();frame.Layout();_app.Yield()
            canvas=frame.route_preview
            original=canvas.GetClientSize()
            self.assertEqual(frame.workspace_splitter.GetSplitMode(),wx.SPLIT_VERTICAL)
            self.assertFalse(frame.route_splitter.IsSplit())
            self.assertGreater(original.height,frame.GetClientSize().height*.52)
            self.assertGreater(original.width,frame.GetClientSize().width*.60)
            frame.sections_button.SetValue(True);frame._toggle_sections();_app.Yield()
            self.assertGreater(frame.sections.GetSize().height,50)
            self.assertGreater(canvas.GetSize().height,frame.sections.GetSize().height)
            frame.focus_button.SetValue(True);frame._focus_view();_app.Yield()
            self.assertFalse(frame.workspace_splitter.IsSplit())
            self.assertFalse(frame.route_splitter.IsSplit())
            self.assertGreater(canvas.GetClientSize().width,original.width)
            self.assertGreaterEqual(canvas.GetClientSize().height,original.height)
            frame.focus_button.SetValue(False);frame._focus_view();_app.Yield()
            self.assertTrue(frame.workspace_splitter.IsSplit())
            self.assertTrue(frame.route_splitter.IsSplit())
        finally:
            frame.Destroy();_app.Yield()

    def test_model_and_sweep_keep_their_charts_visible(self):
        global _app
        _app=wx.GetApp() or wx.App(False)
        frame=TraceFrame(None,pcbnew.BOARD(),saved_board=True)
        try:
            frame.SetSize((820,600));frame.Show();frame.Layout();_app.Yield()
            book=frame.workspace_notebook
            book.SetSelection(2);_app.Yield()
            self.assertFalse(frame.model_splitter.IsSplit())
            before=frame.sweep_canvas.GetClientSize()
            frame.model_button.SetValue(True);frame._toggle_model_table();_app.Yield()
            self.assertTrue(frame.model_table.IsShownOnScreen())
            self.assertGreater(frame.sweep_canvas.GetClientSize().width, before.width*.5)
            book.SetSelection(4);_app.Yield()
            sweep=frame.frequency_panel
            self.assertGreater(sweep.canvas.GetClientSize().height,130)
            for child in (sweep.lo,sweep.hi,sweep.section,sweep.target,sweep.tolerance):
                self.assertTrue(sweep.GetClientRect().Contains(child.GetRect()))
        finally:
            frame.Destroy();_app.Yield()

    def test_resize_and_scroll(self):
        global _app
        _app=wx.GetApp() or wx.App(False)
        frame=TraceFrame(None,pcbnew.BOARD(),saved_board=True)
        try:
            frame.Maximize(False);frame.SetSize((1000,740));frame.Show();frame.Layout();_app.Yield()
            for splitter in (frame.workspace_splitter,):
                before=splitter.GetSashPosition();splitter.SetSashPosition(before+25)
                self.assertNotEqual(splitter.GetSashPosition(),before)
                self.assertGreater(splitter.GetWindow1().GetSize().width,0)
                self.assertGreater(splitter.GetWindow2().GetSize().height,0)
            form=frame.config_scroll
            for child in form.GetChildren():
                if isinstance(child,wx.CollapsiblePane):child.Collapse(False)
            form.Layout();form.FitInside()
            self.assertGreaterEqual(form.GetVirtualSize().height,form.GetClientSize().height)
            if form.GetVirtualSize().height>form.GetClientSize().height:
                form.Scroll(0,9999);self.assertGreater(form.GetViewStart()[1],0)
        finally:
            frame.Destroy();_app.Yield()

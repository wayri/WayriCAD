"""Native ribbon, DPI, panel and command guard checks."""
import unittest
from unittest.mock import patch

try:
    import wx
except ImportError:
    wx = None


@unittest.skipUnless(wx, 'Requires wxPython')
class RibbonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = wx.GetApp() or wx.App(False)

    def setUp(self):
        from wayricad_runtime.layout import install_accessibility
        self.frame = wx.Frame(None, size=(1100,600))
        self.addCleanup(self.frame.Destroy)
        panel = wx.Panel(self.frame)
        layout = wx.BoxSizer(wx.VERTICAL)
        panel.SetSizer(layout)
        self.button = wx.Button(panel,label='Run study')
        layout.Add(self.button)
        self.split = wx.SplitterWindow(panel)
        self.split.SetMinimumPaneSize(160)
        self.split.SplitVertically(wx.Panel(self.split),wx.Panel(self.split),300)
        layout.Add(self.split,1,wx.EXPAND)
        install_accessibility(self.frame)
        self.frame.Show()
        self.app.Yield()
        self.bar = self.frame._wayri_ribbon

    def test_compact_and_full(self):
        from wayricad_runtime.layout import install_accessibility
        self.assertFalse(self.bar.compact)
        self.frame.SetSize((320,460))
        self.app.Yield()
        self.assertTrue(self.bar.compact)
        self.assertTrue(self.bar.buttons['Commands'].IsShownOnScreen())
        self.assertFalse(self.bar.buttons['Analyze'].IsShown())
        install_accessibility(self.frame)
        self.app.Yield()
        self.assertIs(self.frame._wayri_ribbon,self.bar)

    def test_dispatch_and_stale_labels(self):
        from wayricad_runtime.ribbon import invoke
        calls = []
        self.button.Bind(wx.EVT_BUTTON,lambda e:calls.append(e.GetEventObject()))
        with patch.object(self.bar.buttons['Analyze'],'GetPopupMenuSelectionFromUser',
                          side_effect=lambda m:m.GetMenuItems()[0].GetId()):
            self.bar.popup('Analyze')
        self.button.Disable()
        invoke(self.button,'Run study')
        self.button.Enable()
        self.button.SetLabel('Save project')
        invoke(self.button,'Run study')
        self.button.Hide()
        invoke(self.button,'Save project')
        self.assertEqual(calls,[self.button])

    def test_sidebar_presets(self):
        from wayricad_runtime.ribbon import resize_panes
        resize_panes(self.frame,.21)
        narrow=self.split.GetSashPosition()
        resize_panes(self.frame,.37)
        self.assertGreater(self.split.GetSashPosition(),narrow)
        self.assertGreaterEqual(narrow,self.split.GetMinimumPaneSize())

    def test_svg_art(self):
        from wayricad_runtime.line_icons import PATHS,artwork
        for role in PATHS:
            for dark in (False,True):
                bundle=wx.BitmapBundle.FromSVG(artwork(role,dark),(32,32))
                image=bundle.GetBitmap((32,32)).ConvertToImage()
                self.assertTrue(any(image.GetAlpha()),role)

    def test_notebook_context_and_disabled_menu(self):
        book=wx.Notebook(self.frame.GetChildren()[0])
        for title in ('Board','Results'):
            page=wx.Panel(book)
            if title=='Results':
                wx.Button(page,label='Export results').Disable()
            book.AddPage(page,title)
        book.SetSize((280,130))
        self.bar.sync()
        self.assertNotIn('File',self.bar.available)
        book.SetSelection(1)
        self.app.Yield()
        self.assertIn('File',self.bar.available)
        def inspect(menu):
            self.assertFalse(menu.GetMenuItems()[0].IsEnabled())
            return wx.ID_NONE
        with patch.object(self.bar.buttons['File'],'GetPopupMenuSelectionFromUser',side_effect=inspect):
            self.bar.popup('File')

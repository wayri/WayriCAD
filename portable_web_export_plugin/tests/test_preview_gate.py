"""Native controller contract without opening a window or touching user designs."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    import wx
except ImportError:
    wx = None


@unittest.skipIf(wx is None, 'Requires native wxPython')
class PreviewGateTests(unittest.TestCase):
    def setUp(self):
        from portable_web_export_plugin.exporter import scan_project
        self.temp = tempfile.TemporaryDirectory(prefix='portable-preview-')
        self.root = Path(self.temp.name)
        self.board = self.root/'sample.kicad_pcb'
        self.board.write_text('(kicad_pcb (uuid 11111111-1111-1111-1111-111111111111))')
        self.output = self.root/'review.html'
        self.document = '<!doctype html>\r\nExact reviewed document\n'
        self.controller = SimpleNamespace(scan=scan_project(self.board), preview_current=True,
            preview_document=self.document, preview_manifest={'revisionId':'reviewed-revision'},
            destination=Mock(GetPath=Mock(return_value=str(self.output))),
            export_button=Mock(), status=Mock(), _refresh_preflight=Mock())

    def tearDown(self):
        self.temp.cleanup()

    def test_presets_and_rescan_keep_reviewed_choices(self):
        from portable_web_export_plugin.ui import PortableWebExportFrame
        from portable_web_export_plugin.exporter import ModelRecord
        app = wx.GetApp() or wx.App(False)
        scan = self.controller.scan
        scan.models = [ModelRecord('one', self.board, True)]
        with patch('portable_web_export_plugin.ui.webview', None), patch(
                'portable_web_export_plugin.ui.scan_project', return_value=scan), patch(
                'portable_web_export_plugin.ui.load_viewer_assets', return_value=('viewer', '')) as assets:
            frame = PortableWebExportFrame(None, str(self.board))
            try:
                frame.destination.SetPath(str(self.output))
                frame.preview_current = True
                frame.preset.SetSelection(2)
                frame._apply_preset(None)
                self.assertFalse(frame.preview_current)
                self.assertFalse(frame.include_schematic.GetValue())
                frame._bulk(frame.models, False)
                self.assertEqual(frame._selection().model_sources, ())
                self.assertEqual(assets.call_count, 1)
                scan.models.append(ModelRecord('two', self.board, True))
                frame.load_project(str(self.board))
                self.assertEqual(frame._selection().model_sources, ())
                self.assertEqual(frame.destination.GetPath(), str(self.output))
                self.assertEqual(assets.call_count, 2)
                frame._bulk(frame.models, True)
                self.assertEqual(frame._selection().model_sources, ('one', 'two'))
            finally:
                frame.Destroy()
                app.Yield()

    def test_changed_source_blocks_native_export_without_rebuilding(self):
        from portable_web_export_plugin.ui import PortableWebExportFrame
        self.board.write_bytes(self.board.read_bytes()+b'\n')
        with patch('portable_web_export_plugin.ui.wx.YieldIfNeeded'), patch(
                'portable_web_export_plugin.ui.wx.MessageBox') as message, patch(
                'portable_web_export_plugin.ui.write_export_document') as writer:
            PortableWebExportFrame._export(self.controller,None)
            writer.assert_not_called()
            message.assert_called_once()
            self.assertIn('changed since scan',message.call_args.args[0])
        self.assertFalse(self.output.exists())

    def test_native_export_writes_exact_reviewed_bytes_and_preserves_source(self):
        from portable_web_export_plugin.ui import PortableWebExportFrame
        original = self.board.read_bytes()
        dialog = Mock(ShowModal=Mock(return_value=wx.ID_NO))
        with patch('portable_web_export_plugin.ui.wx.YieldIfNeeded'), patch(
                'portable_web_export_plugin.ui.wx.MessageDialog',return_value=dialog):
            PortableWebExportFrame._export(self.controller,None)
        self.assertEqual(self.output.read_bytes(),self.document.encode('utf-8'))
        self.assertEqual(self.board.read_bytes(),original)

    def test_memory_preview_waits_for_matching_document(self):
        from portable_web_export_plugin.ui import PortableWebExportFrame
        manifest={'documentId':'document','revisionId':'revision','generatedAt':'timestamp'}
        controller=SimpleNamespace(
            _preview_memory=True, _preview_file=None, preview_current=False,
            _invalidate_preview=Mock(), _layout_review=Mock(), _selection=Mock(),
            _refresh_preflight=Mock(), package_root=self.root, scan=self.controller.scan,
            preview_button=Mock(), export_button=Mock(), status=Mock(), review_tabs=Mock(),
            preview_note=Mock(), web_preview=Mock())
        controller._mark_preview_ready=lambda:PortableWebExportFrame._mark_preview_ready(controller)
        with patch('portable_web_export_plugin.ui.wx.YieldIfNeeded'), patch(
                'portable_web_export_plugin.exporter.build_export',return_value=(self.document,manifest)), patch(
                'portable_web_export_plugin.ui.wx.MemoryFSHandler.AddFileWithMimeType') as store:
            PortableWebExportFrame._preview(controller,None)

        loaded_name=controller._preview_file
        store.assert_called_once_with(loaded_name,self.document.encode('utf-8'),'text/html; charset=utf-8')
        controller.web_preview.LoadURL.assert_called_once_with('memory:'+loaded_name)
        controller.web_preview.SetPage.assert_not_called()
        controller._layout_review.assert_called_once_with(1)
        self.assertFalse(controller.preview_current)
        PortableWebExportFrame._preview_loaded(controller,Mock(GetURL=Mock(return_value='memory:stale.html')))
        self.assertFalse(controller.preview_current)
        current_url='https://memory.wxsite/'+loaded_name
        PortableWebExportFrame._preview_loaded(controller,Mock(GetURL=Mock(return_value=current_url)))
        self.assertTrue(controller.preview_current)

    @unittest.skipUnless(sys.platform == 'win32', 'Needs a native Windows display')
    def test_preview_hides_setup_and_restores_sash_and_selection(self):
        from portable_web_export_plugin.ui import PortableWebExportFrame
        app=wx.GetApp() or wx.App(False)
        with patch('portable_web_export_plugin.ui.webview', None):
            frame=PortableWebExportFrame(None, '')
        try:
            frame.SetSize((900, 640))
            frame.Show()
            app.Yield()
            frame.workspace.SetSashPosition(frame.FromDIP(275))
            app.Yield()
            saved_sash=frame.workspace.GetSashPosition()
            before=frame.review_tabs.GetClientSize().width
            frame.include_schematic.SetValue(False)
            frame.review_tabs.SetSelection(1)
            app.Yield()
            self.assertFalse(frame.workspace.IsSplit())
            self.assertGreater(frame.review_tabs.GetClientSize().width, before+frame.FromDIP(240))
            frame.review_tabs.SetSelection(0)
            app.Yield()
            self.assertTrue(frame.workspace.IsSplit())
            self.assertEqual(frame.workspace.GetSashPosition(), saved_sash)
            self.assertFalse(frame.include_schematic.GetValue())
        finally:
            frame.Destroy()
            app.Yield()

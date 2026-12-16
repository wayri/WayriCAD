"""Native live fanout previews stay read-only, current and component-scoped."""
import unittest
import time
import tempfile
from pathlib import Path
from unittest.mock import patch
import test_connector_escape as fixture
try:
    import wx
except ImportError:
    wx=None

def wait_preview(frame, timeout=30):
    app=wx.App.Get();deadline=time.monotonic()+timeout
    frame.Show();app.SetTopWindow(frame);app.SetExitOnFrameDelete(False)
    loop=wx.GUIEventLoop();active=wx.EventLoopActivator(loop)
    timer=wx.Timer(frame)
    def check(event):
        if (not frame._preview_busy and frame._routing_job is None) or time.monotonic()>deadline:
            timer.Stop();wx.CallAfter(loop.ScheduleExit)
    frame.Bind(wx.EVT_TIMER,check,timer);timer.Start(100)
    try:loop.Run()
    finally:
        timer.Stop();frame.Unbind(wx.EVT_TIMER,handler=check,source=timer)
        del active
    if frame._preview_busy:raise AssertionError('Isolated fanout preview did not finish within its test budget.')


@unittest.skipIf(wx is None or fixture.p is None,'KiCad wxPython required')
class FanoutLivePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=wx.GetApp() or wx.App(False)
        cls.log=wx.LogStderr()
        cls.previous_log=wx.Log.SetActiveTarget(cls.log)

    @classmethod
    def tearDownClass(cls):
        wx.Log.SetActiveTarget(cls.previous_log)

    def setUp(self):
        with patch.object(fixture.p.ActionPlugin,'register'):
            from fanout_generator_plugin.fanout_generator_plugin import FanoutFrame
        self.fixture=fixture.ConnectorTests();self.fixture.setUp();self.fixture.connector()
        self.temp=tempfile.TemporaryDirectory();path=Path(self.temp.name)/'connector.kicad_pcb'
        fixture.p.SaveBoard(str(path),self.fixture.board,True);self.fixture.board=fixture.p.LoadBoard(str(path))
        self.frame=FanoutFrame(None,self.fixture.board)
        self.frame.scope.SetValue('Reference wildcard');self.frame.ref.ChangeValue('J1')
        self.frame.pattern.SetValue('Connector edge');self.frame.add_vias.SetValue(False)
        self.frame._update_controls()
        self.frame.Show()

    def tearDown(self):
        self.frame.Destroy()
        # Flush deferred native window deletion before the fixture board expires.
        wx.YieldIfNeeded()
        self.temp.cleanup()

    def test_live_changes_coalesce_and_invalidate_apply_immediately(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        self.assertTrue(self.frame.commit_button.IsEnabled())
        with patch('fanout_generator_plugin.fanout_generator_plugin.wx.CallLater') as timer:
            self.frame.on_config_changed(None)
            self.assertFalse(self.frame.commit_button.IsEnabled())
            self.frame.on_config_changed(None)
            self.assertEqual(timer.call_count,2)
            timer.return_value.Stop.assert_called()
        self.frame._live_call=None

    def test_style_thumbnail_has_the_actual_accepted_component_routes(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        self.assertEqual(len(self.frame.preview_plan),6)
        self.assertEqual(self.frame.style_component.GetValue(),'J1')
        self.assertEqual(self.frame.style_preview.lines,self.frame.geometry_preview.lines)
        self.assertIn('6 accepted escapes',self.frame.style_summary.GetLabel())
        self.assertTrue(self.frame.style_preview.compact)

    def test_before_after_changes_display_only(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        plans=list(self.frame.preview_plan);lines=list(self.frame.geometry_preview.lines)
        self.frame.review_mode.SetSelection(0);self.frame.on_review_mode(None)
        self.assertFalse(self.frame.geometry_preview.lines)
        self.frame.review_mode.SetSelection(1);self.frame.on_review_mode(None)
        self.assertEqual(self.frame.geometry_preview.lines,lines)
        self.assertEqual(self.frame.preview_plan,plans)
        self.assertFalse(list(self.fixture.board.GetTracks()))

    def test_primary_actions_fit_a_small_window(self):
        self.frame.SetSize((680,480));self.frame.Show();self.app.Yield()
        panel=self.frame.preview_button.GetParent();panel.Layout()
        bounds=panel.GetClientRect()
        for button in (self.frame.preview_button,self.frame.commit_button,self.frame.undo_button):
            self.assertTrue(bounds.Contains(button.GetRect()),str(button.GetRect()))
        self.assertFalse(self.frame.export_button.IsShown())

    def test_family_filter_preserves_style_review_and_reports_actual_layout(self):
        self.frame.auto_refresh.SetValue(False)
        self.frame._update_style_preview()
        self.assertIn('Plated through-hole',self.frame.family_guidance.GetLabel())
        before=self.frame._settings_snapshot()
        self.frame.pattern_family.SetValue('QFP/QFN / perimeter')
        event=wx.CommandEvent(wx.EVT_COMBOBOX.typeId,self.frame.pattern_family.GetId())
        event.SetEventObject(self.frame.pattern_family)
        self.frame.pattern_family.GetEventHandler().ProcessEvent(event)
        self.assertEqual(self.frame._settings_snapshot(),before)
        self.assertEqual(self.frame.pattern.GetValue(),'Connector edge')
        self.assertIn('Staggered rows',self.frame.pattern.GetStrings())
        self.assertNotIn('BGA/LGA grid outward',self.frame.pattern.GetStrings())
        self.frame.pattern.SetValue('Staggered rows');self.frame.on_config_changed(None)
        self.assertIn('outside this family',self.frame.family_guidance.GetLabel().replace('\n',' '))
        self.assertFalse(self.frame.commit_button.IsEnabled())

    def test_advanced_dimensions_update_without_resizing_the_frame(self):
        self.frame.auto_refresh.SetValue(False)
        self.frame.SetSize((900,650));self.app.Yield()
        before=self.frame.GetSize()
        for expanded in (True,False,True,False):
            self.frame.advanced.Collapse(not expanded)
            event=wx.CollapsiblePaneEvent(self.frame.advanced,self.frame.advanced.GetId(),not expanded)
            self.frame.advanced.GetEventHandler().ProcessEvent(event)
            self.app.Yield()
            self.assertEqual(self.frame.GetSize(),before)
        self.frame.width.ChangeValue('.17');self.frame.via_diameter.ChangeValue('.55')
        self.frame.via_drill.ChangeValue('.25');self.frame.escape_angle.ChangeValue('30')
        self.frame.on_config_changed(None)
        dimensions=self.frame.dimension_preview.dimensions()
        self.assertEqual(dimensions['width'],.17);self.assertEqual(dimensions['via_diameter'],.55)
        self.assertEqual(dimensions['via_drill'],.25);self.assertEqual(dimensions['escape_angle'],30)
        self.frame.advanced.Expand();self.app.Yield()
        self.assertTrue(self.frame.dimension_preview.IsShownOnScreen())
        self.assertEqual(self.frame.GetSize(),before)
        self.frame.netclass_filter.Append('HS');self.frame.netclass_filter.SetValue('HS')
        self.frame.use_netclass_rules.SetValue(True)
        with patch('wayricad_runtime.routing.project_netclasses',return_value={'classes':[
                dict(name='HS',track_width=.12,via_diameter=.45,via_drill=.2,clearance=.1)]}):
            dimensions=self.frame.dimension_preview.dimensions()
        self.assertEqual(dimensions['width'],.12);self.assertEqual(dimensions['via_diameter'],.45)

    def test_settings_reuse_display_context_but_native_geometry_changes_reload(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        with patch.object(self.frame.geometry_preview,'set_board',wraps=self.frame.geometry_preview.set_board) as extract:
            self.frame.length.ChangeValue('2')
            self.frame.preview(None,silent=True);wait_preview(self.frame)
            extract.assert_not_called()
            fp=next(iter(self.fixture.board.GetFootprints()))
            fp.SetPosition(fixture.p.VECTOR2I(fixture.p.FromMM(1),fixture.p.FromMM(1)))
            fixture.p.SaveBoard(self.fixture.board.GetFileName(),self.fixture.board,True)
            self.fixture.board.ClearFlags(fixture.p.IS_CHANGED)
            self.frame.preview(None,silent=True);wait_preview(self.frame)
            self.assertIsNotNone(self.frame._context_file_stamp)
            self.assertFalse(self.frame._preview_busy)

    def test_preview_does_not_refresh_or_modify_editor_copper(self):
        with patch.object(fixture.p,'Refresh') as refresh:
            before=len(list(self.fixture.board.GetTracks()))
            self.frame.preview(None,silent=True);wait_preview(self.frame)
            refresh.assert_not_called()
            self.assertEqual(before,len(list(self.fixture.board.GetTracks())))

    def test_selection_change_replaces_existing_preview_and_schedules_new_one(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        self.frame.scope.SetValue('Selected footprints')
        with patch.object(self.frame,'_selection_signature',return_value=(('J1',),())),patch.object(self.frame,'_schedule_live_preview') as schedule:
            self.frame._sync_selection()
            self.assertFalse(self.frame.preview_items)
            self.assertFalse(self.frame.commit_button.IsEnabled())
            schedule.assert_called_once()

    def test_whole_board_scope_requires_explicit_refresh(self):
        self.frame.scope.SetValue('All connector pads')
        with patch('fanout_generator_plugin.fanout_generator_plugin.wx.CallLater') as timer:
            self.frame._schedule_live_preview();timer.assert_not_called()
        self.assertIn('Whole-board scope',self.frame.status.GetLabel())

    def test_all_rejected_component_remains_visible_in_thumbnail(self):
        self.frame.clearance.ChangeValue('30')
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        self.assertFalse(self.frame.preview_plan)
        self.assertEqual(self.frame.style_component.GetValue(),'J1')
        self.assertTrue(self.frame.style_preview.focus_points)
        self.assertIn('0 accepted escapes',self.frame.style_summary.GetLabel())

    def test_live_timer_computes_current_selection_without_applying(self):
        self.frame.Show()
        self.frame.on_config_changed(None)
        deadline=time.monotonic()+30
        timers=[]
        def finish_when_ready():
            if (self.frame.preview_plan and not self.frame._preview_busy) or time.monotonic()>=deadline:
                # Exit after the current callback/idle work has unwound, rather
                # than assuming a fixed wall-clock delay means preview is done.
                wx.CallAfter(self.app.ExitMainLoop)
            else:timers.append(wx.CallLater(50,finish_when_ready))
        timers.append(wx.CallLater(50,finish_when_ready))
        try:self.app.MainLoop()
        finally:
            for timer in timers:timer.Stop()
        self.assertEqual(len(self.frame.preview_plan),6)
        self.assertTrue(self.frame.commit_button.IsEnabled())
        self.assertFalse(list(self.fixture.board.GetTracks()))

    def test_saved_edit_clears_preview_and_keeps_the_same_scope_and_style(self):
        settings=self.frame._settings_snapshot()
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        self.assertTrue(self.frame.commit_button.IsEnabled())
        path=Path(self.fixture.board.GetFileName()).with_suffix('.kicad_dru')
        path.write_text('(version 1)\n',encoding='utf-8')
        self.frame.saved_refresh.poll()
        self.assertFalse(self.frame.preview_plan)
        self.assertFalse(self.frame.commit_button.IsEnabled())
        self.assertEqual(self.frame._settings_snapshot(),settings)
        with patch.object(self.frame,'_cancel_live_preview') as cancelled, patch('fanout_generator_plugin.fanout_generator_plugin.wx.CallLater') as timer:
            self.frame._live_call=None
            self.frame.saved_refresh.poll()
            cancelled.assert_called_once()
            timer.assert_called_once()
        self.frame._live_call=None

    def test_row_navigation_checks_editor_origin_and_preview_before_focusing(self):
        self.frame.preview(None,silent=True);wait_preview(self.frame)
        event=wx.ListEvent(wx.wxEVT_LIST_ITEM_ACTIVATED)
        event.SetIndex(0)
        expected=self.frame.preview_plan[0].pad.m_Uuid.AsString()
        with patch.object(fixture.p,'GetBoard',return_value=self.fixture.board),patch.object(fixture.p,'FocusOnItem') as focus:
            self.frame.on_preview_row_activated(event)
            focus.assert_called_once()
            self.assertEqual(focus.call_args.args[0].m_Uuid.AsString(),expected)
            with patch.object(self.frame,'_assert_preview_current',side_effect=ValueError('stale preview')):
                self.frame.on_preview_row_activated(event)
            self.assertEqual(focus.call_count,1)
        with patch.object(fixture.p,'GetBoard',return_value=None),patch.object(fixture.p,'FocusOnItem') as focus:
            self.frame.on_preview_row_activated(event)
            focus.assert_not_called()

    def test_connector_style_event_loads_relevant_defaults(self):
        self.frame.add_vias.SetValue(True)
        self.frame.routing_mode.SetValue('Adaptive')
        event=wx.CommandEvent(wx.wxEVT_COMBOBOX,self.frame.pattern.GetId())
        event.SetEventObject(self.frame.pattern)
        self.frame.on_config_changed(event)
        self.assertFalse(self.frame.add_vias.GetValue())
        self.assertEqual(self.frame.routing_mode.GetValue(),'Fixed')

    def test_destroy_cancels_pending_preview(self):
        with patch('fanout_generator_plugin.fanout_generator_plugin.wx.CallLater') as timer:
            self.frame._schedule_live_preview()
            self.frame.Destroy();self.app.ProcessPendingEvents();self.temp.cleanup()
            timer.return_value.Stop.assert_called()
        self.frame=wx.Frame(None)

if __name__=='__main__':unittest.main()

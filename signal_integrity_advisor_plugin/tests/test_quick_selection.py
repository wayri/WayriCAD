"""Quick SI explicit IPC navigation and conservative reverse-input mapping."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS
try:
 import wx
except ImportError:
 wx=None

@unittest.skipIf(wx is None,'Native wx is required')
class SelectionPlanningTests(unittest.TestCase):
 def test_current_net_preferred_over_selected_returns(self):
  from signal_integrity_advisor_plugin.quick_ui import reverse_selection_plan
  plan,message=reverse_selection_plan('DATA',{'DATA':['U1.1','J1.1'],'GND':['U1.2']},'U1.1','OLD.1')
  self.assertEqual(plan['net'],'DATA');self.assertEqual(plan['roles'],{'start':'U1.1','end':'J1.1'})
 def test_two_unrelated_nets_do_not_pick_arbitrary_signal(self):
  from signal_integrity_advisor_plugin.quick_ui import reverse_selection_plan
  plan,message=reverse_selection_plan('OTHER',{'DATA':['U1.1'],'GND':['U1.2']},'','')
  self.assertIsNone(plan);self.assertIn('multiple nets',message)
 def test_new_signal_or_unoriented_pads_leave_direction_unknown(self):
  from signal_integrity_advisor_plugin.quick_ui import reverse_selection_plan
  plan,message=reverse_selection_plan('OTHER',{'DATA':['U1.1','J1.1']},'OLD.1','OLD.2')
  self.assertEqual(plan['net'],'DATA');self.assertEqual(plan['roles'],{})
  self.assertIn('direction is unresolved',message)
 def test_no_selected_terminal_never_infers_direction_from_track(self):
  from signal_integrity_advisor_plugin.quick_ui import reverse_selection_plan
  plan,message=reverse_selection_plan('DATA',{'DATA':[]},'U1.1','J1.1');self.assertEqual(plan['roles'],{})
 def test_item_pick_captures_uuid_on_caller_thread(self):
  from signal_integrity_advisor_plugin.quick_ui import QuickSIPanel
  calls=[];panel=NS(_analysis_board=None,_navigate=lambda *args,**kwargs:calls.append((args,kwargs)))
  panel._navigate_route_items=QuickSIPanel._navigate_route_items.__get__(panel)
  QuickSIPanel._pick_route_item(panel,('DATA',NS(m_Uuid=NS(AsString=lambda:'uuid'))))
  self.assertEqual(calls,[(('select',),{'identifiers':['uuid']})])
 def test_live_item_navigation_captures_only_the_current_scope(self):
  from signal_integrity_advisor_plugin.quick_ui import QuickSIPanel
  calls=[]
  live=NS(is_current=False)
  panel=NS(_analysis_board=object(),_live_scope=('board',('DATA','GND')),
           _live_result_stamp='stamp',workspace=NS(live_feedback=live),
           _navigate=lambda *args,**kwargs:calls.append((args,kwargs)))
  QuickSIPanel._navigate_route_items(panel,['uuid'])
  self.assertEqual(calls,[])
  live.is_current=True
  QuickSIPanel._navigate_route_items(panel,['uuid'])
  self.assertEqual(calls,[(('select',),{'identifiers':['uuid'],'live_expected':(('DATA','GND'),'stamp')})])
 def test_stale_navigation_does_not_apply_inputs(self):
  from signal_integrity_advisor_plugin.quick_ui import QuickSIPanel
  calls=[];panel=NS(_closed=False,_navigation_serial=1,_navigation_busy=True,_generation=4,_navigation_buttons=lambda:calls.append('buttons'))
  QuickSIPanel._navigation_finished(panel,1,3,'read',['uuid'],None)
  self.assertFalse(panel._navigation_busy);self.assertEqual(calls,['buttons'])
 def test_native_live_worker_disposes_result_if_editor_changed(self):
  from signal_integrity_advisor_plugin.quick_ui import QuickSIPanel
  calls=[]
  panel=NS(_closed=False,_job_serial=2,_generation=3,_busy=True,_native_revision=lambda:99,
           run_button=NS(Enable=lambda:None),cancel_button=NS(Disable=lambda:None),
           _finish_live=lambda *args:calls.append(args))
  result=object()
  QuickSIPanel._native_finished(panel,2,3,98,{},result,None,True)
  self.assertFalse(panel._busy)
  self.assertEqual(calls,[({},None,None,98)])
  QuickSIPanel._native_finished(panel,2,3,99,{},result,None,True)
  self.assertEqual(calls[-1],({},result,None,99))
 def test_native_editor_parent_allows_embedded_appconsole(self):
  from signal_integrity_advisor_plugin import native_live_ui

  class Window:
   pass

  class Frame(Window):
   pass

  embedded = NS()
  editor = Frame()
  child = Window()
  with (patch.object(native_live_ui.wx, 'GetApp', return_value=embedded),
        patch.object(native_live_ui.wx, 'Window', Window),
        patch.object(native_live_ui.wx, 'TopLevelWindow', Frame),
        patch.object(native_live_ui.wx, 'GetTopLevelParent', return_value=editor)):
   self.assertIsNone(native_live_ui._editor_parent(NS()))
   self.assertIs(native_live_ui._editor_parent(NS(GetParentWindow=lambda: editor)), editor)
   self.assertIs(native_live_ui._editor_parent(NS(GetParentWindow=lambda: child)), editor)
if __name__=='__main__':unittest.main()

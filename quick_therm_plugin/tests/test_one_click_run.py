"""Native Run request construction without downloads or board writes."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest


SCRIPT = r'''
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
import wx
from quick_therm_plugin.ui import QuickThermFrame
from quick_therm_plugin import setup_file
app=wx.App(False)
with patch.object(QuickThermFrame,'_inspect'):
    frame=QuickThermFrame(None,Path(sys.argv[1])/'quick_therm_plugin/examples/thermal-demo.kicad_pcb')
    try:
        frame.inventory={'component_references':['U1','U2'],
            'components':[{'reference':'U1'},{'reference':'U2'}],
            'thermal_stackup':{'available':False},'source_sha256':'a'*64}
        frame.therm_refs.Set(['U1','U2'])
        frame.therm_inputs.load(frame.inventory,{}, {'U1':{'power_w':.5}},[],{})
        frame._component_inputs_changed(frame.therm_inputs.export_state())
        frame.therm_model_enabled.SetValue(False)
        frame.therm_model_kind.SetSelection(2)
        frame.therm_auto_mesh.SetValue(False)
        frame.therm_dielectric_k.ChangeValue('.7')
        frame.therm_k.ChangeValue('')
        frame.therm_ambient.ChangeValue('')
        requests=[]
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert len(requests)==1,frame.therm_status.GetLabel()
        request=requests[-1]
        assert request['references']==['U1'],'Unknown U2 must not become zero power'
        assert request['board_power_only'] and request['ambient_c']==20
        assert request['thermal_network_settings']['mesh_mode']=='auto'
        assert request['thermal_network_settings']['board_k_w_mk']==.3
        assert frame.therm_dielectric_k.GetValue()=='.7','Edited materials must survive'
        assert frame.therm_model_kind.GetSelection()==0
        assert 'calculix_run' not in request,'Automatic runs must not need an external solver'
        # A reloaded supported stackup is reevaluated on the next Run.
        frame.inventory['thermal_stackup']['available']=True
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert requests[-1]['thermal_model_kind']=='multilayer'
        assert requests[-1]['thermal_network_settings']['dielectric_k_w_mk']==.7
        assert requests[-1]['step_display_references']==['U1']
        frame.therm_step_scope.SetSelection(1)
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert requests[-1]['load_step_models'] and requests[-1]['step_priority_references']==['U1']
        assert 'step_display_references' not in requests[-1]
        frame.therm_step_scope.SetSelection(0)
        # Explicit model/mesh actions leave automatic mode rather than being overwritten.
        frame.therm_auto_mesh.SetValue(False)
        frame._manual_mesh_changed(wx.CommandEvent(wx.EVT_CHECKBOX.typeId,frame.therm_auto_mesh.GetId()))
        assert not frame.therm_auto_setup.GetValue()
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert requests[-1]['thermal_network_settings']['mesh_mode']=='manual'
        frame._fixed_temperature_boundaries=[{'kind':'edge','target':'outer','temperature_c':21}]
        frame._step_packages={'U1':{'file':'C:/Projects/Example/pkg.step','sha256':'a'*64,
            'mesh_mm':.25,'contact_face':'min_z','contact_pad_number':'1',
            'conductivity_w_m_k':10.,'contact_r_k_per_w':.5}}
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert requests[-1]['thermal_network_settings']['fixed_temperature_boundaries']==frame._fixed_temperature_boundaries
        assert requests[-1]['thermal_network_settings']['step_component_models']==frame._step_packages
        # Old saved studies retain their advanced choices; new studies round-trip the flag.
        state=setup_file.capture(frame)
        assert state['controls']['flags']['therm_auto_setup'] is False
        del state['controls']['flags']['therm_auto_setup']
        migrated=setup_file.validate(frame,state)
        assert migrated['controls']['flags']['therm_auto_setup'] is False
        assert 'therm_auto_setup' not in state['controls']['flags'],'Validation must not mutate input'
        del migrated['controls']['choices']['therm_step_scope']
        migrated['controls']['flags']['therm_step_models']=False
        setup_file.restore(frame,setup_file.validate(frame,migrated))
        assert frame.therm_step_scope.GetSelection()==2,'Older unchecked STEP display restores as Off'
        frame.therm_step_scope.SetSelection(0)
        assert frame.therm_fixed_boundaries.GetLabel().endswith('(1)…')
        assert frame.therm_step_packages.GetLabel().endswith('(1)…')
        del state['data']['_fixed_temperature_boundaries'],state['data']['_step_packages']
        legacy=setup_file.validate(frame,state)
        assert legacy['data']['_fixed_temperature_boundaries']==[] and legacy['data']['_step_packages']=={}
        # An explicit scope with unknown power cannot be silently reduced.
        frame.therm_auto_setup.SetValue(True)
        frame.therm_inputs.model.set_included('U2',True)
        frame.therm_inputs._notify()
        count=len(requests)
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert len(requests)==count and 'U2' in frame.status.GetLabel()
        # Advanced physics cannot silently fall back to a different model.
        frame.inventory['thermal_stackup']['available']=False
        frame.therm_time_enabled.SetValue(True)
        with patch.object(frame,'_job',lambda request,*args:requests.append(request)):
            frame.on_quick_therm()
        assert len(requests)==count and 'saved physical stackup' in frame.status.GetLabel()

        analyzed=dict(components={'U1':{}},requested_references=['U1'],
                      coverage=dict(loaded=['U1'],missing=[]))
        all_parts=dict(components={'U1':{},'U2':{}},requested_references=None,
                       coverage=dict(loaded=['U1','U2'],missing=[]))
        bundle={'source_sha256':'a'*64,'thermal_network':{'model':'existing'},
                'board_thermal_view':{'component_models':analyzed,
                                      'components':[{'reference':'U1','in_scope':True},{'reference':'U2'}]}}
        frame.thermal_bundle=bundle
        frame._thermal_solve_summary='Solved'
        revision=frame._input_revision
        def perform(operation,callback,message,*,display_only):
            assert display_only
            callback(operation())
        with patch('quick_therm_plugin.component_models.load_component_models',return_value=all_parts) as load, \
             patch.object(frame,'_task',side_effect=perform),patch.object(frame,'_draw_thermal') as draw:
            for index, expected in ((1,{'U1','U2'}),(0,{'U1'}),(2,set()),(1,{'U1','U2'})):
                frame.therm_step_scope.SetSelection(index)
                frame._thermal_step_scope_changed()
                shown=frame._display_view().get('component_models',{}).get('components',{})
                assert set(shown)==expected, (index,shown)
            assert load.call_count==1 and load.call_args.kwargs==dict(references=None,priority_references=['U1'])
            assert draw.call_count==4
        assert frame.thermal_bundle is bundle and frame._input_revision==revision
        assert frame.thermal_bundle['thermal_network']=={'model':'existing'}
        assert frame.thermal_bundle['board_thermal_view']['component_models'] is all_parts

        frame.thermal_bundle['board_thermal_view']['component_models']=analyzed
        before_analytics=frame.therm_analytics.GetLabel()
        queued=[]
        with patch('quick_therm_plugin.component_models.load_component_models',return_value=all_parts), \
             patch('quick_therm_plugin.ui.threading.Thread',side_effect=lambda **kw:SimpleNamespace(start=kw['target'])), \
             patch('quick_therm_plugin.ui.wx.CallAfter',side_effect=lambda fn,*args:queued.append((fn,args))):
            frame._thermal_step_scope_changed()
        assert frame._busy and len(queued)==1
        frame._input_revision+=1
        deliver,args=queued.pop()
        deliver(*args)
        assert not frame._busy and 'stale result' in frame.status.GetLabel()
        assert frame.therm_analytics.GetLabel()==before_analytics
        assert frame.thermal_bundle['board_thermal_view']['component_models'] is analyzed
    finally:
        frame.Destroy();app.Yield()
print('Native one-click Run checks passed')
'''


class OneClickRunTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('wx'), 'wxPython required')
    def test_automatic_run_and_advanced_study_safeguards(self):
        root=Path(__file__).resolve().parents[2]
        result=subprocess.run([sys.executable,'-B','-c',SCRIPT,str(root)],
            stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
        self.assertIn('Native one-click Run checks passed',result.stdout)

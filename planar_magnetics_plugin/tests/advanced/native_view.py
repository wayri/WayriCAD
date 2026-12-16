import sys,wx
sys.path.insert(0,sys.argv[1])
from plugins.ui import Window
from plugins.design import preset
from plugins.study import study
app=wx.App(False)
app.SetAssertMode(wx.APP_ASSERT_EXCEPTION)
errors=[]
def hook(*args):
 errors.append(str(args[1]))
 print("ERROR",args[1])
 app.ExitMainLoop()
sys.excepthook=hook
w=Window()
w.Show()
w.load(preset(17))
state=[]
def poll():
 if w.busy or w.timer.IsRunning():
  wx.CallLater(50,poll)
  return
 i=len(state)
 print(i,w.results.Value[:55],w.scope.IsShown(),flush=True)
 assert w.export.Enabled
 if i==0:
  assert w.view.IsShown() and w.left.Selection==3
  v=w.view
  v.Refresh()
  v.Update()
  k,r=v.tags[0]
  def mouse(kind,x,y):
   e=wx.MouseEvent(kind)
   e.SetPosition(wx.Point(x,y))
   return e
  v.motion(mouse(wx.wxEVT_MOTION,22,r.y+8))
  assert v.hit==k
  e=mouse(wx.wxEVT_MOUSEWHEEL,400,200)
  e.WheelRotation=120
  v.wheel(e)
  assert v.zoom>1
  for key in ["Top","Side","Stack","Fit"]:
   v.camera(key)
   v.Update()
  yaw=v.yaw
  for kind in [wx.wxEVT_LEFT_DOWN,wx.wxEVT_MIDDLE_DOWN]:
   v.down(mouse(kind,300,250))
   v.motion(mouse(wx.wxEVT_MOTION,340,270))
   v.up(mouse(wx.wxEVT_LEFT_UP,340,270))
  assert v.yaw!=yaw and v.pan[0]==40
  v.Update()
  v.down(mouse(wx.wxEVT_LEFT_DOWN,22,r.y+8))
  v.up(mouse(wx.wxEVT_LEFT_UP,22,r.y+8))
  assert v.data[2]==k
  w.pick_layer(None)
  assert v.data[2] is None
  for flag in [True,False]:
   w.focus_button.Value=flag
   w.focus_workspace(None)
   assert w.left.IsShown()!=flag
  w.selector.Selection=len(w.keys)
  w.show_layer()
 elif i==1:
  assert w.scope.IsShown()
  w.link_fields["mV"].Value="0.1"
 elif i==2:
  assert w.link_result["source_mV"]==.1
  w.load(preset(18))
 elif i==3:
  w.link_fields["layers"].Value="2,1,3"
 elif i==4:
  assert w.link_result["layers"]==[2,1,3]
  w.selector.Selection=1
  w.show_layer()
 elif i==5:
  w.load(preset(12))
 else:
  assert w.pulse_result
  state.append(i)
  app.ExitMainLoop()
  return
 state.append(i)
 wx.CallLater(120,poll)
wx.CallAfter(poll)
wx.CallLater(20000,app.ExitMainLoop)
app.MainLoop()
assert not errors and len(state)==7
w.Destroy()

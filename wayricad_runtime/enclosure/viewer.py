import wx
from pathlib import Path
import tempfile

def viewer(parent,html,title="Quick Magnetics · 3D cooling"):
    import wx.html2 as web
    frame=wx.Frame(parent,title=title,size=(1050,730))
    width,height=wx.GetClientDisplayRect().GetSize()
    frame.SetSize((min(frame.FromDIP(1320),int(width*.94)),min(frame.FromDIP(860),int(height*.92))))
    frame.CentreOnParent()
    frame.folder=tempfile.TemporaryDirectory(prefix="qm-")
    file=Path(frame.folder.name)/"cooling.html"
    file.write_text(html,encoding="utf-8")
    url=file.as_uri()
    backend=web.WebViewBackendEdge if wx.Platform=="__WXMSW__" else web.WebViewBackendDefault
    if not web.WebView.IsBackendAvailable(backend):
        wx.StaticText(frame,label="Open the exported HTML report in a WebGL 2 browser. Use File to save the report.")
        frame.Show()
        wx.LaunchDefaultBrowser(url)
        return frame
    from wayricad_runtime.local_webview import new_webview
    view=new_webview(frame,backend=backend)
    frame.browser=view
    view.Bind(web.EVT_WEBVIEW_NAVIGATING,lambda e:e.Skip() if e.GetURL() in (url,"about:blank") else e.Veto())
    view.Bind(web.EVT_WEBVIEW_NEWWINDOW,lambda e:e.Veto())
    frame.Show()
    view.LoadURL(url)
    return frame

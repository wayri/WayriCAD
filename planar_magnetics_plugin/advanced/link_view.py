"""Coreless geometry and signal panels, native wx only."""
import wx
import math

COLORS=["#41dec3","#fbbc57","#74b5ff","#fb8099","#d9a2ff","#b1db63"]


def graph(dc,link,w,h):
    if w<200 or h<165:
        return
    dc.SetTextForeground("#17334b")
    dc.DrawText("Pulse response (mV)   /   Gain (dB)",12,6)
    rows=link["outputs"]
    for i,key in enumerate(("pulse_mV","gain_dB")):
        upper=max(max(a[key]) for a in rows)
        lower=min(min(a[key]) for a in rows)
        def y(v):
            return top+round(height*(upper-v)/max(1e-30,upper-lower))
        top=38+i*(h-38)//2
        height=(h-38)//2-36
        dc.SetPen(wx.Pen("#bacad2"))
        dc.DrawRectangle(73,top,w-90,height)
        for v in (lower,upper):
            dc.DrawText(f"{v:.3g}",5,y(v)-8)
        if lower<0<upper:
            dc.DrawLine(73,y(0),w-17,y(0))
        for j,row in enumerate(rows):
            rgb=wx.Colour(COLORS[j+1])
            color=wx.Colour(*(int(x*.64) for x in rgb.Get()[:3]))
            dc.SetPen(wx.Pen(color,2))
            if not i and w>510:
                dc.SetTextForeground(color)
                dc.DrawText(row["name"],w-52*(len(rows)-j),6)
                dc.SetTextForeground("#17334b")
            values=row[key]
            dc.DrawLines([(73+round(k*(w-90)/(len(values)-1)),y(v)) for k,v in enumerate(values)])
        label=f'0 – {link["period_ns"]:.4g} ns' if not i else f'Log sweep   {link["sweep_Hz"][0]:.3g} – {link["sweep_Hz"][-1]:.3g} Hz'
        dc.DrawText(label,76,top+height+1)

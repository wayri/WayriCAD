"""Native, keyboard-accessible wxWidgets workflow shared with KiCad."""
import json
import tempfile
import threading
from copy import deepcopy
from pathlib import Path

import wx
import wx.grid as grid
import wx.html

from .config import load, mount_defaults, save, validate
from .findings import finish
from .report import export
from .runner import run
from .runtime import Cancelled, discover
from .viewer import Scene
from .measurement_service import MeasurementSession
from .inspection_state import measurement_text
from .part_inspector import PartInspector
from .editor_link import finding_footprints, locate_report, board_inventory
from wayricad_runtime.context import LaunchContext
from wayricad_runtime.editor_refresh import RevisionState, source_stamp
from .review import filtered_findings, finding_details, review_summary
from wayricad_runtime.layout import install_accessibility, relayout, fit_to_display

INK, MUTED, BG, TEAL = '#243444', '#5c7180', '#f7fafc', '#267269'


def theme_palette(dark):
    """Keep wx-owned surfaces and custom labels in one OS appearance."""
    return ('#eef5f8', '#bacbd4', '#1d252d', '#68d0c0') if dark else (
        '#243444', '#5c7180', '#f7fafc', '#267269')


def label(parent, text, size=11, bold=False, color=None):
    widget = wx.StaticText(parent, label=text)
    font = widget.GetFont()
    font.SetPointSize(size)
    if bold:
        font.SetWeight(wx.FONTWEIGHT_BOLD)
    widget.SetFont(font)
    widget.SetForegroundColour(INK if color is None else color)
    return widget


def button(parent, text, action):
    widget = wx.Button(parent, label=text)
    widget.Bind(wx.EVT_BUTTON, action)
    return widget


class NozzleProfilePreview(wx.Panel):
    """Live, dimensioned side view of the conservative PnP nozzle envelope."""
    def __init__(self, parent):
        super().__init__(parent, style=wx.BORDER_SIMPLE)
        self.SetMinSize((-1, 154))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.values = (1.5, 1.5, 0.0, 15.0)
        self.Bind(wx.EVT_PAINT, self.paint)

    def set_profile(self, tip, head, setback, travel):
        self.values = tuple(float(value) for value in (tip, head, setback, travel))
        self.Refresh()

    def paint(self, _event):
        dc = wx.AutoBufferedPaintDC(self)
        self.draw(dc, *self.GetClientSize())

    def draw(self, dc, width, height):
        dc.SetBackground(wx.Brush(BG));dc.Clear()
        if width < 200 or height < 100:return
        tip, head, setback, travel = self.values
        dark = wx.SystemSettings.GetAppearance().IsDark()
        copper = '#d59a53' if dark else '#9a682e'
        nozzle = '#68d0c0' if dark else '#177f83'
        outline = '#a9c1ce' if dark else '#426073'
        centre = min(width * .38, 230)
        pickup_y = height - 32
        top_y = 25
        span = max(1.0, travel)
        setback_y = pickup_y - (pickup_y-top_y)*min(1.0,setback/span)
        radius_scale = min(16.0, (width*.24)/max(1.0,head,tip))
        tip_px = max(3,tip*radius_scale)
        head_px = max(tip_px,head*radius_scale)
        dc.SetPen(wx.Pen(outline,1,wx.PENSTYLE_DOT))
        dc.DrawLine(round(centre),top_y-7,round(centre),pickup_y+8)
        dc.SetPen(wx.Pen(copper,2));dc.DrawLine(20,pickup_y,width-18,pickup_y)
        dc.SetTextForeground(copper);dc.DrawText('Component pickup plane',20,pickup_y+4)
        dc.SetPen(wx.Pen(nozzle,2));dc.SetBrush(wx.Brush(nozzle))
        if setback_y>top_y:
            dc.DrawRectangle(round(centre-head_px),top_y,round(2*head_px),round(setback_y-top_y))
        dc.DrawRectangle(round(centre-tip_px),round(setback_y),round(2*tip_px),round(pickup_y-setback_y))
        dc.SetTextForeground(INK)
        x = round(width*.63)
        for offset, line in enumerate((f'Tip Ø {2*tip:g} mm', f'Head Ø {2*head:g} mm',
                                       f'Head setback {setback:g} mm', f'Access travel {travel:g} mm')):
            dc.DrawText(line,x,20+offset*26)
        dc.SetPen(wx.Pen(outline,1))
        dc.DrawLine(round(centre-head_px),top_y-3,round(centre+head_px),top_y-3)
        dc.DrawLine(round(centre-tip_px),pickup_y-8,round(centre+tip_px),pickup_y-8)


class SectionProfile(wx.Panel):
    """Draw exact FreeCAD section-edge polylines for one selected finding."""
    def __init__(self,parent,section):
        super().__init__(parent,style=wx.BORDER_SIMPLE)
        self.section=section
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize((420,320))
        self.Bind(wx.EVT_PAINT,self.paint)

    def paint(self,event):
        dc=wx.AutoBufferedPaintDC(self)
        dark=wx.SystemSettings.GetAppearance().IsDark()
        dc.SetBackground(wx.Brush('#1d252d' if dark else '#ffffff'));dc.Clear()
        curves=self.section.get('curves',[])
        if not curves:
            dc.SetTextForeground('#bacbd4' if dark else '#243444')
            dc.DrawText(self.section.get('error') or 'No solid intersects this exact plane.',16,16)
            return
        points=[point for curve in curves for point in curve['points']]
        width,height=self.GetClientSize()
        lo=[min(point[i] for point in points) for i in range(2)]
        hi=[max(point[i] for point in points) for i in range(2)]
        scale=min((width-64)/max(hi[0]-lo[0],0.1),(height-64)/max(hi[1]-lo[1],0.1))
        def project(point):
            return (round(32+(point[0]-lo[0])*scale),round(height-32-(point[1]-lo[1])*scale))
        for curve in curves:
            dc.SetPen(wx.Pen('#2d9e95' if curve['ref']=='A' else '#d28b42',2))
            coords=[project(point) for point in curve['points']]
            if len(coords)>1:dc.DrawLines(coords)
        dc.SetTextForeground('#bacbd4' if dark else '#243444')
        dc.DrawText('Current board',16,8)
        dc.DrawText('Comparison board',130,8)
        dc.DrawText('Scale: %.2f px/mm' % scale,16,height-22)


class Window(wx.Frame):
    def __init__(self, board_path=None, rules_path=None, live_board=None, snapshot_of=None, historical=False):
        global INK, MUTED, BG, TEAL
        INK, MUTED, BG, TEAL = theme_palette(wx.SystemSettings.GetAppearance().IsDark())
        super().__init__(None, title='WayriCAD Mechanical Check — Board validation', size=(1160, 820))
        self.SetMinSize((760, 520))
        self.SetBackgroundColour(BG)
        icon=Path(__file__).resolve().parents[2]/'resources/icon-24.png'
        if icon.exists():self.SetIcon(wx.Icon(str(icon),wx.BITMAP_TYPE_PNG))
        self.config = load(rules_path)
        self.rules_path = rules_path
        self.origin = LaunchContext.capture()
        self.locating = False
        self.source_state = None
        self.reading_inventory = False
        self.inventory_error = False
        self.run_stamp = None
        self.mount_ids = {}
        self.live_board = live_board
        self.snapshot_of = snapshot_of
        self.board_path = str(board_path or (live_board.GetFileName() if live_board else ''))
        self.result = None
        self.running = False
        self._closing=False;self.live_temp=None
        self.measurement_session=None;self.measuring=False
        self.part_inspector=None
        self.measure_cancel=threading.Event();self.measure_generation=0
        self.cancel = threading.Event()
        self.mount_rows = []
        self.filtered = []
        self.step = 0
        root = wx.Panel(self);root.SetBackgroundColour(BG)
        layout = wx.BoxSizer(wx.VERTICAL)
        navigation = wx.BoxSizer(wx.HORIZONTAL)
        navigation.Add(label(root, 'Mechanical Check', 12, True), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 18)
        self.nav_buttons=[]
        for i, title in enumerate(['Board', 'Rules', 'Run', 'Review', 'Report']):
            control=button(root,title,lambda e,n=i:self.show_step(n))
            navigation.Add(control,0,wx.RIGHT,5)
            self.nav_buttons.append(control)
        navigation.AddStretchSpacer()
        navigation.Add(button(root,'Help',self.help))
        layout.Add(navigation,0,wx.EXPAND|wx.ALL,12)
        content=wx.Panel(root);content.SetBackgroundColour(BG)
        vertical=wx.BoxSizer(wx.VERTICAL)
        header=wx.BoxSizer(wx.HORIZONTAL)
        self.heading=label(content,'Board',14,True)
        header.Add(self.heading,1,wx.ALIGN_CENTER_VERTICAL)
        header.Add(label(content,'Saved board · millimetres',10,False,MUTED),0,wx.ALIGN_CENTER_VERTICAL)
        vertical.Add(header,0,wx.EXPAND|wx.ALL,12)
        self.book=wx.Simplebook(content)
        self.pages=[]
        for index in range(5):
            page=(wx.Panel(self.book) if index==3 else
                  wx.ScrolledWindow(self.book,style=wx.VSCROLL|wx.HSCROLL))
            if index!=3:page.SetScrollRate(8,12);page.SetMinSize((1,1))
            page.SetBackgroundColour(BG)
            self.book.AddPage(page,'')
            self.pages.append(page)
        self.board_page()
        self.rules_page()
        self.run_page()
        self.review_page()
        self.report_page()
        vertical.Add(self.book,1,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        footer=wx.BoxSizer(wx.HORIZONTAL)
        self.status=label(content,'Checks the saved file. Save PCB edits before running.',10,False,MUTED)
        self.status.SetMinSize((1,-1))
        self.status.SetWindowStyleFlag(self.status.GetWindowStyleFlag()|wx.ST_ELLIPSIZE_END)
        footer.Add(self.status,1,wx.ALIGN_CENTER_VERTICAL)
        self.back=button(content,'Back',lambda e:self.show_step(max(0,self.step-1)))
        self.next=button(content,'Continue',lambda e:self.show_step(min(4,self.step+1)))
        footer.Add(self.back,0,wx.RIGHT,10)
        footer.Add(self.next)
        vertical.Add(footer,0,wx.EXPAND|wx.ALL,12)
        content.SetSizer(vertical)
        layout.Add(content,1,wx.EXPAND)
        root.SetSizer(layout)
        self.Bind(wx.EVT_CLOSE,self.close)
        self.load_board()
        if live_board is None and not snapshot_of and not historical:
            self.source_state = RevisionState(self.input_stamp())
            self.source_timer = wx.Timer(self)
            self.Bind(wx.EVT_TIMER, self.poll_inputs, self.source_timer)
            self.source_timer.Start(600)
        if snapshot_of:
            self.file.Disable()
            self.status.SetLabel('IPC snapshot captured at launch — reopen WayriCAD Mechanical Check after editing the PCB')
        self.show_step(0)
        self.Centre()
        install_accessibility(self)
        self.Bind(wx.EVT_CHAR_HOOK,self.review_shortcuts)

    def board_page(self):
        p=self.pages[0]; s=wx.BoxSizer(wx.VERTICAL)
        s.Add(label(p,'Choose the saved board to check.',12,True),0,wx.BOTTOM,12)
        s.Add(label(p,'Read-only review of the saved PCB. Missing geometry stays unchecked.',11,False,MUTED),0,wx.BOTTOM,14)
        s.Add(label(p,'BOARD FILE',9,True,MUTED),0,wx.BOTTOM,8)
        self.file=wx.FilePickerCtrl(p,path=self.board_path,message='Choose a KiCad board',wildcard='KiCad board (*.kicad_pcb)|*.kicad_pcb',style=wx.FLP_OPEN|wx.FLP_FILE_MUST_EXIST|wx.FLP_USE_TEXTCTRL)
        self.file.Enable(self.live_board is None)
        self.file.Bind(wx.EVT_FILEPICKER_CHANGED,lambda e:self.load_board())
        s.Add(self.file,0,wx.EXPAND|wx.BOTTOM,14)
        self.mode=wx.Choice(p,choices=['Quick 2D footprint screen (no FreeCAD)', 'Exact 3D solids (FreeCAD)'])
        self.mode.SetSelection(0 if self.config['mode']=='quick2d' else 1)
        self.mode.Bind(wx.EVT_CHOICE,self.mode_changed)
        s.Add(self.mode,0,wx.EXPAND|wx.BOTTOM,6)
        self.mode_description=label(p,'',10,False,MUTED)
        s.Add(self.mode_description,0,wx.EXPAND|wx.BOTTOM,14)
        self.mode_changed()
        page=p;outer=s
        self.comparison_options=wx.CollapsiblePane(page,label='Compare another board (exact 3D)',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        outer.Add(self.comparison_options,0,wx.EXPAND|wx.BOTTOM,12)
        p=self.comparison_options.GetPane();s=wx.BoxSizer(wx.VERTICAL)
        self.comparison_file=wx.FilePickerCtrl(p,path=(self.config['comparison_board'] or {}).get('path',''),
            message='Choose another KiCad board',wildcard='KiCad board (*.kicad_pcb)|*.kicad_pcb',
            style=wx.FLP_OPEN|wx.FLP_FILE_MUST_EXIST|wx.FLP_USE_TEXTCTRL)
        self.comparison_file.Bind(wx.EVT_FILEPICKER_CHANGED,lambda e:self.load_board())
        s.Add(self.comparison_file,0,wx.EXPAND|wx.BOTTOM,6)
        placement=wx.BoxSizer(wx.HORIZONTAL)
        self.comparison_position={}
        saved=(self.config['comparison_board'] or {}).get('translation_mm',[0,0,0])
        for index,axis in enumerate('XYZ'):
            placement.Add(label(p,axis+' (mm)'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4)
            control=wx.SpinCtrlDouble(p,min=-100000,max=100000,inc=1,initial=saved[index]);control.SetDigits(3)
            placement.Add(control,1,wx.RIGHT,10)
            self.comparison_position[axis]=control
        placement.Add(label(p,'Z rotation (°)'),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4)
        self.comparison_rotation=wx.SpinCtrlDouble(p,min=-360,max=360,inc=5,
            initial=(self.config['comparison_board'] or {}).get('rotation_deg',0));self.comparison_rotation.SetDigits(2)
        placement.Add(self.comparison_rotation,1)
        s.Add(placement,0,wx.EXPAND|wx.BOTTOM,8)
        s.Add(label(p,'Position relative to the current board’s KiCad STEP export origin. Save both boards before checking.',10,False,MUTED),0,wx.BOTTOM,14)
        p.SetSizer(s);self.comparison_options.Collapse(not bool(self.config['comparison_board']))
        p=page;s=outer
        form=wx.FlexGridSizer(cols=2,hgap=18,vgap=14);form.AddGrowableCol(1)
        self.project=wx.TextCtrl(p,value=self.config['project_name'])
        self.revision=wx.TextCtrl(p,value=self.config['project_revision'])
        self.reviewer=wx.TextCtrl(p,value=self.config['reviewer'])
        for title,control in [('Project name',self.project),('Revision / build',self.revision),('Reviewer',self.reviewer)]:
            form.Add(label(p,title),0,wx.ALIGN_CENTER_VERTICAL);form.Add(control,1,wx.EXPAND)
        s.Add(form,0,wx.EXPAND|wx.BOTTOM,25)
        self.board_stats=label(p,'Choose a board to inspect its model inventory.',12,True)
        s.Add(self.board_stats,0,wx.BOTTOM,18)
        s.AddStretchSpacer()
        s.Add(label(p,'Missing STEP models are reported as coverage gaps. They never count as a pass.',10,False,TEAL),0,wx.BOTTOM,20)
        p.SetSizer(s)

    def mode_changed(self,event=None):
        if self.mode.GetSelection()==0:
            message='Fast footprint envelopes only. Heights, enclosure fit and exact collisions remain unchecked.'
        elif discover()['freecad_python']:
            message='STEP solid inspection. Save PCB changes before running; missing models remain coverage gaps.'
        else:
            message='Exact 3D needs FreeCAD Python. Open Help for setup, or choose Quick 2D for an envelope screen.'
        self.mode_description.SetLabel(message)

    def rules_page(self):
        p=self.pages[1]; s=wx.BoxSizer(wx.VERTICAL)
        s.Add(label(p,'Set the physical limits for this assembly.',14,True),0,wx.BOTTOM,14)
        s.Add(label(p,'Global board limits',12,True),0,wx.BOTTOM,8)
        fields=wx.FlexGridSizer(cols=4,vgap=10,hgap=14);fields.AddGrowableCol(1);fields.AddGrowableCol(3)
        self.numbers={}
        for title,key in [('Max top height','top_height_mm'),('Max bottom height','bottom_height_mm'),
                          ('3D clearance','clearance_mm'),('Proximity warning','proximity_warning_mm')]:
            control=wx.SpinCtrlDouble(p,min=0,max=10000,inc=.1,initial=self.config.get(key,0));control.SetDigits(3)
            fields.Add(label(p,title+' (mm)'),0,wx.ALIGN_CENTER_VERTICAL);fields.Add(control,1,wx.EXPAND)
            self.numbers[key]=control
        s.Add(fields,0,wx.EXPAND|wx.BOTTOM,8)
        s.Add(label(p,'Height is measured outward from each PCB face, including opposite-side protrusions.\nProximity warning: 0 = off. Quick 2D checks footprint gaps; heights require 3D models.',10,False,MUTED),0,wx.BOTTOM,14)
        page=p;outer=s
        self.hardware_options=wx.CollapsiblePane(page,label='Hardware, nozzle and section options',style=wx.CP_DEFAULT_STYLE|wx.CP_NO_TLW_RESIZE)
        outer.Add(self.hardware_options,0,wx.EXPAND|wx.BOTTOM,12)
        p=self.hardware_options.GetPane();s=wx.BoxSizer(wx.VERTICAL)
        fields=wx.FlexGridSizer(cols=4,vgap=10,hgap=14);fields.AddGrowableCol(1);fields.AddGrowableCol(3)
        for title,key in [('Horizontal allowance','xy_clearance_mm'),('Vertical allowance','z_clearance_mm'),('PnP tip radius','nozzle_radius_mm'),('Hardware clearance','screw_clearance_mm'),('PnP head radius','nozzle_head_radius_mm'),('PnP head setback','nozzle_head_setback_mm'),('Nozzle travel','nozzle_travel_mm')]:
            control=wx.SpinCtrlDouble(p,min=0,max=10000,inc=.1,initial=self.config[key]);control.SetDigits(3)
            fields.Add(label(p,title+' (mm)'),0,wx.ALIGN_CENTER_VERTICAL);fields.Add(control,1,wx.EXPAND)
            self.numbers[key]=control
        s.Add(fields,0,wx.EXPAND|wx.BOTTOM,14)
        section_row=wx.BoxSizer(wx.HORIZONTAL)
        section_row.Add(label(p,'Custom section normal',10,True),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,12)
        self.section_normal_inputs={}
        for axis,value in zip('XYZ',self.config['section_normal']):
            section_row.Add(label(p,axis),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4)
            control=wx.SpinCtrlDouble(p,min=-1000,max=1000,inc=.1,initial=value);control.SetDigits(3)
            section_row.Add(control,1,wx.RIGHT,9)
            self.section_normal_inputs[axis]=control
        s.Add(section_row,0,wx.EXPAND|wx.BOTTOM,5)
        s.Add(label(p,'The custom plane cuts through each selected contact or close approach; X/Y/Z sections are always generated too.',10,False,MUTED),0,wx.BOTTOM,12)
        self.nozzle_preview=NozzleProfilePreview(p)
        s.Add(self.nozzle_preview,0,wx.EXPAND|wx.BOTTOM,8)
        s.Add(label(p,'PnP nozzle: vertical circular tip and wider head. The diagram is a screening envelope; confirm actual tooling and pickup offset with the assembler.',10,False,MUTED),0,wx.BOTTOM,12)
        for key in ('nozzle_radius_mm','nozzle_head_radius_mm','nozzle_head_setback_mm','nozzle_travel_mm'):
            self.numbers[key].Bind(wx.EVT_SPINCTRLDOUBLE,self.refresh_nozzle)
            self.numbers[key].Bind(wx.EVT_TEXT,self.refresh_nozzle)
        self.refresh_nozzle()
        self.dnp=wx.CheckBox(p,label='Include components marked Do Not Populate')
        self.dnp.SetValue(self.config['include_dnp']);s.Add(self.dnp,0,wx.BOTTOM,16)
        s.Add(label(p,'Mounting intent',13,True),0,wx.BOTTOM,5)
        s.Add(label(p,'Confirm each hole. Dimensions below describe your actual hardware, not a certified screw standard.',10,False,MUTED),0,wx.BOTTOM,10)
        self.mount_grid=grid.Grid(p)
        self.mount_grid.CreateGrid(0,9)
        for i,title in enumerate(['Ref','Actual','Required','Side','Head Ø','Washer Ø','Height','Shaft Ø','Tool R']):
            self.mount_grid.SetColLabelValue(i,title)
            self.mount_grid.SetColSize(i,90 if i!=2 else 112)
        self.mount_grid.SetRowLabelSize(0)
        if wx.SystemSettings.GetAppearance().IsDark():
            self.mount_grid.SetDefaultCellBackgroundColour('#202a32')
            self.mount_grid.SetDefaultCellTextColour(INK)
            self.mount_grid.SetLabelBackgroundColour('#28343d')
            self.mount_grid.SetLabelTextColour(INK)
            self.mount_grid.SetGridLineColour('#465865')
        self.mount_grid.SetMinSize((-1,220))
        s.Add(self.mount_grid,0,wx.EXPAND|wx.BOTTOM,12)
        p.SetSizer(s);p=page;s=outer
        actions=wx.BoxSizer(wx.HORIZONTAL)
        for title,fn in [('Load rules…',self.import_rules),('Save rules…',self.save_rules),('Zones / enclosure / advanced…',self.advanced)]:
            actions.Add(button(p,title,fn),0,wx.RIGHT,8)
        s.Add(actions,0,wx.BOTTOM,10)
        p.SetSizer(s)

    def run_page(self):
        p=self.pages[2];s=wx.BoxSizer(wx.VERTICAL)
        s.Add(label(p,'A complete mechanical review, with traceable evidence.',15,True),0,wx.TOP|wx.BOTTOM,18)
        for title,desc in [('01   Model coverage','Resolve STEP files and preserve KiCad placement, rotations and board side.'),('02   Physical fit','Measure solid interference, clearances, height limits and PCB penetration.'),('03   Hardware & assembly','Review plating intent, screw envelopes, nearby pads and nozzle access.')]:
            s.Add(label(p,title,13,True),0,wx.TOP,22);s.Add(label(p,desc,11,False,MUTED),0,wx.TOP,7)
        self.progress=wx.Gauge(p,range=100)
        s.Add(self.progress,0,wx.EXPAND|wx.TOP,30)
        self.progress_text=label(p,'Ready when you are.',11,False,TEAL);s.Add(self.progress_text,0,wx.TOP,12)
        row=wx.BoxSizer(wx.HORIZONTAL)
        self.run_button=button(p,'Run selected check',self.start)
        self.run_button.SetMinSize((200,44))
        self.cancel_button=button(p,'Cancel',lambda e:self.cancel.set());self.cancel_button.Disable()
        row.Add(self.run_button,0,wx.RIGHT,12);row.Add(self.cancel_button,0,wx.ALIGN_CENTER_VERTICAL)
        s.Add(row,0,wx.TOP,24);s.AddStretchSpacer()
        p.SetSizer(s)

    def review_page(self):
        p=self.pages[3];s=wx.BoxSizer(wx.VERTICAL)
        toolbar=wx.WrapSizer(wx.HORIZONTAL,wx.REMOVE_LEADING_SPACES)
        self.geometry_mode=label(p,'No geometry loaded',10,True)
        s.Add(self.geometry_mode,0,wx.EXPAND|wx.BOTTOM,4)
        self.view_3d=button(p,'Load 3D models',self.show_3d)
        self.view_3d.SetToolTip('Load exact STEP solids using KiCad and FreeCAD. Quick 2D envelopes do not establish height or solid interference.')
        toolbar.Add(self.view_3d,0,wx.RIGHT|wx.BOTTOM,5)
        for name,title in [('top','Top'),('bottom','Bottom'),('side','Side')]:
            toolbar.Add(button(p,title,lambda e,n=name:self.view(n)),0,wx.RIGHT|wx.BOTTOM,5)
        toolbar.Add(button(p,'Fit board',self.fit_board),0,wx.RIGHT|wx.BOTTOM,5)
        self.focus_button=button(p,'Focus finding',self.focus_finding)
        self.focus_button.SetToolTip('Center the selected conflict region or measured closest approach. Double-click a finding for the same action.')
        toolbar.Add(self.focus_button,0,wx.RIGHT|wx.BOTTOM,5)
        self.isolate_button=wx.ToggleButton(p,label='Isolate parts')
        self.isolate_button.Bind(wx.EVT_TOGGLEBUTTON,self.toggle_isolation)
        toolbar.Add(self.isolate_button,0,wx.RIGHT|wx.BOTTOM,5)
        self.sidebar_button=wx.ToggleButton(p,label='Findings / tools');self.sidebar_button.SetValue(True)
        self.sidebar_button.SetToolTip('Hide the review sidebar to give the board the full viewport.')
        self.sidebar_button.Bind(wx.EVT_TOGGLEBUTTON,self.toggle_review_sidebar)
        toolbar.Add(self.sidebar_button,0,wx.BOTTOM,5)
        s.Add(toolbar,0,wx.EXPAND)
        self.review_split=split=wx.SplitterWindow(p,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.review_canvas=left=wx.Panel(split);left.SetBackgroundColour(BG);ls=wx.BoxSizer(wx.VERTICAL)
        self.scene=Scene(left);ls.Add(self.scene,1,wx.EXPAND);left.SetSizer(ls)
        self.review_sidebar=right=wx.Panel(split);right.SetBackgroundColour(BG);rs=wx.BoxSizer(wx.VERTICAL)
        self.summary=label(right,'Run validation to see findings.',10,True)
        self.summary.SetMinSize((1,-1))
        rs.Add(self.summary,0,wx.EXPAND|wx.BOTTOM,6)
        self.review_tabs=tabs=wx.Notebook(right)
        findings=wx.Panel(tabs);findings.SetBackgroundColour(BG);fs=wx.BoxSizer(wx.VERTICAL)
        self.search=wx.SearchCtrl(findings,style=wx.TE_PROCESS_ENTER);self.search.SetDescriptiveText('Search parts, rules or findings')
        self.search.ShowCancelButton(True);self.search.Bind(wx.EVT_TEXT,self.filter_findings)
        self.search.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN,lambda e:self.search.SetValue(''))
        fs.Add(self.search,0,wx.EXPAND|wx.BOTTOM,5)
        filters=wx.BoxSizer(wx.HORIZONTAL)
        self.severity=wx.Choice(findings,choices=['All','Errors','Warnings','Waived','Open']);self.severity.SetSelection(0)
        self.sort_findings=wx.Choice(findings,choices=['Priority','Parts','Rule']);self.sort_findings.SetSelection(0)
        self.severity.SetToolTip('Errors and Warnings show open findings. Waived findings remain available separately.')
        self.sort_findings.SetToolTip('Sort findings by priority, affected references or rule.')
        for control in (self.severity,self.sort_findings):
            control.Bind(wx.EVT_CHOICE,self.filter_findings);filters.Add(control,1,wx.RIGHT,4)
        fs.Add(filters,0,wx.EXPAND|wx.BOTTOM,5)
        nav=wx.BoxSizer(wx.HORIZONTAL)
        self.previous_finding=button(findings,'Previous',lambda e:self.move_finding(-1))
        self.next_finding=button(findings,'Next',lambda e:self.move_finding(1))
        nav.Add(self.previous_finding,0,wx.RIGHT,4);nav.Add(self.next_finding,0,wx.RIGHT,4)
        self.finding_count=label(findings,'0 visible',9,False,MUTED);nav.Add(self.finding_count,1,wx.ALIGN_CENTER_VERTICAL)
        fs.Add(nav,0,wx.EXPAND|wx.BOTTOM,5)
        self.finding_split=wx.SplitterWindow(findings,style=wx.SP_LIVE_UPDATE|wx.SP_3D)
        self.list=wx.ListCtrl(self.finding_split,style=wx.LC_REPORT|wx.LC_SINGLE_SEL)
        self.list.SetBackgroundColour(BG);self.list.SetForegroundColour(INK)
        for i,(title,width) in enumerate([('Level',65),('Parts',90),('Finding',280)]):self.list.InsertColumn(i,title,width=width)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED,self.select_finding)
        self.list.Bind(wx.EVT_LIST_ITEM_DESELECTED,self.deselect_finding)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED,self.focus_finding)
        self.detail=wx.TextCtrl(self.finding_split,style=wx.TE_MULTILINE|wx.TE_READONLY|wx.BORDER_SIMPLE)
        self.finding_split.SetMinimumPaneSize(70);self.finding_split.SetSashGravity(.5)
        self.finding_split.SplitHorizontally(self.list,self.detail,220)
        fs.Add(self.finding_split,1,wx.EXPAND)
        self.auto_focus=wx.CheckBox(findings,label='Frame parts when selecting a finding');self.auto_focus.SetValue(True)
        fs.Add(self.auto_focus,0,wx.TOP|wx.BOTTOM,5)
        actions=wx.WrapSizer(wx.HORIZONTAL)
        self.finding_actions=[]
        for title,action in [('Locate in KiCad',self.locate),('Waiver…',self.waive),('Coverage…',self.coverage)]:
            control=button(findings,title,action);actions.Add(control,0,wx.RIGHT|wx.BOTTOM,4)
            if title=='Locate in KiCad':self.locate_button=control
            if title!='Coverage…':self.finding_actions.append(control)
        fs.Add(actions,0,wx.EXPAND);findings.SetSizer(fs);tabs.AddPage(findings,'Findings')
        measure=wx.ScrolledWindow(tabs);measure.SetBackgroundColour(BG);measure.SetScrollRate(8,12)
        ms=wx.BoxSizer(wx.VERTICAL)
        ms.Add(label(measure,'Choose a ruler, then pick geometry on the board.',10),0,wx.BOTTOM,8)
        self.measure_mode=wx.Choice(measure,choices=['Select / orbit','Minimum part gap','Point → point',
                                                   'Edge → edge','Point → edge','Body center → center'])
        self.measure_mode.SetSelection(0);self.measure_mode.Bind(wx.EVT_CHOICE,self.change_measure_mode)
        ms.Add(self.measure_mode,0,wx.EXPAND|wx.BOTTOM,8)
        self.part_panel=wx.Panel(measure);pairs=wx.BoxSizer(wx.VERTICAL)
        self.part_a=wx.ComboBox(self.part_panel);self.part_b=wx.ComboBox(self.part_panel)
        self.part_a.SetHint('First part');self.part_b.SetHint('Second part')
        for control in (self.part_a,self.part_b):pairs.Add(control,0,wx.EXPAND|wx.BOTTOM,5)
        self.measure_button=button(self.part_panel,'Measure selected geometry',self.measure_selected_parts);pairs.Add(self.measure_button,0,wx.EXPAND|wx.BOTTOM,5)
        self.edge_panel=wx.Panel(self.part_panel);edges=wx.BoxSizer(wx.HORIZONTAL)
        self.edge_a=wx.SpinCtrl(self.edge_panel,min=1,max=100000,initial=1,size=(70,-1))
        self.edge_b=wx.SpinCtrl(self.edge_panel,min=1,max=100000,initial=1,size=(70,-1))
        for title,control in [('Edge A',self.edge_a),('Edge B',self.edge_b)]:
            edges.Add(label(self.edge_panel,title,9),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,4);edges.Add(control,1,wx.RIGHT,5)
        self.edge_panel.SetSizer(edges);pairs.Add(self.edge_panel,0,wx.EXPAND|wx.TOP,5);self.edge_panel.Hide()
        self.part_panel.SetSizer(pairs);ms.Add(self.part_panel,0,wx.EXPAND|wx.BOTTOM,8);self.part_panel.Hide()
        self.measure_readout=wx.TextCtrl(measure,value='Hover a part for its measured nearest-part gap.',style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,180))
        ms.Add(self.measure_readout,1,wx.EXPAND|wx.BOTTOM,8);ms.Add(button(measure,'Clear rulers',self.clear_rulers),0,wx.BOTTOM,8)
        measure.SetSizer(ms);tabs.AddPage(measure,'Measure')
        self.scene.on_measure=self.measure_pair;self.scene.on_pick=self.scene_picked
        self.scene.on_hover=self.scene_hovered;self.scene.on_ruler=self.point_ruler;self.scene.on_features=self.measure_features
        display=wx.ScrolledWindow(tabs);display.SetBackgroundColour(BG);display.SetScrollRate(8,12);ds=wx.BoxSizer(wx.VERTICAL)
        ds.Add(button(display,'Isometric',lambda e:self.view('iso')),0,wx.BOTTOM,8)
        ds.Add(button(display,'Save view…',self.save_view),0,wx.BOTTOM,10)
        for title,key,initial in [('Violation / proximity markers','alert_markers',True),('Transparent PCB','ghost',False),('Cutaway PCB','section',False),('Grid','grid',False),('Selected / hovered references','labels',True)]:
            control=wx.CheckBox(display,label=title);control.SetValue(initial)
            control.Bind(wx.EVT_CHECKBOX,lambda e,k=key:(setattr(self.scene,k,e.IsChecked()),self.scene.Refresh()))
            ds.Add(control,0,wx.BOTTOM,8)
        self.ortho=wx.CheckBox(display,label='Orthographic')
        self.ortho.Bind(wx.EVT_CHECKBOX,lambda e:(setattr(self.scene,'orthographic',e.IsChecked()),self.scene.Refresh(False)))
        ds.Add(self.ortho,0,wx.BOTTOM,12);ds.Add(label(display,'Section plane',10,True),0,wx.BOTTOM,6)
        sections=wx.BoxSizer(wx.HORIZONTAL)
        self.section_axis=wx.Choice(display,choices=['X','Y','Z','Custom']);self.section_axis.SetSelection(1)
        self.section_axis.Bind(wx.EVT_CHOICE,self.change_section_axis);sections.Add(self.section_axis,0,wx.RIGHT,8)
        self.section_offset=wx.SpinCtrlDouble(display,min=-100000,max=100000,inc=.1,initial=0);self.section_offset.SetDigits(2)
        self.section_offset.Bind(wx.EVT_SPINCTRLDOUBLE,self.change_section_offset)
        sections.Add(label(display,'mm',10),0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,5);sections.Add(self.section_offset,1,wx.RIGHT,8)
        ds.Add(sections,0,wx.EXPAND|wx.BOTTOM,8);ds.Add(button(display,'2D section…',self.show_section_profile),0,wx.BOTTOM,12)
        self.scene_legend=label(display,'Rulers show through surfaces.\nCAD XYZ, millimetres.',9,False,MUTED)
        ds.Add(self.scene_legend,0,wx.BOTTOM,8);display.SetSizer(ds);tabs.AddPage(display,'Display')
        rs.Add(tabs,1,wx.EXPAND);right.SetSizer(rs);split.SetMinimumPaneSize(240);split.SetSashGravity(1)
        split.SplitVertically(left,right,800);s.Add(split,1,wx.EXPAND);p.SetSizer(s)
        self._review_sidebar_width=self.FromDIP(300);self._updating_findings=False
        wx.CallAfter(self.initial_review_layout)
        self.update_finding_actions()

    def initial_review_layout(self):
        if not self or self.IsBeingDeleted():return
        self._position_review_sidebar(initial=True)
        self.finding_split.SetSashPosition(max(70,self.finding_split.GetClientSize().height-180))

    def _position_review_sidebar(self, initial=False):
        split=self.review_split
        width=split.GetClientSize().width
        minimum=split.GetMinimumPaneSize()
        available=round(width*.34) if initial else width-minimum
        inspector=max(minimum,min(self._review_sidebar_width,available))
        split.SetSashPosition(max(minimum,width-inspector))

    def toggle_review_sidebar(self,event=None):
        split=self.review_split
        if self.sidebar_button.GetValue():
            if not split.IsSplit():
                split.SplitVertically(self.review_canvas,self.review_sidebar)
                self._position_review_sidebar()
        elif split.IsSplit():
            self._review_sidebar_width=max(240,self.review_sidebar.GetSize().width)
            split.Unsplit(self.review_sidebar)
        self.pages[3].Layout()

    def fit_board(self,event=None):
        self.isolate_button.SetValue(False);self.scene.isolate=False;self.scene.fit()
        finding=self.selected()
        if finding:self.scene.issue=finding;self.scene.refs=set(finding['refs'])
        self.scene.Refresh()

    def toggle_isolation(self,event=None):
        self.scene.isolate=self.isolate_button.GetValue() and self.selected() is not None
        self.isolate_button.SetValue(self.scene.isolate);self.scene.Refresh()

    def focus_finding(self,event=None):
        finding=self.selected()
        if finding:
            self.scene.issue=finding;self.scene.refs=set(finding['refs']);self.scene.focus_contact()

    def update_finding_actions(self):
        present=self.selected() is not None
        for control in [self.focus_button,self.isolate_button,*self.finding_actions]:control.Enable(present)
        can_locate = self.live_board is not None or (self.origin.socket and self.origin.token
                     and self.result and self.result.get('board_sha256') and not self.result.get('source_kind'))
        self.locate_button.Enable(bool(present and can_locate and not self.locating))
        for control in (self.previous_finding,self.next_finding):control.Enable(len(self.filtered)>1)
        if not present:self.isolate_button.SetValue(False);self.scene.isolate=False

    def move_finding(self,delta):
        if not self.filtered:return
        index=self.list.GetFirstSelected();self.choose_finding((max(0,index)+delta)%len(self.filtered))

    def choose_finding(self,index,frame=True):
        if not 0<=index<len(self.filtered):return
        self._updating_findings=True
        try:
            current=self.list.GetFirstSelected()
            if current>=0:self.list.Select(current,False)
            self.list.Select(index);self.list.Focus(index);self.list.EnsureVisible(index)
        finally:self._updating_findings=False
        self.show_finding(self.filtered[index],frame=frame)

    def show_finding(self,finding,frame=True):
        if frame and self.auto_focus.GetValue():self.scene.select(finding)
        else:self.scene.issue=finding;self.scene.refs=set(finding['refs']);self.scene.Refresh()
        self.detail.SetValue(finding_details(finding))
        self.finding_count.SetLabel(f'{self.list.GetFirstSelected()+1} / {len(self.filtered)} visible')
        self.update_finding_actions()

    def review_shortcuts(self,event):
        if event.GetKeyCode()==wx.WXK_F1:self.help(event);return
        if self.step==3 and event.ControlDown() and event.GetKeyCode()==ord('F'):
            self.sidebar_button.SetValue(True);self.toggle_review_sidebar();self.review_tabs.SetSelection(0);self.search.SetFocus();return
        event.Skip()

    def report_page(self):
        p=self.pages[4];s=wx.BoxSizer(wx.VERTICAL)
        s.Add(label(p,'Share the review with your mechanical and assembly teams.',15,True),0,wx.BOTTOM,18)
        s.Add(label(p,'Each export creates a new project + UTC timestamp folder.\nThe interactive HTML report works offline; JSON preserves the complete run and CSV lists findings.',11,False,MUTED),0,wx.BOTTOM,20)
        self.report_info=wx.TextCtrl(p,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,260))
        s.Add(self.report_info,1,wx.EXPAND|wx.BOTTOM,18)
        self.export_button=button(p,'Export HTML + JSON + CSV…',self.export_report)
        self.export_button.SetMinSize((270,45));s.Add(self.export_button,0,wx.BOTTOM,20)
        p.SetSizer(s)

    def input_stamp(self):
        path = self.file.GetPath()
        comparison = self.comparison_file.GetPath()
        paths = [path] if path else []
        if path and comparison:
            paths.append(Path(path).parent / comparison)
        return tuple(source_stamp(p) for p in paths)

    def poll_inputs(self, event=None):
        stamp = self.input_stamp()
        action = self.source_state.observe(stamp, ready=not self.running and not self.reading_inventory,
                                          available=bool(stamp and stamp[0][0][1]))
        if action == 'invalidate':
            if self.running:
                self.cancel.set()
            else:
                self.clear_report()
            self.status.SetLabel('Saved board inputs changed. Previous findings are out of date.')
        elif action == 'reload':
            self.refresh_inventory(stamp)

    def clear_report(self):
        self.reset_measurement_session()
        self.result=None
        self.export_button.Disable()
        self.list.DeleteAllItems()
        self.filtered=[];self.finding_count.SetLabel('0 visible')
        self.update_finding_actions()
        self.detail.Clear()
        self.report_info.Clear()
        self.summary.SetLabel('Run validation to see findings for this board.')
        self.scene.set_report({'bodies': []})
        self.geometry_mode.SetLabel('No geometry loaded');self.view_3d.SetLabel('Load 3D models')
        self.measure_mode.SetSelection(0);self.change_measure_mode(None)
        self.part_a.Clear();self.part_b.Clear()

    def load_board(self):
        self.clear_report()
        self.board_path = self.file.GetPath()
        if self.source_state:
            self.source_state.reset(self.input_stamp())
        self.inventory_error = False
        self.mount_ids = {}
        self.fill_mounts([])
        if not self.board_path and self.live_board is None:
            return
        try:
            data = board_inventory(self.board_path, self.config['mounts'], self.live_board)
            self.show_inventory(data)
        except Exception as error:
            self.board_stats.SetLabel('Could not read board: ' + str(error))

    def show_inventory(self, data, *, preserve_mounts=False):
        if self.mount_grid.IsCellEditControlEnabled():
            self.mount_grid.SaveEditControlValue()
            self.mount_grid.DisableCellEditControl()
        saved = {}
        if preserve_mounts:
            for row,(ref,_plating) in enumerate(self.mount_rows):
                if self.mount_ids.get(ref):
                    saved[self.mount_ids[ref]] = [self.mount_grid.GetCellValue(row,i) for i in range(2,9)]
        stats, rows, self.mount_ids = data
        self.board_stats.SetLabel(stats)
        if not self.project.GetValue():
            self.project.SetValue(Path(self.board_path).stem)
        self.fill_mounts(rows)
        if preserve_mounts:
            for row,(ref,_plating) in enumerate(self.mount_rows):
                cells = saved.get(self.mount_ids.get(ref))
                if cells is None:
                    self.mount_grid.SetCellValue(row,2,'Unconfirmed')
                else:
                    for column,value in enumerate(cells,2):
                        self.mount_grid.SetCellValue(row,column,value)

    def refresh_inventory(self, stamp):
        self.reading_inventory = True
        path, mounts = self.board_path, tuple(self.config['mounts'])
        def work():
            data = error = None
            try:
                data = board_inventory(path, mounts)
            except Exception as exc:
                error = str(exc)
            self.dispatch(finished,data,error)

        def finished(data,error):
            self.reading_inventory = False
            if stamp != self.input_stamp():
                return
            if error:
                self.board_stats.SetLabel('Could not read board: ' + error)
                self.status.SetLabel('Board inventory could not refresh. Check the saved PCB.')
                # Retain the previous mounting settings while the source is unreadable.
                self.inventory_error = True
                return
            self.inventory_error = False
            self.show_inventory(data,preserve_mounts=True)
            self.status.SetLabel('Board inventory refreshed. Run the checks to update findings.')
        threading.Thread(target=work,daemon=True,name='Mechanical Check board inventory').start()

    def fill_mounts(self,rows):
        self.mount_rows=rows
        g=self.mount_grid
        if g.GetNumberRows():g.DeleteRows(0,g.GetNumberRows())
        if not rows:return
        g.AppendRows(len(rows))
        for row,(ref,actual) in enumerate(rows):
            m=self.config['mounts'].get(ref,mount_defaults())
            vals=[ref,actual,m['expected_plating'] if ref in self.config['mounts'] else 'Unconfirmed',m.get('side','top'),m.get('head_diameter_mm',0),m.get('washer_diameter_mm',0),m.get('head_height_mm',0),m.get('shaft_diameter_mm',0),m.get('tool_radius_mm',0)]
            for col,val in enumerate(vals):g.SetCellValue(row,col,str(val))
            g.SetReadOnly(row,0);g.SetReadOnly(row,1)
            g.SetCellEditor(row,2,grid.GridCellChoiceEditor(['Unconfirmed','NPTH','PTH','either']))
            g.SetCellEditor(row,3,grid.GridCellChoiceEditor(['top','bottom','both']))
            for col in range(4,9):g.SetCellEditor(row,col,grid.GridCellFloatEditor(precision=3))

    def refresh_nozzle(self, event=None):
        try:
            self.nozzle_preview.set_profile(*(self.numbers[key].GetValue() for key in (
                'nozzle_radius_mm','nozzle_head_radius_mm','nozzle_head_setback_mm','nozzle_travel_mm')))
        except (TypeError, ValueError):
            pass  # Native spin controls may briefly contain incomplete typed text.
        if event is not None:event.Skip()

    def get_config(self):
        if self.mount_grid.IsCellEditControlEnabled():
            self.mount_grid.SaveEditControlValue();self.mount_grid.DisableCellEditControl()
        c=deepcopy(self.config)
        c.update(project_name=self.project.GetValue().strip(),project_revision=self.revision.GetValue().strip(),reviewer=self.reviewer.GetValue().strip(),include_dnp=self.dnp.GetValue())
        c['mode']='quick2d' if self.mode.GetSelection()==0 else 'exact3d'
        path=self.comparison_file.GetPath().strip()
        c['comparison_board']=(dict(path=path,translation_mm=[self.comparison_position[axis].GetValue() for axis in 'XYZ'],
                                    rotation_deg=self.comparison_rotation.GetValue()) if path else None)
        c.update({key:control.GetValue() for key,control in self.numbers.items()})
        c['section_normal']=[self.section_normal_inputs[axis].GetValue() for axis in 'XYZ']
        c['mounts']={}
        for row,(ref,actual) in enumerate(self.mount_rows):
            expected=self.mount_grid.GetCellValue(row,2)
            if expected=='Unconfirmed':continue
            m=dict(expected_plating=expected,side=self.mount_grid.GetCellValue(row,3))
            for col,key in enumerate(['head_diameter_mm','washer_diameter_mm','head_height_mm','shaft_diameter_mm','tool_radius_mm'],4):m[key]=float(self.mount_grid.GetCellValue(row,col))
            c['mounts'][ref]=m
        return validate(c)

    def show_step(self,n):
        if self.running and n!=2:return
        self.step=n;self.book.SetSelection(n)
        for index, control in enumerate(self.nav_buttons): control.Enable(index != n and not self.running)
        self.heading.SetLabel(['Board and project','Clearance and hardware rules','Run mechanical checks','Review findings','Export local report'][n])
        self.back.Enable(n>0 and not self.running);self.next.Enable(n<4 and not self.running)
        self.export_button.Enable(self.result is not None)
        relayout(self.pages[n]);self.Layout()

    def start(self,event):
        if self.running:return
        try:
            if self.source_state:
                self.poll_inputs()
                if self.inventory_error and not self.reading_inventory and not self.source_state.pending:
                    self.refresh_inventory(self.input_stamp())
                if self.source_state.pending or self.reading_inventory:
                    self.status.SetLabel('Wait for the saved board inventory to refresh.')
                    return
                self.run_stamp = self.input_stamp()
            config=self.get_config()
            if not self.board_path and not self.live_board:raise ValueError('Choose a board first.')
            self.config=config
            path=self.board_path
            self.reset_measurement_session()
            self.measurement_session=MeasurementSession()
            session=self.measurement_session
            self.live_temp=None
            if self.live_board:
                import pcbnew
                self.live_temp=tempfile.TemporaryDirectory(prefix='wayricad-mechanical-live-')
                path=str(Path(self.live_temp.name)/'live.kicad_pcb')
                original=self.live_board.GetFileName()
                try:
                    if not pcbnew.SaveBoard(path,self.live_board):raise RuntimeError('Could not capture live board')
                finally:self.live_board.SetFileName(original)
            self.running=True;self.cancel.clear();self.result=None
            self.pages[0].Disable();self.pages[1].Disable();self.export_button.Disable()
            self.scene.set_report({'bodies':[]})
            self.show_step(2);self.run_button.Disable();self.cancel_button.Enable()
            self.status.SetLabel('Validation running — your board remains editable')
            def worker():
                try:
                    result=run(path,config,lambda value,message:self.dispatch(self.update_progress,value,message),self.cancel,Path(self.snapshot_of or self.board_path).resolve().parent if self.board_path else None,measurement_session=session)
                    if self.live_board:
                        result.update(board_name=Path(self.board_path).name or 'Unsaved board',board_path=self.board_path,source_kind='live editor snapshot')
                    elif self.snapshot_of:
                        result.update(board_name=Path(self.snapshot_of).name,board_path=self.snapshot_of,source_kind='IPC snapshot captured at launch')
                    self.dispatch(self.completed,result,None)
                except Exception as exc:self.dispatch(self.completed,None,exc)
            threading.Thread(target=worker,daemon=True).start()
        except Exception as exc:wx.MessageBox(str(exc),'Check setup',wx.OK|wx.ICON_WARNING,self)

    def update_progress(self,value,message):
        self.progress.SetValue(value);self.progress_text.SetLabel(message)

    def completed(self,result,error):
        self.running=False;self.run_button.Enable();self.cancel_button.Disable()
        self.pages[0].Enable();self.pages[1].Enable()
        if self.source_state and (self.run_stamp != self.input_stamp() or self.source_state.pending):
            self.clear_report()
            self.status.SetLabel('Board inputs changed during validation. Run the checks again.')
            return
        if error:
            self.reset_measurement_session()
            self.progress_text.SetLabel('Cancelled.' if isinstance(error,Cancelled) else 'Validation could not finish.')
            self.status.SetLabel('No completed report is available')
            if not isinstance(error,Cancelled):wx.MessageBox(str(error),'Validation error',wx.OK|wx.ICON_ERROR,self)
            self.show_step(2);return
        self.result=result;self.scene.set_report(result);self.refresh_result();self.show_step(3)
        self.measure_mode.SetSelection(0);self.change_measure_mode(None)
        self.scene.fit()

    def refresh_result(self):
        r=self.result
        self.scene.inspection.update_findings(r['findings'])
        quick=r['rules'].get('mode')=='quick2d'
        self.geometry_mode.SetLabel('2D footprint envelopes · heights unchecked' if quick else '3D STEP solids · drag to orbit')
        self.view_3d.SetLabel('Load 3D models' if quick else '3D view')
        self.ortho.SetValue(self.scene.orthographic)
        self.scene_legend.SetLabel('2D footprint envelopes; heights unchecked.\nGold: proximity / envelope warnings · CAD XYZ, mm' if r['rules'].get('mode')=='quick2d' else 'Red: collision / height limit · Gold: proximity warning\nHeight labels show excess above the limit · CAD XYZ, mm')
        refs=sorted({body['ref'] for body in r['bodies'] if body['kind'] not in ('hardware envelope','hole allowance')})
        self.part_a.SetItems(refs);self.part_b.SetItems(refs)
        self.part_a.AutoComplete(refs);self.part_b.AutoComplete(refs)
        self.summary.SetLabel(review_summary(r))
        self.summary.Wrap(max(220,self.review_sidebar.GetClientSize().width-10))
        self.status.SetLabel('Completed '+r['local_timestamp'][:19].replace('T',' '))
        self.report_info.SetValue(f"Project: {r['project_name']}\nRevision: {r['project_revision'] or 'Unspecified'}\nBoard: {r['board_name']}\nReviewer: {r['reviewer'] or 'Unspecified'}\n\nStarted (UTC): {r['started_at']}\nCompleted (UTC): {r['completed_at']}\nLocal time: {r['local_timestamp']}\nDuration: {r['duration_seconds']} s\n\nResult: {r['status']}\nBoard SHA-256: {r['board_sha256']}\n\nEvery finding includes rule, affected references, evidence, measurement, corrective action and waiver reason.")
        self.filter_findings();self.export_button.Enable()

    def filter_findings(self,event=None):
        if not self.result:return
        previous=self.selected();identity=previous.get('id') if previous else None
        self._updating_findings=True
        try:
            self.list.Freeze();self.list.DeleteAllItems()
            self.filtered=filtered_findings(self.result['findings'],self.search.GetValue(),self.severity.GetStringSelection(),self.sort_findings.GetStringSelection())
            for finding in self.filtered:
                row=self.list.InsertItem(self.list.GetItemCount(),'Waived' if finding.get('waiver') else finding['severity'].title())
                self.list.SetItem(row,1,', '.join(finding['refs']));self.list.SetItem(row,2,finding['summary'])
        finally:self.list.Thaw();self._updating_findings=False
        if self.filtered:
            index=next((i for i,finding in enumerate(self.filtered) if finding.get('id')==identity),0)
            self.choose_finding(index,frame=self.filtered[index].get('id')!=identity)
        else:
            self.detail.SetValue('No findings match this filter. Review model coverage before accepting the run.')
            self.finding_count.SetLabel('0 visible');self.scene.issue=None;self.scene.refs=set();self.scene.Refresh()
            self.update_finding_actions()

    def selected(self):
        index=self.list.GetFirstSelected()
        return self.filtered[index] if 0<=index<len(self.filtered) else None

    def select_finding(self,event):
        if not self._updating_findings and 0<=event.GetIndex()<len(self.filtered):
            self.show_finding(self.filtered[event.GetIndex()])

    def deselect_finding(self,event):
        if not self._updating_findings:
            # A row switch emits deselection before selection. Wait until both
            # events finish so isolation survives navigation to another issue.
            wx.CallAfter(self.clear_unselected_finding)

    def clear_unselected_finding(self):
        if not self or self._closing or self.IsBeingDeleted() or self.selected() is not None:return
        self.detail.SetValue('Select a finding to inspect its evidence and suggested action.')
        self.finding_count.SetLabel(f'{len(self.filtered)} visible')
        self.scene.issue=None;self.scene.refs=set();self.scene.Refresh()
        self.update_finding_actions()

    def change_section_axis(self,event):
        axis=self.section_axis.GetStringSelection()
        self.scene.section_normal=(self.result['rules']['section_normal'] if axis=='Custom' and self.result else
                                   [self.section_normal_inputs[key].GetValue() for key in 'XYZ'] if axis=='Custom' else
                                   [[1,0,0],[0,1,0],[0,0,1]]['XYZ'.index(axis)])
        self.scene.Refresh()

    def change_section_offset(self,event):
        self.scene.section_offset=self.section_offset.GetValue()
        self.scene.Refresh()

    def show_section_profile(self,event):
        finding=self.selected()
        if not finding or not finding.get('sections'):
            wx.MessageBox('Select an interboard collision or close approach first.','2D section',wx.OK,self)
            return
        axis=self.section_axis.GetStringSelection()
        section=finding['sections'][axis]
        dlg=wx.Dialog(self,title=f"{axis} section — {', '.join(finding['refs'])}",size=(760,600),
                      style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        layout=wx.BoxSizer(wx.VERTICAL)
        position=(f"{axis} = {section['coordinate']} mm" if axis!='Custom' else f"Normal {section['normal']}")
        layout.Add(label(dlg,f"{position} · axes {', '.join(section.get('axes',[]))} (mm)",11,True),0,wx.ALL,12)
        profile=SectionProfile(dlg,section)
        layout.Add(profile,1,wx.EXPAND|wx.LEFT|wx.RIGHT,12)
        layout.Add(dlg.CreateButtonSizer(wx.OK),0,wx.ALL|wx.ALIGN_RIGHT,12)
        dlg.SetSizer(layout);dlg.ShowModal();dlg.Destroy()

    def set_view(self,yaw,pitch):
        self.view('top' if pitch==0 else 'iso')

    def view(self,name):
        self.scene.set_view(name);self.ortho.SetValue(self.scene.orthographic)

    def show_3d(self,event=None):
        if self.running:return
        if self.result and self.result['rules'].get('mode')=='exact3d':
            self.view('iso');self.scene.fit();return
        self.mode.SetSelection(1);self.mode_changed()
        if not discover()['freecad_python']:
            self.show_step(0)
            self.status.SetLabel('3D setup: FreeCAD Python was not found. Open Help for installation and path overrides.')
            return
        self.start(event)

    def save_view(self,event=None):
        with wx.FileDialog(self,'Save board view',wildcard='PNG image (*.png)|*.png',
                           defaultFile='mechanical-view.png',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal()!=wx.ID_OK:return
            try:
                self.scene.Refresh(False);self.scene.Update()
                if not self.scene.snapshot().SaveFile(dialog.GetPath(),wx.BITMAP_TYPE_PNG):
                    raise RuntimeError('Could not save the image.')
                self.status.SetLabel('Board view saved as an opaque PNG image.')
            except Exception as exc:wx.MessageBox(str(exc),'Save board view',wx.OK|wx.ICON_ERROR,self)

    def dispatch(self,callback,*args):
        def guarded():
            if not self._closing and self:callback(*args)
        wx.CallAfter(guarded)

    def reset_measurement_session(self):
        if self.part_inspector:self.part_inspector.Destroy();self.part_inspector=None
        self.measure_generation+=1;self.measure_cancel.set();self.measuring=False
        if hasattr(self,'measure_button'):self.measure_button.Enable()
        if self.measurement_session:self.measurement_session.close();self.measurement_session=None
        if self.live_temp:self.live_temp.cleanup();self.live_temp=None

    def change_measure_mode(self,event):
        mode=('select','parts','points','edges','point_edge','centers')[self.measure_mode.GetSelection()]
        if mode in ('edges','point_edge','centers') and (not self.result or self.result['rules'].get('mode')!='exact3d'):
            self.measure_mode.SetSelection(0);self.scene.set_mode('select')
            self.measure_readout.SetValue('Load 3D models first to select CAD edges and body centers.')
            return
        self.scene.set_mode(mode);self.part_panel.Show(mode in ('parts','edges','point_edge','centers'))
        self.edge_panel.Show(mode in ('edges','point_edge'));self.edge_a.Enable(mode=='edges')
        self.part_panel.Layout();self.part_panel.GetParent().Layout()
        self.measure_readout.SetValue({'select':'Hover a part for its measured nearest-part gap.',
                                      'parts':'Click two different parts, or choose their references and Measure.',
                                      'points':'Click two visible surface points. Picked tessellated points; not minimum part clearance.',
                                      'edges':'Click two CAD edges. Hover highlights the selectable edge. Edges on one part are allowed.',
                                      'point_edge':'Click a surface point, then a CAD edge. The shortest distance is measured to the actual curve.',
                                      'centers':'Click two bodies to measure between their geometric volume centroids.'}[mode])

    def scene_picked(self,hit):
        if self.scene.inspection.mode=='select':
            match=next((i for i,finding in enumerate(self.filtered) if hit['reference'] in finding['refs']),None)
            if match is not None:
                self.choose_finding(match,frame=False);self.review_tabs.SetSelection(0)
            index=hit.get('body_index')
            body=(self.scene.bodies[index] if index is not None else
                  next((b for b in self.scene.bodies if b['ref']==hit['reference']),None))
            if body:
                if self.part_inspector:self.part_inspector.Destroy()
                self.part_inspector=PartInspector(self,body,(INK,MUTED,BG,TEAL),self.scene.inspection.alerts.get(body['ref'],[]))
                origin=hit.get('popup_position')
                if origin is None:
                    size=self.scene.GetClientSize()
                    origin=self.scene.ClientToScreen(wx.Point(size.width//2,size.height//2))
                self.part_inspector.Position(wx.Point(*origin),(12,12));self.part_inspector.Popup()
        elif self.scene.inspection.mode=='parts':
            pair=self.scene.inspection.pair
            if pair:self.part_a.SetValue(pair[0])
            if len(pair)==2:self.part_b.SetValue(pair[1])
            elif pair:self.measure_readout.SetValue(pair[0]+': choose the second part.')
        elif self.scene.inspection.mode=='points' and self.scene.inspection.point_start:
            self.measure_readout.SetValue('First surface point pinned. Click the second point for a ruler.')
        elif len(self.scene.inspection.feature_pair)==1:
            first=self.scene.inspection.feature_pair[0]
            self.part_a.SetValue(first['ref'])
            if first['kind']=='edge':self.edge_a.SetValue(first['edge_index']+1)
            self.measure_readout.SetValue(f"{first['ref']}: {first['kind']} selected. Choose the second feature.")

    def scene_hovered(self,hit,record):
        if self.measuring or self.scene.inspection.mode!='select':return
        from .inspection_state import finding_readout
        message='Nearest part: '+measurement_text(record) if record else (
            hit['reference']+' · XYZ '+', '.join(f'{v:.6g}' for v in hit['position'])+' mm\nNearest-part distance unavailable for this geometry.' if hit else '')
        if hit:
            notes=[finding_readout(f) for f in self.scene.inspection.alerts.get(hit['reference'],[])]
            if notes:message+='\n'+'\n'.join(notes[:6])
        if message:self.measure_readout.SetValue(message)

    def point_ruler(self,record):
        if self.result:self.result.setdefault('point_rulers',[]).append(record)
        self.measure_readout.SetValue(measurement_text(record))

    def clear_rulers(self,event=None):
        self.measure_generation+=1;self.measure_cancel.set();self.measuring=False
        self.measure_button.Enable();self.scene.clear_measurements()
        if self.result:self.result['point_rulers']=[]
        if self.result:self.result['feature_rulers']=[]
        self.measure_readout.SetValue('Visible rulers cleared. Measured part distances remain available in the report.')

    def measure_selected_parts(self,event):
        first,second=self.part_a.GetValue().strip(),self.part_b.GetValue().strip()
        mode=self.scene.inspection.mode
        if mode=='centers':self.measure_features(dict(kind='center',ref=first),dict(kind='center',ref=second))
        elif mode=='edges':
            self.measure_features(dict(kind='edge',ref=first,edge_index=self.edge_a.GetValue()-1),
                                  dict(kind='edge',ref=second,edge_index=self.edge_b.GetValue()-1))
        elif mode=='point_edge':
            pair=self.scene.inspection.feature_pair
            if len(pair)!=1 or pair[0]['kind']!='point':
                self.measure_readout.SetValue('Click the first surface point, then choose Edge B or click a CAD edge.');return
            self.measure_features(pair[0],dict(kind='edge',ref=second,edge_index=self.edge_b.GetValue()-1))
        else:self.measure_pair(first,second)

    def measure_pair(self,first,second):
        if not self.result:return
        available={body['ref'] for body in self.result['bodies']}
        if first==second or first not in available or second not in available:
            self.measure_readout.SetValue('Choose two different references from this report.');return
        if self.measuring:
            self.measure_readout.SetValue('A distance query is running. Clear rulers to cancel it.');return
        report=self.result;session=self.measurement_session or MeasurementSession()
        self.measuring=True;self.measure_generation+=1;generation=self.measure_generation
        self.measure_cancel=threading.Event();cancel=self.measure_cancel
        self.measure_button.Disable();self.scene.refs={first,second};self.scene.Refresh(False)
        self.measure_readout.SetValue(f'{first} ↔ {second}: measuring report geometry…')
        def worker():
            try:record=session.measure(report,first,second,cancel=cancel);error=None
            except Exception as exc:record=None;error=str(exc)
            finally:
                if session is not self.measurement_session:session.close()
            self.dispatch(self.measured,generation,report,record,error)
        threading.Thread(target=worker,daemon=True).start()

    def measured(self,generation,report,record,error):
        if generation!=self.measure_generation or report is not self.result:return
        self.measuring=False;self.measure_button.Enable()
        if error:self.measure_readout.SetValue('Distance unavailable: '+error);return
        feature=record.get('type')=='feature_ruler'
        records=report.setdefault('feature_rulers' if feature else 'measurements',[])
        if not feature:records[:]=[r for r in records if set(r['refs'])!=set(record['refs'])]
        records.append(record);self.scene.set_measurement(record)
        if feature:self.scene.inspection.feature_pair=[]
        self.measure_readout.SetValue(measurement_text(record))

    def measure_features(self,first,second):
        if not self.result:return
        if self.measuring:
            self.measure_readout.SetValue('A measurement is running. Clear to cancel it.');return
        report=self.result;session=self.measurement_session or MeasurementSession()
        self.measuring=True;self.measure_generation+=1;generation=self.measure_generation
        self.measure_cancel=threading.Event();cancel=self.measure_cancel
        self.measure_button.Disable();self.scene.refs={first['ref'],second['ref']};self.scene.Refresh(False)
        self.measure_readout.SetValue('Measuring saved CAD features…')
        def worker():
            try:record=session.measure_features(report,first,second,cancel=cancel);error=None
            except Exception as exc:record=None;error=str(exc)
            finally:
                if session is not self.measurement_session:session.close()
            self.dispatch(self.measured,generation,report,record,error)
        threading.Thread(target=worker,daemon=True).start()

    def locate(self,event):
        f=self.selected()
        if not f:return
        if self.locating or not self.result:
            return
        if self.source_state:
            self.poll_inputs()
            if self.result is None or self.source_state.pending:
                return
        report = self.result
        try:
            ids, skipped = finding_footprints(report, f)
            if self.live_board is not None:
                import pcbnew
                footprints = list(self.live_board.GetFootprints())
                wanted = set(ids)
                matches = [fp for fp in footprints if fp.m_Uuid.AsString() in wanted]
                if len(matches) != len(wanted) or {fp.m_Uuid.AsString() for fp in matches} != wanted:
                    raise ValueError('A reviewed footprint no longer resolves uniquely. Run the check again.')
                for fp in footprints:
                    fp.SetSelected() if fp.m_Uuid.AsString() in wanted else fp.ClearSelected()
                pcbnew.Refresh()
                self.status.SetLabel(f'Selected {len(matches)} primary-board footprints.')
                return
            if not self.origin.socket or not self.origin.token:
                raise ValueError('Open Mechanical Check from the originating PCB Editor to locate footprints.')
            self.locating = True
            self.update_finding_actions()
            self.status.SetLabel('Locating reviewed footprints in PCB Editor…')
            def completed(message):
                self.locating = False
                self.update_finding_actions()
                if self.result is report:
                    self.status.SetLabel(message)
            def locate():
                try:
                    result = locate_report(report, ids, self.origin)
                    message = f"Selected {result['count']} primary-board footprints. Zoom: {result['focus']}."
                    if skipped:
                        message += ' Other finding objects: ' + ', '.join(skipped)
                except Exception as error:
                    message = str(error)
                self.dispatch(completed,message)
            threading.Thread(target=locate,daemon=True,name='Mechanical Check PCB navigation').start()
        except ValueError as error:
            self.status.SetLabel(str(error))

    def waive(self,event):
        f=self.selected()
        if not f:return
        with wx.TextEntryDialog(self,'Enter a review reason. Clear the text to remove an existing waiver.','Finding waiver',f['waiver']) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:return
            reason=dlg.GetValue().strip()
            if reason:self.config['waivers'][f['id']]=reason
            else:self.config['waivers'].pop(f['id'],None)
            self.result['rules']['waivers']=deepcopy(self.config['waivers'])
            finish(self.result,self.config);self.refresh_result()

    def coverage(self,event):
        if self.result:
            dlg=wx.Dialog(self,title='Model coverage and limits',size=(760,550),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
            s=wx.BoxSizer(wx.VERTICAL);s.Add(wx.TextCtrl(dlg,value=json.dumps(self.result['coverage'],indent=2),style=wx.TE_MULTILINE|wx.TE_READONLY),1,wx.EXPAND|wx.ALL,15)
            s.Add(dlg.CreateButtonSizer(wx.OK),0,wx.ALL|wx.ALIGN_RIGHT,15);dlg.SetSizer(s);fit_to_display(dlg);dlg.ShowModal();dlg.Destroy()

    def import_rules(self,event):
        with wx.FileDialog(self,'Load project rules',wildcard='JSON (*.json)|*.json',style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:return
            try:
                self.config=load(dlg.GetPath());self.rules_path=dlg.GetPath()
                for key,control in self.numbers.items():control.SetValue(self.config[key])
                for axis,value in zip('XYZ',self.config['section_normal']):self.section_normal_inputs[axis].SetValue(value)
                self.project.SetValue(self.config['project_name']);self.revision.SetValue(self.config['project_revision']);self.reviewer.SetValue(self.config['reviewer']);self.dnp.SetValue(self.config['include_dnp'])
                self.mode.SetSelection(0 if self.config['mode']=='quick2d' else 1);self.mode_changed()
                self.comparison_options.Collapse(not bool(self.config['comparison_board']))
                comparison=self.config['comparison_board'] or {}
                self.comparison_file.SetPath(comparison.get('path',''))
                for index,axis in enumerate('XYZ'):
                    self.comparison_position[axis].SetValue(comparison.get('translation_mm',[0,0,0])[index])
                self.comparison_rotation.SetValue(comparison.get('rotation_deg',0))
                self.load_board()
            except Exception as exc:wx.MessageBox(str(exc),'Invalid rules',wx.OK|wx.ICON_ERROR,self)

    def save_rules(self,event):
        try:
            config=self.get_config()
            with wx.FileDialog(self,'Save project rules',defaultFile=Path(self.board_path).stem+'.wayricad-mechanical.json',wildcard='JSON (*.json)|*.json',style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg:
                if dlg.ShowModal()==wx.ID_OK:save(dlg.GetPath(),config);self.config=config;self.rules_path=dlg.GetPath()
        except Exception as exc:wx.MessageBox(str(exc),'Invalid rules',wx.OK|wx.ICON_WARNING,self)

    def advanced(self,event):
        keys=['height_zones','keepouts','enclosures','model_variables','volume_tolerance_mm3']
        dlg=wx.Dialog(self,title='Advanced physical rules',size=(760,600),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        s=wx.BoxSizer(wx.VERTICAL)
        s.Add(label(dlg,'Height zones use KiCad XY. Keepouts and enclosure STEP use CAD XYZ.\nSee Help for coordinates and examples.',11,False,MUTED),0,wx.ALL,15)
        editor=wx.TextCtrl(dlg,value=json.dumps({k:self.config[k] for k in keys},indent=2),style=wx.TE_MULTILINE)
        s.Add(editor,1,wx.EXPAND|wx.ALL,15);s.Add(dlg.CreateButtonSizer(wx.OK|wx.CANCEL),0,wx.ALL|wx.ALIGN_RIGHT,15);dlg.SetSizer(s)
        if dlg.ShowModal()==wx.ID_OK:
            try:
                changes=json.loads(editor.GetValue())
                if set(changes)-set(keys):raise ValueError('This editor only accepts the displayed advanced fields.')
                c=deepcopy(self.config);c.update(changes);self.config=validate(c)
            except Exception as exc:wx.MessageBox(str(exc),'Invalid advanced rules',wx.OK|wx.ICON_WARNING,self)
        dlg.Destroy()

    def export_report(self,event):
        if not self.result:return
        with wx.DirDialog(self,'Choose a reports folder') as dlg:
            if dlg.ShowModal()!=wx.ID_OK:return
            try:
                if self.source_state:
                    self.poll_inputs()
                if not self.result:
                    raise ValueError('Saved board inputs changed. Run the checks before exporting.')
                paths=export(self.result,dlg.GetPath(),pocket_kivi=True)
                self.status.SetLabel(('Report and Pocket KiVi scene saved: ' if paths.get('pocket_kivi_json') else 'Report saved: ')+str(Path(paths['html']).parent)
                    +(' · '+paths['pocket_kivi_unavailable'] if paths.get('pocket_kivi_unavailable') else ''))
                wx.LaunchDefaultBrowser(Path(paths['html']).as_uri())
            except Exception as exc:wx.MessageBox(str(exc),'Export error',wx.OK|wx.ICON_ERROR,self)

    def help(self,event):
        dlg=wx.Dialog(self,title='WayriCAD Mechanical Check — Help',size=(1050,820),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        dlg.SetMinSize((540,480))
        path=Path(__file__).resolve().parents[2]/'help.html'
        if not path.exists():path=Path(__file__).resolve().parents[2]/'resources/help.html'
        if path.exists():
            from .help_viewer import HelpViewer
            viewer=HelpViewer(dlg,path)
        else:
            viewer=wx.html.HtmlWindow(dlg)
            viewer.SetPage('<h1>WayriCAD Mechanical Check help</h1><p>Reinstall the plugin ZIP to restore resources/help.html.</p>')
        s=wx.BoxSizer(wx.VERTICAL);s.Add(viewer,1,wx.EXPAND);s.Add(dlg.CreateButtonSizer(wx.OK),0,wx.ALL|wx.ALIGN_RIGHT,12);dlg.SetSizer(s);fit_to_display(dlg);dlg.ShowModal();dlg.Destroy()

    def close(self,event):
        if self.running:
            self.cancel.set();self.status.SetLabel('Cancelling geometry worker — close again after it stops');event.Veto();return
        self._closing=True
        if self.source_state:self.source_timer.Stop()
        self.reset_measurement_session();self.Destroy()


def launch(board_path=None,rules_path=None,snapshot_of=None,review_path=None):
    app=wx.App.Get() or wx.App(False)
    result=None
    if review_path:
        result=json.loads(Path(review_path).read_text(encoding='utf-8'))
        board_path=result['board_path']
    window=Window(board_path,rules_path,snapshot_of=snapshot_of,historical=bool(review_path))
    if result:
        window.result=result;window.config=result['rules'];window.scene.set_report(result)
        window.refresh_result();window.show_step(3)
        window.SetTitle('WayriCAD Mechanical Check — Shaded conflict review')
    window.Show()
    app.MainLoop()

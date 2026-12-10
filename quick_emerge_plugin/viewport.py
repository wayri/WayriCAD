"""Native scientific viewport with persistent cameras and sample-aware picking."""
from dataclasses import dataclass
import math
import time

import numpy as np
import wx
from matplotlib.figure import Figure
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg, NavigationToolbar2WxAgg
from mpl_toolkits.mplot3d import proj3d


PRESETS = {'Isometric': (28, -55), 'Top': (90, -90), 'Bottom': (-90, -90),
           'Front': (0, -90), 'Right': (0, 0)}


@dataclass
class Camera:
    elevation: float = 28
    azimuth: float = -55
    projection: str = 'ortho'
    physical_aspect: bool = True
    roll: float = 0


def closest_projected(points, axes, pixel_x, pixel_y, tolerance=14):
    """Pick an original sample near the cursor, never invent a 3D intersection."""
    if not len(points):
        return None
    points = np.asarray(points, dtype=float)
    x, y, z = proj3d.proj_transform(points[:, 0], points[:, 1], points[:, 2], axes.get_proj())
    pixels = axes.transData.transform(np.column_stack((x, y)))
    distance = np.sum((pixels-np.array([pixel_x, pixel_y]))**2, axis=1)
    distance[~np.isfinite(distance)] = np.inf
    index = int(np.argmin(distance))
    return index if distance[index] <= tolerance**2 else None


class PlotViewport(wx.Panel):
    def __init__(self, parent, name, callback):
        super().__init__(parent)
        self.defer_hidden = False
        self.pending_render = False
        self.pending_reset = False
        self.name = name
        self.callback = callback
        self.figure = Figure(figsize=(8, 6), dpi=100)
        self.canvas = FigureCanvasWxAgg(self, wx.ID_ANY, self.figure)
        self.canvas.SetMinSize((1, 1))
        self.toolbar = NavigationToolbar2WxAgg(self.canvas)
        self.toolbar.Realize()
        self.toolbar.Hide()
        self.interaction = 'Orbit' if name.startswith('3D') else 'Probe'
        self.mode_buttons = {}
        controls = wx.WrapSizer(wx.HORIZONTAL, flags=wx.REMOVE_LEADING_SPACES)
        self.controls_sizer = controls
        self.controls_visible = True
        for mode, tip in [('Orbit', 'Left drag: orbit around the scene. Wheel: zoom.'),
                          ('Pan', 'Left drag: pan the scene without rotating it.'),
                          ('Zoom', 'Left drag: zoom (3D); draw a zoom rectangle (2D).'),
                          ('Probe', 'Left click: select an original sample. Hover: readout. Middle drag: pan; right drag: orbit in 3D.')]:
            button = wx.ToggleButton(self, label=mode, style=wx.BU_EXACTFIT, size=(-1, self.FromDIP(27)))
            button.SetToolTip(tip)
            button.Bind(wx.EVT_TOGGLEBUTTON, lambda event, mode=mode: self.set_mode(mode))
            self.mode_buttons[mode] = button
            controls.Add(button, 0, wx.RIGHT, 3)
        for label, tip, action in [('Fit', 'Fit original scene bounds [F].', self.fit),
                                   ('+', 'Zoom in; the wheel also zooms.', lambda: self.zoom(.85)),
                                   ('−', 'Zoom out.', lambda: self.zoom(1/.85)),
                                   ('Image…', 'Export the current viewport image.', self.toolbar.save_figure)]:
            button = wx.Button(self, label=label, style=wx.BU_EXACTFIT, size=(-1, self.FromDIP(27)))
            button.SetToolTip(tip)
            button.Bind(wx.EVT_BUTTON, lambda event, action=action: action())
            controls.Add(button, 0, wx.RIGHT, 3)
        self.interaction_hint = wx.StaticText(self, label='', style=wx.ST_ELLIPSIZE_END)
        self.interaction_hint.SetMinSize((1,-1));self.interaction_hint.SetForegroundColour('#637382')
        self.camera_controls=wx.Panel(self);camera_bar=wx.BoxSizer(wx.HORIZONTAL)
        self.preset_choice=wx.Choice(self.camera_controls,choices=list(PRESETS));self.preset_choice.SetSelection(0)
        self.preset_choice.SetToolTip('Camera preset · keys 1–5')
        self.preset_choice.Bind(wx.EVT_CHOICE,lambda event:self.set_camera(preset=self.preset_choice.GetStringSelection()))
        camera_bar.Add(self.preset_choice,0,wx.RIGHT,5)
        self.projection_button=wx.ToggleButton(self.camera_controls,label='Ortho',style=wx.BU_EXACTFIT)
        self.projection_button.SetToolTip('Orthographic / perspective projection')
        self.projection_button.Bind(wx.EVT_TOGGLEBUTTON,lambda event:self.set_camera(projection='persp' if self.projection_button.GetValue() else 'ortho'))
        camera_bar.Add(self.projection_button,0);self.camera_controls.SetSizer(camera_bar)
        status=wx.BoxSizer(wx.HORIZONTAL);status.Add(self.camera_controls,0,wx.RIGHT,8);status.Add(self.interaction_hint,1,wx.ALIGN_CENTER_VERTICAL)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(controls, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 5)
        layout.Add(status,0,wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,5)
        layout.Add(self.canvas, 1, wx.EXPAND)
        self.SetSizer(layout)
        self.camera = Camera()
        self.options = {}
        self.home = None
        self.renderer = None
        self.arguments = None
        self.picking = []
        self.press = None
        self._pan_start = None
        self.last_hover = 0
        self.markers = []
        self.selection = None
        self.profile = None
        self.dark = False
        self.canvas.mpl_connect('button_press_event', self._press)
        self.canvas.mpl_connect('button_release_event', self._release)
        self.canvas.mpl_connect('motion_notify_event', self._hover)
        self.canvas.mpl_connect('scroll_event', self._scroll)
        self.canvas.mpl_connect('key_press_event', self._key)
        self.Bind(wx.EVT_SIZE, self._resize)
        self.Bind(wx.EVT_SHOW, self._shown)

    def show_controls(self, visible):
        """Keep gesture controls available without consuming the default viewport."""
        self.controls_visible = bool(visible)
        self.controls_sizer.ShowItems(self.controls_visible)
        self.mode_buttons['Orbit'].Show(self.controls_visible and self.is_3d())
        self.interaction_hint.Show(self.controls_visible)
        self.camera_controls.Show(self.controls_visible and self.is_3d())
        self.Layout()

    def _shown(self, event):
        if event.IsShown(): wx.CallAfter(self.refresh_canvas)
        event.Skip()

    def _resize(self, event):
        self.Layout()
        wx.CallAfter(self.refresh_canvas)
        event.Skip()

    def refresh_canvas(self):
        if not self or self.IsBeingDeleted():
            return
        if self.defer_hidden and not self.IsShownOnScreen(): return
        if self.pending_render:
            self.pending_render = False
            reset, self.pending_reset = self.pending_reset, False
            self.render(reset=reset)
        width, height = self.canvas.GetClientSize()
        if width > 1 and height > 1:
            self.figure.set_size_inches(width/self.figure.dpi, height/self.figure.dpi, forward=False)
            self._layout_axes()
            self.canvas.draw_idle()

    def _layout_axes(self):
        if self.name in ('PCB enclosure', '3D setup', 'Field probes', '3D fields', '3D radiation') and self.axes() is not None:
            from .cad_view import full_bleed
            full_bleed(self.figure,legend=self.name not in ('PCB enclosure','3D setup'))
            if not self.is_3d():
                width,height = self.canvas.GetClientSize()
                axes = self.axes(); x0,x1 = axes.get_xlim(); y0,y1 = axes.get_ylim()
                half = (y1-y0)*max(1,width)*axes.get_position().width/max(1,height)/2
                axes.set_xlim((x0+x1)/2-half, (x0+x1)/2+half)
            return
        if self.is_3d():
            self.axes().set_anchor('C')
            self.axes().set_position([.04, .08, .76 if len(self.figure.axes) > 1 else .92, .84])
            if len(self.figure.axes) > 1:
                right = self.axes().get_position().x1
                self.figure.axes[1].set_position([min(.9, right+.07), .22, .022, .5])

    def axes(self):
        return self.figure.axes[0] if self.figure.axes else None

    def is_3d(self):
        return getattr(self.axes(), 'name', '') == '3d'

    def _bounds(self):
        axes = self.axes()
        if axes is None:
            return None
        return (axes.get_xlim(), axes.get_ylim(), axes.get_zlim() if self.is_3d() else None)

    def _camera_from_axes(self):
        if self.is_3d():
            self.camera.elevation = self.axes().elev
            self.camera.azimuth = self.axes().azim
            self.camera.roll = self.axes().roll

    def render(self, renderer=None, arguments=None, *, reset=False, options=None):
        if self.defer_hidden and not self.IsShownOnScreen():
            if renderer is not None: self.renderer, self.arguments = renderer, arguments
            if options is not None: self.options = dict(options)
            self.pending_render = True; self.pending_reset = self.pending_reset or reset
            return
        saved = self._bounds() if not reset else None
        self._camera_from_axes()
        if renderer is not None:
            self.renderer, self.arguments = renderer, arguments
        if options is not None:
            self.options = dict(options)
        self.options['cad_view'] = self.name in ('PCB enclosure', '3D setup', 'Field probes', '3D fields', '3D radiation')
        if self.renderer is None:
            return
        self.renderer(self.figure, self.arguments, self.options)
        if self.options['cad_view'] and (reset or saved is None):
            from .cad_view import framing_bounds, fit_2d
            bounds = framing_bounds(self.name,self.arguments)
            if bounds:
                axes = self.axes()
                if self.is_3d():
                    x0,x1,y0,y1,z0,z1 = bounds
                    mx,my,mz = max(x1-x0,.01)*.06,max(y1-y0,.01)*.06,max(z1-z0,.01)*.06
                    axes.set(xlim=(x0-mx,x1+mx),ylim=(y0-my,y1+my),zlim=(z0-mz,z1+mz))
                else:
                    width,height = self.canvas.GetClientSize()
                    xlim,ylim = fit_2d(bounds,width*(.9 if len(self.figure.axes)>1 else 1),height)
                    axes.set(xlim=xlim,ylim=ylim)
        if saved:
            axes = self.axes()
            axes.set_xlim(saved[0]); axes.set_ylim(saved[1])
            if self.is_3d() and saved[2]:
                axes.set_zlim(saved[2])
        if reset:
            self.camera.elevation, self.camera.azimuth = PRESETS['Isometric']
            self.camera.roll = 0
        self._apply_camera()
        self._layout_axes()
        self.home = self._bounds() if reset or self.home is None else self.home
        self._style()
        self._configure_interaction()
        self._draw_markers()
        self.canvas.draw_idle()

    def clear(self, message=None):
        self.pending_render = self.pending_reset = False
        self.figure.clear()
        message = message or ('Choose a saved PCB rule area and Preview to inspect its enclosure.' if self.name == 'PCB enclosure' else 'Run a simulation to load this result view.')
        self.figure.text(.5, .5, message, ha='center', va='center', color='#465563', wrap=True)
        self.renderer = self.arguments = self.home = None
        self.picking = []
        self.markers = []
        self.selection = self.profile = None
        self.canvas.draw_idle()

    def _apply_camera(self):
        if not self.is_3d():
            return
        axes = self.axes()
        if self.name == 'PCB enclosure':
            axes.view_init(elev=90, azim=-90); axes.set_proj_type('ortho')
            return
        axes.view_init(elev=self.camera.elevation, azim=self.camera.azimuth, roll=self.camera.roll)
        axes.set_proj_type(self.camera.projection)
        ranges = [abs(b-a) for a, b in (axes.get_xlim(), axes.get_ylim(), axes.get_zlim())]
        if not self.camera.physical_aspect and self.name != '3D radiation':
            ranges[2] *= 4
        axes.set_box_aspect(ranges)
        # A deliberate camera reset invalidates the fitted projection scale.
        if hasattr(axes, '_fit_key'):
            axes._fit_key = None

    def _style(self):
        background = '#111c28' if self.dark else '#f6f8fa'
        foreground = '#dce7f0' if self.dark else '#263746'
        self.figure.set_facecolor(background)
        for axes in self.figure.axes:
            axes.set_facecolor(background)
            axes.tick_params(colors=foreground, labelsize=8)
            axes.title.set_color(foreground)
            axes.xaxis.label.set_color(foreground); axes.yaxis.label.set_color(foreground)
            for spine in axes.spines.values():
                spine.set_color('#627180')
            if getattr(axes, 'name', '') == '3d':
                axes.zaxis.label.set_color(foreground)
                for axis in (axes.xaxis, axes.yaxis, axes.zaxis):
                    axis.set_pane_color((.08, .13, .18, 1) if self.dark else (.94, .96, .97, 1))
                axes.grid(bool(self.options.get('mesh', False)))
        axes = self.axes()
        if self.is_3d() and not self.options.get('cad_view'):
            label = 'ORTHOGRAPHIC' if self.camera.projection == 'ortho' else 'PERSPECTIVE'
            if self.name != '3D radiation':
                label += '  ·  TRUE ASPECT' if self.camera.physical_aspect else '  ·  Z ×4 DISPLAY'
            axes.text2D(.02, .02, label, transform=axes.transAxes, color=foreground, fontsize=8)

    def set_camera(self, *, preset=None, projection=None, physical_aspect=None):
        self._camera_from_axes()
        if preset:
            self.preset_choice.SetStringSelection(preset)
            self.camera.elevation, self.camera.azimuth = PRESETS[preset]
            self.camera.roll = 0
        if projection:
            self.camera.projection = projection
            self.projection_button.SetValue(projection=='persp');self.projection_button.SetLabel('Persp' if projection=='persp' else 'Ortho')
        if physical_aspect is not None:
            self.camera.physical_aspect = physical_aspect
        self._apply_camera()
        self.render()

    def fit(self):
        axes = self.axes()
        if axes and self.home:
            if self.name in ('PCB enclosure','Field probes') and not self.is_3d():
                from .cad_view import framing_bounds, fit_2d
                bounds = framing_bounds(self.name,self.arguments)
                if bounds:
                    width,height = self.canvas.GetClientSize()
                    xlim,ylim = fit_2d(bounds,width*(.9 if len(self.figure.axes)>1 else 1),height)
                    axes.set(xlim=xlim,ylim=ylim); self.home = self._bounds(); self.canvas.draw_idle()
                    return
            axes.set_xlim(self.home[0]); axes.set_ylim(self.home[1])
            if self.is_3d():
                axes.set_zlim(self.home[2])
                self._apply_camera()
            self.canvas.draw_idle()

    def fit_region(self):
        """Show the complete study crop without changing the simulation domain."""
        if not self.options.get('cad_view') or self.axes() is None:
            return
        from .cad_view import framing_bounds, fit_2d
        bounds = framing_bounds(self.name,self.arguments,focus=False)
        if not bounds: return self.fit()
        if not self.is_3d():
            width,height = self.canvas.GetClientSize()
            xlim,ylim = fit_2d(bounds,width*(.9 if len(self.figure.axes)>1 else 1),height)
            self.axes().set(xlim=xlim,ylim=ylim)
        else:
            x0,x1,y0,y1,z0,z1 = bounds
            self.axes().set(xlim=(x0,x1),ylim=(y0,y1),zlim=(z0,z1 or .01))
            self._apply_camera()
        self.canvas.draw_idle()

    def zoom(self, scale, anchor=None):
        self._camera_from_axes()
        axes = self.axes()
        if axes is None:
            return
        if self.name=='Radiation pattern':
            axes.set_ylim(0,max(1e-8,axes.get_ylim()[1]*scale));self.canvas.draw_idle();return
        for index, (get, set_) in enumerate([(axes.get_xlim, axes.set_xlim), (axes.get_ylim, axes.set_ylim)] + (
                [(axes.get_zlim, axes.set_zlim)] if self.is_3d() else [])):
            lo, hi = get(); center = anchor[index] if anchor is not None and index<2 and not self.is_3d() else (lo+hi)/2
            set_(center+(lo-center)*scale, center+(hi-center)*scale)
        self._apply_camera()
        self.canvas.draw_idle()

    def set_samples(self, rows):
        self.picking = rows

    def set_mode(self, mode):
        if mode not in self.mode_buttons:
            raise ValueError('Unknown viewport interaction mode: '+str(mode))
        if mode == 'Orbit' and not self.is_3d():
            mode = 'Probe'
        if self.name=='Radiation pattern' and mode in ('Pan','Zoom'): mode='Probe'
        self.interaction = mode
        self.press = None
        self._configure_interaction()
        self.canvas.SetFocus()

    def _configure_interaction(self):
        axes = self.axes()
        if axes is None:
            return
        self.camera_controls.Show(self.controls_visible and self.is_3d())
        self.mode_buttons['Orbit'].Show(self.controls_visible and self.is_3d())
        self.Layout()
        # Release Matplotlib's 2D navigation lock before changing modes.
        current = str(self.toolbar.mode).lower()
        if current:
            self.toolbar.pan() if 'pan' in current else self.toolbar.zoom()
        if self.is_3d():
            mappings = {'Orbit': dict(rotate_btn=1, pan_btn=2, zoom_btn=3),
                        'Pan': dict(rotate_btn=3, pan_btn=[1, 2], zoom_btn=[]),
                        'Zoom': dict(rotate_btn=3, pan_btn=2, zoom_btn=1),
                        'Probe': dict(rotate_btn=3, pan_btn=2, zoom_btn=[])}
            axes.mouse_init(**mappings[self.interaction])
        elif self.interaction == 'Pan':
            self.toolbar.pan()
        elif self.interaction == 'Zoom':
            self.toolbar.zoom()
        elif self.interaction == 'Orbit':
            self.interaction = 'Probe'
        for mode, button in self.mode_buttons.items():
            button.SetValue(mode == self.interaction)
            button.Enable((mode != 'Orbit' or self.is_3d()) and not(self.name=='Radiation pattern' and mode in ('Pan','Zoom')))
        hints = {'Orbit': 'Drag to orbit · wheel zoom', 'Pan': 'Drag to pan · wheel zoom',
                 'Zoom': 'Drag to zoom · wheel zoom', 'Probe': 'Hover · click sample · middle / Shift drag pan'}
        self.interaction_hint.SetLabel(hints[self.interaction])
        if self.name=='Radiation pattern': self.interaction_hint.SetLabel('Click original angular sample · wheel radial zoom · F fits the full pattern')
        self.canvas.SetCursor(wx.Cursor(wx.CURSOR_CROSS if self.interaction == 'Probe' else wx.CURSOR_HAND))

    def _pick(self, event):
        if self.name=='Radiation pattern' and self.axes() is not None and self.picking:
            points=np.array([(row['angle_rad'],row['relative_e']) for row in self.picking])
            pixels=self.axes().transData.transform(points)
            distance=np.sum((pixels-np.array([event.x,event.y]))**2,axis=1)
            low,high=self.axes().get_ylim()
            distance[(points[:,1]<low)|(points[:,1]>high)]=np.inf
            index=int(np.argmin(distance))
            return self.picking[index] if distance[index]<=14**2 else None
        if self.is_3d():
            points = [row['display_xyz'] if 'display_xyz' in row else
                      (row['x_mm'], row['y_mm'], row['z_mm']) for row in self.picking]
            index = closest_projected(points, self.axes(), event.x, event.y)
            return self.picking[index] if index is not None else None
        return None

    def _press(self, event):
        self.canvas.SetFocus()
        if getattr(event,'dblclick',False) and event.button==1:
            self.fit();self.press=None;return
        axes=self.axes()
        if self.name!='Radiation pattern' and axes is not None and not self.is_3d() and event.inaxes is axes and not self.toolbar.mode and (
                event.button==2 or (event.button==1 and getattr(event,'key',None)=='shift')):
            self._pan_start=(event.x,event.y,self._bounds(),axes.transData.inverted().frozen())
            self.press=None;return
        self.press=(event.x,event.y) if event.button==1 else None

    def _release(self, event):
        if self._pan_start is not None:
            self._pan_start=None;self.press=None;return
        self._camera_from_axes()
        sample=self._pick(event) if self.name=='Radiation pattern' else None
        # Polar wedge containment can reject its seam even at a visible stored
        # sample. Accept only an actual projected sample hit, never an estimate.
        hit=event.inaxes is self.axes() or (self.name=='Radiation pattern' and sample is not None)
        if (self.interaction == 'Probe' and self.press and event.button == 1 and hit and
                not self.toolbar.mode and math.hypot(event.x-self.press[0], event.y-self.press[1]) < 4):
            self.callback(self.name, event, sample if self.name=='Radiation pattern' else self._pick(event), True)
        self.press = None

    def _hover(self, event):
        if self._pan_start is not None:
            x,y,bounds,inverse=self._pan_start
            start=inverse.transform((x,y));current=inverse.transform((event.x,event.y));delta=current-start
            self.axes().set_xlim(bounds[0][0]-delta[0],bounds[0][1]-delta[0])
            self.axes().set_ylim(bounds[1][0]-delta[1],bounds[1][1]-delta[1])
            self.canvas.draw_idle();return
        sample=self._pick(event) if self.name=='Radiation pattern' else None
        hit=event.inaxes is self.axes() or (self.name=='Radiation pattern' and sample is not None)
        if (self.press or self.toolbar.mode or not hit or
                time.monotonic()-self.last_hover < .08):
            return
        self.last_hover = time.monotonic()
        self.callback(self.name, event, sample if self.name=='Radiation pattern' else self._pick(event), False)

    def _scroll(self, event):
        if event.inaxes is self.axes() and self.axes() is not None:
            anchor=(event.xdata,event.ydata) if not self.is_3d() and event.xdata is not None and event.ydata is not None else None
            self.zoom(.85 if event.button == 'up' else 1/.85,anchor=anchor)

    def _key(self, event):
        modes = {'o': 'Orbit', 'p': 'Pan', 'z': 'Zoom', 'i': 'Probe'}
        if event.key in modes:
            self.set_mode(modes[event.key])
        elif event.key in ('f', 'home'):
            self.fit()
        elif event.key in ('+', '='):
            self.zoom(.85)
        elif event.key == '-':
            self.zoom(1/.85)
        elif event.key in ('1', '2', '3', '4', '5'):
            self.set_camera(preset=list(PRESETS)[int(event.key)-1])

    def set_selection(self, row=None, *, pins=None, profile=None):
        self.selection = row
        if pins is not None:
            self.markers = pins
        if profile is not None:
            self.profile = profile
        self._draw_markers()
        self.canvas.draw_idle()

    def _draw_markers(self):
        axes = self.axes()
        if axes is None:
            return
        for artist in list(axes.lines)+list(axes.collections)+list(axes.texts):
            if artist.get_gid() == 'inspection-marker':
                artist.remove()
        if self.name not in ('Field probes', '3D fields', '3D radiation','Radiation pattern'):
            return
        bounds = self._bounds()
        for row, color in [(row, '#41d9cb') for row in self.markers] + (
                [(self.selection, '#ff566a')] if self.selection else []):
            if self.name=='Radiation pattern' and row.get('kind')=='radiation':
                matches=[sample for sample in self.picking if sample.get('theta_index')==row.get('theta_index') and sample.get('phi_index')==row.get('phi_index')]
                if not matches: continue
                x,y,z=matches[0]['angle_rad'],matches[0]['relative_e'],0
            elif self.name == '3D radiation' and row.get('kind') == 'radiation':
                x, y, z = row['display_xyz']
            elif self.name in ('Field probes','3D fields') and row.get('kind') == 'field':
                if not self.is_3d() and self.arguments:
                    field=self.arguments.get('thermal',self.arguments.get('field',{}))
                    if abs(row['z_mm']-field.get('z_mm',row['z_mm']))>1e-9: continue
                x, y, z = row['x_mm'], row['y_mm'], row['z_mm']
            else:
                continue
            artist = axes.scatter([x], [y], [z], s=60, color=color, edgecolor='#102536', zorder=20) if self.is_3d() else axes.scatter([x], [y], s=60, color=color, edgecolor='#102536', zorder=20)
            artist.set_gid('inspection-marker')
        axes.set_xlim(bounds[0]); axes.set_ylim(bounds[1])
        if self.is_3d():
            axes.set_zlim(bounds[2])
        if self.profile:
            start, end = self.profile
            artist, = axes.plot([start[0], end[0]], [start[1], end[1]],
                                *([[start[2], end[2]]] if self.is_3d() else []),
                                color='#41d9cb', linewidth=2, zorder=21)
            artist.set_gid('inspection-marker')

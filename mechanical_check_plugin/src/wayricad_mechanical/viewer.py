"""Hardware-accelerated native conflict explorer with graceful software 3D fallback."""
import math
import wx

try:
    from wx import glcanvas
    from OpenGL import GL as gl
    from OpenGL import GLU as glu
    HAS_OPENGL = True
except Exception:
    glcanvas = None
    gl = None
    glu = None
    HAS_OPENGL = False


class _SoftwareScene(wx.Panel):
    """Zero-dependency interactive 3D-projected fallback when PyOpenGL is unavailable."""

    def __init__(self, parent):
        super().__init__(parent)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize((360, 280))
        self.bodies = []
        self.refs = set()
        self.issue = None
        self.drag = None
        self.center = [0.0, 0.0, 0.0]
        self.span = 100.0
        self.zoom = 1.0
        self.yaw = -1.0
        self.pitch = 0.75
        self.isolate = True
        self.ghost = True
        self.section = False
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_SIZE, lambda e: self.Refresh())
        self.Bind(wx.EVT_LEFT_DOWN, self.down)
        self.Bind(wx.EVT_RIGHT_DOWN, self.down)
        self.Bind(wx.EVT_LEFT_UP, self.up)
        self.Bind(wx.EVT_RIGHT_UP, self.up)
        self.Bind(wx.EVT_MOTION, self.motion)
        self.Bind(wx.EVT_MOUSEWHEEL, self.wheel)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, lambda e: setattr(self, 'drag', None))
        self.SetToolTip('Software 3D fallback (install PyOpenGL for shaded hardware 3D).\nDrag to orbit · Right-drag to pan · Wheel to zoom.')

    def set_report(self, report):
        self.bodies = report.get('bodies', [])
        self.issue = None
        self.fit()

    def select(self, issue):
        self.issue = issue
        self.fit(issue['refs'])

    def fit(self, refs=None):
        self.refs = set(refs or [])
        if not refs:
            self.issue = None
        bodies = [b for b in self.bodies if not refs or b['ref'] in refs]
        if not bodies:
            self.Refresh()
            return
        lo = [min(b['bounds'][i] for b in bodies) for i in range(3)]
        hi = [max(b['bounds'][i + 3] for b in bodies) for i in range(3)]
        self.center = [(a + b) / 2.0 for a, b in zip(lo, hi)]
        self.span = max(4.0, math.sqrt(sum((b - a) ** 2 for a, b in zip(lo, hi))))
        self.zoom = 1.0
        self.Refresh()

    def focus_contact(self):
        if not self.issue:
            return
        bounds = self.issue.get('conflict_bounds')
        if bounds:
            self.center = [(bounds[i] + bounds[i + 3]) / 2.0 for i in range(3)]
            self.span = max(2.0, math.sqrt(sum((bounds[i + 3] - bounds[i]) ** 2 for i in range(3))))
        elif self.issue.get('points'):
            points = self.issue['points'][0]
            self.center = [sum(p[i] for p in points) / len(points) for i in range(3)]
            self.span = max(3.0, math.dist(*points[:2]) * 4.0) if len(points) >= 2 else 10.0
        self.zoom = 1.4
        self.Refresh()

    def down(self, event):
        self.drag = (event.GetPosition(), event.RightDown() or event.ShiftDown())
        if not self.HasCapture():
            self.CaptureMouse()

    def up(self, event):
        self.drag = None
        if self.HasCapture():
            self.ReleaseMouse()

    def motion(self, event):
        if self.drag is None:
            return
        previous, pan = self.drag
        pos = event.GetPosition()
        dx, dy = pos.x - previous.x, pos.y - previous.y
        if pan:
            amount = self.span / max(self.GetClientSize().height, 1) / self.zoom
            self.center[0] += (-math.sin(self.yaw) * dx + math.cos(self.yaw) * math.sin(self.pitch) * dy) * amount
            self.center[1] += (math.cos(self.yaw) * dx + math.sin(self.yaw) * math.sin(self.pitch) * dy) * amount
            self.center[2] += math.cos(self.pitch) * dy * amount
        else:
            self.yaw -= dx * 0.008
            self.pitch = max(-1.5, min(1.5, self.pitch + dy * 0.008))
        self.drag = (pos, pan)
        self.Refresh()

    def wheel(self, event):
        self.zoom = max(0.1, min(30.0, self.zoom * math.exp(event.GetWheelRotation() * 0.001)))
        self.Refresh()

    def _project(self, pt, w, h):
        scale = min(w, h) * 0.72 * self.zoom / max(self.span, 1e-3)
        x = pt[0] - self.center[0]
        y = pt[1] - self.center[1]
        z = pt[2] - self.center[2]
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        rx = -sy * x + cy * y
        ry = -cy * sp * x - sy * sp * y + cp * z
        return int(round(w * 0.5 + rx * scale)), int(round(h * 0.5 - ry * scale))

    def _draw_box(self, dc, bounds, w, h):
        x0, y0, z0, x1, y1, z1 = bounds
        corners = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        pts = [self._project(c, w, h) for c in corners]
        edges = ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7))
        for a, b in edges:
            dc.DrawLine(pts[a][0], pts[a][1], pts[b][0], pts[b][1])

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        w, h = self.GetClientSize()
        dark = wx.SystemSettings.GetAppearance().IsDark()
        dc.SetBackground(wx.Brush(wx.Colour(26, 36, 44) if dark else wx.Colour(246, 247, 249)))
        dc.Clear()
        if w <= 0 or h <= 0:
            return
        for body in self.bodies:
            if body['kind'] != 'board' and self.refs and self.isolate and body['ref'] not in self.refs:
                continue
            bounds = body.get('bounds')
            if not bounds:
                continue
            kind = body['kind']
            if kind == 'board':
                colour = wx.Colour(44, 124, 100)
            elif kind in ('hardware envelope', 'hole allowance'):
                colour = wx.Colour(238, 164, 56)
            elif body['ref'] in self.refs:
                colour = wx.Colour(88, 166, 255)
            else:
                colour = wx.Colour(140, 155, 170)
            dc.SetPen(wx.Pen(colour, 2 if body['ref'] in self.refs else 1))
            self._draw_box(dc, bounds, w, h)
        if self.issue:
            dc.SetPen(wx.Pen(wx.Colour(240, 42, 36), 3))
            if self.issue.get('conflict_bounds'):
                self._draw_box(dc, self.issue['conflict_bounds'], w, h)
            elif self.issue.get('points'):
                pts = [self._project(p, w, h) for p in self.issue['points'][0]]
                for a, b in zip(pts, pts[1:]):
                    dc.DrawLine(a[0], a[1], b[0], b[1])
        dc.SetTextForeground(wx.Colour(180, 192, 206) if dark else wx.Colour(70, 82, 96))
        dc.DrawText('Software 3D Wireframe (install PyOpenGL for shaded 3D)', 10, 8)


if HAS_OPENGL:
    class Scene(glcanvas.GLCanvas):
        def __init__(self, parent):
            attrs = [glcanvas.WX_GL_RGBA, glcanvas.WX_GL_DOUBLEBUFFER, glcanvas.WX_GL_DEPTH_SIZE, 24,
                     glcanvas.WX_GL_SAMPLE_BUFFERS, 1, glcanvas.WX_GL_SAMPLES, 4, 0]
            if not glcanvas.GLCanvas.IsDisplaySupported(attrs):
                attrs = [glcanvas.WX_GL_RGBA, glcanvas.WX_GL_DOUBLEBUFFER, glcanvas.WX_GL_DEPTH_SIZE, 24, 0]
            super().__init__(parent, attribList=attrs)
            self.context = None
            self.SetMinSize((360, 280))
            self.bodies = []
            self.refs = set()
            self.issue = None
            self.drag = None
            self.center = [0, 0, 0]
            self.span = 100
            self.zoom = 1
            self.yaw = -1.0
            self.pitch = .75
            self.isolate = True
            self.ghost = True
            self.section = False
            self.lists = {}
            self.initialized = False
            self.Bind(wx.EVT_PAINT, self.paint)
            self.Bind(wx.EVT_SIZE, lambda e: self.Refresh())
            self.Bind(wx.EVT_LEFT_DOWN, self.down)
            self.Bind(wx.EVT_RIGHT_DOWN, self.down)
            self.Bind(wx.EVT_LEFT_UP, self.up)
            self.Bind(wx.EVT_RIGHT_UP, self.up)
            self.Bind(wx.EVT_MOTION, self.motion)
            self.Bind(wx.EVT_MOUSEWHEEL, self.wheel)
            self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, lambda e: setattr(self, 'drag', None))
            self.Bind(wx.EVT_WINDOW_DESTROY, self.dispose)
            self.SetToolTip('Drag to orbit · Right-drag to pan · Wheel to zoom.\nRed shows the intersecting volume in X-ray; grey shows actual STEP surfaces.')

        def _ensure_context(self):
            if self.context is None:
                self.context = glcanvas.GLContext(self)
            self.SetCurrent(self.context)
            self.initialized = True

        def dispose(self, event):
            if event.GetEventObject() is self and self.initialized and self.context is not None:
                try:
                    self.SetCurrent(self.context)
                    for display in self.lists.values():
                        gl.glDeleteLists(display, 1)
                except Exception:
                    pass
                self.lists.clear()
            event.Skip()

        def set_report(self, report):
            if self.initialized and self.context is not None and self.IsShownOnScreen():
                try:
                    self.SetCurrent(self.context)
                    for display in self.lists.values():
                        gl.glDeleteLists(display, 1)
                except Exception:
                    pass
            self.lists = {}
            self.bodies = report['bodies']
            self.issue = None
            self.fit()

        def select(self, issue):
            self.issue = issue
            self.fit(issue['refs'])

        def fit(self, refs=None):
            self.refs = set(refs or [])
            if not refs:
                self.issue = None
            bodies = [b for b in self.bodies if not refs or b['ref'] in refs]
            if not bodies:
                return
            lo = [min(b['bounds'][i] for b in bodies) for i in range(3)]
            hi = [max(b['bounds'][i + 3] for b in bodies) for i in range(3)]
            self.center = [(a + b) / 2 for a, b in zip(lo, hi)]
            self.span = max(4, math.sqrt(sum((b - a) ** 2 for a, b in zip(lo, hi))))
            self.zoom = 1
            self.Refresh()

        def focus_contact(self):
            if not self.issue:
                return
            bounds = self.issue.get('conflict_bounds')
            if bounds:
                self.center = [(bounds[i] + bounds[i + 3]) / 2 for i in range(3)]
                self.span = max(2, math.sqrt(sum((bounds[i + 3] - bounds[i]) ** 2 for i in range(3))))
            elif self.issue.get('points'):
                points = self.issue['points'][0]
                self.center = [sum(p[i] for p in points) / len(points) for i in range(3)]
                self.span = max(3, math.dist(*points) * 4)
            self.zoom = 1.4
            self.Refresh()

        def down(self, event):
            self.drag = (event.GetPosition(), event.RightDown() or event.ShiftDown())
            if not self.HasCapture():
                self.CaptureMouse()

        def up(self, event):
            self.drag = None
            if self.HasCapture():
                self.ReleaseMouse()

        def motion(self, event):
            if self.drag is None:
                return
            previous, pan = self.drag
            pos = event.GetPosition()
            dx, dy = pos.x - previous.x, pos.y - previous.y
            if pan:
                amount = self.span / max(self.GetClientSize().height, 1) / self.zoom
                self.center[0] += (-math.sin(self.yaw) * dx + math.cos(self.yaw) * math.sin(self.pitch) * dy) * amount
                self.center[1] += (math.cos(self.yaw) * dx + math.sin(self.yaw) * math.sin(self.pitch) * dy) * amount
                self.center[2] += math.cos(self.pitch) * dy * amount
            else:
                self.yaw -= dx * .008
                self.pitch = max(-1.5, min(1.5, self.pitch + dy * .008))
            self.drag = (pos, pan)
            self.Refresh()

        def wheel(self, event):
            self.zoom = max(.1, min(30, self.zoom * math.exp(event.GetWheelRotation() * .001)))
            self.Refresh()

        def display_list(self, key, mesh):
            if key in self.lists:
                return self.lists[key]
            display = gl.glGenLists(1)
            self.lists[key] = display
            gl.glNewList(display, gl.GL_COMPILE)
            gl.glBegin(gl.GL_TRIANGLES)
            vertices = mesh['vertices']
            for face in mesh['faces']:
                a, b, c = [vertices[i] for i in face]
                u = [b[i] - a[i] for i in range(3)]
                v = [c[i] - a[i] for i in range(3)]
                n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
                length = math.sqrt(sum(x * x for x in n))
                if length < 1e-15:
                    continue
                gl.glNormal3f(*(x / length for x in n))
                for point in (a, b, c):
                    gl.glVertex3f(*point)
            gl.glEnd()
            gl.glEndList()
            return display

        def draw_body(self, index, body, alpha=1):
            if not body.get('mesh'):
                return
            kind = body['kind']
            active = body['ref'] in self.refs
            color = (.17, .48, .39) if kind == 'board' else (.64, .68, .74) if active else (.55, .62, .68)
            if kind in ('hardware envelope', 'hole allowance'):
                color = (.94, .65, .22)
            gl.glColor4f(*color, alpha)
            gl.glCallList(self.display_list(('body', index), body['mesh']))

        def paint(self, event):
            dc = wx.PaintDC(self)
            if not self.IsShownOnScreen():
                return
            self._ensure_context()
            factor = self.GetContentScaleFactor()
            size = self.GetClientSize()
            width, height = int(size.width * factor), int(size.height * factor)
            if width <= 0 or height <= 0:
                return
            gl.glViewport(0, 0, width, height)
            gl.glClearColor(*((.10, .14, .17, 1) if wx.SystemSettings.GetAppearance().IsDark() else (.97, .97, .97, 1)))
            gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
            gl.glEnable(gl.GL_MULTISAMPLE)
            gl.glEnable(gl.GL_DEPTH_TEST)
            gl.glDepthFunc(gl.GL_LEQUAL)
            gl.glEnable(gl.GL_BLEND)
            gl.glBlendFunc(gl.GL_SRC_ALPHA, gl.GL_ONE_MINUS_SRC_ALPHA)
            gl.glDisable(gl.GL_CULL_FACE)
            gl.glMatrixMode(gl.GL_PROJECTION)
            gl.glLoadIdentity()
            distance = self.span * 1.8 / self.zoom
            glu.gluPerspective(36, width / height, max(.001, distance / 1000), max(10000, distance * 100))
            gl.glMatrixMode(gl.GL_MODELVIEW)
            gl.glLoadIdentity()
            direction = [math.cos(self.yaw) * math.cos(self.pitch), math.sin(self.yaw) * math.cos(self.pitch), math.sin(self.pitch)]
            eye = [self.center[i] + direction[i] * distance for i in range(3)]
            glu.gluLookAt(*eye, *self.center, 0, 0, 1)
            gl.glEnable(gl.GL_LIGHTING)
            gl.glEnable(gl.GL_LIGHT0)
            gl.glEnable(gl.GL_LIGHT1)
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_POSITION, [.2, -.4, 1, 0])
            gl.glLightfv(gl.GL_LIGHT0, gl.GL_DIFFUSE, [.82, .85, .9, 1])
            gl.glLightfv(gl.GL_LIGHT1, gl.GL_POSITION, [-.8, .3, .3, 0])
            gl.glLightfv(gl.GL_LIGHT1, gl.GL_DIFFUSE, [.38, .42, .46, 1])
            gl.glLightModelfv(gl.GL_LIGHT_MODEL_AMBIENT, [.28, .28, .30, 1])
            gl.glLightModeli(gl.GL_LIGHT_MODEL_TWO_SIDE, gl.GL_TRUE)
            gl.glEnable(gl.GL_NORMALIZE)
            gl.glEnable(gl.GL_COLOR_MATERIAL)
            gl.glColorMaterial(gl.GL_FRONT_AND_BACK, gl.GL_AMBIENT_AND_DIFFUSE)
            gl.glMaterialfv(gl.GL_FRONT_AND_BACK, gl.GL_SPECULAR, [.4, .4, .4, 1])
            gl.glMaterialf(gl.GL_FRONT_AND_BACK, gl.GL_SHININESS, 45)
            boards = []
            for i, body in enumerate(self.bodies):
                if body['kind'] == 'board':
                    boards.append((i, body))
                    continue
                if self.refs and self.isolate and body['ref'] not in self.refs:
                    continue
                self.draw_body(i, body)
            for i, body in boards:
                if self.section:
                    gl.glClipPlane(gl.GL_CLIP_PLANE0, [0, 1, 0, -self.center[1]])
                    gl.glEnable(gl.GL_CLIP_PLANE0)
                gl.glDepthMask(gl.GL_FALSE if self.ghost else gl.GL_TRUE)
                self.draw_body(i, body, .24 if self.ghost else 1)
                gl.glDepthMask(gl.GL_TRUE)
                gl.glDisable(gl.GL_CLIP_PLANE0)
            if self.issue:
                gl.glDisable(gl.GL_LIGHTING)
                contact = self.issue.get('conflict_mesh')
                if contact and contact['faces']:
                    gl.glDisable(gl.GL_DEPTH_TEST)
                    gl.glColor4f(.96, .12, .10, .95)
                    gl.glCallList(self.display_list(('issue', self.issue['id']), contact))
                    gl.glEnable(gl.GL_DEPTH_TEST)
                points = self.issue.get('points')
                if points:
                    gl.glDisable(gl.GL_DEPTH_TEST)
                    gl.glColor3f(.85, .15, .08)
                    try:
                        gl.glLineWidth(3.0)
                    except Exception:
                        gl.glLineWidth(1.0)
                    gl.glBegin(gl.GL_LINES)
                    for point in points[0]:
                        gl.glVertex3f(*point)
                    gl.glEnd()
                    gl.glPointSize(8)
                    gl.glBegin(gl.GL_POINTS)
                    for point in points[0]:
                        gl.glVertex3f(*point)
                    gl.glEnd()
                    gl.glEnable(gl.GL_DEPTH_TEST)
            gl.glFlush()
            self.SwapBuffers()
else:
    Scene = _SoftwareScene

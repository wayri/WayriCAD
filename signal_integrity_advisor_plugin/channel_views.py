"""Native saved-copper channel and sampled response views."""

from math import hypot, log10
import wx

from .plot_probe import sample_at
from .preview_kit import PanZoomCanvas

_LAYER_COLOURS = ("#167892", "#4964a7", "#21836d", "#785da3", "#9a6c23")
_MODELED_COLOUR = "#92539c"
_UNRESOLVED_COLOUR = "#b5722a"
_PAD_ROLES = ("source", "receiver", "component")


def _nearest_point(points, x, y):
    candidate = points[0]
    best_distance = hypot(candidate[0] - x, candidate[1] - y)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        squared = dx * dx + dy * dy
        fraction = max(0., min(1., ((x - ax) * dx + (y - ay) * dy) / squared)) if squared else 0.
        point = ax + fraction * dx, ay + fraction * dy
        distance = hypot(point[0] - x, point[1] - y)
        if distance < best_distance:
            candidate, best_distance = point, distance
    return candidate


class ChannelBoard(PanZoomCanvas):
    """Use the Quick SI camera and exact saved stage coordinates."""

    def __init__(self, parent, select):
        super().__init__(parent, empty_text="Run channel to inspect saved copper and component pads.")
        self.on_pick = select
        self.y_direction = 1
        self.rows = ()
        self.layer = None
        self.selected = None
        self.colours = {}
        self.colouring = "Layer"
        self.resistance = {}
        self.maximum_resistance = 0.
        self._update_legend()
        # Board coordinates have the Y axis pointing down.
        self.SetToolTip("Click a stage to inspect it. Drag to pan, scroll to zoom, double-click to fit.")

    def show_stages(self, rows, *, fit=False):
        self.rows = tuple(rows)
        self.selected = None
        layers = dict.fromkeys(row["layer"] for row in self.rows if row.get("layer"))
        self.colours = {layer: _LAYER_COLOURS[i % len(_LAYER_COLOURS)]
                        for i, layer in enumerate(layers)}
        self.show_layer(self.layer if self.layer in layers else None)
        if fit and self.rows:
            self.fit()

    def show_layer(self, layer):
        self.layer = layer
        picks = []
        for index, row in sorted(self.visible(), key=lambda item: item[1]["kind"] not in _PAD_ROLES):
            points = self.points(row)
            if not points:
                continue
            paths = ((points[0],), (points[-1],)) if row["kind"] == "component" else (points,)
            picks.extend(dict(points=path, data=index, width_mm=row.get("width_mm") or 0) for path in paths)
        self.set_picks(picks)
        self.Refresh()

    def on_left_up(self, event):
        self.hover_screen = tuple(event.GetPosition())
        super().on_left_up(event)

    def refresh_pick_screens(self):
        if self.hover_screen is None:
            return
        for pick in self.picks:
            points = [self.project(point) for point in pick["points"]]
            pick["sx"], pick["sy"] = _nearest_point(points, *self.hover_screen)
            pick["r"] = self.scale * pick["width_mm"] / 2

    def _draw_picks_and_highlight(self, gc):
        # The selected outlines are already drawn by draw_scene().
        pass

    def show_colouring(self, choice, resistance):
        self.colouring = choice
        self.resistance = resistance
        self.maximum_resistance = max(resistance.values(), default=0.)
        self._update_legend()

    def _update_legend(self):
        legend = [(_MODELED_COLOUR, "Entered series pads"), (_UNRESOLVED_COLOUR, "Unresolved")]
        if self.colouring == "Copper resistance" and self.resistance:
            legend.extend(((self._resistance_colour(0.), "0 Ω"),
                           (self._resistance_colour(self.maximum_resistance),
                            f"{self.maximum_resistance:.3g} Ω / section")))
        elif self.colouring == "Model coverage":
            legend.append((_LAYER_COLOURS[0], "Supported line"))
        self.set_legend(legend)

    def _resistance_colour(self, value):
        fraction = value / self.maximum_resistance if self.maximum_resistance else 0.
        return wx.Colour(round(34 + 163 * fraction), round(122 - 58 * fraction),
                         round(151 - 89 * fraction))

    def set_highlight(self, data):
        self.selected = data
        self.Refresh()

    def visible(self):
        return ((i, row) for i, row in enumerate(self.rows)
                if not self.layer or not row.get("layer") or row["layer"] == self.layer)

    @staticmethod
    def points(row):
        if row.get("polyline_mm"):
            return row["polyline_mm"]
        if row.get("start_mm") is not None and row.get("end_mm") is not None:
            return (row["start_mm"], row["end_mm"])
        if row.get("position_mm") is not None:
            return (row["position_mm"],)
        return ()

    def scene_bounds(self):
        points = [point for _, row in self.visible() for point in self.points(row)]
        if points:
            xs, ys = zip(*points)
            # Enough space for adjacent pads or a single unresolved position.
            return (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)

    def has_content(self):
        return any(self.points(row) for _, row in self.visible())

    def draw_scene(self, gc, project):
        for index, row in self.visible():
            points = [project(p) for p in self.points(row)]
            if not points:
                continue
            selected = index == self.selected
            kind = row["kind"]
            if kind in _PAD_ROLES:
                colour = {"source": "#16875c", "receiver": "#a64342",
                          "component": _MODELED_COLOUR}[kind]
                gc.SetPen(wx.Pen("#253849" if selected else colour, 2))
                gc.SetBrush(wx.Brush(colour))
                radius = 6 if selected else 4
                for x, y in points:
                    if kind == "source":
                        gc.DrawEllipse(x - radius, y - radius, 2 * radius, 2 * radius)
                    else:
                        gc.DrawRectangle(x - radius, y - radius, 2 * radius, 2 * radius)
                continue
            resolved = kind == "line" and row.get("status") == "ok"
            colour = _UNRESOLVED_COLOUR
            if resolved and self.colouring == "Layer":
                colour = self.colours.get(row.get("layer"), _LAYER_COLOURS[0])
            elif index in self.resistance and self.colouring == "Copper resistance":
                colour = self._resistance_colour(self.resistance[index])
            elif resolved and self.colouring == "Model coverage":
                colour = _LAYER_COLOURS[0]
            width = max(2, round((row.get("width_mm") or 0) * self.scale))
            path = gc.CreatePath()
            path.MoveToPoint(*points[0])
            for point in points[1:]:
                path.AddLineToPoint(*point)
            if selected:
                gc.SetPen(wx.Pen("#23384a", width + 4))
                gc.StrokePath(path)
            if points[0] == points[-1] and all(point == points[0] for point in points):
                gc.SetPen(wx.Pen(colour, 2))
                gc.SetBrush(wx.TRANSPARENT_BRUSH)
                gc.DrawEllipse(points[0][0] - 5, points[0][1] - 5, 10, 10)
            else:
                gc.SetPen(wx.Pen(colour, width))
                gc.StrokePath(path)


_METRICS = (
    ("Loss", "dB", (("Insertion · S21", "insertion_loss_db"),
                    ("Input return · S11", "return_loss_db"),
                    ("Output return · S22", "output_return_loss_db"))),
    ("S21 phase", "°", (("S21 principal phase", "phase_deg"),)),
    ("Group delay", "ns", (("S21 group delay", "delay_ns"),)),
    ("Loaded transfer", "dB", (("Receiver / open-circuit source", "loaded_db"),)),
)
_PLOT_COLOURS = ("#137c92", "#9b5235", "#6558a8")


def _metric_value(sample, key):
    if key == "delay_ns":
        delay = sample.get("group_delay_s")
        return None if delay is None else delay * 1e9
    if key == "loaded_db":
        pair = sample.get("loaded_transfer")
        magnitude = hypot(*pair) if pair is not None else 0
        return None if magnitude == 0 else 20 * log10(magnitude)
    return sample.get(key)


class FrequencyPlot(wx.Panel):
    """Show only calculated samples and retain pinned frequencies across metrics."""

    metrics = tuple(metric[0] for metric in _METRICS)

    def __init__(self, parent, on_sample):
        super().__init__(parent)
        self.on_sample = on_sample
        self.samples = ()
        self.frequencies = ()
        self.metric = 0
        self.hover = None
        self.pinned = []
        self._image = self._axes = None
        self.SetMinSize((260, 175))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetCursor(wx.Cursor(wx.CURSOR_CROSS))
        self.SetToolTip("Point to inspect a sample. Click to pin a frequency. Right-click to clear pins.")
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_SIZE, self._resize)
        self.Bind(wx.EVT_MOTION, self._inspect)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._leave)
        self.Bind(wx.EVT_LEFT_DOWN, self._pin)
        self.Bind(wx.EVT_RIGHT_DOWN, self.clear_pins)
        self.show_metric(0)

    def show_result(self, network):
        old_frequencies = self.frequencies
        self.samples = tuple((network or {}).get("samples") or ())
        self.frequencies = tuple(sample["frequency_hz"] / 1e6 for sample in self.samples)
        if self.frequencies != old_frequencies:
            self.pinned.clear()
        self.show_metric(self.metric)

    def show_metric(self, index):
        self.metric = index
        _, self.unit, fields = _METRICS[index]
        self.labels = tuple(label for label, _ in fields)
        self.traces = tuple(tuple(_metric_value(sample, key) for sample in self.samples)
                            for _, key in fields)
        self.hover = None
        self._resize()
        self._report_probe()

    def _resize(self, event=None):
        self._image = self._axes = None
        self.Refresh()
        if event:
            event.Skip()

    def _inspect(self, event):
        self.hover = None
        if self._axes:
            left, top, right, bottom, x_min, x_max, y_min, y_max = self._axes
            x, y = event.GetPosition()
            if left <= x <= right and top <= y <= bottom:
                frequency = x_min + (x - left) / (right - left) * (x_max - x_min)
                value = y_max - (y - top) / (bottom - top) * (y_max - y_min)
                self.hover = sample_at(self.frequencies, self.traces, frequency, value)
                if self.hover is None:
                    # A sample with undefined metrics still has complex network evidence.
                    self.hover = sample_at(self.frequencies, (self.frequencies,), frequency, frequency)
        self._report_probe()
        event.Skip()

    def _report_probe(self):
        sample = self.hover or (self.pinned[-1] if self.pinned else None)
        self.on_sample(sample["sample"] if sample is not None else None)
        self.Refresh()

    def _leave(self, event):
        self.hover = None
        self._report_probe()
        event.Skip()

    def _pin(self, event):
        self._inspect(event)
        if self.hover and all(self.hover["sample"] != p["sample"] for p in self.pinned):
            self.pinned.append(self.hover)
            self.pinned = self.pinned[-8:]
        self._report_probe()

    def clear_pins(self, event=None):
        self.pinned.clear()
        self._report_probe()

    def _draw_axes(self, dc, width, height):
        dc.SetBackground(wx.Brush("#f8fafc"))
        dc.Clear()
        dc.SetTextForeground("#263746")
        left, top, right, bottom = 62, 38, width - 17, height - 46
        if right - left < 60 or bottom - top < 60:
            return
        values = [value for trace in self.traces for value in trace if value is not None]
        if not self.frequencies:
            dc.DrawText("Run a fully covered channel to show the response.", 16, 16)
            return
        x_min, x_max = self.frequencies[0], self.frequencies[-1]
        if x_min == x_max:
            x_min, x_max = max(0, x_min - .5), x_max + .5
        y_min, y_max = (min(values), max(values)) if values else (-1., 1.)
        extra = .05 * max(abs(y_min), abs(y_max), 1) if y_min == y_max else .06 * (y_max - y_min)
        y_min, y_max = y_min - extra, y_max + extra
        self._axes = left, top, right, bottom, x_min, x_max, y_min, y_max
        dc.SetPen(wx.Pen("#dce5eb"))
        for index in range(5):
            frac = index / 4
            x = round(left + (right - left) * frac)
            y = round(bottom - (bottom - top) * frac)
            dc.DrawLine(x, top, x, bottom)
            dc.DrawLine(left, y, right, y)
            dc.DrawText(f"{x_min + (x_max - x_min) * frac:.4g}", x - 12, bottom + 3)
            dc.DrawText(f"{y_min + (y_max - y_min) * frac:.4g}", 8, y - 7)
        dc.DrawText("Frequency (MHz)", (left + right) // 2 - 46, bottom + 23)
        dc.DrawText(self.unit, 8, top - 19)
        if not values:
            dc.DrawText("This metric is undefined at the sampled frequencies.", left + 12, top + 12)
        gc = wx.GraphicsContext.Create(dc)
        if not gc:
            return
        legend_x = left
        for trace, label, colour in zip(self.traces, self.labels, _PLOT_COLOURS):
            gc.SetPen(wx.Pen(colour, 2))
            dc.SetTextForeground(colour)
            dc.DrawText(label, legend_x, 8)
            legend_x += dc.GetTextExtent(label)[0] + 16
            path = gc.CreatePath()
            previous = None
            for frequency, value in zip(self.frequencies, trace):
                if value is None:
                    previous = None
                    continue
                x, y = self._project(frequency, value)
                if previous is None or (self.unit == "°" and abs(value - previous) > 180):
                    path.MoveToPoint(x, y)
                else:
                    path.AddLineToPoint(x, y)
                previous = value
            gc.StrokePath(path)
            # Single finite samples remain visible across an undefined interval.
            gc.SetBrush(wx.Brush(colour))
            for i, value in enumerate(trace):
                if (value is not None and (i == 0 or trace[i - 1] is None)
                        and (i + 1 == len(trace) or trace[i + 1] is None)):
                    x, y = self._project(self.frequencies[i], value)
                    gc.DrawEllipse(x - 2, y - 2, 4, 4)

    def _project(self, frequency, value):
        left, top, right, bottom, x_min, x_max, y_min, y_max = self._axes
        return (left + (frequency - x_min) * (right - left) / (x_max - x_min),
                bottom - (value - y_min) * (bottom - top) / (y_max - y_min))

    def paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        width, height = self.GetClientSize()
        if width <= 0 or height <= 0:
            return
        if self._image is None:
            self._image = wx.Bitmap(width, height)
            chart = wx.MemoryDC(self._image)
            self._draw_axes(chart, width, height)
            chart.SelectObject(wx.NullBitmap)
        dc.DrawBitmap(self._image, 0, 0)
        if self._axes:
            _, top, _, bottom, _, _, y_min, _ = self._axes
            markers = [*self.pinned, *([self.hover] if self.hover else [])]
            for marker in markers:
                x = round(self._project(marker["x"], y_min)[0])
                dc.SetPen(wx.Pen("#b06b31", 1))
                dc.DrawLine(x, top, x, bottom)

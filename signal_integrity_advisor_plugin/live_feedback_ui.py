"""Compact freshness and findings for the watched editor route."""
import wx

STATES = {
    "idle": ("Live ready", "Run SI to watch the reviewed endpoints."),
    "pending": ("Edits detected", "Waiting for the watched copper to settle."),
    "running": ("Updating", "Screening the current editor route in the background."),
    "current": ("Up to date", "Latest completed screen of the watched editor copper."),
    "geometry": ("Live geometry", "Reading current net copper from the originating PCB."),
    "paused": ("Paused", "Current editor copper has not been verified."),
}
SEVERITY = {"blocked": "Blocked", "review": "Review", "over_limit": "Over limit"}


class LiveFeedbackBar(wx.Panel):
    def __init__(self, parent, on_review):
        super().__init__(parent)
        self.state = "idle"
        self.findings = ()
        self._summary = ""
        self._copper = ""
        self.badge = wx.StaticText(self)
        self.badge.SetFont(self.badge.GetFont().Bold())
        self.summary = wx.StaticText(self, style=wx.ST_ELLIPSIZE_END)
        self.summary.SetMinSize((1, -1))
        self.review = wx.Button(self, label="Review findings", style=wx.BU_EXACTFIT)
        self.review.Bind(wx.EVT_BUTTON, on_review)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(self.badge, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(12))
        row.Add(self.summary, 1, wx.ALIGN_CENTER_VERTICAL)
        row.Add(self.review, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, self.FromDIP(8))
        self.SetSizer(row)
        self.set_state("idle")
        self.Hide()

    @property
    def is_current(self):
        return self.state == "current"

    @property
    def has_copper(self):
        return bool(self._copper)

    def set_state(self, state, explanation=None):
        self.state = state
        badge, description = STATES[state]
        text = explanation or description
        if state == "current":
            text = self._summary or text
        elif state == "geometry":
            text = self._copper or text
        elif state in ("pending", "running") and self._copper:
            text += " " + self._copper
        elif self._summary and state in ("pending", "running", "paused"):
            text += " Last route shown for context."
        self.badge.SetLabel(badge)
        self.summary.SetLabel(text)
        self.summary.SetToolTip(text)
        self.badge.SetToolTip(text)
        count = len(self.findings)
        self.review.SetLabel(f"Review {count} {'finding' if count == 1 else 'findings'}" if count else "Review findings")
        self.review.Show(bool(count))
        self.review.Enable(self.is_current)
        self.Layout()

    def clear(self):
        self.findings = ()
        self._summary = self._copper = ""

    def observe_copper(self, observation):
        if observation is None:
            self._copper = ""
            return None
        length = observation['track_length_mm']
        vias = observation['via_count']
        width = observation['width_min_mm']
        text = f"Current net geometry · {length:.3g} mm of tracks · {vias} vias."
        if width is not None:
            text += f" Narrowest track {width:.3g} mm."
        if text != self._copper:
            self._copper = text
            if self.state == "geometry":
                self.set_state("geometry")
        return observation['route_stamp']

    def set_report(self, report):
        feedback = report.get("routing_feedback") or {}
        summary = feedback.get("summary") or {}
        findings = feedback.get("findings", report.get("blockers"))
        self.findings = tuple(findings or ())
        route = report.get("route_summary") or {}
        parts = []
        status = feedback.get("analysis_status") or report.get("status")
        if status:
            parts.append(str(status).replace("_", " ").title())
        coverage = feedback.get("coverage_status")
        if coverage:
            parts.append("Coverage " + str(coverage).replace("_", " ").lower())
        length = summary.get("route_length_mm", route.get("length_mm"))
        delay = summary.get("delay_ns", report.get("delay_ns"))
        if length is not None:
            parts.append(f"{length:.3g} mm")
        if delay is not None:
            parts.append(f"{delay:.4g} ns")
        low = summary.get("impedance_min_ohm", route.get("modeled_impedance_min_ohm"))
        high = summary.get("impedance_max_ohm", route.get("modeled_impedance_max_ohm"))
        if low is not None and high is not None:
            display = f"{low:.3g}" if low == high else f"{low:.3g}–{high:.3g}"
            parts.append(f"Modeled Z₀ {display} Ω")
        self._summary = " · ".join(parts)
        self.set_state("current")

    def add_rows(self, table):
        for index, finding in enumerate(self.findings):
            status = SEVERITY.get(finding.get("severity"), "Review")
            layer = finding.get("layer")
            row = table.InsertItem(index, f"{status} · {layer}" if layer else status)
            message = finding.get("message") or ""
            action = finding.get("action") or ""
            table.SetItem(row, 1, " ".join(part for part in (message, action) if part))

    def finding(self, index):
        if self.is_current and 0 <= index < len(self.findings):
            return self.findings[index]
        return None

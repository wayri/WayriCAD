"""Signed junction headroom, computed only from the declared bounds and stored Tj."""
import math
from html import escape


def headroom(check, temperature):
    """Smallest available distance to a declared limit in kelvin."""
    if (check.get('status') not in ('FAIL', 'PASS') or temperature is None
            or not math.isfinite(temperature)):
        return None
    low, high = check.get('minimum_c'), check.get('maximum_c')
    if low is not None and high is not None and low > high:
        return None
    distances = []
    if low is not None:
        distances.append((temperature - low, 'Minimum'))
    if high is not None:
        distances.append((high - temperature, 'Maximum'))
    if not distances or not all(math.isfinite(item[0]) for item in distances):
        return None
    return min(distances)


class SampledMargins:
    """Stream frame decisions without retaining another transient history."""

    def __init__(self, limits):
        self.checks = {row['reference']: row for row in (limits or {}).get('rows', [])}
        self.count = 0
        self.worst = {}
        self.valid = {}
        self.first_violation = {}

    def observe(self, time_s, components):
        self.count += 1
        seen = set()
        for part in components:
            ref = part['reference']
            if ref in seen:
                raise ValueError('Duplicate component in transient frame: ' + ref)
            seen.add(ref)
            value = part.get('junction_c')
            if part.get('temperature_kind') == 'body':
                continue
            margin = headroom(self.checks.get(ref, {}), value)
            if margin is None:
                continue
            self.valid[ref] = self.valid.get(ref, 0) + 1
            distance, side = margin
            if ref not in self.worst or distance < self.worst[ref][0]:
                self.worst[ref] = (distance, side, time_s, value)
            if distance < 0:
                self.first_violation.setdefault(ref, time_s)

    @property
    def status(self):
        if self.first_violation:
            return 'FAIL'
        if not self.count or not self.checks or any(
                self.valid.get(ref, 0) != self.count for ref in self.checks):
            return 'UNKNOWN'
        return 'Within sampled limits'

    def html(self):
        if not self.count or not self.checks:
            return ''
        rows = []
        for ref in sorted(self.checks, key=lambda key: (self.worst.get(key, (math.inf,))[0], key)):
            values = self.worst.get(ref)
            coverage = self.valid.get(ref, 0)
            result = ('FAIL' if ref in self.first_violation else
                      'UNKNOWN' if coverage != self.count else 'Within samples')
            fields = ((f'{values[0]:.6g}', values[1], f'{values[2]:.6g}', f'{values[3]:.6g}')
                      if values else ('Unknown', '—', '—', '—'))
            first = f'{self.first_violation[ref]:.6g}' if ref in self.first_violation else '—'
            cells = (ref, *fields, first, f'{coverage}/{self.count}', result)
            rows.append('<tr>' + ''.join('<td>' + escape(cell) + '</td>' for cell in cells) + '</tr>')
        return ('<h2>Transient junction headroom</h2><p>Negative margins exceed a limit. '
                'Times refer to stored samples only. Excursions between frames can be missed. '
                'Missing junction estimates and body temperatures cannot establish compliance.</p>'
                '<table><tr><th>Part</th><th>Worst margin K</th><th>Bound</th><th>Worst time s</th>'
                '<th>Tj at worst °C</th><th>First violation s</th><th>Checked frames</th>'
                '<th>Result</th></tr>' + ''.join(rows) + '</table>')

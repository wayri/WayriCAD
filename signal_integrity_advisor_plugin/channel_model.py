"""Calculated reciprocal two-ports in SI units, exp(+j omega t).

Port 1 faces the source, port 2 faces the receiver. Currents enter each
port. For common real Z, a,b=(V +/- Z I)/(2 sqrt(Z)), b_i=sum Sij a_j.
Extraction, coverage and engineering decisions belong to the caller.
"""
from __future__ import annotations

import cmath
import math
import sys
from collections.abc import Mapping, Sequence
from numbers import Real
from typing import NamedTuple

BACKEND_VERSION = "quick-si-channel/1"
_RLGC = ("r_ohm_per_m", "l_h_per_m", "g_s_per_m", "c_f_per_m")


class _S(NamedTuple):
    s11: complex
    s21: complex
    s12: complex
    s22: complex


_THRU = _S(0j, 1+0j, 1+0j, 0j)
_OPEN = _S(1+0j, 0j, 0j, 1+0j)


def _number(value, name, positive=False):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be a real number")
    value = float(value)
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError(f"{name} must be finite and {'positive' if positive else 'nonnegative'}")
    return value


def _prepare(stage, count):
    if not isinstance(stage, Mapping):
        raise ValueError("Expected a stage mapping")
    kind = stage.get("kind")
    if kind == "line":
        length = _number(stage.get("length_m"), "length_m", True)
        columns = []
        for key in _RLGC:
            raw = stage.get(key)
            values = raw if isinstance(raw, Sequence) else (raw,)
            if values is raw and len(values) != count:
                raise ValueError(f"{key} needs one value per frequency")
            columns.append(tuple(_number(x, key, key in (_RLGC[1], _RLGC[3])) for x in values))
        return kind, length, columns
    if kind not in ("R", "L", "C"):
        raise ValueError(f"Unsupported stage kind {kind!r}")
    return kind, _number(stage.get("value_si"), "value_si"), _number(stage.get("esr_ohm", 0), "esr_ohm")


def _den(value):
    # Normalized scattering denominators. Never regularize a singular junction.
    if not cmath.isfinite(value) or abs(value) < 1e-13:
        raise ValueError("Singular or ill-conditioned channel junction/termination")
    return value


def _cascade(a, b):
    d = _den(1 - a.s22*b.s11)
    return _S(a.s11 + a.s12*b.s11*a.s21/d, b.s21*a.s21/d,
              a.s12*b.s12/d, b.s22 + b.s21*a.s22*b.s12/d)


def _line(length, r, l, g, c, w, z0):
    z = complex(r, w*l)*length
    y = complex(g, w*c)*length
    # Root each passive first-quadrant factor separately. This selects
    # positive attenuation and forward phase even on the lossless cut.
    if not cmath.isfinite(z) or not cmath.isfinite(y) or (w and (not z.imag or not y.imag)):
        raise ValueError("Distributed line outside numerical range")
    if r or g:
        q = cmath.sqrt(z)*cmath.sqrt(y)
    else:
        q = complex(0, math.sqrt(z.imag)*math.sqrt(y.imag))
    if not cmath.isfinite(q) or q.real < 0 or q.imag < 0 or q.imag > 1e9:
        raise ValueError("Unsupported propagation magnitude or phase precision")
    # Scale the chain matrix by exp(-q). No growing exponential or Zc=0/0.
    p = cmath.exp(-q)
    if abs(q) < 0.01:
        q2 = q*q
        a = p*cmath.cosh(q)
        h = p*(1 + q2*(1/6 + q2*(1/120 + q2/5040)))
    else:
        a = (1 + p*p)/2
        h = (1 - p*p)/(2*q)
    b, c_norm = z*h/z0, y*h*z0
    d = _den(2*a + b + c_norm)
    reflection, through = (b-c_norm)/d, 2*p/d
    return _S(reflection, through, through, reflection), q.imag


def _element(stage, i, w, z0):
    kind, value, extra = stage
    if kind == "line":
        r, l, g, c = (col[0 if len(col) == 1 else i] for col in extra)
        return _line(value, r, l, g, c, w, z0)
    if kind == "C" and (w == 0 or value == 0):
        return _OPEN, 0.0
    if kind == "R":
        z = extra + value
    elif kind == "L":
        z = complex(extra, w*value)
    else:
        susceptance = w*value
        if not math.isfinite(susceptance) or susceptance == 0:
            raise ValueError("Series capacitance outside numerical range")
        z = complex(extra, -1/susceptance)
    d = _den(2 + z/z0)
    return _S((z/z0)/d, 2/d, 2/d, (z/z0)/d), 0.0


def _check(s, opened):
    if not all(cmath.isfinite(v) for v in s):
        raise ValueError("Nonfinite scattering result")
    if not opened and min(abs(s.s21), abs(s.s12)) < sys.float_info.min:
        raise ValueError("Transmission underflow from excessive attenuation")


def _network(stages, i, w, z0):
    # An exact series open isolates both outer networks. Discard isolated
    # internal islands between opens, avoiding a fictitious 0/0 resonance.
    elements = [_element(stage, i, w, z0) for stage in stages]
    opens = [j for j, (s, _) in enumerate(elements) if s is _OPEN]
    total = _THRU
    for j, (s, _) in enumerate(elements):
        if opens and opens[0] < j <= opens[-1]:
            continue
        _check(s, s is _OPEN)
        total = _cascade(total, s)
        _check(total, bool(opens and j >= opens[0]))
    return total, tuple(phase for _, phase in elements), bool(opens)


def _loaded(s, z0, source, load):
    # Normalize each divider before summing. Finite positive input
    # resistances may otherwise overflow in source+Z0 or load+Z0.
    source_scale, load_scale = max(source, z0), max(load, z0)
    source_ratio, source_ref = source/source_scale, z0/source_scale
    load_ratio, load_ref = load/load_scale, z0/load_scale
    gs = (source_ratio-source_ref)/(source_ratio+source_ref)
    gl = (load_ratio-load_ref)/(load_ratio+load_ref)
    d = (1-gs*s.s11)*(1-gl*s.s22) - gs*gl*s.s12*s.s21
    launch = source_ref/(source_ratio+source_ref)
    receive = 2*(load_ratio/(load_ratio+load_ref))
    gain = launch*receive*s.s21/_den(d)
    if not cmath.isfinite(gain) or (s.s21 and abs(gain) < sys.float_info.min):
        raise ValueError("Loaded transfer outside numerical range")
    return _ri(gain)


def _ri(z):
    return [z.real, z.imag]


def _loss(z):
    return -20*math.log10(abs(z)) if z else None


def _power(s):
    # Largest eigenvalue of S^H S, including coherent excitation.
    a = abs(s.s11)**2 + abs(s.s21)**2
    b = abs(s.s12)**2 + abs(s.s22)**2
    off = s.s11.conjugate()*s.s12 + s.s21.conjugate()*s.s22
    return (a+b + math.hypot(a-b, 2*abs(off)))/2


def _delays(samples, phases):
    # Estimate -d arg(S21)/d omega locally on a possibly nonuniform grid.
    # Reject large phase steps, including aliased whole turns on long lines.
    # A sampled check cannot exclude unresolved narrow resonances.
    slopes = []
    for i, (a, b) in enumerate(zip(samples, samples[1:])):
        slope = None
        if a["phase_deg"] is not None and b["phase_deg"] is not None:
            delta = math.remainder(b["phase_deg"]-a["phase_deg"], 360)
            travel = sum(abs(x-y) for x, y in zip(phases[i], phases[i+1]))
            if abs(delta) < 90 and travel < math.pi/2:
                slope = -delta/360/(b["frequency_hz"]-a["frequency_hz"])
        slopes.append(slope)
    for i, row in enumerate(samples):
        local = slopes[max(0, i-1):i+1]
        if not local or None in local:
            continue
        delay = local[0]
        if len(local) == 2:
            left = row["frequency_hz"]-samples[i-1]["frequency_hz"]
            right = samples[i+1]["frequency_hz"]-row["frequency_hz"]
            delay = (right*local[0]+left*local[1])/(left+right)
        if math.isfinite(delay):
            row["group_delay_s"] = delay


def solve_channel(stages, frequencies_hz, *, reference_ohm, source_ohm=None, load_ohm=None, cancelled=None):
    """Return JSON-safe samples for ordered, already covered channel stages.

    Lines require positive length, L and C and nonnegative R and G, each
    per-metre property scalar or aligned with the exact frequency grid.
    Series R/L/C values are ohms/henries/farads. Zero R/L adds only ESR.
    Zero C is open throughout. Omitted ESR means an explicitly ideal part.
    Both optional terminations are real. Loaded transfer is Vload/VThevenin.
    Losses are -20 log10 |Sij|, null at exact zeros (infinite loss).
    Phase is principal S21 phase. Delay is a sampled estimate, one-sided
    at endpoints. Numerical diagnostics do not establish broadband causality.
    """
    try:
        z0 = _number(reference_ohm, "reference_ohm", True)
        if source_ohm is not None or load_ohm is not None:
            source_ohm = _number(source_ohm, "source_ohm", True)
            load_ohm = _number(load_ohm, "load_ohm", True)
        grid = [_number(f, "frequency_hz") for f in frequencies_hz]
        if not grid or any(b <= a for a, b in zip(grid, grid[1:])):
            raise ValueError("Expected a nonempty strictly increasing frequency grid")
        prepared = [_prepare(stage, len(grid)) for stage in stages]
        if not prepared:
            raise ValueError("At least one explicit channel stage is required")
        samples, phases, warnings = [], [], set()
        for i, f in enumerate(grid):
            if cancelled and cancelled():
                raise InterruptedError("Quick SI channel cancelled.")
            w = math.tau*f
            if not math.isfinite(w):
                raise ValueError("Angular frequency overflow")
            s, phase, opened = _network(prepared, i, w, z0)
            phases.append(phase)
            power = _power(s)
            reciprocity = abs(s.s21-s.s12)
            if power > 1+1e-10:
                warnings.add("Sampled passivity tolerance exceeded.")
            if reciprocity > 1e-10:
                warnings.add("Sampled reciprocity tolerance exceeded.")
            samples.append(dict(
                frequency_hz=f, **{key: _ri(v) for key, v in s._asdict().items()},
                analytical_open=opened,
                loaded_transfer=None if source_ohm is None else _loaded(s, z0, source_ohm, load_ohm),
                insertion_loss_db=_loss(s.s21), return_loss_db=_loss(s.s11),
                output_return_loss_db=_loss(s.s22),
                phase_deg=math.degrees(cmath.phase(s.s21)) if s.s21 else None,
                group_delay_s=None, max_power_gain=power, reciprocity_error=reciprocity,
            ))
        _delays(samples, phases)
        if any(row["group_delay_s"] is None for row in samples):
            warnings.add("Group delay unavailable at zeros or insufficient frequency resolution.")
        return dict(backend_version=BACKEND_VERSION, reference_ohm=z0,
                    source_ohm=source_ohm, load_ohm=load_ohm, samples=samples,
                    diagnostics=sorted(warnings), ports=["source", "receiver"],
                    convention="exp(+jwt), inward currents, common real power waves, S[receiver][source], [real, imag]",
                    metrics="Loss = -20 log10 magnitude (null at zero). S21 phase and sampled group delay. Loaded transfer = Vload/VThevenin.")
    except (ArithmeticError, TypeError) as exc:
        raise ValueError(f"Invalid channel input or numerical range: {exc}") from exc

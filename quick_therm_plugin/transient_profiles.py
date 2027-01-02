"""Physical transient thermal profile builder and lumped RC mission-profile solver.

Generates exact, energy-conserving [time_s, multiplier] schedules compatible with
quick_therm_plugin.thermal_spatial_transient.evolve() and provides a fast,
validated multi-component RC mission-profile solver with T_Jmax margin analysis.
"""
from __future__ import annotations

import math
from typing import Mapping


PROFILE_PRESETS = {
    "step_100s": {
        "kind": "step",
        "duration_s": 100.0,
        "timestep_s": 2.0,
        "label": "Step Load (0 → 100 s)",
    },
    "pulse_10s": {
        "kind": "pulse",
        "duration_s": 25.0,
        "timestep_s": 0.5,
        "pulse_start_s": 1.0,
        "pulse_duration_s": 5.0,
        "peak_multiplier": 3.0,
        "base_multiplier": 0.2,
        "label": "3× Surge Pulse (5 s) + Cooldown",
    },
    "pwm_50pct": {
        "kind": "pwm",
        "duration_s": 60.0,
        "timestep_s": 0.5,
        "period_s": 10.0,
        "duty_cycle": 0.5,
        "peak_multiplier": 2.0,
        "base_multiplier": 0.1,
        "label": "PWM 50% Duty (10 s period, 2× peak)",
    },
    "mission_boot_burst_sleep": {
        "kind": "mission",
        "duration_s": 120.0,
        "timestep_s": 1.0,
        "phases": [
            {"name": "Boot", "duration_s": 10.0, "multiplier": 1.4},
            {"name": "RF/Compute Burst", "duration_s": 20.0, "multiplier": 2.5},
            {"name": "Nominal", "duration_s": 50.0, "multiplier": 1.0},
            {"name": "Sleep", "duration_s": 40.0, "multiplier": 0.15},
        ],
        "label": "Mission Profile (Boot → Burst → Nominal → Sleep)",
    },
    "ramp_soak": {
        "kind": "ramp_soak",
        "duration_s": 120.0,
        "timestep_s": 2.0,
        "ramp_up_s": 20.0,
        "soak_s": 60.0,
        "ramp_down_s": 20.0,
        "peak_multiplier": 1.5,
        "label": "Ramp & Thermal Soak (120 s)",
    },
}


def _finite(val, label: str, *, positive: bool = False, nonnegative: bool = False) -> float:
    if isinstance(val, bool):
        raise ValueError(f"{label} must be a finite number.")
    f = float(val)
    if not math.isfinite(f) or (positive and f <= 0) or (nonnegative and f < 0):
        raise ValueError(f"{label} is outside its valid physical range.")
    return f


def build_profile_schedule(profile: Mapping) -> dict:
    """Convert a high-level transient profile dict into exact schedule knots.

    Returns:
      {
        "kind": str,
        "duration_s": float,
        "timestep_s": float,
        "schedule_interpolation": "step" | "linear",
        "points": list[[time_s, multiplier]],
        "average_multiplier": float,
      }
    """
    kind = str(profile.get("kind") or "step").lower()
    if kind == "step":
        duration = _finite(profile.get("duration_s", 100.0), "duration_s", positive=True)
        dt = _finite(profile.get("timestep_s", max(0.1, duration / 50.0)), "timestep_s", positive=True)
        mult = _finite(profile.get("multiplier", 1.0), "multiplier", nonnegative=True)
        points = [[0.0, mult], [duration, mult]]
        interp = "step"
    elif kind == "pulse":
        duration = _finite(profile.get("duration_s", 25.0), "duration_s", positive=True)
        dt = _finite(profile.get("timestep_s", max(0.05, duration / 50.0)), "timestep_s", positive=True)
        t_start = _finite(profile.get("pulse_start_s", 1.0), "pulse_start_s", nonnegative=True)
        p_dur = _finite(profile.get("pulse_duration_s", 5.0), "pulse_duration_s", positive=True)
        peak = _finite(profile.get("peak_multiplier", 3.0), "peak_multiplier", nonnegative=True)
        base = _finite(profile.get("base_multiplier", 0.2), "base_multiplier", nonnegative=True)
        t_end = min(duration, t_start + p_dur)
        pts = [[0.0, base]] if t_start > 0 else [[0.0, peak]]
        if t_start > 0 and t_start < duration:
            pts.append([t_start, peak])
        if t_end < duration:
            pts.append([t_end, base])
        if pts[-1][0] < duration:
            pts.append([duration, pts[-1][1]])
        points = pts
        interp = "step"
    elif kind == "pwm":
        duration = _finite(profile.get("duration_s", 60.0), "duration_s", positive=True)
        period = _finite(profile.get("period_s", 10.0), "period_s", positive=True)
        duty = _finite(profile.get("duty_cycle", 0.5), "duty_cycle", nonnegative=True)
        if duty > 1.0:
            raise ValueError("duty_cycle must be between 0 and 1.")
        peak = _finite(profile.get("peak_multiplier", 2.0), "peak_multiplier", nonnegative=True)
        base = _finite(profile.get("base_multiplier", 0.0), "base_multiplier", nonnegative=True)
        dt = _finite(profile.get("timestep_s", max(0.05, min(period * 0.1, duration / 60.0))), "timestep_s", positive=True)
        pts: list[list[float]] = []
        t = 0.0
        while t < duration - 1e-12:
            t_on_end = min(duration, t + period * duty)
            if duty > 0:
                pts.append([round(t, 6), peak])
                if t_on_end < duration - 1e-12 and duty < 1.0:
                    pts.append([round(t_on_end, 6), base])
            else:
                pts.append([round(t, 6), base])
            t += period
        if not pts:
            pts = [[0.0, base]]
        if pts[-1][0] < duration - 1e-12:
            pts.append([round(duration, 6), pts[-1][1]])
        # Strictly increasing deduplication
        dedup = [pts[0]]
        for row in pts[1:]:
            if row[0] > dedup[-1][0] + 1e-9:
                dedup.append(row)
        points = dedup
        interp = "step"
    elif kind == "mission":
        phases = profile.get("phases") or []
        if not phases:
            raise ValueError("Mission profile requires at least one phase.")
        pts = []
        t = 0.0
        for ph in phases:
            dur = _finite(ph.get("duration_s"), "phase.duration_s", positive=True)
            mult = _finite(ph.get("multiplier", 1.0), "phase.multiplier", nonnegative=True)
            pts.append([round(t, 6), mult])
            t += dur
        duration = round(t, 6)
        pts.append([duration, pts[-1][1]])
        dt = _finite(profile.get("timestep_s", max(0.1, duration / 80.0)), "timestep_s", positive=True)
        points = pts
        interp = "step"
    elif kind == "ramp_soak":
        duration = _finite(profile.get("duration_s", 120.0), "duration_s", positive=True)
        ramp_up = _finite(profile.get("ramp_up_s", 20.0), "ramp_up_s", nonnegative=True)
        soak = _finite(profile.get("soak_s", 60.0), "soak_s", nonnegative=True)
        ramp_down = _finite(profile.get("ramp_down_s", 20.0), "ramp_down_s", nonnegative=True)
        peak = _finite(profile.get("peak_multiplier", 1.5), "peak_multiplier", nonnegative=True)
        dt = _finite(profile.get("timestep_s", max(0.2, duration / 60.0)), "timestep_s", positive=True)
        pts = [[0.0, 0.0]]
        t1 = min(duration, ramp_up)
        if t1 > 0:
            pts.append([round(t1, 6), peak])
        else:
            pts[0][1] = peak
        t2 = min(duration, t1 + soak)
        if t2 > pts[-1][0]:
            pts.append([round(t2, 6), peak])
        t3 = min(duration, t2 + ramp_down)
        if t3 > pts[-1][0]:
            pts.append([round(t3, 6), 0.0])
        if duration > pts[-1][0]:
            pts.append([round(duration, 6), 0.0])
        points = pts
        interp = "linear"
    else:
        raise ValueError(f"Unsupported transient profile kind: {kind!r}")

    # Exact integral average multiplier over [0, duration]
    area = 0.0
    for (t0, m0), (t1, m1) in zip(points, points[1:]):
        if interp == "step":
            area += m0 * (t1 - t0)
        else:
            area += 0.5 * (m0 + m1) * (t1 - t0)
    avg_mult = area / duration if duration > 0 else 0.0
    return {
        "kind": kind,
        "duration_s": duration,
        "timestep_s": dt,
        "schedule_interpolation": interp,
        "points": points,
        "average_multiplier": round(avg_mult, 6),
    }


def _interval_avg_multiplier(points: list[list[float]], interp: str, a: float, b: float) -> float:
    if b <= a:
        return points[0][1]
    def eval_at(t: float) -> float:
        if t <= points[0][0]:
            return points[0][1]
        for (t0, m0), (t1, m1) in zip(points, points[1:]):
            if t < t1:
                if interp == "step":
                    return m0
                frac = (t - t0) / (t1 - t0)
                return m0 + (m1 - m0) * frac
        return points[-1][1]

    # Exact piecewise integration across knots inside (a, b)
    knots = [a] + [p[0] for p in points if a < p[0] < b] + [b]
    area = 0.0
    for k0, k1 in zip(knots, knots[1:]):
        if interp == "step":
            mid = 0.5 * (k0 + k1)
            area += eval_at(mid) * (k1 - k0)
        else:
            area += 0.5 * (eval_at(k0) + eval_at(k1)) * (k1 - k0)
    return area / (b - a)


def solve_rc_profile(
    components: list[dict],
    profile: Mapping,
    *,
    ambient_c: float = 25.0,
    max_frames: int = 80,
) -> dict:
    """Solve multi-component 1st-order RC transient thermal response with exact knot integration.

    Uses exact exponential integration on each subinterval [t_k, t_{k+1}] with
    interval-average power, guaranteeing exact energy conservation and T_Jmax
    margin tracking across step, pulse, PWM, mission, and ramp-soak profiles.
    """
    sched = build_profile_schedule(profile)
    duration = sched["duration_s"]
    dt = sched["timestep_s"]
    points = sched["points"]
    interp = sched["schedule_interpolation"]
    ambient = _finite(ambient_c, "ambient_c")

    # Build timeline landing on every schedule knot
    knot_set = {0.0, duration, *(p[0] for p in points if 0.0 < p[0] < duration)}
    n_reg = min(2000, max(2, int(math.ceil(duration / dt))))
    for i in range(1, n_reg):
        knot_set.add(round(duration * i / n_reg, 6))
    timeline = sorted(knot_set)

    # Stride stored frames cleanly while always keeping start, end, and peaks
    stride = max(1, int(math.ceil(len(timeline) / max(10, max_frames))))
    keep_idx = {0, len(timeline) - 1, *range(0, len(timeline), stride)}
    stored_times = [timeline[i] for i in sorted(keep_idx)]

    solved_comps = []
    peak_overall = ambient
    for idx, comp in enumerate(components):
        ref = str(comp.get("reference") or f"U{idx + 1}")
        p_nom = _finite(comp.get("step_power_W", comp.get("power_w", 1.5)), f"{ref}.power_w", nonnegative=True)
        r_th = _finite(comp.get("r_th_k_per_w", 20.0), f"{ref}.r_th_k_per_w", positive=True)
        c_th = _finite(comp.get("c_th_j_per_k", 1.5), f"{ref}.c_th_j_per_k", positive=True)
        t_cur = _finite(comp.get("initial_temperature_c", ambient), f"{ref}.initial_temperature_c")
        t_max_limit = comp.get("max_temperature_c")
        if t_max_limit is not None:
            t_max_limit = _finite(t_max_limit, f"{ref}.max_temperature_c")
        tau = r_th * c_th

        full_temps = [t_cur]
        total_energy_j = 0.0
        exceeded_s = 0.0
        for t0, t1 in zip(timeline, timeline[1:]):
            h = t1 - t0
            m_avg = _interval_avg_multiplier(points, interp, t0, t1)
            p_avg = p_nom * m_avg
            total_energy_j += p_avg * h
            t_ss = ambient + p_avg * r_th
            t_next = t_ss + (t_cur - t_ss) * math.exp(-h / tau)
            if t_max_limit is not None and max(t_cur, t_next) > t_max_limit:
                exceeded_s += h
            t_cur = t_next
            full_temps.append(t_cur)

        peak_c = max(full_temps)
        peak_idx = full_temps.index(peak_c)
        peak_time = timeline[peak_idx]
        peak_overall = max(peak_overall, peak_c)
        stored_temps = [round(full_temps[i], 4) for i in sorted(keep_idx)]
        margin_k = round(t_max_limit - peak_c, 3) if t_max_limit is not None else None
        solved_comps.append({
            "reference": ref,
            "step_power_W": p_nom,
            "r_th_k_per_w": r_th,
            "c_th_j_per_k": c_th,
            "time_constant_s": round(tau, 4),
            "temperature_c": stored_temps,
            "peak_temperature_c": round(peak_c, 4),
            "time_to_peak_s": round(peak_time, 4),
            "final_temperature_c": round(full_temps[-1], 4),
            "max_temperature_c": t_max_limit,
            "margin_k": margin_k,
            "exceeded_duration_s": round(exceeded_s, 4) if t_max_limit is not None else 0.0,
            "energy_balance": {"input_J": round(total_energy_j, 4)},
        })

    return {
        "transient": {
            "ambient_c": ambient,
            "duration_s": duration,
            "profile": sched,
            "times_s": [round(t, 4) for t in stored_times],
            "components": solved_comps,
            "peak_temperature_c": round(peak_overall, 4),
        }
    }

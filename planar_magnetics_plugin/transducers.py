"""Air winding screens. Positive frequency, exp(+jwt), RMS excitation."""
from __future__ import annotations

import cmath
from dataclasses import asdict, dataclass
import math

from .analysis import (COPPER_RHO, MU0, CoilSpec, MagneticsEngine, WindingSegment,
                       WindingVia)

MODES = ("Rogowski current sensor", "Inductive pickup", "Speaker driver")


@dataclass(frozen=True)
class Inputs:
    mode: str = MODES[0]
    diameter_mm: float = 40
    turns: int = 24
    width_mm: float = .3
    gap_mm: float = .25
    copper_um: float = 35
    aperture_mm: float = 20
    height_mm: float = 1.6
    plating_um: float = 25
    load_ohm: float = 10000
    force_factor_tm: float = .8
    mass_g: float = 2
    spring_n_m: float = 800
    damping_ns_m: float = .4
    frequency_hz: float = 1000
    xyz: tuple = (0., 0., 1.)


@dataclass(frozen=True)
class Design:
    inputs: Inputs
    spec: CoilSpec
    segments: list
    vias: list
    resistance_ohm: float
    inductance_h: float
    mutual_h: float | None = None
    area_turn_m2: float | None = None
    mechanical_hz: float | None = None
    outer_pair: bool = False


def design(d: Inputs):
    vals = [v for k,v in asdict(d).items() if k not in ('mode','xyz')]
    if d.mode not in MODES or any(not math.isfinite(v) or not 1e-6 <= v <= 1e9 for v in vals):
        raise ValueError("Check positive dimensions, frequency, load and mechanical values.")
    if len(d.xyz) != 3 or any(not math.isfinite(v) or abs(v)>1e9 for v in d.xyz):
        raise ValueError("Enter three finite, signed RMS inputs.")
    if type(d.turns) is not int or not 2 <= d.turns <= 200:
        raise ValueError("Use 2 to 200 whole turns.")
    if not 1 <= d.diameter_mm <= 500 or min(d.width_mm,d.gap_mm) < .05:
        raise ValueError("Use 1–500 mm diameter and at least 0.05 mm width and spacing.")
    toroid = d.mode == MODES[0]
    spec = CoilSpec(shape="Circular spiral", outer_width_mm=d.diameter_mm,
                    outer_height_mm=d.diameter_mm, turns=d.turns,
                    trace_width_mm=d.width_mm, spacing_mm=d.gap_mm,
                    layers=2 if toroid else 1, copper_um=d.copper_um)
    if not toroid:
        result = MagneticsEngine.analyze(spec)
        # Vector area of generated trace with a straight radial return.
        c = d.diameter_mm/2
        area = sum((s.x1_mm-c)*(s.y2_mm-c)-(s.x2_mm-c)*(s.y1_mm-c)
                   for s in result.segments)*.5e-6
        natural = math.sqrt(d.spring_n_m/(d.mass_g*.001))/math.tau
        return Design(d,spec,result.segments,[],result.resistance_dc_ohm,
                      result.inductance_uh*1e-6,area_turn_m2=area,
                      mechanical_hz=natural if d.mode==MODES[2] else None)

    # One unused pitch gives distinct winding terminals on the inner ring.
    land = max(.6,1.8*d.width_mm)
    drill = max(.3,.7*d.width_mm)
    a,b = (d.aperture_mm+land)/2,(d.diameter_mm-land)/2
    step = math.tau/(d.turns+1)
    if b-a < land+d.gap_mm or a*math.sin(step)<land+d.gap_mm:
        raise ValueError("Increase radial space or inner pitch, or reduce turns.")
    if b*math.cos(step) <= a:
        raise ValueError("Increase turns to keep the return outside the aperture.")
    def point(r,i):
        return (d.diameter_mm/2+r*math.cos(i*step),d.diameter_mm/2+r*math.sin(i*step))
    segments,vias = [],[]
    for i in range(d.turns):
        segments.append(WindingSegment(*point(a,i),*point(b,i),d.width_mm,0))
        vias.append(WindingVia(*point(b,i),0,1))
        segments.append(WindingSegment(*point(b,i),*point(a,i+1),d.width_mm,1))
        if i+1<d.turns:
            vias.append(WindingVia(*point(a,i+1),1,0))
    h = d.height_mm*.001
    mutual = MU0*d.turns*h*math.log(b/a)/math.tau
    plating = d.plating_um*.001
    barrel_area = math.pi*plating*(drill+plating)*1e-6
    resistance = COPPER_RHO*(sum(s.length_mm for s in segments)*.001 /
                             (d.width_mm*d.copper_um*1e-9) + len(vias)*h/barrel_area)
    return Design(d,spec,segments,vias,resistance,d.turns*mutual,mutual_h=mutual,outer_pair=True)


def response(coil, hz):
    """Per orthogonal channel. Pickup input is microtesla, current A, drive V."""
    if not math.isfinite(hz) or not 0 < hz <= 1e12:
        raise ValueError("Use a positive frequency up to 1 THz.")
    d = coil.inputs
    jw = 1j*math.tau*hz
    z = coil.resistance_ohm + jw*coil.inductance_h
    rows = []
    for axis,excitation in zip("XYZ",d.xyz):
        if d.mode==MODES[2]:
            mechanical = d.damping_ns_m + jw*d.mass_g*.001 + d.spring_n_m/jw
            z_in = z + d.force_factor_tm**2/mechanical
            current = excitation/z_in
            force = current*d.force_factor_tm
            velocity = force/mechanical
            output = velocity/jw
            gain = d.force_factor_tm/(z_in*mechanical*jw)
            extra = dict(force_n=abs(force),velocity_m_s=abs(velocity),impedance_ohm=abs(z_in))
        else:
            linkage = coil.mutual_h if coil.mutual_h is not None else coil.area_turn_m2*1e-6
            gain = -jw*linkage*d.load_ohm/(z+d.load_ohm)
            output = gain*excitation
            current = output/d.load_ohm
            extra = dict(open_circuit_v=abs(jw*linkage*excitation),impedance_ohm=abs(z))
        rows.append(dict(axis=axis,input_rms=excitation,output_rms=abs(output),
                         phase_deg=math.degrees(cmath.phase(output)) if output else None,
                         gain=abs(gain),current_a=abs(current),
                         copper_w=abs(current)**2*coil.resistance_ohm,**extra))
    return rows


def sweep(coil):
    return [(hz,response(coil,hz)) for hz in
            (coil.inputs.frequency_hz*10**(i/20) for i in range(-40,41))]


def report(coil):
    drive = coil.inputs.mode==MODES[2]
    return dict(schema="wayricad.transducer/1", design=asdict(coil),
                axes="Independent normal axes, one physical PCB winding per orientation",
                limits="Linear lumped RMS, no AC copper loss, parasitics, cross coupling or acoustics",
                input_unit=("A","uT","V")[MODES.index(coil.inputs.mode)],
                output_unit="m" if drive else "V", phase="degrees relative to positive input",
                winding="Local mm. Layer 0 front, 1 back. No aperture cut or lead routing.",
                samples=[dict(hz=hz,axes=rows) for hz,rows in sweep(coil)])

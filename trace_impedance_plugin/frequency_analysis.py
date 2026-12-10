"""Conductor and distributed-line sweeps from reviewed path sections."""
import cmath
import math
from . import rlc_model as model


def _distributed_section(sections, section_number, effective_loss_tangent):
    if type(section_number) is not int or not 1 <= section_number <= len(sections):
        raise ValueError('Choose a section number from the reviewed copper table.')
    if (type(effective_loss_tangent) not in (int, float)
            or not math.isfinite(effective_loss_tangent) or not 0 <= effective_loss_tangent <= 1):
        raise ValueError('Enter a reviewed effective dielectric loss tangent from 0 to 1.')
    section = sections[section_number - 1]
    required = ('inductance_nh', 'capacitance_pf', 'length_mm', 'width_mm', 'copper_thickness_mm')
    if (section.get('kind') != 'track' or section.get('status') != 'ok'
            or section.get('geometry') not in ('straight', None)
            or not all(type(section.get(key)) in (int, float)
                       and math.isfinite(section[key]) and section[key] > 0 for key in required)):
        raise ValueError('Choose a straight, modeled track section with verified reference coverage and finite RLC geometry. Vias, arcs, and zones are unavailable.')
    length_m = section['length_mm'] * 1e-3
    return {
        'section_number': section_number,
        'item_uuid': section.get('item_uuid'),
        'layer': section.get('layer'),
        'reference_layer': section.get('reference_layer'),
        'reference_nets': section.get('reference_nets'),
        'cross_section_model': section.get('model'),
        'copper_thickness_source': section.get('copper_thickness_source'),
        'length_m': length_m,
        'inductance_h_per_m': section['inductance_nh'] * 1e-9 / length_m,
        'capacitance_f_per_m': section['capacitance_pf'] * 1e-12 / length_m,
        'effective_loss_tangent': effective_loss_tangent,
        'loss_tangent_source': 'user_entered_effective',
    }


def _distributed_row(frequency_mhz, resistance, line):
    """Passive solution under the exp(+jωt), exp(−γz) convention."""
    omega = math.tau * frequency_mhz * 1e6
    inductance = line['inductance_h_per_m']
    capacitance = line['capacitance_f_per_m']
    conductance = omega * capacitance * line['effective_loss_tangent']
    series = complex(resistance, omega * inductance)
    shunt = complex(conductance, omega * capacitance)
    gamma = cmath.sqrt(series * shunt)
    impedance = series / gamma
    db_per_np = 20 / math.log(10)
    return dict(
        line_section_number=line['section_number'],
        line_item_uuid=line['item_uuid'],
        line_layer=line['layer'],
        line_reference_layer=line['reference_layer'],
        line_effective_loss_tangent=line['effective_loss_tangent'],
        line_resistance_ohm_per_m=resistance,
        line_inductance_h_per_m=inductance,
        line_conductance_s_per_m=conductance,
        line_capacitance_f_per_m=capacitance,
        line_z0_real_ohm=impedance.real,
        line_z0_imag_ohm=impedance.imag,
        line_z0_magnitude_ohm=abs(impedance),
        line_attenuation_db_per_m=db_per_np * gamma.real,
        line_propagation_loss_db=db_per_np * gamma.real * line['length_m'],
        line_phase_rad_per_m=gamma.imag,
    )


def sweep(path, minimum_mhz=.001, maximum_mhz=1000., points=41, *,
          section_number=None, effective_loss_tangent=None,
          target_ohm=None, tolerance_pct=10.):
    if not all(math.isfinite(v) for v in (minimum_mhz,maximum_mhz)) or not 0<minimum_mhz<maximum_mhz<=1e6:
        raise ValueError('Use 0 < minimum < maximum <= 1,000,000 MHz.')
    if isinstance(points,bool) or not isinstance(points,int) or not 2<=points<=201:raise ValueError('Use 2–201 sweep points.')
    sections=path['segments'];rows=[];notes=[]
    if not sections:raise ValueError('Analyze a connected copper path before sweeping.')
    if len(sections)>20000:raise ValueError('Narrow the path to at most 20,000 sections.')
    for section in sections:
        if section['kind']!='via' and section.get('width_mm',0)<3*section.get('copper_thickness_mm',.035):
            notes.append('Some sections are not wide relative to thickness; the sheet approximation needs a field-solver check.')
    line = None
    if section_number is not None or effective_loss_tangent is not None:
        if minimum_mhz < 1e-9:
            raise ValueError('Use at least 0.001 Hz for the distributed RLGC sweep. DC uses the separate copper resistance model.')
        line = _distributed_section(sections, section_number, effective_loss_tangent)
    target_band = None
    if target_ohm is not None:
        if line is None:
            raise ValueError('Specify a reviewed track section and effective loss tangent to screen its impedance.')
        if (type(target_ohm) not in (int, float) or not math.isfinite(target_ohm) or target_ohm <= 0
                or type(tolerance_pct) not in (int, float) or not math.isfinite(tolerance_pct)
                or not 0 < tolerance_pct < 100):
            raise ValueError('Use positive finite target ohms and a tolerance between 0 and 100 percent.')
        lower = target_ohm * (1 - tolerance_pct / 100)
        upper = target_ohm * (1 + tolerance_pct / 100)
        if not math.isfinite(upper):
            raise ValueError('The upper impedance bound exceeds the supported numerical range.')
        target_band = (lower, upper)
    topology=path.get('route_topology',{})
    unresolved_branch = bool(topology.get('branched') or topology.get('alternate_paths') or
        any(section.get('via_geometry',{}).get('remaining_barrel') for section in sections))
    coverage=path.get('quantity_coverage',{}).get('inductance_nh')
    inductance=None
    if not unresolved_branch and path.get('status') in (None,'ok'):
        if coverage is not None:
            inductance=coverage.get('complete_total')
        elif all(section.get('inductance_nh') is not None and section['kind']!='via' for section in sections):
            inductance=sum(section['inductance_nh'] for section in sections)
    complete_l=inductance is not None
    if not complete_l:
        notes.append('A complete loop inductance is unavailable. Isolated via partial inductance does not supply a loop estimate.')
    if unresolved_branch:
        notes.append('Branches or residual via barrel are not solved. R curves cover traversed copper only; series reactance and magnitude remain unknown.')
    conductors = []
    for section in sections:
        if section['kind'] == 'via':
            conductors.append(((None, section['plating_mm']), section['resistance_ohm']))
        else:
            conductors.append(((section['width_mm'], section['copper_thickness_mm']), section['length_mm']))
    geometries = tuple(dict.fromkeys(key for key, _ in conductors))

    for i in range(points):
        frequency=minimum_mhz*(maximum_mhz/minimum_mhz)**(i/(points-1))
        coefficients = {}
        for width, thickness in geometries:
            if width is None:
                # A plated via contributes its DC resistance times the slab factor.
                pair = tuple(model.slab_skin_factor(frequency, thickness, faces) for faces in (1, 2))
            else:
                pair = tuple(model.ac_resistance_per_m(frequency, width, thickness, excited_faces=faces)
                             for faces in (1, 2))
            coefficients[width, thickness] = pair
        one_face, two_faces = 0., 0.
        # Keep original section order and per-section scaling to preserve the
        # exact floating-point sums even when many sections reuse coefficients.
        for key, scale in conductors:
            one, two = coefficients[key]
            if key[0] is None:
                one_face += scale * one
                two_faces += scale * two
            else:
                one_face += one * scale / 1000
                two_faces += two * scale / 1000
        x=2*math.pi*frequency*1e6*inductance*1e-9 if complete_l else None
        rows.append(dict(frequency_mhz=frequency,skin_depth_um=model.skin_depth_m(frequency*1e6)*1e6,
            resistance_one_face_ohm=one_face,resistance_two_faces_ohm=two_faces,
            series_reactance_ohm=x,series_magnitude_ohm=math.hypot(one_face,x) if x is not None else None))
        if line is not None:
            selected_key, _ = conductors[section_number - 1]
            row = rows[-1]
            row.update(_distributed_row(frequency, coefficients[selected_key][0], line))
            if target_band is not None:
                lower, upper = target_band
                magnitude = row['line_z0_magnitude_ohm']
                row.update(line_target_ohm=target_ohm, line_tolerance_pct=tolerance_pct,
                           line_target_status='within_target' if lower <= magnitude <= upper else 'outside_target')
    result = dict(schema='wayricad.rlc-frequency/v1',status='ESTIMATE' if complete_l else 'PARTIAL',rows=rows,
        resistance_dc_ohm=sum(s['resistance_ohm'] for s in sections),
        notes=list(dict.fromkeys(notes))+[
            'One/two-face curves compare imposed sheet-current excitation assumptions, not rigorous proximity bounds.',
            'Skin diffusion is included. Neighbor proximity, edge crowding, copper roughness and automatic dielectric-loss extraction are unavailable.',
            'Via plating is assumed 25 um unless recorded otherwise; its thin-annulus approximation ignores return placement.',
            'Series R+jωL uses the available lumped section inductances; it is not Z0, terminated input impedance or a high-frequency channel solution.',
            'Missing section inductance keeps series reactance and magnitude unknown. Zone R uses an assumed terminal corridor, not a full plane current solve.'])
    if line is not None:
        result['distributed_line'] = line
        result['notes'].extend((
            f'Distributed RLGC describes section {section_number} only. '
            f'Effective dielectric loss tangent {effective_loss_tangent:g} is an explicit assumption.',
            'The section uses one-face conductor R, quasi-static L/C, and G = ωC tanδ. '
            'Homogeneous effective dielectric, frequency-independent tanδ, and ideal return are assumed.',
            'Propagation loss describes a forward wave in this uniform section. '
            'It excludes discontinuities, mismatch, coupling, and return conductor loss.',
        ))
    if target_band is not None:
        outside = sum(row['line_target_status'] == 'outside_target' for row in rows)
        result['section_impedance_screening'] = dict(
            status='outside_sampled_target' if outside else 'within_sampled_target',
            target_ohm=target_ohm, tolerance_pct=tolerance_pct, lower_ohm=lower, upper_ohm=upper,
            metric='characteristic_impedance_magnitude', outside_samples=outside, samples=len(rows))
        result['notes'].append(f'Section |Z₀| target {lower:g}–{upper:g} Ω: '
                               f'{outside} of {len(rows)} sampled frequencies outside. '
                               'This checks the modeled section over sampled frequencies only.')
    return result

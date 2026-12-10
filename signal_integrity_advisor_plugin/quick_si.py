"""Read-only first-order signal timing and resistive termination screening."""
from __future__ import annotations
import html
import json
import math
from .measurement import TraceMeasurementEngine

C_MM_NS = 299.792458


def finite(value, name, minimum=0., strict=False):
    try:value=float(value)
    except (TypeError,ValueError) as exc:raise ValueError(name+" must be a number.") from exc
    if not math.isfinite(value) or value<minimum or (strict and value==minimum):
        raise ValueError(name+' must be finite and '+('greater than ' if strict else 'at least ')+str(minimum)+'.')
    return value


def screen(path, *, rise_ns=1., frequency_mhz=100., source_ohm=20., load_ohm=None,
           z0_ohm=None, epsilon_eff=None, terminal_count=2, eye_bitrate_mbps=None, eye_swing_v=1.,
           eye_load_pf=0., eye_via_l_nh=None, eye_via_c_pf=None, eye_topology=None):
    """Screen one resolved route; explicit assumptions never become extracted data."""
    rise_ns=finite(rise_ns,'Rise time',strict=True)
    frequency_mhz=finite(frequency_mhz,'Frequency')
    source_ohm=finite(source_ohm,'Source resistance')
    if load_ohm is not None:load_ohm=finite(load_ohm,'Load resistance')
    if z0_ohm is not None:z0_ohm=finite(z0_ohm,'Assumed Z0',strict=True)
    if epsilon_eff is not None:epsilon_eff=finite(epsilon_eff,'Effective permittivity',minimum=1.)
    notes=list(path.notes)
    missing_profile_reference = any(row.get('code') == 'PROFILE_REFERENCE_MISSING' for row in getattr(path, 'blockers', ()))
    resolved=path.status in ('ok','partial') and path.length_mm>0 and math.isfinite(path.length_mm)
    delay=None;z0=None;delay_source='unavailable';z0_source='unavailable';approximate=False
    if resolved:
        if epsilon_eff is not None:
            delay=path.length_mm*math.sqrt(epsilon_eff)/C_MM_NS
            delay_source='User-assumed effective permittivity over the complete resolved path'
        elif path.status=='ok' and path.propagation_delay_ns>0 and math.isfinite(path.propagation_delay_ns):
            delay=path.propagation_delay_ns;delay_source='Complete modeled routed sections and board stackup'
        elif getattr(path,'screening_delay_ns',None) is not None and math.isfinite(path.screening_delay_ns) and path.screening_delay_ns>0:
            delay=path.screening_delay_ns;delay_source=path.screening_model;approximate=True
            notes.extend(path.screening_notes)
        if z0_ohm is not None:
            z0=z0_ohm;z0_source='User-assumed uniform line; discontinuities are not modeled'
        elif path.impedance_valid and path.impedance_ohm>0 and math.isfinite(path.impedance_ohm):
            z0=path.impedance_ohm;z0_source='Uniform routed-line approximation from board/reference geometry'
        elif not missing_profile_reference and getattr(path,'screening_z0_ohm',None) is not None and math.isfinite(path.screening_z0_ohm) and path.screening_z0_ohm>0:
            z0=path.screening_z0_ohm;z0_source='Ideal continuous-plane stackup estimate; actual reference coverage and coupling require review';approximate=True
    if not resolved:notes.append('No resolved route: no timing or reflection values are inferred from aggregate net length.')
    if delay is None:notes.append('Complete delay is unknown. Supply an explicit effective-permittivity assumption to screen the resolved route length.')
    if z0 is None:notes.append('Uniform Z0 is unknown. Supply an explicit Z0 assumption to screen terminations; it does not validate the actual impedance.')
    if terminal_count>2:notes.append(f'{terminal_count} terminals share this net. Other branches/stubs are not simulated; this is an endpoint-path screen.')
    if path.zone_count:notes.append('The route includes zone corridors, not a field solution for distributed plane propagation.')
    if path.via_count or path.layer_changes:notes.append('Vias and reference transitions require discontinuity review; reflections at those transitions are not calculated.')
    ratio=delay/rise_ns if delay is not None else None
    edge_review='unknown' if ratio is None else 'Transmission-line review' if ratio>=1/6 else 'Short relative to the entered edge (screen only)'
    gamma_source=(source_ohm-z0)/(source_ohm+z0) if z0 else None
    gamma_load=(1. if load_ohm is None else (load_ohm-z0)/(load_ohm+z0)) if z0 else None
    series=max(0.,z0-source_ohm) if z0 is not None and source_ohm<=z0 else None
    if z0 is not None and source_ohm>z0:notes.append('Source resistance exceeds Z0; adding a positive series resistor cannot source-match this line.')
    notes.append('Resistive, linear, uniform-line screening only. Receiver capacitance, driver IBIS/nonlinearity, crosstalk, differential coupling and eye diagrams are not solved.')
    report = {'schema':'wayricad.quick-si/v1','status':'UNRESOLVED' if not resolved else 'APPROXIMATE' if approximate else 'SCREENED' if delay is not None and z0 is not None else 'INCOMPLETE',
            'path':path.as_report(),'inputs':dict(rise_ns=rise_ns,frequency_mhz=frequency_mhz,source_ohm=source_ohm,load_ohm=load_ohm,assumed_z0_ohm=z0_ohm,assumed_epsilon_eff=epsilon_eff),
            'blockers':list(getattr(path,'blockers',[])),
            'delay_ns':delay,'round_trip_ns':None if delay is None else 2*delay,
            'electrical_length_deg':None if delay is None else 360*frequency_mhz*delay/1000,
            'delay_to_rise_ratio':ratio,'edge_screen':edge_review,'z0_ohm':z0,
            'source_reflection':gamma_source,'load_reflection':gamma_load,
            'first_load_step_per_source_step':None if z0 is None else z0/(source_ohm+z0)*(1+gamma_load),
            'series_match_candidate_ohm':series,'delay_source':delay_source,'z0_source':z0_source,
            'terminal_count':terminal_count,'notes':list(dict.fromkeys(notes))}
    modeled=[s for s in path.segments if s.get('impedance_ohm') is not None]
    section_z=[s['impedance_ohm'] for s in modeled]
    endpoint_sections=[s for s in path.segments if s.get('kind')=='track']
    endpoint_screen={}
    for label,section in [('source',endpoint_sections[0]),('receiver',endpoint_sections[-1])] if endpoint_sections else []:
        value=section.get('impedance_ohm')
        basis='Geometric reference coverage; local single-ended section model'
        if value is None:
            value=section.get('screening_z0_ohm');basis=section.get('screening_model','Ideal stackup estimate')
        if value is not None and math.isfinite(value) and value>0:
            resistance=source_ohm if label=='source' else load_ohm
            endpoint_screen[label]={'z0_ohm':value,'reflection':1. if resistance is None else (resistance-value)/(resistance+value),'basis':basis}
            if label=='source':endpoint_screen[label]['series_match_candidate_ohm']=max(0.,value-source_ohm) if source_ohm<=value else None
    report['endpoint_screen']=endpoint_screen
    report['route_summary']={
        'length_mm':path.length_mm if resolved else None,
        'resistance_dc_ohm':path.resistance_ohm if resolved else None,
        'resistance_ac_ohm':path.resistance_ac_ohm if resolved else None,
        'modeled_impedance_length_mm':sum(s['length_mm'] for s in modeled),
        'modeled_impedance_min_ohm':min(section_z) if section_z else None,
        'modeled_impedance_max_ohm':max(section_z) if section_z else None,
        'scope':'Section impedance range excludes unresolved sections and is not a uniform route Z0.'}
    if delay is None:
        report['blockers'].append({'code':'COMPLETE_DELAY_UNAVAILABLE','message':'Complete propagation delay is unavailable.',
            'action':'Complete the physical stackup/reference model or enter an explicit effective-permittivity assumption for screening.'})
    if z0 is None:
        report['blockers'].append({'code':'UNIFORM_Z0_UNAVAILABLE','message':'A uniform characteristic impedance is unavailable.',
            'action':'Resolve every routed section or enter an explicit Z0 assumption for termination screening.'})
    report['blockers']=[dict(item) for item in {json.dumps(item,sort_keys=True):item for item in report['blockers']}.values()]
    if eye_bitrate_mbps is not None:
        finite(eye_bitrate_mbps,'Eye bit rate',strict=True)
        finite(eye_swing_v,'Eye source swing',strict=True)
        if terminal_count != 2 or path.zone_count:
            report['eye']={'status':'UNAVAILABLE','reason':'The board eye requires a two-terminal trace/via path without zones or extra branches.'}
        else:
            from .board_eye import simulate_board_eye
            try:
                report['eye']=simulate_board_eye(path,topology=eye_topology,source_ohm=source_ohm,
                    load_ohm=load_ohm,load_pf=0. if eye_load_pf is None else eye_load_pf,
                    rise_ns=rise_ns,bitrate_mbps=eye_bitrate_mbps,swing_v=eye_swing_v,
                    via_l_nh=eye_via_l_nh,via_c_pf=eye_via_c_pf)
            except ValueError as error:
                report['eye']={'status':'UNAVAILABLE','reason':str(error)}
        report['inputs'].update(eye_bitrate_mbps=eye_bitrate_mbps,eye_swing_v=eye_swing_v,
            eye_load_pf=eye_load_pf,eye_via_l_nh=eye_via_l_nh,eye_via_c_pf=eye_via_c_pf)
        report['notes']=[note.replace('and eye diagrams are not solved','are not solved by the route screen; the optional board eye uses a separate extracted-section RLC channel') for note in report['notes']]
        report['notes'].append('Assumed uniform Z0/effective Er apply only to the timing/termination screen, never to the board RLC eye. Inspect its section coverage, endpoint assumptions and numerical checks separately.')
    return report


def analyze(board,net,start,end,reference='Auto',**inputs):
    from wayricad_runtime.ipc import read_snapshot
    with read_snapshot(board):return _analyze(board,net,start,end,reference,**inputs)


def _analyze(board,net,start,end,reference='Auto',*, _engine=None, **inputs):
    return_nets=inputs.pop('return_nets',None);return_terminals=inputs.pop('return_terminal_ids',None);return_roles=inputs.pop('return_terminal_roles',None)
    for key,label,strict in [('rise_ns','Rise time',True),('frequency_mhz','Frequency',False),('source_ohm','Source resistance',False)]:
        if key in inputs:inputs[key]=finite(inputs[key],label,strict=strict)
    engine=_engine if _engine is not None else TraceMeasurementEngine(board)
    pads=engine.pads_for_net(net)
    if start==end or start not in pads or end not in pads:
        raise ValueError('Choose two distinct pads belonging to the selected net.')
    if pads.count(start)!=1 or pads.count(end)!=1:
        raise ValueError('Source/receiver pad labels are ambiguous on this net. Resolve duplicate footprint references or pad numbers first.')
    if return_nets:
        if not isinstance(return_nets,(list,tuple)) or len(set(return_nets))!=len(return_nets) or any(not isinstance(value,str) or not value for value in return_nets):
            raise ValueError('Return nets must be distinct net names.')
        if net in return_nets:raise ValueError('The signal net cannot also be its return net.')
        missing = set(return_nets) - set(engine.net_names())
        # A plane-only or trace-only return can have no footprint pads on it.
        if missing:
            for method in ('GetTracks', 'Zones'):
                missing.difference_update(str(item.GetNetname())
                                          for item in getattr(board, method, lambda: ())())
        if missing:raise ValueError('Return nets are absent from this saved board: '+', '.join(sorted(missing)))
    args = (net, start, end, float(inputs.get('frequency_mhz', 100.)), reference)
    path = engine.measure(*args, saved_snapshot=True) if _engine is not None else engine.measure(*args)
    from .circuit_scope import circuit_topology
    topology=circuit_topology(board,path,len(pads))
    report=screen(path,terminal_count=len(pads),eye_topology=topology,**inputs)
    report['circuit_topology']=topology
    if return_nets:
        from wayricad_runtime.return_path import collect_board_evidence,audit_return_path
        evidence=collect_board_evidence(board,net,return_nets)
        report['return_path']=audit_return_path(evidence,return_terminal_ids=return_terminals,return_terminal_roles=return_roles)
        report['return_path']['scope']='Whole selected signal net on the loaded board; not just the source-to-receiver path.'
    return report,path


def html_report(report):
    escape=lambda value:html.escape(str(value))
    rows=''.join('<tr><th>'+escape(key.replace('_',' '))+'</th><td>'+escape('Unknown' if value is None else value)+'</td></tr>'
                 for key,value in report.items() if key not in ('path','inputs','notes','blockers','schema','eye','route_summary','endpoint_screen','return_path','circuit_topology',
                    'source_path','source_sha256','source_fingerprints','board_item_ids','endpoint_bindings','producer','export_source_state','export_notes','pocket_kivi_export'))
    summary=report.get('route_summary',{})
    overview='<h2>Route results</h2><table>'+''.join('<tr><th>'+escape(k.replace('_',' '))+'</th><td>'+escape('Unknown' if v is None else v)+'</td></tr>' for k,v in summary.items())+'</table>'
    intent=report['path'].get('routing_intent',{})
    if intent.get('profile_name'):
        overview+='<h2>KiCad routing intent</h2><table><tr><th>Tuning profile</th><td>'+escape(intent['profile_name'])+'</td></tr>'
        if intent.get('target_impedance_ohm') is not None:
            overview+='<tr><th>Target impedance Ω</th><td>'+escape(intent['target_impedance_ohm'])+'</td></tr>'
        for layer in report['path'].get('layers',[]):
            references=intent.get('layers',{}).get(layer,{}).get('reference_layers')
            if references:
                overview+='<tr><th>'+escape(layer)+' declared reference</th><td>'+escape(', '.join(references))+'</td></tr>'
        overview+='</table>'
    if report.get('endpoint_screen'):
        overview+='<h2>Local endpoint screening</h2><p>Local section impedances only. These reflection coefficients do not include intervening vias, line changes or differential coupling.</p><pre>'+escape(json.dumps(report['endpoint_screen'],indent=2))+'</pre>'
    sections='<h2>Routed sections</h2><p>Extracted section impedance and ideal-stackup timing estimates have separate evidence. A section value does not validate via reflections or coupling.</p><div style="overflow:auto"><table><tr><th>Kind / layer</th><th>Length mm</th><th>R DC Ω</th><th>Section Z0 Ω</th><th>Screening delay ns</th><th>Model / review</th></tr>'
    for section in report['path'].get('segments',[]):
        values=[str(section.get('kind',''))+' / '+str(section.get('layer','')),section.get('length_mm'),section.get('resistance_ohm'),section.get('impedance_ohm'),section.get('screening_delay_ns'),section.get('model','')+'; '+section.get('screening_model','')]
        sections+='<tr>'+''.join('<td>'+escape('Unresolved' if v is None else f'{v:.6g}' if isinstance(v,(int,float)) else v)+'</td>' for v in values)+'</tr>'
    sections+='</table></div>'
    from .protocol_view import route_svg
    svg=route_svg(report['path'])
    from .report_plots import plot_section
    plots=plot_section(report)
    from .eye_view import eye_section
    eye=eye_section(report['eye']) if 'eye' in report else ''
    blockers=''.join('<li><strong>'+escape(b['code'])+':</strong> '+escape(b['message'])+' <em>Next: '+escape(b['action'])+'</em></li>' for b in report.get('blockers',[]))
    return_section=''
    if report.get('return_path'):
        from wayricad_runtime.return_path import html_details
        return_section=html_details(report['return_path'])
    document='<!doctype html><meta charset="utf-8"><title>WayriCAD Quick SI</title><style>body{font:15px system-ui;max-width:950px;margin:30px auto;color:#20303c}td,th{padding:7px;text-align:left;border-bottom:1px solid #ddd}pre{white-space:pre-wrap}</style><h1>WayriCAD Quick SI</h1><p>Read-only first-order screening, not protocol signoff.</p>'+svg+overview+plots+'<h2>Timing and termination screen</h2><table>'+rows+'</table>'+eye+sections+return_section+'<h2>Blocking inputs and next actions</h2><ul>'+blockers+'</ul><h2>Assumptions and limitations</h2><ul>'+''.join('<li>'+escape(n)+'</li>' for n in report['notes'])+'</ul><h2>Inputs and path evidence</h2><pre>'+escape(json.dumps({'inputs':report['inputs'],'path':report['path']},indent=2,allow_nan=False))+'</pre>'

    from wayricad_runtime.report_ui import enhance_report, provenance
    path=report.get('path',{});segments=path.get('segments',[])
    known=sum(section.get('impedance_ohm') is not None for section in segments)
    summary=[('Model','Independent first-order route screen'),('Net',path.get('net_name','Unknown')),('Routed length mm',path.get('length_mm','Unknown')),('Section impedance coverage',str(known)+' / '+str(len(segments))),('Delay source',report.get('delay_source','unavailable')),('Z0 source',report.get('z0_source','unavailable')),('Blocking inputs',len(report.get('blockers',[])))]
    return enhance_report(document,status=report.get('status','UNKNOWN'),summary=summary,notice='Screening completion does not establish protocol compliance, crosstalk, differential coupling or discontinuity reflections. Review the route coverage, explicit assumptions and blockers below.',provenance=provenance(report))

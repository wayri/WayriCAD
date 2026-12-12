"""Multi-net triage based only on reported route evidence."""
import math


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def lane_review(cases):
    lanes = []
    for index, case in enumerate(cases):
        child = case.get('report') or {}
        path = child.get('path') or {}
        audit = child.get('return_path') or {}
        unknown = sum(t.get('status') == 'UNKNOWN' for t in audit.get('transitions', []))
        unknown = max(unknown, audit.get('unresolved_transition_count', 0))
        status = case.get('return_status') or audit.get('status') or 'Not requested'
        if unknown or audit.get('unknown_count') or (case.get('inputs', {}).get('return_nets') and not audit):
            status = 'INCOMPLETE'
        ratio = child.get('delay_to_rise_ratio')
        tracks = [(i, s) for i, s in enumerate(path.get('segments', []), 1) if s.get('kind') == 'track']
        checks = []
        for number, section in tracks:
            intent = section.get('routing_intent') or {}
            delta = intent.get('impedance_delta_percent')
            z = section.get('impedance_ohm')
            target = intent.get('target_impedance_ohm')
            if (section.get('status') == 'ok' and _finite(delta) and _finite(z) and z > 0
                    and _finite(target) and target > 0
                    and (path.get('routing_intent') or {}).get('profile_type') == 'single-ended'):
                checks.append(dict(section=number, layer=section.get('layer'), item_uuid=section.get('item_uuid'),
                                   z0_ohm=z, target_ohm=target, deviation_percent=delta))
        lanes.append(dict(case_id=case.get('id', str(index+1)), index=index, return_status=status,
                          unresolved_transitions=unknown, blockers=len(child.get('blockers', [])),
                          edge_ratio=ratio if _finite(ratio) and ratio >= 0 else None,
                          tracks=len(tracks), compared_tracks=len(checks),
                          worst_track=max(checks, key=lambda item: abs(item['deviation_percent']), default=None)))
    edge = max((lane for lane in lanes if lane['edge_ratio'] is not None),
               key=lambda lane: lane['edge_ratio'], default=None)
    mismatch = max((lane for lane in lanes if lane['worst_track']),
                   key=lambda lane: abs(lane['worst_track']['deviation_percent']), default=None)
    return dict(lanes=lanes, highest_delay_to_rise_case=edge and edge['case_id'],
                largest_profile_deviation_case=mismatch and mismatch['case_id'])


def labels(cases):
    review = lane_review(cases)
    result = []
    for case, lane in zip(cases, review['lanes']):
        fields = [case['id'], case.get('net', ''), case['status']]
        if lane['return_status'] != 'Not requested':
            fields.append('Return ' + lane['return_status'])
        if lane['case_id'] == review['largest_profile_deviation_case']:
            fields.append(f"Worst Z0 {lane['worst_track']['deviation_percent']:+.3g}%")
        if lane['case_id'] == review['highest_delay_to_rise_case']:
            fields.append(f"Max delay/rise {lane['edge_ratio']:.3g}")
        result.append(' · '.join(fields))
    return result


def review_html(cases):
    from html import escape
    review = lane_review(cases)
    rows = []
    for lane in review['lanes']:
        worst = lane['worst_track']
        text = (f"#{worst['section']} {worst['layer']} · {worst['z0_ohm']:.5g} Ω vs "
                f"{worst['target_ohm']:.5g} Ω ({worst['deviation_percent']:+.4g}%)" if worst else 'Unavailable')
        ratio = lane['edge_ratio']
        fields = ['Unknown' if ratio is None else f'{ratio:.5g}', text,
                  f"{lane['compared_tracks']} / {lane['tracks']}", lane['return_status'],
                  lane['unresolved_transitions'] if lane['return_status'] != 'Not requested' else '—', lane['blockers']]
        rows.append(f'<tr><td><a href="#si-case-{lane["index"]}">{escape(str(lane["case_id"]))}</a></td>'
                    + ''.join('<td>'+escape(str(field))+'</td>' for field in fields) + '</tr>')
    return ('<h2>Lane review</h2><p>Highest delay / rise time: <b>'
            + escape(str(review['highest_delay_to_rise_case'] or 'Unavailable'))
            + '</b>. Largest absolute profile deviation: <b>'
            + escape(str(review['largest_profile_deviation_case'] or 'Unavailable'))
            + '</b>.</p><p>Compare entered edges and delay assumptions before ranking lanes. '
              'Only resolved tracks with single-ended KiCad targets qualify for deviation. '
              'Partial coverage cannot establish compliance.</p>'
              '<table><thead><tr><th>Case</th><th>Delay / rise</th><th>Worst track vs profile</th>'
              '<th>Compared / tracks</th><th>Return audit</th><th>Unknown transitions</th>'
              '<th>Blockers</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>')

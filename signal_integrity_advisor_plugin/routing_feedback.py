"""Versioned, source-bound Quick SI layout feedback for local consumers."""
from __future__ import annotations

import math


SCHEMA = 'wayricad.quick-si.routing-feedback/v1'


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def build(report, *, source, endpoints=None, target_ohm=None, tolerance_percent=10.,
          max_delay_ns=None):
    """Summarize measured coverage and explicit budgets without inferring a pass."""
    for name, value in (('target_ohm', target_ohm), ('tolerance_percent', tolerance_percent),
                        ('max_delay_ns', max_delay_ns)):
        if value is not None and (not _finite(value) or value <= 0):
            raise ValueError(f'{name} must be finite and positive.')
    if tolerance_percent is None or tolerance_percent >= 100:
        raise ValueError('tolerance_percent must be greater than 0 and less than 100.')

    path = report.get('path') or {}
    route = report.get('route_summary') or {}
    sections = path.get('segments') or ()
    by_id = {}
    for section in sections:
        if section.get('item_uuid'):
            by_id.setdefault(section['item_uuid'], []).append(section)
    findings = []
    for row in report.get('blockers', ()):
        item = row.get('item_uuid')
        # A UUID can have more than one extracted arc chord. Do not assign an
        # exact location to a whole-item finding if the evidence is ambiguous.
        matched = by_id.get(item, ())
        section = matched[0] if len(matched) == 1 else {}
        findings.append(dict(code=row['code'], severity='review' if row['code'] == 'NONUNIFORM_IMPEDANCE' else 'blocked',
                             message=row.get('message'), action=row.get('action'),
                             item_uuid=item, layer=row.get('layer') or row.get('signal_layer') or section.get('layer'),
                             start_mm=section.get('start_mm'), end_mm=section.get('end_mm')))

    return_path = report.get('return_path') or {}
    for row in return_path.get('findings', ()):
        item = row.get('signal_via_id') or row.get('signal_item_id') or row.get('item_uuid')
        findings.append(dict(code=row['code'], severity='blocked' if row.get('level') == 'unknown' else 'review',
                             message=row.get('detail') or row.get('message'), item_uuid=item, layer=row.get('layer'),
                             start_mm=row.get('position_mm'), end_mm=None,
                             action='Inspect the route’s reference copper and return transfer at this finding.'))
    for row in return_path.get('transitions', ()):
        if row.get('status') == 'UNKNOWN':
            findings.append(dict(code='RETURN_TRANSITION_UNRESOLVED', severity='blocked',
                                 message='Return transfer at this signal via is unresolved.',
                                 item_uuid=row.get('signal_via_id'), layer=' / '.join(row.get('signal_layers', ())),
                                 start_mm=row.get('position_mm'), end_mm=None,
                                 action='Review the adjacent planes, nearby return vias and missing transition terms.',
                                 nearest_return_via_mm=row.get('nearest_return_via_in_radius_mm'),
                                 sections=row.get('sections', ()), missing_evidence=row.get('missing_evidence', ())))
    bounds = None
    checked = 0
    worst_margin = None
    modeled = [section for section in sections if section.get('kind') == 'track'
               and section.get('status') == 'ok' and _finite(section.get('impedance_ohm'))]
    if target_ohm is not None:
        lower, upper = (target_ohm * (1. + sign * tolerance_percent / 100.) for sign in (-1, 1))
        if not _finite(upper):
            raise ValueError('Impedance tolerance upper bound is outside the numerical range.')
        bounds = [lower, upper]
        for section in modeled:
            checked += 1
            impedance = section['impedance_ohm']
            margin = min(impedance - lower, upper - impedance)
            worst_margin = margin if worst_margin is None else min(margin, worst_margin)
            if margin < 0:
                direction = 'widen' if impedance > upper else 'narrow'
                findings.append(dict(code='SECTION_IMPEDANCE_OUTSIDE_BUDGET', severity='over_limit',
                                     message=f'{impedance:.4g} Ω is outside {lower:.4g}–{upper:.4g} Ω.',
                                     action=f'Consider whether to {direction} this section at the same reference spacing. Check native width and clearance rules, then rescreen.',
                                     item_uuid=section.get('item_uuid'), layer=section.get('layer'),
                                     start_mm=section.get('start_mm'), end_mm=section.get('end_mm'),
                                     measured_ohm=impedance, lower_ohm=lower, upper_ohm=upper,
                                     signed_margin_ohm=margin, width_mm=section.get('width_mm'),
                                     suggested_width_direction=direction, reference_layer=section.get('reference_layer')))
    delay = report.get('delay_ns')
    delay_source = report.get('delay_source')
    delay_reviewed = (_finite(delay) and
                      delay_source == 'Complete modeled routed sections and board stackup')
    if max_delay_ns is not None and delay_reviewed and delay > max_delay_ns:
        findings.append(dict(code='ROUTE_DELAY_OUTSIDE_BUDGET', severity='over_limit',
                             message=f'{delay:.4g} ns exceeds the {max_delay_ns:.4g} ns delay limit.',
                             action='Review route length and stackup, then screen the revised route.',
                             item_uuid=None, layer=None, start_mm=None, end_mm=None,
                             measured_ns=delay, limit_ns=max_delay_ns))
    complete = (path.get('status') == 'ok' and bool(sections) and len(modeled) == len(sections)
                and report.get('terminal_count') == 2
                and (report.get('circuit_topology') or {}).get('complete') is True
                and not any(r['severity'] == 'blocked' for r in findings))
    budget_status = 'not_requested'
    if target_ohm is not None or max_delay_ns is not None:
        if any(row['severity'] == 'over_limit' for row in findings):
            budget_status = 'outside'
        elif not complete or (max_delay_ns is not None and not delay_reviewed):
            budget_status = 'undetermined'
        else:
            budget_status = 'within_screened_limits'

    return dict(schema=SCHEMA, source=dict(source),
                endpoints=dict(endpoints or {}), net=path.get('net_name'),
                analysis_status=report.get('status', 'INCOMPLETE'),
                coverage_status='complete_modeled_sections' if complete else 'incomplete',
                engineering_verdict='not_evaluated',
                summary=dict(route_length_mm=route.get('length_mm'), delay_ns=delay, delay_basis=delay_source,
                             impedance_min_ohm=route.get('modeled_impedance_min_ohm'),
                             impedance_max_ohm=route.get('modeled_impedance_max_ohm'),
                             modeled_length_mm=route.get('modeled_impedance_length_mm'),
                             via_count=path.get('via_count'), return_status=return_path.get('status'),
                             unresolved_return_transitions=return_path.get('unresolved_transition_count')),
                budgets=dict(status=budget_status, impedance_target_ohm=target_ohm,
                             impedance_bounds_ohm=bounds, impedance_sections_checked=checked,
                             worst_modeled_impedance_margin_ohm=worst_margin,
                             max_delay_ns=max_delay_ns,
                             delay_margin_ns=max_delay_ns-delay if max_delay_ns is not None and delay_reviewed else None),
                assumptions=report.get('inputs', {}),
                findings=sorted(findings, key=lambda row: (row['severity'] == 'review',
                                row['severity'] == 'blocked', row['code'], row['item_uuid'] or '')))


def command(args, *, session=None):
    """CLI entry for one immutable saved or authenticated editor revision."""
    from .live_screen import LiveElectricalSession, run_live_feedback, watched_nets
    from .service import execute, source_fingerprints

    if args.geometry_only and not args.live:
        raise ValueError('--geometry-only requires --live.')
    if args.expect_stamp is not None and (not args.live or len(args.expect_stamp) != 64
            or any(c not in '0123456789abcdef' for c in args.expect_stamp)):
        raise ValueError('--expect-stamp requires --live and a 64-character lowercase route digest.')
    inputs = dict(rise_ns=args.rise_ns, frequency_mhz=args.frequency_mhz,
                  return_nets=args.return_net)
    request = dict(mode='route-feedback', board_path=str(args.board.resolve()),
                   source_fingerprints=source_fingerprints(args.board),
                   net=args.net, start=args.start, end=args.end, reference=args.reference,
                   inputs=inputs)
    budgets = dict(target_ohm=args.target_ohm, tolerance_percent=args.tolerance_percent,
                   max_delay_ns=args.max_delay_ns)
    hashes = request['source_fingerprints']
    path = args.board.resolve()
    saved_evidence = dict(saved_board_sha256=hashes[str(path)],
                          project_sha256=hashes[str(path.with_suffix('.kicad_pro'))],
                          custom_rules_sha256=hashes[str(path.with_suffix('.kicad_dru'))])
    if args.start == args.end:
        raise ValueError('Choose different source and receiver pads.')
    if args.live:
        from wayricad_runtime.context import LaunchContext, redact_error
        if not args.source_uuid or not args.receiver_uuid:
            raise ValueError('--live requires reviewed --source-uuid and --receiver-uuid from a saved feedback result.')
        if args.source_uuid.casefold() == args.receiver_uuid.casefold():
            raise ValueError('Source and receiver must have distinct saved pad UUIDs.')
        reviewed = {args.start: args.source_uuid, args.end: args.receiver_uuid}
        try:
            from kipy.errors import ApiError, ConnectionError
        except ImportError as error:
            raise RuntimeError('Install or open the WayriCAD native IPC runtime for live routing feedback.') from error
        origin = LaunchContext.capture()
        nets = watched_nets(request)
        try:
            if args.geometry_only:
                from wayricad_runtime.live_pcb import route_observation
                from .service import require_source

                observation = route_observation(args.board, origin, nets, args.net, include_items=True)
                stamp = observation.pop('route_stamp')
                if args.expect_stamp is not None and stamp != args.expect_stamp:
                    response = None
                else:
                    captured = observation.pop('pad_ids')
                    if any(captured.count(value.casefold()) != 1 for value in reviewed.values()):
                        raise ValueError('A reviewed endpoint is absent from the live signal net. Save and review the pad mapping.')
                    require_source(request)
                    response = dict(schema=SCHEMA, analysis_status='GEOMETRY_ONLY',
                                    coverage_status='geometry_only', engineering_verdict='not_evaluated',
                                    net=args.net, endpoints=reviewed, findings=[],
                                    budgets=dict(status='not_evaluated'),
                                    source=dict(saved_evidence, mode='live_editor', route_stamp=stamp,
                                                watched_nets=list(nets), scope='Current whole-net copper geometry.'),
                                    summary=observation)
            else:
                response = run_live_feedback(request, origin, nets, reviewed, budgets,
                                             expected_stamp=args.expect_stamp,
                                             session=session if session is not None else LiveElectricalSession())
        except (ApiError, ConnectionError) as error:
            raise RuntimeError(redact_error(error)) from None
        if response is None:
            return dict(schema=SCHEMA, analysis_status='SUPERSEDED', coverage_status='unavailable',
                        engineering_verdict='not_evaluated', net=args.net, endpoints=reviewed,
                        source=dict(mode='live_editor', expected_route_stamp=args.expect_stamp),
                        findings=[], summary={}, budgets=dict(status='undetermined'),
                        action='Request feedback again after the edited route settles.')
        return response
    if args.source_uuid or args.receiver_uuid:
        raise ValueError('Use endpoint UUID arguments with --live.')
    result = execute(request)
    evidence = dict(saved_evidence, mode='saved_pcb')
    if result['report'].get('saved_board_provenance'):
        record = result['report']['saved_board_provenance']
        evidence.update(analysis_converter_sha256=record.get('converter_sha256'),
                        analysis_converter_version=record.get('converter_version'))
    return build(result['report'], source=evidence, endpoints=result['endpoint_uuids'], **budgets)

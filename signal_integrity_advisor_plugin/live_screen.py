"""Run a Quick SI path against an owned snapshot of the launching editor."""
from __future__ import annotations

from pathlib import Path


def watched_nets(request):
    """Track the signal and any explicitly selected return copper."""
    return tuple(sorted({request['net'], *request['inputs'].get('return_nets', ())} - {''}))


def endpoint_ids(board, net, labels):
    """Get the unique saved or captured physical pad for each reviewed label."""
    current = {label: [] for label in labels}
    references = {label.rsplit('.', 1)[0] for label in current}
    for footprint in board.GetFootprints():
        reference = footprint.GetReference()
        if reference not in references:
            continue
        for pad in footprint.Pads():
            label = reference + '.' + pad.GetNumber()
            if label in current and pad.GetNetname() == net:
                current[label].append(str(pad.m_Uuid.AsString()))
    return {label: ids[0] for label, ids in current.items() if len(ids) == 1}


def require_endpoints(board, net, reviewed):
    """Verify the captured endpoint pads still have the reviewed UUIDs."""
    current = endpoint_ids(board, net, reviewed)
    if {label: value.casefold() for label, value in current.items()} != {
        label: value.casefold() for label, value in reviewed.items()
    }:
        raise ValueError('A reviewed source or receiver changed identity or net in KiCad. Review the endpoints and run again.')


def _read_live(request, origin, nets, cancelled, capture_stamp, analyze, *, expected_stamp=None, native_copy=False):
    """Bind a result to the same settled net stamp before capture and delivery."""
    from wayricad_runtime.live_pcb import LiveRouteChanged, capture_live_pcb, route_stamp
    from .service import require_source, source_fingerprints

    path = request['board_path']
    if cancelled():
        raise InterruptedError('Live Quick SI cancelled.')
    if not native_copy:
        require_source(request)
    options = {'watch_nets': nets}
    if native_copy:
        options['native_copy'] = True
        options['expected_fingerprints'] = request['source_fingerprints']
    if expected_stamp is not None:
        options['expected_route_stamp'] = expected_stamp
    try:
        with capture_live_pcb(path, origin, **options) as (snapshot, evidence):
            stamp = evidence['route_stamp']
            capture_stamp(stamp)
            if evidence['origin_sha256'] != request['source_fingerprints'][str(Path(path).resolve())]:
                raise ValueError('The saved PCB changed while capturing the live route.')
            # The capture already sealed all three files. Reuse its hashes;
            # the worker will independently verify them before loading.
            if evidence.get('snapshot_sha256'):
                files = (snapshot, snapshot.with_suffix('.kicad_pro'), snapshot.with_suffix('.kicad_dru'))
                keys = ('snapshot_sha256', 'project_sha256', 'custom_rules_sha256')
                fingerprints = {str(file.resolve()): evidence[key] for file, key in zip(files, keys)}
            else:
                fingerprints = source_fingerprints(snapshot)
            worker_request = dict(request, board_path=str(snapshot), source_fingerprints=fingerprints)
            if cancelled():
                raise InterruptedError('Live Quick SI cancelled.')
            result = analyze(worker_request, snapshot, evidence)
    except LiveRouteChanged as error:
        capture_stamp(error.route_stamp)
        return None
    if cancelled():
        raise InterruptedError('Live Quick SI cancelled.')
    if not native_copy:
        if route_stamp(path, origin, nets) != stamp:
            return None
        require_source(request)
    return result


def source_evidence(evidence):
    """Publish saved custody and capture identity without paths or IPC credentials."""
    return dict(mode='live_editor', route_stamp=evidence['route_stamp'],
                watched_nets=evidence.get('route_nets', []),
                saved_board_sha256=evidence['origin_sha256'],
                snapshot_sha256=evidence.get('snapshot_sha256'),
                project_sha256=evidence.get('project_sha256'),
                custom_rules_sha256=evidence.get('custom_rules_sha256'),
                scope='Authenticated originating editor. Freshness is limited to the listed nets and saved project/rules.')


def _strip_snapshot(report):
    for key in ('source_path', 'source_sha256', 'source_fingerprints', 'saved_board_provenance'):
        report.pop(key, None)


class LiveElectricalSession:
    """Reuse one verified native context for consecutive captures in this monitor."""

    def __init__(self):
        from threading import Lock
        from .live_electrical_cache import ElectricalCache

        self._cache = ElectricalCache()
        self._lock = Lock()

    def screen(self, request, snapshot, origin, nets, reviewed, cancelled, *, snapshot_bytes=None):
        from .quick_si import _analyze

        identity = (origin, tuple(request['source_fingerprints'].items()))
        with self._lock:
            if cancelled():
                raise InterruptedError('Live Quick SI cancelled.')
            board, engine, reuse = self._cache.prepare(snapshot, nets, identity, snapshot_bytes=snapshot_bytes)
            if cancelled():
                raise InterruptedError('Live Quick SI cancelled.')
            require_endpoints(board, request['net'], reviewed)
            report, path = _analyze(board, request['net'], request['start'], request['end'],
                                    request.get('reference', 'Auto'), _engine=engine,
                                    **request['inputs'])
            if cancelled():
                raise InterruptedError('Live Quick SI cancelled.')
            report['live_evaluation'] = reuse
            return report, path, board


def run_live_screen(request, origin, nets, reviewed, cancelled, capture_stamp, *, session=None):
    """Return native preview objects from the same immutable copy the worker used."""
    from wayricad_runtime.saved_board import load_board
    from .routing_feedback import build
    from .service import restore_path, run_job

    def analyze(worker_request, snapshot, evidence):
        if session is not None:
            report, measured_path, board = session.screen(
                request, snapshot, origin, nets, reviewed, cancelled,
                snapshot_bytes=evidence.get('snapshot_bytes'))
        else:
            board = load_board(snapshot)
            if board is None:
                raise ValueError('KiCad could not load the private live PCB preview.')
            require_endpoints(board, request['net'], reviewed)
            payload = run_job(worker_request, cancelled=cancelled, background=True)
            measured_path = restore_path(payload, board)
            report = dict(payload['report'])
        _strip_snapshot(report)
        report['live_editor_preview'] = True
        report['routing_feedback'] = build(report, source=source_evidence(evidence), endpoints=reviewed)
        return report, measured_path, board

    return _read_live(request, origin, nets, cancelled, capture_stamp, analyze, native_copy=session is not None)


def run_live_channel(request, origin, nets, reviewed, cancelled, capture_stamp):
    """Extract the ordered lossy channel on a private editor copy in one worker."""
    from .service import run_job

    def analyze(worker_request, _snapshot, evidence):
        worker_request['live_channel_endpoints'] = reviewed
        payload = run_job(worker_request, cancelled=cancelled, background=True)
        extraction = payload['extraction']
        _strip_snapshot(extraction)
        extraction['live_editor_preview'] = True
        extraction['live_provenance'] = source_evidence(evidence)
        return extraction

    return _read_live(request, origin, nets, cancelled, capture_stamp, analyze)


def run_live_feedback(request, origin, nets, reviewed, budgets, *, expected_stamp=None, session=None):
    """Compute a one-shot routing reply in the CLI process without a second PCB load."""
    from .routing_feedback import build
    from .service import execute

    def analyze(worker_request, _snapshot, evidence):
        if session is not None:
            report, _, _ = session.screen(request, _snapshot, origin, nets, reviewed, lambda: False,
                                          snapshot_bytes=evidence.get('snapshot_bytes'))
        else:
            worker_request['live_screen_endpoints'] = reviewed
            report = execute(worker_request)['report']
        return build(report, source=source_evidence(evidence) | (
            {'evaluation': report['live_evaluation']} if 'live_evaluation' in report else {}),
            endpoints=reviewed, **budgets)

    return _read_live(request, origin, nets, lambda: False, lambda _stamp: None, analyze,
                      expected_stamp=expected_stamp, native_copy=session is not None)

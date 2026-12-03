"""An owned, read-only copy of the originating editor's current PCB."""

from contextlib import contextmanager
import os
import math
from pathlib import Path
import shutil
import tempfile


class LiveRouteChanged(ValueError):
    """The watched editor geometry changed before the snapshot was sealed."""

    def __init__(self, route_stamp):
        super().__init__('Live routing changed during capture. Run again after the edit settles.')
        self.route_stamp = route_stamp


@contextmanager
def capture_live_pcb(board_path, origin, *, watch_nets=(), expected_route_stamp=None,
                     native_copy=False, expected_fingerprints=None):
    """Yield an IPC board copy and provenance without saving the working PCB."""
    from .analysis_selection import _board_for_origin
    from .context import connect
    from .saved_board import _inputs, _sha

    path = Path(board_path).resolve()
    before = _inputs(path)
    if before[str(path)] is None:
        raise ValueError('Save the PCB once to establish its project and rule context.')
    if expected_fingerprints is not None and before != expected_fingerprints:
        raise ValueError('The saved PCB or project rules changed. Reopen Quick SI and rerun.')
    client = connect(launch_context=origin, timeout_ms=15000)
    board = _board_for_origin(client, path)
    serialize = getattr(board, 'get_as_string', None)
    if not callable(serialize):
        raise ValueError('This KiCad connection does not support reading the active PCB geometry.')
    watched = sorted(set(watch_nets))
    route = _route_digest(board, watched) if watched else None
    if expected_route_stamp is not None and route != expected_route_stamp:
        raise LiveRouteChanged(route)
    with tempfile.TemporaryDirectory(prefix='wayricad-live-pcb-',
                                     dir=os.environ.get('WAYRICAD_ANALYSIS_SCRATCH') or None) as folder:
        snapshot = Path(folder) / path.name
        save_copy = getattr(board, 'save_as', None) if native_copy else None
        copied = False
        if callable(save_copy):
            from kipy.errors import ApiError
            from kipy.proto.common import ApiStatusCode

            # SaveCopyOfDocument targets this owned path without saving the
            # live document. Fall back only on an explicitly unsupported API.
            try:
                save_copy(str(snapshot), overwrite=False, include_project=False)
                copied = True
            except ApiError as error:
                if error.code != ApiStatusCode.AS_UNHANDLED:
                    raise
        if not copied:
            contents = serialize()
            if not isinstance(contents, str) or not contents.lstrip().startswith('(kicad_pcb'):
                raise ValueError('KiCad did not return usable active PCB geometry.')
            snapshot.write_bytes(contents.encode('utf-8'))
        with snapshot.open('rb') as stream:
            if not stream.read(256).lstrip().startswith(b'(kicad_pcb'):
                raise ValueError('KiCad did not return a usable private PCB copy.')
        confirmed_board = _board_for_origin(client, path)
        if watched and _route_digest(confirmed_board, watched) != route:
            raise LiveRouteChanged(route)
        for suffix in ('.kicad_pro', '.kicad_dru'):
            source = path.with_suffix(suffix)
            if before[str(source)] is not None:
                shutil.copyfile(source, snapshot.with_suffix(suffix))
        snapshot_bytes = None
        if expected_fingerprints is None:
            if _inputs(path) != before:
                raise ValueError('Saved board or rules changed during capture. Run again.')
            path_hashes = _inputs(snapshot)
        else:
            from hashlib import sha256

            snapshot_bytes = snapshot.read_bytes()
            path_hashes = {str(snapshot): sha256(snapshot_bytes).hexdigest()}
            for suffix in ('.kicad_pro', '.kicad_dru'):
                local = snapshot.with_suffix(suffix)
                digest = _sha(local) if local.is_file() else None
                if digest != before[str(path.with_suffix(suffix))]:
                    raise ValueError('Saved project rules changed during capture. Run again.')
                path_hashes[str(local)] = digest
        record = {
            'mode': 'editor-copy',
            'origin_sha256': before[str(path)],
            'snapshot_sha256': path_hashes[str(snapshot)],
            'project_source': 'saved project and custom rules',
            'project_sha256': before[str(path.with_suffix('.kicad_pro'))],
            'custom_rules_sha256': before[str(path.with_suffix('.kicad_dru'))],
        }
        if watched:
            record.update(route_stamp=route, route_nets=watched)
        if snapshot_bytes is not None:
            record['snapshot_bytes'] = snapshot_bytes
        yield snapshot, record
        if expected_fingerprints is not None and watched:
            # Reuse the authenticated connection. Re-resolve the open document
            # so an editor that switched boards cannot accept this result.
            current = _route_digest(_board_for_origin(client, path), watched)
            if current != route:
                raise LiveRouteChanged(current)
        if _inputs(path) != before or _inputs(snapshot) != path_hashes:
            raise ValueError('The saved design or private analysis input changed during the live run. Run again.')

def route_stamp(board_path, origin, nets):
    """Fingerprint only the requested live copper; never serialize the board to poll."""
    from .analysis_selection import _board_for_origin
    from .context import connect

    names = sorted(set(nets))
    if not names:
        raise ValueError('Choose a solved net before watching editor routing.')
    client = connect(launch_context=origin, timeout_ms=2500)
    board = _board_for_origin(client, Path(board_path).resolve())
    return _route_digest(board, names)


def route_observation(board_path, origin, nets, signal, *, include_items=False):
    """Measure net copper from a scoped read without serializing the PCB."""
    from .analysis_selection import _board_for_origin, _request_nets, identity
    from .context import connect
    from kipy.board_types import ArcTrack, BoardLayer, Pad, Track, Via, Zone

    names = sorted(set(nets))
    if signal not in names:
        raise ValueError('Choose a signal within the watched net scope.')
    client = connect(launch_context=origin, timeout_ms=2500)
    board = _board_for_origin(client, Path(board_path).resolve())
    items = board.get_items_by_net(_request_nets(names))
    rows, widths, pads = [], [], []
    layers = {}
    tracks = vias = zones = 0
    for item in items:
        if getattr(getattr(item, 'net', None), 'name', None) != signal:
            continue
        if isinstance(item, Pad):
            pads.append(identity(item))
        elif isinstance(item, Via):
            vias += 1
        elif isinstance(item, Zone):
            zones += 1
        elif isinstance(item, (Track, ArcTrack)):
            layer = BoardLayer.Name(item.layer)
            length, width = item.length() / 1e6, item.width / 1e6
            if not math.isfinite(length) or not math.isfinite(width) or length < 0 or width <= 0:
                raise ValueError('KiCad returned invalid route geometry.')
            layers[layer] = layers.get(layer, 0.) + length
            tracks += 1
            widths.append(width)
            if include_items:
                rows.append(dict(item_uuid=identity(item), layer=layer, length_mm=length, width_mm=width))
    result = dict(route_stamp=_items_digest(items, names), watched_nets=names,
                  pad_ids=sorted(pads), track_count=tracks, via_count=vias, zone_count=zones,
                  track_length_mm=sum(layers.values()), track_length_by_layer_mm=dict(sorted(layers.items())),
                  width_min_mm=min(widths, default=None), width_max_mm=max(widths, default=None))
    if include_items:
        result['tracks'] = sorted(rows, key=lambda row: row['item_uuid'])
    return result


def _route_digest(board, names):
    from .analysis_selection import _request_nets

    return _items_digest(board.get_items_by_net(_request_nets(names)), names)


def _items_digest(items, names):
    from hashlib import sha256
    from .analysis_selection import identity

    tracks = sorted((identity(item),item.proto.SerializeToString(deterministic=True)) for item in items)
    digest = sha256()
    for name in names:
        digest.update(name.encode('utf-8') + b'\0')
    for identifier,data in tracks:
        digest.update(identifier.encode('ascii') + len(data).to_bytes(8,'big') + data)
    return digest.hexdigest()

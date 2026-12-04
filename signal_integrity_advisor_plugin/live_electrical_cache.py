"""Reuse immutable native PCB inputs across verified live routing revisions."""
from __future__ import annotations

from copy import copy
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .measurement import TraceMeasurementEngine

_NATIVE_HEADER = re.compile(rb'\(kicad_pcb(\r?\n)\t\(version 20260206\)')
_TOP_LEVEL = re.compile(rb'(?m)^\t\(([a-z_][a-z_0-9]*)(?=[ \t\r\n])')
_ROUTING = {b'segment', b'arc', b'via'}
_METADATA = {b'version', b'generator', b'generator_version', b'general', b'paper',
             b'title_block', b'layers', b'setup', b'net'}
_NET = re.compile(rb'(?m)^\t\t\(net ("(?:[^"\\\r\n]|\\[^\r\n])*")\)\r?$')
_UUID = re.compile(rb'(?m)^\t\t\(uuid "([a-f0-9-]{36})"\)\r?$')


def _context_digest(data, head, tail):
    digest = sha256(memoryview(data)[:head])
    digest.update(memoryview(data)[tail:])
    return digest.hexdigest()


def _routing_records(data, markers, limit, ending, nets, *, contiguous):
    route, seen = [], set()
    encoded = {name.encode('utf-8') for name in nets}
    for index, marker in enumerate(markers):
        if marker[1] not in _ROUTING:
            if contiguous:
                return None
            continue
        end = markers[index + 1].start() if index + 1 < len(markers) else limit
        block = data[marker.start():end]
        if (len(block) > 65536 or not block.endswith(ending)
                or ending in block[:-len(ending)]):
            return None
        name = _NET.findall(block)
        uid = _UUID.findall(block)
        if len(name) != 1 or len(uid) != 1 or uid[0] in seen:
            return None
        seen.add(uid[0])
        # The overwhelmingly common native net token is unescaped. Keep it
        # in bytes and decode only when the writer had to escape characters.
        raw = name[0]
        if b'\\' in raw:
            try:
                in_scope = json.loads(raw) in nets
            except (UnicodeError, ValueError):
                return None
        else:
            in_scope = raw[1:-1] in encoded
        if in_scope:
            route.append((uid[0].decode('ascii'), marker[1], block))
    return route


def partition(data, nets, window=None):
    """Reuse a routing window only if its entire native context still hashes identically."""
    native = _NATIVE_HEADER.match(data)
    if native is None:
        return None
    newline = native[1]
    ending = newline + b'\t)' + newline
    root_end = b')' + newline
    if not data.endswith(newline + root_end):
        return None
    if window is not None:
        head, suffix_length, header_end, context = window
        tail = len(data) - suffix_length
        if head <= tail and _context_digest(data, head, tail) == context:
            markers = list(_TOP_LEVEL.finditer(data, head, tail))
            if (markers and markers[0].start() == head) or (not markers and head == tail):
                route = _routing_records(data, markers, tail, ending, nets, contiguous=True)
                if route is not None:
                    return context, data[:header_end], route, window

    # The native writer escapes newlines in quoted atoms. Foreign formatting
    # or an incomplete routing boundary cannot enter the verified cache.
    markers = list(_TOP_LEVEL.finditer(data))
    header_end = next((m.start() for m in markers if m[1] not in _METADATA), None)
    if header_end is None:
        return None
    limit = len(data) - len(root_end)
    route = _routing_records(data, markers, limit, ending, nets, contiguous=False)
    if route is None:
        return None
    routing = [index for index, marker in enumerate(markers) if marker[1] in _ROUTING]
    window = None
    if routing and len(routing) == routing[-1] - routing[0] + 1:
        head = markers[routing[0]].start()
        tail = markers[routing[-1]+1].start() if routing[-1]+1 < len(markers) else limit
        context = _context_digest(data, head, tail)
        window = head, len(data) - tail, header_end, context
    else:
        digest = sha256()
        unmodified = 0
        for index in routing:
            digest.update(memoryview(data)[unmodified:markers[index].start()])
            unmodified = markers[index+1].start() if index+1 < len(markers) else limit
        digest.update(memoryview(data)[unmodified:])
        context = digest.hexdigest()
    return context, data[:header_end], route, window


class _BoardView:
    """Read-only native board inputs with a private track inventory for this revision."""

    def __init__(self, context, tracks, track_owner=None):
        self._context = context
        self._tracks = tuple(tracks)
        self._track_owner = track_owner

    def GetTracks(self):
        return self._tracks

    def __getattr__(self, name):
        return getattr(self._context, name)


class _Engine(TraceMeasurementEngine):
    def __init__(self, board, stackup, geometry=None):
        super().__init__(board)
        self._source_stackup = stackup
        if geometry is not None:
            self._geometry_cache = copy(geometry)
            self._geometry_cache.engine = self
            self._geometry_cache.board = board
            self._geometry_cache.notes = []

    def _stackup_from_board_file(self):
        return self._source_stackup


class ElectricalCache:
    """One verified context and immutable native items from its latest routing revision."""

    def __init__(self):
        self.key = None
        self.board = self.engine = None
        self.items = {}
        self.window = None

    def _cold(self, path, scope, key, partitioned):
        from wayricad_runtime.saved_board import load_board

        self.key = None
        self.board = self.engine = None
        self.items = {}
        self.window = None
        board = load_board(path)
        if board is None:
            raise ValueError('KiCad could not load the private PCB copy.')
        stackup = TraceMeasurementEngine(board)._stackup_from_board_file()
        # Older converted boards and noncanonical writers retain the full path.
        if partitioned is None or not stackup:
            return board, None, 'full_snapshot'
        native = {str(item.m_Uuid.AsString()): item for item in board.GetTracks()
                  if str(item.GetNetname()) in scope}
        route = partitioned[2]
        if len(native) != len(route) or any(uid not in native for uid, _, _ in route):
            return board, None, 'full_snapshot'
        self.key = key
        self.window = partitioned[3]
        self.board = board
        self.engine = _Engine(board, stackup)
        self.items = {uid: (raw, native[uid], board) for uid, _, raw in route}
        return _BoardView(board, (native[uid] for uid, _, _ in route), board), self.engine, 'full_snapshot'

    def prepare(self, path, scope, identity, *, snapshot_bytes=None):
        import pcbnew

        path = Path(path)
        data = path.read_bytes() if snapshot_bytes is None else snapshot_bytes
        partitioned = partition(data, scope, self.window)
        key = (identity, tuple(scope), partitioned[0]) if partitioned else None
        if self.key is None or self.key != key:
            return self._cold(path, scope, key, partitioned)

        _, header, route, self.window = partitioned
        changed = [(uid, kind, block) for uid, kind, block in route
                   if uid not in self.items or self.items[uid][0] != block]
        updated = {}
        if changed:
            # A bounded native mini-board preserves KiCad's own net/layer/arc
            # and via parsing. The full snapshot remains sealed for fallback.
            with TemporaryDirectory(prefix='tracks-', dir=path.parent) as directory:
                tiny = Path(directory) / 'tracks.kicad_pcb'
                tiny.write_bytes(header + b''.join(raw for _, _, raw in changed) + b')\n')
                try:
                    small = pcbnew.LoadBoard(str(tiny))
                except (OSError, RuntimeError):
                    small = None
            if small is None:
                return self._cold(path, scope, key, partitioned)
            by_id = {str(item.m_Uuid.AsString()): item for item in small.GetTracks()}
            native_types = {b'segment': 'PCB_TRACK', b'arc': 'PCB_ARC', b'via': 'PCB_VIA'}
            if len(by_id) != len(changed) or any(
                uid not in by_id or by_id[uid].GetClass() != native_types[kind]
                or str(by_id[uid].GetNetname()) not in scope for uid, kind, _ in changed
            ):
                return self._cold(path, scope, key, partitioned)
            updated = {uid: (raw, by_id[uid], small) for uid, _, raw in changed}

        items = {uid: updated[uid] if uid in updated else self.items[uid] for uid, _, _ in route}
        view = _BoardView(self.board, (row[1] for row in items.values()),
                          tuple(row[2] for row in items.values()))
        engine = _Engine(view, self.engine._source_stackup, self.engine._geometry_cache)
        self.engine, self.items = engine, items
        return view, engine, 'reused_native_context'

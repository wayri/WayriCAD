"""Read an exact electrical projection on KiCad's editor thread.

The solver receives an owned native board. It never follows pointers into
the editable board or serializes its full geometry.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class NativeSnapshot:
    board: object
    stackup: tuple
    revision: tuple


def board_revision(board):
    """The native timestamp is only meaningful for the same open document."""
    if board is None:
        return None
    return (int(board.this), str(Path(board.GetFileName()).resolve()), int(board.GetTimeStamp()))


def _copy_item(pcb, item, board, cast=None):
    clone = pcb.Cast_to_BOARD_ITEM(item.Clone())
    if clone is None or str(clone.m_Uuid.AsString()) != str(item.m_Uuid.AsString()):
        raise ValueError('KiCad could not copy a native item with its original UUID.')
    if cast is not None:
        clone = cast(clone)
    clone.thisown = True
    clone.SetParent(board)
    clone.SetParentGroup(None)
    return clone


def _private_board(pcb):
    """The stock embedded binding can refuse CreateEmptyBoard."""
    board = pcb.CreateEmptyBoard()
    if board is None or not board.this:
        with TemporaryDirectory(prefix='wayricad-native-si-') as directory:
            path = Path(directory) / 'empty.kicad_pcb'
            path.write_text(
                '(kicad_pcb (version 20260206) (generator pcbnew) '
                '(general (thickness 1.6)) (paper "A4") '
                '(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user)) '
                '(setup (pad_to_mask_clearance 0)))',
                encoding='utf-8')
            board = pcb.LoadBoard(str(path))
    if board is None or not board.this:
        raise RuntimeError('This KiCad build could not allocate an isolated native analysis board.')
    # Both constructors allocated a new board. The embedded bindings
    # may return a non-owning SWIG wrapper for LoadBoard.
    board.thisown = True
    return board


def capture(board, nets):
    """Clone all native inputs of the selected signal/return screen synchronously."""
    import pcbnew as pcb
    from .measurement import TraceMeasurementEngine

    revision = board_revision(board)
    if revision is None or not board.GetFileName():
        raise ValueError('Open a named PCB in the launching KiCad editor.')
    scope = frozenset(nets)
    if not scope or '' in scope:
        raise ValueError('Choose the signal and any explicitly reviewed return nets.')

    detached = _private_board(pcb)
    layers = board.GetEnabledLayers()
    copper = set(layers.CuStack())
    detached.SetEnabledLayers(layers)
    detached.SetDesignSettings(board.GetDesignSettings())
    for layer in copper:
        detached.SetLayerName(layer, board.GetLayerName(layer))

    # The normal formatter/parser handle dielectric sub-layers and units.
    # At this point detached is empty, so this formats only board metadata.
    formatter = pcb.STRING_FORMATTER()
    pcb.PCB_IO_KICAD_SEXPR().FormatBoardToFormatter(formatter, detached)
    stackup = tuple(TraceMeasurementEngine(detached)._stackup_from_text(formatter.GetString()))

    def bind_net(source, clone):
        name = str(source.GetNetname())
        if name:
            net = detached.FindNet(name)
            if net is None:
                net = pcb.NETINFO_ITEM(detached, name, int(source.GetNetCode()))
                detached.Add(net)
            clone.SetNet(net)
        else:
            clone.SetNetCode(0)

    def add(clone):
        # The projection is read-only. Connectivity is rebuilt by the SI
        # extractor, so avoid building a second native editor index here.
        detached.AddNative(clone, pcb.ADD_MODE_BULK_APPEND, True)
        clone.thisown = False

    casts = {'PCB_TRACK': pcb.Cast_to_PCB_TRACK, 'PCB_ARC': pcb.Cast_to_PCB_ARC,
             'PCB_VIA': pcb.Cast_to_PCB_VIA}
    for name in sorted(scope):
        net = board.FindNet(name)
        if net is None:
            continue
        for track in board.TracksInNet(net.GetNetCode()):
            clone = _copy_item(pcb, track, detached, casts[track.GetClass()])
            bind_net(track, clone)
            add(clone)

    for footprint in board.GetFootprints():
        source_pads = tuple(footprint.Pads())
        if not any(str(pad.GetNetname()) in scope for pad in source_pads):
            continue
        clone = _copy_item(pcb, footprint, detached, pcb.Cast_to_FOOTPRINT)
        original = {str(pad.m_Uuid.AsString()): pad for pad in source_pads}
        cloned_pads = tuple(clone.Pads())
        if len(original) != len(cloned_pads):
            raise ValueError('KiCad could not copy a footprint with unambiguous pad IDs.')
        for pad in cloned_pads:
            bind_net(original[str(pad.m_Uuid.AsString())], pad)
        add(clone)

    # All filled zones matter. Auto reference and the lateral copper guard
    # can use different nets, including fills outside the selected signal.
    for zone in board.Zones():
        clone = _copy_item(pcb, zone, detached, pcb.Cast_to_ZONE)
        bind_net(zone, clone)
        add(clone)
    for drawing in board.Drawings().iterator():
        if drawing.GetLayer() in copper:
            add(_copy_item(pcb, drawing, detached))

    if board_revision(board) != revision:
        raise InterruptedError('KiCad changed the board during native capture.')
    return NativeSnapshot(detached, stackup, revision)


def screen(snapshot, request, reviewed):
    """Run the existing complete electrical screen on a detached snapshot."""
    from .live_electrical_cache import _Engine
    from .live_screen import require_endpoints
    from .quick_si import _analyze
    from .routing_feedback import build

    board = snapshot.board
    require_endpoints(board, request['net'], reviewed)
    engine = _Engine(board, snapshot.stackup) if snapshot.stackup else None
    report, path = _analyze(board, request['net'], request['start'], request['end'],
                            request.get('reference', 'Auto'), _engine=engine, **request['inputs'])
    report['live_editor_preview'] = True
    report['live_evaluation'] = 'native_selective_snapshot'
    report['routing_feedback'] = build(
        report, source=dict(mode='native_editor_selective', board_revision=snapshot.revision[2],
                            scope='Native signal and return tracks, relevant footprints and pads, current stackup and copper context.'),
        endpoints=reviewed)
    return report, path, board

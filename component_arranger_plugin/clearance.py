"""Read-only, conservative copper screening for placement search. Units are mm."""
from dataclasses import dataclass, replace
from functools import lru_cache
from math import floor

from . import engine


@dataclass(frozen=True)
class Shape:
    label: str
    polygon: tuple
    layers: frozenset
    clearance: float
    radius: float = 0.
    drilled: bool = False


def tiles(poly, margin):
    l,t,r,b = engine._bounds(poly)
    x,y = floor((l-margin)/5),floor((t-margin)/5)
    w,h = floor((r+margin)/5)-x+1,floor((b+margin)/5)-y+1
    if w*h > 400:
        return None
    return [(i,j) for i in range(x,x+w) for j in range(y,y+h)]


class Screen:
    """No native handles in the solver thread. Large features bypass the tile index."""
    def __init__(self, local, fixed, edge, hole, drill):
        self.edge,self.hole,self.drill = edge,hole,drill
        self.fixed = fixed
        self.index,self.large = {},[]
        for item in fixed:
            keys = tiles(item.polygon,item.radius+max(item.clearance,hole,drill))
            if keys is None:
                self.large.append(item)
            else:
                for key in keys:
                    self.index.setdefault(key,[]).append(item)

        @lru_cache(maxsize=256)
        def transformed(key,x,y,angle,side):
            pose = engine.Footprint(key,'',x,y,angle,side)
            return tuple(replace(p, polygon=tuple(engine.transform(q,pose) for q in p.polygon),
                                 layers=p.layers if side=='top' else
                                 frozenset(-layer for layer in p.layers)) for p in local[key])
        self.transformed = transformed
        # Reject distant component pairs once, before walking every pad of a BGA.
        @lru_cache(maxsize=256)
        def extent(key,x,y,angle,side):
            pads = transformed(key,x,y,angle,side)
            if not pads:
                return None
            points = tuple(q for p in pads for q in p.polygon)
            l,t,r,b = engine._bounds(points)
            d = max(hole,drill,max(p.clearance for p in pads))
            return l-d,t-d,r+d,b+d
        self.extent = extent

    def pads(self,f):
        return self.transformed(f.key,f.x,f.y,f.angle,f.side)

    def nearby(self,pad):
        keys = tiles(pad.polygon,pad.clearance)
        if keys is None:
            return self.fixed
        return self.large + [item for k in keys for item in self.index.get(k,())]

    def conflict(self,fp,others,outline,holes):
        box = self.extent(fp.key,fp.x,fp.y,fp.angle,fp.side)
        if box is None:
            return None
        adjacent = []
        for other in others:
            if other.key == fp.key:
                continue
            candidate = self.extent(other.key,other.x,other.y,other.angle,other.side)
            if candidate is None:
                continue
            l,t,r,b = candidate
            if not (box[2]<l or box[3]<t or box[0]>r or box[1]>b):
                adjacent.extend(self.pads(other))
        for pad in self.pads(fp):
            if ((outline and not engine._contained(pad.polygon,outline,self.edge)) or
                    any(engine.polygons_conflict(pad.polygon,h,self.edge) for h in holes)):
                return 'Edge.Cuts', f'{pad.label} copper to edge {self.edge:g} mm'
            for group in (self.nearby(pad), adjacent):
                for item in group:
                    if not (pad.layers & item.layers):
                        continue
                    gap = max(pad.clearance,item.clearance,
                              self.hole if pad.drilled or item.drilled else 0,
                              self.drill if pad.drilled and item.drilled else 0)
                    if engine.polygons_conflict(pad.polygon,item.polygon,item.radius+gap):
                        return item.label, f'{pad.label} copper/drill reserve {gap:g} mm'
        return None


def capture(board,api,selected):
    from .native import _box_polygon,uid,set_pose
    rules = board.GetDesignSettings()
    mm = api.ToMM
    local,fixed = {},[]
    # +1 front, -1 back, 0 internal. Inner layers are conservatively combined.
    layers = tuple((layer,1 if layer==api.F_Cu else -1 if layer==api.B_Cu else 0)
                   for layer in board.GetEnabledLayers().CuStack())
    def span(item):
        return frozenset(code for layer,code in layers if item.IsOnLayer(layer))
    def clearance(item):
        nc = rules.m_NetSettings.GetEffectiveNetClass(item.GetNetname())
        return mm(max(0,rules.m_MinClearance,nc.GetClearance()))
    for fp in board.GetFootprints():
        key = uid(fp)
        if key in selected:
            fp = api.Cast_to_FOOTPRINT(fp.Duplicate(False))
            set_pose(fp,(0,0,0,'top'),api)
            local[key] = []
        for p in fp.Pads():
            drilled = max(p.GetDrillSize().x,p.GetDrillSize().y)>0
            gap = max(clearance(p),mm(fp.GetLocalClearance() or 0),mm(p.GetLocalClearance() or 0))
            shape = Shape(f'{fp.GetReference()}.{p.GetNumber()} [{p.GetNetname()}]',
                          _box_polygon(p.GetBoundingBox(),api),
                          frozenset((-1,0,1)) if drilled else span(p),gap,drilled=drilled)
            local.get(key,fixed).append(shape)
    for track in board.GetTracks():
        via = isinstance(track,api.PCB_VIA)
        arc = isinstance(track,api.PCB_ARC)
        kind = 'via' if via else 'arc' if arc else 'track'
        if arc:
            poly,radius = _box_polygon(track.GetBoundingBox(),api),0
        else:
            poly = tuple((mm(q.x),mm(q.y)) for q in (track.GetStart(),track.GetEnd()))
            if via:
                poly = (poly[0],)
                radius = mm(max([track.GetDrillValue()] + [track.GetWidth(layer)
                                for layer,_ in layers if track.IsOnLayer(layer)]))/2
            else:
                radius = mm(track.GetWidth())/2
        fixed.append(Shape(f'{kind} [{track.GetNetname()}] ({uid(track)})',
                           poly,span(track),clearance(track),radius,via))
    return Screen(local,fixed,*(mm(max(0,getattr(rules,k,0))) for k in
                  ('m_CopperEdgeClearance','m_HoleClearance','m_HoleToHoleMin')))

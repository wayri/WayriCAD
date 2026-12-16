"""Read-only KiCad outline snapshot. Host copper coverage remains a study input."""
from pathlib import Path
from hashlib import sha256
import numpy as np
from .design import check


class Host:
    def __init__(self, filename, center=None):
        import pcbnew as k
        from matplotlib.path import Path as Polygon
        self.path=Path(filename)
        self.digest=sha256(self.path.read_bytes()).hexdigest()
        board=k.LoadBoard(str(self.path))
        poly=k.SHAPE_POLY_SET()
        check(board and board.GetBoardPolygonOutlines(poly,False) and poly.OutlineCount()==1,
              "Select a saved PCB with one closed exterior contour")
        self.thickness=board.GetDesignSettings().GetBoardThickness()/1e6
        check(.5<=self.thickness<=4,"Supported base thickness is 0.5 to 4 mm")
        def points(chain):
            return np.array([(chain.CPoint(i).x,chain.CPoint(i).y) for i in range(chain.PointCount())])/1e6
        xy=points(poly.COutline(0))
        self.center=np.asarray(center if center is not None else (xy.min(0)+xy.max(0))/2)
        self.size=max(64.,float(2*np.max(abs(xy-self.center))))
        check(self.size<=160,"Keep the PCB within 80 mm of the winding centre on each axis")
        self.outline=Polygon(xy-self.center)
        self.holes=[Polygon(points(poly.CHole(0,j))-self.center) for j in range(poly.HoleCount(0))]
        self.info=dict(file=self.path.name,sha256=self.digest,center_mm=self.center.tolist(),
                       extent_mm=np.ptp(xy,axis=0).tolist(),thickness_mm=self.thickness,
                       cutouts=len(self.holes),copper_layers=board.GetCopperLayerCount(),
                       scope="Saved contours and nominal thickness. Equivalent copper, no populated parts or placement clearance check.")
        self.verify()

    def verify(self):
        check(self.digest==sha256(self.path.read_bytes()).hexdigest(),"Base PCB changed. Repeat cooling study.")

    def contains(self,x,y):
        x,y=np.broadcast_arrays(x,y)
        pts=np.column_stack((x.ravel(),y.ravel()))
        mask=self.outline.contains_points(pts)
        for hole in self.holes:
            mask &= ~hole.contains_points(pts)
        return mask.reshape(x.shape)

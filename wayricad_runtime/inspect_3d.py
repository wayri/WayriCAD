"""Shared offline, immutable 3D study snapshots. No wx or NumPy on startup."""
from pathlib import Path
import json
import tempfile


def field_scene(label, xyz, values, faces=None, *, note="", flip_y=True):
    import numpy as np
    points = np.asarray(xyz, dtype=float)
    data = np.asarray(values, dtype=float)
    if not 0 < len(points) <= 500_000 or points.shape != (len(data), 3) or data.ndim != 1:
        raise ValueError("Select a nonempty field of at most 500,000 samples.")
    if not np.isfinite(points).all() or not np.isfinite(data).all():
        raise ValueError("Missing samples must be excluded before building a view.")
    indices = None
    if faces is not None:
        triangles = np.asarray(faces)
        if (triangles.ndim != 2 or triangles.shape[1] != 3 or not 0 < len(triangles) <= 400_000
                or triangles.dtype.kind not in 'iu' or triangles.min() < 0 or triangles.max() >= len(points)):
            raise ValueError("Check the surface indices or use a section for meshes over 400,000 faces.")
        # Keep only visible nodes so the colour range and picks refer to this surface.
        visible, mapping = np.unique(triangles.ravel(), return_inverse=True)
        points, data = points[visible], data[visible]
        indices = mapping.tolist()
    return dict(label=label, xyz=points.ravel().tolist(), values=data.tolist(),
                faces=indices, note=note, flip_y=flip_y)


def route_scene(rows, points):
    """Discrete copper layer display. Never join across a gap or a modeled component."""
    names = {s[k] for s in rows for k in ('layer','end_layer') if s.get(k)}
    def order(name):
        if name == 'F.Cu':
            return 0, name
        if name == 'B.Cu':
            return 1000, name
        return (int(name[2:-3]) if name.startswith('In') and name[2:-3].isdigit() else 999), name
    stack = sorted(names, key=order)
    paths = []
    for row in rows:
        start = row.get('layer')
        if start not in stack or row.get('kind') not in ('line', 'track', 'via', 'arc'):
            continue
        poly = list(points(row))
        if not poly:
            continue
        z = -stack.index(start)
        vertices = [[x, y, z] for x,y in poly]
        end = row.get('end_layer')
        if row['kind'] == 'via' and end in stack:
            vertices = [vertices[0], [*vertices[0][:2], -stack.index(end)]]
        if len(vertices) < 2 or len(set(map(tuple, vertices))) < 2:
            continue
        text = ' · '.join(str(x) for x in (row.get('net'),start,end,row.get('kind'),
                                         row.get('status'),row.get('item_uuid')) if x)
        paths.append(dict(points=vertices, label=text, layer=start))
    if not paths or sum(len(p['points']) for p in paths) > 100_000:
        raise ValueError("Choose a channel with routed copper and at most 100,000 vertices.")
    return dict(label='Channel copper', paths=paths, layers=stack, flip_y=True,
                note='Centerlines only · illustrative layer spacing · unmapped transitions and components omitted')


def document(scene):
    from .thermoelectric_report import three_module
    folder = Path(__file__).parent / 'assets' / 'thermoelectric'
    text = (folder/'inspect.html').read_text(encoding='utf-8')
    data = json.dumps(scene, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')
    return text.replace('__THREE_MODULE__', three_module()).replace('__SCENE__', data)


def inspect_3d(parent, build):
    """Use an isolated file rather than WebView2's size-limited SetPage."""
    import wx
    from .local_webview import new_webview
    try:
        with wx.BusyCursor():
            page = document(build())
        with tempfile.TemporaryDirectory(prefix='wayricad-view-') as directory:
            path = Path(directory)/'index.html'
            path.write_text(page, encoding='utf-8')
            with wx.Dialog(parent, title='3D inspection · result snapshot',
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
                width, height = wx.GetClientDisplayRect().GetSize()
                dialog.SetSize((min(int(width*.94),dialog.FromDIP(1320)),
                                min(int(height*.92),dialog.FromDIP(860))))
                layout = wx.BoxSizer(wx.VERTICAL)
                view = new_webview(dialog)
                layout.Add(view, 1, wx.EXPAND)
                dialog.SetSizer(layout)
                dialog.CentreOnParent()
                view.LoadURL(path.as_uri())
                dialog.ShowModal()
    except (ValueError, TypeError, KeyError, OSError, ImportError, RuntimeError) as exc:
        wx.MessageBox(f"{exc}\nThe native results remain available.", "3D inspection", parent=parent)

"""Small, deterministic view of the solved three-dimensional copper field.

The complete tetrahedral field remains in the JSON result. Display sampling is
only a rendering limit; it does not change numerical results or peak metrics.
"""

import numpy as np


QUANTITIES = {
    'Current density (A/mm²)': 'current_density',
    'Voltage (V)': 'voltage',
    'Loss density (W/mm³)': 'loss_density',
}


def field_quantities(bundle):
    quantities = dict(QUANTITIES)
    if bundle['result'].get('element_temperature_c') is not None:
        quantities['Copper temperature (°C)'] = 'temperature'
    return quantities


def feedback_text(bundle):
    result = bundle['result']
    feedback = result.get('joule_feedback')
    if not feedback:
        return ''
    if not feedback.get('converged'):
        diagnostic = feedback.get('diagnostic') or feedback.get('status','Stopped')
        return f'Cold reference shown. {diagnostic}'
    peak = feedback['peak_temperature_c']
    cold = feedback['cold']
    resistance = 'Worst drop / total I' if len(result.get('sinks',[])) > 1 else 'Resistance'
    return (f'Steady Joule feedback · Peak estimated copper {peak:.2f} °C · '
            f"Copper loss {cold['total_power_W'] * 1000:.4g} → {result['total_power_W'] * 1000:.4g} mW · "
            f"{resistance} {cold['drop_over_current_ohm'] * 1000:.4g} → {result['drop_over_current_ohm'] * 1000:.4g} mΩ.")


def layer_names(bundle):
    """Return copper layers with geometry, plus the interlayer barrel span."""
    layers = [row['name'] for row in bundle['geometry']['layers'] if row.get('polygons')]
    return ['All copper', *layers, 'Interlayer barrels']


def sampled_cells(bundle, layer='All copper', quantity='current_density', limit=5000):
    """Select finite connected cells for a plot without modifying solver data.

    Each planar cell belongs to a saved copper slab by its centroid Z. Cells in
    interlayer barrels appear under Via barrels. A deterministic uniform sample
    limits Matplotlib work on large tetrahedral meshes.
    """
    if quantity not in field_quantities(bundle).values():
        raise ValueError('Unknown 3D field quantity.')
    if not isinstance(limit, int) or limit < 1:
        raise ValueError('Display cell limit must be positive.')
    result = bundle['result']
    mesh = bundle['mesh']
    centers = np.asarray(result['cell_centroid_mm'], dtype=float)
    if centers.ndim != 2 or centers.shape[1] != 3:
        raise ValueError('3D result has no cell coordinates.')
    layers = [row for row in bundle['geometry']['layers'] if row.get('polygons')]
    belonging = np.full(len(centers), -1, dtype=int)
    for index, row in enumerate(layers):
        middle = float(row['z_mm'])
        half = float(row['thickness_mm']) / 2
        mask = np.abs(centers[:, 2] - middle) <= half + 1e-7
        belonging[mask] = index
    if layer == 'All copper':
        selected = np.ones(len(centers), dtype=bool)
    elif layer == 'Interlayer barrels':
        selected = belonging == -1
    else:
        names = [row['name'] for row in layers]
        if layer not in names:
            raise ValueError('Unknown copper layer.')
        selected = belonging == names.index(layer)
    if quantity == 'current_density':
        vectors = np.asarray([row if row is not None else (np.nan,np.nan,np.nan)
                              for row in result['cell_J_A_mm2']], dtype=float)
        if vectors.shape != centers.shape:
            raise ValueError('3D current-density vectors and cell coordinates disagree.')
        values = np.linalg.norm(vectors, axis=1)
    elif quantity == 'temperature':
        values = np.asarray(result['element_temperature_c'], dtype=float)
    elif quantity == 'loss_density':
        power = result['cell_power_W']
        volume = result['cell_volume_mm3']
        power = np.asarray(power,dtype=float)
        volume = np.asarray(volume,dtype=float)
        if power.shape != volume.shape:
            raise ValueError('3D cell power and volume counts disagree.')
        values = np.full(power.shape,np.nan)
        np.divide(power,volume,out=values,where=np.isfinite(power)&(volume>0))
    else:
        potentials = np.asarray([np.nan if v is None else v
                                 for v in result['potential_V']], dtype=float)
        tetrahedra = np.asarray(mesh['tetrahedra'], dtype=int)
        values = np.mean(potentials[tetrahedra], axis=1)
    if len(values) != len(centers):
        raise ValueError('3D field and mesh cell counts disagree.')
    selected &= np.isfinite(values) & np.isfinite(centers).all(axis=1)
    indices = np.flatnonzero(selected)
    count = len(indices)
    if count > limit:
        indices = indices[np.linspace(0, count - 1, limit, dtype=int)]
    return centers[indices], values[indices], count


def add_orbit_preview(canvas, axes, detailed, xyz, values):
    """Use a representative sample during a drag and restore the detailed view on release."""
    limit = 1000
    if len(values) <= limit:
        return lambda: None
    indices = np.unique(np.r_[np.linspace(0,len(values)-1,limit-2,dtype=int),
                             np.argmin(values),np.argmax(values)])
    points=xyz[indices]
    preview=axes.scatter(*points.T,c=values[indices],cmap=detailed.cmap,norm=detailed.norm,
                         s=5,alpha=.85,rasterized=True,visible=False,depthshade=False)

    def press(event):
        if (event.inaxes is axes and event.button in (1,2,3) and
                not getattr(getattr(canvas,'toolbar',None),'mode','')):
            detailed.set_visible(False)
            preview.set_visible(True)

    def release(_event):
        if preview.get_visible():
            preview.set_visible(False)
            detailed.set_visible(True)
            canvas.draw_idle()

    connections=[canvas.mpl_connect('button_press_event',press),
                 canvas.mpl_connect('button_release_event',release)]

    def disconnect():
        for cid in connections:
            canvas.mpl_disconnect(cid)

    return disconnect


def write_volume_report(path,bundle,*,pocket_kivi=False):
    """Export offline orbit/pan/zoom views and exact sampled cell probes."""
    import json
    from pathlib import Path
    pdf=Path(path).suffix.lower()=='.pdf'
    from wayricad_runtime.interactive_plots import interactive_plot
    from wayricad_runtime.report_ui import publish_report,report_paths
    pocket=None
    if pocket_kivi:
        from .report import _pocket_evidence
        pocket=_pocket_evidence(bundle)
    path,_=report_paths(path)
    from .series_power_tree import build_power_result_tree, tree_html
    tree=build_power_result_tree(bundle)
    if pocket is None and not pdf:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.with_suffix('.json').write_text(json.dumps(bundle,allow_nan=False),encoding='utf-8')
    from html import escape
    html='<html lang="en"><meta charset="utf-8"><title>Quick PI 3D copper</title><style>body{font:15px system-ui;max-width:1100px;margin:30px auto}figure{margin:18px 0}dt{font-weight:600}dd{margin:0 0 10px}</style><h1>Quick PI 3D copper</h1><p>The paired JSON includes the complete tetrahedral fields.</p>'
    feedback=bundle['result'].get('joule_feedback')
    if feedback:
        html+='<h2>Joule heating</h2><p>'+escape(feedback_text(bundle))+'</p>'
        html+='<p>3D copper electrical FEM with steady board-layer heat spreading.</p>'
        inputs=bundle.get('request',{}).get('joule_feedback',{}).get('thermal_settings',{})
        html+='<dl>'
        for key,label,unit in (('ambient_c','Ambient','°C'),('dielectric_k_w_mk','Laminate','W/(m·K)'),
                               ('board_h_w_m2k','Effective convection','W/(m²·K)'),
                               ('board_emissivity','Emissivity','')):
            if key in inputs:
                html+=f'<dt>{label}</dt><dd>{inputs[key]:.4g} {unit}</dd>'
        html+='</dl>'
        for assumption in feedback.get('assumptions',[]):
            html+='<p>'+escape(assumption)+'</p>'
    else:
        html+='<p>Fixed-temperature DC copper conduction.</p>'
    from .sankey import sankey_section
    html+=sankey_section(bundle)
    html+=tree_html(tree,raster=pdf)
    for label,quantity in field_quantities(bundle).items():
        xyz,values,count=sampled_cells(bundle,quantity=quantity)
        rows=[[float(p[0]),float(p[1]),float(v),'Sampled cell',float(p[2])] for p,v in zip(xyz,values)]
        html+=interactive_plot(label,rows,label,three_d=True)
        if pdf and len(values):
            import base64
            from io import BytesIO
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            figure=Figure(figsize=(7,5));FigureCanvasAgg(figure)
            axis=figure.add_subplot(projection='3d')
            image=axis.scatter(xyz[:,0],xyz[:,1],xyz[:,2],c=values,cmap='inferno',s=8)
            axis.set_xlabel('X (mm)');axis.set_ylabel('Y (mm)');axis.set_zlabel('Z (mm)')
            axis.set_title(label+' · saved display samples')
            figure.colorbar(image,ax=axis,shrink=.65)
            output=BytesIO();figure.savefig(output,format='png',dpi=140,bbox_inches='tight')
            html+='<figure><img alt="'+escape(label)+' saved 3D samples" src="data:image/png;base64,'+base64.b64encode(output.getvalue()).decode('ascii')+'"><figcaption>Static projection of '+str(len(values))+' saved display samples; complete numerical cells remain in JSON.</figcaption></figure>'
    if pocket is not None or pdf:
        return publish_report(path,html+'</html>',bundle,pocket_kivi=pocket,pdf=pdf)
    from wayricad_runtime.report_context import organize_report
    path.write_text(organize_report(html+'</html>',bundle),encoding='utf-8')
    return {'html':str(path),'json':str(path.with_suffix('.json'))}


def inspect_volume(bundle, layer, field, note):
    """Use solved nodal potentials for a true exterior, with a bounded cell fallback."""
    from wayricad_runtime.inspect_3d import field_scene
    from wayricad_runtime.mesh_surface import exterior_faces
    quantity = field_quantities(bundle)[field]
    mesh, result = bundle['mesh'], bundle['result']
    if (quantity == 'voltage' and layer == 'All copper' and 'points_mm' in mesh
            and 0 < len(mesh['tetrahedra']) <= 100000 and len(mesh['points_mm']) <= 500000):
        points = np.asarray(mesh['points_mm'], dtype=float)
        tets = np.asarray(mesh['tetrahedra'])
        volts = np.asarray(result['potential_V'], dtype=float)
        if (tets.ndim != 2 or tets.shape[1] != 4 or tets.dtype.kind not in 'iu' or
                tets.min() < 0 or tets.max() >= len(points) or volts.shape != (len(points),)):
            raise ValueError("Check the saved tetrahedron indices and nodal voltage count.")
        live = np.isfinite(volts[tets]).all(axis=1)
        if live.any():
            faces = exterior_faces(points, tets[live])
            used, indices = np.unique(faces.ravel(), return_inverse=True)
            return field_scene(field, points[used], volts[used], indices.reshape((-1,3)),
                               note=f"{bundle['geometry'].get('net', '')} · {len(faces):,} exterior triangles · "
                                    f"{len(tets)-live.sum()} floating or missing cells omitted · {note}")
    xyz, values, total = sampled_cells(bundle, layer, quantity, limit=100000)
    return field_scene(field, xyz, values, note=f"{layer} · {len(values):,} of {total:,} connected cell centroids · {note}")

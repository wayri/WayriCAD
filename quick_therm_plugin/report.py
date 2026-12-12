"""Self-contained QuickTherm HTML/JSON evidence."""
from __future__ import annotations
import base64
from html import escape
from .junction_margins import SampledMargins, headroom
import json
from pathlib import Path
from wayricad_runtime.report_ui import enhance_report, provenance, publish_report, report_paths


def _number(value,unit='',scale=1.):
    return 'Unknown' if value is None else f'{float(value)*scale:.6g} {unit}'.strip()


def printable_modes(view,network,options=None):
    """Bound automatic print work; every layer and 3D remain interactive.

    Large saved boards otherwise triangulate thousands of drilled voids into
    every printable 3D field plane. Extended snapshots are an explicit export
    choice, independent of numerical mesh resolution and retained JSON data.
    """
    options={} if options is None else options
    if not isinstance(options,dict) or set(options)-{'extended_snapshots'}:
        raise ValueError('Unknown thermal report options.')
    extended=options.get('extended_snapshots')
    if extended is not None and not isinstance(extended,bool):
        raise ValueError('extended_snapshots must be true or false.')
    large=len(view.get('components',[]))>250 or len(view.get('drills',[]))>500
    modes=['Top board model','Bottom board model'] if network else ['Top-side map','Bottom-side map']
    modes.append('Component temperature comparison')
    if extended is True or (extended is None and not large):
        modes.extend(['3D overview','Top-side contour','Bottom-side contour'])
        if network and network.get('layers'):
            modes.extend('Layer model: '+row['name'] for row in network['layers'])
    return modes


def write_diagnostic_report(path,bundle,*,pocket_kivi=False):
    """Export mapped QuickTherm findings without remote assets."""
    pdf=Path(path).suffix.lower()=='.pdf'
    pocket=None
    if pocket_kivi:
        from wayricad_runtime.pocket_report import evidence_context
        geometry=bundle.get('geometry') or {};z=geometry.get('z_convention')
        view=bundle.get('board_thermal_view') or {}
        pocket=evidence_context(bundle,tool='QuickTherm',module_file=__file__,package=__package__,
            units={'ambient_c':'°C','junction_c':'°C','power_w':'W'},
            coordinate_frame='KiCad PCB XY in mm' if view.get('outline') or view.get('bbox_mm') else None,
            z_basis='front-depth' if isinstance(z,str) and 'positive Z down from the top copper surface' in z else None)
    thermal=bundle.get('quick_therm')
    if not thermal:raise ValueError('No QuickTherm result is available.')
    path,json_path=report_paths(path)
    heading='QuickTherm'
    html=('<!doctype html><html lang="en"><meta charset="utf-8"><title>WayriCAD '+heading+'</title>'
          '<style>body{font:15px system-ui,sans-serif;max-width:1500px;margin:32px auto;padding:0 20px;color:#173039}'
          'table{border-collapse:collapse;width:100%}th,td{padding:8px;border-bottom:1px solid #ddd;text-align:left}</style>'
          '<h1>WayriCAD '+heading+'</h1><p>Read-only saved-board analysis. '
          '<a href="'+escape(json_path.name)+'">Complete JSON evidence</a>.</p>')
    sampled = SampledMargins(bundle.get('temperature_limits'))
    if thermal:
        html+='<p>'+escape(thermal['model'])+' · '+escape(thermal['environment'])+' · ambient '+_number(thermal['ambient_c'],'°C')+'</p>'
        if thermal.get('input_source'):
            html+='<p><strong>Input source:</strong> '+escape(thermal['input_source'])+'</p>'
            if 'manual_values' in thermal:
                html+='<details><summary>Explicit component inputs</summary><pre>'+escape(json.dumps(thermal['manual_values'],indent=2,sort_keys=True))+'</pre></details>'
            if thermal.get('component_input_sources'):
                html+='<details><summary>Scanned values and override provenance</summary><pre>'+escape(json.dumps(thermal['component_input_sources'],indent=2,sort_keys=True))+'</pre></details>'
        else:
            html+='<p><strong>Input source:</strong> saved footprint fields '+escape(json.dumps(thermal.get('field_map',{}),sort_keys=True))+'</p>'
        html+='<p>Coverage: '+str(thermal['coverage']['solved'])+'/'+str(thermal['coverage']['scoped'])+' scoped components solved.</p>'
        from .sankey import thermal_sankey_html
        html += thermal_sankey_html(bundle)
        view=bundle.get('board_thermal_view',{});analytics=view.get('analytics',{})
        network=bundle.get('thermal_network')
        calculix=bool(network and network.get('model')=='CalculiX 3D steady conduction')
        if view:
            from .thermal_interactive import interactive_board_html
            html += interactive_board_html(view, network, bundle.get("temperature_limits"))
            from wayricad_runtime.interactive_plots import interactive_plot
            components = (network or {}).get('components') or thermal.get('components', [])
            rows = [[index, row.get('junction_c', row.get('junction_temperature_c')),
                     row.get('junction_c', row.get('junction_temperature_c')), row['reference']]
                    for index, row in enumerate(components)
                    if row.get('junction_c', row.get('junction_temperature_c')) is not None]
            if rows:
                html += interactive_plot('Component junction estimates', rows, unit='°C',
                                         x_unit='component index', y_unit='°C')
            if network and network.get('transient'):
                from .thermal_review import transient_frame_network
                time_rows = []
                for index, frame in enumerate(network['transient']['frames']):
                    selected = transient_frame_network(network, index)
                    sampled.observe(frame['time_s'], selected['components'])
                    for row in selected['components']:
                        value = row.get('component_temperature_c',row.get('junction_c'))
                        time_rows.append([frame['time_s'], value, value, row['reference']+' '+row.get('temperature_kind','junction')])
                html += sampled.html()
                time_rows.sort(key=lambda row: (row[3], row[0]))
                html += interactive_plot('Component temperatures over time', time_rows, unit='°C',
                                         x_unit='s', y_unit='°C', connect=True)
                html += '<p>RC curves use computed stored-node temperatures. Other package estimates use massless resistance offsets. A body node does not establish junction limits. Board surface probes are available above.</p>'
            models=view.get('component_models',{})
            if models:
                html+='<h2>STEP model coverage</h2><p>'+str(len(models.get('components',{})))+' real component meshes loaded. '+escape(models.get('diagnostic',''))+'</p>'
                for gap in models.get('coverage',{}).get('missing',[]):
                    html+='<p>'+escape(gap['reference']+': '+gap['reason'])+'</p>'
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            from .thermal_plot import draw_thermal_view, draw_temperature_comparison
            modes=printable_modes(view,network,bundle.get('request',{}).get('report_options'))
            if len(modes)==3:
                html+='<p>Compact printable export: top, bottom and component temperatures. All computed layers, probes and the interactive 3D overview remain available above and in the complete JSON. Extended printable snapshots can be requested explicitly; this does not change the thermal solve.</p>'
            for mode in modes:
                figure=Figure(figsize=(10,5),dpi=115);FigureCanvasAgg(figure)
                if mode == 'Component temperature comparison':
                    draw_temperature_comparison(figure, bundle)
                else:
                    draw_thermal_view(figure,view,mode,network=network)
                from wayricad_runtime.report_images import figure_png
                image=figure_png(figure,dpi=115)
                html+='<h2>'+escape(mode)+' — printable snapshot</h2><img style="max-width:100%" alt="'+escape(mode)+'" src="data:image/png;base64,'+base64.b64encode(image).decode('ascii')+'">'
            html+='<p>Contour: '+escape(view.get('field',{}).get('meaning','Interpolation of component junction estimates; not a physical board-surface solve.'))+'</p>'
            stats=analytics.get('temperature_c',{})
            summary=' · '.join(escape(label)+' '+_number(stats.get(key),'°C') for label,key in
                               (('Minimum','min'),('Maximum','max'),('Mean','mean'),('Median','median')))
            html+='<h2>Temperature analytics</h2><p>'+summary+' · Hottest '+escape(str(analytics.get('hottest_reference') or '—'))+'</p>'
        if network:
            balance=network['heat_balance']
            sizing=network.get('mesh',{}).get('automatic_sizing')
            mesh=network.get('mesh',{})
            if not sizing and mesh.get('minimum_cell_size_mm') is not None:
                html+='<h2>Manual mesh</h2><p>Cells per layer: '+str(mesh['nx'])+' × '+str(mesh['ny'])+'; cell size '+_number(mesh['minimum_cell_size_mm'],'mm')+' to '+_number(mesh['maximum_cell_size_mm'],'mm')+'. Manual resolution is not a convergence result.</p>'
            if sizing:
                html+='<h2>Automatic mesh recommendation</h2><p>Heuristic geometry sizing, not a convergence result. Effective cells per layer: '+str(sizing['nx'])+' × '+str(sizing['ny'])+'; cell size '+_number(sizing['minimum_cell_size_mm'],'mm')+' to '+_number(sizing['maximum_cell_size_mm'],'mm')+'. Unmet retained feature targets: '+str(sizing.get('unresolved_feature_count',0))+'.</p>'
                html+='<ul>'+''.join('<li>'+escape(note)+'</li>' for note in sizing['warnings'])+'</ul><details><summary>Sizing evidence</summary><pre>'+escape(json.dumps(sizing,indent=2))+'</pre></details>'
            if bundle.get('request',{}).get('copper_loss_binding'):
                imported=bundle['request']['copper_loss_binding']
                html+='<h2>Copper I²R heat</h2><p>'+_number(imported['input_w'],'W')+' · '+escape(imported['meaning'])+'</p>'
            materials = network.get('settings', {})
            if 'dielectric_through_k_w_mk' in materials:
                html += ('<h2>Directional laminate conductivity</h2><p>In-plane '
                         + _number(materials['dielectric_k_w_mk'], 'W/m K') + ' · through-plane '
                         + _number(materials['dielectric_through_k_w_mk'], 'W/m K') + '.</p>')
            if network.get('via_construction'):
                html += ('<h2>Declared via construction</h2><p>Axial conductance over the saved span. '
                         'The reported value excludes pad and land spreading resistance.</p>'
                         '<table><tr><th>Saved via ID</th><th>Layer IDs</th><th>Plating mm</th>'
                         '<th>Fill W/m K</th><th>Copper mm²</th><th>Fill mm²</th><th>Axial W/K</th></tr>')
                for via in network['via_construction']:
                    values = (via['id'], ', '.join(map(str, via['span_layers'])),
                              _number(via['plating_mm']), _number(via['fill_k_w_mk']),
                              _number(via['copper_area_mm2']), _number(via['fill_area_mm2']),
                              _number(via['axial_conductance_w_k']))
                    html += '<tr>' + ''.join('<td>'+escape(str(value))+'</td>' for value in values) + '</tr>'
                html += ('</table><details><summary>Axial heat flow by via interval</summary>'
                         '<p>Positive values flow from the upper layer toward the lower layer.</p>'
                         '<table><tr><th>Saved via ID</th><th>Upper layer ID</th>'
                         '<th>Lower layer ID</th><th>Heat flow W</th><th>Stencil fallback</th></tr>')
                for via in network['via_construction']:
                    for section in via['segments']:
                        values = (via['id'], section['top_layer_id'], section['bottom_layer_id'],
                                  _number(section['top_to_bottom_heat_w']),
                                  'Used' if section['unresolved_stencil'] else '—')
                        html += '<tr>' + ''.join('<td>'+escape(str(value))+'</td>' for value in values) + '</tr>'
                html += '</table></details>'
            if network.get('settings',{}).get('component_storage'):
                html+='<h2>Reviewed component thermal RC</h2><pre>'+escape(json.dumps(network['settings']['component_storage'],indent=2,sort_keys=True))+'</pre>'
            if network.get('package_conduction'):
                html+='<h2>Physical package contacts</h2><p>Positive heat flows from the package toward the board. Each lead, solder ball or adhesive path conducts through its declared thickness. The model accounts separately for imported joint I²R heat. Contacts have no thermal storage.</p>'
                html+='<table><tr><th>Path</th><th>Part / contact</th><th>Layer ID</th><th>R K/W</th><th>Package face or node °C</th><th>Board contact °C</th><th>Heat from package W</th><th>Heat to board W</th><th>Joint I²R W</th></tr>'
                for contact in network['package_conduction']:
                    definition=contact['definition']
                    html+='<tr>'+''.join('<td>'+value+'</td>' for value in (
                        escape(definition['id']),escape(definition['reference']+'.'+definition.get('pad_number', 'adhesive')),
                        str(definition['layer_id']),_number(contact['thermal_resistance_k_per_w']),
                        _number(contact['package_c']),_number(contact['board_face_c']),
                        _number(contact['heat_flow_from_package_w']),_number(contact['heat_flow_to_board_w']),
                        _number(contact['electrical_joule_heat_w'])))+'</tr>'
                definitions=[contact['definition'] for contact in network['package_conduction']]
                html+='</table><details><summary>Reviewed geometry and materials</summary><pre>'+escape(json.dumps(definitions,indent=2))+'</pre></details>'
            html+='<h2>Optional board heat model</h2><p>'+escape(network['model'])+' · '+escape(network['status'])+'</p>'
            if network.get('layers'):
                html+=('<p>Imported CalculiX nodal temperatures from an extruded 3D copper/dielectric mesh. The entire lower face is fixed; other faces are adiabatic. This is not CFD or a measurement.</p>'
                        if calculix else
                        '<p>Saved copper geometry and stackup; user-supplied material and fixture data. This is a layer-resolved steady-state approximation, not validated CFD or a measurement.</p>')
                html+='<table><tr><th>Copper layer</th><th>Depth mm</th><th>Minimum °C</th><th>Maximum °C</th></tr>'
                for layer in network['layers']:
                    html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in (layer['name'],
                        _number(layer['z_mm']),_number(layer['sampled_min_c']),_number(layer['sampled_max_c'])))+'</tr>'
                html+='</table>'
                if calculix:
                    html+=('<p>Input '+_number(balance.get('source_w'),'W')+
                            ' · lower-face outflow '+_number(balance.get('bottom_outflow_w'),'W')+
                            ' · residual '+_number(balance.get('residual_w'),'W')+'</p>')
                else:
                    html+=('<p>Input '+_number(balance.get('input_w'),'W')+' · convection '+_number(balance.get('convection_w'),'W')+
                        ' · radiation '+_number(balance.get('radiation_w'),'W')+' · fixture flux '+_number(balance.get('mount_flux_w'),'W')+
                        ' · residual '+_number(balance.get('residual_w'),'W')+'</p>')
                if network.get('fixed_temperature_boundaries'):
                    html+='<h3>Fixed-temperature edges and zones</h3><p>Total heat flow to edge and zone fixtures '+_number(balance.get('prescribed_boundary_flux_w'),'W')+'.</p>'
                    html+='<table><tr><th>Target</th><th>Setpoint °C</th><th>Cells</th><th>Shared cells</th><th>Heat flow W</th></tr>'
                    for row in network['fixed_temperature_boundaries']:
                        html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in
                            (row['label'],_number(row['temperature_c']),row['cell_count'],
                             row['shared_cell_count'],_number(row['heat_flux_w'])))+'</tr>'
                    html+='</table><p>Shared reactions are counted once in the total.</p>'
                if network.get('mounts'):
                    html+='<h3>Fixed-temperature contacts</h3><table><tr><th>Pad ID</th><th>Setpoint °C</th><th>Heat flow to fixture W</th></tr>'
                    for mount in network['mounts']:
                        html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in (
                            mount['id'],_number(mount['temperature_c']),_number(mount['heat_flux_w'])))+'</tr>'
                    html+='</table><p>Positive fixture heat flow leaves the board; negative flow enters it.</p>'
                    for mount in network['mounts']:
                        if mount.get('shared_contact_ids') and mount['id']==mount['shared_contact_ids'][0]:
                            html+='<p>Shared mesh-cell contacts '+escape(', '.join(mount['shared_contact_ids']))+': '+_number(mount['shared_cell_heat_flux_w'],'W')+' total. Individual contact heat flows are unresolved; this total is counted once.</p>'
            else:
                field=network['board_field']
                html+='<p>The top and bottom board views show one shared thin-sheet midplane field, not separate surface solves.</p>'
                html+=('<p>Board cell range '+_number(field.get('sampled_min_c'),'°C')+' to '+_number(field.get('sampled_max_c'),'°C')+
                    ' · mesh '+str(field.get('grid_cells_long_axis','—'))+' long-axis / '+str(field.get('active_cells','—'))+' active cells'+
                    ' · input '+_number(balance.get('input_w'),'W')+' · board convection '+_number(balance.get('board_convection_w'),'W')+
                    ' · board radiation '+_number(balance.get('board_radiation_w'),'W')+' · sink convection '+_number(balance.get('sink_convection_w'),'W')+
                    ' · sink radiation '+_number(balance.get('sink_radiation_w'),'W')+' · residual '+_number(balance.get('residual_w'),'W')+'</p>')
            step_parts=[row for row in network.get('components',[]) if row.get('step_package')]
            if step_parts:
                html+='<h3>STEP package conduction</h3><table><tr><th>Part</th><th>STEP</th><th>Tetrahedra</th><th>Contact face °C</th><th>Peak body °C</th><th>Unit outflow W</th></tr>'
                for part in step_parts:
                    model=part['step_package']
                    html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in
                        (part['reference'],model['step_filename'],model['mesh_tetrahedra'],
                         _number(model['face_temperature_c']),_number(model['peak_body_temperature_c']),
                         _number(model['unit_heat_outflow_w'])))+'</tr>'
                html+='</table>'
            html+='<h3>Model inputs and assumptions</h3><pre>' +escape(json.dumps(network['settings'],indent=2))+'</pre><ul>'+''.join(
                '<li>'+escape(item)+'</li>' for item in network.get('assumptions',[]))+'</ul>'
        html+='<h2>Component results</h2><table><tr><th>Reference</th><th>Side</th><th>Heat path</th><th>Power W</th><th>Rθ K/W</th><th>Junction °C</th><th>Rise K</th><th>X mm</th><th>Y mm</th><th>Status</th></tr>'
        solved={row['reference']:row for row in thermal['components']}
        parts=[(item,solved.get(item['reference'])) for item in view.get('components',[]) if item.get('in_scope')] if view else [(None,row) for row in thermal['components']]
        for item,row in parts:
            if row is None:
                xy=item.get('position_mm') or [None,None]
                values=(item['reference'],item.get('side','—'),'—','—','—','—','—',_number(xy[0]),_number(xy[1]),'; '.join(item.get('issues',[])) or 'Excluded')
                html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in values)+'</tr>'
                continue
            sink=row.get('heatsink')
            heat_path=(sink['shape'].replace('_',' ') +
                       (' · '+ ' × '.join(_number(sink[key], 'mm') for key in ('width_mm','depth_mm','height_mm'))
                        if sink.get('width_mm') is not None else ' · no envelope')) if sink else (
                        'CalculiX board field' if calculix else
                        'Air RθJA' if thermal['environment']=='air' else 'Shared board')
            xy=item.get('position_mm') or [None,None] if item else [None,None]
            html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in (
                row['reference'],item.get('side','—') if item else '—',heat_path,_number(row['power_w']),
                _number(row['resistance_k_per_w']),_number(row['junction_c']),_number(row.get('rise_above_ambient_k')),
                _number(xy[0]),_number(xy[1]),
                'Solved' if row.get('junction_c') is not None else 'Board solved; Tj unknown'))+'</tr>'
        html+='</table>'
        limits=bundle.get('temperature_limits',{})
        if limits:
            html+=('<h2>Mapped junction-temperature limits</h2><p>Overall '+escape(limits['status'])+
                   ' · PASS '+str(limits['counts']['PASS'])+' · FAIL '+str(limits['counts']['FAIL'])+
                   ' · UNKNOWN '+str(limits['counts']['UNKNOWN'])+'</p>')
            html+='<p>Field mapping: '+escape(json.dumps(limits.get('field_map',{}),sort_keys=True))+'</p>'
            html+='<table><tr><th>Reference</th><th>Estimated Tj °C</th><th>Minimum °C</th><th>Maximum °C</th><th>Nearest bound</th><th>Headroom K</th><th>Result</th><th>Reason</th></tr>'
            ranked = [(headroom(row, row.get('junction_c')), row) for row in limits['rows']]
            for margin, row in sorted(ranked, key=lambda item: item[0][0] if item[0] else float('inf')):
                values=(row['reference'],_number(row.get('junction_c')),_number(row.get('minimum_c')),
                        _number(row.get('maximum_c')),margin[1] if margin else '—',
                        _number(margin[0] if margin else None),row['status'],'; '.join(row['issues']))
                html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in values)+'</tr>'
            html+='</table>'
        probes=bundle.get('probes',[])
        if probes:
            html+='<h2>Virtual temperature probes</h2><p>Nearest valid field cell; no extrapolation. Component interpolation is not a board-surface result.</p>'
            html+='<table><tr><th>Probe</th><th>Side</th><th>X mm</th><th>Y mm</th><th>Temperature °C</th><th>Source</th><th>Status / reason</th></tr>'
            for probe in probes:
                values=(probe['label'],probe['side'],_number(probe['x_mm']),_number(probe['y_mm']),
                        _number(probe.get('temperature_c')),probe.get('field_layer') or probe.get('source') or '—',
                        probe['status']+(' · '+probe['reason'] if probe.get('reason') else ''))
                html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in values)+'</tr>'
            html+='</table>'
        if network:
            html+='<h3>Board-network component sites</h3><table><tr><th>Reference</th><th>Side</th><th>Source path</th><th>Mean source cell °C</th><th>Hottest source cell °C</th><th>Virtual sink °C</th><th>Mean-contact junction estimate °C</th><th>Hot-cell junction proxy °C</th><th>Area-equivalent source cells</th></tr>'
            for row in network.get('components',[]):
                html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in (
                    row['reference'],row.get('side','—'),row.get('source_heat_path',row.get('heat_path',row.get('source_distribution','board'))),
                    _number(row.get('board_site_c'),'°C'),_number(row.get('source_peak_c'),'°C'),
                    _number(row.get('sink_c'),'°C'),_number(row.get('junction_c'),'°C'),
                    _number(row.get('junction_peak_proxy_c'),'°C'),
                    _number(row.get('effective_source_cells'))))+'</tr>'
            html+='</table><p>The model junction estimate uses board-site temperature plus an explicitly supplied RθJB; it is not a resolved die maximum. Legacy RθJA is not substituted.</p>'
            if network.get('layers'):
                html+='<h3>Layer temperature peaks</h3><table><tr><th>Layer</th><th>Sampled minimum °C</th><th>Sampled maximum °C</th></tr>'
                for layer in network['layers']:
                    html+='<tr>'+''.join('<td>'+escape(str(value))+'</td>' for value in (
                        layer['name'],_number(layer['sampled_min_c']),
                        _number(layer['sampled_max_c'])))+'</tr>'
                html+=('</table><p>These are interpolated CalculiX board-surface temperatures; smaller copper features may be missed by triangle-centroid material classification.</p>'
                        if calculix else
                        '</table><p>These are finite-volume cell temperatures. A peak cell may span a drilled void or subcell copper feature; inspect source geometry and mesh acceptance before interpreting it physically.</p>')
            acceptance=network.get('mesh_acceptance')
            if acceptance:
                html+='<h3>Mesh acceptance: '+escape(acceptance['status'])+'</h3><p>Largest component change '+escape(_number(acceptance['maximum_change_c'],'°C'))+', layer-peak change '+escape(_number(acceptance['maximum_layer_peak_change_c'],'°C'))+', source-peak change '+escape(_number(acceptance['maximum_source_peak_change_c'],'°C'))+', spatial-field change '+escape(_number(acceptance['maximum_field_change_c'],'°C'))+'. Phase check: '+escape(acceptance['phase_sensitivity']['status'])+'.</p>'
                if acceptance['underresolved_sources']:
                    html+='<p>Underresolved sources: '+escape(', '.join(acceptance['underresolved_sources']))+'</p>'
        if thermal['coverage']['excluded']:
            html+='<h2>Incomplete field mapping</h2><ul>'+''.join('<li>'+escape(row['reference']+': '+', '.join(row['issues']))+'</li>'
                for row in thermal['coverage']['excluded'])+'</ul>'
        html+='<h2>Assumptions</h2><ul>'+''.join('<li>'+escape(note)+'</li>' for note in thermal['assumptions'])+'</ul>'
    coverage=thermal.get('coverage',{})
    complete=coverage.get('solved',0)==coverage.get('scoped',0) and coverage.get('scoped',0)>0
    limits=bundle.get('temperature_limits') or {};network=bundle.get('thermal_network') or {}
    status='FAIL' if limits.get('status')=='FAIL' or sampled.first_violation else 'INCOMPLETE' if not complete else 'COMPUTED · REVIEW REQUIRED'
    atmospheric_pressure=(network.get('settings') or {}).get('ambient_pressure_pa')
    summary=[('Model',thermal.get('model','Unknown')),('Environment',thermal.get('environment','Unknown')),('Ambient',_number(thermal.get('ambient_c'),'°C')),('Components solved',str(coverage.get('solved',0))+' / '+str(coverage.get('scoped',0))),('Temperature limits',limits.get('status','Not supplied')),('Mesh acceptance',(network.get('mesh_acceptance') or {}).get('status','Not verified')),('Board field',network.get('status','Not solved; component estimates only'))]
    if sampled.count:
        summary.insert(4, ('Stored transient junction limits', sampled.status))
    if atmospheric_pressure is not None:
        summary.insert(3,('Absolute pressure',_number(atmospheric_pressure,'Pa')))
    document=enhance_report(html+'</html>',status=status,summary=summary,notice='Component junction estimates, board-surface fields and interpolated presentation maps are distinct results. Missing power/material/package inputs and unverified mesh acceptance do not become a pass.',provenance=provenance(bundle))
    if pocket is not None:return publish_report(path,document,bundle,pocket_kivi=pocket,pdf=pdf)
    return publish_report(path,document,bundle,pdf=pdf)

write_report = write_diagnostic_report

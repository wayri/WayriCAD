"""Saved-board display of supported thermal fields and component estimates."""
from __future__ import annotations

import numpy as np
from matplotlib import colormaps
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.patches import Polygon


from wayricad_runtime.thermal_field import _field_values, field_available, _draw_field


def default_thermal_mode(view, network=None, side='top'):
    """Prefer solved board fields; the fallback is explicitly partial junction interpolation."""
    network=network or {};bottom=side=='bottom';prefix='Bottom' if bottom else 'Top'
    layers=network.get('layers',[])
    preferred=[row for row in layers if row.get('name','').startswith('B.' if bottom else 'F.')]
    for field in [*preferred,*[row for row in layers if row not in preferred]]:
        if field_available(field):return 'Layer model: '+field['name']
    if field_available(network.get('board_field',{})):return prefix+' board model'
    field=view.get('fields_by_side',{}).get(side,view.get('field',{}))
    if field_available(field):return prefix+'-side contour'
    return prefix+'-side map'



def thermal_scale(view, mode, network=None, metric='temperature', ambient_c=20,
                  scale='shared', bounds=None):
    """Return limits for one physical quantity; never mix board and junction fields.

    Shared uses every copper layer for board views, or all solved junctions for
    component views. Visible uses only the current side/layer. Manual limits are
    in displayed units (°C or K above ambient).
    """
    if metric not in ('temperature', 'rise') or scale not in ('shared', 'visible', 'manual'):
        raise ValueError('Unknown temperature metric or scale policy.')
    if scale == 'manual':
        if bounds is None or len(bounds) != 2:
            raise ValueError('Enter lower and upper scale limits.')
        low, high = map(float, bounds)
        if not np.isfinite([low, high]).all() or low >= high:
            raise ValueError('Scale limits must be finite and lower < upper.')
        return low, high
    network = network or {}
    layer_name = mode.partition('Layer model: ')[2]
    bottom = 'Bottom' in mode or layer_name.startswith('B.')
    is_board = 'board model' in mode.lower() or bool(layer_name) or (mode == '3D overview' and bool(network))
    values = []
    if is_board:
        fields = network.get('layers') or [network.get('board_field', {})]
        if scale == 'visible' and fields:
            fields = [next((row for row in fields if row.get('name') == layer_name), fields[-1 if bottom else 0])]
        values = [value for field in fields for row in field.get('values_c', []) for value in row if value is not None]
    else:
        values = [row['junction_c'] for row in view.get('components', [])
                  if row.get('solved') and row.get('junction_c') is not None and
                  (scale == 'shared' or mode in ('3D overview', 'Temperature chart') or
                   row.get('side') == ('bottom' if bottom else 'top'))]
    values = [float(value) - (ambient_c if metric == 'rise' else 0) for value in values if np.isfinite(value)]
    low, high = (min(values), max(values)) if values else (0., 1.)
    if low == high:
        low -= .5
        high += .5
    return low, high


def _draw_3d(figure,view,selected_id,network,azim,elev,norm,offset,units,
             pcb_scene,show_board,show_results,visible_layers,highlight_ids,highlight_nets):
    """Illustrative saved-board extrusion, not imported 3D component models."""
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    ax=figure.add_subplot(111,projection='3d')
    thickness=view.get('board_thickness_mm') or 1.6
    for shape in view.get('outline',[]) if show_board else []:
        outer=shape.get('outer_mm',[])
        if len(outer)<3:continue
        for z in (0,thickness):
            ax.plot([p[0] for p in outer]+[outer[0][0]],
                    [p[1] for p in outer]+[outer[0][1]],zs=z,color='#315e68',linewidth=1.8)
        for p in outer:ax.plot([p[0],p[0]],[p[1],p[1]],[0,thickness],color='#62939c',linewidth=.7)
        ax.add_collection3d(Poly3DCollection([[(p[0],p[1],thickness) for p in outer]],
                                            facecolor='#b7d5c7',alpha=.20,edgecolor='none'))
    field=(network or {}).get('board_field',{})
    if (network or {}).get('layers'):
        field=network['layers'][0]
    if show_board and pcb_scene:
        # Reuse the original display renderer on a temporary 2D axes, then
        # project its actual polygon/line/circle artists onto the board face.
        from matplotlib.figure import Figure
        from mpl_toolkits.mplot3d import art3d
        from wayricad_runtime.board_render import draw_matplotlib
        flat=Figure().add_subplot(111)
        artists=draw_matplotlib(flat,pcb_scene,visible_layers=visible_layers,
                                highlight_ids=highlight_ids,highlight_nets=highlight_nets,alpha=.65)
        for artist in artists:
            artist.remove()
            artist.set_transform(ax.transData)
            from matplotlib.collections import PatchCollection
            from matplotlib.lines import Line2D
            from matplotlib.text import Text
            if isinstance(artist,PatchCollection):
                ax.add_collection3d(artist,zs=thickness+.03,zdir='z')
            elif isinstance(artist,Line2D):
                ax.add_line(artist);art3d.line_2d_to_3d(artist,z=thickness+.03)
            elif isinstance(artist,Polygon) or hasattr(artist,'get_path'):
                ax.add_patch(artist);art3d.pathpatch_2d_to_3d(artist,z=thickness+.03)
            elif isinstance(artist,Text):
                x,y=artist.get_position()
                ax.text(x,y,thickness+.04,artist.get_text(),color=artist.get_color(),fontsize=6)
    if show_results and field.get('values_c'):
        xs=field.get('x_centers_mm',[]);ys=field.get('y_centers_mm',[])
        points=[(x,y,value) for j,y in enumerate(ys) for i,x in enumerate(xs)
                if (value:=field['values_c'][j][i]) is not None]
        if points:
            dx=abs(xs[1]-xs[0]) if len(xs)>1 else 1
            dy=abs(ys[1]-ys[0]) if len(ys)>1 else 1
            quads=[[(x-dx/2,y-dy/2,thickness+.02),(x+dx/2,y-dy/2,thickness+.02),
                    (x+dx/2,y+dy/2,thickness+.02),(x-dx/2,y+dy/2,thickness+.02)]
                   for x,y,_ in points]
            colors=[colormaps['inferno'](norm(value-offset))
                    for _,_,value in points]
            ax.add_collection3d(Poly3DCollection(quads,facecolors=colors,edgecolor='none',alpha=.55))
    for item in view.get('components',[]):
        if not item.get('in_scope') or not item.get('position_mm'):continue
        x,y=item['position_mm'];top=item.get('top_side',True)
        z=thickness+.8 if top else -.8
        value=item.get('junction_c')
        color='#758591' if value is None or network or not show_results else colormaps['inferno'](norm(value-offset))
        ax.scatter([x],[y],[z],color=[color],s=145 if item['id']==selected_id else 70,
                   edgecolor='#00d3b1' if item['id']==selected_id else 'white',depthshade=False)
        ax.text(x,y,z+.25,item['reference'],fontsize=8)
        ax.plot([x,x],[y,y],[thickness if top else 0,z],color='#576d70',linewidth=.7)
    bbox=view.get('bbox_mm') or (pcb_scene or {}).get('bounds')
    if bbox:
        x0,y0,x1,y1=bbox;ax.set_xlim(x0,x1);ax.set_ylim(y1,y0)
        ax.set_box_aspect((max(x1-x0,1),max(y1-y0,1),max(thickness*5,4)),zoom=.9)
    ax.set_zlim(-1.2,thickness+1.5);ax.set_xlabel('X mm');ax.set_ylabel('Y mm');ax.set_zlabel('Illustrative height')
    ax.view_init(elev=elev,azim=azim)
    ax._wayricad_home3d=(ax.get_zlim(),elev,azim)
    ax.set_title('Saved board 3D overview · marker heights illustrative')
    label=('Approximate top copper layer' if (network or {}).get('layers') else
           'Approximate board midplane' if network else 'Component junction estimate')
    if show_results:figure.colorbar(ScalarMappable(norm=norm,cmap='inferno'),ax=ax,label=label+' '+units,shrink=.65)
    ax._wayricad_home=(ax.get_xlim(),ax.get_ylim())
    figure.tight_layout();return ax


def draw_thermal_view(figure, view, mode='Top-side map', selected_id=None,
                      network=None,azim=-60,elev=28,*,metric='temperature',ambient_c=20,
                      scale='shared',bounds=None,pcb_scene=None,show_board=True,
                      show_results=True,visible_layers=None,highlight_ids=(),highlight_nets=(),frame_index=None):
    if frame_index is not None:
        network=transient_frame_network(network,frame_index)
        # Spatial board nodes are not component junctions. A time frame cannot
        # silently reuse the separate steady-state junction estimates.
        view={**view,'_probe_identity':id(view),'components':[
            {**row,'junction_c':None,'solved':False} for row in view.get('components',[])]}
    low,high=thermal_scale(view,mode,network,metric,ambient_c,scale,bounds) if show_results else (0.,1.)
    norm=Normalize(low,high,clip=True)
    offset=ambient_c if metric=='rise' else 0
    units='rise above ambient K' if metric=='rise' else '°C'
    figure.clear()
    if mode=='3D overview':
        ax=_draw_3d(figure,view,selected_id,network,azim,elev,norm,offset,units,
                    pcb_scene,show_board,show_results,visible_layers,highlight_ids,highlight_nets)
        return _attach_probes(figure,ax,view,mode,network,offset,show_results,pcb_scene)
    ax=figure.add_subplot(111)
    if show_board and pcb_scene and (mode!='Temperature chart' or not show_results):
        from wayricad_runtime.board_render import draw_matplotlib
        draw_matplotlib(ax,pcb_scene,visible_layers=visible_layers,
                        highlight_ids=highlight_ids,highlight_nets=highlight_nets,alpha=.7)
    components=view.get('components',[])
    field=view.get('field',{})
    if mode=='Temperature chart' and show_results:
        rows=sorted((item for item in components if item.get('solved')),key=lambda item:item['junction_c'])
        if rows:
            ax.barh([item['reference'] for item in rows],[item['junction_c']-offset for item in rows],
                    color=['#e07337' if item['id']==selected_id else '#408d9b' for item in rows])
            ax.set_xlabel('Estimated component junction '+units)
            if scale=='manual':ax.set_xlim(low,high)
        else:ax.text(.5,.5,'No solved components',ha='center',transform=ax.transAxes)
        figure.tight_layout();return _attach_probes(figure,ax,view,mode,network,offset,show_results,pcb_scene)

    layer_name=mode.partition('Layer model: ')[2] if mode.startswith('Layer model: ') else None
    bottom='Bottom' in mode or bool(layer_name and layer_name.startswith('B.'))
    side='bottom' if bottom else 'top'
    contour='contour' in mode.lower()
    board_model='board model' in mode.lower() or bool(layer_name)
    field=view.get('fields_by_side',{}).get(side,field)
    if show_results and contour and field_available(field):
        mesh=_draw_field(ax,field,view,norm,offset)
        figure.colorbar(mesh,ax=ax,label='Partial junction interpolation '+units)
        hull=field.get('support_hull_mm',[])
        if len(hull)>=3:
            boundary=Polygon(hull,closed=True,fill=False,edgecolor='#53626e',
                             linestyle='--',linewidth=1.5,zorder=3)
            boundary.set_gid('quicktherm-junction-support-hull')
            ax.add_patch(boundary)
        ax.text(.5,.02,'Partial junction interpolation · dashed boundary is the component anchor hull\n'
                      'Blank regions are unknown · use Whole-board study… for a conduction model',
                ha='center',va='bottom',fontsize=8,transform=ax.transAxes,
                bbox={'facecolor':'white','alpha':.9,'edgecolor':'none'})
    elif show_results and contour:
        ax.text(.5,.05,field.get('reason') or 'Contour unavailable',ha='center',va='bottom',
                transform=ax.transAxes,bbox={'facecolor':'white','alpha':.9,'edgecolor':'none'})
    if show_results and board_model:
        model_field=(network or {}).get('board_field',{})
        if (network or {}).get('layers'):
            layers=network['layers']
            model_field=next((row for row in layers if row['name']==layer_name),layers[-1 if bottom else 0])
        if field_available(model_field):
            mesh=_draw_field(ax,model_field,view,norm,offset)
            figure.colorbar(mesh,ax=ax,label=('Approximate layer temperature ' if (network or {}).get('layers') else 'Approximate board midplane ')+units)
        else:ax.text(.5,.05,'No continuous board field is available; run/review the optional board model and its supported cells.',ha='center',va='bottom',
                     transform=ax.transAxes,bbox={'facecolor':'white','alpha':.9,'edgecolor':'none'})
    if show_results and (contour or board_model):
        # Native drill polygons can be smaller than the thermal grid. Preserve
        # their openings even when the saved-geometry layer is hidden. Repeated
        # per-layer copies are harmless; they never supply a temperature.
        scene_layers=(pcb_scene or {}).get('layers',{})
        drill_layer=layer_name or ('B.Cu' if bottom else 'F.Cu')
        for primitive in (pcb_scene or {}).get('primitives',[]):
            on_layer=not scene_layers or scene_layers.get(str(primitive.get('layer')),scene_layers.get(primitive.get('layer')))==drill_layer
            if on_layer and primitive.get('role')=='drill' and len(primitive.get('points',[]))>=3:
                ax.add_patch(Polygon(primitive['points'],closed=True,facecolor=ax.get_facecolor(),
                                     edgecolor='none',zorder=2))
    for outline in view.get('outline',[]) if show_board else []:
        outer=outline.get('outer_mm',[])
        if len(outer)>=3:
            ax.add_patch(Polygon(outer,closed=True,fill=False,edgecolor='#315e68',linewidth=2))
        for hole in outline.get('holes_mm',[]):
            if len(hole)>=3:ax.add_patch(Polygon(hole,closed=True,fill=False,edgecolor='#315e68',linewidth=1))
    bbox=view.get('bbox_mm') or (pcb_scene or {}).get('bounds')
    if show_board and bbox and not view.get('outline') and not pcb_scene:
        x0,y0,x1,y1=bbox
        ax.add_patch(Polygon([[x0,y0],[x1,y0],[x1,y1],[x0,y1]],closed=True,fill=False,
                             linestyle='--',edgecolor='#888'))
    inner_layer=bool(layer_name and not layer_name.startswith(('F.','B.')))
    shown=[item for item in components if inner_layer or item.get('side')==side]
    for item in shown:
        position=item.get('position_mm')
        if not position:continue
        current=item['id']==selected_id
        value=item.get('junction_c')
        # Board-field markers are navigation only, so they cannot masquerade as
        # junction temperatures measured on the board-field colour scale.
        color='#697985' if value is None or board_model or not show_results else colormaps['inferno'](norm(value-offset))
        ax.scatter(*position,s=195 if current else 95,marker='o',
                   facecolor=color,edgecolor='#00d3b1' if current else 'white',linewidth=2 if current else .8,zorder=4)
        if item.get('in_scope'):
            ax.annotate(item['reference'],position,xytext=(5,5),textcoords='offset points',
                        fontsize=8,fontweight='bold' if current else 'normal',zorder=5)
    if not shown and not pcb_scene:
        ax.text(.5,.5,'No saved '+side+'-side footprints',ha='center',transform=ax.transAxes)
    if bbox:
        x0,y0,x1,y1=bbox;pad=max(x1-x0,y1-y0)*.05 or 1
        ax.set_xlim((x1+pad,x0-pad) if bottom else (x0-pad,x1+pad));ax.set_ylim(y1+pad,y0-pad)
    else:ax.invert_yaxis()
    ax.set_aspect('equal',adjustable='box');ax.set_xlabel('X mm'+(' · mirrored bottom view' if bottom else ''));ax.set_ylabel('Y mm')
    ax.set_title('Saved PCB '+side+' view · '+('result overlay hidden' if not show_results else (layer_name+' copper layer' if layer_name else 'approximate board midplane') if board_model else
                 'partial same-side junction interpolation · anchor hull' if contour else 'component junction estimates'))
    if show_results and not contour and not board_model:
        figure.colorbar(ScalarMappable(norm=norm,cmap='inferno'),ax=ax,label='Component junction estimate '+units)
        available=default_thermal_mode(view,network,side)
        message=('Point view · choose '+available+' for a gradient.' if available!=mode else
                 'Point estimates only · '+str(field.get('reason') or 'No supported continuous field is available.'))
        ax.text(.5,.02,message,ha='center',va='bottom',fontsize=8,
                transform=ax.transAxes,bbox={'facecolor':'white','alpha':.9,'edgecolor':'none'})
    ax._wayricad_home=(ax.get_xlim(),ax.get_ylim())
    figure.tight_layout();return _attach_probes(figure,ax,view,mode,network,offset,show_results,pcb_scene)


def _attach_probes(figure, ax, view, mode, network, offset, show_results, pcb_scene=None):
    """Reuse one callback controller, avoiding listeners accumulating on redraw."""
    from .thermal_probes import ThermalProbes
    controller=getattr(figure,'_wayricad_thermal_probes',None)
    if controller is None:
        controller=ThermalProbes(figure)
        figure._wayricad_thermal_probes=controller
    controller.configure(ax,view,mode,network,offset,show_results,pcb_scene)
    if network and '_transient_time_s' in network:
        ax.set_title(ax.get_title()+' · time '+str(network['_transient_time_s'])+' s')
    return ax


def transient_frame_network(network, frame_index):
    """Map a saved spatial frame to layer fields without filling inactive cells.

    Sink nodes after the board nodes are deliberately excluded. Cell edges come
    from the stored steady mesh; there is no geometry inference for RC nodes.
    """
    network=network or {};transient=network.get('transient') or {}
    frames=transient.get('frames',[]);index=transient.get('spatial_index',{})
    if isinstance(frame_index,bool) or not isinstance(frame_index,int) or not 0<=frame_index<len(frames):
        raise ValueError('Select an available transient frame index.')
    cells=index.get('cells',[]);count=index.get('active_cells_per_layer')
    xs=index.get('x_centers_mm',[]);ys=index.get('y_centers_mm',[]);layers=index.get('layers',[])
    samples=frames[frame_index].get('temperatures_c',[])
    if not xs or not ys or not layers or count!=len(cells) or not count or len(samples)<count*len(layers):
        raise ValueError('Transient frame has no complete saved spatial index.')
    fields=[]
    for li,layer in enumerate(layers):
        base=next((row for row in network.get('layers',[]) if row.get('id')==layer.get('id') and row.get('name')==layer.get('name')), {})
        values=[[None]*len(xs) for _ in ys]
        for ci,cell in enumerate(cells):
            if len(cell)!=2 or any(isinstance(n,bool) or not isinstance(n,int) for n in cell):
                raise ValueError('Transient spatial cell index is invalid.')
            i,j=cell
            if not 0<=i<len(xs) or not 0<=j<len(ys):
                raise ValueError('Transient spatial cell index is outside its axes.')
            value=samples[li*count+ci]
            if value is not None and not np.isfinite(value):
                raise ValueError('Transient frame has a non-finite temperature.')
            values[j][i]=value
        known=[value for row in values for value in row if value is not None]
        fields.append({**base,**layer,'x_centers_mm':xs,'y_centers_mm':ys,'values_c':values,
                       'sampled_min_c':min(known) if known else None,
                       'sampled_max_c':max(known) if known else None})
    return {**network,'layers':fields,'_transient_time_s':frames[frame_index].get('time_s')}

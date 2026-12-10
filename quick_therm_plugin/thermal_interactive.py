"""Offline interactive saved-board geometry and thermal results."""
from __future__ import annotations
import json
from .thermal_playback import transient_temperature_limits
from wayricad_runtime.field_render import FIELD_SCRIPT, field_palette


def interactive_board_html(view, network=None, limits=None):
    """Embed saved geometry, selectable parts and solved fields without web assets.

    Actual STEP triangles are embedded when available; missing models retain
    labelled footprint outlines. Thin-sheet fields stay identical on both faces.
    """
    data = json.dumps({'view': view, 'network': network or {}, 'limits':limits or {},
                      'field_palette':field_palette('inferno'),
                      'transient_scale_c':transient_temperature_limits((network or {}).get('transient') or {})}, allow_nan=False,
                      separators=(',', ':'))
    data = data.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return _HTML.replace('__BOARD_DATA__', data).replace('__FIELD_SCRIPT__', FIELD_SCRIPT)


_HTML = r'''<section id="thermal-context">
<style>
#thermal-context{margin:24px 0;background:#10212c;color:#d8eaf2;border-radius:12px;padding:16px}
#thermal-context button,#thermal-context select,#thermal-context input{font:inherit;padding:6px;margin:3px;border-radius:5px}
#thermal-context button.active{background:#5fe0c2;color:#10212c}
#thermal-board{display:block;width:100%;height:640px;background:#091720;touch-action:none}
#thermal-context .board-toolbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
#thermal-part-table{max-height:270px;overflow:auto;margin-top:12px}
#thermal-part-table table{color:#d8eaf2}#thermal-part-table tr.selected{background:#275e67}
#thermal-part-table td,#thermal-part-table th{border-color:#304654;cursor:pointer}
#thermal-readout{min-height:44px;padding:10px;background:#19323e;margin-top:8px}
</style>
<h2>Interactive saved PCB and thermal overlay</h2>
<div class="board-toolbar"><button data-side="top" class="active">Top</button><button data-side="bottom">Bottom</button><button data-side="3d">3D overview</button><button id="thermal-fit">Fit board</button><label><input id="thermal-probe-mode" type="checkbox">Click to pin probe</label><button id="thermal-clear-probes">Clear probes</button>
<label><input id="thermal-overlay" type="checkbox" checked>Temperature overlay</label>
<label>Field <select id="thermal-field"><option value="auto">Board model / available result</option><option value="junction">Same-side junction interpolation</option></select></label><label>Display <select id="thermal-field-style"><option value="smooth">Smooth gradient</option><option value="cells">Solver cells</option></select></label><label>Time <select id="thermal-time"><option value="-1">Steady state</option></select></label></div>
<div class="board-toolbar" id="thermal-playback"><button id="thermal-play">▶ Play</button><button id="thermal-previous" aria-label="Previous computed frame">◀</button><button id="thermal-next" aria-label="Next computed frame">▶</button><input id="thermal-scrub" type="range" min="0" max="1" value="0" aria-label="Computed thermal frame"><output id="thermal-clock"></output><label>Speed <select id="thermal-speed"><option value="0.25">0.25×</option><option value="1" selected>1×</option><option value="5">5×</option><option value="20">20×</option></select></label></div><p id="thermal-field-meaning"></p><p id="thermal-field-scale"></p><svg id="thermal-board" role="img" aria-label="Saved PCB with selectable footprints, outline, drilled holes and thermal overlay"></svg>
<div id="thermal-readout">Hover to probe a field cell or inspect a part. Click a part or table row to select it. Wheel to zoom; drag to orbit in 3D; Shift-drag to move the view. Enable Click to pin probe to retain readings. View transforms do not change the physical design.</div>
<p id="thermal-model-coverage">Saved Edge.Cuts and drilled voids are shown. STEP surfaces use exact saved placements. Missing models use footprint outlines. RC parts have one uniform body or junction temperature; shape does not supply thermal properties.</p>
<div id="thermal-part-table"><table><thead><tr><th data-sort="reference">Reference ↕</th><th data-sort="side">Side ↕</th><th data-sort="temperature">Component °C ↕</th><th data-sort="power_w">Power W ↕</th><th>Junction limits</th><th>Temperature meaning</th></tr></thead><tbody></tbody></table></div>
<script type="application/json" id="thermal-board-data">__BOARD_DATA__</script>
<script>
(()=>{'use strict';
__FIELD_SCRIPT__
const data=JSON.parse(document.getElementById('thermal-board-data').textContent),v=data.view,n=data.network,svg=document.getElementById('thermal-board'),readout=document.getElementById('thermal-readout');
const ns='http://www.w3.org/2000/svg',bbox=v.bbox_mm||[0,0,100,100],cx=(bbox[0]+bbox[2])/2,cy=(bbox[1]+bbox[3])/2,span=Math.max(bbox[2]-bbox[0],bbox[3]-bbox[1],1),fitScale=Math.min(900/Math.max(bbox[2]-bbox[0],1),580/Math.max(bbox[3]-bbox[1],1)),thick=v.board_thickness_mm||1.6;
let side='top',selected=null,zoom=1,pan=[0,0],angle=-.6,tilt=.65,sort='reference',ascending=true,drag=null,frame=0,probes=[],cursor=null;
let hoverLabel=null,fieldCache=null,lastFieldFrame=null,lastPartFrame=null;
let camera={scale:fitScale,x:0,y:0};
const solidBounds=Object.values(v.component_models?.components||{}).map(part=>part.bounds_mm);
const sceneBounds=[[bbox[0],bbox[1],0,bbox[2],bbox[3],thick],...solidBounds];
const sceneCorners=sceneBounds.flatMap(([x0,y0,z0,x1,y1,z1])=>
  [x0,x1].flatMap(x=>[y0,y1].flatMap(y=>[z0,z1].map(z=>[x,y,z]))));
const sampledFields=new Map();
function clearHoverLabel(){if(hoverLabel){hoverLabel.remove();hoverLabel=null;}}
function componentLabel(g,p,z,hover=false){const pt=project(p.position_mm,z),t=el('text',{x:pt[0]+3,y:pt[1]-3,fill:p.reference===selected?'#64ffe0':'#ffffff','font-size':12,'pointer-events':'none','data-component-label':hover?'hover':'selected'},g);t.textContent=p.reference+' '+(p.temperature_kind||'junction')+' '+num(partTemperature(p))+'°C';return t;}
function scheduleDraw(){if(!frame)frame=requestAnimationFrame(()=>{frame=0;draw()});}
const modeled=new Map((n.components||[]).map(x=>[x.reference,x])),
    savedParts=new Map(v.components.map(x=>[x.reference,x])),
    transientParts=new Map((n.transient?.components||[]).map(x=>[x.reference,x])),
    parts=v.components.map(x=>({...x})),partsByReference=new Map(parts.map(p=>[p.reference,p]));
const el=(name,attrs={},parent=svg)=>{const node=document.createElementNS(ns,name);Object.entries(attrs).forEach(([k,val])=>node.setAttribute(k,val));parent.appendChild(node);return node};
const title=(node,text)=>{const t=el('title',{},node);t.textContent=text};const num=x=>x==null?'Unknown':Number(x).toFixed(2);
const frames=(n.transient||{}).frames||[],timeSelect=document.getElementById('thermal-time');
(n.layers||[]).forEach((layer,index)=>{const option=document.createElement('option');option.value='layer:'+index;option.textContent=layer.name||'Layer '+(index+1);document.getElementById('thermal-field').appendChild(option)});frames.forEach((f,i)=>{const o=document.createElement('option');o.value=i;o.textContent=f.time_s+' s';timeSelect.appendChild(o)});
const limitMap=new Map((data.limits.rows||[]).map(row=>[row.reference,row]));
function partTemperature(p){return p.component_temperature_c??p.junction_c;}
function updateParts(){
  const index=Number(timeSelect.value);
  if(index===lastPartFrame)return;
  lastPartFrame=index;
  for(const p of parts){
    const row=modeled.get(p.reference)||savedParts.get(p.reference);
    Object.assign(p,{
      junction_c:row.junction_c,power_w:row.power_w,
      component_temperature_c:row.component_temperature_c??null,
      temperature_kind:row.temperature_kind??null,
      board_site_c:row.board_site_c,sink_c:row.sink_c,body_c:row.body_c,
      heat_path:row.heat_path,resistance_k_per_w:row.package_contacts?.length?null:row.resistance_k_per_w
    });
    if(index<0)continue;
    const frame=frames[index],def=transientParts.get(p.reference);
    if(!def){
      Object.assign(p,{junction_c:null,component_temperature_c:null,body_c:null,board_site_c:null,sink_c:null,power_w:null});
      continue;
    }
    const contact=def.nodes.reduce((sum,[node,w])=>sum+frame.temperatures_c[node]*w,0);
    if(p.sink_c!=null)p.sink_c=contact;
    p.board_site_c=p.heat_path==='heatsink'?null:contact;
    const points=(n.transient.power_schedules||{})[p.reference];
    let scale=1;
    if(points){
      if(frame.time_s<=points[0][0])scale=points[0][1];
      else if(frame.time_s>=points.at(-1)[0])scale=points.at(-1)[1];
      else{
        let k=1;
        while(points[k][0]<frame.time_s)k++;
        const a=points[k-1],b=points[k];
        scale=n.transient.schedule_interpolation==='step'?a[1]:a[1]+(b[1]-a[1])*(frame.time_s-a[0])/(b[0]-a[0]);
        if(frame.time_s===b[0])scale=b[1];
      }
    }
    p.power_w=def.power_w*scale;
    if(def.storage_node!=null){
      p.temperature_kind=def.temperature_kind;
      p.component_temperature_c=frame.temperatures_c[def.storage_node];
      p.junction_c=p.temperature_kind==='junction'?p.component_temperature_c:null;
      p.body_c=p.temperature_kind==='body'?p.component_temperature_c:null;
    }else{
      p.component_temperature_c=null;
      p.body_c=null;
      p.resistance_k_per_w=def.junction_resistance_k_per_w;
      p.junction_c=def.junction_resistance_k_per_w==null?null:contact+p.power_w*def.junction_resistance_k_per_w;
    }
  }
}
function partInfo(p, solid){
  const details=[p.reference+(p.value?' '+p.value:''),p.side,
    p.junction_c!=null?'Tj '+num(p.junction_c)+' °C':'Tj unknown'];
  const body=p.body_c??(p.temperature_kind==='body'?p.component_temperature_c:null);
  for(const [label,value,unit] of [['body',body,'°C'],['STEP face',modeled.get(p.reference)?.step_package?.face_temperature_c,'°C'],['board contact',p.board_site_c,'°C'],
      ['sink',p.sink_c,'°C'],['power',p.power_w,'W'],['thermal resistance',p.resistance_k_per_w,'K/W']]){
    if(value!=null)details.push(label+' '+num(value)+' '+unit);
  }
  if(p.heat_path)details.push('heat path '+p.heat_path);
  if(limitMap.has(p.reference))details.push('Tj limit '+limitStatus(p));
  const index=Number(timeSelect.value);
  if(index>=0)details.push('t '+num(frames[index].time_s)+' s');
  details.push(solid?'STEP'+(solid.omitted_display_solids?' ('+solid.omitted_display_solids+' small solids omitted from display)':''):'footprint outline');
  return details.join(' · ');
}
function limitStatus(p){const b=limitMap.get(p.reference);if(!b||p.junction_c==null||(b.status==='UNKNOWN'&&(b.issues||[]).length)||(b.minimum_c==null&&b.maximum_c==null))return 'UNKNOWN';return b.minimum_c!=null&&p.junction_c<b.minimum_c||b.maximum_c!=null&&p.junction_c>b.maximum_c?'FAIL':'PASS';}
function frameField(base,layerIndex){const index=Number(timeSelect.value);if(index<0)return base;const meta=n.transient.spatial_index;if(!meta||!Array.isArray(meta.cells))return {};const temps=frames[index].temperatures_c,values=meta.y_centers_mm.map(()=>meta.x_centers_mm.map(()=>null));meta.cells.forEach(([i,j],k)=>values[j][i]=temps[layerIndex*meta.active_cells_per_layer+k]);return {...base,values_c:values};}
function buildField(choice,fieldSide){if(choice==='junction'&&Number(timeSelect.value)<0)return (v.fields_by_side||{})[fieldSide]||v.field||{};if(choice.startsWith('layer:')){const index=Number(choice.slice(6));return n.layers?.[index]?frameField(n.layers[index],index):{}}if(n.layers&&n.layers.length)return frameField(n.layers[fieldSide==='bottom'?n.layers.length-1:0],fieldSide==='bottom'?n.layers.length-1:0);return Number(timeSelect.value)>=0?{}:n.board_field||(v.fields_by_side||{})[fieldSide]||v.field||{}}
const fieldSelector=document.getElementById('thermal-field');
function field(choice=fieldSelector.value,fieldSide=side==='bottom'?'bottom':'top'){
  if(lastFieldFrame!==timeSelect.value){
    sampledFields.clear();
    lastFieldFrame=timeSelect.value;
  }
  const key=[choice,fieldSide].join('|');
  if(!sampledFields.has(key))sampledFields.set(key,buildField(choice,fieldSide));
  return sampledFields.get(key);
}
function fieldScale(f){const transient=Number(timeSelect.value)>=0?data.transient_scale_c:null;if(transient)return transient;let low=Infinity,high=-Infinity;for(const row of f.values_c||[])for(const value of row)if(Number.isFinite(value)){low=Math.min(low,value);high=Math.max(high,value)}if(!Number.isFinite(low)){for(const part of parts){const value=partTemperature(part);if(Number.isFinite(value)){low=Math.min(low,value);high=Math.max(high,value)}}}if(!Number.isFinite(low))return [0,1];if(low===high){low-=.5;high+=.5}return [low,high]}

function fieldTexture(f,scale){const style=document.getElementById('thermal-field-style').value,key=JSON.stringify([document.getElementById('thermal-field').value,side==='bottom'?'bottom':'top',Number(timeSelect.value),style,scale]);if(!fieldCache||fieldCache.key!==key){const raster=SavedField.grid(f,data.field_palette,scale,style);fieldCache={key,raster,url:raster?SavedField.canvas(raster).toDataURL():null}}return fieldCache;}
function drawField(f,scale,parent){const texture=fieldTexture(f,scale),raster=texture.raster;if(!raster)return;const [x0,y0,x1,y1]=raster.bounds,a=project([x0,y0],thick+.01),b=project([x1,y0],thick+.01),c=project([x0,y1],thick+.01);el('image',{x:0,y:0,width:1,height:1,preserveAspectRatio:'none',href:texture.url,transform:'matrix('+[b[0]-a[0],b[1]-a[1],c[0]-a[0],c[1]-a[1],a[0],a[1]].join(' ')+')','data-thermal-field':'true','pointer-events':'none'},parent);}

function cameraPoint(p,z){
  let x=p[0]-cx,y=p[1]-cy;
  if(side==='bottom')x=-x;
  if(side==='3d'){
    const a=x*Math.cos(angle)-y*Math.sin(angle),b=x*Math.sin(angle)+y*Math.cos(angle);
    return [a,b*Math.cos(tilt)-z*Math.sin(tilt)];
  }
  return [x,y];
}
function fitCamera(){
  if(side!=='3d')return {scale:fitScale,x:0,y:0};
  let left=Infinity,right=-Infinity,top=Infinity,bottom=-Infinity;
  for(const p of sceneCorners){
    const [x,y]=cameraPoint(p,p[2]);
    left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
  }
  return {scale:Math.min(920/Math.max(right-left,1),600/Math.max(bottom-top,1)),
          x:(left+right)/2,y:(top+bottom)/2};
}
function project(p,z=0){
  const [x,y]=cameraPoint(p,z),scale=camera.scale*zoom;
  return [500+pan[0]+(x-camera.x)*scale,340+pan[1]+(y-camera.y)*scale];
}
function unproject(pt){let x=(pt.x-500-pan[0])/(camera.scale*zoom)+camera.x,y=(pt.y-340-pan[1])/(camera.scale*zoom)+camera.y;if(side==='3d'){const c=Math.cos(tilt);if(Math.abs(c)<.12)return null;y=(y+thick*Math.sin(tilt))/c;const a=x*Math.cos(angle)+y*Math.sin(angle),b=-x*Math.sin(angle)+y*Math.cos(angle);x=a;y=b;}if(side==='bottom')x=-x;return [cx+x,cy+y]}
function sample(p,choice=fieldSelector.value,fieldSide=side==='bottom'?'bottom':'top'){
  if(!p||!onBoard(p))return null;
  const f=field(choice,fieldSide),xs=f.x_centers_mm||[],ys=f.y_centers_mm||[];
  if(f.support_hull_mm?.length&&!contains(p,f.support_hull_mm))return null;
  if(f.status==='unavailable'||!xs.length||!ys.length)return null;
  const xe=f.x_edges_mm,ye=f.y_edges_mm;
  const cells=xe?.length===xs.length+1&&ye?.length===ys.length+1;
  function locate(coordinate,centers,edges){
    if(!edges)return centers.reduce((best,center,i)=>Math.abs(center-coordinate)<Math.abs(centers[best]-coordinate)?i:best,0);
    return edges.findIndex((start,i)=>i<centers.length&&coordinate>=start&&
      (coordinate<edges[i+1]||(i===centers.length-1&&coordinate===edges[i+1])));
  }
  if(!cells){
    const i=xs.findIndex((start,k)=>k<xs.length-1&&p[0]>=start&&p[0]<=xs[k+1]);
    const j=ys.findIndex((start,k)=>k<ys.length-1&&p[1]>=start&&p[1]<=ys[k+1]);
    if(i<0||j<0||![f.values_c?.[j]?.[i],f.values_c?.[j]?.[i+1],
                  f.values_c?.[j+1]?.[i],f.values_c?.[j+1]?.[i+1]].every(Number.isFinite))return null;
  }
  const i=locate(p[0],xs,cells?xe:null),j=locate(p[1],ys,cells?ye:null);
  const value=f.values_c?.[j]?.[i];
  if(!Number.isFinite(value))return null;
  const label=probeFieldLabel(f,choice);
  return {p,t:value,label,center:[xs[i],ys[j]],method:cells?'containing cell':'nearest sample'};
}
function probeFieldLabel(f,choice=fieldSelector.value){
  return f.name||(choice==='auto'&&n.board_field?'thin-sheet midplane':'junction interpolation');
}
function sampleInfo(q){
  const time=Number(timeSelect.value);
  return 'X '+num(q.p[0])+' mm · Y '+num(q.p[1])+' mm · '+q.label+' '+num(q.t)+' °C · '
    +q.method+' ('+num(q.center[0])+', '+num(q.center[1])+' mm)'
    +(time<0?'':' · t '+num(frames[time].time_s)+' s');
}

function path(ring,z=0){return ring.map((p,i)=>(i?'L':'M')+project(p,z).join(',')).join(' ')+'Z'}
function color(value,lo,hi){const t=Math.max(0,Math.min(1,hi===lo?.5:(value-lo)/(hi-lo))),rgba=data.field_palette[Math.min(data.field_palette.length-1,Math.floor(t*data.field_palette.length))];return 'rgb('+rgba.slice(0,3).join(',')+')'}
function contains(p,ring){let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){const a=ring[i],b=ring[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;}return inside}
function onBoard(p){return (v.outline||[]).some(s=>contains(p,s.outer_mm)&&!(s.holes_mm||[]).some(h=>contains(p,h)))&&!(v.drills||[]).some(d=>contains(p,d.contour_mm))}
function draw(){camera=fitCamera();clearHoverLabel();updateParts();document.querySelectorAll('#thermal-context [data-side]').forEach(b=>b.classList.toggle('active',b.dataset.side===side));svg.replaceChildren();svg.setAttribute('viewBox','0 0 1000 680');const f=field(),scale=fieldScale(f),lo=scale[0],hi=scale[1];
document.getElementById('thermal-field-meaning').textContent=(Number(timeSelect.value)>=0?'Transient at '+frames[Number(timeSelect.value)].time_s+' s. Explicit RC nodes store heat; other package estimates use massless offsets. ':'')+(n.layers&&(document.getElementById('thermal-field').value!=='junction'||Number(timeSelect.value)>=0)?'Layer-resolved field: '+f.name:n.board_field&&document.getElementById('thermal-field').value!=='junction'?'Shared thin-sheet midplane field: top and bottom temperatures are identical.':'Same-side component junction interpolation; not a solved board-surface field.');
const defs=el('defs'),mask=el('mask',{id:'thermal-board-mask',maskUnits:'userSpaceOnUse',x:-10000,y:-10000,width:20000,height:20000},defs);
for(const s of v.outline||[]){el('path',{d:path(s.outer_mm,thick),fill:'white'},mask);for(const h of s.holes_mm||[])el('path',{d:path(h,thick),fill:'black'},mask)}for(const d of v.drills||[])el('path',{d:path(d.contour_mm,thick),fill:'black'},mask);
if(side==='3d')for(const s of v.outline||[]){el('path',{d:path(s.outer_mm,0),fill:'none',stroke:'#89b6a4','stroke-width':2});for(let i=0;i<s.outer_mm.length;i++){const a=s.outer_mm[i],b=s.outer_mm[(i+1)%s.outer_mm.length];el('polygon',{points:[project(a,0),project(b,0),project(b,thick),project(a,thick)].map(p=>p.join(',')).join(' '),fill:'#234942',stroke:'#8daa99','stroke-width':.5})}}
const boardGroup=el('g',{mask:'url(#thermal-board-mask)'});for(const s of v.outline||[])el('path',{d:path(s.outer_mm,thick),fill:'#214b48'},boardGroup);
if(document.getElementById('thermal-overlay').checked)drawField(f,scale,boardGroup);else fieldCache=null;
const scaleLabel=document.getElementById('thermal-field-scale');scaleLabel.textContent=!document.getElementById('thermal-overlay').checked?'Temperature overlay hidden':fieldCache?.raster?'Field range '+num(lo)+'–'+num(hi)+' °C · '+(document.getElementById('thermal-field-style').value==='smooth'?'Smooth gradient; probes retain raw saved values':'Solver cells; probes retain raw saved values'):'No supported continuous field';

for(const s of v.outline||[]){el('path',{d:path(s.outer_mm,thick),fill:'none',stroke:'#d4e9db','stroke-width':2});for(const h of s.holes_mm||[])el('path',{d:path(h,thick),fill:'#091720',stroke:'#a4c9d4','stroke-width':1})}for(const d of v.drills||[]){const node=el('path',{d:path(d.contour_mm,thick),fill:'#091720',stroke:d.kind==='via'?'#496976':'#b3d9e7','stroke-width':d.kind==='via'?.25:.8});title(node,(d.reference||'Via')+' drill '+d.size_mm.map(num).join(' × ')+' mm');}
for(const p of parts.filter(p=>side==='3d'||p.side===side)){
const b=p.bbox_mm||[p.position_mm[0]-.5,p.position_mm[1]-.5,p.position_mm[0]+.5,p.position_mm[1]+.5],solid=side==='3d'?(v.component_models?.components||{})[p.reference]:null,z=solid?(p.side==='bottom'?solid.bounds_mm[2]:solid.bounds_mm[5]):side==='3d'?(p.side==='bottom'?-.8:thick+.8):thick+.02,g=el('g',{'data-reference':p.reference,tabindex:0,role:'button','aria-label':p.reference}),value=partTemperature(p),fill=value==null?'#697985':color(value,lo,hi);
if(solid){const vertices=solid.vertices_mm,depth=point=>(point[0]-cx)*Math.sin(angle)*Math.sin(tilt)+(point[1]-cy)*Math.cos(angle)*Math.sin(tilt)+point[2]*Math.cos(tilt);const faces=solid.triangles.map(t=>t.map(i=>vertices[i])).sort((a,b)=>a.reduce((s,p)=>s+depth(p),0)-b.reduce((s,p)=>s+depth(p),0));for(const face of faces)el('polygon',{points:face.map(p=>project(p,p[2]).join(',')).join(' '),fill,stroke:p.reference===selected?'#64ffe0':'none','stroke-width':.3},g);}
else el('path',{d:path([[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]],z),fill,'fill-opacity':.35,stroke:p.reference===selected?'#64ffe0':'#89b2c6','stroke-width':p.reference===selected?2.5:.7},g);
const info=partInfo(p,solid);title(g,info);g.onpointerenter=g.onfocus=()=>{readout.textContent=info;clearHoverLabel();if(p.reference!==selected)hoverLabel=componentLabel(g,p,z,true);};g.onpointerleave=g.onblur=clearHoverLabel;g.onclick=()=>{if(drag&&drag.moved)return;clearHoverLabel();selected=p.reference;table();draw();readout.textContent=info};g.onkeydown=e=>{if(e.key==='Enter')g.onclick()};
if(p.reference===selected)componentLabel(g,p,z);
// Far-side solids stay behind the opaque board surface in this projected view.
if(side==='3d'&&((tilt>=0&&p.side==='bottom')||(tilt<0&&p.side==='top')))svg.insertBefore(g,boardGroup);}
for(const saved of probes){const q={...saved,t:sample(saved.p,saved.choice,saved.fieldSide)?.t??null};if((q.side!==side&&side!=='3d')||q.labelField!==probeFieldLabel(f))continue;const pp=project(q.p,thick+.08),g=el('g',{'pointer-events':'none'});el('circle',{cx:pp[0],cy:pp[1],r:5,fill:'#5fe0c2',stroke:'#fff'},g);const t=el('text',{x:pp[0]+8,y:pp[1]-8,fill:'#fff','font-size':12},g);t.textContent=q.label+' '+q.labelField+' '+(q.t==null?'unknown':num(q.t)+' °C');}
if(!(v.outline||[]).length){const t=el('text',{x:30,y:100,fill:'white'});t.textContent='Saved Edge.Cuts unavailable; no board envelope is invented.'}}
function table(){const body=document.querySelector('#thermal-part-table tbody');body.replaceChildren();const rows=parts.slice().sort((a,b)=>{const x=sort==='temperature'?partTemperature(a):a[sort],y=sort==='temperature'?partTemperature(b):b[sort];return (x==null?1:y==null?-1:typeof x==='number'?x-y:String(x).localeCompare(String(y),undefined,{numeric:true}))*(ascending?1:-1)});for(const p of rows){const tr=document.createElement('tr');if(p.reference===selected)tr.className='selected';for(const x of [p.reference,p.side,num(partTemperature(p)),num(p.power_w),limitStatus(p),modeled.get(p.reference)?.step_package?'STEP peak body':p.temperature_kind?p.temperature_kind+' RC':p.junction_c!=null?'Junction estimate':p.in_scope?(p.issues||[]).join('; ')||'Unknown':'No thermal inputs']){const td=document.createElement('td');td.textContent=x;tr.appendChild(td)}tr.onclick=()=>{selected=p.reference;if(side!=='3d')side=p.side;draw();table();readout.textContent=partInfo(p,side==='3d'&&v.component_models?.components?.[p.reference])};body.appendChild(tr)}}
document.querySelectorAll('#thermal-context [data-side]').forEach(b=>b.onclick=()=>{side=b.dataset.side;document.querySelectorAll('#thermal-context [data-side]').forEach(x=>x.classList.toggle('active',x===b));clearHoverLabel();draw()});document.querySelectorAll('#thermal-context [data-sort]').forEach(h=>h.onclick=()=>{ascending=h.dataset.sort===sort?!ascending:true;sort=h.dataset.sort;table()});['thermal-overlay','thermal-field','thermal-field-style'].forEach(id=>document.getElementById(id).onchange=()=>{clearHoverLabel();draw();table()});document.getElementById('thermal-fit').onclick=()=>{zoom=1;pan=[0,0];clearHoverLabel();draw()};

const play=document.getElementById('thermal-play'),scrub=document.getElementById('thermal-scrub'),clock=document.getElementById('thermal-clock'),speed=document.getElementById('thermal-speed');
let playing=false,playStart=0,playTime=0,playHandle=0;
scrub.max=Math.max(1,frames.length-1);document.getElementById('thermal-playback').hidden=!frames.length;
function stop(){playing=false;cancelAnimationFrame(playHandle);play.textContent='▶ Play';}
function showTime(index){timeSelect.value=index;scrub.value=Math.max(0,index);clock.textContent=index<0?'Steady state':frames[index].time_s.toFixed(3)+' / '+frames.at(-1).time_s+' s · frame '+(index+1)+'/'+frames.length;clearHoverLabel();draw();table();}
function animate(now){if(!playing)return;const t=playTime+(now-playStart)*Number(speed.value)/1000;let i=0;while(i+1<frames.length&&frames[i+1].time_s<=t)i++;if(Number(timeSelect.value)!==i)showTime(i);if(t>=frames.at(-1).time_s){stop();return;}playHandle=requestAnimationFrame(animate);}
play.onclick=()=>{if(playing){stop();return;}let index=Number(timeSelect.value);if(index<0||index===frames.length-1){index=0;showTime(0);}playTime=frames[index].time_s;playStart=performance.now();playing=true;play.textContent='Ⅱ Pause';playHandle=requestAnimationFrame(animate);};
scrub.oninput=()=>{stop();showTime(Number(scrub.value));};timeSelect.onchange=()=>{stop();showTime(Number(timeSelect.value));};
document.getElementById('thermal-previous').onclick=()=>{stop();showTime(Math.max(0,Number(timeSelect.value)-1));};
document.getElementById('thermal-next').onclick=()=>{stop();showTime(Math.min(frames.length-1,Number(timeSelect.value)+1));};
speed.onchange=()=>{if(playing){stop();play.onclick();}};document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
if(frames.length)showTime(0);

function clearCursor(){document.getElementById('thermal-cursor')?.remove();}
svg.oncontextmenu=e=>e.preventDefault();svg.onpointercancel=()=>{drag=null;clearCursor();};svg.onpointerleave=()=>{clearCursor();clearHoverLabel();};
svg.onwheel=e=>{e.preventDefault();zoom=Math.max(.3,Math.min(20,zoom*Math.exp(-e.deltaY*.001)));scheduleDraw()};svg.onpointerdown=e=>{drag={x:e.clientX,y:e.clientY,moved:false};svg.setPointerCapture?.(e.pointerId)};svg.onpointerup=e=>{if(drag){if(!drag.moved&&document.getElementById('thermal-probe-mode').checked){const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()),q=sample(unproject(pt));if(q&&probes.length<256){probes.push({...q,labelField:q.label,label:'P'+(probes.length+1),side,choice:fieldSelector.value,fieldSide:side==='bottom'?'bottom':'top'});scheduleDraw()}}drag.done=true;svg.releasePointerCapture?.(e.pointerId);}};document.getElementById('thermal-clear-probes').onclick=()=>{probes=[];draw()};
svg.onpointermove=e=>{if(drag&&!drag.done&&e.buttons){const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>2)drag.moved=true;if(side==='3d'&&!e.shiftKey&&!(e.buttons&2)){angle+=dx*.008;tilt=Math.max(-1.4,Math.min(1.4,tilt+dy*.008))}else{const rect=svg.getBoundingClientRect();pan[0]+=dx*1000/rect.width;pan[1]+=dy*680/rect.height}drag.x=e.clientX;drag.y=e.clientY;scheduleDraw();return}const pt=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse()),boardPoint=unproject(pt),q=sample(boardPoint);
const target=e.target?.closest?.('[data-reference]'),part=target?partsByReference.get(target.dataset.reference):null;
const boardInfo=q?sampleInfo(q):onBoard(boardPoint||[])?'No modeled coverage on this field at the cursor.':'Outside saved board outline, inside a drilled void, or edge-on.';
readout.textContent=part?partInfo(part,side==='3d'&&v.component_models?.components?.[part.reference])+' | '+boardInfo:boardInfo;
if(!q||part){clearCursor();return}const old=document.getElementById('thermal-cursor');if(old)old.remove();const pp=project(q.p,thick+.09),g=el('g',{id:'thermal-cursor','pointer-events':'none'});el('path',{d:'M'+(pp[0]-8)+','+pp[1]+'h16 M'+pp[0]+','+(pp[1]-8)+'v16',stroke:'#5fe0c2','stroke-width':1.5},g);};draw();table();})();
</script></section>'''

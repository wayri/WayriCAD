"""Offline temperature viewer generated only from local numerical arrays."""
from pathlib import Path
import base64
import json
import numpy as np


def render(body,T,case,flow):
    import wayricad_runtime
    assets=Path(wayricad_runtime.__file__).parent/"assets"/"thermoelectric"
    meshes=[]
    def faces(name,col,v,temps):
        v=np.asarray(v).reshape(-1,4,3)
        if not len(v):
            return
        indices=np.arange(len(v))[:,None]*4+[0,1,2,0,2,3]
        meshes.append(dict(name=name,col=col,v=v.round(4).ravel().tolist(),
                           i=indices.ravel().tolist(),t=np.broadcast_to(np.asarray(temps).reshape(len(v),-1),(len(v),4)).round(3).ravel().tolist()))
    axes,ids,reg=body.cells
    general = getattr(body,"board_only",False)
    materials = [(1,"Parts","#dfaa58"),(2,"PCB","#41796b")] if general else [(1,"PCB","#41796b"),(2,"Base","#2c6073"),(3,"Ferrite","#667182")]
    for code,name,color in materials:
        vs=[]
        ts=[]
        for a in range(3):
            for side in (0,1):
                adj=np.roll(reg,1-2*side,axis=a)
                adj.swapaxes(a,0)[0 if not side else -1]=0
                ix=np.array(np.where((reg==code)&(adj!=code)))
                offsets=np.roll([[side,side,side,side],[0,1,1,0],[0,0,1,1]],a,axis=0)
                vs.append(np.stack([axis[ind[:,None]+off] for axis,ind,off in zip(axes,ix,offsets)],axis=-1))
                ts.extend(T[ids[tuple(ix)]])
        faces(name,color,np.concatenate(vs),ts)
    xyz=body.xyz
    idx=np.flatnonzero(body.code==4)
    p=idx[:-1][np.diff(xyz[idx,2])==0]
    q=p+1
    n=np.cross(xyz[q]-xyz[p],[0,0,1])
    if len(n):
        n*=body.d["width_mm"]/2/np.linalg.norm(n,axis=1)[:,None]
    faces("Copper","#e58940",np.stack([xyz[p]-n,xyz[p]+n,xyz[q]+n,xyz[q]-n],1),T[np.stack([p,p,q,q],1)])
    def tubes(name,color,segments):
        vs=[]
        ts=[]
        for x,y,z,h,r,t in segments:
            theta=np.linspace(0,2*np.pi,17)
            ring=np.column_stack((x+r*np.cos(theta),y+r*np.sin(theta),np.full_like(theta,z)))
            for a,b in zip(ring,ring[1:]):
                vs.extend([[a,b,b+[0,0,h],a+[0,0,h]],[[x,y,z+h],a+[0,0,h],b+[0,0,h],[x,y,z+h]]])
                ts.extend([t,t])
        faces(name,color,vs,ts)
    tubes("Barrels","#e1924d",[(x,y,-body.thick/2,body.thick,body.d["drill_mm"]/2,T[i])
                               for i in np.flatnonzero(body.code==5) for x,y,z in [xyz[i]] if abs(z)<body.thick/2])
    pins=np.flatnonzero(body.code==6)
    tubes("Posts","#b2c0ca",[(x,y,z,xyz[i-1,2]-z,.45,T[i]) for i in pins if body.code[i-1]==6 for x,y,z in [xyz[i]]])
    joints=[]
    temps=[]
    for _,_,nodes in body.fillets:
        a=np.array(nodes).reshape(-1,12)
        for row in np.stack([a[:-1],np.roll(a[:-1],1,1),np.roll(a[1:],1,1),a[1:]],2):
            joints.extend(xyz[row])
            temps.extend(T[row])
    faces("Solder","#adc3db",joints,temps)
    tubes("Contacts","#48efcd",[(c["xyz_mm"][0],c["xyz_mm"][1],c["xyz_mm"][2],2,1.4,c["C"]) for c in case["last"].get("contacts",[])])
    if flow:
        a,z,mask,air=flow
        mid=len(a)//2
        i,k=np.where(mask[:,mid,:]==0)
        pts=np.stack([a[i],np.zeros(len(i)),z[k]],1)
        faces("AirSlice","#8ec6d6",pts[:,None,:]+case["air_pitch"]*.5*np.array([[-1,0,-1],[1,0,-1],[1,0,1],[-1,0,1]]),air[i,mid,k])
    low=int(case["ambient_C"])
    high=int(np.ceil(T.max()))
    mount=case["mount"]
    data={mount:dict(peak=case["peak_C"],joints=case["joints"],mesh=meshes)}
    last=case["last"]
    path="conduction_W" if not flow else "convection_W"
    status=("Balanced" if case["converged"] else "UNCONVERGED")+f' · {case["environment"]}<br>{path[:-2]} {last[path]:.3f} W · radiation {last["radiation_W"]:.3f} W'
    for c in last.get("contacts",[]):
        xy=c.get("board_xy_mm",c["xyz_mm"])
        origin="PCB" if "board_xy_mm" in c else "local"
        status+=f'<br>{c["surface"]} · {origin} ({xy[0]:.1f}, {xy[1]:.1f}) mm · {c["W"]:.3f} W'
    boundary=f'{case["ambient_C"]} °C walls · '+("Saved PCB outline" if case["base"] else "Square host")
    html=PAGE
    if general:
        html=(html.replace("Quick Magnetics · 200 W passive cooling","QuickTherm · Enclosure")
              .replace("QUICK MAGNETICS　／　200 W","QUICKTHERM　／　Enclosure")
              .replace("Windings","Parts").replace('["Copper","Barrels"]','["Parts"]')
              .replace("Solder detail","Contacts").replace('["Solder","Posts"]','["Contacts","PCB"]')
              .replace("!d.joints.length","!d.mesh.some(m=>m.name==='Contacts')")
              .replace("target.set(0,-23.4,-5)","target.set(0,0,0)").replace("size=5;draw()","size=FIT;draw()").replace("size=21;draw()","size=FIT;draw()")
              .replace("Nominal geometry, no hardware correlation","Rasterized board · package nodes · no hardware correlation"))
        boundary=f'{case["ambient_C"]} °C walls · {case["air_pitch"]} mm grid'
        status+=f'<br>{len(case["parts"])} sources · {case["load_W"]:.4g} W'

    for key,val in dict(MOUNT=mount,LOW=low,HIGH=high,MID=(low+high)/2,RANGE=max(1,high-low),STATUS=status,
                        BOUNDARY=boundary,FIT=body.board*.78).items():
        html=html.replace(key,str(val))
    html=html.replace("data=DATA","data="+json.dumps(data,separators=(",",":"),allow_nan=False).replace("<",r"\u003c"))
    for key,file in [("CORE","three.core.js"),("THREE","three.module.js")]:
        html=html.replace('"'+key+'"',json.dumps(base64.b64encode((assets/file).read_bytes()).decode()))
    return html+"<!--"+(assets/"LICENSE-three.txt").read_text(encoding="utf-8")+"-->"

PAGE=r'''<!doctype html><meta charset=utf-8><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'"><title>Quick Magnetics · 200 W passive cooling</title>
<style>*{box-sizing:border-box}body{background:#101c2c;color:#deedf6;font:15px system-ui;margin:0;display:grid;height:100dvh;grid-template-rows:auto 1fr auto}header,footer{padding:13px 22px;background:#17283c;display:flex;flex-wrap:wrap;gap:14px;align-items:center}b{font-size:18px;color:#76ded0}select,button{background:#243c55;color:white;padding:7px 10px;border:1px solid #50839a;border-radius:6px;font:inherit}main{min-height:0;position:relative}canvas{display:block;touch-action:none}aside{position:absolute;left:20px;top:15px;pointer-events:none;background:#13263add;padding:14px;border-radius:10px;line-height:1.6}article{position:absolute;bottom:12px;left:22px;color:#a8cddd;pointer-events:none}input{accent-color:#52ccbb}#scale{width:240px;display:flex;justify-content:space-between;border-top:10px solid;border-image:linear-gradient(90deg,#100b30,#69246c,#c44254,#f88d29,#fffa98) 1}footer{font-size:13px;color:#b9cfda}#probe{font-weight:600;color:#91ead0}</style>
<header><strong>QUICK MAGNETICS　／　200 W</strong><select id="mount"><option value="MOUNT">MOUNT</option></select><select id="mode"><option>Temperature</option><option>Materials</option></select><button id="fit">Fit</button><button id="cut">Windings</button><button id="feet">Solder detail</button><span id="probe"></span></header>
<main><aside id="info">Loading 3D model…</aside><article>Drag to orbit　·　Wheel to zoom　·　Hover to probe the nearest mesh sample · Shift-drag to pan</article></main>
<footer><span id="scale">LOW °C <span>MID</span> HIGH °C</span><span id="layers"></span>BOUNDARY　·　Nominal geometry, no hardware correlation</footer>
<script type="module">
const data=DATA, $=k=>document.getElementById(k), main=document.querySelector('main')
function url(src){return URL.createObjectURL(new Blob([src],{type:"text/javascript"}))}
try{
const core=url(atob("CORE")), T=await import(url(atob("THREE").replaceAll("./three.core.js",core)))
const scene=new T.Scene(),cam=new T.OrthographicCamera(-1,1,1,-1,.1,1000),renderer=new T.WebGLRenderer({antialias:true})
renderer.setClearColor(0x101c2c)
renderer.setPixelRatio(Math.min(2,devicePixelRatio))
main.appendChild(renderer.domElement)
const canvas=renderer.domElement, light=new T.DirectionalLight(0xffffff,1.65)
light.position.set(35,-70,95)
scene.add(light,new T.AmbientLight(0xffffff,1.4))
let yaw=.52,tilt=.55,size=FIT,target=new T.Vector3(),down=null
let items=[]
let colors=["#100b30","#69246c","#c44254","#f88d29","#fffa98"].map(c=>new T.Color(c))
function draw(){
 let w=main.clientWidth,h=main.clientHeight
 if(!w||!h)return
 if(canvas.clientWidth!=w||canvas.clientHeight!=h)renderer.setSize(w,h)
 const u=size*Math.max(1,h/w)
 Object.assign(cam,{left:-u*w/h,right:u*w/h,top:u,bottom:-u})
 cam.position.set(Math.sin(yaw)*Math.cos(tilt),-Math.cos(yaw)*Math.cos(tilt),Math.sin(tilt)).multiplyScalar(Math.max(240,2*FIT)).add(target)
 cam.up.set(0,0,1);cam.lookAt(target);cam.updateProjectionMatrix()
 for(const m of items)m.visible=$(m.name).checked
 renderer.render(scene,cam)
}
function load(){
 for(const m of items){scene.remove(m);m.geometry.dispose();m.material.dispose()}
 items=[]
 const d=data[$("mount").value],thermal=$("mode").selectedIndex===0
 $("scale").style.display=thermal?"flex":"none"
 $("feet").disabled=!d.joints.length
 $("info").innerHTML="<b>"+d.peak.toFixed(1)+" °C peak</b><br>STATUS<br>"+(d.joints.length?"Hottest fillet "+Math.max(...d.joints.map(j=>j.C)).toFixed(1)+" °C":"Continuous base PCB")
 $("layers").innerHTML=""
 for(const b of d.mesh){
  const g=new T.BufferGeometry()
  g.setAttribute("position",new T.Float32BufferAttribute(b.v,3))
  g.setIndex(b.i)
  const rgb=[]
  for(const t of b.t){const f=Math.max(0,Math.min(3.999,(t-LOW)*4/RANGE)),k=Math.floor(f);rgb.push(...colors[k].clone().lerp(colors[k+1],f-k).toArray())}
  g.setAttribute("color",new T.Float32BufferAttribute(rgb,3));g.computeVertexNormals()
  const m=new T.Mesh(g,thermal?new T.MeshBasicMaterial({side:T.DoubleSide,vertexColors:true}):new T.MeshStandardMaterial({side:T.DoubleSide,color:b.col,roughness:.7}))
  m.name=b.name;m.userData.t=b.t;items.push(m);scene.add(m)
  if(!$(b.name))$("layers").insertAdjacentHTML("beforeend",'<label><input type=checkbox checked id="'+b.name+'">'+b.name+'</label> ')
 }
 $("fit").click()
}
$("fit").onclick=()=>{yaw=.52;tilt=.55;size=FIT;target.set(0,0,-2);for(let m of items)$(m.name).checked=m.name!=="AirSlice";draw()}
$("cut").onclick=()=>{for(let m of items)$(m.name).checked=["Copper","Barrels"].includes(m.name);target.set(0,0,0);tilt=.36;size=21;draw()}
$("feet").onclick=()=>{for(let m of items)$(m.name).checked=["Solder","Posts"].includes(m.name);target.set(0,-23.4,-5);tilt=.19;size=5;draw()}
$("mount").onchange=$("mode").onchange=load
$("layers").onchange=draw
canvas.onpointerdown=e=>{down=[e.clientX,e.clientY,yaw,tilt,target.clone(),e.shiftKey];canvas.setPointerCapture(e.pointerId)}
canvas.onlostpointercapture=()=>down=null
canvas.onwheel=e=>{e.preventDefault();size=Math.min(Math.max(160,2*FIT),Math.max(.9,size*Math.exp(e.deltaY*.001)));draw()}
const ray=new T.Raycaster()
canvas.onpointermove=e=>{
 if(down&&down[5]){let k=2*size/Math.min(canvas.clientWidth,canvas.clientHeight);target.copy(down[4]).addScaledVector(new T.Vector3().setFromMatrixColumn(cam.matrixWorld,0),k*(down[0]-e.clientX)).addScaledVector(new T.Vector3().setFromMatrixColumn(cam.matrixWorld,1),k*(e.clientY-down[1]));draw();return}
 if(down){yaw=down[2]-(e.clientX-down[0])*.008;tilt=Math.max(-1.56,Math.min(1.56,down[3]+(e.clientY-down[1])*.008));draw();return}
 ray.setFromCamera(new T.Vector2(2*e.offsetX/canvas.clientWidth-1,1-2*e.offsetY/canvas.clientHeight),cam)
 let hit=ray.intersectObjects(items.filter(m=>m.visible),false)[0]
 if(!hit){$("probe").textContent="";return}
 let m=hit.object,dist=i=>new T.Vector3().fromBufferAttribute(m.geometry.attributes.position,i).distanceTo(hit.point)
 let id=[hit.face.a,hit.face.b,hit.face.c].sort((a,b)=>dist(a)-dist(b))[0]
 $("probe").textContent=m.name+"　"+m.userData.t[id].toFixed(2)+" °C"
}
new ResizeObserver(draw).observe(main);load()
}catch(err){$("info").textContent="3D view unavailable · "+err.message}
</script>'''

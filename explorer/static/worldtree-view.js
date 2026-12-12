import * as T from './vendor/three/three.module.min.js';
import {GLTFLoader} from './vendor/three/addons/loaders/GLTFLoader.js';
import {mergeGeometries} from './vendor/three/addons/utils/BufferGeometryUtils.js';
import {createCrownBloom} from './worldtree-light.js';
import {fraction, paperFiber, paperRecord} from './worldtree-paths.mjs';

const forms = ['attention','speculation','evaluation','foundations','serving','cache'];
const base = '/models/worldtree/';
const svgNS = 'http://www.w3.org/2000/svg';
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
function svgElement(tag,attrs={}) {
  const e=document.createElementNS(svgNS,tag);
  for(const [key,value] of Object.entries(attrs)) e.setAttribute(key,value);
  return e;
}
function catalogSeal(total,caption) {
  const group=svgElement('g',{class:'wt-core forest-core','data-library-total':'',role:'img','aria-label':caption+' · '+total});
  const defs=svgElement('defs');
  function gradient(tag,id,attrs,stops){
    const g=svgElement(tag,{id,...attrs});
    for(const [offset,color,alpha=1] of stops)g.append(svgElement('stop',{offset,'stop-color':color,'stop-opacity':alpha}));
    defs.append(g);
  }
  gradient('radialGradient','wt-seal-face',{cx:'32%',cy:'22%',r:'91%'},
    [[0,'#1b3434'],[.54,'#102829'],[1,'#091a1c']]);
  gradient('linearGradient','wt-seal-edge',{x1:'12%',y1:'5%',x2:'82%',y2:'98%'},
    [[0,'#799285'],[.41,'#415b54'],[1,'#203a39']]);
  gradient('radialGradient','wt-seal-shadow',{},[[.82,'#010b0d',.78],[1,'#010b0d',0]]);
  const face=svgElement('g'),type=svgElement('g',{'text-anchor':'middle'});
  face.append(svgElement('circle',{r:56,fill:'url(#wt-seal-shadow)'}),
    svgElement('circle',{r:50,fill:'url(#wt-seal-face)',stroke:'url(#wt-seal-edge)','stroke-width':.85}));
  const count=svgElement('text',{class:'forest-total',y:12});count.textContent=total;
  const unit=svgElement('text',{class:'wt-core-caption',y:27});unit.textContent=caption;
  type.append(svgElement('image',{href:'/mark.svg',x:-11.5,y:-31,width:23,height:23}),count,unit);
  group.append(defs,face,type);
  return {group,face,type};
}
const lerp = (a,b,t) => a+(b-a)*t;
const signature = r => JSON.stringify([r.id,r.topicPath,r.year]);
const point = p => new T.Vector3(...p);
// In the group portrait the crowns move outward. Gather each loose root fan
// behind the opaque seal. A weight of zero restores the exact authored sculpture.
const groveSpacing=1.38, rootStart=-.72, rootJoin=1.35;
const portraitRoll={attention:16,speculation:-25,evaluation:29,foundations:-32,serving:23,cache:-29};

function groveRoot(x,y,z,out) {
  const blend=T.MathUtils.smoothstep(x,rootStart,rootJoin);
  const width=lerp(.20,1,blend);
  return out.set(lerp(.22*x-groveSpacing,x,blend),y*width,z*width);
}

function prepareGrovePose(mesh) {
  const geometry=mesh.geometry;
  if(!geometry.attributes.position)return;
  if(!geometry.morphAttributes.position) {
    const pos=geometry.attributes.position,normal=geometry.attributes.normal;
    const offsets=new Float32Array(pos.count*3),normals=new Float32Array(normal.count*3);
    const p=new T.Vector3(),n=new T.Vector3();
    for(let i=0;i<pos.count;i++){
      const x=pos.getX(i);
      if(x>=rootJoin)continue;
      const y=pos.getY(i),z=pos.getZ(i),t=T.MathUtils.clamp((x-rootStart)/(rootJoin-rootStart),0,1);
      const blend=t*t*(3-2*t),slope=6*t*(1-t)/(rootJoin-rootStart);
      groveRoot(x,y,z,p);
      p.set(p.x-x,p.y-y,p.z-z).toArray(offsets,i*3);
      // Inverse-transpose of the axial stretch and transverse contraction.
      const width=lerp(.20,1,blend),dx=lerp(.22,1,blend)+slope*(.78*x+groveSpacing);
      const ny=normal.getY(i)/width,nz=normal.getZ(i)/width;
      n.set((normal.getX(i)-.80*slope*(ny*y+nz*z))/dx,ny,nz).normalize();
      n.set(n.x-normal.getX(i),n.y-normal.getY(i),n.z-normal.getZ(i)).toArray(normals,i*3);
    }
    geometry.morphTargetsRelative=true;
    geometry.morphAttributes.position=[new T.BufferAttribute(offsets,3)];
    geometry.morphAttributes.normal=[new T.BufferAttribute(normals,3)];
    geometry.computeBoundingBox();geometry.computeBoundingSphere();
  }
  mesh.updateMorphTargets();
}

function makeTube(f,extra=1,sides=8) {
  const pos=[],uv=[],light=[],colors=[],indices=[],n=f.points.length;
  let length=0;
  for(let i=0;i<n;i++) {
    const p=point(f.points[i]),dir=point(f.points[Math.min(n-1,i+1)]).sub(point(f.points[Math.max(0,i-1)])).normalize();
    const side=new T.Vector3(-dir.y,dir.x,0).normalize(),depth=new T.Vector3().crossVectors(dir,side).normalize();
    if(i) length+=p.distanceTo(point(f.points[i-1]));
    const roll=.25*Math.sin(length*.89+f.phase)+.19*Math.sin(f.phase);
    for(let j=0;j<=sides;j++) {
      const a=2*Math.PI*j/sides,r=f.radii[i]*extra*(1+.10*Math.cos(3*a+.36*Math.sin(length*.8+f.phase))+.05*Math.sin(5*a-f.phase));
      const y=r*Math.cos(a),z=r*.83*Math.sin(a);
      pos.push(...p.clone().addScaledVector(side,y*Math.cos(roll)-z*Math.sin(roll)).addScaledVector(depth,y*Math.sin(roll)+z*Math.cos(roll)).toArray());
      uv.push(j/sides,1-length*.36);light.push(j/sides,1-(f.light?.[i]??0));
      const pigment=.59+.49*(.5+.5*Math.cos(3*a+.23*length+f.phase))**2;
      colors.push(...f.color.map(v=>v*pigment));
      if(i && j){const k=i*(sides+1)+j;indices.push(k-sides-2,k-sides-1,k,k-sides-2,k,k-1);}
    }
  }
  const g=new T.BufferGeometry();g.setIndex(indices);
  for(const [name,array,size] of [['position',pos,3],['uv',uv,2],['color',colors,3],['uv2',light,2]]) g.setAttribute(name,new T.Float32BufferAttribute(array,size));
  const solid=new Float32Array(pos.length/3*2);
  for(let i=0;i<solid.length;i+=2){solid[i]=5/6;solid[i+1]=5/6;}
  g.setAttribute('uv1',new T.BufferAttribute(solid,2));
  g.computeVertexNormals();return g;
}

function makeFan(fan) {
  const g=new T.BufferGeometry();
  g.setIndex(fan.triangles.flat());
  const flipUV=values=>values.map(([u,v])=>[u,1-v]);
  for(const [name,data,size] of [['position',fan.positions,3],['color',fan.colors,3],['uv',flipUV(fan.uv),2],['uv1',flipUV(fan.veins),2]]){
    g.setAttribute(name,new T.Float32BufferAttribute(data.flat(),size));
  }
  const light=fan.light.flatMap((v,i)=>[fan.uv[i][0],1-v]);
  g.setAttribute('uv2',new T.Float32BufferAttribute(light,2));
  g.computeVertexNormals();return g;
}

function makeFiberSurface(fiber) {
  const parts=[makeTube(fiber),...(fiber.threads || []).map(thread=>makeTube(thread,1,4)),...fiber.fans.map(makeFan)];
  const geometry=mergeGeometries(parts);
  parts.forEach(part=>part.dispose());
  return geometry;
}

function groveLoader(){
  const manager=new T.LoadingManager(),images=new T.TextureLoader(manager),pending=new Map();
  // The six GLBs share one atlas and three surface maps. Keep decoded images
  // in this view only; each material can still choose its own UV channel.
  manager.addHandler(/\.png$/i,{load(url,ready,progress,fail){
    if(!pending.has(url))pending.set(url,images.loadAsync(url));
    pending.get(url).then(texture=>ready(texture.clone()),fail);
  }});
  return new GLTFLoader(manager);
}
async function readStand(form,loader) {
  const [asset,reply]=await Promise.all([loader.loadAsync(base+form+'.glb'),fetch(base+form+'.json')]);
  if(!reply.ok) throw Error('Missing guides for '+form);
  const art=await reply.json();
  const group=new T.Group();
  group.add(asset.scene);
  let body;
  asset.scene.traverse(o=>{if(o.isMesh) body=o;});
  if(!body) throw Error('Empty sculpture '+form);
  body.castShadow=true;body.receiveShadow=true;
  const material=body.material;
  if(!material.map || !material.emissiveMap || !material.normalMap || !material.roughnessMap)throw Error('Incomplete crown material for '+form);
  material.alphaToCoverage=true;
  const pigment=material.color.clone();
  const bounds=new T.Box3().setFromObject(asset.scene);
  return {art,group,body,material,pigment,emission:material.emissiveIntensity,original:body.geometry,bounds,records:new Map(),scope:'',bearing:T.MathUtils.degToRad(art.bearing)};
}

export async function createWorldTree(host,onLoss) {
  const renderer=new T.WebGLRenderer({alpha:true,antialias:true,powerPreference:'high-performance'});
  const low=new URLSearchParams(location.search).get('quality')==='low';
  renderer.setPixelRatio(Math.min(devicePixelRatio,low?1:1.5));
  renderer.shadowMap.enabled=!low;
  renderer.shadowMap.type=T.PCFShadowMap;
  renderer.toneMapping=T.NeutralToneMapping;
  renderer.toneMappingExposure=1.06;
  const canvas=renderer.domElement;
  canvas.setAttribute('aria-hidden','true');canvas.className='worldtree-canvas';
  const contextLost=e=>{e.preventDefault();onLoss();};
  canvas.addEventListener('webglcontextlost',contextLost);
  const scene=new T.Scene(),root=new T.Group();scene.add(root);
  const fill=new T.HemisphereLight(0xd5e3d9,0x213c39,.50);
  const key=new T.DirectionalLight(0xfff4df,3.65);key.position.set(-3,5,7);
  const edge=new T.DirectionalLight(0xadd7d1,1.65);edge.position.set(3,3,-2);
  key.position.set(-600,1000,1400);
  key.castShadow=!low;
  key.shadow.mapSize.set(2048,2048);
  key.shadow.camera.near=20;key.shadow.camera.far=4200;
  key.shadow.bias=-.00010;key.shadow.normalBias=.17;
  scene.add(fill,key,edge);
  let stands;
  try {const loader=groveLoader();stands=await Promise.all(forms.map(form=>readStand(form,loader)));} catch(e){renderer.dispose();throw e;}
  const bloom=low?null:createCrownBloom(renderer);renderer.info.autoReset=false;
  stands.forEach(s=>root.add(s.group));
  const byBranch=new Map(stands.map(s=>[s.art.branch,s]));
  const camera=new T.OrthographicCamera(-1,1,1,-1,.1,5000);camera.position.z=2000;
  const clay=new T.MeshStandardMaterial({color:0x989898,roughness:.68});
  const highlight=new T.MeshStandardMaterial({color:0xddffe4,emissive:0x91e3b6,emissiveIntensity:.78,roughness:.40});
  let emphasis=null,activeStand,layer,model,labels=[],catalogTips=[],homeCore=null;
  let pose=null,w=0,h=0,zoom=1;
  let frame=0,flight=0,callbacks,selected='',lastPapers,lastCatalog,scopeMembers=[],plateMode='',disposed=false;
  let panX=0,panY=0;
  const projections=new T.Vector3();
  function updateData(papers,catalog) {
    if(lastPapers===papers && lastCatalog===catalog)return;
    const updating=Boolean(lastPapers);
    lastPapers=papers;lastCatalog=catalog;
    const rows=new Map((catalog||[]).map(p=>[p.id,p]));
    for(const p of papers.values())rows.set(p.id,p);
    // A new domain remains navigable before its own artist-authored sculpture arrives.
    for(const branch of new Set([...rows.values()].map(p=>p.branchKey).filter(Boolean))){
      if(byBranch.has(branch))continue;
      const pattern=stands[Math.floor(fraction(branch)*forms.length)];
      const material=pattern.material.clone(),body=new T.Mesh(new T.BufferGeometry(),material),group=new T.Group();
      body.castShadow=true;body.receiveShadow=true;group.add(body);root.add(group);
      const stand={...pattern,art:{...pattern.art,branch,topics:[],snapshot:[]},group,body,material,
        original:body.geometry,bounds:new T.Box3(),records:new Map(),scope:null,bakedOutline:null,delta:null,bearing:2*Math.PI*fraction(branch+'|bearing')};
      stands.push(stand);byBranch.set(branch,stand);
    }
    for(const s of stands) {
      s.roll=T.MathUtils.degToRad(portraitRoll[s.art.form] || 0);
      s.group.rotation.order='ZXY';
      const items=[...rows.values()].filter(p=>p.branchKey===s.art.branch).map(p=>({paper:p,record:paperRecord(p)})).sort((a,b)=>a.record.id<b.record.id?-1:1);
      const fingerprint=JSON.stringify(items.map(i=>signature(i.record)));
      if(s.scope===fingerprint){
        for(const item of items)s.records.get(item.record.id).paper=item.paper;
        continue;
      }
      s.scope=fingerprint;
      const input=new Map(items.map(item=>[item.record.id,item.record]));
      const containsSnapshot=s.art.snapshot.every(([id,path,year])=>{
        const r=input.get(id);
        return r && signature(r)===JSON.stringify([id,path,year]);
      });
      const bakedIds=new Set(s.art.snapshot.map(([id])=>id));
      const records=new Map();
      for(const item of items) {
        const old=s.records.get(item.record.id);
        const live=!containsSnapshot || !bakedIds.has(item.record.id);
        const reuse=old && signature(old.record)===signature(item.record) && Boolean(old.fiber.fans)===live;
        const fiber=reuse?old.fiber:paperFiber(s.art,item.record,live);
        records.set(item.record.id,{...item,fiber});
      }
      const prior=s.records;
      s.records=records;
      if(s.body.geometry!==s.original)s.body.geometry.dispose();
      if(s.delta){cancelAnimationFrame(s.growth);s.delta.removeFromParent();s.delta.geometry.dispose();s.delta=null;}
      if(containsSnapshot) {
        s.body.geometry=s.original;
        const additions=[...records.values()].filter(r=>!bakedIds.has(r.record.id));
        if(additions.length){
          additions.sort((a,b)=>Number(prior.has(b.record.id))-Number(prior.has(a.record.id)));
          const parts=additions.map(row=>makeFiberSurface(row.fiber));
          const oldCount=parts.reduce((n,g,i)=>n+(prior.has(additions[i].record.id)?g.index.count:0),0);
          const geometry=mergeGeometries(parts);parts.forEach(g=>g.dispose());
          geometry.scale(1,1,s.art.depth||1);geometry.computeBoundingBox();
          s.delta=new T.Mesh(geometry,s.material);s.delta.castShadow=true;s.delta.receiveShadow=true;s.group.add(s.delta);
          if(updating && !reduced.matches && oldCount<geometry.index.count){
            const start=performance.now(),remaining=geometry.index.count-oldCount;
            const tick=now=>{
              const t=Math.min(1,(now-start)/650);
              geometry.setDrawRange(0,oldCount+3*Math.floor(remaining*t/3));
              draw();
              if(t<1)s.growth=requestAnimationFrame(tick);
            };
            geometry.setDrawRange(0,oldCount);s.growth=requestAnimationFrame(tick);
          }
        }
      } else {
        const parts=[...records.values()].map(row=>makeFiberSurface(row.fiber));
        s.body.geometry=parts.length?mergeGeometries(parts):new T.BufferGeometry();
        parts.forEach(g=>g.dispose());s.body.geometry.scale(1,1,s.art.depth||1);
      }
      // Keep focused camera bounds in the authored pose, independent of the grove morph.
      s.bounds=new T.Box3();
      if(s.body.geometry.attributes.position)s.bounds.setFromBufferAttribute(s.body.geometry.attributes.position);
      if(s.delta)s.bounds.union(s.delta.geometry.boundingBox);
      prepareGrovePose(s.body);
      if(s.delta)prepareGrovePose(s.delta);
      // The GLB already has its crown geometry. Fit from actual vertices without
      // creating a second in-memory copy of every baked filament and fan.
      const outline=Array(72).fill(null);
      function extend(x,y,z){
        const slot=Math.min(71,Math.floor((Math.atan2(y,x)+Math.PI)*72/(2*Math.PI)));
        const last=outline[slot];
        if(!last || x*x+y*y>last[0]*last[0]+last[1]*last[1])outline[slot]=[x,y,z];
      }
      if(containsSnapshot){
        if(s.bakedOutline)for(const p of s.bakedOutline)extend(...p);
        else {
          const pos=s.original.attributes.position;
          for(let i=0;pos && i<pos.count;i++)extend(pos.getX(i),pos.getY(i),pos.getZ(i)/(s.art.depth||1));
          s.bakedOutline=outline.filter(Boolean);
        }
      }
      for(const {fiber} of records.values())if(fiber.fans){
        for(const p of fiber.points)extend(...p);
        for(const t of fiber.threads)extend(...t.points.at(-1));
        for(const fan of fiber.fans)for(const p of fan.positions)extend(...p);
      }
      s.outline=outline.filter(Boolean);
      // Use a real fibre on the outside of each crown for its home label.
      const flanks=new Map();
      for(const row of records.values()){
        const pts=row.fiber.points,index=Math.round((pts.length-1)*.88),p=pts[index];
        const bin=Math.round(Math.atan2(p[1],p[0])*20),radius=Math.hypot(p[0],p[1]);
        if(!flanks.has(bin)||flanks.get(bin).radius<radius)flanks.set(bin,{row,index,p,radius});
      }
      s.flanks=[...flanks.values()];

    }
  }
  function project(stand,p) {
    const z=p[2]*(stand.art.depth||1),grove=pose.grove;
    if(grove && p[0]<rootJoin){
      groveRoot(p[0],p[1],z,projections);
      projections.set(lerp(p[0],projections.x,grove),lerp(p[1],projections.y,grove),lerp(z,projections.z,grove));
    } else projections.set(p[0],p[1],z);
    projections.applyMatrix4(stand.group.matrixWorld);
    return {x:w/2+projections.x,y:h/2-projections.y};
  }
  function belongs(entry,row) {
    if(entry.paper)return row.record.id===entry.paper.id;
    if(entry.kind==='area')return true;
    const path=entry.path || model.path;
    if(!path.every((k,i)=>row.record.topicPath[i]===k))return false;
    if(entry.kind==='year'||entry.kind==='shelf')return row.record.topicPath.length===path.length && (entry.kind==='shelf'||row.record.year===entry.key);
    return true;
  }
  function representative(rows) {
    return rows.reduce((best,r)=>!best || fraction(r.record.id)<fraction(best.record.id)?r:best,null);
  }
  function clearTrace() {
    for(const s of stands){s.material.color.copy(s.pigment);s.material.emissiveIntensity=s.emission;}
    if(!emphasis)return;
    emphasis.removeFromParent();emphasis.geometry.dispose();emphasis=null;
  }
  function trace(id) {
    if(id===selected)return;
    selected=id;clearTrace();
    const item=labels.find(l=>l.entry.key===id);
    for(const l of labels)l.node.classList.toggle('active',l===item);
    if(item?.entry.kind==='area'){
      for(const s of stands){
        s.material.color.copy(s.pigment).multiplyScalar(s===item.stand?1.22:.62);
        s.material.emissiveIntensity=s.emission*(s===item.stand?1.30:.46);
      }
      draw();return;
    }
    let rows=item?.rows || [];
    let stand=item?.stand || activeStand;
    if(!item && stand?.records.has(id))rows=[stand.records.get(id)];
    if(!rows.length && model?.paper){stand=byBranch.get(model.branch);rows=[stand?.records.get(model.paper.id)].filter(Boolean);}
    if(!rows.length && !id && model?.path.length && !model.paper){stand=activeStand;rows=scopeMembers;}
    if(rows.length) {
      for(const s of stands){
        s.material.color.copy(s.pigment).multiplyScalar(s===stand ? .32 : .55);
        s.material.emissiveIntensity=s.emission*.19;
      }
      const parts=rows.map(row=>makeTube(row.fiber,1.30));
      const geo=mergeGeometries(parts);parts.forEach(g=>g.dispose());
      highlight.depthTest=rows.length!==1;highlight.depthWrite=false;
      emphasis=new T.Mesh(geo,highlight);emphasis.renderOrder=1;emphasis.scale.z=stand.art.depth||1;stand.group.add(emphasis);
    }
    draw();
  }
  function controls(entries) {
    for(const entry of entries) {
      const s=byBranch.get(entry.branch||model.branch);
      if(!s)continue;
      const rows=[...s.records.values()].filter(row=>belongs(entry,row) && (entry.kind==='area'||lastPapers.has(row.record.id)));
      const rep=representative(rows);
      if(!rep)continue;
      const node=svgElement('g',{class:'wt-entry forest-control',role:'button',tabindex:0,'aria-label':entry.name,'data-key':entry.key,'data-limb':entry.key});
      const title=svgElement('title');title.textContent=entry.name;
      const path=svgElement('path',{class:'wt-hit'}),leader=svgElement('path',{class:'wt-leader'}),dot=svgElement('circle',{r:2.6}),label=svgElement('text',{class:'wt-label'});
      const pad=svgElement('rect',{class:'wt-label-hit',height:31,rx:3});
      node.append(title,path,leader,dot,pad,label);layer.append(node);
      const name=entry.paper?.name || entry.name;
      label.textContent=name.length>42?name.slice(0,40)+'…':name;
      const pointAt=entry.kind==='area'?.85:entry.kind==='topic'?Math.min(.93,.67+.1*entry.path.length):1;
      labels.push({node,path,leader,dot,pad,label,stand:s,rows,rep,entry,pointAt});
      const preview=()=>{trace(entry.key);callbacks.preview(entry);};
      node.addEventListener('pointerenter',preview);node.addEventListener('focus',preview);
      const leave=()=>{trace('');callbacks.preview(null);};
      node.addEventListener('pointerleave',leave);node.addEventListener('blur',leave);
      node.addEventListener('click',entry.open);
      node.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();entry.open();}});
    }
  }
  function platePose(s) {return {cx:4,cy:0,scale:w/18,aspect:1,angle:-s.bearing,grove:0};}
  function targetPose(orbit) {
    if(plateMode)return platePose(activeStand);
    if(!model.branch) {
      // Keep the whole crown and room for type throughout a complete turn.
      let extentX=1,extentY=1;
      for(const stand of stands){
        const c=Math.cos(stand.bearing+orbit),s=Math.sin(stand.bearing+orbit);
        for(const p of stand.outline||[]){
          const local=groveRoot(p[0],p[1],p[2]*(stand.art.depth||1),projections);
          const x=local.x+groveSpacing,y=local.y*Math.cos(stand.roll)-local.z*Math.sin(stand.roll);
          extentX=Math.max(extentX,Math.abs(c*x-s*y));
          extentY=Math.max(extentY,Math.abs(s*x+c*y));
        }
      }
      const sy=(h*.5-(h<460?24:34))/extentY;
      const sx=(w*.5-Math.min(96,w*.064))/extentX;
      return {cx:0,cy:0,scale:Math.min(sy,sx),aspect:Math.min(1.62,Math.max(1,sx/sy)),angle:orbit,grove:1};
    }
    const s=activeStand, box=s.bounds.clone();
    if(scopeMembers.length && (model.path.length || model.shelf || model.paper)) {
      box.makeEmpty();
      for(const row of scopeMembers) {
        const pts=row.fiber.points, start=Math.floor(pts.length*(model.paper?.46:.42+Math.min(.29,.11*model.path.length)));
        for(const p of pts.slice(start))box.expandByPoint(point(p));
      }
      box.expandByScalar(.30);
    }
    const size=box.getSize(new T.Vector3()),center=box.getCenter(new T.Vector3());
    let scale=Math.min(w*(model.paper?.85:.79)/Math.max(1.8,size.x),h*((model.paper || model.path.length) ? .74 : .86)/Math.max(1.55,size.y));
    return {cx:center.x+.04*size.x,cy:center.y,scale,aspect:1,angle:-s.bearing,grove:0};
  }
  function arrange() {
    if(!pose || !layer)return;
    root.scale.set(pose.scale*pose.aspect*zoom,pose.scale*zoom,pose.scale*zoom);
    root.position.set(-pose.cx*root.scale.x+panX,-pose.cy*root.scale.y-panY,0);
    for(const s of stands){
      const a=s.bearing+pose.angle;
      s.group.rotation.z=a;
      s.group.rotation.x=s.roll*pose.grove;
      s.group.position.set(Math.cos(a)*groveSpacing*pose.grove,Math.sin(a)*groveSpacing*pose.grove,0);
      if(s.body.morphTargetInfluences)s.body.morphTargetInfluences[0]=pose.grove;
      if(s.delta)s.delta.morphTargetInfluences[0]=pose.grove;
    }
    root.updateMatrixWorld(true);
    const candidates=[];
    for(const l of labels){
      let pts=l.rep.fiber.points,idx=Math.round((pts.length-1)*l.pointAt);
      let spot=project(l.stand,pts[idx]);
      const bearing=l.stand.bearing+pose.angle;
      const right=model.branch?spot.x>w*.53:Math.cos(bearing)>=0;
      if(!model.branch){
        const targetY=h/2-Math.sin(bearing)*h*.38*zoom+panY;
        let best=-Infinity;
        for(const site of l.stand.flanks){
          const q=project(l.stand,site.p);
          const score=(right?q.x:-q.x)-1.85*Math.abs(q.y-targetY);
          if(score>best){best=score;spot=q;pts=site.row.fiber.points;idx=site.index;}
        }
      }
      const hitpath=pts.slice(Math.max(0,idx-(model.branch?6:20)),idx+1).map((p,i)=>{const q=project(l.stand,p);return (i?'L':'M')+q.x.toFixed(1)+' '+q.y.toFixed(1);}).join('');
      l.path.setAttribute('d',hitpath);
      if(l.textWidth===undefined){
        const budget=model.branch?w*.41:w*.47;
        const title=l.label.textContent;
        let end=title.length;
        while(end>2 && l.label.getComputedTextLength()>budget){
          end-=2;l.label.textContent=title.slice(0,end)+'…';
        }
        l.textWidth=l.label.getComputedTextLength();
      }
      const width=Math.max(24,l.textWidth);
      const y=model.branch?spot.y:spot.y-24*Math.sin(bearing);
      const margin=Math.max(12,Math.min(30,w*.026));
      let labelX=right?w-margin:margin;
      if(!model.branch){
        let edge=spot.x;
        for(const p of l.stand.outline){
          const q=project(l.stand,p);
          if(Math.abs(q.y-y)<Math.max(24,h*.055))edge=right?Math.max(edge,q.x):Math.min(edge,q.x);
        }
        labelX=right?Math.min(w-12,edge+width+margin):Math.max(12,edge-width-margin);
      }
      candidates.push({l,spot,right,width,x:labelX,y:Math.min(h-35,Math.max(29,y))});
    }
    for(const right of [false,true]){
      const col=candidates.filter(c=>c.right===right).sort((a,b)=>a.y-b.y);
      for(let i=1;i<col.length;i++)col[i].y=Math.max(col[i].y,col[i-1].y+32);
      for(let i=col.length-1;i>=0;i--)col[i].y=Math.min(col[i].y,i===col.length-1?h-30:col[i+1].y-32);
    }
    for(const {l,spot:rightAt,right,width,x,y} of candidates){
      const origin={x:rightAt.x,y:rightAt.y};
      l.label.setAttribute('x',x);l.label.setAttribute('y',y-5);l.label.setAttribute('text-anchor',right?'end':'start');
      const left=right?x-width:x;
      l.pad.setAttribute('x',left-5);l.pad.setAttribute('y',y-27);l.pad.setAttribute('width',width+10);
      l.leader.setAttribute('d',`M${origin.x} ${origin.y} L${right?left-6:left+width+6} ${y+1} H${x}`);
      l.dot.setAttribute('cx',origin.x);l.dot.setAttribute('cy',origin.y);
    }
    if(homeCore){
      const radius=Math.max(w<640?37:53,Math.min(w,h)*.083)*zoom;
      homeCore.group.style.display=pose.grove>.001?'':'none';
      homeCore.group.setAttribute('opacity',T.MathUtils.smoothstep(pose.grove,.35,.92));
      homeCore.group.setAttribute('transform',`translate(${w/2+root.position.x} ${h/2-root.position.y})`);
      homeCore.face.setAttribute('transform',`scale(${radius/50})`);
      homeCore.type.setAttribute('transform',`scale(${T.MathUtils.clamp(radius/zoom/50,.92,1.24)*Math.sqrt(zoom)})`);
    }
    for(const tip of catalogTips){const q=project(activeStand,tip.row.fiber.points.at(-1));tip.node.setAttribute('cx',q.x);tip.node.setAttribute('cy',q.y);}
  }
  function draw(){
    if(disposed || document.hidden || !w || !h)return;
    renderer.info.reset();
    if(bloom && plateMode!=='clay' && plateMode!=='unlit-veins')bloom.render(scene,camera);
    else renderer.render(scene,camera);
  }
  function cancel(){cancelAnimationFrame(frame);cancelAnimationFrame(flight);frame=flight=0;}
  function move(target,animate) {
    cancel();const from=pose,begin=performance.now();
    const diff=from?Math.atan2(Math.sin(target.angle-from.angle),Math.cos(target.angle-from.angle)):0;
    const tick=now=>{
      if(disposed)return;
      const t=animate && from && !reduced.matches && !document.hidden ? Math.min(1,(now-begin)/490):1;
      const f=t*t*(3-2*t);
      pose=t===1?target:{cx:lerp(from.cx,target.cx,f),cy:lerp(from.cy,target.cy,f),scale:lerp(from.scale,target.scale,f),aspect:lerp(from.aspect,target.aspect,f),angle:from.angle+diff*f,grove:lerp(from.grove,target.grove,f)};
      for(const s of stands)s.group.visible=s.records.size>0 && (!model.branch || s===activeStand || t<1);
      arrange();draw();if(t<1)frame=requestAnimationFrame(tick);
    };
    tick(begin);
  }
  function zoomTo(value,x,y){zoom=value;panX=x;panY=y;arrange();draw();}
  function show(next,svgLayer,width,height,api) {
    cancel();clearTrace();selected=null;labels=[];catalogTips=[];homeCore=null;
    const previous=model;model=next;layer=svgLayer;callbacks=api;plateMode='';
    updateData(api.papers,api.catalog);
    activeStand=byBranch.get(next.branch);
    if(next.branch && !activeStand)return false;
    w=width;h=height;renderer.setSize(w,h,false);
    const shadowExtent=Math.max(w,h)*.64;
    Object.assign(key.shadow.camera,{left:-shadowExtent,right:shadowExtent,top:shadowExtent,bottom:-shadowExtent});
    key.shadow.camera.updateProjectionMatrix();
    camera.left=-w/2;camera.right=w/2;camera.top=h/2;camera.bottom=-h/2;camera.updateProjectionMatrix();
    if(canvas.parentNode!==host)host.prepend(canvas);
    zoom=1;panX=panY=0;
    scopeMembers=activeStand?[...activeStand.records.values()].filter(r=>next.paper?r.record.id===next.paper.id:
      next.path.every((k,i)=>r.record.topicPath[i]===k) && (!next.shelf || next.shelf==='years' || r.record.year===next.shelf)):[];
    if(!next.paper)controls(next.level.entries);
    if(!next.paper){
      homeCore=catalogSeal(api.totalLabel,api.catalogCaption);
      homeCore.group.classList.toggle('forest-core',!next.branch);
      if(next.branch)homeCore.group.setAttribute('aria-hidden','true');
      layer.append(homeCore.group);
    }
    if(!next.branch) {
      layer.layoutOrbit=()=>move(targetPose(api.orbit()),false);
    } else if(!next.paper && !next.path.length && !next.shelf){
      // Catalog-only papers have no reviewed atlas entry. Their tips open the catalog record.
      for(const row of activeStand.records.values())if(!api.papers.has(row.record.id)){
        const node=svgElement('circle',{class:'wt-catalog-tip',r:5,'data-paper':row.record.id,role:'link','aria-label':row.paper.title});
        const title=svgElement('title');title.textContent=row.paper.title;node.append(title);layer.prepend(node);
        node.addEventListener('click',()=>api.catalogOpen(row.record.id));node.addEventListener('pointerenter',()=>trace(row.record.id));node.addEventListener('pointerleave',()=>trace(''));
        catalogTips.push({node,row});
      }
    }
    canvas.hidden=false;move(targetPose(api.orbit()),previous && previous.key!==model.key);trace('');
    return true;
  }
  function toPaper(id,open) {
    if(!labels.some(l=>l.entry.paper?.id===id)||reduced.matches)return false;
    cancel();trace(id);
    const start=performance.now(),row=activeStand.records.get(id),end=row.fiber.points.at(-1),from={...pose};
    function tick(now){
      const t=Math.min(1,(now-start)/290),f=t*t*(3-2*t);
      pose={...from,cx:lerp(from.cx,end[0],f*.36),cy:lerp(from.cy,end[1],f*.36),scale:from.scale*(1+.15*f)};
      arrange();draw();if(t<1)flight=requestAnimationFrame(tick);else open();
    }
    flight=requestAnimationFrame(tick);return true;
  }
  function plate(form,mode) {
    activeStand=stands.find(s=>s.art.form===form);if(!activeStand)return;
    clearTrace();plateMode=mode;
    clay.map=activeStand.material.map;clay.alphaTest=activeStand.material.alphaTest;clay.alphaToCoverage=true;
    clay.side=T.DoubleSide;clay.needsUpdate=true;
    layer.style.visibility='hidden';
    stands.forEach(s=>{
      s.group.visible=s===activeStand;
      s.body.material=mode==='clay'?clay:s.material;
      s.material.emissiveIntensity=mode==='unlit-veins'?0:s.emission;
    });
    pose=platePose(activeStand);arrange();draw();
  }
  const caster=new T.Raycaster();
  let veinMask;
  function hitsFibre(hit){
    if(!hit.uv1 || !hit.object.material.map)return true;
    if(!veinMask){
      const img=hit.object.material.map.image,mask=document.createElement('canvas');
      mask.width=Math.ceil(img.width/4);mask.height=Math.ceil(img.height/4);
      const ctx=mask.getContext('2d');ctx.drawImage(img,0,0,mask.width,mask.height);
      veinMask=ctx.getImageData(0,0,mask.width,mask.height);
    }
    const x=Math.min(veinMask.width-1,Math.floor(hit.uv1.x*veinMask.width));
    const y=Math.min(veinMask.height-1,Math.floor(hit.uv1.y*veinMask.height));
    return veinMask.data[(y*veinMask.width+x)*4+3]>=255*hit.object.material.alphaTest;
  }
  function pickBody(event){
    if(!model || model.branch || event.target.closest('[role="button"],button,.wt-core') || !event.target.closest('.forest-map'))return;
    const rect=canvas.getBoundingClientRect();
    caster.setFromCamera(new T.Vector2((event.clientX-rect.left)*2/rect.width-1,1-(event.clientY-rect.top)*2/rect.height),camera);
    const hits=caster.intersectObjects(labels.flatMap(l=>[l.stand.body,l.stand.delta].filter(Boolean)),false);
    const hit=hits.find(hitsFibre);
    if(hit)labels.find(l=>l.stand.body===hit.object || l.stand.delta===hit.object)?.entry.open();
  }
  host.addEventListener('click',pickBody);
  const visible=()=>{if(!document.hidden){arrange();draw();}};
  document.addEventListener('visibilitychange',visible);
  function dispose(){
    disposed=true;cancel();clearTrace();canvas.remove();host.removeEventListener("click",pickBody);key.shadow.dispose();bloom?.dispose();
    document.removeEventListener('visibilitychange',visible);canvas.removeEventListener('webglcontextlost',contextLost);
    const resources=new Set([clay,highlight]);
    for(const s of stands){cancelAnimationFrame(s.growth);if(s.delta)resources.add(s.delta.geometry);resources.add(s.original);resources.add(s.body.geometry);resources.add(s.material);for(const value of Object.values(s.material))if(value?.isTexture)resources.add(value);}
    for(const res of resources)res.dispose();
    renderer.dispose();renderer.forceContextLoss();
  }
  return {show,trace,zoomTo,toPaper,cancel,dispose,plate,canvas,
    stats:()=>({calls:renderer.info.render.calls,triangles:renderer.info.render.triangles,geometries:renderer.info.memory.geometries,textures:renderer.info.memory.textures,pixelRatio:renderer.getPixelRatio(),fibers:stands.reduce((n,s)=>n+s.records.size,0)}),
    anchor:(branch,id)=>byBranch.get(branch)?.records.get(id)?.fiber.points.at(-1)?.slice()};
}

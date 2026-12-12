import {el, icon} from './ui.js';
import {blockCenter, districtGround, drawStreetConnections, drawEntryWalk, streetPaper, districtVerges, drawVerge} from './district-ground.js';
import {mountDistrictLocator} from './district-locator.js';
import {createDistrictPainter} from './district-paint.js';
import {entrances} from './district-entrances.js';

const terrainBounds = [-180, -120, 1680, 960];
const paperSize = paper => {
  const p = paper.placement;
  const aspect = p.size[0] / p.size[1];
  return Math.min(10.9, 12.5 * aspect) * (entrances[p.assetId]?.[4] ?? 1);
};
// A printed stipple overlays the district sheet at street scale, retaining its world-space registration.
function paperGrain(c) {
  const tile=document.createElement('canvas');tile.width=384;tile.height=384;
  const g=tile.getContext('2d'),px=g.createImageData(384,384);
  let seed=8249;
  const rand=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296);
  for(let i=0;i<px.data.length;i+=4){
    const light=rand()>.47;
    px.data.set(light?[248,242,214,Math.floor(rand()*41)]:[110,108,77,Math.floor(rand()*22)],i);
  }
  g.putImageData(px,0,0);
  for(let i=0;i<550;i++){
    const x=rand()*384,y=rand()*384;
    g.beginPath();g.moveTo(x,y);g.lineTo(x+1+rand()*6,y-rand()*1.8);
    g.strokeStyle='#898e7029';g.lineWidth=.5;g.stroke();
  }
  const pat=c.createPattern(tile,'repeat');pat.setTransform(new DOMMatrix().scale(.125));
  return pat;
}


function button(className, text, action, label) {
  const b = el('button', className, text);
  b.type = 'button';
  if (label) b.setAttribute('aria-label', label);
  b.onclick = action;
  return b;
}

// The canal follows the reserved space between two rows of blocks. Each bridge follows
// a north/south lane across the water and rejoins it at both ends.
function watercourse(c,domain,page,blocks,reflect) {
  const y0=domain.y+page*940+16.2;
  const bankY=x=>y0+(x-domain.x)/15+.24*Math.sin((x-domain.x)/20);
  const centers=blocks.map(blockCenter),left=Math.min(...centers.map(p=>p.x))-49,right=Math.max(...centers.map(p=>p.x))+48;
  const canal=new Path2D();
  for(let x=left;x<=right+1;x+=1)x===left?canal.moveTo(x,bankY(x)):canal.lineTo(x,bankY(x));
  for(const [color,width] of [['#98927b',4.5],['#d9cdb4',4.17],['#a39980',3.53],['#71938a',3.14],['#8aa89b',2.7]]) {
    c.strokeStyle=color;c.lineWidth=width;c.stroke(canal);
  }
  // Project the nearest bank into the water before painting ripples and bridge decks.
  const water=new Path2D();
  water.moveTo(left,bankY(left)-1.52);
  for(let x=left+1;x<=right;x++)water.lineTo(x,bankY(x)-1.52);
  for(let x=right;x>=left;x--)water.lineTo(x,bankY(x)+1.52);
  water.closePath();
  c.save();c.clip(water);reflect(bankY);c.restore();
  // Individually drawn coping stones, water reflections and reeds stay aligned at any zoom.
  c.lineWidth=.065;c.strokeStyle='#9e947b';c.beginPath();
  for(let x=left+1;x<right;x+=1.17){
    const y=bankY(x);c.moveTo(x,y-2.03);c.lineTo(x-.13,y-1.65);
    c.moveTo(x+.31,y+2.02);c.lineTo(x+.17,y+1.66);
  }
  c.stroke();
  for(let x=left+.4;x<right-2;x+=1.06){
    const y=bankY(x)+Math.sin(x*5.43)*1.2;
    c.beginPath();c.moveTo(x,y);c.quadraticCurveTo(x+.5,y-.06,x+1.05,y+.03);
    c.strokeStyle=x%2>1?'#7f9e9980':'#e1dfc180';c.stroke();
  }
  const nearby=new Set(centers.map(p=>p.x.toFixed(1)+','+p.y.toFixed(1)));
  for (const center of centers){
    const {x,y}=center;
    if(!nearby.has((x+12).toFixed(1)+','+(y+31).toFixed(1)))continue;
    const bx=x+20.2, by=bankY(bx);
    if(by<y+14 || by>y+20)continue;
    c.save();c.translate(bx,by);c.rotate(-.20);
    c.fillStyle='#8b8975';c.fillRect(-1.15,-3.3,2.43,6.76);
    c.fillStyle='#e1d4b6';c.fillRect(-1.03,-3.34,2.06,6.6);
    for(let v=-3.1;v<3.35;v+=.48){c.fillStyle='#b7a98d';c.fillRect(-.99,v,1.98,.06);}
    for(const side of [-1.1,.94]){
      c.fillStyle='#aba189';c.fillRect(side,-3.29,.18,6.54);
      c.fillStyle='#e5d9bc';c.fillRect(side,-3.36,.12,6.53);
      for(const end of [-3.36,3.1]){c.fillStyle='#ada286';c.fillRect(side-.06,end,.35,.34);}
    }
    c.restore();
  }
}
export function renderDistrict(ctx, domain) {
  const {root, world, t, state} = ctx;
  const papers = world.papers.filter(p => p.placement?.domainId === domain.id);
  const byId = new Map(papers.map(p => [p.id,p]));
  const domains = new Map([[domain.id,domain]]);
  if (!papers.length) {
    const empty = el('section','city-empty');
    empty.append(el('h1','',t('尚无论文建筑','No paper buildings yet')),
      el('p','',t('当前资料范围内没有可定位的论文。','This collection currently has no papers to locate.')),
      button('city-button',t('查看论文库','Browse the library'),()=>ctx.go('library')),
      button('city-button',t('回研究地图','Return to atlas'),()=>ctx.go('map','',state.atlasEntry || {})));
    root.append(empty);return;
  }
  const subdistricts = new Map();
  for (const paper of [...papers].sort((a,b)=>a.placement.block-b.placement.block || a.placement.lot-b.placement.lot)) {
    const [first,second] = paper.topicPath || [];
    if (!second || paper.placement.districtId!==first.key) continue;
    const key=paper.placement.domainId+'/'+first.key;
    if(!subdistricts.has(key))subdistricts.set(key,new Map());
    const branch=subdistricts.get(key);
    if(!branch.has(second.key))branch.set(second.key,{id:second.key,label:second.label,x:paper.placement.x,y:paper.placement.y,count:0});
    branch.get(second.key).count++;
  }
  const city = el('section','town-atlas');
  const aside = el('aside','town-directory'), stage = el('div','town-stage');
  stage.tabIndex = 0; stage.setAttribute('aria-label',t('研究城镇地图，可用方向键平移、加减键缩放','Research map. Arrow keys pan, plus and minus zoom'));
  const canvas = el('canvas','town-map-surface');
  canvas.setAttribute('aria-hidden','true');
  const layers = el('div','town-objects');
  const compass = el('div','town-compass');
  compass.setAttribute('aria-label',t('北','North'));
  compass.innerHTML='<span>N</span><i></i>';
  const toolBar = el('div','town-tools');
  const fit = button('town-fit',t('适应街区','Fit'),()=>fitDistrict());
  toolBar.append(button('town-zoom','−',()=>zoomBy(1/1.5),t('缩小','Zoom out')),
    button('town-zoom','+',()=>zoomBy(1.5),t('放大','Zoom in')),fit);
  const mini = el('button','town-mini'); mini.type='button'; mini.title=t('点击缩略图定位','Click the inset map to move');
  mini.setAttribute('aria-label',mini.title);
  const miniCanvas=el('canvas'); mini.append(miniCanvas);
  const hint=el('div','town-hint');
  const scale=el('div','town-scale');
  const tip=el('div','town-tooltip'); tip.hidden=true;
  const coverage=el('div','town-coverage');
  const selection=button('town-selection','',()=>{if(state.selected)ctx.go('paper',state.selected);});
  selection.hidden=true;
  stage.append(canvas,layers,compass,hint,scale,mini,toolBar,tip,selection);
  city.append(aside,stage);root.append(city);
  const images = new Map(), c=canvas.getContext('2d'),grain=paperGrain(c);
  const blocks = new Map(), occupiedLots=new Map();
  for (const paper of papers) {
    const p=paper.placement, key=p.domainId+'/'+p.block;
    occupiedLots.set(key,(occupiedLots.get(key)||0) | (1<<p.lot));
    if (!blocks.has(key) || p.lot < blocks.get(key).lot) blocks.set(key,p);
  }
  for (const p of world.mapLayout?.blocks || []) {
    if (p.domainId===domain.id) blocks.set(p.domainId+'/'+p.block,p);
  }
  const sheets = new Map();
  for (const block of blocks.values()) {
    const sheetId=Math.floor(block.block/25);
    if(!sheets.has(sheetId)) sheets.set(sheetId,{blocks:[],papers:[]});
    sheets.get(sheetId).blocks.push(block);
  }
  for (const p of papers) sheets.get(Math.floor(p.placement.block/25)).papers.push(p);
  const sheetIds = [...sheets.keys()].sort((a,b)=>a-b);
  for(const sheet of sheets.values()){
    const centers=sheet.blocks.map(blockCenter);
    sheet.bounds={
      l:Math.min(...centers.map(p=>p.x))-37,r:Math.max(...centers.map(p=>p.x))+37,
      t:Math.min(...centers.map(p=>p.y))-23,b:Math.max(...centers.map(p=>p.y))+23
    };
  }
  for(const sheet of sheets.values()) {
    sheet.verges=districtVerges(sheet.blocks,occupiedLots,domain);
    sheet.buildings=sheet.papers.map(p=>{
      const pl=p.placement,ww=paperSize(p),hh=ww*pl.size[1]/pl.size[0];
      const px=pl.x-ww*pl.anchor[0],py=pl.y-hh*pl.anchor[1];
      return {p,pl,ww,hh,px,py,depth:py+hh};
    }).sort((a,b)=>a.depth-b.depth || a.p.id.localeCompare(b.p.id));
  }
  const terrain=new Image();
  const drawGround=districtGround();
  const paintBuilding=createDistrictPainter();
  let basePaper=null;
  const sheetControl = el('select','town-sheet-control');
  sheetControl.setAttribute('aria-label', t('街区图幅','District map sheet'));
  for (const [index,id] of sheetIds.entries()){
    const option=el('option','',t('街区图幅 ','District sheet ')+(index+1)+' / '+sheetIds.length);
    option.value=String(id);sheetControl.append(option);
  }
  if(sheetIds.length>1)stage.append(sheetControl);
  mountDistrictLocator(ctx,domain,stage,mini,sheetControl);
  let w=1,h=1,dpr=1,frame=0,disposed=false,mounted=false,drag=null,dragged=false,lastSidebar='',focusPaper='';
  let typical=1;
  function sheetId(){
    const fromCamera=Math.round(((state.viewport?.y ?? domain.y)-domain.y)/940);
    return sheets.has(fromCamera)?fromCamera:sheetIds[0];
  }
  function bounds() { return sheets.get(sheetId()).bounds; }
  function fitScale(b){
    return Math.min(w/(b.r-b.l),h/(b.b-b.t));
  }
  function fitDistrict(id=sheetId()){
    const b=sheets.get(id).bounds;
    state.viewport={x:(b.l+b.r)/2,y:(b.t+b.b)/2,z:fitScale(b)};
    delete state.districtId;delete state.subdistrictId;delete state.selected;
    hideTip();updateSidebar();queue();
  }
  sheetControl.onchange=()=>fitDistrict(Number(sheetControl.value));
  function constrain(id=sheetId()){
    const b=sheets.get(id).bounds,v=state.viewport;
    const halfWidth=w/(2*v.z),halfHeight=h/(2*v.z);
    const clamp=(n,lo,hi,pad)=>hi-lo<2*pad?(lo+hi)/2:Math.max(lo+pad,Math.min(hi-pad,n));
    v.x=clamp(v.x,b.l,b.r,halfWidth*.68);
    v.y=clamp(v.y,b.t,b.b,halfHeight*.68);
  }
  function asset(url) {
    if (!images.has(url)) {
      const image=new Image();
      image.onload=queue;
      image.onerror=queue;
      image.src=url;
      images.set(url,image);
    }
    return images.get(url);
  }
  terrain.onload=queue;
  terrain.onerror=()=>{terrain.onerror=null;terrain.src='/city/assets/terrain.webp';};
  function queue() {
    if (!frame && mounted && !disposed) frame=requestAnimationFrame(draw);
  }
  function home() {
    ctx.go('map','',state.atlasEntry || {});
  }
  function center(domain,paper=null,district=null,subdistrict=null) {
    if (!domain) return;
    const at=paper?.placement || subdistrict || district || domain;
    state.domainId=domain.id;
    state.districtId=district?.id || '';
    state.subdistrictId=subdistrict?.id || '';
    state.selected=paper?.id || '';
    focusPaper=paper?.id || '';
    state.viewport={x:at.x,y:at.y+(paper?-2:2),z:paper?14:subdistrict?16:district?14.5:14.2};
    updateSidebar();queue();
  }
  function zoomBy(factor,sx=w/2,sy=h/2) {
    const vp=state.viewport,old=vp.z;
    vp.z=Math.min(18,Math.max(Math.min(typical,3),old*factor));
    vp.x+=(sx-w/2)*(1/old-1/vp.z);
    vp.y+=(sy-h/2)*(1/old-1/vp.z);
    constrain();focusPaper='';updateSidebar();queue();
  }
  const project=(x,y)=>[(x-state.viewport.x)*state.viewport.z+w/2,(y-state.viewport.y)*state.viewport.z+h/2];
  const visible=(x,y,rx=0,ry=0)=>x+rx>=0&&y+ry>=0&&x-rx<w&&y-ry<h;
  function updateSidebar() {
    const active=domains.get(state.domainId);
    const key=[active?.id,state.districtId,state.subdistrictId].join('|');
    if (key===lastSidebar && aside.childElementCount) return;
    lastSidebar=key;
    aside.replaceChildren();
    const head=el('header','town-directory-head');
    if (active) {
      head.append(button('town-back',t('← 研究地图','← Research Atlas'),home));
      head.append(el('h1','',active.label));
    }
    const heading=el('div','town-listhead');
    heading.append(el('span','',active?t('研究街区','DISTRICTS'):t('全部领域','DOMAINS')),
      el('span','',String(active?active.districts.length:domains.size).padStart(2,'0')));
    const list=el('div','town-list');
    if (active) {
      for (const dist of active.districts) {
        const b=button('town-row town-district','',()=>center(active,null,dist));
        b.toggleAttribute('data-chosen',state.districtId===dist.id);
        b.dataset.districtId=dist.id;
        b.append(el('i','town-district-pin'),el('span','town-row-name',dist.label || t('方向未细分','Unclassified district')),
          el('span','town-row-count',dist.count.toLocaleString()));
        list.append(b);
        if (state.districtId===dist.id) {
          const children=subdistricts.get(active.id+'/'+dist.id);
          for(const sub of children?.values() || []) {
            const child=button('town-row town-subdistrict','',()=>center(active,null,dist,sub));
            child.dataset.subdistrictId=sub.id;
            child.toggleAttribute('data-chosen',state.subdistrictId===sub.id);
            child.append(el('span','town-row-name',sub.label),el('span','town-row-count',String(sub.count)));
            list.append(child);
          }
        }
      }
    }
    const stats=el('div','town-stat');
    stats.append(el('strong','',(active?active.count:papers.length).toLocaleString()),el('span','',t('篇论文','papers')));
    coverage.replaceChildren(stats,el('div','town-visible'));
    aside.append(head,heading,list,coverage);
  }
  const overlays=new Map();
  function overlay(key,type,action) {
    if (!overlays.has(key)) {
      const b=button(type,'',action); overlays.set(key,b);layers.append(b);
    }
    return overlays.get(key);
  }
  function positionBox(node,x,y,width,height) {
    node.style.left=x+'px';node.style.top=y+'px';
    node.style.width=width+'px';node.style.height=height+'px';
  }
  function openPaper(p) {
    if (dragged) return;
    state.selected=p.id; ctx.go('paper',p.id);
  }
  function renderPaper(p,px,py,ww,hh,alpha=1) {
    const pl=p.placement,img=pl.assetUrl?asset(pl.assetUrl):null;
    c.globalAlpha=alpha;
    if (img?.complete && img.naturalWidth) {
      paintBuilding.body(c,img,pl,px,py,ww,hh);
    } else if (!img || img.complete) {
      c.strokeStyle='#7c6553';c.lineWidth=.5;c.strokeRect(px,py,ww,hh);
      c.fillStyle='#5e5847';c.font=Math.min(ww,hh)*.5+'px serif';c.fillText('?',pl.x-ww*.1,pl.y);
    }
    c.globalAlpha=1;
    if (p.id===state.selected || p.id===focusPaper) {
      c.save();c.strokeStyle='#a77b30';c.lineWidth=1.8/state.viewport.z;
      c.beginPath();c.ellipse(pl.x,pl.y,ww*.57,ww*.16,0,0,Math.PI*2);c.stroke();c.restore();
    }
  }
  function showTip(p,b) {
    if (drag) return;
    focusPaper=p.id;
    tip.replaceChildren(el('small','',p.branch),el('strong','',p.name || p.title),
      el('span','',p.reviewStatus==='reviewed'?t('已审读 · 单击进入论文','Reviewed · click to read'):t('目录收录 · 单击进入论文','Catalog record · click to read')));
    const sprite=images.get(p.placement.assetUrl);
    if(!p.placement.assetUrl || (sprite?.complete&&!sprite.naturalWidth))tip.append(el('small','',t('建筑渲染暂缺','Building render unavailable')));
    const rect=b.getBoundingClientRect(),rs=stage.getBoundingClientRect();
    tip.style.left=Math.max(8,Math.min(w-264,rect.x-rs.x+rect.width*.5-112))+'px';
    const y=rect.y-rs.y;
    tip.style.top=Math.max(12,Math.min(h-120,y>123?y-106:y+rect.height+4))+'px';
    tip.hidden=false;queue();
  }
  function hideTip(){if (!tip.hidden) {tip.hidden=true;focusPaper='';queue();}}
  function draw() {
    frame=0;
    if (disposed || !state.viewport) return;
    const vp=state.viewport,z=vp.z,keep=new Set();
    c.setTransform(dpr,0,0,dpr,0,0);
    c.fillStyle='#e9e2ca';c.fillRect(0,0,w,h);
    c.translate(w/2,h/2);c.scale(z,z);c.translate(-vp.x,-vp.y);
    const material=asset('/city/assets/district-street-paper.webp');
    if(!basePaper && material.naturalWidth)basePaper=streetPaper(c,material,domain);
    if(basePaper){
      c.fillStyle=basePaper;c.fillRect(vp.x-w/(2*z),vp.y-h/(2*z),w/z,h/z);
    } else if(material.complete) {
      if(!terrain.src)terrain.src='/city/assets/river-valley.webp';
      if(terrain.naturalWidth)c.drawImage(terrain,...terrainBounds);
    }
    c.lineJoin='round';c.lineCap='round';
    const sheet=sheets.get(sheetId());
    const landscape={grove:asset('/city/assets/garden-grove.webp'),
      courts:asset('/city/assets/district-courts.webp')};
    drawStreetConnections(c,sheet.blocks);
    for(const block of sheet.blocks){
      const [x,y]=project(block.x,block.y);
      if(visible(x,y,68*z,46*z))drawGround(c,block,occupiedLots.get(block.domainId+'/'+block.block)||0,landscape);
    }
    watercourse(c,domain,sheetId(),sheet.blocks,bankY=>{
      for(const {pl,px,py,ww,hh} of sheet.buildings){
        const bank=bankY(pl.x)-1.52, gap=bank-pl.y;
        if(gap<0 || gap>11 || !pl.assetUrl)continue;
        const [x,y]=project(pl.x,bank);
        if(!visible(x,y,ww*z,4*z))continue;
        const img=asset(pl.assetUrl);
        if(!img.naturalWidth)continue;
        c.save();c.globalAlpha=.24*(1-gap/12);
        c.translate(pl.x,bank+gap*.15);
        c.transform(1,.06,.06,-.49,0,0);
        c.drawImage(img,px-pl.x,py-pl.y,ww,hh);
        c.restore();
      }
    });
    for(const row of sheet.papers){
      const p=row.placement,[sx,sy]=project(p.x,p.y);
      if(visible(sx,sy,16*z,16*z))drawEntryWalk(c,p,paperSize(row),entrances[p.assetId]);
    }
    const visibleBuildings=[];
    for (const building of sheet.buildings) {
      const {p,pl,px,py,ww,hh}=building;
      const [sx,sy]=project(px,py), sw=ww*z,sh=hh*z;
      if(sx+sw<0 || sy+sh<0 || sx>w || sy>h)continue;
      const alpha=state.subdistrictId && !(p.topicPath||[]).some(t=>t.key===state.subdistrictId) ? .48 : 1;
      visibleBuildings.push({building,sx,sy,sw,sh,alpha});
      const img=pl.assetUrl && asset(pl.assetUrl);
      if(img?.naturalWidth){
        c.globalAlpha=alpha;
        paintBuilding.ground(c,img,pl,px,py,ww,hh);
      }
    }
    c.globalAlpha=1;
    const leaves=asset('/city/assets/district-verges.webp');
    let nextPlant=0;
    function paintPlantsTo(depth) {
      while(nextPlant<sheet.verges.length && sheet.verges[nextPlant].y<=depth) {
        const plant=sheet.verges[nextPlant++], [x,y]=project(plant.x,plant.y);
        if(visible(x,y,plant.width*z,plant.width*z*1.5))drawVerge(c,leaves,plant);
      }
    }
    for(const {building,sx,sy,sw,sh,alpha} of visibleBuildings) {
      const {p,pl,px,py,ww,hh,depth}=building;
      paintPlantsTo(depth);renderPaper(p,px,py,ww,hh,alpha);
      keep.add(p.id);
      const b=overlay(p.id,'town-building',()=>openPaper(p));b.dataset.paperId=p.id;
      b.setAttribute('aria-label',p.title);b.title=p.title;
      b.onpointerenter=()=>showTip(p,b);b.onpointerleave=hideTip;
      b.onfocus=()=>showTip(p,b);b.onblur=hideTip;
      b.style.zIndex=p.id===state.selected?'9999':String(10+Math.floor(sy+sh));
      if(pl.hit && !b.style.clipPath)b.style.clipPath='polygon('+pl.hit.map(([x,y])=>x+'% '+y+'%').join(',')+')';
      positionBox(b,sx,sy,sw,sh);
    }
    paintPlantsTo(Infinity);
    // The final paper impression belongs to the landscape, foliage and buildings together.
    c.save();c.globalAlpha=.72;c.fillStyle=grain;
    c.fillRect(vp.x-w/(2*z),vp.y-h/(2*z),w/z,h/z);c.restore();
    const count=visibleBuildings.length;
    {
      const d=domains.get(state.domainId), accepted=[];
      for(const district of d?.districts || []) {
        if(district.id==='_catalog' || !district.label)continue;
        const [sx,sy]=project(district.x-5,district.y-12);
        if(!visible(sx,sy,-45,-22) || accepted.some(([x,y])=>Math.abs(x-sx)<115&&Math.abs(y-sy)<28))continue;
        accepted.push([sx,sy]);
        const key='district:'+d.id+'/'+district.id;keep.add(key);
        const b=overlay(key,'town-street-label',()=>center(d,null,district));
        b.textContent=district.label;b.dataset.streetId=district.id;
        b.style.left=sx+'px';b.style.top=sy+'px';
      }
    }
    for(const [key,b] of overlays) if (!keep.has(key)) {b.remove();overlays.delete(key);}
    if (state.selected && byId.has(state.selected)) {
      const p=byId.get(state.selected),loc=p.placement,[x,y]=project(loc.x,loc.y);
      selection.hidden=!visible(x,y,8,8);
      if(selection.dataset.id!==p.id) {
        selection.dataset.id=p.id;
        selection.replaceChildren(el('small','',t('已定位建筑','Located building')),
          el('strong','',p.name||p.title),el('span','',t('打开论文 ↗','Open paper ↗')));
      }
    } else selection.hidden=true;
    const shown=coverage.querySelector('.town-visible');
    if(shown) shown.textContent=t('当前视口 '+count+' 栋论文建筑',count+' paper buildings in view');
    hint.replaceChildren(icon('target'),el('span','',t('单击建筑阅读论文','Click a building to read the paper')));
    scale.textContent=String(Math.round(z/typical*100))+'%';
    drawMini();
  }
  function drawMini() {
    const rect=mini.getBoundingClientRect(),mw=rect.width-8,mh=rect.height-8;
    if(mw<1 || mh<1) return;
    const size=2;
    if(miniCanvas.width!==Math.round(mw*size)||miniCanvas.height!==Math.round(mh*size)){
      miniCanvas.width=Math.round(mw*size);miniCanvas.height=Math.round(mh*size);
    }
    const g=miniCanvas.getContext('2d'),sheet=sheets.get(sheetId()),b=sheet.bounds;
    const x=val=>(val-b.l)/(b.r-b.l)*mw,y=val=>(val-b.t)/(b.b-b.t)*mh;
    g.setTransform(size,0,0,size,0,0);
    g.fillStyle='#eee8d4';g.fillRect(0,0,mw,mh);
    g.save();g.scale(mw/(b.r-b.l),mh/(b.b-b.t));g.translate(-b.l,-b.t);
    drawStreetConnections(g,sheet.blocks);
    for(const block of sheet.blocks){
      const {x,y}=blockCenter(block);g.save();
      g.transform(1,.125,-3/7,1,x,y);
      g.fillStyle='#cabf9e';g.fillRect(-24,-10,48,21);
      g.restore();
    }
    g.restore();
    for(const paper of sheet.papers){
      const p=paper.placement;
      g.fillStyle=paper.id===state.selected?'#934d26':domain.color;
      g.fillRect(x(p.x)-.65,y(p.y)-.5,1.3,1);
    }
    g.strokeStyle='#805027';g.lineWidth=1.2;
    const v=state.viewport,left=Math.max(.75,x(v.x-w/2/v.z)),top=Math.max(.75,y(v.y-h/2/v.z));
    g.strokeRect(left,top,Math.max(1,Math.min(mw-.75,x(v.x+w/2/v.z))-left),Math.max(1,Math.min(mh-.75,y(v.y+h/2/v.z))-top));
    sheetControl.value=String(sheetId());
  }
  mini.onclick=e=>{
    const r=miniCanvas.getBoundingClientRect(),b=bounds(),v=state.viewport;
    // Keyboard activation recenters instead of using screen coordinates 0,0.
    const u=e.detail===0?.5:(e.clientX-r.left)/r.width;
    const t=e.detail===0?.5:(e.clientY-r.top)/r.height;
    v.x=b.l+u*(b.r-b.l);v.y=b.t+t*(b.b-b.t);
    constrain();hideTip();queue();
  };
  stage.addEventListener('wheel',e=>{
    e.preventDefault();hideTip();
    const rect=stage.getBoundingClientRect();
    zoomBy(Math.exp(-Math.max(-400,Math.min(400,e.deltaY))*.0018),e.clientX-rect.left,e.clientY-rect.top);
  },{passive:false});
  stage.onpointerdown=e=>{
    if(e.button!==0 || e.target.closest('.town-tools,.town-mini,.town-hint,.town-sheet-control')) return;
    dragged=false;drag={ox:e.clientX,oy:e.clientY,x:state.viewport.x,y:state.viewport.y,id:e.pointerId,sheet:sheetId()};
  };
  stage.onpointermove=e=>{
    if(!drag || e.pointerId!==drag.id)return;
    const dx=e.clientX-drag.ox,dy=e.clientY-drag.oy;
    if(!dragged && Math.hypot(dx,dy)<4)return;
    if(!dragged) {stage.setPointerCapture(e.pointerId);stage.classList.add('is-dragging');hideTip();}
    dragged=true;state.viewport.x=drag.x-dx/state.viewport.z;state.viewport.y=drag.y-dy/state.viewport.z;
    constrain(drag.sheet);
    queue();
  };
  function stopDrag(e) {
    if(!drag)return;
    const wasDragging=dragged;drag=null;
    if(wasDragging)setTimeout(()=>{dragged=false;},0);
    if(stage.hasPointerCapture(e.pointerId))stage.releasePointerCapture(e.pointerId);
    stage.classList.remove('is-dragging');
    if(wasDragging){hideTip();queue();}
  }
  stage.onpointerup=stopDrag;stage.onpointercancel=stopDrag;
  stage.onkeydown=e=>{
    if(e.target!==stage)return;
    const delta=64/state.viewport.z;
    const moves={ArrowLeft:[-delta,0],ArrowRight:[delta,0],ArrowUp:[0,-delta],ArrowDown:[0,delta]};
    if(moves[e.key]){e.preventDefault();state.viewport.x+=moves[e.key][0];state.viewport.y+=moves[e.key][1];constrain();queue();}
    else if(e.key==='+'||e.key==='=')zoomBy(1.5);
    else if(e.key==='-')zoomBy(1/1.5);
    else if(e.key==='Home'){e.preventDefault();home();}
  };
  ctx.onMount(()=>{
    mounted=true;
    function resize(){
      const r=stage.getBoundingClientRect();w=r.width;h=r.height;dpr=Math.min(2,window.devicePixelRatio||1);
      if(!w||!h)return;
      canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
      typical=fitScale(bounds());
      if(!state.viewport)center(domain);
      queue();
    }
    resize();
    const requested=byId.get(state.locatePaperId || state.locate);
    delete state.locatePaperId;delete state.locate;
    if(requested)center(domains.get(requested.placement.domainId),requested);
    else if(!state.domainId)center(domain);
    else updateSidebar();
    const ro=new ResizeObserver(resize);ro.observe(stage);
    return ()=>{disposed=true;ro.disconnect();cancelAnimationFrame(frame);terrain.onload=null;};
  });
}

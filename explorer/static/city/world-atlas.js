import {el} from './ui.js';

const svgNS = 'http://www.w3.org/2000/svg';
const limit = (v, min, max) => Math.min(max, Math.max(min, v));
const freshCamera = (wholeSheet = false) => ({x: .5, y: .5, zoom: 1, wholeSheet});

function button(className, label, run) {
  const b = el('button', className, label);
  b.type = 'button';
  b.addEventListener('click', run);
  return b;
}

function svg(tag, attrs) {
  const node = document.createElementNS(svgNS, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}

function areaTitle(label, lang) {
  if (lang !== 'en') return label;
  return label.replace(/\b[a-z]+/g, (word, i) =>
    i && ['and','of','the','in','for','to'].includes(word) ? word : word[0].toUpperCase() + word.slice(1));
}

export async function renderAtlas(ctx) {
  const {root, state, world, t, lang} = ctx;
  let sheets = [];
  try {
    sheets = await ctx.api('/city/atlas-sheets.json');
  } catch (error) {
    if (ctx.signal.aborted) throw error;
    // The paper catalog remains browsable if an atlas sheet has not been installed.
  }
  const members = new Map(world.domains.map(d => [d.id,d]));
  sheets = sheets.filter(sheet => sheet.slots.some(slot => members.has(slot.domainId)));
  let sheet = sheets.find(s => s.id === state.atlasSheet) || sheets[0];
  if (sheet) state.atlasSheet = sheet.id;
  state.atlasCamera ||= freshCamera();
  const domainSheet = new Map();
  const domainCaption = new Map();
  for (const s of sheets) for (const slot of s.slots) {
    domainSheet.set(slot.domainId, s.id);
    if (slot.names?.[lang]) domainCaption.set(slot.domainId, slot.names[lang]);
  }

  const atlas = el('section','world-atlas');
  const directory = el('aside','atlas-directory');
  directory.setAttribute('aria-label',t('研究领域','Research areas'));
  const title = el('h2','',t('研究领域','Research Areas'));
  const rows = el('div','atlas-areas');
  const foot = el('p','atlas-footnote');
  const number = new Intl.NumberFormat(lang);
  const total = number.format(world.coverage.total), reviewed = number.format(world.coverage.reviewed);
  const catalogSummary = [t(total+' 篇论文 · '+reviewed+' 篇已审读',total+' papers · '+reviewed+' reviewed'),
    world.version ? 'v'+world.version : ''].filter(Boolean).join(' · ');
  foot.textContent = catalogSummary;
  const stage = el('section','world-scape');
  stage.tabIndex = 0;
  stage.setAttribute('aria-label',t('研究地图。方向键平移，加减键缩放，Home 复位。','Research atlas. Arrow keys pan, plus or minus zoom, Home fits the map.'));
  const heading = el('h1','atlas-heading',t('研究地图','Research Atlas'));
  const sheetLayer = el('div','atlas-sheet');
  const art = el('img','atlas-art');
  art.alt = ''; art.draggable = false;
  const overlay = svg('svg', {class:'atlas-geography',viewBox:'0 0 1000 1000',preserveAspectRatio:'none','aria-hidden':'true'});
  const captionLayer = el('div','atlas-captions');
  sheetLayer.append(art,overlay,captionLayer);
  const dock = el('div','atlas-dock');
  const inset = button('atlas-inset','',e => {
    if (e.detail !== 0) return; // Pointer input uses the position inside the inset.
    fit();
  });
  inset.setAttribute('aria-label',t('缩略图定位。键盘激活可适配全图。','Recenter using the inset map. Activate with the keyboard to fit the atlas.'));
  const insetArt = el('img'); insetArt.alt=''; insetArt.draggable=false;
  const frame = el('i','atlas-inset-frame');
  const miniature = el('span','atlas-miniature'); miniature.append(insetArt,frame); inset.append(miniature);
  const zoomTools = el('div','atlas-zoom-tools');
  const more = button('','+',()=>zoomBy(1.35)); more.setAttribute('aria-label',t('放大地图','Zoom in'));
  const less = button('','−',()=>zoomBy(1/1.35)); less.setAttribute('aria-label',t('缩小地图','Zoom out'));
  const reset = button('atlas-fit',t('全图','Fit'),fit);
  zoomTools.append(more,less,reset); dock.append(inset,zoomTools);
  const unavailable = el('div','atlas-unavailable');
  unavailable.setAttribute('role','status');
  unavailable.append(el('p','',t('地图插画暂不可用，仍可从目录进入领域。','Atlas artwork is unavailable. You can still open any area from the directory.')),
    button('city-button',t('重新加载插画','Retry artwork'),paintSheet));
  unavailable.hidden = true;
  stage.append(sheetLayer,heading,dock,unavailable);
  directory.append(title);
  const sheetSwitch = el('select','atlas-sheet-switch');
  if (sheets.length > 1) {
    sheetSwitch.setAttribute('aria-label',t('选择图幅','Select atlas sheet'));
    sheets.forEach((s,i) => {
      const option=el('option','',s.names?.[lang] || t('图幅 ','Sheet ') + (i+1));
      option.value=s.id; sheetSwitch.append(option);
    });
    sheetSwitch.value=sheet.id;
    sheetSwitch.onchange=()=>{
      sheet=sheets.find(s=>s.id===sheetSwitch.value);
      state.atlasSheet=sheet.id;
      paintSheet(); fit();
    };
    directory.append(sheetSwitch);
  }
  const filter=el('input','atlas-filter');
  if (world.domains.length > 8) {
    filter.type='search';filter.placeholder=t('查找领域','Find a research area');
    filter.setAttribute('aria-label',filter.placeholder);filter.value=state.areaFilter || '';
    filter.oninput=()=>{state.areaFilter=filter.value;drawRows();};
    directory.append(filter);
  }
  directory.append(rows,foot);
  atlas.append(directory,stage);root.append(atlas);

  let cw=0, ch=0, iw=0, ih=0, left=0, top=0, suppressClick=false;
  const targets = new Map();
  const directoryButtons = new Map();
  function select(id) {
    if (suppressClick || !members.has(id)) return;
    ctx.go('map', id, {atlasEntry: structuredClone(state)});
  }
  function highlight(id, enabled) {
    for (const node of [...(targets.get(id) || []), directoryButtons.get(id)].filter(Boolean))
      node.classList.toggle('is-lit', enabled);
    const d=members.get(id);
    const count = number.format(d.count);
    foot.textContent = enabled ? t(count+' 篇论文',count+' papers')+' · '+areaTitle(d.label,lang) : catalogSummary;
  }
  function highlightEvents(node,id) {
    node.addEventListener('pointerenter',()=>highlight(id,true));
    node.addEventListener('pointerleave',()=>highlight(id,false));
    node.addEventListener('focus',()=>highlight(id,true));
    node.addEventListener('blur',()=>highlight(id,false));
  }
  function drawRows() {
    rows.replaceChildren();directoryButtons.clear();
    const filterText=(state.areaFilter || '').toLocaleLowerCase();
    for(const d of world.domains) {
      if (filterText && !(d.label+' '+d.id).toLocaleLowerCase().includes(filterText)) continue;
      const b=button('atlas-area','',()=>select(d.id));
      b.dataset.domainId=d.id;
      if(d.id===state.atlasMarkedArea)b.setAttribute('aria-current','location');
      const icon=el('span','atlas-leaves');icon.setAttribute('aria-hidden','true');
      const caption=areaTitle(d.label,lang);
      const words=el('span','atlas-area-name',domainCaption.get(d.id) || caption);
      const count=number.format(d.count);
      const descriptor=t(count+' 篇论文',count+' papers');
      words.append(el('small','',descriptor));
      if(!domainSheet.has(d.id)) words.append(el('small','',t('图上位置待配置','Atlas position pending')));
      b.title=caption+' · '+descriptor;
      b.setAttribute('aria-label',[caption,...[...words.children].map(n=>n.textContent)].join(', '));
      b.append(icon,words);rows.append(b);directoryButtons.set(d.id,b);highlightEvents(b,d.id);
    }
    if (!rows.childElementCount) {
      const message = world.domains.length ? t('没有匹配的领域。','No matching areas.')
        : t('此资料范围内尚无研究领域。','No research areas in this collection.');
      rows.append(el('p','atlas-empty',message));
    }
  }
  function paintSheet() {
    sheetLayer.hidden=true;dock.hidden=true;unavailable.hidden=true;
    sheetLayer.dataset.sheet=sheet.id;
    art.onload=()=>{sheetLayer.hidden=false;dock.hidden=false;};
    art.onerror=()=>{sheetLayer.hidden=true;dock.hidden=true;unavailable.hidden=false;};
    art.src=sheet.image; insetArt.src=sheet.image;
    miniature.style.aspectRatio=sheet.size.join(' / ');
    overlay.replaceChildren();captionLayer.replaceChildren();targets.clear();
    for (const slot of sheet.slots) {
      const d=members.get(slot.domainId);
      if(!d) continue;
      const [lx,ly]=slot.label,[tx,ty]=slot.tip;
      const shape=svg('polygon', {
        points:slot.polygon.map(([x,y])=>[x*1000,y*1000].join(',')).join(' '),class:'atlas-hotspot'
      });
      shape.dataset.domainId=d.id;shape.addEventListener('click',()=>select(d.id));
      const leader=svg('path',{d:'M'+lx*1000+','+ly*1000+' L'+tx*1000+','+ty*1000,class:'atlas-stem'});
      const under=leader.cloneNode();under.setAttribute('class','atlas-stem-outline');
      const dot=svg('circle',{cx:tx*1000,cy:ty*1000,r:2,class:'atlas-pin'});
      overlay.append(shape,under,leader,dot);
      const label=button('atlas-label',slot.names?.[lang] || areaTitle(d.label,lang),()=>select(d.id));
      label.title=d.label;
      label.setAttribute('aria-label',d.label);
      label.dataset.domainId=d.id;
      if(d.id===state.atlasMarkedArea){
        label.setAttribute('aria-current','location');
        shape.classList.add('atlas-located-region');
        const marker=svg('svg',{class:'atlas-location-pin',viewBox:'0 0 24 32','aria-hidden':'true'});
        marker.append(svg('path',{d:'M12 30C10 26 1.5 17.8 1.5 12a10.5 10.5 0 0 1 21 0C22.5 17.8 14 26 12 30Z',fill:'#a34725',stroke:'#fff5d9','stroke-width':2}),
          svg('circle',{cx:12,cy:11.8,r:3.5,fill:'#fff4ce'}));
        marker.style.left=(tx*100)+'%';marker.style.top=(ty*100)+'%';
        captionLayer.append(marker);
      }
      if (slot.labelEm) label.style.setProperty('--label-width',slot.labelEm+'em');
      label.style.left=(lx*100)+'%';label.style.top=(ly*100)+'%';
      captionLayer.append(label);
      targets.set(d.id,[label,shape]);
      highlightEvents(shape,d.id);highlightEvents(label,d.id);
    }
  }
  function update() {
    if(!cw || !ch) return;
    const camera=state.atlasCamera;
    // At the fitted composition only thin edges may crop. Ultrawide windows retain all town labels.
    const sx=cw/sheet.size[0],sy=ch/sheet.size[1];
    const base=camera.wholeSheet ? Math.min(sx,sy) : Math.min(Math.max(sx,sy),Math.min(sx,sy)*1.12);
    iw=sheet.size[0]*base*camera.zoom; ih=sheet.size[1]*base*camera.zoom;
    const halfX=Math.min(.5,cw/(2*iw)),halfY=Math.min(.5,ch/(2*ih));
    camera.x=limit(camera.x,halfX,1-halfX);camera.y=limit(camera.y,halfY,1-halfY);
    left=cw/2-camera.x*iw;top=ch/2-camera.y*ih;
    sheetLayer.style.width=iw+'px';sheetLayer.style.height=ih+'px';
    sheetLayer.style.transform='translate('+left+'px,'+top+'px)';
    const x1=limit(-left/iw,0,1),y1=limit(-top/ih,0,1);
    const x2=limit((cw-left)/iw,0,1),y2=limit((ch-top)/ih,0,1);
    Object.assign(frame.style,{left:x1*100+'%',top:y1*100+'%',width:(x2-x1)*100+'%',height:(y2-y1)*100+'%'});
    less.disabled=camera.zoom<=1;more.disabled=camera.zoom>=4;
  }
  function fit(){state.atlasCamera=freshCamera(true);update();}
  function zoomBy(factor, x=cw/2, y=ch/2) {
    const c=state.atlasCamera, prev=c.zoom, next=limit(prev*factor,1,4);
    c.x+=(x-cw/2)/iw*(1-prev/next);c.y+=(y-ch/2)/ih*(1-prev/next);
    c.zoom=next;update();
  }
  function insetAt(e) {
    const rect=miniature.getBoundingClientRect(),c=state.atlasCamera;
    if(c.zoom===1) c.zoom=1.7;
    c.x=(e.clientX-rect.left)/rect.width;c.y=(e.clientY-rect.top)/rect.height;update();
  }
  drawRows();
  if (!sheet) {
    sheetLayer.remove();
    dock.remove();
    unavailable.hidden = false;
    unavailable.replaceChildren(el('p','',t('此资料库尚无可用图幅，可从目录进入研究领域。',
      'No atlas sheet is available. Open a research area from the directory.')),
      button('city-button',t('重新加载','Reload'),()=>location.reload()));
    stage.removeAttribute('tabindex');
    stage.setAttribute('aria-label', heading.textContent);
    return;
  }
  inset.onpointerdown=e=>{if(e.button!==0)return;inset.setPointerCapture(e.pointerId);insetAt(e);};
  inset.onpointermove=e=>{if(inset.hasPointerCapture(e.pointerId))insetAt(e);};
  stage.addEventListener('wheel',e=>{
    e.preventDefault();const b=stage.getBoundingClientRect();
    zoomBy(Math.exp(-limit(e.deltaY,-160,160)*.003),e.clientX-b.left,e.clientY-b.top);
  },{passive:false});
  let drag=null;
  stage.onpointerdown=e=>{
    if(e.button!==0 || e.target.closest('.atlas-dock')) return;
    suppressClick=false;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,cx:state.atlasCamera.x,cy:state.atlasCamera.y};
  };
  stage.onpointermove=e=>{
    if(!drag || drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!suppressClick && Math.hypot(dx,dy)<=6) return;
    if(!suppressClick){stage.setPointerCapture(e.pointerId);stage.classList.add('is-panning');}
    suppressClick=true;state.atlasCamera.x=drag.cx-dx/iw;state.atlasCamera.y=drag.cy-dy/ih;update();
  };
  function release(e) {
    if(!drag || drag.id!==e.pointerId)return;
    drag=null;stage.classList.remove('is-panning');
    if(stage.hasPointerCapture(e.pointerId))stage.releasePointerCapture(e.pointerId);
    setTimeout(()=>{suppressClick=false;},0);
  }
  stage.onpointerup=release;stage.onpointercancel=release;
  stage.onpointerleave=e=>{if(!suppressClick)release(e);};
  stage.onkeydown=e=>{
    if(e.target!==stage)return;
    const moves={ArrowLeft:[-64,0],ArrowRight:[64,0],ArrowUp:[0,-64],ArrowDown:[0,64]};
    if(moves[e.key]){
      e.preventDefault();const [x,y]=moves[e.key];
      state.atlasCamera.x+=x/iw;state.atlasCamera.y+=y/ih;update();
    } else if(['+','=','-','Home'].includes(e.key)) {
      e.preventDefault();if(e.key==='Home')fit();else zoomBy(e.key==='-'?1/1.35:1.35);
    }
  };
  paintSheet();
  ctx.onMount(()=>{
    function resize(){const rect=stage.getBoundingClientRect();cw=rect.width;ch=rect.height;update();}
    resize();const observer=new ResizeObserver(resize);observer.observe(stage);
    return ()=>observer.disconnect();
  });
}

const svgNS = 'http://www.w3.org/2000/svg';

export function element(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined && text !== null) item.textContent = text;
  return item;
}

export function button(label, className, action) {
  const b = element('button', className, label);
  b.type = 'button';
  if (action) b.addEventListener('click', action);
  return b;
}

const icons = {
  paper: 'M5 3h8l4 4v14H5z M13 3v5h4 M8 12h6 M8 16h6',
  concept: 'M12 3l9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5',
  citation: 'M10 5H6L3 13v4h6v-6H6z M21 5h-4l-3 8v4h6v-6h-3z',
  method: 'M9 3h6 M10 3v6L4 19q0 2 2 2h12q2 0 2-2L14 9V3 M8 14h8',
  shared: 'M12 3l9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5',
  ai: 'M12 3l2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4z',
  graph: 'M5 6l12 3-9 10 M5 6l3 13 M7 6a2 2 0 1 1-4 0a2 2 0 1 1 4 0 M19 9a2 2 0 1 1-4 0a2 2 0 1 1 4 0 M10 19a2 2 0 1 1-4 0a2 2 0 1 1 4 0',
  target: 'M3 12h4 M17 12h4 M12 3v4 M12 17v4 M17 12a5 5 0 1 1-10 0a5 5 0 1 1 10 0',
  external: 'M10 5H4v15h15v-6 M13 4h7v7 M20 4L10 14',
};
export function glyph(name) {
  const svg = document.createElementNS(svgNS,'svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('class','scene-glyph');
  svg.setAttribute('aria-hidden','true');
  const path = document.createElementNS(svgNS,'path');
  path.setAttribute('d',icons[name] || icons.concept);
  svg.append(path);
  return svg;
}

export function bindConcept(ctx, el, node, onSelect) {
  el.dataset.conceptId = node.id;
  el.addEventListener('click', () => onSelect?.(node));
  el.addEventListener('dblclick', event => {
    event.preventDefault();
    ctx.go('concept', node.id);
  });
  let keyboardSelectionAt = -Infinity;
  el.addEventListener('keydown', event => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    if (event.repeat) return;
    const now = performance.now();
    if (now-keyboardSelectionAt <= 500) {
      keyboardSelectionAt = -Infinity;
      ctx.go('concept',node.id);
    } else {
      keyboardSelectionAt = now;
      onSelect?.(node);
    }
  });
  el.title = [node.label,ctx.t('单击选中，双击进入知识点','Click to select, double-click to open')].join(' · ');
}

const clamp = (n,a,b) => Math.max(a,Math.min(b,n));
const positions = [[-140,-98],[140,-98],[-140,98],[140,98]];
const keyFor = n => [n.type,n.id].join('\n');

function externalLink(url) {
  try {
    const link = new URL(url);
    return ['http:', 'https:'].includes(link.protocol) ? link.href : '';
  } catch {
    return '';
  }
}

export function renderGraph(ctx, host, model) {
  const {t,state} = ctx;
  const {center,groups} = model;
  const graph = state.graph ||= {x:0,y:0,zoom:1};
  graph.open ??= groups.filter(g => g.open).map(g => g.id);
  const groupPositions = model.layout?.groupPositions || positions;
  const panel = element('section','research-graph');
  const header = element('header','rg-header');
  const heading = element('div','rg-heading');
  heading.append(glyph('graph'),element('h2','',model.title || t('关系图谱','Relation graph')));
  const controls = element('div','rg-controls');
  const reset = button(t('复位','Reset'),'rg-control',()=> {
    graph.x = 0; graph.y = 0; graph.zoom = 1; applyMatrix();
  });
  const expand = button('','rg-control',()=> {
    graph.open = allOpen() ? [] : groups.map(g=>g.id);
    redraw();
  });
  controls.append(expand,reset);
  if(model.onRecords) controls.prepend(button(t('记录列表','Record list'),'rg-control',model.onRecords));
  header.append(heading,controls);
  const summary = element('p','rg-summary',model.subtitle || '');
  const viewport = element('div','rg-view');
  viewport.tabIndex = 0;
  viewport.setAttribute('aria-label',model.title || t('关系图谱','Relation graph'));
  const plane = element('div','rg-plane');
  const lines = document.createElementNS(svgNS,'svg');
  lines.setAttribute('class','rg-lines');
  lines.setAttribute('aria-hidden','true');
  const nodeLayer = element('div','rg-nodes');
  plane.append(lines,nodeLayer);
  viewport.append(plane);
  const dock = element('div','rg-dock');
  const scaleLabel = element('span','rg-scale');
  const zoom = (next,dx=0,dy=0) => {
    const current = graph.zoom;
    graph.zoom = clamp(next,.32,2.8);
    graph.x = dx-(dx-graph.x)*graph.zoom/current;
    graph.y = dy-(dy-graph.y)*graph.zoom/current;
    applyMatrix();
  };
  const minus = button('−','',()=>zoom(graph.zoom/1.22));
  minus.setAttribute('aria-label',t('缩小图谱','Zoom out'));
  const plus = button('+','',()=>zoom(graph.zoom*1.22));
  plus.setAttribute('aria-label',t('放大图谱','Zoom in'));
  dock.append(minus,scaleLabel,plus);
  viewport.append(dock);
  const footer = element('div','rg-footer');
  const legend = element('div','rg-legend');
  groups.forEach(group => {
    const entry = element('span','rg-legend-item '+group.kind);
    entry.append(element('i'),document.createTextNode(group.label+(group.note?' · '+group.note:'')));
    legend.append(entry);
  });
  const help = element('p','rg-help',t('拖动平移 · 滚轮缩放 · 单击论文进入，双击知识点进入','Drag to pan · Scroll to zoom · Click a paper or double-click a concept to open'));
  const inspector = element('div','rg-inspector');
  inspector.setAttribute('aria-live','polite');
  footer.append(legend,help);
  panel.append(header,summary,viewport,inspector,footer);
  host.append(panel);
  function allOpen() {return groups.every(g=>graph.open.includes(g.id));}
  function baseScale() {return Math.min(1.25, Math.max(.65,viewport.clientWidth / 535));}
  let paint=0;
  const edgeGeometry=[];
  function updateVisibleEdges() {
    paint=0;
    const scale=graph.zoom*baseScale(), w=viewport.clientWidth/2 + 66*scale, h=viewport.clientHeight/2 + 40*scale;
    for(const {path,hit,tip} of edgeGeometry) {
      const visible=Math.abs(tip[0]*scale+graph.x)<=w && Math.abs(tip[1]*scale+graph.y)<=h;
      const display=visible?'':'none';
      if(path.style.display!==display) {path.style.display=display;if(hit) hit.style.display=display;}
    }
  }
  function applyMatrix() {
    plane.style.transform = 'translate('+graph.x+'px,'+graph.y+'px) scale('+(graph.zoom*baseScale())+')';
    scaleLabel.textContent = Math.round(graph.zoom*100)+'%';
    if(!paint) paint=requestAnimationFrame(updateVisibleEdges);
  }
  let drag;
  let suppressUntil = 0;
  viewport.addEventListener('pointerdown',event => {
    if (event.button !== 0 || event.target.closest('.rg-dock')) return;
    drag = {id:event.pointerId,x:event.clientX,y:event.clientY,px:graph.x,py:graph.y,active:false};
  });
  viewport.addEventListener('pointermove',event => {
    if (!drag || drag.id !== event.pointerId) return;
    const dx = event.clientX-drag.x, dy = event.clientY-drag.y;
    if (!drag.active && Math.hypot(dx,dy)<=6) return;
    if (!drag.active) {
      drag.active = true;
      viewport.setPointerCapture(event.pointerId);
      viewport.classList.add('is-dragging');
    }
    graph.x=drag.px+dx; graph.y=drag.py+dy; applyMatrix();
  });
  const endDrag = () => {
    if (drag?.active) suppressUntil = performance.now()+400;
    drag=undefined;
    viewport.classList.remove('is-dragging');
  };
  viewport.addEventListener('pointerup',endDrag);
  viewport.addEventListener('pointercancel',endDrag);
  viewport.addEventListener('pointerleave',()=>{if (!drag?.active) endDrag();});
  for (const type of ['click','dblclick']) {
    viewport.addEventListener(type,event => {
      if (performance.now() < suppressUntil) {event.preventDefault(); event.stopImmediatePropagation();}
    },true);
  }
  viewport.addEventListener('wheel',event => {
    event.preventDefault();
    const b=viewport.getBoundingClientRect();
    zoom(graph.zoom*Math.exp(-clamp(event.deltaY,-150,150)*.003),event.clientX-b.left-b.width/2,event.clientY-b.top-b.height/2);
  },{passive:false});
  viewport.addEventListener('keydown',event => {
    if (event.target!==viewport) return;
    const shifts={ArrowLeft:[50,0],ArrowRight:[-50,0],ArrowUp:[0,50],ArrowDown:[0,-50]};
    if (shifts[event.key]) {
      event.preventDefault(); const [x,y]=shifts[event.key];graph.x+=x;graph.y+=y;applyMatrix();
    } else if (event.key==='+' || event.key==='-') {
      event.preventDefault();zoom(graph.zoom*(event.key==='+'?1.22:1/1.22));
    }
  });
  ctx.onMount?.(()=> {
    applyMatrix();
    const ro=new ResizeObserver(applyMatrix);
    ro.observe(viewport);
    ctx.signal?.addEventListener('abort',()=>ro.disconnect(),{once:true});
    return ()=>ro.disconnect();
  });

  // Assign every node one permanent slot for this center, independent of group visibility.
  const slots = new Map();
  const priority={shared:0,method:1,citation:2,ai:3};
  [...groups].sort((a,b)=>(priority[a.kind]??4)-(priority[b.kind]??4)).forEach(group=>{
    const i=groups.indexOf(group);
    const [gx,gy]=groupPositions[i%groupPositions.length];
    let index=0;
    [...group.nodes].sort((a,b)=>{
      const rank={concept:0,paper:1,external:2};
      return rank[a.type]-rank[b.type] || keyFor(a).localeCompare(keyFor(b));
    }).forEach(node=>{
      const key = keyFor(node);
      if (slots.has(key)) return;
      const column=index%2, row=Math.floor(index/2)%5, sheet=Math.floor(index/10);
      const direction=Math.sign(gx);
      slots.set(key,model.layout?.slots?.get(key) || [gx+direction*(-72+column*144+sheet*304),gy+Math.sign(gy)*(72+row*65)]);
      index++;
    });
  });

  const selectNode = node => {
    graph.selected = keyFor(node);
    delete graph.edge;
    nodeLayer.querySelectorAll('.is-selected').forEach(el=>el.classList.remove('is-selected'));
    [...nodeLayer.children].find(el=>el.dataset.key===graph.selected)?.classList.add('is-selected');
    model.onSelect?.(node);
    inspectNode(node);
  };
  function dismiss() { delete graph.selected; delete graph.edge; inspector.replaceChildren();inspector.hidden=true;
    nodeLayer.querySelectorAll('.is-selected').forEach(el=>el.classList.remove('is-selected')); }
  function inspectNode(node) {
    inspector.hidden=false;
    const text=element('div');
    text.append(element('strong','',node.label));
    if(node.description) text.append(element('p','',node.description));
    if(node.type==='external' && externalLink(node.url)) {
      const a=element('a','',t('查看库外文献记录 ↗','Open external work ↗'));a.href=externalLink(node.url);a.target='_blank';a.rel='noopener';text.append(a);
    }
    const close=button('×','rg-inspect-close',dismiss);
    close.setAttribute('aria-label',t('关闭选择','Close selection'));
    inspector.replaceChildren(text,close);
  }
  function inspectEdges(records) {
    graph.edge=records[0]?.id; delete graph.selected;
    inspector.hidden=false;
    inspector.replaceChildren();
    const list=element('div','rg-edge-list');
    records.forEach(edge=>{
      const item=element('div','rg-edge-record');
      const name=button(edge.label || edge.kind || edge.id,'rg-edge-record-title',()=>model.onRelation?.(edge));
      if(!model.onRelation) name.disabled=true;
      item.append(name);
      if(edge.source) {
        const label={reviewed_record:t('审读记录','Reviewed record'),offline_inference:t('离线推断','Offline inference')}[edge.source] || edge.source;
        item.append(element('small','',label));
      }
      if(edge.description) item.append(element('p','',edge.description));
      if(edge.scope && edge.scope!==edge.description) item.append(element('p','',edge.scope));
      const detail=element('details','rg-record-origin');
      detail.append(element('summary','',t('来源与记录','Source and record')));
      if(edge.subject && edge.object) detail.append(element('p','',edge.subject+(['shared','ai'].includes(edge.group)?' ↔ ':' → ')+edge.object));
      detail.append(element('code','',edge.id));
      if(edge.retrievedAt) detail.append(element('p','',t('检索时间','Retrieved')+' · '+edge.retrievedAt));
      for(const [label,value] of [[t('保留部分','Retained'),edge.kept],[t('改动','Changes'),edge.changed],
        [t('已报告条件','Reported conditions'),edge.reported_conditions],[t('待核实条件','Open conditions'),edge.open_conditions],
        [t('代价','Costs'),edge.costs]]) {
        if(value?.length) detail.append(element('p','',label+' · '+(Array.isArray(value)?value.join(' · '):value)));
      }
      if(edge.scopes?.length) edge.scopes.forEach(text=>detail.append(element('p','',text)));
      if(edge.observations?.length) {
        const occurrences=element('details','');
        occurrences.append(element('summary','',t('来源观察记录','Source observations')+' · '+edge.observations.length));
        edge.observations.forEach(row=>occurrences.append(element('code','',JSON.stringify(row))));
        detail.append(occurrences);
      }
      if(edge.generator) detail.append(element('p','',edge.generator+' · '+edge.generatedAt),element('p','',(edge.inputIds || []).join(' · ')));
      if(externalLink(edge.sourceUrl) || externalLink(edge.targetUrl)) {
        const a=element('a','',t('打开来源记录 ↗','Open source record ↗'));
        a.href=externalLink(edge.sourceUrl) || externalLink(edge.targetUrl);a.target='_blank';a.rel='noopener';detail.append(a);
      }
      item.append(detail);
      (edge.evidenceIds || []).forEach((id,j)=>{
        const role=edge.evidenceRoles?.find(r=>r.id===id)?.role;
        const roleLabel={前作:t('前作','Prior work'),后作:t('后作','Later work'),方法:t('方法','Method')}[role] || role;
        item.append(button(t('证据','Evidence')+' '+(j+1)+(roleLabel?' · '+roleLabel:''),'rg-source-link',()=>ctx.go('evidence',id,{
          paperId:ctx.page==='paper'?ctx.id:undefined,relationId:edge.id,relationLabel:edge.label,
          relationKind:edge.kind || edge.group,sourcePaperId:edge.sourcePaperId,targetPaperId:edge.targetPaperId,
          evidenceIds:edge.evidenceIds,evidenceRoles:edge.evidenceRoles,
        })));
      });
      list.append(item);
    });
    const close=button('×','rg-inspect-close',dismiss);close.setAttribute('aria-label',t('关闭选择','Close selection'));
    inspector.append(list,close);
  }
  function line(a,b,kind,records, offset=0) {
    const [ax,ay]=a,[bx,by]=b;
    const mx=(ax+bx)/2, my=(ay+by)/2;
    const controlX=mx+(by-ay)*.15,controlY=my-(bx-ax)*.15+offset;
    const d='M '+ax+' '+ay+' Q '+controlX+' '+controlY+' '+bx+' '+by;
    const path=document.createElementNS(svgNS,'path');
    path.setAttribute('d',d);
    path.setAttribute('class','rg-line '+kind);
    lines.append(path);
    let hit;
    if (records?.length) {
      hit=document.createElementNS(svgNS,'path');
      hit.setAttribute('d',d);hit.setAttribute('class','rg-line-hit');
      hit.dataset.relationId=records[0].id;
      hit.addEventListener('click',()=>inspectEdges(records));
      lines.append(hit);
    }
    if(a[0] || a[1]) edgeGeometry.push({path,hit,tip:b});
  }
  function addNode(n,pos,classes,kind,onClick) {
    const b=button('', 'rg-node '+classes,onClick);
    const [x,y]=pos;
    b.style.left=x+'px';b.style.top=y+'px';
    b.dataset.key=keyFor(n);b.title=n.label;
    b.append(glyph(kind),element('span','rg-node-text',n.label));
    if (n.type==='concept' && !classes.includes('rg-center')) bindConcept(ctx,b,n,selectNode);
    if(n.type==='paper') b.dataset.paperId=n.id;
    if(graph.selected===keyFor(n)) b.classList.add('is-selected');
    nodeLayer.append(b);return b;
  }
  function redraw() {
    edgeGeometry.length=0;
    lines.replaceChildren();nodeLayer.replaceChildren();inspector.replaceChildren();inspector.hidden=true;
    expand.textContent=allOpen()?t('全部收起','Collapse all'):t('全部展开','Expand all');
    const shown=new Map();
    const restoredEdges=[];
    groups.forEach((group,i)=>{
      const pos=groupPositions[i%groupPositions.length];
      const open=graph.open.includes(group.id);
      const n={id:group.id,type:'group',label:group.label};
      const b=addNode(n,pos,'rg-group '+group.kind+(open?' is-open':''),group.kind,()=>{
        graph.open=open?graph.open.filter(id=>id!==group.id):[...graph.open,group.id];redraw();
      });
      if(group.note) b.title=group.label+' · '+group.note;
      b.dataset.group=group.id;b.setAttribute('aria-expanded',String(open));
      b.append(element('span','rg-count',String(group.count ?? group.nodes.length)),element('span','rg-toggle',open?'−':'+'));
      line([0,0],pos,group.kind);
      if(!open) return;
      const edgesByTarget=new Map();
      for(const edge of group.edges || []) {
        const edgeKey=edge.from===center.id?edge.to:edge.to===center.id?edge.from:edge.to;
        if(!edgesByTarget.has(edgeKey)) edgesByTarget.set(edgeKey,[]);
        edgesByTarget.get(edgeKey).push(edge);
      }
      for(const node of group.nodes) {
        const key=keyFor(node), slot=slots.get(key);
        shown.set(key,node);
        const edges=edgesByTarget.get(node.id);
        if(edges?.some(e=>e.id===graph.edge)) restoredEdges.push(...edges);
        line(pos,slot,group.kind,edges, i*4);
      }
    });
    for(const [key,node] of shown) {
      addNode(node,slots.get(key),'rg-leaf rg-'+node.type,node.type==='external'?'external':node.type,
        node.type==='paper'?()=>ctx.go('paper',node.id):node.type==='external'?()=>selectNode(node):undefined);
    }
    const c=addNode(center,[0,0],'rg-center rg-'+center.type,center.type);
    c.disabled=true;
    if(graph.selected && shown.has(graph.selected)) inspectNode(shown.get(graph.selected));
    else if (restoredEdges.length) inspectEdges(restoredEdges);
    else if(graph.edge) {const edge=groups.flatMap(g=>g.edges || []).find(r=>r.id===graph.edge); if(edge) inspectEdges([edge]);}
    applyMatrix();
  }
  redraw();
  return {selectNode,inspectEdges};
}

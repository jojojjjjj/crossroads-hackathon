import {renderGraph, element, button, glyph, bindConcept} from './graph.js';
import {reviewNotes} from './review-notes.js';

const groupKeys = ['citation','method','ai','shared'];
const groupLabels = {
  citation:['引用','Citations'],method:['方法关联','Method relations'],
  shared:['共享知识','Shared knowledge'],ai:['AI 推断','AI inference'],
};
export const relationLabels = {
  CITES:['引用','Cites'], BUILDS_ON:['继承','Builds on'], MODIFIES:['改进 / 修改','Modifies'],
  OPPOSES:['方法对立','Opposes'], CONTRADICTS:['相矛盾','Contradicts'],
  SHARED:['共享机制','Shares mechanism'], AI_SIMILAR:['AI 主题相似推断','AI-inferred similarity'],
};

export async function buildingBackdrop(ctx, paperId) {
  const backdrop = element('div','city-scene-backdrop');
  backdrop.setAttribute('aria-hidden','true');
  const place = ctx.world.papers.find(row => row.id === paperId)?.placement;
  if (!place?.assetUrl) { backdrop.dataset.missing='true'; return backdrop; }
  backdrop.dataset.paperId = paperId;
  backdrop.dataset.assetId = place.assetId;
  const plate = element('div','scene-street');
  const width = 1024, height = 540;
  const mainX = 633, mainY = 304;
  // Scale the entire sprite into a bounded rect within the plate; respect its ground anchor.
  async function sprite(record, main) {
    if (!record.assetUrl) return;
    const img = element('img', main ? 'scene-building-main' : 'scene-building-neighbor');
    img.alt = ''; img.src = record.assetUrl;
    try {await img.decode();} catch {if (main) backdrop.dataset.missing='true'; return;}
    const scale = Math.min((main ? 460 : 187) / img.naturalWidth, (main ? 338 : 164) / img.naturalHeight);
    const w = img.naturalWidth*scale, h = img.naturalHeight*scale;
    const angle = Math.atan2(record.dy,record.dx);
    const x = main ? mainX : mainX + 300*Math.cos(angle);
    const y = main ? mainY : mainY + 146*Math.sin(angle);
    const [ax, ay] = record.anchor || [.5,.7];
    const left = Math.max(10,Math.min(width-w-10,x-w*ax));
    const top = Math.max(10,Math.min(height-h-10,y-h*ay));
    Object.assign(img.style,{left:100*left/width+'%',top:100*top/height+'%',
      width:100*w/width+'%',height:100*h/height+'%',zIndex:String(Math.round(y))});
    return img;
  }
  const [main, ...neighbors] = await Promise.all([sprite(place,true),
    ...(place.neighbors || []).slice(0,2).map(record=>sprite(record,false))]);
  if (!main) return backdrop;
  plate.append(element('div','scene-court'), ...neighbors.filter(Boolean), main);
  backdrop.append(plate);
  return backdrop;
}

function external(url) {
  try {const u=new URL(url);return ['https:','http:'].includes(u.protocol)?u.href:'';} catch {return '';}
}
function sourceLink(label,url) {
  const a=element('a','paper-link',label);
  a.href=url;a.target='_blank';a.rel='noopener noreferrer';
  a.append(glyph('external'));
  return a;
}

export function reportedMetrics(ctx, metrics) {
  if (!metrics?.length) return '';
  const list=element('dl','paper-metrics');
  list.setAttribute('aria-label',ctx.t('原文报告的指标','Reported metrics'));
  for (const metric of metrics) {
    const unit=metric.unit || '';
    const value=String(metric.value)+(unit && unit!=='%' ? ' ' : '')+unit;
    list.append(element('dt','',metric.name),element('dd','',value));
  }
  return list;
}

function groupModel(ctx,paper) {
  const {t}=ctx, paperIndex=new Map(ctx.world.papers.map(p=>[p.id,p]));
  const concepts=new Map(paper.concepts.map(c=>[c.id,c]));
  const groups=new Map(groupKeys.map(kind=>[kind,{
    id:kind,label:t(...groupLabels[kind]),kind,nodes:new Map(),edges:[],peers:new Set(),
  }]));
  const name=id=>paperIndex.get(id)?.name || paperIndex.get(id)?.title || id;
  for(const r of paper.relations) {
    const g=groups.get(r.group);
    if(!g) continue;
    const peerId=r.sourcePaperId===paper.id?r.targetPaperId:r.sourcePaperId;
    if(!peerId || peerId===paper.id) continue;
    g.peers.add(peerId);
    const peer=paperIndex.get(peerId);
    const node={id:peerId,label:name(peerId),type:peer?'paper':'external',
      description:peer?.title || t('库外引文记录','Referenced work outside this library'),
      url:peerId===r.targetPaperId?r.targetUrl:r.sourceUrl};
    const label=t(...(relationLabels[r.kind] || groupLabels[r.group]));
    const concept=concepts.get(r.conceptId);
    const direction=r.group==='shared' || r.group==='ai'?' ↔ ':' → ';
    const edge={...r,from:r.sourcePaperId,to:r.targetPaperId,label,
      description:[name(r.sourcePaperId)+direction+name(r.targetPaperId),concept?.name].filter(Boolean).join(' · ')};
    g.nodes.set(peerId,node);g.edges.push(edge);
    if(concept && r.group==='shared') {
      g.nodes.set(concept.id,{id:concept.id,label:concept.name,type:'concept',description:concept.description});
    }
  }
  return [...groups.values()].map(g=>({...g,nodes:[...g.nodes.values()],count:g.peers.size}));
}

function withinPaperGroups(ctx, paper) {
  const {t}=ctx;
  return [
    ['methods','method',paper.methods,t('方法','Methods'),t('描述方法','Describes method'),'DESCRIBES'],
    ['findings','knowledge',paper.findings,t('发现','Findings'),t('报告发现','Reports finding'),'REPORTS']
  ].filter(([, , records])=>records.length).map(([id,kind,records,label,edgeLabel,edgeKind])=>({
    id,kind,label,open:records.length<=6,
    nodes:records.map(c=>({id:c.id,label:c.name,description:c.description,type:'concept'})),
    edges:records.map(c=>({id:'owns:'+c.id,kind:edgeKind,source:'reviewed_record',subject:paper.id,object:c.id,
      from:paper.id,to:c.id,label:edgeLabel,evidenceIds:c.evidenceIds,sourcePaperId:paper.id})),
  }));
}

function conceptName(ctx,c) {
  return ctx.t(...({method:['论文方法','Method'],finding:['研究发现','Finding'],mechanism:['公共机制','Shared mechanism']}[c.type] || ['知识点','Concept']));
}
function section(title, count) {
  const s=element('section','paper-section'),h=element('h3','',title);
  if(count!==undefined) h.append(element('small','',String(count)));
  s.append(h);return s;
}
function pill(ctx,c,onSelect) {
  const el=button('','paper-pill');el.append(glyph('concept'),element('span','',c.name));
  bindConcept(ctx,el,{id:c.id,label:c.name,description:c.description},()=>onSelect(c));
  return el;
}
function displayConcept(ctx,row,c) {
  row.hidden=false;row.replaceChildren();
  const title=element('div','paper-selected-title');
  title.append(element('small','',conceptName(ctx,c)),element('strong','',c.name));
  const close=button('×','rg-inspect-close',()=>{row.hidden=true;delete ctx.state.selectedConcept;row.parentElement.querySelectorAll('[aria-pressed=true]').forEach(n=>n.setAttribute('aria-pressed','false'));});
  close.setAttribute('aria-label',ctx.t('取消选中','Deselect'));title.append(close);row.append(title);
  if(c.description && c.description!==c.name) row.append(element('p','',c.description),reviewNotes(ctx,c.originalReview?.description,c.description));
  row.append(element('small','',ctx.t('双击知识点名称进入图谱','Double-click the concept name to open its graph')));
}
function paperSummary(ctx,paper) {
  const body=element('div','paper-tab-content');
  const known=paper.methods[0],finding=paper.findings[0];
  if(known?.bottleneck) {
    const question=section(ctx.t('核心问题','Research question'));
    question.append(element('p','',known.bottleneck),reviewNotes(ctx,known.originalReview?.bottleneck,known.bottleneck));body.append(question);
  }
  if(known) {
    const s=section(ctx.t('方法与适用条件','Method and conditions'));
    if(known.description) s.append(element('p','',known.description));
    if((known.conditions || []).length) s.append(element('p','paper-condition',known.conditions.join(' · ')));
    s.append(reviewNotes(ctx,[known.originalReview?.description || known.description,...(known.originalReview?.conditions || known.conditions || [])],
      [known.description,...(known.conditions || [])]));
    body.append(s);
  } else {
    const s=section(ctx.t('审读进度','Review coverage'));
    s.append(element('p','',ctx.t('当前资料库暂无这篇论文的已审读方法。','This library has no reviewed methods for this paper.')));
    body.append(s);
  }
  if(paper.concepts.length) {
    const s=section(ctx.t('关键知识点','Key concepts'),paper.concepts.length);
    const chips=element('div','paper-pills');
    const selected=element('div','paper-selected');selected.hidden=true;
    function choose(c) {
      ctx.state.selectedConcept=c.id;
      chips.querySelectorAll('button').forEach(n=>n.setAttribute('aria-pressed',String(n.dataset.conceptId===c.id)));
      displayConcept(ctx,selected,c);
    }
    const sorted=[...paper.concepts].sort((a,b)=>Number(b.type==='mechanism')-Number(a.type==='mechanism'));
    sorted.forEach(c=>chips.append(pill(ctx,c,choose)));
    s.append(chips,selected);body.append(s);
    if(ctx.state.selectedConcept) {const c=paper.concepts.find(c=>c.id===ctx.state.selectedConcept);if(c) choose(c);}
  }
  if(finding) {
    const s=section(ctx.t('研究发现','Research finding'));
    s.append(element('p','',finding.description || finding.name),reportedMetrics(ctx,finding.metrics),
      reviewNotes(ctx,finding.originalReview?.description,finding.description));body.append(s);
  }
  return body;
}
function evidenceTab(ctx,paper) {
  const s=section(ctx.t('原文证据','Source evidence'),paper.evidence.length);
  if(!paper.evidence.length) s.append(element('p','',ctx.t('尚无已收录的原文片段。','No original-text excerpts have been recorded.')));
  for(const [i,e] of paper.evidence.entries()) {
    const b=button('','paper-evidence',()=>ctx.go('evidence',e.id,{paperId:paper.id,evidenceIds:paper.evidence.map(item=>item.id)}));
    b.append(element('small','',ctx.t('片段 ','Passage ')+String(i+1).padStart(2,'0')+' · '+(e.locator || e.version || '')),
      element('span','',e.paraphrase || e.needle || e.id),element('i','','↗'));s.append(b,reviewNotes(ctx,e.originalParaphrase,e.paraphrase));
  }
  return s;
}
function methodsTab(ctx,paper) {
  const {t}=ctx;
  const s=section(t('方法与发现','Methods and findings'),paper.methods.length+paper.findings.length);
  if(!paper.methods.length && !paper.findings.length) s.append(element('p','',ctx.t('审读记录待补充。','No reviewed records are available.')));
  for(const c of [...paper.methods,...paper.findings]) {
    const a=element('article','paper-detail-entry');
    const b=pill(ctx,c,()=>{
      ctx.state.selectedConcept=c.id;
      s.querySelectorAll('[aria-pressed]').forEach(n=>n.setAttribute('aria-pressed','false'));b.setAttribute('aria-pressed','true');
    });
    b.setAttribute('aria-pressed',String(ctx.state.selectedConcept===c.id));
    const kinds={measurement:t('实测','Measurement'),theory:t('理论','Theory'),simulation:t('仿真','Simulation'),
      limitation:t('局限','Limitation')};
    a.append(element('small','',kinds[c.findingKind] || conceptName(ctx,c)),b);
    if(c.description && c.description!==c.name) a.append(element('p','',c.description));
    a.append(reportedMetrics(ctx,c.metrics));
    for(const [label,values] of [[ctx.t('适用条件','Conditions'),c.conditions],[ctx.t('代价','Costs'),c.costs]])
      if(values?.length) a.append(element('p','paper-condition',label+' · '+values.join(' · ')));
    const fields = ['name','description','conditions','costs'];
    a.append(reviewNotes(ctx,fields.flatMap(key=>c.originalReview?.[key] || c[key] || []),
      fields.flatMap(key=>c[key] || [])));
    if(c.evidenceIds.length) a.append(button(t('查看证据','View evidence'),'city-button',()=>ctx.go('evidence',
      c.evidenceIds[0],{paperId:paper.id,conceptId:c.id,evidenceIds:c.evidenceIds})));
    s.append(a);
  }
  if(paper.unknowns?.length) {
    const unknown=section(ctx.t('已有记录的限制','Documented limitations'));
    paper.unknowns.forEach(u=>unknown.append(element('p','',u.field+' · '+u.reason),
      reviewNotes(ctx,[u.originalReview?.field || u.field,u.originalReview?.reason || u.reason],[u.field,u.reason])));s.append(unknown);
  }
  return s;
}
function recordsTab(ctx,paper,groups, inspect) {
  const {t}=ctx;
  const s=section(t('全部直接关系','Direct relationship records'),paper.relations.length);
  s.append(element('p','paper-condition',t('引文覆盖限于当前库已记录的参考文献及反向索引。','Citation coverage includes references and their reverse index recorded in this library.')));
  const filter=element('input','paper-record-filter');
  filter.type='search';filter.placeholder=t('筛选题名、方法或标识','Filter by title, method or identifier');
  filter.setAttribute('aria-label',filter.placeholder);filter.value=ctx.state.recordQuery || '';
  const items=element('div','paper-record-groups');
  s.append(filter,items);
  const renderGroups=()=>{
    const q=filter.value.trim().toLowerCase();ctx.state.recordQuery=filter.value;
    items.replaceChildren();
    for(const g of groups) {
    const edges=q?g.edges.filter(edge=>[edge.description,edge.id,edge.label,edge.subject,edge.object,edge.scope,edge.source].join(' ').toLowerCase().includes(q)):g.edges;
    const details=element('details','paper-records');
    details.open=q?edges.length>0:ctx.state.recordGroups?.includes(g.id) || false;
    const summary=element('summary','',g.label+' · '+(q?edges.length+' / ':'')+g.edges.length+' '+t('条记录','records'));
    const list=element('div','paper-record-list');
    const fill=()=>{
      if(list.childElementCount) return;
      if(!edges.length) list.append(element('p','',q?t('没有匹配记录','No matching records'):g.id==='ai' && paper.coverage.ai==='unavailable'?t('尚无离线 AI 推断记录。','No offline AI inference available.'):t('暂无此类记录。','No records in this group.')));
      for(const edge of edges) {
        const b=button('','paper-record',()=>inspect([edge]));
        b.append(element('small','',edge.label+' · '+edge.source),element('span','',edge.description));
        const row=element('div','paper-record-row');
        row.append(b);
        const peerId=edge.from===paper.id?edge.to:edge.from;
        if(!edge.external) {
          row.append(button(t('打开论文','Open paper'),'paper-record-go',()=>ctx.go('paper',peerId)));
        } else if(external(edge.targetUrl)) row.append(sourceLink(t('库外记录','External record'),external(edge.targetUrl)));
        list.append(row);
      }
    };
    if(details.open) fill();
    details.addEventListener('toggle',()=>{
      const open=new Set(ctx.state.recordGroups || []);
      if(details.open) {open.add(g.id);fill();} else open.delete(g.id);
      if(!q) ctx.state.recordGroups=[...open];
    });
    details.append(summary,list);items.append(details);
  }};
  filter.addEventListener('input',renderGroups);renderGroups();
  return s;
}
function sourceTab(ctx,paper) {
  const {t}=ctx;
  const s=section(t('原文与版本','Original and version'));
  if(external(paper.sourceUrl)) s.append(sourceLink(t('打开原文来源','Open original source'),external(paper.sourceUrl)));
  else s.append(element('p','',ctx.t('暂无可打开的原文链接。','No original source link is available.')));
  if(paper.originalTitle) s.append(element('p','',paper.originalTitle));
  s.append(element('p','paper-condition',paper.id));
  const evidenceVersions=[...new Set(paper.evidence.map(e=>e.version).filter(Boolean))];
  if(evidenceVersions.length) s.append(element('p','',t('已核对版本','Verified version')+' · '+evidenceVersions.join(', ')));
  else if(paper.version) s.append(element('p','',t('目录版本','Catalog version')+' · '+paper.version));
  for (const conflict of paper.sourceConflicts || []) {
    const item=section(t('原文出处差异','Source discrepancy'));
    item.append(element('p','',conflict.scope));
    for (const statement of conflict.statements) {
      if(external(statement.source_url)) item.append(sourceLink(statement.locator,external(statement.source_url)));
      else item.append(element('p','paper-condition',statement.locator));
      item.append(element('p','',statement.statement));
    }
    s.append(item);
  }
  if(paper.evidence.length) s.append(evidenceTab(ctx,paper));
  return s;
}

export async function render(ctx) {
  const {t}=ctx;
  const [paper,bg]=await Promise.all([
    ctx.api('/api/city/paper?id='+encodeURIComponent(ctx.id)), buildingBackdrop(ctx,ctx.id),
  ]);
  const scene=element('article','city-scene paper-scene');scene.dataset.paperId=paper.id;
  scene.append(bg);
  const panels=element('div','city-scene-panels');
  const info=element('div','city-scene-info paper-info');
  const graph=element('div','city-scene-graph');
  const header=element('header','paper-header'), kicker=element('div','paper-kicker');
  kicker.append(glyph('paper'),element('span','',t('研究论文','Research paper')),element('i'),element('span','',paper.branch || ''));
  const reviewed=paper.reviewStatus==='reviewed';
  const status=element('span','paper-status '+(reviewed?'reviewed':''),reviewed?t('已审读','Reviewed'):t('仅目录','Catalog only'));
  const meta=element('div','paper-meta');
  meta.append(status,element('span','',String(paper.date || '').slice(0,4)),element('span','paper-id',paper.id));
  if(paper.sourceConflicts?.length)
    meta.append(button(t('原文出处差异','Source discrepancy'),'city-button',()=>selectTab('source')));
  header.append(kicker,element('h1','',paper.title),meta);
  if(paper.authors?.length) header.append(element('p','paper-authors',paper.authors.join(' · ')));
  const groups=groupModel(ctx,paper);
  for(const g of groups){
    if(g.kind==='ai' && paper.coverage.ai==='unavailable') g.note=t('未生成','Unavailable');
    if(g.kind==='method' && paper.coverage.method==='unreviewed') g.note=t('尚未审读','Awaiting review');
  }
  const uniquePeers=new Set(groups.flatMap(g=>[...g.peers])).size;
  const withinPaper=uniquePeers===0;
  const relationshipSummary=uniquePeers
    ? t('当前库记录的直接关系','Direct relationships in this library')+' · '+uniquePeers+' '+t('篇相关论文','related papers')
    : t('此论文的已审读方法、发现与证据','Reviewed methods, findings and evidence for this paper');
  const graphUI=renderGraph(ctx,graph,{
    center:{id:paper.id,label:paper.name || paper.title,type:'paper'},
    groups:withinPaper ? withinPaperGroups(ctx,paper) : groups,
    title:withinPaper ? t('论文知识图谱','Paper knowledge graph') : undefined,
    subtitle:withinPaper && !reviewed ? t('此论文暂无已审读记录。','This paper has no reviewed records.') : relationshipSummary,
    onRecords:()=>{selectTab(withinPaper ? 'methods' : 'relations');info.querySelector('.paper-record-filter')?.focus();},
    onRelation: withinPaper ? undefined : edge=>{ctx.state.tab='relations';ctx.state.recordGroups=[edge.group];selectTab('relations');},
  });
  const tabs=element('nav','paper-tabs');tabs.setAttribute('aria-label',t('论文信息','Paper information'));
  const content=element('div','paper-body');
  const options=[
    ['overview',t('概览','Overview'),()=>paperSummary(ctx,paper)],['methods',t('方法','Methods'),()=>methodsTab(ctx,paper)],
    ['evidence',t('证据','Evidence'),()=>evidenceTab(ctx,paper)],['relations',t('关系记录','Relations'),()=>recordsTab(ctx,paper,groups,graphUI.inspectEdges)],
    ['source',t('原文','Source'),()=>sourceTab(ctx,paper)],
  ];
  function selectTab(value) {
    const found=options.find(([id])=>id===value) || options[0];
    ctx.state.tab=found[0];
    tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-current',b.dataset.tab===ctx.state.tab?'page':'false'));
    content.replaceChildren(found[2]());
  }
  options.forEach(([id,label])=>{
    const b=button(label,'',()=>selectTab(id));b.dataset.tab=id;tabs.append(b);
  });
  info.append(header,tabs,content);
  const foot=element('div','paper-end');
  if(external(paper.sourceUrl)) foot.append(sourceLink(t('查看原文','View original'),external(paper.sourceUrl)));
  if(paper.hasLocalDraft) {
    const draft=element('a','paper-link',t('查看本机审读草稿','Open local review draft'));
    draft.href='/'+ctx.lang+'/library/?'+new URLSearchParams({paper:paper.id});
    foot.append(draft);
  }
  if(bg.dataset.missing) foot.append(element('span','',t('建筑背景暂缺','Building artwork unavailable')));
  info.append(foot);panels.append(info,graph);scene.append(panels);ctx.root.append(scene);
  selectTab(ctx.state.tab || 'overview');
  ctx.onMount?.(()=>{
    info.scrollTop=ctx.state.infoScroll || 0;
    info.addEventListener('scroll',()=>{ctx.state.infoScroll=info.scrollTop;},{passive:true});
  });
}

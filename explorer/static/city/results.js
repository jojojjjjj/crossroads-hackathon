import {bindConcept} from './graph.js';

const paperMap = ctx => new Map(ctx.world.papers.map(paper => [paper.id, paper]));
const title = paper => paper?.name || paper?.title || '';
const element = (tag, cls, value) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value != null) node.textContent = value;
  return node;
};
function button(text, action, cls = 'rs-button') {
  const node = element('button', cls, text);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}
function icon(type) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  const paths = {
    route: 'M5 17l6-11 8 11M7.5 18h9M7 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm7-13a2 2 0 1 1-4 0 2 2 0 0 1 4 0Zm7 13a2 2 0 1 1-4 0 2 2 0 0 1 4 0Z',
    report: 'M6 3h9l4 4v14H6z M14 3v5h5 M9 12h7 M9 15h7 M9 18h4',
    all: 'M3 6h7l2 2h9v12H3z M4 6V4h7l2 2h7v2',
    search: 'M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z'
  };
  path.setAttribute('d', paths[type]); svg.append(path); return svg;
}
const labels = ctx => ({
  all: ctx.t('所有成果', 'All records'), route: ctx.t('研究路线', 'Research routes'),
  report: ctx.t('研究报告', 'Research reports'), seek: ctx.t('寻径', 'Discovery'),
  borrow: ctx.t('借径', 'Transfer'), open: ctx.t('开径', 'Exploration'),
  unclassified: ctx.t('未分类', 'Unclassified'), partial: ctx.t('部分内容', 'Partial record'),
  missing: ctx.t('文件缺失', 'File missing'), unreadable: ctx.t('读取失败', 'Read failed'),
});
function dateOf(ctx, item) {
  return item.date ? new Intl.DateTimeFormat(ctx.lang === 'zh' ? 'zh-CN' : 'en-GB', {
    year:'numeric',month:'short',day:'numeric',timeZone:'UTC'
  }).format(new Date(item.date)) : ctx.t('日期未登记', 'Date unavailable');
}
function stamp(ctx, item) {
  const l = labels(ctx);
  const box = element('div', 'rs-meta');
  box.append(element('span','rs-pill', l[item.mode]), element('span', '',
    (item.dateSource==='receipt'?ctx.t('运行完成','Run completed'):ctx.t('文件更新','File modified'))+' · '+dateOf(ctx,item)));
  if (item.status !== 'available') box.append(element('span','rs-warning',l[item.status]));
  return box;
}
function building(paper) {
  const frame = element('div', 'rs-building');
  if (paper?.placement?.assetUrl) {
    const img = element('img'); img.src = paper.placement.assetUrl; img.alt = '';
    frame.append(img);
  }
  return frame;
}
function sectionHeading(text) { return element('h3', 'rs-heading', text); }
function paperButton(ctx, papers, id) {
  if (!papers.has(id)) return element('span','rs-muted', (id ? id+' · ' : '')+ctx.t('当前目录未收录', 'Outside this catalog'));
  return button(title(papers.get(id)), () => ctx.go('paper', id), 'rs-paperlink');
}
function detailHead(ctx,item) {
  const box = element('div','rs-detailhead');
  const heading = element('div');
  const l = labels(ctx);
  heading.append(element('div','rs-kicker',l[item.kind]),element('h1','',item.title),stamp(ctx,item));
  const actions = element('div','rs-actions');
  actions.append(button(ctx.t('返回成果', 'All records'),()=>ctx.go('results')));
  if(item.related) actions.append(button(l[item.related]+' ↗',()=>ctx.go(item.related,item.id),'rs-button rs-primary'));
  box.append(heading,actions); return box;
}

async function renderIndex(ctx,host,papers) {
  const rows = (await ctx.api('/api/city/results?lang='+ctx.lang)).items;
  const l = labels(ctx), state = ctx.state;
  const rail = element('aside','rs-indexrail');
  rail.append(element('h1','',ctx.t('研究成果','Research archive')));
  const filters = element('nav','rs-railbuttons'), body = element('section','rs-indexbody');
  rail.append(filters);
  const main = element('div','rs-indexmain'), inspector = element('aside','rs-preview');
  const bar = element('div','rs-tools'), tabs = element('div','rs-tabs');
  const field = element('label','rs-field'), input = element('input');
  input.type = 'search'; input.value = state.search || ''; input.placeholder = ctx.t('搜索成果或论文','Search records or papers');
  input.setAttribute('aria-label', input.placeholder); field.append(icon('search'),input); bar.append(tabs,field);
  const count = element('p','rs-count'), table = element('div','rs-list');
  body.append(bar,count,table); main.append(body,inspector); host.append(rail,main); host.classList.add('rs-index');
  function refresh() {
    const kind = state.kind || 'all', mode = state.mode || 'all', query = (state.search || '').trim().toLowerCase();
    const available = rows.filter(r=>(kind==='all'||r.kind===kind)&&(mode==='all'||r.mode===mode)
      && [r.title,r.originalTitle,...r.paperIds.flatMap(id=>[id,title(papers.get(id))])].join(' ').toLowerCase().includes(query));
    filters.replaceChildren(...['all','route','report'].map(key=>{
      const b = button('',()=>{state.kind=key;refresh()},'rs-railbtn');
      b.append(icon(key),element('span','',l[key]),element('small','',rows.filter(r=>key==='all'||r.kind===key).length));
      b.setAttribute('aria-pressed',String(kind===key));return b;
    }));
    tabs.replaceChildren(...['all','seek','borrow','open'].map(key=>{
      const b=button(key==='all'?ctx.t('全部','All'):l[key],()=>{state.mode=key;refresh()},'rs-tab');
      b.setAttribute('aria-pressed',String(mode===key));return b;
    }));
    count.textContent=ctx.t('本机已保存的成果','Saved local records')+' · '+available.length+' / '+rows.length;
    const selected = available.find(r=>state.preview===r.kind+'/'+r.id) || available[0];
    table.replaceChildren();inspector.replaceChildren();
    if (!selected) {
      table.append(sectionHeading(rows.length ? ctx.t('没有匹配成果','No matching records') : ctx.t('尚无研究成果','No saved research')));
      if(rows.length)table.append(button(ctx.t('清除筛选','Clear filters'),()=>{Object.assign(state,{kind:'all',mode:'all',search:''});input.value='';refresh()}));
      else table.append(element('p','rs-muted',ctx.t('本机 agent 保存的研究路线与报告将在此列出。','Saved local agent routes and reports appear here.')));
      return;
    }
    for(const row of available) {
      const line=element('div','rs-row'); const active=row===selected;
      line.classList.toggle('rs-selected',active);
      const select=button('',()=>{state.preview=row.kind+'/'+row.id;refresh()},'rs-rowpick');
      const shape=element('span','rs-glyph');shape.append(icon(row.kind));
      const copy=element('span','rs-rowcopy');
      copy.append(element('small','',l[row.kind]+' / '+l[row.mode]),element('strong','',row.title));
      select.append(shape,copy);
      const day=element('time','rs-day',dateOf(ctx,row));
      const go=button(ctx.t('打开','Open')+' ↗',()=>ctx.go(row.kind,row.id),'rs-open');
      line.append(select,day,go);table.append(line);
    }
    const firstPaper=papers.get(selected.paperIds.find(id=>papers.get(id)?.placement?.assetUrl));
    inspector.append(building(firstPaper),element('small','rs-kicker',ctx.t('成果预览','Record preview')),
      element('h2','',selected.title),stamp(ctx,selected));
    const metadata=element('div','rs-previewmeta');
    metadata.append(element('span','',l[selected.kind]),
      element('span','',selected.count+' '+(selected.kind==='route'?ctx.t('个步骤','steps'):ctx.t('个章节','sections'))));
    inspector.append(metadata,element('small','rs-archivehost',selected.host || ''),button((selected.kind==='route'?ctx.t('打开路线','Read route'):ctx.t('阅读报告','Read report'))+' ↗',
      ()=>ctx.go(selected.kind,selected.id),'rs-button rs-primary'),sectionHeading(ctx.t('关联论文','Papers')));
    const links=element('div','rs-paperlinks');selected.paperIds.forEach(id=>links.append(paperButton(ctx,papers,id)));inspector.append(links);
  }
  input.addEventListener('input',()=>{state.search=input.value;refresh()});refresh();
}
function linkOut(url,label) {
  const a=element('a','rs-link',label+' ↗');a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a;
}
function citation(ctx,ref,papers,routeState={}) {
  const box=element('details','rs-citation');
  box.open=false;
  const summary=element('summary','',ref.label || ref.ref);box.append(summary);
  if(ref.paperId)box.append(paperButton(ctx,papers,ref.paperId));
  if(ref.url)box.append(linkOut(ref.url,ctx.t('打开引文原址','Open cited location')));
  else if(ref.localFile){
    box.append(element('p','rs-path',ref.localFile));
    if(ref.fileIssue) box.append(element('p','rs-warning',ctx.t('引用文件无法读取','Referenced file unreadable')));
    else box.append(element('pre','rs-localrecord',ref.localText));
  } else box.append(element('p','rs-muted',ctx.t('归档未附此引用文件','Referenced file is absent from the archive')+' · '+ref.ref));
  const list=element('div','rs-evlinks');
  ref.evidenceIds.forEach((eid,index)=>list.append(button(ctx.t('同位置证据','Evidence at location')+
    (ref.evidenceIds.length>1?' '+(index+1):'')+' →',()=>ctx.go('evidence',eid,{evidenceIds:ref.evidenceIds,relationLabel:ref.label,...routeState}),'rs-link')));
  box.append(list);return box;
}
function inline(text,refs,select) {
  const node=element('p');
  const pattern=/\[([^\]]+)\]\(<?([^)>\s]+)>?\)|\*\*(.+?)\*\*|`([^`]+)`/g;
  let offset=0;
  for(const match of text.matchAll(pattern)) {
    node.append(text.slice(offset,match.index));
    if(match[1]) {
      const ref=refs.get(match[2]);
      if(ref && select) node.append(button(match[1],()=>select(ref),'rs-inlineref'));
      else node.append(document.createTextNode(match[1]));
    } else node.append(element(match[3]?'strong':'code','',match[3]||match[4]));
    offset=match.index+match[0].length;
  }
  node.append(text.slice(offset));return node;
}
function shortPaper(papers,id) {
  const paper=papers.get(id);
  const aliases={'arxiv:2309.17453':'StreamingLLM','arxiv:2410.10819':'DuoAttention','arxiv:2502.14866':'LServe',
    'arxiv:2312.05516':'Pensieve','arxiv:2309.06180':'PagedAttention'};
  return aliases[id] || title(paper) || id;
}
function relationName(ctx,kind) {
  const names={MODIFIES:ctx.t('方法改进','Modification'),BUILDS_ON:ctx.t('方法继承','Method lineage'),
    SAME_PAPER_CONTEXT:ctx.t('同论文方法','Same-paper context'),SHARED_MECHANISM:ctx.t('共享机制','Shared mechanism')};
  return names[kind] || kind || ctx.t('关系待记录','Relation unspecified');
}
function originalLanguage(ctx,item) {
  if (item.sourceLanguage === 'en') return ctx.t('英文原文', 'English original');
  if (item.sourceLanguage === 'zh') return ctx.t('中文原文', 'Chinese original');
  return ctx.t('原始文件', 'Original file');
}
function renderRoute(ctx,host,item,papers) {
  const steps=item.steps || [];
  const split=element('div','rs-routelayout'), canvas=element('section','rs-routecanvas'), detail=element('aside','rs-stepdetail');
  host.append(split);split.append(canvas,detail);
  if(!steps.length){canvas.append(sectionHeading(ctx.t('路线步骤尚不可读','Route steps unavailable')),element('p','rs-muted',item.path));return;}
  const trace=element('div','rs-routegraph'), tabbar=element('div','rs-steptabs');
  canvas.append(sectionHeading(ctx.t('方法路线','Method route')),trace,tabbar);
  function draw(){
    const index=Math.min(Math.max(0,ctx.state.step||0),steps.length-1), s=steps[index];
    trace.replaceChildren();tabbar.replaceChildren();detail.replaceChildren();
    const addNode=(id,idx)=>{
      const node=button('',()=>{ctx.state.step=idx;draw()},'rs-stop');
      node.append(building(papers.get(id)),element('strong','',shortPaper(papers,id)||ctx.t('论文未登记','Paper unavailable')));
      if(idx===index)node.classList.add('active');trace.append(node);
    };
    steps.forEach((step,i)=>{
      if(!i || steps[i-1].destinationPaperId!==step.sourcePaperId || steps[i-1].candidate!==step.candidate)addNode(step.sourcePaperId,i);
      const edge=button(relationName(ctx,step.kind)+' →',()=>{ctx.state.step=i;draw()},'rs-connector');trace.append(edge);
      addNode(step.destinationPaperId,i);
      const b=button(ctx.t('步骤','Step')+' '+(i+1),()=>{ctx.state.step=i;draw()},'rs-tab');
      b.setAttribute('aria-pressed',String(i===index));tabbar.append(b);
    });
    detail.append(element('div','rs-kicker',ctx.t('当前步骤','Selected step')+' '+(index+1)+' / '+steps.length),
      element('h2','',shortPaper(papers,s.sourcePaperId)+' → '+shortPaper(papers,s.destinationPaperId)),
      element('span','rs-pill',relationName(ctx,s.kind)));
    if(s.direction)detail.append(element('p','rs-muted',({to_predecessor:ctx.t('路线向前序方法回溯','Traversing to the predecessor'),
      to_successor:ctx.t('路线向后续方法延伸','Traversing to the successor')})[s.direction]||s.direction));
    if(s.lines?.length) {
      detail.append(sectionHeading(ctx.t('路线笔记','Route notes')+' · '+originalLanguage(ctx,item)));
      for(const line of s.lines) {
        const note=inline(line,new Map());
        if(item.sourceLanguage) note.lang=item.sourceLanguage;
        detail.append(note);
      }
    }
    if(s.reported?.length) detail.append(sectionHeading(ctx.t('已有条件','Reported conditions')),element('p','',s.reported.join(' · ')));
    if(s.open?.length) detail.append(sectionHeading(ctx.t('待核对条件','Open conditions')),element('p','',s.open.join(' · ')));
    detail.append(sectionHeading(ctx.t('论文与知识点','Papers & methods')));
    for(const side of ['source','destination']){
      if(s[side+'PaperId'])detail.append(paperButton(ctx,papers,s[side+'PaperId']));
      if(s[side+'MethodId']) {
        const methodId=s[side+'MethodId'], methodLabel=ctx.t('方法知识点','Method')+' · '+methodId;
        if (!papers.has(s[side+'PaperId'])) {
          detail.append(element('p','rs-muted',methodLabel));
          continue;
        }
        const pick=element('button','rs-methodpick',methodLabel);
        pick.type='button';pick.setAttribute('aria-pressed',String(ctx.state.selectedMethod===methodId));
        const hint=element('small','rs-methodhint',ctx.t('已选中 · 双击进入知识中心','Selected · Double-click to open'));
        hint.hidden=ctx.state.selectedMethod!==methodId;
        bindConcept(ctx,pick,{id:methodId,label:methodId},()=>{
          ctx.state.selectedMethod=methodId;
          detail.querySelectorAll('.rs-methodpick').forEach(b=>b.setAttribute('aria-pressed',String(b===pick)));
          detail.querySelectorAll('.rs-methodhint').forEach(el=>el.hidden=el!==hint);
        });
        detail.append(pick,hint);
      }
    }
    detail.append(sectionHeading(ctx.t('原文依据','Original sources')));
    for(const side of ['source','destination']){
      const group=element('div','rs-refs');group.append(element('small','rs-muted',side==='source'?ctx.t('出发方法','From method'):ctx.t('到达方法','To method')));
      if(!s[side]?.length)group.append(element('p','rs-muted',ctx.t('该端点尚无定位','No recorded location at this endpoint')));
      else s[side].forEach(ref=>group.append(citation(ctx,ref,papers,{sourcePaperId:s.sourcePaperId,targetPaperId:s.destinationPaperId})));
      detail.append(group);
    }
  }
  draw();
  const footer=element('div','rs-routefoot');
  if(item.crossPrimary==='coverage_gap')footer.append(element('p','rs-warning',ctx.t('本次跨领域检索存在覆盖缺口，此路线为领域内结果。','The cross-domain search recorded a gap. This route is within its domain.')));
  if(Object.keys(item.conditions||{}).length){
    footer.append(sectionHeading(ctx.t('部署条件','Deployment conditions')));
    const tags=element('div','rs-conditions');
    for(const [key,status] of Object.entries(item.conditions)){
      const display={partial:ctx.t('部分支持','Partial'),supported:ctx.t('有依据','Supported'),unknown:ctx.t('待验证','Unknown')}[status]||status;
      tags.append(element('span','rs-condition '+(status==='unknown'?'pending':''),key.replaceAll('_',' ')+' · '+display));
    }
    footer.append(tags);
  }
  footer.append(element('small','rs-path',item.path));canvas.append(footer);
}
function renderReport(ctx,host,item,papers) {
  const shell=element('div','rs-reportbody');
  if(item.r6) {
    const bar=element('div','rs-editions');
    const show=(edition)=>{
      ctx.state.reportEdition=edition;ctx.state.reportScroll=0;ctx.state.tocScroll=0;ctx.state.sourceScroll=0;ctx.state.ref='';
      for(const b of bar.children)b.setAttribute('aria-pressed',String(b.dataset.edition===edition));
      shell.replaceChildren();reportDocument(ctx,shell,edition==='r6'?item.r6:item,papers);
    };
    for(const key of ['card','r6']){
      const b=button(key==='card'?ctx.t('Agent 研究卡','Agent topic card'):ctx.t('R6 完整报告','Full R6 report'),()=>show(key),'rs-tab');
      b.dataset.edition=key;b.setAttribute('aria-pressed',String((ctx.state.reportEdition||'card')===key));bar.append(b);
    }
    host.append(bar);
  }
  host.append(shell);
  reportDocument(ctx,shell,item.r6&&ctx.state.reportEdition==='r6'?item.r6:item,papers);
}
function reportDocument(ctx,host,item,papers) {
  const grid=element('div','rs-reading'), contents=element('nav','rs-toc'), body=element('article','rs-document'), sources=element('aside','rs-sources');
  grid.append(contents,body,sources);host.append(grid);
  const refs=new Map((item.citations||[]).map(r=>[r.ref,r]));
  contents.append(sectionHeading(ctx.t('目录','Contents')));
  const kind=item.edition==='r6'?ctx.t('R6 报告','R6 report'):ctx.t('研究卡','Topic card');
  const title=element('h2','rs-originaltitle',item.originalTitle||item.title);
  if(item.sourceLanguage && item.originalTitle) title.lang=item.sourceLanguage;
  body.append(element('small','rs-kicker',kind+' · '+originalLanguage(ctx,item)),title,element('small','rs-path',item.path));
  sources.append(sectionHeading(ctx.t('引用与证据','Citations & evidence')));
  const cards=new Map();
  for(const ref of refs.values()){const card=citation(ctx,ref,papers);cards.set(ref.ref,card);sources.append(card);}
  if(!refs.size)sources.append(element('p','rs-muted',ctx.t('报告未提供引文定位。','No citations recorded.')));
  function choose(ref){for(const [key,card] of cards)card.open=key===ref.ref;ctx.state.ref=ref.ref;const c=cards.get(ref.ref);if(c)sources.scrollTop+=c.getBoundingClientRect().top-sources.getBoundingClientRect().top-12;}
  for(const s of (item.sections||[])){
    const label=s.heading||ctx.t('导言','Introduction'), block=element('section','rs-section');
    const anchor=button(label,()=>{body.scrollTop+=block.getBoundingClientRect().top-body.getBoundingClientRect().top-16},'rs-tocitem');
    if(item.sourceLanguage) { if(s.heading) anchor.lang=item.sourceLanguage; block.lang=item.sourceLanguage; }
    contents.append(anchor);block.append(element('h3','',label));
    s.lines.forEach(line=>block.append(inline(line,refs,choose)));body.append(block);
  }
  if(!item.sections?.length)body.append(element('p','rs-warning',ctx.t('报告正文尚不可读。','Report body unavailable.')));
  if(ctx.state.ref&&cards.has(ctx.state.ref))cards.get(ctx.state.ref).open=true;
  for(const [node,key] of [[contents,'tocScroll'],[body,'reportScroll'],[sources,'sourceScroll']]){
    node.addEventListener('scroll',()=>{ctx.state[key]=node.scrollTop},{passive:true});
    if(host.isConnected) node.scrollTop=ctx.state[key]||0;
    else ctx.onMount(()=>{node.scrollTop=ctx.state[key]||0});
  }
}
export async function render(ctx){
  const host=element('div','rs-page'), papers=paperMap(ctx);
  ctx.root.append(host);
  if(ctx.page==='results'){await renderIndex(ctx,host,papers);return;}
  const item=await ctx.api('/api/city/'+ctx.page+'?id='+encodeURIComponent(ctx.id)+'&lang='+ctx.lang);
  host.classList.add('rs-detail');host.append(detailHead(ctx,item));
  if(ctx.page==='route')renderRoute(ctx,host,item,papers);
  else renderReport(ctx,host,item,papers);
}

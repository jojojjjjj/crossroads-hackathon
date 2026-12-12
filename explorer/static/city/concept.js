import {renderGraph, element, button as action} from './graph.js';
import {buildingBackdrop, reportedMetrics} from './paper.js';
import {reviewNotes} from './review-notes.js';

function term(t, type) {
  const labels = {
    method: ['论文方法', 'Paper method'], finding: ['研究发现', 'Research finding'],
    mechanism: ['公共机制', 'Shared mechanism'], DESCRIBES: ['描述方法', 'Describes method'],
    REPORTS: ['报告发现', 'Reports finding'], USES_MECHANISM: ['使用机制', 'Uses mechanism'],
    BUILDS_ON: ['继承自', 'Builds on'], MODIFIES: ['改进或修改', 'Modifies'],
    OPPOSES: ['对立', 'Opposes'], CONTRADICTS: ['相矛盾', 'Contradicts'],
  };
  return labels[type] ? t(...labels[type]) : type;
}

function index(rows) {
  return new Map(rows.map(item => [item.id, item]));
}

function paperName(paper) {
  return paper.name || paper.title || paper.id;
}

function navigateEvidence(ctx, evidenceId, relationLabel, evidenceIds, paperId, targetPaperId) {
  ctx.go('evidence', evidenceId, {paperId, conceptId:ctx.id, relationLabel, evidenceIds, sourcePaperId:paperId, targetPaperId});
}

function semanticGroups(ctx, record, papers) {
  const {t} = ctx;
  const paperNodes = new Map(), conceptNodes = new Map();
  const paperEdges = [], conceptEdges = [];
  const related = index(record.relatedConcepts);
  const endpoints = new Map([[record.id, record.name], ...[...papers].map(([id,p]) => [id,paperName(p)]),
    ...record.relatedConcepts.map(c => [c.id, c.name])]);
  function addPaper(paperId, relation, label, from, to) {
    const p = papers.get(paperId);
    if (!p) return;
    paperNodes.set(p.id, {id:p.id, label:paperName(p), type:'paper', description:p.title});
    paperEdges.push({...relation, id:'paper:' + relation.id, assertionId:relation.id, from, to, label, source:relation.source || ''});
  }
  for (const relation of record.relations) {
    const {subject, object, kind} = relation;
    if (subject !== record.id && object !== record.id) continue;
    const other = subject === record.id ? object : subject;
    if (papers.has(other)) addPaper(other, relation, term(t,kind), subject, object);
    if (related.has(other)) {
      const node = related.get(other);
      conceptNodes.set(other, {id:other, label:node.name, type:'concept', description:node.description});
      conceptEdges.push({...relation, from:subject, to:object, label:term(t,kind)});
    }
    // Project the reviewed method's use onto its owning paper. Keep the original assertion and method.
    if (record.type === 'mechanism' && kind === 'USES_MECHANISM' && object === record.id) {
      addPaper(relation.sourcePaperId, relation, t('通过方法使用','Uses via method'), relation.sourcePaperId, record.id);
    }
  }
  if (record.paperId && papers.has(record.paperId) && !paperNodes.has(record.paperId)) {
    const kind = record.type === 'finding' ? 'REPORTS' : 'DESCRIBES';
    addPaper(record.paperId, {id:kind + '/' + record.id, kind, subject:record.paperId, object:record.id,
      sourcePaperId:record.paperId, evidenceIds:record.evidenceIds}, term(t,kind), record.paperId, record.id);
  }
  const groups = [];
  if (paperNodes.size) groups.push({id:'papers', label:t('来源论文','Source papers'), kind:'paper',
    nodes:[...paperNodes.values()], edges:paperEdges, open:paperNodes.size <= 9});
  if (conceptNodes.size) groups.push({id:'concepts', label:t('相关知识点','Related concepts'), kind:'knowledge',
    nodes:[...conceptNodes.values()], edges:conceptEdges, open:conceptNodes.size <= 6});
  for (const group of groups) {
    for (const edge of group.edges) {
      const direction = [endpoints.get(edge.subject) || edge.subject, endpoints.get(edge.object) || edge.object].join(' → ');
      edge.description = [direction,edge.scope].filter(Boolean).join(' · ');
      if (edge.source === 'reviewed_record') edge.source = t('已审读记录','Reviewed record');
    }
  }
  return groups;
}

// Mirror paper and knowledge neighbors across the central concept. Every leaf keeps its slot when groups fold.
function conceptLayout(groups) {
  const slots = new Map();
  const groupPositions = [];
  for (const group of groups) {
    const side = group.id === 'papers' ? -1 : 1;
    groupPositions.push([0,side*66]);
    const nodes = [...group.nodes].sort((a,b) => a.id.localeCompare(b.id));
    for (let start=0; start<nodes.length; start+=3) {
      const row = nodes.slice(start,start+3);
      row.forEach((node,column) => {
        const x = (column-(row.length-1)/2)*150;
        const y = side*(125+53*Math.floor(start/3));
        slots.set([node.type,node.id].join('\n'),[x,y]);
      });
    }
  }
  return {groupPositions, slots};
}

function binding(ctx, record, papers, artAvailable) {
  const {t} = ctx;
  const publicScope = record.type === 'mechanism';
  const block = element('section', 'kc-binding');
  const paper = papers.get(record.backgroundPaperId) || ctx.world.papers.find(p => p.id === record.backgroundPaperId);
  if (!paper) {
    block.append(element('strong', '', t('背景待指定','Background unassigned')));
    return block;
  }
  const placement = ctx.world.papers.find(p => p.id === paper.id)?.placement;
  if (artAvailable && placement?.assetUrl) {
    const image = element('img', 'kc-binding-art');
    image.src = placement.assetUrl; image.alt = '';
    block.append(image);
  }
  const body = element('div','kc-binding-body');
  body.append(element('span','kc-kicker', publicScope ? t('场景代表论文','Representative paper') : t('来源论文建筑','Source paper building')),
    action(paperName(paper), 'kc-paper-link', () => ctx.go('paper', paper.id)));
  if (publicScope) body.append(element('small','',t('建筑仅作背景，代表映射不表示首创或唯一归属。',
    'The building illustrates this setting. Its designation implies neither priority nor sole authorship.')));
  if (!artAvailable || !placement?.assetUrl) body.append(element('small','',t('建筑素材暂缺','Building artwork unavailable')));
  block.append(body);
  if (placement) block.append(action(publicScope ? t('定位代表论文','Locate representative') : t('定位来源论文','Locate source'),
    'kc-locate', () => ctx.locate(paper.id)));
  return block;
}

function sectionTitle(title, count) {
  const h = element('h2', 'kc-section-title', title);
  if (count !== undefined) h.append(element('span', 'kc-count', String(count)));
  return h;
}

function sources(ctx, record, papers, witnesses) {
  const {t} = ctx;
  const section = element('section','kc-sources');
  section.append(sectionTitle(t('论文与原文依据','Papers and evidence'), papers.size));
  if (!papers.size) section.append(element('p','kc-muted',t('尚无来源论文登记。','No source paper is registered.')));
  const usageByPaper = new Map();
  for (const relation of record.relations) {
    if (relation.kind !== 'USES_MECHANISM' || relation.object !== record.id) continue;
    if (!usageByPaper.has(relation.sourcePaperId)) usageByPaper.set(relation.sourcePaperId, []);
    usageByPaper.get(relation.sourcePaperId).push(relation);
  }
  const related = index(record.relatedConcepts);
  for (const p of papers.values()) {
    const row = element('article','kc-source-row');
    const heading = element('div','kc-source-heading');
    heading.append(element('span','kc-page-icon'));
    heading.append(action(paperName(p), 'kc-paper-link', () => ctx.go('paper',p.id)));
    if (p.date) heading.append(element('time','kc-source-year',p.date.slice(0,4)));
    row.append(heading);
    const usages = usageByPaper.get(p.id) || [];
    for (const usage of usages) {
      const method = related.get(usage.subject);
      if (method || usage.scope) {
        const note = [method?.name, usage.scope].filter(Boolean).join(' · ');
        row.append(element('p','kc-usage',note),reviewNotes(ctx,
          [method?.originalReview?.name || method?.name,usage.originalScope || usage.scope].filter(Boolean),
          [method?.name,usage.scope].filter(Boolean)));
      }
    }
    if (!usages.length && p.title !== paperName(p)) row.append(element('p','kc-usage',p.title));
    const evidenceIds = [...witnesses.values()].filter(e => e.paperId === p.id).map(e => e.id);
    const links = element('div','kc-evidence-links');
    for (const id of evidenceIds) {
      const ev = witnesses.get(id);
      const label = ev.locator || t('查看原文依据','Read evidence');
      links.append(action(label + ' ↗','kc-evidence-link',() => navigateEvidence(ctx,id,record.name,evidenceIds,p.id)));
    }
    if (!evidenceIds.length) links.append(element('small','kc-muted',t('尚无关联原文片段','No linked source passage')));
    row.append(links); section.append(row);
  }
  const unassigned = [...witnesses.values()].filter(e => !papers.has(e.paperId));
  for (const ev of unassigned) section.append(action((ev.locator || ev.id) + ' ↗','kc-evidence-link',
    () => navigateEvidence(ctx,ev.id,record.name,unassigned.map(e => e.id),ev.paperId)));
  return section;
}

function detailList(ctx, title, values, originals) {
  const section = element('section','kc-facts');
  section.append(sectionTitle(title));
  const list = element('ul','');
  for (const value of values) list.append(element('li','',value));
  section.append(list,reviewNotes(ctx,originals,values));
  return section;
}

export async function render(ctx) {
  const {t,state} = ctx;
  const record = await ctx.api('/api/city/concept?id=' + encodeURIComponent(ctx.id) + '&lang=' + ctx.lang);
  ctx.setTitle?.(record.name);
  const backdrop = await buildingBackdrop(ctx,record.backgroundPaperId);
  const papers = index(record.papers), witnesses = index(record.evidence);
  const groups = semanticGroups(ctx,record,papers);
  const scene = element('div','city-scene kc-scene');
  scene.dataset.conceptId = record.id;
  scene.dataset.backgroundPaperId = record.backgroundPaperId || '';
  const panels = element('div','city-scene-panels');
  const info = element('article', 'city-scene-info kc-info');
  const title = element('header','kc-title');
  if (record.name.length > 90) title.classList.add('kc-long-title');
  title.append(element('span','kc-kicker',t('知识点中心','Knowledge centre')),
    element('h1','',record.name),element('span','kc-scope',term(t,record.type)));
  title.append(reviewNotes(ctx,record.originalReview?.name,record.name));
  info.append(title);
  if (record.description && record.description !== record.name) {
    const intro = element('section','kc-intro');
    intro.append(element('span','kc-kicker',t('审读记录','Review notes')),element('p','',record.description),
      reviewNotes(ctx,record.originalReview?.description,record.description));
    info.append(intro);
  }
  if (record.bottleneck) info.append(detailList(ctx,t('研究瓶颈','Bottleneck'),[record.bottleneck],record.originalReview?.bottleneck));
  if (record.conditions?.length) info.append(detailList(ctx,t('适用条件','Conditions'),record.conditions,record.originalReview?.conditions));
  if (record.costs?.length) info.append(detailList(ctx,t('代价与限制','Costs and limits'),record.costs,record.originalReview?.costs));
  info.append(reportedMetrics(ctx,record.metrics));
  info.append(binding(ctx,record,papers,!backdrop.dataset.missing),sources(ctx,record,papers,witnesses));
  const right = element('section','city-scene-graph kc-graph');
  const graphHost = element('div','kc-graph-host');
  right.append(graphHost);
  const subtitle = t('关联论文 ' + papers.size + ' 篇 · 相关知识点 ' + record.relatedConcepts.length + ' 个',
    papers.size + ' linked papers · ' + record.relatedConcepts.length + ' related concepts');
  renderGraph(ctx, graphHost, {center:{id:record.id,type:'concept',label:record.name},
    title:t('知识点图谱','Concept graph'), subtitle, groups, layout:conceptLayout(groups)});
  panels.append(info,right);
  scene.append(backdrop,panels);
  ctx.root.append(scene);
  ctx.onMount(() => {
    info.scrollTop=state.infoScroll || 0;
    const save=() => {state.infoScroll=info.scrollTop;};
    info.addEventListener('scroll',save,{passive:true});
    return () => info.removeEventListener('scroll',save);
  });
}

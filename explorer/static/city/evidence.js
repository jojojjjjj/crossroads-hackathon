import {relationLabels} from './paper.js';
import {reviewNotes} from './review-notes.js';

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

const glyphs = {
  book: ['M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1z', 'M12 6v14'],
  paper: ['M5 3h10l4 4v14H5z', 'M14 3v5h5M8 12h8M8 16h6'],
  arrow: ['M7 17 18 6M7 6h11v11'],
  pin: ['M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0z', 'M14 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z'],
  layers: ['m3 8 9-5 9 5-9 5z', 'm3 12 9 5 9-5M3 16l9 5 9-5'],
};
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  for (const d of glyphs[name]) {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    path.setAttribute('d', d);
    svg.append(path);
  }
  return svg;
}
function button(text, fn, cls) {
  const control = el('button', cls, text);
  control.type = 'button';
  control.addEventListener('click', fn);
  return control;
}
function sourceLink(raw, text) {
  if (!raw) return null;
  let url;
  try { url = new URL(raw); } catch { return null; }
  if (!['https:', 'http:'].includes(url.protocol)) return null;
  const link = el('a', 'ev-source-link', text);
  link.href = url.href;
  link.rel = 'noopener noreferrer'; link.target = '_blank';
  link.append(icon('arrow'));
  return link;
}
function termRow(list, label, value, code = false) {
  if (!value) return;
  const row = el('div');
  row.append(el('dt', null, label), el('dd', code ? 'ev-mono' : null, value));
  list.append(row);
}
function matchingPassage(text, needle, excerpt) {
  const p = el('p', 'ev-original-text');
  if (excerpt) p.append(document.createTextNode('… '));
  // Whitespace in a PDF's text layer may differ across physical lines.
  const terms = String(needle || '').trim().split(/\s+/).filter(Boolean);
  const pattern = terms.map(s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s+');
  const match = pattern && new RegExp(pattern, 'iu').exec(text);
  if (match) {
    p.append(document.createTextNode(text.slice(0, match.index)), el('mark', null, match[0]),
      document.createTextNode(text.slice(match.index + match[0].length)));
  } else {
    p.append(document.createTextNode(text));
  }
  if (excerpt) p.append(document.createTextNode(' …'));
  return p;
}
const sourceId = item => typeof item === 'string' ? item : item?.id;

export async function render(ctx) {
  const {state, t} = ctx;
  const byId = new Map(ctx.world.papers.map(paper => [paper.id, paper]));
  const ids = [...new Set([ctx.id, ...(state.evidenceIds || []).map(sourceId)].filter(Boolean))];
  const requested = ids.includes(state.readerEvidence) ? state.readerEvidence : ctx.id;
  const witnessUrl = id => '/api/city/evidence?id=' + encodeURIComponent(id);
  const labels = new Map();
  const cached = new Map();
  const initial = await ctx.api(witnessUrl(requested));
  cached.set(initial.id, initial);
  const knowledgeKinds = {
    DESCRIBES: ['描述方法', 'Describes method'],
    REPORTS: ['报告发现', 'Reports finding'],
    USES_MECHANISM: state.relationId?.startsWith('paper:')
      ? ['通过方法使用', 'Uses via method'] : ['使用机制', 'Uses mechanism'],
  };
  const relationKind = relationLabels[state.relationKind] || knowledgeKinds[state.relationKind];
  let contextLabel = relationKind ? t(...relationKind) : state.relationLabel;
  if (state.conceptId) {
    try {
      const concept = await ctx.api('/api/city/concept?id=' + encodeURIComponent(state.conceptId));
      contextLabel = concept.name;
    } catch (error) {
      if (ctx.signal.aborted) throw error;
      // The witness remains readable if its parent concept has left the catalog.
    }
  }
  if (ids.length === 1 && initial.paperId && !state.conceptId && !state.relationId && !state.relationLabel) {
    // Direct links can browse the other published passages for this paper, including their locators.
    const paper = await ctx.api('/api/city/paper?id=' + encodeURIComponent(initial.paperId));
    for (const item of paper.evidence || []) {
      const id = sourceId(item);
      if (id && !ids.includes(id)) ids.push(id);
    }
    for (const item of paper.evidence || []) {
      if (item?.id && !cached.has(item.id)) labels.set(item.id, item);
    }
  }

  const view = el('section', 'ev-view');
  const header = el('header', 'ev-heading');
  const title = el('h1', null, t('证据与原文', 'Evidence reader'));
  title.prepend(icon('book'));
  const site = el('span', 'ev-heading-sub', t('原文定位与审读记录', 'Source locations and review records'));
  header.append(title, site);
  const body = el('div', 'ev-body');
  const aside = el('aside', 'ev-sidebar');
  const right = el('section', 'ev-reading');
  body.append(aside, right);
  view.append(header, body);
  ctx.root.append(view);

  let current = initial, serial = 0;
  if (state.excerptOnly == null) state.excerptOnly = true;
  let zoom = [90, 100, 115, 130, 145].includes(state.readerZoom) ? state.readerZoom : 100;
  function showPaper(id, short = false) {
    const paper = byId.get(id);
    if (!paper) return null;
    const name = short ? (paper.name || paper.title) : paper.title;
    const b = button(name, () => ctx.go('paper', id), 'ev-paper');
    b.title = paper.originalTitle || paper.title;
    b.prepend(icon('paper'));
    return b;
  }
  function drawAside() {
    aside.replaceChildren();
    const section = el('section', 'ev-context');
    section.append(el('h2', null, t('关系上下文', 'Reading context')));
    if (contextLabel) section.append(el('p', 'ev-context-label', contextLabel));
    const source = state.sourcePaperId || state.subjectPaperId || state.paperId || current.paperId;
    const papers = [...new Set([source, state.targetPaperId].filter(Boolean))].map(id => showPaper(id,true)).filter(Boolean);
    if (papers.length) {
      const chain = el('div', 'ev-chain');
      for (const b of papers) chain.append(b);
      section.append(chain);
    }
    aside.append(section);
    const list = el('section','ev-evidence-list');
    const heading = el('div','ev-list-heading');
    heading.append(el('h2', null, t('证据片段','Evidence passages')), el('span','ev-count',ids.length));
    list.append(heading);
    const choices = el('div','ev-choices');
    for (const [i, id] of ids.entries()) {
      const row = cached.get(id) || labels.get(id);
      const selected = current.id === id;
      const b = button('', () => select(id), 'ev-choice');
      b.setAttribute('aria-pressed',String(selected));
      b.dataset.evidenceId = id;
      const top = el('span','ev-choice-top');
      const number = el('span','ev-number', String(i+1).padStart(2,'0'));
      const locator = row?.locator || t('证据片段','Evidence passage') + ' ' + (i+1);
      top.append(number, el('strong',null,locator));
      b.append(top);
      const detail = row?.paraphrase || row?.needle;
      if (detail) {
        const note=el('span','ev-choice-note',detail);
        if (ctx.lang==='en' && /\p{Script=Han}/u.test(detail)) {
          note.lang='zh-CN';
          b.append(el('small','ev-choice-origin','Original review note · Chinese'));
        } else if (row?.originalParaphrase && row.originalParaphrase!==detail &&
            ctx.lang==='en' && /\p{Script=Han}/u.test(row.originalParaphrase)) {
          b.append(el('small','ev-choice-origin','Translated review note'));
        }
        b.append(note);
      }
      choices.append(b);
    }
    list.append(choices);
    aside.append(list);
    const details = el('details','ev-provenance');
    details.open = Boolean(state.showProvenance);
    details.ontoggle = () => { state.showProvenance = details.open; };
    const summary = el('summary',null,t('版本与来源信息','Version and provenance'));
    summary.prepend(icon('layers'));
    const meta = el('dl','ev-metadata');
    termRow(meta,t('文档','Document'),current.documentId,true);
    termRow(meta,t('版本','Version'),current.version);
    if(current.originalLocator && current.originalLocator!==current.locator) {
      termRow(meta,t('归档原始定位','Original recorded locator'),current.originalLocator);
    }
    termRow(meta,t('文档指纹','Document SHA-256'),current.sha256,true);
    termRow(meta,t('证据记录','Witness ID'),current.id,true);
    termRow(meta,t('审读记录版本','Reviewed record revision'),current.review?.fact_revision_id,true);
    termRow(meta,t('审读者','Reviewer'),current.review?.reviewer);
    details.append(summary, meta);
    aside.append(details);
  }

  function drawRight() {
    right.replaceChildren();
    const bar = el('div', 'ev-reader-bar');
    const locator = el('div','ev-location',current.locator || t('未记录精确位置','No precise locator recorded'));
    locator.prepend(icon('pin'));
    const controls = el('div','ev-toolbar');
    const sizes = [90,100,115,130,145];
    const scale = el('output','ev-scale',zoom+'%');
    const stack = el('div','ev-scale-controls');
    const changeSize = n => {
      zoom = sizes[Math.max(0,Math.min(sizes.length-1,sizes.indexOf(zoom)+n))];
      state.readerZoom = zoom;
      updateSize();
    };
    const smaller = button('−', () => changeSize(-1), 'ev-resize');
    const larger = button('+', () => changeSize(1), 'ev-resize');
    smaller.setAttribute('aria-label', t('缩小原文字号','Decrease text size'));
    larger.setAttribute('aria-label', t('放大原文字号','Increase text size'));
    stack.append(smaller, scale, larger);
    if (current.localPassage && current.context) {
      const fullLabel = current.page
        ? t('定位到第 ' + current.page + ' 页', 'Go to page ' + current.page)
        : t('定位到本节', 'Go to section');
      controls.append(button(state.excerptOnly ? fullLabel : t('返回片段', 'Back to passage'), () => {
        state.excerptOnly = !state.excerptOnly;
        state.readerScroll = 0;
        drawRight();
        if (!state.excerptOnly) {
          const mark = right.querySelector('.ev-original-text mark');
          mark?.scrollIntoView({block:'center', inline:'nearest'});
        }
      },'ev-switch'));
    }
    controls.append(stack);
    const online = sourceLink(current.sourceUrl || current.documentUrl,t('打开在线原文','Open published source'));
    if (online) controls.append(online);
    bar.append(locator, controls);
    right.append(bar);

    const scroll = el('div','ev-scroll');
    const article = el('article','ev-sheet');
    const paper = byId.get(current.paperId);
    const journal = el('div', 'ev-document-type');
    journal.append(icon('paper'), el('span',null,[current.sourceFormat?.toUpperCase(), current.version].filter(Boolean).join('  ·  ') || t('来源文档', 'Source document')));
    article.append(journal);
    article.append(el('h2','ev-document-title',paper?.originalTitle || current.paperTitle || current.paperId));
    const authors = (paper?.authors || []).slice(0,3).join(', ') + (paper?.authors?.length>3 ? ' et al.' : '');
    const byline = [authors, paper?.date].filter(Boolean).join('   ·   ');
    if (byline) article.append(el('div','ev-byline',byline));
    const text = el('section','ev-passage');
    const passageTitle = el('h3');
    passageTitle.append(el('span','ev-source-label',t('原文', 'Original text')));
    const locked = !current.localPassage || state.excerptOnly;
    passageTitle.append(el('span',null,locked ? t('已存档片段','Archived passage') : t('本机锁定原文','Locally pinned source')));
    text.append(passageTitle);
    const context = Array.isArray(current.context) ? current.context.join('') : current.context;
    if (context || current.localPassage) {
      const raw = !locked ? current.localPassage : (context || current.localPassage);
      text.append(matchingPassage(raw,current.needle,Boolean(locked && context)));
    } else {
      text.append(el('p','ev-missing',t('本机未保存此处的原文片段。','No archived passage is available at this location.')));
    }
    article.append(text);
    if (current.paraphrase) {
      const note = el('section','ev-review-note');
      const h = el('h3',null,t('已审读释义','Reviewed summary'));
      const annotation=el('p',null,current.paraphrase);
      if (ctx.lang==='en' && /\p{Script=Han}/u.test(current.paraphrase)) annotation.lang='zh-CN';
      note.append(h, annotation, reviewNotes(ctx,current.originalParaphrase,current.paraphrase));
      article.append(note);
    }
    const foot = el('footer','ev-sheet-foot');
    const hasTranslation = Boolean(current.translation?.text && current.translation?.source);
    if (hasTranslation) {
      const translation = el('section','ev-review-note');
      translation.append(el('h3',null,t('译文','Translation')+' · '+current.translation.source),el('p',null,current.translation.text));
      article.append(translation);
    } else {
      foot.append(el('span',null,t('未收录原文译本','No source translation on record')));
    }
    if (!online) foot.append(el('span',null,t('未登记在线原文链接','No published source URL on record')));
    foot.append(el('span','ev-foot-locator',current.anchor || (current.page ? 'p. '+current.page : '')));
    article.append(foot);
    scroll.append(article);
    right.append(scroll);
    scroll.scrollTop = state.readerScroll || 0;
    scroll.addEventListener('scroll', () => {state.readerScroll=scroll.scrollTop;}, {passive:true});
    function updateSize() {
      article.style.setProperty('--ev-font-scale', zoom/100);
      scale.value=zoom+'%'; scale.textContent=zoom+'%';
      smaller.disabled=zoom===sizes[0]; larger.disabled=zoom===sizes.at(-1);
    }
    updateSize();
  }

  async function select(id) {
    const turn = ++serial;
    if (id === current.id) return;
    try {
      const item = cached.get(id) || await ctx.api(witnessUrl(id));
      if (ctx.signal.aborted || turn !== serial) return;
      cached.set(id,item);
      current=item;
      state.readerEvidence=id;
      state.readerScroll=0;
      drawAside();
      drawRight();
    } catch (error) {
      if (ctx.signal.aborted || turn !== serial) return;
      const issue = el('p','ev-missing',t('这条证据暂时无法读取。可再次选择以重试。','This passage could not be loaded. Select it again to retry.'));
      issue.setAttribute('role','alert');
      aside.querySelector('.ev-missing')?.remove();
      aside.append(issue);
    }
  }
  drawAside();
  drawRight();
  ctx.onMount(() => {
    const scroll = right.querySelector('.ev-scroll');
    if (scroll) scroll.scrollTop = state.readerScroll || 0;
  });
}

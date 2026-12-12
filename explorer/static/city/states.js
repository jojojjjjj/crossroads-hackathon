import {el, icon} from './ui.js';

function action(label, callback, disabled = false) {
  const button = el('button', 'city-button', label);
  button.type = 'button';
  button.disabled = disabled;
  button.addEventListener('click', callback);
  return button;
}

export function render(ctx) {
  const {root, t, world} = ctx;
  const papers = world.papers;
  const catalogOnly = papers.filter(p => p.reviewStatus === 'catalog_only');
  const reviewed = papers.filter(p => p.reviewStatus === 'reviewed');
  const section = el('section', 'state-guide');
  const header = el('header', 'state-hero');
  header.append(el('h1', '', t('导航与页面状态', 'Navigation & coverage')),
    el('p', '', t('在城镇、论文和原文之间浏览时，可随时回到进入地图的位置。',
      'Return to the map where you entered, even after following a paper through several sources.')));
  const landscape = el('div', 'state-skyline');
  landscape.setAttribute('aria-hidden', 'true');
  for (const domain of world.domains.slice(0, 6)) {
    const src = papers.find(p => p.branchKey === domain.id && p.placement?.assetUrl)?.placement.assetUrl;
    if (src) {
      const img = el('img'); img.src = src; img.alt = ''; landscape.append(img);
    }
  }
  header.append(landscape);
  const grid = el('div', 'state-grid');
  const card = (symbol, title, description, content, buttons = []) => {
    const block = el('article', 'state-card');
    const heading = el('h2'); heading.append(icon(symbol), document.createTextNode(title));
    block.append(heading, el('p', '', description));
    if (content) block.append(el('strong', 'state-value', content));
    const actions = el('div', 'state-actions'); actions.append(...buttons); block.append(actions);
    grid.append(block);
  };
  card('map', t('地图入口', 'Map entry'), t('回地图恢复原有视口和选中建筑。直接打开链接时，从世界总览开始。',
    'Return to the original viewport and selected building. A direct link starts at the world overview.'), '',
    [action(t('回地图', 'Return to map'), ctx.returnMap)]);
  card('back', t('访问记录', 'Visit history'), t('上一步按访问顺序恢复图谱、展开分组和阅读位置。也可使用浏览器的前进与后退。',
    'Back restores the graph, open groups and reading position for that visit. Browser history follows the same trail.'), '',
    [action(t('上一步', 'Back'), ctx.back, !ctx.canBack)]);
  card('target', t('定位建筑', 'Locate a building'), t('从论文或论文库定位其地块。定位操作会保留先前的地图入口。',
    'Locate a paper from its scene or the library. Its address and your original map entry are saved separately.'), '',
    [action(t('打开论文库', 'Open library'), () => ctx.go('library'))]);
  card('library', t('尚未审读', 'Catalog coverage'), t('仅入目录的论文可查看来源与已登记的引用。方法和发现随审读补充。',
    'Catalog records include source links and recorded citations. Methods and findings become available after review.'),
    t(catalogOnly.length + ' 篇仅入目录', catalogOnly.length + ' catalog-only papers'),
    catalogOnly.length ? [action(t('查看一篇目录论文', 'View a catalog paper'), () => ctx.go('paper', catalogOnly[0].id))] : []);
  card('search', t('证据与原文', 'Evidence & originals'), t('审读记录保留版本、引文和位置。没有本机全文时，可从阅读页打开所登记的来源。',
    'Reviewed records retain a version, excerpt and locator. Source links remain available when the full document is not cached.'),
    t(reviewed.length + ' 篇已有审读', reviewed.length + ' reviewed papers'),
    reviewed.length ? [action(t('查看已审读论文', 'View a reviewed paper'), () => ctx.go('paper', reviewed[0].id))] : []);
  card('results', t('本机研究成果', 'Local research outputs'), t('研究在本机 agent 对话中发起。这里可阅读已保存的路线、报告及其证据，核对尚待验证的条件。',
    'Research begins in the local agent conversation. Read its saved routes and reports here, with evidence and open conditions.'), '',
    [action(t('查看研究成果', 'View research outputs'), () => ctx.go('results'))]);
  section.append(header, grid); root.append(section);
}

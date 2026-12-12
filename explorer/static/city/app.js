import {el, icon} from './ui.js';

const pages = {
  map: ['研究地图', 'Research Atlas'], library: ['论文库', 'Paper library'],
  results: ['研究成果', 'Research results'], paper: ['论文', 'Paper'],
  concept: ['知识点', 'Knowledge'], evidence: ['证据与原文', 'Evidence & source'],
  route: ['研究路线', 'Research route'], report: ['研究报告', 'Research report'],
  states: ['导航与页面状态', 'Navigation & status'],
};
const navLabels = {map: ['地图','Map'], library: ['论文库','Library'], results: ['研究成果','Research']};
const modules = {route: 'results', report: 'results'};
const main = document.querySelector('#city-main');
const subnav = document.querySelector('.city-subnav');
const primary = document.querySelector('.city-primary');
const search = document.querySelector('.city-search');
const input = search.elements.q;
const notice = document.querySelector('.city-notice');
const cache = new Map();
const snapshots = new Map();
let current = null;
let pending = null;
let ignoredPop = null;
let lang = getLanguage();
let highestIndex = Number(readStorage(sessionStorage, 'city:highestIndex')) || 0;

function readStorage(storage, key) {
  try { return storage.getItem(key); } catch { return null; }
}
function saveStorage(storage, key, value) {
  try { storage.setItem(key, value); } catch { /* In-memory navigation still works. */ }
}
function getLanguage() {
  const query = new URL(location.href).searchParams.get('lang');
  if (['zh', 'en'].includes(query)) return query;
  if (/^\/en(?:\/|$)/.test(location.pathname)) return 'en';
  if (/^\/zh(?:\/|$)/.test(location.pathname)) return 'zh';
  return readStorage(localStorage, 'city:language') === 'zh' ? 'zh' : 'en';
}
const translator = language => (zh, en) => language === 'en' ? en : zh;
const t = (zh, en) => translator(lang)(zh, en);
const href = (page, id = '') => '#/' + encodeURIComponent(page) + (id ? '/' + encodeURIComponent(id) : '');
function readRoute() {
  const hash = location.hash.replace(/^#\/?/, '');
  if (!hash) return {page: /\/library\/?$/.test(location.pathname) ? 'library' : 'map', id: ''};
  const [page, ...id] = hash.split('/');
  try { return {page: decodeURIComponent(page), id: decodeURIComponent(id.join('/'))}; }
  catch { return {page: 'unknown', id: ''}; }
}
function newEntry(page, id, state = {}) {
  const from = current?.entry;
  let origin = from?.origin || null;
  if (from?.page === 'map' && page !== 'map') {
    origin = {id: from.id, state: structuredClone(from.state), showMapTools: Boolean(from.origin || from.showMapTools)};
  }
  return {key: crypto.randomUUID(), index: (from?.index ?? -1) + 1, page, id: id || '',
    state: structuredClone(state || {}), origin: structuredClone(origin)};
}
function storedEntry(key) {
  if (snapshots.has(key)) return structuredClone(snapshots.get(key));
  try { return JSON.parse(readStorage(sessionStorage, 'city:view:' + key)); } catch { return null; }
}

function saveEntry(entry) {
  snapshots.set(entry.key, structuredClone(entry));
  saveStorage(sessionStorage, 'city:view:' + entry.key, JSON.stringify(entry));
}
function remember() {
  if (!current) return;
  const {entry, root} = current;
  const positions = [];
  for (const node of [root, ...root.querySelectorAll('*')]) {
    if (!node.scrollLeft && !node.scrollTop) continue;
    const path = [];
    for (let n = node; n !== root; n = n.parentElement) path.unshift(Array.prototype.indexOf.call(n.parentElement.children, n));
    positions.push({path, x: node.scrollLeft, y: node.scrollTop});
  }
  entry.scroll = positions;
  saveEntry(entry);
}
function restoreScroll(view) {
  for (const {path, x, y} of view.entry.scroll || []) {
    const target = path.reduce((node, index) => node?.children[index], view.root);
    if (target) { target.scrollLeft = x; target.scrollTop = y; }
  }
}
function clearNotice() {
  notice.replaceChildren();
  notice.hidden = true;
}
function button(label, name, handler, disabled = false) {
  const node = el('button', 'city-button');
  node.type = 'button';
  if (name) node.append(icon(name));
  node.append(label);
  node.disabled = disabled;
  node.addEventListener('click', handler);
  return node;
}
function transitionNotice(message, actions = []) {
  notice.replaceChildren(el('span', '', message), ...actions);
  notice.hidden = false;
}
async function request(path, language, signal, revision = '') {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin) throw new Error(t('数据地址无效', 'Invalid data address'));
  if (revision && !url.searchParams.has('revision')) url.searchParams.set('revision', revision);
  if (!url.searchParams.has('lang')) url.searchParams.set('lang', language);
  const response = await fetch(url, {signal, headers: {Accept: 'application/json'}});
  if (!response.ok) {
    const error = new Error('HTTP ' + response.status);
    error.status = response.status;
    throw error;
  }
  return response.json();
}
async function worldFor(language, signal) {
  if (cache.has(language)) return cache.get(language);
  const world = await request('/api/city/world', language, signal);
  signal.throwIfAborted();
  cache.set(language, world);
  return world;
}
function stop(view) {
  if (!view) return;
  view.controller.abort();
  for (const cleanup of view.cleanup) {
    try { cleanup(); } catch (error) { console.error(error); }
  }
  view.cleanup.length = 0;
}
function go(page, id = '', state = {}) {
  if (pending?.entry.page === page && pending.entry.id === id && !Object.keys(state || {}).length) return;
  remember();
  const entry = newEntry(page, id, state);
  return open(entry);
}
function returnMap() {
  const origin = current?.entry.origin;
  remember();
  const entry = newEntry('map', origin?.id || '', origin?.state || {});
  if (current?.entry.page === 'map' && !origin) return;
  entry.origin = null;
  entry.showMapTools = Boolean(origin?.showMapTools);
  return open(entry);
}
function locate(paperId) {
  if (!paperId) return;
  remember();
  const entry = newEntry('map', '', {locatePaperId: paperId});
  // Deep links have no entry map. Returning from their located building opens the atlas overview.
  entry.origin ||= {id: '', state: {}};
  return open(entry);
}
function back() {
  if ((current?.entry.index ?? 0) > 0) history.back();
}
function forward() {
  if (current && current.entry.index < highestIndex) history.forward();
}
function navTitle(view) {
  const {entry, world, title} = view;
  if (title) return title;
  if (entry.page === 'paper') return world?.papers?.find(paper => paper.id === entry.id)?.title;
  return '';
}
function header(view) {
  const page = view?.entry.page || readRoute().page;
  const section = ['route', 'report'].includes(page) ? 'results' :
    ['concept','paper','evidence'].includes(page) ? 'map' : page;
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.querySelector('.city-skip').textContent = t('跳至正文', 'Skip to content');
  document.querySelector('.city-brand').ariaLabel = t('借径 · 研究地图', 'Crossroads · Research map');
  primary.ariaLabel = t('主导航', 'Main navigation');
  primary.replaceChildren(...['map', 'library', 'results'].map(key => {
    const link = el('a');
    link.href = href(key);
    if (section === key) link.setAttribute('aria-current', 'page');
    link.textContent = t(...navLabels[key]);
    link.addEventListener('click', event => {
      if (!ordinaryClick(event)) return;
      event.preventDefault();
      if (key === page && key !== 'map') return;
      if (key === 'map') navigateMap(); else go(key);
    });
    return link;
  }));
  const searchLabel = t('搜索论文、领域或主题', 'Search papers, areas, or topics');
  closeSearchMatches();
  input.placeholder = searchLabel;
  input.ariaLabel = searchLabel;
  input.value = page === 'library' ? view?.entry.state.q || '' : '';
  search.querySelector('button').ariaLabel = t('搜索', 'Search');
  document.querySelector('.city-lang').ariaLabel = t('界面语言', 'Interface language');
  for (const b of document.querySelectorAll('[data-lang]')) b.setAttribute('aria-pressed', String(b.dataset.lang === lang));
  const help = document.querySelector('.city-help');
  help.title = t('导航与页面状态', 'Navigation & status');
  help.ariaLabel = help.title;
  const label = pages[page] ? t(...pages[page]) : t('页面不可用', 'Page unavailable');
  const title = view && navTitle(view);
  document.title = (title || label) + ' · ' + t('借径', 'Crossroads');
  const detail = !['map','library','results'].includes(page);
  subnav.hidden = !(detail || page === 'map' && (view?.entry.origin || view?.entry.showMapTools));
  subnav.replaceChildren();
  if (!subnav.hidden) {
    const crumb = el('div', 'city-crumb');
    const entry = view?.entry;
    const scope = ['route','report'].includes(page) ? t(...pages.results) : t(...pages.map);
    crumb.append(el('span', '', scope), el('span', '', '/'), el('strong', '', label));
    if (title && title !== label) crumb.append(el('span', '', '/'), el('span', '', title));
    const tools = el('div', 'city-tools');
    const next = button('', 'forward', forward, !entry || entry.index >= highestIndex);
    next.ariaLabel = next.title = t('前进', 'Forward');
    tools.append(button(t('上一步','Back'), 'back', back, !entry?.index), next);
    if (page === 'map' && !entry?.origin) {
      tools.append(button(t('世界总览','World overview'), 'map', () => go('map')));
    } else {
      tools.append(button(t('回地图','Return to map'), 'map', returnMap));
    }
    if (page === 'paper' && entry?.id && !view?.error)
      tools.append(button(t('定位当前论文','Locate this paper'), 'target', () => locate(entry.id)));
    subnav.append(crumb, tools);
  }
}
function navigateMap() {
  const entry = current?.entry;
  if (entry?.page === 'map' && entry.id && !entry.origin) return go('map','',entry.state.atlasEntry || {});
  return returnMap();
}

function ordinaryClick(event) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}
function directError(view, error, retry, language) {
  const t = translator(language);
  const root = el('div','city-empty');
  const missing = error.status === 404;
  const expired = error.status === 409;
  const heading = expired ? t('资料版本已更新','The data version has changed') : missing ? t('找不到这条记录','Record not found') : t('页面暂时无法打开','Unable to open this page');
  root.append(el('h1', '', heading), el('p', '', expired ? t('刷新后可读取当前版本。','Refresh to read the current version.') : missing
    ? t('链接可能已失效，或该记录不在当前资料库中。','This link may be outdated, or the record is outside this library.')
    : t('请检查本地服务与资料是否可读，再重试。','Check the local service and its data, then try again.')));
  if (view.entry.id) root.append(el('p', '', view.entry.id));
  const actions = el('div', 'city-empty-actions');
  actions.append(expired ? button(t('刷新页面','Refresh page'), null, () => location.reload()) : button(t('重试','Retry'), null, retry), button(t('打开论文库','Open library'), 'library', () => go('library')));
  root.append(actions);
  view.root.replaceChildren(root);
  view.error = true;
}
async function open(entry, mode = 'push', language = lang) {
  if (pending) stop(pending);
  const controller = new AbortController();
  const root = el('div', 'city-screen');
  root.dataset.page = entry.page;
  root.dataset.id = entry.id;
  const view = {entry, root, controller, cleanup: [], mount: [], world: null, title: '', error: false};
  pending = view;
  main.setAttribute('aria-busy', 'true');
  const timer = setTimeout(() => {
    if (pending === view) transitionNotice(translator(language)('正在打开…','Opening…'));
  }, 160);
  try {
    if (!Object.hasOwn(pages, entry.page)) throw Object.assign(new Error('Unknown page'), {status: 404});
    const moduleName = modules[entry.page] || entry.page;
    const [world, screen] = await Promise.all([worldFor(language, controller.signal), import('./' + moduleName + '.js')]);
    controller.signal.throwIfAborted();
    view.world = world;
    const cleanup = await screen.render({
      root, page: entry.page, id: entry.id, lang: language, t: translator(language), state: entry.state,
      world, go, back, forward, returnMap, locate, canBack: entry.index > 0, signal: controller.signal,
      api: path => request(path, language, controller.signal, world.revision),
      onMount(fn) { view.mount.push(fn); }, onLeave(fn) { view.cleanup.push(fn); },
      setTitle(value) { view.title = value; if (view === current) header(view); },
    });
    if (typeof cleanup === 'function') view.cleanup.push(cleanup);
    controller.signal.throwIfAborted();
  } catch (error) {
    if (pending !== view || controller.signal.aborted) { stop(view); return; }
    const retry = () => open(entry, mode === 'pop' && current ? 'push' : mode, language);
    if (current && mode !== 'initial' && !(mode === 'language' && current.error)) {
      stop(view);
      clearTimeout(timer);
      pending = null;
      main.removeAttribute('aria-busy');
      if (mode === 'pop' && current.entry.index !== entry.index) {
        ignoredPop = current.entry.key;
        history.go(current.entry.index - entry.index);
      }
      if (error.status === 409) {
        transitionNotice(t('资料版本已更新，刷新后可继续浏览。','The data version has changed. Refresh to continue.'),
          [button(t('刷新页面','Refresh page'), null, () => location.reload())]);
        return;
      }
      transitionNotice(error.status === 404 ? t('目标记录未收录，已保留当前页面。','Record unavailable. You are still on the previous page.')
        : t('打开失败，已保留当前页面。','Unable to open. You are still on the previous page.'),
      [button(t('重试','Retry'), null, retry), button(t('关闭','Dismiss'), null, clearNotice)]);
      return;
    }
    directError(view, error, retry, language);
  } finally {
    clearTimeout(timer);
  }
  if (pending !== view || controller.signal.aborted) return;
  if (current) remember();
  stop(current);
  pending = null;
  clearNotice();
  lang = language;
  const routeUrl = new URL(location.href);
  if (routeUrl.pathname === '/') routeUrl.pathname = '/city/';
  routeUrl.hash = href(entry.page, entry.id);
  if (mode === 'language' || routeUrl.searchParams.has('lang')) routeUrl.searchParams.set('lang', lang);
  // A browser Back may have already moved the URL while the previous page is still visible.
  if (mode === 'push' && Number.isInteger(history.state?.cityIndex)) entry.index = history.state.cityIndex + 1;
  const marker = {cityKey: entry.key, cityIndex: entry.index};
  if (mode === 'push') {
    history.pushState(marker, '', routeUrl);
    highestIndex = entry.index;
  } else {
    history.replaceState(marker, '', routeUrl);
    if (mode === 'initial' && entry.index === 0 && !storedEntry(entry.key)) highestIndex = 0;
    highestIndex = Math.max(highestIndex, entry.index);
  }
  saveStorage(sessionStorage, 'city:highestIndex', String(highestIndex));
  saveEntry(entry);
  current = view;
  main.replaceChildren(root);
  main.removeAttribute('aria-busy');
  header(view);
  for (const fn of view.mount) {
    const cleanup = fn();
    if (typeof cleanup === 'function') view.cleanup.push(cleanup);
  }
  if (entry.scroll?.length) requestAnimationFrame(() => { if (current === view) restoreScroll(view); });
}
history.scrollRestoration = 'manual';
search.querySelector('button').append(icon('search'));
const matches = document.querySelector('#city-search-matches');
function closeSearchMatches() {
  matches.hidden = true;
  matches.replaceChildren();
}
function searchAreas(query) {
  const term = query.toLocaleLowerCase();
  return current?.world?.domains.filter(domain =>
    [domain.id,domain.label].some(label => label.toLocaleLowerCase().includes(term))) || [];
}
function openSearchArea(domain) {
  const entry = current?.entry;
  const atlasEntry = entry?.page === 'map' && !entry.id && !entry.state.domainId
    ? entry.state : entry?.state.atlasEntry;
  closeSearchMatches();
  return go('map',domain.id,atlasEntry ? {atlasEntry:structuredClone(atlasEntry)} : {});
}
function suggestAreas() {
  closeSearchMatches();
  const query = input.value.trim();
  if (!query) return;
  const areas = searchAreas(query);
  if (!areas.length) return;
  matches.append(el('span','city-match-label',t('研究领域','Research areas')));
  for (const area of areas) {
    const link = el('a','city-area-match',area.label);
    link.href = href('map',area.id);
    link.addEventListener('click', event => {
      if (!ordinaryClick(event)) return;
      event.preventDefault(); openSearchArea(area);
    });
    matches.append(link);
  }
  matches.hidden = false;
}
input.addEventListener('input', suggestAreas);
input.addEventListener('focus', suggestAreas);
search.addEventListener('focusout', event => {
  if (!search.contains(event.relatedTarget)) closeSearchMatches();
});
search.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    input.focus(); closeSearchMatches(); return;
  }
  if (matches.hidden || !['ArrowDown','ArrowUp'].includes(event.key)) return;
  const links = [...matches.querySelectorAll('a')];
  const index = links.indexOf(document.activeElement);
  event.preventDefault();
  const next = event.key === 'ArrowDown' ? (index + 1) % links.length : index <= 0 ? links.length - 1 : index - 1;
  links[next].focus();
});
search.addEventListener('submit', event => {
  event.preventDefault();
  const query = input.value.trim();
  const area = query && searchAreas(query).find(domain =>
    [domain.label,domain.id].some(label => label.toLocaleLowerCase() === query.toLocaleLowerCase()));
  if (area) return openSearchArea(area);
  closeSearchMatches();
  go('library', '', {q: query});
});
document.querySelector('.city-help').append(icon('help'));
document.querySelector('.city-help').addEventListener('click', event => {
  if (!ordinaryClick(event)) return;
  event.preventDefault();
  if (current?.entry.page !== 'states') go('states');
});
document.querySelector('.city-brand').addEventListener('click', event => {
  if (!ordinaryClick(event)) return;
  event.preventDefault();
  navigateMap();
});
document.querySelector('.city-skip').addEventListener('click', event => { event.preventDefault(); main.focus(); });
for (const b of document.querySelectorAll('[data-lang]')) {
  b.addEventListener('click', () => {
    const chosen = b.dataset.lang;
    if (!current) return;
    saveStorage(localStorage, 'city:language', chosen);
    if (lang === chosen) return;
    remember();
    open(structuredClone(current.entry), 'language', chosen);
  });
}
window.addEventListener('keydown', event => {
  if (event.key !== '/' || event.altKey || event.ctrlKey || event.metaKey || event.defaultPrevented) return;
  if (event.target.closest('input, textarea, select, [contenteditable=true]')) return;
  event.preventDefault();
  input.focus();
});
window.addEventListener('pagehide', remember);
window.addEventListener('popstate', event => {
  if (ignoredPop && ignoredPop === event.state?.cityKey) { ignoredPop = null; return; }
  remember();
  const {page, id} = readRoute();
  const stored = event.state?.cityKey && storedEntry(event.state.cityKey);
  const entry = stored && stored.page === page && stored.id === id ? stored : newEntry(page, id);
  open(entry, 'pop');
});
const route = readRoute();
const restored = history.state?.cityKey && storedEntry(history.state.cityKey);
header(null);
open(restored && restored.page === route.page && restored.id === route.id ? restored : newEntry(route.page, route.id), 'initial');

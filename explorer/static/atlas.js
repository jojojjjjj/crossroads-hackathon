"use strict";
const englishEdition = messages.edition === "en";
function message(key, values) {
  return messages[key].replace(/\{(\w+)\}/g, (_, name) => String(values[name]));
}
const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const icons = {
  search: "M20 20l-4.5-4.5 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0",
  branch: "M4 12h6m0 0c4 0 4-7 10-7m-10 7c4 0 4 6 10 6 M10 12h10",
  back: "M20 12H4m6-6-6 6 6 6",
  forward: "M4 12h16m-6-6 6 6-6 6",
  projector: "M3 4h18v12H3z M12 16v4m-5 1 5-3 5 3",
  globe: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M3 12h18 M12 3c5 5 5 13 0 18-5-5-5-13 0-18",
  anchor: "M8 3h8v17l-4-3-4 3z M10.5 7h3",
  down: "M12 4v15m-6-6 6 6 6-6",
  chevron: "m6 9 6 6 6-6",
  x: "m6 6 12 12 M18 6 6 18",
  library: "M3 4h4v16H3z M10 4h3v16h-3z m6 2 3-1 4 14-3 1z",
  network:
    "M5 6l12 2 M5 6l5 12 7-10 M7.5 5.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0 M20 8a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0 M12.5 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0",
  list: "M4 6h2 m3 0h11 M4 12h2 m3 0h11 M4 18h2 m3 0h11",
  minus: "M5 12h14",
  plus: "M5 12h14 M12 5v14",
  quote: "M4 6h6v7l-4 5H4l3-5H4z M14 6h6v7l-4 5h-2l3-5h-3z",
  paper: "M5 3h10l4 4v14H5z M15 3v5h4 M8 12h8 M8 16h6",
  external: "M14 4h6v6 M20 4l-9 9 M10 5H5v14h14v-5",
};
function svg(tag, attrs = {}) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
}
function icon(name) {
  const node = svg("svg", {viewBox:"0 0 24 24", class:"icon", "aria-hidden":"true"});
  node.append(svg("path", {d: icons[name]}));
  return node;
}
document.querySelectorAll("[data-icon]").forEach((n) => n.append(icon(n.dataset.icon)));
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function button(label, cls, action) {
  const n = el("button", cls, label);
  n.type = "button";
  n.addEventListener("click", action);
  return n;
}
function sourceLink(url, label) {
  const a = el("a", "source-link", label);
  try {
    const u = new URL(url);
    if (["https:", "http:"].includes(u.protocol)) a.href = u.href;
  } catch {}
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.append(icon("external"));
  return a;
}
const TYPES = {
  MODIFIES: { label: messages.modifiesLong, color: "var(--mod)", swatch: "modifies" },
  BUILDS_ON: { label: messages.buildsLong, color: "var(--build)", swatch: "builds" },
  SHARED: { label: messages.shared, color: "var(--shared)", swatch: "shared" },
  CITES: { label: messages.citesLong, color: "var(--cite)", swatch: "cites" },
};
const priority = Object.keys(TYPES);
const relationPhrases = {
  MODIFIES: "relationModifies", BUILDS_ON: "relationBuilds", SHARED: "relationShares", CITES: "relationCites",
};
function relationDescription(relation) {
  const phrase = message(relationPhrases[relation.kind], {
    a: state.papers.get(relation.source).name, b: state.papers.get(relation.target).name
  });
  const count = new Set(relation.evidence.map(e => e.id)).size;
  return phrase + " · " + (count === 1 ? messages.oneWitness : message("witnessCount", {n: count}));
}
const state = {
  papers: new Map(),
  sectionNumbers: new Map(),
  pairs: new Map(),
  adj: new Map(),
  continuations: new Map(),
  neighborPairs: new Set(),
  paper: null,
  pair: null,
  relation: null,
  tab: "evidence",
  view: "graph",
  area: "",
  path: [],
  locate: null,
  shelf: "",
  sheet: 1,
  presenting: false,
  context: false,
  zoom: 1,
  revision: null,
  libraryFrom: "",
  legacySearch: new URLSearchParams(),
};
const rendererSwitch=$("renderer-switch");
function syncRendererControl(){
  rendererSwitch.hidden=!supportsWorldTrees();
  rendererSwitch.textContent=useTrees() ? "2D" : (englishEdition?"World trees":"世界树");
  rendererSwitch.title=useTrees()?(englishEdition?"Open the two-dimensional atlas":"切换到二维图谱"):(englishEdition?"Open the world trees":"切换到世界树");
}
rendererSwitch.addEventListener("click",()=>{changeTreeRenderer(useTrees()?"svg":"worldtree");syncRendererControl();updateBlenderCatalogTotal();});
syncRendererControl();
const narrowScreen = matchMedia("(max-width: 730px)");
const stageScreen = matchMedia("(min-width: 1100px) and (min-height: 600px)");
let previousScroll = 0;
let restoringLocation = false;
function pairKey(a, b) {
  return JSON.stringify([a, b].sort());
}
function other(pair, id) {
  return pair.a === id ? pair.b : pair.a;
}
function rank(pair) {
  return priority.indexOf(pair.relations[0].kind);
}
function sortPairs(a, b) {
  return rank(a) - rank(b) || b.relations.length - a.relations.length || a.key.localeCompare(b.key);
}
function drawCollectionYears(papers) {
  const counts = new Map();
  for (const paper of papers) {
    const year = Number(paper.date.slice(0, 4));
    if (year >= 1000 && year <= 9999) counts.set(year, (counts.get(year) || 0) + 1);
  }
  const figure = $("collection-years"), chart = $("year-chart");
  figure.hidden = !counts.size;
  $("date-span").hidden = !counts.size;
  chart.replaceChildren();
  if (!counts.size) return;
  const first = Math.min(...counts.keys()), last = Math.max(...counts.keys());
  $("collection-span").textContent = first === last ? first : first + "–" + last;
  const step = Math.max(1, Math.ceil((last - first + 1) / 12));
  const bins = Array.from({length: Math.floor((last - first) / step) + 1}, (_, i) => ({
    year: first + i * step, count: 0,
  }));
  for (const [year, count] of counts) bins[Math.floor((year - first) / step)].count += count;
  const peak = Math.max(...bins.map(bin => bin.count));
  const peakIndex = bins.findIndex(bin => bin.count === peak);
  const width = 165 / bins.length;
  const labels = [];
  chart.append(svg("path", {class: "year-rule", d:"M4 36.5H177"}));
  bins.forEach(({year, count}, i) => {
    const x = 6 + i * width + width / 2, h = 23 * count / peak;
    const period = step > 1 ? year + "–" + Math.min(year + step - 1, last) : year;
    const label = message("yearCount", {year: period, n: count});
    labels.push(label);
    const group = svg("g"), title = svg("title");
    title.textContent = label;
    group.append(title, svg("rect", {x:x-width/2, y:5, width, height:32, fill:"transparent"}));
    group.append(svg("rect", {x:x-width*0.29, y:36-h, width:width*0.58, height:h,
      rx:1, class: count === peak ? "year-bar year-peak" : "year-bar"}));
    if (i === peakIndex) {
      svgText(group, x, 36 - h - 3, count, "year-count").setAttribute("text-anchor", "middle");
    }
    chart.append(group);
  });
  svgText(chart, 4, 49, first, "year-tick");
  if (last !== first) svgText(chart, 177, 49, last, "year-tick").setAttribute("text-anchor", "end");
  chart.setAttribute("aria-label", messages.yearDistribution + " · " + labels.join(", "));
}
function setup(data) {
  state.revision = data.revision || null;
  for (const p of data.papers) {
    if (!Array.isArray(p.topicPath)) p.topicPath = p.subbranchKey
      ? [{key:p.subbranchKey, label:p.subbranchLabel || p.subbranch, origin:p.subbranchOrigin}] : [];
  }
  state.papers = new Map(data.papers.map((p) => [p.id, p]));
  syncRendererControl();
  state.sectionNumbers.clear();
  const hierarchy = overviewHierarchy(data.papers, overviewWords[messages.edition] || overviewWords.en);
  numberSections(hierarchy.root);
  state.pairs.clear();
  state.adj = new Map(data.papers.map((p) => [p.id, []]));
  for (const r of data.relations) {
    const key = pairKey(r.source, r.target);
    if (!state.pairs.has(key))
      state.pairs.set(key, { key, a: r.source, b: r.target, relations: [] });
    state.pairs.get(key).relations.push(r);
  }
  for (const group of state.pairs.values()) {
    group.relations.sort(
      (a, b) => priority.indexOf(a.kind) - priority.indexOf(b.kind) || a.id.localeCompare(b.id),
    );
    state.adj.get(group.a).push(group);
    if (group.a !== group.b) state.adj.get(group.b).push(group);
  }
  for (const a of state.adj.values()) a.sort(sortPairs);
  const papers = data.papers;
  $("paper-count").textContent = papers.length;
  $("area-count").textContent = new Set(papers.map(p => p.branchKey)).size;
  const topicIds = new Set();
  for (const p of papers) {
    const keys = [p.branchKey];
    for (const topic of p.topicPath) {
      keys.push(topic.key);
      topicIds.add(JSON.stringify(keys));
    }
  }
  $("sub-count").textContent = topicIds.size;
  drawCollectionYears(papers);
  const catalog = papers.filter(p => p.subbranchOrigin === "catalog").length;
  const atlas = papers.filter(p => p.subbranchOrigin === "atlas").length;
  $("grouping-note-copy").textContent = atlas ? message("groupingNote", {atlas, catalog}) : messages.noGroupNote;
  if (papers.some(p => p.topicPath.length > 1)) $("grouping-note-copy").append(" " + messages.finerGroupingNote);
  $("connection").className = "connection connected";
  $("status-text").textContent = messages.connected;
  if (!data.papers.length) {
    $("workbench").hidden = true;
    $("load-error").hidden = false;
    $("load-error").textContent = messages.noPapers;
    return;
  }
  $("load-error").hidden = true;
  $("stage-toggle").hidden = !stageScreen.matches;
  restoreLocation();
}

let readerRewind=null;
const pathCopy=englishEdition ? {
  label:"Reading path",earlier:"Earlier visits",later:"Later visits",
  returnTo:name=>"Retrace path to "+name,travelling:name=>"Retracing to "+name
} : {
  label:"阅读路径",earlier:"较早的阅读记录",later:"较近的阅读记录",
  returnTo:name=>"沿阅读路径返回 "+name,travelling:name=>"正在回到 "+name
};

$("edition-switch").addEventListener("click",()=>{
  if(!state.paper || !history.state?.leafTrail)return;
  try {sessionStorage.setItem("crossroads.editionTrail",JSON.stringify({url:$("edition-switch").href,trail:history.state.leafTrail}));} catch {}
});
function restoreLocation() {
  if (!state.papers.size) return;
  const query = new URLSearchParams(location.search);
  restoringLocation = true;
  try {
    state.legacySearch = new URLSearchParams([...query].filter(([key]) => ["q", "branch", "sort"].includes(key)));
    state.libraryFrom = returnLibraryPath(query.get("libraryFrom"));
    $("overview-search").value = query.get("find") || "";
    state.context = query.get("context") === "1";
    state.view = query.get("view") === "list" ? "list" : "graph";
    const scope = validScope(query.get("area"), query.getAll("topic"));
    let locate = null;
    if (state.papers.has(query.get("pin"))) locate = paperLocation(state.papers.get(query.get("pin")));
    else if (query.has("pinArea")) {
      const pin = validScope(query.get("pinArea"), query.getAll("pinTopic"));
      if (pin.branch) locate = pin;
    }
    setPresentation(stageScreen.matches && query.get("stage") === "1");
    if (state.papers.has(query.get("paper"))) {
      try {
        const transfer=JSON.parse(sessionStorage.getItem("crossroads.editionTrail"));
        if(transfer?.url===location.href){
          sessionStorage.removeItem("crossroads.editionTrail");
          if(!history.state?.leafTrail)history.replaceState({...history.state,leafTrail:transfer.trail},"");
        }
      } catch {}
      const id=query.get("paper");
      const rewind=readerRewind?.awaitingPop===id ? readerRewind : null;
      if(rewind)rewind.awaitingPop=null;
      focusPaper(id,false,undefined,rewind);
      if (location.hash === "#relationship-plate" && !$("relationship-plate").hidden) {
        $("reader-relations").open=true;
        $("relationship-plate").scrollIntoView({block:"start"});
      }
    } else openOverview(scope.branch, scope.path, {push:false, locate, guide:query.get("pane") === "guide", shelf:query.get("shelf") || "", sheet:Number(query.get("sheet"))});
  } finally {
    restoringLocation = false;
    syncEditionLink();
  }
}

function placeAtlasSearch(detail=Boolean(state.paper)) {
  const form=$("guide-search"),header=document.querySelector(".mast-inner");
  if(!narrowScreen.matches && !detail && !state.area)header.insertBefore(form,$("connection"));
  else $("guide-panel").insertBefore(form,$("guide-library"));
}
narrowScreen.addEventListener("change",()=>placeAtlasSearch());
function setScreen(detail) {
  placeAtlasSearch(detail);
  document.body.classList.toggle("in-paper", detail);
  document.body.classList.toggle("in-overview", !detail);
  $("overview-page").hidden = detail;
  $("workbench").hidden = !detail;
  document.title = (detail ? state.papers.get(state.paper).name : messages.mapTitle) + " · " + messages.brand;
}

function paperLocation(p) {
  return {branch:p.branchKey, path:p.topicPath.map(topic => topic.key), paper:p.id};
}
function matchesScope(p, branch, path) {
  return (!branch || p.branchKey === branch) && path.every((key, i) => p.topicPath[i]?.key === key);
}
function validScope(branch, path) {
  let candidates = [...state.papers.values()].filter(p => p.branchKey === branch);
  if (!candidates.length) return {branch:"", path:[]};
  const valid = [];
  for (const [i, key] of path.entries()) {
    candidates = candidates.filter(p => p.topicPath[i]?.key === key);
    if (!candidates.length) break;
    valid.push(key);
  }
  return {branch, path:valid};
}
function openOverview(area = "", keys = [], {push = true, locate = null, guide = false, shelf = "", sheet = 1} = {}) {
  readerRewind=null;
  const scope = locate ? {branch:"", path:[]} : validScope(area, keys);
  const changed = state.paper || state.area !== scope.branch ||
    JSON.stringify(state.path) !== JSON.stringify(scope.path) || JSON.stringify(state.locate) !== JSON.stringify(locate) || state.shelf !== shelf || state.sheet !== sheet;
  if (push && changed) history.pushState(null, "", location.href);
  if (push) $("overview-search").value = "";
  closeIndex();
  state.paper = state.pair = state.relation = null;
  state.area = scope.branch;
  state.path = scope.path;
  state.locate = locate;
  state.shelf = scope.branch ? shelf : "";
  state.sheet = Number.isSafeInteger(sheet) && sheet > 0 ? sheet : 1;
  rememberForestPosition();
  setScreen(false);
  setCompactGuide(guide);
  $("inspector-body").replaceChildren();
  $("paper-hierarchy").replaceChildren();
  $("network").replaceChildren();
  drawHome();
  if (push && changed) {
    window.scrollTo(0, 0);
    const focused = guide ? $("guide-items").querySelector("button") : state.locate ? $("overview-canvas").querySelector('.ov-node[tabindex="0"]') : forest.layer?.querySelector(".forest-core");
    (focused || $("overview-canvas")).focus({preventScroll:true});
  }
}

function categoryChildren(papers, branch, path) {
  const children = new Map();
  for (const p of papers) {
    const topic = p.topicPath[path.length];
    const key = branch ? topic?.key : p.branchKey;
    if (!key) continue;
    if (children.has(key)) children.get(key).count++;
    else children.set(key, {key, branch:p.branchKey, path:branch ? [...path, key] : [],
      name:branch ? topic.label : p.branch, count:1});
  }
  const order = Object.keys(overviewPalette);
  return [...children.values()].sort((a, b) => branch ? a.key.localeCompare(b.key, "en") :
    order.indexOf(a.branch) - order.indexOf(b.branch) || a.key.localeCompare(b.key, "en"));
}
function applyCategoryStyle(element, branch, path) {
  const {shape, color} = overviewTopicStyle(branch, path);
  element.dataset.shape = shape;
  element.style.setProperty("--topic-tone", color);
}
function numberSections(parent, prefix = "") {
  parent.children.forEach((child, i) => {
    const number = prefix ? prefix + "." + (i + 1) : String(i + 1);
    state.sectionNumbers.set(child.id, number);
    numberSections(child, number);
  });
}
function sectionNumber(branch, path = []) {
  return state.sectionNumbers.get(JSON.stringify([branch, ...path])) || "";
}
function showSectionReference(element, scope) {
  const number = sectionNumber(scope.branch, scope.path);
  element.hidden = !number;
  element.textContent = number ? "§ " + number : "";
}
function markGuideItem(row, branch, path) {
  row.dataset.area = branch;
  row.dataset.path = JSON.stringify(path);
  if (path.length) row.dataset.topic = path[0];
  applyCategoryStyle(row, branch, path);
  return row;
}
function setCompactGuide(open) {
  $("overview-page").classList.toggle("show-guide", open);
  $("compact-guide").setAttribute("aria-pressed", open);
  $("compact-map").setAttribute("aria-pressed", !open);
}
$("compact-map").addEventListener("click", () => { setCompactGuide(false); syncEditionLink(); });
$("compact-guide").addEventListener("click", () => { setCompactGuide(true); syncEditionLink(); });
function drawTrail(trail, target, {pinned = false, detail = false, shelf = ""} = {}) {
  const record = state.papers.get(target.paper) ||
    [...state.papers.values()].find(p => matchesScope(p, target.branch, target.path));
  const parts = [{label:messages.atlasHome, open:() => openOverview()}];
  if (target.branch) {
    parts.push({label:record.branch, open:() => openOverview(target.branch)});
    record.topicPath.slice(0, target.path.length).forEach((topic, i) => {
      parts.push({label:topic.label, open:() => openOverview(target.branch, target.path.slice(0, i + 1))});
    });
  }
  if (shelf) {
    if (shelf === "years" || categoryChildren([...state.papers.values()].filter(p => matchesScope(p,target.branch,target.path)),target.branch,target.path).length)
      parts.push({label:levelCopy.byYear, open:() => openOverview(target.branch,target.path,{shelf:"years"})});
    if (shelf !== "years") parts.push({label:yearLabel(shelf)});
  }
  if (target.paper) parts.push({label:record.name, open:() => focusPaper(target.paper)});
  trail.replaceChildren();
  parts.forEach((part, i) => {
    if (i) {
      const divider = el("span", "crumb-divider", "›");
      divider.setAttribute("aria-hidden", "true");
      trail.append(divider);
    }
    const current = i === parts.length - 1;
    const item = !current || pinned ? button(part.label, "", part.open) : el("strong", "", part.label);
    if (current) {
      item.setAttribute("aria-current", "location");
      if (pinned) { item.className = "pinned-target"; item.append(icon("forward")); }
    }
    if (detail && i === 0) item.id = "return-home";
    trail.append(item);
  });
}
function drawLocator(control, papers, target) {
  control.hidden = !target;
  control.replaceChildren();
  control.onclick = null;
  if (!target) return;
  const thumb = el("span", "locator-thumb");
  thumb.setAttribute("aria-hidden", "true");
  drawOverviewLocator(thumb, papers, target);
  control.append(thumb, el("span", "locator-label", messages.locateInAtlas));
  control.onclick = () => openOverview("", [], {locate:target});
}
function drawScopeHeading(shown, children) {
  const scoped = Boolean(state.area);
  const representative = shown[0];
  const theme = representative.topicPath.slice(0, state.path.length);
  const title = theme.at(-1)?.label || representative.branch;
  document.body.classList.toggle("is-scoped", scoped);
  $("page-title").textContent = scoped ? title : messages.topic;
  $("domain-name").textContent = scoped && theme.length
    ? [representative.branch, ...theme.slice(0, -1).map(t => t.label)].join("  ›  ") : messages.mapTitle;
  showSectionReference($("section-ref"), {branch:state.area,path:state.path});
  if (scoped) {
    document.title = title + " · " + messages.brand;
  }
  $("library-stats").hidden = scoped;
  $("scope-stats").hidden = !scoped;
  if (!scoped) return;
  const facts = [[shown.length === 1 ? messages.onePaper : messages.manyPapers, shown.length]];
  if (children.length) facts.push([englishEdition && children.length === 1 ? "child topic" : messages.childUnit, children.length]);
  $("scope-stats").replaceChildren(...facts.map(([label, count]) => {
    const block = el("div");
    block.append(el("dt", "", label), el("dd", "", count));
    return block;
  }));
}
function drawSiblingSwitch(papers) {
  const rail = $("sibling-switch"), list = $("sibling-items");
  list.replaceChildren();
  rail.hidden = true;
  if (!state.area) return;
  const parent = state.path.slice(0, -1);
  const parentBranch = state.path.length ? state.area : "";
  const members = papers.filter(p => matchesScope(p, parentBranch, parent));
  const siblings = categoryChildren(members, parentBranch, parent);
  if (siblings.length < 2) return;
  const label = state.path.length ? messages.siblingTopics : messages.areaCount;
  $("sibling-heading").textContent = label;
  rail.setAttribute("aria-label", label);
  const key = state.path.at(-1) || state.area;
  let selected;
  const selectedIndex = siblings.findIndex(sibling => sibling.key === key);
  const start = Math.max(0, Math.min(selectedIndex - 2, siblings.length - levelPageSize));
  for (const sibling of siblings.slice(start, start + levelPageSize)) {
    const active = sibling.key === key;
    const option = button("", "sibling-option", () => {
      if (!active) visitLevel(sibling.branch, sibling.path);
    });
    applyCategoryStyle(option, sibling.branch, sibling.path);
    option.append(el("i", "topic-mark"), el("span", "", sibling.name));
    if (active) {
      option.setAttribute("aria-current", "location");
      selected = option;
    }
    list.append(option);
  }
  if (siblings.length > levelPageSize) {
    list.append(button(levelCopy.allSiblings, "sibling-option", () =>
      visitLevel(parentBranch, parent, "", Math.floor(selectedIndex / levelPageSize) + 1)));
  }
  rail.hidden = false;
  if (selected && list.scrollWidth > list.clientWidth)
    list.scrollLeft = selected.offsetLeft - (list.clientWidth - selected.offsetWidth) / 2;
}
function drawHome() {
  treeRenderer.view?.cancel();
  const papers = [...state.papers.values()];
  const shown = papers.filter(p => matchesScope(p, state.area, state.path));
  const scope = {branch:state.area, path:state.path};
  const pinned = Boolean(state.locate);
  const children = categoryChildren(shown, state.area, state.path);
  drawScopeHeading(shown, children);
  drawSiblingSwitch(papers);
  $("trunk-label").textContent = state.path.length ? messages.currentTopic : messages.keyTrunk;
  const exampleArea = children[0]?.branch;
  const legendTopics = !state.area && exampleArea
    ? categoryChildren(shown.filter(p => p.branchKey === exampleArea), exampleArea, []) : children;
  $("topic-legend").hidden = !legendTopics.length;
  $("legend-marks").replaceChildren(...legendTopics.slice(0, 3).map(topic => {
    const group = el("i");
    applyCategoryStyle(group, topic.branch, topic.path);
    group.append(el("i", "topic-mark"));
    return group;
  }));
  const level = currentAtlasLevel(shown, children);
  drawTrail($("overview-crumbs"), state.locate || scope, {pinned,shelf:state.shelf});
  $("pin-caption").hidden = !pinned;
  $("clear-location").hidden = !pinned;
  drawLocator($("locate-scope"), papers, state.area ? scope : null);
  $("overview-count").textContent = paperQuantity(level.count);
  $("overview-canvas").hidden = !pinned;
  $("forest-home").hidden = pinned;
  $("map-board").querySelector(".atlas-map-key").hidden = !pinned;
  for (const id of ["map-pager","guide-pager"]) drawLevelPager($(id),level);
  if (pinned) {
    drawOverview(papers, id => focusPaper(id), {locate:state.locate,
      onClearLocate:() => openOverview(), onPreview:highlightGuide}, (branch,path) => openOverview(branch,path));
  } else {
    const key = state.area ? JSON.stringify([state.area, ...state.path, state.shelf]) : "root";
    showForest({key, level, branch:state.area, path:state.path});
  }
  drawGuide(level);
  syncEditionLink();
}

const levelCopy = englishEdition ? {
  byYear:"Direct papers by year", unknown:"Year unknown", previous:"Previous page", next:"Next page",
  years:"Publication years", pages:"Page", allSiblings:"View all"
} : {
  byYear:"直属论文 · 按年份", unknown:"年份未详", previous:"上一页", next:"下一页",
  years:"发表年份", pages:"页码", allSiblings:"查看全部"
};
const levelPageSize = 6;
function paperQuantity(n) {
  return englishEdition && n === 1 ? "1 paper" : message("countPapers",{n});
}
function yearLabel(year) { return year === "undated" ? levelCopy.unknown : year; }
function visitLevel(branch,path,shelf="",sheet=1) {
  openOverview(branch,path,{shelf,sheet,guide:$("overview-page").classList.contains("show-guide")});
}
function currentAtlasLevel(shown, children, scope=state, targetKey) {
  const {area,path} = scope;
  const direct = area ? shown.filter(p => p.topicPath.length === path.length) : [];
  const years = new Map();
  for (const p of direct) {
    const year = /^\d{4}/.exec(p.date || "")?.[0] || "undated";
    if (!years.has(year)) years.set(year,[]);
    years.get(year).push(p);
  }
  const byYear = direct.length > levelPageSize;
  if (!byYear || (scope.shelf === "years" ? !children.length : !years.has(scope.shelf))) scope.shelf = "";
  const showYears = byYear && (scope.shelf === "years" || !children.length && !scope.shelf);
  const yearOpen = years.has(scope.shelf);
  const entries = [];
  const addShelf = (key,name,count,kind) => entries.push({key,name,count,kind,open:()=>visitLevel(area,path,key)});
  let count = shown.length;
  if (showYears) {
    count = direct.length;
    const ordered = [...years.keys()].sort((a,b) =>
      Number(a === "undated") - Number(b === "undated") || b.localeCompare(a));
    for (const year of ordered)
      addShelf(year,yearLabel(year),years.get(year).length,"year");
  } else {
    if (!yearOpen) for (const child of children) entries.push({...child,kind:area ? "topic" : "area",
      open:()=>visitLevel(child.branch,child.path)});
    if (!yearOpen && byYear) addShelf("years",levelCopy.byYear,direct.length,"shelf");
    else {
      const papers = yearOpen ? years.get(scope.shelf) : direct;
      if (yearOpen) count = papers.length;
      for (const paper of [...papers].sort((a,b)=>(b.date || "").localeCompare(a.date || "") || a.id.localeCompare(b.id)))
        entries.push({key:paper.id,name:paper.title || paper.name,kind:"paper",paper,open:()=>focusPaper(paper.id)});
    }
  }
  const pages = Math.max(1,Math.ceil(entries.length/levelPageSize));
  if(targetKey!==undefined)scope.sheet=Math.max(1,1+Math.floor(entries.findIndex(e=>e.key===targetKey)/levelPageSize));
  scope.sheet = Math.min(scope.sheet,pages);
  const first = (scope.sheet-1)*levelPageSize;
  const name = yearOpen ? yearLabel(scope.shelf) : showYears ? levelCopy.years : $("page-title").textContent;
  const back = () => {
    if (scope.shelf) visitLevel(area,path,yearOpen && children.length ? "years" : "");
    else visitLevel(path.length ? area : "",path.slice(0,-1));
  };
  return {entries:entries.slice(first,first+levelPageSize),pages,name,count,back};
}
function drawLevelPager(nav,level) {
  nav.hidden = level.pages <= 1;
  nav.replaceChildren();
  if (nav.hidden) return;
  nav.setAttribute("aria-label",levelCopy.pages);
  const go = sheet => visitLevel(state.area, state.path, state.shelf, sheet);
  const previous = button(levelCopy.previous, "", () => go(state.sheet - 1));
  const next = button(levelCopy.next, "", () => go(state.sheet + 1));
  previous.disabled = state.sheet === 1;
  next.disabled = state.sheet === level.pages;
  const form = el("form","sheet-jump");
  const label = el("label","",levelCopy.pages);
  const field = el("input");
  field.type = "number";
  field.min = 1;
  field.max = level.pages;
  field.required = true;
  field.value = state.sheet;
  label.append(field, " / " + level.pages);
  form.append(label);
  form.addEventListener("submit", event => {
    event.preventDefault();
    go(field.valueAsNumber);
  });
  nav.append(previous,form,next);
}
function levelRow(item, hierarchy) {
  const row = button("", "guide-row", item.open);
  row.dataset.key = item.key;
  row.dataset.kind = item.kind;
  if (item.paper) row.dataset.paper = item.paper.id;
  markGuideItem(row, item.branch || state.area, item.path || state.path);
  const ref = item.branch ? sectionNumber(item.branch, item.path) : "";
  const caption = el("span","guide-entry");
  caption.append(el("span","guide-name",item.name));

  if (item.kind === "area") {
    const form = Object.keys(overviewPalette).indexOf(item.branch);
    if (form >= 0) {
      const specimen = svg("svg", {class:"guide-specimen", viewBox:"0 0 54 58", "aria-hidden":"true", focusable:"false"});
      specimen.append(svg("use",{href:"#guide-specimen-" + form}));
      row.append(specimen);
    } else row.append(el("i","topic-mark"));

    const area = hierarchy.byId.get(JSON.stringify([item.branch]));
    const topics = [...(area?.children || [])].sort((a,b) => b.count - a.count);
    if (topics.length) {
      const preview = el("small","guide-preview",topics.slice(0,2).map(topic => topic.name).join(" · "));
      preview.title = preview.textContent;
      caption.append(preview);
    }
  } else if (ref) {
    row.append(el("i","topic-mark"),el("small","toc-section",ref));
  }
  row.append(caption,el("span","guide-number",item.paper ? item.paper.date?.slice(0,4) || "—" : item.count));
  return row;
}
function drawGuide(level) {
  const context = $("guide-context");
  context.replaceChildren();
  if (state.area) {
    const up = button("","guide-back",level.back);
    up.append(icon("back"));
    up.setAttribute("aria-label",messages.guideBack);
    context.append(up);
  }
  $("guide-panel").classList.toggle("in-category",!!state.area);
  $("guide-title").textContent = state.area ? messages.sectionContents : messages.atlasGuide;
  context.append(el("span","",state.area ? level.name : messages.guideDirections));
  const hasPapers = level.entries.some(item => item.paper);
  const hasGroups = level.entries.some(item => !item.paper);
  context.append(el("span", "toc-column",
    [hasGroups && messages.contentsCount, hasPapers && messages.contentsYear].filter(Boolean).join(" / ")));
  const hierarchy = overviewHierarchy(state.papers.values(),overviewWords[messages.edition]);
  $("guide-items").replaceChildren(...level.entries.map(item => levelRow(item,hierarchy)));
  $("guide-items").scrollTop = 0;
}

function highlightGuide(target) {
  for (const row of $("guide-items").querySelectorAll("[data-area]")) {
    const path = JSON.parse(row.dataset.path);
    const within = target && target.branch === row.dataset.area && path.every((key, i) => target.path[i] === key);
    const active = within && (!row.dataset.paper || target.paper === row.dataset.paper);
    row.classList.toggle("traced", Boolean(active));
  }
}
function previewGuideItem(target) {
  const row = target?.closest?.(".guide-row");
  if (!state.locate) forestTrace(row?.dataset.key);
  else if (row) previewOverview(row.dataset.area, JSON.parse(row.dataset.path));
  else previewOverview();
}
const guideItems = $("guide-items");
guideItems.addEventListener("pointerover", e => {
  if (e.pointerType !== "touch") previewGuideItem(e.target);
});
guideItems.addEventListener("pointerleave", () => previewGuideItem(null));
guideItems.addEventListener("focusin", e => previewGuideItem(e.target));
guideItems.addEventListener("focusout", e => previewGuideItem(e.relatedTarget));
window.addEventListener("popstate", restoreLocation);
$("overview-search").addEventListener("input", syncEditionLink);
$("brand-home").addEventListener("click", event => {
  if (!state.papers.size || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  openOverview();
});
$("clear-location").addEventListener("click", () => openOverview());
function drawTopicPapers() {
  const {branch, path} = paperLocation(state.papers.get(state.paper));
  const entries = [...state.papers.values()].filter(p => matchesScope(p, branch, path));
  entries.sort((a, b) => b.date.localeCompare(a.date) || a.name.localeCompare(b.name, messages.lang));
  const fragment = document.createDocumentFragment();
  for (const p of entries) {
    const row = button("", "paper-row" + (p.id === state.paper ? " active" : ""), () => {
      focusPaper(p.id);
    });
    row.title = p.title;
    row.setAttribute("aria-label", p.title);
    row.setAttribute("aria-current", p.id === state.paper ? "true" : "false");
    const meta = el("span", "paper-meta");
    const location = [p.branch, ...p.topicPath.map(t => t.label)];
    applyCategoryStyle(meta, p.branchKey, p.topicPath.map(t => t.key));
    row.style.setProperty("--topic-tone", meta.style.getPropertyValue("--topic-tone"));
    meta.title = location.join(" › ");
    meta.append(el("i", "topic-mark"), el("span", "index-location", location.at(-1)));
    row.append(
      el("span", "paper-name", p.name),
      el("span", "paper-year", p.date.slice(0, 4)),
      meta,
    );
    fragment.append(row);
  }
  $("papers").replaceChildren(fragment);
  $("index-total").textContent = entries.length;
}
function focusPaper(id, updateUrl=true, afterOpen, rewind=null) {
  readerRewind=rewind;
  treeRenderer.view?.cancel();
  cancelAnimationFrame(forest.flight);
  forest.stopRelation?.();forest.stopRelation=null;
  const parent=forest.layer?.dock?.visits.at(-1)?.via?.from;
  const retrace=updateUrl && parent===id && history.state?.fromPaper===id && !afterOpen;
  const open=()=>{
    if(retrace){
      if(rewind)rewind.awaitingPop=id;
      history.back();return;
    }
    displayPaper(id,updateUrl);afterOpen?.();
    if(rewind)requestAnimationFrame(()=>advanceReaderRewind(rewind));
  };
  if(updateUrl && id!==state.paper && !forestMotion.matches){
    if(!state.paper && forest.layer?.worldTree && treeRenderer.view.toPaper(id,open))return;
    const layer=forest.layer;
    const mark=layer?.marks?.find(m=>m.item.paper?.id===id);
    if(mark && !state.paper && forest.host.getBoundingClientRect().width){
      flyToPaper(layer,layer.grove.get(forest.model.branch),mark,open);return;
    }
    if(state.paper && layer?.dock && followPaperRelation(layer,id,open,rewind?.duration))return;
  }
  open();
}
function retraceVisit(index){
  const visits=forest.layer?.dock?.visits;
  if(!visits || index<0 || index>=visits.length-1)return;
  const distance=visits.length-1-index;
  const rewind={index,depth:visits.length,duration:distance===1?1250:Math.max(500,1400/distance)};
  readerRewind=rewind;
  advanceReaderRewind(rewind);
}
function advanceReaderRewind(rewind){
  if(readerRewind!==rewind)return;
  const visits=forest.layer?.dock?.visits;
  if(!visits || visits.length!==rewind.depth || visits.length<=rewind.index+1){
    readerRewind=null;
    if(visits && visits.length===rewind.index+1)$("reader-visits").querySelector('[aria-current="page"]')?.focus({preventScroll:true});
    return;
  }
  const target=state.papers.get(visits[rewind.index].id);
  $("reader-status").textContent=pathCopy.travelling(target.name||target.title);
  rewind.depth--;
  focusPaper(visits.at(-2).id,true,undefined,rewind);
}
function syncVisitOverflow(){
  const list=$("reader-visits"),box=list.parentElement;
  if(!box.clientWidth)return;
  const overflow=list.scrollWidth>box.clientWidth+1;
  $("path-earlier").hidden=$("path-later").hidden=!overflow;
  $("path-earlier").disabled=list.scrollLeft<2;
  $("path-later").disabled=list.scrollLeft+list.clientWidth>=list.scrollWidth-2;
}
function revealLatestVisit(){
  syncVisitOverflow();
  const list=$("reader-visits");
  list.scrollLeft=list.scrollWidth;
  syncVisitOverflow();
}
document.querySelector(".reader-toolbar").setAttribute("aria-label",pathCopy.label);
$("reader-visits").setAttribute("aria-label",pathCopy.label);
$("reader-origin").querySelector("small").textContent=pathCopy.label;
$("path-earlier").setAttribute("aria-label",pathCopy.earlier);
$("path-later").setAttribute("aria-label",pathCopy.later);
$("reader-visits").addEventListener("scroll",syncVisitOverflow,{passive:true});
new ResizeObserver(revealLatestVisit).observe($("reader-visits").parentElement);
for(const [id,direction] of [["path-earlier",-1],["path-later",1]]){
  $(id).addEventListener("click",()=>{
    const list=$("reader-visits");
    list.scrollBy({left:direction*list.clientWidth*.85,behavior:forestMotion.matches?"instant":"smooth"});
  });
}
function drawReaderPath(dock,paper){
  const base=dock?.base.paper || paper;
  const ancestry=[base.branch,...base.topicPath.map(t=>t.label)].filter(Boolean);
  const origin=$("reader-origin-name");
  origin.textContent=base.branch;
  if(ancestry.length>1)origin.append(el("span","path-topic"," › "+ancestry.at(-1)));
  origin.parentElement.title=ancestry.join(" › ");
  const visits=dock?.visits || [{id:paper.id}];
  const list=$("reader-visits");
  list.replaceChildren(...visits.map((visit,index)=>{
    const p=state.papers.get(visit.id),title=p.name||p.title;
    const item=el("li");
    if(index===visits.length-1){
      const current=el("strong","",title);
      current.setAttribute("aria-current","page");current.tabIndex=-1;current.title=p.title;
      item.append(current);
    }else{
      const link=button(title,"",()=>retraceVisit(index));
      link.setAttribute("aria-label",pathCopy.returnTo(p.title||title));
      link.title=link.getAttribute("aria-label");item.append(link);
    }
    return item;
  }));
  revealLatestVisit();
}
function updateReaderNavigation(paper){
  const dock=forest.layer?.dock,origin=dock?.base.origin,from=dock?.visits.at(-1)?.via?.from;
  const peer=state.papers.get(from),en=messages.edition==="en";
  const back=peer ? (en?"Back to ":"返回 ")+(peer.name||peer.title) :
    state.libraryFrom ? messages.libBackResults : origin && !origin.area ? (en?"Back to atlas":"返回总图") : (en?"Back to topic map":"返回主题图谱");
  $("reader-back-label").textContent=back;$("reader-back").title=back;
  drawReaderPath(dock,paper);
  $("reader-status").textContent=(en?"Reading · ":"正在阅读 · ")+(paper.name||paper.title);
}
$("reader-back").addEventListener("click",()=>{
  const dock=forest.layer?.dock;
  if(!dock)return;
  const previous=dock.visits.at(-1).via?.from;
  if(previous){focusPaper(previous);return;}
  if(state.libraryFrom){location.assign(state.libraryFrom);return;}
  const entry=dock.base.origin;
  if(entry)openOverview(entry.area,entry.path,entry);
  else openOverview(dock.base.branch,dock.base.path);
});
function displayPaper(id,updateUrl) {
  const previousPaper=state.paper;
  const origin=!previousPaper && updateUrl && forest.model && !forest.model.paper ?
    {area:state.area,path:[...state.path],shelf:state.shelf,sheet:state.sheet,locate:state.locate,guide:$("overview-page").classList.contains("show-guide")} : null;
  const entering = state.paper !== id;
  if (updateUrl && entering) history.pushState({fromPaper:previousPaper}, "", location.href);
  state.paper = id;
  state.area = "";
  state.path = [];
  state.locate = null;
  collectNeighborhood(id);
  rememberForestPosition();
  setScreen(true);
  state.zoom = 1;
  const pairs=state.adj.get(id);
  const pair=pairs.find(p=>other(p,id)===previousPaper) || pairs[0];
  state.pair = pair || null;
  state.relation = pair?.relations[0] || null;
  state.tab = pair ? "evidence" : "paper";
  if (!updateUrl) {
    const query = new URLSearchParams(location.search);
    const relation = query.get("relation");
    if (relation) {
      const group = localPairs().find(g => g.relations.some(r => r.id === relation));
      if (group) {
        if (!isDirect(group) && !state.continuations.get(group)?.has(relation)) state.context = true;
        state.pair = group;
        state.relation = group.relations.find(r => r.id === relation);
      }
    }
    if (pair && ["paper", "evidence"].includes(query.get("tab"))) state.tab = query.get("tab");
  }
  closeIndex();
  drawTopicPapers();
  const p = state.papers.get(id);
  const target = paperLocation(p);
  showSectionReference($("paper-section-ref"), target);
  drawTrail($("paper-crumbs"), target, {detail:true});
  drawLocator($("locate-paper"), [...state.papers.values()], target);
  renderPaperHierarchy($("paper-hierarchy"), p, {
    onCategory: (branch, sub, path) => openOverview(branch, path),
    onPaper: id => focusPaper(id),
    onRelation: (group, relation) => { selectRelation(group, relation); showEvidence(); },
  });
  const saved=!updateUrl && history.state?.leafTrail;
  showForest({key:id, paper:p, branch:target.branch, path:target.path,origin,saved});
  const dock=forest.layer?.dock;
  if(dock)history.replaceState({...history.state,leafTrail:{origin:dock.base.origin,visits:dock.visits}},"");
  updateReaderNavigation(p);
  if(entering){
    const query=new URLSearchParams(location.search);
    const linkedRecord=!updateUrl && (query.has("tab") || query.has("relation"));
    const catalogueOnly=!p.methods?.length && !p.findings?.length;
    if(catalogueOnly && !linkedRecord)state.tab="paper";
    $("reader-relations").open=state.presenting;
    $("reader-record").open=state.presenting || catalogueOnly || linkedRecord;
  }
  drawDirectRelations(p);
  if(updateUrl && entering && !forestMotion.matches){
    const panel=$("paper-hierarchy").closest(".hierarchy-shell");
    panel.getAnimations().forEach(a=>a.cancel());
    const delay=previousPaper?45:185;
    panel.animate([{opacity:0,transform:"translateX(25px)",clipPath:"inset(0 0 0 5%)"},
      {opacity:1,transform:"none",clipPath:"inset(0 0 0 0)"}],
      {duration:420,delay,fill:"backwards",easing:forestEase});
  }
  drawView();
  drawInspector();
  if (updateUrl && entering) {
    window.scrollTo(0, 0);
    document.querySelector(".detail-maps").scrollTop = 0;
    $("hierarchy-title").focus({preventScroll:true});
  }
  const activeRow = $("papers").querySelector(".active");
  if (activeRow && $("papers").clientHeight) {
    const list = $("papers");
    const bounds = list.getBoundingClientRect();
    const row = activeRow.getBoundingClientRect();
    if (row.top < bounds.top) list.scrollTop += row.top - bounds.top;
    if (row.bottom > bounds.bottom) list.scrollTop += row.bottom - bounds.bottom;
  }
}
function returnLibraryPath(value, edition = messages.edition) {
  if (!value || !/^\/(en|zh)\/library\/(?:[?#]|$)/.test(value)) return "";
  const url = new URL(value, location.origin);
  return "/" + edition + "/library/" + url.search + url.hash;
}
function libraryPath(branch, topics, origin, legacy) {
  const query = new URLSearchParams({from: origin});
  const useLegacy = legacy?.size > 0;
  const selectedBranch = useLegacy ? legacy.get("branch") : branch;
  if (selectedBranch) query.set("area", selectedBranch);
  if (!useLegacy) topics.forEach(key => query.append("topic", key));
  for (const key of ["q", "sort"]) {
    const value = legacy?.get(key);
    if (value) query.set(key, value);
  }
  return "/" + messages.edition + "/library/?" + query;
}
function updateLibraryLinks(query, hash) {
  const atlasQuery = new URLSearchParams(query);
  atlasQuery.delete("libraryFrom");
  const origin = "/" + messages.edition + "/" + (atlasQuery.size ? "?" + atlasQuery : "") + hash;
  $("guide-search-origin").value = origin;
  $("paper-search-origin").value = origin;
  $("guide-library").hidden = !state.area;
  $("guide-library").textContent = state.path.length ? messages.libViewTopic : messages.libViewArea;
  $("guide-library").href = libraryPath(state.area, state.path, origin);
  $("return-library").hidden = !state.libraryFrom;
  if (state.libraryFrom) $("return-library").href = state.libraryFrom;
  if (state.paper) {
    const {branch, path} = paperLocation(state.papers.get(state.paper));
    $("topic-library").textContent = (state.legacySearch.size ? messages.libTitle :
      path.length ? messages.libViewTopic : messages.libViewArea);
    $("topic-library").href = libraryPath(branch, path, origin, state.legacySearch);
  }
}
function syncEditionLink() {
  if (restoringLocation || !state.papers.size) return;
  const query = new URLSearchParams(state.legacySearch);
  if (treeRenderer.mode !== "svg") query.set("renderer",treeRenderer.mode);
  if (new URLSearchParams(location.search).get("quality")==="low")query.set("quality","low");
  if (state.paper) {
    query.set("paper",state.paper);
    const direct = state.adj.get(state.paper);
    if (state.relation && state.relation.id !== direct[0]?.relations[0].id) query.set("relation",state.relation.id);
    if (state.tab !== (direct.length ? "evidence" : "paper")) query.set("tab",state.tab);
    if (state.view === "list") query.set("view",state.view);
    if (state.context) query.set("context","1");
    if (state.libraryFrom) query.set("libraryFrom",state.libraryFrom);
  }
  if (state.area) query.set("area",state.area);
  state.path.forEach(key => query.append("topic",key));
  if (!state.paper && state.area && state.shelf) query.set("shelf",state.shelf);
  if (!state.paper && state.sheet > 1) query.set("sheet",state.sheet);
  if (state.locate?.paper) query.set("pin",state.locate.paper);
  else if (state.locate) {
    query.set("pinArea",state.locate.branch);
    state.locate.path.forEach(key => query.append("pinTopic",key));
  }
  if ($("overview-search").value) query.set("find",$("overview-search").value);
  if (state.presenting) query.set("stage","1");
  if (!state.paper && narrowScreen.matches && $("overview-page").classList.contains("show-guide")) query.set("pane","guide");
  const current = query.size ? "?" + query : "";
  const otherQuery = new URLSearchParams(query);
  if (otherQuery.has("libraryFrom")) otherQuery.set("libraryFrom", returnLibraryPath(state.libraryFrom, messages.other));
  const hash = location.hash;
  $("edition-switch").href = "/" + messages.other + "/" + (otherQuery.size ? "?" + otherQuery : "") + hash;
  if (location.search !== current) history.replaceState(history.state, "", location.pathname + current + hash);
  updateLibraryLinks(query, hash);
}
function showEvidence() {
  $("reader-record").open=true;
  $("inspector").focus({preventScroll: true});
  if (state.presenting) {
    $("inspector-body").scrollTop = 0;
    return;
  }
  $("inspector").scrollIntoView({block: "start"});
}
function selectPair(pair) {
  selectRelation(pair, state.pair === pair ? state.relation : graphRelations(pair)[0]);
}
function selectRelation(pair, relation) {
  if (state.relation === relation && state.pair === pair && state.tab === "evidence") return;
  state.relation = relation;
  state.pair = pair;
  state.tab = "evidence";
  drawView();
  drawInspector();
}
function openAtlasMethod(paperId, methodId) {
  if(paperId!==state.paper){focusPaper(paperId,true,()=>openAtlasMethod(paperId,methodId));return;}
  const index = state.papers.get(paperId).methods.findIndex(method => method.id === methodId);
  const control = $("paper-hierarchy").querySelector('[data-method-index="' + index + '"]');
  if (!control) return;
  if (control.getAttribute("aria-expanded") !== "true") control.click();
  control.focus({preventScroll:true});
  control.scrollIntoView({block:"center"});
}
function isDirect(pair) {
  return pair.a === state.paper || pair.b === state.paper;
}
function isMethodEdge(r) {
  return ["MODIFIES", "BUILDS_ON"].includes(r.kind) && r.sourceMethodId && r.targetMethodId;
}
function collectNeighborhood(id) {
  const direct = state.adj.get(id);
  const neighbors = new Set(direct.map(pair => other(pair, id)));
  const earlier = new Set(), later = new Set();
  for (const pair of direct) for (const relation of pair.relations.filter(isMethodEdge)) {
    if (relation.source === id) earlier.add(relation.targetMethodId);
    if (relation.target === id) later.add(relation.sourceMethodId);
  }
  state.continuations = new Map();
  state.neighborPairs = new Set();
  for (const pair of state.pairs.values()) {
    if (isDirect(pair)) continue;
    if (neighbors.has(pair.a) && neighbors.has(pair.b)) state.neighborPairs.add(pair);
    const next = pair.relations.filter(r => isMethodEdge(r) &&
      (earlier.has(r.sourceMethodId) || later.has(r.targetMethodId)));
    if (next.length) state.continuations.set(pair, new Set(next.map(r => r.id)));
  }
}
function graphRelations(pair) {
  if (isDirect(pair) || (state.context && state.neighborPairs.has(pair))) return pair.relations;
  const line = state.continuations.get(pair);
  return pair.relations.filter(r => line?.has(r.id));
}
function localPairs() {
  return [...new Set([...state.adj.get(state.paper), ...state.continuations.keys(), ...state.neighborPairs])];
}
function visiblePairs() {
  return state.context ? localPairs() : [...state.adj.get(state.paper), ...state.continuations.keys()];
}
function setView(view) {
  state.view = view;
  drawView();
}
function drawView() {
  syncEditionLink();
  const pairs = visiblePairs();
  $("relationship-plate").hidden = !pairs.length;
  $("reader-relations").hidden=!pairs.length;
  const n=state.adj.get(state.paper).length;
  $("reader-relations-label").textContent=messages.edition==="en" ? "Direct links and relationship map · "+n : "直系论文与关系图 · "+n;
  $("evidence-tab").hidden = !pairs.length;
  if (!pairs.length) {
    $("network").replaceChildren();
    $("relation-list").replaceChildren();
    return;
  }
  $("graph-tab").setAttribute("aria-pressed", state.view === "graph");
  $("list-tab").setAttribute("aria-pressed", state.view === "list");
  $("plot").hidden = state.view !== "graph";
  $("relation-list").hidden = state.view !== "list";
  const neighbors = new Set([state.paper, ...pairs.flatMap(g => [g.a, g.b])]).size;
  const canExpand = [...state.neighborPairs].some(g => (state.continuations.get(g)?.size || 0) < g.relations.length);
  $("context-toggle").disabled = !canExpand;
  $("context-toggle").checked = canExpand && state.context;
  $("context-toggle").closest("label").hidden = !canExpand;
  $("zoom-fit").parentElement.hidden = state.view !== "graph";
  $("relation-preview").hidden = true;
  $("research-title").textContent = message("paperResearchLinks", {name:state.papers.get(state.paper).name});
  const summary = $("selected-edge-description");
  summary.textContent = state.relation ? relationDescription(state.relation) : "";
  summary.style.setProperty("--edge-tone", state.relation ? TYPES[state.relation.kind].color : "transparent");
  $("jump-label").textContent = state.pair ? messages.readEvidence : messages.paperTab;
  $("map-count").textContent = message("mapCounts", {
    n: neighbors, m: pairs.length,
    papers: neighbors === 1 ? messages.onePaper : messages.manyPapers,
    links: pairs.length === 1 ? messages.oneLink : messages.manyLinks
  });
  if (state.view === "graph") {
    drawNetwork(pairs);
    return;
  }
  const rows = pairs.map((g) => {
    const relations = graphRelations(g);
    const r = (state.pair === g ? state.relation : null) || relations[0];
    const b = button("", "list-edge" + (g === state.pair ? " active" : ""), () => {
      selectPair(g);
      $("relation-list").querySelector(".active")?.focus({preventScroll:true});
    });
    b.setAttribute("aria-pressed", g === state.pair);
    const line = el("i", "swatch " + TYPES[r.kind].swatch);
    b.append(
      line,
      el(
        "b",
        "",
        state.papers.get(r.source).name +
          (r.kind === "SHARED" ? " ↔ " : " → ") +
          state.papers.get(r.target).name,
      ),
      el(
        "small",
        "",
        relations.length > 1 ? message("otherTypes", {type: TYPES[r.kind].label, n: relations.length}) : TYPES[r.kind].label,
      ),
    );
    return b;
  });
  $("relation-list").replaceChildren(
    ...(rows.length ? rows : [el("p", "empty", messages.noLinks)]),
  );
}
function svgText(layer, x, y, text, cls) {
  const t = svg("text", { x, y, class: cls });
  t.textContent = text;
  layer.append(t);
  return t;
}
function titleFor(g, label, action) {
  g.setAttribute("role", "button");
  g.setAttribute("tabindex", "0");
  g.setAttribute("aria-label", label);
  const title = svg("title");
  title.textContent = label;
  g.append(title);
  g.addEventListener("click", action);
  g.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      action();
    }
  });
}
function drawInspector() {
  syncEditionLink();
  if (state.presenting) $("inspector-body").scrollTop = 0;
  const isPaper = state.tab === "paper";
  $("paper-tab").setAttribute("aria-pressed", isPaper);
  $("evidence-tab").setAttribute("aria-pressed", !isPaper);
  const body = el("article", "dossier");
  $("inspector-body").replaceChildren(body);
  if (isPaper) {
    paperDetails(body);
    return;
  }

  const r = state.relation;
  if (!r) {
    body.append(el("p", "reader-empty", messages.noLinksHelp));
    return;
  }
  const pair = state.pair;
  const title = el("div", "reader-title-row");
  const heading = el("h3", "reader-heading");
  heading.append(
    el("span", "", state.papers.get(r.source).name),
    el("span", "reader-direction", r.kind === "SHARED" ? "↔" : "→"),
    el("span", "", state.papers.get(r.target).name),
  );
  const passages = new Set(r.evidence.map((ref) => ref.id)).size;
  const count = el("span", "reader-count");
  count.append(icon("quote"), passages === 1 ? messages.oneWitness : message("witnessCount", {n: passages}));
  title.append(heading, count);
  body.append(title);

  const types = el("div", "reader-types");
  types.setAttribute("role", "group");
  types.setAttribute("aria-label", messages.relationPicker);
  const visible = graphRelations(pair);
  for (const rel of visible) {
    const siblings = visible.filter((item) => item.kind === rel.kind);
    let label = TYPES[rel.kind].label;
    if (siblings.length > 1) {
      const detail = rel.mechanism || rel.method;
      const distinct = detail && siblings.filter(item => (item.mechanism || item.method) === detail).length === 1;
      label += " · " + (distinct ? detail : siblings.indexOf(rel) + 1);
    }
    const multiple = visible.length > 1;
    const choice = multiple ? button("", "reader-type", () => {
      if (state.relation === rel) return;
      selectRelation(pair, rel);
      const next = [...$("inspector-body").querySelectorAll("button[data-relation]")].find(b => b.dataset.relation === rel.id);
      next?.focus({preventScroll: true});
    }) : el("span", "reader-type");
    choice.dataset.kind = rel.kind;
    choice.dataset.relation = rel.id;
    choice.append(el("i", "reader-swatch"), el("span", "", label));
    if (multiple) choice.setAttribute("aria-pressed", rel === r);
    else choice.classList.add("only");
    types.append(choice);
  }
  const scope = r.kind === "SHARED" ? message("sameMechanism", {name: r.mechanism}) : r.scope;
  body.append(types);
  if (scope) body.append(el("p", "reader-scope", scope));
  const box = el("div", "reader-quotes");
  body.append(box);
  loadEvidence(box, r.evidence, r.source);

  const facts = [];
  if (r.method) facts.push([messages.method, [r.method, r.targetMethod].filter(Boolean).join(" / ")]);
  if (r.kept) facts.push([messages.retains, r.kept]);
  if (r.changed) facts.push([messages.changes, r.changed]);
  (r.scopes || []).forEach((text, i) => facts.push([state.papers.get(i ? r.target : r.source).name, text]));
  if (facts.length) {
    const details = el("details", "reader-more");
    const fields = el("dl", "reader-facts");
    for (const [label, value] of facts) fields.append(el("dt", "", label), el("dd", "", value));
    details.append(el("summary", "", messages.scope), fields);
    body.append(details);
  }
}

function evidencePassage(e, refs) {
  const passage = el("div", "reader-passage");
  const locator = el("div", "reader-location");
  const roles = [...new Set(refs.filter(ref => ref.id === e.id && ref.role).map(ref => ref.role))];
  if (roles.length) locator.append(el("strong", "", roles.join(" / ")));
  const pointer = e.anchor ? "#" + e.anchor : e.page != null ? message("pageNumber", {n: e.page}) : "";
  if (pointer) locator.append(el("span", "reader-anchor", pointer));
  const text = el(englishEdition ? "blockquote" : "p", "reader-excerpt");
  const actions = el("div", "reader-actions");
  const caption = el("p", "reader-citation", [e.locator, e.version].filter(Boolean).join(" · "));
  const show = parts => text.replaceChildren(parts[0], el("mark", "", parts[1]), parts[2]);
  if (englishEdition && e.excerpt) {
    show(e.excerpt);
    if (e.context && e.context.join("") !== e.excerpt.join("")) {
      const expand = button(messages.readContext, "reader-action secondary", () => {
        const open = expand.getAttribute("aria-expanded") !== "true";
        expand.setAttribute("aria-expanded", open);
        expand.textContent = open ? messages.hideContext : messages.readContext;
        show(open ? e.context : e.excerpt);
      });
      expand.setAttribute("aria-expanded", "false");
      actions.append(expand);
    }
  } else if (!englishEdition) {
    text.textContent = e.paraphrase;
    if (e.excerpt) {
      const url = new URL("/en/source/", location.origin);
      url.searchParams.set("id", e.id);
      if (e.revision) url.searchParams.set("revision", e.revision);
      const original = sourceLink(url, messages.original);
      original.classList.add("reader-action", "primary");
      actions.append(original);
    }
  }
  const published = sourceLink(e.url, messages.openSource);
  published.classList.add("reader-action", "secondary");
  actions.append(published);
  if (locator.childElementCount) passage.append(locator);
  if (text.textContent) passage.append(text);
  if (e.issue) passage.append(el("p", "reader-issue", message("sourceGap", {issue: e.issue})));
  passage.append(caption, actions);
  return passage;
}

async function loadEvidence(box, refs, firstPaper) {
  if (!refs.length) {
    box.replaceChildren(el("p", "reader-pending", messages.noEvidence));
    return;
  }
  box.replaceChildren(el("p", "reader-pending", messages.reading));
  box.setAttribute("aria-busy", "true");
  const query = new URLSearchParams({lang: messages.edition});
  if (state.revision) query.set("revision", state.revision);
  for (const id of new Set(refs.map(ref => ref.id))) query.append("id", id);
  try {
    const response = await fetch("/api/evidence?" + query);
    if (!response.ok) throw new Error(messages.sourceError);
    const rows = await response.json();
    if (!box.isConnected) return;
    rows.sort((a, b) => Number(b.paper === firstPaper) - Number(a.paper === firstPaper));
    const sources = new Map();
    for (const e of rows) {
      if (!sources.has(e.paper)) {
        const card = el("section", "reader-source");
        const head = el("header", "reader-source-head");
        head.append(icon("paper"), el("h4", "", state.papers.get(e.paper).name));
        if (!englishEdition) head.append(el("small", "", messages.paraphrase));
        card.append(head);
        sources.set(e.paper, card);
      }
      sources.get(e.paper).append(evidencePassage(e, refs));
    }
    box.replaceChildren(...sources.values());
  } catch {
    if (!box.isConnected) return;
    const error = el("p", "reader-issue", messages.sourceError);
    error.append(button(messages.retryRead, "reader-action secondary", () => loadEvidence(box, refs, firstPaper)));
    box.replaceChildren(error);
  } finally {
    box.removeAttribute("aria-busy");
  }
}

function expandableWitness(card, ids) {
  if (!ids.length) return;
  const details = el("details", "reader-witness");
  const summary = el("summary", "", message("showEvidence", {n: ids.length}));
  const box = el("div", "reader-quotes");
  details.append(summary, box);
  details.addEventListener("toggle", () => {
    summary.textContent = details.open ? messages.hideEvidence : message("showEvidence", {n: ids.length});
    if (details.open && !box.childElementCount)
      loadEvidence(box, ids.map(id => ({ id })), state.paper);
  });
  card.append(details);
}

function paperDetails(body) {
  const p = state.papers.get(state.paper);
  const standalone = !state.adj.get(p.id).length;
  body.classList.toggle("standalone-record", standalone);
  const bibliography = el("header", "reader-bibliography");
  const top = el("div", "reader-title-row");
  const open = sourceLink(p.url, messages.openPaper);
  open.classList.add("reader-action", "secondary");
  top.append(el("h3", "reader-paper-title", p.title), open);
  const category = [p.branch, ...p.topicPath.map(topic => topic.label)].join(" › ");
  const date = p.date && p.id.startsWith("proceedings:") ? messages.catalogDate + " " + p.date : p.date;
  const meta = el("p", "reader-paper-meta", [date, category, p.version].filter(Boolean).join(" · "));
  bibliography.append(top, meta);
  if (p.authors.length > 4) {
    const byline = el("details", "reader-byline");
    byline.append(el("summary", "", message("authorsCount", {n: p.authors.length})), el("p", "", p.authors.join(" / ")));
    bibliography.append(byline);
  } else if (p.authors.length) bibliography.append(el("p", "reader-paper-meta", p.authors.join(" / ")));
  body.append(bibliography);
  if (standalone) body.append(el("p", "reader-note", messages.noLinks));

  if (p.methods.length) body.append(el("h4", "reader-section-title", messages.method));
  for (const m of p.methods) {
    const card = el("section", "reader-record");
    card.append(el("h5", "", m.name), el("p", "", m.operation));
    if (m.conditions.length || m.costs.length) {
      const fields = el("div", "reader-fields");
      for (const [label, items] of [[messages.conditions, m.conditions], [messages.costs, m.costs]]) {
        if (!items.length) continue;
        const field = el("section");
        const list = el("ul");
        for (const item of items) list.append(el("li", "", item));
        field.append(el("h6", "", label), list);
        fields.append(field);
      }
      card.append(fields);
    }
    expandableWitness(card, m.evidence);
    body.append(card);
  }
  if (p.findings.length) body.append(el("h4", "reader-section-title", messages.findings));
  for (const f of p.findings) {
    const card = el("section", "reader-record");
    card.append(el("p", "", f.claim));
    expandableWitness(card, f.evidence);
    body.append(card);
  }
  if (p.unknowns.length) body.append(el("h4", "reader-section-title", messages.unknowns));
  for (const u of p.unknowns) {
    const entry = el("section", "reader-record");
    entry.append(el("h5", "", u.field), el("p", "", u.reason));
    body.append(entry);
  }
}

const backgroundPanels = document.querySelectorAll(".mast, .intro, .content, #forest-dock, .reader-toolbar");
function setPresentation(on) {
  if (on === state.presenting) return;
  if (on) previousScroll = window.scrollY;
  closeIndex();
  state.presenting = on;
  $("reader-relations").open=on;$("reader-record").open=on;
  document.body.classList.toggle("presenting", on);
  $("stage-toggle").setAttribute("aria-pressed", on);
  $("stage-label").textContent = on ? messages.exitPresent : messages.present;
  if (state.paper) placeForest(true);
  window.scrollTo(0, on ? 0 : previousScroll);
  syncEditionLink();
}
$("stage-toggle").addEventListener("click", () => setPresentation(!state.presenting));
stageScreen.addEventListener("change", e => {
  if (!e.matches && state.presenting) setPresentation(false);
  $("stage-toggle").hidden = !e.matches || !state.papers.size;
});
function closeIndex() {
  if (!$("index").classList.contains("open")) return;
  $("index").classList.remove("open");
  $("index").removeAttribute("role");
  $("index").removeAttribute("aria-modal");
  $("index-scrim").hidden = true;
  $("open-index").setAttribute("aria-expanded", "false");
  document.body.classList.remove("index-open");
  backgroundPanels.forEach(panel => { panel.inert = false; });
  $("open-index").focus({preventScroll:true});
}
function openIndex() {
  $("index").classList.add("open");
  $("index").setAttribute("role", "dialog");
  $("index").setAttribute("aria-modal", "true");
  $("index-scrim").hidden = false;
  $("open-index").setAttribute("aria-expanded", "true");
  document.body.classList.add("index-open");
  backgroundPanels.forEach(panel => { panel.inert = true; });
  $("paper-sections").querySelector("button")?.focus();
}
narrowScreen.addEventListener("change", e => {
  if (!e.matches && !state.presenting) closeIndex();
  if (state.paper) placeForest(true);
  syncEditionLink();
});
$("index").addEventListener("keydown", event => {
  if (event.key !== "Tab" || !$("index").classList.contains("open")) return;
  const controls = [...$("index").querySelectorAll('button:not(:disabled), a[href], input[type="search"], [tabindex="0"]')].filter(node => node.getClientRects().length);
  const first = controls[0], last = controls[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});
$("open-index").addEventListener("click", openIndex);
$("index-close").addEventListener("click", closeIndex);
$("index-scrim").addEventListener("click", closeIndex);
$("context-toggle").addEventListener("change", event => {
  state.context = event.target.checked;
  if (state.pair && !graphRelations(state.pair).includes(state.relation)) {
    const pair = graphRelations(state.pair).length ? state.pair : state.adj.get(state.paper)[0];
    selectRelation(pair, graphRelations(pair)[0]);
  } else {
    drawView();
    drawInspector();
  }
});
$("jump-inspector").addEventListener("click", () => {
  const tab = state.pair ? "evidence" : "paper";
  if (state.tab !== tab) {
    state.tab = tab;
    drawInspector();
  }
  showEvidence();
});
$("graph-tab").addEventListener("click", () => setView("graph"));
$("list-tab").addEventListener("click", () => setView("list"));
$("evidence-tab").addEventListener("click", () => {
  state.tab = "evidence";
  drawInspector();
});
$("paper-tab").addEventListener("click", () => {
  state.tab = "paper";
  drawInspector();
});
for (const [id, step] of [
  ["zoom-in", 0.25],
  ["zoom-out", -0.25],
  ["zoom-fit", 0],
]) {
  $(id).addEventListener("click", () => {
    state.zoom = step ? Math.min(1.5, Math.max(0.75, state.zoom + step)) : 1;
    drawNetwork();
  });
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if ($("index").classList.contains("open")) {
      e.preventDefault();
      closeIndex();
    } else if (state.presenting) {
      e.preventDefault();
      setPresentation(false);
      $("stage-toggle").focus({preventScroll:true});
    }
    return;
  }
  if (
    state.papers.size && e.key === "/" &&
    !e.ctrlKey &&
    !e.metaKey &&
    !["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)
  ) {
    e.preventDefault();
    if (!state.paper) {
      if (narrowScreen.matches) { setCompactGuide(true); syncEditionLink(); }
      $("overview-search").focus();
    }
    else { openIndex(); $("paper-search").focus(); }
  }
});
let researchColumnWidth = 0;
new ResizeObserver(([entry]) => {
  const width = Math.round(entry.contentRect.width);
  if (width === researchColumnWidth) return;
  researchColumnWidth = width;
  if (width && state.paper && state.view === "graph" && !$("relationship-plate").hidden) drawNetwork();
}).observe($("plot"));
async function start() {
  try {
    const data = await fetchAtlas();
    $("load-error").hidden = true;
    setup(data);
    updateBlenderCatalogTotal();
    if (data.revision) watchSync(refreshAtlas);
  } catch {
    $("connection").className = "connection offline";
    $("status-text").textContent = messages.offline;
    const error = $("load-error");
    error.hidden = false;
    error.replaceChildren(messages.dbError, button(messages.retry, "", start));
  }
}

async function fetchAtlas() {
  const response = await fetch("/api/atlas?lang=" + messages.edition);
  if (!response.ok) throw new Error();
  return response.json();
}

async function refreshAtlas({atlas, library}) {
  updateBlenderCatalogTotal(library);
  if (!atlas || atlas === state.revision) return;
  const data = await fetchAtlas();
  if (data.revision === state.revision) return;
  const scroll = window.scrollY;
  const search = $("overview-search");
  const draft = document.activeElement === search ? search.value : null;
  setup(data);
  if (draft !== null) search.value = draft;
  window.scrollTo(0, scroll);
}
start();

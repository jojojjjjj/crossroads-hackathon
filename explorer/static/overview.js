"use strict";

const overviewPalette = Object.freeze({
  "Speculative decoding": "#92483a", "KV caching and reuse": "#34685e",
  "Online serving": "#5f6738", "Attention kernels": "#335d7b",
  "Foundations": "#72536c", "Evaluation and workloads": "#7d6129",
});

// Sibling keys receive the same pigment and printer's mark in every edition.
const overviewFamilies = {
  "Speculative decoding": ["#92483a", "#6b424b", "#865e29", "#6e5366", "#a35236", "#745746"],
  "KV caching and reuse": ["#34685e", "#355c82", "#646b36", "#4d5776", "#286e70", "#56654d"],
  "Online serving": ["#5f6738", "#366c62", "#82602e", "#526847", "#71652f", "#48675a"],
  "Attention kernels": ["#335d7b", "#655779", "#306b68", "#6d5367", "#405a88", "#46666c"],
  "Foundations": ["#72536c", "#85495c", "#465d79", "#78575b", "#63597d", "#655a66"],
  "Evaluation and workloads": ["#7d6129", "#96543e", "#586840", "#864957", "#77672b", "#7a5942"],
};
const overviewShapes = ["diamond", "circle", "square", "triangle", "hexagon", "petal"];
function overviewTopicPath(paper) {
  return Array.isArray(paper.topicPath) ? paper.topicPath : paper.subbranchKey
    ? [{key: paper.subbranchKey, label: paper.subbranchLabel || paper.subbranch}] : [];
}
function overviewStyleIndex(papers) {
  const siblings = new Map(), styles = new Map();
  for (const paper of papers) {
    const path = [paper.branchKey];
    for (const topic of overviewTopicPath(paper)) {
      const parent = JSON.stringify(path);
      if (!siblings.has(parent)) siblings.set(parent, new Set());
      siblings.get(parent).add(topic.key); path.push(topic.key);
    }
  }
  // Walk parents by depth, sorting stable identifiers independently of UI language.
  const levels = [...siblings].map(([key, keys]) => [JSON.parse(key), [...keys].sort()]);
  levels.sort((a, b) => a[0].length - b[0].length);
  for (const [parent, keys] of levels) {
    const colors = overviewFamilies[parent[0]] || overviewFamilies.Foundations;
    const inherited = styles.get(JSON.stringify(parent));
    const slots = [inherited ? (inherited.slot + 1) % colors.length : 0];
    const rgb = colors.map(hex => [1,3,5].map(i => parseInt(hex.slice(i, i + 2), 16)));
    const separation = (a, b) => rgb[a].reduce((sum, c, i) => sum + (c - rgb[b][i]) ** 2, 0);
    // Choose the unused swatch farthest from its nearest assigned sibling.
    while (slots.length < colors.length) {
      const available = colors.map((_, i) => i).filter(i => !slots.includes(i));
      available.sort((a, b) => Math.min(...slots.map(i => separation(b, i))) - Math.min(...slots.map(i => separation(a, i))));
      slots.push(available[0]);
    }
    keys.forEach((key, index) => {
      const slot = slots[index % slots.length];
      const color = index < colors.length ? colors[slot] : alternateTopicColor(colors[slot], Math.floor(index / colors.length));
      styles.set(JSON.stringify([...parent, key]), {color, shape: overviewShapes[slot], slot});
    });
  }
  return styles;
}
function alternateTopicColor(hex, step) {
  // Additional siblings retain the family hue while changing lightness.
  const channel = i => {
    const c = parseInt(hex.slice(i, i + 2), 16);
    const v = step % 2 ? c * (1 - Math.min(.35, .1 + .04 * step)) : c + (255 - c) * Math.min(.65, .13 * step);
    return Math.round(v).toString(16).padStart(2, "0");
  };
  return "#" + channel(1) + channel(3) + channel(5);
}
let overviewStyles;
function overviewTopicStyle(branchKey, pathKeys = []) {
  const papers = state.papers;
  if (!overviewStyles || overviewStyles.source !== papers) {
    overviewStyles = {source: papers, values: overviewStyleIndex(papers.values())};
  }
  return overviewStyles.values.get(JSON.stringify([branchKey, ...pathKeys])) ||
    {color: overviewPalette[branchKey] || "#4d605e", shape: "circle"};
}
function atlasTopicTone(branchKey, pathKeys = []) {
  return overviewTopicStyle(branchKey, pathKeys).color;
}

const overviewWords = {
  zh: {
    all: "全部研究方向", papers: n => n + " 篇论文", count: "篇论文", paper: "论文", branch: "研究方向",
    sampled: n => "图中选录 " + n + " 篇",
    group: "小方向", direct: "直属论文", zoomIn: "放大总图", zoomOut: "缩小总图", fit: "复位视图",
    paperTitle: "题名", author: "第一作者", year: "年份",
    localHelp: "当前层在圆心，直接子项从上方顺时针排列。左右键切换子项，上键回到圆心。回车打开子项，在圆心按回车返回上一级。",
    help: "从中心读向外环。左右键切换同级，上键到父级，下键到子级，回车打开。",
    back: "返回上一层", title: "论文分类总图", move: "拖动空白处平移", up: "上一级",
  },
  en: {
    all: "All research areas", papers: n => n + (n === 1 ? " paper" : " papers"), count: "PAPERS", paper: "Paper",
    sampled: n => n + (n === 1 ? " sampled paper" : " sampled papers"),
    branch: "Research area", group: "Subfield", direct: "Direct papers", zoomIn: "Zoom in", zoomOut: "Zoom out", fit: "Reset view",
    paperTitle: "Title", author: "First author", year: "Year",
    localHelp: "The current level is at the center. Its children follow clockwise. Left and right move between children. Up focuses the center. Press Enter to open a child or return from the center.",
    help: "Read from the center outward. Left and right navigate siblings, up goes to the parent, down to a child. Enter to open.",
    back: "Back one level", title: "Paper classification map", move: "Drag the background to pan", up: "Up one level",
  },
};

// A paper belongs to a single catalog branch or atlas browsing group. Only actual
// classifications become selectable joints. Intermediate forks shape the strokes.
let collectionHierarchy;
function overviewHierarchy(papers, words) {
  if (collectionHierarchy?.papers === state.papers) return collectionHierarchy;
  const root = { id: "all", name: words.all, level: "root", path: [], children: [], count: 0 };
  const byId = new Map([[root.id, root]]);
  const records = new Map();
  for (const paper of papers) {
    const area = paper.branchKey;
    const areaId = JSON.stringify([area]);
    let branch = byId.get(areaId);
    if (!branch) {
      branch = { id: areaId, name: paper.branch, area, path: [], level: "branch", parent: root,
        color: overviewPalette[area] || "#4d605e", shape: "circle", children: [], count: 0 };
      byId.set(areaId, branch);
      root.children.push(branch);
    }
    let parent = branch;
    const topics = overviewTopicPath(paper);
    for (const topic of topics) {
      const path = [...parent.path, topic.key], id = JSON.stringify([area, ...path]);
      let group = byId.get(id);
      if (!group) {
        group = { id, name: topic.label, area, path, level: "group", parent, ...overviewTopicStyle(area,path), children: [], count: 0 };
        byId.set(id, group);
        parent.children.push(group);
      }
      group.count++;
      parent = group;
    }
    if (!records.has(branch)) records.set(branch, new Map());
    const groups = records.get(branch);
    const bucket = topics.length ? topics[0].key : "";
    if (!groups.has(bucket)) groups.set(bucket, []);
    groups.get(bucket).push({paper, parent});
    branch.count++;
    root.count++;
  }
  const order = Object.keys(overviewPalette);
  root.children.sort((a, b) => order.indexOf(a.area) - order.indexOf(b.area) || a.area.localeCompare(b.area,"en"));
  for (const node of byId.values()) {
    if (node === root || !node.children.length) continue;
    node.children.sort((a,b) => a.path.at(-1).localeCompare(b.path.at(-1),"en"));
  }
  // Distribute a fixed number of specimen tips across real branches before laying them out.
  // Within a topic, spread the selections over its finer classifications and dates.
  const specimens = [];
  const previewTopics = [];
  for (const branch of root.children) {
    const buckets = records.get(branch);
    const leading = [...branch.children].sort((a,b) => b.count-a.count).slice(0,6);
    previewTopics.push(...leading);
    const groups = leading.map(node => buckets.get(node.path[0]));
    if (buckets.has("")) groups.push(buckets.get(""));
    const quotas = groups.map(() => 0);
    const budget = Math.min(20, Math.max(12, Math.round(Math.sqrt(branch.count) * 1.45)));
    for (let i = 0; i < budget; i++) {
      let best = -1;
      let bestScore = 0;
      groups.forEach((group, j) => {
        if (quotas[j] === group.length) return;
        const score = group.length ** .32 / (1 + quotas[j]);
        if (score > bestScore) {
          best = j;
          bestScore = score;
        }
      });
      if (best < 0) break;
      quotas[best]++;
    }
    groups.forEach((group,j) => {
      group.sort((a,b) => a.parent.id.localeCompare(b.parent.id, "en") ||
        (a.paper.date || "").localeCompare(b.paper.date || "") || a.paper.id.localeCompare(b.paper.id, "en"));
      for (let i = 0; i < quotas[j]; i++) {
        specimens.push(group[Math.floor((i + .5) * group.length / quotas[j])]);
      }
    });
  }
  collectionHierarchy = {root, byId, specimens, previewTopics, papers:state.papers};
  return collectionHierarchy;
}

// All paper tips refer to individual records. Locating any other paper inserts its actual lineage.
function canopyHierarchy(papers, words, target) {
  const source = overviewHierarchy(papers, words);
  const paper = state.papers.get(typeof target === "string" ? target : target?.paper || target?.paperId);
  const scope = paper ? paperLocation(paper) : target;
  const targetId = scope?.branch ? JSON.stringify([scope.branch, ...(scope.path || [])]) : "";
  const visible = new Set([...source.root.children, ...source.previewTopics]), records = new Map();
  function include(n) { for (; n && !visible.has(n); n = n.parent) visible.add(n); }
  function includePaper(record, parent) {
    include(parent);
    if (!records.has(parent)) records.set(parent, new Map());
    records.get(parent).set(record.id,record);
  }
  for (const {paper:sample, parent} of source.specimens) includePaper(sample,parent);
  const owner = source.byId.get(targetId);
  if (owner) {
    include(owner);
    if (paper) includePaper(paper,owner);
  }
  const byId = new Map();
  function project(n, parent) {
    const copy = {...n,parent,children:[]};
    byId.set(copy.id,copy);
    copy.children = n.children.filter(child => visible.has(child)).map(child => project(child,copy));
    for (const item of records.get(n)?.values() || []) {
      const leaf = {id:item.id, name:item.name || item.title, paper:item, parent:copy, color:copy.color,
        level:"paper", count:1, displayTips:1, children:[]};
      byId.set(leaf.id,leaf);
      copy.children.push(leaf);
    }
    copy.displayTips = Math.max(1,copy.children.reduce((sum,child) => sum + child.displayTips,0));
    return copy;
  }
  return {root:project(source.root,null),byId};
}

function overviewSectorLayout(focus) {
  const positions = new Map();
  function divide(parent, start, end, depth) {
    if (!parent.children.length) return;
    const first = depth === 0;
    const n = parent.children.length;
    const available = end - start;
    const gap = !first && n === 1 ? 0 :
      Math.min(first ? 0.14 : 0.032, available / n * (first ? 0.24 : 0.13));
    const weights = parent.children.map(node => first ? Math.sqrt(node.count) : node.displayTips);
    const sum = weights.reduce((a, b) => a + b, 0);
    let next = start + gap / 2;
    parent.children.forEach((node, i) => {
      const span = (available - gap * n) * weights[i] / sum;
      const min = next, max = min + span;
      positions.set(node, { min, max, depth: depth + 1, angle: (min + max) / 2 });
      divide(node, min, max, depth + 1);
      next = max + gap;
    });
  }
  // Align the top seam between sectors. A single sector retains an opening.
  divide(focus, -Math.PI / 2, 1.5 * Math.PI, 0);
  return positions;
}

function overviewPoint(radius, angle, aspect = 1) {
  return { x: aspect * radius * Math.cos(angle), y: radius * Math.sin(angle), radius, angle, aspect };
}

function overviewVessel(group, from, to, startWidth, endWidth, color, depth, controls) {
  // Control points follow the parent trunk before turning toward the child.
  const gap = to.radius - from.radius;
  const p = controls?.[0] || overviewPoint(from.radius + gap * 0.52, from.angle, from.aspect);
  const q = controls?.[1] || overviewPoint(to.radius - gap * 0.34, to.angle, to.aspect);
  const left = [], right = [], cut = [], centerline = [];
  for (let i = 0; i <= 16; i++) {
    const t = i / 16, s = 1 - t;
    const x = s ** 3 * from.x + 3 * s * s * t * p.x + 3 * s * t * t * q.x + t ** 3 * to.x;
    const y = s ** 3 * from.y + 3 * s * s * t * p.y + 3 * s * t * t * q.y + t ** 3 * to.y;
    const dx = s * s * (p.x - from.x) + 2 * s * t * (q.x - p.x) + t * t * (to.x - q.x);
    const dy = s * s * (p.y - from.y) + 2 * s * t * (q.y - p.y) + t * t * (to.y - q.y);
    const half = (startWidth * s + endWidth * t) / (2 * (Math.hypot(dx, dy) || 1));
    if (i % 2 === 0) centerline.push({ x, y });
    if (startWidth >= 4.2 && i > 1 && i < 12) cut.push(`${x - dy * half * .38},${y + dx * half * .38}`);
    left.push(`${x - dy * half},${y + dx * half}`);
    right.push(`${x + dy * half},${y - dx * half}`);
  }
  const segment = svg("g", { class: "ov-segment" });
  segment.ink = centerline;
  segment.style.setProperty("--ov-tone", color);
  group.append(segment);
  segment.append(svg("path", { d: "M" + left.concat(right.reverse()).join(" L") + " Z",
    class: depth === 0 ? "ov-trunk-ink" : "ov-branch-ink" }));
  if (cut.length) segment.append(svg("path", { d: "M" + cut.join("L"), class: "ov-woodcut" }));
  return segment;
}

function overviewFan(group, start, leaves, coords, color, routes) {
  if (leaves.length <= 2) {
    for (const leaf of leaves)
      routes.get(leaf).push(overviewVessel(group, start, coords.get(leaf), 1.65, 0.77, color, 2));
    return;
  }
  const split = Math.ceil(leaves.length / 2);
  for (const part of [leaves.slice(0, split), leaves.slice(split)]) {
    const first = coords.get(part[0]), last = coords.get(part[part.length - 1]);
    const angle = (first.angle + last.angle) / 2;
    const joint = overviewPoint(start.radius + (first.radius - start.radius) * 0.43, angle, start.aspect);
    const vessel = overviewVessel(group, start, joint, 1.2 + Math.sqrt(part.length) * 0.9, 1.1 + Math.sqrt(part.length) * 0.43, color, 1);
    for (const leaf of part) routes.get(leaf).push(vessel);
    overviewFan(group, joint, part, coords, color, routes);
  }
}

function overviewWrap(text, maxWidth, maxLines = 2) {
  const original = text.textContent;
  let parts = /\s/.test(original) ? original.split(/\s+/) : Array.from(original);
  const sep = /\s/.test(original) ? " " : "";
  if (text.getComputedTextLength() <= maxWidth) return;
  text.textContent = "";
  let current = [], lineCount = 1;
  let line = svg("tspan", { x: 0, dy: 0 });
  text.append(line);
  while (parts.length) {
    const word = parts.shift();
    const next = current.concat(word);
    line.textContent = next.join(sep);
    if (line.getComputedTextLength() <= maxWidth) { current = next; continue; }
    if (lineCount === maxLines || current.length === 0) {
      const chars = Array.from(line.textContent);
      do { chars.pop(); line.textContent = chars.join("").trimEnd() + "…"; }
      while (chars.length && line.getComputedTextLength() > maxWidth);
      break;
    }
    line.textContent = current.join(sep);
    line = svg("tspan", { x: 0, dy: 14 });
    text.append(line);
    lineCount++;
    current = [];
    parts.unshift(word);
  }
}

function overviewSvgText(parent, content, attrs = {}) {
  const text = svg("text", attrs);
  text.textContent = content;
  parent.append(text);
  return text;
}

let overviewSession;
function drawOverview(papers, openPaper, selection = {}, onFocus = () => {}) {
  const host = $("overview-canvas");
  const words = overviewWords[messages.edition] || overviewWords.en;
  if (!host) return;
  if (!overviewSession || overviewSession.host !== host) {
    const canvas = svg("svg", { class: "ov-map", role: "group", "aria-label": words.title });
    const preview = el("div", "ov-preview");
    preview.setAttribute("aria-hidden", "true");
    preview.hidden = true;
    const controls = el("div", "ov-controls");
    const session = { host, canvas, preview, controls, zoom: 1, x: 0, y: 0, words };
    const zoomOut = button("−", "", () => overviewZoom(session, session.zoom / 1.35));
    const reset = button("100%", "ov-zoom-reset", () => overviewZoom(session, 1, true));
    const zoomIn = button("+", "", () => overviewZoom(session, session.zoom * 1.35));
    for (const [b, text] of [[zoomOut, words.zoomOut], [reset, words.fit], [zoomIn, words.zoomIn]]) {
      b.title = text;
      b.setAttribute("aria-label", text);
    }
    controls.append(zoomOut, reset, zoomIn);
    host.replaceChildren(canvas, preview, controls);
    session.buttons = { zoomOut, reset, zoomIn };
    overviewSession = session;
    installOverviewNavigation(session);
    session.resize = new ResizeObserver(() => {
      if (host.clientWidth && host.clientHeight && session.focus)
        renderOverview(session, host.contains(document.activeElement) && canvas.contains(document.activeElement));
    });
    session.resize.observe(host);
  }
  const s = overviewSession;
  const { root, byId } = canopyHierarchy(papers, words, selection.locate);
  const key = $("map-board").querySelector(".key-paper");
  const sampleSize = [...byId.values()].filter(node => node.paper).length;
  key.parentElement.hidden = !sampleSize;
  key.parentElement.replaceChildren(key, words.sampled(sampleSize));
  const target = selection.locate;
  const targetId = typeof target === "string" ? target : target?.paper || target?.paperId ||
    (target?.branch ? JSON.stringify([target.branch, ...(target.path || [])]) : "");
  const pinned = byId.get(targetId);
  const restore = s.canvas.contains(document.activeElement);
  if (pinned || s.pinned || s.focus?.id !== root.id) {
    s.zoom = 1; s.x = s.y = 0; s.activeId = (pinned || root).id;
  }
  Object.assign(s, { root, focus:root, pinned, openPaper, onFocus, onPreview: selection.onPreview, onClearLocate: selection.onClearLocate, words });
  renderOverview(s, restore);
}

function overviewZoom(s, value, reset = false) {
  const was = s.zoom;
  s.zoom = Math.max(1, Math.min(3, value));
  if (reset || s.zoom === 1) { s.x = 0; s.y = 0; }
  else { s.x *= s.zoom / was; s.y *= s.zoom / was; }
  positionOverview(s);
}

function positionOverview(s) {
  if (!s.world) return;
  const limitX = s.width / 2 * (s.zoom - 1), limitY = s.height / 2 * (s.zoom - 1);
  s.x = Math.max(-limitX, Math.min(limitX, s.x));
  s.y = Math.max(-limitY, Math.min(limitY, s.y));
  s.world.setAttribute("transform", `translate(${s.cx + s.x} ${s.cy + s.y}) scale(${s.zoom})`);
  s.canvas.dataset.zoomed = String(s.zoom > 1);
  s.buttons.zoomOut.disabled = s.zoom <= 1;
  s.buttons.zoomIn.disabled = s.zoom >= 3;
  s.buttons.reset.textContent = Math.round(s.zoom * 100) + "%";
  const band = s.zoom < 1.34 ? 0 : s.zoom < 2.4 ? 1 : 2;
  if (s.annotations && s.labelBand !== band) {
    labelOverviewDetails(s, band);
    drawOverviewPin(s);
  }
}

function overviewActivate(s, node) {
  s.activeId = node.id;
  if (node === s.root) overviewZoom(s, 1, true);
  else if (node.level === "paper") s.openPaper(node.paper.id);
  else s.onFocus(node.area, node.path);
}

function overviewHighlight(s, node, origin) {
  if (node && s.highlighted === node && origin !== "keyboard" && origin === s.previewOrigin) return;
  s.previewOrigin = origin;
  if (origin !== "guide") {
    const source = node?.paper ? node.parent : node;
    s.onPreview?.(source?.area && node !== s.focus ? {branch: source.area, path: source.path, ...(node.paper ? {paper: node.id} : {})} : null);
  }
  for (const g of s.canvas.querySelectorAll(".ov-highlight")) g.classList.remove("ov-highlight");
  delete s.canvas.dataset.tracing;
  if (!node || node === s.focus) {
    s.preview.hidden = true;
    s.highlighted = null;
    return;
  }
  s.canvas.dataset.tracing = "true";
  const mark = n => markOverviewNode(s, n, "ov-highlight");
  if (!node.paper) s.regions?.get(node)?.classList.add("ov-highlight");
  for (let current = node; current && current !== s.focus; current = current.parent) mark(current);
  function descendants(n) { for (const child of n.children) { mark(child); descendants(child); } }
  descendants(node);
  s.highlighted = node;
  s.preview.style.setProperty("--ov-tone", node.color);
  const parent = node.parent === s.root ? "" : node.parent.name;
  const detail = node.paper ? node.paper.date?.slice(0, 4) : s.words.papers(node.count);
  s.preview.replaceChildren(el("strong", "", node.paper?.title || node.name),
    el("span", "", [parent,detail].filter(Boolean).join(" · ")));
  s.preview.hidden = false;
  if (origin === "keyboard") {
    const p = s.coords.get(node);
    if (p && s.zoom > 1) {
      const dx = p.x * s.zoom + s.x, dy = p.y * s.zoom + s.y;
      if (Math.abs(dx) > s.cx - 23 || Math.abs(dy) > s.cy - 25) {
        s.x = -p.x * s.zoom; s.y = -p.y * s.zoom;
        positionOverview(s);
      }
    }
  }
}

function installOverviewNavigation(s) {
  const c = s.canvas;
  const item = e => s.nodesById?.get(e.target.closest("[data-ov-id]")?.dataset.ovId);
  const putFocus = node => {
    if (!node) return;
    s.elements.get(s.nodesById.get(s.activeId))?.setAttribute("tabindex", -1);
    const next = s.elements.get(node);
    if (!next) return;
    s.activeId = node.id;
    next.setAttribute("tabindex", 0);
    next.focus({ preventScroll: true });
  };
  c.addEventListener("click", e => {
    if (s.wasDragged) { s.wasDragged = false; return; }
    const node = item(e);
    if (node) overviewActivate(s, node);
    else clearOverviewPin(s);
  });
  c.addEventListener("focusin", e => {
    const node = item(e);
    if (node && e.target.matches(":focus-visible")) overviewHighlight(s, node, "keyboard");
  });
  c.addEventListener("focusout", () => overviewHighlight(s, null));
  c.addEventListener("pointerover", e => { if (e.pointerType !== "touch") overviewHighlight(s, item(e)); });
  c.addEventListener("pointerout", e => {
    if (e.relatedTarget?.closest?.("[data-ov-id]") !== e.target.closest("[data-ov-id]")) overviewHighlight(s, null);
  });
  c.addEventListener("keydown", e => {
    const node = item(e);
    if (!node || e.ctrlKey || e.metaKey || e.altKey) return;
    const siblings = node === s.focus ? [node] : node.parent.children;
    const index = siblings.indexOf(node);
    switch (e.key) {
      case "Enter": case " ": overviewActivate(s, node); break;
      case "ArrowDown": putFocus(node.children[0] || siblings[(index + 1) % siblings.length]); break;
      case "ArrowUp": putFocus(node === s.focus ? node : node.parent); break;
      case "ArrowRight": putFocus(siblings[(index + 1) % siblings.length]); break;
      case "ArrowLeft": putFocus(siblings[(index - 1 + siblings.length) % siblings.length]); break;
      case "Home": putFocus(s.focus); break;
      case "Escape":
        if (s.pinned) clearOverviewPin(s);
        else return;
        break;
      default: return;
    }
    e.preventDefault(); e.stopPropagation();
  });
  let drag;
  c.addEventListener("pointerdown", e => {
    s.wasDragged = false;
    if (s.zoom <= 1 || !e.isPrimary || e.button !== 0 || item(e)) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY, panX: s.x, panY: s.y };
    c.setPointerCapture(e.pointerId);
    c.dataset.dragging = "true";
    e.preventDefault();
  });
  c.addEventListener("pointermove", e => {
    if (e.pointerId !== drag?.id) return;
    if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4) s.wasDragged = true;
    s.x = drag.panX + e.clientX - drag.x; s.y = drag.panY + e.clientY - drag.y;
    positionOverview(s);
  });
  c.addEventListener("lostpointercapture", () => { drag = null; delete c.dataset.dragging; });
}

function overviewCoordinates(focus, sectors, radius, core, aspect = 1) {
  const coords = new Map([[focus, overviewPoint(0, 0)]]);
  const internalDepth = Math.max(0, ...[...sectors].filter(([n]) => !n.paper).map(([, sec]) => sec.depth));
  const innerRadius = Math.max(core + 10, radius * (internalDepth > 3 ? 0.31 : focus.level === "root" ? 0.33 : 0.52));
  const outerRadius = radius * (internalDepth === 2 && focus.level === "root" ? 0.64 : 0.77);
  for (const [node, sector] of sectors) {
    let crown = node;
    while (crown.parent !== focus) crown = crown.parent;
    const span = sectors.get(crown), progress = (sector.angle - span.min) / (span.max - span.min);
    const rank = focus.children.indexOf(crown);
    const tip = .805 + .14 * Math.sin(Math.PI * progress) + .047 * Math.sin(progress * 8.6 + rank * 1.3)
      + .042 * Math.cos(rank * 1.9) + .015 * Math.sin(sector.angle * 17);
    const distance = node.paper ? radius * tip
      : (innerRadius + (outerRadius - innerRadius) * (sector.depth - 1) / Math.max(1, internalDepth - 1))
        * (1 + .085 * Math.sin(2.1 * rank + sector.depth));
    coords.set(node, overviewPoint(distance, sector.angle, aspect));
  }
  return coords;
}

function overviewVessels(focus, sectors, coords, core, vessels) {
  const routes = new Map([...coords.keys()].map(n => [n, []]));
  function drawStems(parent) {
    const terminal = parent.children.filter(n => n.level === "paper");
    if (parent !== focus && terminal.length) overviewFan(vessels, coords.get(parent), terminal, coords, parent.color, routes);
    for (const child of parent.children) {
      if (parent !== focus && child.level === "paper") continue;
      const dest = coords.get(child);
      const arc = sectors.get(child);
      const skew = Math.min(.32, (arc.max - arc.min) * .35);
      const start = parent === focus ? overviewPoint(core + 2, dest.angle - skew, 1) : coords.get(parent);
      const weight = parent === focus ? 2.6 + Math.min(6, Math.sqrt(child.count) * .36) : 1.35 + Math.sqrt(child.displayTips) * .93;
      routes.get(child).push(overviewVessel(vessels, start, dest, weight, Math.max(1, weight * 0.45), child.color, parent === focus ? 0 : 1));
      if (child.children.length) drawStems(child);
    }
  }
  drawStems(focus);
  return routes;
}

function renderOverview(s, restore) {
  const { host, canvas, focus, words } = s;
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  const compact = w < 620;
  const gutter = compact ? 12 : Math.min(160, w * 0.155);
  const radius = Math.min((w - 2 * gutter - (compact ? 44 : 26)) / 2, (h - (compact ? 114 : 102)) / 2);
  const core = Math.min(30, Math.max(20, radius * 0.14));
  const sectors = overviewSectorLayout(focus);
  s.width = w; s.height = h; s.cx = w / 2; s.cy = h / 2 - 4;
  canvas.setAttribute("viewBox", `0 0 ${w} ${h}`);
  canvas.replaceChildren();
  delete canvas.dataset.tracing;
  s.highlighted = null;
  s.preview.hidden = true;
  const desc = svg("desc");
  desc.textContent = words.help;
  canvas.append(desc);
  const world = svg("g", { class: "ov-world" }), guides = svg("g", { class: "ov-guides", "aria-hidden": "true" }),
    vessels = svg("g", { class: "ov-vessels", "aria-hidden": "true" }), nodes = svg("g", { class: "ov-nodes" });
  world.append(guides, vessels, nodes); canvas.append(world); s.world = world;
  s.elements = new Map(); s.nodesById = new Map(); s.labels = new Map();
  const aspect = compact ? 1 : Math.max(1, Math.min(1.52, (w - 2 * gutter) / (radius * 2)));
  s.aspect = aspect;
  s.sectors = sectors; s.radius = radius; s.core = core; s.compact = compact;
  const coords = overviewCoordinates(focus, sectors, radius, core, aspect);
  s.coords = coords;
  s.regions = drawOverviewCrowns(s, guides);
  s.routes = overviewVessels(focus, sectors, coords, core, vessels);
  for (const [node, point] of coords) {
    const isCore = node === focus;
    const label = isCore ? node.name + " · " + words.papers(node.count) + " · " + (node.parent ? words.back : words.fit) :
      node.level === "paper" ? node.paper.title : node.name + " · " + words.papers(node.count);
    const g = svg("g", { class: "ov-node ov-" + (isCore ? "core" : node.level), role: "button",
      "data-ov-id": node.id, "data-ov-level": isCore ? "root" : node.level, "data-depth": sectors.get(node)?.depth || 0,
      tabindex: node.id === s.activeId ? 0 : -1, "aria-label": label,
      transform: `translate(${point.x} ${point.y})` });
    g.style.setProperty("--ov-tone", node.color || "#48483b");
    const title = svg("title"); title.textContent = label; g.append(title);
    let nearest = Infinity;
    if (!isCore) for (const other of coords.values()) {
      if (other !== point) nearest = Math.min(nearest, Math.hypot(other.x - point.x, other.y - point.y));
    }
    if (isCore) {
      g.append(svg("circle", { r: core + 2, class: "ov-core-disc" }));
      overviewSvgText(g, String(node.count), { y: 3, class: "ov-core-count" });
      const unit = messages.edition === "en" && node.count === 1 ? "PAPER" : words.count;
      overviewSvgText(g, unit, { y: 15, class: "ov-core-caption" });
    } else if (node.level === "paper") {
      g.append(svg("circle", { r: Math.min(10, nearest * 0.54), class: "ov-hit" }),
        svg("circle", { r: Math.min(2.7, nearest * 0.39), class: "ov-tip" }));
    } else {
      // In small sectors sibling joints may lie only a few pixels apart.
      const size = Math.min(node.level === "branch" ? 4.8 : 3.9, nearest * 0.43);
      g.append(svg("circle", { r: Math.min(10.5, nearest * 0.48), class: "ov-hit" }));
      if (node.level === "branch") g.append(svg("circle", { r: Math.min(size + 2, nearest * 0.48), class: "ov-branch-ring" }));
      g.append(overviewJoint(node.shape || "circle", size));
    }
    nodes.append(g);
    s.elements.set(node, g); s.nodesById.set(node.id, node);
  }
  labelOverview(s, sectors, radius, compact, gutter);
  s.annotations = svg("g", { class: "ov-annotations" });
  s.pinOverlay = svg("g", { class: "ov-pin-overlay", "aria-hidden": "true", "pointer-events": "none" });
  world.append(s.annotations, s.pinOverlay);
  s.labelBand = -1;
  if (!s.elements.get(s.nodesById.get(s.activeId))) s.activeId = focus.id;
  const active = s.elements.get(s.nodesById.get(s.activeId));
  active.setAttribute("tabindex", 0);
  positionOverview(s);
  if (restore) active.focus({ preventScroll: true });
}

function labelOverview(s, sectors, radius, compact, gutter) {
  const items = s.focus.children, { height, width, focus, words, world } = s;
  const labels = svg("g", { class: "ov-labels" });
  world.append(labels);
  const occupied = [{x:width/2-117,y:height/2-49,w:116,h:49}];
  for (const side of [-1, 1]) {
    const column = items.filter(n => (Math.cos(sectors.get(n).angle) >= 0 ? 1 : -1) === side);
    column.sort((a, b) => Math.sin(sectors.get(a).angle) - Math.sin(sectors.get(b).angle));
    const gap = Math.min(37, (height - 74) / Math.max(1, column.length));
    let prev = -height / 2 + 24 - gap;
    const bottomMargin = side === 1 ? 72 : 49;
    const rows = column.map((node, i) => {
      const sector = sectors.get(node);
      const terminal = [...s.coords].filter(([n]) => !n.children.length && n !== focus && s.sectors.get(n).angle >= sector.min && s.sectors.get(n).angle <= sector.max);
      terminal.sort((a, b) => Math.abs(a[1].angle - sector.angle) - Math.abs(b[1].angle - sector.angle));
      const mid = overviewPoint((terminal[0]?.[1].radius || radius) + 10, sector.angle, s.aspect);
      const y = Math.max(prev + gap, Math.min(height / 2 - bottomMargin - (column.length - i - 1) * gap, mid.y));
      prev = y;
      return { node, mid, y, sector };
    });
    for (const { node, mid, y, sector } of rows) {
      const name = node.name;
      if (compact) {
        const arc = radius + 17;
        // Tangential labels face the reader on both halves of the ring.
        let degrees = sector.angle * 180 / Math.PI + 90;
        while (degrees > 90) degrees -= 180;
        while (degrees < -90) degrees += 180;
        const xy = overviewPoint(arc, sector.angle);
        const label = svg("g", { transform: `translate(${xy.x} ${xy.y}) rotate(${degrees})`,
          class: "ov-ring-label", "data-ov-id": node.id, "aria-hidden": "true" });
        const text = overviewSvgText(label, name, { class: "ov-caption", "text-anchor": "middle" });
        label.style.setProperty("--ov-tone", node.color); labels.append(label); s.labels.set(node, label);
        overviewWrap(text, Math.max(82, (sector.max - sector.min) * arc + 8), 2);
        if (text.querySelectorAll("tspan").length === 2) {
          const rotation = degrees * Math.PI / 180;
          // A wrapped caption continues towards the paper margin on either side.
          if (Math.sin(sector.angle - rotation) < 0) text.setAttribute("y", -13);
          const box = text.getBBox(), cs = Math.cos(rotation), sn = Math.sin(rotation);
          const corners = [box.x, box.x + box.width].flatMap(x => [box.y, box.y + box.height]
            .map(y => ({x:xy.x + cs*x - sn*y, y:xy.y + sn*x + cs*y})));
          const adjust = (axis, size) => {
            const parts = corners.map(point => point[axis]);
            return Math.max(0, -size/2 + 3 - Math.min(...parts)) + Math.min(0, size/2 - 3 - Math.max(...parts));
          };
          label.setAttribute("transform", `translate(${xy.x + adjust("x",width)} ${xy.y + adjust("y",height)}) rotate(${degrees})`);
        }
      } else {
        const exterior = radius * s.aspect * Math.sqrt(Math.max(0, 1 - (y / (radius + 12)) ** 2));
        const x = side * Math.min(width / 2 - gutter + 2, Math.max(Math.abs(mid.x) + 18, exterior + 16));
        const g = svg("g", { class: "ov-callout", "data-ov-id": node.id, "aria-hidden": "true" });
        g.style.setProperty("--ov-tone", node.color);
        const elbow = x - side * 12, end = x - side * 5;
        g.append(svg("path", { class: "ov-leader", d: `M${mid.x} ${mid.y} L${elbow} ${y} H${end}` }));
        const caption = svg("g", { transform: `translate(${x} ${y - 3})`, "text-anchor": side < 0 ? "end" : "start" });
        g.append(caption); labels.append(g); s.labels.set(node, g);
        const text = overviewSvgText(caption, name, { class: "ov-caption" });
        overviewWrap(text, gutter - 12);
        const lines = Math.max(1, text.querySelectorAll("tspan").length);
        const index = typeof sectionNumber === "function" ? sectionNumber(node.area, node.path) : "";
        const quantity = messages.edition === "zh" ? node.count + " 篇" : words.papers(node.count);
        overviewSvgText(caption, [index && "§ " + index, quantity].filter(Boolean).join("  ·  "),
          { y: (lines - 1) * 14 + 15, class: "ov-count" });
        const bounds = caption.getBBox();
        let best;
        for (const push of [0, 14, 29, 48, 76, 105]) {
          for (const lift of [0, -9, 9, -21, 21, -35, 35]) {
            const px = Math.max(-width/2+7-bounds.x, Math.min(width/2-7-bounds.width-bounds.x, x+side*push));
            const py = Math.max(-height/2+7-bounds.y, Math.min(height/2-7-bounds.height-bounds.y, y-3+lift));
            const box = {x:px+bounds.x-3,y:py+bounds.y-3,w:bounds.width+6,h:bounds.height+6};
            let score = Math.abs(px-x) + Math.abs(py-y+3)*1.4;
            for (const point of s.coords.values())
              if (point.x > box.x-4 && point.x < box.x+box.w+4 && point.y > box.y-4 && point.y < box.y+box.h+4)
                score += 500;
            for (const b of occupied)
              if (box.x < b.x+b.w && box.x+box.w > b.x && box.y < b.y+b.h && box.y+box.h > b.y) score += 400;
            if (!best || score < best.score) best = {px,py,box,score};
          }
        }
        occupied.push(best.box);
        caption.setAttribute("transform", `translate(${best.px} ${best.py})`);
        g.firstChild.setAttribute("d", `M${mid.x} ${mid.y} L${best.px-side*12} ${best.py+3} H${best.px-side*5}`);
      }
    }
  }
}

function labelOverviewDetails(s, band) {
  s.labelBand = band;
  for (const [node, label] of s.labels) if (s.annotations.contains(label)) s.labels.delete(node);
  s.annotations.replaceChildren();
  if (s.focus.children.every(n => n.paper) || (s.compact && !band && (!s.pinned || s.pinned.paper))) return;
  const scale = band === 2 ? 2.4 : band === 1 ? 1.45 : 1;
  const ink = [...s.world.querySelectorAll(".ov-segment")].flatMap(line => line.ink);
  const obstacles = [...s.coords].map(([node, p]) => {
    const r = node === s.focus ? s.core + 6 : node.level === "paper" ? 3.8 : 6.5;
    return { x: p.x - r, y: p.y - r, w: r * 2, h: r * 2 };
  });
  const inverse = s.world.getScreenCTM().inverse();
  function reserve(el) {
    const b = el.getBoundingClientRect();
    const a = new DOMPoint(b.left, b.top).matrixTransform(inverse);
    const c = new DOMPoint(b.right, b.bottom).matrixTransform(inverse);
    obstacles.push({ x: a.x - 2, y: a.y - 2, w: c.x - a.x + 4, h: c.y - a.y + 4 });
  }
  for (const label of s.labels.values()) for (const t of label.querySelectorAll("text")) reserve(t);
  reserve(s.controls);
  function annotate(node) {
    if (s.labels.has(node) || node === s.pinned) return false;
    const p = s.coords.get(node);
    const g = svg("g", { class: "ov-annotation", "data-ov-id": node.id, "aria-hidden": "true" });
    g.style.setProperty("--ov-tone", node.color);
    const text = overviewSvgText(g, node.name, { "font-size": 11.3 / scale });
    s.annotations.append(g);
    overviewWrap(text, (node.level === "paper" ? 94 : 124) / scale, 1);
    const b = text.getBBox(), w = b.width, h = b.height, pad = 2 / scale;
    let best = null;
    const outward = Math.cos(p.angle) >= 0 ? 1 : -1;
    for (const side of [outward, -outward]) {
      for (const dx of [7, 18, 34, 53, 76]) {
        for (const offsetY of [-4, 8, -18, 22, -32, 38, -47, 50]) {
          const x = p.x + side * dx / scale - (side < 0 ? w : 0);
          const y = p.y + offsetY / scale - h / 2;
          if (x < -s.width / 2 + 8 || x + w > s.width / 2 - 8 ||
              y < -s.height / 2 + 12 || y + h > s.height / 2 - 12) continue;
          if (obstacles.some(o => x < o.x + o.w + pad && x + w + pad > o.x &&
              y < o.y + o.h + pad && y + h + pad > o.y)) continue;
          // A little extra leader length buys legible labels in the gaps between veins.
          const crossings = ink.filter(q => q.x >= x - pad && q.x <= x + w + pad &&
            q.y >= y - pad && q.y <= y + h + pad).length;
          const cost = crossings * 4 + dx * .26 + Math.abs(offsetY) * .23 + (side === outward ? 0 : 3);
          if (!best || cost < best.cost) best = { x, y, cost, side };
        }
      }
    }
    if (!best) { g.remove(); return false; }
    const { x, y, side } = best;
    text.setAttribute("transform", `translate(${x - b.x} ${y - b.y})`);
    const endX = side > 0 ? x - pad : x + w + pad, endY = y + h / 2;
    const diffX = endX - p.x, diffY = endY - p.y;
    const len = Math.hypot(diffX, diffY) || 1;
    g.insertBefore(svg("path", { class: "ov-annotation-line",
      d: `M${p.x + diffX / len * 5} ${p.y + diffY / len * 5} L${endX} ${endY}` }), text);
    obstacles.push({ x: x - pad, y: y - pad, w: w + 2 * pad, h: h + 2 * pad });
    s.labels.set(node, g);
    return true;
  }
  // Offer every main direction one label before spending space on a second.
  function distribute(buckets, target) {
    let count = 0;
    while (count < target && buckets.some(rows => rows.length)) {
      for (const rows of buckets) {
        while (rows.length) if (annotate(rows.shift())) { count++; break; }
        if (count >= target) break;
      }
    }
  }
  // A located paper's actual ancestry gets first choice of label positions.
  // The selected node has its own caption, including on compact screens.
  if (s.pinned) {
    if (!s.compact)
      for (let ancestor = s.pinned.parent; ancestor && ancestor !== s.focus; ancestor = ancestor.parent)
        if (ancestor.level === "group") annotate(ancestor);
    if (!s.pinned.paper) {
      const members = [];
      function collect(n) { if (n.paper) members.push(n); else n.children.forEach(collect); }
      collect(s.pinned);
      distribute([members], s.compact ? 6 : 15);
    }
    if (!band) return;
  }
  const branches = s.focus.children;
  const groups = [...s.coords.keys()].filter(n => n.level === "group" && n.parent !== s.focus);
  const within = (n, ancestor) => {
    for (let parent = n.parent; parent && parent !== s.focus; parent = parent.parent)
      if (parent === ancestor) return true;
    return false;
  };
  distribute(branches.map(b => groups.filter(n => within(n, b))
      .sort((a, b) => a.path.length - b.path.length || b.count - a.count)),
    band ? Infinity : s.width >= 850 ? 8 : 5);
  const papers = [...s.coords.keys()].filter(n => n.level === "paper");
  if (band || !s.compact && s.width >= 780) {
    const subjectNames = new Set([...branches,...groups].map(node => node.name));
    const shortTitle = name => name.length <= (/\p{Script=Han}/u.test(name) ? 7 : 15);
    const buckets = branches.map(branch => papers
      .filter(node => within(node,branch) && (band || shortTitle(node.name) && !subjectNames.has(node.name)))
      .sort((a,b) => a.name.length - b.name.length));
    // Reveal more captions as space opens up. Every tip also has its complete title on focus.
    distribute(buckets, band === 2 ? 40 : band === 1 ? 15 : 2);
  }
}

function previewOverview(branchKey = "", subbranchKey = "", paperId = "", topicPath) {
  const s = overviewSession;
  if (!s?.world || s.host.offsetParent === null) return;
  const path = topicPath || (Array.isArray(subbranchKey) ? subbranchKey : subbranchKey ? [subbranchKey] : []);
  const id = paperId || JSON.stringify([branchKey, ...path]);
  overviewHighlight(s, s.nodesById.get(id) || null, "guide");
}

function markOverviewNode(s, node, style) {
  s.elements.get(node)?.classList.add(style);
  s.labels.get(node)?.classList.add(style);
  for (const segment of s.routes.get(node) || []) segment.classList.add(style);
}

function clearOverviewPin(s) {
  if (!s.pinned) return;
  s.pinned = null;
  s.elements.get(s.nodesById.get(s.activeId))?.setAttribute("tabindex", -1);
  s.activeId = s.focus.id;
  s.elements.get(s.focus).setAttribute("tabindex", 0);
  if (s.canvas.contains(document.activeElement)) s.elements.get(s.focus).focus({preventScroll:true});
  drawOverviewPin(s);
  s.onClearLocate?.();
}

function drawOverviewPin(s) {
  const overlay = s.pinOverlay;
  if (!overlay) return;
  overlay.replaceChildren();
  for (const el of s.canvas.querySelectorAll(".ov-pinned,.ov-pinned-child,.ov-selected-crown"))
    el.classList.remove("ov-pinned", "ov-pinned-child", "ov-selected-crown");
  s.canvas.querySelector("[aria-current=location]")?.removeAttribute("aria-current");
  delete s.canvas.dataset.located;
  const target = s.pinned, point = s.coords.get(target);
  if (!point) return;
  s.canvas.dataset.located = "true";
  s.elements.get(target).setAttribute("aria-current", "location");
  for (let node = target; node; node = node.parent) markOverviewNode(s, node, "ov-pinned");
  if (!target.paper) {
    const markDescendants = node => {
      for (const child of node.children) {
        markOverviewNode(s, child, "ov-pinned-child");
        markDescendants(child);
      }
    };
    markDescendants(target);
    s.regions.get(target)?.classList.add("ov-selected-crown");
  }
  const tone = target.color || "#48483b";
  overlay.style.setProperty("--ov-tone", tone);
  const haloSize = target.paper ? 7 : 9;
  overlay.append(svg("circle", { cx: point.x, cy: point.y, r: haloSize + 3, class: "ov-pin-halo" }),
    svg("circle", { cx: point.x, cy: point.y, r: haloSize, class: "ov-pin-ring" }));
  const caption = svg("g", { class: "ov-pin-caption" });
  const text = overviewSvgText(caption, target.name, { y: 3.6, "text-anchor": "middle" });
  overlay.append(caption);
  overviewWrap(text, s.compact ? 91 : 160, 1);
  const width = Math.ceil(text.getBBox().width + 16), height = 21;
  const side = point.x < 0 ? -1 : 1;
  const inverse = s.world.getScreenCTM().inverse();
  const labelBoxes = [];
  for (const label of s.labels.values()) {
    for (const painted of label.querySelectorAll("text")) {
      const r = painted.getBoundingClientRect();
      const top = new DOMPoint(r.left, r.top).matrixTransform(inverse);
      const bottom = new DOMPoint(r.right, r.bottom).matrixTransform(inverse);
      labelBoxes.push({ left: top.x - 3, right: bottom.x + 3, top: top.y - 3, bottom: bottom.y + 3 });
    }
  }
  let best;
  for (const direction of [side, -side]) {
    for (const distance of [13, 28, 48, 72, 98]) {
      for (const shift of [-13, 12, -28, 27, -44, 43, -61, 61, -86, 86, -122, 122]) {
        const x = Math.max(-s.cx + width / 2 + 5, Math.min(s.width - s.cx - width / 2 - 5,
          point.x + direction * (width / 2 + distance)));
        const y = Math.max(-s.cy + 15, Math.min(s.height - s.cy - 45, point.y + shift));
        const nearest = Math.hypot(x - point.x, y - point.y);
        let cost = nearest + (side === direction ? 0 : 6);
        for (const r of labelBoxes) {
          const dw = Math.min(x + width / 2, r.right) - Math.max(x - width / 2, r.left);
          const dh = Math.min(y + height / 2, r.bottom) - Math.max(y - height / 2, r.top);
          if (dw > 0 && dh > 0) cost += 2000 + dw * dh;
        }
        for (const [node, neighbor] of s.coords) {
          const r = node === s.focus ? s.core : node === target ? haloSize + 3 : 3.5;
          if (Math.abs(neighbor.x - x) < width / 2 + r && Math.abs(neighbor.y - y) < height / 2 + r)
            cost += node === s.focus || node === target ? 100000 : 150;
        }
        if (!best || cost < best.cost) best = { x, y, cost };
      }
    }
  }
  const atX = best.x < point.x ? best.x + width / 2 : best.x - width / 2;
  overlay.insertBefore(svg("path", { d: `M${point.x} ${point.y} L${atX} ${best.y}`, class: "ov-pin-leader" }), caption);
  caption.setAttribute("transform", `translate(${best.x} ${best.y})`);
  caption.insertBefore(svg("rect", { x: -width / 2, y: -height / 2, width, height }), text);
}

// Miniatures use the same branch positions and forks as the full map. Cache their
// compact path data so several location buttons can share a single tree layout.
let overviewMiniature;
function drawOverviewLocator(element, papers, target) {
  if (!element) return;
  const pinKey = JSON.stringify(target);
  if (overviewMiniature?.source !== state.papers || overviewMiniature.pinKey !== pinKey) {
    const { root, byId } = canopyHierarchy(papers, overviewWords[messages.edition] || overviewWords.en, target);
    const sectors = overviewSectorLayout(root), core = 29, radius = 218;
    const coords = overviewCoordinates(root, sectors, radius, core);
    const vessels = svg("g");
    const routes = overviewVessels(root, sectors, coords, core, vessels);
    const paths = new Map();
    for (const segment of vessels.children) {
      paths.set(segment, "M" + segment.ink.map(p => Math.round(p.x) + "," + Math.round(p.y)).join("L"));
    }
    overviewMiniature = { source:state.papers, pinKey, byId, coords, routes, paths, base: [...paths.values()].join("") };
  }
  const mini = overviewMiniature;
  const id = typeof target === "string" ? target : target?.paper || target?.paperId ||
    JSON.stringify([target?.branch, ...(target?.path || [])]);
  const selected = mini.byId.get(id);
  const chart = svg("svg", { viewBox: "-244 -244 488 488", class: "ov-miniature", "aria-hidden": "true" });
  chart.append(svg("circle", { r: 225, class: "ov-miniature-rim" }), svg("path", { d: mini.base, class: "ov-miniature-tree" }));
  if (selected) {
    chart.dataset.located = id;
    chart.style.setProperty("--ov-tone", selected.color);
    const trace = [];
    for (let node = selected; node; node = node.parent)
      for (const segment of mini.routes.get(node) || []) trace.push(mini.paths.get(segment));
    if (!selected.paper) {
      const members = new Set();
      function collect(node) {
        for (const child of node.children) {
          for (const segment of mini.routes.get(child) || []) members.add(mini.paths.get(segment));
          collect(child);
        }
      }
      collect(selected);
      chart.append(svg("path", {d:[...members].join(""),class:"ov-miniature-members"}));
    }
    const end = mini.coords.get(selected);
    chart.append(svg("path", { d: trace.join(""), class: "ov-miniature-path" }),
      svg("circle", { cx: end.x, cy: end.y, r: 19, class: "ov-miniature-pin" }));
  }
  chart.append(svg("circle", { r: 17, class: "ov-miniature-core" }));
  element.replaceChildren(chart);
}

function overviewJoint(shape, size) {
  const r = size;
  if (shape === "circle") return svg("circle", {r, class:"ov-joint"});
  const paths = {
    diamond: `M0 ${-r} ${r} 0 0 ${r} ${-r} 0Z`,
    square: `M${-r * .82} ${-r * .82} h${r * 1.64} v${r * 1.64} h${-r * 1.64}Z`,
    triangle: `M0 ${-r} ${r} ${r * .78} ${-r} ${r * .78}Z`,
    hexagon: `M${-r} 0 ${-r * .5} ${-r * .88} ${r * .5} ${-r * .88} ${r} 0 ${r * .5} ${r * .88} ${-r * .5} ${r * .88}Z`,
    petal: `M${-r} ${r * .72} Q${-r * .82} ${-r} ${r} ${-r * .72} Q${r * .80} ${r} ${-r} ${r * .72}Z`,
  };
  return svg("path", { d: paths[shape] || paths.diamond, class: "ov-joint" });
}

// Each contour starts at its real fork, encloses its own tip sequence, and
// tapers back to that fork. Nested groups keep their own shapes and colors.
function drawOverviewCrowns(s, layer) {
  const regions = new Map(), byNode = new Map();
  function tips(node) {
    const leaves = !node.children.length ? [s.coords.get(node)] : node.children.flatMap(tips);
    byNode.set(node, leaves);
    return leaves;
  }
  tips(s.focus);

  for (const [node, sec] of s.sectors) {
    if (node.paper) continue;
    const p = s.coords.get(node), leaves = byNode.get(node);
    if (!leaves.length) continue;
    const margin = sec.depth === 1 ? 10 : 5;
    const first = leaves[0], last = leaves[leaves.length - 1];
    const base = overviewPoint(p.radius - (sec.depth === 1 ? 9 : 5), p.angle, s.aspect);
    const span = sec.max - sec.min;
    const edgeMargin = Math.min(span * .15, .028);
    const left = overviewPoint(first.radius + margin, first.angle - edgeMargin, s.aspect);
    const right = overviewPoint(last.radius + margin, last.angle + edgeMargin, s.aspect);
    const shoulder = (side, tip) => overviewPoint(p.radius + (tip.radius - p.radius) * .56,
      side === -1 ? Math.max(sec.min, tip.angle - .012) : Math.min(sec.max, tip.angle + .012), s.aspect);
    const p1 = shoulder(-1, left), p2 = shoulder(1, right);
    const control = overviewPoint(p.radius + (first.radius - p.radius) * .20, p.angle, s.aspect);
    const outer = [left, ...leaves.map(q => overviewPoint(q.radius + margin, q.angle, s.aspect)), right];
    let rim = `M${left.x} ${left.y}`;
    let d = `M${base.x} ${base.y} Q${control.x} ${control.y} ${p1.x} ${p1.y} T${left.x} ${left.y}`;
    for (let i = 1; i < outer.length - 1; i++) {
      const a = outer[i], b = outer[i + 1];
      const arc = ` Q${a.x} ${a.y} ${(a.x + b.x) / 2} ${(a.y + b.y) / 2}`;
      d += arc; rim += arc;
    }
    if (sec.depth === 1) {
      const contour = svg("path", { d:rim + ` L${right.x} ${right.y}`, class:"ov-crown-rim", stroke:node.color });
      layer.append(contour);
    }
    d += ` L${right.x} ${right.y} Q${p2.x} ${p2.y} ${control.x} ${control.y} L${base.x} ${base.y}Z`;
    const region = svg("path", {d, class:"ov-crown", "data-depth":sec.depth, "data-owner":node.id, "data-ov-id":node.id});
    region.style.setProperty("--ov-tone", node.color);
    layer.append(region); regions.set(node, region);
  }
  return regions;
}

// The atlas, a front-facing tree and the docked paper share one camera and viewport.
const forest = {points:new Map(), zoom:1, panX:0, panY:0};
const forestMotion = matchMedia("(prefers-reduced-motion: reduce)");
const forestEase = "cubic-bezier(.22,.72,.18,1)";
const blenderPreview = {
  enabled: new URLSearchParams(location.search).get("renderer") === "blender",
  total: null,
  revision: null,
  loading: false,
};

const treeRenderer = {
  mode: new URLSearchParams(location.search).get("renderer") || "svg",
  view: null, pending: false, generation: 0, catalog: null, poses: new Map(),
};
function useTrees() {return treeRenderer.mode === "worldtree";}
function supportsWorldTrees() {
  const papers = [...state.papers.values()];
  return papers.length > 0 && papers.every(paper => Object.hasOwn(overviewPalette, paper.branchKey));
}
function changeTreeRenderer(mode) {
  const saved=forest.layer?.dock;
  if(forest.model?.paper && saved)forest.model.saved={origin:saved.base.origin,visits:saved.visits};
  treeRenderer.generation++;
  treeRenderer.pending=false;
  cancelAnimationFrame(forest.flight);
  forest.stopRelation?.();
  treeRenderer.view?.dispose();
  treeRenderer.view=null;
  treeRenderer.mode=mode;
  blenderPreview.enabled=mode==="blender";
  forest.host?.classList.remove("worldtree-ready");
  if(forest.model && forest.host) {
    forest.layer?.remove();forest.layer=null;forest.points=new Map();forest.rendered=null;
    renderForest();
  }
  if (typeof syncEditionLink==="function"){syncRendererControl();syncEditionLink();}
}
function loadTreeRenderer() {
  if(!useTrees() || !treeRenderer.catalog || treeRenderer.pending || treeRenderer.view)return;
  if(!supportsWorldTrees()){changeTreeRenderer("svg");return;}
  const generation=treeRenderer.generation;
  treeRenderer.pending=true;
  import("/worldtree-view.js").then(async mod=>{
    const view=await mod.createWorldTree(forest.host,()=>changeTreeRenderer("svg"));
    if(generation!==treeRenderer.generation){view.dispose();return;}
    treeRenderer.view=view;
    treeRenderer.pending=false;
    if(forest.host && forest.model)renderForest();
  }).catch(error=>{
    if(generation!==treeRenderer.generation)return;
    console.warn("World tree renderer unavailable",error);
    changeTreeRenderer("svg");
  });
}
function worldTreeInputs() {
  return {papers:state.papers,catalog:treeRenderer.catalog,orbit:()=>forest.orbitAngle||0,
    totalLabel:formatBlenderCatalogTotal(),catalogCaption:messages.paperCount,preview:entry=>highlightGuide(entry && {
      branch:entry.branch||state.area,path:entry.path||state.path,paper:entry.paper?.id}),
    catalogOpen:id=>{
      const params=new URLSearchParams({paper:id,from:location.pathname+location.search});
      location.assign("/"+messages.edition+"/library/?"+params);
    }};
}
function formatBlenderCatalogTotal() {
  return blenderPreview.total === null ? "—" : new Intl.NumberFormat(messages.lang).format(blenderPreview.total);
}

async function updateBlenderCatalogTotal(revision) {
  if ((!blenderPreview.enabled && !useTrees()) || blenderPreview.loading ||
      (revision && revision === blenderPreview.revision)) return;
  blenderPreview.loading = true;
  try {
    const response = await fetch("/api/library?lang=" + messages.edition);
    if (!response.ok) return;
    const library = await response.json();
    const total = library.coverage?.total;
    if (!Number.isSafeInteger(total) || total < 0) return;
    blenderPreview.total = total;
    treeRenderer.catalog=library.papers;
    if(treeRenderer.view && forest.model)renderForest();
    else if(forest.host)loadTreeRenderer();
    blenderPreview.revision = library.revision || revision;
    const count = forest.layer?.querySelector("[data-library-total] .forest-total");
    if (count) count.textContent = formatBlenderCatalogTotal();
  } catch {
    // Keep the most recent successful catalog count if the local server is restarting.
  } finally {
    blenderPreview.loading = false;
  }
}

function mountBlenderTree(layer, core, radius) {
  const size = Math.round(radius * 4.2);
  const slot = svg("foreignObject", {
    x: -size / 2, y: -size - radius * .50, width: size, height: size,
    class: "blender-tree-slot", "aria-hidden": "true",
  });
  core.prepend(slot);
  import("/blender-preview.js").then(async ({loadBlenderTree}) => {
    const tree = await loadBlenderTree();
    if (forest.layer !== layer) return;
    slot.append(tree.canvas);
    layer.drawBlenderTree = tree.draw;
    tree.draw(forest.orbitAngle || 0);
  }).catch(() => slot.remove());
}

function forestTitle(group, value) {
  const title = svg("title");
  title.textContent = value;
  group.append(title);
}
function forestText(group, value, x, y, cls, anchor = "middle") {
  const node = svg("text",{x,y,class:cls,"text-anchor":anchor});
  node.textContent = value;
  group.append(node);
  return node;
}
function forestCaption(group, value, x, y, maxWidth, cls, anchor = "middle") {
  const text = forestText(group,value,x,y,cls,anchor);
  overviewWrap(text,Math.max(25,maxWidth),2);
  const lines = text.querySelectorAll("tspan");
  lines.forEach(line => line.setAttribute("x",x));
  return lines.length || 1;
}
function forestControl(label, action) {
  const node = svg("g",{role:"button",tabindex:0,"aria-label":label,class:"forest-control"});
  forestTitle(node,label);
  // Keep the same target through pointerup while its branch moves under the camera.
  node.addEventListener("pointerdown",event=>{
    if (event.button===0) node.setPointerCapture(event.pointerId);
  });
  node.addEventListener("click",action);
  node.addEventListener("keydown",e=>{
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); action(); }
  });
  return node;
}
function forestTrace(key) {
  if(forest.layer?.worldTree){treeRenderer.view?.trace(key || "");return;}
  const chart = forest.layer;
  if (!chart) return;
  let matched=false;
  for (const part of chart.querySelectorAll("[data-limb]")) {
    const hit=key===part.dataset.limb;
    part.classList.toggle("lit",hit);
    matched ||= hit;
  }
  chart.classList.toggle("tracing",matched);
}
function forestZoom(next, reset = false) {
  forest.zoom = Math.max(1,Math.min(2.5,next));
  if (reset || forest.zoom === 1) forest.panX = forest.panY = 0;
  if(reset && forest.layer?.layoutOrbit){forest.orbitAngle=0;forest.layer.layoutOrbit();}
  const {zoom, width, height} = forest;
  const clamp = (v,n) => Math.max(-n,Math.min(n,v));
  forest.panX = clamp(forest.panX,width*(zoom-1)/2);
  forest.panY = clamp(forest.panY,height*(zoom-1)/2);
  if(forest.layer?.worldTree){
    treeRenderer.view?.zoomTo(zoom,forest.panX,forest.panY);
    forest.camera.removeAttribute("transform");
  } else forest.camera.setAttribute("transform",`translate(${width/2+forest.panX} ${height/2+forest.panY}) scale(${zoom}) translate(${-width/2} ${-height/2})`);
  forest.reset.textContent = Math.round(zoom*100) + "%";
  forest.minus.disabled = zoom === 1;
  forest.plus.disabled = zoom === 2.5;
  forest.canvas.classList.toggle("magnified",zoom>1);
}
function initForest() {
  const host = $("forest-scene");
  const canvas = svg("svg",{class:"forest-map",role:"group","aria-label":messages.atlasHome});
  const defs = svg("defs");
  groveFoliage(defs);
  const camera = svg("g");
  canvas.append(defs,camera);
  const mode = el("div","forest-mode");
  mode.append(icon("network"),el("span"));
  const help = el("span","forest-hint");
  const controls = el("div","forest-tools");
  const words = overviewWords[messages.edition];
  const minus = button("−","",()=>forestZoom(forest.zoom-.25));
  const reset = button("100%","",()=>forestZoom(1,true));
  const plus = button("+","",()=>forestZoom(forest.zoom+.25));
  for (const [b,title] of [[minus,words.zoomOut],[reset,words.fit],[plus,words.zoomIn]]) {
    b.setAttribute("aria-label",title); b.title = title;
  }
  controls.append(minus,reset,plus);
  host.append(canvas,mode,help,controls);
  Object.assign(forest,{host,canvas,camera,mode,help,controls,minus,reset,plus});
  let orbitDrag,suppressClick=false;
  const polar=(e,box)=>Math.atan2((e.clientY-box.top-box.height/2)/box.height,
    (e.clientX-box.left-box.width/2)/box.width);
  canvas.addEventListener("pointerdown",e=>{
    suppressClick=false;
    if(e.button!==0 || forest.zoom!==1 || !forest.layer?.layoutOrbit ||
      forest.layer.classList.contains("grove-in-flight") || e.target.closest(".forest-core"))return;
    const box=canvas.getBoundingClientRect();
    orbitDrag={id:e.pointerId,box,last:polar(e,box),x:e.clientX,y:e.clientY,moved:false};
  },true);
  canvas.addEventListener("pointermove",e=>{
    if(orbitDrag?.id!==e.pointerId)return;
    const d=orbitDrag;
    if(!d.moved && Math.hypot(e.clientX-d.x,e.clientY-d.y)<7)return;
    if(!d.moved){d.moved=true;canvas.setPointerCapture(e.pointerId);canvas.classList.add("turning");}
    const a=polar(e,d.box);
    forest.orbitAngle=(forest.orbitAngle||0)+orbitDelta(d.last,a);
    d.last=a;forest.layer?.layoutOrbit?.();
  });
  const endTurn=e=>{
    if(orbitDrag?.id!==e.pointerId)return;
    suppressClick=orbitDrag.moved;orbitDrag=null;canvas.classList.remove("turning");
  };
  canvas.addEventListener("pointerup",endTurn);
  canvas.addEventListener("pointercancel",endTurn);
  canvas.addEventListener("pointerleave",e=>{if(!orbitDrag?.moved)endTurn(e);});
  canvas.addEventListener("click",e=>{
    if(suppressClick && e.detail){e.stopImmediatePropagation();suppressClick=false;}
  },true);
  let drag;
  canvas.addEventListener("pointerdown",e=>{
    if (forest.zoom<=1 || e.target.closest('[role="button"]')) return;
    drag = {id:e.pointerId,x:e.clientX,y:e.clientY,px:forest.panX,py:forest.panY};
  });
  canvas.addEventListener("pointermove",e=>{
    if (drag?.id!==e.pointerId) return;
    if(!drag.moving){
      if(Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<7)return;
      drag.moving=true;canvas.setPointerCapture(e.pointerId);suppressClick=true;
    }
    forest.panX = drag.px+e.clientX-drag.x; forest.panY = drag.py+e.clientY-drag.y;
    forestZoom(forest.zoom);
  });
  for(const event of ["pointerup","pointercancel","lostpointercapture"])canvas.addEventListener(event,()=>{drag=null;});
  canvas.addEventListener("keydown",e=>{
    const nodes = [...forest.layer.querySelectorAll('[role="button"]')];
    const index = nodes.indexOf(e.target.closest('[role="button"]'));
    if (index<0) return;
    let next;
    if (e.key==="Home" || e.key==="ArrowUp") next=forest.layer.querySelector(".grove-back") || forest.layer.querySelector(".forest-core");
    if (e.key==="ArrowRight" || e.key==="ArrowDown") next=nodes[(index+1)%nodes.length];
    if (e.key==="ArrowLeft") next=nodes[(index+nodes.length-1)%nodes.length];
    if (next) {e.preventDefault();next.focus({preventScroll:true});}
  });
  new ResizeObserver(()=>{
    if (host.clientWidth && host.clientHeight && forest.model &&
      (forest.rendered!==forest.model || host.clientWidth!==forest.width || host.clientHeight!==forest.height)) renderForest();
  }).observe(host);
}
function rememberForestPosition() {
  const rect = forest.host?.getBoundingClientRect();
  forest.previousBox = rect?.width && rect.height ? rect : null;
  // Capture the camera before the old parent is hidden, including any unfinished pan.
  forest.previousPose = forest.previousBox && forest.layer?.getScreenCTM();
}
function placeForest(detail) {
  const target = !detail ? $("forest-home") :
    narrowScreen.matches || state.presenting ? $("forest-inline") : $("forest-dock");
  const host = $("forest-scene");
  if (host.parentElement !== target) target.append(host);
}
function showForest(model) {
  if (!forest.host) initForest();
  const previous = forest.rendered;
  const box = forest.previousBox;
  const pose = forest.previousPose;
  forest.previousBox = forest.previousPose = null;
  forest.travel?.cancel();
  forest.host.classList.remove("travelling");
  placeForest(!!model.paper);
  if(useTrees() && previous?.poseKey && !previous.paper){
    treeRenderer.poses.set(previous.poseKey,{zoom:forest.zoom,panX:forest.panX,panY:forest.panY});
  }
  model.shelf = state.shelf || "";
  model.poseKey=JSON.stringify([model.key,state.sheet]);
  forest.model = model;
  forest.host.classList.toggle("docked",!!model.paper);
  forest.host.classList.toggle("focused-tree",!!model.branch && !model.paper);
  const en = messages.edition === "en";
  forest.mode.lastChild.textContent = model.paper ? (state.adj.get(model.key)?.length ? (en?"Select a paper to follow its branch":"点选论文卡片，沿枝阅读") : (en?"Paper lineage":"论文脉络")) :
    model.branch ? (en?"Branch view":"枝干视图") : (en?"Research forest":"研究方向树");
  forest.help.textContent = model.branch ? (en?"Select a branch or its label":"点选枝脉或名称，继续深入") :
    (en?"Drag to rotate · Select a direction":"拖动旋转 · 点选方向深入");
  forest.canvas.setAttribute("aria-label",forest.mode.textContent);
  const remembered=useTrees() && !model.paper && treeRenderer.poses.get(model.poseKey);
  Object.assign(forest,remembered || {zoom:1,panX:0,panY:0});
  const next = forest.host.getBoundingClientRect();
  const moving = previous && previous.key !== model.key && box && pose && next.width && next.height && !forestMotion.matches;
  if (!moving) { renderForest(); return; }
  // Both drawings initially live inside the old viewport. Convert the captured
  // screen pose into the new SVG units before moving its enclosing viewport.
  const local = new DOMMatrix().scale(next.width/box.width,next.height/box.height)
    .translate(-box.left,-box.top).multiply(pose);
  const crossing = !!previous.paper !== !!model.paper;
  const timing = {duration:crossing ? 690 : 420, easing:forestEase};
  renderForest({model:previous,local,timing});
  const dx=box.left-next.left, dy=box.top-next.top;
  if (Math.abs(dx)+Math.abs(dy)+Math.abs(box.width-next.width)+Math.abs(box.height-next.height)<1) return;
  forest.host.classList.add("travelling");
  forest.travel = forest.host.animate([
    {transformOrigin:"0 0",transform:`translate(${dx}px,${dy}px) scale(${box.width/next.width},${box.height/next.height})`},
    {transformOrigin:"0 0",transform:"none"}
  ],timing);
  forest.travel.onfinish = () => forest.host.classList.remove("travelling");
}

const orbitLeaves = [
  {ink:"#d79b82"}, {ink:"#98c5a8"},
  {ink:"#c3c78a"}, {ink:"#96bacd"},
  {ink:"#c0a8c6"}, {ink:"#d6bc83"}
];
const orbitEmblems=[
  "M-3.8 2.7 L-1 -1.7 1.1 .7 3.8 -3 M1.6 -3 H3.8 V-.8",
  "M-4 -1.5 L0 -4 4 -1.5 0 .9Z M-4 .8 L0 3.2 4 .8 M-4 2.8 L0 5 4 2.8",
  "M-4 -2 H1 M-4 0 H3 M-4 2 H1 M1.5 -3.5 L4 0 1.5 3.5",
  "M-3.8 -3.8 H-.6 V-.6 H-3.8Z M.8 -3.8 H4 V-.6 H.8Z M-3.8 .8 H-.6 V4 H-3.8Z M.8 .8 H4 V4 H.8Z",
  "M0 -4 L3.8 -2 3.8 2 0 4 -3.8 2 -3.8 -2Z M-3.8 -2 L0 .3 3.8 -2 M0 .3 V4",
  "M-4 3.8 H4 M-2.8 2 V-1 M0 2 V-3.8 M2.8 2 V-2"
];
const orbitTurn=Math.PI*2;
const orbitFront=Math.PI*.94;
function orbitBearing(i,n){return Math.PI/6+i*orbitTurn/n;}
function orbitDelta(a,b){return Math.atan2(Math.sin(b-a),Math.cos(b-a));}
function groveRandom(seed) {
  let value=seed>>>0;
  return () => ((value=(Math.imul(value,1664525)+1013904223)>>>0)/4294967296);
}
// Each leaf keeps the engraved contour and central vein of its family.
function groveFoliage(defs) {
  orbitLeaves.forEach((species,family)=>{
    for(let variant=0;variant<3;variant++){
      const leaf=svg("g",{id:`grove-foliage-${family}-${variant}`});
      const w=[2.0,2.4,4.1,1.15,2.9,1.78][family]*(.93+variant*.08);
      const d=family===2
        ? `M0 0 Q-1 -2 ${-w} -6 Q${-w*.82} -8 -.2 -7 Q${w*.68} -8.5 ${w} -6.7 Q1 -2 0 0Z`
        : `M0 0 Q${-w*1.7} -3.4 ${variant*.55} -9 Q${w*1.55} -5.3 0 0Z`;
      leaf.append(svg("path",{d,class:"grove-blades"}),svg("path",{d:`M0 -.3 Q.3 -4 ${variant*.33} -7 M0 -3 L${-w*.63} -4.7 M.15 -4 L${w*.58} -5.8`,class:"grove-veins"}));
      defs.append(leaf);
    }
  });
}
function groveLerp(a,b,t){return a+(b-a)*t;}
function grovePoint(a,b,t) {
  return {x:groveLerp(a.x,b.x,t),y:groveLerp(a.y,b.y,t),z:groveLerp(a.z,b.z,t)};
}
function groveOnLimb(limb,t) {
  const a=grovePoint(limb.a,limb.b,t),b=grovePoint(limb.b,limb.c,t),c=grovePoint(limb.c,limb.d,t);
  return grovePoint(grovePoint(a,b,t),grovePoint(b,c,t),t);
}
function groveProject(p,yaw) {
  return {x:p.x*Math.cos(yaw)+p.z*Math.sin(yaw),y:p.y+.07*(p.z*Math.cos(yaw)-p.x*Math.sin(yaw))};
}
// All six collars end outside the central knot. Each direction has its own
// spine and branch hierarchy in plate coordinates, before the group rotates.
// Arms specify attachment, shoulder, tip, leaf stations, and signed spread.
// A final index forks from an earlier arm instead of the spine.
const orbitForms=[
  { // Two long diverging sweeps, with open space between the tips.
    spine:[-5,-40,-34,-55,-26,-93,22,-117],
    arms:[[.23,-36,-67,-44,-91,2,-6],[.30,6,-63,36,-96,4,7],
      [.47,-38,-83,-31,-108,2,-7],[.62,1,-91,24,-107,2,5],
      [.48,23,-88,24,-106,3,-5,1],[.79,0,-109,3,-117,2,-4]]
  },
  { // A dense recurved hook with foliage gathered into two banks.
    spine:[7,-43,49,-61,36,-123,-15,-111],
    arms:[[.18,27,-49,39,-69,4,6],[.32,8,-69,-11,-79,5,-7],
      [.54,40,-92,37,-108,5,6],[.58,4,-87,-14,-100,5,-6],
      [.76,15,-111,4,-119,4,5],[.90,-8,-102,-20,-99,3,-5]]
  },
  { // A broad fan opening at a short neck.
    spine:[-2,-46,-3,-61,-8,-77,4,-107],
    arms:[[.21,-22,-60,-44,-84,2,-6],[.22,-26,-70,-34,-98,3,-6],
      [.24,-11,-76,-17,-108,3,-4],[.25,8,-75,16,-111,3,4],
      [.29,24,-72,38,-97,3,6],[.34,32,-68,46,-83,2,7]]
  },
  { // A narrow, nearly bare shaft and two separated sprays of needles.
    spine:[-8,-37,23,-55,-23,-83,-7,-127],
    arms:[[.14,9,-51,24,-72,2,3],[.18,6,-58,12,-80,2,3],
      [.20,-6,-59,-17,-70,1,-3],[.69,-21,-96,-29,-112,2,-3],
      [.72,0,-99,11,-120,2,4],[.84,-3,-111,-2,-124,1,2]]
  },
  { // An S with staggered, nearly horizontal shelves.
    spine:[9,-39,-35,-57,33,-89,-16,-113],
    arms:[[.17,-13,-55,-33,-52,3,-7],[.35,21,-61,34,-71,4,6],
      [.50,-9,-70,-37,-79,3,-8],[.66,27,-86,39,-89,4,6],
      [.80,-15,-99,-33,-99,3,-7],[.68,28,-93,33,-102,2,5,3]]
  },
  { // A long quiet bend leading to a compact, many-tipped crown.
    spine:[4,-47,-42,-61,-27,-112,6,-115],
    arms:[[.42,-38,-84,-38,-95,2,-5],[.60,-27,-96,-18,-111,3,-5],
      [.68,-5,-97,16,-100,4,6],[.74,-25,-113,-14,-121,3,-4],
      [.82,0,-111,15,-115,4,5],[.53,11,-103,20,-110,3,4,2],
      [.93,5,-118,12,-121,2,4]]
  }
];
function growGroveTree(area,family,count) {
  const form=orbitForms[family],random=groveRandom(1431+107*family+count);
  const limbs=[],tufts=[],boughs=[];
  const pt=(x,y,z=0)=>({x,y,z});
  function limb(a,b,c,d,width,parent,at=0){
    const segment={a,b,c,d,width,parent,at,children:[],index:limbs.length};
    if(parent) parent.children.push(segment);
    limbs.push(segment);return segment;
  }
  const [ax,ay,bx,by,cx,cy,dx,dy]=form.spine;
  const trunk=limb(pt(ax,ay),pt(bx,by,-4),pt(cx,cy,5),pt(dx,dy,1),1.12,null);
  for(const [at,sx,sy,x,y,stations,spread,parentIndex] of form.arms){
    const parent=boughs[parentIndex] || trunk,base=groveOnLimb(parent,at);
    const shoulder=pt(sx,sy,(random()-.5)*7),tip=pt(x,y,(random()-.5)*6);
    const arm=limb(base,grovePoint(base,shoulder,.82),grovePoint(shoulder,tip,.35),tip,parent===trunk ? .78 : .55,parent,at);
    boughs.push(arm);
    for(let j=0;j<stations;j++){
      const u=.25+.64*(j+.3)/stations, p=groveOnLimb(arm,u), q=groveOnLimb(arm,u+.01);
      const length=Math.hypot(q.x-p.x,q.y-p.y)||1;
      const vx=(q.x-p.x)/length,vy=(q.y-p.y)/length;
      const reach=spread*(j%2===0?1:-.74),run=3.5+random()*4;
      const end=pt(p.x+vx*run-vy*reach,p.y+vy*run+vx*reach,p.z+random()*2);
      const twig=limb(p,pt(p.x+vx*3,p.y+vy*3,p.z),grovePoint(p,end,.7),end,.34,arm,u);
      const angle=Math.atan2(end.x-p.x,p.y-end.y)*180/Math.PI;
      if(stations>=3)tufts.push({point:groveOnLimb(twig,.59),twig,size:.56,angle:angle-38,variant:1,at:.59});
      tufts.push({point:end,twig,size:.86+random()*.38,angle,variant:j%3,at:1});
    }
  }
  return {area,family,trunk,limbs,tufts,boughs};
}
function groveModels() {
  if(forest.groveSource!==state.papers) {
    const areas=forest.preview.get("all").children;
    forest.stands=new Map(areas.map((entry,i)=>{
      const known=Object.keys(overviewPalette).indexOf(entry.area);
      return [entry.area,growGroveTree(entry.area,known<0?i%6:known,entry.count)];
    }));
    forest.groveSource=state.papers;
    forest.forkByScope=new Map();forest.paperLeaves=new Map();
  }
  return forest.stands;
}
function groveArt(tree) {
  const group=svg("g",{class:"grove-art"});
  group.style.setProperty("--sap",orbitLeaves[tree.family].ink);
  const hit=svg("path",{d:"M-11 -19 L-77 -133 A154 154 0 0 1 77 -133 L11 -19 A22 22 0 0 0 -11 -19Z",class:"orbit-hit"});
  const silk=svg("g",{class:"orbit-silk","aria-hidden":"true"});
  // Roots converge at the seal. Every above-root contour belongs to one spine.
  const root=tree.trunk.a;
  for(let i=0;i<4;i++){
    silk.append(svg("path",{d:`M${12+i} ${9+i} C${-17-i*2} 24 ${-30+i*2} -17 -11 -22 Q${root.x+i*2-6} -30 ${root.x} ${root.y}`,
      opacity:.43+i*.09,"stroke-width":i===2 ? .8 : .4}));
  }
  const grain=Array.from({length:3},(_,i)=>svg("path",{class:"orbit-grain",opacity:.54-i*.09,"stroke-width":.36}));
  silk.append(...grain);
  for(let i=0;i<3;i++){
    silk.append(svg("path",{d:`M0 0 Q${10+i*2} ${8+i*2} ${19+i*1.3} 2 C${25+i} -15 ${8-i*2} -31 -10 -25 S-30 -6 -18 5 Q-10 15 2 16`,"stroke-width":i===1 ? .55 : .3,opacity:.75}));
  }
  const rear=svg("g",{class:"grove-rear"}),wood=svg("g"),front=svg("g");
  group.append(hit,silk,rear,wood,front);
  const strokes=tree.limbs.map(l=>{
    const stroke=svg("path",{class:l.parent?"grove-limb":"grove-bole","stroke-width":l.width,pathLength:1});
    wood.append(stroke);return stroke;
  });
  const foliage=tree.tufts.map(t=>svg("use",{href:`#grove-foliage-${tree.family}-${t.variant}`}));
  const pins=tree.boughs.filter((_,i)=>i%2===0).map(l=>{
    const ring=svg("circle",{r:1.25,class:"orbit-pin"});wood.append(ring);return {l,ring};
  });
  const emblem=svg("g",{class:"orbit-emblem"});
  emblem.append(svg("circle",{r:7.3}),svg("circle",{r:6.05}),svg("path",{d:orbitEmblems[tree.family]}));
  group.append(emblem);
  return {group,tree,rear,front,strokes,pins,foliage,grain,emblem,yaw:NaN};
}
function turnGroveArt(art,yaw) {
  if(art.yaw===yaw)return;
  art.yaw=yaw;
  const {tree,rear,front,strokes,foliage}=art;
  const xy=p=>{const q=groveProject(p,yaw);return q.x.toFixed(2)+" "+q.y.toFixed(2);};
  tree.limbs.forEach((l,i)=>strokes[i].setAttribute("d",`M${xy(l.a)} C${xy(l.b)} ${xy(l.c)} ${xy(l.d)}`));
  if(art.terminal){
    for(const [limb,path] of art.terminal.strokes){
      path.setAttribute("d",`M${xy(limb.a)} C${xy(limb.b)} ${xy(limb.c)} ${xy(limb.d)}`);
      const leaf=art.terminal.leaves.get(limb);
      if(leaf){
        const p=groveProject(limb.c,yaw),q=groveProject(limb.d,yaw);
        leaf.setAttribute("transform",`translate(${q.x} ${q.y}) rotate(${Math.atan2(q.x-p.x,p.y-q.y)*180/Math.PI}) scale(.76)`);
      }
    }
  }
  art.grain.forEach((path,i)=>{
    const points=[];
    for(let j=0;j<=22;j++){
      const t=j/22*(.92-i*.11),p=groveProject(groveOnLimb(tree.trunk,t),yaw);
      const q=groveProject(groveOnLimb(tree.trunk,t+.001),yaw);
      const len=Math.hypot(q.x-p.x,q.y-p.y)||1;
      const offset=(i%2===0?1:-1)*(2+i)*Math.sin(Math.PI*j/22);
      points.push([p.x-(q.y-p.y)*offset/len,p.y+(q.x-p.x)*offset/len].join(" "));
    }
    path.setAttribute("d","M"+points.join("L"));
  });
  art.emblem.setAttribute("transform",`translate(${xy(tree.trunk.a)})`);
  for(const {l,ring} of art.pins) ring.setAttribute("transform",`translate(${xy(l.d)})`);
  tree.tufts.forEach((t,i)=>{
    const layer=t.point.z*Math.cos(yaw)-t.point.x*Math.sin(yaw)<0?rear:front;
    const use=foliage[i];
    if(use.parentNode!==layer)layer.append(use);
    use.setAttribute("transform",`translate(${xy(t.point)}) rotate(${t.angle}) scale(${t.size})`);
  });
}
function placeGroveArt(stand,pose) {
  turnGroveArt(stand.art,pose.yaw);
  stand.art.group.setAttribute("transform",`translate(${pose.x} ${pose.y}) scale(${pose.sx} ${pose.sy}) rotate(${pose.angle*180/Math.PI})`);
  stand.art.emblem.lastChild.setAttribute("transform",`rotate(${-pose.angle*180/Math.PI})`);
  stand.art.group.style.opacity=pose.alpha;
  stand.current=pose;
}
function groveScreen(point,pose) {
  const p=groveProject(point,pose.yaw),c=Math.cos(pose.angle),s=Math.sin(pose.angle);
  return {x:pose.x+(c*p.x-s*p.y)*pose.sx,y:pose.y+(s*p.x+c*p.y)*pose.sy};
}
function orbitBackdrop(layer,w,h) {
  const g=svg("g",{class:"orbit-terrain","aria-hidden":"true"});layer.append(g);
  const unit=Math.min(w,h);
  for(let i=0;i<18;i++){
    const pts=[];
    for(let j=0;j<=120;j++){
      const a=j*orbitTurn/120;
      const r=unit*(.16+.043*i+.022*Math.sin(3*a+.32*i)+.027*Math.cos(2*a-.16*i)+.008*Math.sin(7*a+.11*i));
      pts.push([(w*.5+Math.cos(a)*r*1.16).toFixed(1),(h*.50+Math.sin(a)*r*.95).toFixed(1)].join(" "));
    }
    g.append(svg("path",{d:"M"+pts.join("L")+"Z"}));
  }
}
function orbitFrame(w,h){
  const compact=w<530;
  const sx=Math.max(.43,(w/2-(compact?46:69))/145),sy=Math.max(.48,(h/2-54)/145);
  return {x:w*.5,y:h*.5,sx:Math.min(sx,sy*1.25),sy:Math.min(sy,sx*1.36)};
}
function orbitPose(frame,angle,alpha=1,yaw=.27){
  return {...frame,angle,yaw,alpha};
}
function orbitCore(layer,frame,model){
  const r=Math.max(23,Math.min(39,Math.min(frame.sx,frame.sy)*18.2));
  const catalogCenter = blenderPreview.enabled && !model.branch;
  const core=forestControl(model.branch?messages.atlasHome+" · "+paperQuantity(state.papers.size):overviewWords[messages.edition].fit,
    model.branch?()=>openOverview():()=>forestZoom(1,true));
  core.classList.add("forest-core","orbit-seal");
  core.setAttribute("transform",`translate(${frame.x} ${frame.y})`);
  core.append(svg("circle",{r:r+4,class:"orbit-bezel"}),svg("circle",{r,class:"orbit-face"}));
  const ticks=svg("g",{class:"orbit-ticks"});
  for(let i=0;i<48;i++)ticks.append(svg("path",{d:`M0 ${-r-5.5} v${i%4===0?-3.2:-1.05}`,transform:`rotate(${i*7.5})`}));
  core.append(ticks);
  if (catalogCenter) {
    core.dataset.libraryTotal = "";
    core.style.setProperty("--seal-radius", `${r}px`);
  }
  forestText(core,catalogCenter ? formatBlenderCatalogTotal() : state.papers.size,0,3,"forest-total");
  const unit = catalogCenter ? messages.libCatalogCenter : overviewWords[messages.edition].count;
  forestText(core,unit,0,Math.min(r-4,18),"forest-unit");
  layer.append(core);layer.seal=core;
  if (catalogCenter) mountBlenderTree(layer, core, r);
}
function groveAttach(layer,stand,interactive,label,action,prior) {
  const holder=interactive?forestControl(label,action):svg("g",{"aria-hidden":"true"});
  holder.setAttribute("class",interactive?"forest-control herb-specimen":"grove-plate-tree");
  holder.dataset.limb=stand.tree.area;
  stand.holder=holder;
  if(!interactive) holder.style.pointerEvents="none";
  layer.append(holder);
  stand.art=prior?.tree===stand.tree ? prior.art : groveArt(stand.tree);
  stand.art.terminal?.group.remove();stand.art.terminal=null;
  holder.append(stand.art.group);
  if(prior) stand.current=prior.current;
  else placeGroveArt(stand,stand.pose);
}
function forestSpecimens(layer,model,w,h) {
  const entries=model.level.entries,compact=w<630;
  const frame=orbitFrame(w,h),hub={x:frame.x,y:frame.y},points=new Map();
  const order=[...forest.stands.keys()];
  const poses=entries.map(entry=>{
    const tree=forest.stands.get(entry.branch),bearing=orbitBearing(order.indexOf(entry.branch),order.length);
    return {tree,bearing,pose:orbitPose(frame,bearing+(forest.orbitAngle||0))};
  });
  orbitBackdrop(layer,w,h);
  const canopy=svg("g"),captions=svg("g",{class:"grove-captions"});
  layer.append(canopy,captions);
  for(const stand of poses) {
    const {tree}=stand, item=entries.find(e=>e.branch===tree.area);
    groveAttach(canopy,stand,true,item.name+" · "+paperQuantity(item.count),item.open,layer.reuse?.get(tree.area));
    const label=svg("g",{class:"herb-caption","aria-hidden":"true","data-limb":item.key});
    label.style.setProperty("--sap",orbitLeaves[tree.family].ink);captions.append(label);
    const labelWidth=compact?Math.min(101,w*.30):Math.min(162,w*.23);
    const lines=forestCaption(label,item.name,0,0,labelWidth,"forest-name");
    forestText(label,paperQuantity(item.count),0,15+(lines-1)*14,"forest-note");
    label.prepend(svg("rect",{x:-labelWidth/2,y:-17,width:labelWidth,height:36+(lines-1)*14,fill:"transparent"}));
    stand.label=label;stand.labelWidth=labelWidth;stand.itemId=forestEntryId(item,model);
    label.addEventListener("click",item.open);
    for(const target of [label,stand.holder]){
      const trace=on=>{
        forestTrace(on?item.key:null);
        for(const row of $("guide-items").children) row.classList.toggle("traced",on && row.dataset.key===item.key);
      };
      target.addEventListener("pointerenter",e=>{if(e.pointerType!=="touch")trace(true);});
      target.addEventListener("pointerleave",()=>trace(false));
      target.addEventListener("focus",()=>trace(true));
      target.addEventListener("blur",()=>trace(false));
    }
  }
  layer.layoutOrbit=()=>{
    layer.drawBlenderTree?.(forest.orbitAngle || 0);
    for(const stand of poses){
      stand.pose.angle=stand.bearing+(forest.orbitAngle||0);
      placeGroveArt(stand,stand.pose);
      const captionOffset=[12,-37,12,-1,12,12][stand.tree.family];
      const p=groveScreen({x:captionOffset,y:-140,z:0},stand.pose);
      const inset=stand.labelWidth/2+9;
      const x=Math.max(inset,Math.min(w-inset,p.x));
      stand.label.setAttribute("transform",`translate(${x} ${p.y})`);
      points.set(stand.itemId,groveScreen(groveOnLimb(stand.tree.trunk,.52),stand.pose));
    }
  };
  layer.layoutOrbit();
  orbitCore(layer,frame,model);
  layer.grove=new Map(poses.map(s=>[s.tree.area,s]));
  return {hub,points};
}
function forestCaptionReflow(text,width) {
  overviewWrap(text,width,2);
  const spans=text.querySelectorAll("tspan");
  for(const span of spans) span.setAttribute("x",text.getAttribute("x"));
  return spans.length||1;
}
function forestEntryId(entry,model) {
  if (entry.paper) return entry.paper.id;
  if (entry.branch) return JSON.stringify([entry.branch,...entry.path,""]);
  return JSON.stringify([model.branch,...model.path,entry.key]);
}
// Terminal wood grows only in the visible scope. A paper or child topic gets
// its own fork even when its parent ended at a single leaf on the outer plate.
function terminalGroveSites(fork,model,entries){
  const key=JSON.stringify([model.key,entries.map(item=>item.key)]);
  fork.buds??=new Map();
  if(fork.buds.has(key))return fork.buds.get(key);
  const sites=entries.map((item,i)=>{
    const s=entries.length===1?0:(i/(entries.length-1))*2-1;
    const at=.30+.42*(1-Math.abs(s))+.08*(i%2);
    const a=groveOnLimb(fork,at),next=groveOnLimb(fork,at+.01);
    const len=Math.hypot(next.x-a.x,next.y-a.y)||1,tx=(next.x-a.x)/len,ty=(next.y-a.y)/len;
    const bend=(along,across)=>({x:a.x+tx*along-ty*across,y:a.y+ty*along+tx*across,z:a.z});
    const span=9+5*(1-Math.abs(s));
    return {a,b:bend(4,s*1.8),c:bend(span*.77,s*10),d:bend(span,s*16),
      parent:fork,at,children:[],local:true,width:.42};
  });
  fork.buds.set(key,sites);return sites;
}
function drawTerminalGrove(art,fork,sites){
  const parentage=[];
  for(let l=fork;l?.local;l=l.parent)parentage.unshift(l);
  const twigs=[...parentage,...sites.filter(l=>l.local)];
  if(!twigs.length)return;
  const group=svg("g",{class:"grove-terminal"});
  const strokes=new Map(),leaves=new Map();
  for(const [i,l] of twigs.entries()){
    const path=svg("path",{class:"grove-limb grove-relevant","stroke-width":l.width,pathLength:1});
    group.append(path);strokes.set(l,path);
    if(!parentage.includes(l)){
      const leaf=svg("use",{class:"grove-relevant",href:`#grove-foliage-${art.tree.family}-${i%3}`});
      group.append(leaf);leaves.set(l,leaf);
    }
  }
  art.terminal={group,strokes,leaves};
  art.group.append(group);art.yaw=NaN;
}
function groveSites(tree,limb) {
  if(limb===tree.trunk) return [...tree.boughs].sort((a,b)=>a.d.x-b.d.x);
  const sites=limb.children.flatMap(c=>c.children.length?c.children:[c]);
  return (sites.length?sites:[limb]).sort((a,b)=>a.d.x-b.d.x);
}
function visibleGroveSites(tree,fork,model,entries){
  const sites=groveSites(tree,fork);
  return fork!==tree.trunk && (sites[0]===fork || sites.length<entries.length)
    ? terminalGroveSites(fork,model,entries) : sites;
}
function groveEntryAnchor(sites,i,count){
  const index=Math.min(sites.length-1,Math.floor((i+.5)*sites.length/count));
  return {limb:sites[index],t:sites.length===1?(i+1)/(count+1):.85};
}
function currentGroveFork(tree,model) {
  let fork=forest.forkByScope.get(model.key);
  if(fork) return fork;
  fork=tree.trunk;
  for(const [i,key] of model.path.entries()){
    const prefix=JSON.stringify([model.branch,...model.path.slice(0,i+1),""]);
    const cached=forest.forkByScope.get(prefix);
    if(cached) fork=cached;
    else {
      const parent=forest.preview.get(JSON.stringify([model.branch,...model.path.slice(0,i)]));
      const index=Math.max(0,parent?.children.findIndex(n=>n.path?.at(-1)===key)??0);
      const sites=groveSites(tree,fork);
      fork=sites[index%sites.length];
    }
  }
  if(state.shelf && fork===tree.trunk) fork=tree.boughs[0];
  return fork;
}
function layoutBranchMark(mark,pose) {
  const route=[];
  for(let j=0;j<=14;j++)route.push(groveScreen(groveOnLimb(mark.limb,mark.t*j/14),pose));
  const p=route.at(-1),end=mark.end,y=mark.y+2;
  const control={x:(end+p.x)/2,y:p.y};
  const leader=`M${p.x} ${p.y} Q${control.x} ${control.y} ${end} ${y} h${mark.side*8}`;
  mark.ink.setAttribute("d","M"+route.map(q=>q.x+" "+q.y).join("L"));
  mark.leader.setAttribute("d",leader);
  mark.socket.setAttribute("cx",p.x);mark.socket.setAttribute("cy",p.y);
  for(let j=1;j<=12;j++){
    const t=j/12,u=1-t;
    route.push({x:u*u*p.x+2*u*t*control.x+t*t*end,y:u*u*p.y+2*u*t*control.y+t*t*y});
  }
  mark.point=p;mark.segments=route;
}
function installBranchPicking(layer,marks,w,h) {
  // Resolve overlapping tap corridors by distance to the real branch or its
  // leader. Labels and the central seal sit above this surface and win directly.
  const surface=svg("rect",{x:0,y:0,width:w,height:h,fill:"transparent","aria-hidden":"true"});
  layer.insertBefore(surface,layer.seal);
  let hovered=null,down;
  const nearest=e=>{
    const matrix=surface.getScreenCTM();
    if(!matrix)return null;
    const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
    let distance=(Math.min(65,Math.max(38,w*.095))/forest.zoom)**2,choice=null;
    for(const mark of marks){
      if(!mark.ready)continue;
      for(let j=1;j<mark.segments.length;j++){
        const a=mark.segments[j-1],b=mark.segments[j],dx=b.x-a.x,dy=b.y-a.y;
        const u=Math.max(0,Math.min(1,((p.x-a.x)*dx+(p.y-a.y)*dy)/(dx*dx+dy*dy||1)));
        const d=(p.x-a.x-dx*u)**2+(p.y-a.y-dy*u)**2;
        if(d<distance){distance=d;choice=mark;}
      }
    }
    return choice;
  };
  surface.addEventListener("pointermove",e=>{
    const mark=nearest(e);
    if(mark!==hovered){forestTrace(mark?.item.key);hovered=mark;}
    surface.style.cursor=mark?"pointer":"";
  });
  surface.addEventListener("pointerleave",()=>{hovered=null;forestTrace(null);});
  surface.addEventListener("pointerdown",e=>{down={x:e.clientX,y:e.clientY};});
  surface.addEventListener("click",e=>{
    if(down && Math.hypot(e.clientX-down.x,e.clientY-down.y)>8)return;
    nearest(e)?.open();
  });
}
function groveFocus(layer,model,w,h) {
  const tree=forest.stands.get(model.branch),fork=currentGroveFork(tree,model);
  const top=fork===tree.trunk, compact=w<530;
  const level=model.path.length+(state.shelf?1:0);
  const magnification=1+Math.min(1.45,level*.58);
  const unit=orbitPose({x:0,y:0,sx:1,sy:1},orbitFront,1,0);
  const extent=tree.tufts.map(t=>groveScreen(t.point,unit));
  const reachX=Math.max(...extent.map(p=>Math.abs(p.x)))+10;
  const reachY=Math.max(...extent.map(p=>p.y))+10;
  const scale=Math.min(h*.0061,(w*.5-18)/reachX,(h*.84-66)/reachY)*magnification;
  const frame={x:w*.5,y:h*.16,sx:scale,sy:scale};
  const look=groveOnLimb(fork,.92);
  const pose=orbitPose(frame,orbitFront,1,0);
  if(!top){
    const p=groveScreen(look,pose);
    frame.x+=w*.5-p.x;frame.y+=h*.47-p.y;Object.assign(pose,frame);
  }
  const stands=[],ordered=[...forest.stands.values()],index=ordered.indexOf(tree);
  layer.classList.add("grove-focused");
  orbitBackdrop(layer,w,h);
  for(let i=1;i<ordered.length;i++){
    const peer=ordered[(index+i)%ordered.length];
    const stand={tree:peer,pose:orbitPose(frame,orbitFront+i*orbitTurn/ordered.length,.12)};
    groveAttach(layer,stand,false,null,null,layer.reuse?.get(peer.area));
    stand.holder.classList.add("grove-mist-tree");
    stands.push(stand);
  }
  const selected={tree,pose};
  groveAttach(layer,selected,false,null,null,layer.reuse?.get(tree.area));
  selected.holder.classList.add("grove-selected");
  if(!top){
    selected.holder.classList.add("grove-detail");
    const related=new Set();
    for(let limb=fork;limb && limb!==tree.trunk;limb=limb.parent) related.add(limb);
    const collect=limb=>{related.add(limb);limb.children.forEach(collect);};
    collect(fork);
    for(const limb of tree.limbs) selected.art.strokes[limb.index].classList.toggle("grove-relevant",related.has(limb));
    tree.tufts.forEach((tuft,i)=>selected.art.foliage[i].classList.toggle("grove-relevant",related.has(tuft.twig)));
  }
  stands.push(selected);
  const points=new Map(),entries=model.level.entries;
  const sites=visibleGroveSites(tree,fork,model,entries);
  drawTerminalGrove(selected.art,fork,sites);
  turnGroveArt(selected.art,pose.yaw);
  const marks=entries.map((item,i)=>{
    const {limb,t}=groveEntryAnchor(sites,i,entries.length);
    const id=forestEntryId(item,model);
    const point=groveScreen(groveOnLimb(limb,t),pose);
    forest.forkByScope.set(id,limb);
    points.set(id,point);
    return {item,id,limb,point,t,ready:true};
  });
  const overlay=svg("g",{class:"grove-labels"});
  layer.append(overlay);
  orbitCore(layer,frame,model);
  layer.append(overlay);
  const hub={x:w*.5,y:h-50};
  const back=forestControl(messages.guideBack+" · "+model.level.name,model.level.back);
  back.setAttribute("class","forest-control forest-core grove-back");
  back.setAttribute("transform",`translate(${hub.x} ${hub.y})`);
  overlay.append(back);
  const caption=forestText(back,"↰  "+model.level.name+" · "+paperQuantity(model.level.count),0,4,"forest-note");
  forestCaptionReflow(caption,Math.max(90,w*.71));
  const bounds=caption.getBBox();
  back.prepend(svg("rect",{x:bounds.x-10,y:bounds.y-6,width:bounds.width+20,height:bounds.height+12,rx:2}));
  marks.sort((a,b)=>a.point.x-b.point.x);
  for(const side of [-1,1]){
    const split=Math.ceil(marks.length/2);
    const bucket=(side<0?marks.slice(0,split):marks.slice(split)).sort((a,b)=>a.point.y-b.point.y);
    bucket.forEach((mark,rank)=>{
      const {item}=mark;
      mark.open=()=>{if(mark.ready)item.open();};
      const y=h*(bucket.length===1 ? .49 : .30+rank*.42/Math.max(1,bucket.length-1));
      const x=side<0?13:w-13, labelWidth=w*(compact ? .30 : .24);
      const anchor=side<0?"start":"end", end=x-side*(labelWidth+3);
      const node=forestControl(item.name+" · "+(item.paper?item.paper.date?.slice(0,4)||"":paperQuantity(item.count)),mark.open);
      const marker=svg("g",{class:"forest-node grove-label","data-limb":item.key});
      marker.style.setProperty("--sap",orbitLeaves[tree.family].ink);
      overlay.append(marker);
      node.dataset.limb=item.key;
      const ink=svg("path",{class:"grove-route-ink"}),leader=svg("path",{class:"herb-leader"});
      const socket=svg("circle",{r:4,class:"forest-socket"});
      const linesGroup=svg("g",{"aria-hidden":"true","pointer-events":"none"});
      linesGroup.append(ink,leader,socket);marker.append(linesGroup,node);
      Object.assign(mark,{node,marker,ink,leader,socket,end,y,side});
      layoutBranchMark(mark,pose);
      const name=(item.paper?.name || item.name).split(/[:：]\s*/)[0] || item.name;
      const lines=forestCaption(node,name,x,y,labelWidth,"forest-name",anchor);
      forestText(node,item.paper?item.paper.date?.slice(0,4)||"":paperQuantity(item.count),x,y+16+(lines-1)*14,"forest-note",anchor);
      node.prepend(svg("rect",{x:(side<0?x:x-labelWidth)-8,y:y-22,width:labelWidth+16,height:50+(lines-1)*14,fill:"transparent"}));
      marker.addEventListener("pointerenter",()=>forestTrace(item.key));
      marker.addEventListener("pointerleave",()=>forestTrace(null));
    });
  }
  installBranchPicking(layer,marks,w,h);
  layer.grove=new Map(stands.map(s=>[s.tree.area,s]));
  layer.marks=marks;layer.fork=fork;layer.points=points;layer.gaze={limb:fork,t:.92};
  return {hub,points};
}

// Join two positions through their lowest common fork, sampling cubic distance
// so the camera covers the same amount of wood per unit of travel.
function groveTrail(start,end){
  function ancestry(anchor){
    const chain=[];
    for(let p=anchor;p;p=p.limb.parent && {limb:p.limb.parent,t:p.limb.at})chain.unshift(p);
    return chain;
  }
  const from=ancestry(start),to=ancestry(end),samples=[];
  let common=0,distance=0;
  while(common+1<Math.min(from.length,to.length) && from[common+1].limb===to[common+1].limb)common++;
  function span(limb,a,b){
    const steps=Math.max(1,Math.ceil(Math.abs(b-a)*36));
    for(let i=0;i<=steps;i++){
      const t=groveLerp(a,b,i/steps),point=groveOnLimb(limb,t);
      const prior=samples.at(-1);
      if(prior)distance+=Math.hypot(point.x-prior.point.x,point.y-prior.point.y,point.z-prior.point.z);
      samples.push({limb,t,point,distance});
    }
  }
  for(let i=from.length-1;i>common;i--)span(from[i].limb,from[i].t,0);
  span(from[common].limb,from[common].t,to[common].t);
  for(let i=common+1;i<to.length;i++)span(to[i].limb,0,to[i].t);
  function at(u){
    const d=u*distance,i=samples.findIndex(p=>p.distance>=d);
    if(i<=0)return i===0?samples[0]:samples.at(-1);
    const p=samples[i-1],q=samples[i],f=(d-p.distance)/(q.distance-p.distance || 1);
    return {point:grovePoint(p.point,q.point,f),limb:q.limb,t:groveLerp(p.t,q.t,f)};
  }
  function arrival(t){
    const leg=samples.filter(p=>p.limb===end.limb);
    const nearest=leg.reduce((a,b)=>Math.abs(a.t-t)<Math.abs(b.t-t)?a:b);
    return nearest.distance/(distance||1);
  }
  return {first:samples[0].point,last:samples.at(-1).point,at,arrival};
}
function groveProgress(v){return Math.min(1,Math.max(0,v));}
function groveEase(v){const t=groveProgress(v);return t*t*(3-2*t);}
function followTrail(trail,position,from,to,pose,travel){
  // The moving anchor stays on the actual curve as the orbit turns and scales.
  const a=groveScreen(trail.first,{...from,angle:pose.angle,yaw:pose.yaw});
  const b=groveScreen(trail.last,to),p=groveScreen(position.point,pose);
  return {x:groveLerp(a.x,b.x,travel)-p.x,y:groveLerp(a.y,b.y,travel)-p.y};
}
function stageGroveGrowth(layer,stand,trail){
  const fork=layer.fork,{tree,art}=stand,times=new Map();
  const growing=[];
  function children(parent){
    for(const limb of parent.children){
      const prior=times.get(parent);
      const start=prior ? prior.start+prior.span*limb.at : trail.arrival(limb.at);
      const span=limb.children.length ? .17 : .13;
      times.set(limb,{start,span});
      const path=art.strokes[limb.index];
      path.style.strokeDasharray="1 1";
      growing.push({el:path,start,span,stroke:true});
      children(limb);
    }
  }
  children(fork);
  if(art.terminal){
    for(const [limb,leaf] of art.terminal.leaves){
      const start=trail.arrival(limb.at),span=.16;
      times.set(limb,{start,span});
      const path=art.terminal.strokes.get(limb);
      path.style.strokeDasharray="1 1";
      growing.push({el:path,start,span,stroke:true},{el:leaf,start:start+span*.90,span:.12});
    }
  }
  tree.tufts.forEach((tuft,i)=>{
    const parent=times.get(tuft.twig);
    const start=parent ? parent.start+parent.span*tuft.at : tuft.twig===fork?trail.arrival(tuft.at):null;
    if(start!==null)growing.push({el:art.foliage[i],start,span:.10});
  });
  for(const {l,ring} of art.pins){
    const parent=times.get(l);
    if(parent)growing.push({el:ring,start:parent.start+parent.span,span:.08});
  }
  for(const mark of layer.marks){
    const part=times.get(mark.limb);
    mark.arrival=part?part.start+part.span*mark.t:trail.arrival(mark.t);
  }
  layer.finishGrowth=()=>{
    for(const g of growing){
      g.el.style.removeProperty("stroke-dasharray");g.el.style.removeProperty("stroke-dashoffset");
      g.el.style.removeProperty("opacity");g.el.style.removeProperty("visibility");
    }
    for(const m of layer.marks){m.ready=true;m.marker.style.visibility="";m.marker.style.opacity="";}
    layer.finishGrowth=null;
  };
  return progress=>{
    for(const g of growing){
      const u=groveProgress((progress-g.start)/g.span);
      if(g.stroke){
        g.el.style.strokeDashoffset=1-u;
        g.el.style.visibility=u?"":"hidden";
      } else g.el.style.opacity=u;
    }
    for(const m of layer.marks){
      const u=groveProgress((progress-m.arrival)/.12);
      m.ready=u>.35;m.marker.style.visibility=u?"":"hidden";m.marker.style.opacity=u;
    }
  };
}
function flyGrove(old,layer,previous,model) {
  cancelAnimationFrame(forest.flight);
  layer.classList.add("grove-in-flight");
  const changing=previous.model.branch!==model.branch,duration=changing?1350:1030;
  const focusKey=model.branch || previous.model.branch;
  const before=old.grove.get(focusKey),after=layer.grove.get(focusKey);
  const sweep=before && after ? orbitDelta(before.current.angle,after.pose.angle) : 0;
  const flights=[];
  for(const [key,stand] of layer.grove){
    const prior=old.grove.get(key);
    if(!prior)continue;
    const from={...prior.current},center=previous.local.transformPoint(from);
    from.x=center.x;from.y=center.y;
    from.sx*=Math.hypot(previous.local.a,previous.local.b);
    from.sy*=Math.hypot(previous.local.c,previous.local.d);
    flights.push({stand,from,to:stand.pose});
  }
  const flight=flights.find(f=>f.stand===after);
  const origin=(!changing && before?.tree===after?.tree && old.gaze) || {limb:after?.tree.trunk,t:0};
  const trail=flight && layer.fork && groveTrail(origin,{limb:layer.fork,t:.92});
  const grow=trail && stageGroveGrowth(layer,after,trail);
  if(!grow)layer.querySelector(".grove-captions")?.animate([{opacity:0},{opacity:0,offset:.61},{opacity:1}],{duration});
  if(old.seal)old.seal.style.visibility="hidden";
  old.setAttribute("aria-hidden","true");old.setAttribute("inert","");old.style.pointerEvents="none";
  const fade=old.animate([{opacity:1},{opacity:0}],{duration:240,fill:"both"});
  fade.onfinish=()=>old.remove();
  const start=performance.now();
  function tick(now){
    if(forest.layer!==layer)return;
    const t=Math.min(1,(now-start)/duration),turn=changing?groveEase(t/.61):groveEase(t);
    const lead=changing ? .24 : 0,arrival=grow ? .82 : 1;
    const travel=groveEase((t-lead)/(arrival-lead));
    const poses=flights.map(({from,to})=>({
      x:groveLerp(from.x,to.x,travel),y:groveLerp(from.y,to.y,travel),
      sx:from.sx*(to.sx/from.sx)**travel,sy:from.sy*(to.sy/from.sy)**travel,
      angle:from.angle+sweep*turn,yaw:groveLerp(from.yaw,to.yaw,turn),
      alpha:groveLerp(from.alpha,to.alpha,groveEase(t/.68))
    }));
    let offset={x:0,y:0};
    if(trail){
      layer.gaze=trail.at(travel);
      offset=followTrail(trail,layer.gaze,flight.from,flight.to,poses[flights.indexOf(flight)],travel);
    }
    flights.forEach(({stand,to},i)=>{
      const pose=poses[i];pose.x+=offset.x;pose.y+=offset.y;
      placeGroveArt(stand,t===1?to:pose);
    });
    if(grow){
      // The last twigs finish unfolding after the camera reaches the final fork.
      grow(t<lead?-.1:travel+Math.max(0,(t-arrival)/(1-arrival))*.78);
      for(const m of layer.marks){
        if(m.marker.style.visibility==="hidden")continue;
        layoutBranchMark(m,after.current);layer.points.set(m.id,m.point);
      }
    }
    const current=flights[0]?.stand.current;
    if(current)layer.seal.setAttribute("transform",`translate(${current.x} ${current.y})`);
    if(t<1)forest.flight=requestAnimationFrame(tick);
    else {layer.finishGrowth?.();layer.classList.remove("grove-in-flight");}
  }
  tick(start);
}
function flyToPaper(layer,stand,mark,open){
  cancelAnimationFrame(forest.flight);
  layer.finishGrowth?.();
  const leaf=paperLeafAnchor(stand.tree,{key:mark.item.paper.id},mark);
  const trail=groveTrail(layer.gaze || {limb:layer.fork,t:.92},leaf);
  const views=[...layer.grove.values()].map(s=>({stand:s,from:{...s.current}}));
  const from=stand.current,to={...from,sx:from.sx*1.38,sy:from.sy*1.38};
  const target=groveScreen(trail.last,to);
  to.x+=forest.width*.5-target.x;to.y+=forest.height*.48-target.y;
  const start=performance.now();
  function tick(now){
    if(forest.layer!==layer)return;
    const t=groveEase((now-start)/460);
    const pose={...from,sx:groveLerp(from.sx,to.sx,t),sy:groveLerp(from.sy,to.sy,t)};
    layer.gaze=trail.at(t);
    const shift=followTrail(trail,layer.gaze,from,to,pose,t);
    for(const view of views)placeGroveArt(view.stand,{...view.from,sx:pose.sx,sy:pose.sy,x:pose.x+shift.x,y:pose.y+shift.y});
    for(const m of layer.marks){
      layoutBranchMark(m,stand.current);layer.points.set(m.id,m.point);
    }
    layer.seal.setAttribute("transform",`translate(${stand.current.x} ${stand.current.y})`);
    if(t<1)forest.flight=requestAnimationFrame(tick);else open();
  }
  tick(start);
}
// A bookmark or a related-paper visit resolves the same branch and page that
// clicking through the catalogue would have selected.
function resolvePaperLimb(tree,model){
  const branch=model.branch,path=[];
  let fork=tree.trunk;
  const all=[...state.papers.values()];
  function descend(key,shelf=""){
    const members=all.filter(p=>matchesScope(p,branch,path));
    const scope={area:branch,path,shelf,sheet:1};
    const children=categoryChildren(members,branch,path);
    const level=currentAtlasLevel(members,children,scope,key);
    const i=level.entries.findIndex(e=>e.key===key);
    if(i<0)return;
    const parent={key:JSON.stringify([branch,...path,scope.shelf])};
    const sites=visibleGroveSites(tree,fork,parent,level.entries);
    fork=groveEntryAnchor(sites,i,level.entries.length).limb;
  }
  for(const key of model.path){descend(key);path.push(key);}
  const members=all.filter(p=>matchesScope(p,branch,path));
  const direct=members.filter(p=>p.topicPath.length===path.length);
  if(direct.length>levelPageSize){
    const year=/^\d{4}/.exec(model.paper.date || "")?.[0] || "undated";
    const grouped=direct.length<members.length;
    if(grouped)descend("years");
    descend(year,grouped?"years":"");
    descend(model.key,year);
  }else descend(model.key);
  return fork;
}
function paperLeafAnchor(tree,model,mark){
  const saved=forest.paperLeaves.get(model.key);
  if(saved && !mark)return saved;
  const fork=mark?.limb || resolvePaperLimb(tree,model);
  let anchor={limb:fork,t:1};
  if(!fork.local){
    const tips=tree.tufts.filter(t=>{
      for(let p=t.twig;p;p=p.parent)if(p===fork)return true;
      return false;
    });
    if(tips.length){
      // Direct links also land on a real leaf of the paper's subject.
      const seed=Array.from(model.key).reduce((n,c)=>(n*31+c.charCodeAt(0))>>>0,0);
      const tip=tips[seed%tips.length];anchor={limb:tip.twig,t:tip.at};
    }
  }
  forest.paperLeaves.set(model.key,anchor);
  return anchor;
}
function dockPaperPose(tree,anchor,w,h){
  const leaf=groveProject(groveOnLimb(anchor.limb,anchor.t),0);
  const base=groveProject(tree.trunk.a,0);
  const dx=w*.22,dy=-h*(h<550?.27:.43);
  const angle=Math.atan2(dy,dx)-Math.atan2(leaf.y-base.y,leaf.x-base.x);
  const scale=Math.min(Math.hypot(dx,dy)/Math.max(1,Math.hypot(leaf.x-base.x,leaf.y-base.y)),w/48);
  const pose=orbitPose({x:0,y:0,sx:scale,sy:scale},angle,1,0);
  const tip=groveScreen(groveOnLimb(anchor.limb,anchor.t),pose);
  pose.x=w*.29-tip.x;pose.y=h*.495-tip.y;
  return pose;
}
function labelPaperLeaf(card,paper,label,descriptions,width,compact){
  const title=(paper.name||paper.title).split(/[:：]\s*/)[0] || paper.title;
  const face=card.querySelector("rect");
  for(const text of card.querySelectorAll("text"))text.remove();
  forestText(card,label,12,16,"leaf-block-kind","start");
  const lines=forestCaption(card,title,12,37,width-24,"leaf-block-title","start");
  let bottom=37+14*(lines-1);
  for(const description of descriptions.slice(0,compact?1:descriptions.length)){
    bottom+=18;
    const text=forestText(card,description,12,bottom,"leaf-route-label","start");
    overviewWrap(text,width-24,compact?1:2);
    const spans=text.querySelectorAll("tspan");
    spans.forEach(span=>span.setAttribute("x",12));
    bottom+=14*Math.max(0,spans.length-1);
  }
  face.setAttribute("height",bottom+12);
}
function leafRouteOrnaments(group,path,family,relations,origin){
  const length=path.getTotalLength();
  function along(t){
    const pos=path.getPointAtLength(length*t),prev=path.getPointAtLength(length*t-1);
    return {pos,angle:Math.atan2(pos.y-prev.y,pos.x-prev.x)*180/Math.PI};
  }
  for(const [t,angle,size] of [[.75,-42,1.25],[.88,35,1.65]]){
    const p=along(t);
    group.append(svg("use",{href:`#grove-foliage-${family}-0`,transform:`translate(${p.pos.x} ${p.pos.y}) rotate(${p.angle+90+angle}) scale(${size})`}));
  }
  const directions=[...new Set(relations.filter(r=>r.kind!=="SHARED").map(r=>r.source===origin?0:180))];
  directions.forEach((rotation,i)=>{
    const {pos,angle}=along(.48+i*.13);
    group.append(svg("path",{d:"M-6 -3.8 L2 0 -6 3.8 -3 0Z",class:"leaf-arrow",
      transform:`translate(${pos.x} ${pos.y}) rotate(${angle+rotation})`}));
  });
}
function forestLineage(layer,model,w,h,old,resume){
  // A related-paper walk stays on the specimen where it entered the reader.
  const saved=model.saved?.visits;
  const restore=!resume && saved?.at(-1)?.id===model.key && saved.every((v,i)=>
    state.papers.has(v.id) && [0,1,2].includes(v.slot) && (!i || (v.via?.from===saved[i-1].id && v.via.to===v.id &&
    state.adj.get(v.id).some(pair=>other(pair,v.id)===v.via.from))));
  const initial=restore && state.papers.get(saved[0].id);
  const base=resume?.base || (initial?{...paperLocation(initial),paper:initial,key:initial.id,origin:model.saved.origin}:model);
  const tree=forest.stands.get(base.branch);
  const prior=old?.grove?.get(base.branch),same=prior?.tree===tree;
  const mark=old?.marks?.find(m=>m.item.paper?.id===base.key);
  const anchor=paperLeafAnchor(tree,base,mark),leaf=groveOnLimb(anchor.limb,anchor.t);
  const pose=dockPaperPose(tree,anchor,w,h);
  const art=same?prior.art:groveArt(tree);
  if(anchor.limb.local && !art.terminal?.leaves.has(anchor.limb)){
    art.terminal?.group.remove();
    drawTerminalGrove(art,anchor.limb.parent,[anchor.limb]);
  }
  const scene=svg("g",{class:"leaf-dock-scene"}),annotations=svg("g",{class:"leaf-annotations"});
  const tint=orbitLeaves[tree.family].ink;
  scene.style.setProperty("--sap",tint);
  layer.append(scene);orbitBackdrop(scene,w,h);
  const holder=svg("g",{class:"leaf-dock-specimen","aria-hidden":"true","pointer-events":"none"});
  scene.append(holder,annotations);holder.append(art.group);
  const ancestry=new Set();
  for(let l=anchor.limb;l;l=l.parent)ancestry.add(l);
  tree.limbs.forEach(l=>art.strokes[l.index].classList.toggle("leaf-route",ancestry.has(l)));
  tree.tufts.forEach((t,i)=>art.foliage[i].classList.toggle("leaf-route",t.twig===anchor.limb));
  const stand={tree,art,holder,pose};
  placeGroveArt(stand,pose);
  const root=groveScreen(leaf,pose);
  const direction=groveScreen(groveOnLimb(anchor.limb,Math.max(0,anchor.t-.04)),pose);
  const tilt=Math.atan2(root.x-direction.x,direction.y-root.y)*180/Math.PI;
  const slots=[root,{x:w*.315-8,y:Math.max(52,h*.146)+26},{x:w*.39-8,y:Math.min(h*.734,h-106)+26}];
  const dock={base,stand,anchor,leaf,scene,annotations,source:state.papers,hub:root,points:new Map(),
    visits:resume?.visits || (restore?saved:[{id:base.key,slot:0,page:0}]),from:same?{...prior.current}:null};
  layer.dock=dock;
  mountPaperLeaves(dock,slots,w,h,tilt);
  return {hub:dock.hub,points:dock.points};
}

// A visit records the two stations and the original direction of its branch.
// Resizing projects those stations again. Returning walks the original curve backwards.
function mountPaperLeaves(dock,slots,w,h,rootTilt){
  const {visits,annotations,points}=dock,en=messages.edition==="en",compact=h<550;
  const edges=svg("g",{class:"leaf-tracks","aria-hidden":"true"}),cells=svg("g"),footer=svg("g");
  annotations.append(edges,cells,footer);
  const branches=new Map(),leaves=new Map(),routes=new Map();
  let available=[],pageSize=1;
  const current=()=>visits[visits.length-1];

  function drawBranch(edge,pair,grow){
    const a=slots[edge.fromSlot],b=slots[edge.toSlot],dy=b.y-a.y;
    const d=`M${a.x} ${a.y} C${a.x-w*(dy<0?.19:.12)} ${a.y+dy*.25} ${b.x-w*(dy<0?.20:.26)} ${b.y-dy*.10} ${b.x} ${b.y}`;
    const group=svg("g",{class:"leaf-edge"}),path=svg("path",{d,class:"leaf-relation-line"});
    group.append(path);edges.append(group);
    const peer=state.papers.get(edge.to);
    const family=forest.stands.get(paperLocation(peer).branch)?.family ?? dock.stand.tree.family;
    leafRouteOrnaments(group,path,family,pair.relations,edge.from);
    if(grow){
      const length=path.getTotalLength();
      path.animate([{strokeDasharray:String(length),strokeDashoffset:length},{strokeDasharray:String(length),strokeDashoffset:0}],{duration:460,easing:forestEase});
      for(const node of group.children)if(node!==path)node.animate([{opacity:0},{opacity:1}],{delay:180,duration:280,fill:"backwards"});
    }
    return {edge,path,group};
  }

  function drawLeaf(id,slot,role,pair,animate){
    const paper=state.papers.get(id),spot=slots[slot],isCurrent=role==="current",back=role==="back";
    const gap=slot===0?15:8,width=Math.min(w-spot.x-gap-14,slot===0?295:318);
    let item=leaves.get(id);
    if(!item){
      const group=svg("g",{class:"paper-leaf"});
      const family=forest.stands.get(paperLocation(paper).branch)?.family ?? dock.stand.tree.family;
      const blade=svg("use",{href:`#grove-foliage-${family}-0`,transform:`rotate(${slot===0?rootTilt:-40}) scale(2.25)`});
      group.append(svg("path",{d:`M0 0 h${gap}`,class:"leaf-stem"}),blade,svg("circle",{r:4,class:"leaf-station"}));
      const card=forestControl(paper.title,()=>{
        if(state.paper!==id){focusPaper(id);return;}
        state.tab="paper";drawInspector();showEvidence();
      });
      card.append(svg("rect",{rx:4}));group.append(card);cells.append(group);
      const light=on=>routes.get(id)?.path.classList.toggle("lit",on);
      card.addEventListener("pointerenter",()=>light(true));card.addEventListener("pointerleave",()=>light(false));
      card.addEventListener("focus",()=>light(true));card.addEventListener("blur",()=>light(false));
      item={group,card};leaves.set(id,item);
      if(animate)group.animate([{opacity:0},{opacity:1}],{delay:190,duration:260,fill:"backwards"});
    }
    const {group,card}=item;
    group.setAttribute("transform",`translate(${spot.x} ${spot.y})`);
    group.classList.toggle("current-station",isCurrent);
    card.setAttribute("class","forest-control leaf-block"+(isCurrent?" leaf-current forest-core":back?" leaf-return":""));
    card.setAttribute("transform",`translate(${gap} -25)`);
    card.querySelector("rect").setAttribute("width",width);
    if(isCurrent){delete card.dataset.peer;card.setAttribute("aria-current","page");}
    else {card.dataset.peer=id;card.removeAttribute("aria-current");}
    const kind=isCurrent?messages.hierarchyCurrent:back?(en?"← Back to previous paper":"← 返回上一篇"):(en?"Read related paper →":"阅读关联论文 →");
    const label=kind+(paper.date?" · "+paper.date.slice(0,4):"");
    const descriptions=pair?[...new Set(pair.relations.map(r=>message(relationPhrases[r.kind],{
      a:shortName(r.source),b:shortName(r.target)
    })))]:[];
    labelPaperLeaf(card,paper,label,back && compact?[]:descriptions,width,compact);
    const full=[kind,paper.title,...(pair?.relations || []).map(relationDescription)].join(" · ");
    card.setAttribute("aria-label",full);card.querySelector("title").textContent=full;
    points.set(id,spot);
  }
  function shortName(id){
    const p=state.papers.get(id),name=(p.name || p.title).split(/[:：]\s*/)[0];
    if(name.length<=22)return name;
    return id===current().id?(en?"this paper":"当前论文"):(en?"the linked paper":"关联论文");
  }
  function show(page,animate=false){
    const visit=current(),via=visit.via,pairs=state.adj.get(visit.id)||[];
    available=pairs.filter(pair=>other(pair,visit.id)!==via?.from);
    const free=[1,2,0].filter(slot=>slot!==visit.slot && slot!==via?.fromSlot);
    pageSize=compact?1:free.length;
    const pages=Math.ceil(available.length/pageSize);
    visit.page=Math.max(0,Math.min(page,pages-1));
    routes.clear();points.clear();
    const visible=new Set([visit.id]),keep=new Set();
    function connect(edge,pair,isBack){
      const id=isBack?edge.from:edge.to,slot=isBack?edge.fromSlot:edge.toSlot;
      const key=JSON.stringify([edge.from,edge.fromSlot,edge.to,edge.toSlot]);
      let branch=branches.get(key);
      if(!branch){branch=drawBranch(edge,pair,animate);branches.set(key,branch);}
      keep.add(key);visible.add(id);routes.set(id,branch);
      drawLeaf(id,slot,isBack?"back":"related",pair,animate);
    }
    if(via)connect(via,pairs.find(pair=>other(pair,visit.id)===via.from),true);
    const slice=available.slice(visit.page*pageSize,(visit.page+1)*pageSize);
    // When a resize changes the page size, keep the branch just travelled in its slot.
    const chosen=slice.findIndex(pair=>other(pair,visit.id)===visit.departure?.to);
    const station=free.indexOf(visit.departure?.toSlot);
    if(chosen>=0 && station>=0)[free[chosen],free[station]]=[free[station],free[chosen]];
    slice.forEach((pair,i)=>connect({from:visit.id,fromSlot:visit.slot,to:other(pair,visit.id),toSlot:free[i]},pair,false));
    drawLeaf(visit.id,visit.slot,"current",null,false);
    for(const [id,item] of leaves)if(!visible.has(id)){item.group.remove();leaves.delete(id);}
    for(const [key,branch] of branches)if(!keep.has(key)){branch.group.remove();branches.delete(key);}
    dock.hub=slots[visit.slot];
    footer.replaceChildren();
    const baseline=h-14;
    forestText(footer,pairs.length?(en?`Direct links · ${pairs.length}`:`直系关系 · ${pairs.length}`):(en?"No recorded direct links":"暂无已收录的直系关系"),13,baseline,"leaf-block-kind","start");
    if(pages<=1)return;
    forestText(footer,(visit.page+1)+" / "+pages,w-52,baseline,"leaf-block-kind");
    for(const [delta,dx,symbol] of [[-1,w-90,"‹"],[1,w-17,"›"]]){
      const next=visit.page+delta;
      if(next<0||next>=pages)continue;
      const control=forestControl(delta<0?levelCopy.previous:levelCopy.next,()=>{
        show(next);leaves.get(visit.id).card.focus({preventScroll:true});
      });
      control.setAttribute("class","forest-control leaf-page");footer.append(control);
      control.append(svg("rect",{x:dx-13,y:baseline-16,width:26,height:23,rx:3}));
      forestText(control,symbol,dx,baseline+1,"leaf-block-title");
    }
  }
  dock.showPeer=id=>{
    if(!routes.has(id)){
      const i=available.findIndex(pair=>other(pair,current().id)===id);
      if(i>=0)show(Math.floor(i/pageSize));
    }
    return routes.get(id);
  };
  dock.select=(id,animate)=>{
    if(id===current().id)return true;
    const branch=dock.showPeer(id);
    if(!branch)return false;
    if(current().via?.from===id){
      const arrivedFrom=visits.pop().id,parent=current();
      const options=state.adj.get(id).filter(pair=>other(pair,id)!==parent.via?.from);
      const index=options.findIndex(pair=>other(pair,id)===arrivedFrom);
      parent.page=Math.floor(index/(compact || parent.via?1:2));
    }else{
      current().departure=branch.edge;
      visits.push({id,slot:branch.edge.toSlot,via:branch.edge,page:0});
    }
    show(current().page,animate);
    return true;
  };
  show(current().page);
}
function dockEntry(old,layer,previous){
  const dock=layer.dock,stand=dock.stand,to=stand.pose,from={...dock.from};
  const m=previous.local,origin=m.transformPoint(from);
  from.x=origin.x;from.y=origin.y;from.sx*=Math.hypot(m.a,m.b);from.sy*=Math.hypot(m.c,m.d);
  const begin=groveScreen(dock.leaf,from),end=dock.hub;
  const duration=previous.timing.duration,start=performance.now();
  old.inert=true;old.setAttribute("aria-hidden","true");old.style.pointerEvents="none";
  const fade=old.animate([{opacity:1},{opacity:0}],{duration:duration*.48,fill:"forwards"});
  fade.onfinish=()=>old.remove();
  dock.annotations.animate([{opacity:0,offset:0},{opacity:0,offset:.55},{opacity:1}],{duration});
  function tick(now){
    if(forest.layer!==layer)return;
    const t=groveEase((now-start)/duration);
    const pose={...to,x:0,y:0,sx:from.sx*(to.sx/from.sx)**t,sy:from.sy*(to.sy/from.sy)**t,
      angle:from.angle+orbitDelta(from.angle,to.angle)*t,yaw:groveLerp(from.yaw,to.yaw,t)};
    const offset=groveScreen(dock.leaf,pose);
    pose.x=groveLerp(begin.x,end.x,t)-offset.x;pose.y=groveLerp(begin.y,end.y,t)-offset.y;
    placeGroveArt(stand,pose);
    if(t<1)forest.flight=requestAnimationFrame(tick);
  }
  tick(start);
}
function followPaperRelation(layer,id,open,duration=1250){
  const {dock}=layer,branch=dock?.showPeer(id);
  if(!branch)return false;
  const {path,edge}=branch,reverse=edge.from===id;
  closeIndex();
  const rect=forest.host.getBoundingClientRect();
  if(rect.bottom<60||rect.top>innerHeight-50)forest.host.scrollIntoView({block:"center",behavior:"instant"});
  const length=path.getTotalLength();
  const trail=path.cloneNode(false);
  trail.classList.add("leaf-transit");trail.style.strokeDasharray=String(length);
  const tip=svg("circle",{r:5,class:"leaf-traveller"});
  const selected=[...dock.annotations.querySelectorAll("[data-peer]")].find(card=>card.dataset.peer===id);
  selected.classList.add("leaf-selected");path.parentNode.classList.add("chosen");dock.scene.classList.add("following");
  path.parentNode.append(trail);dock.annotations.append(tip);
  // Preserve the ink below the cards while the highlight follows the route.
  const start=performance.now();
  const stop=()=>{
    forest.finishRelation=null;trail.remove();tip.remove();layer.removeAttribute("transform");
    selected.classList.remove("leaf-selected");path.parentNode.classList.remove("chosen");dock.scene.classList.remove("following");
  };
  forest.stopRelation=stop;
  forest.finishRelation=()=>{cancelAnimationFrame(forest.flight);stop();forest.stopRelation=null;open();};
  function tick(now){
    if(forest.layer!==layer){stop();return;}
    const elapsed=now-start;
    const t=groveEase(Math.max(0,(elapsed/duration-.112)/.76)),point=path.getPointAtLength((reverse?1-t:t)*length);
    tip.setAttribute("cx",point.x);tip.setAttribute("cy",point.y);
    trail.style.strokeDashoffset=String((reverse?-1:1)*(1-t)*length);
    // Follow the moving tip, settling onto the original station before it opens.
    const drift=Math.sin(Math.PI*t);
    const k=1+.16*drift,dx=(dock.hub.x-point.x)*.34*drift,dy=(dock.hub.y-point.y)*.34*drift;
    layer.setAttribute("transform",`translate(${point.x+dx} ${point.y+dy}) scale(${k}) translate(${-point.x} ${-point.y})`);
    if(elapsed<duration)forest.flight=requestAnimationFrame(tick);
    else {stop();forest.stopRelation=null;open();}
  }
  tick(start);return true;
}

function renderForest(previous) {
  const {host,model,camera}=forest,w=host.clientWidth,h=host.clientHeight;
  if (!w || !h) return;
  loadTreeRenderer();
  const view=treeRenderer.view;
  if(useTrees() && view && !model.paper) {
    const old=forest.layer,layer=svg("g",{class:"forest-layer wt-layer"});
    old?.finishGrowth?.();
    camera.replaceChildren(layer);
    Object.assign(forest,{width:w,height:h,layer,rendered:model,hub:{x:w/2,y:h/2},points:new Map()});
    forest.canvas.setAttribute("viewBox",`0 0 ${w} ${h}`);
    layer.worldTree=true;
    if(!view.show(model,layer,w,h,worldTreeInputs())){changeTreeRenderer("svg");return;}
    host.classList.add("worldtree-ready");
    forestZoom(forest.zoom);return;
  }
  if(view && model.paper) {
    const backdrop=svg("g");
    view.show(model,backdrop,w,h,worldTreeInputs());
    host.classList.add("worldtree-ready");
    if(forest.layer?.worldTree)previous=null;
  } else host.classList.remove("worldtree-ready");
  if (!previous && model===forest.rendered && forest.finishRelation){forest.finishRelation();return;}
  forest.stopRelation?.();forest.stopRelation=null;
  const old=forest.layer,oldHub=forest.hub,oldPoints=forest.points;
  const sameSize=w===forest.width && h===forest.height;
  let resume=model.paper && old?.dock?.source===state.papers &&
    old.dock.select(model.key,Boolean(previous) && sameSize && !forestMotion.matches) ? old.dock : null;
  // Browser history can jump across several visits, including repeated papers.
  // Reuse the drawing only when its route matches the entry being restored.
  const saved=model!==forest.rendered && model.saved?.visits;
  if(resume && saved && (saved.length!==resume.visits.length ||
    saved.some((v,i)=>v.id!==resume.visits[i].id || v.slot!==resume.visits[i].slot)))resume=null;
  if(resume && sameSize){
    Object.assign(forest,{rendered:model,hub:resume.hub,points:resume.points});
    forestZoom(forest.zoom);return;
  }
  old?.finishGrowth?.();
  const active=old?.contains(document.activeElement) ? document.activeElement.dataset.limb : null;
  const wasFocused=old?.contains(document.activeElement);
  for (const leftover of [...camera.children]) if (leftover!==old) leftover.remove();
  Object.assign(forest,{width:w,height:h});
  forest.canvas.setAttribute("viewBox",`0 0 ${w} ${h}`);
  const layer=svg("g",{class:"forest-layer"});
  camera.append(layer);
  let hub,points;
  if (forest.previewSource !== state.papers) {
    forest.preview = canopyHierarchy(state.papers.values(),overviewWords[messages.edition]).byId;
    forest.previewSource = state.papers;
  }
  groveModels();
  if(previous && !forestMotion.matches) layer.reuse=old?.grove;
  if (model.paper) ({hub,points}=forestLineage(layer,model,w,h,old,resume));
  else if (model.branch) ({hub,points}=groveFocus(layer,model,w,h));
  else ({hub,points}=forestSpecimens(layer,model,w,h));
  delete layer.reuse;
  Object.assign(forest,{layer,hub,points,rendered:model});
  forestZoom(forest.zoom);
  if (!old) return;
  if (wasFocused) {
    const next=[...layer.querySelectorAll(".forest-control")].find(node=>active && node.dataset.limb===active);
    (next || layer.querySelector(".grove-back") || layer.querySelector(".forest-core"))?.focus({preventScroll:true});
  }
  if (resume || !previous || forestMotion.matches) {old.remove();return;}
  if(layer.dock?.from){dockEntry(old,layer,previous);return;}
  if (old.grove && layer.grove) {flyGrove(old,layer,previous,model);return;}
  const from=previous.model;
  const entering=oldPoints.get(model.key);
  const returning=!entering && points.get(from.key);
  const matched=Boolean(returning || entering);
  // A paper selected on the map and the paper at the top of its lineage occupy
  // one moving anchor. Going back follows the same pair of points in reverse.
  const start=previous.local.transformPoint(returning ? oldHub : entering || oldHub);
  const end=returning || hub;
  const direction=sectionNumber(model.branch,model.path).localeCompare(
    sectionNumber(from.branch,from.path), "en",{numeric:true}) ||
    model.key.localeCompare(from.key,"en");
  const side=matched ? 0 : Math.sign(direction)*Math.min(26,w*.07);
  const move=(a,b,scale)=>new DOMMatrix().translate(b.x,b.y).scale(scale).translate(-a.x,-a.y);
  const exitPose=move(start,{x:end.x-side,y:end.y},returning ? .95 : 1.04).multiply(previous.local);
  const enterPose=move(end,{x:start.x+side,y:start.y},returning ? 1.04 : .96);
  const frame=(matrix,opacity)=>({transformOrigin:"0px 0px",transform:matrix.toString(),opacity});
  const opacity=Number(getComputedStyle(old).opacity);
  old.getAnimations().forEach(animation=>animation.cancel());
  old.setAttribute("aria-hidden","true");
  old.setAttribute("inert","");
  for (const control of old.querySelectorAll("[tabindex]")) control.setAttribute("tabindex","-1");
  old.style.pointerEvents="none";
  const exit=old.animate([frame(previous.local,opacity),frame(exitPose,0)],{...previous.timing,fill:"both"});
  exit.onfinish=()=>old.remove();
  // An interrupted entrance may still be faint. Preserve total coverage when
  // its own predecessor is removed before this next camera move.
  layer.animate([frame(enterPose,1-opacity),frame(new DOMMatrix(),1)],previous.timing);
}

"use strict";

// A method station is keyed by its published graph ID. A paper can own several
// independent stations. Only assertions whose two endpoints are methods enter a lineage.
function researchLayers(pairs) {
  const methods = new Map(), methodEdges = [], paperEdges = [];
  for (const pair of pairs) {
    for (const relation of graphRelations(pair)) {
      const edge = {pair, relation};
      if (!["MODIFIES", "BUILDS_ON"].includes(relation.kind) ||
          !relation.sourceMethodId || !relation.targetMethodId) {
        paperEdges.push(edge);
        continue;
      }
      for (const [id, paperId, name] of [
        [relation.sourceMethodId, relation.source, relation.method],
        [relation.targetMethodId, relation.target, relation.targetMethod],
      ]) {
        if (!methods.has(id)) {
          const paper = state.papers.get(paperId);
          const methodName = paper.methods.find(method => method.id === id)?.name || name || id;
          methods.set(id, {id, paper, name: methodName, prior: new Set(), later: new Set()});
        }
      }
      methods.get(relation.sourceMethodId).prior.add(relation.targetMethodId);
      methods.get(relation.targetMethodId).later.add(relation.sourceMethodId);
      methodEdges.push(edge);
    }
  }
  return {methods, methodEdges, paperEdges};
}

function lineageComponents(methods) {
  const unseen = new Set(methods.keys()), components = [];
  const byDate = (a, b) => a.paper.date.localeCompare(b.paper.date) || a.id.localeCompare(b.id);
  while (unseen.size) {
    const todo = [unseen.values().next().value], nodes = [];
    while (todo.length) {
      const id = todo.pop();
      if (!unseen.delete(id)) continue;
      const node = methods.get(id);
      nodes.push(node);
      todo.push(...node.prior, ...node.later);
    }
    nodes.sort(byDate);
    // Topological depth keeps successive methods aligned. Siblings occupy
    // different tracks even if their papers appeared in the same year.
    const pending = new Map(nodes.map(n => [n.id, n.prior.size]));
    const ready = nodes.filter(n => pending.get(n.id) === 0);
    nodes.forEach(n => { n.column = 0; });
    for (let i = 0; i < ready.length; i++) {
      const current = ready[i];
      for (const id of current.later) {
        const child = methods.get(id);
        child.column = Math.max(child.column, current.column + 1);
        pending.set(id, pending.get(id) - 1);
        if (pending.get(id) === 0) ready.push(child);
      }
    }
    // A contradictory cycle has no chronological generation assignment.
    // Keep its recorded arrows and give every station its own position.
    if (ready.length < nodes.length) nodes.forEach((n, i) => { n.column = i; });
    const columns = [];
    for (const n of nodes) (columns[n.column] ||= []).push(n);
    components.push({nodes, columns});
  }
  return components.sort((a, b) =>
    Number(b.nodes.some(n => n.paper.id === state.paper)) -
    Number(a.nodes.some(n => n.paper.id === state.paper)) || a.nodes[0].id.localeCompare(b.nodes[0].id));
}

function researchTextLines(measure, value, cls, width) {
  if (!value) return [];
  measure.setAttribute("class", cls);
  const fits = text => {
    measure.textContent = text;
    return measure.getComputedTextLength() <= width;
  };
  if (fits(value)) return [value];
  const lines = [];
  let line = "";
  const words = value.match(/\s+|[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|[^\s\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+/gu) || [];
  for (const word of words) {
    if (!word.trim()) { if (line) line += " "; continue; }
    if (fits(line + word)) { line += word; continue; }
    if (line.trim()) lines.push(line.trim());
    line = "";
    if (fits(word)) { line = word; continue; }
    for (const letter of word) {
      if (line && !fits(line + letter)) { lines.push(line); line = ""; }
      line += letter;
    }
  }
  if (line.trim()) lines.push(line.trim());
  return lines;
}

function markResearchEndpoints(root, edge, selected) {
  const method = edge.dataset.level === "method";
  const ends = method ? [edge.dataset.sourceMethod, edge.dataset.targetMethod] :
    [edge.dataset.sourcePaper, edge.dataset.targetPaper];
  const family = edge.closest(".rp-family");
  for (const station of root.querySelectorAll(".chart-node")) {
    const matches = station.dataset.level === edge.dataset.level &&
      (!family || family.contains(station)) &&
      (!station.dataset.forRelation || station.dataset.forRelation === edge.dataset.relation) &&
      ends.includes(method ? station.dataset.method : station.dataset.paper);
    if (selected) {
      if (matches) {
        station.dataset.selectedEnd = "true";
        station.style.setProperty("--selected-ink", TYPES[edge.dataset.kind].color);
      }
    } else station.classList.toggle("is-endpoint", matches);
  }
}

// Widen the middle of a solid method stroke. Both ink edges are measured from
// its actual route, so reshaping the diagram also reshapes the printed line.
function methodInkOutline(path, length) {
  const at = s => ({s, point:path.getPointAtLength(s)});
  const centers = [at(0)];
  // Long shallow bows need few samples; tight turns by a marginal note need
  // more. Bound the chord error below the width of the thinnest pen stroke.
  function sample(a,b) {
    const mid = at((a.s+b.s)/2);
    const ex = mid.point.x-(a.point.x+b.point.x)/2;
    const ey = mid.point.y-(a.point.y+b.point.y)/2;
    if (b.s-a.s > .7 && Math.hypot(ex,ey) > .09) {
      sample(a,mid);
      sample(mid,b);
    } else centers.push(b);
  }
  const steps = Math.max(5,Math.ceil(length/16));
  for (let i=1; i<=steps; i++) sample(centers[centers.length-1],at(length*i/steps));
  const left = [], right = [];
  for (const {s,point:p} of centers) {
    const prev = path.getPointAtLength(Math.max(0,s-.35));
    const next = path.getPointAtLength(Math.min(length,s+.35));
    const dx = next.x-prev.x, dy = next.y-prev.y;
    const tangent = Math.hypot(dx,dy) || 1;
    const t = s/length;
    const radius = .32 + .63*Math.sin(Math.PI*t)*(1.20-.40*t);
    const nx = -dy/tangent*radius, ny = dx/tangent*radius;
    left.push({x:p.x+nx, y:p.y+ny});
    right.push({x:p.x-nx, y:p.y-ny});
  }
  // Quadratic joins keep the pen edge continuous even at presentation zoom.
  const xy = p => p.x.toFixed(2)+" "+p.y.toFixed(2);
  function side(points) {
    let d = xy(points[0]);
    for (let i=1; i<points.length-1; i++) {
      const a = points[i], b = points[i+1];
      d += " Q"+xy(a)+" "+xy({x:(a.x+b.x)/2, y:(a.y+b.y)/2});
    }
    return d+" L"+xy(points[points.length-1]);
  }
  return "M"+side(left)+" L"+side(right.reverse())+" Z";
}

// All printed marks, verb labels and their hit areas point to the same reviewed assertion.
function researchEdge(layer, edge, pathData, level, preview) {
  const {pair, relation} = edge, type = TYPES[relation.kind];
  const group = svg("g", {class:"graph-edge chart-edge", "data-relation":relation.id,
    "data-pair":pair.key, "data-kind":relation.kind, "data-level":level,
    "data-source-paper":relation.source, "data-target-paper":relation.target,
    "aria-pressed":state.relation?.id === relation.id});
  if (level === "method") {
    group.dataset.sourceMethod = relation.sourceMethodId;
    group.dataset.targetMethod = relation.targetMethodId;
  }
  group.style.setProperty("--edge-tone", type.color);
  const label = relationDescription(relation) + (level === "method" ?
    " · " + [relation.method, relation.targetMethod].filter(Boolean).join(" → ") : "");
  titleFor(group, label, event => {
    // A numbered source note opens the reading pane; the stroke selects it in place.
    const readNote = level === "paper" &&
      (!event || event.target.closest("[data-open-evidence]"));
    selectRelation(pair, relation);
    if (readNote) showEvidence();
  });
  const path = svg("path", {d:pathData, class:"chart-trace"});
  group.append(path, svg("path", {d:pathData, class:"chart-hit"}));
  layer.append(group);
  const length = path.getTotalLength(), end = path.getPointAtLength(length);
  if (level === "method" && relation.kind === "MODIFIES" && length > 20) {
    group.classList.add("pen-stroke");
    path.after(svg("path", {d:methodInkOutline(path,length), class:"chart-pen", "aria-hidden":"true"}));
  }
  if (relation.kind === "SHARED") {
    for (const p of [path.getPointAtLength(0), end]) {
      group.append(svg("circle", {cx:p.x, cy:p.y, r:1.3, class:"chart-terminal"}));
    }
  } else {
    const before = path.getPointAtLength(Math.max(0, length - 1));
    const angle = Math.atan2(end.y-before.y,end.x-before.x) * 180/Math.PI;
    // A few pixels of solid stem keep the citation tip distinct from its dots.
    const tip = relation.kind === "CITES"
      ? "M0 0 -6.6 -2.1 -5.3 -.55 H-10.5 V.55 H-5.3 L-6.6 2.1Z"
      : "M0 0 Q-3.2 -.55 -6.7 -2.2 L-5.1 0 -6.7 2.2 Q-3.2 .55 0 0Z";
    group.append(svg("path",{d:tip, class:"chart-arrow",
      transform:`translate(${end.x} ${end.y}) rotate(${angle}) scale(${Math.min(1,length/14)})`}));
  }
  function activate() {
    preview.textContent = label;
    preview.style.setProperty("--edge-tone",type.color);
    preview.hidden = false;
    group.classList.add("is-preview");
    markResearchEndpoints(group.ownerSVGElement, group, false);
  }
  function deactivate() {
    group.classList.remove("is-preview");
    preview.hidden = true;
    for (const n of group.ownerSVGElement?.querySelectorAll(".is-endpoint") || []) n.classList.remove("is-endpoint");
  }
  group.addEventListener("pointerenter",e => { if (e.pointerType !== "touch") activate(); });
  group.addEventListener("pointerleave",() => { if (!group.matches(":focus-visible")) deactivate(); });
  group.addEventListener("focus",() => { if (group.matches(":focus-visible")) activate(); });
  group.addEventListener("blur",deactivate);
  return group;
}

function drawNetwork(pairs = visiblePairs()) {
  if (!state.paper || state.view !== "graph") return;
  const root = $("network"), viewport = root.parentElement, width = viewport.clientWidth;
  if (!width) return;
  const preview = $("relation-preview");
  preview.hidden = true;
  const focus = document.activeElement;
  const previous = root.contains(focus) ? {...focus.dataset} : {};
  const {methods, methodEdges, paperEdges} = researchLayers(pairs);
  const zoom = state.zoom;
  const reset = viewport.dataset.paper !== state.paper || (zoom === 1 && viewport.dataset.zoom !== "1");
  const surfaceWidth = width;
  root.style.width = (surfaceWidth*zoom) + "px";
  root.setAttribute("viewBox", `0 0 ${surfaceWidth} 1`);
  root.style.height = zoom + "px";
  const layer = svg("g", {class:"chart-layer"});
  root.replaceChildren(layer);

  let height = 0;
  if (methods.size) {
    height += renderMethodPlate(layer, lineageComponents(methods), methods, methodEdges,
      {x:0, y:height, width:surfaceWidth, preview});
  }
  if (paperEdges.length) {
    height += renderRelationPlate(layer, paperEdges, {x:0, y:height, width:surfaceWidth, preview});
  }
  height = Math.max(1, Math.ceil(height));
  root.setAttribute("viewBox", `0 0 ${surfaceWidth} ${height}`);
  root.style.height = (height*zoom) + "px";
  viewport.dataset.paper = state.paper;
  viewport.dataset.zoom = String(zoom);
  if (reset) viewport.scrollTo(0, 0);
  const selected = root.querySelector('.chart-edge[aria-pressed="true"]');
  if (selected) markResearchEndpoints(root, selected, true);

  const overflow = viewport.scrollWidth > width + 1;
  root.setAttribute("tabindex", overflow ? "0" : "-1");
  root.dataset.zoomed = String(overflow);
  enableResearchPan(viewport,root);
  $("zoom-fit").textContent = Math.round(zoom*100)+"%";
  $("zoom-out").disabled = zoom<=.75;
  $("zoom-in").disabled = zoom>=1.5;
  if (previous.relation || previous.paper) {
    const match = [...root.querySelectorAll(".chart-edge, .chart-node")].find(node => previous.relation ?
      node.dataset.relation === previous.relation : node.dataset.paper === previous.paper &&
      node.dataset.method === previous.method && node.dataset.forRelation === previous.forRelation);
    match?.focus({preventScroll:true});
  }
}

function enableResearchPan(viewport, root) {
  if (viewport.dataset.navigation) return;
  viewport.dataset.navigation = "true";
  let drag = null;
  root.addEventListener("pointerdown", event => {
    if (event.pointerType === "touch" || event.button !== 0 ||
        event.target.closest(".chart-edge, .chart-node") ||
        viewport.scrollWidth <= viewport.clientWidth + 1) return;
    drag = {x:event.clientX, left:viewport.scrollLeft};
    root.setPointerCapture(event.pointerId);
    root.focus({preventScroll:true});
    event.preventDefault();
  });
  root.addEventListener("pointermove",event => {
    if (drag) viewport.scrollLeft = drag.left+drag.x-event.clientX;
  });
  root.addEventListener("lostpointercapture",() => { drag = null; });
  root.addEventListener("keydown",event => {
    if (viewport.scrollWidth <= viewport.clientWidth + 1 || event.altKey || event.metaKey || event.ctrlKey) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      viewport.scrollBy(event.key === "ArrowLeft" ? -48 : 48,0);
    }
  });
}

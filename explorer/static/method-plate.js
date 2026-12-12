"use strict";

// Printed method names are the landmarks. A stroke always starts at the method
// which makes the claim and ends at the method named as its predecessor.
function renderMethodPlate(layer, components, methods, edges, {x = 0, y = 0, width, preview}) {
  if (!components.length || !width) return 0;
  const narrow = width < 570 || components.some(c => c.columns.length > Math.floor(width / 148));
  const pad = narrow ? 13 : Math.max(21, Math.min(36, width * .038));
  const title = svg("g", {class:"chart-section mp-heading", "aria-hidden":"true"});
  layer.append(title);
  const heading = svgText(title, x + pad, y + 21, messages.lineageLabel, "chart-section-name");
  const guide = narrow ? messages.lineageOrderVertical : messages.lineageOrder;
  const titleEnd = x + pad + heading.getComputedTextLength();
  const guidance = svgText(title, titleEnd + 15, y + 21, guide, "mp-guidance");
  const wrapGuide = guidance.getComputedTextLength() > x + width - pad - titleEnd - 15;
  if (wrapGuide) {
    guidance.setAttribute("x", x + pad);
    guidance.setAttribute("y", y + 39);
  }
  let top = y + (wrapGuide ? 51 : 37);
  const measure = svg("text", {visibility:"hidden", "aria-hidden":"true"});
  measure.style.pointerEvents = "none";
  layer.append(measure);
  const fit = (string, style, limit) => researchTextLines(measure, string, style, limit);
  for (const [i, component] of components.entries()) {
    if (i) {
      layer.append(svg("path", {class:"mp-component-rule", d:`M${x + pad} ${top + 8} h${width - 2*pad}`}));
      top += 21;
    }
    const ids = new Set(component.nodes.map(node => node.id));
    const ties = edges.filter(e => ids.has(e.relation.sourceMethodId));
    const entries = new Map();
    const columns = component.columns.length;
    const arrivals = new Map();
    for (const {relation} of ties)
      arrivals.set(relation.targetMethodId,(arrivals.get(relation.targetMethodId) || 0)+1);
    const margin = narrow ? Math.min(width*.38,Math.max(62, 26+Math.max(...arrivals.values())*10.5, width*.22)) : pad;
    const textWidth = narrow ? width - margin - pad - 22 : Math.min(235, Math.max(102, (width - 2*pad) / columns * .68));
    const sizes = narrow ? {name:22, method:18} : {name:21, method:16};
    for (const node of component.nodes) {
      const name = node.paper.name || node.name;
      let method = node.name;
      if (method.toLowerCase().startsWith(name.toLowerCase())) {
        const rest = method.slice(name.length);
        if (!rest || /^[\s:：—–·-]/u.test(rest)) method = rest.replace(/^[\s:：—–·-]+/u,"");
      }
      const names = fit(name, "mp-name", textWidth);
      const detail = method ? fit(method, "mp-method", textWidth) : [];
      const outgoing = ties.filter(e => e.relation.sourceMethodId === node.id);
      if (narrow) outgoing.sort((a,b)=>{
        const ra=a.relation, rb=b.relation;
        const ta=methods.get(ra.targetMethodId), tb=methods.get(rb.targetMethodId);
        return Math.abs(node.column-ta.column)-Math.abs(node.column-tb.column) ||
          tb.paper.date.localeCompare(ta.paper.date) || ta.id.localeCompare(tb.id) ||
          ra.kind.localeCompare(rb.kind) || ra.id.localeCompare(rb.id);
      });
      const block = 15 + names.length*sizes.name + detail.length*sizes.method;
      const year = node.paper.date?.slice(0,4) || "";
      const meta = [year, node.paper.id === state.paper && messages.hierarchyCurrent].filter(Boolean).join("  ·  ");
      let inkWidth = 0;
      for (const [style, lines] of [["mp-name",names],["mp-method",detail],["mp-year",[meta]]]) {
        measure.setAttribute("class",style);
        for (const line of lines) {
          measure.textContent = line;
          inkWidth = Math.max(inkWidth,measure.getComputedTextLength());
        }
      }
      entries.set(node.id, {node, names, detail, meta, outgoing, inkWidth, block});
    }
    let bottom;
    if (narrow) {
      let row = top + 10;
      for (const column of component.columns) for (const node of column) {
        const entry = entries.get(node.id);
        entry.x = x + margin + Math.min(12, node.column*5);
        entry.y = row + 20;
        const left = entry.x + 9;
        entry.noteTop = row + entry.block + 5;
        let noteY = entry.noteTop;
        entry.notes = [];
        for (const edge of entry.outgoing) {
          const target = methods.get(edge.relation.targetMethodId);
          const verb = methodPlateVerb(edge.relation.kind);
          const caption = verb + " " + (target.paper.methods.length > 1 ? target.name : target.paper.name);
          const lines = fit(caption, "mp-mobile-note", x+width-pad-left-7);
          entry.notes.push({edge,lines,x:left,y:noteY+12});
          noteY += Math.max(23,lines.length*15+7);
        }
        row = noteY + 18;
      }
      bottom = row - 6;
    } else {
      const maxText = Math.max(...[...entries.values()].map(e => e.block));
      const rowStep = maxText + 53;
      const maxRows = Math.max(...component.columns.map(col => col.length));
      const lastWidth = Math.max(...component.columns.at(-1).map(n => entries.get(n.id).inkWidth));
      const reach = width - pad*2 - lastWidth - 7;
      let lowest = top;
      component.columns.forEach((col, depth) => col.forEach((node, row) => {
        const entry = entries.get(node.id);
        const ratio = columns > 1 ? depth/(columns-1) : .5;
        const drift = maxRows === 1 ? (columns > 2 ? (depth === 0 ? 26 : depth === columns-1 ? 15 : 0) : depth === 0 ? 19 : 0) : 0;
        entry.x = x + pad + 2 + reach * ratio;
        entry.y = top + maxText + 11 + drift + (row + (maxRows-col.length)/2)*rowStep;
        lowest = Math.max(lowest, entry.y);
      }));
      bottom = lowest + 28;
    }

    const routes = methodPlateRoutes(ties, entries, narrow, x, margin);
    const lowerEdge = Math.max(...[...entries.values()].map(e => e.y));
    const painted = [];
    for (const route of routes) {
      const {edge,idx,family} = route;
      const path = methodPlateCurve(route,narrow,lowerEdge);
      const g = researchEdge(layer, edge, path, "method", preview);
      g.classList.add("mp-edge");
      painted.push({g, edge, idx, family});
      if (narrow) {
        const note = route.note;
        g.append(svg("circle", {class:"mp-note-ink",cx:route.start.x,cy:route.start.y,r:1.5}));
        const noteText = methodPlateText(g, note.x+11, note.y, note.lines, "mp-mobile-note", 15);
        const bounds = noteText.getBBox();
        g.append(svg("rect", {x:note.x, y:bounds.y-4, width:bounds.width+13, height:Math.max(23,bounds.height+6), class:"mp-note-hit"}));
      } else {
        const box = g.querySelector(".chart-trace").getBBox();
        bottom = Math.max(bottom,box.y+box.height+24);
      }
    }
    if (narrow) methodPlateUnderpasses(layer,painted);
    else methodPlateLabels(painted, entries, x+pad, x+width-pad, top);
    for (const entry of entries.values()) {
      const {node} = entry, current = node.paper.id === state.paper;
      const g = svg("g",{class:"graph-node chart-node mp-node", "data-paper":node.paper.id, "data-method":node.id,
        "data-level":"method", "data-focus":current, "aria-current":current,
        transform:`translate(${entry.x} ${entry.y})`});
      layer.append(g);
      titleFor(g, [messages.method,node.name,node.paper.name].join(" · "), () => openAtlasMethod(node.paper.id,node.id));
      const textX = narrow ? 9 : -2;
      const startY = narrow ? -11 : -entry.block + 3;
      let cursor = startY;
      if (entry.meta) svgText(g, textX, cursor, entry.meta, "mp-year");
      cursor += sizes.name;
      methodPlateText(g, textX, cursor, entry.names, "mp-name chart-name", sizes.name);
      cursor += (entry.names.length-1)*sizes.name + sizes.method;
      if (entry.detail.length) methodPlateText(g, textX, cursor, entry.detail, "mp-method chart-method-name", sizes.method);

      methodPlateFork(g,entry,narrow);
      const blockEnd = Math.max(4,cursor+(entry.detail.length-1)*sizes.method+3);
      g.insertBefore(svg("rect", {x:narrow ? -7 : -5, y:startY-11, width:entry.inkWidth+(narrow ? 20 : 10),
        height:blockEnd-startY+14,class:"mp-node-hit"}),g.firstChild);
    }
    top = bottom;
  }
  measure.remove();
  return Math.ceil(top - y + 4);
}

function methodPlateRoutes(ties, entries, narrow, gutterLeft, gutterWidth) {
  const families = new Map();
  for (const edge of ties) {
    const r = edge.relation, k = pairKey(r.sourceMethodId,r.targetMethodId);
    if (!families.has(k)) families.set(k,[]);
    families.get(k).push(edge);
  }
  for (const family of families.values())
    family.sort((a,b)=>a.relation.kind.localeCompare(b.relation.kind) || a.relation.id.localeCompare(b.relation.id));
  for (const e of entries.values()) e.forks = {left:[],right:[]};
  const routes = ties.map(edge => {
    const r = edge.relation, from = entries.get(r.sourceMethodId), to = entries.get(r.targetMethodId);
    const family = families.get(pairKey(r.sourceMethodId,r.targetMethodId)), idx = family.indexOf(edge);
    const skip = Math.abs(from.node.column-to.node.column)>1;
    const bow = skip ? 1000 : family.length>1 ? (idx===0 ? -24 : 24+(idx-1)*14) : 5;
    const run = Math.max(1,Math.abs(to.x-from.x));
    const inclination = Math.atan2(to.y-from.y,run);
    const pull = skip ? .37 : family.length===1 ? .10 : 0;
    const start = {order:to.y-from.y+bow, angle:inclination+pull};
    const end = {order:from.y-to.y+bow, angle:-inclination+pull};
    const note = narrow ? from.notes.find(n=>n.edge===edge) : null;
    if (narrow) {
      // The verb is part of its source entry, so its own line can start here.
      // Longer returns arrive above shorter ones to keep nested arcs apart.
      Object.assign(start,{x:note.x+4,y:note.y-4,ux:-1,uy:-.13});
      end.order = to.y-start.y-(idx*.01);
      to.forks.left.push(end);
    } else {
      const right = to.x>from.x;
      from.forks[right ? "right" : "left"].push(start);
      to.forks[right ? "left" : "right"].push(end);
    }
    return {edge,from,to,start,end,note,family,idx,skip};
  });
  let maxRadius = 0;
  for (const e of entries.values()) for (const [side,ports] of Object.entries(e.forks)) {
    if (!ports.length) continue;
    ports.sort((a,b)=>a.order-b.order);
    const sign = side==="left" ? -1 : 1;
    const rootX = e.x+(narrow ? 0 : sign<0 ? -2 : e.inkWidth+3);
    const rootY = e.y+(narrow ? 0 : 2);
    const center = (ports.length-1)/2;
    // Each pen tip aims at the same small point on a shallow fan. Equal chord
    // lengths give neighbouring arrowheads the same clearance near its ends.
    const angle = Math.min(1.15,.44*center);
    const radius = ports.length===1 ? 5 : 8.0/(2*Math.sin(angle/(ports.length-1)));
    const tilt = narrow ? 0 : Math.max(-.55,Math.min(.55,ports.reduce((sum,p)=>sum+p.angle,0)/ports.length));
    maxRadius = Math.max(maxRadius,radius);
    ports.forEach((port,i)=>{
      const phi = tilt+(center ? (i-center)*angle/center : 0);
      const ux = sign*Math.cos(phi), uy = Math.sin(phi);
      Object.assign(port,{x:rootX+radius*ux,y:rootY+radius*uy,ux,uy,rootX,rootY});
    });
  }
  if (narrow) {
    const lanes = [];
    // Disjoint intervals can reuse a position in the margin. Overlapping
    // returns get separate crests; the largest, outer arc wraps the others.
    const ordered = [...routes].sort((a,b)=>Math.abs(a.start.y-a.end.y)-Math.abs(b.start.y-b.end.y));
    for (const route of ordered) {
      const top = Math.min(route.start.y,route.end.y), bottom = Math.max(route.start.y,route.end.y);
      let i = lanes.findIndex(rows=>rows.every(row=>bottom < row.top-4 || top > row.bottom+4));
      if (i<0) { i=lanes.length; lanes.push([]); }
      lanes[i].push({top,bottom}); route.lane=i;
    }
    const inner = gutterLeft+gutterWidth-Math.max(24,maxRadius+8);
    const step = Math.min(16,(inner-gutterLeft-7)/Math.max(1,lanes.length-1));
    for (const route of routes) route.crestX=inner-route.lane*step;
  }
  return routes;
}

// Every route leaves and enters along its method fan. A long return has two
// Béziers with a common tangent at its crest, clear of intermediate names.
function methodPlateCurve(route, narrow, lowerEdge) {
  const {start:a,end:b,idx,skip} = route;
  const dx = b.x-a.x, dy = b.y-a.y;
  const length = Math.hypot(dx,dy) || 1;
  let crestX, crestY, tx, ty, armA, armB, middle;
  if (narrow) {
    crestX = route.crestX;
    crestY = a.y + dy*(.46 + Math.min(.07,route.lane*.017));
    tx=0; ty=Math.sign(dy)||-1;
    armA=Math.max(7,Math.abs(a.x-crestX)*.65);
    armB=Math.max(8,Math.abs(b.x-crestX)*.68);
    middle=Math.abs(dy)*.25;
  } else {
    const isReturn = skip || route.from.node.column === route.to.node.column;
    if (!isReturn) {
      // Corresponding rays on the two fans already encode the assertion order.
      // A single unbroken bow between their tangents keeps neighbouring families
      // in the same order across the span of a multi-branch lineage.
      const arm = Math.max(8,Math.min(126,length*.37));
      return `M${a.x} ${a.y} C${a.x+a.ux*arm} ${a.y+a.uy*arm} ${b.x+b.ux*arm} ${b.y+b.uy*arm} ${b.x} ${b.y}`;
    }
    // A cross-generation reference sweeps below all intervening entries.
    crestX=a.x+dx*.48;
    crestY=lowerEdge+Math.min(80,Math.max(43,Math.abs(dx)*.10))+idx*11;
    tx=Math.sign(dx)||-1; ty=0;
    armA=armB=Math.min(74,Math.max(8,Math.abs(dx)*.22));
    middle=Math.max(8,Math.abs(dx)*.18);
  }
  return `M${a.x} ${a.y} C${a.x+a.ux*armA} ${a.y+a.uy*armA} ${crestX-tx*middle} ${crestY-ty*middle} ${crestX} ${crestY}
    C${crestX+tx*middle} ${crestY+ty*middle} ${b.x+b.ux*armB} ${b.y+b.uy*armB} ${b.x} ${b.y}`;
}

let methodPlateMaskId = 0;

// An intermediate method may receive a later return above its own outgoing
// notes. Their endpoint order interleaves along the margin. Leave a small
// interruption on just one ink stroke at each such crossing; the hit path
// stays continuous, as do the arrows and the route back to the evidence.
function methodPlateUnderpasses(layer, edges) {
  const curves = edges.map(({g,edge})=>{
    const path=g.querySelector(".chart-trace"), len=path.getTotalLength();
    const n=Math.max(1,Math.ceil(len/5));
    return {g,edge,box:path.getBBox(),points:Array.from({length:n+1},(_,i)=>path.getPointAtLength(i*len/n)),cuts:[]};
  });
  const crossing = (a,b,c,d) => {
    const abx=b.x-a.x, aby=b.y-a.y, cdx=d.x-c.x, cdy=d.y-c.y;
    const determinant=abx*cdy-aby*cdx;
    if (Math.abs(determinant)<.001) return null;
    const t=((c.x-a.x)*cdy-(c.y-a.y)*cdx)/determinant;
    const u=((c.x-a.x)*aby-(c.y-a.y)*abx)/determinant;
    return t>=0 && t<1 && u>=0 && u<1 ? {x:a.x+t*abx,y:a.y+t*aby} : null;
  };
  for (const [i,a] of curves.entries()) for (const b of curves.slice(i+1)) {
    if (a.box.y+a.box.height<b.box.y || b.box.y+b.box.height<a.box.y) continue;
    const under = a.edge.relation.kind==="MODIFIES" && b.edge.relation.kind!=="MODIFIES" ? b : a;
    for (let j=1;j<a.points.length-2;j++) for (let k=1;k<b.points.length-2;k++) {
      const p=crossing(a.points[j],a.points[j+1],b.points[k],b.points[k+1]);
      if (p) under.cuts.push(p);
    }
  }
  const affected = curves.filter(curve=>curve.cuts.length);
  if (!affected.length) return;
  const defs=svg("defs");
  layer.append(defs);
  for (const {g,box,cuts} of affected) {
    const id="method-ink-cut-"+(++methodPlateMaskId);
    const bounds={x:box.x-5,y:box.y-5,width:box.width+10,height:box.height+10};
    const mask=svg("mask",{id,maskUnits:"userSpaceOnUse",...bounds});
    mask.append(svg("rect",{...bounds,fill:"white"}));
    cuts.forEach(p=>mask.append(svg("circle",{cx:p.x,cy:p.y,r:3.15,fill:"black"})));
    defs.append(mask);
    for (const ink of g.querySelectorAll(".chart-trace,.chart-pen")) ink.setAttribute("mask",`url(#${id})`);
  }
}

function methodPlateFork(group, entry, narrow) {
  for (const ports of Object.values(entry.forks)) {
    if (!ports.length) continue;
    const {rootX,rootY}=ports[0], cx=rootX-entry.x, cy=rootY-entry.y;
    for (const p of ports) {
      const x=p.x-entry.x,y=p.y-entry.y;
      // The short hairline continues the arrival tangent, then contracts into
      // a single point, leaving each individual arrowhead legible outside it.
      group.append(svg("path",{class:"mp-fork-hair",d:`M${x} ${y} Q${cx+p.ux*2} ${cy+p.uy*1.4} ${cx} ${cy}`}));
    }
    group.append(svg("circle",{cx,cy,r:narrow ? 1.8 : 1.65,class:"mp-point"}));
  }
}

function methodPlateVerb(kind) {
  return kind === "MODIFIES" ? messages.modifies : messages.builds;
}

function methodPlateText(g, x, y, lines, style, leading) {
  const t = svg("text", {x,y,class:style});
  lines.forEach((text, i) => {
    const line = svg("tspan", {x,dy:i ? leading : 0});
    line.textContent = text; t.append(line);
  });
  g.append(t);
  return t;
}

function methodPlateLabels(painted, entries, left, right, top) {
  const occupied = [...entries.values()].map(e => ({x:e.x-7,y:e.y-e.block-9,width:e.inkWidth+11,height:e.block+16}));
  const overlap = (a,b) => {
    const w = Math.min(a.x+a.width,b.x+b.width)-Math.max(a.x,b.x);
    const h = Math.min(a.y+a.height,b.y+b.height)-Math.max(a.y,b.y);
    return w>0 && h>0 ? w*h : 0;
  };
  const traces = painted.map(({g}) => {
    const path = g.querySelector(".chart-trace"), length = path.getTotalLength();
    const count = Math.max(1, Math.ceil(length/4));
    return {g,path,length,samples:Array.from({length:count+1},(_,i)=>path.getPointAtLength(i*length/count))};
  });
  for (const [i,{g,edge,idx,family}] of painted.entries()) {
    const {path,length} = traces[i];
    const label = svgText(g,0,0,methodPlateVerb(edge.relation.kind),"mp-tie-label");
    const size = label.getBBox();
    let best;
    const preferred = family.length > 1 && idx === 0 ? -1 : 1;
    for (const side of [preferred,-preferred]) for (const t of [.5,.40,.61,.30,.71,.21,.80,.86]) for (const offset of [0,3,6]) {
      const p = path.getPointAtLength(t*length);
      const tx = p.x, ty = p.y+(side===1 ? 13+offset : -5-offset);
      const box = {x:tx+size.x-2,y:ty+size.y-1,width:size.width+4,height:size.height+2};
      const cover = occupied.reduce((sum,b)=>sum+overlap(box,b),0);
      const outside = box.x<left || box.x+box.width>right || box.y<top ? 10000 : 0;
      let ink = 0;
      for (const trace of traces) {
        const pad = trace.g === g ? 1 : 4;
        for (const v of trace.samples) {
          if (v.x >= box.x-pad && v.x <= box.x+box.width+pad &&
            v.y >= box.y-pad && v.y <= box.y+box.height+pad) ink += trace.g===g ? 7 : 18;
        }
      }
      const score = outside+cover*16+ink+offset*2+Math.abs(t-.5)*35+(side===preferred ? 0 : 8);
      if (!best || score < best.score) best = {tx,ty,box,score};
    }
    label.setAttribute("x",best.tx); label.setAttribute("y",best.ty);
    occupied.push(best.box);
    g.append(svg("rect", {x:best.box.x-3,y:best.box.y-3,width:best.box.width+6,height:best.box.height+6,class:"mp-note-hit"}));
  }
}

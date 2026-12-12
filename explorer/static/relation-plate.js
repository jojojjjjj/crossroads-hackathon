"use strict";

// A shared mechanism can join several papers. Each arm still represents one
// evidence record. Directed arms always originate at their recorded source.
function paperPlateFamilies(edges) {
  const directed = new Map(), mechanisms = new Map();
  for (const edge of edges) {
    const r = edge.relation;
    if (r.kind === "SHARED") {
      const key = r.mechanism || r.id;
      if (!mechanisms.has(key)) mechanisms.set(key, []);
      mechanisms.get(key).push(edge);
    } else {
      const key = JSON.stringify([r.kind, r.source]);
      if (!directed.has(key)) directed.set(key, {owner:r.source, kind:r.kind, entries:[]});
      directed.get(key).entries.push(edge);
    }
  }
  const families = [...directed.values()];
  for (const group of mechanisms.values()) {
    let remaining = group;
    while (remaining.length) {
      const degree = new Map();
      for (const {relation:r} of remaining) {
        for (const id of new Set([r.source,r.target])) degree.set(id, (degree.get(id) || 0) + 1);
      }
      const owner = degree.has(state.paper) ? state.paper : [...degree]
        .sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
      const entries = [], rest = [];
      for (const edge of remaining) {
        const r = edge.relation;
        (r.source === owner || r.target === owner ? entries : rest).push(edge);
      }
      const partner = r => state.papers.get(r.source === owner ? r.target : r.source);
      entries.sort(({relation:a},{relation:b}) => {
        const pa = partner(a), pb = partner(b);
        return (pa.date || "9999").localeCompare(pb.date || "9999") ||
          pa.name.localeCompare(pb.name,messages.lang) || pa.id.localeCompare(pb.id) || a.id.localeCompare(b.id);
      });
      families.push({owner, kind:"SHARED", mechanism:entries[0].relation.mechanism, entries});
      remaining = rest;
    }
  }
  return families;
}

function paperPlateByline(paper) {
  const author = paper.authors?.[0] || "";
  const [last, first] = author.split(", ");
  const name = first ? first + " " + last : author;
  return [name,paper.date?.slice(0,4)].filter(Boolean).join(" · ");
}

function paperPlatePaper(layer, paper, book, x, y, width, owner, relationId) {
  const focused = paper.id === state.paper;
  const g = svg("g", {class:"graph-node chart-node rp-paper", "data-level":"paper",
    "data-paper":paper.id, "data-owner":owner, "data-focus":focused, "aria-current":focused});
  if (relationId) g.dataset.forRelation = relationId;
  titleFor(g, message(focused ? "currentFocus" : "setFocus", {name:paper.title}), () => {
    if (!focused) { focusPaper(paper.id); return; }
    state.tab = "paper";
    drawInspector();
    showEvidence();
  });
  layer.append(g);
  g.append(svg("rect", {x:x-2,y:y-15,width:Math.min(width,Math.max(44,book.inkWidth+5))+2,height:Math.max(32, book.height+1), class:"rp-node-hit"}));
  book.names.forEach((line,i) => svgText(g,x,y+i*book.lead,line,book.cls));
  const afterName = y + (book.names.length-1)*book.lead;
  book.byline.forEach((line,i) => svgText(g,x,afterName+15+i*13,line,"rp-byline"));
  book.title.forEach((line,i) => svgText(g,x,afterName+book.byline.length*13+18+i*15,line,"rp-book-title"));
}

function paperPlateWitness(relation) {
  const n = new Set(relation.evidence.map(e => e.id)).size;
  return n === 1 ? messages.oneWitness : message("witnessCount",{n});
}

// Clip the generous pointer stroke to the separated part of a fork. The
// printed line stays continuous through the shared source of every branch.
function paperPlateCurve(start, handleA, handleB, end, cut) {
  const between = (a,b) => a.map((value,i) => value+(b[i]-value)*cut);
  const a = between(start,handleA), b = between(handleA,handleB), c = between(handleB,end);
  const split = between(b,c);
  return {
    path:`M${start} C${handleA} ${handleB} ${end}`,
    hitPath:`M${between(between(a,b),split)} C${split} ${c} ${end}`,
  };
}

function paperPlateArm(group, edge, geometry, owner, partner, preview) {
  const r = edge.relation;
  const g = researchEdge(group,edge,geometry.path,"paper",preview);
  g.classList.add("rp-edge");
  Object.assign(g.dataset,{source:r.source,target:r.target,owner,partner});
  if (geometry.hitPath) {
    g.classList.add("rp-branch");
    g.querySelector(".chart-hit").setAttribute("d",geometry.hitPath);
  }
  const {left,right,y} = geometry.hit;
  g.append(svg("rect",{x:left,y:y-13,width:right-left,height:27,class:"rp-edge-hit"}));
  return g;
}

function paperPlateFootnote(edgeNode, text, right, baseline) {
  const hit = svg("rect", {class:"rp-note-hit","data-open-evidence":"",x:right-53,y:baseline-22,width:55,height:39});
  edgeNode.append(hit);
  const label = svgText(edgeNode,right,baseline,text,"rp-verb");
  label.dataset.openEvidence = "";
  const w = Math.max(44,label.getComputedTextLength()+7);
  hit.setAttribute("x",right-w+2);
  hit.setAttribute("width",w);
}

function renderRelationPlate(layer, edges, {x = 0, y = 0, width, preview}) {
  if (!edges.length || !width) return 0;
  const pad = width < 490 ? 13 : Math.max(20,Math.min(36,width*.038));
  const left = x + pad, right = x + width - pad, inner = right - left;
  const root = svg("g", {class:"relation-plate"});
  layer.append(root);
  const heading = svg("g", {class:"chart-section rp-heading", "aria-hidden":"true"});
  root.append(heading);
  const title = svgText(heading,left,y+21,messages.paperRoutesLabel,"chart-section-name");
  svgText(heading,left+title.getComputedTextLength()+15,y+21,
    edges.length === 1 ? messages.oneRelation : message("groupSize",{n:edges.length}),"rp-heading-count");
  const measure = svg("text",{visibility:"hidden","aria-hidden":"true"});
  root.append(measure);
  const wrap = (value,cls,limit) => researchTextLines(measure,value,cls,limit);
  const textWidth = (value,cls) => {
    measure.setAttribute("class",cls);
    measure.textContent = value;
    return measure.getComputedTextLength();
  };
  const book = (paper,available,owner,fullTitle = false) => {
    const cls = owner ? "rp-name rp-owner-name" : "rp-name", lead = owner ? 21 : 18;
    const names = wrap(paper.name,cls,available);
    const byline = wrap(paperPlateByline(paper),"rp-byline",available);
    let subtitle = fullTitle ? paper.title : "";
    if (subtitle.startsWith(paper.name)) subtitle = subtitle.slice(paper.name.length).replace(/^[\s:：—–-]+/u,"");
    const title = wrap(subtitle,"rp-book-title",available);
    const inkWidth = Math.max(...names.map(line => textWidth(line,cls)),
      ...byline.map(line => textWidth(line,"rp-byline")), ...title.map(line => textWidth(line,"rp-book-title")));
    return {names,byline,title,cls,lead,inkWidth,height:names.length*lead+byline.length*13+title.length*15+(title.length ? 4 : 0)};
  };

  function drawFamily(family, start, end, top, inMargin) {
    const span = end-start;
    const group = svg("g",{class:"rp-family","data-kind":family.kind,"data-owner":family.owner});
    root.append(group);
    group.style.setProperty("--family-ink",TYPES[family.kind].color);
    group.append(svg("path",{class:"rp-rule",d:`M${start} ${top} H${end}`}));
    const heading = TYPES[family.kind].label;
    svgText(group,start,top+18,heading,"rp-label");
    let contentTop = top+29;
    if (family.mechanism) {
      const lines = wrap(family.mechanism,"rp-mechanism",span);
      lines.forEach((line,i) => svgText(group,start,contentTop+13+i*19,line,"rp-mechanism"));
      contentTop += 11+lines.length*19;
    }
    const owner = state.papers.get(family.owner);
    if (family.entries.length === 1) {
      const edge = family.entries[0], r = edge.relation;
      const partner = state.papers.get(r.source === owner.id ? r.target : r.source);
      // A solitary citation is a bibliographical pair, read straight across
      // even on a phone. Its scope belongs to the entire assertion.
      const leftWidth = span*.38, arrowRight = start+span*.55;
      const partnerX = arrowRight+10;
      const source = book(owner,leftWidth,true), target = book(partner,end-partnerX,false,inMargin && family.kind === "CITES");
      const nameY = contentTop+16;
      const sourceEnd = Math.max(...source.names.map(line => textWidth(line,source.cls)));
      const from = start+sourceEnd+6;
      const y = nameY-4;
      const arm = paperPlateArm(group,edge,{path:`M${from} ${y} H${arrowRight}`,
        hit:{left:from,right:arrowRight,y}},owner.id,partner.id,preview);
      paperPlateFootnote(arm,paperPlateWitness(r),end,top+18);
      paperPlatePaper(group,owner,source,start,nameY,leftWidth,true,r.id);
      paperPlatePaper(group,partner,target,partnerX,nameY,end-partnerX,false,r.id);
      let bottom = contentTop + Math.max(source.height,target.height) + 8;
      const scope = wrap(r.scope,"rp-scope",span);
      scope.forEach((line,i) => svgText(group,start,bottom+13+i*16,line,"rp-scope"));
      return bottom+scope.length*16+14;
    }

    const stacked = span < 445;
    const ownerWidth = stacked ? span : span*.34-14;
    const ownerBook = book(owner,ownerWidth,true);
    const partnerX = stacked ? start+Math.min(72,Math.max(43,span*.17)) : start+span*.49;
    const noteWidth = Math.max(...family.entries.map(e => textWidth(paperPlateWitness(e.relation),"rp-verb")))+14;
    const available = end-partnerX-noteWidth;
    const rows = family.entries.map(edge => {
      const r = edge.relation, partner = state.papers.get(r.source === owner.id ? r.target : r.source);
      const reference = book(partner,available,false);
      const scope = wrap(r.scope,"rp-scope",available);
      return {edge,partner,reference,scope,height:Math.max(41,reference.height+scope.length*16+9)};
    });
    let rowTop = contentTop + (stacked ? ownerBook.height+11 : 0);
    rows.forEach(row => { row.y = rowTop+14; rowTop += row.height; });
    const first = rows[0].y, last = rows.at(-1).y;
    const ownerY = stacked ? contentTop+15 : Math.max(contentTop+15,(first+last)/2+4);
    const ownerAnchor = stacked ? ownerY+ownerBook.height-11 : ownerY-4;
    const tip = partnerX-9;
    if (stacked) {
      // The stem bows gently down the margin. Each twig leaves tangentially at
      // its own row, so a tall family never becomes a bundle of crossed lines.
      const lift = Math.min(24,(first-ownerAnchor)*.72);
      const endY = last-lift, height = endY-ownerAnchor;
      const rootX = start+11, controlX = start+1, endX = start+9;
      group.append(svg("path",{class:"rp-spine",
        d:`M${rootX} ${ownerAnchor} Q${controlX} ${(ownerAnchor+endY)/2} ${endX} ${endY}`}));
      for (const row of rows) {
        const forkY = row.y-lift, t = (forkY-ownerAnchor)/height, f = 1-t;
        const forkX = f*f*rootX + 2*f*t*controlX + t*t*endX;
        const slope = (2*f*(controlX-rootX) + 2*t*(endX-controlX))/height;
        const bend = lift*.75;
        row.arm = paperPlateCurve([forkX,forkY],[forkX+slope*bend,forkY+bend],
          [tip-(tip-forkX)*.52,row.y],[tip,row.y],.28);
        row.arm.hit = {left:tip-Math.min(13,(tip-forkX)*.4),right:tip,y:row.y};
      }
    } else {
      const afterName = start+Math.max(...ownerBook.names.map(line => textWidth(line,ownerBook.cls)))+8;
      const fork = Math.min(tip-16,afterName+Math.min(56,(tip-afterName)*.26));
      group.append(svg("path",{class:"rp-spine",d:`M${afterName} ${ownerAnchor} H${fork}`}));
      const reach = tip-fork, radius = Math.max(1,(last-first)/2);
      for (const row of rows) {
        const spread = Math.min(1,Math.abs(row.y-ownerAnchor)/radius);
        row.arm = paperPlateCurve([fork,ownerAnchor],[fork+reach*(.34+.10*spread),ownerAnchor],
          [tip-reach*(.38+.05*spread),row.y],[tip,row.y],.40);
        row.arm.hit = {left:tip-reach*.17,right:tip,y:row.y};
      }
    }
    paperPlatePaper(group,owner,ownerBook,start,ownerY,ownerWidth,true);
    for (const row of rows) {
      const r = row.edge.relation;
      const arm = paperPlateArm(group,row.edge,row.arm,owner.id,row.partner.id,preview);
      paperPlateFootnote(arm,paperPlateWitness(r),end,row.y+4);
      paperPlatePaper(group,row.partner,row.reference,partnerX,row.y+4,available,false,r.id);
      row.scope.forEach((line,i) => svgText(group,partnerX,row.y+row.reference.height+4+i*16,line,"rp-scope"));
    }
    return Math.max(rowTop,ownerY+ownerBook.height-12)+5;
  }

  const families = paperPlateFamilies(edges);
  const fans = families.filter(f => f.kind === "SHARED" && f.entries.length > 1);
  const notes = families.filter(f => !fans.includes(f));
  const sideBySide = width >= 900 && fans.length > 0 && notes.length > 0 &&
    notes.reduce((total,f) => total+f.entries.length,0) <= fans.reduce((total,f) => total+f.entries.length,0);
  const top = y+35;
  let bottom = top;
  if (sideBySide) {
    root.dataset.layout = "figure-and-note";
    const split = left+inner*.60, gutter = Math.min(57,inner*.055);
    for (const f of fans) bottom = drawFamily(f,left,split,bottom,false);
    let margin = top;
    for (const f of notes) margin = drawFamily(f,split+gutter,right,margin,true);
    bottom = Math.max(bottom,margin);
  } else {
    root.dataset.layout = width < 490 ? "stacked" : "facing";
    for (const f of [...fans,...notes]) bottom = drawFamily(f,left,right,bottom,false);
  }
  measure.remove();
  return bottom-y;
}

"use strict";

function paperOpening(paper) {
  const head = el("header", "lineage-opening");
  const copy = el("div", "lineage-opening-copy");
  const title = el("h1", "lineage-title");
  title.id = "hierarchy-title";
  title.tabIndex = -1;
  const fullTitle = paper.title || paper.name;
  const split = fullTitle.match(/^([^:：]{1,36})([:：]\s*)(.+)$/u);
  if (split) {
    title.append(el("span", "lineage-title-name", split[1]), el("span", "lineage-title-break", split[2]),
      el("span", "lineage-title-sub", split[3]));
  } else title.textContent = fullTitle;
  copy.append(title);

  const authors = paper.authors || [];
  if (authors.length > 4) {
    const byline = el("details", "lineage-byline");
    const summary = el("summary", "", authors.slice(0, 2).join(" · ") + " · ");
    summary.append(el("span", "", message("authorsCount", {n: authors.length})));
    byline.append(summary, el("p", "", authors.slice(2).join(" · ")));
    copy.append(byline);
  } else if (authors.length) copy.append(el("p", "lineage-byline", authors.join(" · ")));

  const imprint = el("div", "lineage-imprint");
  const proceedings = paper.id.startsWith("proceedings:");
  if (paper.date) {
    const time = el("time", "", paper.date);
    time.dateTime = paper.date;
    const dateLine = el("span");
    if (proceedings) dateLine.append(messages.catalogDate + " ");
    dateLine.append(time);
    imprint.append(dateLine);
  }
  const identifier = proceedings ? "" : paper.id.replace(/^arxiv:/i, "arXiv ");
  const imprintText = [identifier, paper.version].filter(Boolean).join(" · ");
  if (paper.url) {
    const link = sourceLink(paper.url, messages.openPaper);
    link.replaceChildren(imprintText || messages.openPaper);
    link.title = messages.openPaper;
    imprint.append(link);
  } else if (imprintText) imprint.append(el("span", "", imprintText));
  head.append(copy, imprint);
  return head;
}

function renderPaperHierarchy(container, paper, {onCategory, onPaper, onRelation}) {
  const topics = paper.topicPath;
  const topicKeys = topics.map(topic => topic.key);
  const peers = [...state.papers.values()]
    .filter(item => {
      if (item.id === paper.id || item.branchKey !== paper.branchKey) return false;
      const otherTopics = item.topicPath;
      return otherTopics.length === topicKeys.length && otherTopics.every((topic, i) => topic.key === topicKeys[i]);
    })
    .sort((a, b) => b.date.localeCompare(a.date) || a.name.localeCompare(b.name, messages.lang));
  const chart = el("article", "paper-lineage");
  const methods = paper.methods || [];
  const layout = !methods.length ? "catalogue-record" : methods.length > 1 ? "method-register"
    : peers.length ? "single-method" : "solitary-study";
  chart.dataset.layout = layout;
  chart.dataset.peers = peers.length;
  const toneFor = keys => atlasTopicTone(paper.branchKey, keys);
  chart.style.setProperty("--lineage-tone", toneFor(topicKeys));
  const blocks = el("div", "paper-blocks");
  const parents = el("div", "paper-category-blocks");
  const family = el("div", "paper-peer-blocks");
  const children = el("div", "paper-method-blocks");
  const foot = el("div", "lineage-foot");
  const detail = el("section", "lineage-method-detail");
  detail.id = "hierarchy-method-detail";
  detail.hidden = true;
  const section=(label, group, id)=>{
    const box=el("section","paper-block-section");
    box.id=id;
    box.append(el("h2","paper-block-title",label),group);
    return box;
  };
  function node(label, title, kind, action) {
    const result = button("", "lineage-node lineage-" + kind, action);
    result.title = title;
    result.append(el("small", "lineage-label", label), el("strong", "lineage-name", title));
    return result;
  }

  function styleCategory(element, path) {
    element.style.setProperty("--lineage-tone", toneFor(path));
    element.style.setProperty("--lineage-indent", Math.min(path.length, 3) * 8 + "px");
    element.dataset.shape = overviewTopicStyle(paper.branchKey, path).shape;
  }

  const major = node(messages.branch, paper.branch, "category", () => onCategory(paper.branchKey, "", []));
  major.id = "hierarchy-parent-major";
  major.dataset.branch = paper.branchKey;
  major.dataset.subbranch = "";
  major.dataset.topicPath = "[]";
  styleCategory(major, []);
  parents.append(major);
  topics.forEach((topic, index) => {
    const prefix = topicKeys.slice(0, index + 1);
    const origin = topic.origin === "catalog" ? messages.hierarchyOriginCatalog : messages.hierarchyOriginAtlas;
    const label = index ? messages.hierarchySubtopic : origin;
    const ancestor = node(label, topic.label, "category", () => onCategory(paper.branchKey, prefix[0], prefix));
    ancestor.id = index ? "hierarchy-parent-topic-" + prefix.length : "hierarchy-parent-minor";
    ancestor.dataset.branch = paper.branchKey;
    ancestor.dataset.subbranch = prefix[0];
    ancestor.dataset.topicPath = JSON.stringify(prefix);
    ancestor.title = [label, topic.label, ...(index ? [origin] : [])].join(" · ");
    ancestor.setAttribute("aria-label", ancestor.title);
    styleCategory(ancestor, prefix);
    parents.append(ancestor);
  });

  const peerButton = peer => {
    const link = node(messages.hierarchyPeers + (peer.date ? " · " + peer.date.slice(0, 4) : ""),
      peer.name, "peer", () => onPaper(peer.id));
    link.title = peer.title;
    link.setAttribute("aria-label", messages.hierarchyPeers + " · " + peer.title);
    link.dataset.peer = peer.id;
    return link;
  };
  const first = peers[0] && peerButton(peers[0]);
  const second = peers[1] && peerButton(peers[1]);
  if(first)family.append(first);
  if(second)family.append(second);

  const methodButtons = [];
  methods.forEach((method, index) => {
    const count = new Set(method.evidence).size;
    const witnesses = count === 1 ? messages.oneWitness : message("witnessCount", {n: count});
    const methodButton = node(count ? messages.method + " · " + witnesses : messages.method, method.name, "method", () => {
      const opening = methodButton.getAttribute("aria-expanded") !== "true";
      methodButtons.forEach(item => item.setAttribute("aria-expanded", item === methodButton && opening));
      detail.hidden = !opening;
      detail.replaceChildren();
      if (opening) renderHierarchyMethod(detail, paper, method, onRelation);
    });
    methodButton.setAttribute("aria-expanded", "false");
    methodButton.setAttribute("aria-controls", detail.id);
    methodButton.dataset.methodIndex = index;
    children.append(methodButton);
    if(method.operation)methodButton.append(el("span","lineage-method-lead",method.operation));
    methodButtons.push(methodButton);
  });

  if (peers.length > 2) {
    const all = el("details", "lineage-more");
    const summary = el("summary", "", message("hierarchyMorePeers", {n: peers.length - 2}));
    const list = el("div", "lineage-peer-list");
    for (const peer of peers.slice(2)) list.append(peerButton(peer));
    all.append(summary, list);
    family.append(all);
  } else if (!peers.length) family.append(el("p", "lineage-note", messages.hierarchyNoPeers));

  if (paper.findings?.length) {
    const findings=el("section","reader-findings");
    findings.id="paper-findings";
    findings.append(el("h2","paper-block-title",messages.findings));
    const more=el("details","lineage-more");
    more.append(el("summary","",messages.edition==="en"?"More findings":"更多研究结果"));
    paper.findings.forEach((finding,i)=>{
      const item=el("div","lineage-finding");
      item.append(el("p","",finding.claim));expandableWitness(item,finding.evidence);
      (i?more:findings).append(item);
    });
    if(paper.findings.length>1)findings.append(more);
    foot.append(findings);
  }

  const en=messages.edition==="en";
  $("reader-opening").replaceChildren(paperOpening(paper));
  if(children.childElementCount)blocks.append(section(messages.method,children,"paper-method-blocks"),detail);
  chart.append(blocks);
  if(foot.childElementCount)chart.append(foot);
  const classification=el("details","reader-disclosure");classification.id="paper-classification";
  classification.append(el("summary","",en?"Classification and papers on this topic":"研究分类与同主题论文"));
  const taxonomy=el("div","paper-blocks");
  taxonomy.append(section(en?"Classification":"研究分类",parents,"paper-category-blocks"));
  if(family.childElementCount)taxonomy.append(section(messages.hierarchyPeers,family,"paper-peer-blocks"));
  classification.append(taxonomy);chart.append(classification);
  container.replaceChildren(chart);
}

function renderHierarchyMethod(box, paper, method, onRelation) {
  box.append(el("h4", "", method.name), el("p", "lineage-operation", method.operation));
  const facts = el("div", "reader-fields");
  for (const [title, items] of [[messages.conditions, method.conditions], [messages.costs, method.costs]]) {
    if (!items.length) continue;
    const group = el("section"), list = el("ul");
    for (const text of items) list.append(el("li", "", text));
    group.append(el("h6", "", title), list);
    facts.append(group);
  }
  if (facts.childElementCount) box.append(facts);
  expandableWitness(box, method.evidence);

  if (!onRelation) return;
  const related = el("div", "lineage-method-links");
  for (const pair of state.adj.get(paper.id) || []) {
    for (const relation of pair.relations) {
      const isSource = relation.source === paper.id;
      const localMethod = isSource ? relation.sourceMethodId : relation.targetMethodId;
      if (localMethod !== method.id || !["MODIFIES", "BUILDS_ON"].includes(relation.kind) || !relation.evidence.length) continue;
      const link = button(relationDescription(relation), "lineage-relationship", () => onRelation(pair, relation));
      link.dataset.relation = relation.id;
      related.append(link);
    }
  }
  if (related.childElementCount) {
    const more = el("details", "lineage-more");
    more.append(el("summary", "", messages.hierarchyMethodLink + " · " + related.childElementCount), related);
    box.append(more);
  }
}

function directKindLabel(rel,id){
  const kinds = messages.edition==="en" ? {
    MODIFIES:["Refines","Refined by"],BUILDS_ON:["Builds on","Extended by"],
    CITES:["Cites","Cited by"],SHARED:["Shares a mechanism with","Shares a mechanism with"]
  } : {
    MODIFIES:["本文改进","改进本文"],BUILDS_ON:["本文继承","继承本文方法"],
    CITES:["本文引用","引用本文"],SHARED:["共享机制","共享机制"]
  };
  return kinds[rel.kind]?.[Number(rel.source!==id)] || TYPES[rel.kind].label;
}

// Keep the direction of each recorded relationship visible before opening its evidence.
function drawDirectRelations(paper) {
  const host = $("direct-relations");
  const pairs = state.adj.get(paper.id) || [];
  const en = messages.edition === "en";
  const contents = $("paper-sections");
  const jump = (label, destination, prepare) => button(label,"",()=>{
    closeIndex();
    prepare?.();
    const target = $(destination);
    for(let node=target;node;node=node.parentElement)if(node.tagName==="DETAILS")node.open=true;
    if(destination==="inspector")$("reader-record").open=true;
    target.tabIndex = -1;
    target.focus({preventScroll:true});
    target.scrollIntoView({block:"start",behavior:forestMotion.matches ? "instant" : "smooth"});
  });
  contents.replaceChildren(el("h2","",messages.sectionContents),jump(en?"Paper":"本文","hierarchy-title"),jump(en?"Classification":"研究分类","paper-category-blocks"));
  if(paper.methods?.length)contents.append(jump(messages.method,"paper-method-blocks"));
  if(paper.findings?.length)contents.append(jump(messages.findings,"paper-findings"));
  if (pairs.length) contents.append(jump(en ? "Direct links" : "直系关系","direct-relations"),
    jump(messages.evidenceTab,"inspector",()=>{state.tab="evidence";drawInspector();}));
  contents.append(jump(messages.paperTab,"inspector",()=>{state.tab="paper";drawInspector();}));
  host.hidden = !pairs.length;
  host.replaceChildren();
  if (!pairs.length) return;
  const heading = el("header","direct-heading");
  heading.append(el("h2","",en ? "Direct relationships" : "直系研究关系"),
    el("span","",en ? paperQuantity(pairs.length) : pairs.length+" 篇关联论文"));
  const list=el("div","direct-list");
  for (const pair of pairs) {
    const peer=state.papers.get(other(pair,paper.id));
    const row=el("div","direct-row");
    const types=el("div","direct-types");
    for (const rel of pair.relations) {
      const title=relationDescription(rel);
      const tag=button(directKindLabel(rel,paper.id),
        "direct-type",()=>{selectRelation(pair,rel);showEvidence();});
      tag.style.setProperty("--edge-tone",TYPES[rel.kind].color);
      tag.title=title;
      tag.setAttribute("aria-label",title+" · "+messages.readEvidence);
      types.append(tag);
    }
    const name=button(peer.name || peer.title,"direct-paper",()=>focusPaper(peer.id));
    name.title=peer.title;
    name.setAttribute("aria-label",peer.title||peer.name);
    row.append(name,el("small","",peer.date?.slice(0,4) || ""),types);
    list.append(row);
  }
  host.append(heading,list);
  if (pairs.length>3) {
    list.classList.add("short");
    const expand=button("","direct-expand",()=>{
      const closed=list.classList.toggle("short");
      expand.setAttribute("aria-expanded",String(!closed));
      expand.textContent=closed?more:en?"Show less":"收起";
    });
    const more=en?"Show all "+pairs.length+" related papers":"查看全部 "+pairs.length+" 篇关联论文";
    expand.textContent=more;
    expand.setAttribute("aria-expanded","false");
    host.append(expand);
  }
}

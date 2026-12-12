import {reviewNotes} from './review-notes.js';

import {el as element, icon} from "./ui.js";

const PAGE_SIZE = 12;

function button(text, run, className, label = text) {
  const node = element("button", className, text);
  node.type = "button";
  node.setAttribute("aria-label", label);
  node.addEventListener("click", run);
  return node;
}

function select(label, choices, active, change) {
  const wrapper = element("label", "lib-select");
  const control = element("select");
  control.setAttribute("aria-label", label);
  for (const [value, text] of choices) control.add(new Option(text, value));
  control.value = active || "";
  control.addEventListener("change", () => change(control.value));
  wrapper.append(element("span", "", label), control);
  return wrapper;
}

const normalize = value => String(value ?? "").normalize("NFKC").toLowerCase().replace(/[‑–—]/g, "-").replace(/\s+/g, " ").trim();

function identifier(value) {
  const text = normalize(value).replace(/^https?:\/\/(?:www\.)?(?:(?:dx\.)?doi\.org\/|arxiv\.org\/(?:abs|pdf|html)\/|openalex\.org\/)/, "")
    .replace(/^(?:doi|arxiv|openalex):\s*/, "").split(/[?#]/)[0];
  return text.replace(/^(\d{4}\.\d{4,5}|[a-z][a-z.-]*\/\d{7})(?:v\d+)?(?:\.pdf)?$/, "$1");
}

function searchEntry(paper) {
  const titles = [paper.title, paper.originalTitle, paper.name, ...(paper.titleAliases || [])].map(normalize);
  const fields = [...titles, ...(paper.searchAliases || []), ...(paper.authors || []), ...(paper.methodSearch || []),
    paper.branch, paper.branchKey, ...(paper.topicPath || []).map(topic => topic.label), ...(paper.identifiers || []), paper.id];
  return {paper, titles, text: normalize(fields.join(" ")), ids: new Set([paper.id, ...(paper.identifiers || [])].map(identifier))};
}

function searchRank(entry, phrase, words, id) {
  if (!phrase) return 0;
  if (entry.ids.has(id) || entry.titles.includes(phrase)) return 0;
  if (entry.titles.some(title => title.includes(phrase))) return 1;
  return words.every(word => entry.text.includes(word)) ? 2 : -1;
}

function cleanUrl(value) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

export function render(ctx) {
  const {root, world, state, t} = ctx;
  const papers = world.papers;
  const index = papers.map(searchEntry);
  const number = new Intl.NumberFormat(ctx.lang);
  const collator = new Intl.Collator(ctx.lang, {numeric: true, sensitivity: "base"});
  const years = [...new Set(papers.map(paper => paper.date?.slice(0, 4)).filter(year => /^\d{4}$/.test(year)))].sort().reverse();
  const statuses = new Set(papers.map(paper => paper.reviewStatus));
  const domains = world.domains || [];
  const reviewName = value => ({
    reviewed: t("已审读", "Reviewed"),
    catalog_only: t("仅目录", "Catalog only"),
    partial: t("部分审读", "Partially reviewed")
  }[value] || t("审读状态未知", "Review status unknown"));
  const yearOf = paper => paper.date?.slice(0, 4) || "—";
  const details = new Map();
  let matches = [];
  let previewVersion = 0;
  let previewId = null;

  const view = element("section", "lib-view");
  const heading = element("header", "lib-heading");
  heading.append(element("h1", "", t("论文库", "Paper library")));
  const catalogSize = number.format(papers.length);
  const reviewedSize = number.format(world.coverage.reviewed);
  const coverage = t(`收录 ${catalogSize} 篇论文 · ${reviewedSize} 篇已审读`,
    `${catalogSize} papers in the catalog · ${reviewedSize} reviewed`);
  heading.append(element("p", "", world.version ? coverage + " · v" + world.version : coverage));
  const columns = element("div", "lib-columns");
  const filters = element("aside", "lib-filters");
  filters.setAttribute("aria-label", t("筛选论文", "Filter papers"));
  const center = element("section", "lib-center");
  const preview = element("aside", "lib-preview");
  preview.setAttribute("aria-label", t("选中论文预览", "Selected paper preview"));
  const search = element("label", "lib-query");
  search.append(icon("search"));
  const input = element("input");
  input.type = "search";
  input.value = state.q || "";
  input.setAttribute("aria-label", t("检索论文库", "Search the paper library"));
  input.placeholder = t("搜索标题、作者、方法或标识符", "Search titles, authors, methods or identifiers");
  input.addEventListener("input", () => {
    state.q = input.value;
    resetPage();
    updateResults();
    updateFilterReset();
  });
  search.append(input);
  const meta = element("div", "lib-meta");
  const count = element("span", "lib-count");
  count.setAttribute("role", "status");
  const sort = select(t("排序", "Sort"), [
    ["", t("相关度", "Relevance")], ["recent", t("最新发表", "Newest first")], ["title", t("标题", "Title")]
  ], state.sort, value => { state.sort = value; resetPage(); updateResults(); });
  meta.append(count, sort);
  const list = element("div", "lib-list");
  const pager = element("nav", "lib-pager");
  pager.setAttribute("aria-label", t("结果分页", "Result pages"));
  center.append(search, meta, list, pager);
  columns.append(filters, center, preview);
  view.append(heading, columns);
  root.append(view);

  function resetPage() {
    state.libraryPage = 1;
    state.listScroll = 0;
    state.selectedPaper = "";
  }

  function adjustFilter(key, value) {
    state[key] = value;
    if (key === "domain") state.topic = "";
    resetPage();
    drawFilters();
    updateResults();
  }

  function clearFilters() {
    Object.assign(state, {domain: "", topic: "", year: "", review: "", q: ""});
    input.value = "";
    resetPage();
    drawFilters();
    updateResults();
  }

  function updateFilterReset() {
    const reset = filters.querySelector(".lib-reset");
    if (reset) reset.disabled = ![state.domain, state.year, state.topic, state.review, state.q].some(Boolean);
  }

  function drawFilters() {
    const title = element("div", "lib-filter-title");
    title.append(element("h2", "", t("筛选", "Filters")), button(t("清空", "Clear"), clearFilters, "lib-reset"));
    const field = element("fieldset", "lib-domains");
    field.append(element("legend", "", t("领域", "Domain")));
    for (const domain of [{id: "", label: t("全部领域", "All domains"), count: papers.length}, ...domains]) {
      const row = element("label");
      const radio = element("input");
      radio.type = "radio";
      radio.name = "city-library-domain";
      radio.value = domain.id;
      radio.checked = (state.domain || "") === domain.id;
      radio.addEventListener("change", () => adjustFilter("domain", domain.id));
      row.append(radio, element("span", "", domain.label), element("small", "", number.format(domain.count)));
      field.append(row);
    }
    filters.replaceChildren(title, field);
    if (state.domain) {
      const paths = new Map();
      for (const entry of papers.filter(paper => paper.branchKey === state.domain)) {
        const keys = [], labels = [];
        for (const topic of entry.topicPath || []) {
          keys.push(topic.key); labels.push(topic.label);
          paths.set(JSON.stringify(keys), labels.join(" › "));
        }
      }
      if (paths.size) filters.append(select(t("街区与子方向", "District & topic"), [
        ["", t("所有子方向", "All topics")], ...[...paths].sort((a, b) => collator.compare(a[1], b[1]))
      ], state.topic, value => adjustFilter("topic", value)));
    }
    filters.append(select(t("发表年份", "Publication year"), [["", t("不限年份", "All years")], ...years.map(year => [year, year])],
      state.year, value => adjustFilter("year", value)));
    filters.append(select(t("审读状态", "Review status"), [["", t("全部状态", "All statuses")], ...[...statuses].map(key => [key, reviewName(key)])],
      state.review, value => adjustFilter("review", value)));
    if (world.version) filters.append(element("p", "lib-release", t(`资料包 · ${world.version}`, `Library release · ${world.version}`)));
    updateFilterReset();
  }

  function updateResults() {
    const phrase = normalize(state.q), words = phrase.split(" ").filter(Boolean), id = identifier(phrase);
    const path = state.topic ? JSON.parse(state.topic) : [];
    matches = [];
    for (const entry of index) {
      const {paper} = entry;
      if ((state.domain && state.domain !== paper.branchKey) || (state.year && state.year !== yearOf(paper)) ||
          (state.review && state.review !== paper.reviewStatus) || !path.every((key, i) => paper.topicPath?.[i]?.key === key)) continue;
      const rank = searchRank(entry, phrase, words, id);
      if (rank >= 0) matches.push({paper, rank});
    }
    matches.sort((a, b) => {
      if (state.sort === "recent") return (b.paper.date || "").localeCompare(a.paper.date || "") || collator.compare(a.paper.title, b.paper.title);
      if (state.sort === "title") return collator.compare(a.paper.title, b.paper.title);
      return a.rank - b.rank;
    });
    const pages = Math.max(1, Math.ceil(matches.length / PAGE_SIZE));
    const current = Math.max(1, Math.min(pages, Number(state.libraryPage) || 1));
    state.libraryPage = current;
    const pageRows = matches.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE);
    count.textContent = t(`${number.format(matches.length)} 篇结果`, `${number.format(matches.length)} matching papers`);
    list.replaceChildren();
    pager.replaceChildren();
    if (!pageRows.length) {
      state.selectedPaper = "";
      const empty = element("div", "lib-empty");
      empty.append(element("h3", "", t("没有匹配的论文", "No matching papers")), element("p", "", t("调整关键词或筛选条件再试。", "Try another keyword or change the filters.")),
        button(t("清除筛选", "Clear filters"), clearFilters, "lib-secondary"));
      list.append(empty);
      drawPreview(null);
      return;
    }
    const table = element("table");
    const header = table.createTHead().insertRow();
    for (const label of [t("论文", "Paper"), t("年份", "Year"), t("审读", "Review"), t("操作", "Actions")]) header.append(element("th", "", label));
    const body = table.createTBody();
    const selected = pageRows.find(row => row.paper.id === state.selectedPaper)?.paper || pageRows[0].paper;
    for (const {paper} of pageRows) {
      const row = body.insertRow();
      row.dataset.paperId = paper.id;
      const item = row.insertCell();
      const title = button(paper.title, () => choose(paper), "lib-row-title");
      title.title = paper.title;
      item.append(title, element("small", "lib-row-author", shortAuthors(paper)));
      row.insertCell().textContent = yearOf(paper);
      row.insertCell().append(reviewChip(paper));
      const actions = element("div", "lib-actions");
      const open = button("↗", () => ctx.go("paper", paper.id), "lib-icon", t(`打开论文 ${paper.title}`, `Open paper ${paper.title}`));
      open.title = t("打开论文", "Open paper");
      const locate = button("", () => ctx.locate(paper.id), "lib-icon lib-pin", t(`定位建筑 ${paper.title}`, `Locate building for ${paper.title}`));
      locate.append(icon("target"));
      locate.title = paper.placement ? t("定位建筑", "Locate building") : t("建筑尚不可用", "Building unavailable");
      locate.disabled = !paper.placement;
      actions.append(open, locate);
      row.insertCell().append(actions);
      row.addEventListener("click", event => { if (!event.target.closest("button")) choose(paper); });
    }
    list.append(table);
    const prev = button("‹", () => turnPage(current - 1), "lib-page-turn", t("上一页", "Previous page"));
    const next = button("›", () => turnPage(current + 1), "lib-page-turn", t("下一页", "Next page"));
    prev.disabled = current <= 1;
    next.disabled = current >= pages;
    pager.append(prev, element("span", "", `${current} / ${pages}`), next);
    choose(selected);
    list.scrollTop = state.listScroll || 0;
  }

  function turnPage(page) {
    state.libraryPage = page;
    state.listScroll = 0;
    updateResults();
    list.scrollTop = 0;
  }

  function choose(paper) {
    state.selectedPaper = paper.id;
    for (const row of list.querySelectorAll("tbody tr")) {
      const active = row.dataset.paperId === paper.id;
      row.classList.toggle("lib-selected", active);
      row.querySelector(".lib-row-title").setAttribute("aria-pressed", String(active));
    }
    if (previewId !== paper.id) drawPreview(paper);
  }

  function shortAuthors(paper) {
    const names = paper.authors || [];
    if (names.length === 0) return t("作者未收录", "Authors unavailable");
    return names.length === 1 ? names[0] : t(`${names[0]} 等`, `${names[0]} et al.`);
  }

  function reviewChip(paper) {
    const chip = element("span", "lib-review", reviewName(paper.reviewStatus));
    chip.dataset.status = paper.reviewStatus;
    return chip;
  }

  function drawPreview(paper) {
    const token = ++previewVersion;
    if (previewId !== null && previewId !== paper?.id) state.previewScroll = 0;
    previewId = paper?.id || null;
    preview.replaceChildren();
    if (!paper) {
      preview.append(element("p", "lib-no-preview", t("选择一篇论文以查看预览。", "Select a paper to preview its record.")));
      return;
    }
    const art = element("figure", "lib-building");
    const address = [paper.branch, ...(paper.topicPath || []).map(topic => topic.label)].filter(Boolean).join(" › ");
    const asset = paper.placement?.assetUrl;
    function missingArt() {
      art.classList.add("lib-building-missing");
      art.replaceChildren(element("span", "", t("建筑图像尚不可用", "Building image unavailable")));
    }
    if (asset) {
      const image = element("img");
      image.alt = t("这篇论文在研究城镇中的建筑", "This paper’s building in the research town");
      image.addEventListener("error", missingArt, {once: true});
      image.src = asset;
      art.append(image);
    } else missingArt();
    const content = element("div", "lib-preview-body");
    const paperMeta = element("div", "lib-preview-meta");
    paperMeta.append(reviewChip(paper), element("span", "", yearOf(paper)));
    content.append(paperMeta, element("h2", "", paper.title), element("p", "lib-preview-authors", shortAuthors(paper)));
    const controls = element("div", "lib-preview-actions");
    controls.append(button(t("打开论文", "Open paper"), () => ctx.go("paper", paper.id), "lib-primary"));
    const locate = button(t("定位建筑", "Locate building"), () => ctx.locate(paper.id), "lib-secondary");
    locate.disabled = !paper.placement;
    controls.append(locate);
    content.append(controls);
    if (address) addField(content, t("所属街区", "District"), address);
    addField(content, t("论文标识", "Paper identifier"), paper.id);
    const url = cleanUrl(paper.sourceUrl);
    if (url) {
      const source = element("a", "lib-source", t("打开来源 ↗", "Open source ↗"));
      source.href = url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      content.append(source);
    }
    const coverage = element("section", "lib-preview-coverage");
    content.append(coverage);
    preview.append(art, content);

    async function showCoverage() {
      coverage.replaceChildren(element("p", "", t("正在读取记录…", "Loading the record…")));
      try {
        let summary = details.get(paper.id);
        if (!summary) {
          const record = await ctx.api("/api/city/paper?id=" + encodeURIComponent(paper.id));
          const outgoing = new Set(), incoming = new Set();
          for (const edge of record.relations || []) {
            if (edge.group !== "citation") continue;
            if (edge.sourcePaperId === paper.id) outgoing.add(edge.targetPaperId);
            if (edge.targetPaperId === paper.id) incoming.add(edge.sourcePaperId);
          }
          summary = {methods: (record.methods || []).filter(method => method.name),
            findings: record.findings.length, evidence: record.evidence.length,
            outgoing: outgoing.size, incoming: incoming.size};
          details.set(paper.id, summary);
        }
        if (ctx.signal.aborted || token !== previewVersion) return;
        coverage.replaceChildren(element("h3", "", t("已知引用", "Recorded citations")));
        const citationText=world.coverage.citations || world.coverage.reviewedRelations ? t(
          `引用 ${number.format(summary.outgoing)} 篇 · 库内被引 ${number.format(summary.incoming)} 篇`,
          `${number.format(summary.outgoing)} cited works · cited by ${number.format(summary.incoming)} catalog papers`
        ) : t("当前资料库未发布引文索引。", "This release has no published citation index.");
        coverage.append(element("p", "lib-citations", citationText));
        if (paper.reviewStatus === "catalog_only") {
          coverage.append(element("p", "", t("尚未审读。方法和知识点待核对。", "Awaiting review of methods and knowledge.")));
          return;
        }
        coverage.append(element("p", "lib-citations", t(
          `${number.format(summary.findings)} 项研究发现 · ${number.format(summary.evidence)} 个证据定位`,
          `${number.format(summary.findings)} findings · ${number.format(summary.evidence)} source locations`
        )));
        coverage.append(element("h3", "", t("已审读的方法", "Reviewed methods")));
        if (summary.methods.length) {
          const methods = element("ul", "lib-methods");
          for (const method of summary.methods) {
            const item=element("li","",method.name);
            item.append(reviewNotes(ctx,method.originalReview?.name,method.name));
            methods.append(item);
          }
          coverage.append(methods);
        } else coverage.append(element("p", "", t("尚无已收录的方法。", "No methods are recorded.")));
      } catch {
        if (token !== previewVersion || ctx.signal.aborted) return;
        coverage.replaceChildren(element("p", "", t("论文记录读取失败。", "The paper record could not be loaded.")), button(t("重试", "Retry"), showCoverage, "lib-secondary"));
      }
    }
    showCoverage();
    preview.scrollTop = state.previewScroll || 0;
  }

  function addField(container, label, value) {
    const field = element("div", "lib-field");
    field.append(element("h3", "", label), element("p", "", value));
    container.append(field);
  }

  drawFilters();
  updateResults();
  list.addEventListener("scroll", () => { state.listScroll = list.scrollTop; });
  preview.addEventListener("scroll", () => { state.previewScroll = preview.scrollTop; });
  filters.addEventListener("scroll", () => { state.filterScroll = filters.scrollTop; });
  ctx.onMount(() => {
    filters.scrollTop = state.filterScroll || 0;
    list.scrollTop = state.listScroll || 0;
    preview.scrollTop = state.previewScroll || 0;
  });
}

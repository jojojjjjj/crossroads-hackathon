"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const edition = messages.edition;
  const path = "/" + edition + "/library/";
  const pageSize = 24;
  const number = new Intl.NumberFormat(messages.lang);
  const titleOrder = new Intl.Collator(messages.lang, {sensitivity:"base", numeric:true});
  const sortLabels = {relevance: "libRelevance", recent: "libRecent", title: "libAlphabetical"};
  const reviewLabels = {reviewed: "libReviewed", catalog_only: "libCatalogOnly"};
  const draftStatuses = {model_extracted: "libDraftModel", double_checked: "libDraftChecked", pending_review: "libDraftPending"};
  const draftKinds = {
    method: "libDraftMethod", experiment: "libDraftExperiment", setting: "libDraftSetting", finding: "libDraftFinding",
    within_paper_mechanism: "libDraftMechanism", unknown: "libDraftUnknown", evidence: "libDraftEvidence",
    citation_leads: "libDraftCitation", relation: "libDraftRelation", baseline_characterization: "libDraftBaseline",
  };
  const draftReasons = {
    visual_review_required: "libDraftNeedsVisual", unresolved_source_dispute: "libDraftSourceDispute",
    independent_review_inconclusive: "libDraftCheckInconclusive", double_check_inconclusive: "libDraftCheckInconclusive",
    revision_recheck_required: "libDraftRecheck", independent_numeric_review_required: "libDraftNeedsNumeric",
    required_support_disputed: "libDraftSupportDisputed",
  };
  const details = new Map();
  let catalog;
  let papersById;
  let areaNames;
  let topicsByArea;
  let yearList;
  let styleIndex;
  let revision;
  let latestOnly = false;
  let draftsUnavailable = false;
  let detailGeneration = 0;

  function label(key, values) {
    return messages[key].replace(/\{(\w+)\}/g, (_, field) => values[field]);
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function action(text, run, className = "library-secondary") {
    const button = element("button", className, text);
    button.type = "button";
    button.addEventListener("click", run);
    return button;
  }

  function link(text, href, className) {
    const anchor = element("a", className, text);
    anchor.href = href;
    return anchor;
  }

  function externalLink(text, href, className) {
    try {
      const url = new URL(href);
      if (url.protocol !== "https:" && url.protocol !== "http:") return null;
      const anchor = link(text, url.href, className);
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      return anchor;
    } catch {
      return null;
    }
  }

  function atlasContext(value, targetEdition = edition) {
    if (!value || !/^\/(?:zh\/?|en\/?)?(?:[?#]|$)/.test(value)) return "";
    const url = new URL(value, location.origin);
    return "/" + targetEdition + "/" + url.search + url.hash;
  }

  function readRoute() {
    const params = new URLSearchParams(location.search);
    const area = params.get("area") || params.get("branch") || "";
    const sort = params.get("sort");
    const review = params.get("review");
    const rawYear = params.get("year") || "";
    return {
      q: (params.get("q") || "").trim(),
      area,
      topics: area ? params.getAll("topic").filter(Boolean) : [],
      year: /^\d{4}$/.test(rawYear) ? rawYear : "",
      review: !latestOnly && Object.hasOwn(reviewLabels, review) ? review : "",
      sort: Object.hasOwn(sortLabels, sort) ? sort : "",
      paper: params.get("paper") || "",
      from: atlasContext(params.get("from")),
      page: Math.max(1, Number.parseInt(params.get("page"), 10) || 1),
    };
  }

  function libraryUrl(route, targetEdition = edition) {
    const params = new URLSearchParams();
    for (const key of ["q", "area", "year", "review", "sort", "paper"]) {
      if (route[key]) params.set(key, route[key]);
    }
    for (const topic of route.topics) params.append("topic", topic);
    if (route.from) params.set("from", atlasContext(route.from, targetEdition));
    if (route.page > 1) params.set("page", route.page);
    return "/" + targetEdition + "/library/" + (params.size ? "?" + params : "");
  }

  function normalize(value) {
    return String(value || "").normalize("NFKC").toLowerCase().replace(/[‑–—]/g, "-").replace(/\s+/g, " ").trim();
  }

  function identifier(value) {
    const text = normalize(value);
    const url = text.match(/^https?:\/\/(?:www\.)?(?:(?:dx\.)?doi\.org\/|arxiv\.org\/(?:abs|pdf|html)\/|openalex\.org\/)([^?#]+)/);
    const id = (url?.[1] || text).replace(/^(?:doi|arxiv|openalex):\s*/, "");
    const arxiv = id.match(/^((?:\d{4}\.\d{4,5})|(?:[a-z][a-z.-]*\/\d{7}))(?:v\d+)?(?:\.pdf)?$/);
    return arxiv ? arxiv[1] : id;
  }

  function preparePaper(paper) {
    const groups = [
      ["libFieldTitle", [paper.title, paper.originalTitle, paper.name, ...(paper.titleAliases || [])]],
      ["libFieldAuthors", paper.authors],
      ["libFieldMethod", paper.methodSearch],
      ["libFieldTopic", [paper.branch, paper.branchKey, ...paper.topicPath.map(topic => topic.label), ...(paper.topicSearch || [])]],
      ["libFieldMetadata", paper.searchAliases],
    ].map(([key, fields]) => [key, (fields || []).map(normalize).filter(Boolean)]);
    const identifiers = new Set([paper.id, ...(paper.identifiers || [])].map(identifier));
    return {paper, groups, identifiers};
  }

  function matchPaper(entry, query, words, idQuery) {
    if (!query) return {entry, rank: 0, fields: []};
    if (entry.identifiers.has(idQuery)) return {entry, rank: 0, fields: ["libFieldId"]};
    const title = entry.groups[0][1];
    if (title.includes(query)) return {entry, rank: 1, fields: ["libFieldTitle"]};
    if (!words.every(word => entry.groups.some(([, fields]) => fields.some(field => field.includes(word))))) return null;
    const hits = entry.groups.map(([key, fields]) =>
      [key, words.filter(word => fields.some(field => field.includes(word))).length]);
    const titleHits = hits[0][1];
    const rank = title.some(field => field.startsWith(query)) ? 2
      : title.some(field => field.includes(query)) ? 3
      : titleHits === words.length ? 4 : titleHits ? 5
      : hits.some(([key, count]) => key !== "libFieldMetadata" && count === words.length) ? 6 : 7;
    const fields = hits.filter(([, count]) => count).map(([key]) => key);
    if (fields.length > 1 && fields.at(-1) === "libFieldMetadata") fields.pop();
    return {entry, rank, fields};
  }

  function sortMatches(matches, sort) {
    return matches.sort((a, b) => {
      const left = a.entry.paper, right = b.entry.paper;
      const titleComparison = titleOrder.compare(left.title, right.title);
      const dateOrder = right.date.localeCompare(left.date);
      if (sort === "title") return titleComparison || dateOrder || left.id.localeCompare(right.id);
      return (sort === "relevance" ? a.rank - b.rank : 0) || dateOrder || titleComparison || left.id.localeCompare(right.id);
    });
  }

  function prefixMatch(path, prefix) {
    return prefix.every((key, index) => path[index]?.key === key);
  }

  function scopeLabel(route) {
    if (!route.area) return messages.libScopeAll;
    const branch = areaNames.get(route.area) || route.area;
    if (!route.topics.length) return branch;
    const found = topicsByArea.get(route.area)?.get(JSON.stringify(route.topics));
    return [branch, ...(found?.labels || route.topics)].join(" › ");
  }

  function filter(route) {
    const query = normalize(route.q), words = query.split(" ").filter(Boolean), idQuery = identifier(query);
    const matches = [];
    for (const entry of catalog) {
      const paper = entry.paper;
      if (route.area && (paper.branchKey !== route.area || !prefixMatch(paper.topicPath, route.topics))) continue;
      if (route.year && paper.date.slice(0, 4) !== route.year) continue;
      if (route.review && paper.reviewStatus !== route.review) continue;
      const match = matchPaper(entry, query, words, idQuery);
      if (match) matches.push(match);
    }
    return sortMatches(matches, route.sort || (query ? "relevance" : "recent"));
  }

  function options(select, rows, value) {
    const entries = rows.slice();
    if (!entries.some(([key]) => key === value)) entries.push([value, value]);
    select.replaceChildren(...entries.map(([key, text]) => new Option(text, key)));
    select.value = value;
  }

  function setTopicMark(node, branch, keys) {
    const style = styleIndex.get(JSON.stringify([branch, ...keys])) ||
      {color: overviewPalette[branch] || "#4d605e", shape: "circle"};
    node.dataset.shape = style.shape;
    node.style.setProperty("--topic-tone", style.color);
    const mark = element("i", "topic-mark");
    mark.setAttribute("aria-hidden", "true");
    node.prepend(mark);
  }

  function paperLocation(paper) {
    const keys = paper.topicPath.map(topic => topic.key);
    const group = element("p", "library-location", [paper.branch, ...paper.topicPath.map(topic => topic.label)].join(" › "));
    setTopicMark(group, paper.branchKey, keys);
    return group;
  }

  function paperStatus(paper) {
    const group = element("span", "library-status-group");
    const badge = element("span", "library-status", messages[reviewLabels[paper.reviewStatus]]);
    badge.dataset.status = paper.reviewStatus;
    group.append(badge);
    if (paper.source_conflict) {
      const warning = element("span", "library-source-conflict", messages.libSourceConflict);
      const crack = element("i", "library-conflict-crack");
      crack.setAttribute("aria-hidden", "true");
      warning.prepend(crack);
      group.append(warning);
    }
    return group;
  }

  function paperMeta(paper, full) {
    const meta = element("p", "library-meta");
    if (paper.authors.length) {
      meta.append(element("span", "", full ? paper.authors.join(" · ") :
        paper.authors[0] + (paper.authors.length > 1 ? " " + messages.libEtAl : "")));
    }
    if (paper.date) {
      const time = element("time", "", full ? paper.date : paper.date.slice(0, 4));
      time.dateTime = paper.date;
      if (meta.childElementCount) meta.append(element("span", "", "·"));
      meta.append(time);
    }
    return meta;
  }

  function clearScope(route) {
    navigate({...route, area: "", topics: [], page: 1});
    $("library-search").focus({preventScroll:true});
  }

  function clearFilters(route) {
    navigate({...route, area: "", topics: [], year: "", review: "", page: 1});
    $("library-search").focus({preventScroll:true});
  }

  function drawControls(route) {
    $("library-search").value = route.q;
    options($("library-area"), [["", messages.libAnyArea], ...areaNames], route.area);
    const topics = [...(topicsByArea.get(route.area)?.values() || [])];
    topics.sort((a, b) => a.labels.join(" › ").localeCompare(b.labels.join(" › "), messages.lang));
    $("library-topic-control").hidden = !topics.length && !route.topics.length;
    const selected = route.topics.length ? JSON.stringify(route.topics) : "";
    const topicRows = topics.map(topic => [JSON.stringify(topic.keys), topic.labels.join(" › ")]);
    if (selected && !topicRows.some(([key]) => key === selected)) topicRows.push([selected, route.topics.join(" › ")]);
    options($("library-topic"), [["", messages.libAnyTopic], ...topicRows], selected);
    options($("library-year"), [["", messages.libAnyYear], ...yearList.map(year => [year, year])], route.year);
    options($("library-review"), [["", messages.libAnyReview], ...Object.entries(reviewLabels).map(([key, text]) =>
      [key, messages[text]])], route.review);
    const sort = route.sort || (route.q ? "relevance" : "recent");
    options($("library-sort"), Object.entries(sortLabels).filter(([key]) => route.q || key !== "relevance" || route.sort === key)
      .map(([key, text]) => [key, messages[text]]), sort);

    const chips = [];
    function chip(text, run) {
      const item = element("li");
      const button = action(text + " ×", run, "library-chip");
      button.setAttribute("aria-label", label("libRemove", {label:text}));
      item.append(button);
      chips.push(item);
      return button;
    }
    if (route.area) setTopicMark(chip(scopeLabel(route), () => clearScope(route)), route.area, route.topics);
    if (route.year) chip(route.year, () => { navigate({...route, year: "", page: 1}); $("library-year").focus(); });
    if (route.review) chip(messages[reviewLabels[route.review]], () => {
      navigate({...route, review: "", page: 1});
      $("library-review").focus();
    });
    $("library-chips").replaceChildren(...chips);
    $("library-chips").hidden = !chips.length;
  }

  function primaryClick(event) {
    return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
  }

  function resultRow(match, route) {
    const {paper} = match.entry;
    const row = element("li", "library-result");
    const header = element("h3");
    const next = {...route, paper: paper.id};
    const anchor = link(paper.title, libraryUrl(next));
    anchor.dataset.paper = paper.id;
    anchor.addEventListener("click", event => {
      if (!primaryClick(event)) return;
      event.preventDefault();
      history.replaceState({...history.state, libraryScroll: window.scrollY, libraryFocus: paper.id}, "");
      history.pushState({libraryDetail: true}, "", libraryUrl(next));
      render({focus:"detail"});
    });
    header.append(anchor);
    row.append(header, paperStatus(paper), paperMeta(paper, false), paperLocation(paper));
    if (match.fields.length) {
      const fields = label("libMatched", {fields:match.fields.map(key => messages[key]).join(" · ")});
      row.append(element("p", "library-match", fields + (match.fields[0] === "libFieldId" ? " · " + paper.id : "")));
    }
    return row;
  }

  function drawEmpty(route, empty) {
    const panel = $("library-empty");
    panel.hidden = !empty;
    if (!empty) return;
    const text = route.q ? label("libNoQueryResults", {query:route.q}) : messages.libNoFilterResults;
    const actions = element("div", "library-empty-actions");
    if (route.area) actions.append(action(messages.libRemoveTopic, () => clearScope(route)));
    if (route.year || route.review) actions.append(action(messages.libClear, () => clearFilters(route)));
    actions.append(action(messages.libEditSearch, () => $("library-search").focus()));
    panel.replaceChildren(element("p", "", text), actions);
  }

  function drawPages(route, count, pages) {
    const nav = $("library-page-links");
    nav.hidden = pages <= 1;
    if (nav.hidden) return;
    const start = (route.page - 1) * pageSize + 1, end = Math.min(route.page * pageSize, count);
    const range = label("libRange", {start:number.format(start), end:number.format(end), count:number.format(count)});
    const controls = element("div", "library-page-buttons");
    function pageButton(delta, key) {
      const button = action(messages[key], () => navigate({...route, page:route.page + delta}, "results"));
      button.disabled = route.page + delta < 1 || route.page + delta > pages;
      return button;
    }
    controls.append(pageButton(-1, "libPrevious"), element("span", "",
      label("libPage", {page:number.format(route.page), pages:number.format(pages)})), pageButton(1, "libNext"));
    nav.replaceChildren(element("span", "", range), controls);
  }

  function drawList(route, focus) {
    const matches = filter(route);
    const pages = Math.max(1, Math.ceil(matches.length / pageSize));
    if (route.page > pages) {
      route.page = pages;
      history.replaceState(history.state, "", libraryUrl(route));
    }
    drawControls(route);
    $("library-result-count").textContent = label("libCount", {scope:scopeLabel(route), count:number.format(matches.length)});
    $("library-scope-note").hidden = !route.topics.length;
    const first = (route.page - 1) * pageSize;
    $("library-results").replaceChildren(...matches.slice(first, first + pageSize).map(match => resultRow(match, route)));
    drawEmpty(route, !matches.length);
    drawPages(route, matches.length, pages);
    if (focus === "results") $("library-results-heading").focus();
  }

  function detailStatus(content, text, retry) {
    const status = element("p", "library-load", text);
    status.setAttribute("role", "status");
    if (retry) status.append(action(messages.retry, retry));
    content.append(status);
  }

  function detailHeading(title) {
    const heading = element("h1", "", title);
    heading.id = "library-record-title";
    heading.tabIndex = -1;
    return heading;
  }

  function detailSection(title, items, renderItem) {
    const section = element("section", "library-detail-section");
    section.append(element("h2", "", title), ...items.map(renderItem));
    return section;
  }

  function methodItem(method) {
    const item = element("div", "library-detail-item");
    item.append(element("h3", "", method.name));
    if (method.operation) item.append(element("p", "", method.operation));
    return item;
  }

  function evidenceItem(evidence) {
    const item = element("div", "library-detail-item");
    if (evidence.paraphrase) item.append(element("p", "", evidence.paraphrase));
    const meta = [evidence.locator, evidence.version].filter(Boolean).join(" · ");
    if (meta) item.append(element("p", "library-evidence-meta", meta));
    if (typeof evidence.context === "string" && evidence.context) item.append(element("p", "", evidence.context));
    const source = externalLink(messages.libOpenEvidence, evidence.sourceUrl);
    if (source) item.append(source);
    return item;
  }

  function conflictItem(conflict) {
    const item = element("div", "library-detail-item library-conflict-item");
    item.append(element("h3", "", conflict.scope));
    const statements = element("ul", "library-conflict-statements");
    for (const side of conflict.statements) {
      const source = element("li");
      source.append(externalLink(side.locator, side.source_url) || element("span", "", side.locator));
      source.append(element("p", "", side.statement));
      statements.append(source);
    }
    item.append(statements, element("p", "library-evidence-meta",
      label("libConflictReview", {reviewer: conflict.review.reviewer, version: conflict.version})));
    return item;
  }

  function draftPageImage(draft, item, evidence, pageLabel) {
    const preview = element("details", "library-draft-preview");
    const frame = element("div", "library-draft-frame");
    const image = element("img");
    image.alt = pageLabel;
    image.width = evidence.width;
    image.height = evidence.height;
    const mark = element("span", "library-draft-image-mark");
    mark.setAttribute("aria-hidden", "true");
    const [left, top, right, bottom] = evidence.bbox;
    mark.style.left = 100 * left / evidence.width + "%";
    mark.style.top = 100 * top / evidence.height + "%";
    mark.style.width = 100 * (right - left) / evidence.width + "%";
    mark.style.height = 100 * (bottom - top) / evidence.height + "%";
    const failed = element("p", "library-evidence-meta", messages.libDraftImageError);
    failed.hidden = true;
    image.addEventListener("error", () => {
      frame.hidden = true;
      failed.hidden = false;
    });
    preview.addEventListener("toggle", () => {
      if (!preview.open || image.hasAttribute("src")) return;
      const params = new URLSearchParams({id:draft.paper_id, revision:draft.fact_revision_id, item:item.id});
      image.src = "/api/library/draft-image?" + params;
    });
    frame.append(image, mark);
    preview.append(element("summary", "", messages.libDraftPageImage), frame, failed);
    return preview;
  }

  function draftItem(draft, item, evidenceById) {
    const card = element("div", "library-detail-item");
    card.id = "library-draft-" + item.id;
    const original = item.v1 || {};
    const title = original.name || original.field || item.label || messages[draftKinds[item.kind]];
    const heading = element("div", "library-draft-heading");
    const status = element("span", "library-status", messages[draftStatuses[item.review_status]]);
    status.dataset.status = item.review_status;
    heading.append(element("h3", "", title), status);
    card.append(heading);
    const reason = messages[draftReasons[item.review_reason]];
    if (reason) card.append(element("p", "library-evidence-meta", reason));

    const conclusion = original.claim || original.operation || original.reason || original.scope || item.printed || item.ref_marker;
    if (typeof conclusion === "string") card.append(element("p", "", conclusion));
    const measures = (item.measurements || []).map(value =>
      [value.metric, value.printed_value, value.units].filter(Boolean).join(" "));
    if (measures.length) card.append(element("p", "", [...new Set(measures)].join(" · ")));

    const evidence = item.evidence;
    if (evidence) {
      const page = evidence.page && label("libDraftPhysicalPage", {page:evidence.page});
      const locator = evidence.kind === "pdf_visual" ? page : [evidence.locator, page].filter(Boolean).join(" · ");
      if (locator) card.append(element("p", "library-evidence-meta", locator));
      const excerpt = evidence.excerpt || item.pdf_visual?.transcription;
      if (excerpt) card.append(element("blockquote", "library-draft-quote", excerpt));
      const source = externalLink(messages.libOpenEvidence, evidence.source_url, "library-secondary");
      if (source) card.append(source);
      if (evidence.kind === "pdf_visual") card.append(draftPageImage(draft, item, evidence, page));
    } else {
      const refs = new Set(item.dependencies?.filter(dep => dep.target_paper_id === draft.paper_id &&
        dep.target_revision_id === draft.fact_revision_id && evidenceById.has(dep.target_item_id))
        .map(dep => dep.target_item_id));
      if (refs.size) {
        const links = element("div", "library-draft-sources");
        for (const ref of refs) {
          const source = evidenceById.get(ref);
          const where = source.page ? label("libDraftPhysicalPage", {page:source.page}) : source.locator;
          links.append(link(where, "#library-draft-" + ref));
        }
        card.append(links);
      }
    }
    return card;
  }

  function draftSection(draft) {
    const evidenceById = new Map(draft.items.filter(item => item.evidence).map(item => [item.id, item.evidence]));
    const items = [...draft.items.filter(item => !item.evidence), ...draft.items.filter(item => item.evidence)];
    const section = detailSection(messages.libDraftTitle, items, item => draftItem(draft, item, evidenceById));
    section.id = "library-draft";
    const source = externalLink(messages.libOpenDraftSource, draft.document.url);
    if (source) section.firstElementChild.after(source);
    return section;
  }

  async function loadDetail(paper, target) {
    const generation = detailGeneration;
    detailStatus(target, messages.libDetailLoading);
    try {
      const params = new URLSearchParams({lang:edition, id:paper.id});
      const response = await fetch("/api/library/paper?" + params);
      if (!response.ok) throw new Error("Could not load the paper record");
      const entry = await response.json();
      if (!target.isConnected || generation !== detailGeneration) return;
      if (!paper.draftTag && !entry.draft) details.set(paper.id, entry);
      renderDetailSections(entry, target);
    } catch {
      if (!target.isConnected || generation !== detailGeneration) return;
      target.replaceChildren();
      detailStatus(target, messages.libDetailError, () => {
        target.replaceChildren();
        loadDetail(paper, target);
      });
    }
  }

  function renderDetailSections(paper, target) {
    target.replaceChildren();
    if (paper.source_conflicts?.length) {
      target.append(detailSection(messages.libSourceConflict, paper.source_conflicts, conflictItem));
    }
    if (paper.methods?.length) target.append(detailSection(messages.libMethods, paper.methods, methodItem));
    if (paper.evidence?.length) target.append(detailSection(messages.libEvidence, paper.evidence, evidenceItem));
    if (paper.draft?.items?.length) target.append(draftSection(paper.draft));
    else if (paper.reviewStatus === "catalog_only" && !paper.source_conflict) {
      target.append(element("p", "library-detail-note", messages.libCatalogNote));
    }
  }

  function drawRecord(route, focus) {
    const record = $("library-record-content");
    const back = $("library-record-return");
    back.href = libraryUrl({...route, paper:""});
    back.textContent = route.q ? messages.libBackResults : route.area ? messages.libBackTopic : messages.libBackLibrary;
    const paper = papersById.get(route.paper)?.paper;
    if (!paper) {
      const heading = detailHeading(messages.libDetailMissing);
      record.replaceChildren(heading);
      if (focus === "detail") heading.focus({preventScroll:true});
      return;
    }
    const head = element("header", "library-detail-header");
    const heading = detailHeading(paper.title);
    head.append(heading);
    if (paper.originalTitle && paper.originalTitle !== paper.title) {
      head.append(element("p", "library-original-title", paper.originalTitle));
    }
    head.append(paperMeta(paper, true), paperLocation(paper), element("p", "library-identifier", paper.id));
    const actions = element("div", "library-detail-actions");
    actions.append(paperStatus(paper));
    const source = externalLink(messages.libOpenSource, paper.sourceUrl, "library-secondary");
    if (source) actions.append(source);
    if (paper.inAtlas) {
      const params = new URLSearchParams({paper:paper.id, libraryFrom: libraryUrl(route)});
      actions.append(link(messages.libExplore, "/" + edition + "/?" + params, "library-secondary"));
    }
    head.append(actions);
    record.replaceChildren(head);
    if (paper.reviewStatus === "catalog_only" && !paper.source_conflict && !paper.draftTag) {
      record.append(element("p", "library-detail-note", messages.libCatalogNote));
    } else {
      const target = element("div");
      record.append(target);
      if (details.has(paper.id)) renderDetailSections(details.get(paper.id), target);
      else loadDetail(paper, target);
    }
    if (focus === "detail") heading.focus({preventScroll:true});
  }

  function render({focus, restore = false} = {}) {
    const route = readRoute();
    const editionLink = $("library-edition");
    editionLink.href = libraryUrl(route, messages.other);
    if (!catalog) return;
    $("library-list-view").hidden = Boolean(route.paper);
    $("library-record").hidden = !route.paper;
    const atlasReturn = $("library-atlas-return");
    atlasReturn.hidden = !route.from || Boolean(route.paper);
    if (route.from) {
      atlasReturn.href = route.from;
      const atlasPaper = new URL(route.from, location.origin).searchParams.has("paper");
      atlasReturn.textContent = atlasPaper ? messages.libBackAtlasPaper : messages.libBackAtlas;
    }
    const title = papersById.get(route.paper)?.paper.title || messages.libTitle;
    document.title = title + " · " + messages.brand;
    if (route.paper) {
      drawRecord(route, focus);
      if (focus === "detail") window.scrollTo(0, 0);
    } else {
      $("library-record-content").replaceChildren();
      drawList(route, focus);
      editionLink.href = libraryUrl(route, messages.other);
      if (restore) {
        const {libraryScroll, libraryFocus} = history.state || {};
        if (libraryFocus) {
          const links = $("library-results").querySelectorAll("a[data-paper]");
          [...links].find(anchor => anchor.dataset.paper === libraryFocus)?.focus({preventScroll:true});
        }
        window.scrollTo(0, libraryScroll || 0);
      }
    }
  }

  function navigate(route, focus) {
    const url = libraryUrl(route);
    if (url !== location.pathname + location.search) {
      history.replaceState({...history.state, libraryScroll: window.scrollY}, "");
      history.pushState({}, "", url);
    }
    render({focus});
  }

  function updateFilters(patch) {
    navigate({...readRoute(), q:$("library-search").value.trim(), page:1, ...patch});
  }

  function wireControls() {
    $("library-search-form").addEventListener("submit", event => {
      event.preventDefault();
      updateFilters({});
    });
    $("library-area").addEventListener("change", event => updateFilters({area:event.target.value, topics:[]}));
    $("library-topic").addEventListener("change", event => updateFilters({
      topics: event.target.value ? JSON.parse(event.target.value) : [],
    }));
    $("library-year").addEventListener("change", event => updateFilters({year:event.target.value}));
    $("library-review").addEventListener("change", event => updateFilters({review:event.target.value}));
    $("library-sort").addEventListener("change", event => updateFilters({sort:event.target.value}));
    $("library-record-return").addEventListener("click", event => {
      if (!primaryClick(event)) return;
      event.preventDefault();
      if (history.state?.libraryDetail) history.back();
      else navigate({...readRoute(), paper:""}, "results");
    });
    window.addEventListener("popstate", () => render({restore:true}));
    document.addEventListener("keydown", event => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey ||
          event.target.closest?.("input, select, textarea, [contenteditable]")) return;
      if (!$("library-list-view").hidden) {
        event.preventDefault();
        $("library-search").focus();
      }
    });
  }

  function hydrate(data) {
    revision = data.revision;
    latestOnly = Boolean(data.latestOnly);
    $("library-review").closest("label").hidden = latestOnly;
    catalog = data.papers.map(preparePaper);
    papersById = new Map(catalog.map(entry => [entry.paper.id, entry]));
    areaNames = new Map([...new Map(data.papers.map(paper => [paper.branchKey, paper.branch]))]
      .sort((a, b) => a[1].localeCompare(b[1], messages.lang)));
    yearList = [...new Set(data.papers.map(paper => paper.date.slice(0, 4)).filter(year => /^\d{4}$/.test(year)))].sort().reverse();
    styleIndex = overviewStyleIndex(data.papers.filter(paper => paper.inAtlas));
    topicsByArea = new Map();
    for (const paper of data.papers) {
      if (!topicsByArea.has(paper.branchKey)) topicsByArea.set(paper.branchKey, new Map());
      const topics = topicsByArea.get(paper.branchKey);
      paper.topicPath.forEach((_, index) => {
        const path = paper.topicPath.slice(0, index + 1);
        const keys = path.map(topic => topic.key);
        topics.set(JSON.stringify(keys), {keys, labels:path.map(topic => topic.label)});
      });
    }
    const {total, reviewed, catalogOnly, cutoff} = data.coverage;
    $("library-coverage").textContent = latestOnly
      ? label("libLatestScope", {n:number.format(reviewed)})
      : label("libCoverage", {total:number.format(total), reviewed:number.format(reviewed), catalogOnly:number.format(catalogOnly)});
    const version = data.version && label(revision ? "libLiveBase" : "libRelease", {version:data.version});
    let info = cutoff && label("libDateCutoff", {date:cutoff});
    if (revision) {
      info = latestOnly ? messages.libLiveSync : data.latestReviews === null ? messages.libOfflineArchive
        : label("libLiveReviews", {n:number.format(data.latestReviews)});
    }
    $("library-release").textContent = [version, info].filter(Boolean).join(" · ");
  }

  async function fetchLibrary() {
    const response = await fetch("/api/library?lang=" + edition);
    if (!response.ok) throw new Error("Could not load the library");
    return response.json();
  }

  async function refreshLibrary({library}) {
    if (!library || (!draftsUnavailable && library === revision)) return;
    const data = await fetchLibrary();
    if (!draftsUnavailable && data.revision === revision) return;
    const refreshDetail = draftsUnavailable;
    draftsUnavailable = false;
    const paperId = readRoute().paper;
    const previous = papersById.get(paperId)?.paper;
    const detail = details.get(paperId);
    const scroll = window.scrollY;
    const search = $("library-search");
    const draft = document.activeElement === search ? search.value : null;
    hydrate(data);
    details.clear();
    if (!refreshDetail && paperId && JSON.stringify(previous) === JSON.stringify(papersById.get(paperId)?.paper)) {
      if (detail) details.set(paperId, detail);
      return;
    }
    render();
    if (draft !== null) search.value = draft;
    window.scrollTo(0, scroll);
  }

  function invalidateDrafts() {
    if (draftsUnavailable) return;
    draftsUnavailable = true;
    detailGeneration++;
    details.clear();
    const section = $("library-draft");
    if (section) {
      section.replaceChildren();
      detailStatus(section, messages.libDraftLoading);
    }
  }

  async function load() {
    const loading = $("library-load");
    loading.replaceChildren(messages.libLoading);
    render();
    try {
      const data = await fetchLibrary();
      hydrate(data);
      loading.hidden = true;
      render({restore: true});
      if (data.revision) watchSync(refreshLibrary, invalidateDrafts);
    } catch {
      loading.hidden = false;
      loading.replaceChildren(messages.libLoadError, action(messages.retry, load));
    }
  }

  history.scrollRestoration = "manual";
  wireControls();
  load();
})();

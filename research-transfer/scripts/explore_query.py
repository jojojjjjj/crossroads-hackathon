"""Read a research material bundle from a verified local release and optional draft snapshot."""

from collections import defaultdict
from contextlib import ExitStack
from itertools import combinations
import sqlite3

import explore_graph
from explore_search import SEARCH_FIELDS, aliases, exact_alias, lexical_hits, requested_location, topical, url_key
from records import evidence_id, fingerprint, strict_loads
from release_graph import select_release
from source_conflicts import CATALOG_LOCK


NODE_KINDS = {"Paper", "ReferencedPaper", "Method", "Finding", "Document", "Evidence", "Mechanism", "Assertion"}
CONTEXT_KINDS = ("Method", "Finding", "Document", "Evidence")
SOURCE_KEYS = ("paper_id", "document_id", "version", "sha256")
LOCATOR_KEYS = ("locator", "page", "anchor")
LINEAGE = {"BUILDS_ON", "MODIFIES"}
GRAPH_ERRORS = (OSError, RuntimeError, ValueError)
DRAFT_ERRORS = (*GRAPH_ERRORS, sqlite3.Error)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_request(request):
    if not isinstance(request, dict) or type(request.get("schema_version")) is not int or request["schema_version"] != 1:
        raise ValueError("An exploration request must use schema_version 1")
    if not _text(request.get("question")):
        raise ValueError("Supply a nonempty exploration question")
    if type(limit := request.get("limit", 8)) is not int or not 1 <= limit <= 100:
        raise ValueError("Exploration limit must be an integer from 1 to 100")
    entries, terms = request.get("entries", []), request.get("query_terms", [])
    if not isinstance(entries, list) or len(entries) > 100:
        raise ValueError("Supply up to 100 exploration entries")
    if not isinstance(terms, list) or len(terms) > 100 or not all(_text(term) for term in terms):
        raise ValueError("Supply up to 100 nonempty query_terms")
    constraints = request.get("constraints", [])
    if not isinstance(constraints, list) or not all(_text(c) or isinstance(c, dict) for c in constraints):
        raise ValueError("Constraints must be an array of strings or objects")
    for i, entry in enumerate(entries):
        if isinstance(entry, dict):
            if entry.get("kind") == "text" and _text(entry.get("text")):
                continue
            ref = entry.get("ref")
            if (entry.get("kind") == "ref" and isinstance(ref, dict) and _text(ref.get("id"))
                    and isinstance(ref.get("kind"), str) and ref["kind"] in NODE_KINDS
                    and ("view_id" not in ref or _text(ref["view_id"]))):
                continue
        raise ValueError(f"Invalid exploration entry at index {i}")
    if "expected_view_id" in request and not _text(request["expected_view_id"]):
        raise ValueError("expected_view_id must be a nonempty string")


def _view(library):
    publication = library.publication
    keys = ("release_sha256", "local_catalog_sha256", "graph_sha256")
    identity_fields = {key: publication[key] for key in keys}
    identity_fields["projection_snapshot_id"] = (library.manifest.get("ledger_extensions") or {}).get("snapshot_id")
    return {"id": fingerprint(list(identity_fields.values())), "version": publication["version"],
            "cutoff": library.cutoff, **identity_fields,
            "coverage": {**library.coverage(), "graph_counts": library.manifest["counts"]}}


class _Material:
    def __init__(self, library, request, draft):
        self.library, self.request = library, request
        self.view = _view(library)
        self.limit = request.get("limit", 8)
        self.nodes, self.evidence, self.selected = {}, {}, {}
        self.owned = defaultdict(lambda: defaultdict(list))
        self.issues, self.retrieval, self.edges, self.leads = [], [], [], []
        self.withdrawals_changed = draft is not None and draft.withdrawals != library.withdrawals
        records, witnesses, conflicts = library.records, library.witnesses, library.source_conflicts
        if self.withdrawals_changed:
            base_view_id = self.view["id"]
            effective_sha256 = fingerprint(draft.withdrawals)
            self.view.update(id=fingerprint([base_view_id, effective_sha256]), base_view_id=base_view_id,
                             effective_withdrawals_sha256=effective_sha256,
                             effective_withdrawal_count=len(draft.withdrawals))
            selection = select_release(library.catalog, (), baseline=library.baseline(), known_withdrawals=draft.withdrawals)
            records = {pid: record for pid, (record, _) in selection.approved.items()}
            witnesses, conflicts = selection.witnesses, selection.source_conflicts
            self.issue("withdrawals_changed", "The selected authoring ledger has newer withdrawals. "
                       "Published facts were filtered through the release withdrawal policy.")
        self.view["coverage"]["reviewed_method_papers"] = len(records)
        self.view["coverage"]["catalog_only_papers"] = len(library.catalog) - len(records)
        self._index_library(records, witnesses, conflicts)

    def ref(self, kind, ident):
        return {"kind": kind, "id": ident, "view_id": self.view["id"]}

    def node(self, kind, ident, paper_ids, fields, evidence_ids=(), status="reviewed"):
        self.nodes[ident] = {"ref": self.ref(kind, ident), "paper_ids": list(paper_ids), "review_status": status,
                             "fields": fields, "evidence_ids": list(evidence_ids)}
        if kind in CONTEXT_KINDS:
            for pid in paper_ids:
                self.owned[pid][kind].append(ident)

    def _index_library(self, records, witnesses, conflicts):
        library = self.library
        documents = {}
        for pid, row in library.catalog.items():
            fields = dict(row)
            if pid in records:
                fields["unknowns"] = records[pid]["unknowns"]
                fields["record_token"] = library.receipts[pid]["record_token"]
                fields["fact_revision_id"] = library.projection_receipts.get(pid, {}).get("fact_revision_id")
            if pid in conflicts:
                fields["source_conflicts"] = conflicts[pid]
            self.node("Paper", pid, [pid], fields, status="reviewed" if pid in records else "catalog_only")
        for pid, record in records.items():
            doc = library.documents[pid]
            doc_id = f"{pid}@{doc['version']}:{doc['format']}"
            documents[pid] = {**doc, "id": doc_id, "document_id": doc_id, "paper_id": pid}
            self.node("Document", doc_id, [pid], documents[pid])
            for kind, collection, prefix in (("Method", "methods", "#"), ("Finding", "findings", "#finding:")):
                for item in record[collection]:
                    refs = [evidence_id(pid, key) for key in item["evidence_ids"]]
                    self.node(kind, pid + prefix + item["id"], [pid], item, refs)
        for eid, row in witnesses.items():
            pid = row["paper_id"]
            doc = documents.get(pid)
            if (doc is None or row["verification"] != "verified" or row["id"] != eid
                    or not eid.startswith(f"{pid}#evidence:") or any(row.get(k) != doc[k] for k in SOURCE_KEYS)):
                continue
            evidence = {**row, "view_id": self.view["id"], "page": row.get("page"), "anchor": row.get("anchor"),
                        "context": row.get("context"), "context_status": "published_excerpt" if row.get("context") else "unavailable",
                        "full_text_status": "not_checked"}
            self.evidence[eid] = evidence
            fields = {key: evidence.get(key) for key in (*LOCATOR_KEYS, "document_id", "source_url")}
            self.node("Evidence", eid, [pid], fields, [eid])
        for citation in library.citations:
            pid = citation["cited_id"]
            if pid not in self.nodes:
                wid = citation["cited_openalex_id"]
                self.node("ReferencedPaper", pid, [pid], {"openalex_id": wid, "source_url": f"https://openalex.org/{wid}"},
                          status="citation_only")

    def issue(self, code, message, ids=(), **fields):
        self.issues.append({"code": code, "message": message,
                            "refs": [self.nodes[i]["ref"] for i in ids if i in self.nodes], **fields})

    def trace(self, channel, query, total, returned, *, limit=None, truncated=False, status=None, **fields):
        self.retrieval.append({"channel": channel, "query": query, "status": status or ("ok" if total else "empty"),
                               "matched_total": total, "returned": returned, "limit": self.limit if limit is None else limit,
                               "truncated": truncated, **fields})

    def choose(self, ident):
        """Keep the owner, pinned document and required supporting witnesses with a selected node."""
        if ident in self.selected:
            return
        node = self.nodes[ident]
        self.selected[ident] = node
        for pid in node["paper_ids"]:
            if pid != ident:
                self.choose(pid)
        if node["ref"]["kind"] == "Paper" and node["fields"].get("source_conflicts"):
            self.issue("source_conflict", "The release records unresolved discrepancies in this source.", [ident])
        if ident in self.evidence:
            row = self.evidence[ident]
            self.choose(row["document_id"])
            if row["context_status"] == "unavailable":
                self.issue("source_missing", "The verified locator has no published excerpt.", [ident])
        available = []
        missing = []
        for eid in node["evidence_ids"]:
            if eid in self.evidence:
                available.append(eid)
                self.choose(eid)
            else:
                missing.append(eid)
        if missing:
            self.selected[ident] = {**node, "evidence_ids": available}
            self.issue("source_missing", "Some supporting witnesses are unavailable in the selected release.",
                       [ident], evidence_ids=missing)

    def content(self, terms):
        hits = {}
        if terms:
            for kind, fields in SEARCH_FIELDS.items():
                rows = ((ident, n["review_status"] == "reviewed",
                         [self.evidence.get(ident, n["fields"]).get(f) for f in fields])
                        for ident, n in self.nodes.items() if n["ref"]["kind"] == kind)
                ranked = lexical_hits(rows, terms)
                hits[kind] = ranked
                self.trace("content", terms, len(ranked), min(len(ranked), self.limit), kind=kind,
                           truncated=len(ranked) > self.limit,
                           matches=[{"ref": self.nodes[i]["ref"], "query_terms": list(qs)} for _, i, qs in ranked[:self.limit]])
        return hits

    def context(self, anchors):
        candidates = defaultdict(dict)
        anchor_set = set(anchors)
        for rank, ident in enumerate(anchors):
            node = self.nodes[ident]
            kind = node["ref"]["kind"]
            if kind in {"Mechanism", "Assertion", "ReferencedPaper"}:
                continue
            supported = set(node["evidence_ids"])
            for pid in node["paper_ids"]:
                for other_kind, items in self.owned[pid].items():
                    if other_kind == "Evidence" and kind not in {"Paper", "Document"}:
                        continue
                    ranked = sorted((not supported.intersection(self.nodes[item]["evidence_ids"]), item)
                                    for item in items if item not in anchor_set)
                    for depth, (_, item) in enumerate(ranked):
                        order = (depth, rank, item)
                        candidates[other_kind][item] = min(order, candidates[other_kind].get(item, order))
        for kind, items in candidates.items():
            ranked = sorted(items, key=items.__getitem__)
            selected = ranked[:self.limit]
            self.trace("paper_context", anchors, len(ranked), len(selected), kind=kind, truncated=len(ranked) > self.limit)
            for item in selected:
                self.choose(item)

    def edge(self, kind, subject, obj, *, status, assertions=(), support=(), direction="directed", **fields):
        self.choose(subject)
        self.choose(obj)
        refs = [self.nodes[ident]["ref"] for ident in (subject, obj)]
        self.edges.append({"kind": kind, "subject": refs[0], "object": refs[1], "direction": direction,
                           "assertion_ids": list(assertions), "review_status": status,
                           "evidence_by_endpoint": list(support), **fields})

    def endpoint(self, ident, evidence):
        return {"endpoint": self.nodes[ident]["ref"], "evidence_ids": sorted({row["id"] for row in evidence}),
                "evidence": evidence}

    def method_support(self, ident):
        return [{"id": eid, "role": "method", "paper_id": self.evidence[eid]["paper_id"]}
                for eid in self.nodes[ident]["evidence_ids"] if eid in self.evidence]

    def citations(self, anchors):
        paper_ids = {pid for ident in anchors for pid in self.nodes[ident]["paper_ids"]}
        stubs = {ident for ident in anchors if self.nodes[ident]["ref"]["kind"] == "ReferencedPaper"}
        if not paper_ids:
            return
        matches = [row for row in self.library.citations if paper_ids.intersection((row["citing_id"], row["cited_id"]))]
        # Prioritize citations among the selected sources, then retain observed incoming and outgoing links.
        matches.sort(key=lambda row: (row["cited_id"] not in stubs,
                                      -(row["citing_id"] in paper_ids) - (row["cited_id"] in paper_ids),
                                      row["citing_id"], row["cited_id"], row["source"]))
        for row in matches[:self.limit]:
            subject, obj = row["citing_id"], row["cited_id"]
            ident = "citation:" + fingerprint([subject, obj, row["source"]])
            self.edge("CITES", subject, obj, status="metadata_only", id=ident, source=row)
        self.trace("citations", sorted(paper_ids), len(matches), min(self.limit, len(matches)),
                   truncated=len(matches) > self.limit)

    def same_paper(self, anchors):
        methods = {i for i in self.selected if self.nodes[i]["ref"]["kind"] == "Method"}
        focus = methods.intersection(anchors)
        contextual_papers = {pid for ident in anchors if self.nodes[ident]["ref"]["kind"] in {"Paper", *CONTEXT_KINDS}
                             for pid in self.nodes[ident]["paper_ids"]}
        pairs = set()
        for ident in methods:
            pid, = self.nodes[ident]["paper_ids"]
            if pid not in contextual_papers:
                continue
            pairs.update(tuple(sorted((ident, other))) for other in self.owned[pid]["Method"]
                         if other != ident and other in methods)
        ranked = sorted(pairs, key=lambda p: (-len(focus.intersection(p)), p))
        for subject, obj in ranked[:self.limit]:
            pid, = self.nodes[subject]["paper_ids"]
            support = [self.endpoint(ident, self.method_support(ident)) for ident in (subject, obj)]
            self.edge("SAME_PAPER_CONTEXT", subject, obj, status="derived", support=support,
                      direction="undirected", paper_id=pid)
        self.trace("same_paper_context", anchors, len(ranked), min(len(ranked), self.limit),
                   truncated=len(ranked) > self.limit)

    def bundle(self, resolved):
        for ident, node in self.selected.items():
            if node["review_status"] in {"catalog_only", "citation_only"}:
                reason = ("Only catalog information is available for this paper." if node["review_status"] == "catalog_only"
                          else "A bibliographic citation points to a paper outside the catalog.")
                self.leads.append({"paper_id": ident, "ref": node["ref"], "review_status": node["review_status"],
                                   "reason": reason})
        if any(row["truncated"] for row in self.retrieval):
            self.issue("retrieval_truncated", "One or more retrieval channels reached a recorded result limit.")
        if not any(n["review_status"] == "reviewed" for n in self.selected.values()):
            self.issue("no_reviewed_material", "The selected queries returned no reviewed source material.")
        return {"schema_version": 1, "request": self.request, "view": self.view, "resolved": resolved,
                "status": "partial" if self.issues else "ok", "nodes": list(self.selected.values()),
                "edges": self.edges, "evidence": [self.evidence[i] for i in self.selected if i in self.evidence],
                "leads": self.leads, "retrieval": self.retrieval, "issues": self.issues}


def _graph_entries(material, relate, entries, terms):
    if material.withdrawals_changed:
        material.issue("graph_withdrawal_mismatch", "The release graph has not been verified against these withdrawals.")
        material.trace("graph", [], None, 0, status="withdrawal_mismatch")
        return False
    if not relate:
        material.issue("graph_unavailable", "Set PATH or --relate to query the selected release graph.")
        material.trace("graph", [], None, 0, status="unavailable")
        return False
    ids = []
    for entry in entries:
        if entry["kind"] == "text" and entry["text"].strip().startswith(("mechanism:", "relation:")):
            ids.append(entry["text"].strip())
        elif (entry["kind"] == "ref" and entry["ref"]["kind"] in {"Mechanism", "Assertion"}
              and entry["ref"].get("view_id", material.view["id"]) == material.view["id"]):
            ids.append(entry["ref"]["id"])
    counts = material.view["coverage"]["graph_counts"]
    if not ids and not (terms and counts.get("mechanisms")):
        return True
    try:
        exact, mechanisms, truncated = explore_graph.entry_nodes(relate, material.library.directory / "pilot.rl",
                                                                ids, bool(terms and counts.get("mechanisms")))
    except GRAPH_ERRORS as error:
        material.issue("graph_unavailable", str(error))
        material.trace("graph_entries", ids, None, 0, status="unavailable")
        return False
    for row in mechanisms:
        fields = row["fields"]
        material.node("Mechanism", fields["id"], [], fields)
    for row in exact:
        fields = row["fields"]
        kind = "Mechanism" if "Mechanism" in row["labels"] else "Assertion"
        material.node(kind, fields["id"], [], fields, status="reviewed" if kind == "Mechanism" else "unavailable")
    matched = len({row["fields"]["id"] for row in exact + mechanisms})
    material.trace("graph_entries", {"ids": ids, "mechanism_terms": terms}, None if truncated else matched, matched,
                   limit=explore_graph.ROW_LIMIT, truncated=truncated, status="ok" if matched else "empty")
    return True


def _locate_entry(material, text, ids, location):
    if not (location["version"] or location["fragment"]):
        papers = [i for i in ids if material.nodes[i]["ref"]["kind"] == "Paper"]
        return (papers if url_key(text) and papers else ids), None
    version = location["version"]
    papers = {pid for i in ids for pid in material.nodes[i]["paper_ids"]}
    documents = [ident for pid in sorted(papers) for ident in material.owned[pid]["Document"]]
    if version:
        documents = [i for i in documents if material.nodes[i]["fields"]["version"] == version]
        papers = {pid for pid in papers if material.nodes[pid]["fields"].get("version") == version}
        papers.update(pid for i in documents for pid in material.nodes[i]["paper_ids"])
        if not papers:
            return ids, "source_version_unavailable"
    if not location["fragment"]:
        return sorted(papers), None
    pinned = [i for i in documents if url_key(material.nodes[i]["fields"]["url"]) == url_key(text)]
    evidence = [eid for doc_id in pinned for eid in material.owned[material.nodes[doc_id]["paper_ids"][0]]["Evidence"]
                if material.evidence[eid]["document_id"] == doc_id
                and (material.evidence[eid]["page"], material.evidence[eid]["anchor"]) == (location["page"], location["anchor"])]
    return (evidence, None) if evidence else (pinned or sorted(papers) or ids, "source_locator_unavailable")


def _resolve(material, entries, aliases_by_key, hits):
    resolved, anchors = [], []
    ranked = sorted((hit for rows in hits.values() for hit in rows), key=lambda hit: hit[1])
    ranked.sort(key=lambda hit: hit[0], reverse=True)
    for index, entry in enumerate(entries):
        location, issue = None, None
        if entry["kind"] == "ref":
            ref = entry["ref"]
            ident = ref["id"]
            matched_by = "stable_id"
            if ref.get("view_id", material.view["id"]) != material.view["id"]:
                ids, issue = [], "view_changed"
            else:
                node = material.nodes.get(ident)
                ids = [ident] if node and node["ref"]["kind"] == ref["kind"] else []
        else:
            text = entry["text"].strip()
            if text in material.nodes:
                matched_by, ids = "stable_id", [text]
            else:
                matched_by, found = exact_alias(aliases_by_key, text)
                ids = sorted(found)
                location = requested_location(text)
                if ids:
                    ids, issue = _locate_entry(material, text, ids, location)
                elif topical(text):
                    matched_by = "content"
                    ids = [ident for _, ident, qs in ranked if text in qs]
                    if not ids and text == material.request["question"].strip():
                        matched_by = "query_terms"
                        ids = [ident for _, ident, _ in ranked]
        matches = ids[:material.limit]
        status = ("missing" if not ids else "candidates" if len(ids) != 1 or issue or
                  matched_by in {"content", "query_terms"} else "exact")
        row = {"entry_index": index, "status": status, "refs": [material.nodes[i]["ref"] for i in matches],
               "matched_by": matched_by if matches else None}
        if location and any(location.values()):
            row["requested_location"] = location
        if issue or status == "missing":
            material.issue(issue or "entry_missing", {
                "view_changed": "The reference is bound to a different view. Supply a reference for the selected view to recheck it.",
                "source_version_unavailable": "The paper is identifiable, but the requested edition is outside this view.",
                "source_locator_unavailable": "No published witness binds the requested locator to the selected document.",
                None: "The entry did not resolve in the selected local view.",
            }[issue], matches, entry_index=index)
        resolved.append(row)
        material.trace("entry", entry, len(ids), len(matches), status=status, truncated=len(ids) > material.limit)
        for ident in matches:
            material.choose(ident)
        if not issue:
            anchors.extend(matches)
    return resolved, anchors


def _assertion(material, row):
    fields = dict(row["fields"])
    ident = fields["id"]
    subject, obj = row["subject"], row["object"]["id"]
    if fields["kind"] == "USES_MECHANISM" and obj not in material.nodes:
        material.node("Mechanism", obj, [], row["object"])
    evidence = row["evidence"]
    truncated = len(evidence) > explore_graph.SUPPORT_LIMIT
    if (truncated or not evidence or subject not in material.nodes or obj not in material.nodes
            or ident != "relation:" + fingerprint([fields["kind"], subject, obj])
            or any(ref["id"] not in material.evidence or any(
                ref[key] != material.evidence[ref["id"]][key] for key in (*SOURCE_KEYS, *LOCATOR_KEYS)) for ref in evidence)):
        material.issue("assertion_support_missing", "The published assertion could not be bound to all of its witnesses.",
                       [ident, subject, obj], assertion_id=ident, truncated=truncated)
        return None
    for key in ("reported_conditions", "open_conditions", "costs", "review_provenance"):
        if isinstance(fields.get(key), str):
            fields[key] = strict_loads(fields[key])
    by_endpoint = []
    same_paper = material.nodes[subject]["paper_ids"] == material.nodes[obj]["paper_ids"]
    for endpoint in (subject, obj):
        node = material.nodes[endpoint]
        refs = [ref for ref in evidence if ref["paper_id"] in node["paper_ids"]
                and (not same_paper or node["ref"]["kind"] != "Method" or ref["id"] in node["evidence_ids"])]
        by_endpoint.append(material.endpoint(endpoint, refs))
    if fields["kind"] in LINEAGE and not all(row["evidence_ids"] for row in by_endpoint):
        material.issue("endpoint_evidence_missing", "A lineage assertion has no separately attributable witness for one endpoint.",
                       [subject, obj], assertion_id=ident)
    owners = {r["paper_id"] for r in evidence}
    owners.update(material.nodes[subject]["paper_ids"])
    if fields["kind"] != "USES_MECHANISM":
        owners.update(material.nodes[obj]["paper_ids"])
    was_selected = material.selected.pop(ident, None)
    material.node("Assertion", ident, sorted(owners), {**fields, "subject_id": subject, "object_id": obj,
                                                      "evidence": evidence}, sorted({r["id"] for r in evidence}))
    if was_selected:
        material.choose(ident)
    return fields["kind"], subject, obj, by_endpoint


def _shared(material, assertions, anchors):
    uses = defaultdict(list)
    for ident, (kind, subject, obj, support) in assertions.items():
        if kind == "USES_MECHANISM":
            uses[obj].append((subject, ident, support[0]))
    pairs = []
    focus = set(anchors)
    for mechanism, users in uses.items():
        for left, right in combinations(sorted(users, key=lambda row: row[0]), 2):
            methods = (left[0], right[0])
            if (material.nodes[methods[0]]["paper_ids"] != material.nodes[methods[1]]["paper_ids"]
                    and (mechanism in focus or focus.intersection(methods))):
                pairs.append((mechanism, left, right))
    pairs.sort(key=lambda row: (-len(focus.intersection((row[1][0], row[2][0]))), row[0], row[1][0], row[2][0]))
    for mechanism, left, right in pairs[:material.limit]:
        subject, first, source = left
        obj, second, target = right
        _select_assertion(material, first, assertions[first])
        _select_assertion(material, second, assertions[second])
        material.edge("SHARED_MECHANISM", subject, obj, status="derived", direction="undirected",
                      assertions=[first, second], support=[source, target], mechanism_id=mechanism,
                      mechanism_ref=material.nodes[mechanism]["ref"])
    material.trace("shared_mechanism", anchors, len(pairs), min(len(pairs), material.limit),
                   truncated=len(pairs) > material.limit)


def _select_assertion(material, ident, assertion):
    kind, subject, obj, support = assertion
    if kind == "USES_MECHANISM":
        mechanism = material.nodes[obj]
        mechanism["paper_ids"] = sorted(set(mechanism["paper_ids"]) | set(material.nodes[subject]["paper_ids"]))
        mechanism["evidence_ids"] = sorted(set(mechanism["evidence_ids"]) | set(support[0]["evidence_ids"]))
    for item in (ident, subject, obj):
        material.choose(item)


def _relations(material, relate, anchors, enabled):
    if not enabled:
        return
    graph = material.library.directory / "pilot.rl"
    owners = {pid for ident in anchors for pid in material.nodes[ident]["paper_ids"]}
    selected = list(dict.fromkeys([*anchors, *(i for i, node in material.selected.items()
                                               if owners.intersection(node["paper_ids"]))]))
    kinds = {"Paper", "Method", "Mechanism"}
    seeds = [i for i in selected if material.nodes[i]["ref"]["kind"] in kinds]
    exact = [i for i in dict.fromkeys(anchors) if material.nodes[i]["ref"]["kind"] == "Assertion"]
    cap = explore_graph.ROW_LIMIT
    frontier = seeds[:cap]
    if not (frontier or exact):
        material.trace("graph", [], None, 0, status="not_run")
        return
    try:
        direct, peers, truncated = explore_graph.neighbors(relate, graph, frontier)
        priority = {ident: i for i, ident in enumerate(frontier)}
        for group in (direct, peers):
            group.sort(key=lambda row: (min(priority[seed] for seed in row["seeds"]), row["id"]))
        kinds_by_id = {i: material.nodes[i]["fields"]["kind"] for i in exact}
        for group in (direct, peers):
            budget = defaultdict(int)
            for row in group:
                ident, kind = row["id"], row["kind"]
                # Keep enough support to form a shared-mechanism pair at limit=1.
                if ident not in kinds_by_id and budget[kind] < 2 * material.limit:
                    kinds_by_id[ident] = kind
                    budget[kind] += 1
        rows = explore_graph.details(relate, graph, kinds_by_id) if kinds_by_id else []
    except GRAPH_ERRORS as error:
        material.issue("graph_unavailable", str(error))
        material.trace("graph", frontier, None, 0, status="unavailable")
        return
    assertions = {}
    for row in rows:
        if bound := _assertion(material, row):
            assertions[row["fields"]["id"]] = bound
    for ident in sorted(set(exact) - assertions.keys()):
        material.issue("assertion_unavailable", "The requested assertion has no usable bound graph details.", [ident])
    candidates = defaultdict(dict)
    for ident in exact:
        candidates[kinds_by_id[ident]][ident] = None
    for row in direct:
        candidates[row["kind"]][row["id"]] = None
    for kind, ids in candidates.items():
        limit = max(material.limit, sum(i in ids for i in exact))
        chosen = [i for i in ids if i in assertions][:limit]
        for ident in chosen:
            _, subject, obj, support = assertions[ident]
            _select_assertion(material, ident, assertions[ident])
            material.edge(kind, subject, obj, status="reviewed", assertions=[ident], support=support, id=ident)
        material.trace("assertions", frontier, None if truncated else len(ids), len(chosen), limit=limit,
                       kind=kind, truncated=truncated or len(ids) > limit)
    _shared(material, assertions, frontier)
    graph_hits = len({row["id"] for row in direct + peers} | set(exact))
    cut = truncated or len(seeds) > cap or len(kinds_by_id) < graph_hits
    material.trace("graph", frontier, None if truncated or len(seeds) > cap else graph_hits, len(assertions),
                   limit=cap, truncated=cut, status="ok" if graph_hits else "empty", seed_total=len(seeds))
    if not any(assertions[ident][0] in LINEAGE | {"USES_MECHANISM"} for ident in assertions):
        material.issue("no_reviewed_relationships", "No reviewed method relationships were returned for this graph query.")


def _draft_catalogs(library):
    # Publication adds conflict receipts to catalog rows after the archive is locked.
    catalog = library.base_catalog
    before_conflicts = {pid: {k: v for k, v in row.items() if k != CATALOG_LOCK} for pid, row in catalog.items()}
    return {fingerprint(before_conflicts): "catalog_without_release_conflict_locks",
            fingerprint(catalog): "release_catalog"}


def _draft_leads(material, draft, anchors, terms, catalogs):
    try:
        summary = draft.summary() if terms else {}
    except DRAFT_ERRORS as error:
        material.issue("draft_search_unavailable", str(error))
        material.trace("draft_content", terms, None, 0, status="unavailable")
        summary = {}
    owners = [pid for ident in anchors for pid in material.nodes[ident]["paper_ids"] if pid in material.library.catalog]
    hits = lexical_hits(((pid, False, [value["title"], value["search_text"]])
                         for pid, value in summary.items() if pid in material.library.catalog), terms)
    matches = {pid: list(qs) for _, pid, qs in hits}
    candidates = list(dict.fromkeys([*owners, *matches]))
    checked = {}
    rows = []
    for paper_rank, pid in enumerate(candidates[:material.limit]):
        try:
            paper = draft.paper(pid)
        except DRAFT_ERRORS as error:
            material.issue("draft_source_unavailable", str(error), [pid])
            continue
        if not paper:
            if pid in summary:
                material.issue("draft_source_unavailable", "No current draft items could be bound to their locked sources.", [pid])
            continue
        source = paper["document"]
        archive = material.library.base_catalog.get(pid, {}).get("archive_source")
        if archive and any(source[k] != archive[k] for k in ("url", "sha256", "format")):
            material.issue("draft_source_mismatch", "The draft source differs from the selected offline archive pin.", [pid])
            continue
        revision = paper["fact_revision_id"]
        checked[pid] = {"fact_revision_id": revision, "draft_tag": paper["draft_tag"], "source_sha256": source["sha256"]}
        receipt = material.library.projection_receipts.get(pid, {})
        published = (receipt.get("items", {}) if revision == receipt.get("fact_revision_id")
                     and material.nodes[pid]["review_status"] == "reviewed" else {})
        items = [item for item in paper["items"] if item["id"] not in published]
        rows.extend((rank, paper_rank, {
            "paper_id": pid, "item_id": item["id"], "fact_revision_id": revision,
            "review_status": item["review_status"], "reason": "A source-checked draft item can guide further reading.",
            "matched_by": "paper_context" if pid in owners else "content", "query_terms": matches.get(pid, []),
            "source": {**source, **item.get("evidence", {})}, "fields": item,
        }) for rank, item in enumerate(items))
    rows.sort(key=lambda row: row[:2])
    for _, _, lead in rows[:material.limit]:
        material.choose(lead["paper_id"])
        material.leads.append(lead)
    papers_truncated = len(candidates) > material.limit
    material.trace("draft_papers", {"paper_ids": sorted(set(owners)), "query_terms": terms},
                   None if papers_truncated else len(checked), len(checked),
                   truncated=papers_truncated, candidate_total=len(candidates),
                   status="ok" if checked else "empty")
    material.trace("draft_items", list(checked), None if len(candidates) > material.limit else len(rows),
                   min(len(rows), material.limit), truncated=len(rows) > material.limit or len(candidates) > material.limit,
                   status="ok" if rows else "empty")
    withdrawals_sha256 = fingerprint(draft.withdrawals)
    bindings = {path: {"catalog_sha256": sha, "status": catalogs.get(sha, "unlocked")}
                for path, sha in draft.catalog_bindings.items()}
    material.view["draft_snapshot"] = {
        "id": fingerprint([material.view["id"], bindings, withdrawals_sha256, checked]),
        "status": "available", "catalog_bindings": bindings, "revisions": checked,
        "withdrawals_sha256": withdrawals_sha256, "withdrawal_count": len(draft.withdrawals),
    }
    if any(binding["status"] == "unlocked" for binding in bindings.values()):
        material.issue("draft_catalog_unlocked", "The selected authoring ledger exposes no catalog lock.")


def fetch(library, request, *, relate=None, draft_reader=None):
    """Return a JSON-serializable MaterialBundle from one local publication view."""
    validate_request(request)
    entries = request.get("entries", [])
    with ExitStack() as snapshots:
        draft, draft_error = None, None
        if draft_reader is not None:
            catalogs = _draft_catalogs(library)
            try:
                draft = snapshots.enter_context(draft_reader.snapshot(
                    known_withdrawals=library.withdrawals, expected_catalogs=catalogs))
                if len(draft.catalog_bindings) != len(draft_reader.workspaces):
                    raise ValueError("A selected authoring workspace has no readable progress.sqlite3")
            except DRAFT_ERRORS as error:
                draft_error = str(error)
        material = _Material(library, request, draft)
        if draft_error:
            workspaces = [str(path) for path in draft_reader.workspaces]
            material.view["draft_snapshot"] = {"status": "unavailable", "workspaces": workspaces,
                                                "withdrawals_sha256": fingerprint(draft.withdrawals) if draft else None}
            material.issue("draft_unavailable", draft_error)
            material.trace("draft_papers", workspaces, None, 0, status="unavailable")
        expected_view = request.get("expected_view_id", material.view["id"])
        if expected_view != material.view["id"]:
            material.issue("view_changed", "The selected release or local catalog differs from the expected view.",
                           expected_view_id=expected_view, current_view_id=material.view["id"])

        terms = list(dict.fromkeys(text.strip() for text in
                                  [request["question"], *request.get("query_terms", []),
                                   *(entry["text"] for entry in entries if entry["kind"] == "text")]
                                  if text.strip() not in material.nodes and topical(text.strip())))
        graph_enabled = _graph_entries(material, relate, entries, terms)
        aliases_by_key = aliases(material.nodes) if any(
            entry["kind"] == "text" and entry["text"].strip() not in material.nodes for entry in entries) else {}
        hits = material.content(terms)
        resolved, anchors = _resolve(material, entries, aliases_by_key, hits)
        anchors = list(dict.fromkeys([*anchors, *(i for rows in hits.values() for _, i, _ in rows[:material.limit])]))
        for ident in anchors:
            material.choose(ident)
        material.context(anchors)
        material.same_paper(anchors)
        _relations(material, relate, anchors, graph_enabled)
        material.citations(anchors)
        if draft is not None and draft_error is None:
            _draft_leads(material, draft, anchors, terms, catalogs)

    if draft is not None:
        with draft_reader.snapshot(known_withdrawals=library.withdrawals, expected_catalogs=catalogs) as current:
            if current.withdrawals != draft.withdrawals or current.catalog_bindings != draft.catalog_bindings:
                raise RuntimeError("The selected authoring catalog or withdrawals changed during exploration. Repeat fetch.")
    return material.bundle(resolved)

"""Read-only city views projected from a checksummed Crossroads release."""

from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path

from paper_catalog import PaperCatalog, open_ledger, source_link
from presentation import EN, HAN, chinese
from records import fingerprint, projection


CONFIG = Path(__file__).with_name("city_config")


def localized(text, lang):
    """Use the existing reviewed translations, retaining the recorded text when absent."""
    if not text:
        return text
    return chinese(text) if lang == "zh" else EN.get(text, text)


def unique(items):
    return list(dict.fromkeys(items))


class CityData:
    def __init__(self, pack_path, aliases=None, ai_path=None):
        self.catalog = PaperCatalog(Path(pack_path), aliases or {}, set())
        self.manifest, ledger = self.catalog.load()
        self.catalog.atlas_ids = self.catalog.reviewed.keys()
        witnesses = {w["id"]: w for rows in self.catalog.witnesses.values() for w in rows}
        with open_ledger(ledger) as db:
            cursor = db.execute("SELECT data FROM citation ORDER BY citing, cited, source")
            citations = (json.loads(row[0]) for row in cursor)
            self._prepare(witnesses, citations, ai_path)
        if self.counts["openalex_citations"] != self.manifest["counts"]["openalex_citations"]:
            raise ValueError("Release citation count differs from manifest")

    @classmethod
    def from_snapshot(cls, records, version, cutoff, aliases=None, ai_path=None, *, latest_only=False):
        """Use the exact immutable-by-publication inputs retained by LiveSync.snapshot.

        Do not combine the eagerly refreshed catalog with a graph built at an
        earlier revision. The graph can preserve older reviewed versions for
        both endpoints of a cross-paper assertion.
        """
        self = cls.__new__(cls)
        by_paper = defaultdict(list)
        for witness in records.witnesses.values():
            by_paper[witness["paper_id"]].append(witness)
        papers, citations = records.papers, records.citations
        if latest_only:
            papers = {pid: papers[pid] for pid in records.reviews}
            citations = [row for row in citations if row["citing_id"] in papers and
                         (row["cited_id"] in papers or row["cited_id"] not in records.papers)]
        self.catalog = PaperCatalog(None, aliases or {}, records.reviews.keys())
        self.catalog.set_records(version, cutoff, papers, records.reviews, by_paper, records.source_conflicts)
        self._prepare(records.witnesses, citations, ai_path, records.blocked_relations)
        return self

    def _prepare(self, witnesses, citations, ai_path, blocked=None):
        self.witnesses = witnesses
        self.paper_edges = defaultdict(list)
        self.concept_edges = defaultdict(list)
        self.paper_concepts = defaultdict(list)
        self.concepts = {}
        self.representatives = json.loads((CONFIG / "representatives.json").read_text())["papers"]
        self.ai_available = False
        self.world_cache = {}

        nodes, _ = projection(self.catalog.papers, self.catalog.reviewed)
        if blocked:
            nodes["relations"] = [row for row in nodes["relations"]
                                  if (row["kind"], row["subject"], row["object"]) not in blocked]
            used = {row["object"] for row in nodes["relations"] if row["kind"] == "USES_MECHANISM"}
            nodes["mechanisms"] = [row for row in nodes["mechanisms"] if row["id"] in used]
        self.counts = {"openalex_citations": self._index_citations(citations),
                       "mechanisms": len(nodes["mechanisms"]), "methods": len(nodes["methods"]),
                       "findings": len(nodes["findings"]), "reviewedRelations": len(nodes["relations"])}
        self._index_reviews(nodes)
        if ai_path is not None:
            self._index_inference(Path(ai_path))

    def _index_citations(self, rows):
        count = 0
        for row in rows:
            citing, cited = row["citing_id"], row["cited_id"]
            external = cited not in self.catalog.papers
            if citing not in self.catalog.papers:
                raise ValueError("Missing citing paper: " + citing)
            work = row.get("cited_openalex_id", "").rsplit("/", 1)[-1]
            source = row["source"]
            edge = {
                "id": "citation:" + fingerprint([citing, cited, source]),
                "group": "citation", "kind": "CITES", "source": source,
                "sourcePaperId": citing, "targetPaperId": cited, "subject": citing, "object": cited,
                "external": external, "evidenceIds": [], "evidenceRoles": [], "scope": "",
                "sourceUrl": source_link(row.get("source_url")), "retrievedAt": row.get("retrieved_at"),
                "targetUrl": "https://openalex.org/" + work if work else "",
                "observations": row.get("observations", []),
            }
            self._paper_edge(edge)
            count += 1
        return count

    def _paper_edge(self, edge):
        self.paper_edges[edge["sourcePaperId"]].append(edge)
        target = edge["targetPaperId"]
        if target in self.catalog.papers and target != edge["sourcePaperId"]:
            self.paper_edges[target].append(edge)

    def _index_reviews(self, nodes):
        for kind in ("method", "finding", "mechanism"):
            for row in nodes[kind + "s"]:
                cid = row["id"]
                pid = row.get("paper_id")
                self.concepts[cid] = {
                    "id": cid, "type": kind, "paperId": pid,
                    "name": row.get("name") or row.get("claim"), "description": row.get("operation") or row.get("claim") or "",
                    "evidenceIds": row.get("evidence_ids", []),
                    **{key: row.get(key, "") for key in ("phase", "bottleneck", "quality_kind", "quality_reference")},
                    **{key: row.get(key, []) for key in ("conditions", "costs")},
                }
                if kind == "finding":
                    self.concepts[cid].update(findingKind=row["kind"], metrics=json.loads(row["metrics_json"]))
                if pid:
                    self.paper_concepts[pid].append(cid)
                    self.concept_edges[cid].append({
                        "id": "owns:" + cid, "kind": "DESCRIBES" if kind == "method" else "REPORTS",
                        "source": "reviewed_record", "subject": pid, "object": cid,
                        "sourcePaperId": pid, "targetPaperId": pid, "scope": "",
                        "evidenceIds": row["evidence_ids"], "evidenceRoles": [],
                    })

        uses = defaultdict(list)
        for row in nodes["relations"]:
            subject, obj, kind = row["subject"], row["object"], row["kind"]
            origin = self.concepts.get(subject, {}).get("paperId", subject)
            target = self.concepts.get(obj, {}).get("paperId", obj)
            roles = row["evidence"]
            edge = {
                "id": row["id"], "group": "citation" if kind == "CITES" else "method",
                "kind": kind, "source": "reviewed_record", "subject": subject, "object": obj,
                "sourcePaperId": origin, "targetPaperId": target, "external": False,
                "evidenceIds": unique(ref["id"] for ref in roles), "evidenceRoles": roles,
                **{key: row[key] for key in ("scope", "kept", "changed", "reported_conditions", "open_conditions", "costs") if key in row},
            }
            for endpoint in (subject, obj):
                if endpoint in self.concepts:
                    self.concept_edges[endpoint].append(edge)
            if kind == "USES_MECHANISM":
                self.paper_concepts[origin].append(obj)
                uses[obj].append(edge)
            else:
                self._paper_edge(edge)

        for cid, members in uses.items():
            self.concepts[cid]["evidenceIds"] = unique(eid for row in members for eid in row["evidenceIds"])
            for left, right in combinations(sorted(members, key=lambda row: row["id"]), 2):
                if left["sourcePaperId"] == right["sourcePaperId"]:
                    continue
                self._paper_edge({
                    "id": left["id"] + "/" + right["id"], "kind": "SHARED", "group": "shared", "conceptId": cid,
                    "source": "reviewed_record", "sourcePaperId": left["sourcePaperId"], "targetPaperId": right["sourcePaperId"],
                    "subject": left["subject"], "object": right["subject"], "scope": self.concepts[cid]["name"],
                    "assertionIds": [left["id"], right["id"]], "scopes": [left["scope"], right["scope"]],
                    "evidenceRoles": left["evidenceRoles"] + right["evidenceRoles"],
                    "evidenceIds": unique(left["evidenceIds"] + right["evidenceIds"]), "external": False,
                })

    def _index_inference(self, path):
        """Optional offline artifact. Never infer similarity at browse time."""
        artifact = json.loads(path.read_text(encoding="utf-8"))
        if artifact["format"] != "crossroads-ai-similarity/1" or artifact["libraryVersion"] != self.catalog.version:
            raise ValueError("Inference artifact belongs to a different library version or format")
        seen = set()
        for row in artifact["relations"]:
            a, b = row["sourcePaperId"], row["targetPaperId"]
            if a == b or a not in self.catalog.papers or b not in self.catalog.papers:
                raise ValueError("Inference endpoints are absent or identical")
            for key in ("id", "generator", "generatedAt", "reason"):
                if not isinstance(row.get(key), str) or not row[key].strip():
                    raise ValueError("Incomplete inference provenance: " + key)
            if not isinstance(row.get("inputIds"), list) or not row["inputIds"] or not all(
                isinstance(i, str) and i.strip() for i in row["inputIds"]
            ):
                raise ValueError("Inference input identifiers missing")
            key = "ai:" + row["id"]
            if key in seen:
                raise ValueError("Duplicate inference ID: " + key)
            seen.add(key)
            self._paper_edge({
                "id": key, "kind": "AI_SIMILAR", "group": "ai", "source": "offline_inference",
                "subject": a, "object": b, "sourcePaperId": a, "targetPaperId": b, "external": False,
                "scope": row["reason"], "evidenceIds": [], "evidenceRoles": [],
                **({"confidence": row["confidence"]} if "confidence" in row else {}),
                **{key: row[key] for key in ("generator", "generatedAt", "inputIds")},
            })
        self.ai_available = True

    def world(self, lang="zh"):
        if lang not in self.world_cache:
            papers = list(self.catalog.prepare(lang).values())
            labels = {row["branchKey"]: row["branch"] for row in papers}
            totals = Counter(row["branchKey"] for row in papers)
            self.world_cache[lang] = {
                "version": self.catalog.version,
                "coverage": {**self.catalog.coverage, "evidence": len(self.witnesses), "citations": self.counts["openalex_citations"],
                             **{key: self.counts[key] for key in ("mechanisms", "methods", "findings", "reviewedRelations")}},
                "domains": [{"id": key, "label": labels[key], "count": totals[key]} for key in sorted(totals)],
                "papers": papers,
            }
        return self.world_cache[lang]

    def _concept_summary(self, cid, lang):
        row = self.concepts[cid]
        paper = row["paperId"]
        representative = self.representatives.get(cid)
        if representative and not any(edge["sourcePaperId"] == representative for edge in self.concept_edges[cid]):
            representative = None
        return {
            **row, "backgroundPaperId": paper or representative,
            "originalReview": {key: row[key] for key in (
                "name", "description", "bottleneck", "conditions", "costs"
            )},
            "bindingType": "source" if paper else "representative" if representative else "unassigned",
            **{key: localized(row[key], lang) for key in ("name", "description", "phase", "bottleneck", "quality_reference")},
            **{key: [localized(s, lang) for s in row[key]] for key in ("conditions", "costs")},
        }

    @staticmethod
    def _relation(row, lang):
        if row["source"] != "reviewed_record":
            return row
        return {
            **row,
            "originalScope": row.get("scope", ""),
            **{key: localized(row[key], lang) for key in ("scope", "changed", "kept") if row.get(key)},
            **{key: [localized(s, lang) for s in row[key]] for key in ("scopes", "reported_conditions", "open_conditions", "costs") if key in row},
        }

    def paper(self, paper_id, lang="zh"):
        summary = self.catalog.prepare(lang).get(paper_id)
        if summary is None:
            return None
        record, doc = self.catalog.reviewed.get(paper_id, ({}, {}))
        conflicts = self.catalog.source_conflicts.get(paper_id, [])
        concepts = [self._concept_summary(cid, lang) for cid in unique(self.paper_concepts.get(paper_id, []))]
        return {
            **summary, "concepts": concepts, "methods": [c for c in concepts if c["type"] == "method"],
            "findings": [c for c in concepts if c["type"] == "finding"],
            "unknowns": [{"originalReview": item, **{k: localized(v, lang) for k, v in item.items()}}
                         for item in record.get("unknowns", [])],
            "relations": [self._relation(edge, lang) for edge in self.paper_edges.get(paper_id, [])],
            "evidence": [self.evidence(w["id"], lang) for w in self.catalog.witnesses.get(paper_id, [])],
            "sourceConflicts": conflicts,
            "version": doc.get("version") or self.catalog.papers[paper_id].get("version"),
            "coverage": {"ai": "available" if self.ai_available else "unavailable",
                         "method": "reviewed" if record else "unreviewed", "citations": "local_index"},
        }

    def concept(self, cid, lang="zh"):
        if cid not in self.concepts:
            return None
        summary = self._concept_summary(cid, lang)
        edges = self.concept_edges[cid]
        related = unique(endpoint for row in edges for endpoint in (row["subject"], row["object"])
                         if endpoint in self.concepts and endpoint != cid)
        pids = unique(pid for row in edges for pid in (row["sourcePaperId"], row["targetPaperId"])
                      if pid in self.catalog.papers)
        paper_rows = self.catalog.prepare(lang)
        evidence_ids = unique(summary["evidenceIds"] + [eid for row in edges for eid in row["evidenceIds"]])
        return {
            **summary, "relatedConcepts": [self._concept_summary(i, lang) for i in related],
            "papers": [paper_rows[pid] for pid in pids], "relations": [self._relation(r, lang) for r in edges],
            "evidence": [self.evidence(eid, lang) for eid in evidence_ids],
        }

    def evidence(self, eid, lang="zh"):
        row = self.witnesses.get(eid)
        if row is None:
            return None
        pid = row["paper_id"]
        doc = self.catalog.reviewed[pid][1]
        locator = row.get("locator") or ""
        edition_locator = localized(locator, lang)
        if lang == "en" and HAN.search(edition_locator):
            if row.get("page"):
                edition_locator = f"PDF page {row['page']}"
            elif row.get("anchor"):
                edition_locator = f"Source section {row['anchor']}"
        return {
            "originalLocator": locator, "locator": edition_locator,
            **{k: row.get(k) for k in ("id", "version", "sha256", "anchor", "page", "needle", "context", "verification", "review")},
            "paperId": pid, "paperTitle": self.catalog.prepare(lang)[pid]["title"], "documentId": row["document_id"],
            "indexSha256": doc.get("index_sha256"), "sourceFormat": doc.get("format"),
            "sourceUrl": source_link(row.get("source_url")), "documentUrl": source_link(doc.get("url")),
            "paraphrase": localized(row["paraphrase"], lang), "originalParaphrase": row["paraphrase"],
        }

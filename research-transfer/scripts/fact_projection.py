"""Compile independently approved facts to the v1 compatibility surface."""

from collections import defaultdict
from dataclasses import dataclass

from fact_review import approved_item, review_origin, visual_review_pending
from fact_validation import required_review_edge, v1_item
from records import evidence_id, endpoint_parts, fingerprint, strict_loads, validate_record
from route_evidence import resolve_evidence


FRESH_REVIEW_REQUIRED = "requires_fresh_review_after_withdrawal"


@dataclass(frozen=True)
class Projection:
    approved: dict
    witnesses: dict
    receipts: dict
    provenance: dict
    invalid_inherited: frozenset


def dependency_key(dep):
    return dep["target_paper_id"], dep["target_revision_id"], dep["target_item_id"]


def inherited_dependencies(paper_id, receipt):
    portable = {tuple(dep) for dep in receipt.get("external_dependencies", ())}
    # Older packs recorded claim-affecting optional bindings only on the item proof.
    portable.update(dependency_key(dep) for item in receipt["items"].values() for dep in item["dependencies"]
                    if dep["target_paper_id"] != paper_id and required_review_edge(dep))
    return portable


def support_groups(deps):
    groups = defaultdict(set)
    for dep in deps:
        if dep["role"] == "backing":
            groups[dep["backing_group"]].add(dependency_key(dep))
    return groups


def inherited_withdrawal_reasons(paper_id, record, receipt, withdrawals):
    """Check the disclosed item frontier without recreating a sealed archive's projection."""
    whole_revision_withdrawn = paper_id in withdrawals.revision_cutoffs
    if not whole_revision_withdrawn and paper_id not in withdrawals.items:
        return {}
    revision = receipt["fact_revision_id"]
    items = receipt["items"]
    visible_ids = {row["id"] for collection in ("methods", "findings", "evidence") for row in record[collection]}
    reasons = {}
    for item_id in sorted(items.keys() | visible_ids):
        reviews = items.get(item_id, {}).get("reviews", ())
        if withdrawals.item_withdrawn(paper_id, item_id):
            reasons[item_id] = "withdrawn"
        elif whole_revision_withdrawn and (not reviews or any(
            withdrawals.review_blocked(paper_id, proof.get("reviewed_at"),
                                       proof.get("origin_revision_id") if "carried_from" in proof else revision)
            for proof in reviews
        )):
            reasons[item_id] = FRESH_REVIEW_REQUIRED
    return reasons


def item_proof(reviews):
    proofs = []
    for _, review in sorted(reviews.items()):
        receipt = strict_loads(review["receipt_data"])
        proof = {key: review[key] for key in ("review_token", "role", "decision", "dependency_digest",
                                              "evidence_digest", "reviewer", "reviewer_family", "context_id",
                                              "reviewed_at")}
        proof.update(receipt_sha256=fingerprint(receipt), attempt_id=receipt.get("attempt_id"))
        if "carried_from" in receipt:
            proof["carried_from"] = receipt["carried_from"]
            proof["origin_revision_id"] = review_origin(receipt, review["fact_revision_id"])
        proofs.append(proof)
    return proofs


class FactProjection:
    def __init__(self, selected, catalog, inherited, withdrawals):
        self.selected = selected
        self.catalog = catalog
        self.inherited = inherited
        self.inherited_dependencies = {pid: inherited_dependencies(pid, receipt) for pid, receipt in inherited.items()}
        self.withdrawals = withdrawals
        self.items, self.deps, self.approvals, self.witnesses = {}, {}, {}, {}
        self.eligible = set()
        self.reasons = {}
        self.narrowing = defaultdict(set)
        self.catalog_only = set()
        self.invalid_inherited = set()

    def collect(self):
        for pid, (revision, root) in sorted(self.selected.items()):
            doc = revision.source
            document_id = f"{pid}@{doc['version']}:{doc['format']}"
            cache = {}
            disputed_excerpts = {entry["prose"]["evidence_id"] for comparisons in revision.validation["comparisons"].values()
                                 for entry in comparisons if entry["status"] == "disputed"}
            for item_id, item in revision.items.items():
                key = pid, revision.revision_id, item_id
                self.items[key] = item
                self.deps[key] = revision.dependencies.get(item_id, [])
                receipts = approved_item(revision, item_id, self.withdrawals)
                self.approvals[key] = receipts
                comparisons = revision.validation["comparisons"].get(item_id, [])
                if self.withdrawals.item_withdrawn(pid, item_id):
                    self.reasons[key] = "withdrawn"
                elif visual_review_pending(revision, item_id):
                    self.reasons[key] = "visual_review_required"
                elif item_id in disputed_excerpts or any(comparison["status"] == "disputed" for comparison in comparisons):
                    self.reasons[key] = "unresolved_source_dispute"
                elif not receipts:
                    needs_fresh = pid in self.withdrawals.revision_cutoffs and approved_item(revision, item_id)
                    self.reasons[key] = FRESH_REVIEW_REQUIRED if needs_fresh else "missing_or_disputed_review"
                elif item["kind"] == "relation" and item["v1"]["kind"] == "USES_MECHANISM":
                    self.reasons[key] = "within_paper_mechanism_only"
                else:
                    if item["kind"] == "evidence":
                        if not revision.validation["evidence_checks"][item_id]["matched"]:
                            self.reasons[key] = "v1_evidence_unavailable"
                            continue
                        ref = {**v1_item(item), "id": evidence_id(pid, item_id), "document_id": document_id}
                        checked = resolve_evidence(ref, {**doc, "id": document_id, "paper_id": pid}, doc, root, cache=cache)
                        if checked["verification"] != "verified":
                            self.reasons[key] = "v1_evidence_unavailable"
                            continue
                        self.witnesses[key] = {**ref, **checked, "paper_id": pid, "version": doc["version"],
                                               "sha256": doc["sha256"], "review": {
                                                   "kind": "item_review", "decision": "verified",
                                                   "reviews": item_proof(receipts),
                                               }}
                    self.eligible.add(key)

    def external_items(self):
        known = {}
        for pid, receipt in self.inherited.items():
            if pid in self.invalid_inherited:
                continue
            for item_id, row in receipt.get("items", {}).items():
                known[(pid, receipt["fact_revision_id"], item_id)] = row
        return known

    def grounded(self, alive, external):
        # Least fixed point. Scope dependencies constrain visibility but cannot create support.
        grounded = {key for key, row in external.items() if row.get("grounded")}
        while True:
            prior = set(grounded)
            for key in sorted(alive - grounded):
                item = self.items[key]
                deps = self.deps[key]
                groups = support_groups(deps)
                if item["kind"] == "evidence":
                    supported = item["support"] == "substantive"
                elif groups:
                    supported = any(group <= grounded for group in groups.values())
                else:
                    supported = any(dep["role"] == "evidence" and dependency_key(dep) in grounded for dep in deps)
                if supported:
                    grounded.add(key)
            if prior == grounded:
                return grounded

    def relation_closed(self, key, remaining, external):
        data = self.items[key]["v1"]
        pid = key[0]
        deps = self.deps[key]
        members = {(dependency_key(dep), dep["role"]) for dep in deps if dep["role"] in ("endpoint", "evidence")}
        for endpoint in (data["subject"], data["object"]):
            owner, method = endpoint_parts(endpoint)
            if owner == pid and not method:
                continue
            candidates = [target for target, role in members if role == "endpoint" and target[0] == owner
                          and (not method or target[2] == method)]
            if not any(target in remaining and (not method or
                      (self.items.get(target) or external.get(target, {})).get("kind") == "method")
                       for target in candidates):
                return False
        return all(any(target in remaining and role == "evidence" and target[0] == ref["paper_id"]
                       and target[2] == ref["id"] and
                       (self.items.get(target) or external.get(target, {})).get("kind") == "evidence"
                       for target, role in members) for ref in data["evidence"])

    def close(self):
        alive = set(self.eligible)
        while True:
            external = self.external_items()
            remaining = alive | external.keys()
            grounded = self.grounded(alive, external)
            dropped = {}
            for key in sorted(alive):
                kind = self.items[key]["kind"]
                if kind != "evidence" and key not in grounded:
                    dropped[key] = "no_grounded_backing"
                    continue
                for dep in self.deps[key]:
                    target = dependency_key(dep)
                    role = dep["role"]
                    if role == "optional" and dep["affects_claim"] and target not in grounded:
                        dropped[key] = "claim_narrowing_requires_review"
                        self.narrowing[key[0]].add(key[2])
                        break
                    if role not in ("optional", "backing") and target not in remaining:
                        dropped[key] = "missing_" + role
                        break
                if key not in dropped and kind == "relation" and not self.relation_closed(key, remaining, external):
                    dropped[key] = "unbound_relation_endpoint_or_evidence"
            next_alive = alive - dropped.keys()
            counts = defaultdict(set)
            for key in next_alive:
                counts[key[0]].add(self.items[key]["kind"])
            new_catalog_only = {pid for pid in self.selected if not {"method", "finding", "evidence"} <= counts[pid]}
            next_alive = {key for key in next_alive if key[0] not in new_catalog_only}
            self.catalog_only |= new_catalog_only
            self.reasons.update(dropped)

            # An inherited projection is sealed at its original item frontier. If its
            # exact support changed, require the authoring ledger to compile a new subset.
            portable = self.external_items()
            invalid = {pid for pid, dependencies in self.inherited_dependencies.items()
                       if pid not in self.invalid_inherited and not dependencies <= next_alive | portable.keys()}
            if next_alive == alive and not invalid:
                return alive, grounded
            alive = next_alive
            self.invalid_inherited |= invalid

    def used_deps(self, key, alive, grounded):
        deps = self.deps[key]
        groups = support_groups(deps)
        viable = {group for group, targets in groups.items() if targets <= grounded}
        return [dep for dep in deps if dependency_key(dep) in alive and
                (dep["role"] != "backing" or dep["backing_group"] in viable)]

    def retained_items(self, alive, grounded):
        # Unreferenced evidence is removed only after every paper and relation has closed.
        roots = {key for key in alive if self.items[key]["kind"] in ("method", "finding", "unknown", "relation")}
        external = self.external_items()
        for pid, dependencies in self.inherited_dependencies.items():
            if pid not in self.invalid_inherited:
                roots.update(dependencies & alive)
        visited, todo = set(), list(roots)
        while todo:
            key = todo.pop()
            if key in visited:
                continue
            visited.add(key)
            for dep in self.used_deps(key, alive | external.keys(), grounded):
                target = dependency_key(dep)
                if target in alive and required_review_edge(dep):
                    todo.append(target)
        return visited

    def compile(self):
        self.collect()
        alive, grounded = self.close()
        retained = self.retained_items(alive, grounded)
        by_paper = defaultdict(list)
        for key in sorted(retained):
            by_paper[key[0]].append(key)
        approved, witnesses, receipts, provenance = {}, {}, {}, {}
        inherited_items = self.external_items()
        for pid, (revision, _) in sorted(self.selected.items()):
            doc = revision.source
            projected = {"schema_version": "0.1", "paper_id": pid,
                         "document": {key: doc[key] for key in ("version", "url")},
                         **{name: [] for name in ("methods", "findings", "evidence", "relationships", "unknowns")}}
            names = {"method": "methods", "finding": "findings", "evidence": "evidence",
                     "relation": "relationships", "unknown": "unknowns"}
            proofs, external = {}, set()
            for key in by_paper[pid]:
                item = self.items[key]
                item_id, kind = key[2], item["kind"]
                if kind in names:
                    projected[names[kind]].append(v1_item(item))
                if kind == "evidence":
                    witnesses[self.witnesses[key]["id"]] = self.witnesses[key]
                if kind == "relation":
                    relation = item["v1"]
                    rid = "relation:" + fingerprint([relation[k] for k in ("kind", "subject", "object")])
                    provenance[rid] = {"kind": "item_review", "decision": "verified", "fact_revision_id": revision.revision_id,
                                       "item_id": item_id, "reviews": item_proof(self.approvals[key])}
                bindings = [dep for dep in self.used_deps(key, alive | inherited_items.keys(), grounded)
                            if dep["role"] != "optional" or dependency_key(dep) in retained | inherited_items.keys()]
                external.update(dependency_key(dep) for dep in bindings
                                if dep["target_paper_id"] != pid and required_review_edge(dep))
                proofs[item_id] = {"kind": kind, "grounded": key in grounded,
                                   "reviews": item_proof(self.approvals[key]), "dependencies": bindings}
                if kind == "method":
                    proofs[item_id]["method_uid"] = item["method_uid"]
                if kind == "unknown":
                    proofs[item_id]["scope_ref"] = item["scope_ref"]
                if kind == "evidence":
                    proofs[item_id]["matcher_version"] = item["matcher_version"]
                    proofs[item_id]["needle"] = item["v1_projection_needle"]
            status = "catalog_only" if pid in self.catalog_only else "reviewed"
            token = None
            if status == "reviewed":
                validate_record(projected, self.catalog[pid], self.catalog)
                token = fingerprint([projected, doc["sha256"], doc["index_sha256"]])
                public_doc = {key: value for key, value in doc.items() if key not in {"page_images", "visual_pages"}}
                approved[pid] = projected, public_doc
            receipts[pid] = {
                "kind": "derived_projection", "fact_revision_id": revision.revision_id, "status": status,
                "approved_at": revision.approved_at, "source_sha256": doc["sha256"], "index_sha256": doc["index_sha256"],
                "projected_record_token": token, "items": proofs, "external_dependencies": sorted(external),
                "relations": {rid: proof for rid, proof in provenance.items()
                              if proof["fact_revision_id"] == revision.revision_id},
                "reasons": {key[2]: self.reasons[key] for key in sorted(self.reasons) if key[0] == pid},
                "catalog_only_reason": "v1_minimum_method_finding_evidence" if status == "catalog_only" else None,
                "pending_semantic_revision_items": sorted(self.narrowing[pid]),
            }
        return Projection(approved, witnesses, receipts, provenance, frozenset(self.invalid_inherited))

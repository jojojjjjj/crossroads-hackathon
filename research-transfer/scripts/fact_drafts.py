"""Read the current validated 0.2 facts in configured authoring workspaces."""

from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from fact_double_check import double_check_states
from fact_ledger import FactRevision, declaring_mode, matches_workspace_pin, read_revision, read_withdrawals, table_exists
from fact_projection import dependency_key, support_groups
from fact_review import WithdrawalPolicy, approved_item, effective_reviews, visual_review_pending
from fact_validation import normalized, required_review_edge, source_location
from pdf_visual import verify_page_image
from records import canonical, endpoint_parts, fingerprint, strict_loads
from route_evidence import _verified_index, source_url
from sources import digest, locate


_HEADS = """
    SELECT h.paper_id, h.issue, h.source_issues, r.fact_revision_id, r.status, r.legacy_job,
           r.validation_data, s.paper_id AS source_paper_id
    FROM authoring_heads h
    LEFT JOIN fact_revisions r
        ON r.fact_revision_id=h.fact_revision_id AND r.paper_id=h.paper_id
        AND r.source_version_id=h.source_version_id
    LEFT JOIN source_versions s ON s.source_version_id=h.source_version_id
"""
_SOURCE_ERRORS = (OSError, ValueError, TypeError, KeyError, RuntimeError)


@dataclass(frozen=True)
class DraftSummary:
    papers: dict
    withdrawals: tuple


@dataclass(frozen=True)
class _Head:
    workspace: Path
    db: sqlite3.Connection
    revision: FactRevision


class DraftReader:
    """Query selected ledgers from lowest to highest precedence.

    A higher-precedence workspace's authoring head owns the paper, even when
    that head cannot be shown. All configured ledgers contribute withdrawals.
    """

    def __init__(self, workspaces, *, known_withdrawals=(), catalog_sha256=None):
        paths = tuple(Path(path).resolve() for path in workspaces)
        self.workspaces = tuple(reversed(tuple(dict.fromkeys(reversed(paths)))))
        self.known_withdrawals = tuple(known_withdrawals)
        self.catalog_sha256 = catalog_sha256

    @contextmanager
    def snapshot(self, *, known_withdrawals=(), expected_catalogs=()):
        """Keep candidate search and source checks on the same read-only ledger snapshot."""
        with ExitStack() as stack:
            ledgers = []
            catalog_bindings = {}
            withdrawals = {row["withdrawal_id"]: row for row in (*known_withdrawals, *self.known_withdrawals)}
            for workspace in self.workspaces:
                path = workspace / "progress.sqlite3"
                if not path.exists():
                    continue
                db = stack.enter_context(closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)))
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                _, snapshot_id = declaring_mode(db)
                if snapshot_id is not None:
                    raise ValueError("Select an authoring workspace outside the released library")
                row = (db.execute("SELECT fingerprint FROM catalog_lock WHERE singleton=1").fetchone()
                       if table_exists(db, "catalog_lock") else None)
                lock = row["fingerprint"] if row else None
                if ((self.catalog_sha256 is not None and lock != self.catalog_sha256)
                        or (lock is not None and expected_catalogs and lock not in expected_catalogs)):
                    raise ValueError("Authoring workspace was prepared from a different offline catalog")
                catalog_bindings[str(workspace)] = lock
                withdrawals.update((row["withdrawal_id"], row) for row in read_withdrawals(workspace, db=db))
                if table_exists(db, "authoring_heads"):
                    ledgers.append((workspace, db))
            yield _DraftQuery(ledgers, tuple(withdrawals[key] for key in sorted(withdrawals)), catalog_bindings)

    def summary(self):
        """Return searchable current heads without reopening all source files."""
        with self.snapshot() as query:
            return DraftSummary(query.summary(), query.withdrawals)

    def paper_snapshot(self, paper_id):
        """Return the strictly checked draft and its withdrawal epoch."""
        with self.snapshot() as query:
            return query.paper(paper_id), query.withdrawals

    def paper(self, paper_id):
        return self.paper_snapshot(paper_id)[0]

    def page_image_snapshot(self, paper_id, revision_id, item_id):
        """Resolve a visible visual evidence item to the original locked PNG bytes."""
        with self.snapshot() as query:
            draft = query.paper(paper_id)
            if draft is None or draft["fact_revision_id"] != revision_id:
                return None, query.withdrawals
            item = next((item for item in draft["items"] if item["id"] == item_id and "pdf_visual" in item), None)
            if item is None:
                return None, query.withdrawals
            image = query.images[(paper_id, revision_id, item["pdf_visual"]["page"])]
            try:
                data = Path(image["path"]).read_bytes()
            except OSError:
                return None, query.withdrawals
            return (data if digest(data) == image["sha256"] else None), query.withdrawals

    def page_image(self, paper_id, revision_id, item_id):
        return self.page_image_snapshot(paper_id, revision_id, item_id)[0]


class _DraftQuery:
    def __init__(self, ledgers, withdrawals, catalog_bindings):
        self.ledgers = ledgers
        self.withdrawals = withdrawals
        self.catalog_bindings = catalog_bindings
        self.policy = WithdrawalPolicy(withdrawals)
        self.images = {}
        self.indexes = {}

    def _load(self, workspace, db, row):
        paper_id, revision_id = row["paper_id"], row["fact_revision_id"]
        if (row["issue"] or row["source_paper_id"] != paper_id or row["legacy_job"] is not None
                or row["status"] not in {"candidate", "active_approved"}
                or self.policy.revision_withdrawn(paper_id, revision_id)):
            return None
        validation = strict_loads(row["validation_data"])
        if validation.get("requires_semantic_patch") or not db.execute("""
            SELECT 1 FROM attempt_ledger WHERE attempt_id=? AND result_revision_id=? AND paper_id=?
                AND kind='validation' AND role='s2' AND status='verified'
        """, (validation.get("validation_attempt_id"), revision_id, paper_id)).fetchone():
            return None
        revision = read_revision(db, revision_id)
        if not revision.items or ("archive_source" in revision.paper and strict_loads(row["source_issues"])):
            return None
        if not matches_workspace_pin(workspace, revision):
            return None
        return _Head(workspace, db, revision)

    def _head(self, paper_id):
        for workspace, db in reversed(self.ledgers):
            row = db.execute(_HEADS + " WHERE h.paper_id=?", (paper_id,)).fetchone()
            if row is not None:
                return self._load(workspace, db, row)
        return None

    def _heads(self):
        seen = set()
        for workspace, db in reversed(self.ledgers):
            for row in db.execute(_HEADS + " ORDER BY h.paper_id"):
                paper_id = row["paper_id"]
                if paper_id in seen:
                    continue
                seen.add(paper_id)
                selected = self._load(workspace, db, row)
                if selected:
                    yield paper_id, selected

    def _linked_heads(self, paper_id):
        loaded = {}
        pending = {paper_id}
        while pending:
            current = pending.pop()
            selected = self._head(current)
            loaded[current] = selected
            if selected:
                revision = selected.revision
                pending.update(dep["target_paper_id"] for deps in revision.dependencies.values() for dep in deps
                               if dep["target_paper_id"] not in loaded and required_review_edge(dep))
        return {pid: head for pid, head in loaded.items() if head is not None}

    def _validate_evidence(self, selected, item, index):
        revision = selected.revision
        document = revision.source
        location = source_location(item)
        if "pdf_visual" in item:
            page = location["page"]
            image_key = revision.paper_id, revision.revision_id, page
            if image_key not in self.images:
                self.images[image_key] = verify_page_image(selected.workspace / "sources", document, page)
            image = self.images[image_key]
            left, top, right, bottom = location["bbox"]
            if (image["sha256"] != location["image_sha256"] or page > len(index["pages"])
                    or not (0 <= left < right <= image["width"] and 0 <= top < bottom <= image["height"])):
                raise ValueError("Visual evidence differs from its locked PDF page")
            return {"kind": "pdf_visual", "locator": f"PDF page {page}", **location,
                    "source_url": source_url(document["url"], "pdf", page=page),
                    "width": image["width"], "height": image["height"]}
        excerpt = item["original_excerpt"]
        passage = locate(index, location)
        if not isinstance(passage, str) or normalized(excerpt) not in normalized(passage):
            raise ValueError("Evidence excerpt differs from the locked original")
        return {"kind": "text", "locator": item["v1"]["locator"], **location, "excerpt": excerpt,
                "source_url": source_url(document["url"], document["format"], **location)}

    def _verified_sources(self, heads, items):
        evidence = {}
        available = set()
        by_revision = defaultdict(list)
        for key in items:
            by_revision[key[0]].append(key)
        for paper_id, keys in by_revision.items():
            head = heads[paper_id]
            try:
                index = _verified_index(head.workspace / "sources", head.revision.source, self.indexes)
            except _SOURCE_ERRORS:
                continue
            for key in keys:
                item = items[key]
                if item["kind"] == "evidence":
                    try:
                        evidence[key] = self._validate_evidence(head, item, index)
                    except _SOURCE_ERRORS:
                        continue
                available.add(key)
        return {key: items[key] for key in available}, evidence

    def _view(self, heads):
        items, dependencies, states = {}, {}, {}
        for paper_id, selected in heads.items():
            revision = selected.revision
            checks = double_check_states(selected.db, revision, withdrawals=self.policy)
            conflicts = _source_disputes(revision)
            for item_id, item in revision.items.items():
                if self.policy.item_withdrawn(paper_id, item_id):
                    continue
                formally_verified = approved_item(revision, item_id, self.policy) if item_id in revision.reviews else {}
                if paper_id in self.policy.revision_cutoffs and not formally_verified:
                    continue
                key = paper_id, revision.revision_id, item_id
                items[key] = item
                dependencies[key] = revision.dependencies.get(item_id, ())
                states[key] = _review_state(revision, item, formally_verified, checks.get(item_id), conflicts)
        return items, dependencies, states

    def summary(self):
        heads = dict(self._heads())
        items, dependencies, states = self._view(heads)
        visible = _close(items, dependencies)
        _apply_scope_warnings(visible, dependencies, states)
        by_paper = defaultdict(list)
        for key in sorted(visible):
            by_paper[key[0]].append(key)
        return {pid: {**_metadata(heads[pid], keys, states),
                      "search_text": " ".join(_searchable(items[key]) for key in keys)}
                for pid, keys in by_paper.items()}

    def paper(self, paper_id):
        heads = self._linked_heads(paper_id)
        if paper_id not in heads:
            return None
        items, dependencies, states = self._view(heads)
        logical = _close(items, dependencies)
        _apply_scope_warnings(logical, dependencies, states)
        keys = sorted(key for key in logical if key[0] == paper_id)
        if not keys:
            return None
        checked, evidence = self._verified_sources(heads, {key: items[key] for key in logical})
        visible = _close(checked, dependencies)
        selected = heads[paper_id]
        revision = selected.revision
        rows = [{**items[key], **states[key],
                 "dependencies": [dep for dep in dependencies[key] if dependency_key(dep) in visible],
                 **({"evidence": evidence[key]} if key in evidence else {})}
                for key in keys if key in visible]
        if not rows:
            return None
        return {**_metadata(selected, keys, states), "paper_id": paper_id, "schema_version": "0.2",
                "document": {field: revision.source[field]
                             for field in ("url", "version", "format", "sha256", "index_sha256")},
                "items": rows, "withdrawals": self.withdrawals}


def _searchable(item):
    if item["kind"] == "evidence":
        return item["pdf_visual"]["transcription"] if "pdf_visual" in item else item["original_excerpt"]
    return canonical(item)


def _metadata(head, keys, states):
    revision = head.revision
    tag = fingerprint([str(head.workspace), revision.revision_id, [[key[2], states[key]] for key in keys]])
    return {"title": revision.paper["title"], "fact_revision_id": revision.revision_id, "draft_tag": tag}


def _source_disputes(revision):
    conflicts = set()
    for item_id, comparisons in revision.validation.get("comparisons", {}).items():
        for comparison in comparisons:
            if comparison["status"] == "disputed":
                conflicts.update((item_id, comparison["prose"]["evidence_id"]))
    return conflicts


def _review_state(revision, item, formally_verified, checked, conflicts):
    item_id = item["id"]
    reviews = effective_reviews(revision, item_id) if item_id in revision.reviews else {}
    if item_id in conflicts:
        reason = "unresolved_source_dispute"
    elif not formally_verified and any(review["decision"] != "verified" for review in reviews.values()):
        reason = "independent_review_inconclusive"
    elif checked and checked["status"] == "pending_review":
        reason = "double_check_inconclusive"
    elif formally_verified or checked:
        state = {"review_status": "double_checked", "review_scope": "item"}
        if formally_verified:
            state["review_tokens"] = [review["review_token"] for review in formally_verified.values()]
        if checked:
            state["double_check_receipts"] = checked["receipts"]
        return state
    elif visual_review_pending(revision, item_id):
        reason = "visual_review_required"
    elif item_id in revision.validation.get("patch_changed_items", ()):
        reason = "revision_recheck_required"
    elif item.get("blind_required"):
        reason = "independent_numeric_review_required"
    else:
        return {"review_status": "model_extracted"}
    state = {"review_status": "pending_review", "review_reason": reason}
    if checked:
        state["double_check_receipts"] = checked["receipts"]
    return state


def _apply_scope_warnings(visible, dependencies, states):
    conflicts = {"unresolved_source_dispute", "independent_review_inconclusive", "double_check_inconclusive"}
    seeds = {key: states[key].get("review_reason") for key in visible}
    disputed = {key for key, reason in seeds.items() if reason in conflicts}
    visual = {key for key, reason in seeds.items() if reason == "visual_review_required"}
    if not (disputed or visual):
        return
    dependents = defaultdict(set)
    for key in visible:
        for dep in dependencies[key]:
            target = dependency_key(dep)
            if target in visible and required_review_edge(dep):
                dependents[target].add(key)

    def inherited(seeds):
        seen = set(seeds)
        pending = list(seeds)
        while pending:
            for dependent in dependents[pending.pop()] - seen:
                seen.add(dependent)
                pending.append(dependent)
        return seen

    for key in inherited(visual):
        if states[key]["review_status"] == "model_extracted":
            states[key].update(review_status="pending_review", review_reason="visual_review_required")
    for key in inherited(disputed) - disputed:
        states[key].pop("review_scope", None)
        states[key].update(review_status="pending_review", review_reason="required_support_disputed")


def _relation_closed(key, item, deps, items, visible):
    relation = item["v1"]
    binding = {(target[0], target[2], dep["role"]): items[target]["kind"] for dep in deps
               if (target := dependency_key(dep)) in visible}
    for endpoint in (relation["subject"], relation["object"]):
        paper_id, method_id = endpoint_parts(endpoint)
        if endpoint.startswith("mechanism:") or (paper_id == key[0] and not method_id):
            continue
        if method_id:
            if binding.get((paper_id, method_id, "endpoint")) != "method":
                return False
        elif not any(owner == paper_id and role == "endpoint" for owner, _, role in binding):
            return False
    return all(binding.get((ref["paper_id"], ref["id"], "evidence")) == "evidence" for ref in relation["evidence"])


def _close(items, dependencies):
    """Keep support anchored and remove claims whose required bindings are absent."""
    groups = {key: tuple(support_groups(dependencies[key]).values()) for key in items}
    visible = set(items)
    while visible:
        grounded = {key for key in visible if items[key]["kind"] == "evidence"
                    and items[key]["support"] == "substantive"}
        while True:
            supported = {key for key in visible - grounded if items[key]["kind"] != "evidence" and (
                any(group <= grounded for group in groups[key]) if groups[key] else
                any(dep["role"] == "evidence" and dependency_key(dep) in grounded for dep in dependencies[key])
            )}
            if not supported:
                break
            grounded.update(supported)
        remove = set()
        for key in visible:
            deps = dependencies[key]
            if (groups[key] and key not in grounded) or any(
                    dependency_key(dep) not in (grounded if dep["role"] == "optional" else visible)
                    for dep in deps if dep["role"] != "backing" and required_review_edge(dep)):
                remove.add(key)
            elif items[key]["kind"] == "relation" and not _relation_closed(key, items[key], deps, items, visible):
                remove.add(key)
        if not remove:
            break
        visible.difference_update(remove)
    return visible

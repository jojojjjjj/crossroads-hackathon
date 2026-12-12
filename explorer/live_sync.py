"""Read committed reviews and publish complete, local atlas snapshots."""

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, RLock, Thread
from time import monotonic
from uuid import uuid4

from catalog_import import read_imports
from fact_drafts import DraftReader
from fact_ledger import lock_authoring_ledgers, read_authoring, read_withdrawals
from graph import NODES, read_graph
from library import merge_catalog, merge_citations
from paper_catalog import PaperCatalog
from records import fingerprint
from release_graph import build_approved_graph, select_release


LOG = logging.getLogger(__name__)
SYNC_ERRORS = (OSError, RuntimeError, ValueError, KeyError, TypeError, sqlite3.Error)


@dataclass(frozen=True)
class ReviewedRecords:
    papers: dict
    reviews: dict
    witnesses: dict
    citations: list
    latest_reviews: int
    provenance: dict
    blocked_relations: dict
    withdrawals: tuple
    source_conflicts: dict


@dataclass(frozen=True)
class AtlasSnapshot:
    revision: str
    atlas: object
    witnesses: dict
    records: ReviewedRecords


@dataclass(frozen=True)
class DisplayState:
    catalog: PaperCatalog
    graph: AtlasSnapshot
    withdrawals: tuple
    previous_graph: AtlasSnapshot = None

    def atlas_at(self, revision):
        if not revision or self.graph.revision == revision:
            return self.graph
        if self.previous_graph and self.previous_graph.revision == revision:
            return self.previous_graph
        return None


class LiveSync:
    def __init__(self, base, workspaces, relate, make_atlas, aliases, *, poll_seconds=3, graph_seconds=45,
                 latest_only=False, archive=None):
        self.base = base
        self.archive = archive
        self.catalog_sha256 = fingerprint(archive.catalog) if archive is not None else None
        self.workspaces = workspaces
        self.relate = relate
        self.make_atlas = make_atlas
        self.aliases = aliases
        self.poll_seconds = poll_seconds
        self.graph_seconds = graph_seconds
        self.latest_only = latest_only
        self.record_errors = {}
        self.lock = RLock()
        self._state = None
        self.records = self.collect()
        self.published = self.records
        self.draft_stamp = self.draft_inputs()
        self.drafts = self.draft_reader(self.records.withdrawals).summary()
        self.require_draft_withdrawals(self.records.withdrawals, self.drafts.withdrawals)
        if archive is not None:
            graph = AtlasSnapshot(uuid4().hex, self.make_atlas({group: {} for group in NODES}, [], {}), {}, self.records)
        elif self.matches_base():
            graph = self.snapshot(base.directory / "pilot.rl", self.records)
        else:
            graph = self.build(self.records)
        catalog = self.paper_catalog(graph, self.records, self.drafts)
        self._state = DisplayState(catalog, graph, self.records.withdrawals)
        self.stop = Event()
        self.watcher = Thread(target=self.watch, name="crossroads-review-sync", daemon=True)

    @property
    def active_state(self):
        """Read the complete display snapshot without waiting for a graph rebuild."""
        return self._state

    def known_withdrawals(self):
        state = self._state
        if state is not None:
            return state.withdrawals
        return self.base.withdrawals if self.base else ()

    def matches_base(self):
        base, records = self.base, self.records
        baseline = {pid: (record, base.documents[pid]) for pid, record in base.records.items()}
        return (not self.latest_only and records.papers == base.base_catalog and records.reviews == baseline
                and records.witnesses == base.witnesses and records.citations == base.base_citations
                and records.withdrawals == base.withdrawals and not records.blocked_relations)

    def draft_reader(self, withdrawals):
        workspaces = self.workspaces[-1:] if self.latest_only else self.workspaces
        return DraftReader(workspaces, known_withdrawals=withdrawals, catalog_sha256=self.catalog_sha256)

    def draft_inputs(self):
        stamps = []
        for workspace in self.workspaces:
            for name in ("progress.sqlite3", "progress.sqlite3-wal", "pins"):
                try:
                    stat = (workspace / name).stat()
                except FileNotFoundError:
                    stamps.append(None)
                else:
                    stamps.append((stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size))
        return tuple(stamps)

    @staticmethod
    def require_draft_withdrawals(expected, actual):
        if actual != expected:
            raise RuntimeError("The local draft view is awaiting withdrawal reconciliation")

    def current_withdrawals(self, ledgers=None):
        rows = {row["withdrawal_id"]: row for row in self.known_withdrawals()}
        for workspace in self.workspaces:
            if ledgers is None:
                withdrawals = read_withdrawals(workspace)
            else:
                path = (workspace / "progress.sqlite3").resolve()
                db = ledgers.get(path)
                if db is None:
                    if path.is_file():
                        raise RuntimeError("An authoring ledger appeared before response commit")
                    continue
                withdrawals = read_withdrawals(workspace, db=db)
            rows.update((row["withdrawal_id"], row) for row in withdrawals)
        return tuple(rows[key] for key in sorted(rows))

    @contextmanager
    def commit_response(self, state):
        """Order the response headers against the same SQLite writers that commit withdrawals."""
        with lock_authoring_ledgers(self.workspaces) as ledgers:
            if self.current_withdrawals(ledgers) != state.withdrawals:
                raise RuntimeError("The active snapshot is awaiting withdrawal reconciliation")
            yield

    @property
    def state(self):
        with self.lock:
            if self.current_withdrawals() != self.published.withdrawals:
                self.activate(self.collect())
            return self._state

    def __enter__(self):
        self.watcher.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.watcher.join()

    def snapshot(self, path, records):
        atlas = self.make_atlas(*read_graph(self.relate, path), records.papers)
        if atlas.papers.keys() != records.reviews.keys() or atlas.evidence.keys() != records.witnesses.keys():
            raise ValueError("Atlas papers or evidence differ from the reviewed snapshot")
        for eid, item in atlas.evidence.items():
            witness = records.witnesses[eid]
            if (witness["verification"] != "verified" or witness["paper_id"] != item["paper"]
                    or witness["sha256"] != item["document"]["sha256"]
                    or any(witness.get(key) != item.get(key) for key in ("version", "anchor", "page", "locator", "needle"))):
                raise ValueError("Atlas witness differs from the reviewed snapshot: " + eid)
        return AtlasSnapshot(uuid4().hex, atlas, records.witnesses, records)

    def paper_catalog(self, graph, records, drafts):
        catalog = PaperCatalog(None, self.aliases, frozenset(graph.atlas.papers))
        by_paper = defaultdict(list)
        for witness in records.witnesses.values():
            by_paper[witness["paper_id"]].append(witness)
        papers = records.papers
        if self.latest_only:
            papers = {pid: paper for pid, paper in papers.items() if pid in records.reviews}
        version = self.base.manifest["version"] if self.base else None
        cutoff = self.base.cutoff if self.base else None
        catalog.set_records(version, cutoff, papers, records.reviews, by_paper, records.source_conflicts,
                            drafts=drafts.papers)
        catalog.revision = uuid4().hex
        catalog.latest_reviews = records.latest_reviews if self.base else None
        catalog.latest_only = self.latest_only
        return catalog

    def collect(self):
        if self.archive is not None:
            return ReviewedRecords(self.archive.catalog, {}, {}, [], 0, {}, {}, self.current_withdrawals(), {})
        imports, citations, sources = [], [], []
        for workspace in self.workspaces:
            papers, links = read_imports(workspace)
            imports.extend(papers)
            citations.extend(links)
            sources.append((read_authoring(workspace), workspace))
        catalog = merge_catalog(self.base.base_catalog, imports)
        errors = {}

        def invalid(workspace, pid, error):
            key = workspace, pid
            errors[key] = str(error)
            if self.record_errors.get(key) != errors[key]:
                LOG.warning("Skipping review for %s in %s: %s", pid, workspace, error)

        selection = select_release(
            catalog, sources[-1:] if self.latest_only else sources,
            baseline=None if self.latest_only else self.base.baseline(),
            known_withdrawals=(*self.known_withdrawals(), *(row for snapshot, _ in sources for row in snapshot.withdrawals)),
            on_invalid=invalid)
        self.record_errors = errors
        links = (merge_citations(self.base.base_citations, citations, selection.catalog)
                 if imports or citations else self.base.base_citations)
        return ReviewedRecords(selection.catalog, selection.approved, selection.witnesses, links,
                               selection.latest_reviews, selection.provenance, selection.blocked_relations,
                               selection.withdrawals, selection.source_conflicts)

    def build(self, records):
        papers, citations = records.papers, records.citations
        if self.latest_only:
            papers = {pid: paper for pid, paper in papers.items() if pid in records.reviews}
            citations = [row for row in citations if row["citing_id"] in papers and
                         (row["cited_id"] in papers or row["cited_id"] not in records.papers)]
        with TemporaryDirectory(prefix="crossroads-live-graph-") as directory:
            path = Path(directory) / "atlas.rl"
            build_approved_graph(self.relate, path, papers, records.reviews, records.witnesses, citations,
                                 provenance=records.provenance, blocked=records.blocked_relations)
            return self.snapshot(path, records)

    def activate(self, records, drafts=None):
        graph = self._state.graph if self.archive is not None else self.build(records)
        if drafts is None:
            drafts = self.draft_reader(records.withdrawals).summary()
        if self.current_withdrawals() != records.withdrawals:
            raise ValueError("Withdrawal state changed during graph compilation")
        self.require_draft_withdrawals(records.withdrawals, drafts.withdrawals)
        previous = self._state.graph if records.withdrawals == self._state.withdrawals else None
        self._state = DisplayState(self.paper_catalog(graph, records, drafts), graph, records.withdrawals, previous)
        self.records = self.published = records
        self.drafts = drafts

    def refresh_drafts(self, drafts):
        state = self._state
        self.require_draft_withdrawals(state.withdrawals, drafts.withdrawals)
        catalog = self.paper_catalog(state.graph, self.published, drafts)
        self._state = DisplayState(catalog, state.graph, state.withdrawals, state.previous_graph)
        self.drafts = drafts

    def watch(self):
        next_graph = monotonic()
        last_error = None
        while not self.stop.is_set():
            try:
                with self.lock:
                    records = self.collect()
                    stamp = self.draft_inputs()
                    drafts = self.drafts
                    if stamp != self.draft_stamp or records.withdrawals != drafts.withdrawals:
                        drafts = self.draft_reader(records.withdrawals).summary()
                    withdrawal = records.withdrawals != self.published.withdrawals
                    if records != self.published and (withdrawal or monotonic() >= next_graph):
                        self.activate(records, drafts)
                        next_graph = monotonic() + self.graph_seconds
                        if self.archive is None:
                            LOG.info("Activated atlas with %s reviewed papers", len(records.reviews))
                    elif drafts != self.drafts:
                        self.refresh_drafts(drafts)
                    self.draft_stamp = stamp
                last_error = None
            except SYNC_ERRORS as problem:
                if str(problem) != last_error:
                    LOG.warning("Live review update failed: %s", problem)
                last_error = str(problem)
            self.stop.wait(self.poll_seconds)

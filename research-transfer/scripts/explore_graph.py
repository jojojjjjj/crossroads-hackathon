"""Bounded reads of published assertions for exploration."""

from pathlib import Path
from tempfile import TemporaryDirectory

from graph import query_graph
from records import canonical


ROW_LIMIT = 512
SUPPORT_LIMIT = 128

EXACT = """
UNWIND $request.ids AS id
MATCH (n:Record {id:id})
WHERE n:Assertion OR n:Mechanism
RETURN labels(n) AS labels, properties(n) AS fields ORDER BY n.id;
"""
MECHANISMS = """
MATCH (m:Record:Mechanism)
RETURN properties(m) AS fields ORDER BY m.id LIMIT $request.cap;
"""
ADJACENT = """
UNWIND $request.ids AS id
MATCH (:Record {id:id})<-[:SUBJECT|OBJECT]-(a:Assertion {review:'verified'})
RETURN a.id AS id, a.kind AS kind, collect(DISTINCT id) AS seeds ORDER BY kind, id LIMIT $request.cap;
"""
PEERS = """
UNWIND $request.ids AS id
MATCH (:Method {id:id})<-[:SUBJECT]-(a:Assertion {kind:'USES_MECHANISM',review:'verified'})
      -[:OBJECT]->(:Mechanism)<-[:OBJECT]-(b:Assertion {kind:'USES_MECHANISM',review:'verified'})
RETURN b.id AS id, b.kind AS kind, collect(DISTINCT id) AS seeds ORDER BY kind, id LIMIT $request.cap;
"""
DETAILS = """
UNWIND $request.ids AS id
MATCH (s:Record)<-[:SUBJECT]-(a:Assertion {id:id,review:'verified'})-[:OBJECT]->(o:Record)
RETURN properties(a) AS fields, properties(o) AS object, s.id AS subject,
       COLLECT {
           MATCH (a)-[r:SUPPORTED_BY]->(e:Evidence)-[:LOCATED_IN]->(d:Document)<-[:HAS_DOCUMENT]-(p:Paper)
           RETURN {id:e.id,role:r.role,paper_id:p.id,document_id:d.id,version:d.version,sha256:d.sha256,
                   locator:e.locator,page:e.page,anchor:e.anchor}
           ORDER BY e.id, r.role LIMIT $request.cap
       } AS evidence
ORDER BY id;
"""


def _query(relate, database, script, ids, cap):
    with TemporaryDirectory(prefix="crossroads-explore-") as temp:
        params = Path(temp) / "request.json"
        params.write_text(canonical({"ids": sorted(set(ids)), "cap": cap}), encoding="utf-8")
        return query_graph(relate, database, script, read_only=True, parameter_files={"request": params})


def entry_nodes(relate, database, ids, search_mechanisms):
    script = EXACT + MECHANISMS if search_mechanisms else EXACT
    exact, *groups = _query(relate, database, script, ids, ROW_LIMIT + 1)
    mechanisms = groups[0] if groups else []
    return exact, mechanisms[:ROW_LIMIT], len(mechanisms) > ROW_LIMIT


def neighbors(relate, database, ids):
    direct, peers = _query(relate, database, ADJACENT + PEERS, ids, ROW_LIMIT + 1)
    return direct[:ROW_LIMIT], peers[:ROW_LIMIT], len(direct) > ROW_LIMIT or len(peers) > ROW_LIMIT


def details(relate, database, ids):
    rows, = _query(relate, database, DETAILS, ids, SUPPORT_LIMIT + 1)
    return rows

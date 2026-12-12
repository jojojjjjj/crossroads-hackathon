"""Publish and reopen the local evidence graph using the Relate CLI."""

import json
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path


NODES = {
    "papers": ("Paper", ("title", "branch", "unknowns", "review_status", "openalex_id")),
    "citation_stubs": ("ReferencedPaper", ("openalex_id",)),
    "documents": ("Document", ("version", "url", "sha256")),
    "methods": (
        "Method",
        ("name", "phase", "bottleneck", "operation", "conditions", "costs",
         "quality_kind", "quality_reference"),
    ),
    "evidence": ("Evidence", ("locator", "anchor", "page", "needle", "paraphrase")),
    "findings": ("Finding", ("claim", "kind", "conditions", "costs", "metrics_json", "origin", "review")),
    "mechanisms": ("Mechanism", ("name",)),
    "relations": ("Assertion", ("kind", "scope", "kept", "changed", "review",
                                "reported_conditions", "open_conditions", "costs", "review_provenance")),
}

EDGE_KINDS = (
    "HAS_DOCUMENT", "DESCRIBES", "LOCATED_IN", "REPORTS",
    "SUBJECT", "OBJECT", "SUPPORTED_BY", "CITES",
)
RELATION_ENDPOINTS = {
    "CITES": ("papers", "papers"),
    "BUILDS_ON": ("methods", "methods"),
    "MODIFIES": ("methods", "methods"),
    "USES_MECHANISM": ("methods", "mechanisms"),
}

# Labels and edge types are static. Bind all record values through JSON parameters.
WRITE = "\n".join([
    *(
        f"UNWIND $graph.nodes.{group} AS row "
        f"CREATE (n:Record:{label}) SET n = row;"
        for group, (label, _) in NODES.items()
    ),
    *(
        f"UNWIND $graph.edges.{kind} AS row "
        "MATCH (s:Record {id: row.source}), (t:Record {id: row.target}) "
        f"CREATE (s)-[r:{kind}]->(t) SET r = row.properties;"
        for kind in EDGE_KINDS
    ),
])
READ = """
MATCH (n) RETURN labels(n) AS labels, properties(n) AS properties;
MATCH (s)-[r]->(t)
RETURN s.id AS source, t.id AS target, type(r) AS kind, r.role AS role;
"""


def query_graph(relate, target, script, *, read_only=True, parameter_files=None):
    command = [
        relate, "query", "-d", str(target.resolve()), "--mode", "envelope",
        "--no-agent-mode", "--no-safe", "--max-rows", "0", "--timeout", "30s",
    ]
    if read_only:
        command.append("--read-only")
    for name, path in (parameter_files or {}).items():
        command.extend(("--fetch-params", f"{name}={path.resolve()}"))
    try:
        result = subprocess.run(
            command, input=script, capture_output=True, encoding="utf-8", timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Could not run the Relate CLI for {target.name}") from error

    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"Relate CLI exited with {result.returncode}: {detail[:1200]}")
    try:
        envelopes = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        if not envelopes or any("error" in envelope or envelope.get("truncated") for envelope in envelopes):
            raise ValueError("The response contains an error or truncated results")
        return [envelope["rows"] for envelope in envelopes]
    except (AttributeError, TypeError, ValueError, KeyError) as error:
        raise RuntimeError("Could not decode the Relate CLI response") from error


def _property(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return value


def _project(payload):
    nodes = {group: [] for group in NODES}
    edges = {kind: [] for kind in EDGE_KINDS}
    membership = {}
    for group, (_, fields) in NODES.items():
        rows = payload.get(group, [] if group == "citation_stubs" else None)
        if not isinstance(rows, list):
            raise ValueError(f"Expected an array for graph input {group}")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"Expected an object in {group}")
            identifier = row.get("id")
            if not isinstance(identifier, str) or not identifier.strip():
                raise ValueError(f"Missing record ID in {group}")
            if identifier in membership:
                raise ValueError(f"Duplicate graph ID: {identifier}")
            if group in ("findings", "relations") and (
                row.get("review", "verified") != "verified"
                or row.get("origin") == "system_inference"
            ):
                raise ValueError(f"Unapproved assertion or finding: {identifier}")
            membership[identifier] = group
            properties = {key: _property(row[key]) for key in fields if row.get(key) is not None}
            nodes[group].append({"id": identifier, **properties})

    seen_edges = set()

    def link(source, kind, target, *, source_group, target_group, role=None, properties=None):
        if not isinstance(source, str) or membership.get(source) != source_group:
            raise ValueError(f"Expected {kind} source in {source_group}: {source!r}")
        if not isinstance(target, str) or membership.get(target) != target_group:
            raise ValueError(f"Expected {kind} target in {target_group}: {target!r}")
        edge = (source, kind, target, role)
        if edge in seen_edges:
            raise ValueError(f"Duplicate graph edge: {edge!r}")
        seen_edges.add(edge)
        edges[kind].append({"source": source, "target": target,
                            "properties": properties or ({"role": role} if role else {})})

    for row in payload["documents"]:
        link(row.get("paper_id"), "HAS_DOCUMENT", row["id"],
             source_group="papers", target_group="documents")
    for row in payload["evidence"]:
        link(row["id"], "LOCATED_IN", row.get("document_id"),
             source_group="evidence", target_group="documents")
    for group, edge in (("methods", "DESCRIBES"), ("findings", "REPORTS")):
        for row in payload[group]:
            link(row.get("paper_id"), edge, row["id"], source_group="papers", target_group=group)
            references = row.get("evidence_ids") or []
            if not isinstance(references, list) or (group == "findings" and not references):
                raise ValueError(f"Invalid evidence ID list for {row['id']}")
            for reference in references:
                link(row["id"], "SUPPORTED_BY", reference,
                     source_group=group, target_group="evidence")

    for row in payload["relations"]:
        identifier = row["id"]
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in RELATION_ENDPOINTS:
            raise ValueError(f"Unknown relationship kind for {identifier}")
        subject_group, object_group = RELATION_ENDPOINTS[kind]
        link(identifier, "SUBJECT", row.get("subject"),
             source_group="relations", target_group=subject_group)
        link(identifier, "OBJECT", row.get("object"),
             source_group="relations", target_group=object_group)
        references = row.get("evidence")
        if not isinstance(references, list) or not references:
            raise ValueError(f"Missing evidence for {identifier}")
        for reference in references:
            role = reference.get("role") if isinstance(reference, dict) else None
            if not isinstance(role, str) or not role.strip():
                raise ValueError(f"Missing evidence role for {identifier}")
            link(identifier, "SUPPORTED_BY", reference.get("id"),
                 source_group="relations", target_group="evidence", role=role)
    for citation in payload.get("citations", []):
        cited = citation["cited_id"]
        cited_group = membership.get(cited)
        if cited_group not in {"papers", "citation_stubs"}:
            raise ValueError(f"Missing cited paper: {cited}")
        metadata = {key: citation[key] for key in ("source", "retrieved_at", "source_url",
                                                   "citing_openalex_id", "cited_openalex_id")}
        link(citation["citing_id"], "CITES", cited, source_group="papers", target_group=cited_group,
             properties=metadata)
    return {"nodes": nodes, "edges": edges}


def read_graph(relate, target):
    """Read nodes by type and preserve edge roles from a read-only store."""
    if target.suffix != ".rl" or not target.is_file():
        raise ValueError(f"Expected an existing Relate .rl file: {target}")
    result = query_graph(relate, target, READ)
    if len(result) != 2:
        raise RuntimeError("Incomplete node or edge result from the Relate CLI")
    node_rows, edge_rows = result
    nodes = {group: {} for group in NODES}
    groups = {label: group for group, (label, _) in NODES.items()}
    existing = set()
    for row in node_rows:
        labels = set(row["labels"])
        data_labels = labels & groups.keys()
        if len(data_labels) != 1 or len(labels) != 2 or "Record" not in labels:
            raise RuntimeError(f"Unexpected node labels: {sorted(labels)}")
        label, = data_labels
        properties = row["properties"]
        by_id = nodes[groups[label]]
        identifier = properties.get("id")
        if not isinstance(identifier, str) or identifier in existing:
            raise RuntimeError(f"Missing or duplicate graph ID: {identifier!r}")
        existing.add(identifier)
        by_id[identifier] = properties
    edges = Counter(
        (row["source"], row["kind"], row["target"], row["role"]) for row in edge_rows
    )
    if any(kind not in EDGE_KINDS for _, kind, _, _ in edges):
        raise RuntimeError("Unknown edge type in the graph")
    return nodes, edges


def _counts(nodes, edges):
    totals = {group: len(records) for group, records in nodes.items()}
    edge_counts = Counter()
    for (_, kind, _, _), count in edges.items():
        edge_counts[kind] += count
    totals["edges"] = {kind: edge_counts[kind] for kind in EDGE_KINDS}
    return totals


def inspect_graph(relate: str, target: Path) -> dict:
    """Count nodes and edges using a separate read-only process."""
    return _counts(*read_graph(relate, target))


def rebuild_graph(relate: str, target: Path, payload: dict) -> dict:
    """Rebuild in a staging directory, reopen, verify, and replace. The caller holds the writer lock."""
    if target.suffix != ".rl" or target.is_symlink() or (target.exists() and not target.is_file()):
        raise ValueError(f"Expected a regular .rl target path: {target}")
    projection = _project(payload)
    expected_nodes = {
        group: {node["id"]: node for node in nodes}
        for group, nodes in projection["nodes"].items()
    }
    expected_edges = Counter(
        (edge["source"], kind, edge["target"], edge["properties"].get("role"))
        for kind, edges in projection["edges"].items()
        for edge in edges
    )

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".relate-", dir=target.parent,
                                     ignore_cleanup_errors=True) as directory:
        stage = Path(directory)
        params = stage / "params.json"
        params.write_text(
            json.dumps(projection, ensure_ascii=False, allow_nan=False), encoding="utf-8",
        )
        staged_db = stage / "graph.rl"
        query_graph(relate, staged_db, WRITE, read_only=False, parameter_files={"graph": params})
        stored_nodes, stored_edges = read_graph(relate, staged_db)
        if stored_nodes != expected_nodes or stored_edges != expected_edges:
            raise RuntimeError("Reopened graph differs from the input nodes, edges, or evidence")
        if projection["edges"]["CITES"]:
            rows, = query_graph(relate, staged_db, "MATCH (s)-[r:CITES]->(t) "
                                "RETURN s.id AS source, t.id AS target, properties(r) AS properties;")
            saved = {(r["source"], r["target"]): r["properties"] for r in rows}
            expected = {(r["source"], r["target"]): r["properties"] for r in projection["edges"]["CITES"]}
            if saved != expected:
                raise RuntimeError("Reopened OpenAlex citation properties differ from the import")
        totals = _counts(stored_nodes, stored_edges)
        os.replace(staged_db, target)
    return totals

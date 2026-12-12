"""Find source-backed bottlenecks and selectable methods for a local research domain."""

from collections import Counter
from math import log1p
import re
from unicodedata import normalize

from records import evidence_id, fingerprint


# Search titles and primary-source excerpts as well as curator-written method fields.
# Older releases contain both English and Chinese in those fields.
HAN = r"[\u3400-\u4dbf\u4e00-\u9fff]"
WORDS = re.compile(HAN + r"+|(?:(?!" + HAN + r")[^\W_])+", re.UNICODE)
STOP = set("a an and are as at be by can do does for from how in into is it of on or the to under using what which with".split())
WEIGHTS = {"title": 3, "classification": 2, "method_name": 4, "bottleneck": 4,
           "operation": 3, "phase": 2, "method_evidence": 2}
MECHANISM_FIELDS = {"title", "method_name", "operation", "method_evidence"}
METHOD_FIELDS = MECHANISM_FIELDS - {"title"}
METHOD_ROLES = {"allocator", "codec", "kernel", "protocol", "simulator"}
INFLECTED_TERMS = {
    "cached": "cache", "caching": "cache", "matched": "match", "matching": "match",
    "decoded": "decode", "decoding": "decode", "reused": "reuse", "reusing": "reuse",
}
QUALIFIERS = {"during", "for", "given", "under", "when", "while", "with", "without"}
MIN_TERM_COVERAGE = 0.5
GROUPED_ATTENTION = re.compile(r"\b(?:gqa|mqa|grouped[- ]query|multi[- ]query)\b")
SHARED_HEAD_LOAD = re.compile(r"\b(?:single|one) shared[- ]memory load\b")
HEAD_INDEXING = re.compile(r"\b(?:implicit(?:ly)?[^.]{0,45}\bind(?:ex\w*|ices)|without[^.]{0,30}\bduplicat\w*)\b")
KV_HEADS = re.compile(r"\b(?:kv|k/v|key(?: and | */ *|,? )value)\b")
PREFIX_LOOKUP = re.compile(r"\b(?:prefix (?:search|lookup)|longest[^.]{0,45}prefix|prefix[^.]{0,25}longest)\b")
PREFIX_STORAGE = re.compile(r"\b(?:radix tree|trie|cached tokens?|token blocks?|cache entries)\b")


def _words(text):
    for token in WORDS.findall(normalize("NFKC", text).casefold()):
        if not re.match(HAN, token) and token not in STOP:
            if len(token) > 4 and token.endswith("ies"):
                token = token[:-3] + "y"
            elif len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
                token = token[:-1]
        yield INFLECTED_TERMS.get(token, token)


def _terms(words):
    tokens = set()
    for token in words:
        if re.match(HAN, token):
            if len(token) == 1:
                tokens.add(token)
            else:
                tokens.update(token[i:i + 2] for i in range(len(token) - 1))
        elif token not in STOP:
            tokens.add(token)
    return tokens


def _query_phrases(words):
    words = tuple(word for word in words if word not in STOP)
    return {words[i:i + size] for size in (2, 3, 4) for i in range(len(words) - size + 1)}


def _matched_fields(fields, terms, phrases):
    matches, phrase_matches = {}, {}
    for field, value in fields.items():
        words = tuple(_words(value))
        found = terms & _terms(words)
        if found:
            matches[field] = found
        if field in MECHANISM_FIELDS and phrases and len(found) >= 2:
            matched = {p for p in _query_phrases(words) if len(set(p)) >= 2
                       and all(t in found for t in p)}
            if matched:
                phrase_matches[field] = matched
    return matches, phrase_matches


def _rank(fields, weights, total):
    """Return weighted query coverage and the strongest field match per query term."""
    strengths = {}
    for field, found in fields.items():
        for term in found:
            strengths[term] = max(WEIGHTS[field], strengths.get(term, 0))
    covered = sum(weights[t] for t in sorted(strengths))
    strength = sum(weights[t] * strengths[t] for t in sorted(strengths))
    return (covered / total, strength / total) if total else (0, 0)


def _mechanism_score(matches, literal_phrases, phrase_weights, term_weights, topic_terms):
    strengths = {}
    for field, phrases in matches.items():
        for phrase in phrases:
            strengths[phrase] = max(WEIGHTS[field], strengths.get(phrase, 0))
    values = []
    for phrase, strength in sorted(strengths.items()):
        # A phrase about deployment alone does not identify the requested mechanism.
        topic_overlap = topic_terms.intersection(phrase)
        if not topic_overlap:
            continue
        weights = [term_weights[t] for t in phrase]
        specificity = sum(weights) / len(weights)
        literal = phrase in literal_phrases
        # Two generic words need broader coverage. A source-local phrase containing
        # three distinct query terms and a specific term can identify a mechanism
        # even when a modifier interrupts the equivalent phrase in the request.
        specific_phrase = specificity >= 2 or (len(set(phrase)) >= 3 and max(weights) >= 2)
        if specific_phrase or (literal and topic_overlap == topic_terms):
            wording = 1.25 if literal else 1
            topic_share = len(topic_overlap) / len(set(phrase))
            values.append(phrase_weights[phrase] * strength * (len(phrase) - 1) * specificity * wording * topic_share)
    return max(values, default=0) + 0.25 * sum(values)


def _requested_operation(terms):
    if {"prefix", "cache", "longest", "match"} <= terms:
        return "resident_prefix_lookup"
    if ({"query", "head", "kv"} <= terms and terms & {"reuse", "share", "shared", "load"}
            and ({"grouped", "attention"} <= terms or "gqa" in terms)):
        return "shared_kv_head_access"
    return None


def _direct_operation_matches(operation, method, refs):
    """Find pinned passages that describe the requested operation itself."""
    if not operation:
        return 0, []
    description = normalize("NFKC", method["name"] + " " + method["operation"]).casefold()
    scored = []
    for witness in refs:
        source = normalize("NFKC", " ".join(witness.get(field, "") for field in ("needle", "context"))).casefold()
        if operation == "shared_kv_head_access" and GROUPED_ATTENTION.search(description) and KV_HEADS.search(source):
            if SHARED_HEAD_LOAD.search(source) and re.search(r"\bquery heads?\b", source):
                scored.append((3, witness["id"]))
            elif HEAD_INDEXING.search(source) and re.search(r"\bheads?\b", source):
                scored.append((2, witness["id"]))
        elif (operation == "resident_prefix_lookup" and PREFIX_LOOKUP.search(source)
              and PREFIX_STORAGE.search(source) and re.search(r"\bcach\w*\b", source)
              and re.search(r"\b(?:reus\w*|evict\w*|retain\w*)\b", source)):
            scored.append((2, witness["id"]))
    return max((score for score, _ in scored), default=0), [eid for _, eid in sorted(scored, reverse=True)]


def discover_domain(library, domain, constraints=(), limit=5):
    """Run R1 and R2 on an installed release and its local catalog overlay."""
    if not isinstance(domain, str) or isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Supply a domain string and a positive method limit")
    if isinstance(constraints, str):
        constraints = [constraints]
    if not all(isinstance(value, str) and value.strip() for value in constraints):
        raise ValueError("Each deployment constraint needs a description")
    request = {"node_id": "R1", "entry": "domain", "domain": domain.strip(),
               "constraints": [value.strip() for value in constraints]}
    words = tuple(_words(request["domain"]))
    terms, phrases = _terms(words), _query_phrases(words)
    topic_end = next((i for i, word in enumerate(words) if word in QUALIFIERS), len(words))
    topic_terms = _terms(words[:topic_end]) or terms
    method_roles = topic_terms & METHOD_ROLES
    requested_operation = _requested_operation(terms)
    papers, methods = [], []
    catalog_frequency, reviewed_frequency, phrase_frequency = Counter(), Counter(), Counter()
    for pid, row in library.catalog.items():
        topics = [topic.get("display_name", "") if isinstance(topic, dict) else topic
                  for topic in row.get("topics", [])]
        classification = " ".join(t for t in [row.get("branch"), row.get("subbranch"), *topics] if t)
        paper_record = library.records.get(pid)
        metadata, title_phrases = _matched_fields({"title": row["title"], "classification": classification},
                                                  terms, phrases if paper_record else ())
        all_matches = set().union(*metadata.values())
        catalog_frequency.update(all_matches)
        if not paper_record and metadata:
            papers.append((pid, metadata))
        paper_phrases = set()
        for method in (paper_record or {}).get("methods", []):
            ids = [evidence_id(pid, key) for key in method["evidence_ids"]]
            witnesses = [library.witnesses.get(key) for key in ids]
            sources = " ".join(w.get(k, "") for w in witnesses if w
                               for k in ("paraphrase", "context", "locator"))
            method_fields, method_phrases = _matched_fields({
                "method_name": method["name"] + " " + method["id"],
                "bottleneck": method["bottleneck"], "operation": method["operation"],
                "phase": method["phase"], "method_evidence": sources}, terms, phrases)
            fields, phrase_fields = {**metadata, **method_fields}, {**title_phrases, **method_phrases}
            all_matches.update(set().union(*fields.values()))
            paper_phrases.update(set().union(*phrase_fields.values()))
            if fields:
                methods.append((pid, method, ids, fields, phrase_fields))
        if paper_record:
            reviewed_frequency.update(all_matches)
            phrase_frequency.update(paper_phrases)

    # Catalog-only additions must not change relative term weights for reviewed methods.
    weights = {t: log1p((len(library.records) + 1) / (1 + reviewed_frequency[t])) for t in terms}
    phrase_weights = {p: log1p((len(library.records) + 1) / (1 + count)) for p, count in phrase_frequency.items()}
    total = sum(weights[t] for t in sorted(terms))
    ranked, invalid = [], 0
    for pid, method, ids, fields, phrase_fields in methods:
        coverage, score = _rank(fields, weights, total)
        mechanism = _mechanism_score(phrase_fields, phrases, phrase_weights, weights, topic_terms)
        if coverage < MIN_TERM_COVERAGE and not mechanism and not requested_operation:
            continue
        doc = library.documents[pid]
        refs = [library.witnesses.get(key) for key in ids]
        if not refs or not all(w and w.get("id") == key and w.get("paper_id") == pid
                               and w.get("verification") == "verified" and w.get("source_url")
                               and w.get("sha256") == doc["sha256"] and w.get("version") == doc["version"]
                               for key, w in zip(ids, refs)):
            invalid += 1
            continue
        direct, operation_evidence = _direct_operation_matches(requested_operation, method, refs)
        if coverage < MIN_TERM_COVERAGE and not mechanism and not direct:
            continue
        supported_roles = method_roles.intersection(term for key in METHOD_FIELDS for term in fields.get(key, ()))
        paper = library.catalog[pid]
        candidate = {"method_id": pid + "#" + method["id"], "paper_id": pid, "title": paper["title"],
                     "branch": paper.get("branch"), "method_name": method["name"], "phase": method["phase"],
                     "bottleneck": method["bottleneck"], "operation": method["operation"],
                     "reported_conditions": method["conditions"], "costs": method["costs"],
                     "open_conditions": library.records[pid]["unknowns"], "evidence_ids": ids,
                     "source_locations": [w["source_url"] for w in refs],
                     "match": {"fields": {k: sorted(v) for k, v in fields.items()},
                               "method_roles": sorted(supported_roles),
                               "mechanism_phrases": {k: sorted(" ".join(p) for p in matched)
                                                     for k, matched in phrase_fields.items()},
                               "mechanism_score": round(mechanism, 4), "query_coverage": round(coverage, 4),
                               "field_score": round(score, 4)}}
        if requested_operation:
            candidate["match"]["operation_evidence_ids"] = operation_evidence
        ranked.append((direct, len(supported_roles), mechanism, coverage, score, candidate))
    ranked.sort(key=lambda hit: tuple(-score for score in hit[:-1]) + (hit[-1]["method_id"],))
    candidates = [hit[-1] for hit in ranked[:limit]]
    leads = []
    catalog_weights = {t: log1p((len(library.catalog) + 1) / (1 + catalog_frequency[t])) for t in terms}
    catalog_total = sum(catalog_weights[t] for t in sorted(terms))
    for pid, fields in papers:
        coverage, score = _rank(fields, catalog_weights, catalog_total)
        if coverage >= MIN_TERM_COVERAGE:
            leads.append((coverage, score, pid))
    leads.sort(key=lambda hit: (-hit[0], -hit[1], hit[2]))
    gaps = []
    if not terms:
        gaps.append("Supply a research direction with searchable terms.")
    elif not candidates:
        gaps.append("No reviewed method with a verified source matches a specific mechanism phrase or meets the term-coverage threshold.")
    if leads:
        gaps.append("Matching catalog-only papers require extraction and review before use as method seeds.")
    if invalid:
        gaps.append(f"Excluded {invalid} matching methods with missing or inconsistent published evidence.")
    report = {
        "node_id": "R2", "request": request, "status": "ready" if candidates else "coverage_gap",
        "publication": library.publication, "coverage": library.coverage(),
        "search": {"terms": sorted(terms), "unmatched_terms": sorted(t for t in terms
                                                                    if not reviewed_frequency[t] and not catalog_frequency[t]),
                   "field_weights": WEIGHTS, "minimum_weighted_term_coverage": MIN_TERM_COVERAGE,
                   "ranking": "Prefer a requested implementation role supported by the method’s description or pinned evidence. "
                              "Prioritize specific mechanism phrases in method names, operations, titles and their verified evidence. "
                              "Favor query wording; also match adjacent query terms found together in a source. "
                              "Deployment modifiers contribute term coverage but cannot alone identify a mechanism. "
                              "Otherwise require half the reviewed inverse-frequency term weight. Sort ties by term coverage, "
                              "then strongest matching field per term, then method ID. Constraints are carried to R4.",
                   "matching_methods": len(ranked), "matching_reviewed_papers": len({hit[-1]["paper_id"] for hit in ranked}),
                   "matching_catalog_only_papers": len(leads), "limit": limit, "truncated": len(ranked) > limit},
        "candidates": candidates, "evidence": {key: library.witnesses[key] for c in candidates for key in c["evidence_ids"]},
        "catalog_only": [{"paper_id": pid, "title": library.catalog[pid]["title"]} for _, _, pid in leads[:limit]],
        "gaps": gaps}
    if requested_operation:
        report["search"]["requested_operation"] = requested_operation
        report["search"]["ranking"] = ("Prioritize verified original passages describing the requested operation. "
                                       + report["search"]["ranking"])
    return {**report, "discovery_sha256": fingerprint(report)}

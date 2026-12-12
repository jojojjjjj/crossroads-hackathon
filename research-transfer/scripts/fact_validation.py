"""Deterministic S2 checks for a locked, item-level 0.2 draft.

Experiment IDs are item IDs. Arm IDs refer to printed labels in the experiment.
Quantitative observations carry their source span, printed unit and comparison scope.
The v1 fields are the exact public wording requested by the author.
"""

from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from functools import lru_cache
from pathlib import Path
import re

from jsonschema import Draft202012Validator

from records import endpoint_parts, evidence_id, fingerprint, strict_loads, validate_v1_item
from route_evidence import _verified_index, resolve_evidence
from sources import locate, match_excerpt


FACT_SCHEMA_PATH = Path(__file__).resolve().parents[1] / 'references/fact.schema.json'


KINDS = {"method", "experiment", "setting", "finding", "within_paper_mechanism", "unknown",
         "evidence", "citation_leads", "relation", "baseline_characterization"}
V1_TYPES = {"method", "finding", "unknown", "evidence", "relation"}
ROLES = {"backing", "optional", "scope", "binding", "endpoint", "evidence"}
COVERAGE_SECTIONS = ("abstract", "body", "tables_figures", "footnotes")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def label(value):
    return isinstance(value, str) and bool(value.strip())


def slug(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value) is not None


def digest_text(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def normalized(text):
    return " ".join(text.split())


def contains(text, word):
    return re.search(r"(?<!\w)" + re.escape(normalized(word)) + r"(?!\w)", normalized(text)) is not None


def numeric(value):
    try:
        # Interpret the typographic minus for arithmetic. Source matching still uses the printed glyph.
        parsed = Decimal(str(value).replace("−", "-"))
    except InvalidOperation as error:
        raise ValueError("Expected an original finite decimal value") from error
    require(parsed.is_finite() and abs(parsed.adjusted()) <= 100 and len(parsed.as_tuple().digits) <= 64,
            "Nonfinite or excessive numeric precision")
    return parsed


def v1_item(item):
    value = dict(item["v1"])
    if item["kind"] == "evidence":
        value["needle"] = item["v1_projection_needle"]
    if item["kind"] == "method" and "quality" not in value:
        require(not item.get("quality_evidence_ids"), "Review the available quality evidence before selecting a kind")
        value["quality"] = {"kind": "unknown", "reference": "No output-equivalence evidence recorded."}
    return value


def ref(item_id):
    return {"item_id": item_id}


def edge(item_id, target, role):
    return {"item_id": item_id, "target": ref(target), "role": role}


def required_review_edge(dependency):
    return dependency["role"] != "optional" or dependency["affects_claim"]


def source_location(item):
    if "pdf_visual" in item:
        return {key: item["pdf_visual"][key] for key in ("page", "image_sha256", "bbox")}
    return {key: item["v1"][key] for key in ("anchor", "page") if key in item["v1"]}


class Checks:
    def __init__(self, draft, document, sources_dir):
        self.draft = draft
        self.paper_id = draft["paper_id"]
        self.document = document
        self.sources_dir = sources_dir
        self.cache = {}
        self.index = _verified_index(sources_dir, document, self.cache)
        self.items = {}
        self.evidence_checks = {}
        self.page_images = {}
        self.disputes = defaultdict(list)
        self.slots = {}
        self.dependencies = []
        self.metrics = defaultdict(list)
        self.relations = set()

    def register_items(self):
        require(isinstance(self.draft["items"], list) and self.draft["items"], "A draft needs fact items")
        uids = set()
        for item in self.draft["items"]:
            require(isinstance(item, dict) and slug(item.get("id")) and item.get("kind") in KINDS,
                    "Invalid fact item ID or kind")
            item_id, kind = item["id"], item["kind"]
            require(item_id not in self.items, "Duplicate fact item " + item_id)
            self.items[item_id] = item
            if kind in V1_TYPES and "pdf_visual" not in item:
                value = v1_item(item)
                validate_v1_item(kind, value)
                if kind in ("method", "finding", "evidence"):
                    require(value["id"] == item_id, "Fact item and projected ID differ: " + item_id)
            else:
                require("v1" not in item, "Author-only fact cannot have a v1 payload")
            if kind == "method":
                uid = item.get("method_uid")
                require(label(uid) and uid not in uids, "Method requires a unique stable method_uid")
                uids.add(uid)
            else:
                require("method_uid" not in item, "Only a method carries its own method_uid")

    def evidence_item(self, evidence):
        item = self.items.get(evidence, {})
        require(item.get("kind") == "evidence", "Unknown locked evidence item: " + str(evidence))
        return item

    def passage(self, item):
        text = locate(self.index, item["v1"])
        require(isinstance(text, str), "Evidence location is missing: " + item["id"])
        return text

    def evidence_text(self, item):
        if "pdf_visual" in item:
            return item["pdf_visual"]["transcription"]
        return self.passage(item)

    def check_visual_evidence(self, item):
        from pdf_visual import verify_page_image

        item_id = item["id"]
        location = source_location(item)
        page = location["page"]
        require(self.index["format"] == "pdf", "Visual evidence requires a locked PDF: " + item_id)
        require(type(page) is int and 1 <= page <= len(self.index["pages"]),
                "Visual evidence refers to a missing physical PDF page: " + item_id)
        if page not in self.page_images:
            self.page_images[page] = verify_page_image(self.sources_dir, self.document, page)
        image = self.page_images[page]
        require(location["image_sha256"] == image["sha256"], "Visual evidence image fingerprint mismatch: " + item_id)
        left, top, right, bottom = location["bbox"]
        require(all(type(value) is int for value in location["bbox"])
                and 0 <= left < right <= image["width"] and 0 <= top < bottom <= image["height"],
                "Visual evidence region is outside the locked PDF page image: " + item_id)
        require(label(item["pdf_visual"]["transcription"]), "Visual evidence needs an author transcription: " + item_id)
        self.evidence_checks[item_id] = {"id": item_id, "locator": f"PDF page {page}", **location, "matched": False,
                                        "verification": "visual_review_required",
                                        "reason": "The image is locked. Its transcription requires independent review."}

    def evidence(self, item):
        item_id = item["id"]
        require(item.get("source_kind") in ("prose", "table", "figure", "footnote", "appendix"),
                "Evidence requires a source kind")
        require(item.get("support") in ("substantive", "locator_only"), "Evidence must declare its support role")
        if "pdf_visual" in item:
            self.check_visual_evidence(item)
            return
        require(label(item.get("matcher_version")), "Evidence matcher version is required")
        excerpt = item.get("original_excerpt")
        require(label(excerpt) and normalized(excerpt) in normalized(self.passage(item)),
                "Original evidence span is missing: " + item_id)
        doc_id = f"{self.paper_id}@{self.document['version']}:{self.document['format']}"
        value = v1_item(item)
        witness = {**value, "id": evidence_id(self.paper_id, item_id), "document_id": doc_id}
        reply = resolve_evidence(witness, {**self.document, "id": doc_id, "paper_id": self.paper_id},
                                 self.document, self.sources_dir, cache=self.cache)
        same_span = match_excerpt(excerpt, value["needle"])
        self.evidence_checks[item_id] = {"id": item_id, "locator": value["locator"],
                                        "matched": same_span and reply["verification"] == "verified",
                                        "reason": reply["reason"] if same_span else "v1 needle is outside the verified span"}

    def span(self, evidence, span, *required):
        item = self.evidence_item(evidence)
        location = "in the declared image transcription" if "pdf_visual" in item else "at its locked anchor"
        require(label(span) and normalized(span) in normalized(self.evidence_text(item)),
                "Printed span does not occur " + location + ": " + evidence)
        text = normalized(span)
        require(all(contains(text, token) for token in required),
                "Printed span does not support the bound value, unit or arm: " + str(evidence))
        return text

    def experiment(self, experiment_id):
        item = self.items.get(experiment_id, {})
        require(item.get("kind") == "experiment", "Unknown experiment: " + str(experiment_id))
        return item

    def check_experiment(self, item):
        arms = item["arms"]
        scopes = item["stat_scopes"]
        require(label(item.get("label")) and isinstance(arms, dict) and bool(arms)
                and all(slug(key) and label(value) for key, value in arms.items())
                and len(set(arms.values())) == len(arms)
                and isinstance(scopes, list) and bool(scopes) and all(label(v) for v in scopes),
                "Experiment needs printed arm labels and explicit statistical scopes")
        sources = item["evidence_ids"]
        require(isinstance(sources, list) and bool(sources), "Experiment needs anchored evidence")
        passages = [self.evidence_text(self.evidence_item(source)) for source in sources]
        require(all(any(contains(text, value) for text in passages) for value in (item["label"], *arms.values())),
                "Experiment label or arms lack locked evidence")

    def check_setting(self, item):
        require(label(item.get("printed")) and isinstance(item["applies_to"], list) and item["applies_to"],
                "Setting needs printed text and experiment/arm applicability")
        seen = set()
        for proof in item["applies_to"]:
            experiment_id, arm, evidence = (proof[k] for k in ("experiment_id", "arm", "evidence_id"))
            experiment = self.experiment(experiment_id)
            require(arm in experiment["arms"] and (experiment_id, arm) not in seen,
                    "Setting has an invalid or duplicate experiment/arm binding")
            seen.add((experiment_id, arm))
            self.span(evidence, proof["span"], experiment["label"], experiment["arms"][arm], item["printed"])
            self.dependencies.extend((edge(item["id"], experiment_id, "binding"), edge(item["id"], evidence, "evidence")))

    def bind_experiment(self, owner, row, experiment=None):
        experiment_id, arm = row["experiment_id"], row["arm"]
        experiment = experiment or self.experiment(experiment_id)
        require(arm in experiment["arms"], "Measurement arm is outside its experiment")
        settings = row["setting_ids"]
        require(isinstance(settings, list) and all(slug(key) for key in settings)
                and len(settings) == len(set(settings)), "Invalid measurement setting IDs")
        for setting in settings:
            item = self.items.get(setting, {})
            require(item.get("kind") == "setting" and any(
                link["experiment_id"] == experiment_id and link["arm"] == arm
                for link in item["applies_to"]), "Setting applies to another experiment or arm: " + setting)
            self.dependencies.append(edge(owner, setting, "binding"))
        self.dependencies.append(edge(owner, experiment_id, "binding"))
        return experiment

    def flag_incompatible_span(self, evidence, pattern):
        item = self.evidence_item(evidence)
        if "pdf_visual" in item:
            return
        needle = item["v1_projection_needle"]
        if re.search(pattern, normalized(needle)) is None:
            self.evidence_checks[evidence].update(matched=False, reason="v1 needle omits the observed value or unit")

    def jats_location(self, evidence):
        anchor = self.items.get(evidence, {}).get("v1", {}).get("anchor")
        return self.index["anchor_details"].get(anchor, {})

    def check_unit_location(self, evidence, header, kind):
        value = self.evidence_item(evidence)
        unit = self.evidence_item(header)
        same_group_error = "Separate unit evidence must be a header in the same table or figure"
        require(kind in {"table", "figure"}, same_group_error)
        if self.index["format"] != "jats":
            if "pdf_visual" in value or "pdf_visual" in unit:
                self.check_pdf_group(evidence, [header], same_group_error + " on the same physical PDF page")
            else:
                group = value.get("source_group")
                require(label(group) and unit.get("source_group") == group, same_group_error)
            return
        value = self.jats_location(evidence)
        unit = self.jats_location(header)
        require(label(value.get(kind)) and unit.get(kind) == value[kind], same_group_error)
        if kind == "table":
            value_columns, unit_columns = value.get("columns"), unit.get("columns")
            require(value_columns and unit_columns and unit.get("grid") == value.get("grid")
                    and unit.get("is_header") and unit.get("scope") not in {"row", "rowgroup"}
                    and unit_columns[0] <= value_columns[0] <= value_columns[1] <= unit_columns[1],
                    "Separate unit evidence must cover the JATS observation column")

    def check_pdf_group(self, evidence, refs, message):
        value = self.evidence_item(evidence)
        group = value.get("source_group")
        page = source_location(value)["page"]
        items = [self.evidence_item(ref) for ref in refs]
        require(label(group) and all(item.get("source_group") == group and source_location(item)["page"] == page
                                     for item in items), message)

    def check_jats_table_locations(self, evidence, row_id, column_id, table_refs):
        value_cell = self.jats_location(evidence)
        grid = value_cell.get("grid")
        rows, columns = value_cell.get("rows"), value_cell.get("columns")
        require(grid and rows and columns, "The observation must identify a JATS table value cell")
        row_cell, column_cell = self.jats_location(row_id), self.jats_location(column_id)
        require(row_cell.get("grid") == grid and row_cell.get("rows") and row_cell.get("columns")
                and row_cell["rows"][0] <= rows[0] <= rows[1] <= row_cell["rows"][1]
                and row_cell["columns"][1] < columns[0], "Table row label must belong to the observation row")
        require(column_cell.get("grid") == grid and column_cell.get("rows") and column_cell.get("columns")
                and column_cell.get("is_header") and column_cell.get("scope") not in {"row", "rowgroup"}
                and column_cell["columns"][0] <= columns[0] <= columns[1] <= column_cell["columns"][1]
                and column_cell["rows"][1] < rows[0], "Table column label must belong to the observation column")
        for entry in table_refs:
            detail = self.jats_location(entry["evidence_id"])
            require(detail.get("table") == value_cell["table"]
                    and detail.get("tag") in {"caption", "label", "fn", "table-wrap-foot"},
                    "Table context must remain in the same table caption, label or note")

    def table_context(self, owner, row, experiment, value_text):
        context = row["table_context"]
        row_ref, column_ref = context["row_evidence"], context["column_evidence"]
        row_id, column_id = row_ref["evidence_id"], column_ref["evidence_id"]
        table_refs = context.get("table_evidence", [])
        context_ids = [row_id, column_id, *(entry["evidence_id"] for entry in table_refs)]
        if self.index["format"] == "jats":
            self.check_jats_table_locations(row["evidence_id"], row_id, column_id, table_refs)
        else:
            self.check_pdf_group(row["evidence_id"], context_ids,
                                 "Visual table context must belong to the same table on the same physical PDF page")
        headings = [self.span(entry["evidence_id"], entry["span"]) for entry in (row_ref, column_ref)]
        arm = experiment["arms"][row["arm"]]
        require(any(contains(text, arm) for text in headings), "Table headings do not identify the observation arm")
        context_text = [value_text, *headings, *(self.span(entry["evidence_id"], entry["span"]) for entry in table_refs)]
        required = (experiment["label"], row["metric"], row["stat_scope"], row["denominator"])
        require(all(any(contains(text, label) for text in context_text) for label in required),
                "The observation cell and its table context do not establish the experiment or metric scope")
        for key in context_ids:
            self.dependencies.append(edge(owner, key, "evidence"))
        return {"row_evidence": row_id, "column_evidence": column_id,
                "table_evidence": [entry["evidence_id"] for entry in table_refs], "source_spans_sha256": fingerprint(context)}

    def measurement(self, owner, row, slot, *, prose=False):
        keys = ("experiment_id", "arm", "metric", "units", "stat_scope", "denominator", "evidence_id")
        require(all(label(row.get(key)) for key in keys), "Incomplete experiment/arm/metric/unit/scope binding")
        experiment = self.bind_experiment(owner, row)
        require(row["stat_scope"] in experiment["stat_scopes"], "Measurement statistical scope is outside its experiment")
        evidence = row["evidence_id"]
        evidence_item = self.evidence_item(evidence)
        value = numeric(row["value"])
        printed_value = row.get("printed_value")
        require(label(printed_value) and numeric(printed_value) == value, "Measurement altered a printed value")
        kind = evidence_item["source_kind"]
        require(kind == "prose" if prose else kind is not None, "Missing or incorrectly typed observation source")
        table_context = None
        if "table_context" in row:
            require(kind == "table" and (self.index["format"] == "jats" or "pdf_visual" in evidence_item),
                    "Separate table context requires a JATS table or a PDF table read from a page image")
            text = self.span(evidence, row["span"])
            table_context = self.table_context(owner, row, experiment, text)
        else:
            text = self.span(evidence, row["span"], experiment["label"], experiment["arms"][row["arm"]],
                             row["metric"], row["stat_scope"], row["denominator"])
        printed = r"(?<![\w.+−-])" + re.escape(normalized(printed_value))
        unit = re.escape(normalized(row["units"]))
        header = row.get("unit_evidence")
        if header:
            header_id = header["evidence_id"]
            self.check_unit_location(evidence, header_id, kind)
            unit_context = (row["metric"], row["units"])
            if table_context is None:
                unit_context = (experiment["label"], *unit_context)
            self.span(header_id, header["span"], *unit_context)
            self.flag_incompatible_span(header_id, r"(?<!\w)" + unit + r"(?!\w)")
            self.dependencies.append(edge(owner, header_id, "evidence"))
            value_pattern = printed + r"(?![\w.])"
        else:
            value_pattern = printed + r"\s*" + unit + r"(?!\w)"
        require(re.search(value_pattern, text) is not None,
                "Printed value and unit do not match the source: " + evidence)
        self.flag_incompatible_span(evidence, value_pattern)
        premise = {key: row[key] for key in keys}
        premise["settings"] = {key: fingerprint(self.items[key]) for key in sorted(row["setting_ids"])}
        premise["experiment_sha256"] = fingerprint(experiment)
        if table_context is not None:
            premise["table_context"] = table_context
        if header:
            premise["unit_header"] = source_location(self.evidence_item(header_id))
            premise["unit_evidence_id"] = header_id
        premise["location"] = source_location(evidence_item)
        premise["source_sha256"] = self.document["sha256"]
        premise["index_sha256"] = self.document["index_sha256"]
        if prose:
            other = row["against_arm"]
            require(other in experiment["arms"] and other != row["arm"]
                    and contains(text, experiment["arms"][other]), "Printed comparison arm lacks source proof")
            premise["against_arm"] = other
        self.slots[slot] = {"item_id": owner, "premise": premise, "premise_sha256": fingerprint(premise)}
        self.dependencies.append(edge(owner, evidence, "evidence"))
        return value

    def comparison(self, owner, comparison, number):
        dispute_id = comparison["dispute_id"]
        require(slug(dispute_id), "Comparison needs a stable dispute_id")
        prose, arms = comparison["prose"], comparison["table_arms"]
        require(isinstance(arms, list) and len(arms) == 2, "Comparison requires two original table or figure arms")
        primary, control = arms
        scope = ("experiment_id", "metric", "stat_scope", "denominator")
        require(all(primary[k] == control[k] == prose[k] for k in scope)
                and primary["units"] == control["units"] and primary["arm"] != control["arm"]
                and primary["arm"] == prose["arm"], "Cannot recalculate different experiments, units, arms or denominators")
        for row in arms:
            require(self.items.get(row["evidence_id"], {}).get("source_kind") in ("table", "figure"),
                    "Comparison arm must be tied to an original table or figure")
        prefix = f"{owner}:comparison:{number}"
        reported = self.measurement(owner, prose, prefix + ":prose", prose=True)
        value, baseline = (self.measurement(owner, row, prefix + ":" + role)
                           for role, row in zip(("primary", "baseline"), arms))
        formula = comparison["formula"]
        with localcontext() as context:
            context.prec = 320
            if formula == "difference":
                difference_units = {"%", "percentage points", "pp"} if primary["units"] == "%" else {primary["units"]}
                require(prose["units"] in difference_units, "Difference units do not match the original arms")
                recalculated = value - baseline
            elif formula in ("relative_percent", "ratio"):
                expected_units = {"%"} if formula == "relative_percent" else {"x", "×", "ratio"}
                require(baseline != 0 and prose["units"] in expected_units, "Invalid comparison unit or zero denominator")
                recalculated = ((value - baseline) * 100 / baseline if formula == "relative_percent" else value / baseline)
            else:
                raise ValueError("Unknown comparison calculation: " + str(formula))
            same_value = recalculated.quantize(Decimal(1).scaleb(reported.as_tuple().exponent),
                                               rounding=ROUND_HALF_UP) == reported
        disputed = not same_value or prose["against_arm"] != control["arm"]
        audit = {"dispute_id": dispute_id, "status": "disputed" if disputed else "consistent",
                 "prose": prose, "table_arms": arms, "recomputed": str(recalculated), "formula": formula}
        for role in ("prose", "primary", "baseline"):
            slot = self.slots[prefix + ":" + role]
            slot["premise"].update(comparison_role=role, formula=formula)
            slot["premise_sha256"] = fingerprint(slot["premise"])
        self.disputes[owner].append(audit)
        if not disputed:
            self.metrics[owner].extend(((primary["metric"], primary["units"], value, baseline),
                                        (prose["metric"], prose["units"], reported, None)))

    def item(self, item):
        owner, kind = item["id"], item["kind"]
        if kind == "evidence":
            return
        if kind == "setting":
            self.check_setting(item)
        if kind == "experiment":
            self.check_experiment(item)
        if kind == "unknown":
            scope = item["scope_ref"]
            require(scope == "paper" or (slug(scope) and scope in self.items and scope != owner),
                    "Unknown needs a valid scope_ref")
            if scope != "paper":
                self.dependencies.append(edge(owner, scope, "scope"))
                if item.get("required_for_scope"):
                    self.dependencies.append(edge(scope, owner, "scope"))
        if kind == "method":
            quality = v1_item(item)["quality"]["kind"]
            has_quality_evidence = bool(item.get("quality_evidence_ids"))
            require(has_quality_evidence == (quality != "unknown"),
                    "Record the reviewed quality kind together with its outcome evidence")
        for scoped in item.get("experiment_bindings", []):
            experiment = self.bind_experiment(owner, scoped)
            self.span(scoped["evidence_id"], scoped["span"], experiment["label"], experiment["arms"][scoped["arm"]])
            self.dependencies.append(edge(owner, scoped["evidence_id"], "evidence"))
        if kind == "finding":
            for method in item.get("method_refs", []):
                require(self.items.get(method, {}).get("kind") == "method", "Finding references an unknown method")
                self.dependencies.append(edge(owner, method, "scope"))
            for index, row in enumerate(item.get("measurements", [])):
                value = self.measurement(owner, row, f"{owner}:measurement:{index}")
                self.metrics[owner].append((row["metric"], row["units"], value, None))
            for index, comparison in enumerate(item.get("comparisons", [])):
                self.comparison(owner, comparison, index)
            for metric in item["v1"].get("metrics", []):
                key = (metric["name"], metric["unit"], numeric(metric["value"]),
                       numeric(metric["baseline"]) if "baseline" in metric else None)
                # A disputed item is retained for reconciliation and excluded in its entirety from D6.
                require(key in self.metrics[owner] or any(d["status"] == "disputed" for d in self.disputes[owner]),
                        "Projected metric has no matching locked observation: " + metric["name"])
        if kind == "citation_leads":
            self.span(item["evidence_id"], item["span"], item["ref_marker"])
            if self.index["format"] in {"html", "jats"}:
                reference = item.get("reference_anchor")
                indexed_ref = self.index["format"] == "html" or (
                    self.index["anchor_details"].get(reference, {}).get("tag") == "ref"
                )
                require(indexed_ref and locate(self.index, {"anchor": reference}),
                        "Citation lead does not identify an indexed reference")
            self.dependencies.append(edge(owner, item["evidence_id"], "evidence"))
        if kind == "relation":
            relation = item["v1"]
            kind_and_endpoints = tuple(relation[key] for key in ("kind", "subject", "object"))
            relation_kind, subject, target = kind_and_endpoints
            source_paper, source_method = endpoint_parts(subject)
            target_paper, target_method = endpoint_parts(target)
            require(source_paper == self.paper_id and subject != target and kind_and_endpoints not in self.relations,
                    "Invalid or duplicate relationship owned by this paper")
            self.relations.add(kind_and_endpoints)
            evidence_papers = {item_ref["paper_id"] for item_ref in relation["evidence"]}
            require(source_paper in evidence_papers, "Relationship needs locked evidence from its source paper")
            if relation_kind == "CITES":
                require(not source_method and not target_method and target_paper != self.paper_id,
                        "Reviewed citations connect distinct papers")
            else:
                require(self.items.get(source_method, {}).get("kind") == "method", "Unknown relationship subject method")
                self.dependencies.append(edge(owner, source_method, "endpoint"))
                if relation_kind == "USES_MECHANISM":
                    require(target.startswith("mechanism:") and slug(target.split(":", 1)[1]),
                            "Invalid reviewed mechanism identifier")
                else:
                    require(slug(target_method) and target_paper in evidence_papers,
                            "Lineage needs a method and locked evidence from both sides")
                    if target_paper == self.paper_id:
                        require(self.items.get(target_method, {}).get("kind") == "method", "Unknown relationship object method")
                        self.dependencies.append(edge(owner, target_method, "endpoint"))
            for item_ref in relation["evidence"]:
                if item_ref["paper_id"] == self.paper_id:
                    self.dependencies.append(edge(owner, item_ref["id"], "evidence"))
        evidence = [*item.get("evidence_ids", []), *item.get("quality_evidence_ids", []),
                    *item.get("v1", {}).get("evidence_ids", [])]
        if kind in {"unknown", "within_paper_mechanism", "baseline_characterization"}:
            require(bool(evidence), kind + " needs evidence")
        for evidence_id_ in evidence:
            self.evidence_item(evidence_id_)
            self.dependencies.append(edge(owner, evidence_id_, "evidence"))

    def check_dependencies(self):
        explicit = self.draft.get("dependencies", [])
        require(isinstance(explicit, list), "Expected a dependency list")
        unique = {}
        proven_bindings = {(dep["item_id"], dep["target"]["item_id"]) for dep in self.dependencies
                           if dep["role"] == "binding"}
        for dep in (*self.dependencies, *explicit):
            owner, target, role = (dep[key] for key in ("item_id", "target", "role"))
            require(owner in self.items and role in ROLES and isinstance(target, dict)
                    and slug(target.get("item_id")), "Unknown fact dependency")
            if set(target) == {"item_id"}:
                require(target["item_id"] in self.items and target["item_id"] != owner,
                        "Invalid local dependency target")
                if role == "evidence":
                    self.evidence_item(target["item_id"])
                if role == "binding":
                    require((owner, target["item_id"]) in proven_bindings,
                            "Experiment or setting binding needs anchored applicability")
            else:
                require(set(target) == {"item_id", "paper_id", "revision_id"}
                        and target["paper_id"] != self.paper_id and label(target["paper_id"])
                        and digest_text(target["revision_id"]), "Cross-paper dependencies require an exact revision")
                require(role != "binding", "Experiment and setting applicability belongs to the locked paper")
            group = dep.get("backing_group", "")
            require(label(group) if role == "backing" else not group, "Only required support uses a backing_group")
            affects = dep.get("affects_claim", False)
            require(type(affects) is bool and (not affects or role == "optional"), "Invalid optional benefit flag")
            key = (owner, target.get("paper_id", ""), target.get("revision_id", ""), target["item_id"], role, group)
            if key in unique:
                require(unique[key].get("affects_claim", False) == affects, "Conflicting dependency declarations")
            unique[key] = {"item_id": owner, "target": target, "role": role, "backing_group": group,
                           "affects_claim": affects}
        for item in self.items.values():
            if item["kind"] in ("method", "relation"):
                require(any(key[0] == item["id"] and key[4] == "backing" for key in unique),
                        "Method or relation requires a complete reviewed backing_group: " + item["id"])
        return [unique[key] for key in sorted(unique)]

    def required_visual_evidence(self, dependencies):
        visual_ids = [key for key, item in self.items.items() if "pdf_visual" in item]
        if not visual_ids:
            return {}
        dependents = defaultdict(set)
        for dep in dependencies:
            target = dep["target"]
            if set(target) == {"item_id"} and required_review_edge(dep):
                dependents[target["item_id"]].add(dep["item_id"])

        required = defaultdict(set)
        for visual in visual_ids:
            pending = [visual]
            while pending:
                item_id = pending.pop()
                if visual not in required[item_id]:
                    required[item_id].add(visual)
                    pending.extend(dependents[item_id])
        return {key: sorted(required[key]) for key in sorted(required)}

    def run(self):
        self.register_items()
        for item in self.items.values():
            if item["kind"] == "evidence":
                self.evidence(item)
        for item in self.items.values():
            self.item(item)
        dependencies = self.check_dependencies()
        dispute_ids = [d["dispute_id"] for group in self.disputes.values() for d in group]
        require(len(dispute_ids) == len(set(dispute_ids)), "Duplicate dispute_id in draft")
        for item in self.items.values():
            if item.get("blind_required"):
                require(any(slot["item_id"] == item["id"] for slot in self.slots.values()),
                        "A required blind check has no numeric slot: " + item["id"])
        visual_by_item = self.required_visual_evidence(dependencies)
        for slot in self.slots.values():
            visual_ids = visual_by_item.get(slot["item_id"])
            if visual_ids:
                slot["premise"]["pdf_visual_regions"] = {key: source_location(self.items[key]) for key in visual_ids}
                slot["premise_sha256"] = fingerprint(slot["premise"])
        return {"dependencies": dependencies, "evidence_checks": self.evidence_checks,
                "comparisons": dict(self.disputes), "slots": self.slots,
                "audit_sections": dict.fromkeys(COVERAGE_SECTIONS, "pending"),
                **({"visual_evidence_by_item": visual_by_item} if visual_by_item else {})}


@lru_cache(maxsize=1)
def fact_schema():
    return Draft202012Validator(strict_loads(FACT_SCHEMA_PATH.read_text(encoding="utf-8")))


def validate_facts(draft, paper, document, source_dir):
    error = next(fact_schema().iter_errors(draft), None)
    if error:
        location = ".".join(map(str, error.path)) or "root"
        raise ValueError(f"Invalid 0.2 draft at {location}: {error.message}")
    require(draft["schema_version"] == "0.2" and draft["paper_id"] == paper["paper_id"],
            "Fact draft does not identify the current paper and schema")
    lock = {key: document[key] for key in ("url", "version", "sha256", "index_sha256")}
    require(draft["document"] == lock and lock["version"] == paper["version"],
            "Fact draft does not match the locked document and index")
    return Checks(draft, document, source_dir).run()

"""Exercise JATS through the pinned document and evidence interfaces."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fact_validation import validate_facts
from route_evidence import resolve_evidence
from sources import digest, locate, read_source, read_view, write_json


def pinned_jats(root, raw):
    (root / "source.xml").write_bytes(raw)
    write_json(root / "index.json", read_source(raw, "jats"))
    return {
        "format": "jats", "raw": "source.xml", "index": "index.json", "version": "v1",
        "sha256": digest(raw), "index_sha256": digest((root / "index.json").read_bytes()),
        "url": "https://example.invalid/full.xml", "paper_id": "example", "id": "example@v1:jats",
    }


def evidence(key, anchor, passage, *, kind="prose"):
    return {
        "id": key, "kind": "evidence", "v1": {"id": key, "anchor": anchor, "locator": anchor, "paraphrase": passage},
        "original_excerpt": passage, "v1_projection_needle": passage, "matcher_version": "locked-span/1",
        "source_kind": kind, "support": "substantive",
    }


def fact_draft(doc, *items):
    return {
        "schema_version": "0.2", "paper_id": doc["paper_id"], "items": list(items), "dependencies": [],
        "document": {key: doc[key] for key in ("version", "url", "sha256", "index_sha256")},
    }


class JatsSourceTests(unittest.TestCase):
    def test_publisher_and_structural_anchors_locate_their_own_text(self):
        raw = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE article SYSTEM "https://example.invalid/article.dtd">
<article xmlns="urn:example:jats">
  <front><article-meta><abstract><p>Short description.</p></abstract></article-meta></front>
  <body>
    <sec xml:id="results">
      <title>Results</title>
      <p id="first">Mixed <bold>emphasis</bold> fits.</p>
      <p>Second paragraph.</p>
    </sec>
  </body>
</article>"""
        index = read_source(raw, "jats")
        self.assertEqual(index, read_source(raw, "jats"))
        self.assertEqual(index["format"], "jats")
        self.assertEqual(locate(index, {"anchor": "first"}), "Mixed emphasis fits.")
        self.assertIn("Results", locate(index, {"anchor": "results"}))
        synthetic = "jats:/article[1]/body[1]/sec[1]/p[2]"
        self.assertEqual(locate(index, {"anchor": synthetic}), "Second paragraph.")
        self.assertIsNone(locate(index, {"anchor": "unrecorded"}))
        self.assertIn("[first]", read_view(index))
        self.assertIn(f"[{synthetic}]", read_view(index))

    def test_resolved_evidence_checks_pinned_bytes_and_uses_the_document_url(self):
        raw = b'<article><body><p id="p1">This original passage verifies the witness.</p></body></article>'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            doc = pinned_jats(root, raw)
            reference = {
                "id": "example#evidence:pinned", "document_id": doc["id"],
                "needle": "original passage", "anchor": "p1",
            }
            reply = resolve_evidence(reference, doc, doc, root)
            self.assertEqual(reply["verification"], "verified")
            self.assertEqual(reply["source_url"], doc["url"])
            self.assertEqual(reply["context"], "This original passage verifies the witness.")

            (root / "source.xml").write_bytes(raw + b" ")
            self.assertEqual(resolve_evidence(reference, doc, doc, root)["verification"], "unavailable")

    def test_html_table_cells_keep_physical_columns_and_original_passages(self):
        raw = b"""<article><body><table-wrap id="table-a">
<label>Table A</label><caption><p>Results by destination.</p></caption>
<table><thead>
  <tr><th id="arm" rowspan="2">Arm</th><th id="group" colspan="2">Measurements</th></tr>
  <tr><th id="time" scope="col">Latency (ms)</th><th id="cost" scope="col">Cost (ms)</th></tr>
</thead><tbody>
  <tr id="first-row"><th scope="row">Variant A</th><td id="left">12</td><td id="right">15</td></tr>
</tbody></table>
<table-wrap-foot><fn id="note"><p>Clock excludes setup costs.</p></fn></table-wrap-foot>
</table-wrap></body></article>"""
        index = read_source(raw, "jats")
        self.assertEqual(locate(index, {"anchor": "left"}), "12")
        self.assertEqual(locate(index, {"anchor": "right"}), "15")
        self.assertEqual(locate(index, {"anchor": "note"}), "Clock excludes setup costs.")
        detail = index["anchor_details"]
        self.assertEqual(detail["left"]["rows"], [3, 3])
        self.assertEqual(detail["left"]["columns"], [2, 2])
        self.assertEqual(detail["right"]["columns"], [3, 3])
        self.assertEqual(detail["arm"]["rows"], [1, 2])
        self.assertEqual(detail["group"]["columns"], [2, 3])
        self.assertEqual(detail["time"]["columns"], [2, 2])
        self.assertTrue(detail["time"]["is_header"])
        self.assertEqual(detail["note"]["table"], "table-a")
        self.assertIn("[left] (row 3, column 2)", read_view(index))

    def test_cals_named_cells_keep_column_ranges_across_rows(self):
        raw = b"""<article xmlns:oasis="urn:oasis:names:tc:exchange:1.0"><body>
<table-wrap id="table-b"><oasis:table><oasis:tgroup cols="4" id="cals-grid">
  <oasis:colspec colname="name"/><oasis:colspec colnum="2" colname="a"/>
  <oasis:colspec colname="b"/><oasis:colspec colname="c"/>
  <oasis:thead><oasis:row>
    <oasis:entry colname="name">Method</oasis:entry>
    <oasis:entry id="range" namest="a" nameend="c">Observed values</oasis:entry>
  </oasis:row></oasis:thead>
  <oasis:tbody>
    <oasis:row><oasis:entry colname="name" morerows="1">Baseline</oasis:entry>
      <oasis:entry colname="b" id="base-b"><p id="value-copy">21</p></oasis:entry>
    </oasis:row>
    <oasis:row id="last-row"><oasis:entry id="after-baseline">22</oasis:entry></oasis:row>
  </oasis:tbody>
</oasis:tgroup></oasis:table></table-wrap>
</body></article>"""
        index = read_source(raw, "jats")
        detail = index["anchor_details"]
        self.assertEqual(detail["range"]["columns"], [2, 4])
        self.assertTrue(detail["range"]["is_header"])
        self.assertEqual(detail["base-b"]["columns"], [3, 3])
        self.assertEqual(detail["base-b"]["grid"], "cals-grid")
        self.assertEqual(detail["value-copy"]["columns"], [3, 3])
        self.assertEqual(detail["after-baseline"]["rows"], [3, 3])
        self.assertEqual(detail["after-baseline"]["columns"], [2, 2])
        self.assertEqual(locate(index, {"anchor": "base-b"}), "21")
        self.assertEqual(locate(index, {"anchor": "last-row"}), "22")

    def test_formula_structure_cross_references_and_external_assets(self):
        raw = rb"""<article xmlns:m="http://www.w3.org/1998/Math/MathML"
           xmlns:xlink="http://www.w3.org/1999/xlink"><body>
<p>Compare <xref id="fig-ref" ref-type="fig" rid="fig1">Fig. 1</xref> with
<xref id="eq-ref" ref-type="disp-formula" rid="eq1">Eq. 1</xref>.</p>
<fig id="fig1"><label>Figure 1</label><caption><p>An example diagram.</p></caption>
  <graphic id="diagram" xlink:href="diagrams/fig1.png"/>
</fig>
<fig id="empty-figure"><caption><p>Caption supplied without a diagram.</p></caption></fig>
<disp-formula id="eq1"><label>Eq. 1</label><alternatives>
  <m:math id="mathml"><m:mfrac><m:mi>x</m:mi><m:mn>3</m:mn></m:mfrac></m:math>
  <tex-math id="tex"><![CDATA[\frac{x}{3}]]></tex-math>
</alternatives></disp-formula>
<supplementary-material id="appendix-file" xlink:href="support/notes.zip"/>
</body></article>"""
        index = read_source(raw, "jats")
        details = index["anchor_details"]
        self.assertEqual(details["fig-ref"]["targets"], ["fig1"])
        self.assertEqual(details["eq-ref"]["targets"], ["eq1"])
        self.assertEqual(locate(index, {"anchor": "tex"}), r"\frac{x}{3}")
        self.assertIn("mfrac", details["mathml"]["mathml"])
        self.assertEqual(locate(index, {"anchor": "mathml"}), "x 3")
        self.assertEqual(locate(index, {"anchor": "diagram"}), "")
        self.assertEqual(details["diagram"]["asset_href"], "diagrams/fig1.png")
        self.assertEqual(details["appendix-file"]["asset_href"], "support/notes.zip")
        view = read_view(index)
        self.assertIn("MathML", view)
        self.assertIn("graphic payload outside the pinned XML", view)
        self.assertIn("figure graphic missing from the XML", view)
        self.assertIn("attachment payload outside the pinned XML", view)
        self.assertIn("An example diagram.", locate(index, {"anchor": "fig1"}))

    def test_fact_rejects_units_from_the_wrong_jats_column(self):
        raw = b"""<article><body><p id="setup">Trial A assigns Fast.</p>
<table-wrap><table><thead><tr>
  <th id="bad">Trial A Latency ms</th><th id="good">Trial A Latency ms</th>
</tr></thead><tbody><tr>
  <td>Other result</td><td id="result">Trial A Fast requests p50 Latency 12</td>
</tr></tbody></table></table-wrap></body></article>"""
        duration = "Trial A Fast requests p50 Latency 12"
        units = "Trial A Latency ms"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            doc = pinned_jats(root, raw)
            observation = {
                "experiment_id": "trial", "arm": "fast", "setting_ids": [], "evidence_id": "reading",
                "span": duration, "metric": "Latency", "units": "ms", "stat_scope": "p50",
                "denominator": "requests", "value": 12, "printed_value": "12",
                "unit_evidence": {"evidence_id": "wrong-units", "span": units},
            }
            draft = fact_draft(
                doc, evidence("setup", "setup", "Trial A assigns Fast."),
                evidence("reading", "result", duration, kind="table"),
                evidence("wrong-units", "bad", units, kind="table"),
                evidence("right-units", "good", units, kind="table"),
                {
                    "id": "trial", "kind": "experiment", "label": "Trial A", "arms": {"fast": "Fast"},
                    "stat_scopes": ["p50"], "evidence_ids": ["setup"],
                },
                {
                    "id": "finding", "kind": "finding", "measurements": [observation],
                    "v1": {"id": "finding", "kind": "measurement", "claim": duration, "conditions": [],
                           "costs": [], "evidence_ids": ["reading"]},
                },
            )
            with self.assertRaisesRegex(ValueError, "observation column"):
                validate_facts(draft, doc, doc, root)
            observation["unit_evidence"]["evidence_id"] = "right-units"
            self.assertIn("finding:measurement:0", validate_facts(draft, doc, doc, root)["slots"])

    def test_jats_citation_lead_requires_a_real_reference_anchor(self):
        raw = b"""<article><body><p id="claim">See <xref ref-type="bibr" rid="r1">reference one</xref>
for details.</p></body><back><ref-list><ref id="r1"><mixed-citation>Original example study.</mixed-citation>
</ref></ref-list></back></article>"""
        passage = "See reference one for details."
        with TemporaryDirectory() as directory:
            root = Path(directory)
            doc = pinned_jats(root, raw)
            citation = {
                "id": "citation", "kind": "citation_leads", "evidence_id": "claim",
                "span": passage, "ref_marker": "reference one", "reference_anchor": "claim",
            }
            draft = fact_draft(doc, evidence("claim", "claim", passage), citation)
            with self.assertRaisesRegex(ValueError, "indexed reference"):
                validate_facts(draft, doc, doc, root)
            citation["reference_anchor"] = "r1"
            self.assertIn("claim", validate_facts(draft, doc, doc, root)["evidence_checks"])

    def test_measurement_keeps_its_own_cell_and_separate_table_context(self):
        raw = b"""<article><body><table-wrap id="trial-table">
<caption id="caption">Trial A reports p50 Latency for requests.</caption>
<table><thead><tr><th>Arm</th><th id="latency">Latency (ms)</th></tr></thead>
<tbody><tr><td id="fast">Fast</td><td id="reading">12.0</td></tr>
<tr><td id="different-row">Fast</td><td>15.0</td></tr></tbody></table>
</table-wrap></body></article>"""
        scope = "Trial A reports p50 Latency for requests."
        with TemporaryDirectory() as directory:
            root = Path(directory)
            doc = pinned_jats(root, raw)
            context = {
                "row_evidence": {"evidence_id": "fast", "span": "Fast"},
                "column_evidence": {"evidence_id": "latency", "span": "Latency (ms)"},
                "table_evidence": [{"evidence_id": "caption", "span": scope}],
            }
            measurement = {
                "experiment_id": "trial", "arm": "fast", "setting_ids": [], "evidence_id": "reading",
                "span": "12.0", "value": 12, "printed_value": "12.0", "metric": "Latency", "units": "ms",
                "stat_scope": "p50", "denominator": "requests", "table_context": context,
                "unit_evidence": {"evidence_id": "latency", "span": "Latency (ms)"},
            }
            draft = fact_draft(doc,
                evidence("caption", "caption", scope, kind="table"),
                evidence("latency", "latency", "Latency (ms)", kind="table"),
                evidence("fast", "fast", "Fast", kind="table"),
                evidence("different-row", "different-row", "Fast", kind="table"),
                evidence("reading", "reading", "12.0", kind="table"),
                {"id": "trial", "kind": "experiment", "label": "Trial A", "arms": {"fast": "Fast"},
                 "stat_scopes": ["p50"], "evidence_ids": ["caption", "fast"]},
                {"id": "finding", "kind": "finding", "measurements": [measurement],
                 "v1": {"id": "finding", "kind": "measurement", "claim": "Trial A reports latency of 12.0 ms.",
                        "conditions": [], "costs": [], "evidence_ids": ["reading", "latency", "fast", "caption"]}},
            )
            checked = validate_facts(draft, doc, doc, root)
            premise = checked["slots"]["finding:measurement:0"]["premise"]
            self.assertEqual(premise["table_context"]["row_evidence"], "fast")
            context["row_evidence"]["evidence_id"] = "different-row"
            with self.assertRaisesRegex(ValueError, "observation row"):
                validate_facts(draft, doc, doc, root)

    def test_printed_unicode_minus_is_retained_in_measurement_evidence(self):
        raw = '<article><body><p id="result">Trial A Fast p50 Latency for requests changed by −12.5 ms.</p></body></article>'.encode()
        passage = "Trial A Fast p50 Latency for requests changed by −12.5 ms."
        with TemporaryDirectory() as directory:
            root = Path(directory)
            doc = pinned_jats(root, raw)
            measurement = {"experiment_id": "trial", "arm": "fast", "metric": "Latency", "units": "ms",
                           "stat_scope": "p50", "denominator": "requests", "setting_ids": [], "evidence_id": "e-result",
                           "span": passage, "value": -12.5, "printed_value": "−12.5"}
            draft = fact_draft(doc, evidence("e-result", "result", passage),
                {"id": "trial", "kind": "experiment", "label": "Trial A", "arms": {"fast": "Fast"},
                 "stat_scopes": ["p50"], "evidence_ids": ["e-result"]},
                {"id": "finding", "kind": "finding", "measurements": [measurement],
                 "v1": {"id": "finding", "kind": "measurement", "claim": passage,
                        "conditions": [], "costs": [], "evidence_ids": ["e-result"]}},
            )
            self.assertIn("finding:measurement:0", validate_facts(draft, doc, doc, root)["slots"])
            measurement["printed_value"] = "-12.5"
            with self.assertRaisesRegex(ValueError, "Printed value and unit do not match"):
                validate_facts(draft, doc, doc, root)

    def test_external_entities_cannot_supply_source_text(self):
        with TemporaryDirectory() as directory:
            resource = Path(directory) / "external.txt"
            resource.write_text("This text is outside the pinned XML.", encoding="utf-8")
            raw = f"""<!DOCTYPE article [
<!ENTITY outside SYSTEM "{resource.as_uri()}">
]>
<article><body><p>&outside;</p></body></article>""".encode()
            with self.assertRaisesRegex(ValueError, "unsupported XML entity"):
                read_source(raw, "jats")

    def test_reads_a_declared_encoding_and_a_single_article_envelope(self):
        raw = """<?xml version="1.0" encoding="UTF-16"?>
<article-set><article><body><p id="local">Café &amp; tea.</p></body></article></article-set>""".encode("utf-16")
        index = read_source(raw, "jats")
        self.assertEqual(locate(index, {"anchor": "local"}), "Café & tea.")

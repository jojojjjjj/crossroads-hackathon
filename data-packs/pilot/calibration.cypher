// 只在校准库运行。输入从 --fetch-params fixture=... 读取。
UNWIND $fixture.papers AS row
MERGE (p:Paper:Endpoint {id: row.paper_id})
SET p.title = row.title, p.branch = row.branch;

UNWIND $fixture.documents AS row
MATCH (p:Paper {id: row.paper_id})
MERGE (d:Document {id: row.document_id})
SET d.version = row.version, d.url = row.url, d.sha256 = row.sha256
MERGE (p)-[:HAS_DOCUMENT]->(d);

UNWIND $fixture.evidence AS row
MATCH (d:Document {id: row.document_id})
MERGE (e:Evidence {id: row.evidence_id})
SET e.anchor = row.anchor, e.locator = row.locator, e.paraphrase = row.paraphrase
MERGE (e)-[:LOCATED_IN]->(d);

UNWIND $fixture.methods AS row
MATCH (p:Paper {id: row.paper_id})
MERGE (m:Method:Endpoint {id: row.method_id})
SET m.name = row.name, m.stage = row.stage, m.bottleneck = row.bottleneck, m.operation = row.operation
MERGE (p)-[:DESCRIBES]->(m)
WITH m, row
UNWIND row.evidence_ids AS id
MATCH (e:Evidence {id: id})
MERGE (m)-[:SUPPORTED_BY]->(e);

UNWIND $fixture.mechanisms AS row
MERGE (m:Mechanism:Endpoint {id: row.mechanism_id})
SET m.name = row.name;

UNWIND $fixture.assertions AS row
WITH row WHERE row.review = 'verified' AND row.origin = 'paper_report'
MATCH (s:Endpoint {id: row.subject_id}), (o:Endpoint {id: row.object_id})
MERGE (a:Assertion {id: row.assertion_id})
SET a.kind = row.kind, a.scope = row.scope, a.review = row.review, a.origin = row.origin
MERGE (a)-[:SUBJECT]->(s)
MERGE (a)-[:OBJECT]->(o)
WITH a, row
UNWIND row.evidence AS ref
MATCH (e:Evidence {id: ref.evidence_id})
MERGE (a)-[r:SUPPORTED_BY]->(e)
SET r.role = ref.role;

WITH $fixture.experiment AS row
MERGE (x:Experiment {id: row.experiment_id})
SET x.kind = row.experiment_type, x.model = row.model, x.qps = row.qps, x.workload = row.workload,
    x.hardware_profile = row.hardware_profile, x.tensor_parallel_degree = row.tensor_parallel_degree,
    x.simulator = row.simulator, x.evidence_family_id = row.evidence_family_id;

UNWIND $fixture.comparisons AS row
WITH row WHERE row.review = 'verified' AND row.origin = 'paper_report'
MATCH (x:Experiment {id: row.experiment_id}), (s:Method {id: row.subject_id}), (b:Method {id: row.baseline_id})
MERGE (c:Comparison {id: row.comparison_id})
SET c.ttft_ms = row.conditions.ttft_ms, c.tpot_ms = row.conditions.tpot_ms,
    c.metric = row.metric, c.unit = row.unit, c.subject_value = row.subject_value, c.baseline_value = row.baseline_value
MERGE (c)-[:IN_EXPERIMENT]->(x)
MERGE (c)-[:SUBJECT]->(s)
MERGE (c)-[:BASELINE]->(b)
WITH c, row
UNWIND row.evidence_ids AS id
MATCH (e:Evidence {id: id})
MERGE (c)-[:SUPPORTED_BY]->(e);

// BEGIN READ-ONLY CHECKS
// 共享机制连接两侧论文，返回独立的原文证据。
MATCH (m1:Method)<-[:SUBJECT]-(a1:Assertion {kind:'USES_MECHANISM'})-[:OBJECT]->(g:Mechanism)
      <-[:OBJECT]-(a2:Assertion {kind:'USES_MECHANISM'})-[:SUBJECT]->(m2:Method)
MATCH (a1)-[:SUPPORTED_BY]->(e1:Evidence)-[:LOCATED_IN]->(d1:Document),
      (a2)-[:SUPPORTED_BY]->(e2:Evidence)-[:LOCATED_IN]->(d2:Document)
WHERE m1.id < m2.id
RETURN g.name AS mechanism, m1.name AS method1, m2.name AS method2,
       d1.url + '#' + e1.anchor AS source1, d2.url + '#' + e2.anchor AS source2
ORDER BY mechanism;

// 从目标缓存找到沿用它的草稿组件，再从同一工作进入另一个方法及其共享机制。
MATCH (target:Method {id:'stream-window'})<-[:OBJECT]-(use:Assertion {kind:'BUILDS_ON'})
      -[:SUBJECT]->(draft:Method)<-[:DESCRIBES]-(p:Paper)-[:DESCRIBES]->(sibling:Method)
MATCH (sibling)<-[:SUBJECT]-(:Assertion {kind:'USES_MECHANISM'})-[:OBJECT]->(g:Mechanism)
      <-[:OBJECT]-(a:Assertion {kind:'USES_MECHANISM'})-[:SUBJECT]->(candidate:Method)
MATCH (a)-[:SUPPORTED_BY]->(e:Evidence)-[:LOCATED_IN]->(d:Document)
WHERE candidate.id <> sibling.id
RETURN target.name AS target, draft.name AS uses_target, g.name AS mechanism, candidate.name AS candidate,
       d.url + '#' + e.anchor AS candidate_evidence;

// 不同门槛对应不同排名，指标依旧是仿真的双 SLO 请求达标率。
MATCH (c:Comparison)-[:IN_EXPERIMENT]->(x:Experiment),
      (c)-[:SUPPORTED_BY]->(e:Evidence {id:'tai-slo-table'})-[:LOCATED_IN]->(d:Document)
RETURN c.ttft_ms AS ttft_ms, c.tpot_ms AS tpot_ms, c.baseline_value AS aggregation_pct,
       c.subject_value AS disaggregation_pct, x.kind AS experiment_type, x.qps AS qps,
       d.url + '#' + e.anchor AS evidence
ORDER BY ttft_ms;

// 验证继承/改动记载数量以及同一机制不会生成虚假的继承。
MATCH (a:Assertion) RETURN a.kind AS kind, count(a) AS records ORDER BY kind;

MATCH (a:Assertion {kind:'BUILDS_ON'})-[:SUBJECT]->(s:Method), (a)-[:OBJECT]->(o:Method)
WHERE (s.id = 'magic-self' AND o.id = 'tri-self') OR (s.id = 'dist-pd' AND o.id = 'split-pd')
RETURN count(a) AS unsupported_inheritances;

MATCH (p:Paper {id:$paper})-[r:DESCRIBES|REPORTS]->(n)-[:SUPPORTED_BY]->(e:Evidence)-[:LOCATED_IN]->(d:Document)
RETURN p.title AS title, p.id AS paper, type(r) AS kind, properties(n) AS record, properties(e) AS evidence, properties(d) AS document
ORDER BY n.id, e.id LIMIT 160

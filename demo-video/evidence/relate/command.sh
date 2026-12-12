relate query -d pilot.rl --read-only --mode table \
  --param paper=archive:SOCIAL-0001 '
MATCH (p:Paper {id:$paper})-[:DESCRIBES]->(m:Method)
MATCH (p)-[:REPORTS]->(f:Finding)
MATCH (m)-[:SUPPORTED_BY]->(e:Evidence)<-[:SUPPORTED_BY]-(f)
RETURN m.name AS method, f.kind AS finding, e.locator AS source
ORDER BY source LIMIT 8'

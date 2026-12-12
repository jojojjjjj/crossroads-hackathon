#!/bin/sh
# Run from demo-video/evidence/relate with Relate 1.1.0 on PATH.
set -eu
relate --version > version.txt
grep -F 'Relate v1.1.0' version.txt
archive=../../../data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip
unzip -o "$archive" pilot.rl manifest.json
RELATE_PREVIEW=ontology relate query --read-only -d pilot.rl --json 'CALL db.ontology.get()' > ontology.json
relate query --read-only -d pilot.rl --json 'MATCH (a)-[r]->(b) RETURN labels(a), type(r), labels(b), count(*) LIMIT 20' > schema.json
relate query --read-only -d pilot.rl --json 'CALL db.schema.nodeTypeProperties()' --max-rows 500 > props.json
for id in SOCIAL-0001 BIOMED-0011; do
    relate query --read-only -d pilot.rl --param paper=archive:$id --json --max-rows 160 < evidence.cypher > "$id.json"
done
sh command.sh
python3 graph.py
python3 verify.py

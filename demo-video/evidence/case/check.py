from pathlib import Path
import xml.etree.ElementTree as ET,sys,json,hashlib,re
root=Path(sys.argv[1])
materials=json.loads(Path("assets/case/material.json").read_text())
rows=[]
for paper in ("SOCIAL-0001","BIOMED-0011"):
 record=next(json.loads(l) for l in open(root/'offline-manifest.jsonl') if paper in l)
 data=(root/record['offline_file']).read_bytes()
 sha=hashlib.sha256(data).hexdigest()
 xml=ET.fromstring(data)
 print(paper,sha)
 for i,p in enumerate(xml.findall(".//body//p")):
  text=" ".join("".join(p.itertext()).split())
  if re.search("prompts?|reviewing intensity|reviewing rate|vibrat|intensity is|probability of recall|prolonged sitting",text,re.I):
   print(i,text[:1100])
 for e in materials['evidence']:
  if e['paper_id']=='archive:'+paper:
   assert sha==e['sha256']
   node=xml.find('./'+e['anchor'].split('/article[1]/',1)[1])
   if node is not None and e['needle'] in ' '.join(''.join(node.itertext()).split()):
    rows.append({k:e[k] for k in ('id','source_url','anchor','locator','sha256','verification','paraphrase')})
Path('evidence/case/checked.json').write_text(json.dumps(rows,indent=2))

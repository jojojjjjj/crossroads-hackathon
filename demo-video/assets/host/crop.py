"""Retain only the active command lines of a live terminal, dropping all unrelated content."""
import json,pathlib
raw=pathlib.Path('.private.json')
data=json.loads(raw.read_text())
out=[]
for t,rows,x,y,hidden in data:
 if t<5 or t>10.55:continue
 indices=[i for i,r in enumerate(rows) if r.startswith('› $')]
 if not indices:continue
 i=indices[-1]
 lines=[rows[i].rstrip(),rows[i+1].rstrip() if rows[i+1].startswith('  ') else '']
 if out and out[-1][1]==lines:continue
 out.append([t,lines,x,y-i,hidden])
for row in out:print(row)
if len(out)>3:
 assert all('~/' not in str(r) and '/Users/' not in str(r) for r in out)
 pathlib.Path('input.json').write_text(json.dumps(out,ensure_ascii=False,indent=1)+'\n')

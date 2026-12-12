"""Build the film's explanatory projection directly from the read-only CLI output."""
import json, pathlib, hashlib
from xml.sax.saxutils import escape
def load(path):
    return json.loads(pathlib.Path(path).read_text())
manifest=load("manifest.json")
assert manifest["files"]["pilot.rl"]["sha256"]==hashlib.sha256(pathlib.Path("pilot.rl").read_bytes()).hexdigest()
assert manifest["counts"]["reviewed_method_relations"]==0
rows=load("SOCIAL-0001.json")["data"]
method,=[r for r in rows if r["kind"]=="DESCRIBES" and r["evidence"]["id"].endswith(":theorem")]
finding,=[r for r in rows if r["kind"]=="REPORTS" and r["evidence"]==method["evidence"]]
assert method["document"]==finding["document"] and method["paper"]==finding["paper"]
nodes={"paper":{"id":method["paper"], "title":method["title"]},
       "method":{k:method["record"][k] for k in ("id","name","phase")},
       "finding":{k:finding["record"][k] for k in ("id","kind","claim")},
       "source":method["evidence"],"document":method["document"]}
edges=[["paper",method["kind"],"method"],["paper",finding["kind"],"finding"],
       ["method","SUPPORTED_BY","source"],["finding","SUPPORTED_BY","source"],
       ["source","LOCATED_IN","document"]]
data=dict(release=manifest["version"],reviewed_method_relations=0, nodes=nodes,edges=edges)
pathlib.Path("../../graph-data.json").write_text(json.dumps(data,indent=2)+"\n")
style=load("../../style.json")["colors"]
ink,focus,paper=map(style.get,["ink","focus","paper"])
svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080"><rect width="1920" height="1080" fill="{paper}"/>']
def text(x,y,txt,size,color=ink,bold=False,center=False):
    svg.append(f'<text x="{x}" y="{y}" font-family="Arial, sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{"middle" if center else "start"}">{escape(txt)}</text>')
text(110,117,'RELATE     /     EXPLANATORY DIAGRAM',28,focus,True)
text(110,230,'Two paths to the same passage.',88,ink,True)
for y in [405,735]:
    svg.append(f'<path d="M 295,570 C 540,570 530,{y} 815,{y} H 1105 C 1390,{y} 1380,570 1625,570" fill="none" stroke="{focus}" stroke-width="4"/>')
for x,y,label,detail in [(295,570,'PAPER',method["paper"].split(":")[1]),(960,405,'METHOD',method["record"]["name"]),(960,735,'FINDING','Review more as recall falls'),(1625,570,'SOURCE','Theorem 3, Eq. 9')]:
    svg.append(f'<circle cx="{x}" cy="{y}" r="24" fill="{focus}" stroke="{paper}" stroke-width="8"/>')
    text(x,y-49,label,28,focus,True,True)
    text(x,y+76,detail,43,ink,True,True)
text(960,871,'Single-item memory model',29,focus,False,True)
text(110,975,'Crossroads '+manifest['version']+'    /    '+method['title']+'    /    PMC6410796',26,focus)
svg.append('</svg>')
pathlib.Path('diagram.svg').write_text('\n'.join(svg)+'\n')

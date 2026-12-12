"""Verify that the film's cast, card, and case evidence agree with the graph."""
import json, pathlib
def load(path):
    return json.loads(pathlib.Path(path).read_text())
verified={r["id"]:r for r in load("../case/checked.json")}
for name in ("SOCIAL-0001","BIOMED-0011"):
    rows=load(name+".json")["data"]
    assert len(rows)<160
    for r in rows:
        e=r["evidence"]
        v=verified[e["id"]]
        assert (v["sha256"],v["anchor"],v["locator"],v["verification"])==(r["document"]["sha256"],e["anchor"],e["locator"],"verified")
    print(name,len(rows),"paths,",len({r["evidence"]["id"] for r in rows}),"unique source locations matched")
events=[json.loads(x) for x in pathlib.Path("query.cast").read_text().splitlines()][1:]
render_path=pathlib.Path("../../src/cast.json")
if render_path.exists():
    assert events==load(render_path)
trace="".join(row[2] for row in events)
assert pathlib.Path("command.sh").read_text().strip()==trace.split("+---")[0].strip()[2:].replace("\r\n> ","\n")
rows=load("SOCIAL-0001.json")["data"]
pairs={(m["record"]["name"],f["record"]["kind"],m["evidence"]["locator"])
       for m in rows if m["kind"]=="DESCRIBES" for f in rows if f["kind"]=="REPORTS" and f["evidence"]==m["evidence"]}
output={tuple(json.loads(s) for s in line.split("|")[1:-1]) for line in trace.splitlines() if line.startswith('| "')}
assert pairs==output and len(pairs)==5
print("Recorded command matches. All five result rows agree with the evidence paths.")
assert load("../../graph-data.json")["nodes"]["source"]["id"]=="archive:SOCIAL-0001#evidence:theorem"

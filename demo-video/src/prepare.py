"""Decode the selected takes for the frame-reuse renderer."""
from pathlib import Path
import json,subprocess
Path('.temp').mkdir(exist_ok=True)
for name,video,frames in [('host','host/input',180),('bio','atlas/biomed',64)]:
    subprocess.run(['ffmpeg','-loglevel','error','-y','-i','assets/'+video+'.mp4','-frames:v',str(frames),'-start_number','0','-q:v','1','.temp/'+name+'%d.jpg'],check=True)
report=Path('evidence/case/report.md').read_text().splitlines()
rows=[]
for label in ['Current baseline','Proposed adaptation','Success criterion','Risk']:
    line=next(l for l in report if l.startswith('- **'+label+'**'))
    rows.append([label,line.split(' — ')[1].split(' / ')[0]])
Path('src/report.json').write_text(json.dumps(rows,indent=2))
Path('src/cast.json').write_text(json.dumps([json.loads(s) for s in Path('evidence/relate/query.cast').read_text().splitlines()[1:]])+'\n')

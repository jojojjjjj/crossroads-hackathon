"""Package tracked film files and a strict allowlist of local media."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import json, subprocess, sys, shutil

def checksum(path):
    return sha256(path.read_bytes()).hexdigest()

target=Path(sys.argv[1]).absolute()
target.mkdir(parents=True,exist_ok=False)
revision=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
tracked=subprocess.check_output(['git','ls-files','-z','.']).decode().strip('\x00').split('\x00')
files={Path(f) for f in tracked}
for row in Path('assets/SHA256SUMS').read_text().splitlines():
    digest,name=row.split('  ',1)
    f=Path(name)
    assert checksum(f)==digest, f
    files.add(f)
for file in ['dist/Crossroads-demo.mp4','dist/Contact-sheet.jpg','dist/Cover.jpg','dist/verification.json','evidence/relate/diagram.png']:
    files.add(Path(file))
assert checksum(Path('dist/Crossroads-demo.mp4'))==json.loads(Path('evidence/export/verification.json').read_text())['sha256']
for f in files:
    assert f.is_file() and not f.is_symlink() and not f.is_absolute() and '..' not in f.parts
    assert '.private' not in str(f) and f.suffix not in {'.rl','.sqlite','.log'}
    dest=target/'demo-video'/f
    dest.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(f,dest)
(target/'REVISION.txt').write_text('https://github.com/jojojjjjj/research-crossroads/tree/'+revision+'/demo-video\n')
for file in ('Submit-first.md','Devpost.md','Crossroads.en.srt','dist/Crossroads-demo.mp4','dist/Cover.jpg','dist/Contact-sheet.jpg'):
    shutil.copyfile(file,target/Path(file).name)
for name,shot in [('01-Atlas','intro'),('02-Paper','social-paper'),('03-Evidence','social-reader')]:
    shutil.copyfile('assets/atlas/'+shot+'.png',target/(name+'.png'))
contents=sorted(f for f in target.rglob('*') if f.is_file())
manifest=target/'SHA256SUMS'
manifest.write_text(''.join(checksum(f)+'  '+str(f.relative_to(target))+'\n' for f in contents))
archive=target.with_suffix('.zip')
with ZipFile(archive,'x') as z:
    for f in contents+[manifest]:
        compress=ZIP_STORED if f.suffix in {'.mp4','.png','.jpg'} else ZIP_DEFLATED
        z.write(f,f.relative_to(target.parent),compress,compresslevel=2 if compress else None)
with ZipFile(archive) as z:
    assert z.testzip() is None
    for line in manifest.read_text().splitlines():
        digest,name=line.split('  ',1)
        assert sha256(z.read(target.name+'/'+name)).hexdigest()==digest
print('Verified',len(contents),'files',archive,archive.stat().st_size,checksum(archive))

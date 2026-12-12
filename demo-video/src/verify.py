"""Decode the delivery and validate technical bounds on every rebuild."""
import hashlib, json, pathlib, re, subprocess
from pathlib import Path
video = Path('dist/Crossroads-demo.mp4')
def call(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True)
def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()
probe = json.loads(call('ffprobe','-v','error','-of','json','-show_streams','-show_format',str(video)).stdout)
v,a = probe['streams']
assert (v['codec_name'],v['width'],v['height'],v['pix_fmt'],v['avg_frame_rate'],int(v['nb_frames'])) == ('h264',1920,1080,'yuv420p','30/1',3450)
assert (a['codec_name'],a['sample_rate'],a['channels']) == ('aac','48000',2)
assert all(abs(float(s['duration'])-115)<0.04 for s in (v,a,probe['format']))
raw=video.read_bytes()
assert 0<raw.index(b'moov')<raw.index(b'mdat')
result=call('ffmpeg','-nostats','-xerror','-i',str(video),'-vf','blackdetect=d=0.1:pix_th=0.08:pic_th=0.985','-af','silencedetect=n=-55dB:d=1,ebur128=peak=true:framelog=verbose','-f','null','-')
log=result.stderr
assert 'black_start:' not in log and 'silence_start:' not in log
summary=log.split('Summary:')[-1]
lufs=float(re.search(r'I:\s+([-\d.]+) LUFS',summary)[1])
peak=float(re.search(r'Peak:\s+([-\d.]+) dBFS',summary)[1])
assert -19<lufs<-14 and peak<-1
checks={'sha256':digest(video),'size_bytes':video.stat().st_size,'duration':float(v['duration']),'frames':int(v['nb_frames']),'width':v['width'],'height':v['height'],'fps':v['avg_frame_rate'],'video':v['codec_name'],'format':v['pix_fmt'],'audio':a['codec_name'],'sample_rate':a['sample_rate'],'channels':a['channels'],'integrated_lufs':lufs,'true_peak_dbtp':peak,'fast_start':True,'full_decode':True,'black_runs_at_least_100ms':0,'silence_at_least_1s':0}
print(json.dumps(checks,indent=2))
Path('dist/verification.json').write_text(json.dumps(checks,indent=2)+'\n')

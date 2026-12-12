"""Render the sanitized command-line terminal cell stream using macOS Menlo."""
import json,subprocess,pathlib,shutil
from PIL import Image, ImageFont, ImageDraw
data=json.load(open('input.json'))
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',42)
bg='#161D19'
fg='#F5F4EC'
accent='#97D7B6'
ff=shutil.which('ffmpeg') or '../../.tools/ffmpeg'
enc=subprocess.Popen([ff,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1920x400','-r','30','-i','-','-c:v','libx264','-threads','3','-preset','veryfast','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart','input.mp4'],stdin=subprocess.PIPE)
cache={}
for n in range(180):
 t=data[0][0]+n/30
 j=max(i for i,d in enumerate(data) if d[0]<=t)
 if j not in cache:
  _,rows,x,y,hidden=data[j]
  im=Image.new('RGB',(1920,400),bg)
  d=ImageDraw.Draw(im)
  for k,line in enumerate(rows):
   for i,c in enumerate(line):
    d.text((105+i*25,143+k*65),c,fill=accent if k==0 and i<20 else fg,font=font)
  if not hidden and y in [0,1]:
   d.rectangle((105+x*25,145+y*65,108+x*25,192+y*65),fill=fg)
  cache[j]=im.tobytes()
 enc.stdin.write(cache[j])
enc.stdin.close()
assert enc.wait()==0
im.save('input.png')

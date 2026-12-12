"""An optional access transcript of the on-screen narrative. No spoken dialogue."""
import textwrap
from pathlib import Path
pairs = [line.split('  ',1) for line in Path('captions.txt').read_text().splitlines()]
def timecode(t):
    return '00:'+t.replace('.',',')
srt = []
for i, ((start,caption),(end,_)) in enumerate(zip(pairs,pairs[1:]),1):
    if i == 1: continue
    if i == 2:
        start = pairs[0][0]
        caption = 'Crossroads | '+caption
    caption=textwrap.fill(caption.replace(' | ','  '),width=51,break_long_words=False)
    srt.append(f'{len(srt)+1}\n{timecode(start)} --> {timecode(end)}\n{caption}\n')
Path('Crossroads.en.srt').write_text('\n'.join(srt))

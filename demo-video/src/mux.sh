#!/bin/bash
set -euo pipefail
export LC_ALL=C
python3 evidence/eval/build.py --check
(cd evidence/relate && python3 verify.py)
if [[ ! -f dist/intro.mp4 || dist/0-20.mp4 -nt dist/intro.mp4 ]];then
 ffmpeg -y -loglevel error -i dist/0-20.mp4 -vf 'scale=in_range=auto:out_range=tv,format=yuv420p' -c:v libx264 -preset veryfast -crf 15 -threads 5 -video_track_timescale 15360 dist/intro.mp4
fi
printf "file '%s.mp4'\n" intro 20-40 40-65 65-85 85-115 >dist/cut.txt
ffmpeg -y -v warning -f concat -safe 0 -i dist/cut.txt -i assets/music/score.wav -map 0:v -map 1:a -c:v copy -af volume=2.5dB -c:a aac -b:a 192k -movflags +faststart -metadata title="Crossroads" "dist/${1:-Crossroads-demo}.mp4"

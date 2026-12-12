# Confluence

This original instrumental was generated with Codex for the Crossroads competition film. Its composition, synthesis, spatial effects, and mix are in [score.cpp](score.cpp). There is no external track URL. The source uses mathematical oscillators and seeded noise. It incorporates no recordings, samples, loops, voice, third-party compositions, or external instrument presets.

## Usage and attribution

The intended uses include synchronization with the Crossroads film, editing, submission, and public exhibition. No third-party music license or attribution is required by an imported asset. No separate public license is granted here for standalone redistribution of the music. Suggested disclosure if requested by an organizer is “Confluence — original instrumental generated with Codex for Crossroads.”

## Rebuild

Run from this directory on a little-endian host with a C++17 compiler.

```sh
clang++ -std=c++17 -O2 score.cpp -o /tmp/confluence
/tmp/confluence
ffmpeg -hide_banner -nostats -i score.wav -af ebur128=peak=true -f null -
```

The 46 bars at 96 BPM span 115 seconds. The first three notes return at the wordmark with a changed fourth note. Swells cue the atlas at 8 seconds, the evidence sequence at 20, the demonstration at 40, the evaluation at 85, and the ending at 110. The last two bars resolve in D major. The render includes both fades.

## Audio checks

The production WAV contains 5,520,000 stereo sample frames at 48 kHz, signed 16-bit PCM. Its SHA-256 is `a5a1087b9b36cc5fcbf5d1ba98f5dce5fea93d5cec348816afffbe6ec2eddb97`. Floating-point implementations may vary slightly across machines.

FFmpeg EBU R128 measured −19.3 LUFS integrated and −5.4 dBTP on this WAV. A separate test encoding with `-af volume=2.5dB -c:a aac -b:a 192k` measured −16.9 LUFS integrated and −3.0 dBTP after decoding. These figures describe the audio tests only. Check the delivered MP4 independently.

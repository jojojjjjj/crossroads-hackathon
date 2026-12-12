# Crossroads · The next test

[Download the demo film](https://github.com/jojojjjjj/crossroads-hackathon/releases/latest/download/Crossroads-demo.mp4) · [Download the shot sheet](https://github.com/jojojjjjj/crossroads-hackathon/releases/latest/download/Contact-sheet.jpg) · [Case](demo-case.md) · [Relate](technology.md) · [Benchmark](evaluation.md) · [Independent review](QA.md) · [Submission checks](rules.md)

The film runs 115 seconds at 1920 × 1080 and 30 fps. English titles carry the narrative over an original electronic score, with no speech. Upload the MP4 by itself. The optional SRT summarizes the English text for accessibility. It duplicates titles already visible in the picture.

## Editorial scope

Crossroads 0.3.2 has 268 papers with reviewed material among 10,080 catalog entries. The recorded Relate query shows a method and a finding supported by the same passage in one paper. No reviewed cross-paper method relationship is asserted. The production team selected the flashcard and workplace papers upfront. The filmed prompt and the saved screening report come from separate real sessions. The proposed reminder experiment has no participant outcomes. See [the saved report](evidence/case/report.md) for limitations.

The formal benchmark stopped before verification or scoring. The chart compares locked conversations. The lowest task ID with all six conversations sealed is T05. Its signal drawing is explanatory. Neither the drawing nor the timing dots are measured data. The [adapter](evidence/eval/build.py) requires review when the pinned inputs change.

## Edit or reproduce

Use the complete local package. The Git branch excludes heavy media. The package includes the raw recordings and separate audio, while dependencies, private terminals, original paper cache, local database and temporary files are excluded. All paths below are relative to demo-video. Use macOS with Helvetica Neue, Baskerville and Menlo, Google Chrome, Node 24, npm 10, Python 3.12, FFmpeg with libx264 and ffprobe. No fonts are redistributed. Production used Chrome 158, Remotion 4.0.409, React 18.3.1 and FFmpeg 9.0.2. See the [music source](assets/music/LICENSE.md) and capture notes under assets.

```sh
npm ci
npm run studio
# In a separate terminal for export
npm run render
npm run check
```

The [React composition](src/index.jsx) is the source of all six scenes. Use a working copy for edits. The [build](src/build.sh) first prepares the selected recording frames, cast and report excerpts. Remotion renders 0–20 s directly. A Playwright/FFmpeg renderer runs the same React scenes for the later sequences, reusing unchanging frames. If changing timing, update the moving intervals and cut points in src/fast.cjs. Set JOBS to cap Remotion concurrency. The following commands update the final sequence alone after a full build.

```sh
python3 evidence/eval/build.py --check
node src/fast.cjs 85-115
bash src/mux.sh
python3 src/verify.py
```

For a complete frame-by-frame Remotion path, run `node src/render.cjs 0-20 20-40 40-65 65-85 85-115` and normalize full-range segments before concatenation. Individual stills use `node src/render.cjs 4 46 82 103`. Audio is present in Studio and mixed separately at export. The final mux uses +2.5 dB, AAC stereo at 192 kb/s and fast start. The same visual edit may produce a different checksum after re-encoding.

[Storyboards](storyboard.md) and [studies](assets/design/board-small.jpg) describe development. The delivered film and [timed text](captions.txt) supersede draft language. Run `python3 src/subtitles.py` to regenerate the optional SRT. Replaying the scientific workflows requires the separate product repository at cdbe52d. The film itself can be rebuilt from the package without contacting a model or running any studies.

## Handoff

See [submission copy](Devpost.md) and [owner checklist](Submit-first.md). The release directory includes cover art, three raw product screenshots, this editable project and a checksummed copy of the video. To audit raw media from this folder, use `shasum -a 256 -c assets/SHA256SUMS`. To check real-time browser playback locally, run `node src/playback.cjs` after installing dependencies.

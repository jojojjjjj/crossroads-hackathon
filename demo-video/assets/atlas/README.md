# Research city capture

The untouched English product at cdbe52d ran on 127.0.0.1:18944 with the default published cross-disciplinary library 0.3.2. The SHA-256 of crossroads-cross-disciplinary-0.3.2.zip was 4b35f3c3bf7cdf3b16706370b92911092538e4ddc822fac2bb1d1429000f2e47. No live review workspace, benchmark data or additional graph was supplied.

Each clip has a JSON event log with frame numbers and elapsed seconds. Playwright drove actual Chrome interactions in a new browser context. CDP captured the displayed page, including every step of the wheel zoom and typed search. The edit cuts load times, holds selected states for reading and omits the system pointer. No UI elements were added. The PNG stills are lossless. Video sources are 1920 × 1080 at 30 fps, JPEG quality 98 to H.264 CRF 14, full range, silent.

- `opening` enters the social sciences area and the learning district. It selects the building for archive:SOCIAL-0001.
- `atlas` is an alternate zoom ending at the learning district. The area label meets the top of the viewport in this take.
- `social` searches “spaced repetition”, locates the building, opens archive:SOCIAL-0001 and follows Evidence to Theorem 3 and equation 9.
- `biomed` searches “Stand More AT”, locates the building, opens archive:BIOMED-0011 and follows Evidence to Methods, Primary outcome, instrumentation.

Both detail views show within-paper links. The evidence reader displays archived JATS passages. The UI shows a source discrepancy marker on both records. Do not infer that the recordings demonstrate a cross-paper relationship, that a full source was opened, or that the transfer was tested.

## Reproduction

Run from the repository root with Python 3.12 and the release pack present. The capture used the optional Relate binary for the tree service. This city view works independently.

```sh
python3 explorer/server.py --port 18944 --relate "$RELATE_BIN"
```

In another terminal, make Google Chrome, FFmpeg, Node and the Playwright 1.62.1 module available, then run the following commands in a clean output copy. Capture overwrites the corresponding local media and timing logs.

```sh
cd demo-video/assets/atlas
for shot in atlas opening social biomed; do
  node capture.cjs "$shot" || exit 1
done
```

The first request can take several seconds to load the library. Browser build and UTC time are recorded per take. Rendering and network timing may vary with system load.

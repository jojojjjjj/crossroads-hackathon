# Independent film review

Review date 2026-12-11 ET. Checks apply to the local competition export. Review did not change the study, repository settings, or publication state.

## Findings and revisions

| Time | Severity | First review | Disposition |
| --- | --- | --- | --- |
| 00:35–00:40 | Minor | The long within-paper headline came close to the right safe margin. | Resolved. The 92 px headline now has room on both sides. |
| 01:15–01:25 | Major | Four rows required more than five words per second. The headline asked whether individual bouts would shorten while the criterion measures total time accumulated in long bouts. | Resolved. “The next test” shows the criterion at 01:15 and adds the risk at 01:20. The two main excerpts are 14 and 11 words. |

## Receipt checks

- The release manifest for 0.3.2 lists 10,080 catalog papers, 268 with reviewed evidence and zero reviewed cross-paper method relationships. The atlas separates catalog and review coverage. The graph illustration shows two branches from one paper to one location.
- All four raw atlas take checksums match `assets/atlas/SHA256SUMS`. The prompt matches the Codex CLI 0.177.1 receipt. The case report came from a separate Skill run. Search, building and reader views use recorded product states with intervening waits cut. The terminal shows a separate Relate CLI 1.1.0 query, not an implied UI trigger.
- Running `python verify.py` in `evidence/relate` reproduced five matching table rows and verified the source metadata for seven SOCIAL-0001 and 31 BIOMED-0011 locations. The original text excerpts support the single-item rule in Theorem 3, Eq. 9, the vibrating seat prompt, posture measurement, and the ≥30-minute secondary outcome. Adaptive timing for standing remains an untested proposal.
- `python evidence/eval/build.py --check` passed. The stopped formal study sealed 25/72 conversations with group counts 10/24, 9/24 and 6/24. Six were interrupted, 41 unstarted and zero graded. The example T05 is the first task ID with all six records sealed. These are progress counts only.
- The recorded music WAV matches the SHA-256 in `assets/music/LICENSE.md`. The score is synthesized locally from code and uses no imported sample track. The rights note covers the competition film. The access and submission conditions remain separate and are documented in [rules.md](rules.md).

## Export recheck

The review cut was `a206f0d64459df1a4d1586f7567f1431d3bab9bc28513eb3a076f719e5495428`. The revised file `dist/Crossroads-demo.mp4` is 22,970,963 bytes, SHA-256 `836b024bb17e47d97aa3913177b8dc4149a089be7b4cff0c45a367f83d6390de`.

- FFprobe reported 115.000 seconds for both streams, starting together at zero. H.264, 1920 × 1080, 30 fps, 3,450 frames, yuv420p. AAC stereo, 48 kHz. No additional streams.
- Full FFmpeg decode with `-xerror` passed. No black interval reached 100 ms at a 4% pixel threshold. No silence reached one second below −50 dB. EBU R128 measured −16.9 LUFS integrated, 1.4 LU loudness range and −3.0 dBTP.
- Inspected encoded frames across every scene including the final frame. The edited heading, two report beats, tool activity and illustrative T05 profile were checked in the revised MP4. The ledger records 33 successful Relate queries in final attempts of six sealed C runs. No grades or ranking are inferred.
- The solid text palette has nominal contrast of 16.3:1 for ink on paper and 6.9:1 for green on paper. Captions over captured UI use dark shading. Full technical detail in the terminal, locators and source pages may require pausing. The key takeaway appears in larger type. No credentials, private account details, local paths or notifications were visible in the samples. The repository handle in the end link is intentional.
- Auditioned decoded six-second excerpts starting at 00:00, 00:28, 00:55, 01:25 and 01:49. Instrumental, clean fades, no speech heard. The full decoded mono waveform at 24 kHz correlates 0.99989 with the synthesized source. Listening was sampled, not a continuous speaker test.
- Muted headless Chrome playback at 2× reached 115 seconds and reported three dropped presentation frames under accelerated playback. Browser audio metering was unavailable. The audio checks above use direct decoding from the final file.

**Verdict** — Both requested edits verified. No open video blocker. Submission still requires repository and playback access checks.

## Director playback check

A subsequent real-time 1× Chrome replay of the master reached the end at 115 seconds with zero dropped or corrupted frames. See [browser counters](evidence/export/playback.json). Chrome includes initial presentation before the seek back to zero. The encoded frame count is 3,450 per [ffprobe](evidence/export/verification.json). Browser playback was muted. Audio was checked separately as described above.

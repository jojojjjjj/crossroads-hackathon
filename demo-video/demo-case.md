# Can flashcard scheduling help time standing reminders?

**Proposed transfer.** A fixed reminder ignores when someone usually takes a break. Could the same number of reminders work better if sent when a spontaneous break seems unlikely?

## What the papers actually say

- [MEMORIZE, PNAS](https://doi.org/10.1073/pnas.1815156116) · archive:SOCIAL-0001#memorize. Theorem 3, equation 9 gives a higher review intensity for lower predicted recall, with the cost parameter held fixed. Its soft penalty cannot guarantee a fixed number of reminders. The release flags a discrepancy about arbitrary terminal penalties, so this demonstration quotes the published scheduling rule without claiming general optimality. The observational analysis concerned language learning.
- [SMArT Work, BMJ](https://doi.org/10.1136/bmj.k3870) · archive:BIOMED-0011#smart-work. Methods, Intervention group, Individual and group strategies describes a vibrating seat cushion alongside other support. Methods, Secondary outcomes defines prolonged sitting as bouts lasting at least 30 minutes. The study measured posture with activPAL. It cannot isolate the effect of prompt timing. This case uses no estimates from disputed baseline standing, stepping or follow-up sitting results.

I checked the original JATS files against their release SHA-256 values, inspected the relevant paragraphs and matched the published anchors and phrases. See [location checks](evidence/case/checked.json) for theorem, coaching, device and daily-valid. These additional checks are separate from the CLI's published-excerpt screening.

## Next test, proposed only

Use a consenting participant's earlier unprompted workdays to estimate the chance of standing over the next few minutes by time of day. Freeze the estimates before randomization. Within each participant, randomize matched workdays between a fixed midpoint and an adaptive time in each prespecified work block. The adaptive arm favors slots with lower estimated chances of standing. Use identical reminder wording and one prompt per eligible block in both arms. Log actual delivery, participant overrides and missing wear time. Check that counts match before interpreting the comparison.

Compare minutes in seated bouts lasting at least 30 minutes per matched workday within participant. Record interruptions as a secondary outcome. A meeting could make a break impossible. Low predicted response could therefore make prompts less useful. Test schedule adherence and valid sensing before considering efficacy. No participant data were collected.

## Run receipt

The demo team supplied the question and both paper IDs as a controlled example, separate from the benchmark. The research-transfer host authored the screening proposal and explicitly selected this timing mechanism. The CLI validated the bindings and saved the [English report](evidence/case/report.md). Its current stage is adapting, with a partial report. The plan above is editorial research design. No C2 adaptation, C3 registration or human study is claimed. The [fetch summary](evidence/case/fetch.json) records truncated results and zero reviewed method relationships. Neither novelty nor an existing cross-paper link follows from this retrieval.

- Product baseline cdbe52d, Python 3.12.16, Relate 1.1.0, Crossroads cross-disciplinary 0.3.2.
- Fetch started 2026-12-12 01:24:52 UTC. Session c2664ce1-9d3c-4c09-b815-6d97228318c9 started 01:25:15 UTC. [Screen](evidence/case/screen.json) revision 1, [report receipt](evidence/case/report.json) revision 2 at 01:26:16 UTC. The report digest matches the receipt.
- From demo-video/ run `bash evidence/case/replay.sh` with the repository runtime, jq, unzip and Relate installed. Set PYTHON and RELATE_BIN for non-default executables. Optional OFFLINE_LIBRARY points to the local 10,080-paper archive directory containing offline-manifest.jsonl for the separate XML checks. Fresh session IDs and dates change on replay. Only compact receipts are distributed.
- Replayed in a second isolated session. The Markdown differed only in the selection timestamp. The original-source checks matched byte for byte.

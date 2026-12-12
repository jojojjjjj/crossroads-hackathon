#!/bin/bash
# From demo-video/. Set PYTHON and RELATE_BIN to the installed executables.
set -eu
py=${PYTHON:-python3.12}
scratch=$(mktemp -d)
mkdir -p "$scratch/assets/case" "$scratch/evidence/case"
repo=$(cd .. && pwd)
cp evidence/case/{request.json,make_event.py,check.py} "$scratch/evidence/case/"
cd "$scratch"
unzip -q "$repo/data-packs/releases/crossroads-cross-disciplinary-0.3.2.zip" -d assets/case/pack
cli() {
  "$py" -B "$repo/research-transfer/scripts/run.py" --pack "$scratch/assets/case/pack" --workspace "$scratch/assets/case/personal" "$@"
}
cli explore fetch --request evidence/case/request.json > assets/case/material.json
cli explore session init --material assets/case/material.json --locale en --question "$(jq -r .question evidence/case/request.json)" --scope 'Adapt review timing to workplace reminders. Illustrative hypothesis only.' > assets/case/session.json
sid=$(jq -r .session_id assets/case/session.json)
if [ -n "${OFFLINE_LIBRARY:-}" ]; then
  "$py" evidence/case/check.py "$OFFLINE_LIBRARY" > assets/case/paragraphs.txt
fi
"$py" evidence/case/make_event.py
cli explore session apply "$sid" --event evidence/case/screen-event.json --material assets/case/material.json > assets/case/screen.json
cli transfer get "$sid" > assets/case/progress.json
cli transfer report "$sid" --expected-revision 1 > assets/case/report.json
printf '%s\n' "$scratch/assets/case/personal/$(jq -r .artifact.path assets/case/report.json)"

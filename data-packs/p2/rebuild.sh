#!/bin/sh
# Rebuild and audit the frozen P2 candidate from the checkout root.
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$root"
mkdir -p workspace/p2
if [ "$#" -gt 1 ]; then
    echo "Usage: sh data-packs/p2/rebuild.sh [build-directory]" >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    build=$1
    mkdir -p "$build"
else
    build=$(mktemp -d workspace/p2/rebuild.XXXXXX)
fi
echo "Build workspace: $build"
py=${CROSSROADS_PYTHON:-.venv/bin/python}
relate_bin=${RELATE_BIN:-$(command -v relate || echo workspace/tools/relate)}
scripts=research-transfer/scripts
source_dir=data-packs/p2
base=data-packs/releases/crossroads-inference-0.1.0.zip
candidate="$build/crossroads-inference-0.2.0-rc.1.zip"

"$py" "$scripts/run.py" install-pack "$base" --destination "$build/base" > "$build/install.json"
"$py" "$scripts/p2_import.py" --base "$build/base" --workspace "$build/catalog" > "$build/batches.json"
"$py" "$scripts/catalog_import.py" --catalog "$build/base/papers.jsonl" --workspace "$build/catalog" \
    --snapshot "$source_dir/seed-aliases.json.gz" > "$build/seeds.json"
if [ ! -f "$candidate" ]; then
    "$py" "$scripts/run.py" --pack "$build/base" --workspace "$build/catalog" --relate "$relate_bin" \
        publish-pack --version 0.2.0-rc.1 --cutoff 2026-11-21 --output "$candidate" > "$build/publication.json"
fi
"$py" "$scripts/verify_p2_pack.py" --base "$base" --pack "$candidate" --relate "$relate_bin" \
    --snapshots "$source_dir"/snapshots/batch-*.json.gz "$source_dir/seed-aliases.json.gz" \
    --output "$build/audit.json" > /dev/null
"$py" "$scripts/p2_reading_queue.py" --base "$base" --pack "$candidate" \
    --output "$build/reading-queue.json" --markdown "$build/reading-queue.md"
echo "Verified $candidate"

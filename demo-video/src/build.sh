#!/bin/bash
set -euo pipefail
mkdir -p dist
python3 src/prepare.py
python3 evidence/eval/build.py --check
node src/render.cjs 0-20
node src/fast.cjs 20-40 40-65 65-85 85-115
bash src/mux.sh
python3 src/verify.py

#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: sh deployment/raw-judge/build-release.sh NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi

umask 077
mkdir -- "$1"
output=$(CDPATH= cd -- "$1" && pwd)
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
stage=$(mktemp -d "${TMPDIR:-/tmp}/multica-raw-judge.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
mkdir -- "$stage/raw_judge"
cp -- "$root/raw_judge/__init__.py" "$root/raw_judge/__main__.py" "$stage/raw_judge/"
cat > "$stage/__main__.py" <<'PYTHON'
import sys

from raw_judge.__main__ import main

sys.exit(main())
PYTHON
python3 -B -m zipapp "$stage" -o "$output/raw-judge.pyz"
cp -- "$root/deployment/raw-judge/run" "$output/run"
(cd -- "$output" && shasum -a 256 raw-judge.pyz run > SHA256SUMS)

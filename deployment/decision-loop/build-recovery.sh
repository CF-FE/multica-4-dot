#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: sh deployment/decision-loop/build-recovery.sh NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi

umask 077
mkdir -- "$1"
output=$(CDPATH= cd -- "$1" && pwd)
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
stage=$(mktemp -d "$output/source.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
mkdir -- "$stage/decision_loop"
cp -- "$root"/decision_loop/*.py "$stage/decision_loop/"
"${DECISION_LOOP_PYTHON:-python3}" -B -m zipapp "$stage" -m decision_loop.__main__:recovery_main \
    -o "$output/decision-loop.pyz"

#!/bin/bash
# Runs the packaging tests. Each class has its own fixture, so the classes run side by side.
set -uo pipefail
cd "$(dirname "$0")" || exit 1
logs=$(mktemp -d "${TMPDIR:-/tmp}/wblood-tests.XXXXXX")
trap 'rm -rf -- "$logs"' EXIT
classes=$(sed -n 's/^class \([A-Za-z]*\)(Case):$/\1/p' test_packaging.py)
for class in $classes; do
    (/usr/bin/python3 -B test_packaging.py "$class" >"$logs/$class" 2>&1; echo $? >"$logs/$class.code") &
done
wait
failed=0
for class in $classes; do
    if [ "$(cat "$logs/$class.code")" = 0 ]; then
        echo "$class: $(grep '^Ran ' "$logs/$class")$(grep -o ' (skipped=.*' "$logs/$class")"
        grep -h ' skipped ' "$logs/$class"
    else
        failed=1
        cat "$logs/$class"
    fi
done
exit $failed

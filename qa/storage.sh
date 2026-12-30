#!/bin/sh
# Storage and data, natively and privately: desktop/storage.m in a throwaway folder under ASan and UBSan,
# then the pages in the built app against real files (qa/storage.py). Needs `make binaries seed` first for
# the second part. `qa/storage.sh disk` runs only the first.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/wblood-storage-qa.XXXXXX")
trap 'rm -rf "$work"' EXIT
/usr/bin/clang -fobjc-arc -Wall -Wextra -Werror -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=undefined \
    -mmacosx-version-min=15.0 -framework Foundation -framework UniformTypeIdentifiers qa/storage.m -o "$work/storage"
"$work/storage"
[ "${1:-}" = disk ] && exit 0
for f in build/WhatsBloodUI build/wblood-engine build/seed.sqlite; do
    [ -s "$f" ] || { echo "qa/storage.sh: $f is missing. Run make binaries seed first." >&2; exit 2; }
done
TMPDIR="$work" /usr/bin/python3 -B qa/storage.py

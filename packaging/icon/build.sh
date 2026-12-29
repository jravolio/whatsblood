#!/bin/bash
# Redraws packaging/icon/Fio.icns. Only needed after changing draw_icon.c.
# Usage: ./packaging/icon/build.sh [CONCEPT]
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
work=$(mktemp -d "${TMPDIR:-/tmp}/fio-icon.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
clang -std=c17 -O2 -Wall -Wextra -Werror "$here/draw_icon.c" -framework CoreGraphics -framework ImageIO \
    -framework CoreFoundation -o "$work/draw_icon"
mkdir "$work/Fio.iconset"
for points in 16 32 128 256 512; do
    "$work/draw_icon" "${1:-1}" "$points" "$work/Fio.iconset/icon_${points}x${points}.png"
    "$work/draw_icon" "${1:-1}" $((points * 2)) "$work/Fio.iconset/icon_${points}x${points}@2x.png"
done
iconutil -c icns "$work/Fio.iconset" -o "$here/Fio.icns"

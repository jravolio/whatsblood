#!/bin/sh
# Builds and runs qa/clips.m in a private folder that is removed afterwards.
# `qa/clips.sh owner <data folder> portrait|landscape|legacy` gives a disposable WBLOOD_DATA_HOME an owner's photo instead.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d "${TMPDIR:-/tmp}/wblood-clips.XXXXXX")
trap 'rm -rf "$work"' EXIT
# The app's own Info.plist under another name, so macOS never takes this for WhatsBlood.
plutil -replace CFBundleIdentifier -string local.whatsblood.clips-test -o "$work/Info.plist" packaging/Info.plist
/usr/bin/clang -fobjc-arc -Wall -Wextra -Wno-unused-parameter -Werror -O1 -g -fsanitize=address,undefined \
    -fno-sanitize-recover=undefined -mmacosx-version-min=15.0 -Wl,-sectcreate,__TEXT,__info_plist,"$work/Info.plist" \
    -framework AppKit -framework AVFoundation -framework AVKit -framework CoreMedia -framework CoreVideo \
    -framework ImageIO -framework PDFKit -framework UniformTypeIdentifiers qa/clips.m -o "$work/clips"
if [ "${1:-}" = owner ]; then
    "$work/clips" --owner "$2" "$3"
else
    mkdir "$work/run"
    "$work/clips" "$work/run"
fi

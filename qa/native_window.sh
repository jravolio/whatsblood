#!/bin/sh
set -eu
mkdir -p artifacts
/usr/bin/clang -fobjc-arc -Wall -Wextra -Wno-unused-parameter -Werror -O2 \
    -framework AppKit -framework LocalAuthentication -framework AVFoundation -framework CoreGraphics -framework CoreText \
    -framework ImageIO -framework UniformTypeIdentifiers qa/native_window.m -o artifacts/native-window
home="$(mktemp -d "${TMPDIR:-/tmp}/wblood-window.XXXXXXXX")"
trap 'rm -rf "$home"' EXIT
WBLOOD_DATA_HOME="$home" artifacts/native-window >artifacts/window.json
cat artifacts/window.json

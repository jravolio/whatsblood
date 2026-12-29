#!/bin/sh
set -eu
mkdir -p artifacts
/usr/bin/clang -fobjc-arc -Wall -Wextra -Wno-unused-parameter -Werror -O2 \
    -framework AppKit -framework LocalAuthentication -framework AVFoundation -framework CoreGraphics -framework CoreText \
    -framework ImageIO -framework UniformTypeIdentifiers qa/native_window.m -o artifacts/native-window
home="$(mktemp -d "${TMPDIR:-/tmp}/fio-window.XXXXXXXX")"
trap 'rm -rf "$home"' EXIT
FIO_DATA_HOME="$home" artifacts/native-window >artifacts/window.json
cat artifacts/window.json

#!/bin/bash
# Regenerate the checked-in Mac and README icons. Only this step needs full Xcode.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd -P)
docs=$(cd "$here/../../docs" && pwd -P)
work=$(mktemp -d "${TMPDIR:-/tmp}/whatsblood-icon.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
work=$(cd "$work" && pwd -P)

clang -std=c17 -O2 -Wall -Wextra -Werror "$here/draw_icon.c" -framework CoreGraphics -framework ImageIO \
    -framework CoreFoundation -o "$work/draw_icon"
mkdir -p "$work/WhatsBlood.icon/Assets" "$work/catalog"
cp "$here/WhatsBlood.icon/icon.json" "$work/WhatsBlood.icon/"

draw() {
    local mode=$1 base=$2 layer=$3 size points
    mkdir "$work/$base.iconset"
    for size in 16 32 64 128 256 512 1024; do
        "$work/draw_icon" "$mode" icon "$size" "$work/$base-$size.png"
    done
    for points in 16 32 128 256 512; do
        cp "$work/$base-$points.png" "$work/$base.iconset/icon_${points}x${points}.png"
        cp "$work/$base-$((points * 2)).png" "$work/$base.iconset/icon_${points}x${points}@2x.png"
    done
    iconutil -c icns "$work/$base.iconset" -o "$work/$base.icns"
    "$work/draw_icon" "$mode" layer 1024 "$work/WhatsBlood.icon/Assets/$layer.png"
}
draw light WhatsBlood Jade
draw dark WhatsBloodDark JadeDark

xcrun actool "$work/WhatsBlood.icon" --compile "$work/catalog" --app-icon WhatsBlood \
    --platform macosx --target-device mac --minimum-deployment-target 15.0 \
    --output-partial-info-plist "$work/partial.plist" --output-format human-readable-text \
    --notices --warnings --errors

# Keep our hand-tuned small sizes for older Macs, including the dark Dock icon.
install -m 644 "$work/WhatsBlood.icns" "$work/WhatsBloodDark.icns" "$work/catalog/Assets.car" "$here/"
install -m 644 "$work/WhatsBlood.icon/Assets/"*.png "$here/WhatsBlood.icon/Assets/"
install -m 644 "$work/WhatsBlood-256.png" "$docs/icon.png"
install -m 644 "$work/WhatsBloodDark-256.png" "$docs/icon-dark.png"

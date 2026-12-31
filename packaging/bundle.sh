#!/bin/bash
# Assembles build/WhatsBlood.app from the compiled products next to it. Takes no arguments.
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022

here=$(cd "$(dirname "$0")" && pwd -P)
root=$(dirname "$here")
notices="$root/.tools/blood/toolchains/v0.0.25"

fail() { echo "bundle: $*" >&2; exit 1; }
build=$(cd "$root/build" 2>/dev/null && pwd -P) || fail "no build folder. Run ./scripts/local binaries seed first."
app="$build/WhatsBlood.app"
identifier=$(plutil -extract CFBundleIdentifier raw "$here/Info.plist")
minimum=$(plutil -extract LSMinimumSystemVersion raw "$here/Info.plist")

for name in WhatsBloodUI wblood-engine wblood wblood-connector wblood-wacli connector-NOTICES.txt connector-source.tar.gz \
    seed.sqlite voice.wav; do
    [ -f "$build/$name" ] && [ ! -L "$build/$name" ] || fail "missing build/$name"
done

[ -s "$build/connector-NOTICES.txt" ] || fail "build/connector-NOTICES.txt is empty"
# The GPL requires the source of wblood-wacli to go wherever the program goes.
gzip -t "$build/connector-source.tar.gz" 2>/dev/null || fail "build/connector-source.tar.gz is damaged"
[ -s "$root/LICENSE" ] && [ ! -L "$root/LICENSE" ] || fail "missing WhatsBlood license"
for name in LICENSE THIRD-PARTY-NOTICES.md UNICODE-LICENSE.txt; do
    [ -s "$notices/$name" ] || fail "missing Blood notice $name. Run ./scripts/setup first."
done

# The app must run on a Mac with nothing else installed.
for name in WhatsBloodUI wblood-engine wblood wblood-connector wblood-wacli; do
    lipo "$build/$name" -verify_arch arm64 2>/dev/null || fail "$name is not an arm64 executable"
    foreign=$(otool -L "$build/$name" | tail -n +2 | awk '{print $1}' | grep -vE '^(/usr/lib/|/System/Library/)' || true)
    [ -z "$foreign" ] || fail "$name depends on files outside macOS: $foreign"
    needs=$(vtool -show-build "$build/$name" | awk '$1 == "minos" && !seen++ {print $2}')
    [ "$(printf '%s\n%s\n' "$needs" "$minimum" | sort -V | tail -1)" = "$minimum" ] ||
        fail "$name needs macOS $needs. Raise LSMinimumSystemVersion in packaging/Info.plist."
done

for sidecar in wal shm journal; do
    [ ! -e "$build/seed.sqlite-$sidecar" ] || fail "seed.sqlite is still open or was not closed cleanly (-$sidecar exists)"
done
seed_uri="file:$(printf %s "$build/seed.sqlite" | sed 's/%/%25/g; s/?/%3f/g; s/#/%23/g')?immutable=1"
[ "$(sqlite3 "$seed_uri" 'PRAGMA quick_check' 2>&1)" = ok ] || fail "seed.sqlite fails its integrity check"
tables=$(sqlite3 "$seed_uri" "SELECT count(*) FROM sqlite_schema WHERE name IN ('chats','messages','message_fts','drafts','events')")
[ "$tables" = 5 ] || fail "seed.sqlite does not match docs/CONTRACT.md"
# An engine writes a permanent identity on first open. Shipping one would make every copy of the
# app claim to be the same archive.
[ "$(sqlite3 "$seed_uri" "SELECT count(*) FROM sqlite_schema WHERE type='table' AND name NOT IN ('chats','messages','drafts','events')
    AND name NOT GLOB 'message_fts*' AND name NOT GLOB 'sqlite_*'")" = 0 ] ||
    fail "seed.sqlite has been opened by an engine. Rebuild it from fixtures/."
[ "$(sqlite3 "$seed_uri" 'SELECT count(*) FROM messages')" = 100000 ] || fail "seed.sqlite must hold 100000 messages"
[ "$(sqlite3 "$seed_uri" 'SELECT (SELECT count(*) FROM events) + (SELECT count(*) FROM drafts)')" = 0 ] ||
    fail "seed.sqlite has been used. Rebuild it from fixtures/."
# Earlier builds left a recording at the same path that must not be passed on.
pinned=$(sed -n 's/^VOICE_SHA256 = "\([0-9a-f]\{64\}\)"$/\1/p' "$root/fixtures/seed.py" 2>/dev/null || true)
[ "$(shasum -a 256 <"$build/voice.wav")" = "$pinned  -" ] ||
    fail "build/voice.wav is not the recording pinned in fixtures/seed.py. Run ./scripts/local seed. If this repeats, restore fixtures/voice.wav from Git."

if [ -e "$app" ] || [ -L "$app" ]; then
    [ ! -L "$app" ] && [ "$(plutil -extract CFBundleDisplayName raw "$app/Contents/Info.plist" 2>/dev/null)" = WhatsBlood ] ||
        fail "build/WhatsBlood.app exists and was not made by this script"
    ! pgrep -f -- "^$(printf %s "$app/Contents/" | sed 's/[][\.*^$+?(){}|]/\\&/g')" >/dev/null || fail "quit WhatsBlood before rebuilding it"
fi

stage=$(mktemp -d "$build/.bundle.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
contents="$stage/WhatsBlood.app/Contents"
mkdir -p "$contents/MacOS" "$contents/Helpers" "$contents/Resources/Notices"

for program in launcher supervisor; do
    extra=()
    [ "$program" = supervisor ] || extra=("$here/src/connector.c")
    clang -std=c17 -O2 -Wall -Wextra -Wshadow -Werror -fstack-protector-strong -arch arm64 \
        "-mmacosx-version-min=$minimum" "$here/src/$program.c" "$here/src/common.c" "$here/src/endpoints.c" ${extra[@]+"${extra[@]}"} \
        -framework CoreFoundation -Wl,-dead_strip_dylibs -o "$stage/$program"
done
install -m 755 "$stage/launcher" "$contents/MacOS/WhatsBlood"
install -m 755 "$build/WhatsBloodUI" "$contents/MacOS/WhatsBloodUI"
install -m 755 "$stage/supervisor" "$contents/Helpers/wblood-supervisor"
install -m 755 "$build/wblood-engine" "$contents/Helpers/wblood-engine"
install -m 755 "$build/wblood" "$contents/Helpers/wblood"
install -m 755 "$build/wblood-connector" "$build/wblood-wacli" "$contents/Helpers/"
install -m 644 "$build/seed.sqlite" "$build/voice.wav" "$contents/Resources/"
install -m 644 "$here/icon/WhatsBlood.icns" "$here/icon/WhatsBloodDark.icns" "$here/icon/Assets.car" "$contents/Resources/"
install -m 644 "$here/art/Contacts.png" "$contents/Resources/"
install -m 644 "$notices/LICENSE" "$notices/THIRD-PARTY-NOTICES.md" "$notices/UNICODE-LICENSE.txt" "$contents/Resources/Notices/"
install -m 644 "$build/connector-NOTICES.txt" "$build/connector-source.tar.gz" "$contents/Resources/Notices/"
install -m 644 "$root/LICENSE" "$contents/Resources/Notices/WhatsBlood-LICENSE.txt"
install -m 644 "$here/Info.plist" "$contents/Info.plist"
printf 'APPL????' > "$contents/PkgInfo"
xattr -cr "$stage/WhatsBlood.app"

# Ad hoc only. "-" never touches a keychain or a paid identity.
sign() {
    local output
    output=$(codesign --force --sign - --timestamp=none --options runtime "$@" 2>&1) || fail "signing failed: $output"
}
sign --identifier "$identifier.engine" "$contents/Helpers/wblood-engine"
sign --identifier "$identifier.cli" "$contents/Helpers/wblood"
sign --identifier "$identifier.supervisor" "$contents/Helpers/wblood-supervisor"
sign --identifier "$identifier.connector" "$contents/Helpers/wblood-connector"
sign --identifier "$identifier.wacli" "$contents/Helpers/wblood-wacli"
# The launcher becomes WhatsBloodUI with exec, so the running app must keep the bundle's identity.
sign --entitlements "$here/AudioInput.plist" --identifier "$identifier" "$contents/MacOS/WhatsBloodUI"
sign --entitlements "$here/AudioInput.plist" "$stage/WhatsBlood.app"
codesign --verify --strict --deep "$stage/WhatsBlood.app" || fail "the signature does not verify"
[[ "$(codesign -dv "$stage/WhatsBlood.app" 2>&1)" == *"Signature=adhoc"* ]] || fail "expected an ad hoc signature"

[ ! -e "$app" ] || mv "$app" "$stage/previous.app"
if ! mv "$stage/WhatsBlood.app" "$app"; then
    [ ! -e "$stage/previous.app" ] || mv "$stage/previous.app" "$app"
    fail "could not move the new app into place"
fi
echo "Built $app ($(du -sh "$app" | cut -f1 | tr -d ' '), ad hoc signed)"

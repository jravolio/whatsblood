#!/bin/bash
# Package the Linux release command and prove that it works after relocation.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin LC_ALL=C.UTF-8
cd "$(dirname "$0")/.."
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo "The Linux CLI kit requires Linux x86_64." >&2; exit 1; }
root=$PWD
kit=WhatsBlood-CLI-linux-x86_64
name=$kit.tar.gz
notices=.tools/blood/toolchains/v0.0.25
stage=$(mktemp -d "$root/build/.linux-kit.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
out=$stage/$kit
mkdir -p "$out"/{build,scripts,Notices}
install -m 700 wblood "$out/"
install -m 700 scripts/headless "$out/scripts/"
install -m 700 build/wblood build/wblood-engine "$out/build/"
install -m 600 scripts/linux_session.py "$out/scripts/"
install -m 600 README-linux.md "$out/README.md"
install -m 600 LICENSE "$out/"
env -i PATH="$PATH" LANG=C.UTF-8 python3 -B packaging/kit_files.py "$out"
install -m 600 "$notices"/{LICENSE,THIRD-PARTY-NOTICES.md,UNICODE-LICENSE.txt} "$out/Notices/"

# Generate the sample in private staging. Never copy an existing archive into the kit.
env -i PATH="$PATH" LANG=C.UTF-8 python3 -B fixtures/seed.py --archive-only --output "$out/build/seed.sqlite"
chmod 400 "$out/build/seed.sqlite"
cd "$out"
find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS
cd "$stage"
tar --sort=name --mtime='2026-12-28 UTC' --owner=0 --group=0 --numeric-owner -cf - "$kit" | gzip -n >"$name"
sha256sum "$name" >"$name.sha256"

# Use the extracted commands, without any compiler paths or inherited WhatsBlood variables.
mkdir "Cópia local"
tar xzf "$name" -C "Cópia local"
cd "Cópia local/$kit"
sha256sum -c --quiet SHA256SUMS
mkdir qa
cp "$root/qa/linux_session.py" qa/
env -i PATH="$PATH" LANG=C.UTF-8 /usr/bin/python3 -IB qa/linux_session.py
env -i PATH="$PATH" LANG=C.UTF-8 /usr/bin/python3 -B "$root/qa/kit_addons.py" "$PWD"
sha256sum -c --quiet SHA256SUMS
cd "$stage"
mv -T "$name" "$root/build/$name"
mv -T "$name.sha256" "$root/build/$name.sha256"
cd "$root/build"
sha256sum -c "$name.sha256"

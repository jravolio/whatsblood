"""Write the notices and the complete source for wblood-wacli.

Usage: materials.py ROOT GOROOT WORK SOURCE. WORK holds packages.json, the output of
`go list -deps -json`, and receives connector-NOTICES.txt and connector-source.tar.gz.
"""

import gzip
import json
import os
import re
import sys
import tarfile
import textwrap
from pathlib import Path

LICENSE = re.compile(r"(licen[cs]e|copying|copyright|notice|patents|authors)([-._].*)?", re.I)
README = "packaging/connector/README.md"
SOURCES = ("LICENSE", "scripts/connector-build", "scripts/connector-go", README,
           "packaging/connector/materials.py", "packaging/connector/private_arguments.go",
           "packaging/connector/private_arguments_test.go", "packaging/connector/in_use.go",
           "packaging/connector/in_use_test.go", "packaging/connector/test_connector.py")
# Go keeps some notices in its source files and not in its LICENSE. Each is copied from the line with the
# first marker through the second one. Look for new ones when connector-go gets another version of Go.
GO_NOTICES = (
    ("src/math/acosh.go", "Copyright (C) 1993 by Sun", "is preserved."),
    ("src/math/cbrt.go", "Copyright (C) 1993 by Sun", "is preserved."),
    ("src/math/exp.go", "Copyright (C) 2004 by Sun", "is preserved."),
    ("src/math/atan.go", "Cephes Math Library Release", "moshier@na-net.ornl.gov"),
    ("src/crypto/internal/fips140/aes/aes_generic.go", "rijndael-alg-fst.c", "POSSIBILITY OF SUCH DAMAGE."),
    ("src/crypto/internal/fips140/edwards25519/scalar.go", "Copyright (c) 2015-2020 The fiat-crypto Authors",
     "POSSIBILITY OF SUCH DAMAGE."),
    ("src/runtime/memmove_amd64.s", "Derived from Inferno's", "THE SOFTWARE."),
)
HEADER = """\
Third-party software in wblood-wacli and wblood-connector

LICENSE OF THE COMPILED PROGRAM

wblood-wacli is distributed under the terms of the GNU General Public License, version 3. It is a
separate program that combines all the software listed below, and one part of it, go.mau.fi/libsignal,
is under that license. The full text is below, under go.mau.fi/libsignal.

Each component keeps its own license, and all of them are reproduced below. For example,
openclaw/wacli is under the MIT License, and go.mau.fi/whatsmeow and go.mau.fi/util are under the
Mozilla Public License 2.0. WhatsBlood and its own worker, wblood-connector, stay under WhatsBlood's
MIT License. So do the files that WhatsBlood adds to wacli.

GO IN BOTH PROGRAMS

wblood-connector is a separate program. Its only third-party code is Go's runtime and standard library,
which are compiled into wblood-wacli too. Go's license and patent grant, the first entry below, cover
that code in both. Parts of it come from other authors. Their notices follow Go's, copied from its
source files. The one from src/runtime/memmove_amd64.s is for x86-64 builds only.

NO WARRANTY

You can use, change and pass on this software under the licenses below, and nothing here limits those
rights. It comes without a warranty, as the licenses explain. For wblood-wacli, see sections 15 to 17
of the GPL.

CHANGES

wblood-wacli is a modified version of openclaw/wacli. There are three changes, all made in December
2026. It reads its arguments from stdin instead of the command line. It refuses a store that a newer
wacli has written to or whose version it cannot read. It can still read a database that has an empty
write-ahead log left beside it.

SOURCE

connector-source.tar.gz, written by the same build, holds the source of wacli and of every module
below, the three changes and the build scripts. Its README.md explains how to rebuild the program. Keep
that archive and this file with every copy of wblood-wacli that you pass on.

Go's runtime and standard library are compiled into the program, but their source is not in the
archive. The build script downloads the official {go} toolchain, which includes it, and checks its
hash. Each entry below also links to the exact version used. The project's source archive, beside the
downloads at https://github.com/jravolio/whatsblood/releases, includes Go's source too.
"""


def packages(text):
    decoder, position = json.JSONDecoder(), 0
    while text[position:].strip():
        position += len(text[position:]) - len(text[position:].lstrip())
        package, position = decoder.raw_decode(text, position)
        yield package


def escape(path):
    return re.sub("[A-Z]", lambda match: "!" + match[0].lower(), path)


def licenses(folder):
    return {path for path in folder.iterdir() if path.is_file() and LICENSE.fullmatch(path.name)
            and path.suffix != ".go"}


def linked(work, source):
    """Map each linked module and version to its folder and license files."""
    modules = {}
    for package in packages((work / "packages.json").read_text()):
        if package.get("Standard"):
            continue
        module = package["Module"]
        root, folder = Path(module["Dir"]), Path(package["Dir"])
        name = (module["Path"], module.get("Version") or source.name.rpartition("@")[2])
        found = modules.setdefault(name, (root, set()))[1]
        # Bundled code can carry its own license next to the package.
        while True:
            found |= licenses(folder)
            if folder == root:
                break
            folder = folder.parent
    return modules


def go_notices(goroot):
    for name, first, last in GO_NOTICES:
        path = goroot / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        notice = re.search(rf"^//.*{re.escape(first)}(.*\n//)*?.*{re.escape(last)}", text, re.M)
        if not notice:
            sys.exit(f"materials: {name} in Go's source no longer has the expected notice")
        yield name, textwrap.dedent(re.sub("^//", "", notice[0], flags=re.M))


def notices(modules, goroot):
    version = (goroot / "VERSION").read_text().split()[0]
    entries = [("Go standard library and runtime", version, f"https://go.dev/dl/{version}.src.tar.gz",
                goroot, licenses(goroot))]
    for (path, version), (root, found) in sorted(modules.items()):
        entries.append((path, version, f"https://proxy.golang.org/{escape(path)}/@v/{escape(version)}.zip", root, found))
    text = [HEADER.format(go=entries[0][1])]
    for name, version, link, root, found in entries:
        if not any(re.match("licen[cs]e|copying", path.name, re.I) for path in found if path.parent == root):
            sys.exit(f"materials: {name} {version} has no license file")
        text += ["=" * 80, f"{name} {version}", link, "=" * 80]
        for path in sorted(found):
            text += [f"\n--- {path.relative_to(root)}\n", path.read_text(encoding="utf-8").strip()]
        if root == goroot:
            for source, notice in go_notices(goroot):
                text += [f"\n--- {source}\n", notice]
        text.append("")
    return "\n".join(text)


def log_tiles(size, older, record):
    """The checksum log's tiles that prove a record and an older tree to Go, as in tlog.TileHashReader."""
    # A tile holds 256 hashes. These are the last ones at each level, which make up the tree's own hash.
    tiles = {(level, size >> 8 * level + 8) for level in range(8) if size >> 8 * level & 255}
    hashes = [(0, record)] + [(bit, (older >> bit) - 1) for bit in range(older.bit_length()) if older >> bit & 1]
    for bit, index in hashes:
        level, number = bit // 8, index << bit % 8 >> 8
        while (level, number) not in tiles:
            tiles.add((level, number))
            level, number = level + 1, number >> 8
    for level, number in sorted(tiles):
        width = min(256, (size >> 8 * level) - 256 * number)
        name = f"{number % 1000:03}"
        while number >= 1000:
            number //= 1000
            name = f"x{number % 1000:03}/{name}"
        yield f"tile/8/{level}/{name}", width


def checked(path, root):
    """Return a file that is safe to publish: a regular one, with no link on the way to it."""
    # A worktree can link its whole .tools folder to another checkout's.
    tools = root / ".tools"
    base = tools if tools in path.parents else root
    if not path.is_file() or path.resolve() != base.resolve() / path.relative_to(base):
        sys.exit(f"materials: {path.relative_to(root)} is missing, a link or not a regular file")
    return path


def sum_files(gopath, module, root):
    """The checksum log's signed answers for wacli itself. Every other sum is in its go.sum."""
    log = gopath / "pkg/mod/cache/download/sumdb/sum.golang.org"
    lookup, latest = log / "lookup" / module, gopath / "pkg/sumdb/sum.golang.org/latest"
    tree = r"go\.sum database tree\n(\d+)\n"
    answer = re.match(rf"(\d+)\n(?:.+\n)+\n{tree}", checked(lookup, root).read_text(encoding="utf-8"))
    newest = re.match(tree, checked(latest, root).read_text(encoding="utf-8"))
    if not answer or not newest or not int(answer[1]) < int(answer[2]) <= int(newest[1]):
        sys.exit(f"materials: the checksum log's answer for {module} is damaged")
    yield from (lookup, latest)
    for tile, width in log_tiles(int(newest[1]), int(answer[2]), int(answer[1])):
        part = log / (tile if width == 256 else f"{tile}.p/{width}")
        # Go takes the full tile when it doesn't have the partial one.
        yield part if os.path.lexists(part) or not os.path.lexists(log / tile) else log / tile


def source_files(modules, root, source, module):
    """The archive has this checkout's layout, with a filled module cache, so connector-build runs in it.

    Name every file. These folders can also hold private files, and the cache serves other modules.
    """
    yield from (root / name for name in SOURCES)
    gopath = root / ".tools/connector/gopath"
    cache = gopath / "pkg/mod/cache/download"
    for path, version in modules:
        for suffix in ("info", "mod", "zip", "ziphash"):
            yield cache / escape(path) / "@v" / f"{escape(version)}.{suffix}"
    # Go also reads the go.mod of modules that it doesn't link. It never fetches some that go.sum lists.
    for line in (source / "go.sum").read_text().splitlines():
        path, version, _ = line.split()
        if version.endswith("/go.mod"):
            unlinked = cache / escape(path) / "@v" / f"{escape(version.removesuffix('/go.mod'))}.mod"
            if os.path.lexists(unlinked):
                yield unlinked
    yield from sum_files(gopath, module, root)


def write_source(output, files):
    """Write the archive from a map of names in it to files on disk."""
    with open(output, "wb") as raw, gzip.GzipFile("", "wb", mtime=0, fileobj=raw) as packed, \
            tarfile.open(fileobj=packed, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, path in sorted(files.items()):
            entry = tarfile.TarInfo(f"connector-source/{name}")
            entry.size = path.stat().st_size
            entry.mode = 0o755 if path.parent.name == "scripts" else 0o644
            with open(path, "rb") as content:
                archive.addfile(entry, content)


def main():
    root, goroot, work, source = (Path(path).resolve() for path in sys.argv[1:])
    module = source.relative_to(work / "source")
    modules = linked(work, source)
    summary = work / "connector-NOTICES.txt"
    summary.write_text(notices(modules, goroot) + "\n", encoding="utf-8")
    files = {str(path.relative_to(root)): checked(path, root) for path in source_files(modules, root, source, module)}
    # Someone who unpacks the archive sees these two first. A rebuild there needs the README in its own folder too.
    files |= {"README.md": root / README, summary.name: summary}
    write_source(work / "connector-source.tar.gz", files)


main()

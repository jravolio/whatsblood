"""Export a VOICE.md from the Mac app: by clicks, through a live engine, into the native save panel's code.

Everything runs offscreen on copies of the synthetic archive. A relay stands between the window and the
engine for the cases where the archive changes after it answered."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import threading

from desktop import probe, snapshot
from harness import ART, BUILD, ROOT, exchange, isolated

OUT = ART / 'voice-desktop'
LOCKED = 12
WINDOWS = 2

# The real export functions, with only the panel's modal run and chosen place replaced.
PANEL = r'''
#import "desktop/native.m"
#include "desktop/settings_io.c"
#import <objc/runtime.h>
#define REQUIRE(test) do { if (!(test)) { fprintf(stderr, "Line %d failed: %s\n", __LINE__, #test); exit(1); } } while(0)
void *blood_mac_nswindow(uint64_t host) { return NULL; }
uint64_t blood_ui_post_event(uint64_t host, uint64_t kind, uint64_t mods, int64_t a, int64_t b) { return 1; }
static NSModalResponse answer;
static NSURL *place;
static NSString *suggested, *message;
static NSArray<UTType *> *types;
static NSModalResponse run_modal(NSSavePanel *panel, SEL _) {
    suggested = panel.nameFieldStringValue; message = panel.message; types = panel.allowedContentTypes;
    return answer;
}
static NSURL *chosen(NSSavePanel *panel, SEL _) { return place; }
static void replace(SEL name, IMP with) {
    Class made = object_getClass([NSSavePanel savePanel]);
    Method was = class_getInstanceMethod(made, name);
    REQUIRE(was);
    class_replaceMethod(made, name, with, method_getTypeEncoding(was));
}
#define BYTES(s) (const uint8_t *)(s), strlen(s)
int main(int argc, char **argv) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        replace(@selector(runModal), (IMP)run_modal);
        replace(@selector(URL), (IMP)chosen);
        NSString *dir = @(argv[1]);
        const char *words = "# How I write\n\nSão Paulo 🇧🇷\n";
        place = [NSURL fileURLWithPath:[dir stringByAppendingPathComponent:@"VOICE-chat-1.md"]];
        answer = NSModalResponseCancel;
        REQUIRE(wblood_ui_export_markdown(BYTES("VOICE-chat-1.md"), BYTES("Uma observação"), BYTES(words)) == 0);
        REQUIRE(![NSFileManager.defaultManager fileExistsAtPath:place.path]);
        REQUIRE([suggested isEqualToString:@"VOICE-chat-1.md"] && [message isEqualToString:@"Uma observação"]);
        REQUIRE(types.count == 1 && [types[0].tags[UTTagClassFilenameExtension] containsObject:@"md"] && [types[0] conformsToType:UTTypeText]);
        answer = NSModalResponseOK;
        REQUIRE(wblood_ui_export_markdown(BYTES("VOICE-chat-1.md"), BYTES(""), BYTES(words)) == 1);
        REQUIRE([[NSData dataWithContentsOfURL:place] isEqualToData:[NSData dataWithBytes:words length:strlen(words)]]);
        // A place that cannot be written says so, and what was there stays.
        [NSFileManager.defaultManager setAttributes:@{ NSFilePosixPermissions : @0500 } ofItemAtPath:dir error:nil];
        REQUIRE(wblood_ui_export_markdown(BYTES("VOICE.md"), BYTES(""), BYTES("other")) == 2);
        [NSFileManager.defaultManager setAttributes:@{ NSFilePosixPermissions : @0700 } ofItemAtPath:dir error:nil];
        REQUIRE([[NSData dataWithContentsOfURL:place] length] == strlen(words));
        // A transcript is text whatever its chat is called.
        place = [NSURL fileURLWithPath:[dir stringByAppendingPathComponent:@"chat.txt"]];
        REQUIRE(wblood_ui_export(BYTES("Rio/VOICE.md"), BYTES("Rio\n\n")) == 1);
        REQUIRE([suggested isEqualToString:@"Rio-VOICE.md.txt"] && [types isEqualToArray:@[ UTTypePlainText ]]);
        REQUIRE([[NSString stringWithContentsOfURL:place encoding:NSUTF8StringEncoding error:nil] isEqualToString:@"Rio\n\n"]);
        g_offscreen = YES;
        REQUIRE(wblood_ui_export_markdown(BYTES("VOICE.md"), BYTES(""), BYTES(words)) == 0);
        REQUIRE(!NSApp.active);
    }
    return 0;
}
'''


def revision(app, chat):
    return next(c['revision'] for c in app.req('directory', limit=500)['chats'] if c['id'] == chat)


def lock(app, chat):
    r = app.req('manage', action='lock', chat=chat, revision=revision(app, chat), store=app.req('status')['store'])
    assert r['ok'], r


def private(app):
    """Everything the archive holds apart from the messages, which are only counted."""
    out = {'messages': app.sql('select count(*), max(id), total(deleted) from messages')}
    for (table,) in app.sql("select name from sqlite_master where type='table' and name not like 'message_fts%'"
                            " and name not like 'wblood_captions%' and name not like 'sqlite_%' and name<>'messages'"):
        out[table] = sorted(map(repr, app.sql(f'select * from "{table}"')))
    return out


def panel():
    """Type, name, note, bytes, cancel and failure in the function the app calls."""
    with isolated(launch=False) as app:
        source, tool, place = app.home / 'panel.m', app.home / 'panel', app.home / 'files'
        source.write_text(PANEL)
        place.mkdir()
        frameworks = [x for name in ('AppKit', 'LocalAuthentication', 'AVFoundation', 'CoreGraphics', 'CoreText',
                                     'ImageIO', 'UniformTypeIdentifiers') for x in ('-framework', name)]
        subprocess.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Wno-unused-parameter', '-Werror',
                        f'-I{ROOT}', *frameworks, source, '-o', tool], check=True, timeout=60)
        subprocess.run([tool, place], check=True, timeout=30)


def clicks(theme, size, language, look=None):
    with isolated() as app:
        if look:
            data = Path(app.env['WBLOOD_DATA_HOME'])
            data.mkdir(mode=0o700, exist_ok=True)
            (data / 'theme.json').write_bytes((ROOT / 'examples/themes' / (look + '.json')).read_bytes())
        lock(app, LOCKED)
        # Chat 1 ends up newest, so it is the one the window opens and marks as read, as at any launch.
        for chat in (6, 2, 1):
            assert app.req('incoming', chat=chat, sender='Nora', body='Still unread')['ok']
        r = app.req('draft', agent_port=True, chat=2, revision=revision(app, 2), agent='QA', body='A suggestion to keep')
        assert r['ok'], r
        before = private(app)
        run(app, f'clicks-{theme}-{size}-{language}-{look or "default"}', 'voiceFile', theme, size, language)
        after = private(app)
        changed = {t for t in before if after.get(t) != before[t]}
        assert changed == {'chats', 'events'}, ('the archive changed', changed)
        rows = set(after['chats']) ^ set(before['chats'])
        events = set(after['events']) - set(before['events'])
        assert len(rows) == 2 and all(r.startswith('(1, ') for r in rows), ('another chat changed', rows)
        assert len(events) == 1 and ", 1, 'read', " in events.pop(), 'more than one read mark was written'


def run(app, name, scene, theme='light', size='1180x760', language='en', **env):
    out = app.home / f'{name}.json'
    try:
        probe(BUILD / 'WhatsBloodUI', dict(app.env, WBLOOD_SCENE=scene, WBLOOD_THEME=theme, WBLOOD_SIZE=size, WBLOOD_LANGUAGE=language, **env), out)
    finally:
        if out.is_file():
            (OUT / out.name).write_bytes(out.read_bytes())


@contextlib.contextmanager
def relay(app, after_voice):
    """Passes everything on. `after_voice` sees each answer to `voice` first and may replace it and the engine."""
    path, target = app.socket + '.relay', [app.socket]
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen(16)

    def one(client):
        with client, client.makefile('rb') as f:
            line = f.readline()
            if line:
                reply = exchange(target[0], line.rstrip(b'\n'))
                if json.loads(line)['op'] == 'voice':
                    reply = after_voice(reply, target)
                client.sendall(json.dumps(reply).encode() + b'\n')

    def loop():
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(client,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    try:
        yield path
    finally:
        server.close()


def late(kind, everywhere):
    """The archive answered, and then something happened before the window heard."""
    with isolated() as app, isolated() as other:
        seen = []

        def after(reply, target):
            assert reply['ok'], reply
            seen.append(reply['scope'])
            if kind == 'locked':
                lock(app, LOCKED if everywhere else 2)
            elif kind == 'replaced':
                target[0] = other.socket
            else:
                return exchange(app.socket, json.dumps(dict(op='voice', chat=5) if everywhere else dict(op='voice', all=True)).encode())
            return reply
        assert app.req('status')['store'] != other.req('status')['store']
        with relay(app, after) as path:
            scene = 'voiceFileLateAll' if everywhere else 'voiceFileLate'
            run(app, f'{kind}-{"all" if everywhere else "chat"}', scene, WBLOOD_SOCKET=path)
        assert seen == ['global' if everywhere else 'chat'], seen


def picture(theme, scene, size, language):
    with isolated() as app:
        snapshot(app, OUT, 1, theme, scene, size, language)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(panel,), (clicks, 'light', '1180x760', 'en'), (clicks, 'dark', '820x520', 'pt')]
    jobs += [(clicks, 'dark', '1180x760', 'en', 'slate'), (clicks, 'light', '820x520', 'pt', 'night-harbor')]
    jobs += [(late, kind, everywhere) for kind in ('locked', 'replaced', 'mismatched') for everywhere in (False, True)]
    if 'pictures' in sys.argv[1:]:
        jobs = [(picture, theme, scene, size, language) for scene in ('row', 'chat', 'chats', 'contact')
                for theme, size, language in (('light', '1180x760', 'en'), ('dark', '1180x760', 'en'),
                                              ('light', '820x520', 'pt'), ('dark', '820x520', 'pt'))]
    failures = []
    # Every window is offscreen with its own engine and archive.
    with ThreadPoolExecutor(WINDOWS) as pool:
        for job, result in [(job, pool.submit(job[0], *job[1:])) for job in jobs]:
            label = ' '.join(map(str, [job[0].__name__, *job[1:]]))
            try:
                result.result()
                print('ok', label, flush=True)
            except Exception as e:
                failures.append(label)
                print('FAIL', label, str(e)[:1500], flush=True)
    assert not failures, failures
    print(f'{len(jobs)} runs passed')


if __name__ == '__main__':
    main()

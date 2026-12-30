"""wblood [--once] plugin: find, check and run local add-ons. See docs/PLUGINS.md.

Only `run` starts an add-on. The other commands read plugin.json and never execute it.
"""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sdk'))

from manifest import API, NAME_RULE, PERMISSIONS, Plugin, Refusal, require_utf8, strict_json, valid_name  # noqa: E402
from runner import Interrupted, printable, run  # noqa: E402

REGISTRY = 'plugins.json'
REGISTRY_BYTES = 1 << 20
MAX_ID = 2 ** 63 - 1
MAX_SECONDS = 3600


def data_home():
    given = os.environ.get('WBLOOD_DATA_HOME')
    if given:
        if not given.startswith('/'):
            raise Refusal('bad_data_home', 'WBLOOD_DATA_HOME must be an absolute path')
        return Path(given)
    home = os.environ.get('HOME', '')
    if not home.startswith('/'):
        home = pwd.getpwuid(os.getuid()).pw_dir
    return Path(home, 'Library/Application Support/WhatsBlood Offline' if sys.platform == 'darwin' else '.whatsblood-offline')


@contextlib.contextmanager
def registry(change=False):
    """The added folders by id. With change, saves what the caller did to them."""
    home = data_home()
    try:
        if change:
            with contextlib.suppress(FileExistsError):
                home.mkdir(mode=0o700)
        folder = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        if change:
            raise Refusal('bad_data_home', 'the folder that holds %s does not exist' % home)
        yield {}
        return
    except OSError as e:
        raise Refusal('bad_data_home', '%s cannot be opened: %s' % (home, e.strerror))
    try:
        info = os.fstat(folder)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise Refusal('bad_data_home', '%s must belong to you and be closed to other users (mode 700)' % home)
        if change:
            fcntl.flock(folder, fcntl.LOCK_EX)
        found = read_registry(folder)
        before = dict(found)
        yield found
        if change and found != before:
            write_registry(folder, found)
    except OSError as e:
        raise Refusal('bad_registry', '%s could not be accessed: %s' % (REGISTRY, e.strerror))
    finally:
        os.close(folder)


def read_registry(folder):
    try:
        fd = os.open(REGISTRY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=folder)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise Refusal('bad_registry', '%s cannot be opened: %s' % (REGISTRY, e.strerror))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise Refusal('bad_registry', '%s must be a regular file writable only by you' % REGISTRY)
        with os.fdopen(fd, 'rb', closefd=False) as f:
            raw = f.read(REGISTRY_BYTES + 1)
    finally:
        os.close(fd)
    try:
        saved = strict_json(raw)
        plugins = saved['plugins']
        if type(saved['version']) is not int or saved['version'] != 1 or len(raw) > REGISTRY_BYTES:
            raise ValueError
        if not all(valid_name(k) and isinstance(v, str) and v.startswith('/') for k, v in plugins.items()):
            raise ValueError
        return plugins
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refusal('bad_registry', '%s was not written by this command. It was left unchanged.' % REGISTRY)


def write_registry(folder, plugins):
    data = json.dumps(dict(version=1, plugins=plugins), ensure_ascii=False, indent=2).encode() + b'\n'
    if len(data) > REGISTRY_BYTES:
        raise Refusal('bad_registry', '%s would exceed 1 MiB. Remove an add-on first.' % REGISTRY)
    partial = '.plugins.%s' % os.urandom(8).hex()
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(partial, REGISTRY, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(partial, dir_fd=folder)
        raise


def find(target):
    """A folder always has a slash, so a bare name never runs something from the current folder."""
    if '/' in target or target in ('.', '..'):
        return Plugin(target)
    with registry() as plugins:
        folder = plugins.get(target)
    if folder is None:
        raise Refusal('not_found', 'no add-on has that id. Use plugin list, or write a folder as ./NAME.')
    return registered(target, folder)


def registered(target, folder):
    plugin = Plugin(folder)
    if plugin.id != target:
        raise Refusal('id_changed', 'the folder added as %s now holds %s' % (target, plugin.id))
    return plugin


def list_plugins(options):
    found = []
    with registry() as plugins:
        for name, folder in sorted(plugins.items()):
            try:
                found.append(registered(name, folder).describe())
            except Refusal as e:
                found.append(dict(id=name, path=folder, problem=dict(error=e.error, detail=e.detail)))
    return dict(api=API, plugins=found)


def check_plugin(options):
    return dict(api=API, plugin=find(options.target).describe())


def add_plugin(options):
    plugin = Plugin(options.folder)
    described = plugin.describe()
    with registry(change=True) as plugins:
        if plugins.get(plugin.id, str(plugin.folder)) != str(plugin.folder):
            raise Refusal('id_taken', '%s is already added from %s' % (plugin.id, plugins[plugin.id]))
        plugins[plugin.id] = str(plugin.folder)
    return dict(plugin=described)


def remove_plugin(options):
    with registry(change=True) as plugins:
        if plugins.pop(options.id, None) is None:
            raise Refusal('not_found', 'no add-on has that id')
    return dict(removed=options.id)


def new_plugin(options):
    folder = Path(options.folder)
    try:
        resolved = folder.resolve()
    except (OSError, RuntimeError):
        raise Refusal('cannot_write', 'the folder path cannot be followed')
    require_utf8(resolved)
    name = options.id
    if name is None:
        name = re.sub(r'[^a-z0-9]+', '-', resolved.name.lower()).strip('-')
    if not valid_name(name):
        raise Refusal('bad_args', 'choose --id with ' + NAME_RULE)
    template = ROOT / 'sdk/template'
    data = json.loads((template / 'plugin.json').read_text())
    data.update(id=name, name=name.replace('-', ' ').capitalize())
    try:
        folder.mkdir(mode=0o755)
        shutil.copyfile(template / 'main.py', folder / 'main.py')
        (folder / 'plugin.json').write_text(json.dumps(data, indent=2) + '\n')
    except FileExistsError:
        raise Refusal('exists', 'that folder already exists. Nothing was changed.')
    except OSError as e:
        raise Refusal('cannot_write', 'the folder could not be created: %s' % e.strerror)
    return dict(plugin=Plugin(folder).describe())


def run_plugin(options):
    plugin = find(options.target)
    if options.command not in plugin.commands:
        raise Refusal('unknown_command', '%s has %s' % (plugin.id, ', '.join(plugin.commands)))
    needs = plugin.commands[options.command]['permissions']
    given = [p for part in options.allow for p in part.split(',')]
    unknown = [p for p in given if p not in PERMISSIONS]
    if unknown:
        raise Refusal('bad_args', '--allow takes %s' % ', '.join(PERMISSIONS))
    extra = [p for p in given if p not in needs]
    if extra:
        raise Refusal('bad_args', '%s does not ask for %s' % (options.command, ', '.join(extra)))
    missing = [p for p in needs if p not in given]
    if missing:
        raise Refusal('permission_required', '%s needs --allow %s. Grant it only if you trust this add-on.'
                      % (options.command, ','.join(needs)), permissions=needs)
    if set(needs) - {'status'} and not options.chat and not options.all_chats:
        raise Refusal('scope_required', 'choose the chats it may use with --chat N, or --all-chats')
    client = [str(ROOT / 'wblood'), *(['--once'] if options.once else [])]
    chats = None if options.all_chats else sorted(set(options.chat))
    final = run(plugin, options.command, options.args, client, needs, chats, options.timeout)
    del final['type']
    if not options.log:
        final.pop('log', None)
    return dict(plugin=plugin.id, command=options.command, **final)


def number(low, high):
    def read(text):
        if not re.fullmatch('[0-9]{1,19}', text) or not low <= int(text) <= high:
            raise argparse.ArgumentTypeError('must be a whole number from %d to %d' % (low, high))
        return int(text)
    return read


class Parser(argparse.ArgumentParser):
    def __init__(self, **options):
        super().__init__(allow_abbrev=False, **options)

    def error(self, message):
        raise Refusal('bad_args', message)


def parser():
    top = Parser(prog='wblood [--once] plugin', description='Find, check and run local add-ons.',
                 epilog='Output is JSON on stdout, and errors are one JSON line on stderr. Only run starts an '
                        'add-on. An add-on is a program with your full account access, so read it first. '
                        'Guide: docs/PLUGINS.md')
    actions = top.add_subparsers(dest='action', metavar='ACTION', required=True)

    def action(name, function, text):
        found = actions.add_parser(name, help=text, description=text)
        found.set_defaults(function=function)
        return found

    action('list', list_plugins, 'Show the add-ons you added, their commands and any problems')
    check = action('check', check_plugin, 'Check plugin.json without running anything')
    check.add_argument('target', metavar='ID|FOLDER', help='an added id, or a folder with a slash such as ./mine')
    add = action('add', add_plugin, 'Remember a folder so you can run it by id. Copies and runs nothing')
    add.add_argument('folder', metavar='FOLDER')
    remove = action('remove', remove_plugin, 'Forget an add-on. Its folder is left alone')
    remove.add_argument('id', metavar='ID')
    new = action('new', new_plugin, 'Create a small working add-on in a new folder')
    new.add_argument('folder', metavar='FOLDER')
    new.add_argument('--id', help='default: from the folder name')
    start = action('run', run_plugin, 'Run one command of an add-on with the access you grant for this run')
    start.usage = '%(prog)s ID|FOLDER COMMAND [options] [-- ARGUMENTS]'
    start.add_argument('target', metavar='ID|FOLDER')
    start.add_argument('command', metavar='COMMAND')
    start.add_argument('--allow', action='append', default=[], metavar='LIST',
                       help='permissions to grant, separated by commas: ' + ', '.join(PERMISSIONS))
    scope = start.add_mutually_exclusive_group()
    scope.add_argument('--chat', action='append', default=[], type=number(1, MAX_ID), metavar='N',
                       help='a chat it may use; repeat for more')
    scope.add_argument('--all-chats', action='store_true', help='let it use every chat the CLI can see')
    start.add_argument('--timeout', type=number(1, MAX_SECONDS), default=60, metavar='SECONDS',
                       help='stop it after this long, up to %d; default 60' % MAX_SECONDS)
    start.add_argument('--text', action='store_true', help='print text for people instead of JSON')
    start.add_argument('--log', action='store_true', help="include the end of the add-on's log in the JSON")
    return top


def as_text(found):
    lines = [found.get('text') or json.dumps(found.get('data', found), ensure_ascii=False, indent=2)]
    for p in found.get('proposals', []):
        said = 'Saved as proposal %d' % p['id'] if p['state'] == 'proposed' else 'Unconfirmed, and may be waiting for review,'
        lines.append('%s in chat %d, revision %d, key %s.' % (said, p['chat'], p['revision'], p['key']))
    return printable('\n'.join(lines)).rstrip('\n') + '\n'


def stop(signum, frame):
    for name in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, signal.SIG_IGN)
    raise Interrupted(signum)


def main(argv):
    for name in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(name) != signal.SIG_IGN:
            signal.signal(name, stop)
    once, given = argv[0] == 'once', argv[1:]
    cut = given.index('--') if '--' in given else len(given)
    try:
        options = parser().parse_args(given[:cut])
        options.once, options.args = once, given[cut + 1:]
        if options.args and options.action != 'run':
            raise Refusal('bad_args', 'only run takes arguments after --')
        try:
            ''.join(options.args).encode()
        except UnicodeEncodeError:
            raise Refusal('bad_args', 'arguments must be UTF-8')
        found = options.function(options)
        text = as_text(found) if getattr(options, 'text', False) else None
        out = text or json.dumps(dict(ok=True, **found), ensure_ascii=False) + '\n'
    except Refusal as e:
        line = dict(ok=False, error=e.error, **({'detail': e.detail} if e.detail else {}), **e.extra)
        sys.stderr.buffer.write(json.dumps(line).encode() + b'\n')
        return e.code
    except Interrupted as e:
        return 128 + e.signum
    try:
        sys.stdout.buffer.write(out.encode())
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        return 3
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))

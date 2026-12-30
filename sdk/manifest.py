"""Read and check an add-on's plugin.json. Nothing in this file runs the add-on."""
import json
import os
from pathlib import Path
import re
import shutil
import stat

API = 1
PERMISSIONS = ('status', 'chats', 'messages', 'search', 'pins', 'stars', 'media', 'changes', 'voice', 'propose')
MANIFEST_BYTES = 65536
NAME = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
NAME_RULE = 'up to 40 lowercase letters, digits and single hyphens'
RUNTIME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,63}')
VERSION = re.compile(r'[0-9A-Za-z][0-9A-Za-z.+-]{0,31}')
FIELDS = {'api', 'id', 'name', 'version', 'description', 'runtime', 'entry', 'commands'}


class Refusal(Exception):
    """One JSON error line. Exit codes follow the CLI: 1 refused, 2 bad input, 3 broken."""

    def __init__(self, error, detail='', code=2, **extra):
        super().__init__(error, detail)
        self.error, self.detail, self.code, self.extra = error, detail, code, extra


def strict_json(raw):
    """Exactly one JSON value that can also be written back as UTF-8."""
    def unique(pairs):
        found = dict(pairs)
        if len(found) != len(pairs):
            raise ValueError('a field is repeated')
        return found

    def constant(name):
        raise ValueError(name + ' is not JSON')

    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=constant)
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except RecursionError:
        raise ValueError('it is nested too deeply')
    return value


def search_path():
    """The caller's PATH without entries that depend on the current folder."""
    entries = os.environ.get('PATH', '').split(os.pathsep)
    return os.pathsep.join(p for p in entries if p.startswith('/')) or '/usr/bin:/bin'


def bad(detail):
    return Refusal('bad_manifest', detail)


def require_utf8(path):
    """JSON results and the registry cannot hold any other path."""
    try:
        str(path).encode()
    except UnicodeEncodeError:
        raise Refusal('bad_args', 'the folder path must be UTF-8')


def trusted(path, label):
    try:
        info = os.stat(path)
    except OSError as e:
        raise bad('%s cannot be read: %s' % (label, e.strerror))
    if info.st_uid not in (0, os.getuid()) or info.st_mode & stat.S_IWOTH:
        raise bad('%s must belong to you and not be writable by everyone' % label)
    return info


def line(data, field, limit, where=''):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value.encode()) > limit:
        raise bad('%s%s must be one line of printable text, up to %d bytes' % (where, field, limit))
    return value


def object_of(value, allowed, where):
    if not isinstance(value, dict):
        raise bad('%s must be an object' % where)
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise bad('%s has an unknown field: %s' % (where, ascii(unknown[0])[:80]))
    return value


def valid_name(value):
    return isinstance(value, str) and len(value) <= 40 and NAME.fullmatch(value) is not None


def read_commands(value):
    if not isinstance(value, dict) or not 1 <= len(value) <= 32:
        raise bad('commands must be an object with 1 to 32 commands')
    commands = {}
    for name, given in value.items():
        if not valid_name(name):
            raise bad('a command name must be ' + NAME_RULE)
        where = 'commands.%s' % name
        given = object_of(given, {'description', 'usage', 'permissions'}, where)
        asked = given.get('permissions')
        if not isinstance(asked, list) or any(p not in PERMISSIONS for p in asked) or len(set(asked)) != len(asked):
            raise bad('%s.permissions must list any of %s, once each' % (where, ', '.join(PERMISSIONS)))
        commands[name] = dict(description=line(given, 'description', 300, where + '.'),
                              usage=line(given, 'usage', 200, where + '.') if 'usage' in given else '',
                              permissions=asked)
    return commands


class Plugin:
    def __init__(self, folder):
        try:
            self.folder = Path(folder).resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            raise Refusal('not_found', 'there is no add-on folder at that path')
        if not self.folder.is_dir():
            raise Refusal('not_found', 'an add-on is a folder with a plugin.json')
        trusted(self.folder, 'the add-on folder')
        data = object_of(self.read(), FIELDS, 'plugin.json')
        if type(data.get('api')) is not int or data['api'] != API:
            raise Refusal('unsupported_api', 'this WhatsBlood runs add-ons with "api": %d' % API)
        self.id = data.get('id')
        if not valid_name(self.id):
            raise bad('id must be ' + NAME_RULE)
        self.name = line(data, 'name', 60)
        self.description = line(data, 'description', 300)
        self.version = data.get('version')
        if not isinstance(self.version, str) or not VERSION.fullmatch(self.version):
            raise bad('version must be text such as "1.0.0"')
        self.commands = read_commands(data.get('commands'))
        self.argv = self.program(data)

    def read(self):
        path = self.file('plugin.json')
        try:
            with path.open('rb') as f:
                raw = f.read(MANIFEST_BYTES + 1)
        except OSError as e:
            raise bad('plugin.json cannot be read: %s' % e.strerror)
        if len(raw) > MANIFEST_BYTES:
            raise bad('plugin.json is larger than %d bytes' % MANIFEST_BYTES)
        try:
            return strict_json(raw)
        except ValueError as e:
            raise bad('plugin.json is not valid JSON: %s' % e)

    def file(self, name):
        """A regular file that stays inside the folder once links are followed."""
        parts = name.split('/')
        if '\0' in name or any(p in ('', '.', '..') for p in parts):
            raise bad('%s must be a plain path inside the add-on folder' % ascii(name)[:80])
        try:
            path = (self.folder / name).resolve(strict=True)
            path.relative_to(self.folder)
        except (OSError, RuntimeError):
            raise bad('%s is missing' % ascii(name)[:80])
        except ValueError:
            raise bad('%s leads outside the add-on folder' % ascii(name)[:80])
        # Checked before opening, so a named pipe cannot hang discovery.
        if not stat.S_ISREG(trusted(path, name).st_mode):
            raise bad('%s is not a regular file' % ascii(name)[:80])
        return path

    def program(self, data):
        if not isinstance(data.get('entry'), str):
            raise bad('entry must name the file to run')
        entry = self.file(data['entry'])
        if 'runtime' not in data:
            if not os.access(entry, os.X_OK):
                raise bad('entry must be executable, or name a runtime such as "python3"')
            return [str(entry)]
        runtime = data['runtime']
        if not isinstance(runtime, str) or not RUNTIME.fullmatch(runtime):
            raise bad('runtime must be a program name such as "python3", without a path or options')
        found = shutil.which(runtime, path=search_path())
        if not found:
            raise Refusal('runtime_missing', '%s is not installed on your PATH' % runtime)
        return [found, str(entry)]

    def describe(self):
        require_utf8(self.folder)
        for path in self.argv:
            require_utf8(path)
        return dict(id=self.id, name=self.name, version=self.version, description=self.description,
                    path=str(self.folder), run=self.argv, commands=self.commands)

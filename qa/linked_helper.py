#!/usr/bin/python3 -I
"""Fixture for linked_device.py. A test copies it beside its own copy of the worker as wblood-wacli.

It fakes `auth`, `auth logout` and `sync`, the commands that talk to WhatsApp. The rest goes to the
real wblood-wacli, unless it could open a session. plan.json beside it holds the settings, and
calls.log gets one line for each command, without message text.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import time

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / 'plan.json').read_text())
sys.path.insert(0, PLAN['qa'])
sys.dont_write_bytecode = True
from linked_fixture import Owner, lock_held  # noqa: E402


def event(name, data=None):
    line = {'event': name, 'ts': time.time_ns() // 1_000_000}
    if data:
        line['data'] = data
    print(json.dumps(line), file=sys.stderr, flush=True)


def success(data):
    print(json.dumps({'success': True, 'data': data, 'error': None}), flush=True)


def fail(message):
    event('error', {'message': message})
    sys.exit(1)


def auth(store):
    event('auth_starting')
    for code in PLAN['codes']:
        event('qr_code', {'code': code})
        time.sleep(PLAN['code_seconds'])
    if not PLAN['scanned']:
        fail('QR code timed out; run `wacli auth` again to get a new code')
    store.mkdir(mode=0o700, exist_ok=True)
    for name in ('wacli.db', 'session.db'):
        shutil.copyfile(Path(PLAN['linked'], name), store / name)
        (store / name).chmod(0o600)
    event('connected')
    event('history_sync', {'conversations': 2, 'sync_type': 'INITIAL_BOOTSTRAP', 'chunk_order': 1, 'progress': 100})
    event('progress', {'messages_synced': 4})
    success({'authenticated': True, 'messages_stored': 4})


def sync(store):
    signal.pthread_sigmask(signal.SIG_BLOCK, (signal.SIGTERM, signal.SIGINT))
    with Owner(store) as owner:
        event('connected')
        signal.sigwait((signal.SIGTERM, signal.SIGINT))
        (HERE / 'requests.json').write_text(json.dumps(owner.sends))
    event('stopping', {'messages_synced': 4})


def take_store(args):
    """Return the one store, given as `--store PATH` or `--store=PATH`, and the other arguments."""
    stores, rest, left = [], [], iter(args)
    for arg in left:
        if arg == '--store':
            stores.append(next(left, ''))
        elif arg.startswith('--store='):
            stores.append(arg.removeprefix('--store='))
        else:
            rest.append(arg)
    if len(stores) != 1 or not os.path.isabs(stores[0]):
        fail('the fixture needs exactly one absolute --store')
    return Path(stores[0]), rest


def main():
    stdin = sys.stdin.buffer.read()
    store, args = take_store(json.loads(stdin))
    words = [a for a in args if a in ('auth', 'status', 'logout', 'sync', 'health', 'send', 'doctor', 'chats', 'groups',
                                      'messages')]
    command = ' '.join(words[:2])
    with open(HERE / 'calls.log', 'a') as log:
        log.write(command + (' read-only' if '--read-only' in args else '') + '\n')
    if command == 'auth':
        return auth(store)
    if command == 'auth logout':
        (store / 'session.db').unlink()
        return success({'logged_out': True})
    if command == 'sync':
        return sync(store)
    if '--read-only' not in args and not (words[:1] == ['send'] and lock_held(store)):
        with open(HERE / 'refused.log', 'a') as log:
            log.write(command + '\n')
        fail('the fixture refuses a command that could open a session')
    again = os.memfd_create('arguments')
    os.write(again, stdin)
    os.lseek(again, 0, os.SEEK_SET)
    os.dup2(again, 0)
    os.execv(PLAN['wacli'], ['wblood-wacli'])


main()

"""Start the two connector programs from a finished app, offline, and check that they leave nothing behind.

It runs byte-for-byte copies with an empty home. It asks the worker only whether an account can be resumed,
and the helper only for its version and for a folder that doesn't exist. Nothing links, signs in or syncs.

On the Mac each program runs in a sandbox with no network, Keychain, clipboard or real home. It can write
nowhere but its own empty folder and start no other program. On Linux, linked_sandbox.py only stops IP sockets.

A failure names the step and nothing else, because paths and program output can identify the person.

usage: python3 -B qa/connector_bundle.py [APP]
APP is build/WhatsBlood.app unless given. On Linux, pass a folder with Contents/Helpers.
"""
import json
import os
from pathlib import Path
import pwd
import select
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MAC = sys.platform == 'darwin'
WORKER, HELPER = 'wblood-connector', 'wblood-wacli'
VERSION = b'wacli 0.31.0\n'
LIMIT = 30


def confined(home, program):
    if not MAC:
        return [sys.executable, '-I', str(ROOT / 'qa/linked_sandbox.py'), str(program)]
    real_home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    return ['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)(deny network*)'
            '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.pasteboard.1"))'
            f'(deny file* (subpath {json.dumps(real_home)}))'
            f'(deny file-write*)(allow file-write* (subpath {json.dumps(str(home))}) (literal "/dev/null"))'
            f'(deny process-exec)(allow process-exec (literal {json.dumps(str(program))}))', str(program)]


def start(home, program, *args):
    env = {'HOME': str(home), 'TMPDIR': str(home), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LANG': 'en_US.UTF-8'}
    return subprocess.Popen([*confined(home, program), *args], env=env, cwd=home, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def finish(child, data=None):
    try:
        out, err = child.communicate(data, timeout=LIMIT)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        raise
    return child.returncode, out, err


class Failed(Exception):
    pass


def require(ok, what):
    if not ok:
        raise Failed(what)


def outside(*command):
    subprocess.run(command, check=True, timeout=60, stdin=subprocess.DEVNULL, capture_output=True)


def check_sandbox(home):
    """A sandbox that lets everything through would make the rest of this file worthless."""
    def blocked(what, *command):
        require(finish(start(home, *command))[0] != 0, f'the sandbox does not block {what}')

    if not MAC:
        blocked('IP sockets', sys.executable, '-I', '-c', 'import socket; socket.socket()')
        return
    with socket.create_server(('127.0.0.1', 0)) as server:
        server.settimeout(5)
        dial = ['/usr/bin/nc', '-z', '-w', '2', '127.0.0.1', str(server.getsockname()[1])]
        outside(*dial)
        server.accept()[0].close()
        blocked('the network', *dial)
    look = ['/usr/bin/stat', pwd.getpwuid(os.getuid()).pw_dir]
    outside(*look)
    blocked('the real home', *look)
    blocked('other folders', '/usr/bin/touch', str(home.parent / 'outside'))
    blocked('other programs', '/usr/bin/env', '/usr/bin/true')


def check_signature(program):
    outside('/usr/bin/codesign', '--verify', '--strict', program)
    shown = subprocess.run(['/usr/bin/codesign', '-dv', program], check=True, timeout=LIMIT, capture_output=True, text=True)
    require('Signature=adhoc' in shown.stderr, f'{program.name} has no ad hoc signature')


def check_worker(home, program):
    child = start(home, program)
    try:
        child.stdin.write(b'{"op":"available","gen":7}\n')
        child.stdin.flush()
        require(select.select([child.stdout], [], [], LIMIT)[0], 'no answer in time')
        line = child.stdout.readline()
    except BaseException:
        child.kill()
        child.wait()
        raise
    require(finish(child) == (0, b'', b''), 'it did not end quietly')
    require(json.loads(line) == {'event': 'available', 'gen': 7, 'last': False}, 'an unexpected answer')


def check_helper(home, program):
    def ask(*args):
        return finish(start(home, program), json.dumps(args).encode())

    require(ask('--version') == (0, VERSION, b''), 'an unexpected version')
    missing = str(home / 'missing')
    code, out, err = ask('--store', missing, '--json', '--read-only', 'doctor')
    require((code, err) == (0, b''), 'no report on a missing folder')
    data = json.loads(out)['data']
    require((data['store_dir'], data['authenticated'], data['connected']) == (missing, False, False),
            'an unexpected report on a missing folder')
    code, out, err = ask('--store', missing, '--json', '--read-only', 'chats', 'list')
    require((code, out, json.loads(err)['success']) == (1, b'', False), 'chats from a missing folder')


def main():
    if len(sys.argv) > 2 or sys.argv[1:2] in (['-h'], ['--help']):
        sys.exit(__doc__)
    if not MAC and len(sys.argv) != 2:
        sys.exit('The finished app needs a Mac. On Linux, pass a folder with Contents/Helpers.')
    app = Path(sys.argv[1] if len(sys.argv) == 2 else ROOT / 'build/WhatsBlood.app').resolve()
    helpers = app / 'Contents/Helpers'
    if not all((helpers / name).is_file() for name in (WORKER, HELPER)):
        sys.exit('connector_bundle: the app is missing or incomplete. Run make bundle first.')
    with tempfile.TemporaryDirectory(prefix='wblood-bundle-', dir='/tmp') as tmp:
        work = Path(tmp).resolve()
        programs, home = work / 'app', work / 'home'
        programs.mkdir()
        home.mkdir(mode=0o700)
        for name in (WORKER, HELPER):
            shutil.copy(helpers / name, programs / name)

        def signatures():
            outside('/usr/bin/codesign', '--verify', '--strict', '--deep', app)
            for name in (WORKER, HELPER):
                check_signature(programs / name)

        def leftovers():
            left = sorted(str(p.relative_to(work)) for p in work.rglob('*'))
            require(left == ['app', f'app/{WORKER}', f'app/{HELPER}', 'home'], 'files were left behind')

        steps = [('sandbox', lambda: check_sandbox(home)), (WORKER, lambda: check_worker(home, programs / WORKER)),
                 (HELPER, lambda: check_helper(home, programs / HELPER)), ('folders', leftovers)]
        for step, action in [('signatures', signatures)] * MAC + steps:
            try:
                action()
            except Failed as failure:
                sys.exit(f'connector_bundle: {step}: {failure}')
            except Exception as error:
                sys.exit(f'connector_bundle: {step}: {type(error).__name__}')
    print('Both connector programs start offline and leave no files')


if __name__ == '__main__':
    main()

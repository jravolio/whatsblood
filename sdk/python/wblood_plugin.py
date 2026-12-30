"""Python helper for WhatsBlood add-ons. Optional: any language can speak the JSON lines.

    from wblood_plugin import Plugin

    plugin = Plugin()

    @plugin.command('latest')
    def latest(run):
        page = run.call('messages', chat=run.chat(), limit=1)
        return {'messages': page['messages']}

    plugin.main()

A command returns a dict, or a dict and text for people to read. Raise PluginError to stop
with a clear reason. print() goes to the log, never into the protocol.
"""
import json
import os
import sys
import traceback


class PluginError(Exception):
    """Ends the run. `error` is a short name for programs, `detail` a sentence for people."""

    def __init__(self, error, detail=''):
        super().__init__(error, detail)
        self.error, self.detail = error, detail


class CallError(PluginError):
    """WhatsBlood refused a call. Left alone, it ends the run with the same error."""


class Run:
    def __init__(self, start, channel):
        self.command, self.args = start['command'], start['args']
        self.permissions, self.chats = start['permissions'], start['chats']
        self._channel, self._last = channel, 0

    def call(self, method, **params):
        """Ask WhatsBlood for something and wait. docs/PLUGINS.md lists the methods."""
        self._last += 1
        _send(self._channel, dict(type='call', id=self._last, method=method, params=params))
        line = sys.stdin.buffer.readline()
        if not line:
            raise SystemExit(1)
        reply = json.loads(line)
        if not reply['ok']:
            raise CallError(reply['error'], reply['detail'])
        return reply['result']

    def chat(self):
        """The one chat this run was given."""
        if self.chats is None or len(self.chats) != 1:
            raise PluginError('one_chat_needed', 'Run this command with one --chat N.')
        return self.chats[0]


class Plugin:
    def __init__(self):
        self._commands = {}

    def command(self, name):
        def keep(function):
            self._commands[name] = function
            return function
        return keep

    def main(self):
        channel = os.fdopen(os.dup(1), 'wb')
        os.dup2(2, 1)
        line = sys.stdin.buffer.readline()
        if not line:
            raise SystemExit('Start this add-on with: wblood plugin run')
        run = Run(json.loads(line), channel)
        try:
            if run.command not in self._commands:
                raise PluginError('unknown_command', 'plugin.json lists a command that the code does not have.')
            found = self._commands[run.command](run)
            data, text = found if isinstance(found, tuple) else (found, None)
            message = dict(type='result', data=data)
            if text is not None:
                message['text'] = text
            _send(channel, message)
        except PluginError as e:
            _send(channel, dict(type='error', error=e.error, detail=e.detail))
            raise SystemExit(1)
        except Exception:
            traceback.print_exc()
            raise SystemExit(1)


def _send(channel, message):
    channel.write(json.dumps(message, ensure_ascii=False, allow_nan=False).encode() + b'\n')
    channel.flush()

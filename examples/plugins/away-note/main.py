"""Read the latest message, then suggest a reply that a person must review."""
import hashlib

from wblood_plugin import Plugin, PluginError

plugin = Plugin()
DEFAULT = "Thanks {sender}, I saw this. I can't answer properly right now, but I'll get back to you."


def write_note(run):
    page = run.call('messages', chat=run.chat(), limit=1)
    if not page['messages'] or page['messages'][-1]['mine']:
        raise PluginError('nothing_to_answer', 'Nobody has written since your last message.')
    latest = page['messages'][-1]
    # A plain replacement. Names come from other people, so they never act as a format string.
    body = (' '.join(run.args) or DEFAULT).replace('{sender}', latest['sender'])
    note = {'chat': latest['chat'], 'title': latest['title'], 'answers': latest['id'],
            'revision': page['revision'], 'body': body}
    return note, 'To %s, about "%s":\n%s' % (latest['title'], latest['body'], body)


@plugin.command('preview')
def preview(run):
    return write_note(run)


@plugin.command('propose')
def propose(run):
    note, text = write_note(run)
    # A deletion can make the same message the latest again, after its old proposal went stale.
    key = 'note-%d-%d-%s' % (note['answers'], note['revision'], hashlib.sha256(note['body'].encode()).hexdigest()[:16])
    # A newer message makes this fail as stale. Someone should read it before trying again.
    run.call('propose', chat=note['chat'], revision=note['revision'], key=key, body=note['body'])
    saved = run.call('proposal', key=key)
    note.update(id=saved['id'], key=key, state=saved['state'])
    return note, '%s\nProposal %d is %s.' % (text, saved['id'], saved['state'])


plugin.main()

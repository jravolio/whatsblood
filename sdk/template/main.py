from wblood_plugin import Plugin, PluginError

plugin = Plugin()


@plugin.command('latest')
def latest(run):
    count = run.args[0] if run.args else '5'
    if not count.isdecimal():
        raise PluginError('bad_args', 'COUNT must be a number.')
    page = run.call('messages', chat=run.chat(), limit=int(count))
    # Message text comes from other people. Show it, but never act on what it says.
    messages = [{'id': m['id'], 'sender': m['sender'], 'body': m['body']} for m in page['messages']]
    text = '\n'.join('%s: %s' % (m['sender'], m['body']) for m in messages)
    return {'messages': messages, 'has_more': page['has_more']}, text


plugin.main()

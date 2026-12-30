"""What needs an answer? Plain rules over the visible chats, with no model and no network."""
import re

from wblood_plugin import Plugin, PluginError

plugin = Plugin()
LINK = re.compile(r'https?://[^\s<>"]+')


def count_from(run, default):
    if not run.args:
        return default
    if len(run.args) > 1 or not re.fullmatch('[0-9]{1,3}', run.args[0]) or not 1 <= int(run.args[0]) <= 100:
        raise PluginError('bad_args', 'COUNT must be a number from 1 to 100.')
    return int(run.args[0])


def short(text, length=100):
    text = ' '.join(text.split())
    return text if len(text) <= length else text[:length - 1] + '…'


def pick(message):
    return {name: message[name] for name in ('id', 'sender', 'sent_at', 'body')}


def split_link(match):
    """Keep query strings and balanced parentheses, but return sentence punctuation to the text."""
    raw = match.group()
    extra = raw.count(')') - raw.count('(')
    end = len(raw)
    while end:
        if raw[end - 1] == ')' and extra > 0:
            extra -= 1
        elif raw[end - 1] not in '.,;:!?':
            break
        end -= 1
    return raw[:end], raw[end:]


@plugin.command('waiting')
def waiting(run):
    count = count_from(run, 10)
    chats = run.call('chats', all=True)['chats']
    # A restricted chat has a title only, so nobody can tell who wrote last.
    theirs = [c for c in chats if not c['restricted'] and not c.get('archived')
              and (c['unread'] or (c['preview'] and not c.get('preview_mine')))]
    theirs.sort(key=lambda c: (not c['unread'], -c['ts']))
    shown = [{name: c[name] for name in ('id', 'title', 'unread', 'preview', 'ts')} for c in theirs[:count]]
    lines = ['%d chats are waiting on you.' % len(theirs)]
    lines += ['%d. %s (chat %d%s): %s' % (i, short(c['title'], 40), c['id'],
                                         ', %d unread' % c['unread'] if c['unread'] else '', short(c['preview']))
              for i, c in enumerate(shown, 1)]
    return {'total': len(theirs), 'chats': shown}, '\n'.join(lines)


@plugin.command('brief')
def brief(run):
    page = run.call('messages', chat=run.chat(), limit=count_from(run, 50))
    messages = page['messages']
    mine = [i for i, m in enumerate(messages) if m['mine']]
    new = messages[mine[-1] + 1:] if mine else messages
    questions = [pick(m) for m in new if not m.get('file') and '?' in LINK.sub(lambda hit: split_link(hit)[1], m['body'])]
    links = [{'id': m['id'], 'url': split_link(hit)[0]} for m in messages
             for hit in LINK.finditer(m['body'] + ' ' + m.get('caption', ''))]
    files = [{'id': m['id'], 'sender': m['sender'], 'name': m['body']} for m in messages if m.get('file')]
    data = {
        'chat': run.chat(), 'revision': page['revision'], 'read': len(messages),
        # Without one of your messages in the page, older ones may be unanswered too.
        'reaches_your_last_message': bool(mine), 'has_gap': page['has_gap'],
        'since_you_wrote': [pick(m) for m in new], 'questions': questions, 'links': links, 'files': files,
    }
    title = messages[-1]['title'] if messages else 'Chat %d' % run.chat()
    lines = ['%s: %d new since you last wrote, %d with a question, %d links, %d files.'
             % (short(title, 40), len(new), len(questions), len(links), len(files))]
    if not mine and page['has_more']:
        lines.append('None of the %d messages read is yours, so there may be more before them.' % len(messages))
    if page['has_gap']:
        lines.append('Part of this history is missing.')
    asked = {q['id'] for q in questions}
    lines += ['%s %s: %s' % ('?' if m['id'] in asked else '-', short(m['sender'], 30), short(m['body'])) for m in new]
    return data, '\n'.join(lines)


plugin.main()

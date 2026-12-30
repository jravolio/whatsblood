"""Reproduce the three agent tasks against the real compiled applications."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import subprocess
import threading
import unittest

from harness import BUILD, ROOT, isolated


class Agents(unittest.TestCase):
    def setUp(self):
        context = isolated()
        self.app = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def test_every_help_example_runs_on_the_sample_archive(self):
        app = self.app
        (app.home / 'wblood').symlink_to(BUILD / 'wblood')
        env = dict(app.env, PATH=f"{app.home}:/usr/bin:/bin")
        text = subprocess.check_output(['wblood', '--help'], env=env, text=True, timeout=10)
        examples = text.split('Examples:\n', 1)[1].split('\n\n', 1)[0].splitlines()
        self.assertGreaterEqual(len(examples), 5)
        proposals = []
        for example in examples:
            with self.subTest(example=example.strip()):
                result = subprocess.run(['/bin/sh', '-ec', example], cwd=app.home, env=env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                answer = json.loads(result.stdout)
                self.assertTrue(answer['ok'])
                if 'messages' in answer:
                    self.assertTrue(answer['messages'])
                if 'state' in answer:
                    proposals.append(answer['state'])
        self.assertEqual(proposals, ['pending'])
        self.assertEqual(app.cli('status')['messages'], 100000)

    def test_multilingual_search_oracle(self):
        a = self.app
        samples = json.loads((ROOT / 'fixtures/search_mix.json').read_text())
        self.assertGreaterEqual(len(samples), 30)
        for sample in samples:
            with self.subTest(sample=sample):
                args = ['search', sample['query'], '--limit', 100]
                if sample['chat']:
                    args.extend(['--chat', sample['chat']])
                hits = a.cli(*args)
                self.assertEqual(len(hits['messages']), min(100, sample['prefix']))
                self.assertEqual(hits['has_more'], sample['prefix'] > 100)
                if hits['messages']:
                    first=hits['messages'][0]
                    self.assertEqual(first['id'], sample['newest'])
                    self.assertEqual(first['title'], a.sql(
                        'SELECT title FROM chats WHERE id=?', first['chat'])[0][0])
                    stamp = datetime.fromtimestamp(first['ts'], timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                    self.assertEqual(first['sent_at'], stamp)
                if sample['prefix'] > 100:
                    page = a.cli(*args, '--before', hits['messages'][-1]['id'])
                    self.assertEqual(len(page['messages']), min(100, sample['prefix'] - 100))
                    self.assertLess(page['messages'][0]['id'], hits['messages'][-1]['id'])
        self.assertEqual(a.req('status')['seq'],0)

    def test_anchor_permissions_and_edges(self):
        a = self.app
        def around(chat, target, **kw):
            return a.req('messages',agent_port=True,chat=chat,around=target,**kw)
        self.assertFalse(around(3, 10)['ok'])
        for condition in ['deleted=1 AND chat<>3','chat<>3 AND deleted=0']:
            chat, mid = a.sql('SELECT chat,id FROM messages WHERE '+condition+' LIMIT 1')[0]
            target = chat if 'deleted=1' in condition else (1 if chat != 1 else 2)
            result = around(target,mid)
            self.assertFalse(result['ok'])
            self.assertNotIn('messages',result)
        ids = [row[0] for row in a.sql('SELECT id FROM messages WHERE chat=4 AND deleted=0 ORDER BY id')]
        for i in [0,1,len(ids)//2,len(ids)-2,len(ids)-1]:
            result = around(4,ids[i],limit=3)
            self.assertEqual([m['id'] for m in result['messages']],ids[max(0,i-3):i+4])
            self.assertEqual(result['has_older'],i>3)
            self.assertEqual(result['has_newer'],i+4<len(ids))
            self.assertEqual(result['anchor'],ids[i])
            self.assertTrue(result['has_gap'])
        for other in ['after','before']:
            self.assertFalse(around(4,ids[0],**{other:1})['ok'])
        self.assertEqual(a.req('status')['seq'],0)

    def test_three_agent_tasks_and_review(self):
        a = self.app
        self.assertTrue(a.cli('chats','--query','Marina Costa','--limit',1)['has_more'])
        pair = a.cli('chats','--query','mARinA coSTA','--limit',2)
        self.assertFalse(pair['has_more'])
        self.assertFalse(a.cli('chats','--query','Łukasz','--limit',1)['has_more'])
        self.assertTrue(a.cli('chats')['has_more'])
        chats = pair['chats']
        self.assertEqual({c['id'] for c in chats},{1,5})
        self.assertTrue(all(c['pending']==0 for c in chats))
        before = a.sql('SELECT id,unread FROM chats ORDER BY id')
        barrier = threading.Barrier(4, timeout=5)

        def propose(name, query, chat, anchor, answer, body):
            barrier.wait()
            hit = next(m for m in a.cli('search',query)['messages'] if m['id']==anchor)
            self.assertEqual(hit['chat'], chat)
            context = a.cli('messages','--chat',chat,'--around',anchor)
            self.assertEqual(context['anchor'],anchor)
            ids = [m['id'] for m in context['messages']]
            self.assertIn(answer,ids)
            self.assertIn(anchor,ids)
            self.assertEqual(ids,sorted(set(ids)))
            self.assertLessEqual(len(ids),11)
            self.assertTrue(all(m['title']==hit['title'] for m in context['messages']))
            if name=='Landing':
                self.assertEqual(hit['kind'],'voice')
                self.assertIn('taxi',hit['body'])
                self.assertEqual(hit['duration'],23)
            if name=='Lunch':
                self.assertIn('Alfama',next(m['body'] for m in context['messages'] if m['id']==answer))
            meta = ['--agent',name,'--key','trial-1']
            args = ['draft','--chat',chat,'--revision',context['revision'],*meta]
            draft = a.cli(*args,stdin=body)
            self.assertEqual(a.cli(*args,stdin=body),draft)
            receipt = a.cli('proposal',*meta)
            self.assertEqual((receipt['id'],receipt['chat'],receipt['agent'],receipt['body'],
                              receipt['state'],receipt['revision']),
                             (draft['id'],chat,name,body,'pending',context['revision']))
            return receipt

        cases = [('Landing','bottom bell',1,99996,100000,'Bottom bell twice. See you Thursday.'),
                 ('Lunch','Friday lunch',2,99977,99978,'Did they confirm all eight places?'),
                 ('Jacket','silkneedle',12,39592,39593,'Still two doors from the pharmacy?')]
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(propose,*case) for case in cases]
            barrier.wait()
            self.assertTrue(a.req('incoming',chat=9,sender='Bea',body='Concurrent message')['ok'])
            receipts = [j.result(timeout=10) for j in jobs]
        self.assertEqual(len({r['id'] for r in receipts}),3)
        pending = {c['id']:c['pending'] for c in a.cli('chats','--limit',100)['chats'] if c['pending']}
        self.assertEqual(pending,{1:1,2:1,12:1})
        self.assertEqual(a.sql('SELECT id,unread FROM chats ORDER BY id'),
                         [(i,n+(i==9)) for i,n in before])
        self.assertEqual(a.sql("SELECT count(*) FROM events WHERE kind='read'"),[(0,)])
        self.assertEqual(a.req('status')['messages'],100001)
        self.assertTrue(a.req('approve',id=receipts[0]['id'],revision=receipts[0]['revision'])['ok'])
        self.assertTrue(a.req('dismiss',id=receipts[1]['id'])['ok'])
        self.assertTrue(a.req('incoming',chat=12,sender='Ana',body='The shop has moved.')['ok'])
        a.close()
        a.start()
        for r,state in zip(receipts,('accepted','dismissed','stale')):
            receipt = a.cli('proposal','--agent',r['agent'],'--key','trial-1')
            self.assertEqual(receipt['state'],state)
            self.assertEqual(receipt['id'],r['id'])
        self.assertFalse(any(c['pending'] for c in a.cli('chats','--limit',100)['chats']))
        missing = a.cli('proposal','--agent','Nobody','--key','trial-1',ok=False)
        self.assertEqual(json.loads(missing.stderr)['error'],'not_found')
        self.assertEqual(a.req('status')['messages'],100003)
        self.assertEqual(a.sql('PRAGMA quick_check'),[('ok',)])


if __name__ == '__main__':
    unittest.main()

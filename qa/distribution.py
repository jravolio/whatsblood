"""Pack a self-contained Mac kit, extract it, and exercise the relocated signed products."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from desktop import invoke, verify_png
from harness import ART, BUILD, ROOT, isolated, wait_until
from headless import closed
import kit_addons

sys.path.insert(0, str(ROOT/'packaging'))
import kit_files  # noqa: E402

KIT = 'WhatsBlood for Mac'
NAME = 'WhatsBlood-macOS-arm64.zip'
TOP = ('wblood', 'LICENSE')


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, timeout=60, **kwargs)


def verify_kit(path):
    bundle = path/'WhatsBlood.app'
    client = path/'wblood'
    run(['/usr/bin/codesign', '--verify', '--strict', '--deep', bundle])
    assert 'synthetic' in (path/'AGENT.md').read_text()
    # wblood-wacli may only be passed on together with its source and notices.
    for name in ('connector-NOTICES.txt','connector-source.tar.gz'):
        assert (bundle/'Contents/Resources/Notices'/name).read_bytes()==(BUILD/name).read_bytes(),name
    with isolated(launch=False) as app:
        def cli(*args):
            data = run([client,'--once',*args], env=app.env, cwd=app.home, text=True, capture_output=True)
            assert not data.stderr
            return json.loads(data.stdout)
        assert '--once' in run([client,'--help'],env=app.env,text=True,capture_output=True).stdout
        initial=cli('status')
        assert initial['synthetic'] and initial['messages']==100000 and initial['seq']==0
        directory=cli('chats','--all')
        assert len(directory['chats'])==64 and not directory['has_more']
        assert len(cli('chats','--query','Marina Costa')['chats'])==2
        assert cli('search','bottom bell','--limit','5')['messages'][0]['chat']==1
        assert cli('messages','--chat','1','--around','99996','--limit','3')['anchor']==99996
        assert cli('status')['store']==initial['store']
        wait_until(lambda:closed(app))
        for theme in ('light','dark'):
            png=ART/('kit-'+theme+'.png')
            env=dict(app.env,WBLOOD_SNAPSHOT=str(png),WBLOOD_SCENE='inbox',WBLOOD_SIZE='1180x760',
                     WBLOOD_LANGUAGE='pt',WBLOOD_THEME=theme)
            env.pop('WBLOOD_VOICE')
            invoke(bundle/'Contents/MacOS/WhatsBlood',env)
            verify_png(png,'1180x760')
            wait_until(lambda:closed(app))
        assert cli('status')==initial
        wait_until(lambda:closed(app))
    kit_addons.verify(path)
    run(['/usr/bin/codesign', '--verify', '--strict', '--deep', bundle])


def main():
    ART.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD,prefix='.kit-') as tmp:
        tmp=Path(tmp)
        stage=tmp/KIT
        stage.mkdir()
        run(['/usr/bin/ditto', BUILD/'WhatsBlood.app', stage/'WhatsBlood.app'])
        for name in TOP:
            shutil.copy2(ROOT/name,stage/name)
        shutil.copy2(ROOT/'docs/AGENT.md',stage/'AGENT.md')
        kit_files.copy(stage)
        out=tmp/NAME
        run(['/usr/bin/ditto','-c','-k','--norsrc','--keepParent',stage,out])
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            expected={str(p.relative_to(tmp)) for p in stage.rglob('*') if p.is_file()}
            assert {file for file in z.namelist() if not file.endswith('/')}==expected
            loose={file[len(KIT)+1:] for file in expected if '/WhatsBlood.app/' not in file}
            assert loose=={*TOP,'AGENT.md',*kit_files.listed()},loose
            assert [x for x in z.namelist() if '.sqlite' in x]==[KIT+'/WhatsBlood.app/Contents/Resources/seed.sqlite']
        extracted=tmp/'Cópia local'
        run(['/usr/bin/ditto','-x','-k',out,extracted])
        verify_kit(extracted/KIT)
        digest=hashlib.sha256(out.read_bytes()).hexdigest()
        out.replace(BUILD/NAME)
        (BUILD/(NAME+'.sha256')).write_text(digest+'  '+NAME+'\n')
        print(f'Verified {NAME} in a relocated folder with a fresh archive. SHA-256 {digest}')


if __name__=='__main__':
    main()

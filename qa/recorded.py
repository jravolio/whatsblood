"""Use a short clip made from synthetic speech to exercise the signed app's inline player."""
import json
import os
from pathlib import Path
import subprocess
import wave

from desktop import bundle_executable, probe
from harness import ART, BUILD, isolated, wait_until
from headless import closed


def recorded():
    with isolated(launch=False) as app:
        folder = Path(app.env['WBLOOD_DATA_HOME']) / 'clips'
        folder.mkdir(parents=True, mode=0o700)
        folder.parent.chmod(0o700)
        recording = folder / ('ca' * 16 + '.m4a')
        speech = app.home / 'speech.wav'
        with wave.open(str(BUILD/'voice.wav'), 'rb') as src, wave.open(str(speech), 'wb') as dest:
            dest.setparams(src.getparams())
            dest.writeframes(src.readframes(2 * src.getframerate()))
        subprocess.run(['/usr/bin/afconvert', '-f', 'm4af', '-d', 'aac',
                        str(speech), str(recording)], check=True, timeout=15)
        recording.chmod(0o600)
        results = []
        for scene in ('recorded','missingClip'):
            env = dict(app.env, WBLOOD_SCENE=scene, WBLOOD_LANGUAGE='pt', WBLOOD_THEME='dark')
            env.pop('WBLOOD_VOICE')
            data = probe(bundle_executable(), env, app.home/(scene+'.json'))
            results.extend(data['checks'])
            wait_until(lambda: closed(app))
            if scene == 'recorded':
                os.rename(recording,app.home / 'moved.m4a')
        assert any(c['name']=='attached_voice_uses_its_own_audio' for c in results)
        assert any(c['name']=='missing_voice_never_plays_sample' for c in results)
        (ART/'recorded.json').write_text(json.dumps(results,indent=2)+'\n')


if __name__ == '__main__':
    recorded()

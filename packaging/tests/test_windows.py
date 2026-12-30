"""Checks that the engine lives exactly as long as the last window. Draws nothing on screen.
Run by run.sh through test_packaging.py, or alone: /usr/bin/python3 -B packaging/tests/test_windows.py"""
import json
import os
from pathlib import Path
import signal
import time
import unittest

import test_packaging as base
from test_packaging import BUSY, alive, run, until


def setUpModule():
    base.setUpModule()
    try:
        done = run('/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Werror', '-mmacosx-version-min=15.0',
                   base.PACKAGING / 'tests/mock_window.m', '-framework', 'Foundation', '-o', base.BASE / 'build/WhatsBloodUI')
        assert done.returncode == 0, done.stderr
        done = base.bundle(base.BASE)
        assert done.returncode == 0, done.stderr
    except BaseException:
        base.tearDownModule()
        raise


def tearDownModule():
    base.tearDownModule()


class Windows(base.Case):
    def tearDown(self):
        # Later windows are not our children, and NSTask drops /private from their path. The path
        # exists only inside this run's own folder.
        app = str(self.app).replace('/private/', '^(/private)?/', 1)
        for pid in run('/usr/bin/pgrep', '-f', app + '/Contents/MacOS/WhatsBloodUI').stdout.split():
            os.kill(int(pid), signal.SIGKILL)
        super().tearDown()

    def window(self, first, number, opener=None):
        """Opens window `number` from `opener` and returns its report."""
        os.kill(opener or first.pid, signal.SIGUSR1)
        return self.report(first, number)

    def report(self, first, number):
        path = Path('%s.%d' % (first.probe, number))
        until(path.exists, what='window %d' % number)
        return json.loads(path.read_text())

    def kinds(self):
        return [e.split()[0] for e in self.events()]

    def stays(self, engine, seconds=0.6):
        """The same engine keeps answering on both sockets."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.assertEqual((self.ask()['pid'], self.ask(self.agent)['pid']), (engine, engine))
            time.sleep(0.02)
        self.assertEqual(self.kinds(), ['start'])

    def ends(self, engine):
        """The engine stops because of what just happened, and leaves nothing."""
        start = time.monotonic()
        self.closed()
        self.assertLess(time.monotonic() - start, 2)
        self.assertFalse(alive(engine))
        self.assertEqual(self.kinds(), ['start', 'stop'])

    def close(self, first, sig=signal.SIGTERM):
        first.send_signal(sig)
        first.wait(timeout=10)  # Later windows share its output, so that would not end yet.
        self.assertEqual(first.returncode, -sig)

    def test_second_window_outlives_the_first(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        for report in (first.report, second):
            self.assertEqual((report['pipe'], report['offline'], report['fds'], report['socket'], report['bundle']),
                             (True, True, 0, str(self.sock), 'local.whatsblood.offline'))
        self.assertRegex(self.events()[0], r' fds=2$', 'the engine holds only its two locks')
        self.close(first)
        self.stays(engine)
        os.kill(second['pid'], signal.SIGTERM)
        self.ends(engine)

    def test_first_window_outlives_the_second(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        os.kill(second['pid'], signal.SIGTERM)
        until(lambda: not alive(second['pid']))
        self.stays(engine)
        self.close(first)
        self.ends(engine)

    def test_windows_opened_from_later_windows_count(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        third, nested = self.window(first, 2), self.window(first, 11, second['pid'])
        self.close(first)
        for report in (second, third):
            os.kill(report['pid'], signal.SIGTERM)
            until(lambda: not alive(report['pid']))
            self.stays(engine, 0.3)
        late = self.window(first, 111, nested['pid'])
        os.kill(nested['pid'], signal.SIGTERM)
        self.stays(engine, 0.3)
        os.kill(late['pid'], signal.SIGTERM)
        self.ends(engine)

    def test_force_quit(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        self.close(first, signal.SIGKILL)
        self.stays(engine)
        os.kill(second['pid'], signal.SIGKILL)
        self.ends(engine)

    def test_first_window_gone_the_moment_it_opens_another(self):
        for _ in range(8):
            first = self.start(WBLOOD_MOCK_HANDOVER='1')
            self.assertEqual(first.wait(timeout=10), 0)
            second = self.report(first, 1)
            before = self.kinds()
            engine = self.engine()
            time.sleep(0.15)
            self.assertEqual(self.engine(), engine)
            self.assertEqual(self.kinds(), before)
            os.kill(second['pid'], signal.SIGTERM)
            self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 8)

    def test_session_stays_owned_by_the_remaining_window(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        self.close(first)
        time.sleep(0.2)
        start = time.monotonic()
        self.refuse(BUSY, 'already running')
        self.assertLess(time.monotonic() - start, 2, 'refused at once, not after waiting for it to close')
        command = self.start('--once', 'status')
        out, err = command.communicate(timeout=10)
        self.assertEqual((command.returncode, json.loads(out.split('\n')[0])['pid']), (0, engine), err)
        attached = self.start('--attach')
        until(attached.probe.exists)
        self.close(attached)
        self.stays(engine)
        os.kill(second['pid'], signal.SIGTERM)
        self.ends(engine)
        self.quit(self.open())

    def test_attached_window_does_not_hold_the_engine(self):
        first = self.open()
        engine = self.engine()
        attached = self.start('--attach')
        until(attached.probe.exists)
        self.close(first)
        self.ends(engine)
        self.assertIsNone(attached.poll())

    def test_engine_is_still_supervised_for_the_remaining_window(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        self.close(first)
        time.sleep(0.2)
        os.kill(engine, signal.SIGKILL)
        def replaced():
            try:
                return self.ask(self.agent)['pid'] != engine
            except (OSError, ValueError):
                return False
        until(replaced, what='a restarted engine')
        os.kill(self.supervisor(), signal.SIGTERM)
        self.closed()
        self.assertTrue(alive(second['pid']), 'the window stays open and shows its offline state')

    def test_lost_supervisor_is_recovered(self):
        first = self.open()
        engine, second = self.engine(), self.window(first, 1)
        self.close(first)
        time.sleep(0.2)
        os.kill(self.supervisor(), signal.SIGKILL)
        self.assertEqual(self.engine(), engine, 'the remaining window keeps working')
        again = self.open()
        self.assertFalse(alive(engine))
        self.assertTrue(alive(second['pid']))
        self.assertEqual(self.kinds(), ['start', 'stop', 'start'])
        self.quit(again)

    def test_single_window_can_reopen_at_once(self):
        for _ in range(12):
            self.close(self.open())
        self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 12)


if __name__ == '__main__':
    unittest.main(verbosity=2)

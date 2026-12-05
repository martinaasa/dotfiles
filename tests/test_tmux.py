from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TMUX = shutil.which('tmux')


@unittest.skipUnless(TMUX, 'requires tmux')
class TmuxTests(unittest.TestCase):
    def test_create_switch_and_resume_after_detach(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            project = base / 'some project.v1'
            project.mkdir()
            sockets = base / 'sockets'
            sockets.mkdir()
            local_bin = base / '.local/bin'
            local_bin.mkdir(parents=True)
            (local_bin / 'tat').symlink_to(ROOT / 'bin/tat')
            (local_bin / 'tmux').symlink_to(TMUX)
            (base / '.profile').symlink_to(ROOT / 'profile')
            (base / '.shellenv').symlink_to(ROOT / 'shellenv')
            env = dict(HOME=work, TMUX_TMPDIR=str(sockets), SHELL='/bin/sh', TERM='xterm',
                       PATH=str(local_bin) + ':' + os.defpath)

            def tmux(*args, check=True):
                return subprocess.run([TMUX, *args], env=env, cwd=project, check=check,
                                      capture_output=True, text=True, timeout=5)

            @contextmanager
            def attach(command):
                with subprocess.Popen(['script', '-qefc', command, '/dev/null'], cwd=project, env=env,
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as client:
                    try:
                        yield client
                    finally:
                        if client.poll() is None:
                            client.kill()

            def wait_for_session(name):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    clients = tmux('list-clients', '-F', '#{client_session}', check=False).stdout.splitlines()
                    if name in clients:
                        return
                    time.sleep(0.05)
                screen = tmux('capture-pane', '-p', check=False)
                self.fail('No client attached to ' + name + '\n' + screen.stdout + screen.stderr)

            try:
                with attach('tat') as first:
                    wait_for_session('some project_v1')
                    pane = tmux('list-panes', '-t', '=some project_v1', '-F', '#{pane_id}').stdout.strip()
                    tmux('send-keys', '-t', pane, 'tat drift', 'Enter')
                    wait_for_session('drift')
                    details = tmux('list-panes', '-t', '=drift', '-F', '#{pane_id} #{pane_current_path}').stdout
                    self.assertTrue(details.rstrip().endswith(' ' + str(project)))
                    tmux('detach-client', '-s', '=drift')
                    self.assertEqual(first.wait(timeout=5), 0)
                with attach('tat drift') as second:
                    wait_for_session('drift')
                    self.assertEqual(tmux('list-panes', '-t', '=drift', '-F',
                                          '#{pane_id} #{pane_current_path}').stdout, details)
                    tmux('detach-client', '-s', '=drift')
                    self.assertEqual(second.wait(timeout=5), 0)
            finally:
                tmux('kill-server', check=False)

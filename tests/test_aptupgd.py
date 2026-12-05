from pathlib import Path
import os
import pty
import shutil
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FullUpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='aptupgd tests ')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.tools = self.home / 'system bin'
        self.tools.mkdir()
        self.user_bin = self.home / '.local/bin'
        self.user_bin.mkdir(parents=True)
        for name in ('bash', 'realpath', 'grep'):
            (self.tools / name).symlink_to(shutil.which(name))
        self.command = self.user_bin / 'aptupgd'
        self.command.symlink_to(ROOT / 'bin/aptupgd')
        # A cron PATH that includes neither ~/.local/bin nor any host package manager.
        self.env = dict(HOME=str(self.home), PATH=str(self.tools))
        self.log = self.home / 'calls'
        sudo = self.tools / 'sudo'
        sudo.write_text('''#!/bin/sh
echo "sudo $*" >> "$HOME/calls"
if [ "$1" = -n ]; then shift; fi
export TEST_PRIVILEGED=1
exec /usr/bin/env "$@"
''')
        sudo.chmod(0o700)
        for name in ('apt', 'apt-get', 'flatpak'):
            program = self.tools / name
            program.write_text('''#!/bin/sh
echo "${0##*/} $*" >> "$HOME/calls"
if [ "${0##*/}" = apt-get ]; then
    [ "$DEBIAN_FRONTEND" = noninteractive ] || exit 81
    if [ -t 0 ] || read -r line; then exit 82; fi
fi
if [ "$FAIL_STEP" = "${0##*/} $1" ]; then exit 31; fi
''')
            program.chmod(0o700)
        self.codex = self.user_bin / 'codex'
        self.codex.write_text('''#!/bin/sh
[ -z "$TEST_PRIVILEGED" ] || exit 83
case "$1" in
    --help) echo '  update  Update Codex' ;;
    update)
        echo 'codex update' >> "$HOME/calls"
        if [ -t 0 ] || read -r line; then exit 84; fi
        if [ "$FAIL_STEP" = 'codex update' ]; then exit 32; fi ;;
    --version) echo 'codex-cli test' ;;
    *) exit 85 ;;
esac
''')
        self.codex.chmod(0o700)

    def invoke(self, *args, tty=False):
        self.log.write_text('')
        if tty:
            master, slave = pty.openpty()
            try:
                return subprocess.run([self.command, *args], env=self.env, cwd=self.home, stdin=slave,
                                      capture_output=True, text=True, timeout=5)
            finally:
                os.close(master)
                os.close(slave)
        return subprocess.run([self.command, *args], env=self.env, cwd=self.home, input='unused input\n',
                              capture_output=True, text=True, timeout=5)

    def test_headless_sequence_and_privileges(self):
        for args, tty in (([], False), (['--non-interactive'], True)):
            with self.subTest(args=args, tty=tty):
                run = self.invoke(*args, tty=tty)
                self.assertEqual(run.returncode, 0, run.stderr)
                calls = self.log.read_text().splitlines()
                managers = [line for line in calls if not line.startswith('sudo ')]
                self.assertEqual(managers[0], 'apt-get update')
                for line, step in zip(managers[1:3], ['dist-upgrade', 'autoremove']):
                    self.assertTrue(line.startswith('apt-get ' + step + ' '))
                    for flag in ('-y', 'Dpkg::Options::=--force-confdef', 'Dpkg::Options::=--force-confold'):
                        self.assertIn(flag, line.split())
                self.assertEqual(managers[3:], ['flatpak --user update -y --noninteractive',
                                                'flatpak --system update -y --noninteractive',
                                                'flatpak --user uninstall --unused -y --noninteractive',
                                                'flatpak --system uninstall --unused -y --noninteractive',
                                                'codex update'])
                sudo = [line for line in calls if line.startswith('sudo ')]
                if os.geteuid():
                    self.assertEqual(len(sudo), 5)
                    self.assertTrue(all(line.startswith('sudo -n ') for line in sudo))
                    self.assertFalse(any('flatpak --user' in line for line in sudo))
                else:
                    self.assertEqual(sudo, [])

    @unittest.skipIf(os.geteuid() == 0, 'root does not use sudo')
    def test_sudo_without_authorization_stops_the_job(self):
        sudo = self.tools / 'sudo'
        sudo.write_text('#!/bin/sh\n[ "$1" = -n ] || exit 99\necho denied >> "$HOME/calls"\nexit 1\n')
        self.assertEqual(self.invoke().returncode, 1)
        self.assertEqual(self.log.read_text().splitlines(), ['denied'])

    def test_terminal_uses_normal_apt_confirmations(self):
        run = self.invoke(tty=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn('apt update', calls)
        self.assertIn('apt dist-upgrade -V', calls)
        self.assertIn('apt autoremove', calls)
        self.assertIn('flatpak --system uninstall --unused -y', calls)
        self.assertEqual(calls[-1], 'codex update')

    def test_missing_optional_tools_and_failed_steps(self):
        (self.tools / 'flatpak').unlink()
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('codex update', self.log.read_text())
        self.env['FAIL_STEP'] = 'apt-get dist-upgrade'
        self.assertEqual(self.invoke().returncode, 31)
        self.assertNotIn('codex update', self.log.read_text())
        self.env['FAIL_STEP'] = 'codex update'
        self.assertEqual(self.invoke().returncode, 32)
        self.codex.unlink()
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('skipping', run.stdout)

    def test_routes_running_codex_server_to_maintenance_after_cli_update(self):
        # A fake helper and actual socket verify the installed aptupgd path without touching Codex.
        python = self.tools / 'python3'
        python.write_text('#!/bin/sh\n'
                          '[ "${1##*/}" = codex_server_update.py ] && [ "$3" = "codex-cli test" ] || exit 91\n'
                          'echo "codex server" >> "$HOME/calls"\n')
        python.chmod(0o700)
        server_dir = self.home / '.codex/app-server-control'
        server_dir.mkdir(parents=True)
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(server_dir / 'app-server-control.sock'))
            run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.log.read_text().splitlines()[-2:], ['codex update', 'codex server'])

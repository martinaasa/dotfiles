from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from lib import locale_settings as locale


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'bin/dotfiles'


class LocaleTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.conf = self.root / 'locale.conf'
        self.release = self.root / 'os-release'
        self.release.write_text('ID=ubuntu\nVERSION_ID="26.04"\n')
        self.override = self.root / '99_dotfiles-locale.gschema.override'
        self.packages = {'tzdata'}
        self.generated = ['C', 'en_GB.utf8', 'fr_FR.utf8']
        self.time = {'Timezone': 'UTC', 'CanNTP': 'yes', 'NTP': 'no'}
        self.account = {'Language': 'fr_FR', 'FormatsLocale': 'en_US.UTF-8'}
        self.defaults = {'region': "''", 'clock-format': "'12h'",
                         'week-start-day': "'default'", 'automatic-timezone': 'true'}
        self.user = dict(self.defaults, **{'input-sources': 'keep'})
        self.writes = []
        self.calls = []
        self.ignore_generation = False
        self.enter_patch(patch.multiple(locale, ETC=self.root, SCHEMAS=self.root, OVERRIDE=self.override))
        self.enter_patch(patch.dict(os.environ, {'HOME': work.name, 'PATH': work.name,
                                               'DBUS_SESSION_BUS_ADDRESS': 'unix:path=fake'}, clear=True))
        self.enter_patch(patch.object(os, 'getuid', return_value=12345))
        self.enter_patch(patch.object(subprocess, 'run', side_effect=self.command))

    def enter_patch(self, mock):
        mock.start()
        self.addCleanup(mock.stop)

    def invoke(self, *args, status=0):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = locale.main(*args)
        self.assertEqual(result, status, output.getvalue())
        return output.getvalue()

    def command(self, args, **kwargs):
        self.calls.append(args)
        cmd, *rest = args
        output = ''
        if cmd == 'sudo':
            self.writes.append(rest)
            cmd, *rest = rest
            if cmd == 'apt-get':
                self.packages.update(rest[rest.index('-y') + 1:])
            elif cmd == 'locale-gen':
                if not self.ignore_generation:
                    self.generated.extend(rest)
            elif cmd == 'update-locale':
                settings = locale.assignments(self.conf)
                for item in rest:
                    key, sep, value = item.partition('=')
                    if sep:
                        settings[key] = value
                    else:
                        del settings[key]
                self.conf.write_text(''.join(f'{k}={v}\n' for k, v in settings.items()))
            elif cmd == 'timedatectl':
                if rest == ['set-ntp', 'true']:
                    self.time['NTP'] = 'yes'
                else:
                    self.assertEqual(rest[0], 'set-timezone')
                    self.time['Timezone'] = rest[1]
            elif cmd == 'install':
                self.assertEqual(rest[-1], str(self.override))
                self.override.write_text(kwargs['input'])
            elif cmd == 'glib-compile-schemas':
                self.defaults.update(line.split('=', 1) for line in
                                     self.override.read_text().splitlines() if '=' in line)
            else:
                self.fail(args)
        elif cmd == 'dpkg-query':
            output = '\n'.join('installed ' + name for name in self.packages)
        elif cmd == 'locale':
            output = '\n'.join(self.generated)
        elif cmd == 'timedatectl':
            output = '\n'.join(f'{k}={v}' for k, v in self.time.items())
        elif cmd == 'busctl':
            if '--user' in rest:
                pass
            elif 'FindUserById' in rest:
                self.assertEqual(rest[-1], '12345')
                output = 'o "/org/freedesktop/Accounts/User12345"'
            elif 'get-property' in rest:
                output = f's "{self.account[rest[-1]]}"'
            else:
                self.writes.append(args)
                self.account[rest[-3].removeprefix('Set')] = rest[-1]
        elif cmd == 'gsettings':
            target = self.defaults if kwargs['env']['GSETTINGS_BACKEND'] == 'memory' else self.user
            if rest[0] == 'set':
                self.writes.append(args)
                target[rest[2]] = rest[3]
            elif rest[0] == 'writable':
                output = 'true'
            else:
                output = target[rest[2]]
        else:
            self.fail(args)
        return subprocess.CompletedProcess(args, 0, output, '')

    def test_base_conflicts_generation_and_second_apply(self):
        self.conf.write_text('LANG="en_GB.UTF-8"\nLC_ALL=C\nLC_TIME=de_DE.UTF-8\nOTHER=keep\n')
        os.environ['LC_ALL'] = 'C'
        for args in [('diff',), ('apply', '--dry-run')]:
            report = self.invoke('base', *args)
            self.assertIn('Generate sv_SE.UTF-8', report)
            self.assertIn("LC_ALL: 'C' -> unset", report)
            self.assertNotIn('locale.conf LANG:', report)
            self.assertFalse(self.writes)
        self.invoke('base', 'apply')
        self.assertIn(['locale-gen', 'sv_SE.UTF-8'], self.writes)
        self.assertEqual(self.packages, {'tzdata', 'locales'})
        current = locale.assignments(self.conf)
        self.assertNotIn('LC_ALL', current)
        self.assertEqual(current.pop('OTHER'), 'keep')
        self.assertEqual(current.pop('LANGUAGE'), 'en_GB:en')
        for key in ['LANG', 'LC_MESSAGES']:
            self.assertEqual(current.pop(key), 'en_GB.UTF-8')
        self.assertEqual(len(current), 11)
        self.assertEqual(set(current.values()), {'sv_SE.UTF-8'})
        self.assertEqual(self.time['Timezone'], 'Europe/Stockholm')
        self.assertEqual(self.time['NTP'], 'yes')
        self.writes.clear()
        report = self.invoke('base', 'apply')
        self.assertIn('Persisted settings match', report)
        self.assertIn('Inherited session only: LC_ALL', report)
        self.assertFalse(self.writes)
        self.assertFalse(any(c[0] in ('busctl', 'gsettings') for c in self.calls))

    def test_server_ssh(self):
        os.environ['SSH_CONNECTION'] = 'test'
        ssh = self.root / 'ssh/sshd_config.d'
        ssh.mkdir(parents=True)
        config = ssh / 'custom.conf'
        config.write_text('#AcceptEnv FAKE\nAcceptEnv LANG LC_* COLORTERM\n')
        report = self.invoke('server', 'apply')
        self.assertIn('AcceptEnv LANG LC_*', report)
        self.assertNotIn('COLORTERM', report)
        self.assertIn('SSH session', report)
        self.assertEqual(self.packages, {'tzdata', 'locales'})
        self.assertFalse(any(c[0] in ('busctl', 'gsettings') for c in self.calls))
        self.assertIn('COLORTERM', config.read_text())

    def test_workstation(self):
        report = self.invoke('workstation', 'apply', '--dry-run')
        for item in ['accountsservice', 'FormatsLocale', 'week-start-day', 'automatic-timezone']:
            self.assertIn(item, report)
        self.assertFalse(self.writes)
        self.assertFalse(self.override.exists())
        self.invoke('workstation', 'apply')
        self.assertEqual(self.account, {'Language': 'en_GB.UTF-8', 'FormatsLocale': 'sv_SE.UTF-8'})
        self.assertEqual(self.defaults, {'region': "'sv_SE.UTF-8'", 'clock-format': "'24h'",
                                         'week-start-day': "'monday'", 'automatic-timezone': 'false'})
        self.assertEqual(self.user, dict(self.defaults, **{'input-sources': 'keep'}))
        self.account['Language'] = 'en_GB'
        self.writes.clear()
        self.invoke('workstation', 'apply')
        self.assertFalse(self.writes)

    def test_missing_bus_and_ntp(self):
        del os.environ['DBUS_SESSION_BUS_ADDRESS']
        self.time['CanNTP'] = 'no'
        with patch.object(Path, 'is_socket', return_value=False):
            report = self.invoke('workstation', 'apply', status=1)
        self.assertIn('no user D-Bus', report)
        self.assertIn('no available time', report)
        self.assertEqual(self.time['NTP'], 'no')
        self.assertEqual(self.account['FormatsLocale'], 'sv_SE.UTF-8')
        self.assertFalse(any(c[0] == 'gsettings' and c[1] == 'set' for c in self.calls))

    def test_ssh_uses_existing_user_bus_and_reports_unavailable_account(self):
        del os.environ['DBUS_SESSION_BUS_ADDRESS']
        os.environ['SSH_CONNECTION'] = 'test'
        os.environ['XDG_RUNTIME_DIR'] = str(self.root)

        def unavailable(*args, **kwargs):
            if args[:2] == ('busctl', '--system'):
                raise RuntimeError('AccountsService unavailable')
            if args[:2] == ('busctl', '--user'):
                self.assertEqual(kwargs['env']['DBUS_SESSION_BUS_ADDRESS'], f'unix:path={self.root}/bus')
            return run(*args, **kwargs)

        run = locale.run
        with patch.object(Path, 'is_socket', return_value=True), patch.object(locale, 'run', unavailable):
            report = self.invoke('workstation', 'apply', status=1)
        self.assertIn('AccountsService unavailable', report)
        self.assertEqual(self.user['clock-format'], "'24h'")
        self.assertIn('SSH session', report)

    def test_refuse_root_apply(self):
        with patch.object(os, 'getuid', return_value=0):
            self.invoke('base', 'apply', status=2)
            self.assertFalse(self.calls)
            self.invoke('base', 'apply', '--dry-run')
            self.assertFalse(self.writes)

    def test_failed_verification(self):
        self.generated = []
        self.ignore_generation = True
        report = self.invoke('base', 'apply', status=1)
        self.assertIn('Verifying', report)
        self.assertEqual(report.count('Generate en_GB.UTF-8 sv_SE.UTF-8'), 2)

    def test_unsupported(self):
        self.release.write_text('ID=ubuntu\nVERSION_ID=24.04\n')
        self.invoke('base', 'apply', status=2)
        self.assertFalse(self.calls)


class LocaleCliTests(unittest.TestCase):
    def test_profile_and_arguments(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ('bash', 'realpath', 'dirname', 'git', 'mkdir'):
                (folder / name).symlink_to(shutil.which(name))
            python = folder / 'python3'
            python.write_text('#!/bin/sh\necho "$@"\n')
            python.chmod(0o700)

            def cli(*args, check=True):
                return subprocess.run([CLI, *args], env=dict(HOME=work, PATH=work),
                                      text=True, capture_output=True, check=check)

            self.assertIn('base diff', cli('locale', 'diff').stdout)
            for role in ['server', 'workstation']:
                cli('packages', 'profile', role)
                self.assertIn(role + ' apply --dry-run', cli('locale', 'apply', '--dry-run').stdout)
            self.assertEqual(cli('locale', 'apply', '--force', check=False).returncode, 2)
            self.assertIn('--dry-run', cli('locale', '--help').stdout)

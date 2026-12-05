from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageTests(unittest.TestCase):
    def test_package_commands(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ('sudo', 'apt', 'flatpak'):
                program = folder / name
                body = 'exec "$@"' if name == 'sudo' else 'printf "%s %s\\n" "${0##*/}" "$*"'
                program.write_text('#!/bin/sh\n' + body + '\n')
                program.chmod(0o700)

            def invoke(alias):
                script = 'shopt -s expand_aliases\ncite() { :; }; about-alias() { :; }\nsource "$1"\n' + alias
                return subprocess.check_output(['/bin/bash', '-c', script, 'test', str(ROOT / 'aliases')],
                                               env=dict(PATH=work, HOME=work), text=True).splitlines()

            self.assertEqual(invoke('aptupd'), ['apt update'])
            self.assertEqual(invoke('aptupg'), ['apt dist-upgrade -V', 'apt autoremove',
                                                'flatpak --user update -y', 'flatpak --system update -y'])
            self.assertIn('flatpak --user uninstall --unused -y', invoke('aptupgd'))
            status = invoke('chkup')
            for scope in ('user', 'system'):
                self.assertIn('flatpak --' + scope + ' remote-ls --updates --columns=application,branch,version', status)
            self.assertIn('reboot', status[-1].lower())
            (folder / 'flatpak').unlink()
            self.assertEqual(invoke('aptupg'), ['apt dist-upgrade -V', 'apt autoremove'])
            self.assertTrue(any('list --upgradable' in line for line in invoke('chkup')))

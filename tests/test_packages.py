from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageTests(unittest.TestCase):
    def test_persistent_profiles_and_package_diff(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            tools = base / 'bin'
            tools.mkdir()
            for name in ('bash', 'realpath', 'dirname', 'awk', 'grep', 'git', 'mkdir'):
                (tools / name).symlink_to(shutil.which(name))
            dpkg = tools / 'dpkg-query'
            dpkg.write_text("#!/bin/sh\nprintf 'installed\\tgit\\nconfig-files\\tripgrep\\ninstalled\\tbtop\\n'\n")
            dpkg.chmod(0o700)
            env = dict(PATH=str(tools), HOME=work, XDG_CONFIG_HOME=str(base / 'xdg'), SSH_CONNECTION='test')

            def packages(*args, check=True):
                return subprocess.run([ROOT / 'bin/dotfiles', 'packages', *args], cwd=base,
                                      env=env, text=True, capture_output=True, check=check)

            self.assertEqual(packages('profile').stdout.strip(), 'base')
            common = packages('diff').stdout
            self.assertIn('Missing apt ripgrep\n', common)
            self.assertNotIn('Missing apt git\n', common)
            self.assertNotIn('flatpak', common)
            self.assertFalse((base / 'xdg').exists())
            packages('profile', 'server')
            server = packages('diff').stdout
            self.assertIn('Missing apt openssh-server\n', server)
            self.assertNotIn('Missing apt btop\n', server)
            self.assertNotIn('flatpak', server)
            packages('profile', 'workstation')
            self.assertIn('Missing flatpak org.gnome.meld\n', packages('diff').stdout)
            flatpak = tools / 'flatpak'
            flatpak.write_text('#!/bin/sh\n[ "$*" = "list --app --columns=application" ] || exit 3\necho org.gnome.meld\n')
            flatpak.chmod(0o700)
            self.assertNotIn('Missing flatpak org.gnome.meld\n', packages('diff').stdout)
            self.assertNotEqual(packages('profile', 'unknown', check=False).returncode, 0)
            self.assertEqual(packages('profile').stdout.strip(), 'workstation')
            flatpak.write_text('#!/bin/sh\nexit 1\n')
            self.assertNotEqual(packages('diff', check=False).returncode, 0)

    def test_package_commands(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ('bash', 'realpath'):
                (folder / name).symlink_to(shutil.which(name))
            for name in ('aptupg', 'aptupgd'):
                (folder / name).symlink_to(ROOT / 'bin' / name)
            for name in ('sudo', 'apt', 'apt-get', 'flatpak'):
                program = folder / name
                body = ('if [ "$1" = -n ]; then shift; fi\nexec /usr/bin/env "$@"' if name == 'sudo'
                        else 'printf "%s %s\\n" "${0##*/}" "$*"')
                program.write_text('#!/bin/sh\n' + body + '\n')
                program.chmod(0o700)

            def invoke(alias):
                script = 'shopt -s expand_aliases\ncite() { :; }; about-alias() { :; }\nsource "$1"\n' + alias
                return subprocess.check_output(['/bin/bash', '-c', script, 'test', str(ROOT / 'aliases')],
                                               env=dict(PATH=work, HOME=work), stdin=subprocess.DEVNULL,
                                               text=True).splitlines()

            self.assertEqual(invoke('aptupd'), ['apt update'])
            self.assertEqual(invoke('aptupg'), ['apt dist-upgrade -V', 'apt autoremove',
                                                'flatpak --user update -y', 'flatpak --system update -y'])
            self.assertIn('flatpak --user uninstall --unused -y --noninteractive', invoke('aptupgd'))
            status = invoke('chkup')
            for scope in ('user', 'system'):
                self.assertIn('flatpak --' + scope + ' remote-ls --updates --columns=application,branch,version', status)
            self.assertIn('reboot', status[-1].lower())
            (folder / 'flatpak').unlink()
            self.assertEqual(invoke('aptupg'), ['apt dist-upgrade -V', 'apt autoremove'])
            self.assertTrue(any('list --upgradable' in line for line in invoke('chkup')))

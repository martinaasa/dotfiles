"""Offline installer regression tests: python3 -m unittest discover -s tests."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dotfiles tests ')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / 'user home'
        self.repo = self.base / 'checkout elsewhere'
        self.home.mkdir()
        self.repo.mkdir()
        for name in ('makesymlinks.sh', 'bashrc', 'profile', 'shellenv', 'aliases'):
            shutil.copy2(ROOT / name, self.repo / name)
        shutil.copytree(ROOT / 'bin', self.repo / 'bin', symlinks=True)
        shutil.copytree(ROOT / 'lib', self.repo / 'lib')
        shutil.copy2(ROOT / 'dotfiles.hosts', self.repo / 'dotfiles.hosts')
        self.env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / '.config'),
                        GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        self.upstream = self.base / 'upstream'
        self.upstream.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        self.manifest = (ROOT / 'bash-it.enabled').read_text()
        for line in self.manifest.splitlines():
            _, target = line.split()
            component = self.upstream / target[3:]  # targets are relative to enabled/
            component.parent.mkdir(parents=True, exist_ok=True)
            component.write_text(':\n')
        (self.upstream / 'plugins/available/alias-completion.plugin.bash').write_text(':\n')
        (self.upstream / 'bash_it.sh').write_text(':\n')
        (self.upstream / '.gitignore').write_text('enabled/\ncustom/\naliases/custom.aliases.bash\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'old')
        self.old = self.git('rev-parse', 'HEAD').stdout.strip()
        (self.upstream / 'bash_it.sh').write_text('# new\n:\n')
        self.git('commit', '-qam', 'new')
        self.new = self.git('rev-parse', 'HEAD').stdout.strip()
        (self.repo / 'bash-it.version').write_text(self.new + '\n')
        (self.repo / 'bash-it.enabled').write_text(self.manifest)
        self.use_clone_source(self.upstream)

    def use_clone_source(self, repository):
        # Route the installer's production clone URL to a local Git repository.
        config = self.base / 'gitconfig'
        config.write_text('[url "' + repository.as_uri() + '"]\n insteadOf = https://github.com/Bash-it/bash-it.git\n')
        self.env['GIT_CONFIG_GLOBAL'] = str(config)
        self.env['GIT_ALLOW_PROTOCOL'] = 'file'

    def run_cmd(self, args, check=True):
        return subprocess.run(args, env=self.env, text=True, capture_output=True, check=check)

    def git(self, *args):
        return self.run_cmd(['git', '-C', str(self.upstream), *args])

    def install(self, check=True):
        return self.run_cmd(['bash', str(self.repo / 'makesymlinks.sh'), '--shell-only'], check)

    def test_fresh_and_repeat(self):
        self.install()
        for name in ('profile', 'shellenv', 'bashrc', 'bash-it'):
            self.assertEqual((self.home / ('.' + name)).resolve(), self.repo / name)
        for tool in ('dotfiles', 'sysinfo', 'tat', 'codex-update', 'aptupg', 'aptupgd'):
            self.assertEqual((self.home / '.local/bin' / tool).resolve(), (self.repo / 'bin' / tool).resolve())
        self.install()
        self.assertFalse((self.home / '.dotfiles_old').exists())

    def init_dotfiles_git(self):
        self.run_cmd(['git', 'init', '-q', '-b', 'master', str(self.repo)])
        prefix = ['git', '-C', str(self.repo)]
        self.run_cmd(prefix + ['add', '.'])
        self.run_cmd(prefix + ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                               'commit', '-qm', 'dotfiles'])
        remote = self.base / 'dotfiles.git'
        self.run_cmd(['git', 'clone', '--bare', str(self.repo), str(remote)])
        self.run_cmd(prefix + ['remote', 'add', 'origin', str(remote)])
        self.run_cmd(prefix + ['fetch', 'origin'])
        self.run_cmd(prefix + ['branch', '-u', 'origin/master'])

    def test_dotfiles_status_from_installed_command(self):
        self.init_dotfiles_git()
        self.install()
        command = str(self.home / '.local/bin/dotfiles')
        env = dict(self.env, BASH_IT=str(self.home / '.bash-it'))
        (self.home / '.bash-it/enabled/host.bash').symlink_to('missing')
        (self.repo / 'shellenv').write_text('# local edit\n')
        output = subprocess.check_output([command, 'status', '--remote'], cwd=self.home, env=env, text=True)
        count = len(self.manifest.splitlines())
        for expected in ('master', ' M shellenv', 'Remote origin refs/heads/master', self.new,
                         f'{count}/{count}', 'Broken link:', 'host.bash'):
            self.assertIn(expected, output)

    def test_hosts_includes_offline_and_older_checkouts(self):
        self.init_dotfiles_git()
        self.install()
        (self.repo / '.git/info/exclude').write_text('bash-it/\n')
        (self.repo / 'shellenv').write_text('# saved\n')
        self.run_cmd(['git', '-C', str(self.repo), '-c', 'user.name=Test',
                      '-c', 'user.email=test@example.invalid', 'stash', 'push'])
        (self.repo / 'shellenv').write_text('# working change\n')
        old_home = self.base / 'other home'
        old_home.mkdir()
        other = old_home / '.dotfiles'
        self.run_cmd(['git', 'clone', str(self.repo), str(other)])
        (other / 'bash-it.version').write_text(self.old + '\n')
        self.run_cmd(['git', '-C', str(other), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                      'commit', '-qam', 'other pin'])
        (old_home / '.bash-it').symlink_to(self.upstream)
        programs = self.base / 'tools'
        programs.mkdir()
        for name, body in {
            'hostname': 'echo martin-pc',
            'ssh': '''while [ "$1" != -- ]; do shift; done
case "$2" in
    martin-nuc) export HOME="$OLD_HOME"; exec bash -s ;;
    microserver) exit 1 ;;
    martin-zenbook) exit 255 ;;
    *) exit 88 ;;
esac''',
        }.items():
            path = programs / name
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o700)
        self.env.update(PATH=str(programs) + ':' + os.defpath, OLD_HOME=str(old_home))
        cli = str(self.home / '.local/bin/dotfiles')
        rows = self.run_cmd([cli, 'hosts', '--remote']).stdout.splitlines()
        self.assertIn('origin/master (live)', rows[0])
        self.assertEqual(rows[2].split()[2:], ['yes', self.new[:12], '1', '1'])
        self.assertEqual(rows[3].split()[2:], ['no', self.new[:12] + '!', '0', '0'])
        self.assertEqual(rows[4].split(), ['microserver', 'status', 'unavailable'])
        self.assertEqual(rows[5].split(), ['martin-zenbook', 'unreachable'])
        inventory = self.home / '.config/dotfiles/hosts'
        inventory.parent.mkdir(parents=True)
        inventory.write_text('# SSH aliases\nmartin-nuc\n')
        self.assertEqual(len(self.run_cmd([cli, 'hosts']).stdout.splitlines()), 3)

    def test_dotfiles_update_reconciles_pin_after_pull(self):
        self.init_dotfiles_git()
        self.install()
        command = str(self.home / '.local/bin/dotfiles')
        checkout = self.home / '.bash-it'
        self.run_cmd(['git', '-C', str(checkout), 'checkout', '--detach', self.old])
        output = self.run_cmd([command, 'update']).stdout
        self.assertIn(self.old + ' -> ' + self.new, output)
        self.assertEqual(self.run_cmd(['git', '-C', str(checkout), 'rev-parse', 'HEAD']).stdout.strip(), self.new)
        publisher = self.base / 'publisher'
        self.run_cmd(['git', 'clone', str(self.base / 'dotfiles.git'), str(publisher)])
        (publisher / 'bash-it.version').write_text(self.old + '\n')
        prefix = ['git', '-C', str(publisher)]
        self.run_cmd(prefix + ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                               'commit', '-qam', 'change pin'])
        self.run_cmd(prefix + ['push'])
        self.assertIn(self.new + ' -> ' + self.old, self.run_cmd([command, 'update']).stdout)

    def test_update_configures_desktop_only_on_workstation(self):
        helper = self.repo / 'lib/desktop_settings.py'
        helper.write_text("print('Desktop reconciliation invoked')\n")
        self.init_dotfiles_git()
        self.install()
        cli = str(self.home / '.local/bin/dotfiles')
        for profile in ('base', 'server', 'workstation', 'workstation'):
            self.run_cmd([cli, 'packages', 'profile', profile])
            output = self.run_cmd([cli, 'update']).stdout
            self.assertEqual('Desktop reconciliation invoked' in output,
                             profile == 'workstation')

    def test_upgrade_preserves_custom_and_profile_backup(self):
        manifest = self.repo / 'bash-it.enabled'
        pin = self.repo / 'bash-it.version'
        manifest.write_text(
            '150---git.aliases.bash ../aliases/available/git.aliases.bash\n'
            '150---vim.aliases.bash ../aliases/available/vim.aliases.bash\n'
            '350---system.completion.bash ../completion/available/system.completion.bash\n'
            '365---alias-completion.plugin.bash ../plugins/available/alias-completion.plugin.bash\n')
        pin.write_text(self.old + '\n')
        self.install()
        checkout = self.repo / 'bash-it'
        enabled = checkout / 'enabled'
        (checkout / 'custom').mkdir()
        (checkout / 'custom/host.bash').write_text('HOST_SETTING=yes\n')
        (enabled / 'host.bash').symlink_to('../custom/host.bash')
        override = enabled / '150---vim.aliases.bash'
        override.unlink()
        override.symlink_to('../custom/host.bash')
        (self.home / '.profile').unlink()
        (self.home / '.profile').write_text('# host profile\n')
        manifest.write_text(self.manifest)
        pin.write_text(self.new + '\n')
        self.install()
        self.assertEqual(self.run_cmd(['git', '-C', str(checkout), 'rev-parse', 'HEAD']).stdout.strip(), self.new)
        self.assertEqual((checkout / 'custom/host.bash').read_text(), 'HOST_SETTING=yes\n')
        self.assertTrue((enabled / 'host.bash').is_file())
        self.assertEqual(os.readlink(override), '../custom/host.bash')
        backup, = (self.home / '.dotfiles_old').iterdir()
        for old in ('150---git.aliases.bash', '350---system.completion.bash', '365---alias-completion.plugin.bash'):
            self.assertFalse((enabled / old).is_symlink())
            self.assertTrue((backup / 'bash-it-checkout/enabled' / old).is_symlink())
        for line in self.manifest.splitlines():
            name, target = line.split()
            self.assertEqual(os.readlink(enabled / name), target)
            self.assertTrue((enabled / name).is_file())
        self.assertEqual((backup / 'profile').read_text(), '# host profile\n')
        self.assertTrue((backup / 'bash-it-checkout/custom/host.bash').is_file())
        self.install()
        self.assertEqual(len(list((self.home / '.dotfiles_old').iterdir())), 1)

    def test_missing_component_keeps_old_revision_active(self):
        pin = self.repo / 'bash-it.version'
        pin.write_text(self.old + '\n')
        self.install()
        pin.write_text(self.new + '\n')
        (self.repo / 'bash-it.enabled').write_text('350---missing.bash ../completion/available/missing.bash\n')
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing Bash-it component', result.stderr)
        active = self.run_cmd(['git', '-C', str(self.home / '.bash-it'), 'rev-parse', 'HEAD'])
        self.assertEqual(active.stdout.strip(), self.old)
        self.assertFalse((self.home / '.dotfiles_old').exists())

    def full_install(self):
        for name in ('gitconfig', 'vimrc', 'neofetch'):
            shutil.copy2(ROOT / name, self.repo / name)
        self.run_cmd(['bash', str(self.repo / 'makesymlinks.sh')])

    def test_full_install_preserves_git_overrides(self):
        config = self.home / '.gitconfig'
        original = '[user]\n email = work@example.invalid\n[commit]\n gpgSign = true\n'
        config.write_text(original)
        self.full_install()
        self.assertTrue(config.read_text().endswith(original))
        self.assertFalse(config.is_symlink())
        env = dict(self.env, GIT_CONFIG_GLOBAL=str(config))
        def get(key):
            return subprocess.check_output(['git', 'config', '--get', key], cwd=self.home, env=env, text=True).strip()
        self.assertEqual(get('user.email'), 'work@example.invalid')
        self.assertEqual(get('commit.gpgSign'), 'true')
        self.assertTrue(get('user.name'))
        self.full_install()
        self.assertEqual(config.read_text().count('~/.gitconfig.shared'), 1)
        backup, = (self.home / '.dotfiles_old').iterdir()
        self.assertEqual((backup / 'git-config-before-include').read_text(), original)

    def test_migrate_old_git_symlink_and_respect_xdg(self):
        (self.home / '.gitconfig').symlink_to(self.repo / 'gitconfig')
        xdg = self.home / '.config/git/config'
        xdg.parent.mkdir(parents=True)
        xdg.write_text('[user]\n name = Local Name\n')
        self.full_install()
        self.assertFalse((self.home / '.gitconfig').is_symlink())
        self.assertEqual(xdg.read_text().count('~/.gitconfig.shared'), 1)
        self.assertEqual((self.repo / 'gitconfig').read_bytes(), (ROOT / 'gitconfig').read_bytes())
        env = dict(self.env)
        del env['GIT_CONFIG_GLOBAL']
        self.assertEqual(subprocess.check_output(['git', 'config', '--get', 'user.name'],
                                                 cwd=self.home, env=env, text=True).strip(), 'Local Name')

    def test_fresh_dry_run_is_offline_and_leaves_home_intact(self):
        for name in ('gitconfig', 'vimrc', 'neofetch'):
            shutil.copy2(ROOT / name, self.repo / name)
        (self.home / '.gitconfig').symlink_to(self.repo / 'gitconfig')
        profile = self.home / '.profile'
        profile.write_text('# original\n')
        installer = str(self.repo / 'makesymlinks.sh')
        output = self.run_cmd([installer, '--dry-run']).stdout
        for expected in [self.new, 'Clone Bash-it', 'bin/sysinfo', '.vimrc', 'Back up', str(profile),
                         'Prepend include ~/.gitconfig.shared to ' + str(self.home / '.gitconfig')]:
            self.assertIn(expected, output)
        self.assertEqual({p.name for p in self.home.iterdir()}, {'.gitconfig', '.profile'})
        self.assertEqual(profile.read_text(), '# original\n')
        self.assertTrue((self.home / '.gitconfig').is_symlink())
        self.assertFalse((self.repo / 'bash-it').exists())
        for args in (['--dry-run', '--shell-only'], ['--shell-only', '--dry-run']):
            self.assertNotIn('.vimrc', self.run_cmd([installer, *args]).stdout)

    def test_upgrade_preview_preserves_revision_index_and_legacy_links(self):
        self.install()
        checkout = self.repo / 'bash-it'
        self.run_cmd(['git', '-C', str(checkout), 'checkout', '--detach', self.old])
        legacy = checkout / 'enabled/365---alias-completion.plugin.bash'
        legacy.symlink_to('../plugins/available/alias-completion.plugin.bash')
        before = (checkout / '.git/index').stat().st_mtime_ns
        output = self.run_cmd([str(self.repo / 'makesymlinks.sh'), '--shell-only', '--dry-run']).stdout
        for expected in (self.old + ' -> ' + self.new, 'bash-it-checkout', '365---alias-completion.plugin.bash'):
            self.assertIn(expected, output)
        self.assertEqual((checkout / '.git/index').stat().st_mtime_ns, before)
        self.assertTrue(legacy.is_symlink())
        self.assertFalse((self.home / '.dotfiles_old').exists())
        self.assertEqual(self.run_cmd(['git', '-C', str(checkout), 'rev-parse', 'HEAD']).stdout.strip(), self.old)

    def test_upgrades_standalone_home_clone_in_place(self):
        active = self.home / '.bash-it'
        self.run_cmd(['git', 'clone', '-q', str(self.upstream), str(active)])
        self.run_cmd(['git', '-C', str(active), 'checkout', '--detach', self.old])
        (active / 'custom').mkdir()
        (active / 'custom/host.bash').write_text('HOST_SETTING=yes\n')
        (active / 'enabled').mkdir()
        (active / 'enabled/host.bash').symlink_to('../custom/host.bash')
        self.install()
        self.assertFalse(active.is_symlink())
        self.assertFalse((self.repo / 'bash-it').exists())
        self.assertEqual(self.run_cmd(['git', '-C', str(active), 'rev-parse', 'HEAD']).stdout.strip(), self.new)
        self.assertTrue((active / 'enabled/host.bash').is_file())
        backup, = (self.home / '.dotfiles_old').iterdir()
        self.assertTrue((backup / 'bash-it-checkout/custom/host.bash').is_file())
        self.install()
        self.assertEqual(list((self.home / '.dotfiles_old').iterdir()), [backup])

    def test_failed_fresh_pin_can_be_retried(self):
        pin = self.repo / 'bash-it.version'
        pin.write_text('0' * 40 + '\n')
        self.assertNotEqual(self.install(check=False).returncode, 0)
        self.assertFalse((self.repo / 'bash-it').exists())
        self.assertEqual(list(self.repo.glob('.bash-it.*')), [])
        pin.write_text(self.new + '\n')
        self.install()
        self.assertTrue((self.home / '.bash-it/bash_it.sh').is_file())

    def test_plain_directory_cannot_select_parent_git_checkout(self):
        self.run_cmd(['git', 'init', '-q', str(self.repo)])
        (self.repo / 'bash-it').mkdir()
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('must be the root of a Bash-it checkout', result.stderr)
        self.assertFalse((self.home / '.bash-it').is_symlink())

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_interactive_pinned_release(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        (self.home / '.profile.local').write_text('login_loads=$((${login_loads:-0} + 1))\n')
        (self.home / '.bashrc.local').write_text('shell_loads=$((${shell_loads:-0} + 1))\n')
        command = (
            '. "$HOME/.profile" && alias gh=ghm && bash-it reload && '
            '! alias gh 2>/dev/null && alias ghm && '
            '[[ $login_loads == 1 && $shell_loads == 2 && $BASH_IT_THEME == bobby ]] && '
            'declare -F __bobby_clock _set_pkg_aliases _bash-it-component-completion-callback-on-init-aliases && '
            '! declare -F nvm && '
            'mkdir "$HOME/.nvm" && '
            'echo "nvm() { echo ok; }" > "$HOME/.nvm/nvm.sh" && '
            'echo "complete -W use nvm" > "$HOME/.nvm/bash_completion" && '
            'bash-it reload && [[ $NVM_DIR == "$HOME/.nvm" && $(nvm) == ok ]] && complete -p nvm && '
            'alias g && complete -p bash-it')
        result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', command], cwd=self.home,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm', HISTFILE=os.devnull),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_interactive_history_keys(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        fzf = shutil.which('fzf')
        if fzf:
            (self.home / '.local/bin/fzf').symlink_to(fzf)
        command = r'''
            . "$HOME/.bashrc"
            bind -p
            if command -v fzf >/dev/null; then
                bind -X
                set -o history
                history -c
                history -s 'ssh microserver'
                history -s 'echo another command'
                READLINE_LINE=
                READLINE_POINT=0
                FZF_DEFAULT_OPTS='--filter=microserver' __fzf_history__ || exit 1
                printf 'selected: %s\n' "$READLINE_LINE"
            fi
        '''
        result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', command], cwd=self.home,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm', HISTFILE=os.devnull),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r'"\\(?:e|M-)\[A": history-search-backward')
        self.assertRegex(result.stdout, r'"\\(?:e|M-)\[B": history-search-forward')
        if fzf:
            self.assertRegex(result.stdout, r'"\\C-r":.*__fzf_history__')
            self.assertIn('selected: ssh microserver', result.stdout)
        else:
            self.assertIn(r'"\C-r": reverse-search-history', result.stdout)

    def test_ptyxis_ssh_foreground_process(self):
        self.install()
        # Ptyxis reads the command line of the terminal's foreground group leader.
        ssh = self.home / '.local/bin/ssh'
        ssh.write_text('''#!/usr/bin/env python3
import os, sys
leader = os.tcgetpgrp(0)
assert leader == os.getpgrp()
print("leader:", "ssh" if leader == os.getpid() else "shell", sys.argv[1:])
sys.exit(42)
''')
        ssh.chmod(0o700)
        commands = ['ssh martin-nuc', 'echo status=$?', 'ssh -V', 'ssh martin-nuc "echo hello"',
                    'command ssh martin-nuc', 'exit 0']
        for extra, leader in [({}, 'ssh'), ({'PTYXIS_VERSION': '50.1'}, 'shell'),
                              ({'PTYXIS_VERSION': '50.1', 'SSH_TTY': '/dev/pts/1'}, 'ssh')]:
            with self.subTest(extra=extra):
                result = subprocess.run(['script', '-qefc', 'bash --noprofile -i', '/dev/null'],
                                        cwd=self.home, input='\n'.join(commands) + '\n', text=True,
                                        env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm',
                                                 HISTFILE=os.devnull, **extra),
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('status=42', result.stdout)
                self.assertEqual(re.findall(r'leader: (.*)', result.stdout), [
                    f"{leader} ['martin-nuc']", "ssh ['-V']", "ssh ['martin-nuc', 'echo hello']",
                    "ssh ['martin-nuc']",
                ])

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_ssh_tab_title_with_systemd_prompt_hook(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        (self.home / '.bashrc.local').write_text(r'''
            HOSTNAME=microserver.example.org
            __systemd_osc_context_precmdline() { printf 'hook=%s\n' "$?"; }
            PROMPT_COMMAND=('' __systemd_osc_context_precmdline)
        ''')
        (self.home / 'my \x07projects').mkdir()
        commands = [r"cd $'my \aprojects'", 'TOKEN=private command /bin/sleep 0.1', 'false', 'exit 0']
        result = subprocess.run(['script', '-qefc', 'bash --noprofile -i', '/dev/null'],
                                cwd=self.home, input='\n'.join(commands) + '\n', text=True,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm-256color',
                                         HISTFILE=os.devnull, SSH_CONNECTION='192.0.2.1 1234 192.0.2.2 22'),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        titles = re.findall(r'\x1b\]0;([^\x07]*)\x07', result.stdout)
        self.assertEqual(titles, [
            '🟠 microserver: ~', '🟠 microserver: cd', '🟠 microserver: ~/my projects',
            '🟠 microserver: sleep', '🟠 microserver: ~/my projects',
            '🟠 microserver: false', '🟠 microserver: ~/my projects', '🟠 microserver: exit',
        ])
        self.assertEqual(re.findall(r'hook=(\d+)', result.stdout), ['0', '0', '0', '1'])

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_ssh_title_marker_depends_only_on_remote_hostname(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        command = '''
            for HOSTNAME in martin-nuc.home.arpa microserver martin-pc martin-zenbook other; do
                precmd_xterm_title
            done
            SSH_CONNECTION="192.0.2.3 5000 192.0.2.2 22"
            HOSTNAME=martin-nuc
            SHORT_HOSTNAME=nuc
            precmd_xterm_title
        '''
        result = subprocess.run(['bash', '--noprofile', '-ic', command], cwd=self.home,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm',
                                         HISTFILE=os.devnull, SSH_CONNECTION='192.0.2.1 1234 192.0.2.2 22'),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(re.findall(r'\x1b\]0;([^\x07]*)\x07', result.stdout), [
            '🔵 martin-nuc: ~', '🟠 microserver: ~', '🟢 martin-pc: ~', '🟣 martin-zenbook: ~',
            'other: ~', '🔵 nuc: ~',
        ])

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_bobby_prompt_in_a_terminal(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        commands = [
            'dotfiles_test_missing_command', 'printf "status=%s\\n" "$?"', 'false', 'true', 'sleep 5.2',
            # Freeze the clock to exercise exact long durations without waiting.
            'unset EPOCHREALTIME; EPOCHREALTIME=10000.000000; _dotfiles_bobby_started=$(((10000 - 21) * 1000000))',
            '_dotfiles_bobby_started=$(((10000 - 61) * 1000000))',
            '_dotfiles_bobby_started=$(((10000 - 3723) * 1000000))',
            '_dotfiles_bobby_started=$(((10000 - 16) * 1000000)); (exit 42)',
            'exit 0',
        ]
        result = subprocess.run(['script', '-qefc', 'bash --noprofile -i', '/dev/null'],
                                cwd=self.home, input='\n'.join(commands) + '\n', text=True,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm', HISTFILE=os.devnull),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('dotfiles_test_missing_command: command not found', result.stdout)
        self.assertIn('status=127', result.stdout)
        self.assertNotIn('✗ 127 ', result.stdout)
        self.assertEqual(result.stdout.count('✗ 1 '), 1, result.stdout)
        prompt = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', result.stdout)
        for duration in (r'(?:[5-9]|[1-5]\d)s', '21s', '1m 1s', '1h 2m 3s'):
            self.assertRegex(prompt, rf'⌚  ⏱ {duration}  \S+ in [^\n]+\n+[^\n]*→ ')
        self.assertRegex(prompt, r'⌚  ✗ 1  \S+ in [^\n]+\n+[^\n]*→ ')
        self.assertRegex(prompt, r'⌚  ✗ 42  ⏱ 16s  \S+ in [^\n]+\n+[^\n]*→ ')
        self.assertNotRegex(prompt, r'→ [✗⏱]')

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_bobby_highlights_only_the_hostname_over_ssh(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()
        command = r'''
            . "$HOME/.bashrc"
            __bobby_clock() { printf CLOCK; }
            prompt_command
            _dotfiles_bobby_result
            original=$PS1
            [[ $original == *"$purple\\h "* ]] || exit 1
            unset EPOCHREALTIME
            EPOCHREALTIME=10000.000000
            for variable in SSH_TTY SSH_CONNECTION; do
                printf -v "$variable" '%s' test
                prompt_command
                _dotfiles_bobby_result
                [[ $PS1 == *"$bold_yellow\\h "* && ${PS1/"$bold_yellow\\h "/"$purple\\h "} == "$original" ]] || exit 2
                _dotfiles_bobby_started=$(((10000 - 21) * 1000000))
                prompt_command
                _dotfiles_bobby_result
                [[ $PS1 == *"⏱ 21s  $bold_yellow\\h "* ]] || exit 3
                unset "$variable"
            done
        '''
        result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', command], cwd=self.home,
                                env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm'),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless((ROOT / 'bash-it/.git').exists(), 'requires a local Bash-it checkout')
    def test_bobby_battery_on_laptops_only(self):
        self.use_clone_source(ROOT / 'bash-it')
        shutil.copy2(ROOT / 'bash-it.version', self.repo / 'bash-it.version')
        self.install()

        cases = [
            # Machine, SMBIOS chassis, system battery capacity, ACPI lid, expected prefix.
            ('zenbook', '10', '100', True, '100% CLOCK'),
            ('desktop', '3', '100', False, 'CLOCK'),
            ('mini-pc', '35', '-1', False, 'CLOCK'),
            ('server', '17', None, False, 'CLOCK'),
            ('convertible', '31', '0', True, '00% CLOCK'),
            ('missing-battery', '9', None, True, 'CLOCK'),
            ('invalid-level', '9', '-1', True, 'CLOCK'),
            ('over-full', '9', '101', True, 'CLOCK'),
            ('missing-dmi', None, '8', True, '08% CLOCK'),
            ('unknown-chassis', '2', '100', False, 'CLOCK'),
        ]
        roots = []
        for machine, chassis, capacity, lid, _ in cases:
            root = self.base / machine
            roots.append(str(root))
            if chassis:
                dmi = root / 'class/dmi/id'
                dmi.mkdir(parents=True)
                (dmi / 'chassis_type').write_text(chassis + '\n')
            if lid:
                (root / 'bus/acpi/devices/PNP0C0D:00').mkdir(parents=True)
            supplies = {
                'AC': dict(type='Mains', online='1'),
                'BAT-mouse': dict(type='Battery', scope='Device', capacity='97'),
                'BAT-ups': dict(type='UPS', scope='System', capacity='100'),
                'BAT0': dict(type='Battery', present='0', capacity='77'),
            }
            if capacity is not None:
                supplies['BAT1'] = dict(type='Battery', present='1', capacity=capacity)
            for name, attributes in supplies.items():
                supply = root / 'class/power_supply' / name
                supply.mkdir(parents=True)
                for key, value in attributes.items():
                    (supply / key).write_text(value + '\n')

        command = r'''
            . "$HOME/.bashrc"
            bold_red=
            __bobby_clock() { printf CLOCK; }
            header() {
                prompt_command
                _dotfiles_bobby_result
                local line=${PS1#'\n'}
                printf '%sCLOCK\n' "${line%%CLOCK*}"
            }
            for sys in "$@"; do _dotfiles_bobby_detect_laptop "$sys"; header; done
            _dotfiles_bobby_detect_laptop "$1"
            echo 42 > "$1/class/power_supply/BAT1/capacity"
            header
            THEME_BATTERY_PERCENTAGE_CHECK=false
            header
        '''
        result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', command, 'test', *roots],
                                cwd=self.home, env=dict(HOME=str(self.home), PATH=os.defpath, TERM='xterm'),
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [case[-1] for case in cases] + ['42% CLOCK', 'CLOCK'])

    def test_modified_checkout_is_not_overwritten(self):
        self.install()
        entry = self.repo / 'bash-it/bash_it.sh'
        entry.write_text('# local modification\n')
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('tracked local changes', result.stderr)
        self.assertEqual(entry.read_text(), '# local modification\n')

    def test_posix_environment_and_profile(self):
        (self.home / '.local/bin').mkdir(parents=True)
        (self.home / 'bin').mkdir()
        self.install()
        self.env['PATH'] = '/usr/bin:/bin'
        for shell in ('sh', 'bash', 'dash'):
            if not shutil.which(shell):
                continue
            self.run_cmd([shell, '-c', '. "$HOME/.shellenv"; first=$PATH; '
                          '. "$HOME/.shellenv"; test "$first" = "$PATH"'])
            self.run_cmd([shell, '-c', '. "$HOME/.profile"'])

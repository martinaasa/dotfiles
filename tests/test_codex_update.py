from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CodexUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='codex update ')
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.bin = self.home / 'tools'
        self.bin.mkdir()
        for name in ('bash', 'grep', 'realpath'):
            (self.bin / name).symlink_to(shutil.which(name))
        self.env = dict(HOME=str(self.home), PATH=str(self.bin))
        self.log = self.home / 'calls'

    def program(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o700)

    def update(self, *args):
        return subprocess.run([ROOT / 'bin/codex-update', *args], env=self.env, cwd=self.home,
                              input='unused cron input\n', text=True, capture_output=True, timeout=5)

    def test_native_update_with_a_minimal_path_and_closed_stdin(self):
        self.program(self.home / '.local/bin/codex', '''
case "$1" in
    --help) printf 'Commands:\\n  update  Update Codex\\n' ;;
    update)
        [ "$PWD" = / ] && [ "$CODEX_NON_INTERACTIVE" = 1 ] && [ "$CI" = 1 ] || exit 8
        if [ -t 0 ] || read -r line; then exit 9; fi
        echo update >> "$HOME/calls" ;;
    --version) echo 'codex-cli 1.2.3' ;;
    *) exit 10 ;;
esac''')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('codex-cli 1.2.3', result.stdout)
        self.assertEqual(self.log.read_text().splitlines(), ['update'])

    def test_failed_native_update_propagates_without_switching_installer(self):
        self.program(self.bin / 'codex', '''
case "$1" in
    --help) echo '  update  Update Codex' ;;
    update) exit 23 ;;
    *) exit 99 ;;
esac''')
        self.program(self.bin / 'npm', 'echo unexpected >> "$HOME/calls"')
        self.assertEqual(self.update('--if-installed').returncode, 23)
        self.assertFalse(self.log.exists())

    def test_older_npm_launcher_and_unmanaged_install(self):
        root = self.home / 'npm globals'
        launcher = root / '@openai/codex/bin/codex.js'
        self.program(launcher, '''
case "$1" in
    --help) echo '  exec  Run Codex' ;;
    --version) echo 'codex-cli from npm' ;;
    *) exit 99 ;;
esac''')
        active = self.bin / 'codex'
        active.symlink_to(launcher)
        self.env['NPM_ROOT'] = str(root)
        self.program(self.bin / 'npm', '''
case "$*" in
    'root --global') echo "$NPM_ROOT" ;;
    'install --global @openai/codex@latest') echo "$*" >> "$HOME/calls" ;;
    *) exit 99 ;;
esac''')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ['install --global @openai/codex@latest'])
        active.unlink()
        self.program(active, 'echo "older unmanaged binary"')
        self.assertNotEqual(self.update('--if-installed').returncode, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_cron_locates_the_configured_npm_prefix(self):
        prefix = self.home / 'custom prefix'
        self.env['NPM_PREFIX'] = str(prefix)
        self.program(self.bin / 'npm', '''
[ "$PWD" = / ] && [ "$*" = "prefix --global" ] || exit 9
echo "$NPM_PREFIX"''')
        self.program(prefix / 'bin/codex', '''
case "$1" in
    --help) echo '  update  Update Codex' ;;
    update) echo update >> "$HOME/calls" ;;
    --version) echo 'codex-cli updated' ;;
esac''')
        result = self.update('--if-installed')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ['update'])

    def test_missing_installation_and_invalid_arguments(self):
        self.assertEqual(self.update().returncode, 127)
        self.assertIn('skipping', self.update('--if-installed').stdout)
        self.assertEqual(self.update('--if-installed').returncode, 0)
        self.assertEqual(self.update('unexpected').returncode, 2)

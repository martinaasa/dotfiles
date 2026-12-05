from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SysinfoTests(unittest.TestCase):
    def test_backend_selection_and_public_ip_opt_in(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name in ('bash', 'realpath', 'dirname'):
                (folder / name).symlink_to('/usr/bin/' + name)
            for name in ('fastfetch', 'neofetch', 'curl'):
                program = folder / name
                program.write_text('#!/bin/sh\nprintf "%s %s\\n" "${0##*/}" "$*"\n')
                program.chmod(0o700)
            env = dict(PATH=work, HOME=work)
            def run(*args):
                return subprocess.check_output([ROOT / 'bin/sysinfo', *args], env=env, text=True)
            regular = run()
            self.assertIn('fastfetch --config none', regular)
            self.assertIn(':disk:', regular)
            self.assertNotIn('publicip', regular.lower())
            self.assertNotIn('curl', regular)
            self.assertIn('https://api64.ipify.org', run('--public-ip'))
            (folder / 'fastfetch').unlink()
            self.assertIn('neofetch --config ' + str(ROOT / 'neofetch'), run())

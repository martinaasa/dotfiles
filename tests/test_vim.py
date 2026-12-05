import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VIM = shutil.which('vim')


@unittest.skipUnless(VIM, 'requires Vim')
class VimTests(unittest.TestCase):
    def test_close_and_privileged_write(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            document = base / "meeting's notes.txt"
            document.write_text('saved\n')
            recorder = base / 'sudo'
            recorder.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/arguments"\ncat >/dev/null\n')
            recorder.chmod(0o700)
            env = dict(os.environ, HOME=work, PATH=work + ':' + os.environ['PATH'])
            cmds = base / 'check.vim'
            cmds.write_text(
                "let edited = bufnr('%')\n"
                "call setline(1, 'draft')\n"
                "normal ,bd\n"  # Silent Ex mode takes the default (Cancel).
                "call assert_equal('draft', getline(1))\n"
                "call assert_equal(1, &modified)\n"
                "W\n"
                "write\n"
                "Bclose\n"
                "call assert_false(buflisted(edited))\n"
                "if !empty(v:errors) | cquit | endif\nqa!\n")
            result = subprocess.run([VIM, '-Nu', str(ROOT / 'vimrc'), '-i', 'NONE', '-n', '-es',
                                     str(document), '-S', str(cmds)], cwd=base, env=env,
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((base / 'arguments').read_text().splitlines(), ['tee', '--', str(document)])
            self.assertEqual(document.read_text(), 'draft\n')

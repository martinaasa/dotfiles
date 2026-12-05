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
    def test_project_search_from_a_subdirectory(self):
        for backend in ('vimgrep', 'rg'):
            if backend == 'rg' and not shutil.which('rg'):
                continue
            with self.subTest(backend=backend), tempfile.TemporaryDirectory() as work:
                base = Path(work)
                project = base / "work tree's files"
                subdir = project / 'nested'
                subdir.mkdir(parents=True)
                subprocess.run(['git', 'init', '-q', str(project)], check=True)
                needle = 'quoted [text]|$HOME'
                current = subdir / 'current.txt'
                current.write_text(needle + '\n')
                (project / 'other file.txt').write_text('also ' + needle + '\n')
                programs = base / 'bin'
                programs.mkdir()
                for tool in (('git', 'rg') if backend == 'rg' else ('git',)):
                    (programs / tool).symlink_to(shutil.which(tool))
                env = dict(os.environ, HOME=work, PATH=str(programs), SHELL='/bin/sh')
                script = base / 'check.vim'
                script.write_text(r'''
                    call feedkeys(",gquoted [text]|$HOME\<CR>", 'xt')
                    call assert_equal(2, len(getqflist()))
                    call assert_equal([1, 1], map(getqflist(), 'v:val.valid'))
                    cclose
                    call setreg('z', 'saved register')
                    execute "normal gg0v$gv"
                    call assert_equal(2, len(getqflist()))
                    call assert_equal('saved register', getreg('z'))
                    cclose
                    normal ,n
                    normal ,p
                    ProjectSearch nonexistent-string
                    call assert_equal([], getqflist())
                    call writefile(v:errors, $HOME . '/errors')
                    if !empty(v:errors) | cquit | endif
                    qa!
                ''')
                result = subprocess.run([VIM, '-Nu', str(ROOT / 'vimrc'), '-i', 'NONE', '-n', '-es',
                                         str(current), '-S', str(script)], cwd=subdir, env=env, timeout=15)
                self.assertEqual(result.returncode, 0, (base / 'errors').read_text())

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

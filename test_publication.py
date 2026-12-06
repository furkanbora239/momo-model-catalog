"""Exercise the workflow's trusted staging program without a network remote."""
import hashlib
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().with_name('stage_release.py')


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name); self.tree = root/'work'; self.out = root/'artifact'
        self.notice = root/'notice'; self.notice.write_bytes(b'fixture notice\n')
        (self.out/'snapshots').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'data', root/'bare'], check=True)
        subprocess.run(['git', '-C', root/'bare', 'worktree', 'add', '-q', '--orphan', '-b', 'fixture', self.tree], check=True)
        self.git('config', 'user.name', 'Fixture'); self.git('config', 'user.email', 'fixture@example.invalid')
        self.fixture(b'first')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.tree)

    def fixture(self, data):
        self.path = 'snapshots/'+hashlib.sha256(data).hexdigest()+'.json'
        (self.out/self.path).write_bytes(data)
        (self.out/'manifest.json').write_text(self.path+'\n')

    def stage(self, failure=None):
        r = subprocess.run([sys.executable, '-I', SCRIPT, self.out, self.notice, self.path],
                           cwd=self.tree, capture_output=True, text=True)
        if failure:
            self.assertNotEqual(r.returncode, 0); self.assertIn(failure, r.stderr)
        else: self.assertEqual(r.returncode, 0, r.stderr)

    def test_wrong_types_before_copy(self):
        for name in ('snapshots', 'manifest.json', 'MODELS-DEV-LICENSE', self.path):
            path = self.tree/name; path.parent.mkdir(exist_ok=True)
            if name == 'snapshots': path.touch()
            else: path.mkdir()
            self.stage('wrong destination type: '+name)
            self.assertFalse(self.git('ls-files')); self.assertEqual(list(path.iterdir()) if path.is_dir() else [], [])
            if path.is_dir(): path.rmdir()
            else: path.unlink()
            path.symlink_to('absent'); self.stage('wrong destination type: '+name); path.unlink()

    def test_git_clean_filter_changes_index_bytes(self):
        for path in ('manifest.json', 'MODELS-DEV-LICENSE', self.path):
            self.git('read-tree', '--empty')
            (self.tree/'.gitattributes').write_text(path+' filter=fixture\n')
            self.git('config', 'filter.fixture.clean', 'tr a-z A-Z')
            self.stage('staged entry mismatch: '+path)

    def test_repeat_and_history(self):
        self.stage(); self.git('commit', '-qm', 'first'); first = self.path
        self.stage(); self.assertFalse(self.git('diff', '--cached', '--name-only'))
        self.fixture(b'second'); self.stage(); self.git('commit', '-qm', 'second')
        for path, data in [(first, b'first'), (self.path, b'second'), ('manifest.json', (self.path+'\n').encode()),
                           ('MODELS-DEV-LICENSE', self.notice.read_bytes())]:
            self.assertEqual(self.git('show', 'HEAD:'+path), data)
            self.assertTrue(self.git('ls-tree', 'HEAD', path).startswith(b'100644 blob '))

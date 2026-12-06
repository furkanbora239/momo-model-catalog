"""Stage a verified artifact on the data branch; never commit or push here."""
import os
import re
import stat
import subprocess
import sys
from pathlib import Path


def git(*args, data=None):
    return subprocess.check_output(['git', *args], input=data)


def stage(out, notice, addressed):
    if not re.fullmatch(r'snapshots/[0-9a-f]{64}\.json', addressed):
        raise ValueError('invalid snapshot path')
    sources = {'manifest.json': out/'manifest.json', addressed: out/addressed,
               'MODELS-DEV-LICENSE': notice}
    if git('diff', '--cached', '--name-only', '-z'):
        raise ValueError('unexpected staged changes')
    for path in ['snapshots', *sources]:
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            continue
        if not (stat.S_ISDIR(mode) if path == 'snapshots' else stat.S_ISREG(mode)):
            raise ValueError('wrong destination type: ' + path)
    if Path(addressed).exists() and Path(addressed).read_bytes() != sources[addressed].read_bytes():
        raise ValueError('existing addressed bytes differ')
    Path('snapshots').mkdir(exist_ok=True)
    expected = {}
    for path, src in sources.items():
        data = src.read_bytes()
        expected[path] = git('hash-object', '--stdin', data=data).strip()
        Path(path).write_bytes(data)
        os.chmod(path, 0o644)
    git('add', '--', *sources)
    for path, oid in expected.items():
        if git('ls-files', '--stage', '-z', '--', path) != b'100644 '+oid+b' 0\t'+path.encode()+b'\0':
            raise ValueError('staged entry mismatch: ' + path)
    changed = git('diff', '--cached', '--name-only', '--no-renames', '-z').split(b'\0')[:-1]
    if not set(changed) <= {os.fsencode(p) for p in sources}:
        raise ValueError('unexpected staged paths')


if __name__ == '__main__':
    stage(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])

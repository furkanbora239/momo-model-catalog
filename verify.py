"""Verify boundary before copying files into public git history."""
import hashlib
import json
import re
import sys
from pathlib import Path


def verify(root):
    mf = root/'manifest.json'
    if mf.is_symlink() or mf.stat().st_size > 1024:
        raise ValueError('manifest size/type')
    m = json.loads(mf.read_bytes())
    if set(m) != {'bytes','path','schemaVersion','sha256','asOf'} or type(m['schemaVersion']) != int or m['schemaVersion'] != 1 or not re.fullmatch('[0-9a-f]{64}', m['sha256']) or m['path'] != f"snapshots/{m['sha256']}.json":
        raise ValueError('manifest schema/path')
    file = root/m['path']
    if file.is_symlink() or file.parent.is_symlink() or not 0 < file.stat().st_size == m['bytes'] < 5<<20:
        raise ValueError('snapshot size/type')
    b = file.read_bytes()
    if hashlib.sha256(b).hexdigest() != m['sha256']:
        raise ValueError('digest mismatch')
    s = json.loads(b)
    if s['asOf'] != m['asOf'] or s['schemaVersion'] != 1 or set(s) != {'asOf','schemaVersion','offers','releases','runs','sources','aliases','registry'}:
        raise ValueError('snapshot header')
    return m['path']


if __name__ == '__main__':
    print(verify(Path(sys.argv[1])))

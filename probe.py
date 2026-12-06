"""Exercise the real pipeline twice and reject corruption; inputs are read-only."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from produce import build, encoded, publish
from verify import verify


def probe(root):
    s = build(root)
    assert encoded(s) == encoded(build(root))
    ids = {r['releaseID'] for r in s['releases']}
    assert len({(o['providerID'],o['modelID']) for o in s['offers']}) == len(s['offers'])
    assert all(r['releaseID'] in ids|{None} for r in s['offers']+s['runs'])
    assert {r['sourceID'] for r in s['runs']} == {'livebench','arena'}  # changed revisions may have no reviewed aliases
    assert any(r['releaseID'] is None for r in s['offers'])
    assert all(set(o)=={'sourceID','providerID','modelID','releaseID','inputUSDPerMillion','outputUSDPerMillion'} for o in s['offers'])
    with TemporaryDirectory() as d:
        out = Path(d)
        publish(s,out)
        f = out/verify(out)
        f.write_bytes(f.read_bytes()[:-1]+b'!')
        try:
            verify(out)
        except ValueError:
            pass
        else:
            raise AssertionError('corruption accepted')
        m = json.loads((out/'manifest.json').read_bytes())
        m['path'] = '../elsewhere'
        (out/'manifest.json').write_bytes(encoded(m))
        try:
            verify(out)
        except ValueError:
            pass
        else:
            raise AssertionError('traversal accepted')
    print({k:len(s[k]) for k in ('offers','releases','runs','aliases')})


if __name__ == '__main__':
    probe(Path(sys.argv[1]))

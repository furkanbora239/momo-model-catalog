"""Anonymous HTTPS acquisition. Validate and pin DNS independently for every hop."""
import datetime as dt
import hashlib
import ipaddress
import json
import re
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

MODELS = 'https://codeload.github.com/anomalyco/models.dev/tar.gz/'
LIVE = 'https://livebench.ai/data/20261106/table.csv'
SCRIPT = 'https://livebench.ai/static/js/main.c4466d1c.js'
TERMS = 'https://raw.githubusercontent.com/LiveBench/LiveBench/f292e1ba9e49343f851169a7e9a490b9ed4948ee/README.md'
ARENA = 'https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset'
API = 'https://huggingface.co/api/datasets/lmarena-ai/leaderboard-dataset'
LOCK = json.loads(Path(__file__).with_name('arena-lock.json').read_bytes())
PARQUET = ARENA+'/resolve/'+LOCK['revision']+'/'+LOCK['path']
REF = 'https://api.github.com/repos/anomalyco/models.dev/git/ref/heads/production'
HOSTS = {'api.github.com','huggingface.co','us.aws.cdn.hf.co','raw.githubusercontent.com','codeload.github.com','livebench.ai'}


def target(url):
    u = urlsplit(url)
    if u.scheme != 'https' or u.netloc not in HOSTS or any(ord(c)<33 or c=='\\' for c in url):
        raise ValueError('unreviewed destination')
    ips = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)]
    if not ips or not all(ip.is_global and not ip.is_multicast and not ip.is_reserved for ip in ips):
        raise ValueError('non-public destination')
    return u.hostname, str(ips[0])


def fetch(url, path, limit):
    original = url
    for hop in range(2):
        host, ip = target(url)
        address = '['+ip+']' if ':' in ip else ip
        p = subprocess.run(['/usr/bin/curl','-q','-g','-fsS','--noproxy','*','--proto','=https','--max-time','60',
            '--resolve',host+':443:'+address,'--max-filesize',str(limit),'-o',str(path),'-w','%{http_code}\n%{redirect_url}',url],
            capture_output=True,check=True,env={'PATH':'/usr/bin:/bin'})
        status, loc = p.stdout.decode().split('\n',1)
        if status=='200' and 0<path.stat().st_size<=limit:
            return
        # Only the reviewed raw parquet may use one signed Xet redirect.
        if not (hop == 0 and original == PARQUET and status == '302'
                and loc.partition('?')[0] == LOCK['cdn'] and '#' not in loc):
            break
        url = loc
    raise ValueError('unexpected HTTP response')


def arena_metadata(root):
    m = json.loads((root/'metadata').read_bytes())
    if (m['id'], m['sha'], m['cardData']['license']) != ('lmarena-ai/leaderboard-dataset', LOCK['revision'], 'cc-by-4.0'):
        raise ValueError('Arena identity/revision/terms')
    entries = [r for r in m['siblings'] if r['rfilename'] == LOCK['path']]
    if len(entries) != 1:
        raise ValueError('Arena raw path absent or ambiguous')
    r = entries[0]; lfs = r['lfs']
    if (r['size'], lfs['size'], lfs['sha256']) != (LOCK['size'], LOCK['size'], LOCK['sha256']):
        raise ValueError('Arena revision tree mismatch')
    return m


def check_arena(root):
    meta = arena_metadata(root)
    file = root/'arena'
    if file.stat().st_size != LOCK['size'] or hashlib.sha256(file.read_bytes()).hexdigest() != LOCK['sha256']:
        raise ValueError('Arena LFS bytes mismatch')
    return meta


def models_revision(root):
    ref = json.loads((root/'models-ref').read_bytes())
    obj = ref['object']
    if ref['ref'] != 'refs/heads/production' or obj['type'] != 'commit' or not re.fullmatch('[0-9a-f]{40}', obj['sha']):
        raise ValueError('models.dev production ref')
    return obj['sha']


def acquire(root):
    root.mkdir(exist_ok=False)
    fetch(API+'/revision/'+LOCK['revision']+'?blobs=true',root/'metadata',1<<20)
    arena_metadata(root)
    fetch(PARQUET,root/'arena',8<<20)
    check_arena(root)
    fetch(REF,root/'models-ref',1<<20)
    for url,name,size in [(TERMS,'terms',1<<20),(SCRIPT,'script',1<<20),(LIVE,'livebench',1<<20),(MODELS+models_revision(root),'models.dev',12<<20)]:
        fetch(url,root/name,size)
    (root/'observation').write_text(dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))


if __name__=='__main__': acquire(Path(sys.argv[1]))

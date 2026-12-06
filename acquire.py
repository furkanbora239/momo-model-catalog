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
REF = 'https://github.com/anomalyco/models.dev.git/info/refs?service=git-upload-pack'
HOSTS = {'github.com','huggingface.co','us.aws.cdn.hf.co','raw.githubusercontent.com','codeload.github.com','livebench.ai'}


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
            capture_output=True,env={'PATH':'/usr/bin:/bin'})
        if p.returncode: raise ValueError(f'fetch failed for {host}: curl {p.returncode}')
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
    # Git smart-HTTP v0 advertisement, anonymous even on shared CI IPs.
    data=(root/'models-ref').read_bytes()
    header=b'001e# service=git-upload-pack\n0000'
    if not data.startswith(header): raise ValueError('models.dev ref advertisement')
    pos=len(header); matches=[]
    while data[pos:pos+4]!=b'0000':
        prefix=data[pos:pos+4]
        if not re.fullmatch(b'[0-9a-f]{4}',prefix): raise ValueError('invalid pkt-line')
        size=int(prefix,16)
        if size<5 or pos+size>len(data): raise ValueError('invalid pkt-line size')
        m=re.fullmatch(rb'([0-9a-f]{40}) refs/heads/production\n',data[pos+4:pos+size])
        if m: matches.append(m[1].decode())
        pos+=size
    if len(matches)!=1 or pos+4!=len(data): raise ValueError('models.dev production ref')
    return matches[0]


def acquire(root):
    root.mkdir(exist_ok=False)
    fetch(API+'/revision/'+LOCK['revision']+'?blobs=true',root/'metadata',1<<20)
    arena_metadata(root)
    fetch(PARQUET,root/'arena',8<<20)
    check_arena(root)
    fetch(REF,root/'models-ref',4<<20)
    for url,name,size in [(TERMS,'terms',1<<20),(SCRIPT,'script',1<<20),(LIVE,'livebench',1<<20),(MODELS+models_revision(root),'models.dev',12<<20)]:
        fetch(url,root/name,size)
    (root/'observation').write_text(dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))


if __name__=='__main__': acquire(Path(sys.argv[1]))

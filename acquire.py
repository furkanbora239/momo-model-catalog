"""Anonymous HTTPS acquisition. Validate and pin DNS independently for every hop."""
import datetime as dt
import ipaddress
import json
import re
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urljoin

MODELS = 'https://codeload.github.com/anomalyco/models.dev/tar.gz/'
LIVE = 'https://livebench.ai/data/20261106/table.csv'
SCRIPT = 'https://livebench.ai/static/js/main.c4466d1c.js'
TERMS = 'https://raw.githubusercontent.com/LiveBench/LiveBench/f292e1ba9e49343f851169a7e9a490b9ed4948ee/README.md'
ARENA = 'https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset'
API = 'https://huggingface.co/api/datasets/lmarena-ai/leaderboard-dataset'
HOSTS = {'huggingface.co','us.aws.cdn.hf.co','raw.githubusercontent.com','codeload.github.com','livebench.ai'}


def target(url):
    u = urlsplit(url)
    if u.scheme != 'https' or u.netloc not in HOSTS or any(ord(c)<33 or c=='\\' for c in url):
        raise ValueError('unreviewed destination')
    ips = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)]
    if not ips or not all(ip.is_global and not ip.is_multicast and not ip.is_reserved for ip in ips):
        raise ValueError('non-public destination')
    return u.hostname, str(ips[0])


def fetch(url, path, limit):
    allowed={urlsplit(url).hostname}
    if url.startswith(ARENA+"/resolve/"): allowed.add("us.aws.cdn.hf.co")
    for _ in range(5):
        host, ip = target(url)
        if host not in allowed: raise ValueError("cross-source redirect")
        address = '['+ip+']' if ':' in ip else ip
        p = subprocess.run(['/usr/bin/curl','-q','-g','-fsS','--noproxy','*','--proto','=https','--max-time','60',
            '--resolve',host+':443:'+address,'--max-filesize',str(limit),'-o',str(path),'-w','%{http_code}\n%{redirect_url}',url],
            capture_output=True,check=True,env={'PATH':'/usr/bin:/bin'})
        status, loc = p.stdout.decode().split('\n',1)
        if status=='200' and 0<path.stat().st_size<=limit:
            return
        if status not in ('301','302','303','307','308') or not loc:
            break
        url=urljoin(url,loc)
    raise ValueError('unexpected HTTP response')


def acquire(root):
    root.mkdir(exist_ok=False)
    fetch(API,root/'head',1<<20)
    sha=json.loads((root/'head').read_bytes())['sha']
    if not re.fullmatch('[a-f0-9]{40}',sha): raise ValueError('revision')
    fetch(API+'/revision/'+sha,root/'metadata',1<<20)
    m=json.loads((root/'metadata').read_bytes())
    if (m['id'],m['sha'],m['cardData']['license'])!=('lmarena-ai/leaderboard-dataset',sha,'cc-by-4.0'): raise ValueError('Arena identity/terms')
    fetch(ARENA+'/resolve/'+sha+'/text/latest-00000-of-00001.parquet',root/'arena',8<<20)
    for url,name,size in [(TERMS,'terms',1<<20),(SCRIPT,'script',1<<20),(LIVE,'livebench',1<<20),(MODELS+'refs/heads/production','models.dev',12<<20)]:
        fetch(url,root/name,size)
    (root/'observation').write_text(dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))


if __name__=='__main__': acquire(Path(sys.argv[1]))

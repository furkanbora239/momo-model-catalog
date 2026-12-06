"""Fetch only statically named, public data. No models, HTML scraping or credentials."""
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

MODELS = 'https://models.dev/api.json'
LIVE = 'https://livebench.ai/data/20261106/table.csv'
ARENA = 'https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset'


def fetch(url, path, limit):
    subprocess.run(['curl', '-q', '--fail', '--silent', '--show-error', '--location',
                    '--proto', '=https', '--proto-redir', '=https', '--max-redirs', '5',
                    '--max-time', '60', '--max-filesize', str(limit), '-o', str(path), url], check=True)
    if not 0 < path.stat().st_size <= limit:
        raise ValueError('invalid source size')


def acquire(root):
    root.mkdir(exist_ok=False)
    fetch('https://huggingface.co/api/datasets/lmarena-ai/leaderboard-dataset', root/'metadata', 2**20)
    meta = json.loads((root/'metadata').read_bytes())
    if meta['id'] != 'lmarena-ai/leaderboard-dataset' or meta['cardData']['license'] != 'cc-by-4.0' or not re.fullmatch('[0-9a-f]{40}', meta['sha']):
        raise ValueError('unapproved Arena source/license')
    fetch(ARENA+'/resolve/'+meta['sha']+'/text/latest-00000-of-00001.parquet', root/'arena', 8<<20)
    fetch(LIVE, root/'livebench', 1<<20)
    fetch(MODELS, root/'models.dev', 24<<20)
    (root/'observation').write_text(dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:00:00Z'))


if __name__ == '__main__':
    acquire(Path(sys.argv[1]))

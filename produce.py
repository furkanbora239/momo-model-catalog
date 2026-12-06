"""Pure projection of bounded public inputs into a canonical v1 snapshot."""
import csv
import datetime as dt
import hashlib
import json
import math
import re
import sys
from pathlib import Path
import pyarrow.parquet as pq
from acquire import ARENA, LIVE, MODELS

HERE = Path(__file__).resolve().parent
CC = 'https://creativecommons.org/licenses/by/4.0/'
SUITES = ('long_agentic', 'reasoning', 'coding', 'browser', 'data_analysis', 'research', 'design')
CATEGORIES = ('overall', 'coding', 'math', 'multi_turn', 'instruction_following')


def encoded(x):
    return (json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode()


def digest(b):
    return hashlib.sha256(b).hexdigest()


def ident(s):
    return isinstance(s, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,179}', s) is not None


def number(n):
    return n if type(n) in (int, float) and math.isfinite(n) and n >= 0 else None


def build(root):
    stamp = (root/'observation').read_text()
    dt.datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ')
    sha = json.loads((root/'metadata').read_bytes())['sha']
    if not re.fullmatch('[a-f0-9]{40}', sha):
        raise ValueError('invalid revision')
    def source(id, url, license, attribution, asOf):
        return dict(id=id, url=url, license=license, attribution=attribution, asOf=asOf,
                    sha256=digest((root/id).read_bytes()))
    offers, releases, runs, aliases = [], set(), [], []
    for pid, provider in sorted(json.loads((root/'models.dev').read_bytes()).items()):
        for mid, model in sorted(provider['models'].items()):
            if not ident(pid) or not ident(mid) or model.get('id') != mid:
                continue
            rid = model.get('canonical_model_id')
            # Publisher's exact key AND matching model component. No family, rolling
            # aliases, provider-prefix stripping of version/config suffixes, or guesses.
            if not ident(rid) or '/' not in rid or mid not in (rid, rid.split('/', 1)[1]):
                rid = None
            if rid:
                releases.add(rid)
            price = model.get('cost') or {}
            offers.append(dict(providerID=pid, modelID=mid, releaseID=rid, sourceID='models.dev',
                               inputUSDPerMillion=number(price.get('input')), outputUSDPerMillion=number(price.get('output'))))
    keys = {}
    with (HERE/'aliases.csv').open() as f:
        for row in csv.DictReader(f):
            for src in ('livebench', 'arena'):
                if row[src] and row['releaseID'] in releases:
                    key = (src, row[src])
                    if key in keys:
                        raise ValueError('duplicate alias')
                    keys[key] = row['releaseID']
    def run(src, label, benchmark, version, harness, metric, score, date):
        if not isinstance(label, str) or not re.fullmatch(r'[\w .(),/+:-]{1,150}', label) or number(score) is None:
            return
        runs.append(dict(sourceID=src, label=label, releaseID=keys.get((src, label)), benchmark=benchmark,
                         version=version, harness=harness, metric=metric, score=score, asOf=date))
    lbdate = '2026-11-06T00:00:00Z'
    with (root/'livebench').open() as f:
        for r in csv.DictReader(f):
            for col in SUITES:
                if r[col] not in ('', 'n/a'):
                    score = float(r[col])
                    if not 0 <= score <= 100:
                        raise ValueError('invalid suite score')
                    run('livebench', r['model'], col, 'v2/20261106', 'LiveBench 2.0 / 20261106', 'mean-task-score-0-100', score, lbdate)
    table = pq.ParquetFile(root/'arena')
    if table.metadata.num_rows > 100000 or sum(table.metadata.row_group(i).total_byte_size for i in range(table.num_row_groups)) > 64<<20:
        raise ValueError('oversize arena table')
    for r in table.read(columns=['category','model_name','rating','leaderboard_publish_date']).to_pylist():
        if r['category'] in CATEGORIES:
            date = dt.date.fromisoformat(r['leaderboard_publish_date']).isoformat()
            run('arena', r['model_name'], r['category'], date, 'Arena text / '+r['model_name'], 'Bradley-Terry rating', r['rating'], date+'T00:00:00Z')
    for r in runs:
        if r['releaseID']:
            aliases.append((r['sourceID'], r['label'], r['releaseID']))
    if not all(any(a[0] == src for a in aliases) for src in ('livebench','arena')):
        raise ValueError('missing mapped benchmark family')
    registry = [dict(family=k, status='not-ingested', reason=v) for k,v in {
        'SWE-bench':'No reviewed leaderboard redistribution license and exact agent scaffold mapping.',
        'Terminal-Bench':'Requires separate agent/harness and release-rights review.',
        'Aider Polyglot':'No reviewed versioned result feed and redistribution terms.',
        'Artificial Analysis':'No authorized redistribution feed; do not scrape.',
        'GPQA Diamond':'Private evaluation inputs not distributed; no licensed score feed selected.',
        'MMLU-Pro':'Dataset license alone does not clear third-party leaderboard scores.',
        'HumanEval':'No reviewed common harness and result feed.',
        'MMMU':'No reviewed multimodal result feed.',
        'BFCL':'No reviewed versioned tool-use score feed.'}.items()]
    sources = [source('models.dev', MODELS, 'MIT', 'Copyright (c) 2025 models.dev; see MODELS-DEV-LICENSE', stamp),
               source('livebench', LIVE, CC, 'LiveBench, https://livebench.ai; selected release suite means', lbdate),
               source('arena', ARENA+'/resolve/'+sha+'/text/latest-00000-of-00001.parquet', CC, 'Arena, https://arena.ai; selected published text ratings', max(r['asOf'] for r in runs if r['sourceID']=='arena'))]
    if not 0<len(offers)<20000 or not 0<len(runs)<5000:
        raise ValueError('v1 row limits')
    return dict(schemaVersion=1, asOf=stamp, sources=sources, offers=offers,
                releases=[dict(releaseID=k) for k in sorted(releases)], registry=registry,
                aliases=[dict(sourceID=s,label=l,releaseID=k) for s,l,k in sorted(set(aliases))], runs=sorted(runs,key=encoded))


def publish(snapshot, out):
    b = encoded(snapshot)
    if len(b)>=5<<20:
        raise ValueError('v1 byte limit')
    sha = digest(b)
    path = 'snapshots/'+sha+'.json'
    (out/'snapshots').mkdir(parents=True, exist_ok=True)
    (out/path).write_bytes(b)
    (out/'manifest.json').write_bytes(encoded(dict(schemaVersion=1, path=path, sha256=sha, bytes=len(b), asOf=snapshot['asOf'])))


if __name__ == '__main__':
    publish(build(Path(sys.argv[1])), Path(sys.argv[2]))

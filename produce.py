"""Pure projection of bounded public inputs into a canonical v1 snapshot."""
import tarfile
import tomllib
import subprocess
import csv
import datetime as dt
import hashlib
import json
import math
import re
import sys
from pathlib import Path
import pyarrow.parquet as pq
from acquire import ARENA, LIVE, MODELS, TERMS, SCRIPT, PARQUET, check_arena, REVIEW
from review_inputs import review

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
    parsed=dt.datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ')
    if stamp != parsed.isoformat(timespec='seconds')+'Z': raise ValueError('noncanonical observation time')
    meta = check_arena(root)
    sha = meta['sha']
    if meta['id']!='lmarena-ai/leaderboard-dataset' or meta['cardData']['license']!='cc-by-4.0' or not any(c['config_name']=='text' and {'split':'latest','path':'text/latest-*'} in c['data_files'] for c in meta['cardData']['configs']):
        raise ValueError('Arena identity, split or license')
    def sha256(name): return digest((root/name).read_bytes())
    if sha256('terms') != '6c25d7b686fa5a00ce5562f3f5e3355c36e264949e237a2b7b0035c266d235b7' or sha256('script') != '5a300ff8b1522e71117967741b71b7b6534bbad2069234ff9da35881be198f7e':
        raise ValueError('LiveBench rights or configuration evidence changed')
    for name, expected in REVIEW['hashes'].items():
        if sha256(name)!=expected: raise ValueError('unreviewed source bytes: '+name)
    if review(root)!=REVIEW: raise ValueError('unreviewed source inventory or projection')
    def source(id,url,license,attribution,revision,licenseURL):
        return dict(id=id,url=url,license=license,attribution=attribution,revision=revision,licenseURL=licenseURL,collectedAt=stamp,sha256=sha256(id))
    offers=[]; releases=set(); runs=[]; keys={}; aliases=[]
    # Read data only, never extract files or execute upstream code.
    with tarfile.open(root/'models.dev','r|gz') as tar:
        rev=tar.pax_headers.get('comment','')
        if rev != REVIEW['modelsRevision']: raise ValueError('models.dev archive revision')
        licensed=False; total=0; paths=set()
        for item in tar:
            total+=item.size
            if total>128<<20 or item.name in paths or len(paths)>40000: raise ValueError('archive bounds/duplicates')
            paths.add(item.name)
            if not item.isfile(): continue
            prefix,_,path=item.name.partition('/')
            if prefix!='models.dev-'+rev: raise ValueError('archive identity')
            if path=='LICENSE': licensed=tar.extractfile(item).read()==(HERE/'MODELS-DEV-LICENSE').read_bytes()
            m=re.fullmatch(r'providers/([^/]+)/models/(.+)\.toml',path)
            if not m: continue
            pid,mid=m.groups()
            if not ident(pid) or not ident(mid): continue  # only the representable public ID subset
            model=tomllib.loads(tar.extractfile(item).read().decode())
            if 'id' in model and model['id']!=mid: raise ValueError('model identity')
            cost=model.get('cost',{}).get('text',{})
            def price(k):
                value=cost.get(k,{})
                return number(value.get('price')) if isinstance(value,dict) else None
            rid=pid+'/'+mid if (pid,mid)==('anthropic','claude-opus-4-5-20251101') else None
            if rid: releases.add(rid)
            offers.append(dict(providerID=pid,modelID=mid,releaseID=rid,sourceID='models.dev',inputUSDPerMillion=price('input'),outputUSDPerMillion=price('output')))
        if not licensed: raise ValueError('models.dev MIT license mismatch')
    lbsha=sha256('livebench')
    with (HERE/'aliases.csv').open() as f:
        for row in csv.DictReader(f):
            key=(row['sourceID'],row['sourceRevision'],row['sourceSHA256'],row['label'])
            if key in keys: raise ValueError('duplicate alias')
            keys[key]=row
    arena_digest=sha256('arena')
    def run(src,label,benchmark,version,metric,score,date):
        if not isinstance(label,str) or not 0<len(label)<=150 or not label.isprintable() or number(score) is None: raise ValueError('invalid result')
        revision=sha if src=='arena' else lbsha
        alias=keys.get((src,revision,arena_digest if src=='arena' else lbsha,label)); rid=None
        if alias:
            rid=alias['releaseID']; releases.add(rid)
            if alias not in aliases: aliases.append(alias)
        runs.append(dict(sourceID=src,label=label,releaseID=rid,benchmark=benchmark,version=version,harness=None,metric=metric,score=score,
                         configuration=alias['configuration'] if alias else 'unknown',publicationDate=date,resultDate=None))
    with (root/'livebench').open() as f:
        rows=csv.DictReader(f)
        if rows.fieldnames!=['model',*SUITES]: raise ValueError('unexpected cohort schema')
        for r in rows:
            for col in SUITES:
                if r[col] not in ('', 'n/a'):
                    score = float(r[col])
                    if not 0 <= score <= 100:
                        raise ValueError('invalid suite score')
                    run('livebench', r['model'], col, 'v2/20261106', 'mean-task-score-0-100', score, None)
    table = pq.ParquetFile(root/'arena')
    if table.metadata.num_rows > 100000 or sum(table.metadata.row_group(i).total_byte_size for i in range(table.num_row_groups)) > 64<<20:
        raise ValueError('oversize arena table')
    for r in table.read(columns=['category','model_name','rating','leaderboard_publish_date']).to_pylist():
        if r['category'] in CATEGORIES:
            date = dt.date.fromisoformat(r['leaderboard_publish_date']).isoformat()
            run('arena', r['model_name'], r['category'], sha, 'Bradley-Terry rating', r['rating'], date)
    registry=json.loads((HERE/'registry.json').read_bytes())
    sources=[source('models.dev',MODELS+rev,'MIT','Copyright (c) 2025 models.dev; see MODELS-DEV-LICENSE',rev,'https://github.com/anomalyco/models.dev/blob/'+rev+'/LICENSE'),
             source('livebench',LIVE,CC,'LiveBench, https://livebench.ai; selected published suite means',lbsha,TERMS),
             source('arena',PARQUET,CC,'Arena, https://arena.ai; selected published ratings',sha,ARENA+'/blob/'+sha+'/README.md')]
    sources[1].update(cohort='20261106',configurationCitation=SCRIPT,configurationSHA256=sha256('script'))
    sources[2].update(track='text',split='latest',styleControlled=False)
    if not 0<len(offers)<20000 or not 0<len(runs)<5000:
        raise ValueError('v1 row limits')
    return dict(schemaVersion=1, asOf=stamp, producerRevision=subprocess.check_output(["git","-C",str(HERE),"rev-parse","HEAD"],text=True).strip(), aliasTableSHA256=digest((HERE/"aliases.csv").read_bytes()), sources=sources, offers=sorted(offers,key=lambda o:(o["providerID"],o["modelID"])),
                releases=[dict(releaseID=k) for k in sorted(releases)], registry=registry,
                aliases=sorted(aliases,key=encoded), runs=sorted(runs,key=encoded))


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

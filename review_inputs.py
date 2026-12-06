"""Offline review oracle. Reads public objects, never producer output or producer code."""
import csv
import fnmatch
import hashlib
import json
import re
import sys
import tarfile
import tomllib
from pathlib import Path

import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
MODELS_REV = '51a790d62399b587a27ed21a322532f26bec29ba'
MODEL = re.compile(r'providers/([^/]+)/models/(.+)\.toml')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,179}')
SUITES = ('long_agentic','reasoning','coding','browser','data_analysis','research','design')
CATEGORIES = {'overall','coding','math','multi_turn','instruction_following'}
OPUS = ('anthropic','claude-opus-4-5-20251101')


def need(ok, message):
    if not ok: raise ValueError(message)


def fingerprint(rows):
    b=json.dumps(sorted(rows),separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(b).hexdigest()


def unique(rows, field, value):
    matches=[r for r in rows if r[field]==value]
    need(len(matches)==1,'missing or ambiguous '+str(value))
    return matches[0]


def files(rows):
    """Compare a bijection of paths, not just total bytes or number of shards."""
    result={row[0]:row[1:] for row in rows}
    need(len(result)==len(rows),'duplicate inventory path')
    return result


def scoped_inventory(actual, expected):
    need(files(actual)==files(expected),'scoped object inventory mismatch')


def arena_inventory(meta,lock):
    card=meta['cardData']; config=unique(card['configs'],'config_name','text')
    pat=unique(config['data_files'],'split','latest')['path']; need(pat=='text/latest-*','raw split selector')
    info=unique(card['dataset_info'],'config_name','text'); rows=unique(info['splits'],'name','latest')['num_examples']
    selected=[(o['rfilename'],o['size'],o['lfs']['size'],o['lfs']['sha256']) for o in meta['siblings'] if fnmatch.fnmatchcase(o['rfilename'],pat)]
    scoped_inventory(selected,[(lock['path'],lock['size'],lock['size'],lock['sha256'])]); return rows


def review(root):
    lock=json.loads((HERE/'arena-lock.json').read_bytes()); tree=json.loads((root/'model-tree').read_bytes())
    need(tree['sha']==MODELS_REV and tree['truncated'] is False,'incomplete Git tree')
    expected=[(e['path'],e['sha'],e['size']) for e in tree['tree'] if (MODEL.fullmatch(e['path']) or e['path']=='LICENSE') and e['mode']=='100644' and e['type']=='blob']
    offers=[]; observed=[]; total=0
    with tarfile.open(root/'models.dev','r|gz') as archive:
        need(archive.pax_headers.get('comment')==MODELS_REV,'wrong archive revision')
        for n,obj in enumerate(archive):
            total+=obj.size; need(n<40000 and total<=128<<20,'archive bounds')
            prefix,_,path=obj.name.partition('/'); need(prefix=='models.dev-'+MODELS_REV,'archive prefix')
            match=MODEL.fullmatch(path)
            if not obj.isfile() or not (match or path=='LICENSE'): continue
            b=archive.extractfile(obj).read(); oid=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
            observed.append((path,oid,len(b)))
            if not match: continue
            p,m=match.groups()
            if not (ID.fullmatch(p) and ID.fullmatch(m)): continue
            cost=tomllib.loads(b.decode()).get('cost',{}).get('text',{})
            def price(key):
                v=cost.get(key); v=v.get('price') if isinstance(v,dict) else None
                return v if type(v) in (float,int) and v>=0 else None
            offers.append([p,m,'/'.join(OPUS) if (p,m)==OPUS else None,price('input'),price('output')])
    scoped_inventory(observed,expected)
    unique([{'id':(o[0],o[1])} for o in offers],'id',OPUS)
    with (HERE/'aliases.csv').open() as f: aliases=list(csv.DictReader(f))
    hashes={s:hashlib.sha256((root/s).read_bytes()).hexdigest() for s in ('arena','livebench','models.dev','categories','breakdown')}
    runs=[]; seen=set(); used=set()
    def result(source,label,suite,date,score):
        key=(source,label,suite); need(key not in seen,'ambiguous result'); seen.add(key)
        revision=lock['revision'] if source=='arena' else hashes[source]
        matches=[a for a in aliases if (a['sourceID'],a['sourceRevision'],a['sourceSHA256'],a['label'])==(source,revision,hashes[source],label)]
        need(len(matches)<=1,'ambiguous alias'); a=matches[0] if matches else None
        if a: used.add((source,label))
        runs.append([source,label,suite,date,score,a['releaseID'] if a else None,a['configuration'] if a else 'unknown'])
    cats=json.loads((root/'categories').read_bytes()); breakdown=json.loads((root/'breakdown').read_bytes())
    with (root/'livebench').open() as f:
        reader=csv.DictReader(f); need(reader.fieldnames==['model',*SUITES],'unexpected table columns'); rows=list(reader)
    need({s for c in breakdown for s in cats[c]}==set(SUITES),'cohort suites')
    for c in breakdown:
        suite,=cats[c]; models=breakdown[c]['models']; labels=[r['model'] for r in rows if r[suite] not in ('','n/a')]
        need(sorted(labels)==sorted(models),'cohort result inventory')
        for r in rows:
            if r['model'] in models: result('livebench',r['model'],suite,None,float(r[suite]))
    n=arena_inventory(json.loads((root/'metadata').read_bytes()),lock); parquet=pq.ParquetFile(root/'arena')
    need(n==parquet.metadata.num_rows==11320,'Arena split cardinality')
    for r in parquet.read(columns=['category','model_name','rating','leaderboard_publish_date']).to_pylist():
        if r['category'] in CATEGORIES: result('arena',r['model_name'],r['category'],r['leaderboard_publish_date'],r['rating'])
    need(len(used)==len(aliases),'missing reviewed label')
    return dict(modelsRevision=MODELS_REV,hashes=hashes,treeSHA256=fingerprint(expected),objects=len(expected),offers=len(offers),offersSHA256=fingerprint(offers),runs=len(runs),runsSHA256=fingerprint(runs))


if __name__=='__main__': print(json.dumps(review(Path(sys.argv[1])),indent=2,sort_keys=True))

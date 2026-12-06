"""Independent stdlib-only allowlist for the privileged publication job."""
import csv
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
CC='https://creativecommons.org/licenses/by/4.0/'
HF='https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset'
RAW='https://raw.githubusercontent.com/LiveBench/LiveBench/f292e1ba9e49343f851169a7e9a490b9ed4948ee/README.md'
SCRIPT='https://livebench.ai/static/js/main.c4466d1c.js'
SUITES={'long_agentic','reasoning','coding','browser','data_analysis','research','design'}
CATEGORIES={'overall','coding','math','multi_turn','instruction_following'}

def require(ok):
    if not ok: raise ValueError('publication contract violation')

def strict(b):
    def obj(pairs):
        d=dict(pairs); require(len(d)==len(pairs)); return d
    return json.loads(b,object_pairs_hook=obj,parse_constant=lambda _:require(False))

def keys(obj,names): require(isinstance(obj,dict) and set(obj)==set(names.split()))

def index(rows,*fields):
    d={tuple(row[k] for k in fields):row for row in rows}; require(len(d)==len(rows)); return d

def number(n): return type(n) in (int,float) and math.isfinite(n) and n>=0

def ident(k): return isinstance(k,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,179}',k)

def hexstr(k,n): return isinstance(k,str) and re.fullmatch('[0-9a-f]{%d}'%n,k)

def validate(s):
    keys(s,'asOf schemaVersion producerRevision aliasTableSHA256 offers releases runs sources aliases registry')
    require(isinstance(s['asOf'],str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',s['asOf']))
    dt.datetime.strptime(s['asOf'],'%Y-%m-%dT%H:%M:%SZ')
    require(all(isinstance(s[field],list) for field in ('offers','releases','runs','sources','aliases','registry')))
    lock=strict((HERE/'arena-lock.json').read_bytes())
    require(type(s['schemaVersion'])==int and s['schemaVersion']==1)
    require(s['producerRevision']==subprocess.check_output(['git','-C',str(HERE),'rev-parse','HEAD'],text=True).strip())
    require(s['aliasTableSHA256']==hashlib.sha256((HERE/'aliases.csv').read_bytes()).hexdigest())
    reviewed_inputs=strict((HERE/'reviewed.json').read_bytes())
    sources={a['id']:a for a in s['sources']}; require(len(s['sources'])==3 and set(sources)=={'models.dev','livebench','arena'})
    for name,a in sources.items():
        keys(a,'id url license attribution revision licenseURL collectedAt sha256 '+{'livebench':'cohort configurationCitation configurationSHA256','arena':'track split styleControlled','models.dev':''}[name]); rev=a['revision']
        require(a['collectedAt']==s['asOf'] and hexstr(a['sha256'],64))
        require(a['sha256']==reviewed_inputs['hashes'][name])
        if name=='livebench':
            require(rev==a['sha256'] and a['cohort']=='20261106' and a['configurationCitation']==SCRIPT and a['configurationSHA256']=='5a300ff8b1522e71117967741b71b7b6534bbad2069234ff9da35881be198f7e'); expected=('https://livebench.ai/data/20261106/table.csv',CC,RAW,'LiveBench, https://livebench.ai; selected published suite means')
        elif name=='arena':
            require(rev==lock['revision'] and a['sha256']==lock['sha256'] and a['track']=='text' and a['split']=='latest' and a['styleControlled'] is False); expected=(HF+'/resolve/'+rev+'/'+lock['path'],CC,HF+'/blob/'+rev+'/README.md','Arena, https://arena.ai; selected published ratings')
        else:
            require(rev==reviewed_inputs['modelsRevision']); expected=('https://codeload.github.com/anomalyco/models.dev/tar.gz/'+rev,'MIT','https://github.com/anomalyco/models.dev/blob/'+rev+'/LICENSE','Copyright (c) 2025 models.dev; see MODELS-DEV-LICENSE')
        require(tuple(a[k] for k in ('url','license','licenseURL','attribution'))==expected)
    with (HERE/'aliases.csv').open() as f: reviewed=list(csv.DictReader(f))
    aliases=index(s['aliases'],'sourceID','label'); linked=set(); releases=set()
    active={(a['sourceID'],a['label']):a for a in reviewed if
            (a['sourceRevision'],a['sourceSHA256'])==(sources[a['sourceID']]['revision'],sources[a['sourceID']]['sha256'])}
    require(len(active)==len(reviewed) and active==aliases)
    require(0<len(s['offers'])<20000 and 0<len(s['runs'])<5000)
    for (p,m),o in index(s['offers'],'providerID','modelID').items():
        keys(o,'providerID modelID releaseID sourceID inputUSDPerMillion outputUSDPerMillion');require(ident(p) and ident(m) and o['sourceID']=='models.dev'); rid=o['releaseID']
        if rid is not None:
            require((p,m)==('anthropic','claude-opus-4-5-20251101') and rid==p+'/'+m);releases.add(rid)
        require(all(o[k] is None or number(o[k]) for k in ('inputUSDPerMillion','outputUSDPerMillion')))
    families=set()
    for (src,label,bench),r in index(s['runs'],'sourceID','label','benchmark').items():
        keys(r,'sourceID label releaseID benchmark version harness metric score configuration publicationDate resultDate'); families.add(src)
        require(isinstance(label,str) and label.isprintable() and 0<len(label)<=150 and r['resultDate'] is None and r['harness'] is None and number(r['score']))
        alias=active.get((src,label));require((r['releaseID'],r['configuration'])==((alias['releaseID'],alias['configuration']) if alias else (None,'unknown')))
        if alias: linked.add((src,label));releases.add(alias['releaseID'])
        if src=='livebench':require(bench in SUITES and r['version']=='v2/20261106' and r['publicationDate'] is None and r['score']<=100 and r['metric']=='mean-task-score-0-100')
        else:require(src=='arena' and bench in CATEGORIES and r['version']==sources[src]['revision'] and r['metric']=='Bradley-Terry rating' and dt.date.fromisoformat(r['publicationDate']).isoformat()==r['publicationDate']<=s['asOf'][:10])
    require(families=={'arena','livebench'} and linked==set(aliases) and s['releases']==[{'releaseID':k} for k in sorted(releases)])
    # Bind the projected facts too: a rewritten snapshot could keep the raw source
    # digest but substitute style-controlled scores, or drop a row entirely.
    rows=sorted([r['label'],r['benchmark'],r['publicationDate'],r['score']] for r in s['runs'] if r['sourceID']=='arena')
    require(hashlib.sha256(json.dumps(rows,separators=(',',':'),allow_nan=False).encode()).hexdigest()==lock['projectedRowsSHA256'])
    # The offline review oracle derives these tuples from public input objects,
    # not from a snapshot. All remaining fields have exact contracts above.
    for name,fields in [('offers','providerID modelID releaseID inputUSDPerMillion outputUSDPerMillion'),
                        ('runs','sourceID label benchmark publicationDate score releaseID configuration')]:
        projection=sorted([row[k] for k in fields.split()] for row in s[name])
        require(len(projection)==reviewed_inputs[name] and hashlib.sha256(json.dumps(projection,separators=(',',':'),allow_nan=False).encode()).hexdigest()==reviewed_inputs[name+'SHA256'])
    require(s['registry']==json.loads((HERE/'registry.json').read_bytes()))

def verify(root):
    require(not root.is_symlink() and {p.name for p in root.iterdir()}=={'manifest.json','snapshots'})
    mf=root/'manifest.json';require(not mf.is_symlink() and mf.is_file() and mf.stat().st_size<=1024)
    m=strict(mf.read_bytes());keys(m,'bytes path schemaVersion sha256 asOf');require(type(m['schemaVersion'])==int and m['schemaVersion']==1 and hexstr(m['sha256'],64) and m['path']==f"snapshots/{m['sha256']}.json")
    f=root/m['path'];require(not f.is_symlink() and not f.parent.is_symlink() and f.is_file() and type(m['bytes'])==int and 0<f.stat().st_size==m['bytes']<5<<20)
    require({p.name for p in f.parent.iterdir()}=={f.name})
    b=f.read_bytes();require(hashlib.sha256(b).hexdigest()==m['sha256']);s=strict(b);require(s['asOf']==m['asOf']);validate(s);return m['path']

if __name__=='__main__': print(verify(Path(sys.argv[1])))

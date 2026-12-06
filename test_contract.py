"""Negative tests against the real capture; no evaluator or account involved."""
import copy
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
from types import SimpleNamespace
from acquire import target, fetch, PARQUET, LOCK, LIVE
from produce import build, encoded, publish
from verify import strict, validate, verify

class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s=build(Path(os.environ['INPUTS']))

    def reject(self,change):
        data=copy.deepcopy(self.s); change(data)
        with self.assertRaises(ValueError): validate(data)

    def reject_rehashed(self,change):
        data=copy.deepcopy(self.s); change(data)
        with TemporaryDirectory() as d:
            root=Path(d);publish(data,root)
            with self.assertRaises(ValueError): verify(root)

    def test_reviewed_raw_only(self):
        style_hash='0c9f3493c24ed4b486cb09d67c0b2abf1b5c64ee36597a898d61fa2c10c8f06b'
        def styled(s):
            # Real same-revision text_style_control/latest Opus score.
            next(r for r in s['runs'] if r['sourceID']=='arena' and r['label']=='Claude Opus 4.5 (High, 32K, 20251101)' and r['benchmark']=='overall')['score']=1473.492557279481
        self.reject_rehashed(styled)
        self.reject_rehashed(lambda s:s['sources'][2].update(sha256=style_hash))
        def fake(s):
            a=s['sources'][2];rev='f'*40
            for k in ('url','licenseURL'): a[k]=a[k].replace(a['revision'],rev)
            a['revision']=rev
            for r in s['runs']:
                if r['sourceID']=='arena': r['version']=rev
        self.reject_rehashed(fake)

    def test_required_alias_and_timestamp(self):
        def suppress(s):
            a=next(a for a in s['aliases'] if a['sourceID']=='arena');s['aliases'].remove(a)
            for r in s['runs']:
                if (r['sourceID'],r['label'])==(a['sourceID'],a['label']):r.update(configuration='unknown',releaseID=None)
        self.reject_rehashed(suppress)
        self.reject_rehashed(lambda s:s.update(aliases={}))
        def bad_time(s):
            s['asOf']='2026-12-6T00:00:00Z'
            for a in s['sources']:a['collectedAt']=s['asOf']
        self.reject_rehashed(bad_time)

    def test_offline_raw_lock(self):
        inputs=Path(os.environ['INPUTS'])
        with TemporaryDirectory() as d:
            root=Path(d);m=json.loads((inputs/'metadata').read_bytes());(root/'metadata').write_text(json.dumps(m))
            sample=os.environ.get('STYLE_PARQUET')
            if not sample and os.environ.get('FETCH_STYLE_FIXTURE')=='1':
                # Test-only sibling; never admitted by producer acquisition.
                sample=root/'style-fixture'
                url=PARQUET.replace('/text/','/text_style_control/')
                cdn='https://us.aws.cdn.hf.co/xet-bridge-us/69cec888d6ad2ec885b60a97/c8eec6021edaf8f1637e2c63ed1a214afedbda380132a02d5f5a3d4422cb00d2'
                with patch('acquire.PARQUET',url),patch.dict(LOCK,cdn=cdn):
                    fetch(url,sample,638260)
            if sample:
                import hashlib
                data=Path(sample).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),'0c9f3493c24ed4b486cb09d67c0b2abf1b5c64ee36597a898d61fa2c10c8f06b')
                (root/'arena').write_bytes(data)
            else:
                (root/'arena').write_bytes(b'X'*LOCK['size'])
            (root/'observation').write_bytes((inputs/'observation').read_bytes())
            with self.assertRaisesRegex(ValueError,'LFS bytes'):build(root)
            (root/'arena').write_bytes((inputs/'arena').read_bytes());m['sha']='f'*40
            (root/'metadata').write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'identity/revision'):build(root)
            m['sha']=LOCK['revision'];next(e for e in m['siblings'] if e['rfilename']==LOCK['path'])['lfs']['size']+=1
            (root/'metadata').write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'tree mismatch'):build(root)

    def test_redirects(self):
        for src,dest in [(LIVE,LIVE+'2'),(PARQUET,PARQUET.replace('/text/','/text_style_control/')),
                         (PARQUET,LOCK['cdn']+'0?signature=test'),(LIVE,LOCK['cdn'])]:
            with patch('acquire.target',return_value=('livebench.ai','1.1.1.1')),patch('acquire.subprocess.run',return_value=SimpleNamespace(stdout=('302\n'+dest).encode(),returncode=0)) as call:
                with self.assertRaises(ValueError):fetch(src,Path('unused'),1024)
                self.assertEqual(call.call_count,1)

    def test_identity(self):
        self.reject(lambda s:s['offers'][0].update(providerID='../ x'))
        self.reject(lambda s:s['sources'][2].update(licenseURL='https://huggingface.co/unrelated'))

    def test_duplicate(self):
        with self.assertRaises(ValueError): strict(b'{"id":1,"id":2}')
        self.reject(lambda s:s['offers'].append(s['offers'][0]))
        self.reject(lambda s:s['runs'].append(s['runs'][0]))

    def test_score(self):
        for value in (101,-1,True,float('nan')):
            self.reject(lambda s:next(r for r in s['runs'] if r['sourceID']=='livebench').update(score=value))

    def test_join(self):
        self.reject(lambda s:next(r for r in s['runs'] if r['sourceID']=='livebench').update(resultDate='2026-11-06'))
        self.reject(lambda s:next(r for r in s['runs'] if r['sourceID']=='arena').update(harness='invented'))
        self.reject(lambda s:s['runs'][0].update(configuration='default'))
        self.reject(lambda s:s['aliases'].append(dict(sourceID='arena',label='unreviewed',sourceRevision='0'*40)))
        self.reject(lambda s:s['offers'][0].update(releaseID='anthropic/claude-opus-4-5-20251101',modelID='latest'))

    def test_manifest(self):
        with TemporaryDirectory() as d:
            root=Path(d);publish(self.s,root);mf=root/'manifest.json';m=strict(mf.read_bytes());m['asOf']='2001-01-01T00:00:00Z';mf.write_bytes(encoded(m))
            with self.assertRaises(ValueError):verify(root)

    def test_destinations(self):
        for url in ('http://livebench.ai','https://other.example','https://livebench.ai@localhost'):
            with self.assertRaises(ValueError):target(url)
        with patch('socket.getaddrinfo',return_value=[(0,0,0,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):target('https://livebench.ai')

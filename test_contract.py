"""Negative tests against the real capture; no evaluator or account involved."""
import copy
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from acquire import target
from produce import build, encoded, publish
from verify import strict, validate, verify

class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s=build(Path(os.environ['INPUTS']))

    def reject(self,change):
        data=copy.deepcopy(self.s); change(data)
        with self.assertRaises(ValueError): validate(data)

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

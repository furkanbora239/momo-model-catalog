"""Use public captures for distinct input and output boundary checks."""
import copy
import hashlib
import io
import json
import os
import shutil
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from acquire import LOCK, REVIEW
from produce import build, publish
from review_inputs import arena_inventory, review, scoped_inventory
from verify import verify


class Inventory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs=Path(os.environ['INPUTS']); cls.original=build(cls.inputs)

    def test_authentic_projection_and_exact_artifact_set(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp); publish(self.original,out); verify(out)
            for extra in (out/'unexpected.json',out/'snapshots'/'.unlisted'):
                extra.touch()
                with self.assertRaises(ValueError): verify(out)
                extra.unlink()

    def test_archive_same_revision_price_edit(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); name='models.dev'; changed=0
            for p in self.inputs.iterdir():
                if p.name!=name: shutil.copyfile(p,root/p.name)
            with tarfile.open(self.inputs/name) as old, tarfile.open(root/name,'w:gz',pax_headers=old.pax_headers) as new:
                for item in old:
                    data=old.extractfile(item) if item.isfile() else None
                    if item.name.endswith('/providers/302ai/models/MiniMax-M1.toml'):
                        b=data.read(); self.assertEqual(b.count(b'price = 0.132\n'),1)
                        edited=b.replace(b'price = 0.132\n',b'price = 0.142\n')
                        data=io.BytesIO(edited); changed+=1
                    new.addfile(item,data)
            self.assertEqual(changed,1)
            with self.assertRaisesRegex(ValueError,'unreviewed source bytes'): build(root)
            with self.assertRaisesRegex(ValueError,'object inventory mismatch'): review(root)

            # Pair the altered archive with a matching blob in the public tree.
            # Agreement between those two inputs alone is not a trust anchor.
            tree=json.loads((root/'model-tree').read_bytes())
            entry,=[e for e in tree['tree'] if e['path']=='providers/302ai/models/MiniMax-M1.toml']
            entry['sha']=hashlib.sha1(b'blob '+str(len(edited)).encode()+b'\0'+edited).hexdigest()
            (root/'model-tree').write_text(json.dumps(tree))
            candidate=review(root)
            for field in ('treeSHA256','offersSHA256'):
                self.assertNotEqual(candidate[field],REVIEW[field])
            with self.assertRaisesRegex(ValueError,'unreviewed source bytes'): build(root)

    def test_missing_label_against_unchanged_cohort_inventory(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for p in self.inputs.iterdir(): shutil.copyfile(p,root/p.name)
            table=root/'livebench'; rows=table.read_bytes().splitlines(keepends=True)
            omitted=[r for r in rows if r.startswith(b'claude-fable-5.1,')]
            self.assertEqual(len(omitted),1)
            table.write_bytes(b''.join(r for r in rows if r not in omitted))
            with self.assertRaisesRegex(ValueError,'cohort result inventory'): review(root)
            with self.assertRaisesRegex(ValueError,'unreviewed source bytes'): build(root)

    def test_equal_size_duplicate_and_unlisted_shard(self):
        # Two synthetic objects exercise the actual comparator even though the
        # current raw text/latest split has only one shard.
        a=('latest-00000',40,'a'); b=('latest-00001',40,'b')
        for observed in ([a,a],[a,(b[0],a[1],a[2])]):
            with self.assertRaises(ValueError): scoped_inventory(observed,[a,b])
        meta=json.loads((self.inputs/'metadata').read_bytes()); row=next(r for r in meta['siblings'] if r['rfilename']==LOCK['path'])
        meta['siblings'].append(dict(row,rfilename='text/latest-another.parquet'))
        with self.assertRaises(ValueError): arena_inventory(meta,LOCK)

    def test_expected_unique_split_zero_multiple(self):
        for count in (0,2):
            meta=json.loads((self.inputs/'metadata').read_bytes()); infos=meta['cardData']['dataset_info']; text=next(r for r in infos if r['config_name']=='text'); infos.remove(text); infos.extend([text]*count)
            with self.assertRaisesRegex(ValueError,'missing or ambiguous text'): arena_inventory(meta,LOCK)

    def reject_snapshot(self,change):
        s=copy.deepcopy(self.original); change(s)
        with TemporaryDirectory() as tmp:
            out=Path(tmp); publish(s,out)
            with self.assertRaises(ValueError): verify(out)

    def test_omitted_rows_and_forged_prices(self):
        def drop(s):
            linked=[r for r in s['runs'] if r['sourceID']=='livebench' and r['releaseID'] is not None]
            self.assertEqual(len(linked),7); s['runs']=[r for r in s['runs'] if r not in linked[1:]]
        self.reject_snapshot(drop)
        self.reject_snapshot(lambda s:s['offers'][0].update(inputUSDPerMillion=123456.0))
        self.reject_snapshot(lambda s:s['offers'].pop())
        self.reject_snapshot(lambda s:s['sources'][0].update(sha256='0'*64))

    def test_exact_offer_and_run_joins(self):
        def swap(s):
            a,b=[next(r for r in s['runs'] if r['label']==label and r['benchmark']=='overall') for label in
                 ('Claude Opus 4.5 (20251101)','Claude Opus 4.5 (High, 32K, 20251101)')]
            a['label'],b['label']=b['label'],a['label']
        self.reject_snapshot(swap)
        for count in (0,2):
            def change(s):
                matches=[o for o in s['offers'] if o['releaseID'] is not None]; self.assertEqual(len(matches),1)
                s['offers'].remove(matches[0]); s['offers'].extend(matches*count)
            self.reject_snapshot(change)
        def delink(s): next(o for o in s['offers'] if o['releaseID'] is not None)['releaseID']=None
        self.reject_snapshot(delink)

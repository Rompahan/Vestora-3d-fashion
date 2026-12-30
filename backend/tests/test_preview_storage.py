import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend.app.preview_storage import admit, compact, usage


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.generated = self.root / 'generated'
        self.generated.mkdir()
        self.records = self.root / 'generated_records'
        self.records.mkdir()

    def test_existing_quota_and_duplicates(self):
        paths = [self.generated / ('body_' + k * 32 + '.glb') for k in 'abc']
        for file in paths[:2]:
            file.write_bytes(b'mesh')
        paths[2].write_bytes(b'else')
        with (self.root / 'usage').open('wb') as stream:
            stream.truncate(184678584)
        self.assertFalse(usage(self.root)['full'])
        self.assertTrue(usage(self.root, 1)['full'])
        compact(self.root)
        self.assertTrue(paths[0].samefile(paths[1]))
        self.assertFalse(paths[2].samefile(paths[1]))
        paths[1].unlink()
        self.assertEqual(paths[0].read_bytes(), b'mesh')

    def test_cached_fit_at_limit_requires_model_and_record(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE jobs(id,kind,payload,result,status,created_at)')
        args = self.root, db, 'fit', {'garment_id': 'shirt'}, 0
        self.assertIsNone(admit(*args, 'first'))
        key = 'a' * 32
        db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, 'succeeded', 1)",
                   ('first', 'fit', json.dumps(args[3]), json.dumps({'fit_id': key})))
        model = self.generated / f'garment_{key}.glb'
        record = self.records / f'fit_{key}.json'
        model.write_bytes(b'glb')
        record.write_bytes(b'{}')
        with patch('backend.app.preview_storage.LIMIT', 0):
            self.assertEqual(admit(*args, 'second'), 'first')
            record.unlink()
            with self.assertRaises(HTTPException) as error:
                admit(*args, 'third')
            self.assertEqual(error.exception.status_code, 507)

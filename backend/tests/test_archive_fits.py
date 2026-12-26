import os
import shutil
import tempfile
import unittest
from pathlib import Path

from backend.archive_fits import archived_pairs


class RetentionTest(unittest.TestCase):
    def test_only_old_verified_pairs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "data"
            backup = root.with_name("backup")
            identifier = "a" * 32
            model = root / "generated" / f"garment_{identifier}.glb"
            record = root / "generated_records" / f"fit_{identifier}.json"
            for path in (model, record):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"test")
                os.utime(path, (1, 1))
            self.assertFalse(list(archived_pairs(root, backup, 30)))
            shutil.copytree(root, backup)
            self.assertEqual(list(archived_pairs(root, backup, 30)), [(model, record)])
            record.touch()
            self.assertFalse(list(archived_pairs(root, backup, 30)))
            os.utime(record, (1, 1))
            copy = backup / model.relative_to(root)
            copy.write_bytes(b"diff")
            self.assertFalse(list(archived_pairs(root, backup, 30)))
            copy.unlink()
            os.link(model, copy)
            self.assertFalse(list(archived_pairs(root, backup, 30)))
            with self.assertRaises(ValueError):
                list(archived_pairs(root, root, 30))

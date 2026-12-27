import os
import tempfile
import unittest
from pathlib import Path

from backend.app.storage import clear_abandoned_fits


class CleanupTest(unittest.TestCase):
    def test_only_expired_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "garment_saved.glb"
            saved.touch()
            for name in ["expired1", "unknown1", "symlink1", "current1", "working1"]:
                d = root / ("fitting_" + name)
                d.mkdir()
                p = d / ("saved.glb" if name == "unknown1" else "fitted.glb")
                if name == "symlink1":
                    p.symlink_to(saved)
                else:
                    p.touch()
                    if name != "working1":
                        os.utime(p, (1, 1))
                if name != "current1":
                    os.utime(d, (1, 1))
            (root / "fitting_link0001").symlink_to(root / "fitting_unknown1")
            self.assertEqual(clear_abandoned_fits(root, 180), 1)
            self.assertFalse((root / "fitting_expired1").exists())
            self.assertTrue(saved.exists())
            self.assertEqual(len(list(root.glob("fitting_*"))), 5)

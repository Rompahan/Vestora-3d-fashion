"""Exercise the Blender BVH implementation, including a known crossing."""

import subprocess
import sys
import unittest
from pathlib import Path


class SurfaceFitTests(unittest.TestCase):
    def test_contacts(self):
        from backend.blender_config import get_blender_executable

        subprocess.run([
            str(get_blender_executable()), "--background", "--factory-startup",
            "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
        ], timeout=60, check=True)


if __name__ == "__main__":
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender"))
    from surface_fit import crossings, field

    points = np.array([
        [0, 0, 0], [1, 0, 0], [0, 1, 0],
        [0.2, 0.2, -0.1], [0.2, 0.2, 0.1], [0.2, 0.6, 0.1],
    ], dtype=float)
    faces = np.arange(6).reshape(2, 3)
    assert crossings(points, faces).tolist() == [[0, 1]]
    points[3, 2] = 0
    assert len(crossings(points, faces)) == 0  # Touching only
    points[3:] = points[:3]
    assert len(crossings(points, faces)) == 0  # Coplanar UV duplicates
    moves = field(points, points[:3], np.ones((3, 3)), 0.05)
    np.testing.assert_allclose(moves[:3], moves[3:])
    assert np.all(moves > 0)

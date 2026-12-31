"""Called by pose-check.mjs inside Blender, using the production crossing test."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'blender'))
from surface_fit import crossings

files = sorted(Path(sys.argv[-1]).glob('*.json'))
assert len(files) == 12
for file in files:
    vertices, triangles = [], []
    offset = 0
    for xyz, indices in json.loads(file.read_text()):
        vertices.append(np.asarray(xyz, dtype=np.float32).reshape(-1, 3))
        triangles.append(np.asarray(indices).reshape(-1, 3) + offset)
        offset += len(xyz) // 3
    count = len(crossings(np.concatenate(vertices), np.concatenate(triangles)))
    assert count == 0, f"{file.stem}: {count} transverse crossings"
print('PASS: 12 posed garments without transverse crossings')

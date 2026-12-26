"""Spatially coherent displacement and contact checks in world metres."""
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def field(points, samples, offsets, spacing):
    """Average nearby offsets on a regular lattice, then interpolate at the mesh.

    Nearby panels and UV splits follow the same continuous deformation. Normalise
    by sample density so sparse parts of a sleeve move as much as dense seams.
    """
    origin = points.min(axis=0) - 4 * spacing
    shape = np.ceil((points.max(axis=0) - origin) / spacing).astype(int) + 5
    if np.any(shape < 1) or np.any(shape > 512) or shape.prod() > 2_000_000:
        raise ValueError("Garment exceeds fitting volume")
    grid = np.zeros((*shape, 4))
    idx = np.rint((samples - origin) / spacing).astype(int)
    np.add.at(grid, tuple(idx.T), np.column_stack((offsets, np.ones(len(idx)))))
    for axis in range(3):
        for _ in range(3):
            grid = (np.roll(grid, 1, axis) + 2 * grid + np.roll(grid, -1, axis)) / 4
    weight = grid[..., 3:]
    grid = grid[..., :3] / np.maximum(weight, 0.05)
    coords = (points - origin) / spacing
    base = coords.astype(int)
    fraction = coords - base
    result = np.zeros_like(points)
    for corner in np.ndindex(2, 2, 2):
        w = np.where(corner, fraction, 1 - fraction).prod(axis=1)
        result += w[:, None] * grid[tuple((base + corner).T)]
    return result


def warp(source, targets):
    # Start with a uniform change of scale. Apply the remaining changes in
    # small increments, so bending an elbow also rotates nearby sleeve layers.
    scale = np.ptp(targets[:, 0]) / np.ptp(source[:, 0])
    points = (source - source.mean(0)) * scale + targets.mean(0)
    for step, spacing in enumerate((0.058, 0.050, 0.044, 0.038)):
        points += field(points, points, targets - points, spacing) / (4 - step)
    return points


def clear_skin(points, tree):
    for step in range(14):
        # Sample one vertex per small voxel while the shell is still moving.
        if step < 6:
            voxels = np.floor(points / 0.009).astype(int)
            keys = voxels @ np.array([1, 4096, 4096**2])
            indices = np.unique(keys, return_index=True)[1]
        else:
            indices = range(len(points))
        bad, moves = [], []
        for i in indices:
            p = Vector(points[i])
            nearest, normal, _, _ = tree.find_nearest(p)
            distance = (p - nearest).dot(normal)
            if distance < 0.005:
                bad.append(i)
                moves.append(tuple(normal * min(0.023, 0.009 - distance)))
        if not bad:
            if step >= 6:
                break
            continue
        # Spread corrections over the patch around each contact, including
        # vertices just outside the collision. Decay smoothly into free space.
        spacing = 0.031 if step < 6 else 0.018
        points += field(points, points[bad], np.asarray(moves), spacing)


def triangles(objects):
    faces = []
    offset = 0
    for obj in objects:
        mesh = obj.data
        mesh.calc_loop_triangles()
        indices = np.empty(3 * len(mesh.loop_triangles), np.int32)
        mesh.loop_triangles.foreach_get("vertices", indices)
        faces.append(indices.reshape(-1, 3) + offset)
        offset += len(mesh.vertices)
    return np.concatenate(faces)


def crossings(points, faces, tree=None):
    """Count transverse crossings only, excluding adjacent faces and tangencies."""
    if tree is None:
        tree = BVHTree.FromPolygons(points.tolist(), faces.tolist(), all_triangles=True)
    pairs = np.asarray(tree.overlap(tree), dtype=int).reshape(-1, 2)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    a, b = faces[pairs[:, 0]], faces[pairs[:, 1]]
    separate = ~(a[:, :, None] == b[:, None, :]).any(axis=(1, 2))
    pairs = pairs[separate]
    a, b = points[a[separate]], points[b[separate]]

    def straddles(t, other):
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        tol = np.linalg.norm(n, axis=1) * 1e-6
        d = ((other - t[:, :1]) * n[:, None, :]).sum(axis=2)
        return (d.min(axis=1) < -tol) & (d.max(axis=1) > tol)

    return pairs[straddles(a, b) & straddles(b, a)]


def inside_count(points, tree):
    count = 0
    for point in points:
        position = Vector(point)
        nearest, normal, _, _ = tree.find_nearest(position)
        count += (position - nearest).dot(normal) < -0.0005
    return count


def quality(points, faces, body_tree):
    tree = BVHTree.FromPolygons(points.tolist(), faces.tolist(), all_triangles=True)
    return {
        "remaining_penetrations": inside_count(points, body_tree),
        "surface_intersections": len(tree.overlap(body_tree)),
        "self_intersections": len(crossings(points, faces, tree)),
    }

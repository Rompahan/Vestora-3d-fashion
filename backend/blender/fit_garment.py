"""Fit a bundled garment to a generated Vestora body in Blender world metres."""

import argparse
import json
import sys
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from garment_profiles import GARMENT_PROFILES
from cloth_simulation import cloth_displacements
from garment_materials import apply_design_material
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.design_contract import normalize_design

CLEARANCE = 0.006


def import_meshes(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    return [obj for obj in bpy.data.objects if obj not in before and obj.type == "MESH"]


def world_vertices(obj):
    points = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", points)
    matrix = np.asarray(obj.matrix_world)
    return points.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]


def mesh_tree(obj):
    obj.data.calc_loop_triangles()
    return BVHTree.FromPolygons(
        world_vertices(obj).tolist(),
        [triangle.vertices[:] for triangle in obj.data.loop_triangles],
        all_triangles=True,
    )


def radial_distance(tree, center, direction):
    _, _, _, distance = tree.ray_cast(Vector(center), Vector(direction))
    if distance is None:
        raise RuntimeError("Could not sample avatar cross-section")
    return distance


def torso_section(tree, z):
    # The centre of the torso lies inside the skin at each fitting guide.
    center = np.array([0.0, 0.0, z])
    directions = [
        np.array([np.cos(angle), np.sin(angle), 0.0])
        for angle in np.linspace(0, 2 * np.pi, 48, endpoint=False)
    ]
    points = np.array([
        center + direction * radial_distance(tree, center, direction)
        for direction in directions
    ])
    return max(abs(points[:, 0])), points[:, 1].min(), points[:, 1].max()


def target_torso(profile, landmarks, tree, delta_cm):
    joints = landmarks["joints"]
    surface = np.asarray(landmarks["shoulder_surface"])
    crotch = landmarks["crotch"][2]
    base_hem = max(joints["joint-pelvis"][2] + profile["hem_offset"], crotch + 0.025)
    hem = float(np.clip(base_hem - delta_cm / 100, crotch - 0.04, joints["joint-spine-3"][2] - 0.035)) if delta_cm else base_hem
    levels = [
        hem,
        joints["joint-spine-3"][2],
        joints["nippleTip"][2],
        float(surface[:, 2].mean()),
    ]
    if not all(left < right for left, right in zip(levels, levels[1:])):
        raise RuntimeError("Avatar torso landmarks are not ordered")

    rings = []
    for i, z in enumerate(levels):
        width, front, back = torso_section(tree, max(z, crotch + 0.025))
        if i == len(levels) - 1:
            width = max(width, np.abs(surface[:, 0]).max())
        ease = profile["ease"]
        rings.append((z, width + ease, front - ease, back + ease))
    return np.asarray(rings), round((base_hem - hem) * 100, 2)


def interp_extrapolate(values, source, target):
    mapped = np.interp(values, source, target)
    below = values < source[0]
    above = values > source[-1]
    mapped[below] = target[0] + (values[below] - source[0]) * (target[1] - target[0]) / (source[1] - source[0])
    mapped[above] = target[-1] + (values[above] - source[-1]) * (target[-1] - target[-2]) / (source[-1] - source[-2])
    return mapped


def fit_torso(points, source, target):
    z = points[:, 2]
    width_scale = np.interp(z, source[:, 0], target[:, 1] / source[:, 1])
    source_center_y = (source[:, 2] + source[:, 3]) / 2
    target_center_y = (target[:, 2] + target[:, 3]) / 2
    depth_scale = (target[:, 3] - target[:, 2]) / (source[:, 3] - source[:, 2])
    fitted = np.empty_like(points)
    fitted[:, 0] = points[:, 0] * width_scale
    fitted[:, 1] = (
        (points[:, 1] - np.interp(z, source[:, 0], source_center_y))
        * np.interp(z, source[:, 0], depth_scale)
        + np.interp(z, source[:, 0], target_center_y)
    )
    fitted[:, 2] = interp_extrapolate(z, source[:, 0], target[:, 0])
    return fitted


def normalize(vectors):
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


def path_tangents(path):
    directions = normalize(np.diff(path, axis=0))
    if len(path) == 2:
        return np.vstack((directions[0], directions[0]))
    return np.vstack((directions[0], normalize(directions[0] + directions[1]), directions[-1]))


def frame(tangents):
    tangent = normalize(tangents)
    # Depth axis follows the garment around the elbow without twisting its UVs.
    depth = normalize(np.array([0.0, 1.0, 0.0]) - tangent * tangent[..., 1, None])
    cross = np.cross(tangent, depth)
    return tangent, depth, cross


def sample_path(path, parameters):
    knots = np.linspace(0.0, 1.0, len(path))
    center = np.column_stack([np.interp(parameters, knots, path[:, i]) for i in range(3)])
    tangents = path_tangents(path)
    tangent = np.column_stack([np.interp(parameters, knots, tangents[:, i]) for i in range(3)])
    return center, frame(tangent)


def sleeve_parameters(points, path):
    # All three source assets have open A-pose sleeves with monotone x
    # centerlines. Cross-sections stay at the same longitudinal coordinate,
    # including the inner elbow, avoiding jumps between nearest segments.
    return np.interp(
        np.abs(points[:, 0]), np.abs(path[:, 0]), np.linspace(0.0, 1.0, len(path))
    )


def target_arm(profile, joints, side, delta_cm):
    shoulder = np.asarray(joints[f"joint-{side}-shoulder"])
    elbow = np.asarray(joints[f"joint-{side}-elbow"])
    hand = np.asarray(joints[f"joint-{side}-hand"])
    short = len(profile["arm"]) == 2
    start, end = (shoulder, elbow) if short else (elbow, hand)
    segment = end - start
    length = np.linalg.norm(segment)
    original = profile["sleeve_fraction"]
    fraction = float(np.clip(original + delta_cm / (100 * length), 0.22, 0.98)) if delta_cm else original
    cuff = start + segment * fraction
    path = np.vstack((shoulder, cuff)) if short else np.vstack((shoulder, elbow, cuff))
    return path, round((fraction - original) * length * 100, 2)


def arm_radii(tree, path, ease):
    # Sample slightly away from the shoulder joint, where torso and arm meet.
    parameters = np.linspace(0.0, 1.0, len(path))
    parameters[0] = 0.18
    centers, (_, depth, cross) = sample_path(path, parameters)
    radii = []
    for center, depth_axis, cross_axis in zip(centers, depth, cross):
        distances = []
        for angle in np.linspace(0, 2 * np.pi, 16, endpoint=False):
            direction = depth_axis * np.cos(angle) + cross_axis * np.sin(angle)
            _, _, _, distance = tree.ray_cast(Vector(center), Vector(direction))
            if distance is not None:
                distances.append(distance)
        if len(distances) < 8:
            raise RuntimeError("Could not sample sleeve clearance on avatar")
        radii.append(float(np.percentile(distances, 75)) + ease)
    return np.asarray(radii)


def fit_arm(points, source, target, source_radii, target_radii, tree, blend_weights):
    parameters = sleeve_parameters(points, source)
    old_center, old_frame = sample_path(source, parameters)
    new_center, new_frame = sample_path(target, parameters)
    offset = points - old_center
    knots = np.linspace(0.0, 1.0, len(source))
    radial_scale = np.interp(parameters, knots, target_radii / source_radii)
    length_scale = np.linalg.norm(np.diff(target, axis=0), axis=1).sum() / np.linalg.norm(np.diff(source, axis=0), axis=1).sum()

    result = new_center.copy()
    for old_axis, new_axis, scale in zip(
        old_frame, new_frame, (length_scale, radial_scale, radial_scale)
    ):
        result += new_axis * (np.sum(offset * old_axis, axis=1) * scale)[:, None]

    # Preserve the source sleeve's angular ordering. An inward vertex should
    # move radially outward from its arm centerline, rather than crossing the
    # arm to whichever skin triangle happens to be closest.
    for i in np.flatnonzero((parameters > 0.13) & (blend_weights > 0.85)):
        center = Vector(new_center[i])
        delta = Vector(result[i]) - center
        radius = delta.length
        if radius < 0.0001:
            continue
        direction = delta / radius
        _, _, _, surface_radius = tree.ray_cast(center, direction, 0.18)
        if surface_radius is not None and radius < surface_radius + CLEARANCE:
            result[i] = center + direction * (surface_radius + CLEARANCE)
    return result


def smoothstep(values, start, end):
    t = np.clip((values - start) / (end - start), 0.0, 1.0)
    return t * t * (3 - 2 * t)


class Fitter:
    def __init__(self, profile, landmarks, tree, design):
        profile = profile.copy()
        torso_ease, sleeve_ease = {"regular": (0, 0), "slim": (-0.009, -0.008), "oversized": (0.035, 0.020)}[design["fit"]]
        profile["ease"] += torso_ease
        profile["sleeve_ease"] += sleeve_ease
        self.profile = profile
        self.tree = tree
        self.source_torso = np.asarray(profile["torso"])
        self.target_torso, hem_delta = target_torso(profile, landmarks, tree, design["length_delta_cm"])
        self.arms = {}
        sleeve_deltas = []
        for side, sign in (("l", 1), ("r", -1)):
            source = np.asarray(profile["arm"], dtype=float).copy()
            source[:, 0] *= sign
            target, delta = target_arm(profile, landmarks["joints"], side, design["sleeve_delta_cm"])
            sleeve_deltas.append(delta)
            self.arms[side] = (source, target, arm_radii(tree, target, profile["sleeve_ease"]))

        self.applied_design = {**design, "length_delta_cm": hem_delta, "sleeve_delta_cm": round(sum(sleeve_deltas) / 2, 2)}

    def guide_measurements(self):
        # These are the fitting targets before collision correction and drape.
        # Widths are straight cross-section spans in the upright 3D pose.
        rings = self.target_torso
        measurements = {
            "torso_height": (rings[-1, 0] - rings[0, 0]) * 100,
            "chest_width": rings[2, 1] * 200,
            "waist_width": rings[1, 1] * 200,
            "hem_width": rings[0, 1] * 200,
        }
        for side, (_, target, _) in self.arms.items():
            measurements[f"sleeve_{side}_length"] = np.linalg.norm(np.diff(target, axis=0), axis=1).sum() * 100
        return {key: round(float(value), 2) for key, value in measurements.items()}

    def fit(self, points):
        fitted = fit_torso(points, self.source_torso, self.target_torso)
        lateral = np.abs(points[:, 0])
        blend_start, blend_end = self.profile["blend_x"]
        weight = smoothstep(lateral, blend_start, blend_end)
        # Height restricts blending around the torso/underarm seam only.
        # A low cuff is still part of the sleeve once it is outside the torso.
        # Otherwise it gets pulled toward the torso by the height gate.
        above_underarm = smoothstep(points[:, 2], *self.profile["blend_z"])
        if self.profile.get("low_cuff_blend"):
            outside_torso = smoothstep(lateral, (blend_start + blend_end) / 2, blend_end)
            weight *= above_underarm + (1.0 - above_underarm) * outside_torso
        else:
            weight *= above_underarm
        for side, sign in (("l", 1), ("r", -1)):
            selected = (points[:, 0] * sign > 0) & (weight > 0)
            if not selected.any():
                continue
            source, target, radii = self.arms[side]
            adapted = fit_arm(
                points[selected], source, target, self.profile["radii"], radii,
                self.tree, weight[selected],
            )
            blend = weight[selected, None]
            fitted[selected] = fitted[selected] * (1 - blend) + adapted * blend
        return fitted


def resolve_collisions(points, tree, clearance=CLEARANCE):
    # Cache shared positions within a mesh to keep UV seams aligned.
    cache = {}
    penetrations = 0
    for i, point in enumerate(points):
        key = tuple(point)
        cached = cache.get(key)
        if cached is not None:
            corrected, was_inside = cached
            points[i] = corrected
            penetrations += was_inside
            continue
        position = Vector(point)
        was_inside = False
        for attempt in range(8):
            nearest, normal, _, _ = tree.find_nearest(position)
            signed = (position - nearest).dot(normal)
            if attempt == 0:
                was_inside = signed < -0.0001
            if signed >= clearance - 0.0001:
                break
            # For a point inside a concave fold (e.g. armpit), moving along
            # the closest-point direction can be safer than a face normal.
            direction = (nearest - position).normalized() if signed < -0.0001 else normal
            position = nearest + direction * clearance
        corrected = tuple(position)
        points[i] = corrected
        cache[key] = (corrected, was_inside)
        penetrations += was_inside
    return penetrations


def remaining_penetrations(points, tree):
    count = 0
    for p in points:
        position = Vector(p)
        nearest, normal, _, _ = tree.find_nearest(position)
        if (position - nearest).dot(normal) < -0.0005:
            count += 1
    return count


def correct_intersecting_faces(obj, points, body_tree):
    """Increase clearance locally for triangles intersecting the skin."""
    obj.data.calc_loop_triangles()
    triangles = [tuple(triangle.vertices) for triangle in obj.data.loop_triangles]

    def overlaps():
        garment_tree = BVHTree.FromPolygons(points.tolist(), triangles, all_triangles=True)
        return garment_tree.overlap(body_tree)

    contacts = overlaps()
    for clearance in (0.012, 0.020, 0.030):
        if not contacts:
            break
        indices = np.unique([vertex for face, _ in contacts for vertex in triangles[face]])
        affected = points[indices].copy()
        resolve_collisions(affected, body_tree, clearance)
        replacements = {tuple(points[index]): adjusted for index, adjusted in zip(indices, affected)}
        for index, point in enumerate(points):
            adjusted = replacements.get(tuple(point))
            if adjusted is not None:
                points[index] = adjusted
        contacts = overlaps()
    return len(contacts)


def open_jacket_cuffs(garments, guide):
    matches = [
        obj for obj in garments
        if len(obj.data.vertices) == guide["vertices"] and len(obj.data.polygons) == guide["faces"]
    ]
    if len(matches) != 1:
        raise RuntimeError("Jacket cuff topology does not match the calibrated asset")
    obj = matches[0]
    # These 36 source triangles form the two filled cuff openings. The
    # supplied garment is never modified on disk; retain the cuff lining/rim.
    world = world_vertices(obj)
    faces = list(obj.data.polygons)[guide["first"]:]
    if any(
        not (np.all(world[list(face.vertices), 0] > 2.45)
             or np.all(world[list(face.vertices), 0] < -2.45))
        for face in faces
    ):
        raise RuntimeError("Jacket cuff faces do not match the calibrated asset")
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        mesh.faces.ensure_lookup_table()
        bmesh.ops.delete(
            mesh,
            geom=[mesh.faces[face.index] for face in faces],
            context="FACES",
        )
        mesh.to_mesh(obj.data)
    finally:
        mesh.free()


def subdivide_jacket(obj):
    # The jacket is low-poly; subdividing before deformation avoids long
    # triangles cutting across the avatar even when vertices are outside it.
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        bmesh.ops.subdivide_edges(mesh, edges=list(mesh.edges), cuts=2, use_grid_fill=True)
        mesh.to_mesh(obj.data)
    finally:
        mesh.free()


def bake_geometry(obj, points):
    obj.parent = None
    obj.matrix_world = Matrix.Identity(4)
    obj.data.vertices.foreach_set("co", np.asarray(points, dtype=np.float32).ravel())
    # Imported split normals refer to the undeformed surface.
    if obj.data.has_custom_normals:
        obj.data.normals_split_custom_set([(0.0, 0.0, 0.0)] * len(obj.data.loops))
    obj.data.update()


def apply_cloth_preview(body, garments, garment_id, landmarks, tree, baseline_quality):
    """Apply simulated drape only when it preserves the geometric contact quality."""
    try:
        displacements, simulation = cloth_displacements(body, garments, garment_id, landmarks)
    except RuntimeError as error:
        print(f"VESTORA: Cloth preview unavailable: {error}", flush=True)
        return {"requested": True, "applied": False, "reason": str(error)}, baseline_quality

    baseline = {obj: world_vertices(obj) for obj in displacements}
    original_penetrations = sum(quality[0] for quality in baseline_quality.values())
    original_contacts = sum(quality[1] for quality in baseline_quality.values())
    for strength in (0.65, 0.35, 0.15):
        candidates = {}
        quality = baseline_quality.copy()
        for obj, delta in displacements.items():
            points = baseline[obj] + strength * delta
            resolve_collisions(points, tree)
            contacts = correct_intersecting_faces(obj, points, tree)
            points = np.asarray(points, dtype=np.float32)
            quality[obj] = (remaining_penetrations(points, tree), contacts)
            candidates[obj] = points

        if (
            sum(value[0] for value in quality.values()) > original_penetrations
            or sum(value[1] for value in quality.values()) > original_contacts
        ):
            continue

        max_movement = max(
            float(np.linalg.norm(points - baseline[obj], axis=1).max())
            for obj, points in candidates.items()
        )
        for obj, points in candidates.items():
            bake_geometry(obj, points)
        simulation.update({
            "requested": True,
            "applied": True,
            "strength": strength,
            "max_displacement_cm": max_movement * 100,
        })
        return simulation, quality

    return {
        "requested": True,
        "applied": False,
        "reason": "Drape would introduce additional intersections; retained geometric fit",
        **simulation,
    }, baseline_quality


def fit_garment(body_path, garment_path, garment_id, output_path, result_path, simulate_cloth=False, design=None):
    design = normalize_design(design)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    bodies = import_meshes(body_path)
    if len(bodies) != 1:
        raise RuntimeError("Expected a single Vestora body mesh")
    body = bodies[0]
    landmarks = json.loads(body.get("vestora_fitting_landmarks", "{}"))
    if landmarks.get("version") != 1:
        raise RuntimeError("Generated body has no compatible fitting landmarks; regenerate it")
    tree = mesh_tree(body)
    profile = GARMENT_PROFILES[garment_id]
    fitter = Fitter(profile, landmarks, tree, design)

    garments = import_meshes(garment_path)
    if not garments:
        raise RuntimeError("Garment mesh is missing")

    if "closed_cuff_faces" in profile:
        open_jacket_cuffs(garments, profile["closed_cuff_faces"])

    vertex_count = 0
    initial_penetrations = 0
    quality = {}
    for obj in garments:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        if garment_id == "jacket":
            subdivide_jacket(obj)
        world = world_vertices(obj)
        points = fitter.fit(world)
        initial_penetrations += resolve_collisions(points, tree)
        contacts = correct_intersecting_faces(obj, points, tree)
        bake_geometry(obj, points)
        final_points = world_vertices(obj)
        vertex_count += len(final_points)
        quality[obj] = (remaining_penetrations(final_points, tree), contacts)

    simulation = {"requested": False, "applied": False}
    if simulate_cloth:
        simulation, quality = apply_cloth_preview(
            body, garments, garment_id, landmarks, tree, quality,
        )

    apply_design_material(garments, garment_id, design)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in garments:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = garments[0]
    bpy.ops.export_scene.gltf(filepath=str(output_path), export_format="GLB", use_selection=True)
    stats = {
        "vertices": vertex_count,
        "initial_penetrations": initial_penetrations,
        "remaining_penetrations": sum(value[0] for value in quality.values()),
        "surface_intersections": sum(value[1] for value in quality.values()),
        "cloth_simulation": simulation,
        "design": design,
        "applied_design": fitter.applied_design,
        "fitting_guides_cm": fitter.guide_measurements(),
    }
    Path(result_path).write_text(json.dumps(stats), encoding="utf-8")
    print("VESTORA FIT RESULT", stats, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--body", required=True)
    parser.add_argument("--garment", required=True)
    parser.add_argument("--garment-id", required=True, choices=GARMENT_PROFILES)
    parser.add_argument("--output", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--simulate-cloth", action="store_true")
    parser.add_argument("--design", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    fit_garment(args.body, args.garment, args.garment_id, args.output, args.result, args.simulate_cloth, json.loads(args.design.read_text()) if args.design else None)

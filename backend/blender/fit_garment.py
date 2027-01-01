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
import surface_fit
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
    # Ease tapers progressively into the rib binding. Keep the elbow free.
    long = len(target) == 3
    taper = np.clip((parameters - (0.76 if long else 0.60)) / (0.24 if long else 0.40), 0., 1.)
    radial_scale *= 1. - (0.225 if long else 0.085) * taper**2 * (3 - 2 * taper)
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
        bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.00001)
        bmesh.ops.subdivide_edges(mesh, edges=list(mesh.edges), cuts=2, use_grid_fill=True)
        for _ in range(3):
            bmesh.ops.smooth_vert(mesh, verts=list(mesh.verts), factor=0.35,
                                  use_axis_x=True, use_axis_y=True, use_axis_z=True)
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


def prepare_shirt(garments):
    # Render the sewn outer panels double-sided. The source has separate
    # stitch tubes, overlapping linings and caps along each panel seam.
    panels = [obj for obj in garments if not obj.name.startswith("StitchMatShape")
              and not obj.name.endswith((".001", ".002"))]
    if len(panels) != 10:
        raise RuntimeError("Unexpected shirt panel layout")
    bpy.ops.object.select_all(action="DESELECT")
    for obj in panels:
        obj.select_set(True)
    shirt = panels[0]
    bpy.context.view_layer.objects.active = shirt
    bpy.ops.object.join()
    bake_geometry(shirt, world_vertices(shirt))
    mesh = bmesh.new()
    try:
        mesh.from_mesh(shirt.data)
        bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.00045)
        for _ in range(8):
            bmesh.ops.smooth_vert(mesh, verts=list(mesh.verts), factor=0.55,
                                  use_axis_x=True, use_axis_y=True, use_axis_z=True)
        # The bundled shirt has small open stitch loops at the sleeve joins.
        # Preserve the much larger neckline, cuffs and hem.
        edges = [edge for edge in mesh.edges if edge.is_boundary]
        patches = bmesh.ops.holes_fill(mesh, edges=edges, sides=12)["faces"]
        bmesh.ops.triangulate(mesh, faces=patches)
        mesh.to_mesh(shirt.data)
    finally:
        mesh.free()
    for material in shirt.data.materials:
        material.use_backface_culling = False
    return [shirt]


def bake_all(garments, points):
    start = 0
    for obj in garments:
        end = start + len(obj.data.vertices)
        bake_geometry(obj, points[start:end])
        start = end


def simplify_fleece(obj, ratio):
    # Reduce dense panels before fitting, so collision tests use the final topology.
    if len(obj.data.vertices) < 5000:
        return
    modifier = obj.modifiers.new("Fleece detail", "DECIMATE")
    group = obj.vertex_groups.new(name="Flat fabric")
    group.add([v.index for v in obj.data.vertices if not v.select], 1, "REPLACE")
    modifier.vertex_group = group.name
    modifier.vertex_group_factor = 1000
    modifier.ratio = ratio
    modifier.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def prepare_hoodie(garments, angle, ratio):
    # Weld the four export chunks before reducing triangles. Preserve borders
    # and sharp folds via the decimation group.
    bpy.ops.object.select_all(action="DESELECT")
    for panel in garments:
        panel.select_set(True)
    bpy.context.view_layer.objects.active = garments[0]
    bpy.ops.object.join()
    garments = [garments[0]]
    mesh = bmesh.new()
    mesh.from_mesh(garments[0].data)
    bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=0.000001)
    mesh.normal_update()
    for v in mesh.verts:
        v.select = False
    for edge in mesh.edges:
        if not edge.is_manifold or edge.calc_face_angle(0) > angle:
            for v in edge.verts:
                v.select = True
    mesh.to_mesh(garments[0].data)
    mesh.free()
    simplify_fleece(garments[0], ratio)
    return garments


def annotate_surface(obj, tree):
    # Distances in millimetres on the final, draped surface. Quantize to
    # tenths of a millimetre for repeatable attributes and smaller transfers.
    mesh = obj.data
    gaps = np.array([tree.find_nearest(v.co)[3] for v in mesh.vertices])
    gap = mesh.attributes.new("_GAP_MM", "FLOAT", "POINT")
    gap.data.foreach_set("value", np.round(gaps * 1000, 1).astype(np.float32))

    # Trace panel edges from open borders and UV splits. Interpolate the
    # mask over adjacent triangles for the narrow raised binding in the viewer.
    edges = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get("edge_index", edges)
    border = np.bincount(edges, minlength=len(mesh.edges)) == 1
    ends = np.empty(len(mesh.edges) * 2, dtype=np.int32)
    mesh.edges.foreach_get("vertices", ends)
    trim = np.zeros(len(mesh.vertices), dtype=np.float32)
    trim[ends.reshape(-1, 2)[border]] = 1
    if mesh.uv_layers:
        indices = np.empty(len(mesh.loops), dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", indices)
        uv = np.empty(len(mesh.loops) * 2, dtype=np.float32)
        mesh.uv_layers[0].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)
        first = np.zeros((len(trim), 2), dtype=np.float32)
        first[indices] = uv
        # Decimation can leave isolated UV splits inside a flat panel.
        # Only bind continuous chains, including open borders.
        split = trim.astype(bool)
        trim.fill(0)
        split[indices[np.any(np.abs(first[indices] - uv) > 0.08, axis=1)]] = True
        pairs = ends.reshape(-1, 2)
        linked = pairs[split[pairs].all(axis=1)]
        neighbors = {}
        for a, b in linked:
            neighbors.setdefault(a, []).append(b)
            neighbors.setdefault(b, []).append(a)
        while neighbors:
            start = next(iter(neighbors))
            stack, chain = [start], []
            while stack:
                v = stack.pop()
                if v in neighbors:
                    chain.append(v)
                    stack.extend(neighbors.pop(v))
            if len(chain) >= 32:
                trim[chain] = 1
    mesh.attributes.new("_TRIM", "FLOAT", "POINT").data.foreach_set("value", trim)


def fit_surface(garments, fitter, tree, garment_id):
    if garment_id == "jacket":
        for obj in garments:
            subdivide_jacket(obj)
    parts = [world_vertices(obj) for obj in garments]
    if garment_id == "jacket":
        # Tuck the undershirt behind the placket before deforming both layers.
        inner = min(parts, key=len)
        inner[:, 0] *= 0.90
        inner[:, 1] += 0.065
    source = np.concatenate(parts)
    faces = surface_fit.triangles(garments)
    fitted = surface_fit.warp(source, fitter.fit(source))
    initial = surface_fit.inside_count(fitted, tree)
    surface_fit.clear_skin(fitted, tree)
    fitted = fitted.astype(np.float32)
    return fitted, faces, initial, surface_fit.quality(fitted, faces, tree)


def apply_cloth_preview(body, garments, garment_id, landmarks, tree, baseline, faces, quality):
    try:
        displacements, simulation = cloth_displacements(body, garments, garment_id, landmarks)
    except RuntimeError as error:
        return {"requested": True, "applied": False, "reason": str(error)}, quality

    # Transfer one filtered displacement field to all visible layers. In
    # particular the lining must follow the jacket instead of cutting it.
    samples = np.concatenate([world_vertices(obj) for obj in displacements])
    offsets = np.concatenate(list(displacements.values()))
    delta = surface_fit.field(baseline, samples, offsets, 0.030)
    for strength in (0.65, 0.35, 0.15):
        candidate = baseline + strength * delta
        surface_fit.clear_skin(candidate, tree)
        result = surface_fit.quality(candidate, faces, tree)
        if any(result[key] > quality[key] for key in quality):
            continue
        bake_all(garments, candidate)
        simulation.update({
            "requested": True,
            "applied": True,
            "strength": strength,
            "max_displacement_cm": float(np.linalg.norm(candidate - baseline, axis=1).max()) * 100,
        })
        return simulation, result
    return {
        "requested": True, "applied": False,
        "reason": "Drape would introduce additional intersections; retained geometric fit",
        **simulation,
    }, quality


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

    if garment_id == "shirt":
        garments = prepare_shirt(garments)
    for obj in garments:
        if obj.data.users > 1:
            obj.data = obj.data.copy()
    if garment_id == "hoodie":
        # If folds cross, protect more creases and shift the reduction onto
        # flatter panels. Never ship a broken mesh to save transfer bytes.
        for angle, ratio in ((0.25, 0.405), (0.22, 0.38)):
            garments = prepare_hoodie(garments, angle, ratio)
            fitted = fit_surface(garments, fitter, tree, garment_id)
            if not any(fitted[-1].values()):
                break
            for obj in garments:
                bpy.data.objects.remove(obj, do_unlink=True)
            garments = import_meshes(garment_path)
        else:
            fitted = fit_surface(garments, fitter, tree, garment_id)
    else:
        fitted = fit_surface(garments, fitter, tree, garment_id)
    baseline, faces, initial_penetrations, quality = fitted
    bake_all(garments, baseline)
    simulation = {"requested": False, "applied": False}
    if simulate_cloth:
        simulation, quality = apply_cloth_preview(
            body, garments, garment_id, landmarks, tree, baseline, faces, quality,
        )

    # The bundled knit materials and design overlays use only the first UV set.
    if garment_id in {"shirt", "hoodie"}:
        for obj in garments:
            layers = obj.data.uv_layers
            while len(layers) > 1:
                layers.remove(layers[-1])
    apply_design_material(garments, garment_id, design)
    if garment_id == "hoodie" and len(garments) == 1:
        # Two draw groups keep each index buffer within glTF's 16-bit range.
        # Geometry stays welded and the two primitives share the same finish.
        mesh = garments[0].data
        mesh.materials.append(mesh.materials[0].copy())
        groups = np.fromiter((face.center.x > 0 for face in mesh.polygons), dtype=np.int32)
        mesh.polygons.foreach_set("material_index", groups)
        mesh.update()
    bpy.ops.object.select_all(action="DESELECT")
    for obj in garments:
        annotate_surface(obj, tree)
        obj.select_set(True)
    bpy.context.view_layer.objects.active = garments[0]
    bpy.ops.export_scene.gltf(filepath=str(output_path), export_format="GLB", use_selection=True, export_attributes=True)
    stats = {
        "vertices": len(baseline),
        "initial_penetrations": initial_penetrations,
        **quality,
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

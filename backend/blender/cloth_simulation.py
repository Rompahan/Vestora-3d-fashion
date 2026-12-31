"""Optional fixed-pose cloth relaxation with Blender Cloth on a lightweight proxy."""

import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform

FRAME_COUNT = 16
PROXY_FACES = 4500
MAX_MOVE_METRES = 0.08

# Profiles are starting points for visual drape; measured fabric properties
# can replace these values when physical samples are available.
FABRICS = {
    "shirt": {"air": 2.4, "bend_damping": 0.45, "friction": 4, "mass": 0.18, "tension": 16.0, "compression": 16.0, "shear": 8.0, "bending": 0.5},
    "hoodie": {"air": 3.6, "bend_damping": 0.8, "friction": 7, "mass": 0.32, "tension": 25.0, "compression": 25.0, "shear": 12.0, "bending": 1.5},
    "jacket": {"air": 3.2, "bend_damping": 1.2, "friction": 6, "mass": 0.45, "tension": 38.0, "compression": 38.0, "shear": 18.0, "bending": 3.0},
}


def mesh_points(obj):
    values = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", values)
    return values.reshape(-1, 3)


def proxy_sources(garments, garment_id):
    if garment_id == "jacket":
        # The small inner T-shirt is a fitted base layer.
        return [max(garments, key=lambda obj: len(obj.data.vertices))]
    return list(garments)


def build_proxy(objects):
    vertices = []
    triangles = []
    for obj in objects:
        offset = len(vertices)
        vertices.extend(mesh_points(obj).tolist())
        obj.data.calc_loop_triangles()
        triangles.extend(
            tuple(index + offset for index in triangle.vertices)
            for triangle in obj.data.loop_triangles
        )
    mesh = bpy.data.meshes.new("VestoraClothProxy")
    mesh.from_pydata(vertices, [], triangles)
    mesh.update()
    proxy = bpy.data.objects.new("VestoraClothProxy", mesh)
    bpy.context.collection.objects.link(proxy)

    merged = bmesh.new()
    try:
        merged.from_mesh(mesh)
        bmesh.ops.remove_doubles(merged, verts=list(merged.verts), dist=0.0015)
        bmesh.ops.dissolve_degenerate(merged, edges=list(merged.edges), dist=0.0001)
        merged.to_mesh(mesh)
    finally:
        merged.free()
    if len(mesh.polygons) > PROXY_FACES:
        bpy.ops.object.select_all(action="DESELECT")
        proxy.select_set(True)
        bpy.context.view_layer.objects.active = proxy
        decimate = proxy.modifiers.new("Simulation resolution", "DECIMATE")
        decimate.ratio = PROXY_FACES / len(mesh.polygons)
        decimate.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=decimate.name)
    proxy.data.calc_loop_triangles()
    if len(proxy.data.vertices) < 20 or len(proxy.data.loop_triangles) < 20:
        raise RuntimeError("Garment cloth proxy has insufficient geometry")
    return proxy


def pin_anchors(proxy, landmarks, garment_id):
    points = mesh_points(proxy)
    shoulders = np.asarray(landmarks["shoulder_surface"])
    shoulder_height = float(shoulders[:, 2].mean())
    shoulder_width = float(np.abs(shoulders[:, 0]).max())
    pins = proxy.vertex_groups.new(name="Garment anchors")

    collar = (points[:, 2] >= shoulder_height - 0.035) & (np.abs(points[:, 0]) <= shoulder_width + 0.045)
    weights = collar.astype(float)
    if garment_id == "jacket":
        # Retain the open front/zipper shape and its overlap with the inner
        # shirt. The side panels and sleeves still drape under gravity.
        front_y = landmarks["joints"]["joint-spine-3"][1] - 0.035
        placket = (np.abs(points[:, 0]) < 0.075) & (points[:, 1] < front_y)
        weights[placket] = 1.0

    # Imported panel surfaces may contain disconnected components. Anchor the
    # upper edge of each component so an unsewn panel cannot fall away.
    neighbors = [[] for _ in points]
    for edge in proxy.data.edges:
        a, b = edge.vertices
        neighbors[a].append(b)
        neighbors[b].append(a)
    seen = set()
    for start in range(len(points)):
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        component = []
        while stack:
            index = stack.pop()
            component.append(index)
            for neighbor in neighbors[index]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        group = np.asarray(component)
        if len(group) < 12:
            weights[group] = 1
        elif not weights[group].any():
            top = np.percentile(points[group, 2], 94)
            weights[group[points[group, 2] >= top]] = 1
    # A graded support band below the shoulder avoids a hard hinge between
    # fixed collar vertices and the first free row of cloth.
    support = np.abs(points[:, 0]) <= shoulder_width + 0.045
    for depth, weight in ((0.075, 0.25), (0.055, 0.60)):
        band = support & (weights == 0) & (points[:, 2] >= shoulder_height - depth)
        pins.add(np.flatnonzero(band).tolist(), weight, "REPLACE")
    pins.add(np.flatnonzero(weights).tolist(), 1.0, "REPLACE")
    return pins


def run_cloth(proxy, body, garment_id, landmarks):
    pins = pin_anchors(proxy, landmarks, garment_id)
    collision = body.modifiers.new("Vestora avatar collision", "COLLISION")
    body.collision.thickness_outer = 0.004
    body.collision.thickness_inner = 0.002
    cloth = proxy.modifiers.new("Vestora cloth drape", "CLOTH")
    fabric = FABRICS[garment_id]
    settings = cloth.settings
    settings.quality = 5
    if garment_id == "shirt":
        settings.time_scale = 0.40
    settings.mass = fabric["mass"]
    settings.tension_stiffness = fabric["tension"]
    settings.compression_stiffness = fabric["compression"]
    settings.shear_stiffness = fabric["shear"]
    settings.bending_stiffness = fabric["bending"]
    settings.air_damping = fabric["air"]
    settings.bending_damping = fabric["bend_damping"]
    body.collision.cloth_friction = fabric["friction"]
    settings.vertex_group_mass = pins.name
    settings.pin_stiffness = 1.0
    cloth.collision_settings.use_collision = True
    cloth.collision_settings.distance_min = 0.004
    cloth.collision_settings.collision_quality = 3
    # These layered imported garments are relaxed against the body; cloth-on-
    # cloth collision needs a separate clean, sewn pattern topology.

    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = FRAME_COUNT
    scene.render.fps = 24
    scene.gravity = (0.0, 0.0, -9.81)
    cloth.point_cache.frame_start = 1
    cloth.point_cache.frame_end = FRAME_COUNT
    rest = mesh_points(proxy).copy()
    for frame in range(1, FRAME_COUNT + 1):
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        proxy.evaluated_get(bpy.context.evaluated_depsgraph_get())
    evaluated = proxy.evaluated_get(bpy.context.evaluated_depsgraph_get())
    simulated_mesh = evaluated.to_mesh()
    try:
        simulated = np.empty(len(simulated_mesh.vertices) * 3, dtype=np.float32)
        simulated_mesh.vertices.foreach_get("co", simulated)
        simulated = simulated.reshape(-1, 3)
    finally:
        evaluated.to_mesh_clear()
        body.modifiers.remove(collision)

    if len(rest) != len(simulated) or not np.isfinite(simulated).all():
        raise RuntimeError("Cloth solver produced invalid geometry")
    movement = np.linalg.norm(simulated - rest, axis=1)
    if float(movement.max()) > 0.5:
        raise RuntimeError("Cloth solver produced unstable deformation")
    return rest, simulated


def cloth_displacements(body, garments, garment_id, landmarks):
    """Simulate the proxy, transfer its displacement to detailed render meshes."""
    sources = proxy_sources(garments, garment_id)
    if not sources:
        raise RuntimeError("No cloth panel surfaces are available for simulation")
    proxy = build_proxy(sources)
    try:
        rest, simulated = run_cloth(proxy, body, garment_id, landmarks)
        triangles = [tuple(triangle.vertices) for triangle in proxy.data.loop_triangles]
        tree = BVHTree.FromPolygons(rest.tolist(), triangles, all_triangles=True)
        rest_vectors = [Vector(point) for point in rest]
        simulated_vectors = [Vector(point) for point in simulated]
        displacements = {}
        cache = {}
        transfer_objects = sources if garment_id == "jacket" else garments
        for obj in transfer_objects:
            points = mesh_points(obj)
            offsets = np.empty_like(points)
            for i, point in enumerate(points):
                key = tuple(point)
                if key in cache:
                    offsets[i] = cache[key]
                    continue
                nearest, _, face, _ = tree.find_nearest(Vector(point))
                indices = triangles[face]
                moved = barycentric_transform(
                    nearest,
                    *(rest_vectors[index] for index in indices),
                    *(simulated_vectors[index] for index in indices),
                )
                delta = moved - nearest
                # Preview relaxation is constrained to preserve the fitted
                # silhouette and the source garment's design details.
                if delta.length > MAX_MOVE_METRES:
                    delta.length = MAX_MOVE_METRES
                offsets[i] = tuple(delta)
                cache[key] = offsets[i].copy()
            if garment_id == "jacket":
                # Smoothly keep detailed front-edge geometry tied to the
                # pinned placket, including points between proxy vertices.
                front_y = landmarks["joints"]["joint-spine-3"][1] - 0.035
                front = points[:, 1] < front_y
                influence = np.clip((np.abs(points[:, 0]) - 0.075) / 0.055, 0.0, 1.0)
                influence = influence * influence * (3 - 2 * influence)
                offsets[front] *= influence[front, None]
            if not np.isfinite(offsets).all():
                raise RuntimeError("Cloth transfer produced invalid displacements")
            displacements[obj] = offsets
        return displacements, {
            "frames": FRAME_COUNT,
            "fabric_profile": garment_id,
            "proxy_vertices": len(rest),
            "proxy_faces": len(triangles),
        }
    finally:
        bpy.data.objects.remove(proxy, do_unlink=True)
        bpy.context.scene.frame_set(1)

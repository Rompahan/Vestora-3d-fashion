"""Additional measurements for the checked-in MakeHuman base topology."""

from contextlib import contextmanager

import bpy
from mathutils import Vector

from measurement_engine import measure_horizontal_circumference

# Symmetric upper-deltoid surface vertices and the central crotch junction
# on the bundled 19,158-vertex MakeHuman mesh (before hiding helpers).
SHOULDER_VERTICES = (1607, 8279)
CROTCH_VERTEX = 4374
BASE_VERTEX_COUNT = 19158


class Anthropometry:
    def __init__(self, obj):
        self.obj = obj
        if len(obj.data.vertices) != BASE_VERTEX_COUNT:
            raise RuntimeError("VESTORA: Unsupported anthropometric landmark topology")

        body_group = obj.vertex_groups.get("body")
        if body_group is None:
            raise RuntimeError("VESTORA: Body vertex group is missing")
        self.body_indices = [
            vertex.index
            for vertex in obj.data.vertices
            if any(group.group == body_group.index for group in vertex.groups)
        ]
        if not set((*SHOULDER_VERTICES, CROTCH_VERTEX)).issubset(self.body_indices):
            raise RuntimeError("VESTORA: Surface landmarks are missing")

        self.joint_indices = {}
        for side in ("l", "r"):
            for joint in ("shoulder", "elbow", "hand"):
                name = f"joint-{side}-{joint}"
                self.joint_indices[name] = self._group_indices(name)
        for name in ("joint-neck", "joint-head", "joint-pelvis", "joint-spine-3", "nippleTip"):
            self.joint_indices[name] = self._group_indices(name)

    def _group_indices(self, name):
        group = self.obj.vertex_groups.get(name)
        if group is None:
            raise RuntimeError(f"VESTORA: Vertex group not found: {name}")
        indices = [
            (vertex.index, membership.weight)
            for vertex in self.obj.data.vertices
            for membership in vertex.groups
            if membership.group == group.index
        ]
        if not indices or sum(weight for _, weight in indices) <= 0:
            raise RuntimeError(f"VESTORA: Vertex group is empty: {name}")
        return indices

    @contextmanager
    def evaluated_mesh(self):
        # Joint helpers and surface indices are valid before the mask modifier.
        states = [(modifier, modifier.show_viewport) for modifier in self.obj.modifiers]
        evaluated = None
        try:
            for modifier, _ in states:
                modifier.show_viewport = False
            bpy.context.view_layer.update()
            evaluated = self.obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
            mesh = evaluated.to_mesh()
            if len(mesh.vertices) != BASE_VERTEX_COUNT:
                raise RuntimeError("VESTORA: Anthropometric topology mismatch")
            yield mesh
        finally:
            if evaluated is not None:
                evaluated.to_mesh_clear()
            for modifier, state in states:
                modifier.show_viewport = state
            bpy.context.view_layer.update()

    def _joint(self, mesh, name):
        indices = self.joint_indices[name]
        total_weight = sum(weight for _, weight in indices)
        return sum(
            (mesh.vertices[index].co * weight for index, weight in indices),
            Vector((0, 0, 0)),
        ) / total_weight

    def shoulders(self):
        """Straight breadth between the two upper shoulder surface landmarks."""
        with self.evaluated_mesh() as mesh:
            left, right = (mesh.vertices[index].co for index in SHOULDER_VERTICES)
            return abs(right.x - left.x) * 100.0

    def neck(self):
        """Horizontal neck circumference just above its base, below the jaw."""
        with self.evaluated_mesh() as mesh:
            neck_z = self._joint(mesh, "joint-neck").z
            head_z = self._joint(mesh, "joint-head").z
            z = neck_z + (head_z - neck_z) * 0.1
        return measure_horizontal_circumference(self.obj, z)

    def arm_length(self):
        """Mean left/right shoulder-to-elbow plus elbow-to-wrist length."""
        with self.evaluated_mesh() as mesh:
            lengths = []
            for side in ("l", "r"):
                shoulder = self._joint(mesh, f"joint-{side}-shoulder")
                elbow = self._joint(mesh, f"joint-{side}-elbow")
                wrist = self._joint(mesh, f"joint-{side}-hand")
                lengths.append((shoulder - elbow).length + (elbow - wrist).length)
            return sum(lengths) * 50.0

    def inseam(self):
        """Vertical inside-leg length from the crotch junction to the sole."""
        with self.evaluated_mesh() as mesh:
            floor = min(mesh.vertices[index].co.z for index in self.body_indices)
            return (mesh.vertices[CROTCH_VERTEX].co.z - floor) * 100.0

    def fitting_landmarks(self):
        """World-space anatomical landmarks stored with the exported body."""
        with self.evaluated_mesh() as mesh:
            def world(point):
                return list(self.obj.matrix_world @ point)

            return {
                "version": 1,
                "joints": {
                    name: world(self._joint(mesh, name))
                    for name in self.joint_indices
                },
                "shoulder_surface": [
                    world(mesh.vertices[index].co) for index in SHOULDER_VERTICES
                ],
                "crotch": world(mesh.vertices[CROTCH_VERTEX].co),
            }

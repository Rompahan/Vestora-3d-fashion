"""Orthographic, shaded views of Vestora's baked, upright GLB garment mesh."""

import io
import json
import struct

import numpy as np
from PIL import Image, ImageDraw


def read_glb(path):
    with path.open("rb") as file:
        header = file.read(12)
        magic, version, size = struct.unpack("<4sII", header)
        if magic != b"glTF" or version != 2 or size != path.stat().st_size:
            raise ValueError("Invalid garment GLB")
        length, kind = struct.unpack("<II", file.read(8))
        if kind != 0x4E4F534A:
            raise ValueError("Missing GLB document")
        document = json.loads(file.read(length))
        length, kind = struct.unpack("<II", file.read(8))
        if kind != 0x004E4942:
            raise ValueError("Missing GLB binary mesh")
        return document, file.read(length)


def accessor(document, binary, index):
    spec = document["accessors"][index]
    view = document["bufferViews"][spec["bufferView"]]
    dtype = np.dtype({5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}[spec["componentType"]])
    width = {"SCALAR": 1, "VEC3": 3}[spec["type"]]
    offset = view.get("byteOffset", 0) + spec.get("byteOffset", 0)
    return np.ndarray(
        shape=(spec["count"], width), dtype=dtype, buffer=binary, offset=offset,
        strides=(view.get("byteStride", dtype.itemsize * width), dtype.itemsize),
    )


def technical_views(path):
    document, binary = read_glb(path)
    triangles = []
    vertices = []
    # Garment Fitting bakes the world transform into vertex positions before
    # exporting. glTF's Y axis is up and positive Z faces the avatar's front.
    for node in document["nodes"]:
        if "mesh" not in node:
            continue
        if any(key in node for key in ("matrix", "translation", "rotation", "scale")):
            raise ValueError("Garment mesh is not baked in world coordinates")
        for primitive in document["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise ValueError("Unsupported garment mesh primitive")
            points = accessor(document, binary, primitive["attributes"]["POSITION"])
            indices = accessor(document, binary, primitive["indices"]).reshape(-1, 3)
            vertices.append(points)
            triangles.append(points[indices])
    if not vertices:
        raise ValueError("Garment has no mesh")
    low = np.min([points.min(axis=0) for points in vertices], axis=0)
    high = np.max([points.max(axis=0) for points in vertices], axis=0)
    if not np.isfinite([low, high]).all() or np.any(high <= low):
        raise ValueError("Invalid garment mesh bounds")
    geometry = np.concatenate(triangles)
    front = project_view(geometry, low, high, side=1)
    back = project_view(geometry, low, high, side=-1)
    bounds_cm = dict(zip(("width", "height", "depth"), (round(float(value) * 100, 2) for value in high - low)))
    return front, back, bounds_cm, document, binary


def project_view(geometry, low, high, side):
    width, height = 640, 480
    scale = min((width - 48) / (high[0] - low[0]), (height - 48) / (high[1] - low[1]))
    center = (low + high) / 2
    projected = np.empty(geometry.shape[:2] + (2,), dtype=np.int32)
    projected[:, :, 0] = np.rint((geometry[:, :, 0] - center[0]) * scale * side + width / 2)
    projected[:, :, 1] = np.rint((center[1] - geometry[:, :, 1]) * scale + height / 2)
    # Skip only triangles with no screen area. Render both layers of the actual
    # surface back to front so seams and the hood/neckline remain visible.
    first = projected[:, 1] - projected[:, 0]
    second = projected[:, 2] - projected[:, 0]
    visible = first[:, 0] * second[:, 1] != first[:, 1] * second[:, 0]
    projected = projected[visible]
    points = geometry[visible]
    normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-10)
    light = np.array([0.25 * side, 0.65, 0.72 * side])
    shade = (105 + np.abs(normals @ light) * 130).clip(0, 255).astype(np.uint8)
    order = np.argsort(points[:, :, 2].mean(axis=1) * side)
    picture = Image.new("RGB", (width, height), "#f5f5f8")
    draw = ImageDraw.Draw(picture)
    for index in order:
        value = int(shade[index])
        draw.polygon([tuple(point) for point in projected[index].tolist()], fill=(value, value, min(value + 6, 255)))
    output = io.BytesIO()
    picture.save(output, format="PNG")
    return output.getvalue()

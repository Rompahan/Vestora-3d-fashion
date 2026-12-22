"""Apply design colors and bundled fabrics to the exported garment materials."""

from pathlib import Path

import bpy
import numpy as np


def linear_color(hex_color):
    def linear(channel):
        value = int(channel, 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return tuple(linear(hex_color[i:i + 2]) for i in (1, 3, 5)) + (1.0,)


def tinted_texture(image, hex_color):
    # Bake the color tint into the image so glTF viewers receive the same fabric.
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(-1, 4)
    tint = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    pixels[:, :3] *= tint
    tinted = bpy.data.images.new(f"{image.name}-tinted", width=width, height=height, alpha=True)
    tinted.pixels.foreach_set(pixels.ravel())
    tinted.pack()
    return tinted


def apply_design_material(garments, garment_id, design):
    if design["color"] is None and design["pattern"] == "original":
        return
    image = None
    if design["pattern"] != "original":
        filename = {"denim": "denim.jpg", "camouflage": "camo.jpg"}[design["pattern"]]
        image = bpy.data.images.load(str(Path(__file__).resolve().parents[2] / "public" / filename))
        if not all(image.size):
            raise RuntimeError("Fabric image could not be decoded")
        if design["color"]:
            image = tinted_texture(image, design["color"])
    color = linear_color(design["color"]) if design["color"] else (1, 1, 1, 1)
    materials = {}
    outer_jacket = max(garments, key=lambda obj: len(obj.data.vertices))
    for obj in garments:
        if (garment_id == "jacket" and obj != outer_jacket) or (garment_id == "shirt" and "StitchMatShape" in obj.name):
            continue
        for slot in obj.material_slots:
            original = slot.material
            if original is None:
                continue
            if original not in materials:
                material = original.copy()
                materials[original] = material
                nodes = material.node_tree.nodes
                links = material.node_tree.links
                shader = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
                base = shader.inputs["Base Color"]
                for link in list(base.links):
                    links.remove(link)
                base.default_value = color
                if image is not None:
                    texture = nodes.new("ShaderNodeTexImage")
                    texture.image = image
                    links.new(texture.outputs["Color"], base)
            slot.material = materials[original]

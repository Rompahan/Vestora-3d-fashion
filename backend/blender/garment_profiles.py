"""Fitting guides measured on the three bundled garment assets.

All source coordinates are in the imported Blender world coordinate system.
Torso rings are (z, half-width, front y, back y). Arm points describe the
positive-X sleeve centerline and radii at shoulder, elbow and cuff (or the
short-sleeve shoulder and cuff). The other side is mirrored.
"""

GARMENT_PROFILES = {
    "shirt": {
        "file": "ShirtModel.glb",
        "torso": [
            (0.800, 0.194, -0.105, 0.177),
            (1.045, 0.176, -0.092, 0.175),
            (1.300, 0.187, -0.065, 0.169),
            (1.450, 0.185, -0.016, 0.157),
        ],
        "arm": [(0.170, 0.058, 1.411), (0.278, 0.050, 1.267)],
        "radii": [0.087, 0.075],
        "blend_x": (0.155, 0.255),
        "blend_z": (1.155, 1.235),
        "hem_offset": -0.06,
        "ease": 0.025,
        "sleeve_ease": 0.032,
        "sleeve_fraction": 0.60,
    },
    "hoodie": {
        "file": "HoodieModel.glb",
        "torso": [
            (0.970, 0.218, -0.163, 0.146),
            (1.140, 0.210, -0.210, 0.143),
            (1.355, 0.238, -0.171, 0.159),
            (1.555, 0.244, -0.127, 0.178),
        ],
        "arm": [(0.240, 0.015, 1.490), (0.430, -0.006, 1.264), (0.600, -0.064, 1.150)],
        "radii": [0.105, 0.092, 0.062],
        "blend_x": (0.195, 0.310),
        "blend_z": (1.070, 1.190),
        "hem_offset": 0.015,
        "ease": 0.032,
        "sleeve_ease": 0.048,
        "sleeve_fraction": 0.96,
    },
    "jacket": {
        "file": "JacketModel.glb",
        # The original asset has two triangulated end caps filling its cuffs.
        # Remove only these faces on the temporary fitting copy.
        "closed_cuff_faces": {
            "vertices": 3386,
            "faces": 6157,
            "first": 6121,
        },
        "torso": [
            (4.365, 0.795, -0.575, 0.621),
            (5.210, 0.810, -0.545, 0.703),
            (6.020, 0.880, -0.465, 0.812),
            (6.640, 0.960, -0.245, 0.755),
        ],
        "arm": [(0.850, 0.265, 6.450), (1.760, 0.200, 5.700), (2.577, -0.136, 5.117)],
        "radii": [0.340, 0.270, 0.135],
        "blend_x": (0.720, 1.265),
        "blend_z": (4.950, 5.500),
        "low_cuff_blend": True,
        "hem_offset": -0.015,
        "ease": 0.028,
        "sleeve_ease": 0.040,
        "sleeve_fraction": 0.95,
    },
}

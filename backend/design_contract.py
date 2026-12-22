"""Design parameters shared by FastAPI and Blender (standard library only)."""

import math
import re

FIT_STYLES = ("regular", "slim", "oversized")
PATTERNS = ("original", "denim", "camouflage")
HEM_RANGE = (-12.0, 6.0)
SLEEVE_RANGE = (-15.0, 8.0)

DEFAULT_DESIGN = {
    "fit": "regular",
    "length_delta_cm": 0.0,
    "sleeve_delta_cm": 0.0,
    "color": None,
    "pattern": "original",
}


def normalize_design(data=None):
    if data is None:
        return DEFAULT_DESIGN.copy()
    if not isinstance(data, dict) or set(data) - set(DEFAULT_DESIGN):
        raise ValueError("Invalid garment design fields")
    design = {**DEFAULT_DESIGN, **data}
    if design["fit"] not in FIT_STYLES or design["pattern"] not in PATTERNS:
        raise ValueError("Unsupported garment fit or pattern")
    for field, (minimum, maximum) in (
        ("length_delta_cm", HEM_RANGE),
        ("sleeve_delta_cm", SLEEVE_RANGE),
    ):
        value = design[field]
        if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError(f"{field} must be between {minimum:g} and {maximum:g} cm")
        design[field] = round(float(value), 2)
    color = design["color"]
    if color is not None:
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("Color must be a six-digit hex code")
        design["color"] = color.upper()
    return design

"""Integration regression for the bundled garments on different avatar sizes."""

import argparse
import json
import struct
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.blender.garment_profiles import GARMENT_PROFILES
from backend.tests.test_bodies import (
    BLENDER_EXE, OUTPUT_DIR, TEST_BODIES, run_body, validate_glb,
)

FIT_DIR = OUTPUT_DIR / "garments"
FIT_SCRIPT = PROJECT_ROOT / "backend" / "blender" / "fit_garment.py"
TIMEOUT = 180


def glb_document(path):
    with path.open("rb") as file:
        file.seek(12)
        length, chunk_type = struct.unpack("<II", file.read(8))
        if chunk_type != 0x4E4F534A:
            raise AssertionError("Missing GLB JSON")
        document = json.loads(file.read(length))
    return document


def garment_size(path):
    document = glb_document(path)
    assert document.get("materials"), "Fitting lost garment materials"
    accessors = [
        document["accessors"][primitive["attributes"]["POSITION"]]
        for mesh in document["meshes"]
        for primitive in mesh["primitives"]
    ]
    return tuple(
        max(accessor["max"][i] for accessor in accessors)
        - min(accessor["min"][i] for accessor in accessors)
        for i in range(3)
    )


def fit(body_name, garment_id, profile, simulate_cloth=False, design=None):
    stem = f"{body_name}_{garment_id}" + ("_cloth" if simulate_cloth else "")
    if design is not None:
        stem += "_design"
    output = FIT_DIR / f"{stem}.glb"
    result_file = FIT_DIR / f"{stem}.json"
    output.unlink(missing_ok=True)
    result_file.unlink(missing_ok=True)
    command = [
        str(BLENDER_EXE), "--background", "--factory-startup",
        "--python-exit-code", "1", "--python", str(FIT_SCRIPT),
        "--",
        "--body", str(OUTPUT_DIR / f"{body_name}.glb"),
        "--garment", str(PROJECT_ROOT / "public" / profile["file"]),
        "--garment-id", garment_id,
        "--output", str(output), "--result", str(result_file),
    ]
    if simulate_cloth:
        command.append("--simulate-cloth")
    if design is not None:
        design_path = FIT_DIR / f"{stem}_request.json"
        design_path.write_text(json.dumps(design), encoding="utf-8")
        command.extend(["--design", str(design_path)])
    run = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=TIMEOUT, cwd=PROJECT_ROOT,
    )
    (FIT_DIR / f"{stem}.log").write_text(run.stdout + run.stderr, encoding="utf-8")
    if run.returncode != 0 or not validate_glb(output):
        raise AssertionError(f"{stem}: fitting did not produce a valid GLB")
    doc = glb_document(output)
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            attrs = primitive["attributes"]
            for name in ("_GAP_MM", "_TRIM"):
                data = doc["accessors"][attrs[name]]
                assert data["type"] == "SCALAR" and data["count"] == doc["accessors"][attrs["POSITION"]]["count"]
    metrics = json.loads(result_file.read_text(encoding="utf-8"))
    assert metrics["vertices"] > 0, f"{stem}: missing fitted vertices"
    assert metrics["remaining_penetrations"] == 0, f"{stem}: residual inside vertices: {metrics}"
    assert metrics["surface_intersections"] == 0, f"{stem}: residual triangle intersections: {metrics}"
    assert metrics["self_intersections"] == 0, f"{stem}: fabric self intersections: {metrics}"
    simulation = metrics["cloth_simulation"]
    assert simulation["requested"] is simulate_cloth
    if simulate_cloth:
        assert simulation["applied"], f"{stem}: cloth drape was not accepted: {simulation}"
        assert simulation["frames"] > 1 and simulation["proxy_vertices"] > 0
        assert simulation["max_displacement_cm"] > 0.1, f"{stem}: cloth did not move"
    if design is not None:
        assert metrics["design"] == design
        assert metrics["applied_design"]["fit"] == design["fit"]
        document = glb_document(output)
        if design["pattern"] != "original":
            expected = "denim" if design["pattern"] == "denim" else "camo"
            assert any(expected in image.get("name", "") for image in document.get("images", [])), "Design fabric missing in GLB"
            assert any("baseColorTexture" in material.get("pbrMetallicRoughness", {}) for material in document["materials"])
        else:
            expected = [0.01850022, 0.12477182, 0.58407843]
            factors = [material.get("pbrMetallicRoughness", {}).get("baseColorFactor", []) for material in document["materials"]]
            assert any(len(factor) == 4 and all(abs(x - y) < 0.0001 for x, y in zip(factor, expected)) for factor in factors), "Design color missing in GLB"
    size = garment_size(output)
    print(f"PASS {stem}: size={tuple(round(value, 3) for value in size)}, {metrics}", flush=True)
    return size


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate-cloth", action="store_true")
    parser.add_argument("--design", action="store_true")
    args = parser.parse_args()
    FIT_DIR.mkdir(parents=True, exist_ok=True)
    sizes = {}
    if args.design:
        from backend.design_contract import DEFAULT_DESIGN
        body = next(item for item in TEST_BODIES if item["name"] == "medium")
        assert run_body(body)["status"] == "PASS"
        designs = {
            "shirt": {**DEFAULT_DESIGN, "fit": "oversized", "length_delta_cm": -6, "sleeve_delta_cm": -3, "color": "#2563C9"},
            "hoodie": {**DEFAULT_DESIGN, "fit": "slim", "length_delta_cm": 4, "sleeve_delta_cm": -8, "pattern": "denim"},
            "jacket": {**DEFAULT_DESIGN, "fit": "oversized", "length_delta_cm": -4, "sleeve_delta_cm": -5, "color": "#327454", "pattern": "camouflage"},
        }
        for garment_id, profile in GARMENT_PROFILES.items():
            baseline = fit("medium", garment_id, profile, args.simulate_cloth)
            edited = fit("medium", garment_id, profile, args.simulate_cloth, designs[garment_id])
            assert any(abs(a - b) > 0.01 for a, b in zip(baseline, edited)), "Design did not change geometry"
        print("PASS: design changes geometry and exported materials for all three garments")
        return 0
    for body_name in ("small", "medium", "alternate_proportions", "large"):
        body = next(item for item in TEST_BODIES if item["name"] == body_name)
        result = run_body(body)
        if result["status"] != "PASS":
            raise AssertionError(f"Body generation failed: {result}")
        for garment_id, profile in GARMENT_PROFILES.items():
            sizes[body_name, garment_id] = fit(body_name, garment_id, profile, args.simulate_cloth)

    for garment_id in GARMENT_PROFILES:
        small = sizes["small", garment_id]
        large = sizes["large", garment_id]
        assert any(abs(a - b) > 0.01 for a, b in zip(small, large)), (
            f"{garment_id}: geometry did not adapt to different avatar sizes"
        )
    print("PASS: all 3 garments fit four distinct avatars and change in dimensions")
    print(f"Models and metrics: {FIT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

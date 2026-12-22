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


def garment_size(path):
    with path.open("rb") as file:
        file.seek(12)
        length, chunk_type = struct.unpack("<II", file.read(8))
        if chunk_type != 0x4E4F534A:
            raise AssertionError("Missing GLB JSON")
        document = json.loads(file.read(length))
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


def fit(body_name, garment_id, profile, simulate_cloth=False):
    stem = f"{body_name}_{garment_id}" + ("_cloth" if simulate_cloth else "")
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
    run = subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=TIMEOUT, cwd=PROJECT_ROOT,
    )
    (FIT_DIR / f"{stem}.log").write_text(run.stdout + run.stderr, encoding="utf-8")
    if run.returncode != 0 or not validate_glb(output):
        raise AssertionError(f"{stem}: fitting did not produce a valid GLB")
    metrics = json.loads(result_file.read_text(encoding="utf-8"))
    assert metrics["vertices"] > 0, f"{stem}: missing fitted vertices"
    assert metrics["remaining_penetrations"] == 0, f"{stem}: residual inside vertices: {metrics}"
    assert metrics["surface_intersections"] == 0, f"{stem}: residual triangle intersections: {metrics}"
    simulation = metrics["cloth_simulation"]
    assert simulation["requested"] is simulate_cloth
    if simulate_cloth:
        assert simulation["applied"], f"{stem}: cloth drape was not accepted: {simulation}"
        assert simulation["frames"] > 1 and simulation["proxy_vertices"] > 0
        assert simulation["max_displacement_cm"] > 0.1, f"{stem}: cloth did not move"
    size = garment_size(output)
    print(f"PASS {stem}: size={tuple(round(value, 3) for value in size)}, {metrics}", flush=True)
    return size


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate-cloth", action="store_true")
    args = parser.parse_args()
    FIT_DIR.mkdir(parents=True, exist_ok=True)
    sizes = {}
    for body_name in ("small", "large"):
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
    print("PASS: all 3 garments fit two distinct avatars and change in dimensions")
    print(f"Models and metrics: {FIT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

import json
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


# ============================================================
# PATHS
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.blender_config import get_blender_executable


BLENDER_EXE = get_blender_executable()

BASE_BLEND = (
    PROJECT_ROOT / "backend" / "blender" / "base_human.blend"
)

GENERATOR = (
    PROJECT_ROOT / "backend" / "blender" / "generate_body.py"
)

OUTPUT_DIR = (
    PROJECT_ROOT / "backend" / "generated" / "tests"
)

TOLERANCE_CM = 0.1
MEASUREMENT_KEYS = ("height", "chest", "waist", "hips", "shoulders", "neck", "arm_length", "inseam")
TIMEOUT_SECONDS = 180


# ============================================================
# TEST BODIES
# ============================================================

TEST_BODIES = [
    {
        "name": "small",
        "height": 165,
        "chest": 82,
        "waist": 68,
        "hips": 86,
        "shoulders": 42,
        "neck": 36,
        "arm_length": 58,
        "inseam": 76,
    },
    {
        "name": "medium",
        "height": 175,
        "chest": 90,
        "waist": 78,
        "hips": 92,
        "shoulders": 46,
        "neck": 39,
        "arm_length": 62,
        "inseam": 84,
    },
    {
        "name": "tall",
        "height": 182,
        "chest": 100,
        "waist": 84,
        "hips": 98,
        "shoulders": 48,
        "neck": 41,
        "arm_length": 65,
        "inseam": 88,
    },
    {
        "name": "large",
        "height": 190,
        "chest": 110,
        "waist": 90,
        "hips": 105,
        "shoulders": 50,
        "neck": 43,
        "arm_length": 68,
        "inseam": 92,
    },
    {
        "name": "alternate_proportions",
        "height": 175,
        "chest": 90,
        "waist": 78,
        "hips": 92,
        "shoulders": 44.5,
        "neck": 37.5,
        "arm_length": 58,
        "inseam": 81,
    },
    {
        "name": "shoulder_range_test",
        "height": 175,
        "chest": 90,
        "waist": 78,
        "hips": 92,
        "shoulders": 80,
        "neck": 39,
        "arm_length": 62,
        "inseam": 84,
        "expected_range_failure": "shoulders",
    },
    {
        "name": "waist_range_test",
        "height": 190,
        "chest": 110,
        "waist": 95,
        "hips": 105,
        "shoulders": 50,
        "neck": 43,
        "arm_length": 68,
        "inseam": 92,
        "expected_range_failure": "waist",
    },
]


# ============================================================
# ENVIRONMENT VALIDATION
# ============================================================

def validate_environment():
    required_files = [
        BLENDER_EXE,
        BASE_BLEND,
        GENERATOR,
    ]

    for path in required_files:
        if not path.is_file():
            raise FileNotFoundError(
                f"Required file not found: {path}"
            )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("=" * 70)
    print("VESTORA BODY ENGINE TEST ENVIRONMENT")
    print("=" * 70)

    print(f"Platform : {sys.platform}")
    print(f"Blender  : {BLENDER_EXE}")
    print(f"Base mesh: {BASE_BLEND}")
    print(f"Generator: {GENERATOR}")
    print(f"Tolerance: {TOLERANCE_CM} cm")


# ============================================================
# RESULT PARSER
# ============================================================

def read_final_measurements(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        actual = data["actual_measurements"]
        reported_errors = data["measurement_errors"]
        # The structured result is also consumed by FastAPI.
        if set(actual) != set(MEASUREMENT_KEYS) or set(reported_errors) != set(MEASUREMENT_KEYS):
            return None
        actual = {key: float(actual[key]) for key in MEASUREMENT_KEYS}
        if not all(math.isfinite(value) for value in actual.values()):
            return None
        return actual, reported_errors
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ============================================================
# GLB VALIDATION
# ============================================================

def validate_glb(path):
    if not path.is_file():
        return False

    file_size = path.stat().st_size

    if file_size < 12:
        return False

    with path.open("rb") as file:
        header = file.read(12)

    magic, version, declared_size = struct.unpack(
        "<4sII", header
    )

    return (
        magic == b"glTF"
        and version == 2
        and declared_size == file_size
    )


# ============================================================
# ERROR PARSER
# ============================================================

def extract_error(output):
    for line in reversed(output.splitlines()):
        if "RuntimeError:" in line:
            return line.strip()

    return "Blender body generation failed"


def failed_result(body, reason):
    return {
        "name": body["name"],
        "status": "FAIL",
        "reason": reason,
    }


# ============================================================
# RUN ONE BODY
# ============================================================

def run_body(body):
    print()
    print("=" * 70)

    print(f"TESTING: {body['name']}")

    print(
        f"{body['height']} / "
        f"{body['chest']} / "
        f"{body['waist']} / "
        f"{body['hips']}"
    )

    print("=" * 70)

    output_glb = (
        OUTPUT_DIR / f"{body['name']}.glb"
    )

    result_path = OUTPUT_DIR / f"{body['name']}.measurements.json"

    # Prevent stale files from passing validation.
    output_glb.unlink(missing_ok=True)
    result_path.unlink(missing_ok=True)

    measurements = {
        key: value
        for key, value in body.items()
        if key not in (
            "name",
            "expected_range_failure",
        )
    }

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".json",
        delete=False,
        encoding="utf-8",
    ) as temp_file:

        json.dump(measurements, temp_file)

        measurements_path = Path(temp_file.name)

    command = [
        str(BLENDER_EXE),
        "--background",
        str(BASE_BLEND),
        "--python-exit-code",
        "1",
        "--python",
        str(GENERATOR),
        "--",
        "--measurements",
        str(measurements_path),
        "--output",
        str(output_glb),
        "--result",
        str(result_path),
    ]

    try:
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            cwd=PROJECT_ROOT,
        )

        full_output = (
            (process.stdout or "")
            + "\n"
            + (process.stderr or "")
        )

        log_path = (
            OUTPUT_DIR / f"{body['name']}.log"
        )

        log_path.write_text(
            full_output,
            encoding="utf-8",
        )

        if process.returncode != 0:

            reason = extract_error(full_output)

            expected_failure = (
                body.get("expected_range_failure")
                and f"requested {body['expected_range_failure']}" in reason.lower()
                and "target range" in reason.lower()
                and not output_glb.exists()
                and not result_path.exists()
            )

            if expected_failure:
                return {
                    "name": body["name"],
                    "status": "XFAIL",
                    "reason": reason,
                }

            return failed_result(body, reason)

        final_measurements = read_final_measurements(result_path)
        if final_measurements is None:
            return failed_result(body, "Missing or invalid final measurements")
        actual, reported_errors = final_measurements

        if not validate_glb(output_glb):
            return failed_result(
                body,
                "Missing or invalid GLB file",
            )

        errors = {
            key: round(
                abs(actual[key] - float(body[key])),
                6,
            )
            for key in MEASUREMENT_KEYS
        }

        if any(
            not math.isclose(float(reported_errors[key]), errors[key], abs_tol=0.000001)
            for key in MEASUREMENT_KEYS
        ):
            return failed_result(body, "Incorrect reported measurement errors")

        max_error = max(errors.values())

        status = (
            "PASS"
            if max_error <= TOLERANCE_CM
            else "FAIL"
        )

        # A previously unsupported range now works.
        if (
            status == "PASS"
            and body.get("expected_range_failure")
        ):
            status = "XPASS"

        return {
            "name": body["name"],
            "status": status,
            "actual": actual,
            "errors": errors,
            "max_error": max_error,
            "file_size": output_glb.stat().st_size,
        }

    except subprocess.TimeoutExpired:
        return failed_result(
            body,
            "Blender timeout",
        )

    except OSError as error:
        return failed_result(
            body,
            str(error),
        )

    finally:
        measurements_path.unlink(missing_ok=True)


# ============================================================
# SUMMARY
# ============================================================

def print_summary(results):
    print()
    print("=" * 90)
    print("VESTORA BODY ENGINE TEST SUMMARY")
    print("=" * 90)

    columns = "".join(f"{key.upper():<12}" for key in MEASUREMENT_KEYS)
    print(f"{'BODY':<24}{'STATUS':<10}{columns}")
    for result in results:
        errors = result.get("errors", {})
        values = "".join(
            f"{errors[key]:<12.3f}" if key in errors else f"{'-':<12}"
            for key in MEASUREMENT_KEYS
        )
        print(f"{result['name']:<24}{result['status']:<10}{values}")

    counts = {
        status: sum(
            result["status"] == status
            for result in results
        )
        for status in (
            "PASS",
            "FAIL",
            "XFAIL",
            "XPASS",
        )
    }

    print()
    print(f"PASSED           : {counts['PASS']}")
    print(f"FAILED           : {counts['FAIL']}")
    print(f"EXPECTED FAILURES: {counts['XFAIL']}")
    print(f"UNEXPECTED PASSES: {counts['XPASS']}")
    print(f"TOTAL            : {len(results)}")

    print(f"\nLogs and models: {OUTPUT_DIR}")

    return counts


# ============================================================
# MAIN
# ============================================================

def main():
    try:
        validate_environment()

    except FileNotFoundError as error:
        print(error)
        return 1

    results = []

    for body in TEST_BODIES:

        result = run_body(body)

        results.append(result)

        if "max_error" in result:
            print(
                f"RESULT: {result['status']} | "
                f"max error = "
                f"{result['max_error']:.3f} cm"
            )

        else:
            print(
                f"RESULT: {result['status']} | "
                f"{result.get('reason', 'Unknown error')}"
            )

    counts = print_summary(results)

    if counts["FAIL"] or counts["XPASS"]:
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
    
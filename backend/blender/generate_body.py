import bpy
import json
import os
import sys
import importlib


# ==================================================
# PATH SETUP
# ==================================================

SCRIPT_DIR = os.path.dirname(
    os.path.abspath(__file__)
)

BACKEND_DIR = os.path.dirname(
    SCRIPT_DIR
)

# Blender does not automatically add the script
# directory to sys.path when using --python.
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)


from anthropometry import Anthropometry

from measurement_engine import (
    measure_horizontal_circumference,
    measure_chest_circumference,
    _get_evaluated_vertex_group_z
)

# ==================================================
# VESTORA BODY ENGINE
#
# measurements.json
#       ↓
# MPFB parametric body
#       ↓
# measurement calibration
#       ↓
# GLB
# ==================================================


# ==================================================
# INPUT / OUTPUT
# ==================================================

def get_cli_argument(name):
    if "--" not in sys.argv:
        return None

    args = sys.argv[
        sys.argv.index("--") + 1:
    ]

    if name not in args:
        return None

    index = args.index(name)

    if index + 1 >= len(args):
        return None

    return args[index + 1]


MEASUREMENTS_PATH = get_cli_argument(
    "--measurements"
)

OUTPUT_PATH = get_cli_argument(
    "--output"
)

RESULT_PATH = get_cli_argument("--result")


# Fallback for manual development
if MEASUREMENTS_PATH is None:
    MEASUREMENTS_PATH = os.path.join(
        SCRIPT_DIR,
        "measurements.json"
    )

if OUTPUT_PATH is None:
    OUTPUT_PATH = os.path.join(
        BACKEND_DIR,
        "generated",
        "test_body.glb"
    )


MEASUREMENTS_PATH = os.path.abspath(
    MEASUREMENTS_PATH
)

OUTPUT_PATH = os.path.abspath(
    OUTPUT_PATH
)

# ==================================================
# MPFB IMPORT
# ==================================================

def dynamic_import(package_end, key):

    for module_name in sys.modules:

        if module_name.endswith(package_end):

            module = importlib.import_module(
                module_name
            )

            if hasattr(module, key):
                return getattr(module, key)

    raise RuntimeError(
        f"VESTORA: Could not find "
        f"{key} in {package_end}"
    )


HumanObjectProperties = dynamic_import(
    "mpfb.entities.objectproperties",
    "HumanObjectProperties"
)

TargetService = dynamic_import(
    "mpfb.services.targetservice",
    "TargetService"
)


# ==================================================
# LOAD MEASUREMENTS
# ==================================================

with open(
    MEASUREMENTS_PATH,
    "r",
    encoding="utf-8"
) as file:

    measurements = json.load(file)


MEASUREMENT_KEYS = (
    "height", "chest", "waist", "hips", "shoulders", "neck", "arm_length", "inseam"
)
requested = {key: float(measurements[key]) for key in MEASUREMENT_KEYS if key in measurements}
requested_height = requested["height"]
requested_chest = requested["chest"]
requested_waist = requested["waist"]
requested_hips = requested["hips"]


print()
print("==============================================")
print("           VESTORA BODY ENGINE")
print("==============================================")

print(
    f"Requested height : "
    f"{requested_height:.2f} cm"
)

print(
    f"Requested chest  : "
    f"{requested_chest:.2f} cm"
)

print(
    f"Requested waist  : "
    f"{requested_waist:.2f} cm"
)

print(
    f"Requested hips   : "
    f"{requested_hips:.2f} cm"
)

# ==================================================
# HUMAN
# ==================================================

obj = bpy.data.objects.get("Human")

if obj is None:
    raise RuntimeError(
        "VESTORA: Human object not found"
    )


print(
    f"Human object     : {obj.name}"
)


# ==================================================
# HEIGHT
# ==================================================

def get_height_cm():

    bpy.context.view_layer.update()

    return (
        obj.dimensions.z * 100.0
    )


def set_height(value):

    HumanObjectProperties.set_value(
        "height",
        float(value),
        entity_reference=obj
    )

    TargetService.reapply_macro_details(
        obj,
        remove_zero_weight_targets=True
    )

    bpy.context.view_layer.update()


def calibrate_height(
    requested_cm,
    tolerance_cm=0.1
):

    print()
    print(
        "---------- HEIGHT CALIBRATION ----------"
    )

    low = 0.0
    high = 1.0

    best_value = None
    best_height = None
    best_error = float("inf")

    for iteration in range(20):

        mid = (
            low + high
        ) / 2.0

        set_height(mid)

        current = get_height_cm()

        error = abs(
            current - requested_cm
        )

        print(
            f"{iteration + 1:02d}: "
            f"MPFB={mid:.6f} -> "
            f"{current:.2f} cm "
            f"(error={error:.3f})"
        )

        if error < best_error:

            best_error = error
            best_value = mid
            best_height = current

        if error <= tolerance_cm:
            break

        if current < requested_cm:
            low = mid

        else:
            high = mid


    if best_value is None:

        raise RuntimeError(
            "VESTORA: Height calibration failed"
        )


    # Apply best result
    set_height(best_value)

    final_height = get_height_cm()


    print()
    print("HEIGHT RESULT")

    print(
        f"Requested : "
        f"{requested_cm:.2f} cm"
    )

    print(
        f"Actual    : "
        f"{final_height:.2f} cm"
    )

    print(
        f"MPFB      : "
        f"{best_value:.6f}"
    )

    print(
        f"Error     : "
        f"{abs(final_height-requested_cm):.3f} cm"
    )


    return {
        "requested": requested_cm,
        "actual": final_height,
        "mpfb": best_value,
        "error": abs(
            final_height - requested_cm
        )
    }


# ==================================================
# WAIST
# ==================================================

WAIST_INCR_TARGET = (
    "measure-waist-circ-incr"
)

WAIST_DECR_TARGET = (
    "measure-waist-circ-decr"
)


def get_waist_measurement_z():
    """Locate the waist on the evaluated torso as leg proportions change."""
    return _get_evaluated_vertex_group_z(obj, "joint-spine-3")


def set_waist_targets(
    incr=0.0,
    decr=0.0
):

    TargetService.set_target_value(
        obj,
        WAIST_INCR_TARGET,
        float(incr)
    )

    TargetService.set_target_value(
        obj,
        WAIST_DECR_TARGET,
        float(decr)
    )

    bpy.context.view_layer.update()


def set_waist_incr(value):
    set_waist_targets(incr=value)


def measure_waist():

    waist_z = get_waist_measurement_z()

    return measure_horizontal_circumference(
        obj,
        waist_z
    )


def calibrate_waist(
    requested_cm,
    tolerance_cm=0.1
):
    print()
    print(
        "---------- WAIST CALIBRATION ----------"
    )

    if not TargetService.has_target(
        obj,
        WAIST_INCR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Waist INCR target "
            "is not available"
        )

    if not TargetService.has_target(
        obj,
        WAIST_DECR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Waist DECR target "
            "is not available"
        )

    # ------------------------------------------
    # Start from neutral waist
    # ------------------------------------------

    set_waist_targets()

    initial_waist = measure_waist()
    waist_z = get_waist_measurement_z()

    initial_error = abs(
        initial_waist - requested_cm
    )

    print(
        f"Measurement Z : "
        f"{waist_z:.4f} m"
    )

    print(
        f"Initial waist : "
        f"{initial_waist:.2f} cm"
    )

    print(
        f"Requested     : "
        f"{requested_cm:.2f} cm"
    )

    # ------------------------------------------
    # Already within tolerance
    # ------------------------------------------

    if initial_error <= tolerance_cm:

        print()
        print("WAIST RESULT")

        print(
            f"Requested : "
            f"{requested_cm:.2f} cm"
        )

        print(
            f"Actual    : "
            f"{initial_waist:.2f} cm"
        )

        print(
            "Direction : neutral"
        )

        print(
            "Target    : 0.000000"
        )

        print(
            f"Error     : "
            f"{initial_error:.3f} cm"
        )

        return {
            "requested": requested_cm,
            "actual": initial_waist,
            "target": 0.0,
            "direction": "neutral",
            "error": initial_error,
            "z": waist_z
        }

    # ------------------------------------------
    # Decide direction and check target range
    # ------------------------------------------

    if requested_cm > initial_waist:
        direction = "INCR"
    else:
        direction = "DECR"

    def apply_waist(value):
        if direction == "INCR":
            set_waist_targets(incr=value, decr=0.0)
        else:
            set_waist_targets(incr=0.0, decr=value)

    apply_waist(1.0)

    limit_waist = measure_waist()

    print(
        f"{direction} limit   : "
        f"{limit_waist:.2f} cm"
    )

    if (
        (direction == "INCR" and requested_cm > limit_waist)
        or (direction == "DECR" and requested_cm < limit_waist)
    ):
        set_waist_targets()

        raise RuntimeError(
            f"VESTORA: Requested waist "
            f"{requested_cm:.2f} cm exceeds "
            f"current {direction} target range "
            f"({limit_waist:.2f} cm)."
        )

    # ------------------------------------------
    # Binary search
    # ------------------------------------------

    low = 0.0
    high = 1.0

    best_value = 0.0
    best_waist = initial_waist
    best_error = initial_error

    for iteration in range(20):

        mid = (
            low + high
        ) / 2.0

        apply_waist(mid)

        # --------------------------------------
        # Measure current waist
        # --------------------------------------

        try:
            current = measure_waist()

        except RuntimeError as measurement_error:

            if (
                "No torso contour found"
                not in str(measurement_error)
            ):
                raise

            print(
                f"{iteration + 1:02d}: "
                f"{direction}={mid:.6f} -> "
                f"measurement failed"
            )

            print(
                f"DEBUG: {measurement_error}"
            )

            # The current deformation produced
            # an unstable contour.
            #
            # Continue searching toward the
            # smaller deformation range.
            high = mid

            continue

        # --------------------------------------
        # Valid measurement
        # --------------------------------------

        error = abs(
            current - requested_cm
        )

        print(
            f"{iteration + 1:02d}: "
            f"{direction}={mid:.6f} -> "
            f"{current:.2f} cm "
            f"(error={error:.3f})"
        )

        # --------------------------------------
        # Save best result
        # --------------------------------------

        if error < best_error:

            best_error = error
            best_value = mid
            best_waist = current

        # --------------------------------------
        # Target reached
        # --------------------------------------

        if error <= tolerance_cm:
            break

        # --------------------------------------
        # Binary search direction
        # --------------------------------------

        if direction == "INCR":
            if current < requested_cm:
                low = mid
            else:
                high = mid
        else:
            # More DECR => smaller waist
            if current > requested_cm:
                low = mid
            else:
                high = mid

    # ------------------------------------------
    # Apply best result
    # ------------------------------------------

    apply_waist(
        best_value
    )

    final_waist = measure_waist()

    final_error = abs(
        final_waist - requested_cm
    )

    print()
    print("WAIST RESULT")

    print(
        f"Requested : "
        f"{requested_cm:.2f} cm"
    )

    print(
        f"Actual    : "
        f"{final_waist:.2f} cm"
    )

    print(
        f"Direction : {direction}"
    )

    print(
        f"Target    : "
        f"{best_value:.6f}"
    )

    print(
        f"Error     : "
        f"{final_error:.3f} cm"
    )

    return {
        "requested": requested_cm,
        "actual": final_waist,
        "target": best_value,
        "direction": direction,
        "error": final_error,
        "z": waist_z
    }

# ==================================================
# CHEST
# ==================================================

CHEST_INCR_TARGET = "measure-bust-circ-incr"
CHEST_DECR_TARGET = "measure-bust-circ-decr"


def set_chest_targets(
    incr=0.0,
    decr=0.0
):
    TargetService.set_target_value(
        obj,
        CHEST_INCR_TARGET,
        float(incr)
    )

    TargetService.set_target_value(
        obj,
        CHEST_DECR_TARGET,
        float(decr)
    )

    bpy.context.view_layer.update()


def measure_chest():
    return measure_chest_circumference(obj)


def calibrate_chest(
    requested_cm,
    tolerance_cm=0.1
):
    print()
    print(
        "---------- CHEST CALIBRATION ----------"
    )

    if not TargetService.has_target(
        obj,
        CHEST_INCR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Chest INCR target "
            "is not available"
        )

    if not TargetService.has_target(
        obj,
        CHEST_DECR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Chest DECR target "
            "is not available"
        )

    # Neutral chest
    set_chest_targets()

    initial_chest = measure_chest()

    print(
        f"Initial chest : "
        f"{initial_chest:.2f} cm"
    )

    print(
        f"Requested     : "
        f"{requested_cm:.2f} cm"
    )

    initial_error = abs(
        initial_chest - requested_cm
    )

    if initial_error <= tolerance_cm:
        print()
        print("CHEST RESULT")
        print(
            f"Requested : {requested_cm:.2f} cm"
        )
        print(
            f"Actual    : {initial_chest:.2f} cm"
        )
        print("Target    : neutral")
        print(
            f"Error     : {initial_error:.3f} cm"
        )

        return {
            "requested": requested_cm,
            "actual": initial_chest,
            "target": 0.0,
            "direction": "neutral",
            "error": initial_error
        }

    # Decide direction
    if requested_cm > initial_chest:
        target_name = CHEST_INCR_TARGET
        direction = "INCR"
    else:
        target_name = CHEST_DECR_TARGET
        direction = "DECR"

    # Check maximum available deformation
    if direction == "INCR":
        set_chest_targets(
            incr=1.0,
            decr=0.0
        )
    else:
        set_chest_targets(
            incr=0.0,
            decr=1.0
        )

    limit_chest = measure_chest()

    print(
        f"{direction} limit   : "
        f"{limit_chest:.2f} cm"
    )

    if (
        direction == "INCR"
        and requested_cm > limit_chest
    ):
        set_chest_targets()

        raise RuntimeError(
            f"VESTORA: Requested chest "
            f"{requested_cm:.2f} cm exceeds "
            f"INCR target range "
            f"({limit_chest:.2f} cm)."
        )

    if (
        direction == "DECR"
        and requested_cm < limit_chest
    ):
        set_chest_targets()

        raise RuntimeError(
            f"VESTORA: Requested chest "
            f"{requested_cm:.2f} cm exceeds "
            f"DECR target range "
            f"({limit_chest:.2f} cm)."
        )

    # Binary search
    low = 0.0
    high = 1.0

    best_value = 0.0
    best_chest = initial_chest
    best_error = initial_error

    for iteration in range(20):

        mid = (low + high) / 2.0

        if direction == "INCR":
            set_chest_targets(
                incr=mid,
                decr=0.0
            )
        else:
            set_chest_targets(
                incr=0.0,
                decr=mid
            )

        current = measure_chest()

        error = abs(
            current - requested_cm
        )

        print(
            f"{iteration + 1:02d}: "
            f"{direction}={mid:.6f} -> "
            f"{current:.2f} cm "
            f"(error={error:.3f})"
        )

        if error < best_error:
            best_error = error
            best_value = mid
            best_chest = current

        if error <= tolerance_cm:
            break

        if direction == "INCR":

            if current < requested_cm:
                low = mid
            else:
                high = mid

        else:

            # More DECR => smaller chest
            if current > requested_cm:
                low = mid
            else:
                high = mid

    # Apply best result
    if direction == "INCR":
        set_chest_targets(
            incr=best_value,
            decr=0.0
        )
    else:
        set_chest_targets(
            incr=0.0,
            decr=best_value
        )

    final_chest = measure_chest()

    print()
    print("CHEST RESULT")

    print(
        f"Requested : "
        f"{requested_cm:.2f} cm"
    )

    print(
        f"Actual    : "
        f"{final_chest:.2f} cm"
    )

    print(
        f"Direction : {direction}"
    )

    print(
        f"Target    : "
        f"{best_value:.6f}"
    )

    print(
        f"Error     : "
        f"{abs(final_chest-requested_cm):.3f} cm"
    )

    return {
        "requested": requested_cm,
        "actual": final_chest,
        "target": best_value,
        "direction": direction,
        "error": abs(
            final_chest - requested_cm
        )
    }



# ==================================================
# HIPS
# ==================================================

HIPS_INCR_TARGET = "measure-hips-circ-incr"
HIPS_DECR_TARGET = "measure-hips-circ-decr"


def set_hips_targets(
    incr=0.0,
    decr=0.0
):
    TargetService.set_target_value(
        obj,
        HIPS_INCR_TARGET,
        float(incr)
    )

    TargetService.set_target_value(
        obj,
        HIPS_DECR_TARGET,
        float(decr)
    )

    bpy.context.view_layer.update()


def get_hips_measurement_z():
    return _get_evaluated_vertex_group_z(
        obj,
        "joint-pelvis"
    )


def measure_hips():

    hips_z = get_hips_measurement_z()

    return measure_horizontal_circumference(
        obj,
        hips_z
    )


def calibrate_hips(
    requested_cm,
    tolerance_cm=0.1
):
    print()
    print(
        "---------- HIPS CALIBRATION ----------"
    )

    if not TargetService.has_target(
        obj,
        HIPS_INCR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Hips INCR target "
            "is not available"
        )

    if not TargetService.has_target(
        obj,
        HIPS_DECR_TARGET
    ):
        raise RuntimeError(
            "VESTORA: Hips DECR target "
            "is not available"
        )

    # Neutral hips targets.
    # Existing height / waist / chest remain applied.
    set_hips_targets()

    hips_z = get_hips_measurement_z()
    initial_hips = measure_hips()

    print(
        f"Measurement Z : "
        f"{hips_z:.4f} m"
    )

    print(
        f"Initial hips  : "
        f"{initial_hips:.2f} cm"
    )

    print(
        f"Requested     : "
        f"{requested_cm:.2f} cm"
    )

    initial_error = abs(
        initial_hips - requested_cm
    )

    if initial_error <= tolerance_cm:

        print()
        print("HIPS RESULT")

        print(
            f"Requested : {requested_cm:.2f} cm"
        )

        print(
            f"Actual    : {initial_hips:.2f} cm"
        )

        print("Target    : neutral")

        print(
            f"Error     : {initial_error:.3f} cm"
        )

        return {
            "requested": requested_cm,
            "actual": initial_hips,
            "target": 0.0,
            "direction": "neutral",
            "error": initial_error,
            "z": hips_z
        }

    if requested_cm > initial_hips:
        direction = "INCR"
    else:
        direction = "DECR"

    # Find reachable limit.
    if direction == "INCR":
        set_hips_targets(
            incr=1.0,
            decr=0.0
        )
    else:
        set_hips_targets(
            incr=0.0,
            decr=1.0
        )

    limit_hips = measure_hips()

    print(
        f"{direction} limit   : "
        f"{limit_hips:.2f} cm"
    )

    if (
        direction == "INCR"
        and requested_cm > limit_hips
    ):
        set_hips_targets()

        raise RuntimeError(
            f"VESTORA: Requested hips "
            f"{requested_cm:.2f} cm exceeds "
            f"INCR target range "
            f"({limit_hips:.2f} cm)."
        )

    if (
        direction == "DECR"
        and requested_cm < limit_hips
    ):
        set_hips_targets()

        raise RuntimeError(
            f"VESTORA: Requested hips "
            f"{requested_cm:.2f} cm exceeds "
            f"DECR target range "
            f"({limit_hips:.2f} cm)."
        )

    # Binary search
    low = 0.0
    high = 1.0

    best_value = 0.0
    best_hips = initial_hips
    best_error = initial_error

    for iteration in range(20):

        mid = (low + high) / 2.0

        if direction == "INCR":
            set_hips_targets(
                incr=mid,
                decr=0.0
            )
        else:
            set_hips_targets(
                incr=0.0,
                decr=mid
            )

        current = measure_hips()

        error = abs(
            current - requested_cm
        )

        print(
            f"{iteration + 1:02d}: "
            f"{direction}={mid:.6f} -> "
            f"{current:.2f} cm "
            f"(error={error:.3f})"
        )

        if error < best_error:
            best_error = error
            best_value = mid
            best_hips = current

        if error <= tolerance_cm:
            break

        if direction == "INCR":

            if current < requested_cm:
                low = mid
            else:
                high = mid

        else:

            # More DECR => smaller circumference.
            if current > requested_cm:
                low = mid
            else:
                high = mid

    # Apply best result.
    if direction == "INCR":
        set_hips_targets(
            incr=best_value,
            decr=0.0
        )
    else:
        set_hips_targets(
            incr=0.0,
            decr=best_value
        )

    final_hips = measure_hips()
    final_z = get_hips_measurement_z()

    print()
    print("HIPS RESULT")

    print(
        f"Requested : "
        f"{requested_cm:.2f} cm"
    )

    print(
        f"Actual    : "
        f"{final_hips:.2f} cm"
    )

    print(
        f"Direction : {direction}"
    )

    print(
        f"Target    : "
        f"{best_value:.6f}"
    )

    print(
        f"Error     : "
        f"{abs(final_hips-requested_cm):.3f} cm"
    )

    return {
        "requested": requested_cm,
        "actual": final_hips,
        "target": best_value,
        "direction": direction,
        "error": abs(
            final_hips - requested_cm
        ),
        "z": final_z
    }

# ==================================================
# ADDITIONAL ANTHROPOMETRIC CALIBRATION
# ==================================================

anthropometry = Anthropometry(obj)
TOLERANCE_CM = 0.1
# Calibrate a little more tightly to leave room for measurement interactions.
SEARCH_TOLERANCE_CM = 0.04

def load_measurement_targets(names):
    for name in names:
        for direction in ("incr", "decr"):
            target = f"{name}-{direction}"
            if not TargetService.has_target(obj, target):
                path = TargetService.target_full_path(target)
                if not path:
                    raise RuntimeError(f"VESTORA: Measurement target not found: {target}")
                TargetService.load_target(obj, path, name=target, weight=0.0)


def set_measurement_targets(names, value):
    for name in names:
        TargetService.set_target_value(obj, f"{name}-incr", max(0.0, value))
        TargetService.set_target_value(obj, f"{name}-decr", max(0.0, -value))
    bpy.context.view_layer.update()


def calibrate_morph(name, target_cm, measure, apply):
    """Search between signed MPFB morph weights, checking both endpoints."""
    neutral = apply(0.0)
    samples = [(0.0, neutral)]
    if abs(neutral - target_cm) <= SEARCH_TOLERANCE_CM:
        return neutral
    for weight in (-1.0, 1.0):
        samples.append((weight, apply(weight)))
    samples.sort(key=lambda sample: sample[1])
    best_weight, best_measurement = min(samples, key=lambda sample: abs(sample[1] - target_cm))
    if abs(best_measurement - target_cm) <= SEARCH_TOLERANCE_CM:
        return apply(best_weight)
    if not samples[0][1] <= target_cm <= samples[-1][1]:
        apply(best_weight)
        if abs(best_measurement - target_cm) <= TOLERANCE_CM:
            return measure()
        raise RuntimeError(
            f"VESTORA: Requested {name} {target_cm:.2f} cm exceeds current target range "
            f"({samples[0][1]:.2f}–{samples[-1][1]:.2f} cm)."
        )

    lower, upper = next(
        (low, high)
        for low, high in zip(samples, samples[1:])
        if low[1] <= target_cm <= high[1]
    )
    for _ in range(20):
        weight = (lower[0] + upper[0]) / 2.0
        actual = apply(weight)
        if abs(actual - target_cm) < abs(best_measurement - target_cm):
            best_weight, best_measurement = weight, actual
        if abs(actual - target_cm) <= SEARCH_TOLERANCE_CM:
            break
        if actual < target_cm:
            lower = (weight, actual)
        else:
            upper = (weight, actual)
    apply(best_weight)
    return measure()


SHOULDER_TARGETS = ("measure-shoulder-dist",)
NECK_TARGETS = ("measure-neck-circ",)
ARM_TARGETS = ("measure-upperarm-length", "measure-lowerarm-length")
LEG_TARGETS = ("measure-upperleg-height", "measure-lowerleg-height")

for targets in (SHOULDER_TARGETS, NECK_TARGETS, ARM_TARGETS, LEG_TARGETS):
    load_measurement_targets(targets)


def calibrate_new_measurement(name, target_names, measure):
    def apply(weight):
        set_measurement_targets(target_names, weight)
        return measure()
    return calibrate_morph(name, requested[name], measure, apply)


def calibrate_height_and_inseam():
    # Leg targets extend/shorten the legs, also changing total stature.
    # Compensate with the global height morph for every evaluated leg weight.
    def apply(weight):
        set_measurement_targets(LEG_TARGETS, weight)
        calibrate_height(requested_height, SEARCH_TOLERANCE_CM)
        return anthropometry.inseam()
    calibrate_morph("inseam", requested["inseam"], anthropometry.inseam, apply)


def measure_all():
    return {
        "height": get_height_cm(),
        "chest": measure_chest(),
        "waist": measure_waist(),
        "hips": measure_hips(),
        "shoulders": anthropometry.shoulders(),
        "neck": anthropometry.neck(),
        "arm_length": anthropometry.arm_length(),
        "inseam": anthropometry.inseam(),
    }


# Older standalone CLI files may contain only the original four measurements.
# Keep the natural proportions at the requested stature for omitted fields.
additional_measurements = {
    "shoulders": anthropometry.shoulders,
    "neck": anthropometry.neck,
    "arm_length": anthropometry.arm_length,
    "inseam": anthropometry.inseam,
}
if any(key not in requested for key in additional_measurements):
    calibrate_height(requested_height, SEARCH_TOLERANCE_CM)
    for key, measure in additional_measurements.items():
        if key not in requested:
            requested[key] = measure()

# Solve stature and leg proportions first; shoulder/arm/neck targets may affect
# the torso circumference. Then refine all eight against the evaluated mesh.
calibrate_height_and_inseam()
calibrate_new_measurement("shoulders", SHOULDER_TARGETS, anthropometry.shoulders)
calibrate_new_measurement("arm_length", ARM_TARGETS, anthropometry.arm_length)
calibrate_new_measurement("neck", NECK_TARGETS, anthropometry.neck)
calibrate_waist(requested_waist, SEARCH_TOLERANCE_CM)
calibrate_chest(requested_chest, SEARCH_TOLERANCE_CM)
calibrate_hips(requested_hips, SEARCH_TOLERANCE_CM)

for refinement_pass in range(8):
    actual = measure_all()
    errors = {key: abs(actual[key] - requested[key]) for key in MEASUREMENT_KEYS}
    print(f"REFINEMENT PASS {refinement_pass + 1}: {errors}")
    if max(errors.values()) <= TOLERANCE_CM:
        break
    if errors["height"] > TOLERANCE_CM or errors["inseam"] > TOLERANCE_CM:
        calibrate_height_and_inseam()
    if errors["shoulders"] > TOLERANCE_CM:
        calibrate_new_measurement("shoulders", SHOULDER_TARGETS, anthropometry.shoulders)
    if errors["arm_length"] > TOLERANCE_CM:
        calibrate_new_measurement("arm_length", ARM_TARGETS, anthropometry.arm_length)
    if errors["neck"] > TOLERANCE_CM:
        calibrate_new_measurement("neck", NECK_TARGETS, anthropometry.neck)
    if errors["waist"] > TOLERANCE_CM:
        calibrate_waist(requested_waist, SEARCH_TOLERANCE_CM)
    if errors["chest"] > TOLERANCE_CM:
        calibrate_chest(requested_chest, SEARCH_TOLERANCE_CM)
    if errors["hips"] > TOLERANCE_CM:
        calibrate_hips(requested_hips, SEARCH_TOLERANCE_CM)

actual = measure_all()
errors = {key: abs(actual[key] - requested[key]) for key in MEASUREMENT_KEYS}
print("---------- POST-CALIBRATION CHECK ----------")
for key in MEASUREMENT_KEYS:
    print(f"{key.replace('_', ' ').title()} : {actual[key]:.4f} cm (requested {requested[key]:.2f})")

if max(errors.values()) > TOLERANCE_CM:
    worst = max(errors, key=errors.get)
    raise RuntimeError(
        f"VESTORA: Requested {worst} could not reach tolerance within the target range "
        f"(requested {requested[worst]:.2f} cm, actual {actual[worst]:.2f} cm)."
    )

# ==================================================
# CLEAN GLB EXPORT
# ==================================================

print()
print(
    "---------- CLEAN GLB EXPORT ----------"
)

os.makedirs(
    os.path.dirname(
        OUTPUT_PATH
    ),
    exist_ok=True
)

# --------------------------------------------------
# Create evaluated mesh
#
# This applies the "Hide helpers" MASK modifier.
# The original MPFB Human remains untouched.
# --------------------------------------------------

depsgraph = bpy.context.evaluated_depsgraph_get()

evaluated_obj = obj.evaluated_get(
    depsgraph
)

evaluated_mesh = bpy.data.meshes.new_from_object(
    evaluated_obj,
    depsgraph=depsgraph
)

print(
    f"Source vertices    : "
    f"{len(obj.data.vertices)}"
)

print(
    f"Export vertices    : "
    f"{len(evaluated_mesh.vertices)}"
)

# Safety check:
# Hide helpers should reduce the MPFB mesh.
if len(evaluated_mesh.vertices) >= len(obj.data.vertices):
    bpy.data.meshes.remove(
        evaluated_mesh
    )

    raise RuntimeError(
        "VESTORA: Clean export failed. "
        "Hide helpers modifier does not appear "
        "to be applied."
    )

# --------------------------------------------------
# Create temporary clean object
# --------------------------------------------------

export_obj = bpy.data.objects.new(
    "VestoraBody",
    evaluated_mesh
)

bpy.context.collection.objects.link(
    export_obj
)

export_obj.matrix_world = obj.matrix_world.copy()

# Keep only the geometric landmarks necessary for later garment fitting.
# glTF extras survive export/import without exposing the hidden helper mesh.
export_obj["vestora_fitting_landmarks"] = json.dumps(anthropometry.fitting_landmarks())

# --------------------------------------------------
# Export ONLY temporary clean body
# --------------------------------------------------

bpy.ops.object.select_all(
    action="DESELECT"
)

export_obj.select_set(True)

bpy.context.view_layer.objects.active = export_obj

bpy.ops.export_scene.gltf(
    filepath=OUTPUT_PATH,
    export_format="GLB",
    use_selection=True,
    export_extras=True
)

# --------------------------------------------------
# Remove temporary export object
# --------------------------------------------------

bpy.data.objects.remove(
    export_obj,
    do_unlink=True
)

print(
    f"Exported clean body: {OUTPUT_PATH}"
)


# ==================================================
# RESULT
# ==================================================

if RESULT_PATH:
    with open(RESULT_PATH, "w", encoding="utf-8") as file:
        json.dump({"actual_measurements": actual, "measurement_errors": errors}, file)

print("VESTORA: Body generated successfully.")

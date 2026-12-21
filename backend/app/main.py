import json
import logging
import os
import struct
import subprocess
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.blender_config import get_blender_executable


# ==================================================
# PATHS AND CONFIGURATION
# ==================================================

BACKEND_DIR = Path(__file__).resolve().parent.parent

PROJECT_ROOT = BACKEND_DIR.parent

BLENDER_DIR = BACKEND_DIR / "blender"

GENERATED_DIR = BACKEND_DIR / "generated"

BASE_HUMAN_PATH = BLENDER_DIR / "base_human.blend"

GENERATE_SCRIPT_PATH = BLENDER_DIR / "generate_body.py"

BLENDER_EXECUTABLE = get_blender_executable()

GENERATION_TIMEOUT = 180

DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:4173,http://127.0.0.1:4173"
)

CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("VESTORA_CORS_ORIGINS", DEFAULT_CORS_ORIGINS).split(",")
    if origin.strip()
]

GENERATED_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

logger = logging.getLogger("uvicorn.error")


# ==================================================
# FASTAPI
# ==================================================

app = FastAPI(
    title="VESTORA API",
    version="0.3.0",
    description=(
        "Parametric 3D body generation engine "
        "powered by Blender and MPFB2."
    ),
)


# ==================================================
# CORS
# ==================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================================================
# GENERATED FILES
# ==================================================

app.mount(
    "/generated",
    StaticFiles(
        directory=str(GENERATED_DIR)
    ),
    name="generated",
)


# ==================================================
# MODELS
# ==================================================

class BodyMeasurements(BaseModel):

    height: float = Field(
        gt=100,
        lt=250,
    )

    chest: float = Field(
        gt=40,
        lt=200,
    )

    waist: float = Field(
        gt=40,
        lt=200,
    )

    hips: float = Field(
        gt=40,
        lt=200,
    )

    shoulders: float = Field(
        gt=20,
        lt=100,
    )

    neck: float = Field(
        gt=20,
        lt=100,
    )

    arm_length: float = Field(
        gt=20,
        lt=120,
    )

    inseam: float = Field(
        gt=30,
        lt=150,
    )


# ==================================================
# ENVIRONMENT VALIDATION
# ==================================================

def get_engine_status():

    return {
        "blender_available": (
            BLENDER_EXECUTABLE.is_file()
        ),
        "base_model_available": (
            BASE_HUMAN_PATH.is_file()
        ),
        "generator_available": (
            GENERATE_SCRIPT_PATH.is_file()
        ),
    }


def validate_environment():

    status = get_engine_status()

    missing = [
        name
        for name, available in status.items()
        if not available
    ]

    if missing:

        logger.error(
            "VESTORA: Missing engine resources: %s",
            missing,
        )

        raise HTTPException(
            status_code=503,
            detail={
                "message": "Body Engine is not configured",
                "missing": missing,
            },
        )


# ==================================================
# GLB VALIDATION
# ==================================================

def validate_glb(path: Path) -> bool:

    if not path.is_file():
        return False

    file_size = path.stat().st_size

    if file_size < 12:
        return False

    with path.open("rb") as file:
        header = file.read(12)

    magic, version, declared_size = struct.unpack(
        "<4sII",
        header,
    )

    return (
        magic == b"glTF"
        and version == 2
        and declared_size == file_size
    )


# ==================================================
# ERROR HANDLING
# ==================================================

def extract_blender_error(output: str) -> str:

    for line in reversed(output.splitlines()):

        if "RuntimeError:" in line:
            return line.strip()

    return "Blender body generation failed"


# ==================================================
# HEALTH CHECK
# ==================================================

@app.get("/api/health")
def health():

    engine_status = get_engine_status()

    return {
        "status": "ok",
        "service": "VESTORA Body Engine",
        "version": "0.3.0",
        "body_engine_ready": all(
            engine_status.values()
        ),
        "components": engine_status,
    }


# ==================================================
# BODY GENERATION
# ==================================================

@app.post("/api/body/generate")
def generate_body(
    measurements: BodyMeasurements,
):

    validate_environment()

    body_id = uuid.uuid4().hex

    output_path = (
        GENERATED_DIR / f"body_{body_id}.glb"
    )

    measurements_data = measurements.model_dump()

    generation_successful = False

    logger.info(
        "VESTORA: Starting body generation | ID=%s",
        body_id,
    )

    try:

        # ------------------------------------------
        # Temporary measurement file
        # ------------------------------------------

        with tempfile.TemporaryDirectory(
            prefix="vestora_"
        ) as temp_dir:

            measurements_path = (
                Path(temp_dir) / "measurements.json"
            )
            result_path = Path(temp_dir) / "result.json"

            with measurements_path.open(
                "w",
                encoding="utf-8",
            ) as file:

                json.dump(
                    measurements_data,
                    file,
                    indent=2,
                )

            # --------------------------------------
            # Blender command
            # --------------------------------------

            command = [
                str(BLENDER_EXECUTABLE),

                "--background",

                str(BASE_HUMAN_PATH),

                "--python-exit-code",
                "1",

                "--python",
                str(GENERATE_SCRIPT_PATH),

                "--",

                "--measurements",
                str(measurements_path),

                "--output",
                str(output_path),

                "--result",
                str(result_path),
            ]

            # --------------------------------------
            # Run Blender
            # --------------------------------------

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=GENERATION_TIMEOUT,
                cwd=PROJECT_ROOT,
            )

            full_output = (
                (result.stdout or "")
                + "\n"
                + (result.stderr or "")
            )

            # --------------------------------------
            # Blender errors
            # --------------------------------------

            if result.returncode != 0:

                error_message = extract_blender_error(
                    full_output
                )

                logger.error(
                    "VESTORA: Generation failed | ID=%s\n%s",
                    body_id,
                    full_output[-10000:],
                )

                # Known measurement range limitation
                if (
                    "requested" in error_message.lower()
                    and "target range" in error_message.lower()
                ):

                    raise HTTPException(
                        status_code=422,
                        detail={
                            "message": error_message,
                            "body_id": body_id,
                        },
                    )

                raise HTTPException(
                    status_code=500,
                    detail={
                        "message": (
                            "Blender body generation failed"
                        ),
                        "body_id": body_id,
                    },
                )

            # --------------------------------------
            # Verify generated GLB
            # --------------------------------------

            if not validate_glb(output_path):

                logger.error(
                    "VESTORA: Invalid GLB | ID=%s",
                    body_id,
                )

                raise HTTPException(
                    status_code=500,
                    detail={
                        "message": (
                            "Blender did not generate "
                            "a valid GLB file"
                        ),
                        "body_id": body_id,
                    },
                )

            try:
                with result_path.open("r", encoding="utf-8") as file:
                    result_data = json.load(file)
                actual_measurements = BodyMeasurements.model_validate(
                    result_data["actual_measurements"]
                ).model_dump()
                measurement_errors = {
                    key: abs(actual_measurements[key] - measurements_data[key])
                    for key in measurements_data
                }
                if max(measurement_errors.values()) > 0.1:
                    raise ValueError("Final measurements exceed tolerance")
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.error("VESTORA: Invalid measurement result | ID=%s", body_id)
                raise HTTPException(
                    status_code=500,
                    detail={"message": "Body Engine did not return valid final measurements", "body_id": body_id},
                ) from error

        # ------------------------------------------
        # Successful generation
        # ------------------------------------------

        generation_successful = True

        logger.info(
            "VESTORA: Body generated | ID=%s | Size=%s bytes",
            body_id,
            output_path.stat().st_size,
        )

        return {
            "success": True,
            "body_id": body_id,

            "model_url": (
                f"/generated/{output_path.name}"
            ),

            "measurements": measurements_data,
            "actual_measurements": actual_measurements,
            "measurement_errors": measurement_errors,
        }

    # ----------------------------------------------
    # Timeout
    # ----------------------------------------------

    except subprocess.TimeoutExpired:

        logger.error(
            "VESTORA: Generation timeout | ID=%s",
            body_id,
        )

        raise HTTPException(
            status_code=504,
            detail={
                "message": "Body generation timed out",
                "body_id": body_id,
            },
        )

    # ----------------------------------------------
    # Operating system errors
    # ----------------------------------------------

    except OSError as error:

        logger.exception(
            "VESTORA: System error | ID=%s",
            body_id,
        )

        raise HTTPException(
            status_code=500,
            detail={
                "message": "Body Engine system error",
                "body_id": body_id,
            },
        ) from error

    # ----------------------------------------------
    # Cleanup incomplete models
    # ----------------------------------------------

    finally:

        if not generation_successful:

            try:
                output_path.unlink(
                    missing_ok=True
                )

            except OSError:

                logger.exception(
                    "VESTORA: Could not remove "
                    "incomplete GLB | ID=%s",
                    body_id,
                )
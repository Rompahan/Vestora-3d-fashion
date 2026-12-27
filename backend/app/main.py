import json
import logging
import os
import struct
import subprocess
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Path as ApiPath, Request
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.app.ai_design import (
    DesignProviderError, DesignRequest, GarmentDesign, design_provider, interpret_design,
)
from backend.app.jobs import JobQueue
from backend.app.storage import GENERATED_DIR, RECORDS_DIR, clear_abandoned_fits
from backend.app.fit_records import read_record, record_path, write_record
from backend.app.tech_pack import TechPackRequest, export_tech_pack, uploaded_reference
from backend.blender_config import get_blender_executable
from backend.blender.garment_profiles import GARMENT_PROFILES


# ==================================================
# PATHS AND CONFIGURATION
# ==================================================

BACKEND_DIR = Path(__file__).resolve().parent.parent

PROJECT_ROOT = BACKEND_DIR.parent

BLENDER_DIR = BACKEND_DIR / "blender"

BASE_HUMAN_PATH = BLENDER_DIR / "base_human.blend"

GENERATE_SCRIPT_PATH = BLENDER_DIR / "generate_body.py"
FIT_SCRIPT_PATH = BLENDER_DIR / "fit_garment.py"
GARMENT_DIR = PROJECT_ROOT / "public"

BLENDER_EXECUTABLE = get_blender_executable()

GENERATION_TIMEOUT = int(os.environ.get("VESTORA_GENERATION_TIMEOUT", "180"))
BLENDER_THREADS = int(os.environ.get("VESTORA_BLENDER_THREADS", "0"))
MAX_JOBS = int(os.environ.get("VESTORA_MAX_JOBS", "16"))
FRONTEND_DIR = Path(os.environ["VESTORA_FRONTEND_DIR"]).resolve() if os.environ.get("VESTORA_FRONTEND_DIR") else None
if GENERATION_TIMEOUT < 1 or BLENDER_THREADS < 0 or MAX_JOBS < 1:
    raise ValueError("Invalid Vestora runtime limits")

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

def run_job(kind, payload):
    if kind == "body":
        return generate_body(BodyMeasurements.model_validate(payload))
    if kind == "fit":
        return fit_garment(GarmentFitRequest.model_validate(payload))
    raise ValueError("Unknown job kind")


job_queue = JobQueue(RECORDS_DIR / "jobs.sqlite3", run_job, capacity=MAX_JOBS)


@asynccontextmanager
async def lifespan(_app):
    clear_abandoned_fits(GENERATED_DIR, GENERATION_TIMEOUT)
    job_queue.start()
    try:
        yield
    finally:
        job_queue.stop()


app = FastAPI(
    lifespan=lifespan,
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

# Compress full GLB transfers only. Byte ranges refer to the uncompressed file.
generated_files = StaticFiles(directory=str(GENERATED_DIR))
compressed_files = GZipMiddleware(generated_files, minimum_size=4096, compresslevel=2)


async def serve_generated(scope, receive, send):
    headers = dict(scope["headers"])
    accepts = headers.get(b"accept-encoding", b"").lower().split(b",")
    gzip_ok = any(item.strip() == b"gzip" for item in accepts)
    handler = compressed_files if gzip_ok and b"range" not in headers else generated_files
    await handler(scope, receive, send)


app.mount(
    "/generated",
    serve_generated,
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
        "job_worker_ready": job_queue.ready,
        "garment_fitting_ready": (
            BLENDER_EXECUTABLE.is_file()
            and FIT_SCRIPT_PATH.is_file()
            and all((GARMENT_DIR / profile["file"]).is_file() for profile in GARMENT_PROFILES.values())
        ),
    }


# ==================================================
# BODY GENERATION
# ==================================================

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
                "--threads", str(BLENDER_THREADS),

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

        write_record("body", body_id, {
            "requested_cm": measurements_data,
            "actual_cm": actual_measurements,
            "errors_cm": measurement_errors,
        })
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
                output_path.unlink(missing_ok=True)
                record_path("body", body_id).unlink(missing_ok=True)

            except OSError:

                logger.exception(
                    "VESTORA: Could not remove "
                    "incomplete GLB | ID=%s",
                    body_id,
                )

# ==================================================
# GARMENT FITTING
# ==================================================

class GarmentFitRequest(BaseModel):
    body_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    garment_id: str
    simulate_cloth: bool = False
    design: GarmentDesign = Field(default_factory=GarmentDesign)


def has_fitting_landmarks(path: Path) -> bool:
    """Check for versioned geometry anchors in the body GLB JSON chunk."""
    try:
        with path.open("rb") as file:
            file.seek(12)
            length, chunk_type = struct.unpack("<II", file.read(8))
            if chunk_type != 0x4E4F534A or length > path.stat().st_size - 20:
                return False
            document = json.loads(file.read(length))
        for node in document.get("nodes", []):
            raw = node.get("extras", {}).get("vestora_fitting_landmarks")
            if isinstance(raw, str) and json.loads(raw).get("version") == 1:
                return True
    except (OSError, ValueError, TypeError, AttributeError, struct.error):
        return False
    return False


@app.get("/api/design/status")
def get_design_status():
    return {"provider": design_provider()}


@app.post("/api/design/interpret")
def interpret_garment_design(request: DesignRequest):
    try:
        return interpret_design(request)
    except DesignProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


def fit_garment(request: GarmentFitRequest):
    profile = GARMENT_PROFILES.get(request.garment_id)
    if profile is None:
        raise HTTPException(status_code=422, detail="Unknown garment")

    body_path = GENERATED_DIR / f"body_{request.body_id}.glb"
    if not validate_glb(body_path):
        raise HTTPException(status_code=404, detail="Generated avatar not found")
    if not has_fitting_landmarks(body_path):
        raise HTTPException(status_code=409, detail="Regenerate the avatar to enable garment fitting")

    garment_path = GARMENT_DIR / profile["file"]
    if not all(path.is_file() for path in (BLENDER_EXECUTABLE, FIT_SCRIPT_PATH, garment_path)):
        raise HTTPException(status_code=503, detail="Garment fitting engine is not configured")

    fit_id = uuid.uuid4().hex
    output_path = GENERATED_DIR / f"garment_{fit_id}.glb"
    try:
        # Keep in-progress files private to this request. Publish the completed
        # GLB atomically only after validation and quality reporting.
        with tempfile.TemporaryDirectory(prefix="fitting_", dir=GENERATED_DIR) as temp_dir:
            temporary_glb = Path(temp_dir) / "fitted.glb"
            result_path = Path(temp_dir) / "fit.json"
            design_path = Path(temp_dir) / "design.json"
            design_path.write_text(request.design.model_dump_json(), encoding="utf-8")
            command = [
                str(BLENDER_EXECUTABLE),
                "--background",
                "--threads", str(BLENDER_THREADS),
                "--factory-startup",
                "--python-exit-code", "1",
                "--python", str(FIT_SCRIPT_PATH),
                "--",
                "--body", str(body_path),
                "--garment", str(garment_path),
                "--garment-id", request.garment_id,
                "--output", str(temporary_glb),
                "--result", str(result_path),
                "--design", str(design_path),
            ]
            if request.simulate_cloth:
                command.append("--simulate-cloth")
            result = subprocess.run(
                command, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=GENERATION_TIMEOUT, cwd=PROJECT_ROOT,
            )
            if result.returncode != 0 or not validate_glb(temporary_glb):
                logger.error("VESTORA: Fitting failed | ID=%s\n%s", fit_id,
                             (result.stdout + result.stderr)[-10000:])
                raise HTTPException(status_code=500, detail="Garment fitting failed")

            with result_path.open("r", encoding="utf-8") as file:
                metrics = json.load(file)
            required = ("vertices", "initial_penetrations", "remaining_penetrations", "surface_intersections", "self_intersections")
            if any(type(metrics.get(key)) is not int or metrics[key] < 0 for key in required):
                raise ValueError("Invalid fitting metrics")
            if not metrics["vertices"] or metrics["remaining_penetrations"] > metrics["vertices"]:
                raise ValueError("Invalid fitting vertex counts")
            simulation = metrics.get("cloth_simulation")
            if (
                not isinstance(simulation, dict)
                or simulation.get("requested") is not request.simulate_cloth
                or type(simulation.get("applied")) is not bool
                or (simulation["applied"] and not request.simulate_cloth)
            ):
                raise ValueError("Invalid cloth simulation status")
            if GarmentDesign.model_validate(metrics.get("design")) != request.design:
                raise ValueError("Invalid applied design")
            GarmentDesign.model_validate(metrics.get("applied_design"))
            guides = metrics.get("fitting_guides_cm")
            if not isinstance(guides, dict) or set(guides) != {
                "torso_height", "chest_width", "waist_width", "hem_width", "sleeve_l_length", "sleeve_r_length",
            } or any(type(value) not in (int, float) or not 0 < value < 500 for value in guides.values()):
                raise ValueError("Invalid fitting guide measurements")
            body_record = read_record("body", request.body_id)
            write_record("fit", fit_id, {
                "schema_version": 1,
                "fit_id": fit_id,
                "body_id": request.body_id,
                "garment_id": request.garment_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "body_measurements": body_record,
                "fit_metrics": metrics,
            })
            temporary_glb.replace(output_path)

    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="Garment fitting timed out")
    except (OSError, ValueError, TypeError, AttributeError) as error:
        logger.exception("VESTORA: Fitting system error | ID=%s", fit_id)
        raise HTTPException(status_code=500, detail="Garment fitting system error") from error

    finally:
        if not output_path.is_file():
            try:
                record_path("fit", fit_id).unlink(missing_ok=True)
            except OSError:
                logger.exception("VESTORA: Could not remove incomplete fitting record | ID=%s", fit_id)

    return {
        "success": True,
        "fit_id": fit_id,
        "body_id": request.body_id,
        "garment_id": request.garment_id,
        "model_url": f"/generated/{output_path.name}",
        "fit_metrics": metrics,
        "tech_pack_body_available": body_record is not None,
    }


@app.post("/api/tech-pack/export")
def export_fitted_tech_pack(request: TechPackRequest):
    garment_path = GENERATED_DIR / f"garment_{request.fit_id}.glb"
    if not validate_glb(garment_path):
        raise HTTPException(status_code=404, detail="Fitted garment not found")
    try:
        record = read_record("fit", request.fit_id)
    except (OSError, ValueError) as error:
        logger.exception("VESTORA: Could not read fitting record")
        raise HTTPException(status_code=500, detail="Tech Pack record unavailable") from error
    if record is None:
        raise HTTPException(status_code=409, detail="Run fitting again to create a Tech Pack for this garment")
    if record.get("fit_id") != request.fit_id or record.get("schema_version") != 1:
        raise HTTPException(status_code=409, detail="Run fitting again to refresh the Tech Pack record")
    try:
        reference = uploaded_reference(request.fabric_reference)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        content, filename, media_type = export_tech_pack(record, garment_path, request.format, reference)
    except (OSError, ValueError, KeyError, TypeError) as error:
        logger.exception("VESTORA: Tech Pack export failed | ID=%s", request.fit_id)
        raise HTTPException(status_code=500, detail="Tech Pack export failed") from error
    return Response(content=content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
    })


@app.get("/api/ready")
def readiness():
    status = health()
    ready = (status["body_engine_ready"] and status["garment_fitting_ready"] and job_queue.ready
             and os.access(GENERATED_DIR, os.W_OK) and os.access(RECORDS_DIR, os.W_OK))
    if not ready:
        raise HTTPException(503, "Vestora is not ready")
    return {"status": "ready"}


@app.post("/api/jobs/body", status_code=202)
def submit_body(measurements: BodyMeasurements):
    return job_queue.submit("body", measurements.model_dump())


@app.get("/api/preview/storage")
def preview_storage():
    # The authenticated Spark wrapper supplies the quota on that deployment.
    return None


@app.post("/api/jobs/fit", status_code=202)
def submit_fit(request: GarmentFitRequest):
    return job_queue.submit("fit", request.model_dump())


@app.get("/api/jobs/{job_id}")
def get_job(response: Response, job_id: str = ApiPath(pattern=r"^[0-9a-f]{32}$")):
    response.headers["Cache-Control"] = "no-store"
    return job_queue.status(job_id)


def complete_job(kind, payload):
    # Preserve the original synchronous HTTP contract for existing API clients.
    # Both old and new entry points use the same bounded Blender worker.
    identifier = job_queue.submit(kind, payload)["job_id"]
    while True:
        job = job_queue.status(identifier)
        if job["status"] == "succeeded":
            return job["result"]
        if job["status"] == "failed":
            raise HTTPException(job["status_code"], job["error"])
        time.sleep(0.25)


@app.post("/api/body/generate")
def generate_body_http(measurements: BodyMeasurements):
    return complete_job("body", measurements.model_dump())


@app.post("/api/garment/fit")
def fit_garment_http(request: GarmentFitRequest):
    return complete_job("fit", request.model_dump())


if FRONTEND_DIR is not None:
    if not (FRONTEND_DIR / "index.html").is_file():
        raise RuntimeError("VESTORA_FRONTEND_DIR has no production build")

    @app.get("/{path:path}", include_in_schema=False)
    def serve_frontend(path: str, request: Request):
        # API typos and missing assets keep normal 404 semantics. Browser
        # navigation to React Router routes receives the same index.html.
        if path.split("/", 1)[0] in {"api", "generated"}:
            raise HTTPException(404, "Not found")
        target = (FRONTEND_DIR / path).resolve()
        if not target.is_relative_to(FRONTEND_DIR):
            raise HTTPException(404, "Not found")
        if target.is_file():
            return FileResponse(target, headers={"Cache-Control": "no-cache"} if target.name == "index.html" else None)
        if not path or ("text/html" in request.headers.get("accept", "") and not Path(path).suffix):
            return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})
        raise HTTPException(404, "Not found")

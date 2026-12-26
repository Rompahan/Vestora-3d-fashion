"""Password-protected single-user preview, including all static files."""
import asyncio
import base64
import logging
import os
import secrets
import shutil
from pathlib import Path

from starlette.responses import PlainTextResponse, JSONResponse

from backend.app.main import app as vestora
from backend.app.storage import DATA_DIR
from check_site import check_site

password = os.environ.pop("VESTORA_PASSWORD", "")
if not password:
    password = (Path.home() / ".vestora-password").read_text().strip()
if len(password) < 16:
    raise RuntimeError("Set a preview password of at least 16 characters")
auth = b"Basic " + base64.b64encode(("preview:" + password).encode())
del password


async def probe():
    # Yield until Uvicorn starts accepting requests after lifespan startup.
    url = "http://127.0.0.1:" + os.environ.get("PORT", "8000")
    for attempt in range(5):
        await asyncio.sleep(1)
        try:
            await asyncio.to_thread(check_site, url, auth)
            return
        except OSError:
            if attempt == 4:
                logging.exception("Spark release check unavailable")
        except Exception:
            logging.exception("Spark release check failed")
            return


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        task = asyncio.create_task(probe())
        try:
            return await vestora(scope, receive, send)
        finally:
            task.cancel()
    if scope["type"] != "http":
        return await vestora(scope, receive, send)
    if not secrets.compare_digest(dict(scope["headers"]).get(b"authorization", b""), auth):
        response = PlainTextResponse("Login required", 401, headers={"WWW-Authenticate": 'Basic realm="Vestora"'})
        return await response(scope, receive, send)
    report = scope["method"] == "GET" and scope["path"] == "/api/preview/storage"
    if report or scope["method"] == "POST" and scope["path"] in {
        "/api/jobs/body", "/api/jobs/fit", "/api/body/generate", "/api/garment/fit"
    }:
        used = 0
        for path in DATA_DIR.rglob("*"):
            try:
                used += path.stat().st_size
            except FileNotFoundError:
                continue  # Temporary fitting files may disappear during polling.
        limit = 200_000_000
        # Leave room for two concurrent preview jobs and their records.
        full = used + 16_000_000 > limit or shutil.disk_usage(DATA_DIR).free < 120_000_000
        if report:
            return await JSONResponse({"used": used, "limit": limit, "full": full},
                                      headers={"Cache-Control": "no-store"})(scope, receive, send)
        if full:
            return await PlainTextResponse("Preview storage full", 507)(scope, receive, send)

    async def private(message):
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
            message["headers"] = headers + [(b"cache-control", b"private, no-store")]
        await send(message)

    await vestora(scope, receive, private)

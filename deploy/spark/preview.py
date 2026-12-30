"""Password-protected single-user preview, including all static files."""
import asyncio
import base64
import logging
import os
import secrets
from functools import partial
from contextlib import closing
from pathlib import Path

from starlette.responses import PlainTextResponse, JSONResponse

from backend.app.main import app as vestora, job_queue
from backend.app.preview_storage import admit, compact, usage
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
        await asyncio.to_thread(compact, DATA_DIR)
        job_queue.admission = partial(admit, DATA_DIR)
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
    if report:
        def report_usage():
            with closing(job_queue.connect()) as db:
                active = db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
            return usage(DATA_DIR, active)
        return await JSONResponse(await asyncio.to_thread(report_usage),
                                  headers={"Cache-Control": "no-store"})(scope, receive, send)

    async def private(message):
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
            message["headers"] = headers + [(b"cache-control", b"private, no-store")]
        await send(message)

    await vestora(scope, receive, private)

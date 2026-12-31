"""Space management for the single-user Spark installation only."""
import hashlib
import json
import os
import re
import shutil
import tempfile

from fastapi import HTTPException

LIMIT = 200_000_000
JOB_BYTES = 8_000_000


def compact(root):
    """Link byte-identical immutable models. Run before the worker starts."""
    seen = {}
    for path in (root / "generated").glob("*.glb"):
        if not re.fullmatch(r"(body|garment)_[0-9a-f]{32}\.glb", path.name):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as stream:
                key = hashlib.file_digest(stream, "sha256").digest()
            other = seen.setdefault(key, path)
            if path.samefile(other):
                continue
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                link = os.path.join(tmp, "duplicate")
                os.link(other, link)
                os.replace(link, path)
        except OSError:
            continue  # Read-only filesystems or volumes without hard links.


def usage(root, active=0):
    sizes = {}
    for path in root.rglob("*"):
        try:
            st = path.lstat()
            sizes[st.st_dev, st.st_ino] = st.st_size
        except FileNotFoundError:
            continue
    used = sum(sizes.values())
    reserve = JOB_BYTES * (1 + active)
    return dict(used=used, limit=LIMIT, reserve=reserve,
                full=used + reserve > LIMIT or shutil.disk_usage(root).free < 120_000_000)


def admit(root, db, kind, payload, active, job_id):
    # Called inside the same BEGIN IMMEDIATE as the queue insert. Only reuse
    # completed jobs from this geometry revision, including after a restart.
    db.execute("CREATE TABLE IF NOT EXISTS preview_cache (job TEXT PRIMARY KEY, revision TEXT)")
    revision = "mpfb-fit-v13"
    rows = db.execute("""SELECT id, result FROM jobs JOIN preview_cache ON job=id
        WHERE revision=? AND kind=? AND payload=? AND status='succeeded'
        ORDER BY created_at DESC""", (revision, kind, json.dumps(payload, allow_nan=False)))
    for identifier, result in rows:
        data = json.loads(result)
        token = data[kind + "_id"]
        prefix = "garment" if kind == "fit" else "body"
        model = root / "generated" / f"{prefix}_{token}.glb"
        record = root / "generated_records" / f"{kind}_{token}.json"
        if model.is_file() and model.stat().st_size and record.is_file():
            return identifier
    if usage(root, active)["full"]:
        raise HTTPException(507, "Preview storage full")
    db.execute("INSERT INTO preview_cache VALUES (?, ?)", (job_id, revision))
    return None

"""Filesystem locations shared by local and container deployments."""

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("VESTORA_DATA_DIR", str(BACKEND_DIR))).expanduser().resolve()
GENERATED_DIR = DATA_DIR / "generated"
RECORDS_DIR = DATA_DIR / "generated_records"


def clear_abandoned_fits(directory, max_job_seconds):
    """Only remove stale private workspaces left after an interrupted fit."""
    import re
    import time

    cutoff = time.time() - max(86400, max_job_seconds * 2)
    allowed = {"design.json", "fit.json", "fitted.glb"}
    removed = 0
    for folder in directory.glob("fitting_*"):
        if not re.fullmatch(r"fitting_[a-z0-9_]{8}", folder.name):
            continue
        try:
            if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mtime >= cutoff:
                continue
            items = list(folder.iterdir())
            if any(p.name not in allowed or p.is_symlink() or not p.is_file()
                   or p.stat().st_mtime >= cutoff for p in items):
                continue
            for path in items:
                path.unlink()
            folder.rmdir()
            removed += 1
        except OSError:
            continue  # Another worker may already have reclaimed the workspace.
    return removed

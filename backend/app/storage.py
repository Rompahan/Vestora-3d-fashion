"""Filesystem locations shared by local and container deployments."""

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("VESTORA_DATA_DIR", str(BACKEND_DIR))).expanduser().resolve()
GENERATED_DIR = DATA_DIR / "generated"
RECORDS_DIR = DATA_DIR / "generated_records"

"""Immutable private metadata for completed body and fitting jobs."""

import json
import tempfile
from pathlib import Path

RECORDS_DIR = Path(__file__).resolve().parents[1] / "generated_records"


def record_path(kind, identifier):
    return RECORDS_DIR / f"{kind}_{identifier}.json"


def write_record(kind, identifier, data):
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    # A reader can only see the complete snapshot, even on concurrent exports.
    with tempfile.TemporaryDirectory(dir=RECORDS_DIR) as directory:
        path = Path(directory) / "record.json"
        path.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        path.replace(record_path(kind, identifier))


def read_record(kind, identifier):
    try:
        return json.loads(record_path(kind, identifier).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None

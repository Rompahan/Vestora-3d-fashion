"""Offline Spark maintenance. Run with the app stopped and a private backup."""
import argparse
import hashlib
import os
import re
import time
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def archived_pairs(root, backup, days):
    if days < 1 or backup.is_relative_to(root) or root.is_relative_to(backup):
        raise ValueError("Use a separate backup and a retention period of at least one day")
    cutoff = time.time() - days * 86400
    for model in (root / "generated").glob("garment_*.glb"):
        match = re.fullmatch(r"garment_([a-f0-9]{32})", model.stem)
        if not match:
            continue
        record = root / "generated_records" / f"fit_{match[1]}.json"
        pair = (model, record)
        for path in pair:
            copy = backup / path.relative_to(root)
            if (not path.is_file() or path.resolve() != path or path.stat().st_mtime >= cutoff
                    or not copy.is_file() or copy.resolve() != copy or copy.samefile(path)
                    or digest(copy) != digest(path)):
                break
        else:
            yield pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = Path(os.environ.get("VESTORA_DATA_DIR", "~/.vestora-data")).expanduser().resolve()
    total = 0
    for pair in archived_pairs(root, args.backup.resolve(), args.days):
        total += sum(path.stat().st_size for path in pair)
        print(pair[0].name)
        if args.apply:
            for path in pair:
                path.unlink()
    print("Removed bytes" if args.apply else "Eligible bytes", total)


if __name__ == "__main__":
    main()

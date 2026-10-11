"""Download the Open Food Facts bulk CSV export.

Why the CSV and not the JSONL: the JSONL is ~13 GB and holds nested data we
don't use (parsed ingredient trees, per-language variants, image metadata).
The CSV is ~1.3 GB and was checked to contain all 17 fields the recommender
needs, including ingredients_tags -- the language-independent tags that catch
things like palm oil written in Arabic.

The file is a disposable intermediate: download it, filter it into small
per-category parquet files, delete it. It lives under data/dump/, which
.gitignore already excludes.

Usage:
    python src/download_dump.py
"""
import sys
import time
from pathlib import Path

import requests

from fetch_category import USER_AGENT

DUMP_URL = "https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"
DUMP_DIR = Path(__file__).resolve().parent.parent / "data" / "dump"
DUMP_PATH = DUMP_DIR / "en.openfoodfacts.org.products.csv.gz"
CHUNK = 1 << 20  # 1 MiB


def main():
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT}

    # Resume a partial download rather than restarting a 1.3 GB transfer.
    have = DUMP_PATH.stat().st_size if DUMP_PATH.exists() else 0
    if have:
        headers["Range"] = f"bytes={have}-"
        print(f"Resuming from {have / 1e9:.2f} GB")

    with requests.get(DUMP_URL, headers=headers, stream=True, timeout=120) as r:
        if have and r.status_code == 416:
            print("Already complete.")
            return
        r.raise_for_status()
        remaining = int(r.headers.get("Content-Length", 0))
        total = have + remaining
        mode = "ab" if r.status_code == 206 else "wb"
        if mode == "wb":
            have = 0

        done, t0, last = have, time.perf_counter(), 0.0
        with DUMP_PATH.open(mode) as f:
            for chunk in r.iter_content(CHUNK):
                f.write(chunk)
                done += len(chunk)
                now = time.perf_counter()
                if now - last > 5:
                    last = now
                    rate = (done - have) / (now - t0) / 1e6
                    pct = f"{100 * done / total:.0f}%" if total else "?"
                    print(f"  {done / 1e9:.2f} GB  {pct}  {rate:.1f} MB/s", flush=True)

    size = DUMP_PATH.stat().st_size
    print(f"\nDone: {size / 1e9:.2f} GB -> {DUMP_PATH}")
    if total and size < total:
        print(f"WARNING: expected {total / 1e9:.2f} GB -- re-run to resume.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

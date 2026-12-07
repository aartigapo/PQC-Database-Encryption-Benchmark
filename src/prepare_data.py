"""Turn one MIMIC-IV table into the record set used by every mode.

Step 1 - see which tables are big enough:
    python src/prepare_data.py --inspect data/mimic-iv-clinical-database-demo-2.2

Step 2 - build the record file (one JSON record per line):
    python src/prepare_data.py --csv data/mimic-iv-clinical-database-demo-2.2/hosp/labevents.csv.gz --rows 100000

Each CSV row becomes one record: the row as compact JSON, encoded as UTF-8 bytes.
If the table has fewer rows than --rows, rows are reused in order until the target is reached
(each copy is still encrypted separately, with its own key material and nonce).
Works the same on the demo and on the full credentialed dataset.
"""
import argparse
import csv
import gzip
import hashlib
import json
import statistics
from pathlib import Path

from config import RECORDS_FILE


def open_csv(path: Path):
    return gzip.open(path, "rt", newline="") if path.suffix == ".gz" else open(path, newline="")


def row_to_bytes(row: dict) -> bytes:
    return json.dumps(row, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def inspect(folder: Path):
    files = sorted(list(folder.rglob("*.csv.gz")) + list(folder.rglob("*.csv")))
    print(f"{'table':45} {'rows':>10} {'avg bytes/record':>17}")
    for f in files:
        sizes = []
        with open_csv(f) as fh:
            for row in csv.DictReader(fh):
                sizes.append(len(row_to_bytes(row)))
        avg = round(statistics.mean(sizes)) if sizes else 0
        print(f"{str(f.relative_to(folder)):45} {len(sizes):>10,} {avg:>17,}")


def build(csv_path: Path, n_rows: int, out: Path):
    with open_csv(csv_path) as fh:
        source = [row_to_bytes(r) for r in csv.DictReader(fh)]
    if not source:
        raise SystemExit("No rows found in " + str(csv_path))

    out.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    sizes = []
    with open(out, "wb") as fh:
        for i in range(n_rows):
            rec = source[i % len(source)]
            fh.write(rec + b"\n")
            digest.update(rec + b"\n")
            sizes.append(len(rec))

    print(f"Source table:   {csv_path.name} ({len(source):,} rows)")
    print(f"Records:        {n_rows:,}" + (f" (source reused {n_rows / len(source):.1f}x)" if n_rows > len(source) else ""))
    print(f"Record size:    avg {statistics.mean(sizes):.0f} B, median {statistics.median(sizes):.0f} B, "
          f"min {min(sizes)} B, max {max(sizes)} B")
    print(f"Written to:     {out}")
    print(f"SHA-256:        {digest.hexdigest()}   <- put this in your Methodology / README")


def load_records(path: Path = RECORDS_FILE):
    with open(path, "rb") as fh:
        return [line.rstrip(b"\n") for line in fh if line.strip()]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inspect", type=Path, help="folder of the unzipped MIMIC-IV download")
    p.add_argument("--csv", type=Path, help="table to use, e.g. .../hosp/labevents.csv.gz")
    p.add_argument("--rows", type=int, default=100_000, help="number of records (default 100,000)")
    p.add_argument("--out", type=Path, default=RECORDS_FILE)
    a = p.parse_args()
    if a.inspect:
        inspect(a.inspect)
    elif a.csv:
        build(a.csv, a.rows, a.out)
    else:
        p.print_help()

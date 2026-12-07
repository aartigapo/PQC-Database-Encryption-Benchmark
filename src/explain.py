"""Save EXPLAIN ANALYZE output for the two statements the benchmark runs, for each mode.

    python src/explain.py

Fills the table with a sample of encrypted records first (so the SELECT has realistic data),
then runs EXPLAIN (ANALYZE, BUFFERS) on the INSERT (inside a transaction that is rolled back)
and on the SELECT-by-id. Output goes to results/explain/<mode>.txt.

Note: EXPLAIN ANALYZE shows where time goes INSIDE PostgreSQL for one statement.
Encryption happens in Python, so it never appears here; throughput and latency come from load_test.py.
"""
import sys
from pathlib import Path

import psycopg

from config import DB, MODES, RECORDS_FILE, RESULTS_DIR, ROOT
from crypto_modes import load_keys, make_mode
from prepare_data import load_records

SAMPLE = 20_000


def main():
    out_dir = RESULTS_DIR / "explain"
    out_dir.mkdir(parents=True, exist_ok=True)
    records = load_records(RECORDS_FILE)[:SAMPLE]
    keys = load_keys()

    with psycopg.connect(**DB, autocommit=True) as conn:
        conn.execute((ROOT / "sql" / "schema.sql").read_text())
        for name in MODES:
            mode = make_mode(name, keys)
            conn.execute("TRUNCATE bench_records RESTART IDENTITY")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO bench_records (mode, key_material, nonce, ciphertext) VALUES (%s,%s,%s,%s)",
                    [(name, *mode.encrypt(r)) for r in records])
            conn.execute("VACUUM ANALYZE bench_records")

            km, nonce, ct = mode.encrypt(records[0])
            lines = [f"Mode: {name}   (table holds {len(records):,} rows of this mode)", ""]

            lines.append("== INSERT (rolled back) ==")
            with conn.transaction(force_rollback=True):
                plan = conn.execute(
                    "EXPLAIN (ANALYZE, BUFFERS) INSERT INTO bench_records (mode, key_material, nonce, ciphertext) "
                    "VALUES (%s,%s,%s,%s) RETURNING id", (name, km, nonce, ct)).fetchall()
            lines += [r[0] for r in plan] + [""]

            lines.append("== SELECT by id ==")
            plan = conn.execute(
                "EXPLAIN (ANALYZE, BUFFERS) SELECT key_material, nonce, ciphertext FROM bench_records WHERE id = %s::bigint",
                (len(records) // 2,)).fetchall()
            lines += [r[0] for r in plan] + [""]

            size = conn.execute("SELECT pg_size_pretty(pg_total_relation_size('bench_records'))").fetchone()[0]
            lines.append(f"Table size with {len(records):,} rows: {size}")

            (out_dir / f"{name}.txt").write_text("\n".join(lines) + "\n")
            print(f"{name:10} table size {size:>8}  -> results/explain/{name}.txt")
        conn.execute("TRUNCATE bench_records RESTART IDENTITY")


if __name__ == "__main__":
    main()

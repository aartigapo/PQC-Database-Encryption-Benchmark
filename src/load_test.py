"""One benchmark trial: one mode at one concurrency level.

    python src/load_test.py --mode pqc --clients 100 --trial 1

What a "client" does, in a loop until time is up (one transaction):
    1. take the next record, ENCRYPT it
    2. INSERT it (one autocommit statement) and get its id back       -> write latency
    3. SELECT it back by id, DECRYPT it, check it equals the original -> read latency
Each client has its own database connection, so --clients 1000 = 1,000 open connections.

Clients are spread over several worker processes (default: one per CPU core). Inside a process,
clients take turns on one CPU core (asyncio), so encryption competes for CPU the way it would in a
real application server. Timings from the warm-up period are thrown away.

Before each trial the table is emptied (TRUNCATE), so every trial starts from the same state.
Output:
    results/raw/<run_id>/proc<k>.csv   one row per transaction (not committed to Git)
    results/runs/<run_id>.json         settings and versions for this trial
    results/summary.csv                one row per trial (appended)
"""
import argparse
import asyncio
import csv
import json
import multiprocessing as mp
import os
import platform
import statistics
import sys
import time
from datetime import datetime, timezone

import psycopg

from config import DB, KEM_ALG, MODES, RECORDS_FILE, RESULTS_DIR, ROOT, RSA_BITS

INSERT_SQL = ("INSERT INTO bench_records (mode, key_material, nonce, ciphertext) "
              "VALUES (%s, %s, %s, %s) RETURNING id")
SELECT_SQL = "SELECT key_material, nonce, ciphertext FROM bench_records WHERE id = %s::bigint"
RAW_FIELDS = ["t_start", "proc", "client", "ok", "error",
              "enc_ms", "insert_ms", "select_ms", "dec_ms", "write_ms", "read_ms", "total_ms"]


# ---------------------------------------------------------------- worker process
def worker(proc_id, client_ids, args, ready_q, start_evt, start_time, out_path):
    """Runs in its own process: opens its share of connections, then runs its clients."""
    sys.path.insert(0, str(ROOT / "src"))
    from crypto_modes import make_mode
    from prepare_data import load_records

    mode = make_mode(args.mode)
    records = load_records(RECORDS_FILE)
    asyncio.run(_run_clients(proc_id, client_ids, args, mode, records,
                             ready_q, start_evt, start_time, out_path))


async def _run_clients(proc_id, client_ids, args, mode, records, ready_q, start_evt, start_time, out_path):
    # Open connections a few at a time so 1,000 clients don't all knock at once
    sem = asyncio.Semaphore(20)

    async def connect(cid):
        async with sem:
            try:
                return cid, await psycopg.AsyncConnection.connect(**DB, autocommit=True, connect_timeout=30)
            except Exception as e:
                return cid, e

    results = await asyncio.gather(*(connect(c) for c in client_ids))
    conns = [(cid, c) for cid, c in results if not isinstance(c, Exception)]
    connect_errors = [f"{type(c).__name__}: {c}".splitlines()[0] for _, c in results if isinstance(c, Exception)]
    ready_q.put((proc_id, len(conns), connect_errors))

    # Wait until every process has its connections open, then all start together
    await asyncio.get_running_loop().run_in_executor(None, start_evt.wait)
    t0 = start_time.value
    measure_from = t0 + args.warmup
    stop_at = measure_from + args.duration
    rows = []
    n_rec = len(records)

    async def client(cid, conn):
        i = cid  # each client walks the record list from a different starting point
        while True:
            ts = time.time()
            if ts >= stop_at:
                break
            rec = records[i % n_rec]
            i += args.clients
            p0 = time.perf_counter()
            err = ""
            p1 = p2 = p3 = p4 = None
            try:
                km, nonce, ct = mode.encrypt(rec)
                p1 = time.perf_counter()
                cur = await conn.execute(INSERT_SQL, (mode.name, km, nonce, ct))
                rid = (await cur.fetchone())[0]
                p2 = time.perf_counter()
                cur = await conn.execute(SELECT_SQL, (rid,))
                row = await cur.fetchone()
                p3 = time.perf_counter()
                plain = mode.decrypt(*row)
                p4 = time.perf_counter()
                if plain != rec:
                    err = "MISMATCH"
            except Exception as e:
                err = type(e).__name__
            if ts >= measure_from:
                rows.append(_row(ts, proc_id, cid, err, p0, p1, p2, p3, p4))
            if err and conn.closed:
                break  # this client's connection is gone; stop it (the error is already counted)

    await asyncio.gather(*(client(cid, c) for cid, c in conns))
    for _, c in conns:
        await c.close()

    with open(out_path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(RAW_FIELDS)
        w.writerows(rows)


def _ms(a, b):
    return round((b - a) * 1000, 4) if a is not None and b is not None else ""


def _row(ts, proc_id, cid, err, p0, p1, p2, p3, p4):
    end = p4 if p4 is not None else time.perf_counter()
    return [round(ts, 6), proc_id, cid, 0 if err else 1, err,
            _ms(p0, p1), _ms(p1, p2), _ms(p2, p3), _ms(p3, p4),
            _ms(p0, p2), _ms(p2, p4), _ms(p0, end)]


# ---------------------------------------------------------------- main process
def pct(values, p):
    if not values:
        return ""
    values = sorted(values)
    k = (len(values) - 1) * p / 100
    f = int(k)
    c = min(f + 1, len(values) - 1)
    return round(values[f] + (values[c] - values[f]) * (k - f), 3)


def db_facts():
    with psycopg.connect(**DB) as conn:
        return {
            "server_version": conn.execute("SHOW server_version").fetchone()[0],
            "max_connections": conn.execute("SHOW max_connections").fetchone()[0],
            "shared_buffers": conn.execute("SHOW shared_buffers").fetchone()[0],
        }


def prepare_table():
    with psycopg.connect(**DB, autocommit=True) as conn:
        conn.execute((ROOT / "sql" / "schema.sql").read_text())
        conn.execute("TRUNCATE bench_records RESTART IDENTITY")
        conn.execute("CHECKPOINT")


def table_stats():
    with psycopg.connect(**DB) as conn:
        n, avg_row, size = conn.execute(
            "SELECT count(*), "
            "round(avg(octet_length(key_material) + octet_length(nonce) + octet_length(ciphertext))), "
            "pg_total_relation_size('bench_records') FROM bench_records").fetchone()
    return int(n), (float(avg_row) if avg_row is not None else None), int(size)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", required=True, choices=MODES)
    ap.add_argument("--clients", type=int, required=True)
    ap.add_argument("--trial", type=int, default=1)
    ap.add_argument("--duration", type=int, default=120, help="measured seconds (default 120)")
    ap.add_argument("--warmup", type=int, default=20, help="warm-up seconds, not measured (default 20)")
    ap.add_argument("--procs", type=int, default=0, help="worker processes (default: CPU cores)")
    args = ap.parse_args()

    if not RECORDS_FILE.exists():
        sys.exit(f"{RECORDS_FILE} not found. Run src/prepare_data.py first.")

    procs = args.procs or min(args.clients, os.cpu_count() or 1)
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}_{args.mode}_c{args.clients}_t{args.trial}"
    raw_dir = RESULTS_DIR / "raw" / run_id
    raw_dir.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "runs").mkdir(parents=True, exist_ok=True)

    prepare_table()
    print(f"[{run_id}] {args.clients} clients over {procs} processes, "
          f"{args.warmup}s warm-up + {args.duration}s measured")

    ctx = mp.get_context("spawn")
    ready_q, start_evt, start_time = ctx.Queue(), ctx.Event(), ctx.Value("d", 0.0)
    shares = [list(range(args.clients))[k::procs] for k in range(procs)]
    workers = [ctx.Process(target=worker, args=(k, shares[k], args, ready_q, start_evt, start_time,
                                                 raw_dir / f"proc{k}.csv"))
               for k in range(procs)]
    for w in workers:
        w.start()

    connected, connect_errors = 0, []
    for _ in range(procs):
        _, n, errs = ready_q.get(timeout=600)
        connected += n
        connect_errors += errs
    print(f"  connected {connected}/{args.clients}" + (f", {len(connect_errors)} failed to connect" if connect_errors else ""))

    start_time.value = time.time() + 1.0
    start_evt.set()
    for w in workers:
        w.join()
    crashed = [w.exitcode for w in workers if w.exitcode != 0]

    # ---- aggregate
    rows = []
    for f in sorted(raw_dir.glob("proc*.csv")):
        with open(f, newline="") as fh:
            rows += list(csv.DictReader(fh))
    ok = [r for r in rows if r["ok"] == "1"]
    errors = {}
    for r in rows:
        if r["ok"] != "1":
            errors[r["error"]] = errors.get(r["error"], 0) + 1
    tot = [float(r["total_ms"]) for r in ok]
    wr = [float(r["write_ms"]) for r in ok]
    rd = [float(r["read_ms"]) for r in ok]
    enc = [float(r["enc_ms"]) for r in ok]
    dec = [float(r["dec_ms"]) for r in ok]
    ins = [float(r["insert_ms"]) for r in ok]
    sel = [float(r["select_ms"]) for r in ok]
    n_rows, avg_row_bytes, table_bytes = table_stats()

    summary = {
        "run_id": run_id, "mode": args.mode, "clients": args.clients, "trial": args.trial,
        "connected": connected, "duration_s": args.duration, "transactions_ok": len(ok),
        "errors": len(rows) - len(ok) + len(connect_errors),
        "error_rate": round((len(rows) - len(ok)) / len(rows), 6) if rows else "",
        "tps": round(len(ok) / args.duration, 2),
        "p50_ms": pct(tot, 50), "p95_ms": pct(tot, 95), "p99_ms": pct(tot, 99),
        "write_p50_ms": pct(wr, 50), "write_p95_ms": pct(wr, 95), "write_p99_ms": pct(wr, 99),
        "read_p50_ms": pct(rd, 50), "read_p95_ms": pct(rd, 95), "read_p99_ms": pct(rd, 99),
        "enc_mean_ms": round(statistics.mean(enc), 4) if enc else "",
        "dec_mean_ms": round(statistics.mean(dec), 4) if dec else "",
        "insert_mean_ms": round(statistics.mean(ins), 4) if ins else "",
        "select_mean_ms": round(statistics.mean(sel), 4) if sel else "",
        "avg_stored_bytes": avg_row_bytes, "table_bytes": table_bytes,
        "error_types": ";".join(f"{k}={v}" for k, v in errors.items()),
    }

    summary_file = RESULTS_DIR / "summary.csv"
    new = not summary_file.exists()
    with open(summary_file, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(summary))
        if new:
            w.writeheader()
        w.writerow(summary)

    import cryptography, oqs
    meta = {**summary, "args": vars(args), "procs": procs, "rows_in_table": n_rows,
            "connect_errors": connect_errors[:20], "crashed_workers": crashed,
            "kem": KEM_ALG, "rsa_bits": RSA_BITS, "records_file": str(RECORDS_FILE),
            "versions": {"python": platform.python_version(), "liboqs": oqs.oqs_version(),
                         "liboqs_python": getattr(oqs, "oqs_python_version", lambda: "?")(),
                         "cryptography": cryptography.__version__, "psycopg": psycopg.__version__,
                         **db_facts()},
            "machine": {"os": platform.platform(), "cpu_count": os.cpu_count(), "processor": platform.processor()},
            "finished_utc": datetime.now(timezone.utc).isoformat()}
    (RESULTS_DIR / "runs" / f"{run_id}.json").write_text(json.dumps(meta, indent=2))

    print(f"  {summary['transactions_ok']:,} ok, {summary['errors']} errors | "
          f"{summary['tps']} TPS | p50 {summary['p50_ms']} ms, p95 {summary['p95_ms']} ms, p99 {summary['p99_ms']} ms")
    if crashed:
        print(f"  WARNING: {len(crashed)} worker process(es) crashed; see output above")


if __name__ == "__main__":
    main()

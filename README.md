# PQC Database Encryption Benchmark

How much throughput and latency does post-quantum (ML-KEM-768) and hybrid encryption add to
PostgreSQL record storage, compared with a classical RSA-2048 baseline, at 10, 100 and 1,000
concurrent connections?

| Mode | Key protection (per record) | Record encryption |
|---|---|---|
| `plain` | none (reference line: database cost only) | none |
| `classical` | RSA-2048-OAEP (SHA-256) wraps a random 32-byte secret | AES-256-GCM, key from HKDF-SHA-256 |
| `pqc` | ML-KEM-768 encapsulation (NIST FIPS 203) | AES-256-GCM, key from HKDF-SHA-256 |
| `hybrid` | both; HKDF over RSA secret + ML-KEM secret | AES-256-GCM, key from HKDF-SHA-256 |

Each transaction: encrypt a record → `INSERT ... RETURNING id` → `SELECT` it by id → decrypt → check it matches.

## Data

Records come from **MIMIC-IV** (Johnson et al., *Scientific Data* 10, 1, 2023,
https://doi.org/10.1038/s41597-022-01899-x). MIMIC-IV requires PhysioNet credentialing and a data use
agreement, so **no data is included in this repository**. The code also runs on the open-access
MIMIC-IV Clinical Database Demo (https://physionet.org/content/mimic-iv-demo/).
Each table row is stored as one record: the row as compact JSON (UTF-8).

## Requirements

- Docker (Docker Desktop on Windows, with WSL integration turned on)
- Linux or WSL2 (Ubuntu) with: `sudo apt install -y build-essential cmake git python3-venv`
- Python 3.11+

## Reproduce

```bash
# 1. Database (PostgreSQL 16, port 5433, max_connections=1100)
docker compose -f docker/docker-compose.yml up -d

# 2. Python environment (first `import oqs` builds liboqs: ~15 minutes, once)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python tests/check_env.py                 # must end with ALL GOOD

# 3. Data: put the unzipped MIMIC-IV download in data/, then
python src/prepare_data.py --inspect data/<mimic-folder>
python src/prepare_data.py --csv data/<mimic-folder>/hosp/labevents.csv.gz --rows 100000

# 4. Keys and correctness check
python src/keygen.py
python tests/test_roundtrip.py            # must end with ALL MODES PASSED

# 5. Quick trial run (about 2 minutes)
python src/run_all.py --clients 10 --trials 1 --duration 20 --warmup 5

# 6. Full experiment (4 modes x 3 levels x 3 trials, about 2 hours)
python src/run_all.py

# 7. Query plans
python src/explain.py
```

## Output

- `results/summary.csv`: one row per trial (TPS, p50/p95/p99 latency, write/read latency, error rate, stored bytes)
- `results/runs/*.json`: settings, software versions and machine details for each trial
- `results/raw/`: every transaction's timings (large; not committed)
- `results/explain/*.txt`: `EXPLAIN (ANALYZE, BUFFERS)` per mode

## Repository layout

```
docker/docker-compose.yml   PostgreSQL 16 container
sql/schema.sql              bench_records table
src/config.py               settings (database, algorithms, paths)
src/keygen.py               makes RSA-2048 and ML-KEM-768 key pairs (keys/, not committed)
src/crypto_modes.py         the four modes
src/prepare_data.py         MIMIC-IV table -> data/records.jsonl
src/load_test.py            one trial: one mode at one concurrency level
src/run_all.py              the full experiment
src/explain.py              EXPLAIN ANALYZE per mode
tests/check_env.py          environment check
tests/test_roundtrip.py     correctness and tamper check for every mode
```

## Limitations

- liboqs is a research library and is not recommended for production use.
- Keys are stored unencrypted in `keys/` for benchmarking only.
- One key encapsulation per record shows the worst-case PQC cost; real systems often reuse one data key for many records.

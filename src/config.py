"""Shared settings. Change them here or with environment variables."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Database (matches docker/docker-compose.yml)
DB = dict(
    host=os.environ.get("PGHOST", "localhost"),
    port=int(os.environ.get("PGPORT", "5433")),
    dbname=os.environ.get("PGDATABASE", "pqc_bench"),
    user=os.environ.get("PGUSER", "postgres"),
    password=os.environ.get("PGPASSWORD", "changeme"),
)

# Algorithms
KEM_ALG = "ML-KEM-768"   # PQC key encapsulation (FIPS 203)
RSA_BITS = 2048          # classical baseline

# Files
KEY_DIR = Path(os.environ.get("PQC_KEY_DIR", ROOT / "keys"))
RECORDS_FILE = Path(os.environ.get("PQC_RECORDS", ROOT / "data" / "records.jsonl"))
RESULTS_DIR = ROOT / "results"

# Modes in the study. "plain" (no encryption) is a reference line showing the database cost alone.
MODES = ["plain", "classical", "pqc", "hybrid"]

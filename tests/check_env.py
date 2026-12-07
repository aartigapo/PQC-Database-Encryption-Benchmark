"""Check the environment before anything else.

    python tests/check_env.py

Checks: liboqs + ML-KEM-768 work, the database is reachable, max_connections is high enough.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import oqs
import psycopg

from config import DB, KEM_ALG

ok = True

print("liboqs version:", oqs.oqs_version())
with oqs.KeyEncapsulation(KEM_ALG) as receiver:
    pk = receiver.generate_keypair()
    with oqs.KeyEncapsulation(KEM_ALG) as sender:
        ct, s1 = sender.encap_secret(pk)
    s2 = receiver.decap_secret(ct)
match = s1 == s2
print(f"{KEM_ALG}: public key {len(pk)} B, ciphertext {len(ct)} B, secrets match: {match}")
ok &= match

try:
    with psycopg.connect(**DB, connect_timeout=5) as conn:
        version = conn.execute("SHOW server_version").fetchone()[0]
        maxc = int(conn.execute("SHOW max_connections").fetchone()[0])
    print(f"PostgreSQL {version} at {DB['host']}:{DB['port']}, max_connections = {maxc}")
    if maxc < 1010:
        print("  WARNING: max_connections should be at least 1,010 for the 1,000-client test")
        ok = False
except Exception as e:
    print("Database connection FAILED:", e)
    print("  Is the container running? docker compose -f docker/docker-compose.yml up -d")
    ok = False

print("\nALL GOOD" if ok else "\nSOMETHING NEEDS FIXING (see above)")
sys.exit(0 if ok else 1)

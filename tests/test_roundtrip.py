"""Correctness check for every mode (build step 7). No database needed.

    python tests/test_roundtrip.py            # 1,000 records per mode
    python tests/test_roundtrip.py 5000       # more records

For each mode: encrypt then decrypt N records and confirm every one matches,
check that tampering is detected, and print the stored size per record.
"""
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from config import MODES, RECORDS_FILE
from crypto_modes import load_keys, make_mode
from prepare_data import load_records

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000

if RECORDS_FILE.exists():
    records = load_records()[:N]
    print(f"Using {len(records):,} records from {RECORDS_FILE.name}")
else:
    records = [os.urandom(200 + i % 300) for i in range(N)]
    print(f"{RECORDS_FILE.name} not found; using {N:,} random test records")

avg_plain = statistics.mean(len(r) for r in records)
keys = load_keys()
failures = 0

print(f"\n{'mode':10} {'round trip':>12} {'tamper':>9} {'key mat.':>9} {'nonce':>6} "
      f"{'ciphertext':>11} {'total/record':>13} {'vs plain':>9}")
for name in MODES:
    mode = make_mode(name, keys)

    # 1. Round trip
    bad = 0
    sizes = []
    stored = []
    for rec in records:
        km, nonce, ct = mode.encrypt(rec)
        if mode.decrypt(km, nonce, ct) != rec:
            bad += 1
        sizes.append((len(km), len(nonce), len(ct)))
        stored.append((km, nonce, ct))

    # 2. Tampering: flip one bit in the ciphertext, then in the key material
    tamper_ok = True
    if name != "plain":
        km, nonce, ct = stored[0]
        for broken in ((km, nonce, ct[:-1] + bytes([ct[-1] ^ 1])),
                       (km[:-1] + bytes([km[-1] ^ 1]), nonce, ct)):
            try:
                mode.decrypt(*broken)
                tamper_ok = False          # decryption should NOT succeed
            except Exception:
                pass

    km_b = statistics.mean(s[0] for s in sizes)
    n_b = statistics.mean(s[1] for s in sizes)
    ct_b = statistics.mean(s[2] for s in sizes)
    total = km_b + n_b + ct_b
    rt = f"{len(records) - bad}/{len(records)}"
    tp = "n/a" if name == "plain" else ("caught" if tamper_ok else "MISSED")
    print(f"{name:10} {rt:>12} {tp:>9} {km_b:>9.0f} {n_b:>6.0f} {ct_b:>11.0f} {total:>13.0f} {total / avg_plain:>8.2f}x")
    failures += bad + (0 if tamper_ok else 1)

print("\nALL MODES PASSED" if failures == 0 else f"\n{failures} FAILURE(S)")
sys.exit(1 if failures else 0)

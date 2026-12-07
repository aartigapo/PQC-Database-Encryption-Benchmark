"""Run the full experiment: every mode x every concurrency level x N trials.

    python src/run_all.py                         # full study (4 modes x 3 levels x 3 trials)
    python src/run_all.py --clients 10 --trials 1 --duration 30 --warmup 5     # quick check

Order: for each trial, levels go 10 -> 100 -> 1,000, and the order of the modes is shuffled
(with a fixed seed) so no mode always runs first or last. Each run is a fresh set of processes,
and the script pauses between runs so the machine can settle.
"""
import argparse
import random
import subprocess
import sys
import time
from pathlib import Path

from config import MODES

SRC = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--clients", default="10,100,1000")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--pause", type=int, default=10, help="seconds to rest between runs")
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args()

    modes = a.modes.split(",")
    levels = [int(x) for x in a.clients.split(",")]
    rng = random.Random(a.seed)
    plan = []
    for trial in range(1, a.trials + 1):
        for c in levels:
            order = modes[:]
            rng.shuffle(order)
            plan += [(m, c, trial) for m in order]

    est = len(plan) * (a.duration + a.warmup + a.pause + 15) / 60
    print(f"{len(plan)} runs, about {est:.0f} minutes. Close other programs and don't use the computer meanwhile.\n")
    for i, (m, c, t) in enumerate(plan, 1):
        print(f"--- run {i}/{len(plan)}: mode={m} clients={c} trial={t}")
        subprocess.run([sys.executable, str(SRC / "load_test.py"), "--mode", m, "--clients", str(c),
                        "--trial", str(t), "--duration", str(a.duration), "--warmup", str(a.warmup)],
                       check=False)
        if i < len(plan):
            time.sleep(a.pause)
    print("\nDone. Results are in results/summary.csv")


if __name__ == "__main__":
    main()

"""Turn results/summary.csv into the paper's figures and a results table.

    python analysis/plot_results.py

Writes to results/figures/:
    fig1_throughput.png       throughput (TPS) vs concurrent connections
    fig2_latency.png          p50 and p99 latency vs concurrent connections
    fig3_storage.png          stored bytes per record, by mode
    fig4_crypto_time.png      encryption and decryption time per record, by mode
    results_table.csv         mean and standard deviation over trials, overhead vs plain
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SUMMARY = ROOT / "results" / "summary.csv"
OUT = ROOT / "results" / "figures"

# Fixed colours per mode (colour-blind checked). "plain" is a grey dashed reference line.
STYLE = {
    "plain":     dict(color="#8a8a8a", marker="o", ls="--", label="Plain (no encryption)"),
    "classical": dict(color="#257de0", marker="s", ls="-",  label="Classical (RSA-2048)"),
    "pqc":       dict(color="#f47230", marker="^", ls="-",  label="PQC (ML-KEM-768)"),
    "hybrid":    dict(color="#00b894", marker="D", ls="-",  label="Hybrid (RSA + ML-KEM)"),
}
ORDER = ["plain", "classical", "pqc", "hybrid"]
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "legend.frameon": False, "savefig.dpi": 200, "savefig.bbox": "tight",
})


def table(d):
    g = d.groupby(["clients", "mode"]).agg(
        trials=("tps", "size"), tps_mean=("tps", "mean"), tps_sd=("tps", "std"),
        p50_ms=("p50_ms", "mean"), p95_ms=("p95_ms", "mean"), p99_ms=("p99_ms", "mean"),
        p99_sd=("p99_ms", "std"), write_p99_ms=("write_p99_ms", "mean"), read_p99_ms=("read_p99_ms", "mean"),
        enc_ms=("enc_mean_ms", "mean"), dec_ms=("dec_mean_ms", "mean"),
        stored_bytes=("avg_stored_bytes", "mean"), errors=("errors", "sum")).reset_index()
    plain = g[g["mode"] == "plain"].set_index("clients")["tps_mean"]
    g["tps_vs_plain_pct"] = [(r.tps_mean / plain[r.clients] - 1) * 100 for r in g.itertuples()]
    g["mb_written_per_s"] = g.tps_mean * g.stored_bytes / 1e6
    g["mode"] = pd.Categorical(g["mode"], ORDER)
    return g.sort_values(["clients", "mode"]).round(3)


def place_end_labels(ax, items, min_gap_px=13):
    """Direct labels at the line ends, nudged apart vertically so they never overlap."""
    ax.figure.canvas.draw()
    pts = sorted(((ax.transData.transform((x, y))[1], x, y, m) for x, y, m in items))
    placed = []
    for py, x, y, m in pts:
        target = max(py, placed[-1] + min_gap_px) if placed else py
        placed.append(target)
        ax.annotate(STYLE[m]["label"].split(" (")[0], (x, y), xytext=(8, target - py),
                    textcoords="offset points", va="center", fontsize=9, color=TEXT)


def line_fig(g, col, ax, sd=None):
    for m in ORDER:
        s = g[g["mode"] == m]
        st = STYLE[m]
        ax.errorbar(s.clients, s[col], yerr=s[sd] if sd else None, color=st["color"], marker=st["marker"],
                    ls=st["ls"], lw=2, ms=7, capsize=3, label=st["label"],
                    markeredgecolor="white", markeredgewidth=1.2)
    ax.set_xscale("log")
    ax.set_xticks([10, 100, 1000], ["10", "100", "1,000"])
    ax.set_xlim(7, 3000)
    ax.set_xlabel("Concurrent connections")
    return [(g[g["mode"] == m].clients.iloc[-1], g[g["mode"] == m][col].iloc[-1], m) for m in ORDER]


def main():
    d = pd.read_csv(SUMMARY)
    OUT.mkdir(parents=True, exist_ok=True)
    g = table(d)
    g.to_csv(OUT / "results_table.csv", index=False)
    n = int(g.trials.min())

    # Fig 1 - throughput
    fig, ax = plt.subplots(figsize=(7, 4.2))
    ends = line_fig(g, "tps_mean", ax, sd="tps_sd")
    ax.set_ylabel("Throughput (transactions / s)")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.set_ylim(0, None)
    place_end_labels(ax, ends)
    ax.set_title(f"Throughput by encryption mode (mean of {n} trials, bars = ±1 SD)", loc="left", color=TEXT)
    ax.legend(loc="upper left")
    fig.savefig(OUT / "fig1_throughput.png"); plt.close(fig)

    # Fig 2 - latency, p50 and p99 side by side, log scale
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, (col, name) in zip(axes, [("p50_ms", "Median (p50)"), ("p99_ms", "Tail (p99)")]):
        ends = line_fig(g, col, ax)
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
        place_end_labels(ax, ends)
        ax.set_title(f"{name} latency per transaction", loc="left", color=TEXT)
    axes[0].set_ylabel("Latency (ms, log scale)")
    axes[0].legend(loc="upper left")
    fig.savefig(OUT / "fig2_latency.png"); plt.close(fig)

    # Fig 3 - stored bytes per record
    sb = g[g.clients == g.clients.min()].set_index("mode").loc[ORDER]
    plain_b = sb.loc["plain", "stored_bytes"]
    fig, ax = plt.subplots(figsize=(7, 3.6))
    bars = ax.barh([STYLE[m]["label"] for m in ORDER][::-1], sb.stored_bytes[::-1],
                   color=[STYLE[m]["color"] for m in ORDER][::-1], height=0.6)
    for b, v in zip(bars, sb.stored_bytes[::-1]):
        ax.annotate(f"{v:,.0f} B  ({v / plain_b:.1f}×)", (v, b.get_y() + b.get_height() / 2),
                    xytext=(6, 0), textcoords="offset points", va="center", color=TEXT, fontsize=9)
    ax.set_xlabel("Stored bytes per record (key material + nonce + ciphertext)")
    ax.set_xlim(0, sb.stored_bytes.max() * 1.3)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    ax.grid(axis="y", visible=False)
    ax.set_title("Storage per record", loc="left", color=TEXT)
    fig.savefig(OUT / "fig3_storage.png"); plt.close(fig)

    # Fig 4 - crypto time per record (lowest concurrency = least CPU contention)
    ct = g[(g.clients == g.clients.min()) & (g["mode"] != "plain")].set_index("mode").loc[["classical", "pqc", "hybrid"]]
    fig, ax = plt.subplots(figsize=(7, 3.6))
    y = range(len(ct))
    h = 0.36
    ax.barh([i + h / 2 for i in y], ct.enc_ms, height=h, color="#9cc4f0", label="Encrypt (public key)")
    ax.barh([i - h / 2 for i in y], ct.dec_ms, height=h, color="#257de0", label="Decrypt (private/secret key)")
    for i, (e, dd) in enumerate(zip(ct.enc_ms, ct.dec_ms)):
        ax.annotate(f"{e:.3f} ms", (e, i + h / 2), xytext=(5, 0), textcoords="offset points", va="center", fontsize=9, color=TEXT)
        ax.annotate(f"{dd:.3f} ms", (dd, i - h / 2), xytext=(5, 0), textcoords="offset points", va="center", fontsize=9, color=TEXT)
    ax.set_yticks(list(y), [STYLE[m]["label"] for m in ct.index])
    ax.invert_yaxis()
    ax.set_xlim(0, ct.dec_ms.max() * 1.3)
    ax.set_xlabel(f"Mean time per record (ms), {int(g.clients.min())} connections")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)
    ax.set_title("Cryptography time per record", loc="left", color=TEXT)
    fig.savefig(OUT / "fig4_crypto_time.png"); plt.close(fig)

    print(g[["clients", "mode", "tps_mean", "tps_sd", "tps_vs_plain_pct", "p50_ms", "p99_ms", "stored_bytes"]].to_string(index=False))
    print(f"\nFigures and results_table.csv written to {OUT}")


if __name__ == "__main__":
    main()

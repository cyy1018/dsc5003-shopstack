#!/usr/bin/env python3
"""Plot index speed-up at 99k (real Olist) vs 1M orders (synthetic stress DB).

Reads:  report/figures/benchmark_real.csv   (from: python3 benchmark.py)
        report/figures/benchmark_big.csv    (from: python3 benchmark.py --db shopstack_big.db)
Writes: report/figures/scalability.png
"""
import csv

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def load(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    return [r["query"].split(":")[0] for r in rows], \
           [float(r["speedup"]) for r in rows]


labels, real = load("report/figures/benchmark_real.csv")
_, big = load("report/figures/benchmark_big.csv")

x = np.arange(len(labels))
fig, ax = plt.subplots(figsize=(9.5, 5))
ax.bar(x - 0.2, real, 0.38, label="99k orders — real Olist", color="#38bdf8")
ax.bar(x + 0.2, big, 0.38, label="1M orders — synthetic stress", color="#f59e0b")
for xi, v in zip(x - 0.2, real):
    ax.annotate(f"{v:.1f}x", (xi, v), textcoords="offset points", xytext=(0, 3),
                ha="center", fontsize=9)
for xi, v in zip(x + 0.2, big):
    ax.annotate(f"{v:.1f}x", (xi, v), textcoords="offset points", xytext=(0, 3),
                ha="center", fontsize=9)
ax.axhline(1.0, color="#64748b", lw=1, ls="--")
ax.set_ylabel("Index speed-up (median time without / with indexes)")
ax.set_title("Index speed-up vs data volume — same queries, same indexes")
ax.set_xticks(x)
ax.set_xticklabels(labels, fontsize=9)
ax.legend()
ax.grid(axis="y", alpha=0.3)
fig.tight_layout()
fig.savefig("report/figures/scalability.png", dpi=160)
print("wrote report/figures/scalability.png")

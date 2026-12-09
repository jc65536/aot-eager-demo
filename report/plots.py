"""Figures for report/README.md, from a JIT study (scripts/jit-study.sh, then scripts/jfr_summary.py).

    python3 report/plots.py profiles/jit-study/<timestamp> report/figures/

Needs matplotlib. Reads <run>/summary.json (written by scripts/jfr_summary.py). Writes one small figure
per arm, so the report can lay them out in a table, plus a legend strip for each kind. All arms share
the same axes, so the figures compare directly.
- timeline-<arm>.png: around the start of burst 1, per 100 ms. Top: the API's CPU by thread group (mean
  of the runs). Bottom: the share of requests acknowledged within 35 ms, one line per run.
- latency-<arm>.png: burst 1's requests. Top: ack latency, a histogram on log-spaced bins, one line per
  run. Bottom: every request by outcome, one bar per run.
- timeline-legend.png, latency-legend.png.
"""

import json
from pathlib import Path
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Reference palette (dataviz skill, light mode), slots in fixed order; neutral gray for the remainder.
SURFACE, INK, INK_2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
GROUPS = [  # (label, summary CPU groups, color)
    ("Requests", ["requests"], "#2a78d6"),
    ("C2 compiler", ["C2 compiler"], "#eb6834"),
    ("C1 compiler", ["C1 compiler"], "#1baf7a"),
    ("GC and VM thread", ["GC and VM thread"], "#eda100"),
    ("Tomcat I/O, DB writer, other", ["Tomcat I/O", "DB writer", "JFR", "other"], "#b5b3ad"),
]
OUTCOMES = [  # (label, burst1Latency key, color); "acked" is the histogram's total
    ("On time (≤ 35 ms)", "acked", "#2a78d6"),
    ("Timed out (no response)", "timedOut", "#eb6834"),
    ("Late (202 after 35 ms)", "late", "#1baf7a"),
    ("Never sent (sender busy)", "skipped", "#eda100"),
    ("Error", "error", "#b5b3ad"),
]
ARM_LABELS = {
    "0-none": "0. No optimizations",
    "1-aot": "1. AOT cache",
    "2-aot-skiptier2": "2. AOT cache + SkipTier2",
    "3-warmup": "3. Warm-up only",
    "4-aot-warmup": "4. AOT cache + warm-up",
    "5-aot-skiptier2-warmup": "5. AOT cache + SkipTier2 + warm-up",
}
WINDOW = (-0.5, 4.5)  # seconds from the start of burst 1
TIMELINE_START, BIN = -1.0, 0.1  # TIMELINE and BIN in scripts/jfr_summary.py
# Runs 1-3: categorical slots 7, 5, 6 (violet, magenta, green), so they don't reuse the CPU-group and
# outcome colors. Translucent, so overlapping runs show through each other.
RUN_COLORS = ["#6250d6", "#e87ba4", "#008300"]
RUN_ALPHA, RUN_WIDTH = 0.6, 1.8
# Log-spaced latency bins: 4 per doubling, from 0.4 ms to the 35 ms deadline (no ack came faster).
LATENCY_EDGES = [0.4 * 2 ** (k / 4) for k in range(26)] + [35.0]
SIZE = (5.0, 3.6)  # inches, per arm figure
DPI = 150


def arms(study):
    grouped = {}
    for summary in sorted(study.glob("*/summary.json")):
        run = summary.parent.name
        grouped.setdefault(run.rsplit("-", 1)[0], []).append(json.loads(summary.read_text()))
    return grouped


def mean(xs):
    return sum(xs) / len(xs)


def style(ax, grid="y"):
    ax.set_facecolor(SURFACE)
    ax.grid(axis=grid, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def percent_ticks(ax, ticks, axis="y"):
    labels = ["0" if t == 0 else f"{t:g}%" for t in ticks]
    if axis == "y":
        ax.set_yticks(ticks)
        ax.set_yticklabels(labels)
    else:
        ax.set_xticks(ticks)
        ax.set_xticklabels(labels)


def new_figure():
    fig, (top, bottom) = plt.subplots(2, 1, figsize=SIZE, facecolor=SURFACE,
                                      gridspec_kw={"height_ratios": [2, 1.15]})
    style(top)
    style(bottom)
    return fig, top, bottom


def save(fig, arm, runs, path):
    fig.suptitle(f"{ARM_LABELS.get(arm, arm)}  ({len(runs)} runs)", x=0.02, ha="left", fontsize=10.5, color=INK)
    fig.tight_layout(h_pad=1.2)
    fig.savefig(path, dpi=DPI, facecolor=SURFACE)
    plt.close(fig)
    print(path)


def timeline(arm, runs, out):
    nbins = len(runs[0]["timeline"]["requests"])
    xs = [TIMELINE_START + i * BIN for i in range(nbins)]
    keep = [i for i, x in enumerate(xs) if WINDOW[0] <= x < WINDOW[1]]
    x = [xs[i] for i in keep]
    fig, cpu_ax, ok_ax = new_figure()
    stacks = [[100 * mean([sum(r["timeline"]["cpu"][k][i] for k in keys) for r in runs]) / BIN for i in keep]
              for _, keys, _ in GROUPS]
    cpu_ax.stackplot(x, stacks, colors=[c for _, _, c in GROUPS], step="post", edgecolor=SURFACE, linewidth=0.6)
    cpu_ax.set_ylim(0, 112)
    percent_ticks(cpu_ax, [0, 50, 100])
    cpu_ax.set_title("API CPU by thread group (mean of runs)", loc="left", fontsize=8.5, color=INK_2, pad=3)

    # One line per run: runs of the same arm can differ completely (one collapses, others don't), and
    # their average would describe none of them.
    for r, c in zip(runs, RUN_COLORS):
        ontime = [100 * r["timeline"]["onTime"][i] / r["timeline"]["requests"][i]
                  if r["timeline"]["requests"][i] else float("nan") for i in keep]
        ok_ax.step(x, ontime, where="post", color=c, alpha=RUN_ALPHA, linewidth=RUN_WIDTH)
    ok_ax.set_ylim(0, 108)
    percent_ticks(ok_ax, [0, 50, 100])
    ok_ax.set_title("Requests on time, per run", loc="left", fontsize=8.5, color=INK_2, pad=3)
    for ax in (cpu_ax, ok_ax):
        ax.set_xlim(*WINDOW)
        ax.axvline(0, color=INK_2, linewidth=0.8, linestyle=(0, (2, 2)))
        ax.tick_params(labelsize=8)
    cpu_ax.set_xticklabels([])
    ok_ax.set_xlabel("Seconds from the start of burst 1, per 100 ms", fontsize=8, color=INK_2)
    save(fig, arm, runs, out / f"timeline-{arm}.png")


def latency(arm, runs, out):
    fig, hist_ax, out_ax = new_figure()
    for r, c in zip(runs, RUN_COLORS):
        lat = r["burst1Latency"]
        counts = [0] * (len(LATENCY_EDGES) - 1)
        for i, n in enumerate(lat["hist"]):
            ms = (i + 0.5) * lat["binMs"]
            counts[next((k for k, hi in enumerate(LATENCY_EDGES[1:]) if ms < hi), len(counts) - 1)] += n
        share = [100 * n / lat["total"] for n in counts]
        hist_ax.step(LATENCY_EDGES, share + share[-1:], where="post", color=c, alpha=RUN_ALPHA, linewidth=RUN_WIDTH)
    hist_ax.set_xscale("log")
    hist_ax.set_xlim(LATENCY_EDGES[0], LATENCY_EDGES[-1])
    ticks = [0.5, 1, 2, 5, 10, 20, 35]
    hist_ax.set_xticks(ticks)
    hist_ax.set_xticklabels([f"{t:g}" for t in ticks])
    hist_ax.minorticks_off()
    hist_ax.set_ylim(0, 50)
    percent_ticks(hist_ax, [0, 25, 50])
    hist_ax.set_xlabel("Ack latency, ms (log scale)", fontsize=8, color=INK_2, labelpad=1)
    hist_ax.set_title("Share of burst 1's requests per latency bin, per run", loc="left", fontsize=8.5,
                      color=INK_2, pad=3)

    out_ax.grid(axis="y", visible=False)
    out_ax.grid(axis="x", color=GRID, linewidth=0.8)
    for y, r in enumerate(runs):
        lat = r["burst1Latency"]
        left = 0.0
        for _, key, color in OUTCOMES:
            n = sum(lat["hist"]) if key == "acked" else lat["missed"].get(key, 0)
            w = 100 * n / lat["total"]
            if w:
                out_ax.barh(y, w, left=left, height=0.62, color=color, edgecolor=SURFACE, linewidth=1)
            left += w
        ontime = 100 * sum(lat["hist"]) / lat["total"]
        out_ax.text(101.5, y, f"{ontime:.1f}%" if ontime < 99.95 else "100%", va="center", fontsize=7.5,
                    color=INK_2)
    out_ax.set_xlim(0, 100)
    out_ax.set_ylim(len(runs) - 0.5, -0.5)
    out_ax.set_yticks(range(len(runs)))
    out_ax.set_yticklabels([f"run {i + 1}" for i in range(len(runs))])
    out_ax.tick_params(axis="y", length=0)
    out_ax.spines["left"].set_visible(False)
    percent_ticks(out_ax, [0, 50, 100], axis="x")
    out_ax.set_title("Burst 1's requests by outcome; on time at the right", loc="left", fontsize=8.5,
                     color=INK_2, pad=3)
    for ax in (hist_ax, out_ax):
        ax.tick_params(labelsize=8)
    save(fig, arm, runs, out / f"latency-{arm}.png")


def legend(path, entries):
    """entries: [(label, color, "patch" or "line")]"""
    fig = plt.figure(figsize=(10, 0.35), facecolor=SURFACE)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) if kind == "patch"
               else plt.Line2D([], [], color=c, alpha=RUN_ALPHA, linewidth=RUN_WIDTH + 0.6) for _, c, kind in entries]
    fig.legend(handles, [label for label, _, _ in entries], loc="center", ncol=len(entries), frameon=False,
               fontsize=8.5, handlelength=1.8, columnspacing=1.4)
    fig.savefig(path, dpi=DPI, facecolor=SURFACE, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    print(path)


def main():
    study, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 9, "text.color": INK, "axes.labelcolor": INK_2, "xtick.color": INK_2,
                         "ytick.color": INK_2, "axes.edgecolor": GRID, "font.family": "sans-serif"})
    for arm, runs in arms(study).items():
        timeline(arm, runs, out)
        latency(arm, runs, out)
    runs = [(f"run {i}", c, "line") for i, c in enumerate(RUN_COLORS, 1)]
    legend(out / "timeline-legend.png", [(label, c, "patch") for label, _, c in GROUPS] + runs)
    legend(out / "latency-legend.png", [(label, c, "patch") for label, _, c in OUTCOMES] + runs)


if __name__ == "__main__":
    main()

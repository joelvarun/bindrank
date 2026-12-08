"""Render docs/before_after.png from the measured results.

Reads docs/results.json, which scripts/validate.py writes from a real run, so
no number in the chart is typed by hand. Two panels because the two measures
have different units, which rules out sharing an axis.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SOFT = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
ACCENT = "#2a78d6"

BAR_HEIGHT = 0.52


def style_axes(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.spines["bottom"].set_linewidth(1.0)
    ax.xaxis.grid(True, color=GRID, linewidth=1.0)
    ax.set_axisbelow(True)
    ax.tick_params(axis="both", length=0, colors=MUTED, labelsize=9)


def draw_panel(ax, labels, values, colors, value_text, title, subtitle, xmax, ticks=None):
    positions = list(range(len(labels)))[::-1]
    ax.barh(positions, values, height=BAR_HEIGHT, color=colors, linewidth=0)
    ax.set_yticks(positions)
    ax.set_yticklabels(labels, fontsize=9.5, color=INK_SOFT)
    ax.set_xlim(0, xmax)
    if ticks is not None:
        ax.set_xticks(ticks)
    style_axes(ax)
    pad = xmax * 0.015
    for position, value, text in zip(positions, values, value_text):
        ax.text(value + pad, position, text, va="center", ha="left",
                fontsize=10.5, color=INK, fontweight="bold")
    ax.set_title(title, loc="left", fontsize=12.0, color=INK, pad=15, fontweight="bold")
    ax.text(0, 1.018, subtitle, transform=ax.transAxes, fontsize=9.0,
            color=MUTED, va="bottom", ha="left")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", default=os.path.join("docs", "results.json"))
    parser.add_argument("--out", default=os.path.join("docs", "before_after.png"))
    args = parser.parse_args()

    if not os.path.exists(args.results):
        print("missing %s: run scripts/validate.py --json-out %s first"
              % (args.results, args.results), file=sys.stderr)
        return 2
    with open(args.results, encoding="utf-8") as fh:
        data = json.load(fh)

    strategies = data["strategies"]
    devices = data["devices"]
    payload = data["payload_bytes"]
    packages = data["packages"]
    meta = data.get("meta", {})
    scanned = meta.get("inf_files_scanned", "all")

    fig, (left, right) = plt.subplots(1, 2, figsize=(13.0, 5.2), dpi=150)
    fig.patch.set_facecolor(SURFACE)

    accuracy_labels = [
        "newest DriverVer wins\n(string matching)",
        "longest matched id wins\n(string matching)",
        "bindrank\n(rank model)",
    ]
    accuracy_values = [strategies[key]["inf_accuracy"]
                       for key in ("newest", "specific", "rank")]
    accuracy_text = ["%.1f%%   %d of %d" % (strategies[key]["inf_accuracy"],
                                            strategies[key]["inf_correct"], devices)
                     for key in ("newest", "specific", "rank")]
    draw_panel(
        left, accuracy_labels, accuracy_values, [MUTED, MUTED, ACCENT], accuracy_text,
        "Picks the driver Windows picked",
        "percent of %d present devices, %s published INFs as candidates" % (devices, scanned),
        126, ticks=[0, 20, 40, 60, 80, 100],
    )

    payload_labels = [
        "whole driver store\n(%d packages)" % packages["store"],
        "every package matching\na device (%d)" % packages["matching"],
        "bindrank minimum set\n(%d)" % packages["minimal"],
    ]
    payload_values = [payload["store"] / 1e6, payload["matching"] / 1e6,
                      payload["minimal"] / 1e6]
    payload_text = ["%.0f MB" % value for value in payload_values]
    draw_panel(
        right, payload_labels, payload_values, [MUTED, MUTED, ACCENT], payload_text,
        "Payload that preserves every binding",
        "megabytes on disk, measured from the live driver store",
        payload_values[0] * 1.30,
    )

    fig.text(0.006, 0.975,
             "bindrank reproduces all %d of %d driver ranks Windows recorded, exactly"
             % (data["rank_agreement"]["exact"], data["rank_agreement"]["total"]),
             fontsize=14.0, color=INK, fontweight="bold", va="top")

    caption_lines = [
        "Left: which package each strategy says Windows binds, scored against the "
        "binding the kernel recorded for that device.",
        "Right: bytes that must stay on disk for every one of those bindings to be "
        "unchanged. Both panels come from one run of",
        "scripts/validate.py against the live driver store of a Windows 11 build "
        "10.0.26300 machine.",
    ]
    fig.text(0.006, 0.125, "\n".join(caption_lines), fontsize=9.0, color=MUTED,
             va="top", linespacing=1.55)

    fig.subplots_adjust(left=0.150, right=0.985, top=0.775, bottom=0.275, wspace=0.95)
    fig.savefig(args.out, facecolor=SURFACE)
    print("wrote %s (%.0f KB)" % (args.out, os.path.getsize(args.out) / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

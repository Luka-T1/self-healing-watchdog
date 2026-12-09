"""Generate docs/assets/social-preview.png (1280x640) for the repository."""

from __future__ import annotations

import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

NAME = "self-healing-watchdog"
DESCRIPTION = (
    "Cross-platform service watchdog: health checks, log-based diagnosis, backoff "
    "remediation with a restart budget, and incident reports."
)
BG = "#0d1117"
FG = "#e6edf3"
MUTED = "#8b949e"
BLUE = "#58a6ff"
GREEN = "#3fb950"
RED = "#f85149"
ORANGE = "#d29922"
PURPLE = "#bc8cff"
GRID = "#30363d"

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "social-preview.png"

# Events of the bundled demo run: (seconds since start, lane, colour, label, label above?)
EVENTS = [
    (0, 2, BLUE, "started", True),
    (1, 2, RED, "check_failed", False),
    (3, 2, RED, "check_failed", False),
    (7, 2, GREEN, "recovered", True),
    (1, 1, ORANGE, "oom", True),
    (3, 1, ORANGE, "oom", True),
    (2, 0, PURPLE, "restart #1 (+1s)", True),
    (6, 0, PURPLE, "restart #2 (+2s)", True),
]
LANES = {2: "health", 1: "diagnosis", 0: "remediation"}


def draw_timeline(ax: plt.Axes) -> None:
    """Incident timeline of the demo service, one swimlane per concern."""
    ax.set_xlim(-1.9, 7.7)
    ax.set_ylim(-0.75, 2.75)
    ax.axis("off")
    for lane, label in LANES.items():
        ax.plot([0, 7.4], [lane, lane], color=GRID, lw=2, zorder=1)
        ax.text(
            -0.35,
            lane,
            label,
            ha="right",
            va="center",
            color=MUTED,
            fontsize=13,
            family="monospace",
        )
    ax.axvspan(1, 7, ymin=0.02, ymax=0.98, color=RED, alpha=0.08, zorder=0)
    for t in range(8):
        ax.plot([t, t], [-0.62, -0.5], color=GRID, lw=1.5)
        ax.text(
            t,
            -0.82,
            f"{t}s",
            ha="center",
            va="top",
            color=MUTED,
            fontsize=10.5,
            family="monospace",
            clip_on=False,
        )
    ax.text(
        4,
        2.58,
        "incident: oom",
        ha="center",
        va="center",
        color=RED,
        fontsize=12,
        family="monospace",
    )
    for t, lane, color, label, above in EVENTS:
        ax.scatter([t], [lane], s=210, color=color, edgecolor=BG, linewidth=2.5, zorder=3)
        dy = 0.3 if above else -0.3
        ax.text(
            t,
            lane + dy,
            label,
            ha="center",
            va="center",
            color=FG,
            fontsize=10.5,
            family="monospace",
        )


def main() -> None:
    fig = plt.figure(figsize=(12.8, 6.4), dpi=100, facecolor=BG)
    fig.text(0.06, 0.84, NAME, color=FG, fontsize=50, fontweight="bold", va="center")
    fig.add_artist(
        FancyBboxPatch(
            (0.062, 0.745),
            0.07,
            0.008,
            boxstyle="square,pad=0",
            transform=fig.transFigure,
            facecolor=GREEN,
            edgecolor="none",
        )
    )
    fig.text(
        0.06,
        0.70,
        "\n".join(textwrap.wrap(DESCRIPTION, 70)),
        color=MUTED,
        fontsize=17,
        va="top",
        linespacing=1.45,
    )
    ax = fig.add_axes([0.05, 0.06, 0.9, 0.46])
    draw_timeline(ax)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=100, facecolor=BG)
    plt.close(fig)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()

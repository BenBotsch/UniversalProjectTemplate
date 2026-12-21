"""Draw the README banner of the template in a light and a dark version.

The banner shows the project name, one sentence and the main steps. It uses the figure style of
FigureKit, so it matches the figures of the other projects. Run from the repository root:

    uv run --no-project --with "figurekit @ git+https://github.com/BenBotsch/FigureKit@v1.7.0" \
        python template-dev/readme/banner.py
"""

from __future__ import annotations

from pathlib import Path

import figkit
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

TITLE = "Universal Project Template"
SUBTITLE = "From an empty repository to a governed, tested project"
STEPS = (
    ("Create", "from this\ntemplate"),
    ("Initialize", "name, license\nand labels"),
    ("Profile", "language\nand checks"),
    ("Protect", "rulesets and\nquality gate"),
    ("Audit", "drift and\nhealth score"),
)
# FigureKit pads the drawing to its web width, so the data units here are inches.
WIDTH = figkit.WEB_WIDTH - 0.32
HEIGHT = 2.1
GAP = 0.12


def banner(theme: figkit.Theme) -> plt.Figure:
    """Return the banner drawn with the colours of one theme."""
    figure = plt.figure(figsize=(WIDTH, HEIGHT))
    axes = figure.add_axes((0, 0, 1, 1))
    axes.set(xlim=(0, WIDTH), ylim=(0, HEIGHT))
    axes.axis("off")
    axes.text(
        0.02, 1.88, TITLE, fontsize=23, fontweight="bold", color=theme.ink, va="center"
    )
    axes.text(0.02, 1.52, SUBTITLE, fontsize=11, color=theme.secondary, va="center")
    width = (WIDTH - (len(STEPS) - 1) * GAP) / len(STEPS)
    for index, (name, detail) in enumerate(STEPS):
        left = index * (width + GAP)
        axes.add_patch(
            FancyBboxPatch(
                (left, 0.02),
                width,
                1.18,
                boxstyle="round,pad=0,rounding_size=0.08",
                facecolor="none",
                edgecolor=theme.axis,
                linewidth=1,
                clip_on=False,
            )
        )
        text = left + 0.11
        axes.text(
            text, 1.03, str(index + 1), fontsize=9, color=theme.series[0], va="center"
        )
        axes.text(
            text,
            0.76,
            name,
            fontsize=11.5,
            fontweight="bold",
            color=theme.ink,
            va="center",
        )
        axes.text(text, 0.36, detail, fontsize=8.5, color=theme.secondary, va="center")
    return figure


if __name__ == "__main__":
    figkit.render(Path(__file__).parent, "banner", banner, outputs=(figkit.SVG,))

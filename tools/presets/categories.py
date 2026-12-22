"""Where a generated preset goes: presets/<Category>/<name>.milk.

The flatpak manifest ships presets/ as the Melange category of the preset
browser; each subfolder is one Subfolder of it.
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRESETS = REPO / "presets"

# Cream of the Crop checkout (the city and machinery presets are built on
# martin's presets from it).
CREAM = Path(os.environ.get("CREAM_OF_THE_CROP",
                            Path.home() / "Projects/presets-cream-of-the-crop"))

FRACTAL = ("mandelbrot-", "julia-", "kifs-", "megastructure-")
FLYTHROUGH = ("net-dive", "bryce-", "gothic-", "black-hole-", "city-", "future-", "lava-", "mountain-", "nebula-", "neon-grid-",
              "night-forest-", "orbital-", "solar-system-", "starfield-",
              "tokyo-", "touge-", "hyperspace-")


def category(name):
    if name.startswith("classic-"):
        return "Classic"
    if name.startswith("machinery-"):
        return "Machinery"
    if name.startswith(FRACTAL):
        return "Fractal"
    if name.startswith(FLYTHROUGH):
        return "Flythrough"
    return "Abstract"


def out_path(name):
    path = PRESETS / category(name) / f"{name}.milk"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path

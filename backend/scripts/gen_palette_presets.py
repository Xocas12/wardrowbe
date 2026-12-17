"""Write app/data/palette_presets.json, the twelve seasonal starting palettes.

Run it after changing a season below. With --check it fails when the committed file is stale.

The numbers approximate how twelve-season colour analysis describes each season on three axes
(warm to cool, light to deep, muted to bright). They are not taken from any vendor's fan: those are
commercial products and disagree with each other, so there is nothing canonical to copy.
"""

import json
import sys
from pathlib import Path
from typing import NamedTuple

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.utils.color_science import Oklch, oklch_to_rgb, rgb_to_hex  # noqa: E402

OUTPUT = BACKEND / "app" / "data" / "palette_presets.json"

YELLOW_HUE = 110.0
BLUE_HUE = 264.0
HUES = tuple(range(0, 360, 30))
# Where each of a hue's two swatches sits in the season's lightness and chroma ranges, 0 to 1.
DEPTHS = ((0.67, 0.50), (0.33, 0.67))


class Season(NamedTuple):
    key: str
    warm: bool
    shift: float
    lightness: tuple[float, float]
    chroma: tuple[float, float]
    neutrals: tuple[str, ...]


SEASONS = (
    Season(
        "light-spring",
        True,
        8,
        (0.72, 0.90),
        (0.07, 0.14),
        ("#FBF5E6", "#E8DCC4", "#CDB798", "#A89078", "#5B6577"),
    ),
    Season(
        "true-spring",
        True,
        16,
        (0.62, 0.86),
        (0.11, 0.19),
        ("#FBF3DC", "#E3CFA8", "#C6A06C", "#8A6040", "#33466B"),
    ),
    Season(
        "bright-spring",
        True,
        8,
        (0.55, 0.88),
        (0.15, 0.24),
        ("#FDF8EA", "#D8CDBB", "#7C6A5A", "#2E2A2B", "#22335F"),
    ),
    Season(
        "light-summer",
        False,
        8,
        (0.72, 0.90),
        (0.05, 0.12),
        ("#F6F5F3", "#DAD7D6", "#B3B5BC", "#8A8F9C", "#56637E"),
    ),
    Season(
        "true-summer",
        False,
        16,
        (0.52, 0.84),
        (0.06, 0.13),
        ("#F3F3F2", "#C9CBD0", "#9297A1", "#5F6673", "#33415F"),
    ),
    Season(
        "soft-summer",
        False,
        8,
        (0.48, 0.80),
        (0.03, 0.09),
        ("#EEEBE7", "#C5BFBC", "#978F90", "#655F66", "#414B60"),
    ),
    Season(
        "soft-autumn",
        True,
        8,
        (0.48, 0.80),
        (0.04, 0.10),
        ("#F1E9D8", "#CFBC9C", "#A48B70", "#8C8272", "#6F5B4A"),
    ),
    Season(
        "true-autumn",
        True,
        16,
        (0.40, 0.76),
        (0.09, 0.16),
        ("#F3E6C8", "#C9A877", "#946B42", "#5E4029", "#3B2C20"),
    ),
    Season(
        "dark-autumn",
        True,
        8,
        (0.30, 0.66),
        (0.08, 0.16),
        ("#EFE3CB", "#A88C68", "#5F4632", "#33261F", "#22201E"),
    ),
    Season(
        "dark-winter",
        False,
        8,
        (0.26, 0.66),
        (0.09, 0.18),
        ("#F7F7F5", "#A9A9AC", "#4A4A50", "#17171A", "#171F3A"),
    ),
    Season(
        "true-winter",
        False,
        16,
        (0.30, 0.80),
        (0.13, 0.24),
        ("#FFFFFF", "#C8CBD0", "#6C7078", "#131316", "#14224A"),
    ),
    Season(
        "bright-winter",
        False,
        8,
        (0.40, 0.86),
        (0.17, 0.26),
        ("#FFFFFF", "#D5D8DC", "#5C6068", "#101013", "#14204E"),
    ),
)


def shifted_hue(hue: float, target: float, shift: float) -> float:
    """Turn `hue` towards `target` by at most `shift` degrees, the short way and never past it."""
    gap = (target - hue + 180) % 360 - 180
    return (hue + max(-shift, min(shift, gap))) % 360


def _within(bounds: tuple[float, float], position: float) -> float:
    return bounds[0] + (bounds[1] - bounds[0]) * position


def season_swatches(season: Season) -> list[dict[str, str]]:
    target = YELLOW_HUE if season.warm else BLUE_HUE
    core = [
        rgb_to_hex(
            oklch_to_rgb(
                Oklch(
                    _within(season.lightness, light),
                    _within(season.chroma, chroma),
                    shifted_hue(hue, target, season.shift),
                )
            )
        )
        for hue in HUES
        for light, chroma in DEPTHS
    ]
    swatches = [{"hex": value, "role": "core"} for value in dict.fromkeys(core)]
    return swatches + [{"hex": value, "role": "neutral"} for value in season.neutrals]


def render() -> str:
    presets = [{"key": s.key, "swatches": season_swatches(s)} for s in SEASONS]
    lines = ["{", '  "presets": [']
    for i, preset in enumerate(presets):
        lines.append(f'    {{"key": "{preset["key"]}", "swatches": [')
        rows = [f"      {json.dumps(swatch)}" for swatch in preset["swatches"]]
        lines.append(",\n".join(rows))
        lines.append("    ]}" + ("," if i < len(presets) - 1 else ""))
    return "\n".join([*lines, "  ]", "}", ""])


def main() -> int:
    expected = render()
    if "--check" in sys.argv:
        if not OUTPUT.exists() or OUTPUT.read_text() != expected:
            print(f"{OUTPUT.name} is out of date; run python scripts/gen_palette_presets.py")
            return 1
        print("palette presets: OK")
        return 0
    OUTPUT.write_text(expected, newline="\n")
    print(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

import random
from pathlib import Path

import pytest

from app.utils.color_science import (
    Lab,
    Oklch,
    ciede2000,
    hex_to_lab,
    hex_to_rgb,
    oklch_to_linear,
    oklch_to_rgb,
    rgb_to_hex,
    rgb_to_oklch,
)

# The 34 pairs Sharma, Wu and Dalal published for checking an implementation:
# https://hajim.rochester.edu/ece/sites/gsharma/ciede2000/
SHARMA_PAIRS = [
    tuple(float(value) for value in line.split())
    for line in (Path(__file__).parent / "fixtures" / "ciede2000_sharma.txt")
    .read_text()
    .splitlines()
]


def test_every_published_pair_is_present():
    assert len(SHARMA_PAIRS) == 34


@pytest.mark.parametrize("pair", SHARMA_PAIRS)
def test_ciede2000_reproduces_the_published_pairs(pair):
    first, second, expected = Lab(*pair[0:3]), Lab(*pair[3:6]), pair[6]
    assert ciede2000(first, second).total == pytest.approx(expected, abs=1e-4)
    assert ciede2000(second, first).total == pytest.approx(expected, abs=1e-4)


def test_difference_parts_are_signed_towards_the_sample():
    lighter = ciede2000(Lab(40, 10, 10), Lab(60, 10, 10))
    assert lighter.lightness > 0
    assert lighter.chroma == pytest.approx(0)
    muted = ciede2000(Lab(50, 40, 0), Lab(50, 10, 0))
    assert muted.chroma < 0
    assert muted.lightness == 0


def test_k_lightness_halves_only_the_lightness_part():
    one, two = Lab(40, 10, 10), Lab(60, 10, 10)
    assert ciede2000(one, two, 2).total == pytest.approx(ciede2000(one, two).total / 2)
    hue_only = Lab(50, 20, 0), Lab(50, 0, 20)
    assert ciede2000(*hue_only, 2).total == pytest.approx(ciede2000(*hue_only).total)


# Reference values from Lindbloom's calculator (sRGB, D65).
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("#FFFFFF", (100, 0, 0)),
        ("#000000", (0, 0, 0)),
        ("#FF0000", (53.2408, 80.0925, 67.2032)),
        ("#00FF00", (87.7347, -86.1827, 83.1793)),
        ("#0000FF", (32.2970, 79.1875, -107.8602)),
    ],
)
def test_srgb_to_lab(value, expected):
    assert hex_to_lab(value) == pytest.approx(expected, abs=1e-3)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("#FF0000", (0.6280, 0.2577, 29.23)),
        ("#00FF00", (0.8664, 0.2948, 142.50)),
        ("#0000FF", (0.4520, 0.3132, 264.05)),
    ],
)
def test_srgb_to_oklch(value, expected):
    actual = rgb_to_oklch(hex_to_rgb(value))
    assert actual.lightness == pytest.approx(expected[0], abs=1e-3)
    assert actual.chroma == pytest.approx(expected[1], abs=1e-3)
    assert actual.hue == pytest.approx(expected[2], abs=1e-2)


def test_oklch_round_trip_has_no_channel_error():
    rng = random.Random(7)
    for _ in range(2000):
        rgb = tuple(rng.randrange(256) for _ in range(3))
        assert oklch_to_rgb(rgb_to_oklch(rgb)) == rgb


def test_out_of_gamut_colours_lose_chroma_but_keep_lightness_and_hue():
    wanted = Oklch(0.6, 0.35, 150)
    assert min(oklch_to_linear(wanted)) < 0
    actual = rgb_to_oklch(oklch_to_rgb(wanted))
    assert actual.lightness == pytest.approx(wanted.lightness, abs=0.01)
    assert actual.hue == pytest.approx(wanted.hue, abs=1)
    assert actual.chroma < wanted.chroma


def test_hex_round_trip():
    assert rgb_to_hex(hex_to_rgb("#0a1B2c")) == "#0A1B2C"

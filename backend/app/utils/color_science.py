"""Colour spaces and colour difference, in plain Python so the core install needs no numpy.

CIELAB (D65) with CIEDE2000 measures how far apart two colours look. OKLCH describes a colour
(lightness, chroma, hue) and generates palettes, because its hue stays put as lightness changes.
"""

from math import atan2, cos, degrees, exp, hypot, pi, radians, sin, sqrt
from typing import NamedTuple

RGB = tuple[int, int, int]

_D65 = (0.95047, 1.0, 1.08883)
_LAB_EPSILON = 216 / 24389
_LAB_KAPPA = 24389 / 27
_CHROMA_PIVOT = 25.0**7
_SIXTY_THREE_DEGREES = radians(63)


class Lab(NamedTuple):
    lightness: float
    a: float
    b: float

    @property
    def chroma(self) -> float:
        return hypot(self.a, self.b)

    @property
    def hue(self) -> float:
        return degrees(atan2(self.b, self.a)) % 360


class Oklch(NamedTuple):
    lightness: float
    chroma: float
    hue: float


class ColorDifference(NamedTuple):
    """A CIEDE2000 distance and its signed parts, each already divided by its weighting."""

    total: float
    lightness: float
    chroma: float
    hue: float


def hex_to_rgb(value: str) -> RGB:
    digits = value.lstrip("#")
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def rgb_to_hex(rgb: RGB) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _decode(channel: float) -> float:
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _encode(value: float) -> float:
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


_LINEAR = tuple(_decode(i / 255) for i in range(256))


def rgb_to_linear(rgb: RGB) -> tuple[float, float, float]:
    return _LINEAR[rgb[0]], _LINEAR[rgb[1]], _LINEAR[rgb[2]]


def linear_to_rgb(linear: tuple[float, float, float]) -> RGB:
    r, g, b = (round(_encode(min(1.0, max(0.0, c))) * 255) for c in linear)
    return r, g, b


def _lab_curve(t: float) -> float:
    return t ** (1 / 3) if t > _LAB_EPSILON else (_LAB_KAPPA * t + 16) / 116


def rgb_to_lab(rgb: RGB) -> Lab:
    r, g, b = rgb_to_linear(rgb)
    x = _lab_curve((0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / _D65[0])
    y = _lab_curve((0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / _D65[1])
    z = _lab_curve((0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / _D65[2])
    return Lab(116 * y - 16, 500 * (x - y), 200 * (y - z))


def hex_to_lab(value: str) -> Lab:
    return rgb_to_lab(hex_to_rgb(value))


# Matrices from Ottosson (2020), https://bottosson.github.io/posts/oklab/
def rgb_to_oklch(rgb: RGB) -> Oklch:
    r, g, b = rgb_to_linear(rgb)
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    lightness = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b_ = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return Oklch(lightness, hypot(a, b_), degrees(atan2(b_, a)) % 360)


def oklch_to_linear(color: Oklch) -> tuple[float, float, float]:
    """Linear sRGB, which falls outside 0 to 1 when the colour is out of gamut."""
    a = color.chroma * cos(radians(color.hue))
    b = color.chroma * sin(radians(color.hue))
    l_ = (color.lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (color.lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (color.lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )


def _in_gamut(linear: tuple[float, float, float]) -> bool:
    return all(-1e-4 <= c <= 1 + 1e-4 for c in linear)


def oklch_to_rgb(color: Oklch) -> RGB:
    """The nearest sRGB colour, found by lowering chroma at constant lightness and hue."""
    linear = oklch_to_linear(color)
    if not _in_gamut(linear):
        low, high = 0.0, color.chroma
        for _ in range(24):
            middle = (low + high) / 2
            if _in_gamut(oklch_to_linear(color._replace(chroma=middle))):
                low = middle
            else:
                high = middle
        linear = oklch_to_linear(color._replace(chroma=low))
    return linear_to_rgb(linear)


def ciede2000(reference: Lab, sample: Lab, k_lightness: float = 1.0) -> ColorDifference:
    """How far `sample` is from `reference`, after Sharma, Wu and Dalal (2005).

    k_lightness=2 halves the weight of lightness, the textile trade's 2:1 convention. The parts
    are positive when the sample is lighter, more saturated, or at a higher hue angle.
    """
    l1, a1, b1 = reference
    l2, a2, b2 = sample
    mean_c7 = ((hypot(a1, b1) + hypot(a2, b2)) / 2) ** 7
    stretch = 1.5 - 0.5 * sqrt(mean_c7 / (mean_c7 + _CHROMA_PIVOT))
    a1 *= stretch
    a2 *= stretch
    c1, c2 = hypot(a1, b1), hypot(a2, b2)
    h1, h2 = atan2(b1, a1) % (2 * pi), atan2(b2, a2) % (2 * pi)

    # A grey has no hue, so it takes the other colour's: no hue difference, and their mean is that hue.
    if c1 * c2 == 0:
        delta_h = 0.0
        mean_h = h1 + h2
    else:
        delta_h = h2 - h1
        mean_h = (h1 + h2) / 2
        if delta_h > pi:
            delta_h -= 2 * pi
            mean_h += pi if h1 + h2 < 2 * pi else -pi
        elif delta_h < -pi:
            delta_h += 2 * pi
            mean_h += pi if h1 + h2 < 2 * pi else -pi

    mean_l = (l1 + l2) / 2
    mean_c = (c1 + c2) / 2
    t = (
        1
        - 0.17 * cos(mean_h - pi / 6)
        + 0.24 * cos(2 * mean_h)
        + 0.32 * cos(3 * mean_h + pi / 30)
        - 0.20 * cos(4 * mean_h - _SIXTY_THREE_DEGREES)
    )
    offset = (mean_l - 50) ** 2
    s_l = 1 + 0.015 * offset / sqrt(20 + offset)
    s_c = 1 + 0.045 * mean_c
    s_h = 1 + 0.015 * mean_c * t
    mean_c7 = mean_c**7
    rotation = (
        -2
        * sqrt(mean_c7 / (mean_c7 + _CHROMA_PIVOT))
        * sin(pi / 3 * exp(-(((degrees(mean_h) - 275) / 25) ** 2)))
    )

    d_l = (l2 - l1) / (k_lightness * s_l)
    d_c = (c2 - c1) / s_c
    d_h = 2 * sqrt(c1 * c2) * sin(delta_h / 2) / s_h
    total = sqrt(max(0.0, d_l * d_l + d_c * d_c + d_h * d_h + rotation * d_c * d_h))
    return ColorDifference(total, d_l, d_c, d_h)

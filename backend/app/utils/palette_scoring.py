"""Scores garment colours against a personal palette. Pure functions: no database, no I/O.

A colour's fit is its CIEDE2000 distance to the nearest swatch, with lightness weighted at half
because people forgive a lighter or darker shade sooner than a different hue. The thresholds are
starting values, to be calibrated against real wardrobes.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import quantiles
from typing import Any, NamedTuple

from app.utils.color_science import Lab, ciede2000, hex_to_lab
from app.utils.garment_vocabulary import COLOR_HEX, ITEM_ROLE, TYPES, normalize_color

K_LIGHTNESS = 2.0
IN_DISTANCE = 6.0
NEAR_DISTANCE = 11.0
OFF_DISTANCE = 20.0
IN_FIT = 0.75
NEAR_FIT = 0.40

# Below this chroma a garment colour reads as a neutral, and is compared only with the palette's own
# low-chroma swatches, so that grey is never "near" a muted sage.
NEUTRAL_CHROMA = 8.0
NEUTRAL_SWATCH_CHROMA = 14.0

# A part of the colour difference smaller than this is not worth naming.
REASON_MIN = 2.0
MAX_REASONS = 2

PRIMARY_WEIGHT = 0.7

# The 20-name vocabulary is coarse enough that a garment can sit well away from its shade's hex.
FINE_VOCABULARY_SIZE = 100

NEAR_FACE_RELEVANCE = 0.8


class Verdict(StrEnum):
    inside = "in"
    near = "near"
    off = "off"
    avoid = "avoid"


class SwatchRole(StrEnum):
    core = "core"
    neutral = "neutral"
    accent = "accent"
    avoid = "avoid"


class Confidence(StrEnum):
    high = "high"
    medium = "medium"
    low = "low"


# How close to a threshold a distance must be before the verdict is worded as "probably".
BORDERLINE_MARGIN = {Confidence.high: 0.0, Confidence.medium: 1.0, Confidence.low: 3.0}

NAMED_CONFIDENCE = Confidence.medium if len(COLOR_HEX) >= FINE_VOCABULARY_SIZE else Confidence.low

# How much a garment's colour matters, by how near the face it is worn. This is styling convention
# rather than measurement.
_ROLE_RELEVANCE = {
    "base_top": 1.0,
    "full_body": 1.0,
    "neckwear": 1.0,
    "mid_layer": 0.9,
    "suit": 0.9,
    "outer_layer": 0.8,
    "bottom": 0.3,
    "legwear": 0.2,
    "accessory": 0.2,
    "footwear": 0.15,
    "socks": 0.1,
}
_TYPE_RELEVANCE = {"scarf": 1.0, "hat": 0.9}
_UNKNOWN_RELEVANCE = 0.2


def relevance(item_type: str | None) -> float:
    key = (item_type or "").lower()
    if key in _TYPE_RELEVANCE:
        return _TYPE_RELEVANCE[key]
    return _ROLE_RELEVANCE.get(ITEM_ROLE.get(key, ""), _UNKNOWN_RELEVANCE)


NEAR_FACE_TYPES: tuple[str, ...] = tuple(t for t in TYPES if relevance(t) >= NEAR_FACE_RELEVANCE)


class ColorComponent(NamedTuple):
    hex: str
    weight: float


@dataclass(frozen=True)
class ColorProfile:
    components: tuple[ColorComponent, ...]
    confidence: Confidence


def named_profile(primary: str | None, colors: Sequence[str] | None) -> ColorProfile | None:
    """The profile implied by an item's stored shade names.

    Names outside the vocabulary have no hex. An unknown accent is dropped, but an unknown main
    colour leaves the item unscored: judging it on its trim would be misleading.
    """
    names = [c for c in (colors or []) if c]
    main = primary if primary and primary != "unknown" else None
    if main is None:
        if not names:
            return None
        main = names[0]
    main_key = normalize_color(main)
    if main_key is None:
        return None
    keys = dict.fromkeys(normalize_color(name) for name in names)
    rest = [key for key in keys if key is not None and key != main_key]
    if not rest:
        return ColorProfile((ColorComponent(COLOR_HEX[main_key], 1.0),), NAMED_CONFIDENCE)
    share = (1 - PRIMARY_WEIGHT) / len(rest)
    return ColorProfile(
        (
            ColorComponent(COLOR_HEX[main_key], PRIMARY_WEIGHT),
            *(ColorComponent(COLOR_HEX[key], share) for key in rest),
        ),
        NAMED_CONFIDENCE,
    )


def fit_for_distance(distance: float) -> float:
    if distance <= IN_DISTANCE:
        return 1 - (1 - IN_FIT) * distance / IN_DISTANCE
    if distance <= NEAR_DISTANCE:
        span = NEAR_DISTANCE - IN_DISTANCE
        return IN_FIT - (IN_FIT - NEAR_FIT) * (distance - IN_DISTANCE) / span
    if distance <= OFF_DISTANCE:
        return NEAR_FIT * (OFF_DISTANCE - distance) / (OFF_DISTANCE - NEAR_DISTANCE)
    return 0.0


def verdict_for_fit(fit: float) -> Verdict:
    # A distance of exactly 6 or 11 must not fall to the lower band through float rounding.
    if fit >= IN_FIT - 1e-9:
        return Verdict.inside
    if fit >= NEAR_FIT - 1e-9:
        return Verdict.near
    return Verdict.off


class _Swatch(NamedTuple):
    id: str
    lab: Lab


class ColorMatch(NamedTuple):
    distance: float | None
    nearest: str | None
    avoid_distance: float | None
    nearest_avoid: str | None

    def is_avoid(self, shift: float = 0.0) -> bool:
        return (
            self.avoid_distance is not None
            and self.avoid_distance + shift <= IN_DISTANCE
            and (self.distance is None or self.avoid_distance < self.distance)
        )

    def fit(self, shift: float = 0.0) -> float | None:
        if self.is_avoid(shift):
            return 0.0
        if self.distance is None:
            return None
        return fit_for_distance(max(0.0, self.distance + shift))


@dataclass(frozen=True)
class PaletteMatch:
    fit: float
    verdict: Verdict
    confidence: Confidence
    borderline: bool
    # The item's main colour and the swatch it was judged against.
    hex: str
    nearest_swatch_id: str
    distance: float
    reasons: tuple[str, ...]
    range_notes: tuple[str, ...]

    def detail(self) -> dict[str, Any]:
        return {
            "confidence": self.confidence.value,
            "borderline": self.borderline,
            "hex": self.hex,
            "nearest_swatch_id": self.nearest_swatch_id,
            "reasons": list(self.reasons),
            "range_notes": list(self.range_notes),
        }


class Envelope(NamedTuple):
    lightness: tuple[float, float]
    chroma: tuple[float, float]


def _hue_gap(hue: float, target: float) -> float:
    return abs((hue - target + 180) % 360 - 180)


def _reasons(swatch: Lab, color: Lab) -> tuple[str, ...]:
    difference = ciede2000(swatch, color, K_LIGHTNESS)
    # CIELAB yellow sits at about 90 degrees and blue opposite it.
    warmer = _hue_gap(color.hue, 90) < _hue_gap(swatch.hue, 90)
    parts = [
        (abs(difference.lightness), "lighter" if difference.lightness > 0 else "darker"),
        (abs(difference.chroma), "more_saturated" if difference.chroma > 0 else "more_muted"),
        (abs(difference.hue), "warmer" if warmer else "cooler"),
    ]
    parts.sort(key=lambda part: part[0], reverse=True)
    return tuple(code for size, code in parts[:MAX_REASONS] if size > REASON_MIN)


class Palette:
    """A palette document prepared for scoring many items."""

    def __init__(self, document: dict[str, Any]):
        self._labs: dict[str, Lab] = {}
        matches: list[_Swatch] = []
        avoids: list[_Swatch] = []
        for swatch in document.get("swatches") or []:
            entry = _Swatch(swatch["id"], hex_to_lab(swatch["hex"]))
            self._labs[entry.id] = entry.lab
            (avoids if swatch["role"] == SwatchRole.avoid else matches).append(entry)
        self._matches = matches
        self._avoids = avoids
        self._neutral_matches = _neutrals(matches) or matches
        self._neutral_avoids = _neutrals(avoids)
        self.envelope = _envelope([s.lab for s in matches])
        # Most items share a few named shades, so each distinct colour is measured once.
        self._cache: dict[str, ColorMatch] = {}

    def match_color(self, value: str) -> ColorMatch:
        cached = self._cache.get(value)
        if cached is None:
            lab = hex_to_lab(value)
            neutral = lab.chroma < NEUTRAL_CHROMA
            distance, nearest = _nearest(lab, self._neutral_matches if neutral else self._matches)
            avoid_distance, nearest_avoid = _nearest(
                lab, self._neutral_avoids if neutral else self._avoids
            )
            cached = ColorMatch(distance, nearest, avoid_distance, nearest_avoid)
            self._cache[value] = cached
        return cached

    def score(self, profile: ColorProfile | None) -> PaletteMatch | None:
        if profile is None or not profile.components:
            return None
        matches = [(c.weight, self.match_color(c.hex)) for c in profile.components]
        overall = _overall(matches)
        if overall is None:
            return None
        fit, verdict = overall

        margin = BORDERLINE_MARGIN[profile.confidence]
        borderline = margin > 0 and any(
            (shifted := _overall(matches, shift)) is not None and shifted[1] != verdict
            for shift in (-margin, margin)
        )

        # Explained through the largest colour that could be judged at all.
        main, match = max(
            (
                (component, match)
                for component, (_, match) in zip(profile.components, matches, strict=True)
                if match.fit() is not None
            ),
            key=lambda pair: pair[0].weight,
        )
        if match.is_avoid():
            swatch_id, distance = match.nearest_avoid, match.avoid_distance
        else:
            swatch_id, distance = match.nearest, match.distance
        assert swatch_id is not None and distance is not None
        lab = hex_to_lab(main.hex)
        return PaletteMatch(
            fit=fit,
            verdict=verdict,
            confidence=profile.confidence,
            borderline=borderline,
            hex=main.hex,
            nearest_swatch_id=swatch_id,
            distance=distance,
            reasons=_reasons(self._labs[swatch_id], lab),
            range_notes=self._range_notes(lab) if verdict == Verdict.off else (),
        )

    def _range_notes(self, color: Lab) -> tuple[str, ...]:
        """Where a colour falls outside the palette as a whole, not just its nearest swatch."""
        if self.envelope is None or color.chroma < NEUTRAL_CHROMA:
            return ()
        notes = []
        if color.lightness < self.envelope.lightness[0]:
            notes.append("darker_than_palette")
        elif color.lightness > self.envelope.lightness[1]:
            notes.append("lighter_than_palette")
        if color.chroma < self.envelope.chroma[0]:
            notes.append("more_muted_than_palette")
        elif color.chroma > self.envelope.chroma[1]:
            notes.append("brighter_than_palette")
        return tuple(notes)


def _overall(
    matches: list[tuple[float, ColorMatch]], shift: float = 0.0
) -> tuple[float, Verdict] | None:
    """The item's fit and verdict, with every distance moved by `shift`."""
    scored = [(w, m, fit) for w, m in matches if (fit := m.fit(shift)) is not None]
    total = sum(w for w, _, _ in scored)
    if total <= 0:
        return None
    fit = sum(w * f for w, _, f in scored) / total
    # A trim in an avoided colour lowers the fit; only half the garment or more makes it one to avoid.
    if sum(w for w, m, _ in scored if m.is_avoid(shift)) * 2 >= total:
        return fit, Verdict.avoid
    return fit, verdict_for_fit(fit)


def _neutrals(swatches: list[_Swatch]) -> list[_Swatch]:
    return [s for s in swatches if s.lab.chroma < NEUTRAL_SWATCH_CHROMA]


def _nearest(color: Lab, swatches: Iterable[_Swatch]) -> tuple[float | None, str | None]:
    best: float | None = None
    best_id = None
    for swatch in swatches:
        distance = ciede2000(swatch.lab, color, K_LIGHTNESS).total
        if best is None or distance < best:
            best, best_id = distance, swatch.id
    return best, best_id


def _envelope(labs: list[Lab]) -> Envelope | None:
    """The 10th to 90th percentile of lightness and chroma among the chromatic swatches."""
    chromatic = [lab for lab in labs if lab.chroma >= NEUTRAL_CHROMA]
    if len(chromatic) < 2:
        return None
    lightness = quantiles((lab.lightness for lab in chromatic), n=10, method="inclusive")
    chroma = quantiles((lab.chroma for lab in chromatic), n=10, method="inclusive")
    return Envelope((lightness[0], lightness[-1]), (chroma[0], chroma[-1]))

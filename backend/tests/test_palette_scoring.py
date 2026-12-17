import random
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.schemas.palette import PRESETS
from app.utils.garment_vocabulary import COLOR_HEX, TYPES
from app.utils.palette_scoring import (
    IN_DISTANCE,
    NEAR_DISTANCE,
    NEAR_FACE_TYPES,
    ColorComponent,
    ColorProfile,
    Confidence,
    Palette,
    Verdict,
    fit_for_distance,
    named_profile,
    relevance,
    verdict_for_fit,
)

BACKEND = Path(__file__).resolve().parents[1]
SAGE, NAVY, GREY, BLACK, RED = "#7A8B6F", "#1B2A4A", "#808080", "#1A1A1A", "#C44536"


def palette(*swatches: tuple[str, str]) -> Palette:
    return Palette(
        {
            "swatches": [
                {"id": f"s{i:02d}", "hex": value, "role": role}
                for i, (value, role) in enumerate(swatches, 1)
            ]
        }
    )


def preset(key: str) -> Palette:
    swatches = next(p["swatches"] for p in PRESETS if p["key"] == key)
    return palette(*((s["hex"], s["role"]) for s in swatches))


def profile(*components: tuple[str, float], confidence=Confidence.high) -> ColorProfile:
    return ColorProfile(tuple(ColorComponent(*c) for c in components), confidence)


def solid(value: str, confidence=Confidence.high) -> ColorProfile:
    return profile((value, 1.0), confidence=confidence)


class TestFitCurve:
    def test_passes_through_the_documented_points(self):
        points = {0: 1.0, 6: 0.75, 11: 0.40, 20: 0.0, 35: 0.0}
        for distance, fit in points.items():
            assert fit_for_distance(distance) == pytest.approx(fit)

    def test_never_rises_with_distance(self):
        fits = [fit_for_distance(i / 20) for i in range(800)]
        assert fits == sorted(fits, reverse=True)

    def test_thresholds_belong_to_the_better_band(self):
        assert verdict_for_fit(fit_for_distance(IN_DISTANCE)) == Verdict.inside
        assert verdict_for_fit(fit_for_distance(IN_DISTANCE + 0.01)) == Verdict.near
        assert verdict_for_fit(fit_for_distance(NEAR_DISTANCE)) == Verdict.near
        assert verdict_for_fit(fit_for_distance(NEAR_DISTANCE + 0.01)) == Verdict.off


class TestPresets:
    def test_there_are_twelve(self):
        assert len({p["key"] for p in PRESETS}) == len(PRESETS) == 12

    def test_committed_file_matches_the_generator(self):
        result = subprocess.run(
            [sys.executable, "scripts/gen_palette_presets.py", "--check"],
            cwd=BACKEND,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr

    @pytest.mark.parametrize("entry", PRESETS, ids=lambda p: p["key"])
    def test_every_swatch_is_in_its_own_palette(self, entry):
        prepared = preset(entry["key"])
        assert 28 <= len(entry["swatches"]) <= 29
        for swatch in entry["swatches"]:
            assert re.fullmatch(r"#[0-9A-F]{6}", swatch["hex"])
            match = prepared.score(solid(swatch["hex"]))
            assert match.verdict == Verdict.inside
            assert match.fit == pytest.approx(1)

    # How the two seasons are conventionally described, as a check on the thresholds.
    @pytest.mark.parametrize(
        ("shade", "soft_autumn", "true_winter"),
        [
            ("black", "off", "in"),
            ("navy", "off", "in"),
            ("tan", "in", "off"),
            ("olive", "in", "off"),
        ],
    )
    def test_conventional_shades(self, shade, soft_autumn, true_winter):
        item = solid(COLOR_HEX[shade])
        assert preset("soft-autumn").score(item).verdict == soft_autumn
        assert preset("true-winter").score(item).verdict == true_winter


class TestNeutrals:
    def test_grey_is_not_compared_with_a_muted_sage(self):
        muted = "#8A9484"
        with_neutral = palette((muted, "core"), (BLACK, "neutral"))
        # Same lightness as the sage, but the only neutral on offer is black.
        assert with_neutral.score(solid("#909090")).nearest_swatch_id in {"s01", "s02"}
        clear_sage = palette(("#7E9A72", "core"), (BLACK, "neutral"))
        assert clear_sage.score(solid("#909090")).nearest_swatch_id == "s02"

    def test_every_swatch_counts_when_the_palette_has_no_neutral(self):
        match = palette((SAGE, "core")).score(solid(GREY))
        assert match.nearest_swatch_id == "s01"

    def test_black_is_accepted_once_the_user_adds_it(self):
        swatches = next(p["swatches"] for p in PRESETS if p["key"] == "soft-autumn")
        own = palette(*((s["hex"], s["role"]) for s in swatches), (BLACK, "neutral"))
        assert own.score(solid(BLACK)).verdict == Verdict.inside


class TestAvoid:
    def test_near_an_avoided_swatch(self):
        match = palette((SAGE, "core"), (RED, "avoid")).score(solid(RED))
        assert (match.verdict, match.fit, match.nearest_swatch_id) == (Verdict.avoid, 0, "s02")

    def test_a_closer_match_wins_over_an_avoided_neighbour(self):
        match = palette((RED, "core"), ("#C84A3B", "avoid")).score(solid(RED))
        assert match.verdict == Verdict.inside

    def test_an_avoid_swatch_is_never_a_match_target(self):
        match = palette((SAGE, "core"), (NAVY, "avoid")).score(solid("#33508A"))
        assert match.verdict == Verdict.off
        assert match.nearest_swatch_id == "s01"

    def test_only_avoided_colours_can_be_judged_without_match_swatches(self):
        avoid_only = palette((RED, "avoid"))
        assert avoid_only.score(solid(RED)).verdict == Verdict.avoid
        assert avoid_only.score(solid(SAGE)) is None

    def test_an_avoided_trim_lowers_the_fit_without_condemning_the_item(self):
        own = palette((SAGE, "core"), (RED, "avoid"))
        trimmed = own.score(profile((SAGE, 0.8), (RED, 0.2)))
        assert trimmed.verdict == Verdict.inside
        assert trimmed.fit == pytest.approx(0.8)
        assert own.score(profile((SAGE, 0.4), (RED, 0.6))).verdict == Verdict.avoid


class TestMultiColour:
    def test_fit_is_the_weighted_mean(self):
        own = palette((SAGE, "core"))
        match = own.score(profile((SAGE, 0.6), ("#FF00FF", 0.4)))
        assert match.fit == pytest.approx(0.6)
        assert match.verdict == Verdict.near

    def test_is_explained_through_the_largest_colour(self):
        own = palette((SAGE, "core"), (NAVY, "core"))
        match = own.score(profile((SAGE, 0.3), (NAVY, 0.7)))
        assert (match.hex, match.nearest_swatch_id) == (NAVY, "s02")


class TestNamedProfile:
    def test_primary_takes_most_of_the_weight(self):
        result = named_profile("navy", ["navy", "white", "red"])
        assert [c.hex for c in result.components] == [
            COLOR_HEX["navy"],
            COLOR_HEX["white"],
            COLOR_HEX["red"],
        ]
        assert [c.weight for c in result.components] == pytest.approx([0.7, 0.15, 0.15])

    def test_single_colour(self):
        assert named_profile("navy", ["navy"]).components == ((COLOR_HEX["navy"], 1.0),)
        assert named_profile("navy", None).components == ((COLOR_HEX["navy"], 1.0),)

    @pytest.mark.parametrize("primary", [None, "", "unknown"])
    def test_the_first_listed_colour_stands_in_for_a_missing_primary(self, primary):
        assert named_profile(primary, ["red", "white"]).components[0].hex == COLOR_HEX["red"]

    def test_unknown_names(self):
        # No hex to judge, and the white trim must not stand in for the garment.
        assert named_profile("salmon-ish", ["salmon-ish", "white"]) is None
        assert named_profile("white", ["white", "salmon-ish"]).components == (
            (COLOR_HEX["white"], 1.0),
        )

    def test_nothing_to_score(self):
        assert named_profile(None, []) is None
        assert palette((SAGE, "core")).score(None) is None


class TestConfidence:
    # Nudged along lightness until it sits just inside the "in" threshold.
    def _just_inside(self, own: Palette) -> str:
        for level in range(0x7F, 0xFF):
            value = f"#{level:02X}{level:02X}{level:02X}"
            if IN_DISTANCE - 0.9 < own.match_color(value).distance <= IN_DISTANCE:
                return value
        raise AssertionError("no grey landed near the threshold")

    def test_borderline_depends_on_the_source(self):
        own = palette((GREY, "neutral"))
        value = self._just_inside(own)
        verdicts = {c: own.score(solid(value, c)) for c in Confidence}
        assert {m.verdict for m in verdicts.values()} == {Verdict.inside}
        assert not verdicts[Confidence.high].borderline
        assert verdicts[Confidence.medium].borderline
        assert verdicts[Confidence.low].borderline

    def test_an_exact_match_is_never_borderline(self):
        for confidence in Confidence:
            assert not palette((SAGE, "core")).score(solid(SAGE, confidence)).borderline


class TestReasons:
    @pytest.mark.parametrize(
        ("swatch", "color", "expected"),
        [
            ("#808080", "#303030", {"darker"}),
            ("#606060", "#C8C8C8", {"lighter"}),
            ("#C04040", "#A87878", {"more_muted"}),
            ("#A87878", "#C83030", {"more_saturated"}),
            ("#C0504D", "#C07A30", {"warmer"}),
            ("#4D9A6A", "#3A94A0", {"cooler"}),
        ],
    )
    def test_names_the_main_difference(self, swatch, color, expected):
        reasons = palette((swatch, "core")).score(solid(color)).reasons
        assert reasons[0] in expected
        assert len(reasons) <= 2

    def test_nothing_to_explain_for_the_same_colour(self):
        assert palette((SAGE, "core")).score(solid(SAGE)).reasons == ()

    def test_range_notes_describe_the_whole_palette(self):
        match = preset("soft-autumn").score(solid("#FF00C8"))
        assert match.verdict == Verdict.off
        assert "brighter_than_palette" in match.range_notes
        assert preset("soft-autumn").score(solid(COLOR_HEX["tan"])).range_notes == ()


class TestRelevance:
    @pytest.mark.parametrize(
        ("item_type", "expected"),
        [
            ("t-shirt", 1.0),
            ("dress", 1.0),
            ("scarf", 1.0),
            ("Hat", 0.9),
            ("coat", 0.8),
            ("jeans", 0.3),
            ("belt", 0.2),
            ("shoes", 0.15),
            ("socks", 0.1),
            ("unknown", 0.2),
            (None, 0.2),
        ],
    )
    def test_weights(self, item_type, expected):
        assert relevance(item_type) == expected

    def test_near_face_types_are_the_weighty_ones(self):
        assert {"shirt", "scarf", "hat", "coat", "suit"} <= set(NEAR_FACE_TYPES)
        assert not {"jeans", "shoes", "belt", "socks"} & set(NEAR_FACE_TYPES)
        assert set(NEAR_FACE_TYPES) < set(TYPES)


def test_scores_two_thousand_distinct_items_against_sixty_swatches_within_budget():
    rng = random.Random(3)

    def color() -> str:
        return f"#{rng.randrange(1 << 24):06X}"

    own = palette(*((color(), "core") for _ in range(60)))
    items = [profile((color(), 0.8), (color(), 0.2)) for _ in range(2000)]
    # CPU time, because wall time on a busy machine says nothing about this code.
    started = time.process_time()
    for item in items:
        own.score(item)
    assert time.process_time() - started < 4

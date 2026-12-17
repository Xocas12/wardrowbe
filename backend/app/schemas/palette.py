import json
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.utils.palette_scoring import Confidence, SwatchRole, Verdict

MAX_SWATCHES = 80

_PRESETS_PATH = Path(__file__).parent.parent / "data" / "palette_presets.json"
PRESETS: list[dict] = json.loads(_PRESETS_PATH.read_text())["presets"]
PRESET_KEYS = frozenset(preset["key"] for preset in PRESETS)

Strictness = Literal["off", "gentle", "strict"]
Contrast = Literal["low", "medium", "high"]
PaletteSource = Literal["preset", "custom", "imported"]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$"), AfterValidator(str.upper)]


def _blank_is_none(value: str) -> str | None:
    return " ".join(value.split()) or None


PaletteName = Annotated[str, Field(max_length=50), AfterValidator(_blank_is_none)]


class SwatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Sent back unchanged for a swatch that already exists, so that stored verdicts still name the
    # right one. Left out for a new swatch, which the server numbers.
    id: str | None = Field(None, pattern=r"^s\d{1,6}$")
    hex: HexColor
    name: PaletteName | None = None
    role: SwatchRole = SwatchRole.core


class PaletteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: PaletteName | None = None
    source: PaletteSource = "custom"
    preset_key: str | None = None
    strictness: Strictness = "gentle"
    contrast: Contrast | None = None
    swatches: list[SwatchInput] = Field(min_length=1, max_length=MAX_SWATCHES)

    @field_validator("preset_key")
    @classmethod
    def _known_preset(cls, value: str | None) -> str | None:
        if value is not None and value not in PRESET_KEYS:
            raise ValueError("Unknown preset")
        return value

    @model_validator(mode="after")
    def _ids_unique(self) -> "PaletteInput":
        ids = [s.id for s in self.swatches if s.id]
        if len(ids) != len(set(ids)):
            raise ValueError("Swatch ids must be unique")
        return self


class Swatch(BaseModel):
    id: str
    hex: str
    name: str | None = None
    role: SwatchRole


class PaletteResponse(BaseModel):
    version: int
    rev: int
    name: str | None = None
    source: PaletteSource
    preset_key: str | None = None
    strictness: Strictness
    contrast: Contrast | None = None
    swatches: list[Swatch]
    # True when the wardrobe is too large to rescore in the request and a job was queued instead.
    rescoring: bool = False


class PresetSwatch(BaseModel):
    hex: str
    role: SwatchRole


class PalettePreset(BaseModel):
    key: str
    swatches: list[PresetSwatch]


class ItemPalette(BaseModel):
    fit: int
    verdict: Verdict
    confidence: Confidence
    borderline: bool
    hex: str
    nearest_swatch_id: str
    reasons: list[str] = Field(default_factory=list)
    range_notes: list[str] = Field(default_factory=list)


class PaletteCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hex: HexColor | None = None
    item_id: UUID | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "PaletteCheckRequest":
        if (self.hex is None) == (self.item_id is None):
            raise ValueError("Send either hex or item_id")
        return self


class PaletteCheckResponse(BaseModel):
    # Null when there is no colour the palette can judge.
    match: ItemPalette | None
    nearest_swatch: Swatch | None

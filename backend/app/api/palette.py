from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.database import DbSession
from app.models.user import User
from app.schemas.palette import (
    PRESETS,
    ItemPalette,
    PaletteCheckRequest,
    PaletteCheckResponse,
    PaletteInput,
    PalettePreset,
    PaletteResponse,
    Swatch,
)
from app.services.item_service import ItemService
from app.services.palette_service import PaletteService, item_profile, palette_columns
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.palette_scoring import ColorComponent, ColorProfile, Confidence, Palette

router = APIRouter(prefix="/palette", tags=["Palette"])


@router.get("", response_model=PaletteResponse | None)
async def get_palette(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict | None:
    return await PaletteService(db).get(current_user.id)


@router.put("", response_model=PaletteResponse)
async def put_palette(
    data: PaletteInput,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    document, rescoring = await PaletteService(db).save(current_user.id, data)
    return {**document, "rescoring": rescoring}


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_palette(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    await PaletteService(db).delete(current_user.id)


@router.get("/presets", response_model=list[PalettePreset])
async def list_presets(
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[dict]:
    return PRESETS


def _check_response(document: dict, profile: ColorProfile | None) -> PaletteCheckResponse:
    match = Palette(document).score(profile)
    if match is None:
        return PaletteCheckResponse(match=None, nearest_swatch=None)
    columns = palette_columns(match)
    nearest = next(s for s in document["swatches"] if s["id"] == match.nearest_swatch_id)
    return PaletteCheckResponse(
        match=ItemPalette(
            fit=columns["palette_fit"], verdict=match.verdict, **columns["palette_match"]
        ),
        nearest_swatch=Swatch(**nearest),
    )


async def _palette_or_409(db: DbSession, user: User) -> dict:
    document = await PaletteService(db).get(user.id)
    if not document:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "PALETTE_NOT_SET", "Set up a colour palette first"
        )
    return document


@router.post("/check", response_model=PaletteCheckResponse)
async def check_color(
    data: PaletteCheckRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PaletteCheckResponse:
    document = await _palette_or_409(db, current_user)
    if data.item_id is None:
        assert data.hex is not None
        profile = ColorProfile((ColorComponent(data.hex, 1.0),), Confidence.high)
        return _check_response(document, profile)
    item = await ItemService(db).get_by_id(data.item_id, current_user.id)
    if item is None:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found")
    return _check_response(document, item_profile(item))

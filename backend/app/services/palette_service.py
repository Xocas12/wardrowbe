import asyncio
import logging
from typing import Any
from uuid import UUID

from arq import create_pool
from sqlalchemy import bindparam, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.schemas.palette import PaletteInput
from app.services.preference_service import PreferenceService
from app.utils.palette_scoring import ColorProfile, Palette, PaletteMatch, named_profile
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)

PALETTE_VERSION = 1
# Above this many items a palette change is rescored by the worker rather than in the request.
MAX_INLINE_RESCORE = 2000

_ITEMS = ClothingItem.__table__


def palette_columns(match: PaletteMatch | None) -> dict[str, Any]:
    if match is None:
        return {"palette_fit": None, "palette_verdict": None, "palette_match": None}
    return {
        "palette_fit": round(match.fit * 100),
        "palette_verdict": match.verdict.value,
        "palette_match": match.detail(),
    }


def item_profile(item: Any) -> ColorProfile | None:
    """The colours to judge an item by. Takes an item, or a row with the same columns."""
    return named_profile(item.primary_color, item.colors)


def score_item(item: ClothingItem, palette: Palette | None) -> None:
    """Refresh an item's derived palette columns. Call it after writing the item's colours."""
    match = palette.score(item_profile(item)) if palette else None
    for column, value in palette_columns(match).items():
        setattr(item, column, value)


async def lock_palette(db: AsyncSession, user_id: UUID) -> Palette | None:
    """Read the palette and hold it still until the transaction ends.

    invariant: take this before locking any item row. A palette change locks the palette and then
    the items, so keeping that order means the two cannot deadlock, and an item saved while the
    palette changes is never left with a verdict from the old one.
    """
    document = await db.scalar(
        select(UserPreference.color_palette)
        .where(UserPreference.user_id == user_id)
        .with_for_update(read=True)
    )
    return Palette(document) if document else None


def _changed_rows(rows: list[Any], palette: Palette | None) -> list[dict[str, Any]]:
    changed = []
    for row in rows:
        columns = palette_columns(palette.score(item_profile(row)) if palette else None)
        if any(getattr(row, name) != value for name, value in columns.items()):
            changed.append({"item_id": row.id, **{f"new_{k}": v for k, v in columns.items()}})
    return changed


async def rescore_items(db: AsyncSession, user_id: UUID, palette: Palette | None) -> int:
    """Rescore all of a user's items, archived ones included, and return how many changed."""
    result = await db.execute(
        select(
            _ITEMS.c.id,
            _ITEMS.c.primary_color,
            _ITEMS.c.colors,
            _ITEMS.c.palette_fit,
            _ITEMS.c.palette_verdict,
            _ITEMS.c.palette_match,
        )
        .where(_ITEMS.c.user_id == user_id)
        .order_by(_ITEMS.c.id)
        .with_for_update()
    )
    # In a thread because a large wardrobe takes long enough to stall other requests.
    changed = await asyncio.to_thread(_changed_rows, list(result), palette)
    if changed:
        await db.execute(
            update(_ITEMS)
            .where(_ITEMS.c.id == bindparam("item_id"))
            .values(
                palette_fit=bindparam("new_palette_fit"),
                palette_verdict=bindparam("new_palette_verdict"),
                palette_match=bindparam("new_palette_match"),
            ),
            changed,
        )
    return len(changed)


def _with_ids(swatches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    number = max((int(s["id"][1:]) for s in swatches if s["id"]), default=0)
    numbered = []
    for swatch in swatches:
        swatch_id = swatch["id"]
        if not swatch_id:
            number += 1
            swatch_id = f"s{number:02d}"
        numbered.append({**swatch, "id": swatch_id})
    return numbered


class PaletteService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, user_id: UUID) -> dict | None:
        return await self.db.scalar(
            select(UserPreference.color_palette).where(UserPreference.user_id == user_id)
        )

    async def save(self, user_id: UUID, data: PaletteInput) -> tuple[dict, bool]:
        """Replace the palette and rescore the wardrobe.

        Returns the stored palette, and whether the rescoring was left to the worker.
        """
        await PreferenceService(self.db).get_or_create_preferences(user_id)
        preferences = await self._locked(user_id)
        assert preferences is not None
        previous = preferences.color_palette or {}
        document = {
            "version": PALETTE_VERSION,
            "rev": previous.get("rev", 0) + 1,
            **data.model_dump(mode="json"),
        }
        document["swatches"] = _with_ids(document["swatches"])
        preferences.color_palette = document
        await self.db.flush()
        return document, await self._rescore_or_queue(user_id, Palette(document))

    async def delete(self, user_id: UUID) -> None:
        preferences = await self._locked(user_id)
        if preferences is None or preferences.color_palette is None:
            return
        preferences.color_palette = None
        await self.db.flush()
        # Clearing needs no colour maths, so it is done at once whatever the wardrobe's size.
        await rescore_items(self.db, user_id, None)
        await self.db.commit()

    async def _locked(self, user_id: UUID) -> UserPreference | None:
        return await self.db.scalar(
            select(UserPreference)
            .where(UserPreference.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def _rescore_or_queue(self, user_id: UUID, palette: Palette) -> bool:
        count = await self.db.scalar(
            select(func.count()).select_from(_ITEMS).where(_ITEMS.c.user_id == user_id)
        )
        if (count or 0) <= MAX_INLINE_RESCORE:
            await rescore_items(self.db, user_id, palette)
            await self.db.commit()
            return False
        # Committed first, because the worker reads the palette on its own connection.
        await self.db.commit()
        if await self._enqueue(user_id):
            return True
        await rescore_items(self.db, user_id, await lock_palette(self.db, user_id))
        await self.db.commit()
        return False

    @staticmethod
    async def _enqueue(user_id: UUID) -> bool:
        try:
            redis = await create_pool(get_redis_settings())
            try:
                await redis.enqueue_job(
                    "rescore_palette_job", str(user_id), _queue_name=TAGGING_QUEUE
                )
            finally:
                await redis.aclose()
            return True
        except Exception as e:
            logger.error("Failed to queue palette rescoring, doing it in the request: %s", e)
            return False

from uuid import UUID

from app.services.palette_service import lock_palette, rescore_items
from app.workers.db import get_db_session


async def rescore_palette_job(ctx: dict, user_id: str) -> dict:
    db = get_db_session(ctx)
    try:
        # Read here rather than passed in, so a job that waited behind a newer change uses that one.
        palette = await lock_palette(db, UUID(user_id))
        changed = await rescore_items(db, UUID(user_id), palette)
        await db.commit()
        return {"status": "success", "changed": changed}
    finally:
        await db.close()

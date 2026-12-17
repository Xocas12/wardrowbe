import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.schemas.item import ItemUpdate
from app.schemas.palette import PRESETS
from app.services import palette_service
from app.services.ai_service import ClothingTags
from app.services.item_service import ItemService
from app.utils.garment_vocabulary import COLOR_HEX
from app.workers import tagging
from app.workers.palette import rescore_palette_job
from tests.migration_helpers import migration_downgrade

API = "/api/v1"
NAVY, RED = COLOR_HEX["navy"], COLOR_HEX["red"]
PALETTE = {
    "name": "Mine",
    "strictness": "strict",
    "swatches": [
        {"hex": NAVY, "name": "Ink", "role": "core"},
        {"hex": RED, "role": "avoid"},
    ],
}


def make_item(user_id, primary="navy", colors=None, item_type="shirt", **fields) -> ClothingItem:
    return ClothingItem(
        user_id=user_id,
        type=item_type,
        image_path=f"{user_id}/{uuid4()}.jpg",
        primary_color=primary,
        colors=colors if colors is not None else ([primary] if primary else []),
        tags={},
        status=ItemStatus.ready,
        **fields,
    )


async def add_items(db, *items):
    db.add_all(items)
    await db.commit()


async def columns(db, item):
    await db.refresh(item)
    return item.palette_fit, item.palette_verdict


@pytest.fixture
def put(client, auth_headers):
    async def call(body=PALETTE, expected=200):
        response = await client.put(f"{API}/palette", json=body, headers=auth_headers)
        assert response.status_code == expected, response.text
        return response.json()

    return call


class TestCrud:
    async def test_starts_empty(self, client, auth_headers):
        response = await client.get(f"{API}/palette", headers=auth_headers)
        assert (response.status_code, response.json()) == (200, None)

    async def test_round_trip_numbers_swatches_and_counts_revisions(
        self, client, auth_headers, put
    ):
        first = await put()
        assert first["rev"] == 1
        assert first["rescoring"] is False
        assert [(s["id"], s["hex"], s["name"], s["role"]) for s in first["swatches"]] == [
            ("s01", NAVY.upper(), "Ink", "core"),
            ("s02", RED.upper(), None, "avoid"),
        ]
        stored = (await client.get(f"{API}/palette", headers=auth_headers)).json()
        assert stored == first

        # A kept swatch keeps its id, and a new one never takes over an id that was just removed.
        kept = first["swatches"][1]
        second = await put({**PALETTE, "swatches": [kept, {"hex": "#abcdef"}]})
        assert second["rev"] == 2
        assert [(s["id"], s["hex"]) for s in second["swatches"]] == [
            ("s02", RED.upper()),
            ("s03", "#ABCDEF"),
        ]

    async def test_delete(self, client, auth_headers, put):
        await put()
        for _ in range(2):
            response = await client.delete(f"{API}/palette", headers=auth_headers)
            assert response.status_code == 204
        assert (await client.get(f"{API}/palette", headers=auth_headers)).json() is None

    @pytest.mark.parametrize(
        "change",
        [
            {"swatches": []},
            {"swatches": [{"hex": "#112233"}] * 81},
            {"swatches": [{"hex": "navy"}]},
            {"swatches": [{"hex": "#12345"}]},
            {"swatches": [{"hex": "#112233", "role": "favourite"}]},
            {"swatches": [{"hex": "#112233", "name": "x" * 51}]},
            {"swatches": [{"hex": "#112233", "id": "s01"}, {"hex": "#445566", "id": "s01"}]},
            {"strictness": "very"},
            {"preset_key": "deep-monsoon"},
        ],
    )
    async def test_rejects_invalid_palettes(self, put, change):
        await put({**PALETTE, **change}, expected=422)

    async def test_accepts_the_most_swatches_allowed(self, put):
        body = {**PALETTE, "swatches": [{"hex": f"#{i:06x}"} for i in range(80)]}
        assert len((await put(body))["swatches"]) == 80

    async def test_presets(self, client, auth_headers):
        response = await client.get(f"{API}/palette/presets", headers=auth_headers)
        assert response.json() == PRESETS

    @pytest.mark.parametrize(
        ("method", "path"), [("GET", ""), ("PUT", ""), ("DELETE", ""), ("GET", "/presets")]
    )
    async def test_needs_a_signed_in_user(self, client, method, path):
        response = await client.request(method, f"{API}/palette{path}", json=PALETTE)
        assert response.status_code in (401, 403)

    async def test_preferences_updates_leave_the_palette_alone(self, client, auth_headers, put):
        stored = await put()
        await client.patch(
            f"{API}/users/me/preferences", json={"color_avoid": ["red"]}, headers=auth_headers
        )
        assert (await client.get(f"{API}/palette", headers=auth_headers)).json() == stored


class TestRescoring:
    async def test_saving_scores_every_item_and_deleting_clears_them(
        self, client, auth_headers, db_session, test_user, put
    ):
        navy = make_item(test_user.id)
        red = make_item(test_user.id, "red")
        archived = make_item(test_user.id, is_archived=True)
        unnamed = make_item(test_user.id, "salmon-ish")
        bare = make_item(test_user.id, None)
        await add_items(db_session, navy, red, archived, unnamed, bare)

        await put()
        assert await columns(db_session, navy) == (100, "in")
        assert await columns(db_session, red) == (0, "avoid")
        assert await columns(db_session, archived) == (100, "in")
        assert await columns(db_session, unnamed) == (None, None)
        assert await columns(db_session, bare) == (None, None)

        await client.delete(f"{API}/palette", headers=auth_headers)
        for item in (navy, red, archived):
            assert await columns(db_session, item) == (None, None)
            assert item.palette_match is None

    async def test_resetting_preferences_clears_verdicts_too(
        self, client, auth_headers, db_session, test_user, put
    ):
        item = make_item(test_user.id)
        await add_items(db_session, item)
        await put()
        await client.post(f"{API}/users/me/preferences/reset", headers=auth_headers)
        assert await columns(db_session, item) == (None, None)
        assert (await client.get(f"{API}/palette", headers=auth_headers)).json() is None

    async def test_other_users_are_untouched(self, db_session, other_user, put):
        theirs = make_item(other_user.id)
        await add_items(db_session, theirs)
        await put()
        assert await columns(db_session, theirs) == (None, None)

    async def test_changing_an_items_colour_rescores_it(
        self, client, auth_headers, db_session, test_user, put
    ):
        item = make_item(test_user.id)
        await add_items(db_session, item)
        await put()
        response = await client.patch(
            f"{API}/items/{item.id}", json={"primary_color": "red"}, headers=auth_headers
        )
        assert response.json()["palette"]["verdict"] == "avoid"
        response = await client.patch(
            f"{API}/items/{item.id}", json={"tags": {"colors": ["navy"]}}, headers=auth_headers
        )
        # The primary is still red, so only the list changed.
        assert response.json()["palette"]["hex"] == RED

    async def test_the_tagging_worker_scores_what_it_tags(
        self, db_session, session_maker, test_user, put, monkeypatch, tmp_path
    ):
        photo = tmp_path / "photo.jpg"
        photo.write_bytes(b"x")
        item = make_item(test_user.id, None, item_type="unknown")
        item.image_path = str(photo)
        item.status = ItemStatus.processing
        await add_items(db_session, item)
        await put()

        class FakeAI:
            def __init__(self, **kwargs):
                pass

            async def analyze_image(self, path, locale):
                return ClothingTags(type="shirt", primary_color="navy", colors=["navy"])

        monkeypatch.setattr(tagging, "AIService", FakeAI)
        monkeypatch.setattr(tagging, "get_db_session", lambda ctx: session_maker())
        result = await tagging.tag_item_image({}, str(item.id), str(photo))
        assert result["status"] == "success"
        assert await columns(db_session, item) == (100, "in")

    async def test_a_large_wardrobe_is_handed_to_the_worker(
        self, db_session, session_maker, test_user, put, monkeypatch
    ):
        item = make_item(test_user.id)
        await add_items(db_session, item)
        queued = []

        async def enqueue(user_id):
            queued.append(user_id)
            return True

        monkeypatch.setattr(palette_service, "MAX_INLINE_RESCORE", 0)
        monkeypatch.setattr(palette_service.PaletteService, "_enqueue", staticmethod(enqueue))
        assert (await put())["rescoring"] is True
        assert queued == [test_user.id]
        assert await columns(db_session, item) == (None, None)

        monkeypatch.setattr("app.workers.palette.get_db_session", lambda ctx: session_maker())
        assert await rescore_palette_job({}, str(test_user.id)) == {
            "status": "success",
            "changed": 1,
        }
        await db_session.commit()
        assert await columns(db_session, item) == (100, "in")

    async def test_rescores_in_the_request_when_the_queue_is_down(
        self, db_session, test_user, put, monkeypatch
    ):
        item = make_item(test_user.id)
        await add_items(db_session, item)

        async def broken(*args, **kwargs):
            raise ConnectionError("redis is down")

        monkeypatch.setattr(palette_service, "MAX_INLINE_RESCORE", 0)
        monkeypatch.setattr(palette_service, "create_pool", broken)
        assert (await put())["rescoring"] is False
        assert await columns(db_session, item) == (100, "in")

    async def test_an_item_saved_during_a_palette_change_is_scored_against_the_new_one(
        self, db_session, session_maker, test_user, put
    ):
        item = make_item(test_user.id, "red")
        await add_items(db_session, item)
        await put()

        async with session_maker() as editing:
            service = ItemService(editing)
            loaded = await service.get_by_id(item.id, test_user.id)
            # The edit holds the palette, so the change below waits for it and then rescores.
            await service.update(loaded, ItemUpdate(primary_color="navy"))
            change = asyncio.create_task(
                put({**PALETTE, "swatches": [{"hex": RED}, {"hex": NAVY, "role": "avoid"}]})
            )
            await asyncio.sleep(0.5)
            assert not change.done()
            await editing.commit()
        await change
        assert await columns(db_session, item) == (0, "avoid")


class TestItems:
    async def test_response_carries_the_verdict(
        self, client, auth_headers, db_session, test_user, put
    ):
        item = make_item(test_user.id)
        await add_items(db_session, item)
        before = (await client.get(f"{API}/items/{item.id}", headers=auth_headers)).json()
        assert before["palette"] is None
        await put()
        await db_session.refresh(item)
        body = (await client.get(f"{API}/items/{item.id}", headers=auth_headers)).json()
        assert body["palette"] == {
            "fit": 100,
            "verdict": "in",
            "confidence": "low",
            "borderline": False,
            "hex": NAVY,
            "nearest_swatch_id": "s01",
            "reasons": [],
            "range_notes": [],
        }
        assert "palette_fit" not in body

    async def test_filters_and_sort(self, client, auth_headers, db_session, test_user, put):
        navy = make_item(test_user.id, name="navy shirt")
        shoes = make_item(test_user.id, "yellow", item_type="shoes", name="yellow shoes")
        hat = make_item(test_user.id, "yellow", item_type="hat", name="yellow hat")
        red = make_item(test_user.id, "red", name="red shirt")
        await add_items(db_session, navy, shoes, hat, red)
        await put()
        db_session.expire_all()

        async def names(query):
            response = await client.get(f"{API}/items?{query}", headers=auth_headers)
            assert response.status_code == 200, response.text
            return [i["name"] for i in response.json()["items"]]

        assert await names("palette_verdict=in") == ["navy shirt"]
        assert set(await names("palette_verdict=off,avoid")) == {
            "yellow shoes",
            "yellow hat",
            "red shirt",
        }
        # "Outside my palette, worn near the face": what people act on when clearing out.
        assert set(await names("palette_verdict=off,avoid&near_face=true")) == {
            "yellow hat",
            "red shirt",
        }
        assert await names("palette_verdict=off&near_face=false") == ["yellow shoes"]
        assert (await names("sort_by=palette_fit&sort_order=desc"))[0] == "navy shirt"
        response = await client.get(f"{API}/items?palette_verdict=lovely", headers=auth_headers)
        assert response.status_code == 422

    async def test_bulk_actions_accept_the_same_filters(
        self, client, auth_headers, db_session, test_user, put
    ):
        navy, red = make_item(test_user.id), make_item(test_user.id, "red")
        await add_items(db_session, navy, red)
        await put()
        response = await client.post(
            f"{API}/items/bulk/delete",
            json={"select_all": True, "filters": {"palette_verdict": ["avoid"], "near_face": True}},
            headers=auth_headers,
        )
        assert response.json()["deleted"] == 1
        left = await db_session.scalars(
            select(ClothingItem.id).where(ClothingItem.user_id == test_user.id)
        )
        assert list(left) == [navy.id]


class TestCheck:
    async def test_needs_a_palette(self, client, auth_headers):
        response = await client.post(
            f"{API}/palette/check", json={"hex": NAVY}, headers=auth_headers
        )
        assert response.status_code == 409
        assert response.json()["error_code"] == "PALETTE_NOT_SET"

    async def test_hex_and_item(self, client, auth_headers, db_session, test_user, put):
        item, bare = make_item(test_user.id, "red"), make_item(test_user.id, None)
        await add_items(db_session, item, bare)
        await put()

        async def check(body, expected=200):
            response = await client.post(f"{API}/palette/check", json=body, headers=auth_headers)
            assert response.status_code == expected, response.text
            return response.json()

        by_hex = await check({"hex": NAVY.lower()})
        assert by_hex["match"]["verdict"] == "in"
        assert by_hex["match"]["confidence"] == "high"
        assert by_hex["nearest_swatch"]["name"] == "Ink"
        by_item = await check({"item_id": str(item.id)})
        assert by_item["match"]["verdict"] == "avoid"
        assert by_item["nearest_swatch"]["id"] == "s02"
        assert await check({"item_id": str(bare.id)}) == {"match": None, "nearest_swatch": None}
        await check({"item_id": str(uuid4())}, expected=404)
        await check({}, expected=422)
        await check({"hex": NAVY, "item_id": str(item.id)}, expected=422)


async def test_migration_goes_down_and_up(db_session, test_user):
    user_id = test_user.id
    async with migration_downgrade(db_session, "a7d3c9e1f5b2"):
        left = await db_session.scalars(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE column_name LIKE 'palette\\_%' OR column_name = 'color_palette'"
            )
        )
        assert list(left) == []
    preferences = UserPreference(user_id=user_id, color_favorites=[], color_avoid=[])
    db_session.add(preferences)
    await db_session.commit()
    stored = await db_session.scalar(
        text("SELECT color_palette IS NULL FROM user_preferences WHERE user_id = :id"),
        {"id": user_id},
    )
    # SQL NULL rather than a JSON null, which "has a palette" checks would mistake for one.
    assert stored is True

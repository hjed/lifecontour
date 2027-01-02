"""Integration tests for Gear Maintenance API endpoints."""

from typing import Any
from uuid import uuid4

import pytest
from core_shared.models.journals import GearItem, JournalType
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.journal.adapters.sql.gear_item_repository import SqlGearItemRepository

MAINTENANCE = JournalType.GEAR_MAINTENANCE.value


async def _gear_item(client: AsyncClient, name: str) -> str:
    response = await client.post(
        "/api/gear-items",
        json={"data": {"type": "gear-items", "attributes": {"name": name}}},
    )
    assert response.status_code == 201
    return str(response.json()["data"]["id"])


async def _maintenance_journal(client: AsyncClient, gear_item_ids: list[str]) -> str:
    response = await client.post(
        "/api/journals",
        json={
            "data": {
                "type": "journals",
                "attributes": {
                    "title": "Season check",
                    "content": "",
                    "event_date_range": {
                        "start": "2024-01-01T10:00:00Z",
                        "end": "2024-01-01T12:00:00Z",
                    },
                    "types": [MAINTENANCE],
                    "type_data": {
                        MAINTENANCE: {
                            "gear_item_ids": gear_item_ids,
                            "maintenance_type": "routine inspection",
                        }
                    },
                },
            }
        },
    )
    assert response.status_code == 201
    return str(response.json()["data"]["id"])


async def _put_maintenance(
    client: AsyncClient, journal_id: str, attributes: dict[str, Any]
) -> Response:
    return await client.put(
        f"/api/journals/{journal_id}/types/{MAINTENANCE}/data",
        json={"data": {"type": "journal-type-data", "attributes": attributes}},
    )


async def _stored_maintenance(client: AsyncClient, journal_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/journals/{journal_id}")
    assert response.status_code == 200
    stored: dict[str, Any] = response.json()["data"]["attributes"]["type_data"][
        MAINTENANCE
    ]
    return stored


@pytest.mark.integration
@pytest.mark.asyncio
class TestSeveralGearItems:
    async def test_items_are_added_and_removed(
        self, authenticated_client: AsyncClient
    ) -> None:
        rope, harness, helmet = [
            await _gear_item(authenticated_client, name)
            for name in ("Rope", "Harness", "Helmet")
        ]
        journal_id = await _maintenance_journal(authenticated_client, [rope, harness])
        created = await _stored_maintenance(authenticated_client, journal_id)
        assert created["gear_item_ids"] == [rope, harness]
        assert created["gear_item_id"] == rope

        response = await _put_maintenance(
            authenticated_client,
            journal_id,
            {"add_gear_item_ids": [helmet], "remove_gear_item_ids": [rope]},
        )

        assert response.status_code == 200
        stored = await _stored_maintenance(authenticated_client, journal_id)
        assert stored["gear_item_ids"] == [harness, helmet]
        assert stored["gear_item_id"] == harness

    async def test_an_editor_that_knows_one_item_keeps_the_others(
        self, authenticated_client: AsyncClient
    ) -> None:
        """It sends back everything it loaded, with the field it changed."""
        gear = [
            await _gear_item(authenticated_client, name) for name in ("Rope", "Harness")
        ]
        journal_id = await _maintenance_journal(authenticated_client, gear)
        loaded = await _stored_maintenance(authenticated_client, journal_id)

        response = await _put_maintenance(
            authenticated_client,
            journal_id,
            {**loaded, "maintenance_type": "calibration"},
        )

        assert response.status_code == 200
        stored = await _stored_maintenance(authenticated_client, journal_id)
        assert stored["maintenance_type"] == "calibration"
        assert stored["gear_item_ids"] == gear

    async def test_replacing_one_of_several_through_the_old_field_is_refused(
        self, authenticated_client: AsyncClient
    ) -> None:
        rope, harness, helmet = [
            await _gear_item(authenticated_client, name)
            for name in ("Rope", "Harness", "Helmet")
        ]
        journal_id = await _maintenance_journal(authenticated_client, [rope, harness])

        response = await _put_maintenance(
            authenticated_client, journal_id, {"gear_item_id": helmet}
        )

        assert response.status_code == 400
        assert "gear_item_ids" in response.text
        stored = await _stored_maintenance(authenticated_client, journal_id)
        assert stored["gear_item_ids"] == [rope, harness]

    @pytest.mark.parametrize("field", ["gear_item_ids", "add_gear_item_ids"])
    async def test_gear_the_user_does_not_have_is_refused(
        self,
        authenticated_client: AsyncClient,
        async_connection: AsyncConnection,
        field: str,
    ) -> None:
        rope = await _gear_item(authenticated_client, "Rope")
        journal_id = await _maintenance_journal(authenticated_client, [rope])
        anothers = await SqlGearItemRepository(async_connection).save(
            GearItem(user_id="another-user", name="Their rope")
        )

        for unknown in (str(uuid4()), str(anothers.id)):
            response = await _put_maintenance(
                authenticated_client, journal_id, {field: [unknown]}
            )

            assert response.status_code == 400
            assert unknown in response.text
        stored = await _stored_maintenance(authenticated_client, journal_id)
        assert stored["gear_item_ids"] == [rope]


@pytest.mark.integration
@pytest.mark.asyncio
class TestGearMaintenanceEndpoints:
    """Integration tests for Gear Maintenance specific journal features."""

    async def test_create_and_update_gear_maintenance_journal(
        self,
        authenticated_client: AsyncClient,
    ) -> None:
        """Test creating a journal with gear maintenance data and updating it."""
        # 0. Create a gear item
        gear_data = {
            "data": {
                "type": "gear-items",
                "attributes": {
                    "name": "Test Harness",
                    "model": "Altitude",
                    "manufacturer": "Petzl",
                },
            }
        }
        gear_resp = await authenticated_client.post("/api/gear-items", json=gear_data)
        assert gear_resp.status_code == 201
        gear_item_id = gear_resp.json()["data"]["id"]

        # 1. Create a journal with gear maintenance type and data
        journal_data = {
            "data": {
                "type": "journals",
                "attributes": {
                    "title": "Gear Inspection",
                    "content": "Annual inspection of climbing gear.",
                    "event_date_range": {
                        "start": "2024-01-01T10:00:00Z",
                        "end": "2024-01-01T12:00:00Z",
                    },
                    "types": [JournalType.GEAR_MAINTENANCE.value],
                    "type_data": {
                        JournalType.GEAR_MAINTENANCE.value: {
                            "gear_item_id": str(gear_item_id),
                            "maintenance_type": "routine inspection",
                            "activity_types": ["climbing", "canyoning"],
                        }
                    },
                },
            }
        }
        create_response = await authenticated_client.post(
            "/api/journals", json=journal_data
        )
        assert create_response.status_code == 201
        journal_id = create_response.json()["data"]["id"]

        # Verify data was saved correctly
        attributes = create_response.json()["data"]["attributes"]
        assert JournalType.GEAR_MAINTENANCE.value in attributes["types"]
        type_data = attributes["type_data"][JournalType.GEAR_MAINTENANCE.value]
        assert type_data["gear_item_id"] == str(gear_item_id)
        assert type_data["maintenance_type"] == "routine inspection"
        assert type_data["activity_types"] == ["climbing", "canyoning"]
        assert (
            "retirement_reason" not in type_data
            or type_data["retirement_reason"] is None
        )

        # 2. Update data to test retiring
        retire_data = {
            "data": {
                "type": "journal-type-data",
                "attributes": {
                    "gear_item_id": str(gear_item_id),
                    "maintenance_type": "retiring gear",
                    "retirement_reason": "Worn out core",
                    "activity_types": [],
                },
            }
        }
        retire_response = await authenticated_client.put(
            f"/api/journals/{journal_id}/types/{JournalType.GEAR_MAINTENANCE.value}/data",
            json=retire_data,
        )
        assert retire_response.status_code == 200

        # Verify update
        updated_attributes = retire_response.json()["data"]["attributes"]
        updated_type_data = updated_attributes["type_data"][
            JournalType.GEAR_MAINTENANCE.value
        ]
        assert updated_type_data["maintenance_type"] == "retiring gear"
        assert updated_type_data["retirement_reason"] == "Worn out core"

    async def test_validation_error_on_missing_retirement_reason(
        self,
        authenticated_client: AsyncClient,
    ) -> None:
        """Test validation fails when retirement reason is missing for retiring gear."""
        # 0. Create a gear item
        gear_data = {
            "data": {
                "type": "gear-items",
                "attributes": {
                    "name": "Test Rope",
                    "manufacturer": "Edelrid",
                },
            }
        }
        gear_resp = await authenticated_client.post("/api/gear-items", json=gear_data)
        assert gear_resp.status_code == 201
        gear_item_id = gear_resp.json()["data"]["id"]

        # 1. Attempt to create a journal with retiring gear but no reason
        journal_data = {
            "data": {
                "type": "journals",
                "attributes": {
                    "title": "Gear Retirement",
                    "content": "Retiring harness.",
                    "event_date_range": {
                        "start": "2024-01-01T10:00:00Z",
                        "end": "2024-01-01T12:00:00Z",
                    },
                    "types": [JournalType.GEAR_MAINTENANCE.value],
                    "type_data": {
                        JournalType.GEAR_MAINTENANCE.value: {
                            "gear_item_id": str(gear_item_id),
                            "maintenance_type": "retiring gear",
                        }
                    },
                },
            }
        }
        create_response = await authenticated_client.post(
            "/api/journals", json=journal_data
        )

        # Should fail validation
        assert create_response.status_code == 400

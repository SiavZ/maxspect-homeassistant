"""What the pump's settings are built from: only what the pump reported in this session."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from custom_components.maxspect.api import MaxspectClient
from custom_components.maxspect.const import DEVICE_TYPE_GYRE
from custom_components.maxspect.coordinator import MaxspectCoordinator
from custom_components.maxspect.devices.gyre import PRODUCT

from .conftest import build_compact_payload, setup_integration

MANUAL = "06000105000003".ljust(124, "0")
MODE_1 = bytes.fromhex("14000000040000" "01")


def telemetry(mode: int) -> bytes:
    return bytes.fromhex("14100000000000") + build_compact_payload(mode=mode)


@pytest.fixture
async def coordinator(hass, gyre_config_entry, mock_gizwits_cloud):
    """A coordinator with the real client, which never connects: the test hands it the reports."""
    entry = type(gyre_config_entry)(
        domain=gyre_config_entry.domain, data=dict(gyre_config_entry.data),
        unique_id=gyre_config_entry.unique_id, options={"model_a": 1, "model_b": 1},
    )
    entry.add_to_hass(hass)
    with patch.dict("custom_components.maxspect.coordinator.PRODUCTS", {DEVICE_TYPE_GYRE: PRODUCT}):
        coordinator = MaxspectCoordinator(hass, entry)
    saved = {"settings": {"Manual": MANUAL, "Time_Feed": 15, "Model_A": 0, "Wash": 30}}
    with patch.object(coordinator._program_store, "async_load", AsyncMock(return_value=saved)):
        await coordinator.async_load_settings()
    assert isinstance(coordinator.client, MaxspectClient)
    yield coordinator
    await coordinator.async_shutdown()


async def test_values_from_disk_and_options_are_shown_but_never_written_back(coordinator):
    coordinator.async_update_listeners()
    assert coordinator.client.state.feed_duration == 15
    assert coordinator.client.state.model_a == 1
    assert coordinator.attrs == {"_edition": "regular"}

    coordinator.client._process_push(bytes.fromhex("14000000080000" "14"))  # Time_Feed 20
    assert coordinator.attrs == {"_edition": "regular", "Time_Feed": 20}


async def test_off_and_feeding_in_telemetry_count_as_mode_but_on_does_not(coordinator):
    coordinator.client._process_push(MODE_1)
    coordinator.client._process_push(telemetry(5))
    assert coordinator.attrs["Mode"] == 1
    for mode in (3, 2):
        coordinator.client._process_push(telemetry(mode))
        assert coordinator.attrs["Mode"] == mode
    coordinator.client._process_push(MODE_1)
    assert coordinator.attrs["Mode"] == 1


async def test_a_mode_sent_through_the_cloud_is_unknown_until_the_pump_reports_it(coordinator):
    coordinator.client._process_push(MODE_1)
    with patch.object(coordinator.client, "async_set_mode", AsyncMock(side_effect=OSError("LAN down"))):
        await coordinator.async_set_mode(5)
    assert "Mode" not in coordinator.attrs
    coordinator.client._process_push(MODE_1)
    assert coordinator.attrs["Mode"] == 1


async def test_impossible_cleaning_reminder_is_not_saved(coordinator):
    coordinator._remember_settings({"Wash": 101})
    assert coordinator.saved_settings["Wash"] == 30


async def test_cleaning_is_due_at_zero_days(
    hass, gyre_config_entry, mock_maxspect_client, mock_gizwits_cloud
):
    await setup_integration(hass, gyre_config_entry)
    coordinator = gyre_config_entry.runtime_data
    coordinator.client.apply_attributes({"Wash": 0})
    coordinator.async_set_updated_data(coordinator.client.state)
    state = hass.states.get("sensor.maxspect_my_gyre_cleaning_due_in")
    assert (state.state, state.attributes["unit_of_measurement"]) == ("0", "d")

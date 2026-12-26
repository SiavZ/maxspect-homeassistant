"""What the pump's settings are built from, and how they reach the pump: LAN, cloud, or not at all."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import time
from unittest.mock import ANY, AsyncMock, Mock, call, patch

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.maxspect import api
from custom_components.maxspect.api import (
    _CONFIRM_WAITS, MaxspectClient, MaxspectConnectionError, MaxspectWriteStopped, changed_elsewhere,
)
from custom_components.maxspect.cloud import GizwitsCloudError
from custom_components.maxspect.coordinator import _WRITE_COOLDOWN, MaxspectCoordinator
from custom_components.maxspect.devices.gyre import PRODUCT, _end_feeding
from custom_components.maxspect.sensor import MaxspectFeedRemainingSensor

from .conftest import build_bak24_hex, build_compact_payload, setup_integration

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
    assert coordinator.attrs == {"_edition": "regular", "_held": []}

    coordinator.client._process_push(bytes.fromhex("14000000080000" "14"))  # Time_Feed 20
    assert coordinator.attrs == {"_edition": "regular", "_held": [], "Time_Feed": 20}


async def test_off_and_feeding_in_telemetry_count_as_mode_but_on_does_not(coordinator):
    coordinator.client._process_push(MODE_1)
    coordinator.client._process_push(telemetry(5))
    assert coordinator.attrs["Mode"] == 1
    for mode in (3, 2):
        coordinator.client._process_push(telemetry(mode))
        assert coordinator.attrs["Mode"] == mode
    coordinator.client._process_push(MODE_1)
    assert coordinator.attrs["Mode"] == 1
    # Off is over. Which run mode the pump has is not known.
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    coordinator.client._process_push(telemetry(5))
    assert coordinator.attrs["Mode"] == 5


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


# -- How a write reaches the pump ---------------------------------------------------------------

FLOW = {"pump_a": {"pattern": "Constant speed", "speed": 50}, "pump_b": {"pattern": "Constant speed", "speed": 30}}
MANUAL_2 = bytes.fromhex("06000105000103").ljust(62, b"\0")
AUTO_1 = {"preset": 1, "sync_clock": False}


@pytest.fixture
def lan(coordinator):
    """The LAN write. It confirms like the pump: with a report. Set `.error` to make it fail."""
    client = coordinator.client

    async def write(values):
        error = lan.errors.pop(0) if lan.errors else None
        if error:
            raise error
        # Mode and Time_Feed are all that these tests need to see reported.
        for name, head in (("Mode", "14000000040000"), ("Time_Feed", "14000000080000")):
            if name in values:
                client._process_push(bytes.fromhex(head) + bytes([values[name]]))

    def write_attrs(values, known=()):
        lan.known = known
        return lan(values)

    lan = AsyncMock(side_effect=write)
    lan.errors = []
    client.async_write_attrs = write_attrs
    client._connected, client._writer = True, AsyncMock(close=Mock(), write=Mock())
    client._process_push(MODE_1)
    return lan


DOWN = MaxspectConnectionError("LAN down")


def press(coordinator, key, value=None):
    entity = next(entity for entity in PRODUCT.entities if entity.key == key)
    return coordinator.async_write(lambda attrs: entity.write(attrs, value))


def act(coordinator, name, data):
    action = PRODUCT.actions[name]
    return coordinator.async_write(lambda attrs: action.build(attrs, action.schema(data)))


async def test_confirmed_over_the_lan_needs_no_cloud(coordinator, lan):
    await press(coordinator, "feeding_duration", 25)
    lan.assert_awaited_once_with({"Time_Feed": 25})
    assert coordinator.attrs["Time_Feed"] == 25
    # A change made on the phone right after it is not hidden
    coordinator.client._process_push(bytes.fromhex("14000000080000" "28"))
    assert coordinator.attrs["Time_Feed"] == 40
    coordinator.cloud.async_login.assert_not_awaited()


async def test_cloud_takes_over_and_the_next_change_builds_on_the_sent_one(coordinator, lan):
    coordinator.client._process_push(bytes.fromhex("14000800000000" + MANUAL))
    lan.errors = [DOWN, DOWN]
    await press(coordinator, "pump_a_speed", 80)
    await press(coordinator, "pump_b_speed", 40)
    assert [sent.args[0] for sent in coordinator.cloud.async_set_attrs.await_args_list] == [
        {"Manual": "06000108000003".ljust(124, "0")}, {"Manual": "06000108000104".ljust(124, "0")},
    ]
    # Nothing was reported: when the sent value is too old it is not known, instead of the old one
    with patch("custom_components.maxspect.coordinator.time.monotonic", return_value=1e12):
        coordinator.async_update_listeners()
    assert "Manual" not in coordinator.attrs


def manual(value: str) -> dict:
    return {"Manual": value.ljust(124, "0")}


def report_manual(coordinator, value: str) -> None:
    coordinator.client._process_push(bytes.fromhex("14000800000000" + manual(value)["Manual"]))


def cloud_sent(coordinator) -> list[dict]:
    return [sent.args[0] for sent in coordinator.cloud.async_set_attrs.await_args_list]


async def test_newer_value_of_the_pump_counts_before_the_hold_ends(coordinator, lan):
    """Pump A is changed here, then pump B on the phone. The next change here must not undo that."""
    report_manual(coordinator, MANUAL)
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    await press(coordinator, "pump_a_speed", 80)
    report_manual(coordinator, MANUAL)  # from before the write
    assert coordinator.attrs["Manual"][3] == 8
    report_manual(coordinator, "06000108000109")
    await press(coordinator, "pump_a_speed", 70)
    assert cloud_sent(coordinator) == [manual("06000108000003"), manual("06000107000109")]


async def test_quick_changes_through_a_slow_cloud(coordinator, lan):
    """The cloud still shows one of the values that were sent from here a moment ago."""
    report_manual(coordinator, MANUAL)
    lan.side_effect = DOWN
    status = coordinator.cloud.async_get_device_status
    status.return_value = {"attr": {"Mode": 1}}
    await press(coordinator, "pump_a_speed", 60)
    await press(coordinator, "pump_a_speed", 70)
    for shown in ("06000106000003", MANUAL):
        status.return_value = {"attr": {"Mode": 1, **manual(shown)}}
        await press(coordinator, "pump_a_speed", 80)
        report_manual(coordinator, shown)
        report_manual(coordinator, "07" + shown[2:])  # the pump can count a trailing zero too
        assert coordinator.attrs["Manual"][3] == 8
    status.return_value = {"attr": {"Mode": 1, **manual("06000109000003")}}
    with pytest.raises(HomeAssistantError, match="somewhere else"):
        await press(coordinator, "pump_a_speed", 80)


@pytest.mark.parametrize("told_by", ["pump", "pump that is gone after it", "cloud"])
@pytest.mark.parametrize("second_step_fails", [False, True])
async def test_off_during_the_first_step_ends_the_list(hass, coordinator, lan, second_step_fails, told_by):
    async def send(mode, did, check):
        check()
        if told_by != "cloud":
            coordinator.client._process_push(telemetry(3))
            coordinator.client._connected = told_by == "pump"
        else:
            coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 3}}
            await coordinator.async_seed_from_cloud(fallback=True)

    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    if told_by == "cloud":
        coordinator.client._connected = False

    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    coordinator.cloud.async_set_mode.side_effect = send
    if second_step_fails:
        coordinator.cloud.async_set_attrs.side_effect = GizwitsCloudError("no answer")
    with pytest.raises(HomeAssistantError, match="^The pump is off. Turn it on first.$"):
        await act(coordinator, "set_gyre_flow", FLOW)
    coordinator.cloud.async_set_mode.assert_awaited_once()
    coordinator.cloud.async_set_attrs.assert_not_awaited()
    assert coordinator.attrs["Mode"] == 3 and not coordinator.client.state.is_on


async def test_what_the_pump_confirms_before_the_cloud_answers_stays_known(coordinator, lan):
    async def send(attrs, did, check):
        check()
        report_manual(coordinator, attrs["Manual"])

    async def send_mode(mode, did, check):
        check()
        coordinator.client._process_push(MODE_1[:-1] + bytes([mode]))

    report_manual(coordinator, MANUAL)
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    coordinator.cloud.async_set_attrs.side_effect = send
    coordinator.cloud.async_set_mode.side_effect = send_mode
    await press(coordinator, "pump_a_speed", 80)
    assert not coordinator._held
    await press(coordinator, "run_mode", "Water movement")
    assert (coordinator.attrs["Mode"], coordinator.attrs["Manual"][3], coordinator._write_lock_until) == (0, 8, 0)


async def test_old_value_reported_during_the_cloud_write_does_not_count(coordinator, lan):
    async def send(attrs, did, check):
        check()
        report_manual(coordinator, MANUAL)
        coordinator.client._process_push(MODE_1)

    async def send_mode(mode, did, check):
        check()
        coordinator.client._process_push(MODE_1)

    report_manual(coordinator, MANUAL)
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    coordinator.cloud.async_set_attrs.side_effect = send
    coordinator.cloud.async_set_mode.side_effect = send_mode
    await press(coordinator, "pump_a_speed", 80)
    assert coordinator.attrs["Manual"][3] == 8
    await press(coordinator, "run_mode", "Water movement")
    assert "Mode" not in coordinator.attrs and coordinator._write_lock_until > time.monotonic()


async def test_feeding_reported_before_an_off_is_sent_does_not_count(coordinator, lan):
    async def send_mode(mode, did, check):
        coordinator.client._process_push(MODE_1[:-1] + b"\2")  # during the login
        check()

    lan.side_effect = DOWN
    coordinator.cloud.async_set_mode.side_effect = send_mode
    await coordinator.async_set_mode(3)
    assert coordinator.attrs["Mode"] == 3
    coordinator.client._process_push(MODE_1[:-1] + b"\2")
    assert coordinator.attrs["Mode"] == 3


async def test_refresh_makes_a_value_known_again(coordinator, lan):
    """The pump never reported what was sent through the cloud, and the cloud has it."""
    report_manual(coordinator, MANUAL)
    lan.errors = [DOWN]
    await press(coordinator, "pump_a_speed", 80)
    report_manual(coordinator, MANUAL)  # late, from before the write
    for times in (coordinator._held, coordinator._pushed_at):
        times.clear()
    coordinator.async_update_listeners()
    assert "Manual" not in coordinator.attrs
    coordinator.cloud.async_get_device_status.return_value = {"attr": manual("06000108000003")}
    await coordinator.async_seed_from_cloud()
    assert coordinator.attrs["Manual"][3] == 8
    # What the pump reported itself is not replaced by the cloud
    coordinator.cloud.async_get_device_status.return_value = {"attr": manual("06000109000003")}
    await coordinator.async_seed_from_cloud()
    assert coordinator.attrs["Manual"][3] == 8


async def test_refresh_after_a_new_connection_takes_what_the_cloud_has(coordinator, lan):
    """The pump was changed on the phone while it was not connected here, and does not report it."""
    client = coordinator.client
    report_manual(coordinator, MANUAL)
    with (
        patch("asyncio.open_connection", AsyncMock(return_value=(asyncio.StreamReader(), client._writer))),
        patch.object(client, "_handshake", AsyncMock()),
    ):
        await client.async_connect()
    coordinator._pushed_at.clear()
    coordinator.cloud.async_get_device_status.return_value = {"attr": manual("06000105000109")}
    await coordinator.async_seed_from_cloud()
    assert coordinator.attrs["Manual"][6] == 9


async def test_refresh_asks_the_cloud_for_what_the_pump_leaves_out(coordinator, lan):
    """Else the next change of pump A would send the old values of pump B."""
    async def answer():
        coordinator.client._process_push(bytes.fromhex("14001000000000" + "06010000050000010000000000".ljust(478, "0")))

    report_manual(coordinator, MANUAL)
    coordinator.client.received_attribute_names = {"Mode"}  # a new connection
    coordinator._pushed_at.clear()
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1, **manual("06000105000109")}}
    with (
        patch.object(coordinator.client, "async_request_full_status", side_effect=answer),
        patch("custom_components.maxspect.coordinator.asyncio.sleep", AsyncMock()),
    ):
        await coordinator.async_refresh_program()
    assert coordinator.attrs["Manual"][6] == 9


@pytest.mark.parametrize("unloaded", [True, False])
@pytest.mark.parametrize("fails", [True, False])
@pytest.mark.parametrize("by_hand", [True, False])
async def test_request_that_outlives_the_unload_closes_its_connection(coordinator, lan, unloaded, fails, by_hand):
    """The refresh button, and an update asked for by hand. Both open a connection when there is none."""
    async def request():
        coordinator._shutdown_requested = unloaded
        if fails:
            raise DOWN
        return coordinator.client.state

    disconnect = coordinator.client.async_disconnect = AsyncMock()
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    name = "async_request_status" if by_hand else "async_request_full_status"
    with (
        patch.object(coordinator.client, name, side_effect=request),
        patch("custom_components.maxspect.coordinator.asyncio.sleep", AsyncMock()),
    ):
        if by_hand:
            await coordinator._async_update_data()
        elif fails:
            with pytest.raises(HomeAssistantError, match="Program refresh failed"):
                await coordinator.async_refresh_program()
        else:
            await coordinator.async_refresh_program()
    assert disconnect.await_count == unloaded


@pytest.mark.parametrize("by_hand", [True, False])
async def test_request_that_outlives_the_unload_leaves_a_running_write_its_connection(coordinator, lan, by_hand):
    """The unload waits for that write, and the pump's confirmation of it comes over this connection."""
    disconnect = coordinator.client.async_disconnect = AsyncMock()
    coordinator._shutdown_requested = True
    request = coordinator._async_update_data if by_hand else coordinator.async_refresh_program
    pause = asyncio.sleep  # the real one: the patch below replaces it for the test too
    with (
        patch.object(coordinator.client, "async_request_status", AsyncMock(return_value=coordinator.client.state)),
        patch.object(coordinator.client, "async_request_full_status", AsyncMock()),
        patch("custom_components.maxspect.coordinator.asyncio.sleep", AsyncMock()),
    ):
        async with coordinator._control_lock:
            task = asyncio.ensure_future(request())
            for _ in range(50):
                await pause(0)
            assert not task.done() and not disconnect.await_count
        await task
    assert disconnect.await_count == 1


@pytest.mark.parametrize("fallback", [True, False])
@pytest.mark.parametrize(
    ("age", "pump_b", "minutes", "mode"),
    # The pump told it 300 s before. The cloud can be 8 s behind, so that much older does not count.
    [(3900, 9, 30, 1), (309, 9, 30, 1), (308, 3, 5, 3), (200, 3, 5, 3), (-500, 3, 5, 3), (None, 3, 5, 3)],
)
async def test_cloud_copy_from_before_the_pump_told_it_does_not_replace_that(
    freezer, coordinator, lan, fallback, age, pump_b, minutes, mode
):
    """A pump without a connection to the cloud leaves old values there. With one, a change on the phone counts."""
    report_manual(coordinator, "06000105000109")
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    freezer.tick(300)
    coordinator.client.received_attribute_names = set()  # a new connection, and the pump repeats nothing
    status = {"attr": {"Mode": 3, "Time_Feed": 5, **manual("06000105000003")}}
    coordinator.cloud.async_get_device_status.return_value = {"age": age, **status}
    await coordinator.async_seed_from_cloud(fallback=fallback)
    attrs = coordinator.attrs
    assert (attrs["Manual"][6], attrs["Time_Feed"], attrs["Mode"]) == (pump_b, minutes, mode)
    assert coordinator.saved_settings["Time_Feed"] == minutes
    # An answer that does not show its age counts as before, also after one that did
    coordinator.cloud.async_get_device_status.return_value = status
    await coordinator.async_seed_from_cloud(fallback=fallback)
    assert (coordinator.attrs["Time_Feed"], coordinator.attrs["Mode"]) == (5, 3)


@pytest.mark.parametrize("clock", ["_pushed_at", "_pushed_wall"])
async def test_age_of_what_the_pump_told_is_the_larger_one_of_both_clocks(freezer, coordinator, lan, clock):
    """One clock stands still while the computer sleeps, the other can be set back. An off since then must show."""
    report_manual(coordinator, "06000105000109")
    freezer.tick(4000)
    times = getattr(coordinator, clock)
    times.update({name: when + 3600 for name, when in times.items()})  # by this clock it was 400 s ago
    coordinator.cloud.async_get_device_status.return_value = {
        "age": 1000, "attr": {"Mode": 3, **manual("06000105000003")},
    }
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.attrs["Manual"][6], coordinator.attrs["Mode"]) == (3, 3)


async def test_cloud_copy_counts_for_what_was_sent_after_the_pump_told_it(freezer, coordinator, lan):
    """The pump told 30 and on. Then 5 and off went through the cloud and got lost: what is shown is not from the pump."""
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    coordinator.cloud.async_get_device_status.return_value = {"age": 3900, "attr": {"Mode": 1, "Time_Feed": 30}}
    lan.errors = [DOWN]
    await press(coordinator, "feeding_duration", 5)
    with patch.object(coordinator.client, "async_set_mode", AsyncMock(side_effect=DOWN)):
        await coordinator.async_set_mode(3)
    assert (coordinator.attrs["Time_Feed"], coordinator.attrs["Mode"]) == (5, 3)
    freezer.tick(30)
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.attrs["Time_Feed"], coordinator.attrs["Mode"]) == (30, 1)
    assert coordinator.saved_settings["Time_Feed"] == 30


@pytest.mark.parametrize("mode", [3, 2])
async def test_old_cloud_copy_with_an_age_does_not_undo_what_was_sent(freezer, coordinator, lan, mode):
    """The mode and the duration went through the cloud just now. Its copy is still the one from before."""
    coordinator.client._process_push(MODE_1)
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    freezer.tick(300)
    coordinator.cloud.async_get_device_status.return_value = {"age": 3900, "attr": {"Mode": 1, "Time_Feed": 30}}
    lan.side_effect = DOWN
    await press(coordinator, "feeding_duration", 25)
    await coordinator.async_set_mode(mode)
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.client.state.mode, coordinator.attrs["Time_Feed"]) == (mode, 25)


@pytest.mark.parametrize("mode", [3, 2])
@pytest.mark.parametrize(("before", "after"), [(30, 20), (5, 60)])
async def test_off_or_feeding_in_telemetry_after_a_sent_mode_stays(freezer, coordinator, lan, mode, before, after):
    """Telemetry has no data point Mode, so the sent run mode stays unconfirmed. What the pump told counts."""
    coordinator.cloud.async_get_device_status.return_value = {"age": 86400, "attr": {"Mode": 1}}
    freezer.tick(60)
    with patch.object(coordinator.client, "async_set_mode", AsyncMock(side_effect=DOWN)):
        await coordinator.async_set_mode(0)
    freezer.tick(before)
    coordinator.client._process_push(telemetry(mode))
    freezer.tick(after)
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.attrs["Mode"] == mode


async def test_slow_cloud_read_does_not_undo_an_off_sent_just_before_it(freezer, coordinator, lan):
    """The read began right after the off was sent. Its answer comes 12 s later, with the mode from before."""
    async def slow_read(*args, **kwargs):
        freezer.tick(12)
        return {"attr": {"Mode": 1}}

    lan.errors = [DOWN]
    await coordinator.async_set_mode(3)
    coordinator.cloud.async_get_device_status.side_effect = slow_read
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.client.state.mode == 3


async def test_cloud_answer_without_values_is_a_cloud_error(coordinator, lan):
    coordinator.cloud.async_get_device_status.return_value = {"attr": None}
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_seed_from_cloud(fallback=True)


def test_lan_write_gives_up_while_an_off_told_before_it_still_counts():
    """The look before a cloud write counts an off told over the LAN for as long as the cooldown."""
    assert sum(_CONFIRM_WAITS) <= _WRITE_COOLDOWN


async def test_age_of_what_the_pump_told_counts_from_its_last_report(freezer, coordinator, lan):
    """The pump told it hours ago, and again just now: the cloud copy is older than that."""
    report_manual(coordinator, "06000105000109")
    freezer.tick(9000)
    report_manual(coordinator, "06000105000109")
    coordinator.client._process_push(MODE_1)
    freezer.tick(300)
    coordinator.cloud.async_get_device_status.return_value = {
        "age": 3900, "attr": {"Mode": 3, **manual("06000105000003")},
    }
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.attrs["Manual"][6], coordinator.attrs["Mode"]) == (9, 1)


@pytest.mark.parametrize(("mode", "refusal"), [(3, "The pump is off"), (2, "paused for feeding")])
async def test_an_old_cloud_copy_still_stops_a_write(freezer, coordinator, lan, mode, refusal):
    """What is shown can be the pump's own newer report. In doubt nothing is sent to a pump that may be off."""
    coordinator.client._process_push(MODE_1)
    freezer.tick(300)
    coordinator.cloud.async_get_device_status.return_value = {"age": 3900, "attr": {"Mode": mode}}
    lan.side_effect = DOWN
    with pytest.raises(HomeAssistantError, match=refusal):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()
    coordinator.cloud.async_set_attrs.assert_not_awaited()


async def test_feeding_duration_of_the_cloud_is_judged_by_the_age_of_its_own_answer(freezer, coordinator, lan):
    """A poll during the write gets a newer answer. The duration is from the old one before the write."""
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    freezer.tick(300)
    cloud = coordinator.cloud
    cloud.async_get_device_status.return_value = {"age": 3900, "attr": {"Mode": 1, "Time_Feed": 5}}

    async def post(*args, **kwargs):
        cloud.async_get_device_status.return_value = {"age": 2, "attr": {"Mode": 1}}
        await coordinator.async_seed_from_cloud()

    cloud.async_set_mode.side_effect = post
    with patch.object(coordinator.client, "async_set_mode", AsyncMock(side_effect=DOWN)):
        await coordinator.async_set_mode(2)
    assert coordinator.attrs["Time_Feed"] == 30


async def test_value_set_back_over_the_lan_is_known(freezer, coordinator, lan):
    """It is the one from before a write through the cloud, but the pump just confirmed it."""
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    lan.errors = [DOWN]
    await press(coordinator, "feeding_duration", 5)
    freezer.tick(4)
    await press(coordinator, "feeding_duration", 30)
    assert coordinator.attrs["Time_Feed"] == 30  # not the 5 that is still held
    freezer.tick(30)
    coordinator.async_update_listeners()
    assert coordinator.attrs["Time_Feed"] == coordinator.saved_settings["Time_Feed"] == 30


@pytest.mark.parametrize(("shown", "at_once", "later"), [(15, 25, None), (40, 40, 40)])
async def test_cloud_shows_an_older_or_a_newer_value_than_the_sent_one(freezer, coordinator, lan, shown, at_once, later):
    coordinator.client._process_push(bytes.fromhex("14000000080000" "0f"))
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    lan.errors = [DOWN]
    await press(coordinator, "feeding_duration", 25)
    freezer.tick(10)
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1, "Time_Feed": shown}}
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.attrs["Time_Feed"] == at_once
    freezer.tick(15)
    coordinator.async_update_listeners()
    assert coordinator.attrs.get("Time_Feed") == later


async def test_refresh_does_not_show_a_pump_that_is_off_as_on(coordinator, lan):
    """The pump told only its mode on this connection, and the cloud is behind."""
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    coordinator._pushed_at.clear()
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1, "Bak24": build_bak24_hex(mode=5)}}
    await coordinator.async_seed_from_cloud()
    assert coordinator.attrs["Mode"] == 3 and not coordinator.client.state.is_on


async def test_cloud_without_a_mode_does_not_stand_in_for_the_pump(coordinator, lan):
    coordinator._pushed_at.clear()
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Time_Feed": 20}}
    with pytest.raises(GizwitsCloudError, match="operating mode"):
        await coordinator.async_seed_from_cloud(fallback=True)


async def test_feeding_started_through_the_cloud_takes_the_duration_from_there(freezer, coordinator, lan):
    """It was changed on the phone, and the pump did not report it here."""
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    freezer.tick(60)
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1, "Time_Feed": 30}}
    lan.errors = [DOWN]
    await coordinator.async_set_mode(2)
    assert coordinator.saved_settings["Time_Feed"] == 30
    assert coordinator.attrs["_feeding_until"] - dt_util.utcnow().timestamp() == pytest.approx(30 * 60 + 15, abs=5)


@pytest.mark.parametrize("mode_in_cloud", [1, 3])
async def test_cloud_without_a_connection_to_the_pump_changes_nothing_here(freezer, coordinator, lan, mode_in_cloud):
    """It has values from long ago and refuses the write. The next try over the LAN builds on what the pump said."""
    report_manual(coordinator, "06000105000109")
    coordinator.client._process_push(bytes.fromhex("14000000080000" "1e"))
    freezer.tick(20)
    coordinator.cloud.async_get_device_status.return_value = {
        "attr": {"Mode": mode_in_cloud, "Time_Feed": 5, **manual("06000105000003")}
    }
    coordinator.cloud.async_set_mode.side_effect = GizwitsCloudError("The device is offline")
    lan.errors = [DOWN, DOWN]
    for _ in range(2):
        with pytest.raises((GizwitsCloudError, HomeAssistantError)):
            await (coordinator.async_set_mode(2) if len(lan.errors) == 2 else press(coordinator, "pump_a_speed", 70))
    await press(coordinator, "pump_a_speed", 70)
    assert lan.await_args == call({"Manual": bytes.fromhex(manual("06000107000109")["Manual"])})
    await coordinator.async_set_mode(2)
    assert coordinator.attrs["_feeding_until"] - dt_util.utcnow().timestamp() == pytest.approx(30 * 60 + 15, abs=5)


async def test_failed_end_of_feeding_is_tried_again(freezer, coordinator, lan):
    """The LAN is down for a moment, and the cloud has a mode from long ago."""
    await coordinator.async_set_mode(2)
    freezer.tick(60)
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    coordinator.cloud.async_set_mode.side_effect = GizwitsCloudError("The device is offline")
    lan.errors = [DOWN]
    until = coordinator.attrs["_feeding_until"]
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_set_mode(4)
    assert coordinator.attrs["Mode"] == 2 and coordinator._memory["_feeding_until"] == until


@pytest.mark.parametrize("found", [3, 2])
async def test_old_report_during_the_lan_attempt_does_not_hide_a_stop(coordinator, lan, found):
    async def write(values):
        coordinator.client._process_push(MODE_1)
        raise DOWN

    lan.side_effect = write
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": found}}
    with pytest.raises(HomeAssistantError, match="is off|for feeding"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_resume_asks_whether_the_pump_was_turned_off_during_the_feeding(coordinator, lan):
    lan.side_effect = DOWN
    coordinator.client._connected = False
    for mode in (2, 3):
        coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": mode}}
        if mode == 2:
            await coordinator.async_seed_from_cloud(fallback=True)
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await coordinator.async_set_mode(4)
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_off_of_the_pump_counts_more_than_a_feeding_in_the_cloud(coordinator, lan):
    """The cloud is behind: the pump was turned off during the feeding. A new connection failed since."""
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    coordinator.client._connected = False
    coordinator.client._reported = {}
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 2}}
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.attrs["Mode"] == 3


@pytest.mark.parametrize("through_the_cloud", [False, True])
async def test_countdown_of_the_last_feeding_is_not_shown_again(coordinator, lan, through_the_cloud):
    countdown = MaxspectFeedRemainingSensor(coordinator, "pump")
    report = lambda value: coordinator.client._process_push(bytes.fromhex("14002000000000" + value))
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    await coordinator.async_set_mode(2)
    report("001c1e")
    assert countdown.native_value == 28 * 60 + 30
    await coordinator.async_set_mode(4)
    report("001c1e")  # the pump keeps it, and a refresh brings it back
    assert countdown.native_value == 0
    lan.errors = [DOWN] * through_the_cloud
    await coordinator.async_set_mode(2)
    assert countdown.native_value is None
    report("00041e")
    coordinator.client._process_push(telemetry(2))
    assert countdown.native_value == 4 * 60 + 30


async def test_values_from_disk_do_not_stop_a_write(coordinator, lan):
    """The pump has not reported its program since the start. Setting all of it needs no report."""
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 0}}
    await act(coordinator, "set_gyre_flow", {**FLOW, "activate": False})
    await press(coordinator, "pump_a_speed", 70)
    assert cloud_sent(coordinator)[-1] == manual("06000107000103")


async def test_off_over_the_lan_counts_more_than_an_older_cloud_status(coordinator, lan):
    """The connection drops just after it, and the cloud still shows the mode from before."""
    await coordinator.async_set_mode(3)
    coordinator.client._connected = False
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.attrs["Mode"] == 3
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()


@pytest.mark.parametrize("explicit", [True, False])
async def test_late_off_after_power_on_does_not_stop_the_next_write(freezer, coordinator, lan, explicit):
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    lan.side_effect = DOWN
    await coordinator.async_set_power(True)
    freezer.tick(6)
    coordinator.client._process_push(MODE_1[:-1] + b"\3" if explicit else telemetry(3))
    assert coordinator.client.state.is_on and "Mode" not in coordinator.attrs
    await coordinator.async_write(lambda attrs: {"Wash": 90})
    coordinator.cloud.async_set_attrs.assert_awaited_once()
    freezer.tick(3)  # the cooldown is over
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 5}}
    await coordinator.async_write(lambda attrs: {"Wash": 60})
    assert coordinator.cloud.async_set_attrs.await_count == 2


@pytest.mark.parametrize("seen", ["in the cloud", "over the LAN", "during the write"])
async def test_edit_does_not_undo_a_change_of_the_other_pump(coordinator, lan, seen):
    """Both pumps are one value. Pump B was changed on the phone while pump A is changed here."""
    phone = {"Mode": 1, "Manual": "06000105000109".ljust(124, "0")}
    report = lambda value: coordinator.client._process_push(bytes.fromhex("14000800000000" + value))
    report(MANUAL)

    async def read(did):
        if seen != "in the cloud":
            report(phone["Manual"])
            return {"attr": {"Mode": 1}}
        return {"attr": phone}

    async def send(attrs, did, check):
        report(phone["Manual"])
        check()

    coordinator.cloud.async_get_device_status.side_effect = read
    if seen == "during the write":
        coordinator.cloud.async_get_device_status.side_effect = [{"attr": {"Mode": 1}}]
        coordinator.cloud.async_set_attrs.side_effect = send
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="Manual was changed somewhere else"):
        await press(coordinator, "pump_a_speed", 80)
    assert coordinator.cloud.async_set_attrs.await_count == (seen == "during the write")
    # The LAN client gets the same to compare with
    for value, stops in ((phone["Manual"], True), (MANUAL, False)):
        assert bool(changed_elsewhere(lan.await_args.args[0], {"Manual": bytes.fromhex(value)}, lan.known)) == stops


@pytest.mark.parametrize("mode", [2, 4])
async def test_off_sent_through_the_cloud_counts_at_once(coordinator, lan, mode):
    """The pump has not reported it yet, so the LAN client cannot know it."""
    lan.errors = [DOWN]
    await coordinator.async_set_mode(3)
    lan.reset_mock()
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await coordinator.async_set_mode(mode)
    lan.assert_not_awaited()


@pytest.mark.parametrize(("key", "value"), [("run_mode", "Water movement"), ("pump_a_speed", 80)])
async def test_off_while_the_cloud_logs_in_again_stops_the_write(coordinator, lan, key, value):
    async def send(attrs, did, check):
        check()
        coordinator.client._process_push(telemetry(3))
        check()

    coordinator.client._process_push(bytes.fromhex("14000800000000" + MANUAL))
    coordinator.cloud.async_set_mode.side_effect = coordinator.cloud.async_set_attrs.side_effect = send
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await press(coordinator, key, value)


async def test_off_reported_just_after_a_cloud_write_counts(coordinator, lan):
    """Else the run mode would be restored on a pump that somebody turned off."""
    async def send(attrs, did, check):
        coordinator.client._process_push(telemetry(3))
        raise GizwitsCloudError("no answer")

    lan.side_effect = DOWN
    coordinator.cloud.async_set_attrs.side_effect = send
    # An off from before an earlier write says nothing about this one
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    await coordinator.async_set_power(True)
    coordinator.client._process_push(MODE_1)
    coordinator.cloud.async_set_mode.reset_mock()
    with pytest.raises(HomeAssistantError, match="no answer"):
        await act(coordinator, "set_gyre_flow", FLOW)
    coordinator.cloud.async_set_mode.assert_awaited_once()
    assert (coordinator.attrs["Mode"], coordinator._write_lock_until) == (3, 0)


@pytest.mark.parametrize(("error", "meanwhile"), [
    (MaxspectWriteStopped("The pump is off. Turn it on first."), None),
    (DOWN, MODE_1[:-1] + b"\3"), (DOWN, telemetry(2)),
])
async def test_what_the_pump_stopped_does_not_go_through_the_cloud(coordinator, lan, error, meanwhile):
    async def write(values):
        if meanwhile:
            coordinator.client._process_push(meanwhile)
        raise error

    lan.side_effect = write
    for change in (press(coordinator, "run_mode", "Water movement"), press(coordinator, "factory_reset")):
        with pytest.raises(HomeAssistantError, match="pump is (off|paused for feeding)"):
            await change
    coordinator.cloud.async_set_mode.assert_not_awaited()
    coordinator.cloud.async_set_attrs.assert_not_awaited()


async def test_run_mode_that_is_already_on_stays_known_after_it_went_through_the_cloud(hass, coordinator, lan):
    """A pump that reports only changes says nothing then, and the next edit must not wait for it."""
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    report_manual(coordinator, MANUAL)
    coordinator.client._process_push(MODE_1[:-1] + b"\0")
    await act(coordinator, "set_gyre_flow", FLOW)
    assert coordinator.attrs["Mode"] == 0
    await act(coordinator, "set_gyre_flow", FLOW)
    # Another mode than the pump told is not known until the pump tells it
    await coordinator.async_set_mode(1)
    assert "Mode" not in coordinator.attrs
    await coordinator.async_set_mode(0)  # right after the other one: which of both the pump has is open
    assert "Mode" not in coordinator.attrs
    assert coordinator.client.state.mode == 0  # shown as sent, until the pump tells one


async def test_run_mode_chosen_again_after_a_lost_one_is_shown_as_sent(hass, freezer, coordinator, lan):
    """Another mode went through the cloud and the pump told nothing since: it can have either."""
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    coordinator.client._process_push(MODE_1[:-1] + b"\0")
    freezer.tick(1)
    await coordinator.async_set_mode(1)
    freezer.tick(9)
    assert coordinator.client.live_mode == 0
    await coordinator.async_set_mode(0)
    assert "Mode" not in coordinator.attrs and coordinator.client.state.mode == 0


async def test_run_mode_that_a_silent_lan_told_is_not_known_after_it_went_through_the_cloud(
    hass, freezer, coordinator, lan
):
    """The connection said nothing for a minute. The cloud has the mode, but the pump did not tell it here."""
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    coordinator.client._process_push(MODE_1[:-1] + b"\0")
    assert coordinator.attrs["Mode"] == 0
    freezer.tick(61)
    assert coordinator.client.live_mode is None and coordinator.client.reported_mode == 0
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 0}}
    await coordinator.async_set_mode(0)
    assert "Mode" not in coordinator.attrs


async def test_run_mode_that_is_already_on_is_not_known_after_a_failed_lan_write(coordinator, lan):
    """The connection may be dead without a sign of it, so what it told before proves nothing."""
    coordinator.client._process_push(MODE_1[:-1] + b"\0")
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 0}}
    with patch.object(coordinator.client, "async_set_mode", AsyncMock(side_effect=DOWN)):
        await coordinator.async_set_mode(0)
    assert "Mode" not in coordinator.attrs


async def test_buttons_respect_off_and_feeding_without_the_lan(hass, coordinator, lan):
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    sent = coordinator.cloud.async_set_mode
    for mode, allowed in ((3, {5, 3}), (2, {4, 3})):
        for new in (5, 4, 3, 2):
            coordinator.client._process_push(MODE_1[:-1] + bytes([mode]))
            coordinator._write_lock_until = 0
            sent.reset_mock()
            if new in allowed:
                await coordinator.async_set_mode(new)
                sent.assert_awaited_once()
            else:
                with pytest.raises(HomeAssistantError, match="off|feeding"):
                    await coordinator.async_set_mode(new)
                sent.assert_not_awaited()
    lan.assert_not_awaited()


@pytest.mark.parametrize(("in_cloud", "sent"), [({"Mode": 3}, False), ({}, False), ({"Mode": 1}, True)])
async def test_cloud_write_looks_at_the_mode_of_now(coordinator, lan, in_cloud, sent):
    """The pump was turned off on the phone while the LAN was away."""
    assert coordinator.attrs["Mode"] == 1
    coordinator.client._reported = {}  # a new connection
    coordinator.cloud.async_get_device_status.return_value = {"attr": in_cloud}
    lan.errors = [DOWN]
    if sent:
        await press(coordinator, "run_mode", "Water movement")
    else:
        with pytest.raises(HomeAssistantError, match="The pump (is off|has not reported its mode)"):
            await press(coordinator, "run_mode", "Water movement")
    assert coordinator.cloud.async_set_mode.await_count == sent


async def test_cut_telemetry_in_the_cloud_says_no_mode(coordinator, lan):
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Bak24": "05"}}
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="has not reported its mode"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_mode_of_a_dead_connection_allows_no_cloud_write(coordinator, lan):
    """The LAN write got no answer, so the mode reported before it can be old."""
    coordinator.client._last_traffic = time.monotonic()
    assert coordinator.client.live_mode == 1
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 3}}
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_mode_the_pump_reports_during_the_cloud_read_counts(coordinator, lan):
    async def read(did):
        coordinator.client._process_push(MODE_1[:-1] + b"\3")
        return {"attr": {"Mode": 1, "Time_Feed": 15, "Bak24": build_bak24_hex(mode=1)}}

    coordinator.cloud.async_get_device_status.side_effect = read
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="The pump is off"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()
    # The same when the cloud stands in for the LAN
    coordinator.client._process_push(MODE_1)
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.attrs["Mode"], coordinator.attrs["Time_Feed"]) == (3, 15)
    assert not coordinator.client.state.is_on


async def test_power_on_needs_no_answer_to_what_the_mode_is(coordinator, lan):
    coordinator.cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    lan.errors = [DOWN, DOWN]
    with pytest.raises(GizwitsCloudError, match="no answer"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()
    await coordinator.async_set_power(True)
    coordinator.cloud.async_set_mode.assert_awaited_once()


async def test_power_off_does_not_wait_for_a_slow_cloud_read(coordinator, lan):
    reached = asyncio.Event()

    async def read(did):
        reached.set()
        await asyncio.Event().wait()

    coordinator.cloud.async_get_device_status.side_effect = read
    lan.errors = [DOWN, DOWN]
    running = asyncio.create_task(press(coordinator, "run_mode", "Water movement"))
    async with asyncio.timeout(1):
        await reached.wait()
        await coordinator.async_set_power(False)
    with pytest.raises(HomeAssistantError, match="being turned off"):
        await running
    coordinator.cloud.async_set_mode.assert_awaited_once_with(3, did="test-did-001", check=ANY)


async def test_no_cloud_read_starts_once_the_pump_is_being_turned_off(coordinator, lan):
    """The power off came while the other write still waited for the LAN."""
    async def write(values):
        if values != {"Mode": 3}:
            coordinator.client._power_offs += 1
        raise DOWN

    lan.side_effect = write
    with pytest.raises(HomeAssistantError, match="being turned off"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.client._power_offs = 0
    coordinator.cloud.async_get_device_status.assert_not_awaited()


@pytest.mark.parametrize("turned_off", ["here", "elsewhere"])
async def test_off_during_the_login_stops_the_write(hass, coordinator, lan, turned_off):
    async def login():
        if turned_off == "here":
            coordinator.client._power_offs += 1
        else:
            coordinator.client._process_push(MODE_1[:-1] + b"\3")

    coordinator.client._last_traffic = time.monotonic()
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": False}
    )
    coordinator.cloud.async_login.side_effect = login
    with pytest.raises(HomeAssistantError, match="The pump is (being turned )?off"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.client._power_offs = 0
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_power_on_does_not_end_a_feeding_reported_during_a_failing_read(coordinator, lan):
    async def read(did):
        coordinator.client._process_push(MODE_1[:-1] + b"\2")
        raise GizwitsCloudError("no answer")

    coordinator.cloud.async_get_device_status.side_effect = read
    lan.errors = [DOWN]
    with pytest.raises(HomeAssistantError, match="paused for feeding"):
        await coordinator.async_set_power(True)
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def _never(did):
    await asyncio.Event().wait()


@pytest.mark.parametrize(("mode", "refusal"), [(3, "The pump is off"), (2, "paused for feeding")])
@pytest.mark.parametrize("sent_first", [False, True])
async def test_older_cloud_status_does_not_undo_what_was_sent(coordinator, lan, mode, refusal, sent_first):
    """Also a status asked for just after the write: the cloud can be slow to show it."""
    async def read(did):
        coordinator.cloud.async_get_device_status.side_effect = None  # the write itself asks too
        if not sent_first:
            await coordinator.async_set_mode(mode)
        return {"attr": {"Mode": 1, "Time_Feed": 25}}

    lan.side_effect = DOWN
    coordinator.client._last_traffic = time.monotonic()
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    if sent_first:
        await coordinator.async_set_mode(mode)
    coordinator._pushed_at.clear()
    coordinator.cloud.async_get_device_status.side_effect = read
    coordinator.cloud.async_set_mode.reset_mock()
    await coordinator.async_seed_from_cloud(fallback=True)
    assert (coordinator.client.state.mode, coordinator.attrs["Time_Feed"]) == (mode, 25)
    assert bool(coordinator.attrs.get("_feeding_until")) == (mode == 2)
    coordinator.cloud.async_set_mode.reset_mock()
    with pytest.raises(HomeAssistantError, match=refusal):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()

    coordinator._mode_sent_at -= 60
    coordinator._pushed_at.clear()
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.client.state.mode == 1  # and later the cloud counts again


async def test_second_step_through_the_cloud_builds_on_the_mode_of_the_first(coordinator, lan):
    """The cloud is asked once: right after a write it can still say the mode from before."""
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.side_effect = [{"attr": {"Mode": 1}}, {"attr": {"Mode": 3}}]
    await act(coordinator, "set_gyre_flow", FLOW)
    coordinator.cloud.async_get_device_status.assert_awaited_once()
    coordinator.cloud.async_set_attrs.assert_awaited_once()


@pytest.mark.parametrize("known_from", ["pump", "here", "before a restart"])
async def test_power_on_does_not_end_a_known_feeding(coordinator, lan, known_from):
    """Neither the LAN nor the cloud can say the mode."""
    client = coordinator.client
    if known_from == "pump":
        client._process_push(MODE_1[:-1] + b"\2")
    else:
        await coordinator.async_set_mode(2)
    if known_from == "before a restart":
        coordinator.client._state = type(client.state)()
        coordinator._pushed_at.clear()
    lan.reset_mock()
    lan.side_effect = DOWN
    client._last_traffic = time.monotonic() - 3600
    coordinator.cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    with pytest.raises(HomeAssistantError, match="paused for feeding"):
        await coordinator.async_set_power(True)
    lan.assert_not_awaited()
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_cancelled_write_ends_its_cloud_read(coordinator, lan):
    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.side_effect = _never
    write = asyncio.create_task(press(coordinator, "run_mode", "Water movement"))
    async with asyncio.timeout(1):
        while not (read := coordinator._mode_read):
            await asyncio.sleep(0)
    write.cancel()
    await asyncio.wait({write, read}, timeout=1)
    assert write.cancelled() and read.cancelled()


async def test_write_that_outlives_the_unload_is_not_sent(coordinator, lan):
    async def read(did):
        coordinator._shutdown_requested = True
        return {"attr": {"Mode": 1}}

    lan.side_effect = DOWN
    coordinator.cloud.async_get_device_status.side_effect = read
    with pytest.raises(HomeAssistantError, match="reloaded"):
        await press(coordinator, "run_mode", "Water movement")
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_unload_ends_a_list_after_the_step_that_runs(coordinator, lan):
    unload = None

    async def write(values):
        nonlocal unload
        unload = asyncio.create_task(coordinator.async_shutdown())
        await asyncio.sleep(0.01)
        assert not unload.done()
        coordinator.client._process_push(MODE_1[:-1] + bytes([values["Mode"]]))

    lan.side_effect = write
    with pytest.raises(HomeAssistantError, match="reloaded .* The run mode of the pump is now Water movement"):
        await act(coordinator, "set_gyre_flow", FLOW)
    await unload
    lan.assert_awaited_once_with({"Mode": 0})


async def test_waiting_power_off_is_sent_during_the_unload(coordinator, lan):
    go_on = asyncio.Event()

    async def write(values):
        if values != {"Mode": 3}:
            await go_on.wait()
        coordinator.client._process_push(MODE_1[:-1] + bytes([values["Mode"]]))

    lan.side_effect = write
    running = asyncio.create_task(press(coordinator, "run_mode", "Water movement"))
    await asyncio.sleep(0)
    off = asyncio.create_task(coordinator.async_set_power(False))
    await asyncio.sleep(0)
    unload = asyncio.create_task(coordinator.async_shutdown())
    await asyncio.sleep(0)
    go_on.set()
    await asyncio.gather(running, off, unload)
    assert lan.await_args_list == [call({"Mode": 0}), call({"Mode": 3})]
    with pytest.raises(HomeAssistantError, match="reloaded"):
        await coordinator.async_set_power(False)


async def test_power_off_that_outlives_the_unload_closes_its_connection(coordinator, lan):
    async def write(values):
        coordinator._shutdown_requested = True  # the unload has not waited any longer

    lan.side_effect = write
    disconnect = coordinator.client.async_disconnect = AsyncMock()
    await coordinator.async_set_power(False)
    disconnect.assert_awaited_once()


async def test_cloud_write_after_power_on_does_not_wait_for_the_report(coordinator, lan):
    coordinator.client._process_push(MODE_1[:-1] + b"\3")
    lan.errors = [DOWN, DOWN]
    await coordinator.async_set_power(True)
    assert coordinator.client.state.is_on
    coordinator.client._process_push(telemetry(3))  # from before it arrived
    assert coordinator.client.state.is_on
    await coordinator.async_write(lambda attrs: {"Wash": 90})
    coordinator.cloud.async_set_attrs.assert_awaited_once()


async def test_run_mode_is_not_restored_over_a_change_made_elsewhere(coordinator, lan):
    lan.errors = [None, MaxspectWriteStopped("Manual was changed somewhere else.")]
    with pytest.raises(HomeAssistantError, match="somewhere else. The run mode of the pump is now Water movement"):
        await act(coordinator, "set_gyre_flow", FLOW)
    assert lan.await_count == 2


@pytest.mark.parametrize("found", [{"Mode": 3}, {"Mode": 0, "Manual": "06000109000109".ljust(124, "0")}])
async def test_run_mode_is_not_restored_after_a_refusal_before_the_cloud_write(coordinator, lan, found):
    """The second step fails over the LAN, and the cloud shows what somebody did in between."""
    report_manual(coordinator, MANUAL)
    coordinator.cloud.async_get_device_status.return_value = {"attr": found}
    lan.errors = [None, DOWN]
    with pytest.raises(HomeAssistantError, match="run mode of the pump is now Water movement"):
        await act(coordinator, "set_gyre_flow", FLOW)
    assert lan.await_count == 2
    coordinator.cloud.async_set_mode.assert_not_awaited()


async def test_failed_second_step_restores_the_run_mode(coordinator, lan):
    lan.errors = [None, DOWN]
    coordinator.cloud.async_set_attrs.side_effect = GizwitsCloudError("no answer")
    with pytest.raises(HomeAssistantError, match="no answer. The run mode of the pump is User program again"):
        await act(coordinator, "set_gyre_flow", FLOW)
    assert lan.await_args_list == [call({"Mode": 0}), call({"Manual": MANUAL_2}), call({"Mode": 1})]
    assert coordinator.attrs["Mode"] == 1

    lan.reset_mock()
    lan.errors = [None, DOWN, DOWN]
    coordinator.cloud.async_set_mode.side_effect = GizwitsCloudError("no answer")
    with pytest.raises(HomeAssistantError, match="The run mode of the pump is now Water movement"):
        await act(coordinator, "set_gyre_flow", FLOW)

    # The mode was already right, so nothing is restored
    lan.reset_mock()
    lan.errors = [None, DOWN]
    with pytest.raises(GizwitsCloudError, match="^no answer$"):
        await act(coordinator, "set_gyre_flow", FLOW)
    assert lan.await_count == 2


async def test_run_mode_is_not_restored_while_the_pump_is_being_turned_off(coordinator, lan):
    async def write(values):
        if "Mode" not in values:
            coordinator.client._power_offs = 1
            raise MaxspectWriteStopped("The pump is being turned off.")
        coordinator.client._process_push(MODE_1[:-1] + bytes([values["Mode"]]))

    lan.side_effect = write
    with pytest.raises(HomeAssistantError, match="^The pump is being turned off.$"):
        await act(coordinator, "set_gyre_flow", FLOW)
    coordinator.client._power_offs = 0


async def test_run_mode_is_not_restored_when_someone_turned_the_pump_off(coordinator, lan):
    async def write(values):
        coordinator.client._process_push(MODE_1[:-1] + bytes([values.get("Mode", 3)]))
        if "Mode" not in values:
            raise MaxspectWriteStopped("The pump is off. Turn it on first.")

    lan.side_effect = write
    with pytest.raises(HomeAssistantError, match="^The pump is off. Turn it on first.$"):
        await act(coordinator, "set_gyre_flow", FLOW)
    assert lan.await_count == 2


async def test_power_off_goes_before_waiting_writes(coordinator, lan):
    """Also through the cloud, and also before the rest of a list."""
    reached, go_on = asyncio.Event(), asyncio.Event()

    async def login():
        reached.set()
        await go_on.wait()

    lan.errors = [DOWN, DOWN, DOWN]
    coordinator.cloud.async_login.side_effect = login
    running = asyncio.create_task(act(coordinator, "set_gyre_schedule", AUTO_1))
    waiting = asyncio.create_task(press(coordinator, "feeding_duration", 30))
    await reached.wait()
    off = asyncio.create_task(coordinator.async_set_power(False))
    await asyncio.sleep(0)
    go_on.set()
    await off
    for result in await asyncio.gather(running, waiting, return_exceptions=True):
        assert isinstance(result, HomeAssistantError) and "being turned off" in str(result)
    assert coordinator.cloud.async_set_mode.await_args_list == [call(3, did="test-did-001", check=ANY)]
    coordinator.cloud.async_set_attrs.assert_not_awaited()


async def test_model_written_through_the_cloud_is_accepted_when_reported(hass, coordinator, lan):
    models = lambda *values: coordinator.client._process_push(bytes.fromhex("14000000300000") + bytes(values))
    models(0, 1)
    lan.errors = [DOWN]
    assert coordinator.config_entry.options["model_a"] == coordinator.client.state.model_a == 1
    coordinator.client.state.model_a = 0
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 5, "Model_A": 0, "Model_B": 1}}
    await press(coordinator, "pump_a_model", "XF350CE")
    coordinator.cloud.async_set_attrs.assert_awaited_once_with({"Model_A": 1, "Model_B": 1}, did="test-did-001", check=ANY)
    models(1, 1)
    assert coordinator.client.state.model_a == 1


@pytest.mark.parametrize("local_control", [True, False])
@pytest.mark.parametrize("answer", [True, False])
async def test_model_that_the_pump_reports_before_the_cloud_answers_is_accepted(
    hass, coordinator, lan, local_control, answer
):
    """Also when no answer comes at all: the pump can have taken the model."""
    hass.config_entries.async_update_entry(
        coordinator.config_entry, options={**coordinator.config_entry.options, "local_control": local_control}
    )
    models = lambda *values: coordinator.client._process_push(bytes.fromhex("14000000300000") + bytes(values))
    models(1, 1)
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 5, "Model_A": 1, "Model_B": 1}}

    async def write(*args, **kwargs):
        if answer:
            models(1, 0)
        else:
            raise GizwitsCloudError("no answer")

    coordinator.cloud.async_set_attrs.side_effect = write
    if answer:
        await press(coordinator, "pump_b_model", "XF330CE")
    else:
        with pytest.raises(GizwitsCloudError):
            await press(coordinator, "pump_b_model", "XF330CE")
        models(1, 0)
    assert lan.await_count == local_control
    assert coordinator.client.state.model_b == 0


async def test_model_chosen_here_replaces_the_one_in_the_options(hass, coordinator, lan):
    coordinator.client._process_push(bytes.fromhex("14000000300000") + bytes((1, 0)))
    await press(coordinator, "pump_a_model", "XF330CE")
    # Pump B: the pump reports another model than the options say, and nobody chose one here
    assert coordinator.config_entry.options == {"model_a": 0, "model_b": 1}


# -- End of feeding -----------------------------------------------------------------------------


async def _pass(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("ended_by_pump", [True, False])
async def test_feeding_ends_after_its_time(hass, freezer, coordinator, lan, ended_by_pump):
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    await coordinator.async_set_mode(2)
    await _pass(hass, freezer, 5 * 60 + 14)
    assert lan.await_count == 1
    if ended_by_pump:
        coordinator.client._process_push(MODE_1)
        coordinator.client._process_push(MODE_1[:-1] + b"\2")  # started again on the phone
    await _pass(hass, freezer, 2)
    assert lan.await_args_list[1:] == ([] if ended_by_pump else [call({"Mode": 4})])


@pytest.mark.parametrize(("saved", "minutes"), [(15, 15), (None, 120)])
async def test_end_of_feeding_without_a_reported_duration(hass, freezer, coordinator, lan, saved, minutes):
    """And when the end cannot be sent, it is tried again every minute for ten minutes."""
    if saved is None:
        del coordinator.saved_settings["Time_Feed"]
    assert "Time_Feed" not in coordinator.attrs
    coordinator.cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    await coordinator.async_set_mode(2)
    lan.errors = [DOWN] * 100
    await _pass(hass, freezer, minutes * 60 + 14)
    assert lan.await_count == 1
    await _pass(hass, freezer, 2)
    await _pass(hass, freezer, 30)
    assert lan.await_args_list[1:] == [call({"Mode": 4})]
    for tries in range(2, 11):
        await _pass(hass, freezer, 61)
        assert lan.await_count == tries + 1
    for _ in range(5):
        await _pass(hass, freezer, 61)
    assert lan.await_count <= 12


async def test_feeding_ends_after_a_restart(hass, freezer, coordinator, lan):
    coordinator._memory = {"_feeding_until": dt_util.utcnow().timestamp() + 60}
    coordinator.client._process_push(MODE_1[:-1] + b"\2")
    with patch.object(coordinator, "_async_first_status", AsyncMock(return_value=coordinator.client.state)):
        await coordinator.async_initialize()
    await _pass(hass, freezer, 59)
    lan.assert_not_awaited()
    await _pass(hass, freezer, 2)
    lan.assert_awaited_once_with({"Mode": 4})


@pytest.mark.parametrize(("mode", "ago"), [(2, 601), (1, 10)])
async def test_missed_end_does_not_end_another_feeding(hass, freezer, coordinator, lan, mode, ago):
    coordinator._memory = {"_feeding_until": dt_util.utcnow().timestamp() - ago}
    coordinator.client._process_push(MODE_1[:-1] + bytes([mode]))
    with patch.object(coordinator, "_async_first_status", AsyncMock(return_value=coordinator.client.state)):
        await coordinator.async_initialize()
    await _pass(hass, freezer, 5)
    lan.assert_not_awaited()
    assert coordinator._memory == {"_feeding_until": 0}


@pytest.mark.parametrize(("reports", "end"), [
    (["14000000080000" "09"], 9 * 60),  # Time_Feed
    # Countdown_Feed: the first one can be left over from an earlier feeding, then each new one counts when it comes
    (["14002000000000" "000a00"], 5 * 60),
    (["14002000000000" "000a00", "14002000000000" "000900"], 9 * 60),
    (["14002000000000" "000500", "14002000000000" "000455", "14002000000000" "00041e"], 4 * 60 + 30),
    (["14002000000000" "000500", "14002000000000" "000400", "14002000000000" "001000"], 16 * 60),
    # The first one is only noted: it can be left over, so the duration still counts
    (["14002000000000" "000500", "14000000080000" "09"], 9 * 60),
    # From then on a new duration is for the next feeding
    (["14002000000000" "000500", "14002000000000" "000400", "14000000080000" "09"], 4 * 60),
    # These cannot be right
    (["14002000000000" "000500", "14002000000000" "003c00"], 5 * 60),
    (["14002000000000" "000500", "14002000000000" "00003c"], 5 * 60),
    (["14002000000000" "000500", "14002000000000" "030000"], 5 * 60),
])
async def test_end_of_feeding_follows_the_pump(hass, freezer, coordinator, lan, reports, end):
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    await coordinator.async_set_mode(2)
    for report in reports:
        coordinator.client._process_push(bytes.fromhex(report))
    await _pass(hass, freezer, end + 14)
    assert lan.await_count == 1
    await _pass(hass, freezer, 2)
    assert lan.await_args_list[1:] == [call({"Mode": 4})]


@pytest.mark.parametrize("told", [("000a00",), ("000a00", "000937")])
async def test_old_countdown_in_the_cloud_does_not_end_a_feeding_early(freezer, coordinator, lan, told):
    """The cloud can still have the countdown and the duration of an earlier feeding, in a copy that is new otherwise.

    The pump's first countdown is only noted, so after one of them the duration still counts.
    """
    shown = MaxspectFeedRemainingSensor(coordinator, "pump")
    coordinator.client._process_push(bytes.fromhex("14000000080000" "0a"))
    await coordinator.async_set_mode(2)
    freezer.tick(1)
    for countdown in told:
        coordinator.client._process_push(bytes.fromhex("14002000000000" + countdown))
    until = coordinator.attrs["_feeding_until"]
    freezer.tick(90)
    cloud = {"age": 5, "attr": {"Mode": 2, "Countdown_Feed": "000300", "Time_Feed": 5}}
    coordinator.cloud.async_get_device_status.return_value = cloud
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.attrs["_feeding_until"] == until
    # Without the LAN the time left is not known: the last one that the pump told would stand still
    assert shown.native_value is None
    assert coordinator.client.state.generic_attrs["Time_Feed"] == 10  # the pump's own stays, the cloud's is old
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000800"))
    await coordinator.async_seed_from_cloud()  # Refresh, with the LAN
    assert shown.native_value == 480
    # After the feeding the countdown of the cloud is taken again
    freezer.tick(60)
    await coordinator.async_set_mode(4)
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.client.state.generic_attrs["Countdown_Feed"] == "000300"
    # And during a feeding that was started on the phone
    coordinator.client._process_push(MODE_1[:-1] + b"\2")
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000500"))
    freezer.tick(100)
    cloud["attr"]["Countdown_Feed"] = "000314"
    await coordinator.async_seed_from_cloud(fallback=True)
    assert shown.native_value is None


@pytest.mark.parametrize("countdown", ["000314", "000e1e"], ids=["old", "right"])
async def test_phone_feeding_without_lan_hides_even_a_right_cloud_countdown(freezer, coordinator, lan, countdown):
    """The phone started a 15 minute feeding 30 seconds ago. The cloud may still have the previous countdown."""
    coordinator.client._connected = False
    freezer.tick(30)
    coordinator.cloud.async_get_device_status.return_value = {"age": 0, "attr": {
        "Mode": 2, "Time_Feed": 15, "Countdown_Feed": countdown,
    }}
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.data.mode == 2
    assert coordinator.data.generic_attrs["Countdown_Feed"] == countdown
    assert MaxspectFeedRemainingSensor(coordinator, "pump").native_value is None


async def test_heartbeat_restores_countdown_before_the_display_updates(hass, freezer, coordinator, lan):
    client = coordinator.client
    sensor = MaxspectFeedRemainingSensor(coordinator, "gyre")
    sensor.hass = hass
    sensor.entity_id = "sensor.gyre_feed_remaining"

    def snapshot():
        return client.connected, client.lan_status_available, sensor.native_value, hass.states.get(sensor.entity_id).state

    remove = coordinator.async_add_listener(sensor.async_write_ha_state)
    try:
        feeding = MODE_1[:-1] + b"\x02"
        client._process_push(feeding)
        freezer.tick(61)
        coordinator.cloud.async_get_device_status.return_value = {
            "age": 0, "attr": {"Mode": 2, "Countdown_Feed": "000a28"},
        }
        with patch.object(client, "async_request_status", side_effect=MaxspectConnectionError("silent")):
            await coordinator.async_refresh()
        assert snapshot() == (True, False, None, "unknown")

        # Stop the listener after one heartbeat reply, leaving the connection open.
        reply = {"cmd": api.CMD_HEARTBEAT_RESP, "payload": b""}
        with (
            patch.object(client, "_reader", Mock()),
            patch.object(client, "_polling", False),
            patch.object(api, "_read_frame", side_effect=[reply, asyncio.CancelledError]),
            pytest.raises(asyncio.CancelledError),
        ):
            await client._listen_loop()
        assert snapshot() == (True, True, 640, "unknown")
        freezer.tick(2)
        assert snapshot() == (True, True, 640, "unknown")
        client._process_push(feeding)
        assert snapshot() == (True, True, 640, "640")
    finally:
        remove()


async def test_refresh_with_lan_can_show_an_old_countdown_until_the_pump_reports_one(coordinator, lan):
    shown = MaxspectFeedRemainingSensor(coordinator, "pump")
    coordinator.client._process_push(MODE_1[:-1] + b"\2")
    coordinator.cloud.async_get_device_status.return_value = {"age": 1, "attr": {"Mode": 2, "Countdown_Feed": "000314"}}
    await coordinator.async_seed_from_cloud()
    assert coordinator.client.lan_status_available
    assert shown.native_value == 200
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000e1e"))
    assert shown.native_value == 870


async def test_end_of_a_feeding_in_the_cloud_counts_after_the_pump_told_a_countdown(freezer, coordinator, lan):
    """Only the countdown and the duration of the cloud's copy are left out, not that the feeding is over."""
    coordinator.client._process_push(bytes.fromhex("14000000080000" "0a"))
    await coordinator.async_set_mode(2)
    freezer.tick(1)
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000a00"))
    freezer.tick(90)
    assert coordinator.client.state.mode == 2 and coordinator.attrs["_feeding_until"]
    cloud = {"age": 5, "attr": {"Mode": 1, "Countdown_Feed": "000300", "Time_Feed": 5}}
    coordinator.cloud.async_get_device_status.return_value = cloud
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.client.state.mode == 1 and not coordinator.attrs["_feeding_until"]


@pytest.mark.parametrize("through_the_cloud", [True, False])
@pytest.mark.parametrize("earlier", ["000300", "000237"])
async def test_feeding_without_the_lan_follows_the_countdown_of_the_cloud(
    freezer, coordinator, lan, through_the_cloud, earlier
):
    """Also when the pump told a countdown over the LAN during an earlier feeding, the cloud's old one or another.

    The feeding is started through the cloud, or over a LAN that is lost right after the start.
    """
    shown = MaxspectFeedRemainingSensor(coordinator, "pump")
    coordinator.client._process_push(bytes.fromhex("14002000000000" + earlier))
    coordinator._memory["_countdown_before"] = "000455"  # noted in the feeding before this one
    freezer.tick(60)
    status = coordinator.cloud.async_get_device_status
    status.return_value = {"attr": {"Mode": 1, "Time_Feed": 10}}
    lan.errors = [DOWN] * through_the_cloud
    await coordinator.async_set_mode(2)
    minutes = 10 if through_the_cloud else 15
    # The first one can be the one from before, then each new one counts
    for countdown, left in (("000300", minutes * 60 - 20), ("000937", 9 * 60 + 55), ("000923", 9 * 60 + 35)):
        freezer.tick(20)
        status.return_value = {"age": 1, "attr": {"Mode": 2, "Countdown_Feed": countdown}}
        await coordinator.async_seed_from_cloud(fallback=True)
        assert coordinator.attrs["_feeding_until"] - dt_util.utcnow().timestamp() == pytest.approx(left + 15, abs=1)
        assert coordinator.client.state.generic_attrs["Countdown_Feed"] == countdown
        # Not shown: the first one can be old, and each one stands still until the cloud gets the next
        assert coordinator.client.state.mode == 2 and shown.native_value is None
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000900"))
    assert shown.native_value == 540


async def test_countdown_of_the_cloud_is_shown_in_a_feeding_started_on_the_phone(coordinator, lan):
    shown = MaxspectFeedRemainingSensor(coordinator, "pump")
    coordinator.cloud.async_get_device_status.return_value = {"age": 1, "attr": {"Mode": 2, "Countdown_Feed": "000314"}}
    await coordinator.async_seed_from_cloud(fallback=True)
    assert coordinator.client.state.mode == 2 and shown.native_value == 200


async def test_countdown_that_the_pump_tells_with_the_confirmation_of_the_start_counts(coordinator, lan):
    shown = MaxspectFeedRemainingSensor(coordinator, "pump")
    coordinator.client._process_push(bytes.fromhex("14002000000000" "000300"))  # of the feeding before

    async def confirm(values):
        for report in ("14000000040000" "02", "14002000000000" "000f00"):
            coordinator.client._process_push(bytes.fromhex(report))

    lan.side_effect = confirm
    await coordinator.async_set_mode(2)
    assert shown.native_value == 900


async def test_countdown_noted_before_a_restart_is_not_the_one_to_compare_with(freezer, coordinator, lan):
    """It can be another old one than the cloud has, and then the cloud's old one would end the feeding early."""
    memory = {"_feeding_until": dt_util.utcnow().timestamp() + 500, "_feeding_minutes": 0, "_countdown_before": "000830"}
    with patch.object(coordinator._program_store, "async_load", AsyncMock(return_value={"memory": memory})):
        await coordinator.async_load_settings()
    for countdown, left in (("000300", 500), ("000232", 170 + 15)):
        coordinator.cloud.async_get_device_status.return_value = {"age": 1, "attr": {"Mode": 2, "Countdown_Feed": countdown}}
        await coordinator.async_seed_from_cloud(fallback=True)
        assert coordinator.attrs["_feeding_until"] - dt_util.utcnow().timestamp() == pytest.approx(left, abs=1)


async def test_duration_sent_through_the_cloud_counts_without_a_report(coordinator, lan):
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    await press(coordinator, "feeding_duration", 30)
    coordinator._held.clear()  # some time later
    await coordinator.async_set_mode(2)
    assert coordinator.attrs["_feeding_until"] - dt_util.utcnow().timestamp() == pytest.approx(30 * 60 + 15, abs=5)


async def test_late_report_does_not_replace_a_duration_sent_through_the_cloud(coordinator, lan):
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 1}}
    await press(coordinator, "feeding_duration", 30)
    coordinator.client._process_push(bytes.fromhex("14000000080000" "05"))
    assert coordinator.saved_settings["Time_Feed"] == 30


async def test_running_pump_has_no_feeding_to_end(freezer, coordinator, lan):
    """Else the timer would end a feeding that somebody starts on the phone later."""
    await coordinator.async_set_mode(2)
    freezer.tick(29)
    coordinator.client._process_push(telemetry(5))
    assert coordinator.attrs["_feeding_until"]  # just started: this can be a report from before it
    freezer.tick(2)
    coordinator.client._process_push(telemetry(5))
    assert coordinator.attrs["_feeding_until"] == 0
    # Sent through the cloud: no report is needed
    coordinator.client._process_push(MODE_1)
    await coordinator.async_set_mode(2)
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 2}}
    await coordinator.async_set_mode(4)
    assert coordinator.attrs["_feeding_until"] == 0


async def test_feeding_ends_after_the_clock_was_set_back(hass, freezer, coordinator, lan):
    await coordinator.async_set_mode(2)
    freezer.tick(timedelta(hours=-1))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=2))  # the timer does not follow the clock
    await hass.async_block_till_done(wait_background_tasks=True)
    assert lan.await_count == 1
    freezer.tick(timedelta(hours=1))
    await _pass(hass, freezer, 16 * 60)
    assert lan.await_args_list[1:] == [call({"Mode": 4})]


async def test_feeding_found_after_a_failed_connection_belongs_to_somebody_else(coordinator, lan):
    """Nothing was sent, so it cannot have been started here."""
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 2}}
    with pytest.raises(HomeAssistantError, match="paused for feeding"):
        await coordinator.async_set_mode(2)
    coordinator.cloud.async_set_mode.assert_not_awaited()
    assert not coordinator.attrs.get("_feeding_until")


@pytest.mark.parametrize("arrived", [True, False])
async def test_feeding_whose_answer_got_lost(coordinator, lan, arrived):
    coordinator.client.write_sent = True
    lan.errors = [DOWN]
    coordinator.cloud.async_get_device_status.return_value = {"attr": {"Mode": 2 if arrived else 1}}
    coordinator.cloud.async_set_mode.side_effect = GizwitsCloudError("no answer.")
    if arrived:
        await coordinator.async_set_mode(2)
        coordinator.cloud.async_set_mode.assert_not_awaited()
        assert coordinator.attrs["Mode"] == 2 and coordinator._cancel_follow_up
    else:
        with pytest.raises(HomeAssistantError, match="^no answer. The pumps may pause all the same"):
            await coordinator.async_set_mode(2)
    assert bool(coordinator.attrs.get("_feeding_until")) == arrived


def test_only_a_feeding_is_ended():
    # Its own timer, not that of an earlier one
    assert _end_feeding({"_feeding_until": dt_util.utcnow().timestamp() + 300, "Mode": 2}) is None
    later = {"_feeding_until": 1}
    assert _end_feeding({**later, "Mode": 2}) == {"Mode": 4, "_feeding_until": 0}
    assert _end_feeding({**later, "Mode": 3}) is _end_feeding(later) is _end_feeding({"Mode": 2}) is None

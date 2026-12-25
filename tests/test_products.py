"""The generic layer: real coordinator and real entities with a made-up product."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import time, timedelta
from unittest.mock import ANY, AsyncMock, call, patch

import pytest
import voluptuous as vol

from homeassistant.components.number import NumberMode
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.maxspect.cloud import GizwitsCloudAuthError, GizwitsCloudError
from custom_components.maxspect.config_flow import MaxspectConfigFlow
from custom_components.maxspect.const import (
    CONF_CLOUD_DID, CONF_CLOUD_PRODUCT_KEY, DEVICE_TYPE_GYRE, DEVICE_TYPE_LED_6CH, DEVICE_TYPE_LED_E8, DOMAIN,
    GYRE_PRODUCT_KEYS,
)
from custom_components.maxspect.coordinator import MaxspectCoordinator
from custom_components.maxspect.devices.base import (
    Action, BinarySensor, Button, Light, Number, Product, Select, Sensor, Switch, Time, refuse,
)
from custom_components.maxspect.devices.values import decode, encode

from .conftest import GYRE_CONFIG_DATA, setup_integration

E8_KEY = "53a6a71bb6164ee1a0c230b01d20c03e"
DID = "test-did-001"
MODES = ("manual", "auto", "shutDown")
POWER = "switch.maxspect_lamp_light"


def _set_mode(attrs, option):
    if attrs.get("MODE") == 2:
        refuse("The lamp is off. Turn it on first.")
    return {"MODE": MODES.index(option)}


def _set_moon(attrs, value):
    red, green, blue = value.get("rgb", tuple(attrs["RGB"][1:]))
    return {"RGB": bytes([value["on"], red, green, blue])}


PRODUCT = Product(
    blobs={"RGB": 4, "auto": 6, "time": 7},
    bools=frozenset({"pump"}),
    floats=frozenset({"temp"}),
    texts=frozenset({"label"}),
    momentary=frozenset({"toggle"}),
    enums={"MODE": MODES},
    is_on=lambda attrs: None if "MODE" not in attrs else attrs["MODE"] != 2,
    power=lambda attrs, on: {"MODE": attrs.get("_last_mode", 0) if on else 2},
    remember=lambda attrs: {"_last_mode": attrs["MODE"]} if attrs.get("MODE") in (0, 1) else {},
    info=lambda attrs: {"serial_number": attrs.get("label", ""), "sw_version": "1.2"},
    poll=lambda attrs: {"auto": b"\1"} if attrs.get("MODE") == 1 else None,
    follow_up=lambda attrs, sent: (
        10, lambda now: {"channel_1": 0} if now["channel_1"] else None
    ) if sent.get("channel_1") else None,
    entities=(
        Switch(key="pump", name="Pump", read=lambda a: a.get("pump"), write=lambda a, on: {"pump": on}),
        Number(
            key="level", name="Level", native_min_value=0, native_max_value=100, native_step=1,
            mode=NumberMode.SLIDER, read=lambda a: a.get("channel_1"),
            write=lambda a, value: {"channel_1": value}, usable=lambda a: a.get("pump") is not False,
        ),
        Select(
            key="mode_select", name="Mode", options=list(MODES),
            read=lambda a: MODES[a["MODE"]] if "MODE" in a else None, write=_set_mode,
        ),
        Button(key="demo", name="Demo", write=lambda a, _: [{"channel_1": 5}, {"MODE": 1, "_demo": 3}]),
        Time(
            key="start", name="Start", read=lambda a: time(*a["auto"][:2]) if "auto" in a else None,
            write=lambda a, value: {"auto": bytes([value.hour, value.minute]) + a["auto"][2:]},
        ),
        Light(
            key="moon", name="Moon", rgb=True, effects=("slow", "fast"), write=_set_moon,
            read=lambda a: {"on": bool(a["RGB"][0]), "rgb": tuple(a["RGB"][1:]), "brightness": 255}
            if "RGB" in a else {},
        ),
        Sensor(key="temperature_1", name="Water", read=lambda a: a.get("temp"), extra=lambda a: {"x": 1}),
        BinarySensor(key="wet", name="Wet", read=lambda a: a.get("wet")),
        Sensor(key="gone", name="Gone", exists=lambda a: False),
    ),
    actions={
        "set_level": Action(
            schema=vol.Schema({vol.Required("level"): vol.All(int, vol.Range(0, 100))}),
            build=lambda attrs, data: {"channel_1": data["level"]},
        )
    },
)

REPORT = {
    "MODE": "manual", "pump": 1, "temp": 25.5, "channel_1": 40, "RGB": "01ff8000",
    "auto": "081e00aabbcc", "label": "SN1", "password": "secret-pass",
}


@pytest.fixture
def product() -> Product:
    return PRODUCT


@pytest.fixture(autouse=True)
def _registered(product):
    with patch.dict("custom_components.maxspect.coordinator.PRODUCTS", {DEVICE_TYPE_LED_E8: product}):
        yield


@pytest.fixture
def reauth():
    # Newer Home Assistant starts a reauth only when the flow has the step.
    with (
        patch.object(MaxspectConfigFlow, "async_step_reauth", create=True),
        patch.object(ConfigEntry, "_async_init_reauth") as started,
    ):
        yield started


@pytest.fixture
def cloud(mock_gizwits_cloud) -> AsyncMock:
    mock_gizwits_cloud.async_get_device_status.return_value = {"attr": dict(REPORT)}
    return mock_gizwits_cloud


@pytest.fixture(autouse=True)
def lan():
    with patch(
        "custom_components.maxspect.api.MaxspectClient.async_connect", side_effect=AssertionError
    ) as connect:
        yield connect


def _entry(**options) -> MockConfigEntry:
    """A cloud-only entry: no host, the device id is the unique id."""
    data = {key: value for key, value in GYRE_CONFIG_DATA.items() if key not in ("host", "port")}
    data |= {CONF_CLOUD_PRODUCT_KEY: E8_KEY, "cloud_device_name": "Lamp"}
    return MockConfigEntry(domain=DOMAIN, data=data, options=options, unique_id=DID, title="Lamp")


async def _setup(hass, **options) -> MaxspectCoordinator:
    entry = await setup_integration(hass, _entry(**options))
    assert entry.state is ConfigEntryState.LOADED
    return entry.runtime_data


async def _poll(hass, coordinator, cloud, **changes) -> None:
    cloud.async_get_device_status.return_value = {"attr": REPORT | changes}
    await coordinator.async_refresh()
    await hass.async_block_till_done()


def _device(hass, coordinator) -> dr.DeviceEntry:
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), coordinator.config_entry.entry_id)
    return device


def _sent(cloud) -> list[dict]:
    return [args.args[0] for args in cloud.async_set_attrs.await_args_list]


# -- values --------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "raw", "value"),
    [
        ("RGB", "01FF8000", b"\x01\xff\x80\x00"),
        ("RGB", "01ff80", None),
        ("RGB", "01ff800000", None),
        ("RGB", "zz", None),
        ("RGB", 5, None),
        ("pump", 1, True), ("pump", "0", False), ("pump", "True", True), ("pump", False, False),
        ("pump", 2, None),
        ("MODE", "auto", 1), ("MODE", 2, 2), ("MODE", "1", 1), ("MODE", 3, None),
        ("MODE", -1, None), ("MODE", "party", None),
        ("temp", 25.5, 25.5), ("temp", "24", 24.0), ("temp", "nan", None),
        ("label", "SN1", "SN1"), ("label", 5, None),
        ("channel_1", 40, 40), ("channel_1", "40", 40), ("channel_1", 40.0, 40),
        ("channel_1", 40.5, None), ("channel_1", "x", None), ("channel_1", None, None),
        ("channel_1", 10**400, None), ("channel_1", [], None),
        ("password", "p", None), ("Password", "p", None),
    ],
)
def test_decode(name, raw, value) -> None:
    decoded = decode(PRODUCT, {name: raw})
    assert decoded == ({} if value is None else {name: value})
    assert type(decoded.get(name)) is type(value)


def test_encode() -> None:
    wire = encode(PRODUCT, {
        "RGB": b"\1\2", "pump": 0, "MODE": 1, "temp": 25.5, "channel_1": 40.0, "_last_mode": 1,
    })
    assert wire == {"RGB": "01020000", "pump": False, "MODE": "auto", "temp": 25.5, "channel_1": 40}
    assert type(wire["channel_1"]) is int and type(wire["pump"]) is bool


@pytest.mark.parametrize(
    "changes",
    [
        {"RGB": b"12345"}, {"RGB": "01020304"}, {"RGB": 4}, {"MODE": 3}, {"MODE": -1}, {"MODE": "auto"},
        {"channel_1": 1.5}, {"channel_1": None}, {"channel_1": "5"}, {"label": "x"}, {"password": "x"},
    ],
)
def test_encode_refuses(changes) -> None:
    with pytest.raises(ServiceValidationError):
        encode(PRODUCT, changes)


# -- setup and entities ----------------------------------------------------


async def test_every_kind_of_entity(hass, cloud, lan) -> None:
    coordinator = await _setup(hass)
    lan.assert_not_called()

    states = {
        entry.unique_id: hass.states.get(entry.entity_id).state
        for entry in er.async_entries_for_config_entry(er.async_get(hass), coordinator.config_entry.entry_id)
    }
    assert states == {
        f"{DID}_power": "on", f"{DID}_pump": "on", f"{DID}_level": "40", f"{DID}_mode_select": "manual",
        f"{DID}_demo": "unknown", f"{DID}_start": "08:30:00", f"{DID}_moon": "on",
        f"{DID}_temperature_1": "25.5", f"{DID}_wet": "unknown",
    }
    assert hass.states.get("sensor.maxspect_lamp_water").attributes["x"] == 1
    moon = hass.states.get("light.maxspect_lamp_moon").attributes
    assert moon["rgb_color"] == (255, 128, 0) and moon["effect_list"] == ["slow", "fast"]
    device = _device(hass, coordinator)
    assert device.identifiers == {(DOMAIN, DID)}
    assert (device.name, device.serial_number, device.sw_version) == ("Maxspect Lamp", "SN1", "1.2")


@pytest.mark.parametrize(
    ("domain", "service", "entity", "data", "wire"),
    [
        ("switch", "turn_off", "switch.maxspect_lamp_pump", {}, {"pump": False}),
        ("switch", "turn_off", POWER, {}, {"MODE": "shutDown"}),
        ("number", "set_value", "number.maxspect_lamp_level", {"value": 7}, {"channel_1": 7}),
        ("select", "select_option", "select.maxspect_lamp_mode", {"option": "auto"}, {"MODE": "auto"}),
        ("time", "set_value", "time.maxspect_lamp_start", {"time": "09:05:00"}, {"auto": "090500aabbcc"}),
        ("light", "turn_on", "light.maxspect_lamp_moon", {"rgb_color": [1, 2, 3]}, {"RGB": "01010203"}),
        ("light", "turn_off", "light.maxspect_lamp_moon", {}, {"RGB": "00ff8000"}),
        (DOMAIN, "set_level", POWER, {"level": 9}, {"channel_1": 9}),
    ],
)
async def test_controls(hass, cloud, domain, service, entity, data, wire) -> None:
    await _setup(hass)
    await hass.services.async_call(domain, service, {"entity_id": entity, **data}, blocking=True)
    cloud.async_set_attrs.assert_awaited_once_with(wire, did=DID)


@pytest.mark.parametrize(("on", "changes"), [
    (True, {}), (False, {"pump": 0, "RGB": "00ff8000"}), (False, {"MODE": "shutDown"}),
])
async def test_turning_off_what_is_off_is_no_error(hass, cloud, on, changes) -> None:
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud, **changes)
    with patch.object(coordinator, "async_write", side_effect=ServiceValidationError("Not in this mode.")) as write:
        for entity in ("switch.maxspect_lamp_pump", "light.maxspect_lamp_moon"):
            turn_off = hass.services.async_call(entity.split(".")[0], "turn_off", {"entity_id": entity}, blocking=True)
            if on:
                with pytest.raises(ServiceValidationError, match="Not in this mode"):
                    await turn_off
            else:
                await turn_off
    assert write.await_count == 2


async def test_action_errors(hass, cloud) -> None:
    coordinator = await _setup(hass)
    for entity, data in ((POWER, {"level": 101}), (POWER, {}), ("switch.maxspect_lamp_pump", {"level": 5})):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(DOMAIN, "set_level", {"entity_id": entity, **data}, blocking=True)
    cloud.async_set_attrs.assert_not_awaited()

    device = _device(hass, coordinator)
    await hass.services.async_call(DOMAIN, "set_level", {"device_id": device.id, "level": 5}, blocking=True)
    assert _sent(cloud) == [{"channel_1": 5}]

    with (
        patch.object(coordinator, "product", Product(entities=(), is_on=PRODUCT.is_on, power=PRODUCT.power)),
        pytest.raises(ServiceValidationError, match="does not have the action"),
    ):
        await hass.services.async_call(DOMAIN, "set_level", {"entity_id": POWER, "level": 5}, blocking=True)


async def test_usable_missing_and_offline(hass, cloud) -> None:
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud, pump=0, RGB="01", temp="?")
    assert hass.states.get("number.maxspect_lamp_level").state == "unavailable"
    assert hass.states.get("light.maxspect_lamp_moon").state == "unknown"
    assert hass.states.get("sensor.maxspect_lamp_water").state == "unknown"

    cloud.async_is_online.return_value = False
    await _poll(hass, coordinator, cloud)
    assert hass.states.get(POWER).state == "unavailable"
    assert hass.states.get("sensor.maxspect_lamp_water").state == "unavailable"

    cloud.async_is_online.side_effect = GizwitsCloudError("busy")
    await _poll(hass, coordinator, cloud)
    # Not known counts as online: this one call may keep failing.
    assert coordinator.last_update_success and hass.states.get(POWER).state == "on"

    cloud.async_is_online.side_effect = None
    for online, state in ((False, "unavailable"), (None, "on")):
        cloud.async_is_online.return_value = online
        await _poll(hass, coordinator, cloud)
        assert hass.states.get(POWER).state == state


@pytest.mark.parametrize("product", [replace(PRODUCT, entities=(
    *PRODUCT.entities, Switch(
        key="extra", name="Extra", read=lambda a: False, write=lambda a, on: {"pump": on},
        exists=lambda a: a.get("label") != "SN2",
    ),
))])
async def test_what_the_lamp_reports_only_later(hass, cloud, product) -> None:
    """The first answer of the cloud can lack the model, the serial number and the firmware."""
    cloud.async_get_device_status.return_value = {"attr": {"MODE": "manual", "pump": 1}}
    coordinator = await _setup(hass)
    assert not _device(hass, coordinator).serial_number
    assert hass.states.get("switch.maxspect_lamp_extra").state == "off"
    await _poll(hass, coordinator, cloud, label="SN2")
    assert _device(hass, coordinator).serial_number == "SN2"
    assert hass.states.get("switch.maxspect_lamp_extra").state == "unavailable"
    entity = hass.data["entity_components"]["switch"].get_entity("switch.maxspect_lamp_extra")
    with pytest.raises(HomeAssistantError, match="does not have it"):
        await entity.async_turn_on()
    assert _sent(cloud) == []


@pytest.mark.parametrize(
    ("mac", "connections"), [("A0B1C2D3E4F5", {("mac", "a0:b1:c2:d3:e4:f5")}), ("", set()), ("lamp", set())]
)
async def test_mac_address_from_the_account(hass, cloud, mac, connections) -> None:
    entry = _entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "cloud_mac": mac})
    await hass.config_entries.async_setup(entry.entry_id)
    assert _device(hass, entry.runtime_data).connections == connections


async def test_password_and_values_stay_out_of_state_and_logs(hass, cloud, caplog) -> None:
    caplog.set_level("DEBUG", logger="custom_components.maxspect")
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda attrs: {"RGB": b"\xde\xad\xbe\xef"})
    assert "password" not in coordinator.attrs
    assert "password" not in coordinator.data.generic_attrs
    logged = "".join(r.getMessage() for r in caplog.records if r.name.startswith("custom_components.maxspect"))
    for text in ("secret-pass", "deadbeef", "081e00aabbcc", "test@example.com"):
        assert text not in logged


# -- write path --------------------------------------------------------------


async def test_two_writes_at_once_keep_both_changes(hass, cloud) -> None:
    coordinator = await _setup(hass)

    async def _slow(attrs, did):
        await asyncio.sleep(0)

    cloud.async_set_attrs.side_effect = _slow
    await asyncio.gather(
        coordinator.async_write(lambda a: {"RGB": bytes([0]) + a["RGB"][1:]}),
        coordinator.async_write(lambda a: {"RGB": a["RGB"][:3] + bytes([9])}),
    )
    assert _sent(cloud) == [{"RGB": "00ff8000"}, {"RGB": "00ff8009"}]


async def test_hold_and_release(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"MODE": 2, "pump": False})
    assert hass.states.get(POWER).state == "off"

    await _poll(hass, coordinator, cloud, pump=0)
    assert coordinator.attrs["MODE"] == 2  # disagrees: still held
    await _poll(hass, coordinator, cloud, pump=1)
    assert coordinator.attrs["pump"] is True  # agreed once, so the hold is over

    freezer.tick(21)
    await _poll(hass, coordinator, cloud)
    assert coordinator.attrs["MODE"] == 0


async def test_late_report_of_the_old_value_does_not_come_back(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"MODE": 1, "channel_1": 5})
    freezer.tick(3)
    await _poll(hass, coordinator, cloud, temp=20.5)  # the cloud still has the old mode and level
    assert coordinator.attrs["temp"] == 20.5
    freezer.tick(21)
    await coordinator.async_write(lambda a: {"MODE": a["MODE"], "channel_1": a["channel_1"], "pump": False})
    assert _sent(cloud)[-1] == {"MODE": "auto", "channel_1": 5, "pump": False}
    # What the lamp reports after the hold counts, for example a level it changed itself.
    freezer.tick(21)
    await _poll(hass, coordinator, cloud, channel_1=7)
    assert (coordinator.attrs["MODE"], coordinator.attrs["channel_1"]) == (0, 7)


async def test_a_press_is_not_held(hass, cloud) -> None:
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud, toggle=0)
    for _ in range(2):
        await coordinator.async_write(lambda a: {"toggle": 1 - a["toggle"]})
    assert _sent(cloud) == [{"toggle": 1}, {"toggle": 1}]
    assert coordinator.attrs["toggle"] == 0


async def test_list_is_sent_in_order(hass, cloud) -> None:
    coordinator = await _setup(hass)
    await hass.services.async_call("button", "press", {"entity_id": "button.maxspect_lamp_demo"}, blocking=True)
    assert cloud.async_set_attrs.await_args_list == [
        call({"channel_1": 5}, did=DID), call({"MODE": "auto"}, did=DID),
    ]
    assert coordinator.attrs["_demo"] == 3


async def test_error_in_the_second_call(hass, cloud) -> None:
    coordinator = await _setup(hass)
    cloud.async_set_attrs.side_effect = [None, GizwitsCloudError("The device is offline.")]
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_write(lambda a: [{"channel_1": 5}, {"MODE": 1, "_demo": 3}, {"pump": False}])
    assert len(_sent(cloud)) == 2
    assert hass.states.get("number.maxspect_lamp_level").state == "5"
    assert (coordinator.attrs["MODE"], coordinator.attrs["pump"]) == (0, True)
    assert "_demo" not in coordinator.attrs

    # A bad value anywhere stops the whole list before the first call.
    cloud.async_set_attrs.reset_mock(side_effect=True)
    with pytest.raises(ServiceValidationError):
        await coordinator.async_write(lambda a: [{"channel_1": 6}, {"RGB": b"12345"}])
    cloud.async_set_attrs.assert_not_awaited()


async def test_refusal_sends_nothing(hass, cloud) -> None:
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud, MODE="shutDown")
    with pytest.raises(ServiceValidationError, match="The lamp is off"):
        await hass.services.async_call(
            "select", "select_option", {"entity_id": "select.maxspect_lamp_mode", "option": "auto"}, blocking=True
        )
    cloud.async_set_attrs.assert_not_awaited()


async def test_memory_survives_a_restart(hass, cloud, hass_storage) -> None:
    coordinator = await _setup(hass, edition="blue")
    await coordinator.async_write(lambda a: {"_days": 14})
    cloud.async_set_attrs.assert_not_awaited()
    await _poll(hass, coordinator, cloud, MODE="auto")
    await _poll(hass, coordinator, cloud, MODE="shutDown")
    await hass.config_entries.async_reload(coordinator.config_entry.entry_id)
    await hass.async_block_till_done()

    restarted = coordinator.config_entry.runtime_data
    assert restarted is not coordinator
    assert {k: v for k, v in restarted.attrs.items() if k.startswith("_")} == {
        "_days": 14, "_last_mode": 1, "_edition": "blue", "_held": [],
    }
    await hass.services.async_call("switch", "turn_on", {"entity_id": POWER}, blocking=True)
    assert _sent(cloud)[-1] == {"MODE": "auto"}


async def test_old_store_file_is_readable(hass, cloud, hass_storage) -> None:
    entry = _entry()
    key = f"maxspect_program_{entry.entry_id}"
    hass_storage[key] = {"version": 1, "key": key, "data": {"settings": {}, "received": {}}}
    await setup_integration(hass, entry)
    assert entry.state is ConfigEntryState.LOADED


# -- follow-up -----------------------------------------------------------------


async def _after(hass, freezer, seconds) -> None:
    freezer.tick(seconds)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_follow_up_runs_and_is_replaced(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"channel_1": 5})
    await _after(hass, freezer, 6)
    await coordinator.async_write(lambda a: {"channel_1": 6})
    await _after(hass, freezer, 6)
    assert _sent(cloud) == [{"channel_1": 5}, {"channel_1": 6}]
    await _after(hass, freezer, 6)
    assert _sent(cloud)[2:] == [{"channel_1": 0}]


async def test_follow_up_also_after_an_error_in_a_later_call(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    cloud.async_set_attrs.side_effect = [None, GizwitsCloudError("busy"), None]
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_write(lambda a: [{"channel_1": 5}, {"pump": False}])
    await _after(hass, freezer, 11)
    assert _sent(cloud)[2:] == [{"channel_1": 0}]


async def test_follow_up_error_is_logged(hass, cloud, freezer, caplog) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"channel_1": 5})
    cloud.async_set_attrs.side_effect = GizwitsCloudError("The device is offline.")
    await _after(hass, freezer, 11)
    assert "The device is offline." in caplog.text


async def test_follow_up_is_cancelled_at_unload(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"channel_1": 5})
    await hass.config_entries.async_unload(coordinator.config_entry.entry_id)
    await _after(hass, freezer, 11)
    assert _sent(cloud) == [{"channel_1": 5}]


async def test_unload_cleans_up_when_the_store_fails(hass, cloud, freezer) -> None:
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"channel_1": 5})
    with (
        patch.object(coordinator._program_store, "async_save", side_effect=TypeError),
        patch.object(coordinator.client, "async_disconnect") as disconnect,
        pytest.raises(TypeError),
    ):
        await coordinator.async_shutdown()
    disconnect.assert_awaited_once()
    await _after(hass, freezer, 11)
    assert _sent(cloud) == [{"channel_1": 5}]


async def test_writes_during_unload(hass, cloud) -> None:
    """One on its way ends, and what it remembers is stored. One that waits behind it is not sent."""
    coordinator = await _setup(hass)
    arrived = asyncio.Event()

    async def _slow(*args, **kwargs):
        await arrived.wait()

    cloud.async_set_attrs.side_effect = _slow
    first = hass.async_create_task(coordinator.async_write(lambda a: {"channel_1": 5, "_days": 3}))
    second = hass.async_create_task(coordinator.async_write(lambda a: [{"_days": 4}, {"MODE": 1}]))
    for _ in range(20):
        await asyncio.sleep(0)
    store = coordinator._program_store
    with patch.object(store, "async_delay_save") as later, patch.object(store, "async_save") as save:
        unload = hass.async_create_task(coordinator.async_shutdown())
        await asyncio.sleep(0)
        arrived.set()
        await first
        with pytest.raises(HomeAssistantError, match="reloaded"):
            await second
        await unload
    later.assert_not_called()
    assert save.await_args.args[0]["memory"]["_days"] == 3
    assert _sent(cloud) == [{"channel_1": 5}]


@pytest.mark.parametrize("answer", [None, GizwitsCloudError("The answer got lost")])
async def test_no_poll_request_while_a_write_is_on_its_way(hass, cloud, answer) -> None:
    coordinator = await _setup(hass)
    arrived = asyncio.Event()

    async def _slow(*args, **kwargs):
        await arrived.wait()
        if answer:
            raise answer

    cloud.async_set_attrs.side_effect = _slow
    write = hass.async_create_task(coordinator.async_set_power(False))
    cloud.async_get_device_status.return_value = {"attr": REPORT | {"MODE": "auto"}}
    poll = hass.async_create_task(coordinator.async_refresh())
    for _ in range(20):
        await asyncio.sleep(0)
    assert coordinator.client.state.generic_attrs["MODE"] == "auto" and not write.done()
    arrived.set()
    await asyncio.gather(write, poll, return_exceptions=True)
    assert _sent(cloud) == [{"MODE": "shutDown"}]


async def test_no_poll_request_after_unload(hass, cloud) -> None:
    coordinator = await _setup(hass)

    async def _status(*args, **kwargs):
        await coordinator.async_shutdown()
        return {"attr": REPORT | {"MODE": 1}}

    cloud.async_get_device_status = AsyncMock(side_effect=_status)
    await coordinator.async_refresh()
    assert _sent(cloud) == []


async def test_product_knows_that_polling_is_off(hass, cloud) -> None:
    coordinator = await _setup(hass)
    assert "_polling_off" not in coordinator.attrs
    hass.config_entries.async_update_entry(coordinator.config_entry, pref_disable_polling=True)
    coordinator.async_update_listeners()
    assert coordinator.attrs["_polling_off"] is True


@pytest.mark.parametrize("product", [replace(
    PRODUCT, clock=lambda now: {"time": b"\1"}, poll=lambda attrs: {"MODE": 0} if attrs["MODE"] == 1 else None,
)])
async def test_no_poll_request_after_a_write_that_waited_behind_the_clock(hass, cloud, product) -> None:
    """The write arrives, its answer gets lost, and the poll still has the values from before."""
    coordinator = await _setup(hass)
    cloud.async_set_attrs.reset_mock()
    coordinator._clock_due = None
    writes = []

    async def _send(attrs, did):
        if "time" in attrs:
            writes.append(hass.async_create_task(coordinator.async_set_power(False)))
            await asyncio.sleep(0)
        elif attrs["MODE"] == "shutDown":
            raise GizwitsCloudError("The answer got lost")

    cloud.async_set_attrs.side_effect = _send
    await _poll(hass, coordinator, cloud, MODE="auto")
    with pytest.raises(GizwitsCloudError):
        await writes[0]
    assert [list(sent) for sent in _sent(cloud)] == [["time"], ["MODE"]]
    # The next poll decides on what the lamp reports then.
    cloud.async_set_attrs.side_effect = None
    await _poll(hass, coordinator, cloud, MODE="auto")
    assert _sent(cloud)[-1] == {"MODE": "manual"}


async def test_lamp_without_a_name_is_called_after_its_model(hass, cloud) -> None:
    entry = _entry()
    entry = MockConfigEntry(domain=DOMAIN, data={**entry.data, "cloud_device_name": ""}, unique_id=DID)
    await setup_integration(hass, entry)
    assert _device(hass, entry.runtime_data).name == "Maxspect LED E8"


async def test_newer_report_ends_the_hold(hass, cloud, freezer) -> None:
    """One value holds several settings: what somebody else changed in it counts, also just after a write."""
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"RGB": b"\1\2\3\4"})
    await coordinator.async_write(lambda a: [{"RGB": b"\1\2\3\5"}, {"RGB": b"\1\2\3\6"}])
    for older in (REPORT["RGB"], "01020304", "01020305", "bad"):
        await _poll(hass, coordinator, cloud, RGB=older)
        assert coordinator.attrs["RGB"] == b"\1\2\3\6"
    await _poll(hass, coordinator, cloud, RGB="00020306")
    assert coordinator.attrs["RGB"] == b"\0\2\3\6" and not coordinator._held
    # Time alone brings no newer value: the sensors are still from before the write
    await coordinator.async_write(lambda a: {"RGB": b"\1\2\3\4"})
    freezer.tick(25)
    coordinator.async_update_listeners()
    assert coordinator.attrs["_held"] == ["RGB"]
    await _poll(hass, coordinator, cloud, RGB="00020306")
    assert coordinator.attrs["RGB"] == b"\0\2\3\6" and not coordinator._held
    # Without a value from before the write there is no telling whether a report is from before it
    coordinator.client.state.generic_attrs.pop("channel_1")
    await coordinator.async_write(lambda a: {"channel_1": 70})
    await _poll(hass, coordinator, cloud)
    assert coordinator.attrs["channel_1"] == 70


@pytest.mark.parametrize(
    ("kind", "code", "stored"),
    [(GizwitsCloudError, 9042, None), (GizwitsCloudAuthError, None, None), (GizwitsCloudError, None, 7)],
)
async def test_refused_step_leaves_nothing_behind(hass, cloud, reauth, kind, code, stored) -> None:
    """What was stored for it before stays only when it can have arrived all the same."""
    coordinator = await _setup(hass)
    await coordinator.async_write(lambda a: {"_days": 14})
    cloud.async_set_attrs.side_effect = error = kind("no")
    error.code = code
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_write(lambda a: [{"_until": 7}, {"_days": 3}, {"MODE": 1}])
    assert coordinator.attrs.get("_until") == coordinator._memory.get("_until") == stored
    assert coordinator.attrs["_days"] == (3 if stored else 14)

    # What belongs to a step that was sent stays
    cloud.async_set_attrs.side_effect = [None, error]
    with pytest.raises(GizwitsCloudError):
        await coordinator.async_write(lambda a: [{"_until": 8}, {"channel_1": 1}, {"MODE": 1}])
    assert coordinator.attrs["_until"] == 8


@pytest.mark.parametrize("product", [replace(
    PRODUCT, poll=lambda attrs: None if "MODE" in attrs["_held"] else {"_seen": attrs["MODE"]},
)])
async def test_poll_can_remember_what_was_reported(hass, cloud, product) -> None:
    coordinator = await _setup(hass)
    assert coordinator.attrs["_seen"] == 0
    await coordinator.async_write(lambda a: {"MODE": 1})
    await _poll(hass, coordinator, cloud)
    assert coordinator.attrs["_seen"] == 0 and coordinator.attrs["_held"] == ["MODE"]
    await _poll(hass, coordinator, cloud, MODE="auto")
    assert coordinator.attrs["_seen"] == coordinator._memory["_seen"] == 1
    assert _sent(cloud) == [{"MODE": "auto"}]


@pytest.mark.parametrize("product", [replace(PRODUCT, poll=lambda a: {"_told": list(a["_reported"])})])
async def test_poll_knows_what_this_answer_held(hass, cloud, product) -> None:
    coordinator = await _setup(hass)
    cloud.async_get_device_status.return_value = {"attr": {"temp": 24}}
    await coordinator.async_refresh()
    assert coordinator.attrs["_told"] == ["temp"] and coordinator.attrs["MODE"] == 0


@pytest.mark.parametrize(("key", "products"), [(E8_KEY, {E8_KEY}), ("", GYRE_PRODUCT_KEYS)])
async def test_missing_device_id_is_looked_up_by_product(hass, cloud, key, products) -> None:
    data = {**_entry().data, CONF_CLOUD_DID: "", CONF_CLOUD_PRODUCT_KEY: key}
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    await MaxspectCoordinator(hass, entry).async_cloud_login()
    cloud.async_discover_device.assert_awaited_once_with(products)


async def test_poll_reads_the_values_last(hass, cloud) -> None:
    coordinator = await _setup(hass)
    cloud.reset_mock()
    await coordinator.async_refresh()
    assert [name for name, *_ in cloud.mock_calls] == ["async_is_online", "async_get_device_status"]


async def test_poll_request_is_sent_but_not_shown(hass, cloud) -> None:
    coordinator = await _setup(hass)
    cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    await _poll(hass, coordinator, cloud, MODE="auto")
    assert _sent(cloud) == [{"auto": "010000000000"}]
    assert coordinator.last_update_success
    assert hass.states.get("time.maxspect_lamp_start").state == "08:30:00"


@pytest.mark.parametrize("product", [replace(
    PRODUCT, poll=lambda a: [{"_first": 1}, {"auto": b"\1", "_with": 1}, {"_after": 1}] if a["MODE"] == 1 else None,
)])
async def test_poll_can_remember_something_before_it_asks(hass, cloud, product) -> None:
    """What stands before a request is kept also when the request fails, what stands with or after it is not."""
    coordinator = await _setup(hass)
    kept = lambda: coordinator._memory.keys() & {"_first", "_with", "_after"}  # noqa: E731
    cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    await _poll(hass, coordinator, cloud, MODE="auto")
    assert _sent(cloud) == [{"auto": "010000000000"}]
    assert kept() == {"_first"}
    cloud.async_set_attrs.side_effect = None
    await _poll(hass, coordinator, cloud, MODE="auto")
    assert kept() == {"_first", "_with", "_after"}


@pytest.mark.parametrize("product", [replace(PRODUCT, entities=(
    Light(key="lamp", name="Lamp", read=lambda a: {"on": True}, write=lambda a, value: {"pump": value["on"]}),
))])
async def test_plain_light_has_no_brightness(hass, cloud) -> None:
    await _setup(hass)
    assert hass.states.get("light.maxspect_lamp_lamp").attributes["supported_color_modes"] == ["onoff"]


# -- errors ----------------------------------------------------------------------


async def test_cloud_error_at_setup_retries(hass, cloud) -> None:
    cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    entry = await setup_integration(hass, _entry())
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_wrong_login_at_setup(hass, cloud, reauth) -> None:
    cloud.async_login.side_effect = GizwitsCloudAuthError("wrong password")
    entry = await setup_integration(hass, _entry())
    assert entry.state is ConfigEntryState.SETUP_ERROR
    reauth.assert_called_once()


async def test_waiting_calls_send_a_wrong_password_once(hass, cloud) -> None:
    async def _refuse():
        await asyncio.sleep(0)
        raise GizwitsCloudAuthError("wrong password")

    cloud.async_login.side_effect = _refuse
    entry = _entry()
    entry.add_to_hass(hass)
    coordinator = MaxspectCoordinator(hass, entry)
    errors = await asyncio.gather(*(coordinator._ensure_cloud_ready() for _ in range(3)), return_exceptions=True)
    assert [type(error) for error in errors] == [GizwitsCloudAuthError] * 3
    assert cloud.async_login.await_count == 1
    with pytest.raises(GizwitsCloudAuthError):  # a later call may try again
        await coordinator._ensure_cloud_ready()
    assert cloud.async_login.await_count == 2


async def test_errors_in_the_poll(hass, cloud, reauth) -> None:
    coordinator = await _setup(hass)
    cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    await coordinator.async_refresh()
    assert hass.states.get(POWER).state == "unavailable"
    reauth.assert_not_called()

    cloud.async_get_device_status.side_effect = GizwitsCloudAuthError("wrong password")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    reauth.assert_called_once()


async def test_wrong_login_in_a_user_action(hass, cloud, reauth) -> None:
    coordinator = await _setup(hass)
    cloud.async_set_attrs.side_effect = GizwitsCloudAuthError("wrong password")
    with pytest.raises(GizwitsCloudAuthError):
        await coordinator.async_set_power(False)
    reauth.assert_called_once()
    assert hass.states.get(POWER).state == "on"


# -- clock -------------------------------------------------------------------------

CLOCK_PRODUCT = Product(
    entities=(), is_on=PRODUCT.is_on, power=PRODUCT.power, blobs=PRODUCT.blobs, enums=PRODUCT.enums,
    clock=lambda now: {"time": bytes([1, now.year % 100, now.month, now.day, now.hour, now.minute, now.second])},
)


@pytest.mark.parametrize("product", [CLOCK_PRODUCT])
async def test_clock_sync_times(hass, cloud, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/Helsinki")
    freezer.move_to("2026-10-23 09:00:00+00:00")
    coordinator = await _setup(hass)
    assert _sent(cloud) == [{"time": "011a0a170c0000"}]  # 12:00 in Helsinki
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 1

    freezer.tick(timedelta(days=1))
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 2

    # Summer time ends on 25 October at 01:00 UTC, within the day.
    freezer.move_to("2026-10-25 01:00:00+00:00")
    await _poll(hass, coordinator, cloud)
    assert _sent(cloud)[2:] == [{"time": "011a0a19030000"}]

    cloud.async_is_online.return_value = False
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 3
    cloud.async_is_online.return_value = True
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 4


@pytest.mark.parametrize("product", [CLOCK_PRODUCT])
async def test_clock_is_sent_again_after_the_clock_of_home_assistant_was_set(hass, cloud) -> None:
    """The first poll can come before Home Assistant has the right time."""
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 1
    # Only the clock that can be set jumps. A frozen time moves both clocks and shows nothing.
    with patch("custom_components.maxspect.coordinator.time.time", return_value=5e9):
        await _poll(hass, coordinator, cloud)
        await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 2


@pytest.mark.parametrize("product", [CLOCK_PRODUCT])
@pytest.mark.parametrize(("moved", "sent"), [(59, 0), (-59, 0), (61, 1), (-61, 1)])
@pytest.mark.parametrize("error", [None, GizwitsCloudError("busy")])
async def test_which_jumps_of_the_clock_count(hass, cloud, freezer, moved, sent, error) -> None:
    """A minute or more, forward or back. A refused write is not sent again at the next poll."""
    coordinator = await _setup(hass)
    cloud.async_set_attrs.reset_mock()
    cloud.async_set_attrs.side_effect = error
    freezer.tick(timedelta(minutes=5))  # both clocks: time that just passed is no jump
    await _poll(hass, coordinator, cloud)
    assert _sent(cloud) == []
    coordinator._clock_step -= moved
    await _poll(hass, coordinator, cloud)
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == sent


@pytest.mark.parametrize("product", [CLOCK_PRODUCT])
async def test_clock_sync_failure_and_option(hass, cloud, freezer) -> None:
    cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    coordinator = await _setup(hass)
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 1 and coordinator.last_update_success
    freezer.tick(timedelta(hours=1))
    await _poll(hass, coordinator, cloud)
    assert len(_sent(cloud)) == 2

    cloud.async_set_attrs.reset_mock()
    await hass.config_entries.async_unload(coordinator.config_entry.entry_id)
    hass.config_entries.async_update_entry(coordinator.config_entry, options={"clock_sync": False})
    await hass.config_entries.async_setup(coordinator.config_entry.entry_id)
    cloud.async_set_attrs.assert_not_awaited()


# -- Gyre ----------------------------------------------------------------------------

GYRE_PRODUCT = Product(
    is_on=lambda attrs: None, power=lambda attrs, on: refuse("not used"), blobs={"Manual": 62},
    entities=(
        Number(key="feed_minutes", name="Feeding minutes", read=lambda a: a.get("Time_Feed"),
               write=lambda a, value: {"Time_Feed": value}),
    ),
    actions={"set_gyre_flow": Action(schema=vol.Schema({}), build=lambda a, data: {"Manual": b"\1"})},
)


async def test_gyre_product_sits_next_to_the_gyre_classes(
    hass, gyre_config_entry, mock_maxspect_client, cloud
) -> None:
    feeding = "number.maxspect_my_gyre_feeding_minutes"
    with patch.dict("custom_components.maxspect.coordinator.PRODUCTS", {DEVICE_TYPE_GYRE: GYRE_PRODUCT}):
        await setup_integration(hass, gyre_config_entry)
    coordinator = gyre_config_entry.runtime_data
    assert hass.states.get(feeding).state == "10"
    assert hass.states.get("sensor.maxspect_my_gyre_mode").state == "On"

    send = mock_maxspect_client.async_write_attrs
    await hass.services.async_call(
        DOMAIN, "set_gyre_flow", {"entity_id": "switch.maxspect_my_gyre_pump_power"}, blocking=True
    )
    send.assert_awaited_once_with({"Manual": b"\1" + bytes(61)}, ANY)
    await hass.services.async_call("number", "set_value", {"entity_id": feeding, "value": 20}, blocking=True)
    send.assert_awaited_with({"Time_Feed": 20}, ANY)
    assert not coordinator._held
    cloud.async_set_attrs.assert_not_awaited()

    await coordinator.async_set_power(False)
    mock_maxspect_client.async_set_mode.assert_awaited_once_with(3)


async def test_gyre_keeps_trying_the_lan_after_a_wrong_login(
    hass, gyre_config_entry, mock_maxspect_client, cloud, reauth
) -> None:
    await setup_integration(hass, gyre_config_entry)
    coordinator = gyre_config_entry.runtime_data
    mock_maxspect_client.async_request_status.side_effect = OSError("LAN offline")
    cloud.async_login.side_effect = GizwitsCloudAuthError("wrong password")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    reauth.assert_called_once()
    assert coordinator._unsub_refresh is not None

    mock_maxspect_client.async_request_status.side_effect = None
    await coordinator.async_refresh()
    assert coordinator.last_update_success


async def test_gyre_refresh_reports_a_wrong_login(
    hass, gyre_config_entry, mock_maxspect_client, cloud, reauth
) -> None:
    await setup_integration(hass, gyre_config_entry)
    cloud.async_get_device_status.side_effect = GizwitsCloudAuthError("wrong password")
    await gyre_config_entry.runtime_data.async_seed_from_cloud()
    reauth.assert_called_once()


@pytest.mark.parametrize(
    ("key", "device_type", "warnings"),
    [("8807278a4d80462e9fe8329a678ed915", DEVICE_TYPE_LED_6CH, 0), ("0" * 32, DEVICE_TYPE_GYRE, 1), ("", DEVICE_TYPE_GYRE, 0)],
)
async def test_product_keys(hass, cloud, caplog, key, device_type, warnings) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=GYRE_CONFIG_DATA | {CONF_CLOUD_PRODUCT_KEY: key})
    entry.add_to_hass(hass)
    assert MaxspectCoordinator(hass, entry).device_type == device_type
    assert caplog.text.count("Unknown product key") == warnings

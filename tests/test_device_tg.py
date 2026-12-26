"""Aquarium system: every expected value comes from the decompiled app.

NG = NewGosSleeveBarrelControlActivity.java, MW = MakeWavePumpActivity.java, PP = PrimaryPumpActivity.java,
AL = AlgalLampActivity.java, SA = SetAlarmActivity.java, WL = WaterLevelActivity.java.
"""

import json
import random
from datetime import UTC, datetime, time, timedelta
from unittest.mock import patch

import pytest
import voluptuous as vol

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.maxspect.cloud import GizwitsCloudError
from custom_components.maxspect.const import CONF_CLOUD_PRODUCT_KEY, DEVICE_TYPE_AQUARIUM_SYS, DOMAIN
from custom_components.maxspect.devices.base import Button, Described
from custom_components.maxspect.devices.tg import PRODUCT

from .conftest import GYRE_CONFIG_DATA, setup_integration

TG_KEY = "11c81d63c4194a81aa05e297b94bd493"

BY_KEY = {(type(item).__name__, item.key): item for item in PRODUCT.entities}

FEED = bytes([20, 3, *range(0xA0, 0xB3)])
LAMP_TAIL = "a1a2a3a4a5"
ASK = bytes([1, 0, 0, 0])
NORMAL = {
    "Mode_Run": 0,
    "Mode_Wave_Pump": 0,
    "Manual_Feed": FEED,
    "Level_Main_Pump": bytes([1, 4]),
    "Maunal_Skimmer": bytes([1, 5]),
    "bak11": bytes.fromhex("0209001200" + LAMP_TAIL),
}


def find(key: str, kind: str | None = None) -> Described:
    found = [item for (name, item_key), item in BY_KEY.items() if item_key == key and kind in (None, name)]
    assert len(found) == 1, key
    return found[0]


def poll(attrs: dict) -> dict | None:
    """As after a poll in which the tank reported everything."""
    return PRODUCT.poll({"_reported": list(attrs), "_held": [], "_online": True} | attrs)


def lamp(head: str) -> dict:
    return {"bak11": bytes.fromhex(head + LAMP_TAIL)}


def test_keys_are_unique() -> None:
    assert len(BY_KEY) == len(PRODUCT.entities)


@pytest.mark.parametrize(
    ("key", "change", "value", "sent"),
    [
        ("run_mode", {}, "Off", {"Mode_Run": 1}),  # NG:932
        ("run_mode", {"Mode_Run": 1}, "Normal", {"Mode_Run": 0}),  # NG:1230
        ("run_mode", {"Mode_Run": 3}, "Normal", {"Mode_Run": 0}),  # NG:482-485
        ("run_mode", {}, "Water change", {"Mode_Run": 2}),  # NG:506-509
        ("run_mode", {"Mode_Run": 2}, "Normal", {"Mode_Run": 0}),  # NG:513-516
        ("run_mode", {"Mode_Run": 2}, "Off", {"Mode_Run": 1}),
        ("run_mode", {"Mode_Run": None}, "Off", {"Mode_Run": 1}),
        # NG:490-500: minutes / 5 in byte 1, the rest as received
        ("feeding_duration", {}, "5 min", {"Manual_Feed": FEED[:1] + b"\x01" + FEED[2:]}),
        ("feeding_duration", {}, "30 min", {"Manual_Feed": FEED[:1] + b"\x06" + FEED[2:]}),
        ("feeding_duration", {}, "360 min", {"Manual_Feed": FEED[:1] + b"\x48" + FEED[2:]}),
        ("water_change_duration", {}, "30 min", {"Time_Water_Exchange": 3}),  # NG:520-528
        ("water_change_duration", {}, "90 min", {"Time_Water_Exchange": 9}),
        ("water_change_duration", {}, "180 min", {"Time_Water_Exchange": 18}),
        ("main_pump", {}, False, {"Level_Main_Pump": bytes([0, 4])}),  # PP:201-203
        ("main_pump", {"Level_Main_Pump": bytes([0, 4])}, True, {"Level_Main_Pump": bytes([1, 4])}),
        # Off always works, whatever the stored level is
        ("main_pump", {"Level_Main_Pump": bytes([1, 11])}, False, {"Level_Main_Pump": bytes([0, 11])}),
        ("skimmer", {"Maunal_Skimmer": bytes([1, 0])}, False, {"Maunal_Skimmer": bytes([0, 0])}),
        ("main_pump_level", {}, 10.0, {"Level_Main_Pump": bytes([1, 10])}),
        # The app sends a level while the pump is off too; here only when the stored one is not valid.
        ("main_pump_level", {"Level_Main_Pump": bytes([0, 0])}, 3.0, {"Level_Main_Pump": bytes([0, 3])}),
        ("skimmer", {}, False, {"Maunal_Skimmer": bytes([0, 5])}),  # PP:205-207
        ("skimmer_level", {}, 1.0, {"Maunal_Skimmer": bytes([1, 1])}),
        ("flow_pumps", {}, False, {"Mode_Wave_Pump": 2}),  # MW:796
        ("flow_pumps", {"Mode_Wave_Pump": 2}, True, {"Mode_Wave_Pump": 0}),  # MW:786
        (  # NG:806-810
            "preset_fot", {}, None,
            {"Maunal_Wave_Pump": bytes([6, 0, 1, 7, 0, 1, 7]), "Maunal_Skimmer": bytes([1, 7]),
             "Level_Main_Pump": bytes([1, 9]), "Temp_Low_Alert_05": 23.0, "Temp_High_Alert_05": 27.0},
        ),
        (  # NG:818-822
            "preset_lps", {}, None,
            {"Maunal_Wave_Pump": bytes([7, 1, 1, 6, 2, 5, 1, 6]), "Maunal_Skimmer": bytes([1, 7]),
             "Level_Main_Pump": bytes([1, 9]), "Temp_Low_Alert_05": 23.0, "Temp_High_Alert_05": 27.0},
        ),
        (  # NG:830-834
            "preset_sps", {}, None,
            {"Maunal_Wave_Pump": bytes([6, 4, 1, 9, 6, 1, 9]), "Maunal_Skimmer": bytes([1, 7]),
             "Level_Main_Pump": bytes([1, 9]), "Temp_Low_Alert_05": 23.0, "Temp_High_Alert_05": 26.0},
        ),
        ("high_temperature_alarm", {}, 28.5, {"Temp_High_Alert_05": 28.5}),  # SA:95
        ("high_temperature_alarm", {}, (82.4 - 32) / 1.8, {"Temp_High_Alert_05": 28.0}),  # as HA converts °F
        ("high_temperature_alarm", {}, (82 - 32) / 1.8, {"Temp_High_Alert_05": 28.0}),
        ("low_temperature_alarm", {}, 20.0, {"Temp_Low_Alert_05": 20.0}),  # SA:106
        ("child_lock", {"Mode_Run": 1}, True, {"Switch_Child_Lock": True}),  # NG:927
        # SA:145-174; the tones are allowed in every mode
        ("key_tone", {"Mode_Run": 1}, True, {"bak5": 1}),
        ("temperature_alarm_tone", {"Mode_Run": 3}, True, {"Switch_Buzzer_05": True}),
        ("skimmer_overflow_tone", {"Mode_Run": None}, False, {"Switch_Buzzer_01": False}),
        ("water_level_tone", {}, True, {"Switch_Buzzer_02": True}),
        ("water_change_tone", {"Mode_Run": 2}, True, {"Switch_Buzzer_Water_Exchange": True}),
        ("low_water_alarm", {}, True, {"bak8": 1}),  # WL:124
        ("refugium_light", {}, {"on": False}, lamp("0009001200")),  # AL:301-305, no other check
        ("refugium_light", lamp("0309001200"), {"on": False}, lamp("0009001200")),
        ("refugium_light", lamp("02ffffffff"), {"on": False}, lamp("00ffffffff")),
        ("refugium_light", lamp("0009001200"), {"on": True}, lamp("0109001200")),  # AL:329
        ("refugium_light", {}, {"on": True}, lamp("0209001200")),
        ("refugium_light_timer", lamp("0109001200"), True, lamp("0209001200")),  # AL:284
        ("refugium_light_timer", {}, False, lamp("0109001200")),  # AL:288
        ("refugium_light_start", {}, time(20, 30), lamp("02141e051e")),  # AL:208-223, over midnight
        ("refugium_light_start", {}, time(15, 0), lamp("020f000000")),  # ends at 0:00, not 24:00
        ("refugium_light_duration", {}, 9.0, lamp("0209001200")),  # AL:259-265
        ("refugium_light_duration", {}, 23.0, lamp("0209000800")),
    ],
)
def test_write(key, change, value, sent) -> None:
    kind = "Number" if key.endswith("_level") else None
    assert find(key, kind).write(NORMAL | change, value) == sent


GATED = [
    ("run_mode", "Feeding"), ("run_mode", "Water change"), ("feeding_duration", "5 min"),
    ("water_change_duration", "30 min"), ("main_pump", False), ("main_pump_level", 2.0), ("skimmer", False),
    ("skimmer_level", 2.0), ("flow_pumps", True), ("preset_fot", None), ("preset_lps", None), ("preset_sps", None),
    ("high_temperature_alarm", 28.0), ("low_temperature_alarm", 21.0), ("low_water_alarm", True),
    ("refugium_light", {"on": True}), ("refugium_light_timer", True), ("refugium_light_start", time(1)),
    ("refugium_light_duration", 2.0),
]


@pytest.mark.parametrize("mode", [None, 1, 2, 3, 4])
@pytest.mark.parametrize(("key", "value"), GATED)
def test_only_in_normal_mode(key, value, mode) -> None:
    """NG:1223-1246."""
    assert find(key).write(NORMAL, value)
    with pytest.raises(ServiceValidationError):
        find(key).write(NORMAL | {"Mode_Run": mode}, value)


def test_every_write_is_gated_or_free() -> None:
    free = {
        "child_lock", "key_tone", "temperature_alarm_tone", "skimmer_overflow_tone", "water_level_tone",
        "water_change_tone", "sync_clock",
    }
    assert {item.key for item in PRODUCT.entities if item.write} == free | {key for key, _ in GATED}


@pytest.mark.parametrize(
    ("key", "change", "value"),
    [
        ("run_mode", {"Mode_Run": None}, "Normal"),
        ("run_mode", {"Manual_Feed": None}, "Feeding"),
        ("run_mode", {"Manual_Feed": bytes(21)}, "Feeding"),
        ("feeding_duration", {"Manual_Feed": None}, "5 min"),
        ("run_mode", {"Manual_Feed": bytes([20, 73]) + FEED[2:]}, "Feeding"),  # the app has 6 hours at most
        ("main_pump", {"Level_Main_Pump": None}, True),
        ("main_pump", {"Level_Main_Pump": bytes([0, 0])}, True),
        ("main_pump", {"Level_Main_Pump": bytes([1, 11])}, True),
        ("main_pump_level", {"Level_Main_Pump": None}, 5.0),
        ("main_pump_level", {"Level_Main_Pump": bytes([0, 4])}, 5.0),  # PP:128
        ("main_pump_level", {}, 5.5),
        ("skimmer", {"Maunal_Skimmer": None}, True),
        ("skimmer_level", {"Maunal_Skimmer": bytes([0, 4])}, 5.0),
        ("run_mode", {"_polling_off": True}, "Feeding"),
        ("refugium_light", {"bak11": None}, {"on": False}),
        ("refugium_light", lamp("0309001200"), {"on": True}),
        ("refugium_light", lamp("0118001200"), {"on": True}),
        ("refugium_light", lamp("010900123c"), {"on": True}),
        ("refugium_light_timer", lamp("0009001200"), True),  # AL:324
        ("refugium_light_start", lamp("0109001200"), time(1)),  # AL:437
        ("refugium_light_start", lamp("0209000900"), time(1)),
        ("refugium_light_duration", lamp("0109001200"), 5.0),
        ("refugium_light_duration", lamp("0009001200"), 5.0),
    ],
)
def test_refused(key, change, value) -> None:
    with pytest.raises(ServiceValidationError):
        find(key).write(NORMAL | change, value)


# Set wave pumps


def waves(attrs: dict, **data):
    action = PRODUCT.actions["set_wave_pumps"]
    return action.build(attrs, action.schema(data))


@pytest.mark.parametrize(
    ("a", "b", "sent"),
    [  # MW:693-776
        (("Constant speed", 70, None), ("Constant speed", 70, None), "06 000107 000107"),
        (("Constant speed", 0, None), ("Constant speed", -100, None), "06 000000 00000a"),
        (("Pulsing", 60, 0.4), ("Synchronized", 60, None), "07 01010604 050106"),
        (("Gradual pulsing", -50, 2), ("Pulsing", 100, 1.5), "08 02000542 01010a0f"),
        (("Random", 90, None), ("Anti-synchronized", 90, None), "06 040109 060109"),
        (("Constant speed", 20, None), ("Pulsing", -20, 10), "07 000102 0100024a"),
        (("Pulsing", 20, 0.7), ("Pulsing", 20, 1), "08 01010207 01010241"),
    ],
)
def test_wave_pumps(a, b, sent) -> None:
    data = {}
    for pump, (mode, flow, seconds) in (("a", a), ("b", b)):
        data |= {f"mode_{pump}": mode, f"flow_{pump}": flow}
        if seconds is not None:
            data[f"time_{pump}"] = seconds
    changes = waves(NORMAL, **data)
    assert changes == {"Maunal_Wave_Pump": bytes.fromhex(sent)}

    reported = {"Maunal_Wave_Pump": changes["Maunal_Wave_Pump"].ljust(19, b"\0")}
    for pump, (mode, flow, seconds) in (("a", a), ("b", b)):
        assert find(f"pump_{pump}_mode").read(reported) == mode
        assert find(f"pump_{pump}_mode").extra(reported) == {"time": seconds}
        assert find(f"pump_{pump}_flow").read(reported) == flow


GOOD = {"mode_a": "Random", "flow_a": 50, "mode_b": "Random", "flow_b": 50}


@pytest.mark.parametrize(
    ("change", "data"),
    [
        ({"Mode_Run": 1}, {}),
        ({"Mode_Run": None}, {}),
        ({"Mode_Wave_Pump": 2}, {}),  # MW:343
        ({}, {"flow_a": 10}),  # SetWavePumpNumDialog.java:73-83
        ({}, {"flow_b": 0}),
        ({}, {"time_a": 1}),
        ({}, {"mode_b": "Pulsing"}),
        ({}, {"mode_a": "Constant speed", "mode_b": "Synchronized"}),  # MW:211
        ({}, {"mode_a": "Constant speed", "mode_b": "Anti-synchronized"}),
    ],
)
def test_wave_pumps_refused(change, data) -> None:
    assert waves(NORMAL, **GOOD)
    with pytest.raises(ServiceValidationError):
        waves(NORMAL | change, **GOOD | data)


@pytest.mark.parametrize("pumps", [0, 1, None])
def test_only_pumps_that_are_off_block_the_waves(pumps) -> None:
    """MW:332-344."""
    assert waves(NORMAL | {"Mode_Wave_Pump": pumps}, **GOOD)


@pytest.mark.parametrize(
    "data",
    [{"mode_a": "Synchronized"}, {"mode_b": "Alternating"}, {"flow_a": 110}, {"flow_a": 55}, {"time_a": 3}],
)
def test_wave_pumps_schema(data) -> None:
    with pytest.raises(vol.Invalid):
        waves(NORMAL, **GOOD | data)


# Power, feeding, countdown, clock


@pytest.mark.parametrize("mode", [None, 0, 1, 2, 3, 4])
def test_power(mode) -> None:
    attrs = {} if mode is None else {"Mode_Run": mode}
    assert PRODUCT.is_on(attrs) is (None if mode is None else mode != 1)
    assert PRODUCT.power(attrs, False) == {"Mode_Run": 1}  # NG:932
    if mode in (0, 1):
        assert PRODUCT.power(attrs, True) == {"Mode_Run": 0}  # NG:1230
    else:
        with pytest.raises(ServiceValidationError):
            PRODUCT.power(attrs, True)


@pytest.fixture
def at(monkeypatch):
    """Sets the clock, in seconds from the start of the test."""
    start = datetime(2026, 12, 22, 12, tzinfo=UTC)
    now = [start]
    monkeypatch.setattr("custom_components.maxspect.devices.tg.dt_util.utcnow", lambda: now[0])
    return lambda seconds: now.__setitem__(0, start + timedelta(seconds=seconds))


def test_feeding_ends(at) -> None:
    """The app, not the tank, ends a feeding: SetFeedTimeDialog.java:187-203."""
    before = bytes([0, 0, 5, 0])
    # The end is stored before the start is sent: the answer to the start can get lost.
    end, start = find("run_mode").write(NORMAL | {"Countdown_Feed": before}, "Feeding")  # NG:475-478
    assert start == {"Mode_Run": 3}
    assert end == {
        "_feeding_until": datetime(2026, 12, 22, 12, 15, tzinfo=UTC).timestamp(), "_feeding_seen": False,
        "_feeding_missed": False,
        "_countdown_before": "00000500", "_feeding_seconds": 900, "_feeding_last_ask": False,
    }
    assert json.loads(json.dumps(end)) == end
    feeding = NORMAL | end | start
    ask = {"Countdown_Feed": ASK}
    # 45 seconds later than the tank: a longer feeding just started on the phone has then been reported.
    at(15 * 60 + 44)
    assert poll(feeding) == ask | {"_feeding_seen": True}
    # 90 seconds or less left are noted already now: if the tank says nothing more, the end needs no second silence.
    noted = {"_feeding_last_ask": True, "_countdown_before": "00000000"}
    first_ask = ask | {"_feeding_seen": True}
    assert poll(feeding | {"Countdown_Feed": bytes(4)}) == [noted, first_ask]
    assert poll(feeding | noted | first_ask | {"Countdown_Feed": bytes(4)}) == ask
    assert poll(feeding | {"_feeding_seen": True, "Countdown_Feed": bytes([0, 0, 1, 31])}) == ask
    at(15 * 60 + 45)
    # An answer without the mode says nothing: somebody can have ended the feeding or turned the tank off.
    assert poll(feeding | {"_reported": ["Countdown_Feed"]}) == ask
    # At every poll, until the tank reports another mode
    for left in (bytes(4), bytes([0, 0, 1, 0])):
        assert poll(feeding | {"Countdown_Feed": left, "_feeding_seen": True}) == {"Mode_Run": 0}
        # No poll had shown it: that is noted first, so that the next report of another mode drops the end
        assert poll(feeding | {"Countdown_Feed": left}) == [{"_feeding_seen": True}, {"Mode_Run": 0}]
    # Without an answer it asks once more. That is noted before it asks: the cloud can refuse every request.
    for left in (None, ASK, before):
        silent = feeding | {"Countdown_Feed": left, "_feeding_seen": True}
        noted = {"_feeding_last_ask": True, "_feeding_until": 1}
        assert poll(silent) == [noted, ask]
        assert poll(silent | noted) == {"Mode_Run": 0}
        assert poll(feeding | {"Countdown_Feed": left}) == [noted, first_ask]
    # Somebody started a longer one on the phone in between
    feeding["_feeding_seen"] = True
    # 61 to 90 seconds left: one more poll fits in, but no second one. So the next silence ends the feeding.
    for left in (bytes([0, 0, 1, 1]), bytes([0, 0, 1, 30])):
        noted, sent = poll(feeding | {"Countdown_Feed": left})
        assert (noted, sent) == (
            {"_countdown_before": left.hex(), "_feeding_until": 1, "_feeding_last_ask": True}, ask
        )
        assert poll(feeding | noted | {"Countdown_Feed": left}) == {"Mode_Run": 0}
    for left in (bytes([0, 0, 1, 31]), bytes([0, 5, 59, 0])):
        phone = feeding | {"Countdown_Feed": left}
        asked = poll(phone)
        assert asked == ask | {"_countdown_before": left.hex(), "_feeding_until": 1}
        # The same time left at the next poll: the tank did not answer. An answer after that starts the count again.
        assert poll(phone | asked | {"Countdown_Feed": left}) == [{"_feeding_last_ask": True}, ask]
        silent = phone | asked | {"_feeding_last_ask": True}
        assert poll(silent | {"Countdown_Feed": left}) == {"Mode_Run": 0}
        assert poll(silent | {"Countdown_Feed": bytes([0, 1, 0, 0])}) == ask | {
            "_countdown_before": "00010000", "_feeding_last_ask": False,
        }
    # Somebody ended it and started a water change, or turned the tank off
    for mode in (None, 0, 1, 2):
        assert "Mode_Run" not in (poll(feeding | {"Mode_Run": mode}) or {})


def test_feeding_ends_after_the_clock_was_set_back(at) -> None:
    """More time left than the feeding lasts: from then on the countdown of the tank decides."""
    end, start = find("run_mode").write(NORMAL, "Feeding")
    feeding = NORMAL | end | start | {"_feeding_seen": True}
    ask = {"Countdown_Feed": ASK}
    at(45)
    assert poll(feeding | {"Countdown_Feed": bytes([0, 0, 9, 15])}) == ask
    at(45 - 3 * 3600)
    noted = poll(feeding | {"Countdown_Feed": bytes([0, 0, 9, 15])})
    assert noted == ask | {"_countdown_before": "0000090f", "_feeding_until": 1}
    assert poll(feeding | {"Countdown_Feed": bytes([0, 0, 1, 0])}) == {"Mode_Run": 0}
    assert poll(feeding | {"Countdown_Feed": None}) == [{"_feeding_last_ask": True, "_feeding_until": 1}, ask]
    assert poll(feeding | {"Countdown_Feed": None, "_feeding_last_ask": True}) == {"Mode_Run": 0}
    # Before the tank showed the feeding it has no countdown of it, and the start can still be on its way
    unseen = feeding | {"_feeding_seen": False}
    assert poll(unseen | {"Countdown_Feed": bytes([0, 0, 5, 0])}) == ask | {"_feeding_seen": True}
    assert poll(unseen | {"Mode_Run": 0}) == {"_feeding_missed": True}
    # A step of a minute counts too. The length is the one at the start, not the one that the tank has now.
    at(45 - 60)
    longer = FEED[:1] + b"\x48" + FEED[2:]
    assert poll(feeding | {"Manual_Feed": longer, "Countdown_Feed": bytes([0, 0, 14, 15])}) == noted | {
        "_countdown_before": "00000e0f"
    }
    # The clock catches up with the stored end: the countdown still decides
    at(300)
    assert poll(feeding | {"Countdown_Feed": bytes([0, 0, 1, 0])}) == [
        {"_countdown_before": "00000100", "_feeding_last_ask": True}, ask
    ]
    assert poll(feeding | noted | {"Countdown_Feed": bytes([0, 0, 1, 0])}) == {"Mode_Run": 0}
    # A feeding stored by an older version has no duration: the longest one that a tank can have counts
    old = {name: value for name, value in feeding.items() if name != "_feeding_seconds"}
    at(45 - 5 * 3600)
    assert {"Mode_Run": 0} not in poll(old | {"Countdown_Feed": bytes([0, 0, 1, 0])})
    at(45 - 7 * 3600)
    assert poll(old | {"Countdown_Feed": bytes([0, 0, 1, 0])}) == {"Mode_Run": 0}


def test_feeding_started_on_the_phone_is_left_alone(at) -> None:
    at(7 * 86400)
    for more in ({}, {"_feeding_until": 0}):
        assert poll(NORMAL | {"Mode_Run": 3} | more) == {"Countdown_Feed": ASK}


def test_end_of_feeding_is_forgotten_after_it_passed(at) -> None:
    end, start = find("run_mode").write(NORMAL, "Feeding")
    feeding = NORMAL | end | start
    # Not before: the cloud can still report the mode from before our own write
    assert all("_feeding_until" not in (poll(feeding | {"Mode_Run": mode}) or {}) for mode in (None, 0, 1, 2))
    # At the second report in a row the tank did not take the start.
    missed = poll(feeding | {"Mode_Run": 0})
    assert missed == {"_feeding_missed": True}
    assert poll(feeding | missed | {"Mode_Run": 0}) == {"_feeding_until": 0}
    # Ended early at the tank: a feeding that is started there next has its own length.
    for mode in (0, 1, 2):
        assert poll(feeding | {"Mode_Run": mode, "_feeding_seen": True}) == {"_feeding_until": 0}
    # Also in what the cloud still has from a tank that is offline now, but nothing else counts there.
    offline = feeding | {"_online": False}
    assert poll(offline | {"Mode_Run": 0, "_feeding_seen": True}) == {"_feeding_until": 0}
    assert poll(offline | {"Mode_Run": 0}) is None and poll(offline | {"_feeding_seen": True}) is None
    assert poll(offline | {"Mode_Run": 0, "_feeding_seen": True, "_held": ["Mode_Run"]}) is None
    at(15 * 60 + 45)
    assert poll(feeding | {"Mode_Run": None}) is None
    for mode in (0, 1, 2):
        # Its time is over, or the clock was set past it: a start that is still on the way must be ended all the same
        assert poll(feeding | {"Mode_Run": mode}) == missed
        assert poll(feeding | missed | {"Mode_Run": mode}) == {"_feeding_until": 0}
        assert poll(feeding | {"Mode_Run": mode, "_feeding_seen": True}) == {"_feeding_until": 0}
        # Sent from here, but not reported yet
        assert "_feeding_until" not in (poll(feeding | {"Mode_Run": mode, "_held": ["Mode_Run"]}) or {})
    assert poll(NORMAL) is None


class Tank:
    """The real coordinator with a cloud and a tank of a few lines. Seconds count from the start of the test."""

    def __init__(self, hass, cloud, freezer, clock_sync) -> None:
        self.hass, self.cloud, self.freezer = hass, cloud, freezer
        self.report = {"Mode_Run": 0, "Manual_Feed": FEED.hex(), "Countdown_Feed": "00000000"}
        cloud.async_get_device_status.side_effect = lambda did: {"attr": dict(self.report)}
        data = {key: value for key, value in GYRE_CONFIG_DATA.items() if key not in ("host", "port")}
        self.entry = MockConfigEntry(
            domain=DOMAIN, data=data | {CONF_CLOUD_PRODUCT_KEY: TG_KEY},
            options={"clock_sync": clock_sync}, unique_id="tank",
        )

    async def select(self, option: str) -> None:
        write = find("run_mode").write
        await self.entry.runtime_data.async_write(lambda attrs: write(attrs, option))

    async def poll(self, seconds: int = 30, left: int | None = None, **report) -> list:
        """What Home Assistant sends at a poll that much later. `left`: the countdown that the cloud has by then."""
        self.report |= report
        if left is not None:
            self.report["Countdown_Feed"] = bytes([0, left // 3600, left // 60 % 60, left % 60]).hex()
        self.cloud.async_set_attrs.reset_mock()
        self.freezer.tick(seconds)
        await self.entry.runtime_data.async_refresh()
        await self.hass.async_block_till_done()
        names = {f"{{'Countdown_Feed': '{ASK.hex()}'}}": "ask", "{'Mode_Run': 0}": "end"}
        return [names.get(str(args.args[0]), args.args[0]) for args in self.cloud.async_set_attrs.await_args_list]

    @property
    def end_is_stored(self) -> bool:
        return bool(self.entry.runtime_data.attrs.get("_feeding_until"))


@pytest.fixture
async def tank(hass, mock_gizwits_cloud, freezer, request):
    """A tank with a feeding of 15 minutes that was started from here just now."""
    tank = Tank(hass, mock_gizwits_cloud, freezer, getattr(request, "param", False))
    with patch.dict("custom_components.maxspect.coordinator.PRODUCTS", {DEVICE_TYPE_AQUARIUM_SYS: PRODUCT}):
        await setup_integration(hass, tank.entry)
        await tank.select("Feeding")
        yield tank
        await hass.config_entries.async_unload(tank.entry.entry_id)


async def test_start_that_shows_up_after_the_clock_passed_its_end_is_ended(tank) -> None:
    """The clock was set forward by an hour, and the first report is still from before the start."""
    assert await tank.poll(3600 + 25, Mode_Run=0) == [] and tank.end_is_stored
    # The countdown is still the one from before the feeding, so it is cut short: better than never ended
    assert await tank.poll(Mode_Run=3) == ["end"]
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored


async def test_start_that_shows_up_after_two_other_reports_is_somebody_elses(tank) -> None:
    """The limit "Slow cloud", also when the clock is past the end."""
    assert await tank.poll(3600 + 25, Mode_Run=0) == [] and tank.end_is_stored
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored
    for _ in range(3):
        assert await tank.poll(Mode_Run=3) == ["ask"]


async def test_feeding_first_seen_after_its_end_is_not_kept_longer(tank) -> None:
    """One poll showed it, and that is enough: the next feeding is somebody else's, also right after the end."""
    assert await tank.poll(20 * 60, Mode_Run=3) == ["end"]
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored
    assert await tank.poll(left=0, Mode_Run=3) == ["ask"]


async def _longer_from_the_phone(tank) -> None:
    """Six hours were started on the phone, and the tank's countdown decides."""
    assert await tank.poll(10, left=890, Mode_Run=3) == ["ask"]
    assert await tank.poll(960, left=21000) == ["ask"]
    assert await tank.poll(left=20970) == ["ask"]


async def test_one_lost_answer_does_not_end_a_longer_feeding(tank) -> None:
    await _longer_from_the_phone(tank)
    for left in (20880, 20790, 20700):
        assert await tank.poll() == ["ask"]  # the same countdown again
        assert await tank.poll(left=left) == ["ask"]
    # The price: a tank that does not answer any more gets its Normal one poll later
    assert await tank.poll() == ["ask"]
    assert await tank.poll() == ["end"]
    assert await tank.poll() == ["end"]  # until it shows another mode
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored


async def test_reload_before_the_answer_does_not_end_a_longer_feeding(hass, tank) -> None:
    await _longer_from_the_phone(tank)
    with patch("custom_components.maxspect.coordinator.Store.async_load", return_value={
        "memory": dict(tank.entry.runtime_data._memory)
    }):
        await hass.config_entries.async_reload(tank.entry.entry_id)
    assert await tank.poll(left=20900) == ["ask"]
    assert tank.end_is_stored


async def test_countdown_ends_a_longer_feeding_in_its_last_minute(tank) -> None:
    """A tank that answers at once and polls every 30 seconds: the end comes with 60 seconds or less left."""
    await _longer_from_the_phone(tank)
    for left in (121, 91, 61):
        assert await tank.poll(left=left) == ["ask"]
    assert await tank.poll(left=31) == ["end"]


@pytest.mark.parametrize("left", [61, 90])
async def test_one_silence_in_the_last_90_seconds_ends_the_feeding(tank, left) -> None:
    """A second request would come back after the end of the tank's countdown."""
    await _longer_from_the_phone(tank)
    assert await tank.poll(left=left) == ["ask"]
    assert await tank.poll() == ["end"]


async def test_failed_reads_near_the_end_end_the_feeding_late(tank) -> None:
    """The price of the margin of 60 seconds: after a failed read the end can come after the countdown is over."""
    await _longer_from_the_phone(tank)
    assert await tank.poll(left=65) == ["ask"]
    status = tank.cloud.async_get_device_status.side_effect
    tank.cloud.async_get_device_status.side_effect = GizwitsCloudError("no answer")
    assert await tank.poll() == []  # at 90 seconds the read before this one had ended the feeding
    tank.cloud.async_get_device_status.side_effect = status
    assert await tank.poll(left=35) == ["end"]


async def test_refused_requests_near_the_end_do_not_keep_the_pumps_stopped(tank) -> None:
    """61 to 90 seconds were left, and from then on the cloud refuses every request."""
    await _longer_from_the_phone(tank)
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    assert await tank.poll(left=75) == ["ask"]
    assert await tank.poll() == ["end"]


async def test_feeding_ends_also_when_the_cloud_refuses_every_request(tank) -> None:
    """The tank tells nothing then, and the pumps must not stay stopped."""
    tank.report["Countdown_Feed"] = "00000500"
    tank.entry.runtime_data._memory["_countdown_before"] = "00000500"

    async def _send(attrs, did) -> None:
        if "Countdown_Feed" in attrs:
            raise GizwitsCloudError("The cloud refused the request")

    tank.cloud.async_set_attrs.side_effect = _send
    assert await tank.poll(25, Mode_Run=3) == ["ask"]
    assert await tank.poll(15 * 60 + 20) == ["ask"]
    assert await tank.poll() == ["end"]
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored


async def test_request_that_did_not_go_out_does_not_count_as_unanswered(tank) -> None:
    await _longer_from_the_phone(tank)
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    assert await tank.poll(left=20880) == ["ask"]
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll() == ["ask"]
    assert await tank.poll() == ["ask"]  # the first one without an answer
    assert await tank.poll(left=20760) == ["ask"]


def _refuse_countdown(tank) -> None:
    async def _send(attrs, did) -> None:
        if "Countdown_Feed" in attrs:
            raise GizwitsCloudError("The cloud refused the request")

    tank.cloud.async_set_attrs.side_effect = _send


async def test_refused_request_at_the_old_report_does_not_drop_the_end_of_a_new_feeding(tank) -> None:
    """Stopped and started again here. The cloud shows the feeding before, then the stop, then the new feeding."""
    assert await tank.poll(840, left=124, Mode_Run=3) == ["ask"]
    await tank.select("Normal")
    await tank.poll(10, left=82, Mode_Run=0)
    tank.freezer.tick(15)
    await tank.select("Feeding")
    tank.freezer.tick(10)
    _refuse_countdown(tank)
    assert await tank.poll(15, left=64, Mode_Run=3) == ["ask"]  # still the feeding before
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll(Mode_Run=0) == [] and tank.end_is_stored  # the stop shows up only now
    assert await tank.poll(Mode_Run=3) == ["ask"] and tank.end_is_stored
    assert await tank.poll(900, left=0) == ["end"]


@pytest.mark.parametrize("refused", [False, True])
async def test_feeding_counts_as_seen_only_if_the_last_request_went_out(tank, refused) -> None:
    """Through the coordinator: a refused last request must not mark the feeding as seen."""
    if refused:
        _refuse_countdown(tank)
    assert await tank.poll(780, Mode_Run=3, left=80) == ["ask"]
    attrs = tank.entry.runtime_data.attrs
    assert attrs["_feeding_last_ask"] is True and bool(attrs.get("_feeding_seen")) is not refused


async def test_home_assistant_error_starts_refusal_time(tank) -> None:
    tank.cloud.async_set_attrs.side_effect = HomeAssistantError("Request failed")
    assert await tank.poll(Mode_Run=3, left=870) == ["ask"]
    assert tank.entry.runtime_data._refused_since is not None


async def test_successful_last_request_clears_refusal_time(tank) -> None:
    _refuse_countdown(tank)
    assert await tank.poll(780, Mode_Run=3, left=120) == ["ask"]
    assert tank.entry.runtime_data._refused_since is not None
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll(left=90) == ["ask"]
    assert tank.entry.runtime_data._refused_since is None


async def test_shutdown_skips_request_without_counting_it_as_sent(tank) -> None:
    coordinator = tank.entry.runtime_data
    with patch.object(coordinator, "_shutdown_requested", True):
        assert not await coordinator._async_request(lambda attrs: {"Countdown_Feed": ASK})


async def test_missing_countdown_resets_its_age(tank) -> None:
    coordinator = tank.entry.runtime_data
    await tank.poll(Mode_Run=3, left=870)
    first = coordinator._reported_at["Countdown_Feed"]
    del tank.report["Countdown_Feed"]
    await tank.poll()
    await tank.poll(left=870)
    assert coordinator._reported_at["Countdown_Feed"][1] > first[1]


async def test_poll_skipped_after_write_keeps_refusal_time(tank) -> None:
    coordinator = tank.entry.runtime_data
    _refuse_countdown(tank)
    assert await tank.poll(Mode_Run=3, left=870) == ["ask"]
    since = coordinator._refused_since
    assert since is not None
    tank.cloud.async_set_attrs.side_effect = None

    async def read(did):
        await tank.select("Normal")
        return {"attr": dict(tank.report)}

    tank.cloud.async_get_device_status.side_effect = read
    assert await tank.poll() == ["end"]
    assert coordinator._refused_since == since


async def test_refusal_counts_from_the_first_failed_request(tank) -> None:
    await _longer_from_the_phone(tank)
    _refuse_countdown(tank)
    assert await tank.poll(left=600) == ["ask"]
    for _ in range(17):  # After 510 seconds the last request goes out with 90 seconds left
        assert await tank.poll() == ["ask"]
    assert await tank.poll() == ["end"]


async def test_refusal_continues_while_the_tank_is_offline(tank) -> None:
    await _longer_from_the_phone(tank)
    _refuse_countdown(tank)
    assert await tank.poll(left=600) == ["ask"]
    tank.cloud.async_is_online.return_value = False
    for _ in range(10):
        assert await tank.poll() == []
    tank.cloud.async_is_online.return_value = True
    for _ in range(7):
        assert await tank.poll() == ["ask"]
    assert await tank.poll() == ["end"]


@pytest.mark.parametrize("tank", [True], indirect=True)
async def test_failed_clock_sync_starts_a_refusal(tank) -> None:
    await _longer_from_the_phone(tank)
    tank.entry.runtime_data._clock_due = None
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    [sync] = await tank.poll(left=600)
    assert "Time" in sync
    _refuse_countdown(tank)
    assert await tank.poll(510) == ["ask"]
    assert await tank.poll() == ["end"]


@pytest.mark.parametrize("tank", [True], indirect=True)
async def test_time_spent_setting_the_clock_counts_during_a_refusal(tank) -> None:
    await _longer_from_the_phone(tank)
    _refuse_countdown(tank)
    assert await tank.poll(left=600) == ["ask"]

    async def _send(attrs, did) -> None:
        if "Time" in attrs:
            tank.freezer.tick(10)
        elif "Countdown_Feed" in attrs:
            raise GizwitsCloudError("busy")

    tank.cloud.async_set_attrs.side_effect = _send
    tank.entry.runtime_data._clock_due = None
    sync, ask = await tank.poll(500)
    assert "Time" in sync and ask == "ask"
    assert await tank.poll() == ["end"]


def _duration(units=12):
    return bytes([20, units, *FEED[2:]]).hex()


async def test_stalled_countdown_and_two_cloud_refusals_cut_phone_hour_by_57_minutes(tank) -> None:
    assert await tank.poll(750, Mode_Run=3, left=150) == ["ask"]
    # At 780 the phone starts an hour. Only the new setting reaches the cloud.
    hour = find("feeding_duration").write(NORMAL, "60 min")["Manual_Feed"]
    assert await tank.poll(30, left=120, Manual_Feed=hour.hex()) == ["ask"]
    _refuse_countdown(tank)
    # No polls at 810, 840 or 870. The cloud still shows two minutes at 900.
    assert await tank.poll(120) == ["ask"]  # 900, first refusal
    assert await tank.poll() == ["ask"]  # 930, second refusal with 90 seconds left by the estimate
    assert await tank.poll() == ["end"]  # 960, three minutes into the hour


async def test_stalled_countdown_and_phone_restart_at_second_cloud_refusal_cost_59_minutes_30_seconds(tank) -> None:
    assert await tank.poll(750, Mode_Run=3, left=150) == ["ask"]
    for _ in range(4):  # 780 to 870. The cloud keeps showing two minutes.
        assert await tank.poll(left=120) == ["ask"]
    _refuse_countdown(tank)
    assert await tank.poll() == ["ask"]  # 900
    hour = find("feeding_duration").write(NORMAL, "60 min")["Manual_Feed"]
    assert await tank.poll(Manual_Feed=hour.hex()) == ["ask"]  # 930, phone restart
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll() == ["end"]  # 960, still no new countdown


async def test_same_duration_during_a_refusal_cannot_be_told_apart(tank) -> None:
    assert await tank.poll(600, left=300, Mode_Run=3) == ["ask"]
    _refuse_countdown(tank)
    assert await tank.poll() == ["ask"]
    # Stop and start another 15 minutes on the phone at 800 seconds, between polls.
    assert await tank.poll(320) == ["ask"]
    assert await tank.poll() == ["end"]  # 720 seconds too soon


async def test_stale_normal_allows_edit_without_extending_the_feeding(tank) -> None:
    tank.cloud.async_get_device_status.side_effect = lambda did: {"attr": dict(tank.report), "age": 0}
    assert await tank.poll(Mode_Run=0) == []
    await tank.entry.runtime_data.async_write(lambda a: find("feeding_duration").write(a, "360 min"))
    # The setting takes two more polls to show up after the hold expires.
    assert await tank.poll(Mode_Run=3) == ["ask"]
    _refuse_countdown(tank)
    assert await tank.poll() == ["ask"]
    for _ in range(28):
        assert await tank.poll(Mode_Run=3, Manual_Feed=_duration(72)) == ["ask"]
    assert await tank.poll() == ["end"]


@pytest.mark.parametrize("legacy", [True, False])
async def test_reload_during_refusal_cannot_infer_a_phone_start(hass, tank, legacy) -> None:
    tank.cloud.async_get_device_status.side_effect = lambda did: {"attr": dict(tank.report), "age": 0}
    assert await tank.poll(720, Mode_Run=3, left=0) == ["ask"]
    _refuse_countdown(tank)
    saved = dict(tank.entry.runtime_data._memory)
    if legacy:
        del saved["_feeding_seconds"]
    with patch("custom_components.maxspect.coordinator.Store.async_load", return_value={"memory": saved}):
        await hass.config_entries.async_reload(tank.entry.entry_id)
    for _ in range(7):
        assert await tank.poll(Manual_Feed=FEED.hex() if legacy else _duration()) == ["ask"]
    assert await tank.poll() == ["end"]


async def test_one_microsecond_in_first_report_after_sleep(tank) -> None:
    _refuse_countdown(tank)
    assert await tank.poll(30, Mode_Run=3) == ["ask"]

    async def sync():
        tank.freezer.tick(timedelta(microseconds=1))

    with patch.object(tank.entry.runtime_data, "_async_sync_clock", sync):
        assert await tank.poll(3700, left=0, Manual_Feed=_duration()) == ["end"]


async def test_first_duration_seen_after_sleep_does_not_delay_zero(tank) -> None:
    """The first request timed out. While asleep the tank fed for five minutes and reached zero."""
    _refuse_countdown(tank)
    assert await tank.poll(15, Mode_Run=3) == ["ask"]
    shorter = find("feeding_duration").write(NORMAL, "5 min")["Manual_Feed"]
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll(1287, left=0, Manual_Feed=shorter.hex()) == ["end"]


async def test_late_duration_report_leaves_time_for_the_last_request(tank) -> None:
    """A long gap loses evidence. A changed setting cannot cancel the last-request mark."""
    assert await tank.poll(100, Mode_Run=3, left=800) == ["ask"]
    _refuse_countdown(tank)
    assert await tank.poll(33, left=770) == ["ask"]
    hour = find("feeding_duration").write(NORMAL, "60 min")["Manual_Feed"]
    assert await tank.poll(664, Manual_Feed=hour.hex()) == ["ask"]
    assert await tank.poll(3496) == ["ask"]  # the old countdown has run out during the refusal
    assert await tank.poll(33) == ["end"]


@pytest.mark.parametrize("fault", ["read", "offline", "normal"])
async def test_last_poll_outage_until_normal_is_accepted_and_confirmed(tank, fault) -> None:
    await _longer_from_the_phone(tank)
    assert await tank.poll(left=65) == ["ask"]
    status = tank.cloud.async_get_device_status.side_effect
    accepted = []

    async def send(attrs, did):
        if fault == "normal":
            raise GizwitsCloudError("busy")
        accepted.append(attrs)

    tank.cloud.async_set_attrs.side_effect = send
    if fault == "read":
        tank.cloud.async_get_device_status.side_effect = GizwitsCloudError("busy")
    if fault == "offline":
        tank.cloud.async_is_online.return_value = False
    for _ in range(6):
        assert await tank.poll(left=35) == (["end"] if fault == "normal" else [])
        assert tank.end_is_stored and not accepted
    fault = None
    tank.cloud.async_get_device_status.side_effect = status
    tank.cloud.async_is_online.return_value = True
    assert await tank.poll() == ["end"]
    assert accepted == [{"Mode_Run": 0}] and tank.end_is_stored
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored


async def test_countdown_runs_on_while_every_request_fails(tank) -> None:
    """The tank answered, and from then on the cloud refuses countdown requests but accepts Normal."""
    await _longer_from_the_phone(tank)
    _refuse_countdown(tank)
    assert await tank.poll(left=20880) == ["ask"]
    assert await tank.poll(20790) == ["ask"]
    assert await tank.poll() == ["end"]
    # That Normal got lost: the next poll sends it again
    assert await tank.poll() == ["end"]
    assert await tank.poll(Mode_Run=0) == [] and not tank.end_is_stored


async def test_longer_feeding_during_refused_requests_is_ended_early(tank) -> None:
    """The cloud still shows the old duration and countdown, so the phone start goes unseen."""
    assert await tank.poll(10, left=890, Mode_Run=3) == ["ask"]
    assert await tank.poll(600, left=290) == ["ask"]
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    assert await tank.poll() == ["ask"]
    # One hour was started on the phone in between, and the cloud still has the countdown from before it
    assert await tank.poll(310) == ["ask"]
    assert await tank.poll() == ["end"]


async def test_cloud_that_takes_the_last_request_again_keeps_the_feeding(tank) -> None:
    """The countdown ran out while every request failed. The tank is asked once more before the feeding ends."""
    await _longer_from_the_phone(tank)
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    assert await tank.poll(left=3000) == ["ask"]
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll(2950) == ["ask"]
    assert await tank.poll(left=9000) == ["ask"]
    assert await tank.poll() == ["ask"]


async def test_request_that_timed_out_can_have_reached_the_tank(tank) -> None:
    """New countdowns come in although every request fails here, so there is much time left."""
    await _longer_from_the_phone(tank)
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("no answer")
    for left in range(20880, 100, -3000):
        assert await tank.poll(3000, left=left) == ["ask"]
    # So one lost answer does not end it either
    assert await tank.poll() == ["ask"]


async def test_own_feeding_of_a_tank_that_fell_silent_ends_one_poll_later(tank) -> None:
    """The price of waiting for a second silence. A refusal that is over does not count."""
    tank.cloud.async_set_attrs.side_effect = GizwitsCloudError("busy")
    assert await tank.poll(10, left=800, Mode_Run=3) == ["ask"]
    tank.cloud.async_set_attrs.side_effect = None
    assert await tank.poll() == ["ask"]
    assert await tank.poll(left=700) == ["ask"]
    # Not a word from the tank after that
    assert await tank.poll(900) == ["ask"]
    assert await tank.poll() == ["ask"]
    assert await tank.poll() == ["end"]


def test_countdown_of_another_feeding_does_not_run_on(at) -> None:
    """Requests failed long before this feeding, and it is first seen after its end: the tank is asked once."""
    end, start = find("run_mode").write(NORMAL | {"Countdown_Feed": bytes([0, 0, 5, 0])}, "Feeding")
    at(20 * 60)
    old = {"Countdown_Feed": bytes([0, 0, 5, 0]), "_refused_for": 9000, "_same_for": {"Countdown_Feed": 9000}}
    assert poll(NORMAL | end | start | old)[1] == {"Countdown_Feed": ASK, "_feeding_seen": True}


async def test_silent_tank_ends_feeding_at_first_overdue_poll_after_four_silent_polls(tank) -> None:
    """A tank that told no countdown during the whole feeding ends as before: the silence counts from the start."""
    tank.report["Countdown_Feed"] = "00000500"
    tank.entry.runtime_data._memory["_countdown_before"] = "00000500"
    assert await tank.poll(25, Mode_Run=3) == ["ask"]
    for _ in range(3):
        assert await tank.poll() == ["ask"]
    assert await tank.poll(15 * 60) == ["end"]


@pytest.mark.parametrize("early", [True, False])
@pytest.mark.parametrize("option", ["Normal", "Off"])
async def test_feeding_ends_also_when_a_change_by_hand_does_not_arrive(
    hass, mock_gizwits_cloud, freezer, option, early
) -> None:
    """With the real coordinator: the cloud accepts the change, the tank misses it."""
    cloud, report = mock_gizwits_cloud, {"Mode_Run": 0, "Manual_Feed": FEED.hex()}
    cloud.async_get_device_status.side_effect = lambda did: {"attr": dict(report)}
    data = {key: value for key, value in GYRE_CONFIG_DATA.items() if key not in ("host", "port")}
    entry = MockConfigEntry(
        domain=DOMAIN, data=data | {CONF_CLOUD_PRODUCT_KEY: TG_KEY}, options={"clock_sync": False}, unique_id="tank"
    )
    run_mode = find("run_mode")

    async def later(seconds: int) -> list[dict]:
        cloud.async_set_attrs.reset_mock()
        freezer.tick(seconds)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        return [args.args[0] for args in cloud.async_set_attrs.await_args_list]

    with patch.dict("custom_components.maxspect.coordinator.PRODUCTS", {DEVICE_TYPE_AQUARIUM_SYS: PRODUCT}):
        await setup_integration(hass, entry)
        coordinator = entry.runtime_data
        await coordinator.async_write(lambda attrs: run_mode.write(attrs, "Feeding"))
        report["Mode_Run"] = 3
        await later(180 if early else 15 * 60 + 40)
        await coordinator.async_write(lambda attrs: run_mode.write(attrs, option))
        await later(10)  # the change still counts here
        # This tank tells no countdown at all: after the end it is asked once more before it gets its Normal
        assert await later(15) == [{"Countdown_Feed": ASK.hex()}]
        if not early:
            assert await later(30) == [{"Mode_Run": 0}]
        cloud.async_is_online.return_value = False
        assert await later(15 * 60) == []
        cloud.async_is_online.return_value = True
        assert await later(30) == [{"Mode_Run": 0}]
        report["Mode_Run"] = 0
        cloud.async_is_online.return_value = False
        assert await later(30) == []
        assert coordinator.attrs["_feeding_until"] == 0
        await hass.config_entries.async_unload(entry.entry_id)


def test_countdown() -> None:
    ask = bytes([1, 0, 0, 0])
    assert poll({"Mode_Run": 3}) == {"Countdown_Feed": ask}  # NG:1240
    assert poll({"Mode_Run": 2}) == {"Countdown_Water_Exchange": ask}  # NG:1244
    assert [poll({"Mode_Run": mode}) for mode in (None, 0, 1, 4)] == [None] * 4

    for key, name, mode in (
        ("feeding_time_left", "Countdown_Feed", 3), ("water_change_time", "Countdown_Water_Exchange", 2),
    ):
        read = find(key).read
        assert read({"Mode_Run": mode, name: bytes([0, 1, 2, 3])}) == 3723  # SetFeedTimeDialog.java:191
        assert read({"Mode_Run": mode, name: ask}) is None
        assert read({"Mode_Run": mode, name: bytes([0, 1, 60, 3])}) is None
        assert read({"Mode_Run": mode}) is None
        assert read({"Mode_Run": 0, name: bytes([0, 1, 2, 3])}) == 0
        assert read({name: bytes([0, 1, 2, 3])}) is None


def test_clock() -> None:
    """NG:1994."""
    now = datetime(2026, 12, 22, 14, 5, 9)
    assert PRODUCT.clock(now) == {"Time": bytes.fromhex("001a0c160e0509")}
    with patch("custom_components.maxspect.devices.tg.dt_util.now", return_value=now):
        assert find("sync_clock").write({}, None) == PRODUCT.clock(now)


# Reads


@pytest.mark.parametrize(
    ("key", "attrs", "value"),
    [
        ("run_mode", {"Mode_Run": 4}, None),
        ("feeding_duration", {"Manual_Feed": FEED}, "15 min"),
        ("feeding_duration", {"Manual_Feed": bytes(21)}, None),
        ("water_change_duration", {"Time_Water_Exchange": 12}, "120 min"),
        ("main_pump", {"Level_Main_Pump": bytes([0, 7])}, False),
        ("main_pump_level", {"Level_Main_Pump": bytes([0, 7])}, 7),
        ("flow_pumps", {"Mode_Wave_Pump": 0}, True),  # MW:332-344
        ("flow_pumps", {"Mode_Wave_Pump": 2}, False),
        ("flow_pumps", {"Mode_Wave_Pump": 1}, None),
        # NG:818, 0.2 s
        ("pump_a_mode", {"Maunal_Wave_Pump": bytes([7, 1, 1, 6, 2, 5, 1, 6])}, "Pulsing"),
        ("pump_b_mode", {"Maunal_Wave_Pump": bytes([6, 3, 1, 6, 5, 1, 6])}, None),
        ("pump_a_flow", {"Maunal_Wave_Pump": bytes([6, 0, 1, 11, 0, 1, 7])}, None),
        ("key_tone", {"bak5": 1}, True),
        ("low_water_alarm", {"bak8": 0}, False),
        ("refugium_light", lamp("0209001200"), {"on": True}),
        ("refugium_light", lamp("0309001200"), None),
        ("refugium_light_timer", lamp("0109001200"), False),
        ("refugium_light_start", lamp("02141e051e"), time(20, 30)),
        ("refugium_light_start", lamp("02181e051e"), None),
        ("refugium_light_duration", lamp("02141e051e"), 9),  # AL:483-487
        ("temperature_1", {"Temp_051": 25.5}, 25.5),
        ("temperature_2", {"Temp_052": 24.0}, 24.0),
        ("main_tank_too_warm", {"Level_High_051": True}, True),
        ("sump_tank_too_cold", {"Level_Low_052": True}, True),
        ("water_level_low", {"bak1": True}, True),
        ("firmware_update", {"bak7": 1}, True),
        ("firmware_update", {"bak7": 2}, False),
    ],
)
def test_read(key, attrs, value) -> None:
    kind = "Number" if key.endswith("_level") else None
    assert find(key, kind).read(attrs) == value


FLAGS = {
    # NG:1248-1252, 1264-1294
    "main_tank_too_cold": "Level_Low_051", "main_tank_too_warm": "Level_High_051",
    "sump_tank_too_cold": "Level_Low_052", "sump_tank_too_warm": "Level_High_052",
    "temperature_probe_error": "Level_Temp_Error_05", "water_level_low": "bak1",
    "pump_a_fault": "Push_A_Wave_Pump", "pump_b_fault": "Push_B_Wave_Pump", "skimmer_fault": "Push_Skimmer",
    "main_pump_fault": "Push_Main_Pump", "collection_cup_full": "Level_Water_01",
    # NG:917-927, SA:145-174
    "child_lock": "Switch_Child_Lock", "temperature_alarm_tone": "Switch_Buzzer_05",
    "skimmer_overflow_tone": "Switch_Buzzer_01", "water_level_tone": "Switch_Buzzer_02",
    "water_change_tone": "Switch_Buzzer_Water_Exchange",
}


@pytest.mark.parametrize(("key", "name"), FLAGS.items())
def test_flags_are_wired_to_their_own_value(key, name) -> None:
    for value in (True, False):
        assert find(key).read(dict.fromkeys(FLAGS.values(), not value) | {name: value}) is value


@pytest.mark.parametrize(
    ("key", "low", "high"),
    [
        ("main_pump_level", 1, 10), ("skimmer_level", 1, 10), ("refugium_light_duration", 1, 23),
        ("high_temperature_alarm", 26, 31), ("low_temperature_alarm", 20, 23),
    ],
)
def test_ranges(key, low, high) -> None:
    number = find(key, "Number")
    assert (number.native_min_value, number.native_max_value) == (low, high)


def test_alarm_reads() -> None:
    alarms = {"Temp_High_Alert_05": 28.5, "Temp_Low_Alert_05": 21.0}
    assert find("high_temperature_alarm").read(alarms) == 28.5
    assert find("low_temperature_alarm").read(alarms) == 21.0


def test_values_have_the_type_the_cloud_gives_them() -> None:
    """Types from the product's live schema. Without an entry a value is a whole number."""
    lengths = {
        "Serial_Number": 12, "Time": 7, "Level_Main_Pump": 2, "Maunal_Skimmer": 2, "Maunal_Wave_Pump": 19,
        "Manual_Feed": 21, "Countdown_Feed": 4, "Countdown_Water_Exchange": 4, "bak11": 10,
    }
    whole = {"Mode_Run", "Mode_Wave_Pump", "Time_Water_Exchange", "bak5", "bak6", "bak7", "bak8"}
    halves = {"Temp_051", "Temp_052", "Temp_High_Alert_05", "Temp_Low_Alert_05"}
    assert (PRODUCT.blobs, PRODUCT.bools, PRODUCT.floats) == (lengths, set(FLAGS.values()), halves)

    used = {"Time"}

    class Seen(dict):
        def get(self, name, default=None):
            used.add(name)
            return super().get(name, default)

    for mode in (0, 2, 3):  # the countdowns are only read in their own mode
        for item in PRODUCT.entities:
            item.read(Seen(Mode_Run=mode))
    PRODUCT.info(Seen())
    assert used == {*lengths, *whole, *halves, *FLAGS.values()}


def test_reads_survive_anything() -> None:
    rng = random.Random(1)
    for item in PRODUCT.entities:
        assert item.read({}) is None
    for _ in range(500):
        attrs = {name: rng.randbytes(length) for name, length in PRODUCT.blobs.items()}
        attrs["Maunal_Wave_Pump"] = bytes(rng.randrange(12) for _ in range(19))
        attrs |= {name: rng.randrange(256) for name in ("Mode_Run", "Mode_Wave_Pump", "bak5", "bak6", "bak7", "bak8")}
        attrs["Mode_Run"] %= 5
        for item in PRODUCT.entities:
            item.read(attrs), item.exists(attrs), item.usable(attrs)
            if item.extra:
                item.extra(attrs)
        PRODUCT.info(attrs), poll(attrs | {"_feeding_until": 1})


@pytest.mark.parametrize(
    ("bak6", "version", "exists"), [(46, "4.6", False), (47, "4.7", True), (50, "5.0", True), (None, None, True)]
)
def test_firmware(bak6, version, exists) -> None:
    """NG:281-329."""
    attrs = {} if bak6 is None else {"bak6": bak6}
    assert PRODUCT.info(attrs).get("sw_version") == version
    new = {item.key for item in PRODUCT.entities if not item.exists({"bak6": 46})}
    assert new == {
        "low_water_alarm", "water_level_low", "refugium_light", "refugium_light_timer", "refugium_light_start",
        "refugium_light_duration",
    }
    assert all(find(key).exists(attrs) is exists for key in new)


def test_serial_number() -> None:
    assert PRODUCT.info({"Serial_Number": b"T60A12345678"}) == {"serial_number": "T60A12345678"}
    assert PRODUCT.info({"Serial_Number": bytes(12)}) == PRODUCT.info({"Serial_Number": b"\xff" * 12}) == {}


def test_presets_say_what_they_change() -> None:
    for item in PRODUCT.entities:
        if isinstance(item, Button) and item.key.startswith("preset"):
            assert "alarms" in item.name

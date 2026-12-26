"""L260/L290 light. Expected bytes come from the app's code; the file and line are next to them."""

from datetime import datetime
import random

import pytest
import voluptuous as vol

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.maxspect.devices.base import Button, Number, Select, Sensor, Switch
from custom_components.maxspect.devices.mj2 import PRODUCT

NOW = datetime(2026, 12, 22, 15, 4, 5, tzinfo=dt_util.UTC)
STAMP = NOW.timestamp()
LOOP = {"quick_display": b"\2\0\0"}
CHANNELS = {"channel_1": 10, "channel_2": 20, "channel_3": 30, "channel_5": 50, "channel_7": 70, "channel_8": 80}


def auto(text: str) -> bytes:
    return bytes.fromhex(text).ljust(266, b"\0")


# 08:30 = 10,20,30,40,50,60 and 20:00 = dark: DataDecodeUtil.java:242-261
SCHEDULE = auto("1702" "01081E0A141E002800323C" "0214000000000000000000")
# 06:00 = 0, 08:00 = 5,20,50,0,95,100, 18:00 = 0
DAY = auto("2203" "0106000000000000000000" "0208000514320000005F64" "0312000000000000000000")


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch):
    monkeypatch.setattr(dt_util, "now", lambda *_: NOW)


def entity(kind, key):
    found = [e for e in PRODUCT.entities if type(e) is kind and e.key == key]
    assert len(found) == 1
    return found[0]


def read(kind, key, **attrs):
    return entity(kind, key).read(attrs)


def write(kind, key, attrs, value=None):
    return entity(kind, key).write(attrs, value)


def act(name, attrs, **data):
    action = PRODUCT.actions[name]
    return action.build(attrs, action.schema(data))


def lamp(mode=1, **values):
    return {
        "MODE": mode, "Tc": 4, **CHANNELS, "auto": SCHEDULE, "quick_display": bytes(3),
        "moon": bytes.fromhex("0100010002C80C"),
        "energy_saving": bytes.fromhex("00C9CACBCCCDCE0532CF"),
        **values,
    }


def without(attrs, key):
    return {name: value for name, value in attrs.items() if name != key}


def refused(call, *args, **kwargs):
    with pytest.raises(ServiceValidationError) as err:
        call(*args, **kwargs)
    return str(err.value)


SIX = [1, 2, 3, 4, 5, 6]
POINT = [{"time": "08:30", "values": [10, 20, 30, 40, 50, 60]}]

# Every control that needs the lamp on: its mode, then the write.
CONTROLS = {
    **{f"number {key}": (0, lambda a, k=key: write(Number, k, a, 1.0)) for key in CHANNELS},
    "auto_switch": (0, lambda a: write(Switch, "auto_switch", a, True)),
    "adjust_brightness": (0, lambda a: act("adjust_brightness", a, brightness=10)),
    "photo_preset": (3, lambda a: write(Select, "photo_preset", a, "LPS")),
    "photo_auto_return": (3, lambda a: write(Switch, "photo_auto_return", a, True)),
    "set_photo_light": (3, lambda a: act("set_photo_light", a, values=SIX)),
    "moonlight": (1, lambda a: write(Switch, "moonlight", a, True)),
    "moonlight_lunar_cycle": (1, lambda a: write(Switch, "moonlight_lunar_cycle", a, True)),
    "moonlight_color": (1, lambda a: write(Select, "moonlight_color", a, "Blue")),
    "moonlight_brightness": (1, lambda a: write(Number, "moonlight_brightness", a, 3.0)),
    "acclimation on": (1, lambda a: write(Switch, "acclimation", a, True)),
    "acclimation off": (1, lambda a: write(Switch, "acclimation", a, False)),
    "demo": (1, lambda a: write(Switch, "demo", a, True)),
    "start_demo": (1, lambda a: act("start_demo", a, loop=True)),
    "set_schedule": (1, lambda a: act("set_schedule", a, points=POINT)),
    "adjust_schedule": (1, lambda a: act("adjust_schedule", a, move=5)),
    "preview_light": (1, lambda a: act("preview_light", a, values=SIX)),
    "color_temperature": ((0, 1), lambda a: write(Number, "color_temperature", a, 9.0)),
    "easy_setup": ((0, 1), lambda a: act("easy_setup", a, mode="auto", species="sps")),
    "mode": (range(10), lambda a: write(Select, "mode", a, "Auto")),
}


@pytest.mark.parametrize("name", CONTROLS)
def test_control_only_works_in_its_mode(name) -> None:
    modes, call = CONTROLS[name]
    modes = {modes} if isinstance(modes, int) else set(modes)
    for mode in range(10):
        attrs = lamp(mode)
        if mode in modes - {2}:
            assert call(attrs)
            if name in ("demo", "start_demo"):
                assert call(attrs | LOOP)
            else:
                assert "demo" in refused(call, attrs | LOOP)
            assert call(without(attrs, "quick_display"))
        else:
            message = refused(call, attrs)
            assert ("off" in message) == (mode == 2)
    assert "not known" in refused(call, without(lamp(), "MODE"))


# --- power and mode ----------------------------------------------------------

@pytest.mark.parametrize(("attrs", "expected"), [
    # GosMJ2CloudLightControlActivity.java:2794-2822
    ({"MODE": 2, "_last_mode": 1}, 1),
    ({"MODE": 2, "_last_mode": 0}, 0),
    ({"MODE": 2, "_last_mode": 3}, 0),
    ({"MODE": 2}, 0),
    ({"MODE": 2, "_last_mode": 1, "quick_display": b"\1\0\0"}, 1),
    ({}, 0),
    # Already on: nothing changes, also not for an automation that finds a demo running
    ({"MODE": 1, **LOOP}, 1),
    ({"MODE": 0, "_last_mode": 1}, 0),
    ({"MODE": 1, "_last_mode": 0}, 1),
    ({"MODE": 3, "_last_mode": 1}, 3),
    ({"MODE": 5, "_last_mode": 1}, 1),
])
def test_power_on(attrs, expected) -> None:
    assert PRODUCT.power(attrs, True) == {"MODE": expected}


def test_power_off_always_works() -> None:
    for attrs in ({}, *(lamp(mode) for mode in range(10))):
        assert PRODUCT.power(attrs, False) == {"MODE": 2}
        # Off first: a failed stop must not prevent it
        assert PRODUCT.power(attrs | LOOP, False) == [{"MODE": 2, "_demo_until": 0}, {"quick_display": bytes(3)}]


def test_is_on_and_remember() -> None:
    assert PRODUCT.is_on({}) is None
    assert [PRODUCT.is_on({"MODE": mode}) for mode in range(4)] == [True, True, False, True]
    assert [PRODUCT.remember({"MODE": mode}) for mode in range(4)] == [{"_last_mode": 0}, {"_last_mode": 1}, {}, {}]
    assert PRODUCT.remember({}) == {}


@pytest.mark.parametrize(("option", "mode"), [("Manual", 0), ("Auto", 1), ("Photo mode", 3)])
def test_mode(option, mode) -> None:
    # GosMJ2CloudLightControlActivity.java:1949-1971 and 1604-1653
    assert write(Select, "mode", lamp(), option) == {"MODE": mode}
    assert read(Select, "mode", MODE=mode) == option
    assert read(Sensor, "mode", MODE=mode) == option


def test_mode_without_choice() -> None:
    assert read(Select, "mode") is read(Sensor, "mode") is read(Select, "mode", MODE=2) is None
    assert read(Sensor, "mode", MODE=2) == "Off"
    assert PRODUCT.enums["MODE"][2:5] == ("shutDown", "photograph", "clouds")


# --- manual ------------------------------------------------------------------

@pytest.mark.parametrize("key", CHANNELS)
def test_channel_carries_the_rest(key) -> None:
    # GosMJ2ManualFragment.java:834-858, GosBaseActivity.java:480-488
    call = CONTROLS[f"number {key}"][1]
    assert call(lamp(0)) == {"Tc": 4, **CHANNELS, key: 1}
    for name in ("Tc", *CHANNELS):
        for attrs in (without(lamp(0), name), lamp(0, **{name: 101})):
            if name == key:
                assert call(attrs)
            else:
                refused(call, attrs)
    refused(call, lamp(0, Tc=10))


def test_color_temperature() -> None:
    # GosMJ2CloudLightControlActivity.java:2765
    assert write(Number, "color_temperature", lamp(0, Tc=200), 9.0) == {"Tc": 9}
    assert [read(Number, "color_temperature", Tc=value) for value in (0, 9, 10)] == [0, 9, None]


def test_plain_switches() -> None:
    # GosMJ2ManualFragment.java:550, Mj2PhotoModeActivity.java:583-610,
    # GosMJ2CloudLightControlActivity.java:3553-3607
    for on in (True, False):
        assert write(Switch, "auto_switch", lamp(0), on) == {"jump_btn": on}
        assert write(Switch, "photo_auto_return", lamp(3), on) == {"BK2": on}
        for attrs in ({}, lamp(2), lamp(**LOOP)):
            assert write(Switch, "key_sound", attrs, on) == {"BK1": on}
    assert read(Switch, "auto_switch", jump_btn=True) is True
    assert read(Switch, "photo_auto_return", BK2=False) is False
    assert read(Switch, "key_sound") is None


@pytest.mark.parametrize(("change", "expected"), [
    # The levels the app shows after it saved: Mj2manualPowerActivity.java:885-965, also for a channel at 0
    (10, [10, 30, 40, 60, 80, 90]), (-25, [0, 0, 5, 25, 45, 55]), (0, [0, 20, 30, 50, 70, 80]),
    (100, [100] * 6), (-100, [0] * 6),
])
def test_adjust_brightness(change, expected) -> None:
    attrs = lamp(0, channel_1=0)
    assert act("adjust_brightness", attrs, brightness=change) == {"Tc": 4, **dict(zip(CHANNELS, expected))}
    for name in ("Tc", *CHANNELS):
        refused(act, "adjust_brightness", without(attrs, name), brightness=change)


# --- photo -------------------------------------------------------------------

def test_photo() -> None:
    # Mj2PhotoModeActivity.java:75-76 and 617-651, own values SetMj2PhotoCustomDialog.java:1406-1408
    presets = {"LPS": bytes([100, 100, 100, 0, 13, 0, 17, 4]), "SPS": bytes([60, 80, 70, 0, 70, 0, 70, 10])}
    for name, values in presets.items():
        assert write(Select, "photo_preset", lamp(3), name) == {"photo_lighting": values}
        assert read(Select, "photo_preset", photo_lighting=values) == name
    assert read(Select, "photo_preset", photo_lighting=bytes(8)) == "Custom"
    assert read(Select, "photo_preset") is None
    assert "set_photo_light" in refused(write, Select, "photo_preset", lamp(3), "Custom")
    assert act("set_photo_light", lamp(3), values=SIX) == {"photo_lighting": bytes([1, 2, 3, 0, 4, 0, 5, 6])}


# --- moonlight ---------------------------------------------------------------

@pytest.mark.parametrize(("kind", "key", "value", "expected"), [
    # SetE8LightModelDialog.java:225-230, 259-313 and 471-514
    (Switch, "moonlight", False, "0000010002C80C"),
    (Switch, "moonlight", True, "0100010002C80C"),
    (Switch, "moonlight_lunar_cycle", True, "0101010002C80C"),
    (Switch, "moonlight_lunar_cycle", False, "0100010002C80C"),
    (Select, "moonlight_color", "Blue", "0100010002C80C"),
    (Select, "moonlight_color", "Warm White", "0100000102C80C"),
    (Number, "moonlight_brightness", 5.0, "0100010005C80C"),
])
def test_moon_changes_only_its_bytes(kind, key, value, expected) -> None:
    assert write(kind, key, lamp(), value) == {"moon": bytes.fromhex(expected)}
    after = entity(kind, key).read({"moon": bytes.fromhex(expected)})
    assert after == value
    refused(write, kind, key, without(lamp(), "moon"), value)


def test_moon_reads() -> None:
    children = [
        entity(Switch, "moonlight_lunar_cycle"), entity(Select, "moonlight_color"),
        entity(Number, "moonlight_brightness"),
    ]
    for moon, usable in (("00", [False] * 3), ("0100", [True] * 3), ("0101", [True, True, False])):
        attrs = {"moon": bytes.fromhex(moon).ljust(7, b"\0")}
        assert [child.usable(attrs) for child in children] == usable
    assert all(child.usable({}) for child in children)
    assert read(Select, "moonlight_color", moon=bytes([1, 0, 1, 1, 0, 0, 0])) is None
    assert read(Number, "moonlight_brightness", moon=bytes([1, 0, 1, 0, 6, 0, 0])) is None
    # SetE8LightModelDialog.java:434-462
    assert [read(Sensor, "lunar_day", moon=bytes([1, 1, 1, 0, 3, 0, day])) for day in (0, 12, 31)] == [1, 12, 30]


# --- acclimation -------------------------------------------------------------

def test_acclimation() -> None:
    # SetE8AdaptModeDialog.java:604-635
    off = lamp()
    assert write(Switch, "acclimation", off, True) == {"energy_saving": bytes.fromhex("03C9CACBCCCDCE0532CF")}
    kept = off
    for key, value in (("acclimation_days", 10.0), ("acclimation_start", 60.0)):
        change = write(Number, key, kept, value)
        assert change == {f"_{key}": value}
        kept = kept | change
        assert entity(Number, key).read(kept) == value
    on = write(Switch, "acclimation", kept, True)
    assert on == {"energy_saving": bytes.fromhex("03C9CACBCCCDCE0A3CCF")}
    assert write(Switch, "acclimation", kept | on, False) == {"energy_saving": bytes.fromhex("00C9CACBCCCDCE0532CF")}
    assert write(Number, "acclimation_days", kept | on, 30.0) == {
        "energy_saving": bytes.fromhex("03C9CACBCCCDCE1E3CCF"), "_acclimation_days": 30,
    }
    assert "Auto" in refused(write, Number, "acclimation_days", kept | on | {"MODE": 0}, 30.0)
    # On again uses what the lamp has, not the kept value
    assert write(Switch, "acclimation", on | {"MODE": 1, "_acclimation_days": 7}, True) == on


def test_acclimation_refuses_unknown_values() -> None:
    for key in ("acclimation_days", "acclimation_start"):
        refused(write, Number, key, without(lamp(), "energy_saving"), 50.0)
    for on in (True, False):
        refused(write, Switch, "acclimation", without(lamp(), "energy_saving"), on)
    empty = lamp(energy_saving=bytes(10))
    assert "days" in refused(write, Switch, "acclimation", empty, True)
    assert write(Switch, "acclimation", empty, False) == {"energy_saving": bytes([0] * 7 + [5, 50, 0])}


@pytest.mark.parametrize(("key", "at", "low", "high"), [
    ("acclimation_days", 7, 5, 30), ("acclimation_start", 8, 50, 90),
])
def test_acclimation_ranges(key, at, low, high) -> None:
    number = entity(Number, key)
    assert (number.native_min_value, number.native_max_value) == (low, high)
    for value, shown in ((low - 1, None), (low, low), (high, high), (high + 1, None)):
        data = bytearray(10)
        data[at] = value
        assert number.read({"energy_saving": bytes(data)}) == shown


@pytest.mark.parametrize(("days", "start", "left", "percent"), [
    # SetE8AdaptModeDialog.java:119-137: 100 - ((100 - start) / days) * left, rounded
    (10, 60, 10, 60), (10, 60, 5, 80), (10, 60, 0, 100), (30, 50, 7, 88), (30, 50, 5, 92), (0, 60, 5, 60),
    (10, 60, 200, 0),
])
def test_acclimation_progress(days, start, left, percent) -> None:
    attrs = {"energy_saving": bytes([3, 0, 0, 0, 0, 0, 0, days, start, left])}
    assert entity(Sensor, "acclimation_brightness").read(attrs) == percent
    assert entity(Sensor, "acclimation_days_left").read(attrs) == left
    attrs = {"energy_saving": b"\0" + attrs["energy_saving"][1:]}
    assert entity(Sensor, "acclimation_brightness").read(attrs) is None
    assert entity(Sensor, "acclimation_days_left").read(attrs) is None


# --- schedule ----------------------------------------------------------------

def test_set_schedule() -> None:
    # GosMJ2AutoFragment.java:3688-3830, DataDecodeUtil.java:242-261
    points = [{"time": "20:00", "level": 0}, *POINT]
    assert act("set_schedule", lamp(), points=points) == {"Tc": 4, "auto": SCHEDULE}
    assert act("set_schedule", lamp(Tc=10), points=points, color_temperature=0) == {"Tc": 0, "auto": SCHEDULE}
    refused(act, "set_schedule", lamp(Tc=10), points=points)
    refused(act, "set_schedule", without(lamp(), "Tc"), points=points)
    refused(act, "set_schedule", lamp(), points=points * 2)
    refused(act, "set_schedule", lamp(), points=[{"time": "08:00", "values": [1] * 8}])
    with pytest.raises(vol.Invalid):
        act("set_schedule", lamp(), points=points, color_temperature=10)


@pytest.mark.parametrize("count", [1, 12])
def test_schedule_goes_round(count) -> None:
    points = [{"time": f"{2 * n:02d}:{n:02d}", "values": [n, 2, 3, 4, 5, 100]} for n in range(count)]
    sent = act("set_schedule", lamp(), points=points)
    assert len(sent["auto"]) == 266
    assert sent["auto"][:2] == bytes([count * 11 + 1, count])
    schedule = entity(Sensor, "schedule")
    assert schedule.read(sent) == count
    assert schedule.extra(sent) == {"points": points}


@pytest.mark.parametrize(("value", "count"), [
    (None, None),
    (bytes(266), 0),
    (auto("0C00"), 0),
    (auto("0C01" "0118000102030005000708"), 1),  # 24:00, which the app can store
    (auto("0C01" "0118010102030005000708"), None),
    (auto("0C01" "01083C0102030005000708"), None),
    (auto("0C01" "0108006502030005000708"), None),
    (bytes([255]) * 266, None),
    (auto("0C19"), None),  # 25 points do not fit in the value
])
def test_schedule_read(value, count) -> None:
    attrs = {} if value is None else {"auto": value}
    schedule = entity(Sensor, "schedule")
    assert schedule.read(attrs) == count
    points = schedule.extra(attrs)["points"]
    assert points == ([{"time": "00:00", "values": [1, 2, 3, 5, 7, 8]}] if count else [])
    if not count:
        refused(act, "adjust_schedule", without(lamp(), "auto") | attrs, brightness=1)


@pytest.mark.parametrize(("change", "expected"), [
    # Mj2AutoPowerActivity.java:1145-1283: a channel at 0 stays 0, others stay in 0-100
    ({"brightness": 10}, "0106000000000000000000" "0208000F1E3C0000006464" "0312000000000000000000"),
    ({"brightness": -10}, "0106000000000000000000" "020800000A28000000555A" "0312000000000000000000"),
    # Mj2AutoPowerActivity.java:2144-2218, over midnight
    ({"move": 30}, "01061E0000000000000000" "02081E0514320000005F64" "03121E0000000000000000"),
    ({"move": -420}, "0101000514320000005F64" "020B000000000000000000" "0317000000000000000000"),
    ({"move": 420}, "0101000000000000000000" "020D000000000000000000" "030F000514320000005F64"),
    # Mj2AutoPowerActivity.java:2222-2448
    ({"stretch": 120}, "0106000000000000000000" "0208140514320000005F64" "0314000000000000000000"),
    ({"stretch": -120}, "0106000000000000000000" "0207280514320000005F64" "0310000000000000000000"),
    # Mj2AutoPowerActivity.java:2380-2390: at least 5 minutes between points
    ({"stretch": -710}, "0106000000000000000000" "0206050514320000005F64" "03060A0000000000000000"),
    # The end passes midnight and becomes the first point
    ({"stretch": 420}, "0101000000000000000000" "0206000000000000000000" "03090A0514320000005F64"),
])
def test_adjust_schedule(change, expected) -> None:
    assert act("adjust_schedule", lamp(auto=DAY), **change) == {"auto": auto("2203" + expected)}


def test_stretch_a_day_that_ends_at_24() -> None:
    # Mj2AutoPowerActivity.java:2356-2390 counts with minute 1440: 14:00-24:00 becomes 14:00-22:00
    late = auto("2203" "010E000000000000000000" "0216000514320000005F64" "0318000000000000000000")
    assert act("adjust_schedule", lamp(auto=late), stretch=-120) == {
        "auto": auto("2203" "010E000000000000000000" "0214180514320000005F64" "0316000000000000000000")
    }
    # The end passes midnight and becomes the first point
    assert act("adjust_schedule", lamp(auto=late), stretch=60) == {
        "auto": auto("2203" "0101000000000000000000" "020E000000000000000000" "0316300514320000005F64")
    }


def test_stretch_after_a_move_to_midnight() -> None:
    # The day ends at 24:00, which is stored as 00:00 and sorts first. It is still the end: 14:00-22:00.
    day = auto("2203" "010C000000000000000000" "0214000514320000005F64" "0316000000000000000000")
    moved = act("adjust_schedule", lamp(auto=day), move=120)
    assert moved == {
        "auto": auto("2203" "0100000000000000000000" "020E000000000000000000" "0316000514320000005F64")
    }
    assert act("adjust_schedule", lamp(**moved), stretch=-120) == {
        "auto": auto("2203" "010E000000000000000000" "0214180514320000005F64" "0316000000000000000000")
    }
    # The same dark point is the start of a day that ends dark
    whole = auto("2D04" "0100000000000000000000" "0206000000000000000000" "030C000514320000005F64"
                 "0414000000000000000000")
    assert act("adjust_schedule", lamp(auto=whole), stretch=-120) == {
        "auto": auto("2D04" "0100000000000000000000" "0205180000000000000000" "030A300514320000005F64"
                     "0412000000000000000000")
    }


def test_the_same_point_twice_counts_once() -> None:
    # Easy setup of the app stores the middle twice for a day of exactly 4 hours
    twice = auto("2D04" "0106000000000000000000" "0208000514320000005F64" "0308000514320000005F64"
                 "040A000000000000000000")
    assert entity(Sensor, "schedule").read({"auto": twice}) == 3
    assert act("adjust_schedule", lamp(auto=twice), move=30) == {
        "auto": auto("2203" "01061E0000000000000000" "02081E0514320000005F64" "030A1E0000000000000000")
    }


def test_adjust_schedule_refusals() -> None:
    for change in (720, -711, -1439, 1439):
        refused(act, "adjust_schedule", lamp(auto=DAY), stretch=change)
    # 5 minutes between the last points would go past one day
    late = auto(
        "2D04" "0100000000000000000000" "0217320000000000000000" "0317330000000000000000" "0417340000000000000000"
    )
    refused(act, "adjust_schedule", lamp(auto=late), stretch=7)
    # Light from 16:00 to 02:00: the first and the last point move, so the light would get longer and not shorter
    overnight = auto(
        "2D04" "0102000000000000000000" "0210000000000000000000" "0312000514320000005F64" "0417000514320000005F64"
    )
    for change in (-60, 60):
        with pytest.raises(ServiceValidationError, match="the opposite"):
            act("adjust_schedule", lamp(auto=overnight), stretch=change)
    one = auto("0C01" "0108000102030005000708")
    refused(act, "adjust_schedule", lamp(auto=one), stretch=10)
    same = auto("1702" "0108000102030005000708" "0208000102030005000709")
    for change in ({"stretch": 10}, {"move": 10}, {"brightness": 1}):
        refused(act, "adjust_schedule", lamp(auto=same), **change)
    full = bytes([9, 24]) + b"".join(bytes([n + 1, n, 0]) + bytes(8) for n in range(24))
    refused(act, "adjust_schedule", lamp(auto=full), move=1)
    for data in ({}, {"move": 1, "stretch": 1}, {"brightness": 101}, {"move": 1440}):
        with pytest.raises(vol.Invalid):
            act("adjust_schedule", lamp(), **data)


# --- easy setup --------------------------------------------------------------

@pytest.mark.parametrize(("species", "level"), [
    # Mj2QuicklySetUpActivity1.java:36
    ("sps", 100), ("lps", 80), ("soft_coral", 60), ("sps_lps", 80), ("soft_coral_lps", 70), ("fish_only", 60),
])
def test_easy_setup_manual(species, level) -> None:
    # Mj2QuicklySetUpActivity2.java:193-232
    assert act("easy_setup", lamp(), mode="manual", species=species) == {
        "MODE": 0, "Tc": 4, **dict.fromkeys(CHANNELS, level),
    }


FULL, DIM, DARK = "6464640064006464", "5050500050005050", "0000000000000000"


@pytest.mark.parametrize(("sunrise", "sunset", "expected"), [
    # Mj2QuicklySetUpActivity3.java:445-640
    ("06:00", "18:00", "4306" f"010600{DARK}" f"020700{DIM}" f"030800{FULL}"
                       f"041000{FULL}" f"051100{DIM}" f"061200{DARK}"),
    # Exactly 4 hours: the app sends the middle point twice
    ("06:00", "10:00", "3805" f"010600{DARK}" f"020700{DIM}" f"030800{FULL}" f"040900{DIM}" f"050A00{DARK}"),
    # Over midnight: sorted by time of day
    ("14:00", "01:00", "4306" f"010000{DIM}" f"020100{DARK}" f"030E00{DARK}"
                       f"040F00{DIM}" f"051000{FULL}" f"061700{FULL}"),
])
def test_easy_setup_auto(sunrise, sunset, expected) -> None:
    sent = act("easy_setup", lamp(0), mode="auto", species="sps", color_temperature=7, sunrise=sunrise, sunset=sunset)
    assert sent == {"MODE": 1, "Tc": 7, "auto": auto(expected)}


def test_easy_setup_refusals() -> None:
    assert act("easy_setup", lamp(), mode="auto", species="lps")["auto"][24:35].hex() == "0308005050500050005050"
    for sunrise, sunset in (("06:00", "09:59"), ("22:00", "01:59"), ("06:00", "06:00")):
        refused(act, "easy_setup", lamp(), mode="auto", species="sps", sunrise=sunrise, sunset=sunset)
    refused(act, "easy_setup", lamp(Tc=10), mode="manual", species="sps")
    with pytest.raises(vol.Invalid):
        act("easy_setup", lamp(), mode="manual", species="other")


# --- preview and demo --------------------------------------------------------

def test_preview_light() -> None:
    # GosMJ2AutoFragment.java:3576-3680
    assert act("preview_light", lamp(), values=SIX) == {"Tc": 4, "display": bytes([1, 2, 3, 0, 4, 0, 5, 6])}
    refused(act, "preview_light", lamp(Tc=10), values=SIX)
    for values in (SIX[1:], [*SIX, 7], [101, *SIX[1:]]):
        with pytest.raises(vol.Invalid):
            act("preview_light", lamp(), values=values)


def test_demo() -> None:
    # Mj2AutoPowerActivity.java:2485-2512 (start), 795-920 and 2522-2577 (loop, position);
    # GosMJ2CloudLightControlActivity.java:3181-3211 (stop)
    start = {"quick_display": b"\1\0\0", "_demo_until": STAMP + 180}
    loop = {"quick_display": b"\2\0\0", "_demo_until": 0}
    noon = {"quick_display": b"\1\x0c\0", "_demo_until": STAMP + 90}
    stop = {"quick_display": b"\0\0\0", "_demo_until": 0}
    assert write(Switch, "demo", lamp(), True) == start
    for attrs in ({}, *(lamp(mode, quick_display=bytes([n, 5, 6])) for mode in range(10) for n in range(3))):
        assert write(Switch, "demo", attrs, False) == stop
    assert act("start_demo", lamp()) == start
    assert act("start_demo", lamp(), loop=True) == [start, loop]
    assert act("start_demo", lamp(), time="12:00") == [start, noon]
    # While one runs, only the wanted form: Mj2AutoPowerActivity.java:2522-2577
    for running in (start, loop):
        assert act("start_demo", lamp(**running)) == start
        assert act("start_demo", lamp(**running), loop=True) == loop
        assert act("start_demo", lamp(**running), time="12:00") == noon
        refused(act, "start_demo", lamp(0, **running))
    assert [read(Switch, "demo", quick_display=bytes([n, 0, 0])) for n in range(3)] == [False, True, True]


@pytest.mark.parametrize(("state", "until", "blocks"), [
    (1, STAMP + 1, True), (1, STAMP, False), (1, 0, False),
    (1, None, False),  # started on the phone; the lamp may report it for ever
    (2, None, True), (2, 0, True), (0, STAMP + 1, False), (None, STAMP + 1, True),
])
def test_which_demo_blocks(state, until, blocks) -> None:
    attrs = without(lamp(), "quick_display")
    if state is not None:
        attrs["quick_display"] = bytes([state, 0, 0])
    if until is not None:
        attrs["_demo_until"] = until
    if blocks:
        refused(write, Select, "mode", attrs, "Manual")
    else:
        assert write(Select, "mode", attrs, "Manual") == {"MODE": 0}
    assert isinstance(PRODUCT.power(attrs, False), list) == blocks


# --- output, clock, device page ----------------------------------------------

def outputs(**attrs):
    return [read(Sensor, f"channel_{n}", **attrs) for n in range(1, 9)]


def test_output() -> None:
    assert outputs(**lamp(0), channel_4=0, channel_6=0) == [10, 20, 30, 0, 50, 0, 70, 80]
    # 15:04 between 08:30 and 20:00: 394 of 690 minutes passed, straight line to 0
    assert outputs(**lamp(1)) == [4, 8, 12, 0, 17, 0, 21, 25]
    unsorted = auto("1702" "0114000000000000000000" "02081E0A141E002800323C")
    assert outputs(**lamp(1, auto=unsorted)) == [4, 8, 12, 0, 17, 0, 21, 25]
    assert outputs(**lamp(1, auto=bytes(266))) == [0] * 8
    assert outputs(**without(lamp(1), "auto")) == [None] * 8
    assert outputs(**lamp(2)) == [0] * 8
    assert outputs(**lamp(3, photo_lighting=bytes([1, 2, 3, 0, 5, 0, 7, 8]))) == [1, 2, 3, 0, 5, 0, 7, 8]
    assert outputs(**lamp(4)) == outputs() == [None] * 8
    enabled = [entity(Sensor, f"channel_{n}").entity_registry_enabled_default for n in range(1, 9)]
    assert enabled == [True, True, True, False, True, False, True, True]


def test_clock_and_identify() -> None:
    # GosMJ2CloudLightControlActivity.java:4051-4057, DevicesFragment.java:3052-3064
    clock = {"time": bytes.fromhex("011A0C160F0405")}
    assert PRODUCT.clock(NOW) == clock
    for attrs in ({}, lamp(2), lamp(**LOOP)):
        assert write(Button, "sync_clock", attrs) == clock
        assert write(Button, "identify", attrs) == {"identification": True}


def test_info() -> None:
    assert PRODUCT.info({}) == {"model": "L260/L290"}
    assert PRODUCT.info({"product": 2, "serial_number": b"AB12\0\0\0\0\0\0", "FW_Version": b"V1.02\0\0\0"}) == {
        "model": "L260 marine", "serial_number": "AB12", "sw_version": "V1.02",
    }
    assert PRODUCT.info({"product": 9, "serial_number": bytes(10)}) == {"model": "L260/L290"}
    assert [PRODUCT.info({"product": n})["model"] for n in range(4)] == [
        "L290 marine", "L290 freshwater", "L260 marine", "L260 freshwater",
    ]


# --- the whole product -------------------------------------------------------

def test_reads_never_fail_and_options_exist() -> None:
    dice = random.Random(1)
    for _ in range(300):
        attrs = {name: dice.randbytes(size) for name, size in PRODUCT.blobs.items()}
        attrs |= {name: dice.random() < 0.5 for name in PRODUCT.bools}
        attrs |= {"MODE": dice.randrange(10), "Tc": dice.randrange(256), "product": dice.randrange(256)}
        attrs |= {f"channel_{n}": dice.randrange(256) for n in range(1, 9)}
        for name in dice.sample(sorted(attrs), 5):
            del attrs[name]
        PRODUCT.info(attrs)
        for item in PRODUCT.entities:
            value = item.read(attrs)
            assert isinstance(item.usable(attrs), bool)
            assert item.exists(attrs)
            if item.extra:
                item.extra(attrs)
            if isinstance(item, Select):
                assert value is None or value in item.options


def test_every_binary_write_has_the_schema_length() -> None:
    for modes, call in CONTROLS.values():
        mode = modes if isinstance(modes, int) else 1
        sent = call(lamp(mode))
        for one in sent if isinstance(sent, list) else [sent]:
            for name, value in one.items():
                if isinstance(value, bytes):
                    assert len(value) == PRODUCT.blobs[name]


def test_keys_are_unique() -> None:
    keys = [(type(item), item.key) for item in PRODUCT.entities]
    assert len(set(keys)) == len(keys)

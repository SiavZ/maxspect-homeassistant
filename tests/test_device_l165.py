"""L165 light. Expected bytes come from the app's code; the file and line are next to them."""

from datetime import datetime, timedelta
import random

import pytest
import voluptuous as vol

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.maxspect.devices.base import (
    BinarySensor, Button, Number, Select, Sensor, Switch,
)
from custom_components.maxspect.devices.l165 import PRODUCT

NOW = datetime(2026, 12, 22, 13, 15, 12, tzinfo=dt_util.UTC)
SIX = {f"channel_{n}": n * 10 for n in range(1, 7)}
# No byte is 0 or 1 by accident: a byte that must survive is easy to see.
PATTERN = bytes(range(100, 200)) + bytes(range(100, 200)) + bytes(range(100, 155))

# DataDecodeUtil.java:697-742, bytes 1 to 8 for each color mode.
COLOR_BYTES = {
    0: "01003C6464645A5A",
    1: "01015064643C503C",
    2: "01026464641E1E1E",
    3: "0103645064466428",
    4: "0104646464281E28",
}
# 08:00 = 10,20,30,0,0,0 and 20:30 = 0,50,100,5,5,5: DataDecodeUtil.java:138-156.
SCHEDULE = bytes.fromhex("1302" "0108000A141E000000" "02141E003264050505").ljust(255, b"\0")


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch):
    monkeypatch.setattr(dt_util, "now", lambda *_: NOW)
    monkeypatch.setattr(dt_util, "utcnow", lambda: NOW)


def entity(kind, key, attrs=None):
    found = [e for e in PRODUCT.entities if type(e) is kind and e.key == key and e.exists(attrs or {})]
    assert len(found) == 1
    return found[0]


def write(kind, key, attrs, value=None):
    return entity(kind, key, attrs).write(attrs, value)


def act(name, attrs, **data):
    action = PRODUCT.actions[name]
    return action.build(attrs, action.schema(data))


def other(color=1, moon=(1, 1, 3), acclimation=(1, 14, 60, 9, 71), day=12) -> bytes:
    """A block as a lamp might report it: apply bytes set, pattern everywhere else."""
    block = bytearray(PATTERN)
    block[1:3] = 1, color
    block[9:13] = 1, *moon
    block[13:15] = 1, 1
    block[18:24] = 1, *acclimation
    block[25] = day
    return bytes(block)


def changed(before: bytes, start: int, text: str) -> bytes:
    """What the app sends: apply bytes cleared (DataDecodeUtil.java:683-692), one section replaced."""
    block = bytearray(before)
    for apply in (1, 9, 13, 18):
        block[apply] = 0
    section = bytes.fromhex(text)
    block[start:start + len(section)] = section
    return bytes(block)


def lamp(**values):
    return {"mode": 0, **SIX, "auto": SCHEDULE, "other": other(), **values}


def refused(call, *args, **kwargs):
    with pytest.raises(ServiceValidationError) as err:
        call(*args, **kwargs)
    return str(err.value)


# --- what the lamp has -------------------------------------------------------

def test_wire_types() -> None:
    # Live schema of product 401dff8180744f02b071f476edf6363b. All other names in use are uint8.
    assert PRODUCT.blobs == {
        "auto": 255, "display": 6, "quick_display": 7, "time": 6, "other": 255, "serial_number": 12,
    }
    assert PRODUCT.bools == {"temperature"}
    assert not (PRODUCT.floats or PRODUCT.enums or PRODUCT.texts)


def test_wire_round_trip() -> None:
    values = pytest.importorskip("custom_components.maxspect.devices.values", reason="comes with the core branch")
    raw = {"mode": 3, "temperature": True, "quick_display": "0100030000012b"}
    known = {"mode": 3, "temperature": True, "quick_display": b"\1\0\3\0\0\1\x2b"}
    assert values.decode(PRODUCT, raw) == known
    assert values.encode(PRODUCT, known) == raw


@pytest.mark.parametrize(("edition", "channel_3", "colors"), [
    ("regular", "Royal Blue + Cool White", ["12000K", "16000K", "20000K"]),
    ("blue", "Deep Blue", ["Blue SPS", "Blue LPS"]),
])
def test_names_limits_and_options(edition, channel_3, colors) -> None:
    attrs = lamp(_edition=edition)
    entities = [e for e in PRODUCT.entities if e.exists(attrs)]
    assert all(e.usable(attrs) for e in entities)
    assert all(e.native_step == 1 for e in entities if type(e) is Number)
    assert {(type(e), e.key): e.name for e in entities if type(e) in (Switch, Button, BinarySensor)} == {
        (Switch, "moonlight"): "Moonlight",
        (Switch, "moonlight_lunar_cycle"): "Automatic lunar cycle",
        (Switch, "acclimation"): "Acclimation",
        (Button, "moonlight_preview"): "Preview moonlight",
        (Button, "schedule_preview"): "Preview schedule",
        (Button, "schedule_preview_stop"): "Stop schedule preview",
        (Button, "sync_clock"): "Sync clock",
        (BinarySensor, "temperature"): "Temperature warning",
    }
    # The mode and the channels have a translation in place of a name.
    assert {e.key: e.translation_key or e.name for e in entities if type(e) is Sensor} == {
        "mode": "mode", **{name: name for name in SIX},
        "lunar_day": "Lunar cycle day",
        "acclimation_days_left": "Acclimation days left",
        "acclimation_intensity": "Acclimation intensity",
        "schedule": "Schedule",
    }
    # Channels: 0-100 in the live schema, names in values-en/strings.xml:37, 348, 519, 802, 1218, 1222, 1313.
    assert {e.key: (e.name, e.native_min_value, e.native_max_value) for e in entities if type(e) is Number} == {
        "channel_1": ("UV + Violet", 0, 100),
        "channel_2": ("Blue", 0, 100),
        "channel_3": (channel_3, 0, 100),
        "channel_4": ("Green", 0, 100),
        "channel_5": ("Warm White", 0, 100),
        "channel_6": ("Red", 0, 100),
        # moonlight_model_dialog_layout.xml:155-156, AdaptModelDialog.java:62-75
        "moonlight_brightness": ("Moonlight brightness", 1, 5),
        "acclimation_days": ("Acclimation duration", 5, 30),
        "acclimation_start": ("Acclimation initial intensity", 50, 90),
    }
    assert {e.key: (e.name, e.options) for e in entities if type(e) is Select} == {
        "mode": ("Mode", ["Manual", "Auto"]),
        "color_temperature": ("Color temperature mode", colors),
        "moonlight_color": ("Moonlight color", ["Blue", "Warm White"]),
    }


# --- light values ------------------------------------------------------------

@pytest.mark.parametrize("color", COLOR_BYTES)
def test_channel_sends_six_channels_and_color(color) -> None:
    # GosCloudLightManualFragment.java:591-608, GosBaseActivity.java:400-407
    attrs = lamp(other=other(color=color))
    assert write(Number, "channel_2", attrs, 55.0) == {
        **SIX, "channel_2": 55, "other": changed(attrs["other"], 1, COLOR_BYTES[color]),
    }


@pytest.mark.parametrize(("edition", "name", "color"), [
    (None, "12000K", 0), ("regular", "16000K", 1), ("regular", "20000K", 2),
    ("blue", "Blue SPS", 3), ("blue", "Blue LPS", 4),
])
def test_color_mode(edition, name, color) -> None:
    # GosCloudLightControlActivity.java:1059-1131: Manual with the channels, Auto with the schedule
    attrs = lamp(_edition=edition, other=other(color=200))
    block = changed(attrs["other"], 1, COLOR_BYTES[color])
    assert write(Select, "color_temperature", attrs, name) == {**SIX, "other": block}
    # The stored schedule goes back as it is, also with equal times and bytes after the end.
    auto = bytes.fromhex("1302" "010800010203040506" "020800060504030201") + PATTERN[:235]
    attrs |= {"mode": 1, "auto": auto, "_preview_until": NOW.timestamp() + 60}
    assert write(Select, "color_temperature", attrs, name) == {"auto": auto, "other": block}


def test_edition_decides_colors_and_channel_3() -> None:
    assert entity(Number, "channel_3").name == "Royal Blue + Cool White"
    assert entity(Number, "channel_3", {"_edition": "blue"}).name == "Deep Blue"
    blue = {"_edition": "blue", "other": other(color=1)}
    # Another edition's mode is shown as unknown and stays in other writes.
    assert entity(Select, "color_temperature", blue).read(blue) is None
    assert entity(Select, "color_temperature").read({"other": other(color=1)}) == "16000K"
    assert entity(Select, "color_temperature").read({"other": other(color=3)}) is None
    assert write(Number, "channel_1", lamp(**blue), 1)["other"][1:3] == b"\1\1"
    refused(act, "set_schedule", lamp(mode=1), points=[{"time": "08:00", "level": 1}], color_temperature="Blue SPS")


# --- moonlight ---------------------------------------------------------------

@pytest.mark.parametrize(("moon", "kind", "key", "value", "start", "sent"), [
    # GosCloudLightControlActivity.java:1174-1184: bytes 9-14 = 1, on, color, level, 1, 0
    ((0, 1, 3), Switch, "moonlight", True, 9, "010101030100"),
    ((0, 77, 6), Switch, "moonlight", True, 9, "010100000100"),
    # Off selects Blue: MoonlightModelDialog.java:84-93
    ((1, 1, 3), Switch, "moonlight", False, 9, "010000030100"),
    ((1, 0, 3), Select, "moonlight_color", "Warm White", 9, "010101030100"),
    ((1, 1, 9), Select, "moonlight_color", "Blue", 9, "010100000100"),
    ((1, 1, 0), Number, "moonlight_brightness", 5.0, 9, "010101050100"),
    # MoonlightModelDialog.java:108-113: on = 0, off = 1
    ((1, 1, 3), Switch, "moonlight_lunar_cycle", True, 9, "010101000100"),
    ((1, 1, 0), Switch, "moonlight_lunar_cycle", False, 9, "010101010100"),
    ((1, 1, 3), Switch, "moonlight_lunar_cycle", False, 9, "010101030100"),
    # GosCloudLightControlActivity.java:1150: bytes 13-17 = 1, 1, on, color, level
    ((1, 1, 3), Button, "moonlight_preview", None, 13, "0101010103"),
    ((1, 9, 9), Button, "moonlight_preview", None, 13, "0101010000"),
])
@pytest.mark.parametrize("mode", [0, 1])
def test_moonlight(mode, moon, kind, key, value, start, sent) -> None:
    attrs = lamp(mode=mode, other=other(moon=moon))
    assert write(kind, key, attrs, value) == {"other": changed(attrs["other"], start, sent)}


@pytest.mark.parametrize("level", [-1, 6, 9])
def test_moonlight_level_is_checked(level) -> None:
    refused(write, Number, "moonlight_brightness", lamp(), level)


def test_moonlight_preview_stops_itself() -> None:
    attrs = lamp()
    sent = write(Button, "moonlight_preview", attrs)
    seconds, stop = PRODUCT.follow_up(attrs, sent)
    assert seconds == 10
    # GosCloudLightControlActivity.java:1207-1213. Works in any mode and during a schedule preview.
    later = {"mode": 3, "other": sent["other"], "_preview_until": NOW.timestamp() + 60}
    assert stop(later) == {"other": changed(sent["other"], 13, "0100")}
    for quiet in ({"mode": 1}, write(Switch, "moonlight", attrs, True), write(Number, "channel_1", attrs, 5), stop(later)):
        assert PRODUCT.follow_up(attrs, quiet) is None


# --- acclimation -------------------------------------------------------------

@pytest.mark.parametrize(("stored", "key", "value", "sent"), [
    # GosCloudLightAutoFragment.java:1242: 1, on, days, percent, 0, 0
    ((0, 14, 50, 0, 0), "acclimation", True, "01010E320000"),
    ((1, 14, 60, 9, 71), "acclimation", False, "01000E3C0000"),
    # AdaptModelDialog.java:62-75: 5-30 days, 50-90 %
    ((0, 0, 0, 0, 0), "acclimation", True, "010105320000"),
    ((0, 200, 200, 0, 0), "acclimation", True, "01011E5A0000"),
    ((1, 14, 60, 9, 71), "acclimation_days", 30.0, "01011E3C0000"),
    ((1, 14, 60, 9, 71), "acclimation_start", 90.0, "01010E5A0000"),
])
def test_acclimation(stored, key, value, sent) -> None:
    attrs = lamp(mode=1, other=other(acclimation=stored))
    kind = Switch if key == "acclimation" else Number
    after = write(kind, key, attrs, value)
    assert after == {"other": changed(attrs["other"], 18, sent)}
    # Not "0 days left" while the lamp has not filled in its part.
    assert read(Sensor, "acclimation_days_left", after) is read(Sensor, "acclimation_intensity", after) is None


# --- mode, power, preview, clock ---------------------------------------------

def test_mode_and_power() -> None:
    # GosCloudLightControlActivity.java:1312-1337
    assert write(Select, "mode", lamp(), "Auto") == {"mode": 1}
    assert write(Select, "mode", lamp(mode=1), "Manual") == {"mode": 0}
    assert [PRODUCT.is_on({"mode": m}) for m in (0, 1, 2, 3)] == [True, True, True, False]
    assert PRODUCT.is_on({}) is None
    assert PRODUCT.remember({"mode": 1}) == {"_last_mode": 1}
    assert PRODUCT.remember({"mode": 3}) == PRODUCT.remember({}) == {}
    for last, mode in ((None, 0), (0, 0), (1, 1), (3, 0)):
        assert PRODUCT.power({"mode": 3, "_last_mode": last}, True) == {"mode": mode}
    # An automation may turn on a lamp that is on already, also while a preview runs.
    for mode in (0, 1, 2):
        on = {"mode": mode, "_last_mode": 1, "quick_display": LOOP}
        assert PRODUCT.power(on, True) == {"mode": mode}
    # Off works in any state.
    for attrs in ({}, lamp(), lamp(_preview_until=NOW.timestamp())):
        assert PRODUCT.power(attrs, False) == {"mode": 3}


SINGLE, LOOP, STOP = (bytes((state, 0, 3, 0, 0, 0, 0)) for state in (0, 1, 2))


@pytest.mark.parametrize("demo", [
    {"_preview_until": NOW.timestamp() + 60}, {"quick_display": SINGLE, "_preview_until": NOW.timestamp() + 60},
    {"quick_display": LOOP}, {"quick_display": LOOP, "_preview_until": 0},
])
def test_off_ends_a_preview(demo) -> None:
    off, stop = PRODUCT.power(lamp(mode=1, **demo), False)
    assert (off, stop) == ({"mode": 3, "_preview_until": 0}, {"quick_display": STOP, "_preview_until": 0})
    assert PRODUCT.power(lamp(mode=1, _last_mode=1, **demo) | off | stop, True) == {"mode": 1}


def test_schedule_preview() -> None:
    # GosCloudLightAutoFragment.java:1540, 1561 with DataDecodeUtil.java:264-266
    until = NOW.timestamp() + 180
    assert write(Button, "schedule_preview", lamp(mode=1)) == {
        "quick_display": bytes.fromhex("00000300000000"), "_preview_until": until,
    }
    assert write(Button, "schedule_preview_stop", {"_preview_until": until}) == {
        "quick_display": bytes.fromhex("02000300000000"), "_preview_until": 0,
    }
    assert write(Select, "mode", lamp(_preview_until=NOW.timestamp()), "Auto") == {"mode": 1}


def test_start_demo() -> None:
    # GosCloudLightAutoFragment.java:2342-2385: mode 0 once, 1 loop; minute of the day / 8 as minute and second
    def demo(text, until):
        return {"quick_display": bytes.fromhex(text), "_preview_until": until}

    now, attrs = NOW.timestamp(), lamp(mode=1)
    start = demo("00000300000000", now + 180)
    assert act("start_demo", attrs) == act("start_demo", attrs, time="00:07") == start
    assert act("start_demo", attrs, time="13:45") == [start, demo("0000030000012B", now + 77)]
    assert act("start_demo", attrs, time="23:59") == [start, demo("0000030000023B", now + 1)]
    for time, sent in (("00:00", "01000300000000"), ("13:45", "0100030000012B")):
        assert act("start_demo", attrs, time=time, loop=True) == [start, demo(sent, 0)]
    # While one is known to run, the app sends only the new form.
    for running in ({"quick_display": LOOP}, {"quick_display": SINGLE, "_preview_until": now + 60}):
        assert act("start_demo", attrs | running) == start
        assert act("start_demo", attrs | running, time="13:45") == demo("0000030000012B", now + 77)
        assert act("start_demo", attrs | running, loop=True) == demo("01000300000000", 0)
    for over in ({"quick_display": SINGLE}, {"quick_display": STOP, "_preview_until": now + 60}):
        assert act("start_demo", attrs | over, loop=True) == [start, demo("01000300000000", 0)]


def test_a_plain_demo_is_started_once(monkeypatch) -> None:
    # The clock goes on between two looks at it
    ticks = iter(NOW + timedelta(microseconds=n) for n in range(99))
    monkeypatch.setattr(dt_util, "utcnow", lambda: next(ticks))
    assert isinstance(act("start_demo", lamp(mode=1)), dict)


@pytest.mark.parametrize(("reported", "seconds_left", "blocks"), [
    # A single run started on the phone cannot be told from one that is over.
    (SINGLE, None, False), (SINGLE, 0, False), (SINGLE, 1, True), (None, 1, True), (b"\2", 1, True),
    (LOOP, None, True), (LOOP, 0, True), (LOOP, 1, True),
    (STOP, None, False), (STOP, 0, False), (STOP, 1, False),
])
def test_what_counts_as_running(reported, seconds_left, blocks) -> None:
    attrs = lamp(quick_display=reported)
    if seconds_left is not None:
        attrs["_preview_until"] = NOW.timestamp() + seconds_left
    if blocks:
        refused(write, Select, "mode", attrs, "Auto")
    else:
        assert write(Select, "mode", attrs, "Auto") == {"mode": 1}


def test_clock() -> None:
    # GosCloudLightControlActivity.java:2150-2155
    assert write(Button, "sync_clock", {}) == PRODUCT.clock(NOW) == {"time": bytes.fromhex("1A0C160D0F0C")}


# --- actions -----------------------------------------------------------------

def test_set_schedule_and_back() -> None:
    # GosCloudLightAutoFragment.java:1598-1697: sorted, numbered from 1, no mode
    attrs = lamp(mode=1)
    raw = [{"time": "20:30", "values": [0, 50, 100, 5, 5, 5]}, {"time": "08:00", "values": [10, 20, 30, 0, 0, 0]}]
    block = changed(attrs["other"], 1, COLOR_BYTES[1])
    assert act("set_schedule", attrs, points=raw) == {"auto": SCHEDULE, "other": block}
    assert act("set_schedule", attrs, points=raw, color_temperature="20000K")["other"] == changed(
        attrs["other"], 1, COLOR_BYTES[2]
    )
    sensor = entity(Sensor, "schedule")
    assert sensor.read(attrs) == 2
    assert sensor.extra(attrs) == {"points": raw[::-1]}


@pytest.mark.parametrize("count", [1, 12])
def test_schedule_sizes(count) -> None:
    points = [{"time": f"{hour:02d}:59", "values": [hour, 0, 100, 1, 2, 3]} for hour in range(count)]
    auto = act("set_schedule", lamp(mode=1), points=points)["auto"]
    assert (len(auto), auto[0], auto[1]) == (255, count * 9 + 1, count)
    assert entity(Sensor, "schedule").extra({"auto": auto}) == {"points": points}


def test_preview_light() -> None:
    # GosCloudLightAutoFragment.java:1987-1997, SetR6AutoKingLightDialog.java:451-463
    attrs = lamp(mode=1)
    assert act("preview_light", attrs, values=[10, 20, 30, 40, 50, 60]) == {
        "display": bytes.fromhex("0A141E28323C"), "other": changed(attrs["other"], 1, COLOR_BYTES[1]),
    }
    for values in ([1] * 5, [1] * 7, [101] * 6, [-1] * 6):
        with pytest.raises(vol.Invalid):
            act("preview_light", attrs, values=values)


@pytest.mark.parametrize(("edition", "species", "color", "strength", "index"), [
    # QuicklySetUpActivity3.java:45-50, 164-193 and QuicklySetUpActivity4.java:42, 85-97, 234-245
    ("regular", "sps", "12000K", 100, 0), ("regular", "lps", None, 80, 1), ("regular", "soft_coral", "20000K", 60, 2),
    ("regular", "sps_lps", None, 80, 1), ("regular", "soft_coral_lps", None, 70, 1), ("regular", "fish_only", None, 60, 1),
    ("blue", "sps", None, 100, 3), ("blue", "fish_only", None, 60, 3), ("blue", "soft_coral", None, 60, 3),
    ("blue", "sps_lps", "Blue LPS", 80, 4),
])
def test_easy_setup_manual(edition, species, color, strength, index) -> None:
    attrs = lamp(mode=1, _edition=edition)
    data = {"color_temperature": color} if color else {}
    assert act("easy_setup", attrs, mode="manual", species=species, **data) == {
        "mode": 0, **dict.fromkeys(SIX, strength), "other": changed(attrs["other"], 1, COLOR_BYTES[index]),
    }


@pytest.mark.parametrize(("species", "times", "auto"), [
    # QuicklySetUpActivity5.java:291-401
    ("sps", {}, "3706" "010B1E000000000000" "020C1E505050505050" "030D1E646464646464"
                "041300646464646464" "051400505050505050" "061500000000000000"),
    # 70 * 0.8 = 56. Dusk 02:00: the app would send hour 24, here it is 00:00.
    ("soft_coral_lps", {"sunrise": "12:00", "sunset": "02:00"},
     "3706" "010000464646464646" "020100383838383838" "030200000000000000"
     "040C00000000000000" "050D00383838383838" "060E00464646464646"),
    # Exactly 4 hours: the app would send 10:00 twice.
    ("sps", {"sunrise": "08:00", "sunset": "12:00"},
     "2E05" "010800000000000000" "020900505050505050" "030A00646464646464"
     "040B00505050505050" "050C00000000000000"),
])
def test_easy_setup_auto(species, times, auto) -> None:
    attrs = lamp()
    assert act("easy_setup", attrs, mode="auto", species=species, **times) == {
        "mode": 1, "auto": bytes.fromhex(auto).ljust(255, b"\0"), "other": changed(attrs["other"], 1, COLOR_BYTES[1]),
    }


def test_easy_setup_refuses() -> None:
    day = {"mode": "auto", "species": "sps", "sunrise": "08:00"}
    for sunset in ("08:00", "11:59"):
        refused(act, "easy_setup", lamp(), **day, sunset=sunset)
    assert act("easy_setup", lamp(), **day, sunset="07:00")["mode"] == 1  # 23 hours
    blue = lamp(_edition="blue")
    refused(act, "easy_setup", blue, mode="manual", species="lps")
    refused(act, "easy_setup", blue, mode="manual", species="sps", color_temperature="12000K")
    refused(act, "easy_setup", lamp(), mode="manual", species="sps", color_temperature="Blue SPS")


# --- refusals ----------------------------------------------------------------

POINTS = [{"time": "08:00", "level": 1}]
WRITES = {
    "mode": lambda a: write(Select, "mode", a, "Auto"),
    "power on": lambda a: PRODUCT.power(a, True),
    "channel": lambda a: write(Number, "channel_1", a, 5),
    "color": lambda a: write(Select, "color_temperature", a, "12000K"),
    "moonlight": lambda a: write(Switch, "moonlight", a, True),
    "moonlight off": lambda a: write(Switch, "moonlight", a, False),
    "moon color": lambda a: write(Select, "moonlight_color", a, "Blue"),
    "moon level": lambda a: write(Number, "moonlight_brightness", a, 2),
    "lunar": lambda a: write(Switch, "moonlight_lunar_cycle", a, True),
    "moon preview": lambda a: write(Button, "moonlight_preview", a),
    "acclimation": lambda a: write(Switch, "acclimation", a, True),
    "days": lambda a: write(Number, "acclimation_days", a, 7),
    "start": lambda a: write(Number, "acclimation_start", a, 70),
    "schedule preview": lambda a: write(Button, "schedule_preview", a),
    "start_demo": lambda a: act("start_demo", a, loop=True),
    "set_schedule": lambda a: act("set_schedule", a, points=POINTS),
    "preview_light": lambda a: act("preview_light", a, values=[1] * 6),
    "easy_setup": lambda a: act("easy_setup", a, mode="manual", species="sps"),
}
MODES = {  # the modes in which each write is allowed
    "mode": {0, 1, 2, 77}, "power on": {None, 0, 1, 2, 3, 77}, "easy_setup": {0, 1, 2, 77}, "channel": {0},
    **dict.fromkeys(("color", "moonlight", "moonlight off", "moon color", "moon level", "lunar", "moon preview"),
                    {0, 1}),
    **dict.fromkeys(("acclimation", "days", "start", "schedule preview", "start_demo", "set_schedule",
                     "preview_light"), {1}),
}


@pytest.mark.parametrize("name", WRITES)
def test_mode_rules(name) -> None:
    for mode in (None, 0, 1, 2, 3, 77):
        attrs = lamp(mode=mode)
        if mode is None:
            del attrs["mode"]
        if mode in MODES[name]:
            assert WRITES[name](attrs)
        else:
            message = refused(WRITES[name], attrs)
            if mode == 3:
                assert message == "The lamp is off. Turn it on first."


@pytest.mark.parametrize("name", WRITES)
def test_blocked_while_schedule_preview_runs(name) -> None:
    attrs = lamp(mode=min(MODES[name] - {None}), _preview_until=NOW.timestamp() + 1)
    if name in ("power on", "color", "schedule preview", "start_demo"):
        assert WRITES[name](attrs)
    else:
        assert "preview" in refused(WRITES[name], attrs)


@pytest.mark.parametrize("name", WRITES.keys() - {"mode", "power on", "schedule preview", "start_demo"})
@pytest.mark.parametrize("value", [None, b"", bytes(254), bytes(256), "00" * 255])
def test_other_must_be_known(name, value) -> None:
    refused(WRITES[name], lamp(mode=min(MODES[name]), other=value))


@pytest.mark.parametrize(("name", "changes"), [
    *(("channel", {"mode": 0, "channel_4": value}) for value in (None, 101, -1)),
    *(("color", {"mode": 0, "channel_4": value}) for value in (None, 101)),
    *((name, {"mode": 1, "auto": value})
      for name in ("color", "schedule preview", "start_demo")
      for value in (None, bytes(255), bytes(254), b"\x76\x0d" + bytes(253), b"\x01\x00" + bytes(253))),
    *((name, {"mode": mode, "other": other(color=5)})
      for name, mode in (("channel", 0), ("set_schedule", 1), ("preview_light", 1))),
    *((name, {"mode": 1, "other": other(moon=(0, 0, 3))}) for name in ("moon color", "moon level", "lunar", "moon preview")),
    *((name, {"mode": 1, "other": other(acclimation=(0, 14, 60, 0, 0))}) for name in ("days", "start")),
])
def test_carried_values_must_be_right(name, changes) -> None:
    refused(WRITES[name], lamp(**changes))


# --- reads -------------------------------------------------------------------

def read(kind, key, attrs):
    return entity(kind, key, attrs).read(attrs)


def test_reads() -> None:
    attrs = lamp(mode=1, temperature=True)
    expected = {
        (Select, "mode"): "Auto", (Sensor, "mode"): "Auto", (Number, "channel_1"): 10,
        (Switch, "moonlight"): True, (Select, "moonlight_color"): "Warm White", (Number, "moonlight_brightness"): 3,
        (Switch, "moonlight_lunar_cycle"): False, (Sensor, "lunar_day"): 12, (Switch, "acclimation"): True,
        (Number, "acclimation_days"): 14, (Number, "acclimation_start"): 60, (Sensor, "acclimation_days_left"): 9,
        (Sensor, "acclimation_intensity"): 71, (BinarySensor, "temperature"): True,
    }
    assert {pair: read(*pair, attrs) for pair in expected} == expected
    assert read(Switch, "moonlight_lunar_cycle", {"other": other(moon=(1, 0, 0))}) is True
    assert read(Number, "moonlight_brightness", {"other": other(moon=(1, 0, 0))}) is None
    off = {"other": other(moon=(0, 0, 0), acclimation=(0, 14, 60, 9, 71), day=0)}
    for key in ("acclimation_days_left", "acclimation_intensity", "lunar_day"):
        assert read(Sensor, key, off) is None
    assert [read(Sensor, "lunar_day", {"other": other(day=day)}) for day in (1, 30, 31)] == [1, 30, None]
    # On the last day 0 days left is a real value.
    last = {"other": other(acclimation=(1, 14, 60, 0, 99))}
    assert read(Sensor, "acclimation_days_left", last) == 0
    hidden = {e.key for e in PRODUCT.entities if e.exists(off) and not e.usable(off)}
    assert hidden == {
        "moonlight_color", "moonlight_brightness", "moonlight_lunar_cycle", "moonlight_preview",
        "acclimation_days", "acclimation_start",
    }
    assert [read(Select, "mode", {"mode": m}) for m in (2, 3)] == [None, None]
    assert [read(Sensor, "mode", {"mode": m}) for m in (2, 3, 9)] == ["Preset", "Off", "Unknown (9)"]


def test_channel_sensors_follow_the_mode() -> None:
    # 13:15 is 315 of the 750 minutes from 08:00 to 20:30: 10-4.2, 20+12.6, 30+29.4, 2.1
    now = [5, 32, 59, 2, 2, 2]
    for mode, values in ((0, [10, 20, 30, 40, 50, 60]), (1, now), (3, [0] * 6), (2, [None] * 6)):
        assert [read(Sensor, f"channel_{n}", lamp(mode=mode)) for n in range(1, 7)] == values
    assert read(Sensor, "channel_1", {"mode": 1}) is None


def test_odd_schedules() -> None:
    sensor = entity(Sensor, "schedule")
    # The app can store 24:00 (QuicklySetUpActivity5.java:306-314).
    midnight = bytes.fromhex("0A01" "011800010203040506").ljust(255, b"\0")
    assert sensor.extra({"auto": midnight}) == {"points": [{"time": "00:00", "values": [1, 2, 3, 4, 5, 6]}]}
    unsorted = bytes.fromhex("1302" "010800010203040506" "021800060504030201").ljust(255, b"\0")
    assert [point["time"] for point in sensor.extra({"auto": unsorted})["points"]] == ["00:00", "08:00"]
    assert sensor.read({"auto": bytes(255)}) == 0
    for bad in ("011801000000000000", "01083C000000000000", "010800650000000000", "011900000000000000"):
        attrs = {"auto": bytes.fromhex("0A01" + bad).ljust(255, b"\0")}
        assert sensor.read(attrs) is None and sensor.extra(attrs) == {}


def test_serial() -> None:
    assert PRODUCT.info({"serial_number": b"MJ-L0B012345"}) == {"serial_number": "MJ-L0B012345"}
    for bad in (None, bytes(12), b"\xff" * 12, b"\n" * 12):
        assert PRODUCT.info({"serial_number": bad}) == {}


def test_no_read_raises() -> None:
    rand = random.Random(165)
    for _ in range(300):
        attrs = {name: rand.randbytes(length) for name, length in PRODUCT.blobs.items()}
        attrs["auto"] = bytes([rand.randrange(3), rand.randrange(14)]) + attrs["auto"][2:]
        attrs |= {"mode": rand.randrange(256), **{f"channel_{n}": rand.randrange(256) for n in range(1, 7)}}
        attrs["mode"] = rand.choice((0, 1, 2, 3, attrs["mode"]))
        for part in (attrs, {name: attrs[name] for name in rand.sample(list(attrs), 4)}):
            for item in PRODUCT.entities:
                item.read(part)
                item.usable(part)
                if item.extra:
                    item.extra(part)
            PRODUCT.info(part), PRODUCT.remember(part), PRODUCT.is_on(part)


def test_keys_are_unique() -> None:
    for edition in ("regular", "blue"):
        keys = [(type(e), e.key) for e in PRODUCT.entities if e.exists({"_edition": edition})]
        assert len(keys) == len(set(keys))


def test_the_same_point_twice_counts_once() -> None:
    # QuicklySetUpActivity5.java:295-376: Easy setup stores the middle twice for a day of exactly 4 hours
    twice = bytes.fromhex("1C03" "010A00000000000000" "020C00646464646464" "030C00646464646464").ljust(255, b"\0")
    points = entity(Sensor, "schedule").extra({"auto": twice})["points"]
    assert [point["time"] for point in points] == ["10:00", "12:00"]
    assert act("set_schedule", lamp(mode=1), points=points)

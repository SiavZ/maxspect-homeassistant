"""E8 light. Expected values come from the decompiled app; the source is next to each one."""

from datetime import UTC, datetime, time
import random

import pytest
import voluptuous as vol

from homeassistant.exceptions import ServiceValidationError

from custom_components.maxspect.devices import e8
from custom_components.maxspect.devices.base import (
    Button, Light, Number, Select, Sensor, Switch, Time,
)

PRODUCT = e8.PRODUCT
CHANNELS = {f"channel_{n}": n * 10 for n in range(1, 9)}


def blob(text: str, length: int) -> bytes:
    return bytes.fromhex(text).ljust(length, b"\0")


def schedule(*points: tuple[int, int, int]) -> bytes:
    """(hour, minute, one level for all) as in DataDecodeUtil.java:220-239."""
    data = bytes((len(points) * 11 + 1, len(points)))
    for number, (hour, minute, level) in enumerate(points, 1):
        data += bytes((number, hour, minute)) + bytes((level,)) * 8
    return data.ljust(266, b"\0")


DAY = schedule((6, 0, 0), (7, 0, 64), (8, 0, 80), (16, 0, 80), (17, 0, 64), (18, 0, 0))
SAVING = "00 05 50 16 00 06 00 0E 3C 09"
MOON = "01 00 01 00 03 1A 07"
RGB = bytes((4, 0x0C, 0, 50, 100, 0, 1, 255, 255, 255, *range(100, 124), 254, 0, 0))
BK9 = bytes((2, 1, *range(2, 100)))
NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
END = NOW.timestamp() + 180  # a whole day at 8 minutes a second
LOOP = bytes((2, 0, 0))


@pytest.fixture(autouse=True)
def _frozen(monkeypatch) -> None:
    monkeypatch.setattr(e8.dt_util, "utcnow", lambda: NOW)


def lamp(mode: int = 1, **more) -> dict:
    """A lamp that has reported everything. None removes a value."""
    attrs = {
        "MODE": mode, "Tc": 4, **CHANNELS, "auto": DAY, "energy_saving": blob(SAVING, 10),
        "moon": blob(MOON, 7), "RGB": RGB, "BK9": BK9, "quick_display": bytes(3),
        "photo_lighting": bytes(range(1, 9)),
    }
    return {name: value for name, value in (attrs | more).items() if value is not None}


def saving(text: str) -> bytes:
    return blob(text, 10)


def entity(kind, key):
    (found,) = [item for item in PRODUCT.entities if isinstance(item, kind) and item.key == key]
    return found


def write(kind, key, attrs, value):
    return entity(kind, key).write(attrs, value)


def act(name, attrs, **data):
    action = PRODUCT.actions[name]
    return action.build(attrs, action.schema(data))


def refused(call, *args, **kwargs) -> None:
    with pytest.raises(ServiceValidationError, match="^(?!.*mode mode)"):
        call(*args, **kwargs)


# --- One control, one write -------------------------------------------------------------------

WRITES = [
    # GosE8ControlActivity.java:2316-2348 and 2978-3018
    (Select, "mode", lamp(1), "Manual", {"MODE": 0}),
    (Select, "mode", lamp(0), "Auto", {"MODE": 1}),
    (Select, "mode", lamp(0), "Photo mode", {"MODE": 3}),
    (Select, "mode", lamp(3), "Auto", {"MODE": 1}),
    (Select, "mode", lamp(5), "Manual", {"MODE": 0}),
    # GosE8ControlActivity.java:3720
    (Number, "color_temperature", lamp(0, energy_saving=None), 9.0, {"Tc": 9}),
    (Number, "color_temperature", lamp(1), 0.0, {"Tc": 0}),
    # E8ManualFragment.java:610-664: Tc and all eight channels
    (Number, "channel_3", lamp(0), 77.0, {"Tc": 4, **CHANNELS, "channel_3": 77}),
    (Number, "channel_8", lamp(0, channel_8=None), 0.0, {"Tc": 4, **CHANNELS, "channel_8": 0}),
    # E8ManualFragment.java:510
    (Switch, "auto_return", lamp(0), True, {"jump_btn": True}),
    # GosE8ControlActivity.java:3214-3225, 3313, 3341, 3270, 3281: also while the lamp is off
    (Switch, "flip_up_off", lamp(2), True, {"angle_sensor": True}),
    (Switch, "mood_light_auto", lamp(2), False, {"RGB_btn": False}),
    (Switch, "key_sound", {}, True, {"BK1": True}),
    # SetE8tempcontrolDialog.java:220-233
    (Select, "fan_speed", lamp(2), "Low", {"BK9": bytes((2, 0)) + BK9[2:]}),
    (Select, "fan_speed", lamp(BK9=bytes(2) + BK9[2:]), "Mid", {"BK9": BK9}),
    (Select, "fan_speed", lamp(1), "High", {"BK9": bytes((2, 2)) + BK9[2:]}),
    # E8PhotoModeActivity.java:72-73, 429-456
    (Select, "photo_lighting", lamp(3), "LPS", {"photo_lighting": bytes((30, 80, 80, 60, 15, 20, 20, 15))}),
    (Select, "photo_lighting", lamp(3), "SPS", {"photo_lighting": bytes((80, 80, 80, 80, 20, 20, 20, 20))}),
    (Switch, "photo_auto_return", lamp(3), True, {"BK2": True}),
    # DevicesFragment.java:3064
    (Button, "identify", lamp(2), None, {"identification": True}),
    # SetE8LightModelDialog.java:230, 262-300, 471-515; bytes 5 and 6 stay
    (Switch, "moon", lamp(), False, {"moon": blob("00 00 01 00 03 1A 07", 7)}),
    (Switch, "moon", lamp(moon=blob("00 01 00 01 00 1A 07", 7)), True, {"moon": blob("01 01 00 01 00 1A 07", 7)}),
    (Switch, "moon_phases", lamp(), True, {"moon": blob("01 01 01 00 03 1A 07", 7)}),
    (Select, "moon_color", lamp(), "Warm White", {"moon": blob("01 00 00 01 03 1A 07", 7)}),
    (Select, "moon_color", lamp(), "Blue", {"moon": blob("01 00 01 00 03 1A 07", 7)}),
    (Number, "moon_brightness", lamp(), 5.0, {"moon": blob("01 00 01 00 05 1A 07", 7)}),
    # E8AutoFragment.java:1475-1521, SetE8IphoneModeDialog.java:745, SetE8AdaptModeDialog.java:624
    (Select, "programme", lamp(), "Cloud pattern", {"energy_saving": saving("01 05 50 16 00 06 00 0E 3C 09")}),
    (Select, "programme", lamp(), "Power saving", {"energy_saving": saving("02 05 50 16 00 06 00 0E 3C 09")}),
    (Select, "programme", lamp(), "Acclimation", {"energy_saving": saving("03 05 50 16 00 06 00 0E 3C 09")}),
    # GosE8ControlActivity.java:3366: only byte 0 changes
    (Select, "programme", lamp(energy_saving=saving("03 05 50 16 00 06 00 0E 3C 09")), "Off", {"energy_saving": saving(SAVING)}),
    # SetE8IphoneModeDialog.java:575, 594-612
    (Number, "power_saving_ratio", lamp(), 5.0, {"energy_saving": saving("00 05 5F 16 00 06 00 0E 3C 09")}),
    (Number, "power_saving_ratio", lamp(energy_saving=saving("02 05 50 16 00 06 00 0E 3C 09")), 30.0, {"energy_saving": saving("02 05 46 16 00 06 00 0E 3C 09")}),
    # A new lamp reports zeros: every value can be set before the programme goes on.
    (Number, "power_saving_ratio", lamp(energy_saving=bytes(10)), 20.0, {"energy_saving": saving("00 00 50")}),
    (Time, "power_saving_start", lamp(energy_saving=bytes(10)), time(22), {"energy_saving": saving("00 00 00 16")}),
    (Time, "power_saving_end", lamp(), time(7), {"energy_saving": saving("00 05 50 16 00 07 00 0E 3C 09")}),
    # SetE8AdaptModeDialog.java:607-610
    (Number, "acclimation_days", lamp(energy_saving=bytes(10)), 30.0, {"energy_saving": saving("00 00 00 00 00 00 00 1E")}),
    (Number, "acclimation_brightness", lamp(), 90.0, {"energy_saving": saving("00 05 50 16 00 06 00 0E 5A 09")}),
]


@pytest.mark.parametrize(("kind", "key", "attrs", "value", "sent"), WRITES)
def test_write(kind, key, attrs, value, sent) -> None:
    assert write(kind, key, attrs, value) == sent


MODE_NEEDED = [
    (Number, "color_temperature", 5, {0, 1}),
    (Number, "channel_1", 5, {0}),
    (Switch, "auto_return", True, {0}),
    (Light, "mood_light", {"on": False}, {0, 1}),
    (Switch, "moon", True, {1}),
    (Switch, "moon_phases", True, {1}),
    (Select, "moon_color", "Blue", {1}),
    (Number, "moon_brightness", 2, {1}),
    (Select, "programme", "Off", {1}),
    (Number, "power_saving_ratio", 10, {1}),
    (Time, "power_saving_start", time(20), {1}),
    (Time, "power_saving_end", time(20), {1}),
    (Number, "acclimation_days", 10, {1}),
    (Number, "acclimation_brightness", 70, {1}),
    (Select, "photo_lighting", "LPS", {3}),
    (Switch, "photo_auto_return", True, {3}),
    (Select, "mode", "Auto", {0, 1, 3, 4}),
]


@pytest.mark.parametrize(("kind", "key", "value", "modes"), MODE_NEEDED)
def test_write_needs_the_mode_of_the_app(kind, key, value, modes) -> None:
    """GosE8ControlActivity.java:2242 shows a control only in its mode, 6572-6602 covers all when off."""
    for mode in (None, 0, 1, 2, 3, 4):
        if mode in modes:
            assert write(kind, key, lamp(mode), value)
            refused(write, kind, key, lamp(mode, quick_display=LOOP), value)
        else:
            refused(write, kind, key, lamp(mode), value)


ON_SAVING, ON_CLOUD, ON_ACCLIMATION = (
    saving(f"0{n} 05 50 16 00 06 00 0E 3C 09") for n in (2, 1, 3)
)
REFUSED = [
    (Number, "color_temperature", lamp(energy_saving=ON_CLOUD), 3),
    (Number, "color_temperature", lamp(energy_saving=None), 3),
    (Number, "color_temperature", lamp(), 10),
    (Number, "color_temperature", lamp(), 2.5),
    (Number, "channel_1", lamp(0, Tc=None), 5),
    (Number, "channel_1", lamp(0, Tc=10), 5),
    (Number, "channel_1", lamp(0, channel_2=None), 5),
    (Number, "channel_1", lamp(0, channel_2=101), 5),
    (Number, "channel_1", lamp(0), 101),
    (Select, "fan_speed", lamp(BK9=None), "Low"),
    (Select, "fan_speed", lamp(BK9=BK9[:99]), "Low"),
    (Select, "photo_lighting", lamp(3), "Custom"),
    (Switch, "moon", lamp(moon=None), True),
    (Switch, "moon", lamp(moon=True), True),  # old firmware: one bit
    (Switch, "moon_phases", lamp(moon=bytes(7)), True),
    (Select, "moon_color", lamp(moon=bytes(7)), "Blue"),
    (Select, "moon_color", lamp(moon=bytes((1, 1, 1, 0, 3, 26, 0))), "Blue"),
    (Number, "moon_brightness", lamp(moon=bytes((1, 1, 1, 0, 3, 26, 0))), 3),
    (Number, "moon_brightness", lamp(), 0),
    (Number, "moon_brightness", lamp(), 6),
    (Select, "programme", lamp(energy_saving=None), "Off"),
    # One of three (GosE8ControlActivity.java:3355-3396)
    (Select, "programme", lamp(energy_saving=ON_SAVING), "Acclimation"),
    (Select, "programme", lamp(energy_saving=ON_CLOUD), "Power saving"),
    (Select, "programme", lamp(energy_saving=ON_ACCLIMATION), "Cloud pattern"),
    (Number, "power_saving_ratio", lamp(energy_saving=ON_CLOUD), 10),
    (Number, "acclimation_days", lamp(energy_saving=ON_SAVING), 10),
    # Values the app's dialogs cannot send
    (Select, "programme", lamp(energy_saving=saving("00 14")), "Cloud pattern"),
    (Select, "programme", lamp(energy_saving=bytes(10)), "Power saving"),
    (Select, "programme", lamp(energy_saving=saving("00 00 45 16 00 06 00")), "Power saving"),
    (Select, "programme", lamp(energy_saving=saving("00 00 50 06 00 06 00")), "Power saving"),
    (Select, "programme", lamp(energy_saving=saving("00 00 50 18 00 06 00")), "Power saving"),
    (Select, "programme", lamp(energy_saving=saving("00 00 50 16 3C 06 00")), "Power saving"),
    (Select, "programme", lamp(auto=schedule((6, 0, 9))), "Power saving"),
    (Select, "programme", lamp(auto=None), "Power saving"),
    (Select, "programme", lamp(energy_saving=bytes(10)), "Acclimation"),
    (Select, "programme", lamp(energy_saving=saving("00 00 00 00 00 00 00 1F 3C")), "Acclimation"),
    (Select, "programme", lamp(energy_saving=saving("00 00 00 00 00 00 00 0E 31")), "Acclimation"),
    (Select, "programme", lamp(energy_saving=saving("00 00 00 00 00 00 00 0E 5B")), "Acclimation"),
    (Number, "power_saving_ratio", lamp(), 7),
    (Number, "power_saving_ratio", lamp(), 35),
    (Number, "acclimation_brightness", lamp(), 95),
    # SetE8IphoneTimeDialog.java:130-143: full hours, never the hour of the other end
    (Time, "power_saving_start", lamp(), time(20, 30)),
    (Time, "power_saving_start", lamp(), time(6)),
    (Time, "power_saving_end", lamp(), time(22)),
    (Light, "mood_light", lamp(RGB=None), {"on": False}),
    (Light, "mood_light", lamp(RGB=RGB[:10]), {"on": True, "effect": "Bad Boys"}),
    (Light, "mood_light", lamp(), {"on": True, "effect": "Disco"}),
]


@pytest.mark.parametrize(("kind", "key", "attrs", "value"), REFUSED)
def test_refused(kind, key, attrs, value) -> None:
    refused(write, kind, key, attrs, value)


# --- Power, clock, memory ---------------------------------------------------------------------


def test_power() -> None:
    """GosE8ControlActivity.java:3767-3782."""
    for attrs in ({}, lamp(2), lamp(3), lamp(quick_display=bytes((1, 9, 0)))):
        assert PRODUCT.power(attrs, False) == {"MODE": 2}
    assert PRODUCT.power({}, True) == {"MODE": 0}
    assert PRODUCT.power({"MODE": 2, "_last_mode": 1}, True) == {"MODE": 1}
    assert PRODUCT.power({"MODE": 2, "_last_mode": 3}, True) == {"MODE": 0}
    assert PRODUCT.power({"MODE": 3, "_last_mode": 1}, True) == {"MODE": 3}
    assert [PRODUCT.is_on(a) for a in ({}, {"MODE": 2}, {"MODE": 0}, {"MODE": 3})] == [None, False, True, True]


def test_remember() -> None:
    assert PRODUCT.remember(lamp(1)) == {"_last_mode": 1, "_mood": 4}
    assert PRODUCT.remember(lamp(1, RGB=b"\2" + RGB[1:]))["_mood"] == 2
    assert PRODUCT.remember(lamp(2, RGB=bytes(37))) == PRODUCT.remember({}) == {}


def test_clock() -> None:
    """GosE8ControlActivity.java:6498-6525."""
    assert PRODUCT.clock(datetime(2026, 12, 22, 13, 45, 30)) == {"time": bytes((1, 26, 12, 22, 13, 45, 30))}
    assert write(Button, "sync_time", {}, None)["time"][0] == 1


def demo(text: str, until: float = 0) -> dict:
    return {"quick_display": bytes.fromhex(text), "_demo_until": until}


def test_start_demo() -> None:
    """E8AutoPowerActivity.java:2215 play, 2250-2309 loop, 892-933 position: the last two only while it runs."""
    start = demo("01 00 00", END)
    later = demo("01 0E 20", NOW.timestamp() + 71)  # 568 minutes of the day are left
    # The lamp may report a single run for ever, so an old 01 does not count as a running demo.
    for attrs in (lamp(), lamp(quick_display=None), lamp(**demo("01 09 00")), lamp(**demo("01 09 00", END - 180))):
        assert write(Select, "demo", attrs, "Once") == act("start_demo", attrs) == start
        assert write(Select, "demo", attrs, "Loop") == [start, demo("02 00 00")]
        assert act("start_demo", attrs, time="14:32") == [start, later]
        assert act("start_demo", attrs, time="14:32", loop=True) == [start, demo("02 0E 20")]
    for running in (demo("01 00 00", END), demo("02 09 00")):
        attrs = lamp(**running)
        assert write(Select, "demo", attrs, "Once") == start
        assert write(Select, "demo", attrs, "Loop") == demo("02 00 00")
        assert act("start_demo", attrs, time="14:32") == later


def test_start_demo_refused() -> None:
    for mode in (None, 0, 2, 3, 4):
        refused(act, "start_demo", lamp(mode))
    # E8AutoPowerActivity.java:2207: nothing without time points
    for auto in (None, bytes(266), schedule((24, 5, 0))):
        refused(act, "start_demo", lamp(auto=auto))
        refused(write, Select, "demo", lamp(auto=auto), "Once")


def test_stop_demo_always_works() -> None:
    """GosE8ControlActivity.java:2917."""
    for mode in (None, 0, 1, 2, 3, 4):
        assert write(Select, "demo", lamp(mode, **demo("02 0E 20", END)), "Off") == demo("00 0E 20")
    assert write(Select, "demo", {}, "Off") == demo("00 00 00")


@pytest.mark.parametrize(
    ("raw", "left", "runs"),
    [
        ("02 00 00", None, True), ("02 00 00", 0, True),
        ("01 00 00", 1, True), ("01 00 00", 0, False),
        ("01 00 00", None, False),  # started on the phone
        ("00 00 00", 1, False),  # stopped on the phone
        (None, 1, True), (None, None, False),
    ],
)
def test_what_a_demo_blocks(raw, left, runs) -> None:
    attrs = lamp(
        quick_display=raw and bytes.fromhex(raw), _demo_until=None if left is None else NOW.timestamp() + left
    )
    off = PRODUCT.power(attrs, False)
    if runs:
        refused(write, Switch, "moon", attrs, False)
        assert off == [{"MODE": 2, "_demo_until": 0}, demo("00 00 00")]
    else:
        assert write(Switch, "moon", attrs, False)
        assert off == {"MODE": 2}


# --- Mood light -------------------------------------------------------------------------------

EFFECT = bytes.fromhex("01020032640001")  # Deep Breath, ColourDiscModeFragment.java:42
BREATH = EFFECT + bytes((0, 0, 255)) + RGB[10:]
OFF_BREATH = b"\0" + BREATH[1:]
RAINBOW = bytes((1,)) + RGB[1:]

MOOD = [
    # ColourDiscFragment.java:141-145
    (RGB, {}, {"rgb": (0, 255, 0), "brightness": 255}, b"\4" + RGB[1:34] + bytes((0, 255, 0))),
    # ColourDiscModeFragment.java:318-373, whole blob so the palette colour stays
    (RGB, {}, {"effect": "Deep Breath"}, BREATH),
    (RGB, {}, {"effect": "Breathing Rainbow"}, bytes.fromhex("010c0032640001ffffff") + RGB[10:]),
    (RGB, {}, {"effect": "DJ Laser"}, bytes.fromhex("0122003264000100ffff") + RGB[10:]),
    # ColourDiscModeFragment.java:187-229: the colour of the effect
    (RGB, {}, {"effect": "Deep Breath", "rgb": (9, 8, 7)}, EFFECT + bytes((9, 8, 7)) + RGB[10:]),
    (RGB, {}, {"effect": "Deep Breath", "brightness": 51}, EFFECT + bytes((0, 0, 51)) + RGB[10:]),
    (BREATH, {}, {"rgb": (9, 8, 7)}, EFFECT + bytes((9, 8, 7)) + RGB[10:]),
    # An effect without a colour choice always gets white; a colour alone goes to the palette
    (RGB, {}, {"effect": "Bad Boys", "rgb": (9, 8, 7), "brightness": 9}, bytes.fromhex("01290032640001ffffff") + RGB[10:]),
    (RAINBOW, {}, {"rgb": (9, 8, 7)}, b"\4" + RGB[1:34] + bytes((9, 8, 7))),
    (OFF_BREATH, {"_mood": 1}, {"rgb": (9, 8, 7)}, b"\4" + BREATH[1:34] + bytes((9, 8, 7))),
    # ColourDiscFragment.java:150-153: the way back from an effect to a colour
    (BREATH, {}, {"effect": "off", "rgb": (9, 8, 7), "brightness": 255}, b"\4" + BREATH[1:34] + bytes((9, 8, 7))),
    (BREATH, {}, {"effect": "off"}, b"\4" + BREATH[1:]),
    (OFF_BREATH, {"_mood": 1}, {"effect": "off", "brightness": 100}, b"\4" + BREATH[1:34] + bytes((100, 0, 0))),
    # MicrophoneFragment.java:175
    (RGB, {}, {"effect": "Microphone"}, b"\2" + RGB[1:]),
    # ColourDiscControlActivity.java:503-574
    (b"\0" + RGB[1:], {"_mood": 1}, {}, b"\1" + RGB[1:]),
    (b"\0" + RGB[1:], {}, {}, b"\4" + RGB[1:]),
    (b"\2" + RGB[1:], {"_mood": 4}, {}, b"\2" + RGB[1:]),
    # Brightness scales the colour (report, section 8 notes)
    (RGB, {}, {"rgb": (255, 0, 100), "brightness": 51}, RGB[:34] + bytes((51, 0, 20))),
    (RGB, {}, {"brightness": 100}, RGB[:34] + bytes((100, 0, 0))),
    (RGB[:34] + bytes(3), {}, {"brightness": 100}, RGB[:34] + bytes((100, 100, 100))),
    (OFF_BREATH, {"_mood": 1}, {"brightness": 100}, EFFECT + bytes((0, 0, 100)) + RGB[10:]),
    # A color alone keeps the brightness
    (RGB[:34] + bytes((51, 0, 20)), {}, {"rgb": (0, 255, 0)}, RGB[:34] + bytes((0, 51, 0))),
    (RGB[:34] + bytes(3), {}, {"rgb": (0, 255, 0)}, RGB[:34] + bytes((0, 255, 0))),
    (EFFECT + bytes((0, 0, 51)) + RGB[10:], {}, {"rgb": (255, 0, 0)}, EFFECT + bytes((51, 0, 0)) + RGB[10:]),
]


@pytest.mark.parametrize(("raw", "memory", "want", "sent"), MOOD)
def test_mood_light(raw, memory, want, sent) -> None:
    result = write(Light, "mood_light", lamp(RGB=raw, **memory), {"on": True, **want})
    assert result == {"RGB": sent}
    assert len(result["RGB"]) == 37


def test_mood_light_off_and_effect_without_brightness() -> None:
    assert write(Light, "mood_light", lamp(), {"on": False}) == {"RGB": b"\0" + RGB[1:]}
    refused(write, Light, "mood_light", lamp(RGB=RAINBOW), {"on": True, "brightness": 9})


def test_effect_codes() -> None:
    """ColourDiscModeFragment.java:42 and 198 (positions with a colour)."""
    codes = "0c 0a 09 2b 0e 37 12 21 02 26 2a 04 11 29 22 27 07 08"
    assert bytes(code for code, _, _ in e8.EFFECTS.values()) == bytes.fromhex(codes)
    with_colour = [index for index, effect in enumerate(e8.EFFECTS.values()) if effect[2]]
    assert with_colour == [3, 4, 5, 6, 8, 11, 14]


def test_mood_light_read() -> None:
    read = entity(Light, "mood_light").read
    assert entity(Light, "mood_light").effects[0] == "off"
    assert read({}) is None
    assert read({"RGB": b"\5" + RGB[1:]}) is None
    assert read({"RGB": bytes(37)}) == {"on": False}
    assert read({"RGB": RGB}) == {"on": True, "effect": "off", "brightness": 254, "rgb": (255, 0, 0)}
    assert read({"RGB": BREATH}) == {"on": True, "effect": "Deep Breath", "brightness": 255, "rgb": (0, 0, 255)}
    assert read({"RGB": RAINBOW}) == {"on": True, "effect": "Breathing Rainbow"}
    assert read({"RGB": b"\1\xff" + RGB[2:]}) == {"on": True, "effect": None}
    assert read({"RGB": b"\2" + RGB[1:]}) == {"on": True, "effect": "Microphone"}
    assert read({"RGB": RGB[:34] + bytes(3)}) == {"on": True, "effect": "off", "brightness": 0, "rgb": (0, 0, 0)}


@pytest.mark.parametrize(
    ("product", "serial", "exists"),
    [
        (0, b"E8_M299999", True), (2, b"E8_M150001", False), (3, b"E8_F150001", False),
        (2, b"E8_M150000", True), (2, b"E8_M1\0\0\0\0\0", True), (2, None, True), (None, b"E8_M199999", True),
    ],
)
def test_mood_light_exists(product, serial, exists) -> None:
    """GosE8ControlActivity.java:5984-6052."""
    attrs = {"product": product, "serial_number": serial}
    assert entity(Light, "mood_light").exists(attrs) is exists
    assert entity(Switch, "mood_light_auto").exists(attrs) is exists


# --- Schedule ---------------------------------------------------------------------------------


def test_set_schedule() -> None:
    """E8AutoFragment.java:4719 sends Tc and auto; the order on the wire is channel 1 to 8."""
    levels = [10, 20, 30, 40, 50, 60, 70, 80]
    points = [{"time": "23:59", "level": 5}, {"time": "00:00", "values": levels}]
    expected = bytes((23, 2, 1, 0, 0, *levels, 2, 23, 59, *[5] * 8)).ljust(266, b"\0")
    assert act("set_schedule", lamp(), points=points) == {"Tc": 4, "auto": expected}
    assert act("set_schedule", lamp(Tc=None), points=points, color_temperature=7)["Tc"] == 7
    refused(act, "set_schedule", lamp(Tc=None), points=points)
    refused(act, "set_schedule", lamp(), points=[])
    refused(act, "set_schedule", lamp(), points=[{"time": "01:00", "level": 5}] * 2)
    refused(act, "set_schedule", lamp(), points=[{"time": "01:00", "values": [5] * 7}])


@pytest.mark.parametrize("count", [1, 12])
def test_schedule_out_and_back(count) -> None:
    points = [{"time": f"{hour:02d}:05", "values": list(range(hour, hour + 8))} for hour in range(count)]
    attrs = lamp(**act("set_schedule", lamp(), points=points))
    sensor = entity(Sensor, "schedule")
    assert sensor.read(attrs) == count
    assert sensor.extra(attrs) == {"points": points}


def test_schedule_read() -> None:
    sensor = entity(Sensor, "schedule")
    assert (sensor.read({}), sensor.extra({})) == (None, {})
    assert sensor.read({"auto": bytes(266)}) == 0  # DataDecodeUtil.java:162
    # E8AutoPowerActivity.java:2144-2151 can store 24:00, which is midnight.
    attrs = {"auto": schedule((0, 0, 0), (8, 0, 80), (24, 0, 0))}
    assert (sensor.read(attrs), sensor.extra(attrs)["points"][0]["time"]) == (2, "00:00")
    assert sensor.read({"auto": schedule((24, 1, 0))}) is None
    assert sensor.read({"auto": schedule((1, 60, 0))}) is None
    assert sensor.read({"auto": schedule((1, 0, 101))}) is None
    assert sensor.read({"auto": b"\xff\x19" + bytes(264)}) is None
    # E8QuicklySetUpActivity3.java:264: a day of 4 hours has the same point twice
    assert sensor.read({"auto": schedule((6, 0, 0), (8, 0, 80), (8, 0, 80), (10, 0, 0))}) == 3


ADJUST = [
    # E8AutoPowerActivity.java:1022-1088: a channel at 0 stays 0
    ({"brightness": 30}, [(6, 0, 0), (7, 0, 94), (8, 0, 100), (16, 0, 100), (17, 0, 94), (18, 0, 0)]),
    ({"brightness": -70}, [(6, 0, 0), (7, 0, 0), (8, 0, 10), (16, 0, 10), (17, 0, 0), (18, 0, 0)]),
    # E8AutoPowerActivity.java:1950-2027, but 24:00 becomes 00:00
    ({"move": 360}, [(0, 0, 0), (12, 0, 0), (13, 0, 64), (14, 0, 80), (22, 0, 80), (23, 0, 64)]),
    ({"move": -390}, [(0, 30, 64), (1, 30, 80), (9, 30, 80), (10, 30, 64), (11, 30, 0), (23, 30, 0)]),
    # E8AutoPowerActivity.java:2028-2200
    ({"stretch": 120}, [(5, 0, 0), (6, 0, 64), (7, 0, 80), (17, 0, 80), (18, 0, 64), (19, 0, 0)]),
    ({"stretch": 780}, [(0, 0, 0), (0, 30, 64), (1, 30, 80), (22, 30, 80), (23, 30, 64), (23, 55, 0)]),
    ({"stretch": 1000}, [(0, 0, 0), (0, 10, 64), (0, 20, 80), (23, 35, 80), (23, 45, 64), (23, 55, 0)]),
    ({"stretch": -120}, [(7, 0, 0), (8, 0, 64), (9, 0, 80), (15, 0, 80), (16, 0, 64), (17, 0, 0)]),
    ({"stretch": -1000}, [(11, 30, 0), (11, 40, 64), (11, 50, 80), (12, 10, 80), (12, 20, 64), (12, 30, 0)]),
]


@pytest.mark.parametrize(("change", "points"), ADJUST)
def test_adjust_schedule(change, points) -> None:
    assert act("adjust_schedule", lamp(), **change) == {"auto": schedule(*points)}


@pytest.mark.parametrize(
    ("stored", "change", "points"),
    [
        # E8AutoPowerActivity.java:2028-2190 counts with minute 1440
        (
            [(14, 0, 0), (15, 0, 64), (16, 0, 80), (22, 0, 80), (23, 0, 64), (24, 0, 0)], -120,
            [(15, 0, 0), (16, 0, 64), (17, 0, 80), (21, 0, 80), (22, 0, 64), (23, 0, 0)],
        ),
        ([(0, 0, 0), (8, 0, 80), (16, 0, 80), (24, 0, 0)], -120, [(1, 0, 0), (9, 0, 80), (15, 0, 80), (23, 0, 0)]),
        ([(14, 0, 0), (16, 0, 80), (22, 0, 80), (24, 0, 0)], 120, [(13, 0, 0), (15, 0, 80), (23, 0, 80), (23, 55, 0)]),
        # From here the end is stored as 00:00, which sorts first
        (
            [(0, 0, 0), (14, 0, 0), (15, 0, 64), (16, 0, 80), (22, 0, 80), (23, 0, 64)], -120,
            [(15, 0, 0), (16, 0, 64), (17, 0, 80), (21, 0, 80), (22, 0, 64), (23, 0, 0)],
        ),
        ([(14, 0, 0), (16, 0, 80), (24, 0, 0)], -1, [(0, 0, 0), (14, 0, 0), (16, 0, 80)]),
        # The same dark point is the start of a day that ends dark
        ([(0, 0, 0), (6, 0, 0), (12, 0, 80), (20, 0, 0)], -120, [(1, 0, 0), (7, 0, 0), (11, 0, 80), (19, 0, 0)]),
    ],
)
def test_stretch_a_day_that_ends_at_24(stored, change, points) -> None:
    assert act("adjust_schedule", lamp(auto=schedule(*stored)), stretch=change) == {"auto": schedule(*points)}


def test_adjust_schedule_refused() -> None:
    refused(act, "adjust_schedule", lamp())
    refused(act, "adjust_schedule", lamp(), brightness=5, move=5)
    for auto in (None, bytes(266), schedule((24, 5, 0))):
        refused(act, "adjust_schedule", lamp(auto=auto), brightness=5)
    refused(act, "adjust_schedule", lamp(auto=schedule((6, 0, 0))), stretch=60)
    # Light from 16:00 to 02:00: the first and the last point move, so the light would get longer and not shorter
    overnight = schedule((2, 0, 0), (16, 0, 0), (18, 0, 80), (23, 0, 80))
    for change in (-60, 60):
        with pytest.raises(ServiceValidationError, match="the opposite"):
            act("adjust_schedule", lamp(auto=overnight), stretch=change)
    # A break at noon that is longer than the night
    twice_a_day = schedule((6, 0, 0), (7, 0, 80), (8, 0, 0), (20, 0, 0), (21, 0, 80), (22, 0, 0))
    assert act("adjust_schedule", lamp(auto=twice_a_day), stretch=60) == {
        "auto": schedule((5, 30, 0), (6, 30, 80), (7, 30, 0), (20, 30, 0), (21, 30, 80), (22, 30, 0))
    }
    late = schedule((0, 0, 0), (8, 0, 80), (16, 0, 80), (24, 0, 0))
    assert act("adjust_schedule", lamp(auto=late), brightness=5) == {
        "auto": schedule((0, 0, 0), (8, 0, 85), (16, 0, 85))
    }
    # E8AutoPowerActivity.java:2126, 2144: "expand" can store two different points at midnight.
    twice = schedule((0, 0, 10), (8, 0, 80), (24, 0, 20))
    for change in ({"brightness": 5}, {"move": 5}):
        with pytest.raises(ServiceValidationError, match="same time"):
            act("adjust_schedule", lamp(auto=twice), **change)
    # Points 5 minutes apart: they get 10, so a shorter day gets longer, or a longer one loses its order.
    refused(act, "adjust_schedule", lamp(auto=schedule((0, 0, 0), (0, 5, 80), (0, 10, 80), (0, 15, 0))), stretch=-10)
    refused(act, "adjust_schedule", lamp(auto=schedule((21, 5, 0), (21, 15, 0))), stretch=-60)
    refused(act, "adjust_schedule", lamp(auto=schedule(*((0, n * 5, 50) for n in range(7)))), stretch=10)
    # The 10 minutes between points would push the first one before midnight, or the last one after it.
    early = schedule(*((0, n * 5, 50) for n in range(11)), (2, 30, 0))
    late = schedule(*((23, minute, 50) for minute in (0, 40, 45, 50, 55)))
    for points in (early, late):
        with pytest.raises(ServiceValidationError, match="do not fit"):
            act("adjust_schedule", lamp(auto=points), stretch=-200)
    # Two points would end at the same time.
    tight = schedule((0, 0, 1), (0, 5, 1), (0, 10, 1), (0, 15, 1), (0, 20, 1))
    refused(act, "adjust_schedule", lamp(auto=tight), stretch=60)
    refused(act, "adjust_schedule", lamp(auto=schedule(*[(n, 0, 1) for n in range(13)])), move=5)


def test_easy_setup() -> None:
    """E8QuicklySetUpActivity2.java:194-232, E8QuicklySetUpActivity3.java:473-646."""
    assert act("easy_setup", lamp(0), mode="manual", species="fish_only", color_temperature=3) == {
        "MODE": 0, "Tc": 3, **{name: 60 for name in CHANNELS}
    }
    assert act("easy_setup", lamp(0), mode="auto", species="lps") == {"MODE": 1, "Tc": 4, "auto": DAY}
    refused(act, "easy_setup", lamp(0, Tc=None), mode="auto", species="lps")
    # E8QuicklySetUpActivity1.java:80-110
    peaks = {"sps": 100, "lps": 80, "soft_coral": 60, "sps_lps": 80, "soft_coral_lps": 70, "fish_only": 60}
    for species, peak in peaks.items():
        assert act("easy_setup", lamp(0), mode="manual", species=species)["channel_1"] == peak

    def day(sunrise, sunset, **more):
        data = {"mode": "auto", "species": "soft_coral_lps"}
        return act("easy_setup", lamp(**more), **data, sunrise=sunrise, sunset=sunset)["auto"]

    # The app writes hour 24 here (E8QuicklySetUpActivity3.java:541-547).
    assert day("15:00", "01:00") == schedule((0, 0, 56), (1, 0, 0), (15, 0, 0), (16, 0, 56), (17, 0, 70), (23, 0, 70))
    assert day("06:00", "10:00") == schedule((6, 0, 0), (7, 0, 56), (8, 0, 70), (9, 0, 56), (10, 0, 0))
    refused(day, "06:00", "09:55")
    refused(day, "06:00", "06:00")
    refused(day, "06:00", "18:00", energy_saving=ON_CLOUD)
    for programme in (ON_CLOUD, None):
        assert act("easy_setup", lamp(0, energy_saving=programme), mode="manual", species="lps")["MODE"] == 0
        # E8AutoFragment.java:897-925: from here the app asks first, and ends the cloud pattern
        refused(act, "easy_setup", lamp(1, energy_saving=programme), mode="manual", species="lps")


@pytest.mark.parametrize(
    ("data", "code", "points"),
    [
        # E8GetWeatherDataUtils.java:81-86, 170-175
        ({"region": "Bali", "season": "Spring"}, 0, [(6, 20, 0), (7, 20, 50), (8, 20, 100), (16, 30, 100), (17, 30, 50), (18, 30, 0)]),
        ({"region": "Palawan", "season": "Winter"}, 11, [(6, 10, 0), (7, 10, 50), (8, 10, 100), (15, 50, 100), (16, 50, 50), (17, 50, 0)]),
        # Region 4 keeps its own row; the app sends Bali by mistake (SetE8DemoWeatherDialog.java:1713)
        ({"region": "Great Barrier Reef", "season": "Summer"}, 17, [(5, 35, 0), (6, 35, 50), (7, 35, 100), (16, 45, 100), (17, 45, 50), (18, 45, 0)]),
        # SetE8DemoWeatherDialog.java:1452-1590, 1706
        ({"sunrise": "07:00", "sunset": "15:00", "season": "Autumn"}, 18, [(7, 0, 0), (8, 0, 80), (9, 0, 100), (13, 0, 100), (14, 0, 80), (15, 0, 0)]),
        ({"sunrise": "20:00", "sunset": "06:00", "season": "Winter"}, 19, [(4, 0, 100), (5, 0, 80), (6, 0, 0), (20, 0, 0), (21, 0, 80), (22, 0, 100)]),
        # The app gives these points the wrong levels: it sorts before it hands them out
        ({"sunrise": "23:00", "sunset": "09:00", "season": "Winter"}, 19, [(0, 0, 80), (1, 0, 100), (7, 0, 100), (8, 0, 80), (9, 0, 0), (23, 0, 0)]),
    ],
)
def test_set_cloud_pattern(data, code, points) -> None:
    for before in (0, 1):
        attrs = lamp(energy_saving=bytes((before,)) + saving(SAVING)[1:])
        assert act("set_cloud_pattern", attrs, **data) == {
            "energy_saving": bytes((1, code)) + saving(SAVING)[2:], "auto": schedule(*points)
        }


def test_every_cloud_pattern_starts_and_ends_as_in_the_app() -> None:
    """E8GetWeatherDataUtils.java:77-244, first and last point of codes 0 to 19."""
    expected = """0620-1830 0630-1810 0610-1815 0600-1830 0620-1825 0605-1830 0605-1815 0615-1805
        0610-1815 0545-1825 0555-1805 0610-1750 0635-1835 0540-1915 0615-1830 0705-1745
        0605-1805 0535-1845 0615-1825 0640-1745""".split()
    seen = []
    for region in ("Bali", "Sabah", "Palawan", "Okinawa", "Great Barrier Reef"):
        for season in ("Spring", "Summer", "Autumn", "Winter"):
            sent = act("set_cloud_pattern", lamp(), region=region, season=season)
            assert sent["energy_saving"][1] == len(seen)
            auto = sent["auto"]
            seen.append(f"{auto[3]:02d}{auto[4]:02d}-{auto[58]:02d}{auto[59]:02d}")
    assert seen == expected


def test_set_cloud_pattern_refused() -> None:
    region = {"region": "Bali", "season": "Spring"}
    refused(act, "set_cloud_pattern", lamp(energy_saving=ON_SAVING), **region)
    refused(act, "set_cloud_pattern", lamp(energy_saving=None), **region)
    refused(act, "set_cloud_pattern", lamp(), season="Spring")
    refused(act, "set_cloud_pattern", lamp(), **region, sunrise="06:00", sunset="18:00")
    refused(act, "set_cloud_pattern", lamp(), season="Spring", sunrise="06:00", sunset="13:55")
    with pytest.raises(vol.Invalid):
        act("set_cloud_pattern", lamp(), season="Spring", sunrise="06:00")


@pytest.mark.parametrize(
    ("change", "levels"),
    [
        (0, [10, 20, 30, 40, 50, 60, 70, 80]), (30, [40, 50, 60, 70, 80, 90, 100, 100]),
        (-25, [0, 0, 5, 15, 25, 35, 45, 55]),
    ],
)
def test_adjust_brightness(change, levels) -> None:
    """The levels the app shows after a save, E8ManualPowerActivity.java:591-675."""
    sent = {"Tc": 4, **dict(zip(CHANNELS, levels))}
    assert act("adjust_brightness", lamp(0), brightness=change) == sent
    # A channel at 0 follows too, and the next channel write builds on the new levels.
    assert act("adjust_brightness", lamp(0, channel_1=0), brightness=5)["channel_1"] == 5
    assert write(Number, "channel_2", lamp(0, **sent), 7) == sent | {"channel_2": 7}
    for unknown in ({"channel_4": None}, {"channel_4": 101}, {"Tc": None}):
        refused(act, "adjust_brightness", lamp(0, **unknown), brightness=change)


def test_set_photo_light() -> None:
    """SetPhotoCustomDialog.java:971."""
    assert act("set_photo_light", lamp(3), values=list(range(8))) == {"photo_lighting": bytes(range(8))}
    for values in ([1] * 7, [1] * 9, [101] * 8, [-1] * 8):
        with pytest.raises(vol.Invalid):
            act("set_photo_light", lamp(3), values=values)


ACTIONS = [
    ("set_schedule", {"points": [{"time": "01:00", "level": 5}]}, {1}, True),
    ("adjust_schedule", {"move": 5}, {1}, True),
    ("easy_setup", {"mode": "auto", "species": "sps"}, {0, 1}, True),
    ("set_cloud_pattern", {"region": "Bali", "season": "Spring"}, {1}, False),
    ("adjust_brightness", {"brightness": 5}, {0}, False),
    ("set_photo_light", {"values": [5] * 8}, {3}, False),
    ("preview_light", {"values": [5] * 8}, {1}, True),
]


def test_preview_light() -> None:
    values = list(range(8))
    assert act("preview_light", lamp(), values=values) == {"Tc": 4, "display": bytes(values)}
    refused(act, "preview_light", lamp(Tc=None), values=values)


@pytest.mark.parametrize(("name", "data", "modes", "blocked_by_cloud"), ACTIONS)
def test_action_needs_the_mode_of_the_app(name, data, modes, blocked_by_cloud) -> None:
    for mode in (None, 0, 1, 2, 3, 4):
        if mode in modes:
            assert act(name, lamp(mode), **data)
            refused(act, name, lamp(mode, quick_display=LOOP), **data)
            if blocked_by_cloud:  # E8AutoFragment.java:4175-4195, 4490, 4558
                refused(act, name, lamp(mode, energy_saving=ON_CLOUD), **data)
                refused(act, name, lamp(mode, energy_saving=None), **data)
        else:
            refused(act, name, lamp(mode), **data)


def test_every_action_is_covered() -> None:
    assert {name for name, *_ in ACTIONS} | {"start_demo"} == set(PRODUCT.actions)


# --- Reads ------------------------------------------------------------------------------------


def test_output(monkeypatch) -> None:
    """RoomDelAdapter.java:1613-1843."""
    sensors = [entity(Sensor, name) for name in CHANNELS]

    def output(attrs):
        return [sensor.read(attrs) for sensor in sensors]

    monkeypatch.setattr(e8.dt_util, "now", lambda: datetime(2026, 12, 22, 7, 30))
    assert output(lamp(0)) == list(CHANNELS.values())
    assert output(lamp(1)) == [72] * 8
    assert output(lamp(2)) == [0] * 8
    assert output(lamp(3)) == list(range(1, 9))
    for attrs in ({}, lamp(4), lamp(1, auto=None), lamp(1, auto=bytes(266)), lamp(0, **dict.fromkeys(CHANNELS))):
        assert output(attrs) == [None] * 8


@pytest.mark.parametrize(
    ("kind", "key", "attrs", "value"),
    [
        (Sensor, "mode", lamp(2), "Off"), (Sensor, "mode", lamp(3), "Photo mode"), (Sensor, "mode", lamp(4), None),
        (Select, "mode", lamp(2), None), (Select, "mode", lamp(1), "Auto"),
        (Number, "color_temperature", lamp(Tc=9), 9), (Number, "color_temperature", lamp(Tc=10), None),
        (Number, "channel_2", lamp(), 20),
        (Switch, "key_sound", {"BK1": False}, False), (Switch, "key_sound", {}, None),
        (Select, "fan_speed", lamp(), "Mid"), (Select, "fan_speed", lamp(BK9=bytes((0, 3)) + BK9[2:]), None),
        (Switch, "moon", lamp(), True), (Switch, "moon", lamp(moon=True), None),
        (Select, "moon_color", lamp(), "Blue"), (Select, "moon_color", lamp(moon=bytes(7)), None),
        (Number, "moon_brightness", lamp(), 3), (Number, "moon_brightness", lamp(moon=bytes(7)), None),
        # SetE8LightModelDialog.java:435-441
        (Sensor, "lunar_day", lamp(), 7), (Sensor, "lunar_day", lamp(moon=bytes(7)), 1),
        (Sensor, "lunar_day", lamp(moon=b"\xff" * 7), 30), (Sensor, "lunar_day", {}, None),
        (Select, "programme", lamp(energy_saving=ON_CLOUD), "Cloud pattern"),
        (Select, "programme", lamp(energy_saving=b"\4" * 10), None),
        (Number, "power_saving_ratio", lamp(), 20), (Number, "power_saving_ratio", lamp(energy_saving=bytes(10)), None),
        (Time, "power_saving_start", lamp(), time(22)), (Time, "power_saving_end", lamp(), time(6)),
        (Time, "power_saving_end", lamp(energy_saving=b"\x18" * 10), None),
        (Number, "acclimation_days", lamp(), 14), (Number, "acclimation_brightness", lamp(), 60),
        (Sensor, "acclimation_days_left", lamp(), None),
        (Sensor, "acclimation_days_left", lamp(energy_saving=ON_ACCLIMATION), 9),
        (Sensor, "acclimation_level", lamp(), None),
        # SetE8AdaptModeDialog.java:122: day 6 of 10 from 60 %
        (Sensor, "acclimation_level", lamp(energy_saving=saving("03 05 50 16 00 06 00 0A 3C 05")), 80),
        (Sensor, "acclimation_level", lamp(energy_saving=saving("03 05 50 16 00 06 00 0A 3C 00")), 100),
        (Sensor, "acclimation_level", lamp(energy_saving=saving("03 05 50 16 00 06 00 1E 32 02")), 97),  # 96.67
        (Sensor, "acclimation_level", lamp(energy_saving=saving("03 05 50 16 00 06 00 0A 00 14")), 0),
        (Select, "demo", lamp(quick_display=bytes((2, 0, 0))), "Loop"),
        (Select, "photo_lighting", lamp(photo_lighting=bytes((80, 80, 80, 80, 20, 20, 20, 20))), "SPS"),
        (Select, "photo_lighting", lamp(), "Custom"), (Select, "photo_lighting", {}, None),
    ],
)
def test_read(kind, key, attrs, value) -> None:
    assert entity(kind, key).read(attrs) == value


def test_programme_shows_the_cloud_pattern() -> None:
    extra = entity(Select, "programme").extra
    assert extra(lamp(energy_saving=ON_CLOUD)) == {"region": "Sabah", "season": "Summer"}
    assert extra(lamp(energy_saving=saving("01 13"))) == {"region": "Custom", "season": "Winter"}
    assert extra(lamp(energy_saving=saving("01 14"))) == extra(lamp()) == extra({}) == {}


def test_moon_controls_are_hidden_as_in_the_app() -> None:
    """SetE8LightModelDialog.java:262-284, 343-361."""
    phases, colour, brightness = (
        entity(kind, key).usable
        for kind, key in ((Switch, "moon_phases"), (Select, "moon_color"), (Number, "moon_brightness"))
    )
    for moon, shown in ((None, (1, 1)), (bytes(7), (0, 0)), (b"\1" + bytes(6), (1, 1)), (b"\1\1" + bytes(5), (1, 0))):
        assert (phases(lamp(moon=moon)), colour(lamp(moon=moon)), brightness(lamp(moon=moon))) == (*shown, shown[1])


def test_info() -> None:
    attrs = {"product": 2, "serial_number": b"E8_M100042", "FW_Version": b"E8S0001\0"}
    assert PRODUCT.info(attrs) == {"serial_number": "E8_M100042", "sw_version": "E8S0001", "model": "E8-150 Marine"}
    assert PRODUCT.info({"product": 4, "serial_number": bytes(10)}) == {}


def test_no_read_raises_on_random_bytes() -> None:
    rng = random.Random(8)
    for _ in range(300):
        attrs = {name: rng.randbytes(length) for name, length in PRODUCT.blobs.items()}
        attrs |= {name: rng.randrange(256) for name in ("Tc", "product", *CHANNELS)}
        attrs["MODE"] = rng.randrange(10)
        for item in PRODUCT.entities:
            item.read(attrs), item.usable(attrs), item.exists(attrs)
            if item.extra:
                item.extra(attrs)
        PRODUCT.info(attrs), PRODUCT.remember(attrs), PRODUCT.is_on(attrs)


def test_types_of_the_live_schema() -> None:
    """Live schema of product 53a6a71bb6164ee1a0c230b01d20c03e. All other names in use are uint8."""
    assert PRODUCT.blobs == {
        "auto": 266, "energy_saving": 10, "moon": 7, "RGB": 37, "BK9": 100, "quick_display": 3,
        "photo_lighting": 8, "display": 8, "time": 7, "serial_number": 10, "FW_Version": 8,
    }
    assert PRODUCT.bools == {"jump_btn", "RGB_btn", "angle_sensor", "identification", "BK1", "BK2"}
    assert PRODUCT.enums == {
        "MODE": ("manual", "auto", "shutDown", "photograph", "clouds", "night", "boot", "bk1", "bk2", "bk3")
    }
    assert not (PRODUCT.floats or PRODUCT.texts)


def test_channel_names() -> None:
    """Order in e8_record_manual_layout.xml:42-322, texts in values-en/strings.xml."""
    assert [entity(Number, name).name for name in CHANNELS] == [
        "Purple", "Deep Blue", "Blue", "Cyan", "Green", "Cool white", "White", "Red"
    ]


def test_product_is_consistent() -> None:
    keys = [(type(item), item.key) for item in PRODUCT.entities]
    assert len(keys) == len(set(keys))
    for item in PRODUCT.entities:
        assert item.name if item.translation_key is None else item.translation_key == item.key
        assert (item.write is None) == isinstance(item, Sensor)

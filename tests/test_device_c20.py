"""20 L aquarium (C20). Expected values come from the app; C20/ is ControlModule/C20Module there."""

from __future__ import annotations

import random
from datetime import datetime, time

import pytest

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.maxspect.devices.c20 import PRODUCT

ENTITIES = {entity.key: entity for entity in PRODUCT.entities}

# A running tank at noon, night mode on but outside its period.
RUNNING = {
    "Mode": 1,
    "Level_Lamp": 0,
    "Apply_Temp_Lamp": 0,
    "State_Lamp": 1,
    "Auto_Lamp": bytes.fromhex("01140a1e"),
    "Time_On_Lamp": bytes((10, 0)),
    "Time_Off_Lamp": bytes((20, 0)),
    "Switch_Fade": True,
    "Time_Fade": 1,
    "Switch_Pump": True,
    "Level_Pump": 2,
    "Switch_Skimmer": True,
    "Level_Skimmer": 4,
    "Switch_Quiet_Mode": True,
    "Time_On_Mode": bytes((22, 0)),
    "Time_Off_Mode": bytes((7, 30)),
}

# From the data-point schema the cloud returns for product 254085a8db274ffaa4add3be7f8f2af6:
# binary with its length, bool, and whole numbers with ratio 0.5 as float.
SCHEMA = {
    "Serial_Number": 12,
    "Time": 7,
    "Time_On_Mode": 2,
    "Time_Off_Mode": 2,
    "Time_On_Lamp": 2,
    "Time_Off_Lamp": 2,
    "Auto_Lamp": 4,
    "Switch_Pump": bool,
    "Switch_Skimmer": bool,
    "Switch_Quiet_Mode": bool,
    "Switch_NIght_Lamp": bool,
    "Switch_Fade": bool,
    "Open_On_Lamp": bool,
    "Switch_Child_Lock": bool,
    "Switch_Buzzer_Button": bool,
    "Push_Low_Temperature": bool,
    "Push_High_Temperature": bool,
    "Push_Error_Temperature": bool,
    "Switch_Buzzer_Temperature": bool,
    "Switch_Temperature": bool,
    "Bak1": bool,
    "Calibration1": float,
    "Calibration2": float,
    "Temperature1": float,
    "Temperature2": float,
}


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    set_clock(monkeypatch, 12, 0)


def set_clock(monkeypatch, hour: int, minute: int) -> None:
    now = datetime(2026, 12, 22, hour, minute, 9)
    monkeypatch.setattr(dt_util, "now", lambda: now)


def attrs(**changes):
    """RUNNING with changes; a value of None means: not reported."""
    return {key: value for key, value in (RUNNING | changes).items() if value is not None}


def write(key: str, value=None, **changes):
    return ENTITIES[key].write(attrs(**changes), value)


def read(key: str, **changes):
    return ENTITIES[key].read(attrs(**changes))


def test_power() -> None:
    # C20/GosWeiquDeviceHXSA1ControlActivity.java:394 (on), :431 (standby)
    assert PRODUCT.power({}, True) == {"Mode": 1}
    assert PRODUCT.power({}, False) == {"Mode": 0}
    # :615: only 1 is a running tank
    assert [PRODUCT.is_on(a) for a in ({"Mode": 1}, {"Mode": 0}, {"Mode": 7}, {})] == [
        True, False, False, None,
    ]


@pytest.mark.parametrize(
    ("key", "value", "sent"),
    [
        # GosWeiquDeviceHXSA1ControlActivity.java:490, :492
        ("child_lock", True, {"Switch_Child_Lock": True}),
        ("child_lock", False, {"Switch_Child_Lock": False}),
        # LightSetModule/LightSetActivity.java:238, :250, :253
        ("lighting_mode", "Custom", {"Level_Lamp": 0}),
        ("lighting_mode", "Nature", {"Level_Lamp": 1}),
        ("lighting_mode", "Enhance", {"Level_Lamp": 2}),
        # LightSetModule/LightSetActivity.java:181, :184
        ("light_on_time", time(10, 30), {"Time_On_Lamp": b"\x0a\x1e"}),
        ("light_off_time", time(1, 45), {"Time_Off_Lamp": b"\x01\x2d"}),
        # LightSetModule/LightSetActivity.java:492, :497, :505, :509
        ("night_light", True, {"Switch_NIght_Lamp": True}),
        ("night_light", False, {"Switch_NIght_Lamp": False}),
        ("light_off_cover_open", True, {"Open_On_Lamp": True}),
        # LightSetModule/CustomLightActivity.java:286-301, stored with flag 0 as in :332-350
        ("light_green", 60.0, {"Auto_Lamp": b"\x00\x3c\x0a\x1e"}),
        ("light_blue", 80.0, {"Auto_Lamp": b"\x00\x14\x50\x1e"}),
        ("light_red", 100.0, {"Auto_Lamp": b"\x00\x14\x0a\x64"}),
        ("light_red", 0.0, {"Auto_Lamp": b"\x00\x14\x0a\x00"}),
        # LightSetModule/CustomLightActivity.java:319, :177-189
        ("sunrise_sunset", True, {"Switch_Fade": True}),
        ("sunrise_sunset_duration", "1 min", {"Time_Fade": 1}),
        ("sunrise_sunset_duration", "5 min", {"Time_Fade": 2}),
        ("sunrise_sunset_duration", "10 min", {"Time_Fade": 3}),
        ("sunrise_sunset_duration", "30 min", {"Time_Fade": 4}),
        # SetCycleActivity.java:364, :269
        ("pump_speed", "Off", {"Switch_Pump": False}),
        ("pump_speed", "1", {"Level_Pump": 1}),
        ("pump_speed", "3", {"Level_Pump": 3}),
        # SetCycleActivity.java:445, :314-353: always both ends in one call
        ("night_mode", True, {"Switch_Quiet_Mode": True}),
        (
            "night_mode_start",
            time(13, 15),
            {"Time_On_Mode": b"\x0d\x0f", "Time_Off_Mode": b"\x07\x1e"},
        ),
        (
            "night_mode_end",
            time(14, 45),
            {"Time_On_Mode": b"\x16\x00", "Time_Off_Mode": b"\x0e\x2d"},
        ),
        # ThermostatSetActivity.java:184-197, :235-262
        ("main_probe", "Probe A", {"Switch_Temperature": False}),
        ("main_probe", "Probe B", {"Switch_Temperature": True}),
        ("heater_mode", "Smart", {"Mode_Thermosta": 1}),
        ("heater_mode", "Forced heating", {"Mode_Thermosta": 3}),
        ("heater_mode", "Off", {"Mode_Thermosta": 4}),
        # TempRectifyActivity.java:176-221, limits from SetThermostatDialog.java:317-339
        ("probe_a_correction", -0.5, {"Calibration1": -0.5}),
        ("probe_a_correction", -5.0, {"Calibration1": -5.0}),
        ("probe_b_correction", 5.0, {"Calibration2": 5.0}),
        # PromptToneSwitchSetActivity.java:113, NewAlarmPushSetActivity.java:87,
        # TempSetFahrenheitActivity.java:143
        ("key_tone", False, {"Switch_Buzzer_Button": False}),
        ("temperature_alarm", True, {"Switch_Buzzer_Temperature": True}),
        ("show_fahrenheit", True, {"Bak1": True}),
        # GosWeiquDeviceHXSA1ControlActivity.java:958-962
        ("sync_clock", None, {"Time": bytes.fromhex("001a0c160c0009")}),
    ],
)
def test_sent_values(key, value, sent) -> None:
    assert write(key, value) == sent


def test_toggle_light() -> None:
    # C20/GosWeiquDeviceHXSA1ControlActivity.java:512-514
    assert write("toggle_light", Apply_Temp_Lamp=0) == {"Apply_Temp_Lamp": 1}
    assert write("toggle_light", Apply_Temp_Lamp=1) == {"Apply_Temp_Lamp": 0}


@pytest.mark.parametrize(
    ("key", "value", "changes"),
    [
        # The clickable mask over the main screen, GosWeiquDeviceHXSA1ControlActivity.java:755
        *[
            (key, value, {"Mode": mode})
            for key, value in (("toggle_light", None), ("child_lock", True))
            for mode in (0, None)
        ],
        ("toggle_light", None, {"Apply_Temp_Lamp": None}),
        # The sliders are part of Custom Mode only, LightSetActivity.java:238
        *[("light_green", 50.0, {"Level_Lamp": mode}) for mode in (1, 2, None)],
        ("light_green", 50.0, {"Auto_Lamp": None}),
        ("light_green", 50.0, {"Auto_Lamp": b"\x00\x32\x65\x32"}),
        *[("light_green", value, {}) for value in (-1.0, 101.0, 50.5, float("nan"))],
        # C20SetTimeDialog.java:283 (quarter hours), :423-448 (4 h, equal)
        ("light_on_time", time(10, 10), {}),
        ("light_on_time", time(16, 15), {}),
        ("light_on_time", time(20, 0), {}),
        ("light_off_time", time(13, 45), {}),
        ("light_on_time", time(9, 0), {"Time_Off_Lamp": None}),
        ("light_off_time", time(21, 0), {"Time_On_Lamp": None}),
        ("light_off_time", time(21, 0), {"Time_On_Lamp": b"\x18\x00"}),
        ("light_off_time", time(21, 0), {"Time_On_Lamp": b"\x0a\x3c"}),
        # CustomLightActivity.java:247-250; 30 s is not offered, SetThermostatDialog.java:415-436
        ("sunrise_sunset_duration", "5 min", {"Switch_Fade": False}),
        ("sunrise_sunset_duration", "5 min", {"Switch_Fade": None}),
        ("sunrise_sunset_duration", "30 s", {}),
        # SetCycleActivity.java:122-140, :314
        *[
            (key, time(21, 0), {"Switch_Quiet_Mode": mode})
            for key in ("night_mode_start", "night_mode_end")
            for mode in (False, None)
        ],
        ("night_mode_start", time(7, 30), {}),
        ("night_mode_end", time(22, 0), {}),
        ("night_mode_start", time(21, 5), {}),
        ("night_mode_start", time(21, 0), {"Time_Off_Mode": None}),
        ("night_mode_end", time(6, 0), {"Time_On_Mode": b"\xff\xff"}),
        ("pump_speed", "2", {"Switch_Quiet_Mode": None}),
        ("pump_speed", "2", {"Time_On_Mode": None}),
        ("pump_speed", "2", {"Time_Off_Mode": b"\x18\x00"}),
        ("pump_speed", "4", {}),
        # Forced cooling is not offered, SetThermostatDialog.java:257-275
        ("heater_mode", "Forced cooling", {}),
        *[("probe_a_correction", value, {}) for value in (-5.5, 5.5, 0.3, float("nan"))],
    ],
)
def test_refused(key, value, changes) -> None:
    with pytest.raises(ServiceValidationError):
        write(key, value, **changes)


def test_light_of_exactly_four_hours_over_midnight() -> None:
    sent = write("light_off_time", time(1, 0), Time_On_Lamp=bytes((21, 0)))
    assert sent == {"Time_Off_Lamp": b"\x01\x00"}


@pytest.mark.parametrize(
    ("start", "end", "now", "inside"),
    [
        # C20/ControlSettingsModule/SetCycleActivity.java:369-384: both ends belong to the period
        ((22, 0), (7, 30), (21, 59), False),
        ((22, 0), (7, 30), (22, 0), True),
        ((22, 0), (7, 30), (0, 0), True),
        ((22, 0), (7, 30), (7, 30), True),
        ((22, 0), (7, 30), (7, 31), False),
        ((13, 15), (14, 45), (13, 14), False),
        ((13, 15), (14, 45), (14, 45), True),
        ((13, 15), (14, 45), (14, 46), False),
    ],
)
def test_pump_in_the_night_period(monkeypatch, start, end, now, inside) -> None:
    set_clock(monkeypatch, *now)
    period = {"Time_On_Mode": bytes(start), "Time_Off_Mode": bytes(end)}
    assert read("pump_speed", **period) == ("1" if inside else "2")
    assert read("pump_level", **period) == (1 if inside else 2)
    if inside:
        for option in ("Off", "2"):
            with pytest.raises(ServiceValidationError, match="Night mode is active"):
                write("pump_speed", option, **period)
    else:
        assert write("pump_speed", "3", **period) == {"Level_Pump": 3}
    # Night mode off: the period does not matter.
    assert write("pump_speed", "3", Switch_Quiet_Mode=False, **period) == {"Level_Pump": 3}


@pytest.mark.parametrize(
    ("key", "changes", "value"),
    [
        ("mode", {}, "Running"),
        ("mode", {"Mode": 0}, "Standby"),
        ("temperature_1", {"Temperature1": 25.5}, 25.5),
        ("temperature_2", {"Temperature2": 24.0}, 24.0),
        ("pump_level", {"Switch_Pump": False}, 0),
        ("pump_speed", {"Switch_Pump": False}, "Off"),
        ("pump_speed", {"Level_Pump": 9}, None),
        ("pump_level", {"Switch_Pump": None}, None),
        ("skimmer_level", {}, 4),
        ("skimmer_level", {"Switch_Skimmer": False}, 0),
        # GosWeiquDeviceHXSA1ControlActivity.java:785: standby stops both, the setting stays
        ("pump_level", {"Mode": 0}, 0),
        ("skimmer_level", {"Mode": 0}, 0),
        ("pump_speed", {"Mode": 0}, "2"),
        ("pump_level", {"Mode": None}, 2),
        ("skimmer_level", {"Mode": None}, 4),
        ("light_on", {}, True),
        ("light_on", {"State_Lamp": 0}, False),
        # GosWeiquDeviceHXSA1ControlActivity.java:768-770: grey in standby
        ("light_on", {"Mode": 0}, False),
        ("light_on", {"Mode": None}, True),
        # GosWeiquDeviceHXSA1ControlActivity.java:707-752: every other value is Enhance
        ("lighting_mode", {"Level_Lamp": 0}, "Custom"),
        ("lighting_mode", {"Level_Lamp": 1}, "Nature"),
        ("lighting_mode", {"Level_Lamp": 5}, "Enhance"),
        ("light_green", {}, 20),
        ("light_blue", {}, 10),
        ("light_red", {}, 30),
        ("light_red", {"Auto_Lamp": b"\x00\x00\x00\xff"}, None),
        ("light_total", {}, 60),
        ("light_total", {"Auto_Lamp": b"\x00\x00\x00\xff"}, None),
        ("light_on_time", {}, time(10, 0)),
        ("light_off_time", {}, time(20, 0)),
        ("night_mode_start", {}, time(22, 0)),
        ("night_mode_end", {}, time(7, 30)),
        ("night_mode_end", {"Time_Off_Mode": b"\x18\x00"}, None),
        ("sunrise_sunset_duration", {"Time_Fade": 0}, "30 s"),
        ("sunrise_sunset_duration", {"Time_Fade": 1}, "1 min"),
        ("sunrise_sunset_duration", {"Time_Fade": 2}, "5 min"),
        ("sunrise_sunset_duration", {"Time_Fade": 3}, "10 min"),
        ("sunrise_sunset_duration", {"Time_Fade": 4}, "30 min"),
        # GosWeiquDeviceHXSA1ControlActivity.java:626-637
        ("heater_mode", {"Mode_Thermosta": 0}, "Smart"),
        ("heater_mode", {"Mode_Thermosta": 1}, "Smart"),
        ("heater_mode", {"Mode_Thermosta": 2}, "Forced cooling"),
        ("heater_mode", {"Mode_Thermosta": 3}, "Forced heating"),
        ("heater_mode", {"Mode_Thermosta": 4}, "Off"),
        ("main_probe", {"Switch_Temperature": False}, "Probe A"),
        ("main_probe", {"Switch_Temperature": True}, "Probe B"),
        ("probe_a_correction", {"Calibration1": -0.5}, -0.5),
        ("probe_b_correction", {"Calibration2": 1.5}, 1.5),
        ("sunrise_sunset", {"Switch_Fade": False}, False),
        ("night_light", {"Switch_NIght_Lamp": True}, True),
        ("light_off_cover_open", {"Open_On_Lamp": True}, True),
        ("night_mode", {"Switch_Quiet_Mode": False}, False),
        ("child_lock", {"Switch_Child_Lock": True}, True),
        ("key_tone", {"Switch_Buzzer_Button": True}, True),
        ("temperature_alarm", {"Switch_Buzzer_Temperature": True}, True),
        ("show_fahrenheit", {"Bak1": True}, True),
        ("temperature_high", {"Push_High_Temperature": True}, True),
        ("temperature_low", {"Push_Low_Temperature": True}, True),
        ("probe_error", {"Push_Error_Temperature": True}, True),
        # A probe error does not clear the other alarms
        ("temperature_high", {"Push_High_Temperature": True, "Push_Error_Temperature": True}, True),
        ("temperature_low", {"Push_Low_Temperature": True, "Push_Error_Temperature": True}, True),
    ],
)
def test_reads(key, changes, value) -> None:
    assert read(key, **changes) == value


@pytest.mark.parametrize(
    ("b_is_main", "main", "secondary"),
    [
        # TempRectifyActivity.java:273-333: a correction belongs to its probe, also when the other one is the main one
        (True, {"probe": "Probe B", "uncorrected_celsius": 26.5}, {"probe": "Probe A", "uncorrected_celsius": 25.5}),
        (False, {"probe": "Probe A", "uncorrected_celsius": 25.0}, {"probe": "Probe B", "uncorrected_celsius": 27.0}),
    ],
)
def test_which_probe_a_temperature_is_from(b_is_main, main, secondary) -> None:
    attrs = {
        "Switch_Temperature": b_is_main, "Temperature1": 25.5, "Temperature2": 26.0,
        "Calibration1": 0.5, "Calibration2": -1.0,
    }
    assert ENTITIES["temperature_1"].extra(attrs) == main
    assert ENTITIES["temperature_2"].extra(attrs) == secondary
    del attrs["Calibration1"], attrs["Calibration2"]
    assert ENTITIES["temperature_1"].extra(attrs) == {**main, "uncorrected_celsius": None}
    assert ENTITIES["temperature_1"].extra({"Temperature1": 25.5}) == {}
    # The tank has not reported a change yet: its temperatures are from before it
    for name in ("Switch_Temperature", "Calibration1", "Calibration2"):
        assert ENTITIES["temperature_1"].extra(attrs | {"_held": [name]}) == {}


def test_hidden_only_while_the_parent_is_off() -> None:
    for key, parent in (
        ("sunrise_sunset_duration", "Switch_Fade"),
        ("night_mode_start", "Switch_Quiet_Mode"),
        ("night_mode_end", "Switch_Quiet_Mode"),
    ):
        usable = ENTITIES[key].usable
        assert [usable({parent: True}), usable({parent: False}), usable({})] == [True, False, True]


def test_types_match_the_schema() -> None:
    assert PRODUCT.blobs == {name: kind for name, kind in SCHEMA.items() if isinstance(kind, int)}
    assert PRODUCT.bools == {name for name, kind in SCHEMA.items() if kind is bool}
    assert PRODUCT.floats == {name for name, kind in SCHEMA.items() if kind is float}


def test_light_press_is_not_held() -> None:
    assert PRODUCT.momentary == {"Apply_Temp_Lamp"}


def test_automatic_clock() -> None:
    # GosWeiquDeviceHXSA1ControlActivity.java:958-962
    now = datetime(2026, 12, 22, 23, 59, 58)
    assert PRODUCT.clock(now) == {"Time": bytes.fromhex("001a0c16173b3a")}


def test_info() -> None:
    # C20/ControlSettingsModule/DeviceInfoActivity.java:123-133
    assert PRODUCT.info({"Version_Firmware": 11, "Serial_Number": b"HXSA12345678"}) == {
        "serial_number": "HXSA12345678",
        "sw_version": "1.1",
    }
    assert PRODUCT.info({}) == {}


def test_only_the_power_switch_writes_mode() -> None:
    for entity in PRODUCT.entities:
        if entity.write is None:
            continue
        options = getattr(entity, "options", None) or [True, False, 1.0, None, time(12, 0)]
        for value in options:
            try:
                sent = entity.write(attrs(), value)
            except (ServiceValidationError, TypeError, AttributeError):
                continue  # refused, or a value of another platform
            assert "Mode" not in sent


def test_reads_never_raise() -> None:
    rng = random.Random(20)
    known = [*RUNNING, *PRODUCT.blobs, *PRODUCT.bools, *PRODUCT.floats]
    known += ["Mode_Thermosta", "Version_Firmware"]
    for _ in range(300):
        state = {}
        for name in known:
            if rng.random() < 0.2:
                continue
            if name in PRODUCT.blobs:
                state[name] = rng.randbytes(PRODUCT.blobs[name])
            elif name in PRODUCT.bools:
                state[name] = rng.random() < 0.5
            else:
                state[name] = rng.randrange(256)
        PRODUCT.is_on(state)
        PRODUCT.info(state)
        for entity in PRODUCT.entities:
            entity.read(state)
            entity.usable(state)


def test_ranges_are_those_of_the_app():
    assert {
        item.key: (item.native_min_value, item.native_max_value, item.native_step)
        for item in PRODUCT.entities if hasattr(item, "native_step")
    } == {
        **{f"light_{color}": (0, 100, 1) for color in ("green", "blue", "red")},
        **{f"probe_{probe}_correction": (-5, 5, 0.5) for probe in "ab"},
    }

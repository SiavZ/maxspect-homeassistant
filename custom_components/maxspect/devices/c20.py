"""20 L aquarium (C20), "Pico 2" in the app."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.util import dt as dt_util

from ..gyre_program import decode_serial_number
from .base import (
    Attrs,
    BinarySensor,
    Button,
    Changes,
    Number,
    Product,
    Select,
    Sensor,
    Switch,
    Time,
    refuse,
)

CONFIG = EntityCategory.CONFIG

_DAY = 24 * 60
_MIN_LIGHT = 4 * 60

LAMP_MODES = {"Nature": 1, "Enhance": 2, "Custom": 0}
FADE_TIMES = {"1 min": 1, "5 min": 2, "10 min": 3, "30 min": 4}
HEATER_MODES = {"Smart": 1, "Forced heating": 3, "Off": 4}
PROBES = {"Probe A": False, "Probe B": True}
PUMP_SPEEDS = ("Off", "1", "2", "3")


# --- Shared checks ---------------------------------------------------------


def _need_running(attrs: Attrs) -> None:
    mode = attrs.get("Mode")
    if mode is None:
        refuse("The state of the tank is not known yet. Try again later.")
    if mode != 1:
        refuse("The tank is in standby. Turn it on first.")


def _checked(value: float, low: float, high: float, step: float) -> float:
    if not low <= value <= high or value % step:
        refuse(f"Choose a value from {low} to {high} in steps of {step}.")
    return value


def _pick(attr: str, values: dict[str, Any]) -> Callable[[Attrs, str], Changes]:
    def write(attrs: Attrs, option: str) -> Changes:
        if option not in values:
            refuse(f"The tank can only be set to: {', '.join(values)}.")
        return {attr: values[option]}

    return write


# --- Times -----------------------------------------------------------------


def _minute(attrs: Attrs, attr: str) -> int | None:
    raw = attrs.get(attr)
    if raw is None or raw[0] > 23 or raw[1] > 59:
        return None
    return raw[0] * 60 + raw[1]


def _read_time(attr: str) -> Callable[[Attrs], time | None]:
    def read(attrs: Attrs) -> time | None:
        minute = _minute(attrs, attr)
        return None if minute is None else time(*divmod(minute, 60))

    return read


def _with_new_time(attrs: Attrs, attr: str, other: str, value: time) -> dict[str, int]:
    """Both ends of a period in minutes, one of them new."""
    if value.minute % 15:
        refuse("Choose a time on a quarter hour: minute 0, 15, 30 or 45.")
    known = _minute(attrs, other)
    if known is None:
        refuse("The other time of this period is not known yet. Try again later.")
    return {attr: value.hour * 60 + value.minute, other: known}


def _write_light_time(attr: str, other: str) -> Callable[[Attrs, time], Changes]:
    def write(attrs: Attrs, value: time) -> Changes:
        minutes = _with_new_time(attrs, attr, other, value)
        if (minutes["Time_Off_Lamp"] - minutes["Time_On_Lamp"]) % _DAY < _MIN_LIGHT:
            refuse("The light must stay on for at least 4 hours.")
        return {attr: bytes(divmod(minutes[attr], 60))}

    return write


def _write_night_time(attr: str, other: str) -> Callable[[Attrs, time], Changes]:
    def write(attrs: Attrs, value: time) -> Changes:
        if not attrs.get("Switch_Quiet_Mode"):
            refuse("Turn night mode on first.")
        minutes = _with_new_time(attrs, attr, other, value)
        if minutes[attr] == minutes[other]:
            refuse("Start and end of night mode must differ.")
        return {
            name: bytes(divmod(minutes[name], 60)) for name in ("Time_On_Mode", "Time_Off_Mode")
        }

    return write


# --- Pump ------------------------------------------------------------------


def _in_night(attrs: Attrs) -> bool | None:
    """True while night mode holds the pump at speed 1. None when not known."""
    quiet = attrs.get("Switch_Quiet_Mode")
    if not quiet:
        return quiet
    start, end = _minute(attrs, "Time_On_Mode"), _minute(attrs, "Time_Off_Mode")
    if start is None or end is None:
        return None
    clock = dt_util.now()
    now = clock.hour * 60 + clock.minute
    return start <= now <= end if start <= end else now >= start or now <= end


def _pump_speed(attrs: Attrs) -> int | None:
    night = _in_night(attrs)
    if night:
        return 1
    if night is None:
        return None
    return _level_if_on(attrs, "Switch_Pump", "Level_Pump")


def _level_if_on(attrs: Attrs, switch: str, level: str) -> int | None:
    on = attrs.get(switch)
    if on is None:
        return None
    return attrs.get(level) if on else 0


def _read_pump(attrs: Attrs) -> str | None:
    speed = _pump_speed(attrs)
    return PUMP_SPEEDS[speed] if speed in range(len(PUMP_SPEEDS)) else None


def _write_pump(attrs: Attrs, option: str) -> Changes:
    night = _in_night(attrs)
    if night is None:
        refuse("Night mode or its period is not known yet. Try again later.")
    if night:
        refuse("Night mode is active and holds the pump at speed 1. Turn night mode off first.")
    if option not in PUMP_SPEEDS:
        refuse(f"Choose a pump speed: {', '.join(PUMP_SPEEDS)}.")
    # The app never sends Switch_Pump true: a speed is all it sends to start the pump again.
    return {"Switch_Pump": False} if option == "Off" else {"Level_Pump": int(option)}


# --- Light -----------------------------------------------------------------


def _toggle_light(attrs: Attrs, _: None) -> Changes:
    _need_running(attrs)
    applied = attrs.get("Apply_Temp_Lamp")
    if applied is None:
        refuse("The state of the light switch is not known yet. Try again later.")
    return {"Apply_Temp_Lamp": 1 if applied == 0 else 0}


def _read_light_on(attrs: Attrs) -> bool | None:
    if _is_on(attrs) is False:
        return False
    state = attrs.get("State_Lamp")
    return None if state is None else state == 1


def _read_lamp_mode(attrs: Attrs) -> str | None:
    mode = attrs.get("Level_Lamp")
    return None if mode is None else {0: "Custom", 1: "Nature"}.get(mode, "Enhance")


def _read_light_total(attrs: Attrs) -> int | None:
    """The app adds the three colors up, to 300 % at most (CustomLightActivity.java:242)."""
    raw = attrs.get("Auto_Lamp")
    return sum(raw[1:]) if raw is not None and max(raw[1:]) <= 100 else None


def _color(key: str, name: str, index: int) -> Number:
    def read(attrs: Attrs) -> int | None:
        raw = attrs.get("Auto_Lamp")
        return raw[index] if raw is not None and raw[index] <= 100 else None

    def write(attrs: Attrs, value: float) -> Changes:
        if attrs.get("Level_Lamp") != 0:
            refuse("Set the lighting mode to Custom first.")
        raw = attrs.get("Auto_Lamp")
        if raw is None:
            refuse("The light levels are not known yet. Try again later.")
        new = bytearray(raw)
        new[0] = 0  # store and run; 1 is only a preview
        new[index] = int(_checked(value, 0, 100, 1))
        if max(new) > 100:
            refuse("The tank reported a light level above 100 %. Set the levels in the app first.")
        return {"Auto_Lamp": bytes(new)}

    return Number(
        key=key,
        name=name,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        read=read,
        write=write,
    )


def _write_fade_time(attrs: Attrs, option: str) -> Changes:
    if not attrs.get("Switch_Fade"):
        refuse("Turn on sunrise and sunset first.")
    return _pick("Time_Fade", FADE_TIMES)(attrs, option)


# --- Entities --------------------------------------------------------------


def _switch(key: str, name: str, attr: str, **more: Any) -> Switch:
    return Switch(
        key=key,
        name=name,
        read=lambda attrs: attrs.get(attr),
        **{"write": lambda attrs, on: {attr: on}, **more},
    )


def _write_child_lock(attrs: Attrs, on: bool) -> Changes:
    _need_running(attrs)
    return {"Switch_Child_Lock": on}


def _correction(key: str, name: str, attr: str) -> Number:
    # No temperature device class: Home Assistant would add 32 when it converts the offset to °F.
    return Number(
        key=key,
        name=name,
        entity_category=CONFIG,
        native_min_value=-5,
        native_max_value=5,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        read=lambda attrs: attrs.get(attr),
        write=lambda attrs, value: {attr: _checked(value, -5, 5, 0.5)},
    )


def _temperature(key: str, attr: str, *, main: bool) -> Sensor:
    def probe(attrs: Attrs) -> dict[str, Any]:
        """Which probe it is, and what it measures without its correction (TempRectifyActivity.java:273-333)."""
        changing = {"Switch_Temperature", "Calibration1", "Calibration2"}.intersection(attrs.get("_held", ()))
        # The temperatures are from before a change that the tank has not reported yet.
        if changing or (b_is_main := attrs.get("Switch_Temperature")) is None:
            return {}
        letter = "B" if b_is_main is main else "A"
        value, correction = attrs.get(attr), attrs.get("Calibration2" if letter == "B" else "Calibration1")
        known = value is not None and correction is not None
        return {"probe": f"Probe {letter}", "uncorrected_celsius": round(value - correction, 1) if known else None}

    return Sensor(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        read=lambda attrs: attrs.get(attr),
        extra=probe,
    )


def _level_sensor(key: str, read: Callable[[Attrs], int | None]) -> Sensor:
    return Sensor(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        read=lambda attrs: 0 if _is_on(attrs) is False else read(attrs),
    )


def _problem(key: str, name: str, attr: str) -> BinarySensor:
    return BinarySensor(
        key=key,
        name=name,
        device_class=BinarySensorDeviceClass.PROBLEM,
        read=lambda attrs: attrs.get(attr),
    )


def _is_on(attrs: Attrs) -> bool | None:
    # The app's code decides here: 1 runs the tank. The text of the schema says the opposite.
    mode = attrs.get("Mode")
    return None if mode is None else mode == 1


def _clock(now: datetime) -> dict[str, Any]:
    return {
        "Time": bytes(
            (0, now.year % 100, now.month, now.day, now.hour, now.minute, now.second)
        )
    }


def _info(attrs: Attrs) -> dict[str, str]:
    info = {}
    if serial := decode_serial_number(attrs.get("Serial_Number", b"").hex()):
        info["serial_number"] = serial
    if (version := attrs.get("Version_Firmware")) is not None:
        digits = str(version)
        info["sw_version"] = f"{digits[0]}.{digits[1:] or 0}"
    return info


ENTITIES = (
    Sensor(
        key="mode",
        translation_key="mode",
        read=lambda attrs: {True: "Running", False: "Standby"}.get(_is_on(attrs)),
    ),
    _temperature("temperature_1", "Temperature1", main=True),
    _temperature("temperature_2", "Temperature2", main=False),
    _level_sensor("pump_level", _pump_speed),
    _level_sensor(
        "skimmer_level", lambda attrs: _level_if_on(attrs, "Switch_Skimmer", "Level_Skimmer")
    ),
    _problem("temperature_high", "Temperature too high", "Push_High_Temperature"),
    _problem("temperature_low", "Temperature too low", "Push_Low_Temperature"),
    _problem("probe_error", "Probe error", "Push_Error_Temperature"),
    # Light
    Button(key="toggle_light", name="Toggle light", write=_toggle_light),
    BinarySensor(
        key="light_on",
        name="Light on",
        device_class=BinarySensorDeviceClass.LIGHT,
        read=_read_light_on,
    ),
    Sensor(
        key="light_total",
        name="Light total",
        native_unit_of_measurement=PERCENTAGE,
        read=_read_light_total,
    ),
    Select(
        key="lighting_mode",
        name="Lighting mode",
        options=list(LAMP_MODES),
        read=_read_lamp_mode,
        write=_pick("Level_Lamp", LAMP_MODES),
    ),
    _color("light_green", "Green light", 1),
    _color("light_blue", "Blue light", 2),
    _color("light_red", "Red light", 3),
    Time(
        key="light_on_time",
        name="Light on time",
        entity_category=CONFIG,
        read=_read_time("Time_On_Lamp"),
        write=_write_light_time("Time_On_Lamp", "Time_Off_Lamp"),
    ),
    Time(
        key="light_off_time",
        name="Light off time",
        entity_category=CONFIG,
        read=_read_time("Time_Off_Lamp"),
        write=_write_light_time("Time_Off_Lamp", "Time_On_Lamp"),
    ),
    _switch("sunrise_sunset", "Sunrise and sunset", "Switch_Fade", entity_category=CONFIG),
    Select(
        key="sunrise_sunset_duration",
        name="Sunrise and sunset duration",
        entity_category=CONFIG,
        # The tank can report 30 s, but the app does not offer it.
        options=["30 s", *FADE_TIMES],
        read=lambda attrs: {0: "30 s", 1: "1 min", 2: "5 min", 3: "10 min", 4: "30 min"}.get(
            attrs.get("Time_Fade")
        ),
        write=_write_fade_time,
        usable=lambda attrs: attrs.get("Switch_Fade") is not False,
    ),
    _switch("night_light", "Night light", "Switch_NIght_Lamp"),
    _switch(
        "light_off_cover_open",
        "Light off when the cover opens",
        "Open_On_Lamp",
        entity_category=CONFIG,
    ),
    # Pump
    Select(
        key="pump_speed",
        name="Circulation pump speed",
        options=list(PUMP_SPEEDS),
        read=_read_pump,
        write=_write_pump,
    ),
    _switch("night_mode", "Night mode", "Switch_Quiet_Mode", entity_category=CONFIG),
    Time(
        key="night_mode_start",
        name="Night mode start",
        entity_category=CONFIG,
        read=_read_time("Time_On_Mode"),
        write=_write_night_time("Time_On_Mode", "Time_Off_Mode"),
        usable=lambda attrs: attrs.get("Switch_Quiet_Mode") is not False,
    ),
    Time(
        key="night_mode_end",
        name="Night mode end",
        entity_category=CONFIG,
        read=_read_time("Time_Off_Mode"),
        write=_write_night_time("Time_Off_Mode", "Time_On_Mode"),
        usable=lambda attrs: attrs.get("Switch_Quiet_Mode") is not False,
    ),
    # Heater
    Select(
        key="heater_mode",
        name="Heater mode",
        # The tank can report forced cooling, but the app does not offer it.
        options=[*HEATER_MODES, "Forced cooling"],
        read=lambda attrs: {
            0: "Smart", 1: "Smart", 2: "Forced cooling", 3: "Forced heating", 4: "Off",
        }.get(attrs.get("Mode_Thermosta")),
        write=_pick("Mode_Thermosta", HEATER_MODES),
    ),
    Select(
        key="main_probe",
        name="Main probe",
        entity_category=CONFIG,
        options=list(PROBES),
        read=lambda attrs: {False: "Probe A", True: "Probe B"}.get(
            attrs.get("Switch_Temperature")
        ),
        write=_pick("Switch_Temperature", PROBES),
    ),
    _correction("probe_a_correction", "Probe A correction", "Calibration1"),
    _correction("probe_b_correction", "Probe B correction", "Calibration2"),
    # Settings
    _switch(
        "child_lock",
        "Child lock",
        "Switch_Child_Lock",
        entity_category=CONFIG,
        write=_write_child_lock,
    ),
    _switch("key_tone", "Key tone", "Switch_Buzzer_Button", entity_category=CONFIG),
    _switch(
        "temperature_alarm",
        "Temperature alarm",
        "Switch_Buzzer_Temperature",
        entity_category=CONFIG,
    ),
    _switch(
        "show_fahrenheit",
        "Show Fahrenheit",
        "Bak1",
        entity_category=CONFIG,
        entity_registry_enabled_default=False,
    ),
    Button(
        key="sync_clock",
        name="Sync clock",
        entity_category=CONFIG,
        write=lambda attrs, _: _clock(dt_util.now()),
    ),
)

PRODUCT = Product(
    entities=ENTITIES,
    blobs={
        "Serial_Number": 12,
        "Time": 7,
        "Time_On_Mode": 2,
        "Time_Off_Mode": 2,
        "Time_On_Lamp": 2,
        "Time_Off_Lamp": 2,
        "Auto_Lamp": 4,
    },
    bools=frozenset(
        {
            "Switch_Pump",
            "Switch_Skimmer",
            "Switch_Quiet_Mode",
            "Switch_NIght_Lamp",
            "Switch_Fade",
            "Open_On_Lamp",
            "Switch_Child_Lock",
            "Switch_Buzzer_Button",
            "Switch_Buzzer_Temperature",
            "Switch_Temperature",
            "Bak1",
            "Push_High_Temperature",
            "Push_Low_Temperature",
            "Push_Error_Temperature",
        }
    ),
    floats=frozenset({"Temperature1", "Temperature2", "Calibration1", "Calibration2"}),
    momentary=frozenset({"Apply_Temp_Lamp"}),
    is_on=_is_on,
    power=lambda attrs, on: {"Mode": 1 if on else 0},
    info=_info,
    clock=_clock,
)

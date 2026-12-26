"""Aquarium system T-60A to T-180A ("Smart Aquariums" in the app)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time
from typing import Any

import voluptuous as vol

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.number import NumberDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.util import dt as dt_util

from .base import (
    Action, Attrs, BinarySensor, Button, Changes, Light, Number, Product, Select, Sensor, Switch, Time, refuse,
)

RUN_MODES = {0: "Normal", 1: "Off", 2: "Water change", 3: "Feeding"}
_NORMAL, _OFF, _WATER_CHANGE, _FEEDING = RUN_MODES
FEED_TIMES = {minutes // 5: f"{minutes} min" for minutes in (5, 10, 15, 20, 25, 30, 60, 120, 180, 360)}
WATER_TIMES = {minutes // 10: f"{minutes} min" for minutes in (30, 60, 90, 120, 180)}

WAVE_MODES = {
    0: "Constant speed",
    1: "Pulsing",
    2: "Gradual pulsing",
    3: "Alternating",
    4: "Random",
    5: "Synchronized",
    6: "Anti-synchronized",
}
_WAVES_A = [WAVE_MODES[code] for code in (0, 1, 2, 4)]
_WAVES_B = [*_WAVES_A, WAVE_MODES[5], WAVE_MODES[6]]
_FLOWS = vol.All(vol.Coerce(float), vol.In(range(-100, 101, 10)))
_SECONDS = vol.All(vol.Coerce(float), vol.In([0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.5, 2, 4, 6, 10]))

# The device answers with hours, minutes and seconds in bytes 1 to 3.
_ASK_TIME = bytes([1, 0, 0, 0])
_DAY = 24 * 60


def _code(names: dict[int, str], name: str) -> int:
    return next(code for code, text in names.items() if text == name)


def _need_normal(attrs: Attrs) -> None:
    """The app allows changes only in normal mode."""
    match attrs.get("Mode_Run"):
        case 0:
            return
        case None:
            refuse("The run mode of the tank is not known yet. Try again later.")
        case 1:
            refuse("The tank is off. Turn it on first.")
        case mode:
            refuse(f"The tank is in mode {RUN_MODES.get(mode, mode)}. Set the run mode to Normal first.")


def _need_blob(attrs: Attrs, name: str) -> bytearray:
    """A copy to change, in normal mode only."""
    _need_normal(attrs)
    if not (data := attrs.get(name)):
        refuse("The tank has not reported this setting yet. Try again later.")
    return bytearray(data)


def _whole(value: float) -> int:
    if value % 1:
        refuse("Use steps of 1.")
    return int(value)


# Run mode


def _power(attrs: Attrs, on: bool) -> Changes:
    if on and attrs.get("Mode_Run") != _OFF:
        _need_normal(attrs)
    return {"Mode_Run": _NORMAL if on else _OFF}


def _set_run_mode(attrs: Attrs, option: str) -> Changes:
    mode = _code(RUN_MODES, option)
    if mode == _NORMAL and attrs.get("Mode_Run") is None:
        _need_normal(attrs)
    if mode == _WATER_CHANGE:
        _need_normal(attrs)
    if mode == _FEEDING:
        if attrs.get("_polling_off"):
            refuse("Home Assistant ends the feeding, and for that it must poll. Turn on polling for this device first.")
        duration = _need_blob(attrs, "Manual_Feed")[1]
        if not 1 <= duration <= 72:
            refuse("Set the feeding duration first.")
        until = dt_util.utcnow().timestamp() + duration * 300
        # The end is stored first, so that it is known also when the cloud's answer to the start gets lost.
        return [
            {
                "_feeding_until": until, "_feeding_seen": False, "_feeding_missed": False,
                "_countdown_before": _countdown(attrs), "_feeding_seconds": duration * 300,
                "_feeding_last_ask": False,
            },
            {"Mode_Run": mode},
        ]
    return {"Mode_Run": mode}


def _countdown(attrs: Attrs) -> str:
    return (attrs.get("Countdown_Feed") or b"").hex()


def _feeding_is_over(attrs: Attrs) -> bool:
    """The time of a feeding started here has passed, with room for one more answer about the time left.

    Or more time is left than the feeding lasts: the clock of Home Assistant was set back. That counts once the tank
    showed the feeding. Before that there is no countdown of it to go by, and its start can still be on the way.
    """
    until, now = attrs.get("_feeding_until", 0), dt_util.utcnow().timestamp()
    back = attrs.get("_feeding_seen") and until > now + attrs.get("_feeding_seconds", 72 * 300)
    return 0 < until <= now - 45 or bool(back)


def _end_or_ask(attrs: Attrs) -> Changes:
    """The tank shows a feeding that was started here. The app, not the tank, ends a feeding.

    Until its time is over: ask for the countdown. After that the countdown decides, because much time can be left:
    somebody started a longer feeding on the phone, or the clock of Home Assistant was set.
    """
    seen, over = attrs.get("_feeding_seen"), _feeding_is_over(attrs)
    left = _seconds("Countdown_Feed", _FEEDING)(attrs)
    # A phone restart can change the duration while the cloud still shows the previous countdown.
    # Still the countdown from before: the tank left the last request unanswered, or nobody asked yet.
    silent = left is None or _countdown(attrs) == attrs.get("_countdown_before")
    if over and (left is not None and left <= 60 or silent and attrs.get("_feeding_last_ask")):
        # First seen now: noted before anything is sent, so that the next report of another mode drops the end.
        normal = {"Mode_Run": _NORMAL}
        return normal if seen else [{"_feeding_seen": True}, normal]
    # While no request goes out, the tank cannot tell a new countdown, but the last one runs on. Only from its last
    # change on: a request that failed here can have reached the tank all the same.
    stale = min(attrs.get("_refused_for", 0), attrs.get("_same_for", {}).get("Countdown_Feed", 0))
    # Whether the feeding ends if this request stays unanswered: the one before it did too, or the time ran out while
    # nobody looked, or too little of it is left to wait for one more poll.
    last = bool(seen or over) if silent else left - stale <= 90
    noted = {"_feeding_seen": True, "_feeding_last_ask": last}
    if over:
        noted["_feeding_until"] = 1  # over stays over: a clock that was set back catches up with the stored end again
    if not silent and (over or last):
        noted["_countdown_before"] = _countdown(attrs)
    noted = {name: value for name, value in noted.items() if attrs.get(name) != value}
    ask = {"Countdown_Feed": _ASK_TIME}
    if last and noted.pop("_feeding_seen", None):
        # Only with a request that went out: this can still be the report of the feeding before this one.
        ask["_feeding_seen"] = True
    # Remember the last request before sending it so that even a refusal lets us try Normal next time.
    # Other requests count only on success. A timeout alone tells us nothing about delivery.
    return [noted, ask] if last and noted else ask | noted


def _poll(attrs: Attrs) -> Changes | None:
    mode = attrs.get("Mode_Run")
    # Only the tank's own report counts: a mode sent from here may never have arrived.
    told = mode is not None and "Mode_Run" in attrs["_reported"] and "Mode_Run" not in attrs["_held"]
    if not attrs["_online"]:
        # Only the end of a feeding that was seen is certain in an old report.
        over = told and mode != _FEEDING and attrs.get("_feeding_seen") and attrs.get("_feeding_until")
        return {"_feeding_until": 0} if over else None
    if told and attrs.get("_feeding_until"):
        if mode == _FEEDING:
            return _end_or_ask(attrs)
        # Not at the first report: a start whose answer got lost can still show up. After the second one it was
        # refused, and a feeding seen later is somebody else's. The clock does not count here: it can have been set,
        # and nobody else ends a feeding that shows up after that.
        gone = attrs.get("_feeding_seen") or attrs.get("_feeding_missed")
        return {"_feeding_until": 0} if gone else {"_feeding_missed": True}
    return {
        _FEEDING: {"Countdown_Feed": _ASK_TIME},
        _WATER_CHANGE: {"Countdown_Water_Exchange": _ASK_TIME},
    }.get(mode)


def _seconds(name: str, mode: int) -> Callable[[Attrs], int | None]:
    def read(attrs: Attrs) -> int | None:
        if attrs.get("Mode_Run") != mode:
            return None if attrs.get("Mode_Run") is None else 0
        data = attrs.get(name)
        # Our own request can come back before the answer does.
        if not data or data == _ASK_TIME or data[2] > 59 or data[3] > 59:
            return None
        return data[1] * 3600 + data[2] * 60 + data[3]

    return read


def _set_feed_time(attrs: Attrs, option: str) -> Changes:
    data = _need_blob(attrs, "Manual_Feed")
    data[1] = _code(FEED_TIMES, option)
    return {"Manual_Feed": bytes(data)}


def _set_water_time(attrs: Attrs, option: str) -> Changes:
    _need_normal(attrs)
    return {"Time_Water_Exchange": _code(WATER_TIMES, option)}


# Main pump and skimmer: [on, level]


def _pump_switch(key: str, label: str, name: str) -> Switch:
    def write(attrs: Attrs, on: bool) -> Changes:
        level = _need_blob(attrs, name)[1]
        if on and not 1 <= level <= 10:
            refuse("The stored level is not valid. Set the level first.")
        return {name: bytes([on, level])}

    return Switch(key=key, name=label, read=lambda attrs: attrs[name][0] > 0 if attrs.get(name) else None, write=write)


def _pump_level(key: str, label: str, name: str) -> Number:
    def write(attrs: Attrs, value: float) -> Changes:
        on, level = _need_blob(attrs, name)
        # Without a valid level the pump cannot be turned on, so then it can be set while off.
        if not on and 1 <= level <= 10:
            refuse(f"{label.removesuffix(' level')} is off. Turn it on first.")
        return {name: bytes([on > 0, _whole(value)])}

    return Number(
        key=key,
        name=label,
        native_min_value=1,
        native_max_value=10,
        native_step=1,
        read=lambda attrs: attrs[name][1] if attrs.get(name) else None,
        write=write,
    )


# Gyre flow pumps


def _wave(attrs: Attrs, pump: str) -> tuple[int, int, float | None] | None:
    """Mode, flow in percent and time in seconds of one pump."""
    data = attrs.get("Maunal_Wave_Pump")
    if not data:
        return None
    start = 1
    if pump == "b":
        # Where pump B starts is not known when pump A has a mode the app does not know.
        if data[1] not in WAVE_MODES or data[1] == 3:
            return None
        start = 5 if data[1] in (1, 2) else 4
    mode, plus, speed = data[start : start + 3]
    if mode not in WAVE_MODES or plus > 1 or speed > 10:
        return None
    seconds = None
    if mode in (1, 2) and len(data) > start + 3:
        code = data[start + 3]
        seconds = code & 63 if code >> 6 == 1 else code / 10 if code < 64 else None
    return mode, speed * (10 if plus else -10), seconds


def _wave_sensors(pump: str) -> tuple[Sensor, Sensor]:
    label = f"Pump {pump.upper()}"
    return (
        Sensor(
            key=f"pump_{pump}_mode",
            name=f"{label} mode",
            read=lambda attrs: WAVE_MODES[wave[0]] if (wave := _wave(attrs, pump)) else None,
            extra=lambda attrs: {"time": wave[2]} if (wave := _wave(attrs, pump)) else {},
        ),
        Sensor(
            key=f"pump_{pump}_flow",
            name=f"{label} flow",
            native_unit_of_measurement=PERCENTAGE,
            read=lambda attrs: wave[1] if (wave := _wave(attrs, pump)) else None,
        ),
    )


def _set_wave_switch(attrs: Attrs, on: bool) -> Changes:
    _need_normal(attrs)
    return {"Mode_Wave_Pump": 0 if on else 2}


def _wave_bytes(pump: str, mode: int, flow: float, seconds: float | None) -> bytes:
    if mode and abs(flow) < 20:
        refuse(f"Pump {pump}: this mode needs a flow of at least 20 % in either direction.")
    if (mode in (1, 2)) != (seconds is not None):
        refuse(f"Pump {pump}: give a time for the pulsing modes, and only for them.")
    data = [mode, flow > 0, int(abs(flow)) // 10]
    if seconds is not None:
        data.append(round(seconds * 10) if seconds % 1 else 1 << 6 | int(seconds))
    return bytes(data)


def _set_wave_pumps(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need_normal(attrs)
    if attrs.get("Mode_Wave_Pump") == 2:
        refuse("The Gyre flow pumps are off. Turn them on first.")
    mode_a, mode_b = _code(WAVE_MODES, data["mode_a"]), _code(WAVE_MODES, data["mode_b"])
    if mode_a == 0 and mode_b in (5, 6):
        refuse("Pump B can only follow pump A when pump A is not at constant speed.")
    waves = _wave_bytes("A", mode_a, data["flow_a"], data.get("time_a")) + _wave_bytes(
        "B", mode_b, data["flow_b"], data.get("time_b")
    )
    return {"Maunal_Wave_Pump": bytes([len(waves)]) + waves}


def _preset(key: str, label: str, waves: list[int], high: float) -> Button:
    def write(attrs: Attrs, _: None) -> Changes:
        _need_normal(attrs)
        return {
            "Maunal_Wave_Pump": bytes(waves),
            "Maunal_Skimmer": bytes([1, 7]),
            "Level_Main_Pump": bytes([1, 9]),
            "Temp_Low_Alert_05": 23.0,
            "Temp_High_Alert_05": high,
        }

    return Button(
        key=key, name=f"Preset {label} (pumps and temperature alarms)", entity_category=EntityCategory.CONFIG, write=write
    )


# Alarms and tones


def _alarm(key: str, label: str, name: str, low: float, high: float) -> Number:
    def write(attrs: Attrs, value: float) -> Changes:
        _need_normal(attrs)
        # The nearest step: a value in °F, for example 82.4, is never exactly one.
        return {name: round(value * 2) / 2}

    return Number(
        key=key,
        name=label,
        entity_category=EntityCategory.CONFIG,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=low,
        native_max_value=high,
        native_step=0.5,
        read=lambda attrs: attrs.get(name),
        write=write,
    )


def _setting(key: str, label: str, name: str) -> Switch:
    """A tone or lock: allowed in every run mode."""
    return Switch(
        key=key,
        name=label,
        entity_category=EntityCategory.CONFIG,
        read=lambda attrs: attrs.get(name),
        write=lambda attrs, on: {name: on},
    )


def _set_water_alarm(attrs: Attrs, on: bool) -> Changes:
    _need_normal(attrs)
    return {"bak8": int(on)}


def _problem(key: str, label: str, name: str, **more: Any) -> BinarySensor:
    return BinarySensor(
        key=key, name=label, device_class=BinarySensorDeviceClass.PROBLEM, read=lambda attrs: attrs.get(name), **more
    )


# Refugium light: [0 off / 1 on / 2 timer, start hour, minute, end hour, minute, five unknown bytes]


def _lamp_state(attrs: Attrs) -> int | None:
    data = attrs.get("bak11")
    return data[0] if data and data[0] <= 2 else None


def _lamp_times(attrs: Attrs) -> tuple[int, int] | None:
    """Start in minutes of the day, and duration in minutes."""
    data = attrs.get("bak11")
    if not data or max(data[1], data[3]) > 23 or max(data[2], data[4]) > 59:
        return None
    start = data[1] * 60 + data[2]
    return start, (data[3] * 60 + data[4] - start) % _DAY


def _need_lamp(attrs: Attrs) -> bytearray:
    data = _need_blob(attrs, "bak11")
    if _lamp_state(attrs) is None or _lamp_times(attrs) is None:
        refuse("The tank reports refugium light settings that are not valid. Set them in the app first.")
    return data


def _set_lamp(attrs: Attrs, wanted: dict[str, Any]) -> Changes:
    data = _need_lamp(attrs) if wanted["on"] else _need_blob(attrs, "bak11")
    # A light that is already on keeps its timer.
    data[0] = (data[0] or 1) if wanted["on"] else 0
    return {"bak11": bytes(data)}


def _set_lamp_timer(attrs: Attrs, on: bool) -> Changes:
    data = _need_lamp(attrs)
    if not data[0]:
        refuse("The refugium light is off. Turn it on first.")
    data[0] = 2 if on else 1
    return {"bak11": bytes(data)}


def _set_lamp_times(attrs: Attrs, start: int | None = None, duration: int | None = None) -> Changes:
    data = _need_lamp(attrs)
    if data[0] != 2:
        refuse("The refugium light timer is off. Turn it on first.")
    old_start, old_duration = _lamp_times(attrs)
    start = old_start if start is None else start
    duration = duration or old_duration
    if not duration:
        refuse("The refugium light has no duration. Set the duration first.")
    data[1:5] = *divmod(start, 60), *divmod((start + duration) % _DAY, 60)
    return {"bak11": bytes(data)}


# Device


def _firmware(attrs: Attrs) -> str | None:
    if (value := attrs.get("bak6")) is None:
        return None
    digits = str(value)
    return f"{digits[0]}.{digits[1:] or 0}"


def _has_4_7(attrs: Attrs) -> bool:
    firmware = _firmware(attrs)
    return firmware is None or float(firmware) >= 4.7


def _info(attrs: Attrs) -> dict[str, str]:
    info = {}
    if firmware := _firmware(attrs):
        info["sw_version"] = firmware
    serial = attrs.get("Serial_Number", b"").decode("ascii", "replace").strip("\0 ")
    if serial and serial.isascii() and serial.isprintable():
        info["serial_number"] = serial
    return info


def _clock(now: datetime) -> dict[str, Any]:
    return {"Time": bytes([0, now.year % 100, now.month, now.day, now.hour, now.minute, now.second])}


_CONFIG = EntityCategory.CONFIG
_DIAGNOSTIC = EntityCategory.DIAGNOSTIC
_TEMPERATURE = {
    "device_class": SensorDeviceClass.TEMPERATURE,
    "state_class": SensorStateClass.MEASUREMENT,
    "native_unit_of_measurement": UnitOfTemperature.CELSIUS,
}
_DURATION = {"device_class": SensorDeviceClass.DURATION, "native_unit_of_measurement": UnitOfTime.SECONDS}

PRODUCT = Product(
    blobs={
        "Serial_Number": 12,
        "Time": 7,
        "Level_Main_Pump": 2,
        "Maunal_Skimmer": 2,
        "Maunal_Wave_Pump": 19,
        "Manual_Feed": 21,
        "Countdown_Feed": 4,
        "Countdown_Water_Exchange": 4,
        "bak11": 10,
    },
    bools=frozenset({
        "Switch_Child_Lock", "Switch_Buzzer_01", "Switch_Buzzer_02", "Switch_Buzzer_05", "Switch_Buzzer_Water_Exchange",
        "Push_Main_Pump", "Push_Skimmer", "Push_A_Wave_Pump", "Push_B_Wave_Pump", "Level_Water_01", "bak1",
        "Level_Temp_Error_05", "Level_High_051", "Level_Low_051", "Level_High_052", "Level_Low_052",
    }),
    floats=frozenset({"Temp_051", "Temp_052", "Temp_High_Alert_05", "Temp_Low_Alert_05"}),
    is_on=lambda attrs: None if (mode := attrs.get("Mode_Run")) is None else mode != _OFF,
    power=_power,
    info=_info,
    clock=_clock,
    poll=_poll,
    actions={
        "set_wave_pumps": Action(
            schema=vol.Schema({
                vol.Required("mode_a"): vol.In(_WAVES_A),
                vol.Required("flow_a"): _FLOWS,
                vol.Optional("time_a"): _SECONDS,
                vol.Required("mode_b"): vol.In(_WAVES_B),
                vol.Required("flow_b"): _FLOWS,
                vol.Optional("time_b"): _SECONDS,
            }),
            build=_set_wave_pumps,
        )
    },
    entities=(
        Select(
            key="run_mode",
            name="Run mode",
            options=list(RUN_MODES.values()),
            read=lambda attrs: RUN_MODES.get(attrs.get("Mode_Run")),
            write=_set_run_mode,
        ),
        Select(
            key="feeding_duration",
            name="Feeding duration",
            entity_category=_CONFIG,
            options=list(FEED_TIMES.values()),
            read=lambda attrs: FEED_TIMES.get(attrs["Manual_Feed"][1]) if attrs.get("Manual_Feed") else None,
            write=_set_feed_time,
        ),
        Select(
            key="water_change_duration",
            name="Water change duration",
            entity_category=_CONFIG,
            options=list(WATER_TIMES.values()),
            read=lambda attrs: WATER_TIMES.get(attrs.get("Time_Water_Exchange")),
            write=_set_water_time,
        ),
        Sensor(key="feeding_time_left", name="Feeding time left", read=_seconds("Countdown_Feed", _FEEDING), **_DURATION),
        Sensor(
            key="water_change_time",
            name="Water change running time",
            read=_seconds("Countdown_Water_Exchange", _WATER_CHANGE),
            **_DURATION,
        ),
        _pump_switch("main_pump", "Main pump", "Level_Main_Pump"),
        _pump_level("main_pump_level", "Main pump level", "Level_Main_Pump"),
        _pump_switch("skimmer", "Skimmer", "Maunal_Skimmer"),
        _pump_level("skimmer_level", "Skimmer level", "Maunal_Skimmer"),
        Switch(
            key="flow_pumps",
            name="Gyre flow pumps",
            read=lambda attrs: {0: True, 2: False}.get(attrs.get("Mode_Wave_Pump")),
            write=_set_wave_switch,
        ),
        *_wave_sensors("a"),
        *_wave_sensors("b"),
        _preset("preset_fot", "FOT", [6, 0, 1, 7, 0, 1, 7], 27.0),
        _preset("preset_lps", "LPS/Hybrid", [7, 1, 1, 6, 2, 5, 1, 6], 27.0),
        _preset("preset_sps", "SPS", [6, 4, 1, 9, 6, 1, 9], 26.0),
        _alarm("high_temperature_alarm", "High temperature alarm", "Temp_High_Alert_05", 26, 31),
        _alarm("low_temperature_alarm", "Low temperature alarm", "Temp_Low_Alert_05", 20, 23),
        _setting("child_lock", "Child lock", "Switch_Child_Lock"),
        Switch(
            key="key_tone",
            name="Key tone",
            entity_category=_CONFIG,
            read=lambda attrs: None if (value := attrs.get("bak5")) is None else value != 0,
            write=lambda attrs, on: {"bak5": int(on)},
        ),
        _setting("temperature_alarm_tone", "Temperature alarm tone", "Switch_Buzzer_05"),
        _setting("skimmer_overflow_tone", "Skimmer overflow alarm tone", "Switch_Buzzer_01"),
        _setting("water_level_tone", "Water level alarm tone", "Switch_Buzzer_02"),
        _setting("water_change_tone", "Water change finish tone", "Switch_Buzzer_Water_Exchange"),
        Switch(
            key="low_water_alarm",
            name="Low water level alarm",
            entity_category=_CONFIG,
            exists=_has_4_7,
            read=lambda attrs: None if (value := attrs.get("bak8")) is None else value == 1,
            write=_set_water_alarm,
        ),
        Light(
            key="refugium_light",
            name="Refugium light",
            exists=_has_4_7,
            read=lambda attrs: None if (state := _lamp_state(attrs)) is None else {"on": state > 0},
            write=_set_lamp,
        ),
        Switch(
            key="refugium_light_timer",
            name="Refugium light timer",
            entity_category=_CONFIG,
            exists=_has_4_7,
            read=lambda attrs: None if (state := _lamp_state(attrs)) is None else state == 2,
            write=_set_lamp_timer,
        ),
        Time(
            key="refugium_light_start",
            name="Refugium light start",
            entity_category=_CONFIG,
            exists=_has_4_7,
            read=lambda attrs: time(*divmod(times[0], 60)) if (times := _lamp_times(attrs)) else None,
            write=lambda attrs, value: _set_lamp_times(attrs, start=value.hour * 60 + value.minute),
        ),
        Number(
            key="refugium_light_duration",
            name="Refugium light duration",
            entity_category=_CONFIG,
            device_class=NumberDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.HOURS,
            native_min_value=1,
            native_max_value=23,
            native_step=1,
            exists=_has_4_7,
            read=lambda attrs: times[1] // 60 if (times := _lamp_times(attrs)) else None,
            write=lambda attrs, value: _set_lamp_times(attrs, duration=_whole(value) * 60),
        ),
        Sensor(
            key="temperature_1", name="Main tank temperature", read=lambda attrs: attrs.get("Temp_051"), **_TEMPERATURE
        ),
        Sensor(
            key="temperature_2", name="Sump tank temperature", read=lambda attrs: attrs.get("Temp_052"), **_TEMPERATURE
        ),
        _problem("main_tank_too_cold", "Main tank temperature too low", "Level_Low_051"),
        _problem("main_tank_too_warm", "Main tank temperature too high", "Level_High_051"),
        _problem("sump_tank_too_cold", "Sump tank temperature too low", "Level_Low_052"),
        _problem("sump_tank_too_warm", "Sump tank temperature too high", "Level_High_052"),
        _problem("temperature_probe_error", "Temperature probe error", "Level_Temp_Error_05"),
        _problem("pump_a_fault", "Pump A fault", "Push_A_Wave_Pump", entity_category=_DIAGNOSTIC),
        _problem("pump_b_fault", "Pump B fault", "Push_B_Wave_Pump", entity_category=_DIAGNOSTIC),
        _problem("skimmer_fault", "Skimmer fault", "Push_Skimmer", entity_category=_DIAGNOSTIC),
        _problem("main_pump_fault", "Main pump fault", "Push_Main_Pump", entity_category=_DIAGNOSTIC),
        _problem("collection_cup_full", "Collection cup full", "Level_Water_01"),
        _problem("water_level_low", "Water level low", "bak1", exists=_has_4_7),
        BinarySensor(
            key="firmware_update",
            name="Firmware update available",
            device_class=BinarySensorDeviceClass.UPDATE,
            entity_category=_DIAGNOSTIC,
            read=lambda attrs: None if (value := attrs.get("bak7")) is None else value == 1,
        ),
        Button(
            key="sync_clock",
            name="Sync clock",
            entity_category=_CONFIG,
            write=lambda attrs, _: _clock(dt_util.now()),
        ),
    ),
)

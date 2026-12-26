"""L260/L290 light: six colors on the lamp's channels 1, 2, 3, 5, 7 and 8."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, time
from typing import Any

import voluptuous as vol

from homeassistant.components.button import ButtonDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .base import Action, Attrs, Button, Changes, Described, Number, Product, Select, Sensor, Switch, refuse
from .lights import POINTS_SCHEMA, Points, check_stretch, level_at, parse_points, show_points

MANUAL, AUTO, OFF, PHOTO = 0, 1, 2, 3
MODES = ("manual", "auto", "shutDown", "photograph", "clouds", "night", "boot", "bk1", "bk2", "bk3")
MODE_NAMES = (
    "Manual", "Auto", "Off", "Photo mode", "Clouds", "Night", "Boot", "Spare 1", "Spare 2", "Spare 3",
)
CHOICES = {"Manual": MANUAL, "Auto": AUTO, "Photo mode": PHOTO}
COLORS = {1: "Purple", 2: "Deep Blue", 3: "Blue", 5: "Green", 7: "White", 8: "Red"}
MODELS = ("L290 marine", "L290 freshwater", "L260 marine", "L260 freshwater")
SPECIES = {"sps": 100, "lps": 80, "soft_coral": 60, "sps_lps": 80, "soft_coral_lps": 70, "fish_only": 60}
PHOTO_PRESETS = {
    "LPS": bytes((100, 100, 100, 0, 13, 0, 17, 4)),
    "SPS": bytes((60, 80, 70, 0, 70, 0, 70, 10)),
}
MOON_COLORS = {"Blue": (1, 0), "Warm White": (0, 1)}
BLOBS = {
    "auto": 266, "display": 8, "energy_saving": 10, "FW_Version": 8, "moon": 7,
    "photo_lighting": 8, "quick_display": 3, "serial_number": 10, "time": 7,
}
LABELS = {"energy_saving": "acclimation settings", "moon": "moonlight settings", "Tc": "color temperature"}

_DAY = 24 * 60
_ACCLIMATING = 3  # energy_saving byte 0
_DAYS, _START = 7, 8  # bytes of energy_saving
_KEPT = {_DAYS: "_acclimation_days", _START: "_acclimation_start"}
_RANGES = {_DAYS: (5, 30), _START: (50, 90)}


# --- reading -----------------------------------------------------------------

def _byte(attrs: Attrs, name: str, index: int) -> int | None:
    data = attrs.get(name)
    return None if data is None else data[index]


def _is(attrs: Attrs, name: str, index: int, value: int) -> bool | None:
    found = _byte(attrs, name, index)
    return None if found is None else found == value


def _demo_runs(attrs: Attrs) -> bool | None:
    mode = _byte(attrs, "quick_display", 0)
    return None if mode is None else mode > 0


def _demo_blocks(attrs: Attrs) -> bool:
    """A loop, or a single run started from here that is not over yet.

    The lamp may report a single run for ever: the app sends no stop when one ends.
    """
    mode = _byte(attrs, "quick_display", 0)
    return mode == 2 or (mode != 0 and dt_util.now().timestamp() < attrs.get("_demo_until", 0))


def _mode_choice(attrs: Attrs) -> str | None:
    return next((name for name, mode in CHOICES.items() if mode == attrs.get("MODE")), None)


def _color_temperature(attrs: Attrs) -> int | None:
    value = attrs.get("Tc")
    return value if value in range(10) else None


def _photo_preset(attrs: Attrs) -> str | None:
    values = attrs.get("photo_lighting")
    if values is None:
        return None
    return next((name for name, preset in PHOTO_PRESETS.items() if preset == values), "Custom")


def _moon_color(attrs: Attrs) -> str | None:
    lamps = tuple((attrs.get("moon") or b"")[2:4])
    return next((name for name, value in MOON_COLORS.items() if value == lamps), None)


def _moon_level(attrs: Attrs) -> int | None:
    level = _byte(attrs, "moon", 4)
    return level if level in range(1, 6) else None


def _lunar_day(attrs: Attrs) -> int | None:
    day = _byte(attrs, "moon", 6)
    return None if day is None else min(max(day, 1), 30)


def _acclimating(attrs: Attrs) -> bool | None:
    return _is(attrs, "energy_saving", 0, _ACCLIMATING)


def _acclimation_setting(attrs: Attrs, index: int) -> int | None:
    value = _byte(attrs, "energy_saving", index)
    if _acclimating(attrs) is False:
        value = attrs.get(_KEPT[index], value)
    low, high = _RANGES[index]
    return value if value in range(low, high + 1) else None


def _acclimation_progress(attrs: Attrs) -> int | None:
    if not _acclimating(attrs):
        return None
    days, start, left = attrs["energy_saving"][_DAYS:]
    percent = 100 - (100 - start) / days * left if days else start
    return min(max(int(percent + 0.5), 0), 100)


def _points(attrs: Attrs, wrap: bool = True) -> Points | None:
    """The app can store 24:00, which is midnight. Without wrap it stays at the end of the day."""
    data = attrs.get("auto")
    if data is None:
        return None
    if not data[0]:
        return []
    if data[1] > 24:
        return None
    points: Points = []
    for at in range(2, 2 + 11 * data[1], 11):
        _, hour, minute, c1, c2, c3, _, c5, _, c7, c8 = data[at:at + 11]
        levels = [c1, c2, c3, c5, c7, c8]
        minute_of_day = hour * 60 + minute
        if minute > 59 or minute_of_day > _DAY or max(levels) > 100:
            return None
        point = (minute_of_day % _DAY if wrap else minute_of_day, levels)
        # The app stores the noon point twice for a day of exactly 4 hours.
        if point not in points:
            points.append(point)
    return sorted(points)


def _output(attrs: Attrs, channel: int) -> int | None:
    mode = attrs.get("MODE")
    if mode == OFF:
        return 0
    if mode == MANUAL:
        return attrs.get(f"channel_{channel}")
    if mode == PHOTO:
        return _byte(attrs, "photo_lighting", channel - 1)
    if mode == AUTO and (points := _points(attrs)) is not None:
        now = dt_util.now()
        levels = level_at(points, now.hour * 60 + now.minute) or [0] * len(COLORS)
        return _wire(levels)[channel - 1]
    return None


def _info(attrs: Attrs) -> dict[str, str]:
    product = attrs.get("product")
    info = {"model": MODELS[product] if product in range(len(MODELS)) else "L260/L290"}
    for key, name in (("serial_number", "serial_number"), ("sw_version", "FW_Version")):
        text = attrs.get(name, b"").decode("ascii", "ignore").strip("\0 ")
        if text and text.isprintable():
            info[key] = text
    return info


# --- conditions --------------------------------------------------------------

def _need(attrs: Attrs, *modes: int) -> None:
    """Refuse unless the lamp is on, in one of the modes (none given: any), and no demo runs."""
    mode = attrs.get("MODE")
    if mode is None:
        refuse("The mode of the lamp is not known yet. Try again later.")
    if mode == OFF:
        refuse("The lamp is off. Turn it on first.")
    if _demo_blocks(attrs):
        refuse("The demo is running. Stop it first.")
    if modes and mode not in modes:
        refuse(f"Set the mode to {' or '.join(MODE_NAMES[mode] for mode in modes)} first.")


def _known(attrs: Attrs, name: str, highest: int) -> int:
    value = attrs.get(name)
    if value not in range(highest + 1):
        refuse(f"The lamp has not reported a valid {LABELS.get(name, name)}. Try again later.")
    return value


# --- building values ---------------------------------------------------------

def _wire(levels: Iterable[int]) -> bytes:
    """Six levels as the lamp's eight channels: 4 and 6 do not exist on this lamp."""
    c1, c2, c3, c5, c7, c8 = levels
    return bytes((c1, c2, c3, 0, c5, 0, c7, c8))


def _auto(points: Points) -> bytes:
    if len(points) > 23:  # one more does not fit in the length byte
        refuse("The schedule has too many time points. Set one with at most 12 first.")
    data = bytes((len(points) * 11 + 1, len(points)))
    for number, (minute, levels) in enumerate(points, 1):
        data += bytes((number, *divmod(minute, 60))) + _wire(levels)
    return data.ljust(BLOBS["auto"], b"\0")


def _patch(attrs: Attrs, name: str, changes: dict[int, int]) -> dict[str, Any]:
    """The reported bytes with some of them changed. The lamp takes these only in Auto."""
    _need(attrs, AUTO)
    if attrs.get(name) is None:
        refuse(f"The lamp has not reported its {LABELS[name]}. Try again later.")
    data = bytearray(attrs[name])
    for index, value in changes.items():
        data[index] = value
    return {name: bytes(data)}


def _tc(attrs: Attrs, data: dict[str, Any] | None = None) -> int:
    """The color temperature the user gave, else the reported one."""
    asked = (data or {}).get("color_temperature")
    return _known(attrs, "Tc", 9) if asked is None else asked


# --- writes ------------------------------------------------------------------

def _is_on(attrs: Attrs) -> bool | None:
    mode = attrs.get("MODE")
    return None if mode is None else mode != OFF


def _power(attrs: Attrs, on: bool) -> Changes:
    if not on:
        if _demo_blocks(attrs):
            # Off goes first, so that a failed stop cannot prevent it.
            return [{"MODE": OFF, "_demo_until": 0}, {"quick_display": bytes(3)}]
        return {"MODE": OFF}
    if attrs.get("MODE") in CHOICES.values():
        return {"MODE": attrs["MODE"]}
    last = attrs.get("_last_mode")
    return {"MODE": last if last in (MANUAL, AUTO) else MANUAL}


def _remember(attrs: Attrs) -> dict[str, Any]:
    mode = attrs.get("MODE")
    return {"_last_mode": mode} if mode in (MANUAL, AUTO) else {}


def _set_mode(attrs: Attrs, option: str) -> Changes:
    _need(attrs)
    return {"MODE": CHOICES[option]}


def _set_channel(attrs: Attrs, channel: int, value: float) -> Changes:
    _need(attrs, MANUAL)
    return {
        "Tc": _tc(attrs),
        **{
            f"channel_{other}": round(value) if other == channel else _known(attrs, f"channel_{other}", 100)
            for other in COLORS
        },
    }


def _set_color_temperature(attrs: Attrs, value: float) -> Changes:
    _need(attrs, MANUAL, AUTO)
    return {"Tc": round(value)}


def _set_flag(attrs: Attrs, name: str, mode: int, on: bool) -> Changes:
    _need(attrs, mode)
    return {name: on}


def _set_photo_preset(attrs: Attrs, option: str) -> Changes:
    _need(attrs, PHOTO)
    if option not in PHOTO_PRESETS:
        refuse("Set your own values with the action set_photo_light.")
    return {"photo_lighting": PHOTO_PRESETS[option]}


def _set_moon_color(attrs: Attrs, option: str) -> Changes:
    blue, white = MOON_COLORS[option]
    return _patch(attrs, "moon", {2: blue, 3: white})


def _set_acclimation(attrs: Attrs, on: bool) -> Changes:
    changes = _patch(attrs, "energy_saving", {0: 0, _DAYS: 5, _START: 50})
    if not on:
        return changes
    days, start = (_acclimation_setting(attrs, index) for index in (_DAYS, _START))
    if days is None or start is None:
        refuse("Set the acclimation days and the initial brightness first.")
    return _patch(attrs, "energy_saving", {0: _ACCLIMATING, _DAYS: days, _START: start})


def _set_acclimation_setting(attrs: Attrs, index: int, value: float) -> Changes:
    if _acclimating(attrs) is None:
        refuse("The lamp has not reported its acclimation settings. Try again later.")
    kept = {_KEPT[index]: round(value)}
    if not _acclimating(attrs):
        return kept
    return _patch(attrs, "energy_saving", {index: round(value)}) | kept


def _demo(start: time, loop: bool) -> dict[str, Any]:
    seconds = (_DAY - start.hour * 60 - start.minute) / 8  # a whole day takes 3 minutes
    return {
        "quick_display": bytes((2 if loop else 1, start.hour, start.minute)),
        "_demo_until": 0 if loop else dt_util.now().timestamp() + seconds,
    }


def _set_demo(attrs: Attrs, on: bool) -> Changes:
    if on:
        return _start_demo(attrs, {"time": time(0), "loop": False})
    return {"quick_display": bytes(3), "_demo_until": 0}


def _clock(now: datetime) -> dict[str, Any]:
    return {"time": bytes((1, now.year % 100, now.month, now.day, now.hour, now.minute, now.second))}


# --- actions -----------------------------------------------------------------

def _set_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need(attrs, AUTO)
    return {"Tc": _tc(attrs, data), "auto": _auto(parse_points(data["points"], len(COLORS)))}


def _easy_setup(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need(attrs, MANUAL, AUTO)
    tc = _tc(attrs, data)
    strength = SPECIES[data["species"]]
    if data["mode"] == "manual":
        return {"MODE": MANUAL, "Tc": tc, **{f"channel_{channel}": strength for channel in COLORS}}
    sunrise, sunset = (data[name].hour * 60 + data[name].minute for name in ("sunrise", "sunset"))
    if (sunset - sunrise) % _DAY < 240:
        refuse("Sunrise and sunset must be at least 4 hours apart.")
    dim = strength * 4 // 5
    # A dict, because at exactly 4 hours the two middle points are the same one.
    points = {
        minute % _DAY: [level] * len(COLORS)
        for minute, level in (
            (sunrise, 0), (sunrise + 60, dim), (sunrise + 120, strength),
            (sunset - 120, strength), (sunset - 60, dim), (sunset, 0),
        )
    }
    return {"MODE": AUTO, "Tc": tc, "auto": _auto(sorted(points.items()))}


def _stretch(points: Points, change: int) -> Points:
    """Make the time from the first to the last point longer or shorter, with at least 5 minutes between points."""
    if len(points) < 2:
        refuse("The schedule needs at least two time points for this.")
    # From here the end of a day at midnight is stored as 00:00, which sorts first. It is the end, and not the
    # start, when the light is still on before it and stays off after it.
    if points[0][0] == 0 and not any(points[0][1] + points[1][1]) and any(points[-1][1]):
        points = [*points[1:], (_DAY, points[0][1])]
    first = points[0][0]
    span = points[-1][0] - first
    new_span = span + change
    if not span or not 5 * (len(points) - 1) <= new_span < _DAY:
        refuse("The time points do not fit in the new length. Choose a smaller change.")
    result: Points = []
    offset = -5
    for minute, levels in points:
        offset = max((minute - first) * new_span // span, offset + 5)
        if offset >= _DAY:
            refuse("The time points do not fit in one day. Choose a smaller change.")
        result.append(((first + offset) % _DAY, levels))
    return result


def _adjust_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need(attrs, AUTO)
    points = _points(attrs, wrap="stretch" not in data)
    if not points:
        refuse("The lamp has not reported a valid schedule. Set one first.")
    if "brightness" in data:
        # As in the app, a channel that is off stays off.
        points = [
            (minute, [level and min(max(level + data["brightness"], 0), 100) for level in levels])
            for minute, levels in points
        ]
    elif "move" in data:
        points = [((minute + data["move"]) % _DAY, levels) for minute, levels in points]
    else:
        before, points = points, _stretch(points, data["stretch"])
        check_stretch(before, points, data["stretch"])
    if len({minute for minute, _ in points}) != len(points):
        refuse("Two time points would have the same time. Set a new schedule instead.")
    return {"auto": _auto(sorted(points))}


def _adjust_brightness(attrs: Attrs, data: dict[str, Any]) -> Changes:
    # The app sends channel_all. The lamp would then have levels that are not known here until the next poll.
    _need(attrs, MANUAL)
    return {
        "Tc": _tc(attrs),
        **{
            name: min(max(_known(attrs, name, 100) + data["brightness"], 0), 100)
            for name in (f"channel_{channel}" for channel in COLORS)
        },
    }


def _set_photo_light(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need(attrs, PHOTO)
    return {"photo_lighting": _wire(data["values"])}


def _preview_light(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need(attrs, AUTO)
    return {"Tc": _tc(attrs), "display": _wire(data["values"])}


def _start_demo(attrs: Attrs, data: dict[str, Any]) -> Changes:
    wanted = _demo(data["time"], data["loop"])
    if attrs.get("MODE") == AUTO and _demo_blocks(attrs):
        return wanted
    _need(attrs, AUTO)
    # The app offers loop and position only while a demo runs, so it always starts a plain one first.
    return wanted if wanted["quick_display"] == b"\1\0\0" else [_demo(time(0), False), wanted]


def _whole(low: int, high: int) -> vol.All:
    return vol.All(vol.Coerce(int), vol.Range(min=low, max=high))


_TC_FIELD = {vol.Optional("color_temperature"): _whole(0, 9)}
_VALUES = vol.Schema({
    vol.Required("values"): vol.All(cv.ensure_list, [_whole(0, 100)], vol.Length(min=len(COLORS), max=len(COLORS)))
})
_ADJUST = ("brightness", "move", "stretch")

ACTIONS = {
    "set_schedule": Action(
        schema=vol.Schema({vol.Required("points"): POINTS_SCHEMA, **_TC_FIELD}), build=_set_schedule
    ),
    "easy_setup": Action(
        schema=vol.Schema({
            vol.Required("mode"): vol.In(("manual", "auto")),
            vol.Required("species"): vol.In(tuple(SPECIES)),
            vol.Optional("sunrise", default=time(6)): cv.time,
            vol.Optional("sunset", default=time(18)): cv.time,
            **_TC_FIELD,
        }),
        build=_easy_setup,
    ),
    "adjust_schedule": Action(
        schema=vol.Schema(vol.All(
            {
                vol.Optional("brightness"): _whole(-100, 100),
                vol.Optional("move"): _whole(1 - _DAY, _DAY - 1),
                vol.Optional("stretch"): _whole(1 - _DAY, _DAY - 1),
            },
            cv.has_at_least_one_key(*_ADJUST),
            cv.has_at_most_one_key(*_ADJUST),
        )),
        build=_adjust_schedule,
    ),
    "adjust_brightness": Action(
        schema=vol.Schema({vol.Required("brightness"): _whole(-100, 100)}), build=_adjust_brightness
    ),
    "set_photo_light": Action(schema=_VALUES, build=_set_photo_light),
    "preview_light": Action(schema=_VALUES, build=_preview_light),
    "start_demo": Action(
        schema=vol.Schema({
            vol.Optional("loop", default=False): cv.boolean,
            vol.Optional("time", default=time(0)): cv.time,
        }),
        build=_start_demo,
    ),
}


# --- entities ----------------------------------------------------------------

def _channel_number(channel: int, name: str) -> Number:
    return Number(
        key=f"channel_{channel}", name=name, native_min_value=0, native_max_value=100, native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        read=lambda attrs: attrs.get(f"channel_{channel}"),
        write=lambda attrs, value: _set_channel(attrs, channel, value),
    )


def _channel_sensor(channel: int) -> Sensor:
    return Sensor(
        key=f"channel_{channel}", translation_key=f"channel_{channel}",
        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=channel in COLORS,
        read=lambda attrs: _output(attrs, channel),
    )


def _acclimation_number(index: int, key: str, name: str, step: int, unit: str) -> Number:
    low, high = _RANGES[index]
    return Number(
        key=key, name=name, entity_category=EntityCategory.CONFIG,
        native_min_value=low, native_max_value=high, native_step=step, native_unit_of_measurement=unit,
        read=lambda attrs: _acclimation_setting(attrs, index),
        write=lambda attrs, value: _set_acclimation_setting(attrs, index, value),
    )


def _moon_visible(attrs: Attrs) -> bool:
    return _is(attrs, "moon", 0, 1) is not False


ENTITIES: tuple[Described, ...] = (
    Select(key="mode", name="Mode", options=list(CHOICES), read=_mode_choice, write=_set_mode),
    Sensor(key="mode", translation_key="mode",
           read=lambda attrs: None if (mode := attrs.get("MODE")) is None else MODE_NAMES[mode]),
    *(_channel_number(channel, name) for channel, name in COLORS.items()),
    *(_channel_sensor(channel) for channel in range(1, 9)),
    Number(key="color_temperature", name="Color temperature level",
           native_min_value=0, native_max_value=9, native_step=1,
           read=_color_temperature, write=_set_color_temperature),
    Switch(key="auto_switch", name="Auto Switch", entity_category=EntityCategory.CONFIG,
           read=lambda attrs: attrs.get("jump_btn"),
           write=lambda attrs, on: _set_flag(attrs, "jump_btn", MANUAL, on)),
    Switch(key="key_sound", name="Key sound", entity_category=EntityCategory.CONFIG,
           read=lambda attrs: attrs.get("BK1"), write=lambda attrs, on: {"BK1": on}),
    Switch(key="photo_auto_return", name="Photo mode auto return", entity_category=EntityCategory.CONFIG,
           read=lambda attrs: attrs.get("BK2"),
           write=lambda attrs, on: _set_flag(attrs, "BK2", PHOTO, on)),
    Select(key="photo_preset", name="Photo preset", options=[*PHOTO_PRESETS, "Custom"],
           read=_photo_preset, write=_set_photo_preset),
    Switch(key="moonlight", name="Moonlight",
           read=lambda attrs: _is(attrs, "moon", 0, 1),
           write=lambda attrs, on: _patch(attrs, "moon", {0: on})),
    Switch(key="moonlight_lunar_cycle", name="Moonlight follows lunar cycle",
           entity_category=EntityCategory.CONFIG, usable=_moon_visible,
           read=lambda attrs: _is(attrs, "moon", 1, 1),
           write=lambda attrs, on: _patch(attrs, "moon", {1: on})),
    Select(key="moonlight_color", name="Moonlight color", entity_category=EntityCategory.CONFIG,
           options=list(MOON_COLORS), usable=_moon_visible, read=_moon_color, write=_set_moon_color),
    Number(key="moonlight_brightness", name="Moonlight brightness", entity_category=EntityCategory.CONFIG,
           native_min_value=1, native_max_value=5, native_step=1,
           usable=lambda attrs: _moon_visible(attrs) and not _is(attrs, "moon", 1, 1),
           read=_moon_level, write=lambda attrs, value: _patch(attrs, "moon", {4: round(value)})),
    Sensor(key="lunar_day", name="Lunar day", entity_category=EntityCategory.DIAGNOSTIC, read=_lunar_day),
    Switch(key="acclimation", name="Acclimation period", entity_category=EntityCategory.CONFIG,
           read=_acclimating, write=_set_acclimation),
    _acclimation_number(_DAYS, "acclimation_days", "Acclimation days", 1, UnitOfTime.DAYS),
    _acclimation_number(_START, "acclimation_start", "Acclimation initial brightness", 5, PERCENTAGE),
    Sensor(key="acclimation_days_left", name="Acclimation days left", entity_category=EntityCategory.DIAGNOSTIC,
           device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.DAYS,
           read=lambda attrs: _byte(attrs, "energy_saving", 9) if _acclimating(attrs) else None),
    Sensor(key="acclimation_brightness", name="Acclimation brightness", entity_category=EntityCategory.DIAGNOSTIC,
           native_unit_of_measurement=PERCENTAGE, read=_acclimation_progress),
    Sensor(key="schedule", name="Schedule", entity_category=EntityCategory.DIAGNOSTIC,
           read=lambda attrs: None if (points := _points(attrs)) is None else len(points),
           extra=lambda attrs: {"points": show_points(_points(attrs) or [])}),
    Switch(key="demo", name="Demo", read=_demo_runs, write=_set_demo),
    Button(key="sync_clock", name="Sync time", entity_category=EntityCategory.CONFIG,
           write=lambda attrs, _: _clock(dt_util.now())),
    Button(key="identify", name="Identify", entity_category=EntityCategory.CONFIG,
           device_class=ButtonDeviceClass.IDENTIFY, write=lambda attrs, _: {"identification": True}),
)

PRODUCT = Product(
    entities=ENTITIES,
    actions=ACTIONS,
    blobs=BLOBS,
    bools=frozenset({"BK1", "BK2", "identification", "jump_btn"}),
    enums={"MODE": MODES},
    is_on=_is_on,
    power=_power,
    info=_info,
    clock=_clock,
    remember=_remember,
)

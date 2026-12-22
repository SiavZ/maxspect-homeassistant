"""L165 six-channel light."""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

import voluptuous as vol

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .base import (
    Action, Attrs, BinarySensor, Button, Changes, Described, Number, Product, Select, Sensor, Switch, refuse,
)
from .lights import MAX_POINTS, POINTS_SCHEMA, Points, level_at, parse_points, show_points

MANUAL, AUTO, PRESET, OFF = range(4)
MODES = ("Manual", "Auto", "Preset", "Off")
CHANNELS = 6
BLOBS = {"auto": 255, "display": 6, "quick_display": 7, "time": 6, "other": 255, "serial_number": 12}
_DAY = 24 * 60

# Color temperature mode: the share of each channel, in the order of the value the lamp uses.
COLORS = {
    "12000K": (60, 100, 100, 100, 90, 90),
    "16000K": (80, 100, 100, 60, 80, 60),
    "20000K": (100, 100, 100, 30, 30, 30),
    "Blue SPS": (100, 80, 100, 70, 100, 40),
    "Blue LPS": (100, 100, 100, 40, 30, 40),
}
COLOR_NAMES = tuple(COLORS)
MOON_COLORS = ("Blue", "Warm White")

# Easy Setup: the strength for each kind of tank, and for the Blue edition also the color mode.
SPECIES = {"sps": 100, "lps": 80, "soft_coral": 60, "sps_lps": 80, "soft_coral_lps": 70, "fish_only": 60}
BLUE_SPECIES = {"sps": "Blue SPS", "fish_only": "Blue SPS", "soft_coral": "Blue SPS", "sps_lps": "Blue LPS"}

# "other" has four sections. The first byte of each tells the lamp to apply that section.
_COLOR, _MOON, _MOON_DEMO, _ACCLIMATION = 1, 9, 13, 18
_LUNAR_DAY = 25

_DEMO_SECONDS = 180  # for a whole day
_MOON_DEMO_SECONDS = 10


# --- reading -----------------------------------------------------------------

def _blob(attrs: Attrs, name: str) -> bytes | None:
    value = attrs.get(name)
    return value if isinstance(value, bytes) and len(value) == BLOBS[name] else None


def _byte(attrs: Attrs, index: int) -> int | None:
    other = _blob(attrs, "other")
    return other[index] if other else None


def _flag(attrs: Attrs, index: int) -> bool | None:
    value = _byte(attrs, index)
    return None if value is None else value == 1


def _moon_on(attrs: Attrs) -> bool | None:
    return _flag(attrs, _MOON + 1)


def _acclimating(attrs: Attrs) -> bool | None:
    return _flag(attrs, _ACCLIMATION + 1)


def _acclimation_now(attrs: Attrs, index: int) -> int | None:
    # Every acclimation write clears both bytes until the lamp fills them again. The intensity is never really 0.
    return _byte(attrs, index) if _acclimating(attrs) and _byte(attrs, _ACCLIMATION + 5) else None


def _moon_color(attrs: Attrs) -> str | None:
    color = _byte(attrs, _MOON + 2)
    return MOON_COLORS[color] if color in (0, 1) else None


def _moon_level(attrs: Attrs) -> int | None:
    level = _byte(attrs, _MOON + 3)
    return level if level in range(1, 6) else None


def _lunar_cycle(attrs: Attrs) -> bool | None:
    level = _byte(attrs, _MOON + 3)
    return level == 0 if level in range(6) else None


def _lunar_day(attrs: Attrs) -> int | None:
    day = _byte(attrs, _LUNAR_DAY)
    return day if day in range(1, 31) else None


def _is_blue(attrs: Attrs) -> bool:
    return attrs.get("_edition") == "blue"


def _colors(attrs: Attrs) -> tuple[str, ...]:
    return COLOR_NAMES[3:] if _is_blue(attrs) else COLOR_NAMES[:3]


def _color(attrs: Attrs) -> str | None:
    color = _byte(attrs, _COLOR + 1)
    if color is None or color >= len(COLOR_NAMES):
        return None
    name = COLOR_NAMES[color]
    return name if name in _colors(attrs) else None


def _mode_name(attrs: Attrs) -> str | None:
    mode = attrs.get("mode")
    if mode is None:
        return None
    return MODES[mode] if mode in range(len(MODES)) else f"Unknown ({mode})"


def _points(attrs: Attrs) -> Points | None:
    auto = _blob(attrs, "auto")
    if auto is None:
        return None
    if not auto[0]:
        return []
    if auto[1] > MAX_POINTS:
        return None
    points: Points = []
    for start in range(2, 2 + 9 * auto[1], 9):
        _, hour, minute, *levels = auto[start:start + 9]
        # The app can store 24:00, which is midnight.
        if minute > 59 or hour * 60 + minute > _DAY or max(levels) > 100:
            return None
        point = ((hour * 60 + minute) % _DAY, levels)
        # Easy setup of the app stores the middle twice for a day of exactly 4 hours.
        if point not in points:
            points.append(point)
    return sorted(points, key=lambda point: point[0])


def _channel_now(attrs: Attrs, channel: int) -> int | None:
    mode = attrs.get("mode")
    if mode == OFF:
        return 0
    if mode == MANUAL:
        return attrs.get(f"channel_{channel}")
    if mode == AUTO and (points := _points(attrs)):
        now = dt_util.now()
        return level_at(points, now.hour * 60 + now.minute)[channel - 1]
    return None


def _serial(attrs: Attrs) -> dict[str, str]:
    raw = _blob(attrs, "serial_number") or b""
    serial = raw.decode("ascii", "ignore").strip("\0 ")
    return {"serial_number": serial} if serial and serial.isprintable() else {}


# --- conditions --------------------------------------------------------------

def _demo_blocks(attrs: Attrs) -> bool:
    """The lamp reports a loop, or a single run started from here is not over yet."""
    state = (_blob(attrs, "quick_display") or b"\0")[0]  # 0 single, also when it is over, 1 loop, 2 stopped
    return state == 1 or state != 2 and (attrs.get("_preview_until") or 0) > dt_util.utcnow().timestamp()


def _need_no_preview(attrs: Attrs) -> None:
    if _demo_blocks(attrs):
        refuse("A schedule preview is running. Stop it first.")


def _need_mode(attrs: Attrs, *modes: int) -> None:
    """Refuse unless the lamp is in one of the modes. None given: any mode but off."""
    mode = attrs.get("mode")
    if mode in modes:
        return
    if mode is None:
        refuse("The mode of the lamp is not known yet. Try again later.")
    if mode == OFF:
        refuse("The lamp is off. Turn it on first.")
    if modes:
        refuse(f"Select {' or '.join(MODES[mode] for mode in modes)} mode first.")


# --- building values ---------------------------------------------------------

def _other(attrs: Attrs, start: int = 0, values: tuple[int, ...] = ()) -> bytes:
    """The last reported block with one section changed, and only that section marked."""
    other = _blob(attrs, "other")
    if other is None:
        refuse("The settings of the lamp are not known yet. Try again later.")
    new = bytearray(other)
    for apply in (_COLOR, _MOON, _MOON_DEMO, _ACCLIMATION):
        new[apply] = 0
    new[start:start + len(values)] = values
    return bytes(new)


def _other_color(attrs: Attrs, name: str | None = None) -> bytes:
    """The block the app sends with every light value: the color mode, by default the current one."""
    color = _other(attrs)[_COLOR + 1] if name is None else COLOR_NAMES.index(name)
    if color >= len(COLOR_NAMES):
        refuse("The color temperature mode is not known. Select one first.")
    return _other(attrs, _COLOR, (1, color, *COLORS[COLOR_NAMES[color]]))


def _check_color(attrs: Attrs, name: str) -> None:
    if name not in _colors(attrs):
        refuse(f"This edition of the lamp has only {', '.join(_colors(attrs))}.")


def _auto(points: Points) -> bytes:
    data = bytes((len(points) * 9 + 1, len(points)))
    for number, (minute, levels) in enumerate(points, 1):
        data += bytes((number, minute // 60, minute % 60, *levels))
    return data.ljust(BLOBS["auto"], b"\0")


def _channels(attrs: Attrs, changed: dict[str, int]) -> dict[str, int]:
    names = [f"channel_{channel}" for channel in range(1, CHANNELS + 1)]
    values = {name: changed.get(name, attrs.get(name)) for name in names}
    if any(value not in range(101) for value in values.values()):
        refuse("Not all six channels are known. Try again later.")
    return values


# --- writes ------------------------------------------------------------------

def _is_on(attrs: Attrs) -> bool | None:
    mode = attrs.get("mode")
    return None if mode is None else mode != OFF


def _power(attrs: Attrs, on: bool) -> Changes:
    if not on:
        if _demo_blocks(attrs):
            # Off goes first, so that a failed stop cannot prevent it.
            return [{"mode": OFF, "_preview_until": 0}, _stop_preview(attrs, None)]
        return {"mode": OFF}
    if attrs.get("mode") in (MANUAL, AUTO, PRESET):
        return {"mode": attrs["mode"]}
    last = attrs.get("_last_mode")
    return {"mode": last if last in (MANUAL, AUTO) else MANUAL}


def _remember(attrs: Attrs) -> dict[str, Any]:
    mode = attrs.get("mode")
    return {"_last_mode": mode} if mode in (MANUAL, AUTO) else {}


def _write_mode(attrs: Attrs, option: str) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs)
    return {"mode": MODES.index(option)}


def _write_channel(attrs: Attrs, channel: int, value: float) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs, MANUAL)
    return {**_channels(attrs, {f"channel_{channel}": round(value)}), "other": _other_color(attrs)}


def _write_color(attrs: Attrs, name: str) -> Changes:
    _need_mode(attrs, MANUAL, AUTO)
    _check_color(attrs, name)
    other = _other_color(attrs, name)
    if attrs["mode"] == MANUAL:
        return {**_channels(attrs, {}), "other": other}
    return {"auto": _stored_schedule(attrs), "other": other}


def _stored_schedule(attrs: Attrs) -> bytes:
    auto = _blob(attrs, "auto")
    if auto is None or not auto[0] or auto[1] not in range(1, MAX_POINTS + 1):
        refuse("The lamp has no known schedule. Set a schedule first.")
    return auto


def _write_moon(
    attrs: Attrs, *, on: bool | None = None, color: int | None = None, level: int | None = None, demo: bool = False
) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs, MANUAL, AUTO)
    other = _other(attrs)
    if on is None:
        if not _moon_on(attrs):
            refuse("The moonlight is off. Turn it on first.")
        on = True
    if color is None:
        color = other[_MOON + 2] if other[_MOON + 2] in (0, 1) else 0
    if level is None:
        level = other[_MOON + 3] if other[_MOON + 3] in range(6) else 0
    elif level not in range(6):
        refuse("The moonlight brightness must be 1 to 5.")
    if demo:
        return {"other": _other(attrs, _MOON_DEMO, (1, 1, on, color, level))}
    # The last two bytes end a moonlight preview, as in the app.
    return {"other": _other(attrs, _MOON, (1, on, color, level, 1, 0))}


def _write_moon_switch(attrs: Attrs, on: bool) -> Changes:
    return _write_moon(attrs, on=True) if on else _write_moon(attrs, on=False, color=0)


def _write_lunar_cycle(attrs: Attrs, on: bool) -> Changes:
    return _write_moon(attrs, level=0 if on else _moon_level(attrs) or 1)


def _follow_up(attrs: Attrs, sent: dict[str, Any]):
    other = _blob(sent, "other")
    if other and other[_MOON_DEMO] and other[_MOON_DEMO + 1]:
        return _MOON_DEMO_SECONDS, lambda later: {"other": _other(later, _MOON_DEMO, (1, 0))}
    return None


def _write_acclimation(
    attrs: Attrs, *, on: bool | None = None, days: float | None = None, percent: float | None = None
) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs, AUTO)
    other = _other(attrs)
    if on is None:
        if not _acclimating(attrs):
            refuse("Acclimation is off. Turn it on first.")
        on = True
    days = min(max(round(other[_ACCLIMATION + 2] if days is None else days), 5), 30)
    percent = min(max(round(other[_ACCLIMATION + 3] if percent is None else percent), 50), 90)
    return {"other": _other(attrs, _ACCLIMATION, (1, on, days, percent, 0, 0))}


def _demo(second: int = 0, loop: bool = False) -> dict[str, Any]:
    return {
        "quick_display": bytes((loop, 0, 3, 0, 0, *divmod(second, 60))),
        # The lamp does not report the end of a single run.
        "_preview_until": 0 if loop else dt_util.utcnow().timestamp() + _DEMO_SECONDS - second,
    }


def _start_preview(attrs: Attrs, _: None) -> Changes:
    _need_mode(attrs, AUTO)
    _stored_schedule(attrs)
    return _demo()


def _stop_preview(attrs: Attrs, _: None) -> Changes:
    return {"quick_display": bytes((2, 0, 3, 0, 0, 0, 0)), "_preview_until": 0}


def _clock(now: datetime) -> dict[str, Any]:
    return {"time": bytes((now.year % 100, now.month, now.day, now.hour, now.minute, now.second))}


# --- actions -----------------------------------------------------------------

def _set_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs, AUTO)
    points = parse_points(data["points"], CHANNELS)
    color = data.get("color_temperature")
    if color is not None:
        _check_color(attrs, color)
    return {"auto": _auto(points), "other": _other_color(attrs, color)}


def _preview_light(attrs: Attrs, data: dict[str, Any]) -> Changes:
    # shortcut: never ended, like in the app; add an end if a lamp turns out to hold the values.
    _need_no_preview(attrs)
    _need_mode(attrs, AUTO)
    return {"display": bytes(data["values"]), "other": _other_color(attrs)}


def _start_demo(attrs: Attrs, data: dict[str, Any]) -> Changes:
    start = _start_preview(attrs, None)
    # One second of the demo is 8 minutes of the day.
    wanted = _demo((data["time"].hour * 60 + data["time"].minute) // 8, data["loop"])
    # The app offers loop and position only while a demo runs, so a plain start goes first.
    same = wanted["quick_display"] == start["quick_display"]
    return wanted if same or _demo_blocks(attrs) else [start, wanted]


def _easy_setup(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _need_no_preview(attrs)
    _need_mode(attrs)
    species = data["species"]
    color = data.get("color_temperature")
    if _is_blue(attrs):
        if species not in BLUE_SPECIES:
            refuse(f"The Blue edition has only {', '.join(BLUE_SPECIES)}.")
        if color not in (None, BLUE_SPECIES[species]):
            refuse("The Blue edition sets the color temperature mode by the species. Leave it out.")
        color = BLUE_SPECIES[species]
    color = color or "16000K"
    _check_color(attrs, color)
    other = _other_color(attrs, color)
    strength = SPECIES[species]
    if data["mode"] == "manual":
        levels = {f"channel_{channel}": strength for channel in range(1, CHANNELS + 1)}
        return {"mode": MANUAL, **levels, "other": other}
    sunrise, sunset = (data[name].hour * 60 + data[name].minute for name in ("sunrise", "sunset"))
    if (sunset - sunrise) % _DAY < 240:
        refuse("Sunrise and sunset must be at least 4 hours apart.")
    dim = strength * 4 // 5
    # A dict, because at exactly 4 hours the two middle points are the same one.
    points = {
        minute % _DAY: [level] * CHANNELS
        for minute, level in (
            (sunrise, 0), (sunrise + 60, dim), (sunrise + 120, strength),
            (sunset - 120, strength), (sunset - 60, dim), (sunset, 0),
        )
    }
    return {"mode": AUTO, "auto": _auto(sorted(points.items())), "other": other}


_COLOR_FIELD = {vol.Optional("color_temperature"): vol.In(COLOR_NAMES)}

ACTIONS = {
    "set_schedule": Action(
        schema=vol.Schema({vol.Required("points"): POINTS_SCHEMA, **_COLOR_FIELD}), build=_set_schedule
    ),
    "preview_light": Action(
        schema=vol.Schema({
            vol.Required("values"): vol.All(
                cv.ensure_list,
                [vol.All(vol.Coerce(int), vol.Range(min=0, max=100))],
                vol.Length(min=CHANNELS, max=CHANNELS),
            )
        }),
        build=_preview_light,
    ),
    "start_demo": Action(
        schema=vol.Schema({
            vol.Optional("loop", default=False): cv.boolean,
            vol.Optional("time", default=time(0)): cv.time,
        }),
        build=_start_demo,
    ),
    "easy_setup": Action(
        schema=vol.Schema({
            vol.Required("mode"): vol.In(("manual", "auto")),
            vol.Required("species"): vol.In(tuple(SPECIES)),
            vol.Optional("sunrise", default=time(11, 30)): cv.time,
            vol.Optional("sunset", default=time(21, 0)): cv.time,
            **_COLOR_FIELD,
        }),
        build=_easy_setup,
    ),
}


# --- entities ----------------------------------------------------------------

def _channel_number(channel: int, name: str, **kwargs: Any) -> Number:
    return Number(
        key=f"channel_{channel}",
        name=name,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        read=lambda attrs: attrs.get(f"channel_{channel}"),
        write=lambda attrs, value: _write_channel(attrs, channel, value),
        **kwargs,
    )


def _channel_sensor(channel: int) -> Sensor:
    return Sensor(
        key=f"channel_{channel}",
        translation_key=f"channel_{channel}",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        read=lambda attrs: _channel_now(attrs, channel),
    )


def _color_select(names: tuple[str, ...], blue: bool) -> Select:
    return Select(
        key="color_temperature",
        name="Color temperature mode",
        entity_category=EntityCategory.CONFIG,
        options=list(names),
        exists=lambda attrs: _is_blue(attrs) == blue,
        read=_color,
        write=_write_color,
    )


def _moon_visible(attrs: Attrs) -> bool:
    return _moon_on(attrs) is not False


def _acclimation_visible(attrs: Attrs) -> bool:
    return _acclimating(attrs) is not False


ENTITIES: tuple[Described, ...] = (
    Select(key="mode", name="Mode", options=["Manual", "Auto"],
           read=lambda attrs: MODES[attrs["mode"]] if attrs.get("mode") in (MANUAL, AUTO) else None,
           write=_write_mode),
    Sensor(key="mode", translation_key="mode", read=_mode_name),
    _channel_number(1, "UV + Violet"),
    _channel_number(2, "Blue"),
    _channel_number(3, "Royal Blue + Cool White", exists=lambda attrs: not _is_blue(attrs)),
    _channel_number(3, "Deep Blue", exists=_is_blue),
    _channel_number(4, "Green"),
    _channel_number(5, "Warm White"),
    _channel_number(6, "Red"),
    *(_channel_sensor(channel) for channel in range(1, CHANNELS + 1)),
    _color_select(COLOR_NAMES[:3], blue=False),
    _color_select(COLOR_NAMES[3:], blue=True),
    Switch(key="moonlight", name="Moonlight", read=_moon_on, write=_write_moon_switch),
    Select(key="moonlight_color", name="Moonlight color", entity_category=EntityCategory.CONFIG,
           options=list(MOON_COLORS), usable=_moon_visible, read=_moon_color,
           write=lambda attrs, name: _write_moon(attrs, color=MOON_COLORS.index(name))),
    Number(key="moonlight_brightness", name="Moonlight brightness", entity_category=EntityCategory.CONFIG,
           native_min_value=1, native_max_value=5, native_step=1, usable=_moon_visible, read=_moon_level,
           write=lambda attrs, value: _write_moon(attrs, level=round(value))),
    Switch(key="moonlight_lunar_cycle", name="Automatic lunar cycle", entity_category=EntityCategory.CONFIG,
           usable=_moon_visible, read=_lunar_cycle, write=_write_lunar_cycle),
    Button(key="moonlight_preview", name="Preview moonlight", entity_category=EntityCategory.CONFIG,
           usable=_moon_visible, write=lambda attrs, _: _write_moon(attrs, demo=True)),
    Sensor(key="lunar_day", name="Lunar cycle day", entity_category=EntityCategory.DIAGNOSTIC, read=_lunar_day),
    Switch(key="acclimation", name="Acclimation", entity_category=EntityCategory.CONFIG,
           read=_acclimating, write=lambda attrs, on: _write_acclimation(attrs, on=on)),
    Number(key="acclimation_days", name="Acclimation duration", entity_category=EntityCategory.CONFIG,
           native_min_value=5, native_max_value=30, native_step=1, native_unit_of_measurement=UnitOfTime.DAYS,
           usable=_acclimation_visible, read=lambda attrs: _byte(attrs, _ACCLIMATION + 2),
           write=lambda attrs, value: _write_acclimation(attrs, days=value)),
    Number(key="acclimation_start", name="Acclimation initial intensity", entity_category=EntityCategory.CONFIG,
           native_min_value=50, native_max_value=90, native_step=1, native_unit_of_measurement=PERCENTAGE,
           usable=_acclimation_visible, read=lambda attrs: _byte(attrs, _ACCLIMATION + 3),
           write=lambda attrs, value: _write_acclimation(attrs, percent=value)),
    Sensor(key="acclimation_days_left", name="Acclimation days left", entity_category=EntityCategory.DIAGNOSTIC,
           device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.DAYS,
           read=lambda attrs: _acclimation_now(attrs, _ACCLIMATION + 4)),
    Sensor(key="acclimation_intensity", name="Acclimation intensity", entity_category=EntityCategory.DIAGNOSTIC,
           native_unit_of_measurement=PERCENTAGE,
           read=lambda attrs: _acclimation_now(attrs, _ACCLIMATION + 5)),
    Sensor(key="schedule", name="Schedule", entity_category=EntityCategory.DIAGNOSTIC,
           read=lambda attrs: None if (points := _points(attrs)) is None else len(points),
           extra=lambda attrs: {} if (points := _points(attrs)) is None else {"points": show_points(points)}),
    Button(key="schedule_preview", name="Preview schedule", entity_category=EntityCategory.CONFIG,
           write=_start_preview),
    Button(key="schedule_preview_stop", name="Stop schedule preview", entity_category=EntityCategory.CONFIG,
           write=_stop_preview),
    Button(key="sync_clock", name="Sync clock", entity_category=EntityCategory.CONFIG,
           write=lambda attrs, _: _clock(dt_util.now())),
    BinarySensor(key="temperature", name="Temperature warning", entity_category=EntityCategory.DIAGNOSTIC,
                 device_class=BinarySensorDeviceClass.PROBLEM, read=lambda attrs: attrs.get("temperature")),
)

PRODUCT = Product(
    entities=ENTITIES,
    actions=ACTIONS,
    blobs=BLOBS,
    bools=frozenset({"temperature"}),
    is_on=_is_on,
    power=_power,
    info=_serial,
    clock=_clock,
    remember=_remember,
    follow_up=_follow_up,
)

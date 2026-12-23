"""E8-230 and E8-150 lights: eight channels, mood light, moon light, auto programmes."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time
from typing import Any

import voluptuous as vol

from homeassistant.components.button import ButtonDeviceClass
from homeassistant.components.light import EFFECT_OFF
from homeassistant.components.number import NumberMode
from homeassistant.components.sensor import SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .base import (
    Action, Attrs, Button, Changes, Light, Number, Product, Select, Sensor, Switch, Time, refuse,
)
from .lights import MAX_POINTS, POINTS_SCHEMA, Points, check_stretch, level_at, parse_points, show_points

MANUAL, AUTO, OFF, PHOTO = range(4)
MODES = ("Manual", "Auto", "Off", "Photo mode")
COLOURS = ("Purple", "Deep Blue", "Blue", "Cyan", "Green", "Cool white", "White", "Red")
CHANNELS = tuple(f"channel_{number}" for number in range(1, 9))
MODELS = ("E8-230 Marine", "E8-230 Freshwater", "E8-150 Marine", "E8-150 Freshwater")

BLOBS = {
    "auto": 266, "energy_saving": 10, "moon": 7, "RGB": 37, "BK9": 100, "quick_display": 3,
    "photo_lighting": 8, "display": 8, "time": 7, "serial_number": 10, "FW_Version": 8,
}

NO_PROGRAMME, CLOUD, SAVING, ACCLIMATION = range(4)
PROGRAMMES = ("Off", "Cloud pattern", "Power saving", "Acclimation")
DEMO = ("Off", "Once", "Loop")
FAN = ("Low", "Mid", "High")
MOON_COLOURS = {"Blue": (1, 0), "Warm White": (0, 1)}
PHOTO_LIGHT = {
    "LPS": bytes((30, 80, 80, 60, 15, 20, 20, 15)),
    "SPS": bytes((80, 80, 80, 80, 20, 20, 20, 20)),
}
CUSTOM = "Custom"

MICROPHONE = "Microphone"
WHITE = (255, 255, 255)
# Name: (code, default colour, the user may choose the colour).
EFFECTS = {
    "Breathing Rainbow": (0x0C, WHITE, False),
    "Christmas Tree": (0x0A, WHITE, False),
    "Kaleidoscope": (0x09, WHITE, False),
    "Knight Rider 1982": (0x2B, WHITE, True),
    "Knight Rider 2008": (0x0E, WHITE, True),
    "Starry Night": (0x37, WHITE, True),
    "Flying Saucer": (0x12, WHITE, True),
    "Rainbow Under the Sun": (0x21, WHITE, False),
    "Deep Breath": (0x02, (0, 0, 255), True),
    "Rainbow Under the Moon": (0x26, WHITE, False),
    "Color Spinner": (0x2A, WHITE, False),
    "Running Colors": (0x04, (0, 0, 255), True),
    "Carousel Ride": (0x11, WHITE, False),
    "Bad Boys": (0x29, WHITE, False),
    "DJ Laser": (0x22, (0, 255, 255), True),
    "Rainbow Pacer": (0x27, WHITE, False),
    "Rainbow Runner": (0x07, WHITE, False),
    "Random Colors": (0x08, WHITE, False),
}
EFFECT_NAMES = {code: name for name, (code, _, _) in EFFECTS.items()}
COLOUR_EFFECTS = {code for code, _, choice in EFFECTS.values() if choice}

SPECIES = {
    "sps": 100, "lps": 80, "soft_coral": 60, "sps_lps": 80, "soft_coral_lps": 70, "fish_only": 60,
}
SEASONS = ("Spring", "Summer", "Autumn", "Winter")
# Sunrise and sunset per season (E8GetWeatherDataUtils.java:77).
REGIONS = {
    "Bali": ("06:20-18:30", "06:30-18:10", "06:10-18:15", "06:00-18:30"),
    "Sabah": ("06:20-18:25", "06:05-18:30", "06:05-18:15", "06:15-18:05"),
    "Palawan": ("06:10-18:15", "05:45-18:25", "05:55-18:05", "06:10-17:50"),
    "Okinawa": ("06:35-18:35", "05:40-19:15", "06:15-18:30", "07:05-17:45"),
    "Great Barrier Reef": ("06:05-18:05", "05:35-18:45", "06:15-18:25", "06:40-17:45"),
}
# The app keeps region 4 for its own sunrise and sunset, and shows it as Custom.
CUSTOM_REGION = 4

DAY = 24 * 60


# Reading


def _raw(attrs: Attrs, name: str) -> bytes | None:
    value = attrs.get(name)
    return value if isinstance(value, bytes) and len(value) == BLOBS[name] else None


def _byte(name: str, index: int, low: int, high: int) -> Callable[[Attrs], int | None]:
    def read(attrs: Attrs) -> int | None:
        raw = _raw(attrs, name)
        return raw[index] if raw and low <= raw[index] <= high else None

    return read


def _flag(name: str, index: int) -> Callable[[Attrs], bool | None]:
    def read(attrs: Attrs) -> bool | None:
        raw = _raw(attrs, name)
        return raw[index] == 1 if raw else None

    return read


def _option(options: tuple[str, ...], name: str, index: int) -> Callable[[Attrs], str | None]:
    def read(attrs: Attrs) -> str | None:
        raw = _raw(attrs, name)
        return options[raw[index]] if raw and raw[index] < len(options) else None

    return read


def _text(attrs: Attrs, name: str) -> str:
    return (_raw(attrs, name) or b"").decode("ascii", "ignore").strip("\0 ")


def _within(value: Any, high: int) -> int | None:
    return value if isinstance(value, int) and 0 <= value <= high else None


def _points(attrs: Attrs, wrap: bool = True) -> Points | None:
    """The schedule of the lamp. None when it is not known or not valid.

    The app can store 24:00, which is midnight. Without wrap it stays at the end of the day.
    """
    raw = _raw(attrs, "auto")
    if raw is None:
        return None
    if not raw[0] or not raw[1]:
        return []
    if raw[1] > 24:
        return None
    points: Points = []
    for start in range(3, 3 + 11 * raw[1], 11):
        hour, minute, *levels = raw[start : start + 10]
        minute_of_day = hour * 60 + minute
        if minute > 59 or minute_of_day > DAY or max(levels) > 100:
            return None
        point = (minute_of_day % DAY if wrap else minute_of_day, levels)
        # The app stores the noon point twice for a day of exactly 4 hours.
        if point not in points:
            points.append(point)
    return sorted(points)


def _output(attrs: Attrs, channel: int) -> int | None:
    mode = attrs.get("MODE")
    if mode == MANUAL:
        return _within(attrs.get(CHANNELS[channel]), 100)
    if mode == AUTO:
        now = dt_util.now()
        levels = level_at(_points(attrs) or [], now.hour * 60 + now.minute)
        return levels[channel] if levels else None
    if mode == PHOTO:
        return _byte("photo_lighting", channel, 0, 100)(attrs)
    return 0 if mode == OFF else None


def _mode(attrs: Attrs) -> str | None:
    mode = _within(attrs.get("MODE"), PHOTO)
    return None if mode is None else MODES[mode]


def _show_mood(attrs: Attrs) -> dict[str, Any] | None:
    raw = _raw(attrs, "RGB")
    if raw is None or raw[0] > 4:
        return None
    if raw[0] == 0:
        return {"on": False}
    state: dict[str, Any] = {"on": True}
    if raw[0] in (2, 4):
        state["effect"] = MICROPHONE if raw[0] == 2 else EFFECT_OFF
    colour = raw[34:37] if raw[0] == 4 else b""
    if raw[0] == 1:
        state["effect"] = EFFECT_NAMES.get(raw[1])
        if raw[1] in COLOUR_EFFECTS:
            colour = raw[7:10]
    if colour:
        top = max(colour)
        state["brightness"] = top
        state["rgb"] = tuple(round(part * 255 / (top or 1)) for part in colour)
    return state


def _has_mood_light(attrs: Attrs) -> bool:
    """The Chinese E8-150 has none. Its serial number ends above 50000."""
    if attrs.get("product") not in (2, 3):
        return True
    end = "".join(char for char in _text(attrs, "serial_number") if char.isalnum())[-5:]
    return not (len(end) == 5 and end.isdigit() and int(end) > 50000)


def _photo_light(attrs: Attrs) -> str | None:
    raw = _raw(attrs, "photo_lighting")
    if raw is None:
        return None
    return next((name for name, levels in PHOTO_LIGHT.items() if levels == raw), CUSTOM)


def _pattern(attrs: Attrs) -> dict[str, Any]:
    raw = _raw(attrs, "energy_saving")
    if raw is None or raw[0] != CLOUD or raw[1] >= 20:
        return {}
    region, season = divmod(raw[1], 4)
    return {
        "region": CUSTOM if region == CUSTOM_REGION else tuple(REGIONS)[region],
        "season": SEASONS[season],
    }


def _saving_time(index: int) -> Callable[[Attrs], time | None]:
    def read(attrs: Attrs) -> time | None:
        raw = _raw(attrs, "energy_saving")
        if raw is None or raw[index] > 23 or raw[index + 1] > 59:
            return None
        return time(raw[index], raw[index + 1])

    return read


def _saving_ratio(attrs: Attrs) -> int | None:
    limit = _byte("energy_saving", 2, 70, 95)(attrs)
    return None if limit is None else 100 - limit


def _days_left(attrs: Attrs) -> int | None:
    if _byte("energy_saving", 0, ACCLIMATION, ACCLIMATION)(attrs) is None:
        return None
    return _byte("energy_saving", 9, 0, 30)(attrs)


def _acclimation_now(attrs: Attrs) -> int | None:
    """The brightness of today, as in the ring of the app (SetE8AdaptModeDialog.java:122)."""
    if (left := _days_left(attrs)) is None:
        return None
    days, start = _raw(attrs, "energy_saving")[7:9]
    return min(max(int(100.5 - (100 - start) / days * left), 0), 100) if days else start


def _lunar_day(attrs: Attrs) -> int | None:
    raw = _raw(attrs, "moon")
    return min(max(raw[6], 1), 30) if raw else None


def _moon_colour(attrs: Attrs) -> str | None:
    raw = _raw(attrs, "moon")
    return next((name for name, pair in MOON_COLOURS.items() if raw and tuple(raw[2:4]) == pair), None)


def _moon_on(attrs: Attrs) -> bool:
    return _flag("moon", 0)(attrs) is not False


def _moon_fixed(attrs: Attrs) -> bool:
    return _moon_on(attrs) and not _flag("moon", 1)(attrs)


# Checks before a write


def _demo_blocks(attrs: Attrs) -> bool:
    """The lamp reports a loop, or a single run started from here is not over yet."""
    state = (_raw(attrs, "quick_display") or b"\1")[0]
    return state == 2 or state != 0 and (attrs.get("_demo_until") or 0) > dt_util.utcnow().timestamp()


def _ready(attrs: Attrs, *modes: int, during_demo: bool = False) -> None:
    mode = attrs.get("MODE")
    if mode is None:
        refuse("The mode of the lamp is not known yet. Try again later.")
    if mode == OFF:
        refuse("The lamp is off. Turn it on first.")
    if not during_demo and _demo_blocks(attrs):
        refuse("The schedule demo is running. Stop it first.")
    if modes and mode not in modes:
        names = " or ".join(MODES[item].removesuffix(" mode") for item in modes)
        refuse(f"This works only in {names} mode. Change the mode first.")


def _known(attrs: Attrs, name: str) -> bytes:
    raw = _raw(attrs, name)
    if raw is None:
        refuse(f"The lamp has not reported {name} yet. Try again later.")
    return raw


def _put(raw: bytes, changes: dict[int, int]) -> bytes:
    new = bytearray(raw)
    for index, value in changes.items():
        new[index] = value
    return bytes(new)


def _number(value: float, low: int, high: int, step: int = 1) -> int:
    if not low <= value <= high or value % step:
        refuse(f"Give a number from {low} to {high} in steps of {step}.")
    return int(value)


def _choice(options: Any, option: str) -> Any:
    if option not in options:
        refuse(f"{option} is not an option.")
    return option


def _tc(attrs: Attrs, data: dict[str, Any] | None = None) -> int:
    value = _within((data or {}).get("color_temperature", attrs.get("Tc")), 9)
    if value is None:
        refuse("The color temperature level is not known. Set it first.")
    return value


def _no_cloud(attrs: Attrs) -> None:
    if _known(attrs, "energy_saving")[0] == CLOUD:
        refuse("The cloud pattern is on. Turn it off first.")


# Schedule


def _encode(points: Points) -> bytes:
    if not 1 <= len(points) <= MAX_POINTS:
        refuse(f"A schedule has 1 to {MAX_POINTS} time points.")
    minutes = [minute for minute, _ in points]
    if minutes[0] < 0 or minutes[-1] >= DAY or any(a >= b for a, b in zip(minutes, minutes[1:])):
        refuse("Two time points would have the same time, or one would leave the day. Set a new schedule instead.")
    data = bytearray((len(points) * 11 + 1, len(points)))
    for number, (minute, levels) in enumerate(points, 1):
        data += bytes((number, *divmod(minute, 60), *levels))
    return bytes(data.ljust(BLOBS["auto"], b"\0"))


def _day(sunrise: time, sunset: time, shoulder: int, top: int, shortest: int) -> bytes:
    start = sunrise.hour * 60 + sunrise.minute
    length = (sunset.hour * 60 + sunset.minute - start) % DAY
    if length < shortest * 60:
        refuse(f"Sunset must be at least {shortest} hours after sunrise.")
    curve = {0: 0, 60: shoulder, 120: top, length - 120: top, length - 60: shoulder, length: 0}
    return _encode(sorted(((start + after) % DAY, [level] * 8) for after, level in curve.items()))


def _stretch(points: Points, change: int) -> Points:
    """Move the points away from the middle of the schedule, or towards it (E8AutoPowerActivity.java:2028)."""
    if len(points) < 2:
        refuse("The schedule needs 2 time points or more.")
    # From here the end of a day at midnight is stored as 00:00, which sorts first. It is the end, and not the
    # start, when the light is still on before it and stays off after it.
    if points[0][0] == 0 and not any(points[0][1] + points[1][1]) and any(points[-1][1]):
        points = [*points[1:], (DAY, points[0][1])]
    times = [minute for minute, _ in points]
    middle = (times[0] + times[-1]) // 2
    half = abs(change) // 2
    before = [index for index, minute in enumerate(times) if minute < middle]
    after = [index for index, minute in enumerate(times) if minute > middle]
    if change > 0:
        sides = ((before, -1), (after[::-1], 1))
    else:
        sides = ((before[::-1], 1), (after, -1))
    for side, way in sides:
        neighbour = None if change > 0 else middle
        for index in side:
            minute = times[index] + way * half
            if neighbour is None:
                minute = min(max(minute, 0), DAY - 5)
            elif (minute - neighbour) * way >= 0:
                minute = neighbour - way * 10
            times[index] = neighbour = minute
    # With points close together the 10 minutes between them can need more room than there is.
    longer = change < 0 and times[-1] - times[0] > points[-1][0] - points[0][0]
    if longer or times != sorted(times) or times[0] < 0 or times[-1] > DAY:
        refuse("The time points do not fit in the new length. Choose another change.")
    return sorted((minute % DAY, levels) for minute, (_, levels) in zip(times, points))


def _set_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, AUTO)
    _no_cloud(attrs)
    return {"Tc": _tc(attrs, data), "auto": _encode(parse_points(data["points"], len(CHANNELS)))}


def _adjust_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, AUTO)
    _no_cloud(attrs)
    if len(data) != 1:
        refuse("Give exactly one of brightness, move or stretch.")
    kind, change = next(iter(data.items()))
    points = _points(attrs, wrap=kind != "stretch")
    if not points:
        refuse("The lamp has not reported a valid schedule. Set a schedule first.")
    if kind == "brightness":
        points = [
            (minute, [min(max(level + change, 0), 100) if level else 0 for level in levels])
            for minute, levels in points
        ]
    elif kind == "move":
        points = sorted(((minute + change) % DAY, levels) for minute, levels in points)
    else:
        before, points = points, _stretch(points, change)
        check_stretch(before, points, change)
    return {"auto": _encode(points)}


def _easy_setup(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, MANUAL, AUTO)
    if data["mode"] == "auto" or attrs["MODE"] == AUTO:
        _no_cloud(attrs)
    top = SPECIES[data["species"]]
    tc = _tc(attrs, data)
    if data["mode"] == "manual":
        return {"MODE": MANUAL, "Tc": tc, **dict.fromkeys(CHANNELS, top)}
    schedule = _day(data["sunrise"], data["sunset"], top * 4 // 5, top, 4)
    return {"MODE": AUTO, "Tc": tc, "auto": schedule}


def _set_cloud_pattern(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, AUTO)
    raw = _known(attrs, "energy_saving")
    if raw[0] not in (NO_PROGRAMME, CLOUD):
        refuse("Another auto programme is on. Turn it off first.")
    if ("region" in data) == ("sunrise" in data):
        refuse("Give either a region, or a sunrise and a sunset.")
    season = SEASONS.index(data["season"])
    if "region" in data:
        region = tuple(REGIONS).index(data["region"])
        sunrise, sunset = map(time.fromisoformat, REGIONS[data["region"]][season].split("-"))
        schedule = _day(sunrise, sunset, 50, 100, 8)
    else:
        region = CUSTOM_REGION
        schedule = _day(data["sunrise"], data["sunset"], 80, 100, 8)
    return {"energy_saving": _put(raw, {0: CLOUD, 1: region * 4 + season}), "auto": schedule}


# Other writes


def _power(attrs: Attrs, on: bool) -> Changes:
    if not on:
        return [{"MODE": OFF, "_demo_until": 0}, _stop_demo(attrs)] if _demo_blocks(attrs) else {"MODE": OFF}
    if attrs.get("MODE") in (MANUAL, AUTO, PHOTO):
        return {"MODE": attrs["MODE"]}
    last = attrs.get("_last_mode")
    return {"MODE": last if last in (MANUAL, AUTO) else MANUAL}


def _set_mode(attrs: Attrs, option: str) -> Changes:
    _ready(attrs)
    return {"MODE": MODES.index(_choice(("Manual", "Auto", "Photo mode"), option))}


def _set_tc(attrs: Attrs, value: float) -> Changes:
    _ready(attrs, MANUAL, AUTO)
    if attrs["MODE"] == AUTO:
        _no_cloud(attrs)
    return {"Tc": _number(value, 0, 9)}


def _levels(attrs: Attrs, **changed: int) -> dict[str, int]:
    levels = {name: _within(attrs.get(name), 100) for name in CHANNELS} | changed
    if None in levels.values():
        refuse("The lamp has not reported all channels yet. Try again later.")
    return levels


def _set_channel(channel: str) -> Callable[[Attrs, float], Changes]:
    def write(attrs: Attrs, value: float) -> Changes:
        _ready(attrs, MANUAL)
        return {"Tc": _tc(attrs), **_levels(attrs, **{channel: _number(value, 0, 100)})}

    return write


def _adjust_brightness(attrs: Attrs, data: dict[str, Any]) -> Changes:
    # The app sends channel_all. The lamp would then have levels that are not known here until the next poll.
    _ready(attrs, MANUAL)
    levels = {name: min(max(level + data["brightness"], 0), 100) for name, level in _levels(attrs).items()}
    return {"Tc": _tc(attrs), **levels}


def _shade(colour: Any, brightness: int | None) -> list[int]:
    return [round(part * (255 if brightness is None else brightness) / 255) for part in colour]


def _set_mood(attrs: Attrs, want: dict[str, Any]) -> Changes:
    _ready(attrs, MANUAL, AUTO)
    raw = _known(attrs, "RGB")
    effect, rgb, brightness = (want.get(name) for name in ("effect", "rgb", "brightness"))
    running = raw[0] or attrs.get("_mood", 4)
    if effect == EFFECT_OFF:
        effect, running, raw = None, 4, _put(raw, {0: 4})
    if not want["on"]:
        return {"RGB": _put(raw, {0: 0})}
    if effect == MICROPHONE:
        return {"RGB": _put(raw, {0: 2})}
    if effect is None and rgb is None and brightness is None:
        return {"RGB": _put(raw, {0: running})}

    if effect is not None:
        code, colour, choice = EFFECTS[_choice(EFFECTS, effect)]
        if choice:
            colour = _shade(rgb or colour, brightness)
    else:
        code = raw[1]
        coloured = code in COLOUR_EFFECTS and (running if rgb is None else raw[0]) == 1
        now = raw[7:10] if coloured else raw[34:37]
        if rgb is None:
            if not coloured and running != 4:
                refuse("This effect has no brightness. Choose a color first.")
            rgb = [part * 255 / max(now) for part in now] if any(now) else WHITE
        # Only a color given: the light keeps its brightness.
        colour = _shade(rgb, brightness or max(now) or None)
        if not coloured:
            return {"RGB": _put(raw, {0: 4, **dict(enumerate(colour, 34))})}
    # ColourDiscModeFragment.java:42 sends these ten bytes for an effect.
    return {"RGB": bytes((1, code, 0, 50, 100, 0, 1, *colour)) + raw[10:]}


def _set_moon(
    change: Callable[[Any], dict[int, int]], allowed: Callable[[Attrs], bool] = lambda attrs: True
) -> Callable[[Attrs, Any], Changes]:
    def write(attrs: Attrs, value: Any) -> Changes:
        _ready(attrs, AUTO)
        raw = _known(attrs, "moon")
        if not allowed(attrs):
            refuse("Turn the moon cycle on first, and wax and wane off for color and brightness.")
        return {"moon": _put(raw, change(value))}

    return write


def _check_programme(attrs: Attrs, new: bytes) -> Changes:
    """The lamp must never get a running programme with values the app cannot send."""
    if new[0] == CLOUD and new[1] > 19:
        refuse("The cloud pattern is not known. Use the action set_cloud_pattern first.")
    if new[0] == SAVING:
        if not 70 <= new[2] <= 95:
            refuse("Set the power saving ratio first.")
        if max(new[3], new[5]) > 23 or max(new[4], new[6]) > 59 or new[3:5] == new[5:7]:
            refuse("Set the power saving start and end first.")
        if len(_points(attrs) or ()) < 2:
            refuse("Power saving needs a schedule with 2 time points or more.")
    if new[0] == ACCLIMATION and not (5 <= new[7] <= 30 and 50 <= new[8] <= 90):
        refuse("Set the acclimation period and initial brightness first.")
    return {"energy_saving": new}


def _set_programme(attrs: Attrs, option: str) -> Changes:
    _ready(attrs, AUTO)
    raw = _known(attrs, "energy_saving")
    target = PROGRAMMES.index(_choice(PROGRAMMES, option))
    if target and raw[0] not in (NO_PROGRAMME, target):
        refuse("Another auto programme is on. Turn it off first.")
    return _check_programme(attrs, _put(raw, {0: target}))


def _set_programme_value(
    programme: int, change: Callable[[Any], dict[int, int]]
) -> Callable[[Attrs, Any], Changes]:
    def write(attrs: Attrs, value: Any) -> Changes:
        _ready(attrs, AUTO)
        raw = _known(attrs, "energy_saving")
        if raw[0] not in (NO_PROGRAMME, programme):
            refuse("Another auto programme is on. Turn it off first.")
        changes = change(value)
        new = _put(raw, changes)
        if changes.keys() & {3, 5} and new[3] == new[5]:
            refuse("Power saving must not start and end in the same hour.")
        return _check_programme(attrs, new)

    return write


def _saving_hour(index: int) -> Callable[[time], dict[int, int]]:
    def change(value: time) -> dict[int, int]:
        if value.minute or value.second:
            refuse("Give a full hour, for example 22:00.")
        return {index: value.hour, index + 1: 0}

    return change


def _stop_demo(attrs: Attrs) -> dict[str, Any]:
    return {"quick_display": _put(_raw(attrs, "quick_display") or bytes(3), {0: 0}), "_demo_until": 0}


def _set_demo(attrs: Attrs, option: str) -> Changes:
    if _choice(DEMO, option) == "Off":
        return _stop_demo(attrs)
    return _start_demo(attrs, {"loop": option == "Loop", "time": time(0)})


def _demo(state: int, hour: int, minute: int) -> dict[str, Any]:
    # A whole day takes 180 seconds. A loop has no end.
    seconds = (DAY - hour * 60 - minute) / 8
    until = dt_util.utcnow().timestamp() + seconds if state == 1 else 0
    return {"quick_display": bytes((state, hour, minute)), "_demo_until": until}


def _start_demo(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, AUTO, during_demo=True)
    if not _points(attrs):
        refuse("The demo needs a schedule, and the lamp has not reported one. Set a schedule first.")
    start = _demo(1, 0, 0)
    wanted = _demo(2 if data["loop"] else 1, data["time"].hour, data["time"].minute)
    # The app offers loop and position only while a demo runs.
    if _demo_blocks(attrs) or wanted["quick_display"] == start["quick_display"]:
        return wanted
    return [start, wanted]


def _preview_light(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _ready(attrs, AUTO)
    _no_cloud(attrs)
    # The chart of the app sends the channels the other way round, its two editors like this.
    return {"Tc": _tc(attrs, data), "display": bytes(data["values"])}


def _set_photo_light(attrs: Attrs, levels: list[int] | bytes) -> Changes:
    _ready(attrs, PHOTO)
    return {"photo_lighting": bytes(levels)}


def _choose_photo_light(attrs: Attrs, option: str) -> Changes:
    if option == CUSTOM:
        refuse("Use the action set_photo_light to set your own values.")
    return _set_photo_light(attrs, PHOTO_LIGHT[_choice(PHOTO_LIGHT, option)])


def _set_fan(attrs: Attrs, option: str) -> Changes:
    return {"BK9": _put(_known(attrs, "BK9"), {0: 2, 1: FAN.index(_choice(FAN, option))})}


def _clock(now: datetime) -> dict[str, Any]:
    return {
        "time": bytes((1, now.year % 100, now.month, now.day, now.hour, now.minute, now.second))
    }


def _setting(key: str, name: str, attribute: str, *modes: int, **more: Any) -> Switch:
    """A switch that is one attribute. Without modes it works always, also while the lamp is off."""

    def write(attrs: Attrs, on: bool) -> Changes:
        if modes:
            _ready(attrs, *modes)
        return {attribute: on}

    return Switch(
        key=key, name=name, entity_category=EntityCategory.CONFIG,
        read=lambda attrs: attrs.get(attribute), write=write, **more,
    )


def _info(attrs: Attrs) -> dict[str, str]:
    product = _within(attrs.get("product"), len(MODELS) - 1)
    info = {
        "serial_number": _text(attrs, "serial_number"),
        "sw_version": _text(attrs, "FW_Version"),
        "model": "" if product is None else MODELS[product],
    }
    return {key: text for key, text in info.items() if text}


def _remember(attrs: Attrs) -> dict[str, Any]:
    kept = {}
    if attrs.get("MODE") in (MANUAL, AUTO):
        kept["_last_mode"] = attrs["MODE"]
    raw = _raw(attrs, "RGB")
    if raw and raw[0] in (1, 2, 4):
        kept["_mood"] = raw[0]
    return kept


_CONFIG = EntityCategory.CONFIG
_DIAGNOSTIC = EntityCategory.DIAGNOSTIC

ENTITIES = (
    Select(
        key="mode", name="Mode", options=["Manual", "Auto", "Photo mode"],
        read=lambda attrs: None if attrs.get("MODE") == OFF else _mode(attrs), write=_set_mode,
    ),
    Sensor(key="mode", translation_key="mode", read=_mode),
    Number(
        key="color_temperature", name="Color temperature level", mode=NumberMode.SLIDER,
        native_min_value=0, native_max_value=9, native_step=1,
        read=lambda attrs: _within(attrs.get("Tc"), 9), write=_set_tc,
    ),
    *(
        Number(
            key=channel, name=colour, mode=NumberMode.SLIDER, native_unit_of_measurement=PERCENTAGE,
            native_min_value=0, native_max_value=100, native_step=1,
            read=lambda attrs, channel=channel: _within(attrs.get(channel), 100),
            write=_set_channel(channel),
        )
        for channel, colour in zip(CHANNELS, COLOURS)
    ),
    *(
        Sensor(
            key=channel, translation_key=channel, native_unit_of_measurement=PERCENTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            read=lambda attrs, index=index: _output(attrs, index),
        )
        for index, channel in enumerate(CHANNELS)
    ),
    Sensor(
        key="schedule", name="Schedule", entity_category=_DIAGNOSTIC,
        read=lambda attrs: None if (points := _points(attrs)) is None else len(points),
        extra=lambda attrs: {} if (points := _points(attrs)) is None else {"points": show_points(points)},
    ),
    _setting("auto_return", "Auto switch", "jump_btn", MANUAL),
    Light(
        key="mood_light", name="Mood light", rgb=True, effects=(EFFECT_OFF, *EFFECTS, MICROPHONE),
        exists=_has_mood_light, read=_show_mood, write=_set_mood,
    ),
    _setting("mood_light_auto", "Mood light auto on/off", "RGB_btn", exists=_has_mood_light),
    _setting("flip_up_off", "Flip up turn off", "angle_sensor"),
    _setting("key_sound", "Key sound", "BK1"),
    Select(
        key="fan_speed", name="Fan speed", options=list(FAN), entity_category=_CONFIG,
        read=_option(FAN, "BK9", 1), write=_set_fan,
    ),
    Switch(
        key="moon", name="Moon cycle", read=_flag("moon", 0),
        write=_set_moon(lambda on: {0: int(on)}),
    ),
    Switch(
        key="moon_phases", name="Wax and wane", entity_category=_CONFIG, usable=_moon_on,
        read=_flag("moon", 1), write=_set_moon(lambda on: {1: int(on)}, _moon_on),
    ),
    Select(
        key="moon_color", name="Moon light color", options=list(MOON_COLOURS), entity_category=_CONFIG,
        usable=_moon_fixed, read=_moon_colour,
        write=_set_moon(
            lambda option: dict(enumerate(MOON_COLOURS[_choice(MOON_COLOURS, option)], 2)), _moon_fixed
        ),
    ),
    Number(
        key="moon_brightness", name="Moon light brightness", entity_category=_CONFIG,
        native_min_value=1, native_max_value=5, native_step=1, usable=_moon_fixed,
        read=_byte("moon", 4, 1, 5), write=_set_moon(lambda value: {4: _number(value, 1, 5)}, _moon_fixed),
    ),
    Sensor(key="lunar_day", name="Lunar cycle day", entity_category=_DIAGNOSTIC, read=_lunar_day),
    Select(
        key="programme", name="Auto programme", options=list(PROGRAMMES),
        read=_option(PROGRAMMES, "energy_saving", 0), write=_set_programme, extra=_pattern,
    ),
    Number(
        key="power_saving_ratio", name="Power saving ratio", entity_category=_CONFIG,
        native_unit_of_measurement=PERCENTAGE, native_min_value=5, native_max_value=30, native_step=5,
        read=_saving_ratio,
        write=_set_programme_value(SAVING, lambda value: {2: 100 - _number(value, 5, 30, 5)}),
    ),
    Time(
        key="power_saving_start", name="Power saving start", entity_category=_CONFIG,
        read=_saving_time(3), write=_set_programme_value(SAVING, _saving_hour(3)),
    ),
    Time(
        key="power_saving_end", name="Power saving end", entity_category=_CONFIG,
        read=_saving_time(5), write=_set_programme_value(SAVING, _saving_hour(5)),
    ),
    Number(
        key="acclimation_days", name="Acclimation period", entity_category=_CONFIG,
        native_unit_of_measurement=UnitOfTime.DAYS,
        native_min_value=5, native_max_value=30, native_step=1, read=_byte("energy_saving", 7, 5, 30),
        write=_set_programme_value(ACCLIMATION, lambda value: {7: _number(value, 5, 30)}),
    ),
    Number(
        key="acclimation_brightness", name="Acclimation initial brightness", entity_category=_CONFIG,
        native_unit_of_measurement=PERCENTAGE, native_min_value=50, native_max_value=90, native_step=5,
        read=_byte("energy_saving", 8, 50, 90),
        write=_set_programme_value(ACCLIMATION, lambda value: {8: _number(value, 50, 90, 5)}),
    ),
    Sensor(
        key="acclimation_days_left", name="Acclimation days left", entity_category=_DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTime.DAYS, read=_days_left,
    ),
    Sensor(
        key="acclimation_level", name="Acclimation brightness", entity_category=_DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE, read=_acclimation_now,
    ),
    Select(
        key="demo", name="Schedule demo", options=list(DEMO),
        read=_option(DEMO, "quick_display", 0), write=_set_demo,
    ),
    Select(
        key="photo_lighting", name="Photo lighting", options=[*PHOTO_LIGHT, CUSTOM],
        read=_photo_light, write=_choose_photo_light,
    ),
    _setting("photo_auto_return", "Photo mode auto switch", "BK2", PHOTO),
    Button(
        key="identify", name="Identify", entity_category=_CONFIG, device_class=ButtonDeviceClass.IDENTIFY,
        write=lambda attrs, _: {"identification": True},
    ),
    Button(
        key="sync_time", name="Sync time", entity_category=_CONFIG,
        write=lambda attrs, _: _clock(dt_util.now()),
    ),
)

_LEVEL = vol.All(vol.Coerce(int), vol.Range(min=0, max=100))
_CHANGE = vol.All(vol.Coerce(int), vol.Range(min=-100, max=100))
_SHIFT = vol.All(vol.Coerce(int), vol.Range(min=1 - DAY, max=DAY - 1))
_TC = vol.All(vol.Coerce(int), vol.Range(min=0, max=9))
_VALUES = vol.Schema({vol.Required("values"): vol.All(cv.ensure_list, [_LEVEL], vol.Length(min=8, max=8))})

ACTIONS = {
    "set_schedule": Action(
        schema=vol.Schema({
            vol.Required("points"): POINTS_SCHEMA,
            vol.Optional("color_temperature"): _TC,
        }),
        build=_set_schedule,
    ),
    "easy_setup": Action(
        schema=vol.Schema({
            vol.Required("mode"): vol.In(("manual", "auto")),
            vol.Required("species"): vol.In(tuple(SPECIES)),
            vol.Optional("color_temperature"): _TC,
            vol.Optional("sunrise", default=time(6)): cv.time,
            vol.Optional("sunset", default=time(18)): cv.time,
        }),
        build=_easy_setup,
    ),
    "adjust_schedule": Action(
        schema=vol.Schema({
            vol.Optional("brightness"): _CHANGE,
            vol.Optional("move"): _SHIFT,
            vol.Optional("stretch"): _SHIFT,
        }),
        build=_adjust_schedule,
    ),
    "adjust_brightness": Action(
        schema=vol.Schema({vol.Required("brightness"): _CHANGE}), build=_adjust_brightness
    ),
    "set_cloud_pattern": Action(
        schema=vol.Schema({
            vol.Required("season"): vol.In(SEASONS),
            vol.Optional("region"): vol.In(tuple(REGIONS)),
            vol.Inclusive("sunrise", "day"): cv.time,
            vol.Inclusive("sunset", "day"): cv.time,
        }),
        build=_set_cloud_pattern,
    ),
    "set_photo_light": Action(
        schema=_VALUES, build=lambda attrs, data: _set_photo_light(attrs, data["values"])
    ),
    "preview_light": Action(schema=_VALUES, build=_preview_light),
    "start_demo": Action(
        schema=vol.Schema({
            vol.Optional("loop", default=False): cv.boolean,
            vol.Optional("time", default=time(0)): cv.time,
        }),
        build=_start_demo,
    ),
}

PRODUCT = Product(
    entities=ENTITIES,
    actions=ACTIONS,
    blobs=BLOBS,
    bools=frozenset({"jump_btn", "RGB_btn", "angle_sensor", "identification", "BK1", "BK2"}),
    enums={
        "MODE": (
            "manual", "auto", "shutDown", "photograph", "clouds", "night", "boot", "bk1", "bk2", "bk3",
        )
    },
    is_on=lambda attrs: None if attrs.get("MODE") is None else attrs["MODE"] != OFF,
    power=_power,
    info=_info,
    clock=_clock,
    remember=_remember,
)

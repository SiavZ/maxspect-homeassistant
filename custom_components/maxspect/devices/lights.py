"""Schedule points, shared by the three lights."""

from __future__ import annotations

from bisect import bisect_right
from itertools import pairwise

import voluptuous as vol

from homeassistant.helpers import config_validation as cv

from .base import refuse

type Points = list[tuple[int, list[int]]]  # (minute of the day, one level per channel), sorted by minute

MAX_POINTS = 12
_DAY = 24 * 60
_LEVEL = vol.All(vol.Coerce(float), vol.Range(min=0, max=100), vol.Coerce(int))

# How many points and values fit depends on the lamp: parse_points checks that.
POINTS_SCHEMA = vol.All(
    cv.ensure_list,
    [
        {
            vol.Required("time"): cv.time,
            vol.Exclusive("values", "levels"): vol.All(cv.ensure_list, [_LEVEL]),
            vol.Exclusive("level", "levels"): _LEVEL,
        }
    ],
)


def parse_points(raw: list[dict], channels: int) -> Points:
    """Points a user typed: sorted.

    Refuses 0 or more than 12, equal times, bad times, levels outside 0-100, a wrong number of values.
    Each item has "time" ("HH:MM" or datetime.time) and either "values" or "level".
    """
    try:
        items = POINTS_SCHEMA(raw)
    except vol.Invalid as err:
        refuse(f"The time points are not valid: {err}")
    if not 1 <= len(items) <= MAX_POINTS:
        refuse(f"Give 1 to {MAX_POINTS} time points.")
    points: Points = []
    for item in items:
        time = item["time"]
        if "level" in item:
            values = [item["level"]] * channels
        else:
            values = item.get("values", [])
        if len(values) != channels:
            refuse(f"Give {channels} values, or one level, for the time point {time:%H:%M}.")
        points.append((time.hour * 60 + time.minute, values))
    if len({minute for minute, _ in points}) != len(points):
        refuse("Two time points have the same time. Give each one its own time.")
    return sorted(points)


def show_points(points: Points) -> list[dict]:
    """The same form as the set_schedule action: [{"time": "HH:MM", "values": [...]}]."""
    return [
        {"time": f"{minute // 60:02d}:{minute % 60:02d}", "values": list(values)}
        for minute, values in points
    ]


def _night(points: Points) -> int:
    """Minutes of the longest time without light, also over midnight."""
    points = sorted(points)
    two_days = points + [(minute + _DAY, levels) for minute, levels in points]
    longest = night = 0
    for (start, old), (end, new) in pairwise(two_days):
        night = 0 if any(old + new) else night + end - start
        longest = max(longest, night)
    return min(longest, _DAY)


def check_stretch(before: Points, after: Points, change: int) -> None:
    """The app stretches from the first to the last point: light over midnight gets longer from a shorter day."""
    if (_night(after) - _night(before)) * change > 0:
        refuse(
            "With this schedule the change would do the opposite, for example because it has light at midnight. "
            "Set a new schedule instead."
        )


def level_at(points: Points, minute: int) -> list[int] | None:
    """Straight line between two points, over midnight from the last to the first, cut to whole numbers.

    None without points.
    """
    if not points:
        return None
    after = bisect_right([start for start, _ in points], minute)
    start, old = points[after - 1]
    end, new = points[after % len(points)]
    length = (end - start) % _DAY or _DAY
    passed = (minute - start) % _DAY
    return [(a * (length - passed) + b * passed) // length for a, b in zip(old, new)]

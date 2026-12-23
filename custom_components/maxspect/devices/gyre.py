"""The Gyre pump controller for two XF330CE / XF350CE pumps.

Only what is new: the power switch, the feeding buttons and the sensors keep their own classes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import voluptuous as vol

from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from ..api import protection
from ..const import MODE_EXIT_FEED, MODE_FEED, MODE_OFF, MODE_ON, MODE_PROGRAMMING, MODE_WATER_FLOW
from ..gyre_program import LINKS, PATTERNS, decode_program, encode_program
from .base import Action, Attrs, Button, Changes, Number, Product, Select, refuse

RUN_MODES = {MODE_WATER_FLOW: "Water movement", MODE_PROGRAMMING: "User program"}
_MODELS = ("XF330CE", "XF350CE")
# Seconds for the pump to end a feeding by itself before it is told to.
_FEEDING_GRACE = 15
# Seconds after which an end that was missed is dropped: the pump may be in a feeding started elsewhere.
_FEEDING_MISSED = 600
# Seconds after the start in which another mode can still be a report from before it: the cloud can be slow.
_FEEDING_START = 30
_CODES = {name: code for code, name in PATTERNS.items()}

# The built-in schedules of the app, which has no names for them (ParseCoolDataUtil.java:577-1018).
_PRESETS = (
    "54080000000101050606010501020004010506010502080001010606060106030a00040108060108"
    "040c0003010854540006818106010800060512000401080601080614000101060606010607160004"
    "0106060106",
    "54080000000101060606010601020004010606010602080001010706060107030a00040108060108"
    "040c0003010a54540006818106010a00060512000401080601080614000101070606010707160004"
    "0106060106",
    "3b060000000401050601050108000101054a060105020a0001010706060107030c00040108060108"
    "041400010107060601070516000101054a060105",
    "45040000000301034a4a00034a4a06010300030106000301054a4a00054a4a0601050005020a0003"
    "010854540008545406010800080312000301054a4a00054a4a0601050005",
    "2604000000040103060103010600040105060105020a000101084a060108031200040105060105",
)

# Names of the action fields that differ from decode_program.
_FIELDS = {"speed": "signed_power_percent", "min_speed": "alternate_power_percent"}


def _check_ready(attrs: Attrs) -> None:
    """While the pump is off or feeding the app lets the user do nothing else."""
    if text := protection(attrs.get("Mode"), {}):
        refuse(text)


def set_mode(attrs: Attrs, mode: int) -> Changes:
    """The power switch and the feeding buttons.

    The sending code asks the pump, which may not know yet about an off or a feeding sent a moment ago.
    Without a known mode only that code decides, but a feeding known from before counts here.
    """
    changes: dict[str, Any] = {"Mode": mode}
    now = dt_util.utcnow().timestamp()
    until = attrs.get("_feeding_until", 0)
    known = attrs.get("Mode", MODE_FEED if until > now else None)
    if known is not None and (text := protection(known, changes)):
        refuse(text)
    if mode == MODE_FEED:
        changes["_feeding_until"] = now + attrs["Time_Feed"] * 60 + _FEEDING_GRACE
        changes["_feeding_minutes"] = attrs["Time_Feed"]
        changes["_countdown_before"] = attrs.get("Countdown_Feed", b"").hex()
    elif until:
        changes["_feeding_until"] = 0
    return changes


def _end_feeding(attrs: Attrs) -> Changes | None:
    # Not due: this timer belongs to an earlier feeding, and a feeding takes 5 minutes or more.
    now = dt_util.utcnow().timestamp()
    if not 0 < attrs.get("_feeding_until", 0) < now + 60 or attrs.get("Mode") != MODE_FEED:
        return None
    # A countdown that was not used yet is newer than the plan. Each one counts once: it may be the last.
    if (left := _time_left(attrs)) > 60 and attrs["Countdown_Feed"].hex() != attrs.get("_countdown_before"):
        return _follow_countdown(attrs, left)
    return {"Mode": MODE_EXIT_FEED, "_feeding_until": 0}


def _time_left(attrs: Attrs) -> int:
    """Seconds on the pump's countdown, 0 when it has none that can be right."""
    hours, minutes, seconds = attrs.get("Countdown_Feed") or bytes(3)
    left = hours * 3600 + minutes * 60 + seconds
    return left if minutes < 60 and seconds < 60 and left <= 7200 else 0


def _follow_countdown(attrs: Attrs, left: int) -> dict[str, Any]:
    return {
        "_feeding_until": dt_util.utcnow().timestamp() + left + _FEEDING_GRACE,
        "_feeding_minutes": 0,
        "_countdown_before": attrs["Countdown_Feed"].hex(),
    }


def _plan_feeding_end(
    attrs: Attrs, sent: dict[str, Any]
) -> tuple[float, Callable[[Attrs], Changes | None]] | None:
    """The app ends a feeding itself when its countdown is over (CoolFeedCountDownDialog.java:80-87)."""
    if until := attrs.get("_feeding_until"):
        return max(until - dt_util.utcnow().timestamp(), 0), _end_feeding
    return None


def _remember(attrs: Attrs) -> dict[str, Any]:
    """The feeding started here is over when the pump reports another mode.

    Like the app, the end follows the first countdown the pump reports, until then its feeding duration.
    """
    until, now = attrs.get("_feeding_until"), dt_util.utcnow().timestamp()
    if not until:
        return {}
    minutes = attrs.get("_feeding_minutes")
    starting = minutes and now < until - _FEEDING_GRACE - minutes * 60 + _FEEDING_START
    if attrs.get("Mode", MODE_FEED) != MODE_FEED and not starting or now > until + _FEEDING_MISSED:
        return {"_feeding_until": 0}
    if not minutes:
        return {}
    if left := _time_left(attrs):
        countdown, before = attrs["Countdown_Feed"].hex(), attrs.get("_countdown_before")
        if not before:
            return {"_countdown_before": countdown}  # can be left over from an earlier feeding
        if countdown != before:
            return _follow_countdown(attrs, left)
    if (reported := attrs.get("Time_Feed", minutes)) != minutes:
        return {"_feeding_until": until + (reported - minutes) * 60, "_feeding_minutes": reported}
    return {}


def _check_editable(attrs: Attrs) -> None:
    _check_ready(attrs)
    if attrs["Mode"] not in RUN_MODES:
        refuse("The pump is between two modes. Choose a run mode first.")


def _new_pump(pattern: int, a_pattern: int) -> dict[str, Any]:
    """The app's settings for a newly chosen pattern (ChangePumpModeDialog.java:560-603)."""
    pump: dict[str, Any] = {"pattern_code": pattern, "signed_power_percent": 50}
    if pattern in (1, 2):
        pump["pulse_time"] = 4
    if pattern == 3:
        pump.update(ramp_up=10, ramp_down=10, hold_high=4, hold_low=4)
    if pattern == 3 or (pattern not in LINKS and a_pattern == 3):
        pump["alternate_power_percent"] = -50
    return pump


def _encode(entries: list[dict], *, scheduled: bool) -> bytes:
    try:
        return encode_program(entries, scheduled=scheduled)
    except ValueError as err:
        refuse(str(err))


def _read_flow(attrs: Attrs, channel: str, field: str) -> Any:
    entries = decode_program(attrs.get("Manual"), scheduled=False)
    return entries[0][channel][field] if entries else None


def _changed_flow(attrs: Attrs, change: Callable[[dict], None]) -> Changes:
    """The whole Manual value with one part changed. The run mode stays."""
    _check_editable(attrs)
    entries = decode_program(attrs.get("Manual"), scheduled=False)
    if not entries:
        refuse("The pump has not reported its water movement settings yet. Refresh the settings first.")
    change(entries[0])
    return {"Manual": _encode(entries, scheduled=False)}


def _pattern(channel: str) -> Select:
    def write(attrs: Attrs, option: str) -> Changes:
        def change(entry: dict) -> None:
            code = _CODES[option]
            if code == entry[channel]["pattern_code"]:
                return
            if channel == "a":
                entry["a"] = _new_pump(code, code)
                if entry["b"]["pattern_code"] not in LINKS:
                    entry["b"] = _new_pump(0, code)
            else:
                entry["b"] = _new_pump(code, entry["a"]["pattern_code"])

        return _changed_flow(attrs, change)

    return Select(
        key=f"pump_{channel}_pattern",
        name=f"Pump {channel.upper()} wave pattern",
        options=[name for code, name in PATTERNS.items() if channel == "b" or code in LINKS],
        read=lambda attrs: _read_flow(attrs, channel, "pattern"),
        write=write,
    )


def _speed(channel: str) -> Number:
    def write(attrs: Attrs, value: float) -> Changes:
        return _changed_flow(
            attrs, lambda entry: entry[channel].update(signed_power_percent=value)
        )

    return Number(
        key=f"pump_{channel}_speed",
        name=f"Pump {channel.upper()} speed",
        native_min_value=-100,
        native_max_value=100,
        native_step=10,
        native_unit_of_measurement=PERCENTAGE,
        read=lambda attrs: _read_flow(attrs, channel, "signed_power_percent"),
        write=write,
    )


def _model(channel: str) -> Select:
    name = f"Model_{channel.upper()}"

    def write(attrs: Attrs, option: str) -> Changes:
        _check_ready(attrs)
        if "Model_A" not in attrs or "Model_B" not in attrs:
            refuse("The pump has not reported both pump models yet. Refresh the settings first.")
        return {
            "Model_A": attrs["Model_A"], "Model_B": attrs["Model_B"], name: _MODELS.index(option),
        }

    return Select(
        key=f"pump_{channel}_model",
        name=f"Pump {channel.upper()} model",
        entity_category=EntityCategory.CONFIG,
        options=list(_MODELS),
        read=lambda attrs: _MODELS[attrs[name]] if name in attrs else None,
        write=write,
    )


def _write_run_mode(attrs: Attrs, option: str) -> Changes:
    _check_ready(attrs)
    return {"Mode": next(mode for mode, name in RUN_MODES.items() if name == option)}


def _write_feeding_duration(attrs: Attrs, value: float) -> Changes:
    _check_ready(attrs)
    if value not in range(5, 121, 5):
        refuse("The feeding duration must be 5 to 120 minutes in steps of 5.")
    return {"Time_Feed": int(value)}


def _clock() -> dict[str, bytes]:
    now = dt_util.now()
    return {"Time": bytes([0, now.year % 100, now.month, now.day, now.hour, now.minute, now.second])}


def _button(key: str, name: str, changes: Callable[[], dict[str, Any]], **options: Any) -> Button:
    def write(attrs: Attrs, value: None) -> Changes:
        _check_ready(attrs)
        return changes()

    return Button(key=key, name=name, entity_category=EntityCategory.CONFIG, write=write, **options)


def _typed_pump(typed: dict[str, Any], a_pattern: int | None = None) -> dict[str, Any]:
    """One pump of an action. What the user left out gets the app's settings for a new pattern."""
    code = _CODES[typed["pattern"]]
    pump = _new_pump(code, code if a_pattern is None else a_pattern)
    for name, value in typed.items():
        if name == "pattern":
            continue
        field = _FIELDS.get(name, name)
        if field not in pump:
            refuse(f"{typed['pattern']} does not use {name} here. Leave it out.")
        pump[field] = value
    return pump


def _typed_pumps(typed: dict[str, Any]) -> dict[str, Any]:
    pump_a = _typed_pump(typed["pump_a"])
    return {"a": pump_a, "b": _typed_pump(typed["pump_b"], pump_a["pattern_code"])}


def _set_flow(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _check_editable(attrs)
    flow = {"Manual": _encode([_typed_pumps(data)], scheduled=False)}
    return [{"Mode": MODE_WATER_FLOW}, flow] if data["activate"] else [flow]


def _set_schedule(attrs: Attrs, data: dict[str, Any]) -> Changes:
    _check_editable(attrs)
    if ("points" in data) == ("preset" in data):
        refuse("Give either points or a preset.")
    if "preset" in data:
        entries = decode_program(_PRESETS[data["preset"] - 1], scheduled=True)
    else:
        entries = [
            {"minute": point["time"].hour * 60 + point["time"].minute, **_typed_pumps(point)}
            for point in data["points"]
        ]
        entries.sort(key=lambda entry: entry["minute"])
    # The app numbers from 1 when it saves; only its untouched presets start at 0.
    for number, entry in enumerate(entries, 1):
        entry["number"] = number
    changes: list[dict[str, Any]] = [{"Auto": _encode(entries, scheduled=True)}]
    if data["activate"]:
        changes.insert(0, {"Mode": MODE_PROGRAMMING})
    if data["sync_clock"]:
        changes.insert(0, _clock())
    return changes


def _power(attrs: Attrs, on: bool) -> Changes:
    if on and attrs.get("Mode") != MODE_OFF:
        _check_ready(attrs)
    return {"Mode": MODE_ON if on else MODE_OFF}


# Times are in seconds. Which fields and values fit depends on the pattern: the encoder checks that.
_PUMP_SCHEMA = {
    vol.Required("pattern"): vol.In(list(_CODES)),
    vol.Required("speed"): vol.Coerce(float),
    **{
        vol.Optional(name): vol.Coerce(float)
        for name in ("min_speed", "pulse_time", "ramp_up", "ramp_down", "hold_high", "hold_low")
    },
}
_PUMPS_SCHEMA = {vol.Required("pump_a"): _PUMP_SCHEMA, vol.Required("pump_b"): _PUMP_SCHEMA}

PRODUCT = Product(
    entities=(
        Select(
            key="run_mode",
            name="Run mode",
            options=list(RUN_MODES.values()),
            read=lambda attrs: RUN_MODES.get(attrs.get("Mode")),
            write=_write_run_mode,
        ),
        _pattern("a"),
        _pattern("b"),
        _speed("a"),
        _speed("b"),
        Number(
            key="feeding_duration",
            name="Feeding duration",
            entity_category=EntityCategory.CONFIG,
            native_min_value=5,
            native_max_value=120,
            native_step=5,
            native_unit_of_measurement=UnitOfTime.MINUTES,
            read=lambda attrs: attrs.get("Time_Feed"),
            write=_write_feeding_duration,
        ),
        _model("a"),
        _model("b"),
        _button("reset_cleaning_reminder", "Reset cleaning reminder", lambda: {"Wash": 90}),
        _button("sync_clock", "Sync pump clock", _clock),
        _button(
            "factory_reset", "Factory reset", lambda: {"Factory_Settings": 1},
            entity_registry_enabled_default=False,
        ),
    ),
    actions={
        "set_gyre_flow": Action(
            schema=vol.Schema(
                {**_PUMPS_SCHEMA, vol.Optional("activate", default=True): cv.boolean}
            ),
            build=_set_flow,
        ),
        "set_gyre_schedule": Action(
            schema=vol.Schema(
                {
                    vol.Optional("points"): vol.All(
                        cv.ensure_list, [{vol.Required("time"): cv.time, **_PUMPS_SCHEMA}]
                    ),
                    vol.Optional("preset"): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=len(_PRESETS))
                    ),
                    vol.Optional("activate", default=True): cv.boolean,
                    vol.Optional("sync_clock", default=True): cv.boolean,
                }
            ),
            build=_set_schedule,
        ),
    },
    blobs={"Time": 7, "Manual": 62, "Auto": 781, "Countdown_Feed": 3},
    is_on=lambda attrs: None if "Mode" not in attrs else attrs["Mode"] != MODE_OFF,
    power=_power,
    remember=_remember,
    follow_up=_plan_feeding_end,
    # The reset and the clock are presses. The mode counts only when the pump reports it.
    momentary=frozenset({"Factory_Settings", "Time", "Mode"}),
)

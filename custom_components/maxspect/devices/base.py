"""Building blocks: one description per entity, one Product per device type."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, NoReturn

import voluptuous as vol

from homeassistant.components.binary_sensor import BinarySensorEntityDescription
from homeassistant.components.button import ButtonEntityDescription
from homeassistant.components.light import LightEntityDescription
from homeassistant.components.number import NumberEntityDescription
from homeassistant.components.select import SelectEntityDescription
from homeassistant.components.sensor import SensorEntityDescription
from homeassistant.components.switch import SwitchEntityDescription
from homeassistant.components.time import TimeEntityDescription
from homeassistant.exceptions import ServiceValidationError

# Decoded values by attribute name. A missing key means: not known.
type Attrs = Mapping[str, Any]
# What to send. A list means several calls, in that order.
type Changes = dict[str, Any] | list[dict[str, Any]]


def refuse(message: str) -> NoReturn:
    """Stop a write and show the user why."""
    raise ServiceValidationError(message)


def _unknown(attrs: Attrs) -> None:
    return None


def _always(attrs: Attrs) -> bool:
    return True


@dataclass(frozen=True, kw_only=True)
class Described:
    """What every entity of a product has."""

    # Current value for Home Assistant, None when not known.
    read: Callable[[Attrs], Any] = _unknown
    # The values to send for a user action. Calls refuse() when it is not allowed.
    write: Callable[[Attrs, Any], Changes] | None = None
    # False: the entity is unavailable, because the app hides it now.
    usable: Callable[[Attrs], bool] = _always
    # False: the model or firmware does not have this part, so the entity is not created. If that is reported
    # only later, the entity becomes unavailable.
    exists: Callable[[Attrs], bool] = _always
    # Extra state attributes.
    extra: Callable[[Attrs], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class Switch(Described, SwitchEntityDescription):
    """read: bool. write gets a bool."""


@dataclass(frozen=True, kw_only=True)
class Number(Described, NumberEntityDescription):
    """read: number. write gets a float. Set native_min_value, native_max_value, native_step."""


@dataclass(frozen=True, kw_only=True)
class Select(Described, SelectEntityDescription):
    """read: one of options. write gets the option text."""


@dataclass(frozen=True, kw_only=True)
class Button(Described, ButtonEntityDescription):
    """write gets None."""


@dataclass(frozen=True, kw_only=True)
class Time(Described, TimeEntityDescription):
    """read: datetime.time. write gets a datetime.time."""


@dataclass(frozen=True, kw_only=True)
class Light(Described, LightEntityDescription):
    """read: {"on": bool, "rgb": (r, g, b), "brightness": 0-255, "effect": str | None}; leave out what does not apply.

    write gets {"on": bool} plus "rgb", "brightness", "effect" when the user gave them.
    """

    rgb: bool = False
    effects: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Sensor(Described, SensorEntityDescription):
    """read: the state."""


@dataclass(frozen=True, kw_only=True)
class BinarySensor(Described, BinarySensorEntityDescription):
    """read: bool."""


@dataclass(frozen=True, kw_only=True)
class Action:
    """One service, called on the power switch of the device."""

    schema: vol.Schema
    build: Callable[[Attrs, dict[str, Any]], Changes]


@dataclass(frozen=True, kw_only=True)
class Product:
    """Everything Home Assistant needs to know about one device type."""

    entities: tuple[Described, ...]
    actions: Mapping[str, Action] = field(default_factory=dict)

    # How the cloud carries values. Everything not listed is a whole number, or text.
    blobs: Mapping[str, int] = field(default_factory=dict)  # name: length in bytes
    bools: frozenset[str] = frozenset()
    floats: frozenset[str] = frozenset()
    enums: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # name: values in order
    texts: frozenset[str] = frozenset()

    is_on: Callable[[Attrs], bool | None]
    power: Callable[[Attrs, bool], Changes]

    # Keys for the device page: serial_number, sw_version, model.
    info: Callable[[Attrs], dict[str, str]] = lambda attrs: {}
    # The write that sets the device clock. None: no automatic sync.
    clock: Callable[[datetime], dict[str, Any]] | None = None
    # Values to keep across restarts, for example the last light mode. Keys start with "_".
    remember: Callable[[Attrs], dict[str, Any]] = lambda attrs: {}
    # Names whose value is a press, not a setting: sent, but neither held nor shown.
    momentary: frozenset[str] = frozenset()
    # Asked after each poll: a request the device needs before it reports something. attrs["_held"] names the
    # values that were sent a moment ago and not reported yet. attrs has "_polling_off" when it is never asked,
    # because the user turned polling off, and "_reported": the names in this very answer of the cloud.
    # "_refused_for": seconds since the first failed request in a row. A timeout leaves delivery unknown.
    # "_same_for": for how many seconds the polls have found the same value, by name.
    # Without "_online" nothing can be sent, but a value with "_" can be kept.
    poll: Callable[[Attrs], Changes | None] = lambda attrs: None
    # Asked after each accepted write: (seconds, function that builds the later write, or None to skip).
    follow_up: Callable[
        [Attrs, dict[str, Any]], tuple[float, Callable[[Attrs], Changes | None]] | None
    ] = lambda attrs, sent: None

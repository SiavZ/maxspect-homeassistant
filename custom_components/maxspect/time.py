"""Time platform for Maxspect integration."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MaxspectConfigEntry
from .devices.base import Time
from .entity import DescribedEntity, described_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MaxspectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(described_entities(entry.runtime_data, Time, DescribedTime))


class DescribedTime(DescribedEntity, TimeEntity):
    """A time of day of a product."""

    @property
    def native_value(self) -> time | None:
        return self._read()

    async def async_set_value(self, value: time) -> None:
        await self._async_write(value)

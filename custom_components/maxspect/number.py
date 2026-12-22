"""Number platform for Maxspect integration."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MaxspectConfigEntry
from .devices.base import Number
from .entity import DescribedEntity, described_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MaxspectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(described_entities(entry.runtime_data, Number, DescribedNumber))


class DescribedNumber(DescribedEntity, NumberEntity):
    """A number of a product."""

    @property
    def native_value(self) -> float | None:
        return self._read()

    async def async_set_native_value(self, value: float) -> None:
        await self._async_write(value)

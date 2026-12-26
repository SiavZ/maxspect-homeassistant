"""Select platform for Maxspect integration."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MaxspectConfigEntry
from .devices.base import Select
from .entity import DescribedEntity, described_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MaxspectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(described_entities(entry.runtime_data, Select, DescribedSelect))


class DescribedSelect(DescribedEntity, SelectEntity):
    """A select of a product."""

    @property
    def current_option(self) -> str | None:
        return self._read()

    async def async_select_option(self, option: str) -> None:
        await self._async_write(option)

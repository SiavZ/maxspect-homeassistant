"""Light platform for Maxspect integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MaxspectConfigEntry
from .coordinator import MaxspectCoordinator
from .devices.base import Light
from .entity import DescribedEntity, described_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MaxspectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities(described_entities(entry.runtime_data, Light, DescribedLight))


class DescribedLight(DescribedEntity, LightEntity):
    """A light of a product."""

    def __init__(self, coordinator: MaxspectCoordinator, description: Light) -> None:
        super().__init__(coordinator, description)
        self._attr_supported_color_modes = {ColorMode.RGB if description.rgb else ColorMode.ONOFF}
        if description.effects:
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = list(description.effects)

    def _part(self, name: str) -> Any:
        return (self._read() or {}).get(name)

    @property
    def color_mode(self) -> ColorMode:
        # An effect without a color: a scene restores it only when the mode does not promise one.
        if self.effect and self.rgb_color is None:
            return ColorMode.ONOFF
        return next(iter(self.supported_color_modes))

    @property
    def is_on(self) -> bool | None:
        return self._part("on")

    @property
    def brightness(self) -> int | None:
        return self._part("brightness")

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        return self._part("rgb")

    @property
    def effect(self) -> str | None:
        return self._part("effect")

    async def async_turn_on(self, **kwargs: Any) -> None:
        names = {ATTR_RGB_COLOR: "rgb", ATTR_BRIGHTNESS: "brightness", ATTR_EFFECT: "effect"}
        given = {names[key]: value for key, value in kwargs.items() if key in names}
        await self._async_write({"on": True, **given})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_turn_off({"on": False})

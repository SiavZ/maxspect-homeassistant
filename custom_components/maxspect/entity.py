"""Base entities for Maxspect integration."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo, CONNECTION_NETWORK_MAC, format_mac
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_CLOUD_DEVICE_NAME,
    CONF_CLOUD_MAC,
    CONF_CLOUD_PRODUCT_KEY,
    DOMAIN,
    PRODUCT_KEY_TO_MODEL_NAME,
)
from .coordinator import MaxspectCoordinator
from .devices.base import Attrs, Changes, Described, refuse
from .gyre_program import decode_serial_number


class MaxspectEntity(CoordinatorEntity[MaxspectCoordinator]):
    """Base class for Gizwits-based Maxspect entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MaxspectCoordinator) -> None:
        super().__init__(coordinator)
        host = coordinator.client.host
        device_id = coordinator.config_entry.unique_id or host
        pk = coordinator.config_entry.data.get(CONF_CLOUD_PRODUCT_KEY, "")
        model = PRODUCT_KEY_TO_MODEL_NAME.get(pk, "Maxspect device")
        options = coordinator.config_entry.options
        if pk == "cd01d1f3ab2647ea9da51e045cf53d61" and options.get("model_a") == options.get("model_b"):
            model = {0: "Gyre XF330CE", 1: "Gyre XF350CE"}.get(options.get("model_a"), model)
        cloud_name = coordinator.config_entry.data.get(CONF_CLOUD_DEVICE_NAME, "")
        device_name = f"Maxspect {cloud_name or host or device_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device_name,
            manufacturer="Maxspect",
            model=model,
        )
        self._attr_device_info.update(coordinator.product.info(coordinator.attrs))
        serial = decode_serial_number(coordinator.client.state.generic_attrs.get("Serial_Number"))
        if serial:
            self._attr_device_info["serial_number"] = serial
        mac = options.get("device_mac") or coordinator.config_entry.data.get(CONF_CLOUD_MAC, "")
        if re.fullmatch(r"[0-9a-fA-F]{12}", mac.replace(":", "")):
            self._attr_device_info["connections"] = {(CONNECTION_NETWORK_MAC, format_mac(mac))}
        if version := options.get("firmware_version"):
            self._attr_device_info["sw_version"] = version

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.online


class DescribedEntity(MaxspectEntity):
    """One entity of a Product. The subclass maps `read` and `write` to its platform."""

    entity_description: Described

    def __init__(self, coordinator: MaxspectCoordinator, description: Described) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        base = coordinator.config_entry.unique_id or coordinator.client.host
        self._attr_unique_id = f"{base}_{description.key}"

    @property
    def available(self) -> bool:
        description, attrs = self.entity_description, self.coordinator.attrs
        return super().available and description.exists(attrs) and description.usable(attrs)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        extra = self.entity_description.extra
        return extra(self.coordinator.attrs) if extra else None

    def _read(self) -> Any:
        return self.entity_description.read(self.coordinator.attrs)

    async def _async_write(self, value: Any) -> None:
        def build(attrs: Attrs) -> Changes:
            if not self.entity_description.exists(attrs):
                refuse("This model or firmware does not have it.")
            return self.entity_description.write(attrs, value)

        await self.coordinator.async_write(build)

    async def _async_turn_off(self, value: Any) -> None:
        """For switches and lights. What is off already, or part of a device that is off, is no error."""
        try:
            await self._async_write(value)
        except ServiceValidationError:
            if self.is_on is not False and self.coordinator.product.is_on(self.coordinator.attrs) is not False:
                raise


def described_entities(
    coordinator: Any, kind: type[Described], entity_class: type[DescribedEntity]
) -> list[DescribedEntity]:
    """The entities of one kind that this device has. An ICV6 hub has none."""
    if not isinstance(coordinator, MaxspectCoordinator):
        return []
    return [
        entity_class(coordinator, description)
        for description in coordinator.product.entities
        if isinstance(description, kind) and description.exists(coordinator.attrs)
    ]


class MaxspectReportedEntity(MaxspectEntity):
    """Hide unreported diagnostics while keeping them enabled for future reports."""

    @property
    def report_missing(self) -> bool:
        return self.coordinator.data.generic_attrs.get(self._key) is None

    @callback
    def _sync_visibility(self) -> None:
        registry = er.async_get(self.hass)
        entry = registry.async_get(self.entity_id)
        if entry is None or entry.hidden_by == er.RegistryEntryHider.USER:
            return
        hidden = er.RegistryEntryHider.INTEGRATION if self.report_missing else None
        if entry.hidden_by != hidden:
            registry.async_update_entity(self.entity_id, hidden_by=hidden)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._sync_visibility()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._sync_visibility()
        super()._handle_coordinator_update()


# ---------------------------------------------------------------------------
# ICV6 base entity
# ---------------------------------------------------------------------------

# Import here to avoid a circular import at module level.
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .icv6_api import ICV6ChildDevice
    from .icv6_coordinator import ICV6Coordinator as _ICV6Coordinator


class ICV6Entity(CoordinatorEntity["_ICV6Coordinator"]):
    """Base class for entities belonging to a child device on an ICV6 hub.

    Each ICV6 child device (LED ramp, pump, …) becomes its own HA device
    linked to the ICV6 hub via *via_device*.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: "_ICV6Coordinator", device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id

        hub_id = f"icv6_{coordinator.host}"
        child_id = f"icv6_{coordinator.host}_{device_id}"

        child = coordinator.data.get(device_id)
        child_type_name = child.type_name if child is not None else "Device"
        info = DeviceInfo(
            identifiers={(DOMAIN, child_id)},
            name=f"{child_type_name} ({device_id})",
            manufacturer="Maxspect",
            model=child_type_name,
            via_device=(DOMAIN, hub_id),
        )
        if child is not None:
            if child.serial_number:
                info["serial_number"] = child.serial_number
            if child.hw_version:
                info["hw_version"] = child.hw_version
        self._attr_device_info = info

    @property
    def child_device(self) -> "ICV6ChildDevice | None":
        """Return the current state for this child device."""
        return self.coordinator.data.get(self._device_id)

    @property
    def available(self) -> bool:
        """Mark unavailable if the coordinator failed or the device is gone."""
        return (
            super().available
            and self._device_id in self.coordinator.data
        )

"""Sensor platform for Maxspect integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MaxspectConfigEntry
from .const import (
    CONF_DEVICE_PROTOCOL,
    DEVICE_PROTOCOL_ICV6,
    DEVICE_TYPE_GYRE,
    MODE_NAMES,
    GYRE_DP_NAMES,
    GYRE_INTERNAL_ONLY_DPS,
)
from .coordinator import MaxspectCoordinator
from .gyre_program import decode_serial_number
from .devices.base import Sensor
from .entity import DescribedEntity, ICV6Entity, MaxspectEntity, MaxspectReportedEntity, described_entities
from .icv6_api import ICV6_MODE_NAMES, ICV6_DEVICE_TYPES, compute_current_levels
from .icv6_coordinator import ICV6Coordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MaxspectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data

    # ── ICV6 path ────────────────────────────────────────────────────────
    if entry.data.get(CONF_DEVICE_PROTOCOL) == DEVICE_PROTOCOL_ICV6:
        assert isinstance(coordinator, ICV6Coordinator)
        known_ids: set[str] = set()

        @callback
        def _add_new_icv6_sensors() -> None:
            """Add sensor entities for any newly discovered ICV6 devices."""
            new_entities: list[SensorEntity] = []
            for device_id, dev in coordinator.data.items():
                if device_id not in known_ids:
                    known_ids.add(device_id)
                    new_entities.extend(_icv6_sensors_for_device(coordinator, device_id, dev))
            if new_entities:
                async_add_entities(new_entities)

        # Run immediately (data may already be populated on reload) and on every update.
        _add_new_icv6_sensors()
        entry.async_on_unload(coordinator.async_add_listener(_add_new_icv6_sensors))
        return

    # ── Gizwits path ─────────────────────────────────────────────────────
    assert isinstance(coordinator, MaxspectCoordinator)
    unique_base = coordinator.config_entry.unique_id or coordinator.client.host
    entities: list[SensorEntity] = described_entities(coordinator, Sensor, DescribedSensor)

    if coordinator.device_type == DEVICE_TYPE_GYRE:
        entities.extend(_gyre_sensors(coordinator, unique_base))
        entities.extend([
            MaxspectProgramSensor(coordinator, unique_base, "schedule"),
            MaxspectProgramSensor(coordinator, unique_base, "refresh"),
            *(MaxspectProgramSensor(coordinator, unique_base, kind, channel)
              for channel in ("a", "b") for kind in ("pattern", "power")),
        ])
        entities.extend(
            MaxspectDatapointSensor(coordinator, unique_base, dp)
            for dp in range(17, len(GYRE_DP_NAMES))
            if dp not in GYRE_INTERNAL_ONLY_DPS
        )

    async_add_entities(entities)


# ---------------------------------------------------------------------------
# Gyre sensors
# ---------------------------------------------------------------------------

def _gyre_sensors(coordinator: MaxspectCoordinator, unique_base: str) -> list[SensorEntity]:
    return [
        MaxspectModeSensor(coordinator, unique_base, MODE_NAMES),
        MaxspectRPMSensor(coordinator, unique_base, 1),
        MaxspectRPMSensor(coordinator, unique_base, 2),
        MaxspectVoltageSensor(coordinator, unique_base, 1),
        MaxspectVoltageSensor(coordinator, unique_base, 2),
        MaxspectPowerSensor(coordinator, unique_base, 1),
        MaxspectPowerSensor(coordinator, unique_base, 2),
        MaxspectTimestampSensor(coordinator, unique_base),
        MaxspectFeedDurationSensor(coordinator, unique_base),
        MaxspectFeedRemainingSensor(coordinator, unique_base),
        MaxspectModelSensor(coordinator, unique_base, "a"),
        MaxspectModelSensor(coordinator, unique_base, "b"),
        MaxspectWashReminderSensor(coordinator, unique_base),
    ]


# ---------------------------------------------------------------------------
# Sensor entity classes
# ---------------------------------------------------------------------------

class DescribedSensor(DescribedEntity, SensorEntity):
    """A sensor of a product."""

    @property
    def native_value(self) -> Any:
        return self._read()


class MaxspectDatapointSensor(MaxspectReportedEntity, SensorEntity):
    """Read-only access to every scalar and binary Gyre data point."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, unique_base: str, dp: int) -> None:
        super().__init__(coordinator)
        self._dp = dp
        self._key = GYRE_DP_NAMES[dp]
        self._attr_name = f"{self._key.replace('_', ' ')} raw"
        self._attr_unique_id = f"{unique_base}_dp_{dp}"
        if dp == 17:
            self._attr_name = "Firmware version"
        elif dp == 19:
            self._attr_name = "Feeding pause duration"
            self._attr_native_unit_of_measurement = UnitOfTime.MINUTES
            self._attr_device_class = SensorDeviceClass.DURATION
        elif dp == 33:
            self._attr_name = "Serial number"

    @property
    def report_missing(self) -> bool:
        return self.native_value is None

    @property
    def native_value(self):
        value = self.coordinator.data.generic_attrs.get(self._key)
        if self._dp == 17 and value is None:
            return self.coordinator.config_entry.options.get("firmware_version") or None
        if self._dp == 17 and isinstance(value, int):
            digits = str(value)
            return digits[:1] + "." + digits[1:] if len(digits) > 1 else digits + ".0"
        if self._dp == 33 and isinstance(value, str):
            return decode_serial_number(value)
        if isinstance(value, str) and len(value) > 255:
            return f"{len(value) // 2} bytes"
        return value

    @property
    def extra_state_attributes(self):
        attrs = {"datapoint_id": self._dp, "datapoint_name": self._key}
        value = self.coordinator.data.generic_attrs.get(self._key)
        if self._dp == 17:
            attrs["source"] = "controller" if value is not None else "user-confirmed configuration"
        if self._dp >= 33 and isinstance(value, str):
            attrs["raw_hex"] = value
        return attrs

def decode_feed_countdown(value: object) -> int | None:
    """Decode Syna-G's three-byte hours/minutes/seconds countdown."""
    if not isinstance(value, str):
        return None
    try:
        data = bytes.fromhex(value)
    except ValueError:
        return None
    if len(data) != 3 or data[1] > 59 or data[2] > 59:
        return None
    return data[0] * 3600 + data[1] * 60 + data[2]


class MaxspectFeedRemainingSensor(MaxspectEntity, SensorEntity):
    """Remaining feeding time reported by the controller."""

    _attr_name = "Feeding time remaining"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_icon = "mdi:timer-sand"

    def __init__(self, coordinator, unique_base: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{unique_base}_feed_remaining"

    @property
    def native_value(self) -> int | None:
        # The controller retains the last countdown after resuming.
        if self.coordinator.data.mode != 2:
            return 0
        if not self.coordinator.countdown_is_of_this_feeding:
            return None
        return decode_feed_countdown(self.coordinator.data.generic_attrs.get("Countdown_Feed"))

    @property
    def extra_state_attributes(self):
        seconds = self.native_value
        return {
            "remaining_hms": None if seconds is None else f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}",
            "source": "Countdown_Feed (hours, minutes, seconds)",
        }


class MaxspectModeSensor(MaxspectEntity, SensorEntity):
    """Current operational mode of the pump."""

    _attr_translation_key = "mode"

    def __init__(
        self,
        coordinator: MaxspectCoordinator,
        unique_base: str,
        mode_names: dict[int, str],
    ) -> None:
        super().__init__(coordinator)
        self._mode_names = mode_names
        self._attr_unique_id = f"{unique_base}_mode"

    @property
    def native_value(self) -> str:
        return self._mode_names.get(
            self.coordinator.data.mode,
            f"Unknown ({self.coordinator.data.mode})",
        )


# ---------------------------------------------------------------------------
# Gyre-only sensor classes (unchanged)
# ---------------------------------------------------------------------------

class MaxspectRPMSensor(MaxspectEntity, SensorEntity):
    """Channel RPM sensor."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "rpm"

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str, channel: int) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_translation_key = f"ch{channel}_rpm"
        self._attr_unique_id = f"{unique_base}_ch{channel}_rpm"

    @property
    def native_value(self) -> int | None:
        val = self.coordinator.data.ch1_rpm if self._channel == 1 else self.coordinator.data.ch2_rpm
        return val if val > 0 else None


class MaxspectVoltageSensor(MaxspectEntity, SensorEntity):
    """Channel voltage sensor."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str, channel: int) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_translation_key = f"ch{channel}_voltage"
        self._attr_unique_id = f"{unique_base}_ch{channel}_voltage"

    @property
    def native_value(self) -> float | None:
        val = self.coordinator.data.ch1_voltage if self._channel == 1 else self.coordinator.data.ch2_voltage
        return round(val, 2) if val > 0 else None


class MaxspectPowerSensor(MaxspectEntity, SensorEntity):
    """Unscaled electrical telemetry, retained until its unit is verified."""

    _attr_entity_category = None

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str, channel: int) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_translation_key = f"ch{channel}_power"
        self._attr_unique_id = f"{unique_base}_ch{channel}_power"

    @property
    def native_value(self) -> int | None:
        val = self.coordinator.data.ch1_power if self._channel == 1 else self.coordinator.data.ch2_power
        return val if val > 0 else None

    @property
    def extra_state_attributes(self):
        return {
            "source": "Bak24",
            "scaling": "unverified; raw value is not watts",
        }


class MaxspectTimestampSensor(MaxspectReportedEntity, SensorEntity):
    """Device timestamp from state notify."""

    _key = "Time"
    _attr_translation_key = "timestamp"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{unique_base}_timestamp"

    @property
    def native_value(self) -> str | None:
        ts = self.coordinator.data.timestamp
        return ts if ts else None


class MaxspectFeedDurationSensor(MaxspectReportedEntity, SensorEntity):
    """Feed duration setting (DP 19, minutes)."""

    _key = "Time_Feed"
    _attr_translation_key = "feed_duration"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{unique_base}_feed_duration"

    @property
    def native_value(self) -> int | None:
        val = self.coordinator.data.feed_duration
        return val if val > 0 else None


class MaxspectModelSensor(MaxspectEntity, SensorEntity):
    """Pump model (DP 20/21), unknown until device metadata is received."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str, channel: str) -> None:
        super().__init__(coordinator)
        self._channel = channel
        self._attr_translation_key = f"model_{channel}"
        self._attr_unique_id = f"{unique_base}_model_{channel}"

    @property
    def native_value(self) -> str | None:
        dp_id = 20 if self._channel == "a" else 21
        if (
            not self.coordinator.data._model_initialized
            and dp_id not in self.coordinator.data._initialized_models
        ):
            return None
        val = self.coordinator.data.model_a if self._channel == "a" else self.coordinator.data.model_b
        return {0: "XF 330CE", 1: "XF 350CE"}.get(val)


class MaxspectWashReminderSensor(MaxspectReportedEntity, SensorEntity):
    """Days until the pumps need cleaning (DP 22)."""

    _key = "Wash"
    _attr_translation_key = "wash_reminder"
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MaxspectCoordinator, unique_base: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{unique_base}_wash_reminder"

    @property
    def native_value(self) -> int | None:
        return None if self.report_missing else self.coordinator.data.wash_reminder


# ---------------------------------------------------------------------------
# ICV6 sensor factories
# ---------------------------------------------------------------------------

def _icv6_sensors_for_device(
    coordinator: ICV6Coordinator, device_id: str, dev: object
) -> list[SensorEntity]:
    """Create sensor entities for a single ICV6 child device."""
    entities: list[SensorEntity] = [
        ICV6GroupSensor(coordinator, device_id),
        ICV6DeviceIdSensor(coordinator, device_id),
    ]

    if getattr(dev, "num_channels", 0) == 0:
        # Pumps — no brightness/schedule sensors; only a power switch (switch.py)
        return entities

    entities.append(ICV6ModeSensor(coordinator, device_id))
    entities.append(ICV6ScheduleSensor(coordinator, device_id))

    num_ch = dev.num_channels
    for ch in range(1, num_ch + 1):
        entities.append(ICV6ChannelSensor(coordinator, device_id, ch))
        entities.append(ICV6ManualBrightnessSensor(coordinator, device_id, ch))

    return entities


# ---------------------------------------------------------------------------
# ICV6 sensor entity classes
# ---------------------------------------------------------------------------

class ICV6ModeSensor(ICV6Entity, SensorEntity):
    """Current operating mode of an ICV6 LED device (Manual / Auto Schedule).

    The full schedule is exposed as extra state attributes so automations
    and the HA history panel can access it without needing separate entities.
    """

    _attr_translation_key = "icv6_mode"

    def __init__(self, coordinator: ICV6Coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_mode"

    @property
    def native_value(self) -> str | None:
        dev = self.child_device
        if dev is None:
            return None
        return ICV6_MODE_NAMES.get(dev.mode, f"Unknown ({dev.mode})")

    @property
    def extra_state_attributes(self) -> dict:
        dev = self.child_device
        if dev is None:
            return {}
        return {
            "schedule": dev.schedule,
            "schedule_points": len(dev.schedule),
        }


class ICV6ScheduleSensor(ICV6Entity, SensorEntity):
    """Formatted auto-schedule for an ICV6 LED device.

    Displays the full ramp schedule as a single string, e.g.
    ``10:00 [0/0/0/0]%, 12:00 [40/60/60/60]%, 21:05 [0/0/0/0]%``.

    Each schedule point's time and per-channel brightness are also
    available as extra state attributes for automations.
    """

    _attr_translation_key = "icv6_schedule"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ICV6Coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_schedule"

    @staticmethod
    def format_schedule(schedule: list[dict]) -> str:
        """Format a schedule list into a compact display string."""
        parts: list[str] = []
        for pt in schedule:
            ch_str = "/".join(str(v) for v in pt.get("channels", []))
            parts.append(f"{pt['time']} [{ch_str}]%")
        return ", ".join(parts)

    @property
    def native_value(self) -> str | None:
        dev = self.child_device
        if dev is None:
            return None
        if not dev.schedule:
            return ""
        return self.format_schedule(dev.schedule)

    @property
    def extra_state_attributes(self) -> dict:
        dev = self.child_device
        if dev is None:
            return {}
        attrs: dict = {"points": len(dev.schedule)}
        for i, pt in enumerate(dev.schedule, start=1):
            attrs[f"point_{i}_time"] = pt["time"]
            attrs[f"point_{i}_channels"] = pt.get("channels", [])
        return attrs


class ICV6GroupSensor(ICV6Entity, SensorEntity):
    """Group (zone) number this device belongs to on the ICV6 bus."""

    _attr_translation_key = "icv6_group"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ICV6Coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_group"

    @property
    def native_value(self) -> int | None:
        dev = self.child_device
        if dev is None:
            return None
        return dev.group_num


class ICV6ChannelSensor(ICV6Entity, SensorEntity):
    """Current brightness for one LED channel (0-100 %).

    In Manual mode: the stored setpoint.
    In Auto Schedule mode: the live interpolated value currently being output.
    Each point in the auto schedule for this channel is included as an
    extra state attribute (keyed by time string, e.g. "12:00": 40).
    """

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"

    def __init__(
        self, coordinator: ICV6Coordinator, device_id: str, channel: int
    ) -> None:
        super().__init__(coordinator, device_id)
        self._channel = channel
        # Reuse the existing channel_N translation keys
        self._attr_translation_key = f"channel_{channel}"
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_ch{channel}"

    @property
    def native_value(self) -> int | None:
        dev = self.child_device
        if dev is None:
            return None
        idx = self._channel - 1
        if not dev.manual_channels or idx >= len(dev.manual_channels):
            return None
        current = compute_current_levels(dev.schedule, dev.mode, dev.manual_channels)
        return current[idx]

    @property
    def extra_state_attributes(self) -> dict:
        """Per-channel schedule values keyed by time string, plus the raw manual setpoint."""
        dev = self.child_device
        if dev is None:
            return {}
        idx = self._channel - 1
        attrs: dict = {}
        if dev.manual_channels and idx < len(dev.manual_channels):
            attrs["manual"] = dev.manual_channels[idx]
        for pt in dev.schedule:
            channels = pt.get("channels", [])
            if idx < len(channels):
                attrs[pt["time"]] = channels[idx]
        return attrs


class ICV6ManualBrightnessSensor(ICV6Entity, SensorEntity):
    """Raw manual setpoint for one LED channel (0-100 %).

    Unlike ICV6ChannelSensor which shows the interpolated current output,
    this sensor always shows the stored manual brightness regardless of mode.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "%"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: ICV6Coordinator, device_id: str, channel: int
    ) -> None:
        super().__init__(coordinator, device_id)
        self._channel = channel
        self._attr_translation_key = f"icv6_manual_ch{channel}"
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_manual_ch{channel}"

    @property
    def native_value(self) -> int | None:
        dev = self.child_device
        if dev is None:
            return None
        idx = self._channel - 1
        if not dev.manual_channels or idx >= len(dev.manual_channels):
            return None
        return dev.manual_channels[idx]


class ICV6DeviceIdSensor(ICV6Entity, SensorEntity):
    """Full device ID string as a diagnostic sensor."""

    _attr_translation_key = "icv6_device_id"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ICV6Coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id)
        self._attr_unique_id = f"icv6_{coordinator.host}_{device_id}_device_id"

    @property
    def native_value(self) -> str | None:
        dev = self.child_device
        if dev is None:
            return None
        return dev.device_id


class MaxspectProgramSensor(MaxspectEntity, SensorEntity):
    """Decoded saved program and the active scheduled pump settings."""

    def __init__(self, coordinator, unique_base: str, kind: str, channel: str = "") -> None:
        super().__init__(coordinator)
        self.kind, self.channel = kind, channel
        self._attr_unique_id = f"{unique_base}_program_{kind}_{channel}"
        self._attr_name = {
            "schedule": "Saved schedule", "refresh": "Schedule refresh status",
            "pattern": f"Pump {channel.upper()} active pattern",
            "power": f"Pump {channel.upper()} programmed power",
        }[kind]
        if kind == "power":
            self._attr_native_unit_of_measurement = "%"
            self._attr_icon = "mdi:percent"
        else:
            self._attr_icon = "mdi:calendar-clock" if kind == "schedule" else "mdi:waves"

    @property
    def native_value(self):
        from .gyre_program import decode_program
        if self.kind == "schedule":
            entries = decode_program(self.coordinator.saved_settings.get("Auto"), scheduled=True)
            return f"{len(entries)} entries" if entries else None
        if self.kind == "refresh":
            return self.coordinator.refresh_status
        entry = self.coordinator.current_program_entry()
        if not entry:
            if self.kind == "pattern":
                return {2: "Feeding pause", 3: "Off"}.get(self.coordinator.data.mode)
            return None
        return entry[self.channel]["pattern" if self.kind == "pattern" else "power_percent"]

    @property
    def extra_state_attributes(self):
        from .gyre_program import decode_program
        attrs = {
            "last_schedule_received": self.coordinator.settings_received.get("Auto"),
            "last_manual_received": self.coordinator.settings_received.get("Manual"),
            "refresh_help": "Saved settings survive restarts. Refresh requests a fresh device report. If none arrives, saved values remain; opening the Gyre page in Syna-G can trigger a full report.",
        }
        if self.kind == "schedule":
            attrs["entries"] = decode_program(self.coordinator.saved_settings.get("Auto"), scheduled=True)
        elif self.kind in ("pattern", "power"):
            entry = self.coordinator.current_program_entry()
            if entry:
                attrs.update(entry[self.channel])
                attrs["schedule_start"] = entry.get("time")
            attrs["clock_source"] = "Controller clock" if self.coordinator.client.controller_time_now() else "Home Assistant local time (controller clock not yet reported)"
            attrs["meaning"] = "Programmed setting, not instantaneous output or measured watts. Active schedule uses the reported controller clock."
        return attrs

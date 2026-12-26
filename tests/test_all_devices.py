"""Gyre tests against a MockCoordinator that mirrors the real coordinator.

Every other device: test_products.py, with the real coordinator and entities.
"""

from __future__ import annotations

import struct
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.maxspect.api import (
    MaxspectDeviceState,
    _parse_compact_telemetry,
    _parse_state_notify,
)
from custom_components.maxspect.const import (
    DEVICE_CONTROL,
    DEVICE_TYPE_GYRE,
    MODE_OFF,
    MODE_ON,
    MODE_WATER_FLOW,
)

# ---------------------------------------------------------------------------
# Payload builders
# ---------------------------------------------------------------------------

_WRITE_COOLDOWN = 8.0  # must match coordinator.py


def _make_bak24_hex(
    mode: int = MODE_ON,
    ch1_rpm: int = 1500,
    ch1_v_x100: int = 2437,
    ch1_w: int = 72,
    ch2_rpm: int = 1200,
    ch2_v_x100: int = 2360,
    ch2_w: int = 65,
) -> str:
    """Build a compact-telemetry hex string (Gyre Bak24 cloud attribute).

    This is the hex-encoded form of the 25-byte payload that
    _parse_compact_telemetry expects.
    """
    payload = bytearray(25)
    payload[0] = mode
    struct.pack_into(">H", payload, 2, ch1_rpm)
    struct.pack_into(">H", payload, 4, ch1_v_x100)
    payload[7] = ch1_w
    struct.pack_into(">H", payload, 11, ch2_rpm)
    struct.pack_into(">H", payload, 13, ch2_v_x100)
    payload[16] = ch2_w
    return bytes(payload).hex()


def _make_time_hex(
    power: int = 1,
    year: int = 26,
    month: int = 4,
    day: int = 11,
    hour: int = 14,
    minute: int = 30,
    second: int = 0,
) -> str:
    """Build a state-notify hex string (Gyre Time cloud attribute)."""
    return bytes([power, year, month, day, hour, minute, second]).hex()


# ---------------------------------------------------------------------------
# Sample cloud payloads
#
# These are synthetic payloads built from the Gizwits model JSON attr names.
# Replace with real captured payloads once physical devices are available.
# Capture command (from coordinator.py debug logs):
#   "Cloud seed for <type> (did=…): received N attrs: {…}"
# ---------------------------------------------------------------------------

#: Gyre XF330CE (cd01d1f3…) — pump running in MODE_ON (5)
GYRE_CLOUD_PAYLOAD_ON: dict = {
    "attr": {
        "Mode": MODE_ON,                        # 5 = on
        "Bak24": _make_bak24_hex(
            mode=MODE_ON, ch1_rpm=1500, ch1_v_x100=2437, ch1_w=72,
            ch2_rpm=1200, ch2_v_x100=2360, ch2_w=65,
        ),
        "Time": _make_time_hex(power=1, year=26, month=4, day=11, hour=14, minute=30),
        "Time_Feed": 10,
        "Model_A": 0,   # XF 330CE
        "Model_B": 0,   # XF 330CE
        "Wash": 7,
    }
}

#: Gyre XF330CE — pump off (MODE_OFF = 3)
GYRE_CLOUD_PAYLOAD_OFF: dict = {
    "attr": {
        "Mode": MODE_OFF,                       # 3 = off
        "Bak24": _make_bak24_hex(
            mode=MODE_OFF, ch1_rpm=0, ch1_v_x100=0, ch1_w=0,
            ch2_rpm=0, ch2_v_x100=0, ch2_w=0,
        ),
        "Time": _make_time_hex(power=1, year=26, month=4, day=11, hour=14, minute=45),
        "Time_Feed": 10,
        "Model_A": 0,
        "Model_B": 0,
        "Wash": 7,
    }
}

# ---------------------------------------------------------------------------
# MockCoordinator
#
# Faithfully mirrors MaxspectCoordinator's core methods so tests run without
# a Home Assistant instance.  Update if coordinator.py logic changes.
# ---------------------------------------------------------------------------


class MockCoordinator:
    """Minimal coordinator shim for the Gyre."""

    def __init__(self, device_type: str, cloud_did: str = "test-did") -> None:
        self.device_type = device_type
        self._cloud_did = cloud_did
        self.client = MagicMock()
        self.client.state = MaxspectDeviceState()
        self.client.connected = True
        self.cloud = AsyncMock()
        self.data: MaxspectDeviceState = self.client.state
        self._notifications: list[MaxspectDeviceState] = []
        self._write_lock_until: float = 0.0
        self._pending_mode: int = MODE_ON

    # ── Infrastructure ──────────────────────────────────────────────────

    def async_set_updated_data(self, state: MaxspectDeviceState) -> None:
        self.data = state
        self._notifications.append(state)

    # ── Mirrors coordinator.async_seed_from_cloud ────────────────────────

    async def async_seed_from_cloud(self) -> None:
        data = await self.cloud.async_get_device_status(did=self._cloud_did)
        attrs = data.get("attr", {})
        if not attrs:
            return

        state = self.client.state

        bak24 = attrs.get("Bak24")
        if bak24:
            _parse_compact_telemetry(bytes.fromhex(bak24), state)

        time_hex = attrs.get("Time")
        if time_hex:
            _parse_state_notify(bytes.fromhex(time_hex), state)

        for attr_name, field_name in (
            ("Mode", "mode"),
            ("Time_Feed", "feed_duration"),
            ("Model_A", "model_a"),
            ("Model_B", "model_b"),
            ("Wash", "wash_reminder"),
        ):
            val = attrs.get(attr_name)
            if val is not None:
                setattr(state, field_name, int(val))

        state.is_on = state.mode != MODE_OFF

        self.async_set_updated_data(state)

    # ── Mirrors coordinator.async_set_mode (Gyre) ───────────────────────

    async def async_set_mode(self, mode: int) -> None:
        await self.cloud.async_set_mode(mode, did=self._cloud_did)
        self._pending_mode = mode
        self._write_lock_until = time.monotonic() + _WRITE_COOLDOWN
        state = self.client.state
        state.mode = mode
        state.is_on = mode != MODE_OFF
        self.async_set_updated_data(state)

    # ── Mirrors coordinator.async_set_power ─────────────────────────────

    async def async_set_power(self, on: bool) -> None:
        ctrl = DEVICE_CONTROL[self.device_type]
        val = ctrl["on"] if on else ctrl["off"]

        await self.async_set_mode(val)

    # ── Mirrors coordinator._on_device_push ─────────────────────────────

    def _on_device_push(self) -> None:
        if time.monotonic() < self._write_lock_until:
            state = self.client.state
            if state.mode == self._pending_mode:
                self._write_lock_until = 0.0
            else:
                state.mode = self._pending_mode
                state.is_on = self._pending_mode != MODE_OFF
                return
        self.async_set_updated_data(self.client.state)

    # ── Mirrors coordinator._async_update_data ───────────────────────────

    async def _async_update_data(self) -> MaxspectDeviceState:
        if not self.client.connected:
            await self.client.async_connect()
        return self.client.state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _coordinator(device_type: str) -> MockCoordinator:
    return MockCoordinator(device_type)


# ---------------------------------------------------------------------------
# Gyre XF330CE
# ---------------------------------------------------------------------------


class TestGyreXF330CE:

    async def test_seed_on_sets_is_on_true(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.is_on is True

    async def test_seed_off_sets_is_on_false(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_OFF
        await c.async_seed_from_cloud()
        assert c.data.is_on is False

    async def test_seed_parses_mode_from_scalar_attr(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.mode == MODE_ON

    async def test_seed_parses_compact_telemetry_ch1_rpm(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.ch1_rpm == 1500

    async def test_seed_parses_compact_telemetry_ch2_rpm(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.ch2_rpm == 1200

    async def test_seed_parses_compact_telemetry_ch1_voltage(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert abs(c.data.ch1_voltage - 24.37) < 0.001

    async def test_seed_parses_compact_telemetry_ch2_voltage(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert abs(c.data.ch2_voltage - 23.60) < 0.001

    async def test_seed_parses_compact_telemetry_ch1_power(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.ch1_power == 72

    async def test_seed_parses_compact_telemetry_ch2_power(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.ch2_power == 65

    async def test_seed_parses_timestamp(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.timestamp == "2026-04-11 14:30:00"

    async def test_seed_parses_config_feed_duration(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.feed_duration == 10

    async def test_seed_parses_config_model_a(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.model_a == 0  # XF 330CE

    async def test_seed_parses_config_wash_reminder(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.cloud.async_get_device_status.return_value = GYRE_CLOUD_PAYLOAD_ON
        await c.async_seed_from_cloud()
        assert c.data.wash_reminder == 7

    async def test_power_on_sends_mode_on(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        await c.async_set_power(True)
        c.cloud.async_set_mode.assert_awaited_once_with(MODE_ON, did="test-did")

    async def test_power_off_sends_mode_off(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        await c.async_set_power(False)
        c.cloud.async_set_mode.assert_awaited_once_with(MODE_OFF, did="test-did")

    async def test_power_on_sets_is_on_optimistically(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.client.state.is_on = False
        await c.async_set_power(True)
        assert c.data.is_on is True

    async def test_power_off_sets_is_on_false_optimistically(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        c.client.state.is_on = True
        await c.async_set_power(False)
        assert c.data.is_on is False

    async def test_lan_push_accepted_for_gyre(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        n_before = len(c._notifications)
        c._on_device_push()
        assert len(c._notifications) == n_before + 1

    async def test_update_data_does_not_call_cloud_for_gyre(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        await c._async_update_data()
        c.cloud.async_get_device_status.assert_not_awaited()


class TestGyreRouting:

    def test_lan_push_notifies_for_gyre(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        n_before = len(c._notifications)
        c._on_device_push()
        assert len(c._notifications) == n_before + 1

    async def test_gyre_does_not_call_cloud_on_update(self) -> None:
        c = _coordinator(DEVICE_TYPE_GYRE)
        await c._async_update_data()
        c.cloud.async_get_device_status.assert_not_awaited()

    def test_control_mapping(self) -> None:
        assert DEVICE_CONTROL == {DEVICE_TYPE_GYRE: {"attr": "Mode", "on": 5, "off": 3}}

"""Gizwits LAN protocol client for Maxspect devices.

Communicates via TCP 12416 using the binary Gizwits frame format:
  [00 00 00 03] [LEB128 length] [flag(1) + cmd(2 BE) + payload]

Push payloads use Gizwits V4 var_len format:
  [action: 1B] [attr_flags: 6B] [dp_data...]

The device pushes data in several message types:
  - Full status        (1049 bytes) -- fixed-layout state and sensor readings
  - Compact telemetry  (flags[0]=0x10) -- periodic sensor readings
  - State notify        (DP 34 only) -- power state + timestamp
  - Mode updates        (DP 18 flagged) -- mode value changes
  - Config data         (DPs 35/36) -- program blobs (raw diagnostics)

See MAXSPECT_PROTOCOL.MD for full protocol documentation.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import time
from datetime import datetime, timedelta
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field
from typing import Any

from .const import (
    ACTION_DEVICE_REPORT,
    ACTION_READ,
    ACTION_READ_ACK,
    ACTION_WRITE,
    ATTR_FLAGS_LEN,
    CMD_BIND_ACK,
    CMD_BIND_REQ,
    CMD_DATA_RECV,
    CMD_DATA_SEND,
    CMD_DEV_INFO_REQ,
    CMD_DEV_INFO_RESP,
    CMD_HEARTBEAT_REQ,
    CMD_HEARTBEAT_RESP,
    CONFIG_POLL_INTERVAL,
    DP_LENGTHS,
    FRAME_HEADER,
    HEARTBEAT_INTERVAL,
    GYRE_DP_NAMES,
    MODE_NAMES,
    MODE_OFF,
    MODE_ON,
    MODE_EXIT_FEED,
    MODE_FEED,
    MODE_PROGRAMMING,
    MODE_WATER_FLOW,
    POLL_INTERVAL,
)
from .gyre_program import decode_program, encode_program

_LOGGER = logging.getLogger(__name__)

# Read payloads use 0x12, never the controller's 0x11 write action.
READ_STATE_NOTIFY = bytes([ACTION_READ]) + b"\x00\x04\x00\x00\x00\x00"

# Request all 47 schema data points, including settings and diagnostics.
READ_CONFIG_DPS = bytes([ACTION_READ]) + b"\x7f\xff\xff\xff\xff\xff"

# The only data points Home Assistant may write: lowest and highest value, or a full-length blob.
_WRITE_RANGES = {2: (1, 1), 18: (0, 5), 19: (5, 120), 20: (0, 1), 21: (0, 1), 22: (0, 100)}
_WRITE_BLOBS = (34, 35, 36)

# The pump does not report these back with the value that was sent.
_NOT_CONFIRMED = ("Factory_Settings", "Time")

# Seconds to wait for the report of a write: before and after asking for a full status.
_CONFIRM_WAITS = (2.0, 6.0)


_POWER_OFF = {"Mode": MODE_OFF}


class MaxspectConnectionError(Exception):
    """Error communicating with the Maxspect device."""


class MaxspectWriteStopped(Exception):
    """The write was stopped on purpose or may have arrived: do not send it another way."""


def protection(mode: int | None, values: Mapping[str, Any]) -> str | None:
    """Why `values` must not go to a pump in this mode, or None.

    Off and feeding protect hands in the tank: only power on and resume end them. Power off always works,
    and power on also while the mode is not known.
    """
    if values == _POWER_OFF:
        return None
    if mode is None and values != {"Mode": MODE_ON}:
        return "The pump has not reported its mode yet. Try again in a moment."
    if mode == MODE_OFF and values != {"Mode": MODE_ON}:
        return "The pump is off. Turn it on first."
    if mode == MODE_FEED and values != {"Mode": MODE_EXIT_FEED}:
        return "The pump is paused for feeding. Resume the pumps first."
    return None


def changed_elsewhere(
    values: Mapping[str, Any], reported: Mapping[str, Any], known: Iterable[Mapping[str, Any]]
) -> str | None:
    """Why `values` must not be sent after this report, or None.

    An edit also carries values that nobody edited, for example those of the other pump. A report that is
    neither what the edit was made from (`known`) nor what it sends is a newer change, which it would undo.
    """
    names = [
        name for name, value in values.items()
        if name in reported and name not in ("Mode", *_NOT_CONFIRMED)
        and (seen := [one[name] for one in known if name in one])
        and not any(_report_confirms(name, one, reported[name]) for one in (value, *seen))
    ]
    if names:
        return (
            f"{', '.join(names)} was changed somewhere else at the same time. Nothing more was sent. "
            'If this is refused every time, press "Refresh schedule and settings".'
        )
    return None


@dataclass
class MaxspectDeviceState:
    """Parsed device state from push frames."""

    is_on: bool = False
    mode: int = 0
    last_active_mode: int = MODE_ON
    ch1_rpm: int = 0
    ch1_voltage: float = 0.0
    ch1_power: int = 0
    ch2_rpm: int = 0
    ch2_voltage: float = 0.0
    ch2_power: int = 0
    timestamp: str = ""
    feed_duration: int = 0    # DP 19 Time_Feed (minutes, 5-120)
    model_a: int = 0          # DP 20 Model_A (pump A model code)
    model_b: int = 0          # DP 21 Model_B (pump B model code)
    wash_reminder: int = 0    # DP 22 Wash (wash reminder days)
    # Cloud-seeded attrs for non-Gyre device types
    generic_attrs: dict = field(default_factory=dict)
    # Track if immutable attributes have been initialized
    _model_initialized: bool = field(default=False, init=False, repr=False)
    _initialized_models: set[int] = field(default_factory=set, init=False, repr=False)

    @property
    def mode_name(self) -> str:
        """Return human-readable mode name."""
        return MODE_NAMES.get(self.mode, f"Unknown ({self.mode})")


# -- Frame encoding / decoding ----------------------------------------


def _encode_leb128(value: int) -> bytes:
    result = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            byte |= 0x80
        result.append(byte)
        if not value:
            break
    return bytes(result)


def _build_frame(cmd: int, payload: bytes = b"", flag: int = 0x00) -> bytes:
    """Build a Gizwits LAN frame."""
    data = bytes([flag]) + struct.pack(">H", cmd) + payload
    return FRAME_HEADER + _encode_leb128(len(data)) + data


async def _read_frame(
    reader: asyncio.StreamReader, timeout: float = 5.0,
) -> dict[str, Any] | None:
    """Read and parse one Gizwits LAN frame."""
    header = await asyncio.wait_for(reader.readexactly(4), timeout=timeout)
    if header != FRAME_HEADER:
        _LOGGER.warning("Unexpected header: %s", header.hex())
        return None

    length = 0
    shift = 0
    while True:
        b = (await asyncio.wait_for(reader.readexactly(1), timeout=timeout))[0]
        length |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7

    data = await asyncio.wait_for(reader.readexactly(length), timeout=timeout)
    if len(data) < 3:
        return {"flag": 0, "cmd": 0, "payload": data}

    return {
        "flag": data[0],
        "cmd": struct.unpack(">H", data[1:3])[0],
        "payload": data[3:],
    }


# -- Attr flags helpers ------------------------------------------------


def _dp_is_flagged(flags: bytes, dp_id: int) -> bool:
    """Check if a data point ID has its bit set in attr_flags."""
    byte_idx = ATTR_FLAGS_LEN - 1 - (dp_id // 8)
    bit_idx = dp_id % 8
    return 0 <= byte_idx < len(flags) and bool(flags[byte_idx] & (1 << bit_idx))


def _dp_data_offset(flags: bytes, dp_id: int) -> int:
    """Calculate the byte offset of a non-bool DP in the data payload."""
    offset = (sum(_dp_is_flagged(flags, dp) for dp in range(17)) + 7) // 8
    for did in sorted(DP_LENGTHS):
        if did >= dp_id:
            break
        if _dp_is_flagged(flags, did):
            offset += DP_LENGTHS[did]
    return offset


def _is_clean(dp: int, value: bytes) -> bool:
    """A real date and time, or a program exactly as the app writes it."""
    if dp == 34:
        with suppress(ValueError):
            return value[0] == 0 and value[1] <= 99 and bool(datetime(2000 + value[1], *value[2:]))
        return False
    entries = decode_program(value, scheduled=dp == 36)
    return bool(entries) and encode_program(entries, scheduled=dp == 36) == value


def _write_payload(values: Mapping[str, int | bytes]) -> bytes:
    """Build a write payload: [0x11] [flags (6B)] [values, ordered by data point ID].

    A flagged data point without its full value makes the pump use leftover bytes,
    so anything unknown, short or out of range raises.
    """
    flags, data = 0, b""
    for dp, value in sorted((GYRE_DP_NAMES.index(name), value) for name, value in values.items()):
        if dp in _WRITE_BLOBS:
            valid = type(value) is bytes and len(value) == DP_LENGTHS[dp] and _is_clean(dp, value)
        else:
            low, high = _WRITE_RANGES.get(dp, (1, 0))
            valid = type(value) is int and low <= value <= high
        if not valid:
            raise ValueError(f"Refusing to write {GYRE_DP_NAMES[dp]}: the value or the attribute is not allowed")
        flags |= 1 << dp
        data += value if isinstance(value, bytes) else bytes([value])
    if not flags:
        raise ValueError("Nothing to write")
    return bytes([ACTION_WRITE]) + flags.to_bytes(ATTR_FLAGS_LEN, "big") + data


def _report_confirms(name: str, sent: int | bytes, reported: Any) -> bool:
    if name == "Mode":
        return _mode_matches_request(sent, reported)
    if isinstance(sent, bytes):
        # Decoded, because the pump may count one trailing zero in the length byte.
        scheduled = name == "Auto"
        return decode_program(sent, scheduled=scheduled) == decode_program(reported, scheduled=scheduled)
    return sent == reported


def _mode_matches_request(requested: int, reported: int) -> bool:
    if requested in (MODE_ON, MODE_EXIT_FEED):
        return reported in (MODE_WATER_FLOW, MODE_PROGRAMMING, MODE_ON)
    return requested == reported


def _mode_from_report(attrs: Mapping[str, Any]) -> int | None:
    mode = attrs.get("Mode")
    if type(mode) is int and mode in MODE_NAMES:
        return mode
    telemetry = attrs.get("Bak24")
    if isinstance(telemetry, str):
        try:
            data = bytes.fromhex(telemetry)
        except ValueError:
            _LOGGER.warning("Invalid Bak24 hex in mode report")
            return None
        if len(data) >= 17 and data[0] in MODE_NAMES:
            return data[0]
    return None


# -- Push payload parsing ----------------------------------------------


def _parse_compact_telemetry(
    data: bytes, state: MaxspectDeviceState,
) -> None:
    """Parse compact telemetry data (after 7-byte header).

    Layout (25 bytes):
      [0]     mode (0-5)
      [2:4]   ch1_rpm (uint16 BE)
      [4:6]   ch1_voltage (uint16 BE, /100 = volts)
      [7]     ch1_power (uint8, unscaled electrical value)
      [11:13] ch2_rpm (uint16 BE)
      [13:15] ch2_voltage (uint16 BE, /100 = volts)
      [16]    ch2_power (uint8, unscaled electrical value)
    """
    if len(data) < 17:
        return

    state.mode = data[0]
    state.is_on = state.mode != MODE_OFF
    if state.is_on:
        state.last_active_mode = state.mode
    state.ch1_rpm = struct.unpack(">H", data[2:4])[0]
    state.ch1_voltage = struct.unpack(">H", data[4:6])[0] / 100.0
    state.ch1_power = data[7]
    state.ch2_rpm = struct.unpack(">H", data[11:13])[0]
    state.ch2_voltage = struct.unpack(">H", data[13:15])[0] / 100.0
    state.ch2_power = data[16]


def _parse_state_notify(data: bytes, state: MaxspectDeviceState) -> None:
    """Parse DP 34 (Time) data -- power flag + timestamp.

    Layout (7 bytes):
      [0]     power (bit 0: 1=on, 0=off)
      [1:7]   timestamp (YY MM DD HH MM SS)
    """
    if len(data) < 1:
        return

    # Note: data[0] bit 0 is the device *power* flag (hardware has power),
    # NOT whether the pumps are running.  Pump on/off is determined solely
    # by Mode (3 = off, anything else = on) which is set by compact
    # telemetry and mode-update pushes.

    if len(data) >= 7:
        ts = data[1:7]
        if (ts[0] <= 99 and 1 <= ts[1] <= 12 and 1 <= ts[2] <= 31
                and ts[3] <= 23 and ts[4] <= 59 and ts[5] <= 59):
            state.timestamp = (
                f"20{ts[0]:02d}-{ts[1]:02d}-{ts[2]:02d} "
                f"{ts[3]:02d}:{ts[4]:02d}:{ts[5]:02d}"
            )


# -- Client class ------------------------------------------------------


class MaxspectClient:
    """Async TCP client for Maxspect devices using Gizwits LAN protocol."""

    def __init__(self, host: str, port: int = 12416, *, polling: bool = True) -> None:
        self._host = host
        self._port = port
        self.last_report_attrs: dict[str, Any] = {}
        self.received_attribute_names: set[str] = set()
        self._clock_reference: tuple[datetime, float] | None = None
        self._clock_payload: str | None = None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected = False
        self._state = MaxspectDeviceState()
        self._listener_task: asyncio.Task[None] | None = None
        self._state_event = asyncio.Event()
        self._mode_lock = asyncio.Lock()
        # What the pump reported last on this connection.
        self._reported: dict[str, Any] = {}
        self._expected_models: dict[str, int] = {}
        self._power_offs = 0
        self._status_event = asyncio.Event()
        self._unconfirmed: dict[str, int | bytes] = {}
        self._confirmed_event = asyncio.Event()
        self._write_serial = 0
        # Whether the last write got as far as sending, so that the pump may have it without an answer.
        self.write_sent = False
        self._polling = polling
        self._last_traffic = 0.0
        self._last_full_read = 0.0
        self._update_callback: Callable[[], None] | None = None

    @property
    def host(self) -> str:
        return self._host

    @property
    def state(self) -> MaxspectDeviceState:
        return self._state

    @property
    def connected(self) -> bool:
        return self._connected and self._writer is not None

    @property
    def lan_status_available(self) -> bool:
        return (
            self.connected and "Mode" in self._reported
            and time.monotonic() - self._last_traffic < HEARTBEAT_INTERVAL * 3
        )

    @property
    def reported_mode(self) -> int | None:
        """The mode the pump itself reported last, however long ago."""
        return self._reported.get("Mode")

    @property
    def live_mode(self) -> int | None:
        """The same, but only from a connection that is open and not silent."""
        return self.reported_mode if self.lan_status_available else None

    def set_update_callback(self, callback: Callable[[], None]) -> None:
        self._update_callback = callback

    # -- Connection management -----------------------------------------

    async def async_connect(self) -> None:
        """Connect, handshake, and start the background listener."""
        if self._listener_task and not self._listener_task.done():
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

        await self._async_close_transport()

        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self._host, self._port), timeout=10,
            )
        except (OSError, asyncio.TimeoutError) as err:
            raise MaxspectConnectionError(
                f"Cannot connect to {self._host}:{self._port}: {err}"
            ) from err

        self._connected = True
        self._reported = {}
        self.received_attribute_names = set()
        self._last_traffic = 0.0
        self._last_full_read = 0.0
        self._status_event.clear()
        _LOGGER.debug("Connected to %s:%s", self._host, self._port)

        try:
            await self._handshake()
        except Exception as err:
            await self.async_disconnect()
            raise MaxspectConnectionError(
                f"Handshake failed with {self._host}: {err}"
            ) from err

        self._listener_task = asyncio.create_task(self._listen_loop())

    async def _handshake(self) -> None:
        assert self._writer is not None
        assert self._reader is not None

        self._writer.write(_build_frame(CMD_DEV_INFO_REQ))
        await self._writer.drain()

        resp = await _read_frame(self._reader, timeout=5)
        if resp is None or resp["cmd"] != CMD_DEV_INFO_RESP:
            raise MaxspectConnectionError("No device info response")

        self._writer.write(_build_frame(CMD_BIND_REQ, payload=resp["payload"]))
        await self._writer.drain()

        resp = await _read_frame(self._reader, timeout=5)
        if resp is None or resp["cmd"] != CMD_BIND_ACK:
            raise MaxspectConnectionError("Bind not acknowledged")

        _LOGGER.debug("Handshake complete with %s", self._host)

        # A report can arrive before the delayed duplicate ACK.
        try:
            delayed = await _read_frame(self._reader, timeout=1)
            if delayed is not None and delayed["cmd"] == CMD_DATA_RECV:
                self._process_push(delayed["payload"])
        except (asyncio.TimeoutError, asyncio.IncompleteReadError):
            pass

    async def async_disconnect(self) -> None:
        self._connected = False
        if self._listener_task and not self._listener_task.done():
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
        self._listener_task = None
        await self._async_close_transport()

    async def _async_close_transport(self) -> None:
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
            self._writer = None
            self._reader = None

    # -- Background listener -------------------------------------------

    async def _listen_loop(self) -> None:
        """Receive pushes, poll using the read opcode, and keep the connection alive."""
        loop = asyncio.get_running_loop()
        last_heartbeat = loop.time()
        last_poll = 0.0

        while self._connected and self._reader and self._writer:
            now = loop.time()

            # Heartbeat
            if now - last_heartbeat >= HEARTBEAT_INTERVAL:
                try:
                    self._writer.write(_build_frame(CMD_HEARTBEAT_REQ))
                    await self._writer.drain()
                    _LOGGER.debug("Heartbeat sent to %s", self._host)
                    last_heartbeat = now
                except OSError:
                    _LOGGER.warning("Heartbeat send failed to %s", self._host)
                    self._connected = False
                    break

            if self._polling and now - last_poll >= POLL_INTERVAL:
                try:
                    self._writer.write(_build_frame(CMD_DATA_SEND, READ_STATE_NOTIFY))
                    await self._writer.drain()
                    last_poll = now
                except OSError as err:
                    _LOGGER.warning("LAN status poll failed to %s: %s", self._host, err)
                    self._connected = False
                    break
            if self._polling and now - self._last_full_read >= CONFIG_POLL_INTERVAL:
                try:
                    await self.async_request_full_status()
                except OSError as err:
                    _LOGGER.warning("LAN settings poll failed to %s: %s", self._host, err)
                    self._connected = False
                    break

            try:
                resp = await _read_frame(self._reader, timeout=2)
            except asyncio.TimeoutError:
                continue
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                _LOGGER.warning("Connection lost to %s", self._host)
                self._connected = False
                break

            if resp is None:
                continue

            self._last_traffic = time.monotonic()
            if resp["cmd"] == CMD_DATA_RECV:
                self._process_push(resp["payload"])
            elif resp["cmd"] == 0x0094 and len(resp["payload"]) > 4:
                self._process_push(resp["payload"][4:])
            elif resp["cmd"] == CMD_HEARTBEAT_RESP:
                _LOGGER.debug("Heartbeat ACK from %s", self._host)
                last_heartbeat = loop.time()

        _LOGGER.debug("Listener stopped for %s", self._host)

    def _process_push(self, payload: bytes) -> None:
        """Merge a variable-length report or read response, including diagnostics."""
        if len(payload) < 7:
            _LOGGER.debug("Ignoring empty or short report from %s", self._host)
            return
        if payload[0] not in (ACTION_DEVICE_REPORT, ACTION_READ_ACK):
            _LOGGER.debug("Ignoring non-report action 0x%02x from %s", payload[0], self._host)
            return
        flags, data = payload[1:7], payload[7:]
        selected = [dp for dp in range(47) if _dp_is_flagged(flags, dp)]
        bool_dps = [dp for dp in selected if dp < 17]
        bool_len = (len(bool_dps) + 7) // 8
        expected = bool_len + sum(DP_LENGTHS[dp] for dp in selected if dp >= 17)
        if len(data) != expected:
            _LOGGER.warning(
                "Ignoring malformed report from %s: %d bytes, expected %d",
                self._host, len(data), expected,
            )
            return
        attrs: dict[str, Any] = {}
        bool_values = int.from_bytes(data[:bool_len], "big")
        for bit, dp in enumerate(bool_dps):
            attrs[GYRE_DP_NAMES[dp]] = bool(bool_values & (1 << bit))
        offset = bool_len
        for dp in selected:
            if dp < 17:
                continue
            length = DP_LENGTHS[dp]
            value = data[offset:offset + length]
            attrs[GYRE_DP_NAMES[dp]] = value[0] if dp < 33 else value.hex()
            offset += length
        if not attrs:
            return
        self.last_report_attrs = self.apply_attributes(attrs)
        self.received_attribute_names.update(self.last_report_attrs)
        reported_mode = _mode_from_report(self.last_report_attrs)
        reports = dict(self.last_report_attrs)
        if reported_mode is not None:
            reports["Mode"] = reported_mode
        self._unconfirmed = {
            name: sent for name, sent in self._unconfirmed.items()
            if name not in reports or not _report_confirms(name, sent, reports[name])
        }
        if not self._unconfirmed:
            self._confirmed_event.set()
        # Telemetry shows only "on" while a program runs. The mode reported before says more.
        if reported_mode == MODE_ON and self._reported.get("Mode") in (MODE_WATER_FLOW, MODE_PROGRAMMING):
            reports["Mode"] = self.last_report_attrs.get("Mode", self._reported["Mode"])
        self._reported.update(reports)
        if reported_mode is not None:
            self._status_event.set()
        self._last_traffic = time.monotonic()
        self._state_event.set()
        if self._update_callback:
            self._update_callback()

    def apply_attributes(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Validate and merge named attributes, preserving existing valid values."""
        accepted = dict(attrs)
        state = self._state
        mode_before = state.mode
        for name, low, high in (("Mode", 0, 5), ("Time_Feed", 5, 120), ("Wash", 0, 100)):
            if name not in accepted:
                continue
            value = accepted[name]
            if type(value) is not int or not low <= value <= high:
                _LOGGER.warning("Ignoring invalid %s=%r from %s", name, value, self._host)
                accepted.pop(name)
        for dp, name in ((20, "Model_A"), (21, "Model_B")):
            if name in accepted and (
                type(accepted[name]) is not int or accepted[name] not in (0, 1)
            ):
                _LOGGER.warning(
                    "Ignoring invalid model DP %d=%r from %s (expected 0 or 1)",
                    dp, accepted[name], self._host,
                )
                accepted.pop(name)
        for name, parser in (("Bak24", _parse_compact_telemetry), ("Time", _parse_state_notify)):
            if name not in accepted:
                continue
            value = accepted[name]
            try:
                if not isinstance(value, str):
                    raise ValueError("expected hex string")
                raw = bytes.fromhex(value)
                if name == "Bak24":
                    if len(raw) < 17 or raw[0] not in MODE_NAMES:
                        raise ValueError("invalid telemetry length or mode")
                    parser(raw, state)
                    program_mode = accepted.get("Mode", state.generic_attrs.get("Mode"))
                    # Bak24's ON status does not replace an explicit running program mode.
                    if raw[0] == MODE_ON and program_mode in (MODE_WATER_FLOW, MODE_PROGRAMMING):
                        state.mode = program_mode
                        state.last_active_mode = program_mode
                else:
                    if len(raw) != 7 or raw[1] > 99:
                        raise ValueError("invalid timestamp length or year")
                    clock = datetime(2000 + raw[1], *raw[2:])
                    parser(raw, state)
                    if value != self._clock_payload:
                        self._clock_reference = (clock, time.monotonic())
                        self._clock_payload = value
            except ValueError as err:
                _LOGGER.warning("Ignoring invalid %s from %s: %s", name, self._host, err)
                accepted.pop(name)
        mode = accepted.get("Mode")
        if mode is not None:
            state.mode = mode
            state.is_on = mode != MODE_OFF
            if state.is_on:
                state.last_active_mode = mode
        duration = accepted.get("Time_Feed")
        if duration is not None:
            state.feed_duration = duration
        wash = accepted.get("Wash")
        if wash is not None:
            state.wash_reminder = wash
        for dp, name, field_name in ((20, "Model_A", "model_a"), (21, "Model_B", "model_b")):
            if name not in accepted:
                continue
            value = accepted[name]
            cached = getattr(state, field_name)
            if not state._model_initialized and dp not in state._initialized_models:
                setattr(state, field_name, value)
                state._initialized_models.add(dp)
            elif self._expected_models.get(name) == value:
                # Home Assistant wrote this model itself and the pump now reports it.
                setattr(state, field_name, value)
                del self._expected_models[name]
            elif value != cached:
                _LOGGER.warning(
                    "Device %s reported model DP %d=%d, which differs from cached %d; keeping cached model",
                    self._host, dp, value, cached,
                )
        if state._initialized_models == {20, 21}:
            state._model_initialized = True
        if state.mode == MODE_FEED != mode_before:
            state.generic_attrs.pop("Countdown_Feed", None)  # the pump keeps the one of the last feeding
        state.generic_attrs.update(accepted)
        return accepted

    # -- Public API ----------------------------------------------------

    def controller_time_now(self) -> datetime | None:
        if self._clock_reference is None:
            return None
        clock, received = self._clock_reference
        return clock + timedelta(seconds=time.monotonic() - received)

    async def async_request_full_status(self) -> None:
        """Send the SDK's sequenced read request and the legacy read request."""
        if not self.connected:
            await self.async_connect()
        assert self._writer is not None
        self._writer.write(_build_frame(0x0093, payload=b"\x00\x00\x00\x03" + READ_CONFIG_DPS))
        self._writer.write(_build_frame(CMD_DATA_SEND, payload=READ_CONFIG_DPS))
        await self._writer.drain()
        self._last_full_read = time.monotonic()

    async def async_request_status(self) -> MaxspectDeviceState:
        if not self.connected:
            await self.async_connect()

        if self.lan_status_available:
            return self._state

        self._status_event.clear()
        await self.async_request_full_status()
        try:
            await asyncio.wait_for(self._status_event.wait(), timeout=10)
        except asyncio.TimeoutError as err:
            _LOGGER.warning("No status from %s within 10s", self._host)
            raise MaxspectConnectionError("No operating-mode status received within 10s") from err
        if "Mode" not in self._reported:  # a power off ended the wait
            raise MaxspectConnectionError("No operating-mode status received yet")

        return self._state

    async def async_validate_connection(self) -> None:
        """Connect, handshake, disconnect."""
        await self.async_connect()
        await self.async_disconnect()

    @property
    def turning_off(self) -> bool:
        """A power off runs or waits: nothing else may be sent."""
        return self._power_offs > 0

    @contextmanager
    def power_off(self) -> Iterator[None]:
        """While open, every other write ends and sends nothing more."""
        self._power_offs += 1
        self._confirmed_event.set()
        self._status_event.set()
        try:
            yield
        finally:
            self._power_offs -= 1

    def expect_models(self, values: Mapping[str, Any]) -> None:
        """Accept these models as the new ones when the pump reports them, however late."""
        # Both models are always sent. The one the pump already has is no choice made here.
        self._expected_models.update({
            name: value for name, value in values.items()
            if name in ("Model_A", "Model_B") and self._state.generic_attrs.get(name) != value
        })

    async def async_set_mode(self, mode: int) -> None:
        """Write the mode, then wait until the pump reports it."""
        await self.async_write_attrs({"Mode": mode})

    async def async_write_attrs(
        self, values: dict[str, int | bytes], known: Iterable[Mapping[str, Any]] = ()
    ) -> None:
        """Write all values in one frame, then wait until the pump reports them.

        `known` is what `values` was made from, see changed_elsewhere(). Factory_Settings and Time only
        have to be sent. Raises ValueError for a value the pump must never get, MaxspectConnectionError
        when it may be sent another way, and MaxspectWriteStopped when it must not.
        """
        payload = _write_payload(values)
        with self.power_off() if values == _POWER_OFF else nullcontext():
            async with self._mode_lock:
                self.write_sent = False
                try:
                    await self._async_write_attrs(values, payload, known)
                except OSError as err:
                    raise MaxspectConnectionError(f"Connection to the pump was lost: {err}") from err
                finally:
                    self._unconfirmed = {}

    async def _async_write_attrs(
        self, values: dict[str, int | bytes], payload: bytes, known: Iterable[Mapping[str, Any]]
    ) -> None:
        # Also from a connection that was lost: `values` was built from that.
        known = [*known, dict(self._reported)]
        if not self.connected:
            await self.async_connect()
        await self._async_check(values)
        confirmable = {name: value for name, value in values.items() if name not in _NOT_CONFIRMED}
        self._unconfirmed = dict(confirmable)
        self._check_unchanged(values, known)
        known.append(dict(self._reported))
        self.expect_models(values)
        try:
            await self._async_send(CMD_DATA_SEND, payload)
        except OSError as err:
            if confirmable == values:
                raise
            raise MaxspectWriteStopped(
                "The connection to the pump was lost while sending. Check the pump before you try again."
            ) from err
        _LOGGER.debug("Sent %s to %s", ", ".join(values), self._host)
        if await self._async_confirmed(values, known):
            return

        await self._async_check(values)
        # The first form is known to work for the mode. The app sends everything as command 0x0093
        # with a serial number.
        if set(self._unconfirmed) != {"Mode"}:
            self._check_unchanged(values, known)
            self._write_serial += 1
            serial = struct.pack(">I", self._write_serial)
            await self._async_send(0x0093, serial + _write_payload(confirmable))
            if await self._async_confirmed(values, known):
                return
            self._check_unchanged(values, known)  # the caller may send it again through the cloud
        raise MaxspectConnectionError(
            f"The pump did not confirm the change of {', '.join(self._unconfirmed)}."
        )

    def _check_unchanged(self, values: Mapping[str, Any], known: Iterable[Mapping[str, Any]]) -> None:
        if text := changed_elsewhere(values, self._reported, known):
            raise MaxspectWriteStopped(text)

    async def _async_check(self, values: Mapping[str, Any]) -> None:
        """Directly before a frame: look at the mode the pump reported on this very connection."""
        if values == _POWER_OFF:
            return
        if self.live_mode is None and not self.turning_off and protection(None, values):
            await self.async_request_status()
        if self.turning_off:
            raise MaxspectWriteStopped("The pump is being turned off.")
        if text := protection(self.live_mode, values):
            raise MaxspectWriteStopped(text)

    async def _async_send(self, command: int, payload: bytes) -> None:
        if not self.connected:
            raise MaxspectConnectionError("Connection to the pump was lost.")
        assert self._writer is not None
        self.write_sent = True
        self._writer.write(_build_frame(command, payload=payload))
        await self._writer.drain()

    async def _async_confirmed(self, values: Mapping[str, Any], known: Iterable[Mapping[str, Any]]) -> bool:
        """Wait for the reports of a write; ask for a full status if they do not come."""
        sent_at = time.monotonic()
        for attempt, wait in enumerate(_CONFIRM_WAITS):
            with suppress(TimeoutError):
                async with asyncio.timeout(wait):
                    while self._unconfirmed and (self._unconfirmed == _POWER_OFF or not self.turning_off):
                        self._confirmed_event.clear()
                        await self._confirmed_event.wait()
            if not self._unconfirmed:
                return True
            if self.turning_off and self._unconfirmed != _POWER_OFF:
                raise MaxspectWriteStopped("The pump is being turned off.")
            if not self.connected:
                self._check_unchanged(values, known)
                raise MaxspectConnectionError(
                    "Connection to the pump was lost before it confirmed the change."
                )
            # A pump that already has the value does not report it again. One that says nothing at all may be gone.
            if self._last_traffic >= sent_at and all(
                name in self._reported and _report_confirms(name, sent, self._reported[name])
                for name, sent in self._unconfirmed.items()
            ):
                return True
            if attempt == 0:
                await self.async_request_full_status()
        return False

    async def async_turn_on(self) -> None:
        """Turn the pump on by restoring the last active mode."""
        await self.async_set_mode(self._state.last_active_mode)

    async def async_turn_off(self) -> None:
        """Turn the pump off (Mode=3)."""
        if self._state.is_on:
            self._state.last_active_mode = self._state.mode
        await self.async_set_mode(MODE_OFF)

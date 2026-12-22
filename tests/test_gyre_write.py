"""LAN writes to the Gyre: frames, refusals and confirmation against a fake pump on localhost."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.maxspect import api
from custom_components.maxspect.api import (
    MaxspectClient,
    MaxspectConnectionError,
    _build_frame,
    _write_payload,
)
from custom_components.maxspect.const import CMD_DATA_RECV, CMD_DATA_SEND

from .test_protocol_sim import (  # noqa: F401
    FakeGizwitsDevice,
    _mode_update_push,
    _re_enable_socket,
    auto_enable_custom_integrations,
)

pytestmark = [pytest.mark.enable_socket, pytest.mark.protocol]

MANUAL = bytes.fromhex("0701010a4405010a").ljust(62, b"\0")
AUTO = bytes.fromhex("0a01010000000105000105").ljust(781, b"\0")


class FakePump(FakeGizwitsDevice):
    """Accepts writes on the given commands and reports them when told to."""

    def __init__(self, *, accept=(CMD_DATA_SEND, 0x0093), push=True, replace=None, on_write=None):
        super().__init__()
        self.accept, self.push, self.replace, self.on_write = accept, push, replace, on_write
        self.writes: list[tuple[int, bytes]] = []
        self.log: list[str] = []
        self.stored: bytes | None = None

    def _report(self) -> None:
        if self.stored is not None:
            self.log.append("report")
            self.queue_push(_build_frame(CMD_DATA_RECV, b"\x14" + (self.replace or self.stored)))

    async def _read_frame(self, reader, timeout=5.0):
        frame = await super()._read_frame(reader, timeout)
        if frame is None or frame["cmd"] not in (CMD_DATA_SEND, 0x0093):
            return frame
        payload = frame["payload"][4 if frame["cmd"] == 0x0093 else 0:]
        if payload[0] == 0x11:
            self.log.append("write")
            self.writes.append((frame["cmd"], frame["payload"]))
            if self.on_write:
                self.on_write(self)
            if frame["cmd"] in self.accept:
                self.stored = payload[1:]
                if self.push:
                    self._report()
        elif payload[0] == 0x12:
            self._report()
        return frame


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch):
    monkeypatch.setattr(api, "_CONFIRM_WAITS", (0.5, 0.5))


@pytest.fixture
async def connect():
    opened = []

    async def _connect(pump: FakePump) -> MaxspectClient:
        await pump.start()
        client = MaxspectClient("127.0.0.1", pump.port, polling=False)
        opened.append((client, pump))
        await client.async_connect()
        return client

    yield _connect
    for client, pump in opened:
        await client.async_disconnect()
        await pump.stop()


@pytest.mark.parametrize(("values", "payload"), [
    # MAXSPECT_PROTOCOL.MD:400-401 (Mode), :728 (models), :383 (Time); order by id: :223, :336-345
    ({"Mode": 1}, "1100000004000001"),
    ({"Time_Feed": 30}, "110000000800001e"),
    ({"Wash": 90}, "110000004000005a"),
    ({"Model_B": 1, "Model_A": 0}, "110000003000000001"),
    ({"Factory_Settings": 1}, "1100000000000401"),
    ({"Time": bytes.fromhex("001a0c160e0509"), "Mode": 1}, "110004000400000100" "1a0c160e0509"),
])
def test_payloads(values, payload):
    assert _write_payload(values).hex() == payload


def test_long_values_are_sent_at_full_length():
    manual = _build_frame(CMD_DATA_SEND, _write_payload({"Manual": MANUAL}))
    assert manual == bytes.fromhex("0000000348000090" "11000800000000") + MANUAL
    auto = _build_frame(CMD_DATA_SEND, _write_payload({"Auto": AUTO}))
    assert auto == bytes.fromhex("000000039706000090" "11001000000000") + AUTO


FORBIDDEN = [
    {}, {"Reboot": 1}, {"Upgrade_License": 1}, {"Bak1": 1}, {"Serial_Number": b"\0" * 12}, {"Nope": 1},
    {"Mode": 6}, {"Mode": True}, {"Mode": 1.0}, {"Time_Feed": 4}, {"Time_Feed": 121}, {"Wash": 101},
    {"Model_A": 2}, {"Factory_Settings": 0}, {"Manual": MANUAL[:-1]}, {"Manual": bytes(62)},
    {"Auto": AUTO + b"\0"}, {"Time": b"\0" * 6}, {"Manual": MANUAL.hex()}, {"Mode": 0, "Reboot": 1},
]


async def test_forbidden_writes_never_reach_the_pump(connect):
    pump = FakePump()
    client = await connect(pump)
    for values in FORBIDDEN:
        with pytest.raises(ValueError):
            await client.async_write_attrs(values)
    await asyncio.sleep(0.05)
    assert pump.writes == []


async def test_confirmed_write_is_sent_once(connect):
    pump = FakePump()
    client = await connect(pump)
    for values in (
        {"Mode": 0}, {"Time_Feed": 15}, {"Wash": 90}, {"Model_A": 1, "Model_B": 0},
        {"Manual": MANUAL}, {"Auto": AUTO},
    ):
        pump.writes.clear()
        await client.async_write_attrs(values)
        assert pump.writes == [(CMD_DATA_SEND, _write_payload(values))]


async def test_silent_pump_is_asked_for_its_status(connect):
    pump = FakePump(push=False)
    client = await connect(pump)
    await client.async_write_attrs({"Time_Feed": 15})
    assert len(pump.writes) == 1
    assert client.state.feed_duration == 15


async def test_ignored_write_is_repeated_as_the_app_sends_it(connect):
    pump = FakePump(accept=(0x0093,))
    client = await connect(pump)
    await client.async_write_attrs({"Mode": 1})
    # libGizWifiDaemon.so 0xb0e84: command 0x0093 and a serial number
    assert pump.writes == [
        (CMD_DATA_SEND, bytes.fromhex("1100000004000001")),
        (0x0093, bytes.fromhex("00000001" "1100000004000001")),
    ]


async def test_never_confirmed_write_raises_after_one_repeat(connect):
    pump = FakePump(accept=())
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="did not confirm the change of Manual"):
        await client.async_write_attrs({"Manual": MANUAL})
    assert [command for command, _ in pump.writes] == [CMD_DATA_SEND, 0x0093]


async def test_report_of_another_value_does_not_confirm(connect):
    pump = FakePump(replace=bytes.fromhex("0000000800000a"))  # Time_Feed 10
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="Time_Feed"):
        await client.async_write_attrs({"Time_Feed": 15})
    assert client.state.feed_duration == 10


async def test_extra_zero_in_the_reported_length_still_confirms(connect):
    # MAXSPECT_PROTOCOL.MD:341: a real pump reports length 8 for these 7 bytes
    pump = FakePump(replace=bytes.fromhex("000800000000" "08") + MANUAL[1:])
    client = await connect(pump)
    await client.async_write_attrs({"Manual": MANUAL})
    assert len(pump.writes) == 1


async def test_writes_wait_for_each_other(connect):
    pump = FakePump(push=False)
    client = await connect(pump)
    await asyncio.gather(
        client.async_write_attrs({"Time_Feed": 15}), client.async_write_attrs({"Wash": 90}),
    )
    assert [payload for _, payload in pump.writes] == [
        _write_payload({"Time_Feed": 15}), _write_payload({"Wash": 90}),
    ]
    assert pump.log[:2] == ["write", "report"]
    assert (client.state.feed_duration, client.state.wash_reminder) == (15, 90)


async def test_lost_connection_raises_and_does_not_repeat(connect):
    pump = FakePump(accept=(), on_write=lambda pump: pump._writer.close())
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="[Cc]onnection to the pump was lost"):
        await client.async_write_attrs({"Time_Feed": 15})
    assert len(pump.writes) == 1
    assert not client.connected


async def test_write_is_not_repeated_when_someone_turned_the_pump_off(connect):
    pump = FakePump(accept=(), on_write=lambda pump: pump.queue_push(_mode_update_push(3)))
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="turned off or started feeding"):
        await client.async_write_attrs({"Mode": 0})
    assert len(pump.writes) == 1


@pytest.mark.parametrize("values", [{"Factory_Settings": 1}, {"Time": bytes.fromhex("001a0c160e0509")}])
async def test_reset_and_clock_are_sent_once_and_not_confirmed(connect, values):
    pump = FakePump(accept=())
    client = await connect(pump)
    await client.async_write_attrs(values)
    await asyncio.sleep(1.2)
    assert pump.writes == [(CMD_DATA_SEND, _write_payload(values))]


def test_wash_above_the_schema_maximum_is_ignored():
    client = MaxspectClient("192.0.2.1")
    client._process_push(bytes.fromhex("14000000400000" "64"))
    client._process_push(bytes.fromhex("14000000400000" "65"))
    assert client.state.wash_reminder == 100

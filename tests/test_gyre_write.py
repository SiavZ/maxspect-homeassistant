"""LAN writes to the Gyre: frames, refusals and confirmation against a fake pump on localhost."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from custom_components.maxspect import api
from custom_components.maxspect.api import (
    MaxspectClient,
    MaxspectConnectionError,
    MaxspectWriteStopped,
    _build_frame,
    _write_payload,
    protection,
)
from custom_components.maxspect.const import CMD_DATA_RECV, CMD_DATA_SEND

from .test_protocol_sim import (  # noqa: F401
    FakeGizwitsDevice,
    _compact_telemetry_push,
    _mode_update_push,
    _re_enable_socket,
    auto_enable_custom_integrations,
)

pytestmark = [pytest.mark.enable_socket, pytest.mark.protocol]

MANUAL = bytes.fromhex("0701010a4405010a").ljust(62, b"\0")
AUTO = bytes.fromhex("0a01010000000105000105").ljust(781, b"\0")


def report(values: dict) -> bytes:
    return _build_frame(CMD_DATA_RECV, b"\x14" + _write_payload(values)[1:])


async def until(condition) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


class FakePump(FakeGizwitsDevice):
    """Accepts writes on the given commands and reports them when told to.

    `reports` are the values it reports after each handshake, by default that it runs its program.
    """

    def __init__(
        self, *, accept=(CMD_DATA_SEND, 0x0093), push=True, replace=None, on_write=None, reports=({"Mode": 1},)
    ):
        super().__init__()
        self.reports = reports
        self.accept, self.push, self.replace, self.on_write = accept, push, replace, on_write
        self.writes: list[tuple[int, bytes]] = []
        self.log: list[str] = []
        self.stored: bytes | None = None

    async def _handle_client(self, reader, writer):
        self._pushes = [report(values) for values in self.reports]
        await super()._handle_client(reader, writer)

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
        await until(lambda: len(client._reported) >= len({name for values in pump.reports for name in values}))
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
    ({"Time": bytes.fromhex("001c021d0e0509")}, "11000400000000" "001c021d0e0509"),  # 29 February 2028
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
    {"Time": b"\xff" * 7}, {"Time": bytes.fromhex("001a0d160e0509")}, {"Time": bytes.fromhex("011a0c160e0509")},
    # Slot at 00:07; random at 10 %; a pulse time the app does not have; bytes after the counted length
    {"Auto": bytes.fromhex("0a01010007000105000105").ljust(781, b"\0")},
    {"Manual": bytes.fromhex("06040101000105").ljust(62, b"\0")},
    {"Manual": bytes.fromhex("0701010a4305010a").ljust(62, b"\0")},
    {"Manual": MANUAL[:-1] + b"\1"},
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
    await client.async_write_attrs({"Time_Feed": 30})
    # libGizWifiDaemon.so 0xb0e84: command 0x0093 and a serial number
    assert pump.writes == [
        (CMD_DATA_SEND, bytes.fromhex("110000000800001e")),
        (0x0093, bytes.fromhex("00000001" "110000000800001e")),
    ]


async def test_ignored_mode_is_not_repeated(connect):
    pump = FakePump(accept=(0x0093,))
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="did not confirm the change of Mode"):
        await client.async_set_mode(0)
    assert pump.writes == [(CMD_DATA_SEND, _write_payload({"Mode": 0}))]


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
    assert client.write_sent  # the pump can have it
    await pump.stop()
    with pytest.raises(MaxspectConnectionError):
        await client.async_write_attrs({"Mode": 2})
    assert not client.write_sent


async def test_write_is_not_repeated_when_someone_turned_the_pump_off(connect):
    pump = FakePump(accept=(), on_write=lambda pump: pump.queue_push(_mode_update_push(3)))
    client = await connect(pump)
    with pytest.raises(MaxspectWriteStopped, match="The pump is off"):
        await client.async_write_attrs({"Mode": 0})
    assert len(pump.writes) == 1


@pytest.mark.parametrize(("mode", "allowed"), [
    (None, {3, 5}), (0, {0, 1, 2, 3, 4, 5}), (1, {0, 1, 2, 3, 4, 5}), (2, {3, 4}), (3, {3, 5}),
])
def test_what_off_and_feeding_allow(mode, allowed):
    # CoolOffStateDialog.java:26-28: the app lets the user do nothing else
    assert {new for new in range(6) if protection(mode, {"Mode": new}) is None} == allowed
    assert (protection(mode, {"Manual": MANUAL}) is None) == (mode in (0, 1))
    assert (protection(mode, {"Mode": 5, "Manual": MANUAL}) is None) == (mode in (0, 1))


@pytest.mark.parametrize("mode", [2, 3])
async def test_mode_reported_by_the_new_connection_stops_the_write(connect, mode):
    pump = FakePump(reports=({"Mode": mode},))
    client = await connect(pump)
    await client.async_disconnect()  # the write connects again
    for values in ({"Mode": 1}, {"Manual": MANUAL}, {"Factory_Settings": 1}):
        with pytest.raises(MaxspectWriteStopped):
            await client.async_write_attrs(values)
    assert pump.writes == []
    await client.async_set_mode(3)
    assert len(pump.writes) == 1


async def test_pump_that_does_not_say_its_mode_gets_only_power_on_and_off(connect, monkeypatch):
    pump = FakePump(reports=())
    client = await connect(pump)
    real = asyncio.wait_for
    monkeypatch.setattr(api.asyncio, "wait_for", lambda task, timeout: real(task, min(timeout, 0.5)))
    with pytest.raises(MaxspectConnectionError, match="No operating-mode status"):
        await client.async_write_attrs({"Mode": 1})
    assert pump.writes == []
    monkeypatch.setattr(client, "async_request_status", AsyncMock(side_effect=AssertionError("no wait")))
    await client.async_set_mode(5)
    await client.async_set_mode(3)
    assert len(pump.writes) == 2


async def test_mode_of_an_earlier_connection_allows_nothing(connect):
    pump = FakePump()
    client = await connect(pump)
    pump.reports = ()
    await client.async_connect()
    assert client.live_mode is None
    write = asyncio.create_task(client.async_write_attrs({"Mode": 0}))
    await until(lambda: 0x0093 in pump.received_commands)
    assert pump.writes == []
    client._process_push(_mode_update_push(3)[8:])
    with pytest.raises(MaxspectWriteStopped, match="The pump is off"):
        await write
    assert pump.writes == []


async def test_repeat_looks_at_the_mode_of_a_connection_made_meanwhile(connect):
    pump = FakePump(accept=())
    client = await connect(pump)
    write = asyncio.create_task(client.async_write_attrs({"Manual": MANUAL}))
    await until(lambda: pump.writes)
    pump.reports = ({"Mode": 3},)
    await client.async_connect()
    with pytest.raises(MaxspectWriteStopped, match="The pump is off"):
        await write
    assert len(pump.writes) == 1


async def test_value_the_pump_already_has_counts_as_confirmed(connect):
    # README: the tested pump reports changes only
    alive = _compact_telemetry_push(mode=5)
    pump = FakePump(
        accept=(), reports=({"Mode": 0}, {"Manual": MANUAL}), on_write=lambda pump: pump.queue_push(alive)
    )
    client = await connect(pump)
    client._process_push(_compact_telemetry_push(mode=5)[8:])  # "on" while a program runs
    await client.async_write_attrs({"Mode": 0})
    await client.async_write_attrs({"Manual": MANUAL})
    assert len(pump.writes) == 2


async def test_silent_connection_confirms_nothing(connect):
    """The pump lost its power or its network: the connection looks open for a while."""
    client = await connect(FakePump(accept=(), reports=({"Mode": 0}, {"Manual": MANUAL})))
    for values in ({"Mode": 0}, {"Manual": MANUAL}):
        with pytest.raises(MaxspectConnectionError, match="did not confirm"):
            await client.async_write_attrs(values)
    assert client.live_mode == 0
    client._last_traffic -= 3600
    assert (client.live_mode, client.reported_mode) == (None, 0)
    await client.async_disconnect()
    client._last_traffic = api.time.monotonic()
    assert client.live_mode is None


async def test_silent_connection_is_asked_for_the_mode_first(connect):
    pump = FakePump(accept=())
    client = await connect(pump)
    client._last_traffic -= 3600
    pump.on_write = lambda pump: None
    pump.stored = _write_payload({"Mode": 3})[1:]  # what it answers when asked
    with pytest.raises(MaxspectWriteStopped, match="pump is off"):
        await client.async_write_attrs({"Time_Feed": 15})
    assert pump.writes == []


async def test_program_changed_while_disconnected_is_not_overwritten(connect):
    pump = FakePump(reports=({"Mode": 1}, {"Manual": MANUAL}))
    client = await connect(pump)
    pump.reports = ({"Manual": MANUAL[:3] + b"\5" + MANUAL[4:]}, {"Mode": 1})
    await client.async_disconnect()
    with pytest.raises(MaxspectWriteStopped, match="Manual was changed somewhere else"):
        await client.async_write_attrs({"Manual": MANUAL[:3] + b"\6" + MANUAL[4:]})
    assert pump.writes == []
    # The mode is no program to build on: Off and the feeding buttons always say what they want.
    pump.reports = ({"Mode": 0},)
    await client.async_disconnect()
    await client.async_write_attrs({"Mode": 1})
    assert len(pump.writes) == 1


async def test_nothing_is_undone_that_was_not_edited(connect):
    """What the write was made from came from the cloud. The new connection reports a change of the other pump."""
    pump = FakePump(accept=())
    client = await connect(pump)
    await client.async_disconnect()
    pump.reports = ({"Manual": MANUAL}, {"Mode": 1})
    known = [{"Manual": MANUAL[:5] + b"\6" + MANUAL[6:]}]
    with pytest.raises(MaxspectWriteStopped, match="Manual was changed somewhere else"):
        await client.async_write_attrs({"Manual": MANUAL[:3] + b"\5" + known[0]["Manual"][4:]}, known)
    assert pump.writes == []
    # Model B is confirmed first and then changed on the phone. The repeat would carry it too.
    pump.on_write = lambda pump: [
        pump.queue_push(_build_frame(CMD_DATA_RECV, bytes.fromhex("14000000200000") + bytes([model])))
        for model in (0, 1)
    ]
    with pytest.raises(MaxspectWriteStopped, match="Model_B was changed somewhere else"):
        await client.async_write_attrs({"Model_A": 1, "Model_B": 0}, [{"Model_A": 0, "Model_B": 0}])
    assert len(pump.writes) == 1


async def test_write_does_not_undo_a_newer_change(connect):
    pump = FakePump(
        accept=(), reports=({"Mode": 1}, {"Time_Feed": 10}),
        on_write=lambda pump: pump.queue_push(report({"Time_Feed": 60})),
    )
    client = await connect(pump)
    with pytest.raises(MaxspectWriteStopped, match="Time_Feed was changed somewhere else"):
        await client.async_write_attrs({"Time_Feed": 15})
    assert len(pump.writes) == 1


async def test_change_made_elsewhere_after_the_repeat_stops_the_cloud_too(connect):
    pump = FakePump(accept=(), reports=({"Mode": 1}, {"Time_Feed": 30}))
    pump.on_write = lambda pump: len(pump.writes) == 2 and pump.queue_push(report({"Time_Feed": 60}))
    client = await connect(pump)
    with pytest.raises(MaxspectWriteStopped, match="Time_Feed was changed somewhere else"):
        await client.async_write_attrs({"Time_Feed": 15})
    assert len(pump.writes) == 2


async def test_model_that_was_not_changed_keeps_its_own_choice(connect):
    pump = FakePump(accept=(), reports=({"Mode": 1}, {"Model_A": 0, "Model_B": 1}))
    client = await connect(pump)
    client.state.model_a = 1  # the option of the user says so
    client.expect_models({"Model_A": 0, "Model_B": 0})
    client._process_push(bytes.fromhex("14000000300000" "0000"))
    assert (client.state.model_a, client.state.model_b) == (1, 0)


async def test_power_off_ends_the_other_writes(connect, monkeypatch):
    monkeypatch.setattr(api, "_CONFIRM_WAITS", (5, 5))
    pump = FakePump(accept=())
    client = await connect(pump)
    others = [
        asyncio.create_task(client.async_write_attrs(values)) for values in ({"Manual": MANUAL}, {"Wash": 90})
    ]
    await until(lambda: pump.writes)
    pump.accept = (CMD_DATA_SEND,)
    async with asyncio.timeout(1):
        # The second one does not end the first
        await asyncio.gather(client.async_set_mode(3), client.async_set_mode(3))
    for result in await asyncio.gather(*others, return_exceptions=True):
        assert isinstance(result, MaxspectWriteStopped)
    off = (CMD_DATA_SEND, _write_payload({"Mode": 3}))
    assert pump.writes == [(CMD_DATA_SEND, _write_payload({"Manual": MANUAL})), off, off]
    assert not client.turning_off


async def test_power_off_ends_the_wait_for_the_first_status(connect):
    pump = FakePump(reports=())
    client = await connect(pump)
    other = asyncio.create_task(client.async_write_attrs({"Mode": 1}))
    await until(lambda: 0x0093 in pump.received_commands)
    async with asyncio.timeout(1):
        await client.async_set_mode(3)
    assert isinstance((await asyncio.gather(other, return_exceptions=True))[0], MaxspectConnectionError)
    assert pump.writes == [(CMD_DATA_SEND, _write_payload({"Mode": 3}))]


async def test_feeding_does_not_stop_a_power_off(connect):
    pump = FakePump(accept=(), on_write=lambda pump: pump.queue_push(_mode_update_push(2)))
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError, match="did not confirm"):
        await client.async_set_mode(3)


@pytest.mark.parametrize(("values", "error"), [
    ({"Factory_Settings": 1}, MaxspectWriteStopped), ({"Time": bytes.fromhex("001a0c160e0509")}, MaxspectWriteStopped),
    ({"Time_Feed": 15}, MaxspectConnectionError),
])
async def test_what_may_have_arrived_must_not_go_another_way(connect, values, error):
    client = await connect(FakePump())
    client._writer.drain = AsyncMock(side_effect=ConnectionResetError("gone"))
    with pytest.raises(error):
        await client.async_write_attrs(values)


async def test_model_confirmed_late_is_still_the_new_model(connect):
    pump = FakePump(accept=(), reports=({"Mode": 1}, {"Model_A": 0, "Model_B": 0}))
    client = await connect(pump)
    with pytest.raises(MaxspectConnectionError):
        await client.async_write_attrs({"Model_A": 1, "Model_B": 0})
    models = lambda *values: client._process_push(bytes.fromhex("14000000300000") + bytes(values))
    models(0, 1)
    assert (client.state.model_a, client.state.model_b) == (0, 0)
    models(1, 0)
    assert (client.state.model_a, client.state.model_b) == (1, 0)
    models(0, 0)
    assert (client.state.model_a, client.state.model_b) == (1, 0)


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

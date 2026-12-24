"""Gizwits Cloud client against a fake HTTP session.

Answers follow the public Open API documentation (login, bindings, device
detail, control, error codes), not a capture of a real account.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from json import dumps
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from yarl import URL

from homeassistant.exceptions import HomeAssistantError

from custom_components.maxspect import cloud as cloud_module
from custom_components.maxspect.cloud import (
    GizwitsCloudAuthError,
    GizwitsCloudClient,
    GizwitsCloudDeviceNotFoundError,
    GizwitsCloudError,
)

GYRE = "cd01d1f3ab2647ea9da51e045cf53d61"
E8 = "53a6a71bb6164ee1a0c230b01d20c03e"
WEEK = 7 * 24 * 3600


class Server:
    """An aiohttp session that answers like the Open API. Queued answers go out first."""

    closed = False

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.options: list[dict] = []
        self.logins = 0
        self.expire_in: float | None = WEEK
        self.queue: dict[str, list] = {}
        self.devices: list[dict] = []
        self.headers: dict[str, str] = {}

    def paths(self) -> list[str]:
        return [call[1].path for call in self.calls]

    @asynccontextmanager
    async def request(self, method, url, *, json=None, params=None, **options):
        url = URL(url).with_query(params)
        self.calls.append((method, url, json))
        self.options.append(options)
        await asyncio.sleep(0)
        kind = url.path.split("/")[2]
        if self.queue.get(kind):
            reply = self.queue[kind].pop(0)
        elif kind == "login":
            self.logins += 1
            reply = {"uid": "u", "token": f"token-{self.logins}"}
            if self.expire_in is not None:
                reply["expire_at"] = int(time.time() + self.expire_in)
        elif kind == "bindings":
            skip, limit = int(url.query.get("skip", 0)), int(url.query.get("limit", 20))
            reply = {"devices": self.devices[skip:skip + limit]}
        elif kind == "devdata":
            reply = {"did": "d", "attr": {"Mode": 3, "password": "hunter2"}}
        else:
            reply = ""
        if isinstance(reply, Exception):
            raise reply
        status, body = reply if isinstance(reply, tuple) else (200, reply)
        raw = (body if isinstance(body, str) else dumps(body)).encode()
        yield SimpleNamespace(status=status, headers=self.headers, read=AsyncMock(return_value=raw))


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def client(server: Server) -> GizwitsCloudClient:
    client = GizwitsCloudClient("app", "me@example.com", "secret-pw", "eu", server)
    client.did = "d"
    return client


def device(did: str, key: str = E8, alias: str = "Lamp") -> dict:
    return {"did": did, "product_key": key, "dev_alias": alias, "is_online": True}


# -- 1: expiry -------------------------------------------------------------


async def test_expire_at_is_a_date(client, server) -> None:
    await client.async_get_device_status()
    await client.async_get_device_status()
    assert server.logins == 1
    with patch.object(cloud_module.time, "time", return_value=time.time() + WEEK - 60):
        await client.async_get_device_status()
    assert server.logins == 2


async def test_token_without_expiry_lasts_two_hours(client, server) -> None:
    server.expire_in = None
    await client.async_get_device_status()
    with patch.object(cloud_module.time, "time", return_value=time.time() + 6000):
        await client.async_get_device_status()
    assert server.logins == 1
    with patch.object(cloud_module.time, "time", return_value=time.time() + 7200):
        await client.async_get_device_status()
    assert server.logins == 2


@pytest.mark.parametrize("expire_in", [0, -WEEK, 60])
async def test_an_expiry_in_the_past_does_not_log_in_every_time(client, server, expire_in) -> None:
    server.expire_in = expire_in
    for _ in range(3):
        await client.async_get_device_status()
    assert server.logins == 1


# -- 2: rejected token -----------------------------------------------------


@pytest.mark.parametrize("code", [9004, 9005, 9006])
@pytest.mark.parametrize("status", [200, 400, 401])
async def test_rejected_token_logs_in_once_and_repeats(client, server, code, status) -> None:
    server.queue["control"] = [(status, {"error_code": code})]
    await client.async_set_attrs({"Mode": 3})
    assert server.paths() == [
        "/app/login", "/app/control/d", "/app/login", "/app/control/d",
    ]
    assert server.options[-1]["headers"]["X-Gizwits-User-token"] == "token-2"
    assert "X-Gizwits-User-token" not in server.options[2]["headers"]


async def test_check_runs_after_each_login(client, server) -> None:
    """The pump may have been turned off during the login."""
    server.queue["control"] = [(400, {"error_code": 9006})]
    check = Mock(side_effect=[None, ValueError])
    with pytest.raises(ValueError):
        await client.async_set_mode(1, check=check)
    assert server.paths() == ["/app/login", "/app/control/d", "/app/login"]


async def test_two_calls_with_a_rejected_token_log_in_once(client, server) -> None:
    await client.async_login()
    server.queue["devdata"] = [(400, {"error_code": 9006}), (400, {"error_code": 9006})]
    await asyncio.gather(client.async_get_device_status(), client.async_get_device_status())
    assert server.logins == 2
    assert server.paths().count("/app/devdata/d/latest") == 4


async def test_second_token_error_is_raised(client, server) -> None:
    server.queue["control"] = [(400, {"error_code": 9006})] * 3
    with pytest.raises(GizwitsCloudError) as err:
        await client.async_set_attrs({"Mode": 3})
    assert not isinstance(err.value, GizwitsCloudAuthError)
    assert server.paths().count("/app/control/d") == 2


async def test_a_wrong_password_is_not_repeated_for_a_while(client, server) -> None:
    server.queue["login"] = [(400, {"error_code": 9020})]
    results = await asyncio.gather(
        *(client.async_get_device_status() for _ in range(5)), return_exceptions=True
    )
    assert [type(result) for result in results] == [GizwitsCloudAuthError] * 5
    with pytest.raises(GizwitsCloudAuthError, match="9020"):
        await client.async_login()
    assert server.paths() == ["/app/login"]
    # A server that was wrong once must not lock Home Assistant out.
    with patch("custom_components.maxspect.cloud.time.monotonic", return_value=time.monotonic() + 901):
        await client.async_get_device_status()
    assert server.logins == 1


# -- 3: every failure is a GizwitsCloudError with a short reason -----------


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ((400, {"error_code": 9042}), "The device is offline."),
        ((200, {"error_code": 9042}), "The device is offline."),
        ((429, {"error_code": 9041}), "Too many requests. Try again in a minute."),
        ((429, "busy"), "Too many requests. Try again in a minute."),
        ((400, {"error_code": 9025, "detail": "echo 77"}),
         "The device does not accept: channel_1, channel_2."),
        ((500, "<html>oops</html>"), "The cloud refused the request (HTTP 500)."),
        ((404, {"error_code": 9014}), "The cloud refused the request (error 9014)."),
        ((200, "<html>"), "The cloud gave an answer that cannot be read."),
        ((200, "[]"), "The cloud gave an answer that cannot be read."),
        (TimeoutError(), "The cloud did not answer in time."),
        (aiohttp.ClientConnectionError("x"), "Cannot reach the cloud (ClientConnectionError)."),
    ],
)
async def test_control_failures(client, server, reply, reason) -> None:
    server.queue["control"] = [reply]
    with pytest.raises(GizwitsCloudError) as err:
        await client.async_set_attrs({"channel_1": 77, "channel_2": 77})
    assert str(err.value) == reason
    assert server.paths().count("/app/control/d") == 1


@pytest.mark.parametrize(
    ("kind", "call"),
    [
        ("bindings", "async_list_devices"),
        ("devdata", "async_get_device_status"),
        ("devices", "async_is_online"),
    ],
)
@pytest.mark.parametrize("reply", [(200, {"error_code": 9042}), TimeoutError()])
async def test_reads_use_the_same_checks(client, server, kind, call, reply) -> None:
    server.queue[kind] = [reply]
    with pytest.raises(GizwitsCloudError):
        await getattr(client, call)()


@pytest.mark.parametrize("attr", [[1], "x", 5])
async def test_status_with_unreadable_attributes(client, server, attr) -> None:
    server.queue["devdata"] = [{"did": "d", "attr": attr}]
    with pytest.raises(GizwitsCloudError, match="cannot be read"):
        await client.async_get_device_status()


async def test_status_without_attributes(client, server) -> None:
    server.queue["devdata"] = [{"did": "d", "attr": None}, {}]
    assert await client.async_get_device_status() == {"did": "d", "attr": None}
    assert await client.async_get_device_status() == {}


@pytest.mark.parametrize(
    ("date", "updated_at", "age"),
    [
        ("Thu, 01 Jan 1970 00:25:00 GMT", 1000, 500),
        ("Thu, 01 Jan 1970 00:25:00 GMT", "1000", 500),  # the manual shows a number and calls it text
        ("Thu, 01 Jan 1970 00:25:00 GMT", 1000.5, 499.5),
        ("Thu, 01 Jan 1970 00:25:00 GMT", 2000, -500),
        *(
            ("Thu, 01 Jan 1970 00:25:00 GMT", other, None)
            for other in (None, 0, -5, True, "", "x", "1970-01-01T00:16:40Z", float("nan"), 10**400, [1000], {})
        ),
        (None, 1000, None),
        ("", 1000, None),
        ("soon", 1000, None),
    ],
)
async def test_age_of_the_status_is_by_the_clock_of_the_cloud(
    client, server, monkeypatch, date, updated_at, age
) -> None:
    """Its Date header minus its updated_at. Neither the clock nor the time zone of this computer is asked."""
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        server.headers = {} if date is None else {"Date": date}
        server.queue["devdata"] = [{"updated_at": updated_at, "age": 7, "attr": {}}, {"updated_at": 1000, "attr": {}}]
        with patch.object(cloud_module.time, "time", return_value=5e9):
            assert (await client.async_get_device_status()).get("age") == age
        server.headers = {}
        assert "age" not in await client.async_get_device_status()  # the Date of an earlier answer is not used
    finally:
        monkeypatch.undo()
        time.tzset()


async def test_each_answer_has_its_own_date(client, server) -> None:
    """The body of the first answer is slow, and the second answer comes in between."""
    await client.async_get_device_status()  # the login is done
    slow, first = asyncio.Event(), True

    @asynccontextmanager
    async def request(method, url, **options):
        nonlocal first
        mine, first = first, False

        async def read():
            if mine:
                await slow.wait()
            return b'{"updated_at": 1000, "attr": {}}'

        date = "Thu, 01 Jan 1970 00:25:00 GMT" if mine else "Thu, 01 Jan 1970 00:25:10 GMT"
        yield SimpleNamespace(status=200, headers={"Date": date}, read=read)

    with patch.object(server, "request", request):
        one = asyncio.create_task(client.async_get_device_status())
        await asyncio.sleep(0)
        other = await client.async_get_device_status()
        slow.set()
        assert ((await one)["age"], other["age"]) == (500, 510)


async def test_log_shows_both_times_of_the_cloud(client, server, caplog) -> None:
    """Nothing else shows what the real cloud sends for them."""
    server.headers = {"Date": "Thu, 01 Jan 1970 00:25:00 GMT"}
    server.queue["devdata"] = [{"updated_at": 1000, "attr": {"Mode": 1}}]
    with caplog.at_level("DEBUG"):
        await client.async_get_device_status()
    assert "updated_at 1000, date 'Thu, 01 Jan 1970 00:25:00 GMT'" in caplog.text


async def test_reads_of_another_device(client, server) -> None:
    await client.async_get_device_status("other")
    await client.async_is_online("other")
    assert server.paths()[1:] == ["/app/devdata/other/latest", "/app/devices/other"]


async def test_requests_have_a_time_limit(client, server) -> None:
    await client.async_get_device_status()
    assert [options["timeout"].total for options in server.options] == [15, 15]


async def test_a_redirect_gets_neither_the_password_nor_the_token(client, server) -> None:
    server.queue["devdata"] = [(307, "")]
    with pytest.raises(GizwitsCloudError):
        await client.async_get_device_status()
    assert [options["allow_redirects"] for options in server.options] == [False, False]


@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize("code", [{"me@example.com": 1}, ["me@example.com"], "me@example.com", 1.5, True])
async def test_error_code_that_is_no_number(client, server, status, code) -> None:
    server.queue["devdata"] = [(status, {"error_code": code})]
    with pytest.raises(GizwitsCloudError) as err:
        await client.async_get_device_status()
    assert "example" not in str(err.value)


# -- 4 and 5: kinds of error -----------------------------------------------


@pytest.mark.parametrize("status", [200, 400])
@pytest.mark.parametrize("code", [9004, 9005, 9020])
async def test_wrong_login(client, server, status, code) -> None:
    server.queue["login"] = [(status, {"error_code": code})]
    with pytest.raises(GizwitsCloudAuthError):
        await client.async_login()


@pytest.mark.parametrize(
    "reply",
    [(500, "oops"), (429, {"error_code": 9041}), (400, {"error_code": 9006}), (200, "<html>"), (200, {"uid": "u"}),
     TimeoutError(), aiohttp.ClientConnectionError("x")],
)
async def test_login_fault_is_not_a_wrong_login(client, server, reply) -> None:
    server.queue["login"] = [reply]
    with pytest.raises(GizwitsCloudError) as err:
        await client.async_login()
    assert not isinstance(err.value, GizwitsCloudAuthError)


def test_error_is_shown_by_home_assistant() -> None:
    assert issubclass(GizwitsCloudError, HomeAssistantError)


# -- 6: several attributes in one call -------------------------------------


async def test_attributes_go_out_in_one_call(client, server) -> None:
    await client.async_set_attrs({"channel_1": 10, "channel_2": 20}, did="other")
    await client.async_set_attrs({"MODE": "auto"})
    await client.async_set_mode(5)
    controls = [(url.path, data) for _, url, data in server.calls if "control" in url.path]
    assert controls == [
        ("/app/control/other", {"attrs": {"channel_1": 10, "channel_2": 20}}),
        ("/app/control/d", {"attrs": {"MODE": "auto"}}),
        ("/app/control/d", {"attrs": {"Mode": 5}}),
    ]


# -- 7: device list --------------------------------------------------------


async def test_list_devices_reads_all_pages_and_keeps_known_keys(client, server) -> None:
    server.devices = [device(f"other-{n}", key="foreign") for n in range(24)]
    server.devices += [device("e8", alias="Left"), device("pump", GYRE, alias="")]
    assert await client.async_list_devices() == [
        {"did": "e8", "product_key": E8, "name": "Left", "mac": "", "is_online": True},
        {"did": "pump", "product_key": GYRE, "name": "", "mac": "", "is_online": True},
    ]
    assert [dict(url.query) for _, url, _ in server.calls[1:]] == [
        {"limit": "20", "skip": "0"}, {"limit": "20", "skip": "20"}, {"limit": "20", "skip": "26"},
    ]
    assert len(await client.async_list_devices(every=True)) == 26


async def test_list_devices_reads_on_after_a_short_page(client, server) -> None:
    server.queue["bindings"] = [
        {"devices": [device("a"), device("b")]}, {"devices": [device("c")]}, {"devices": []},
    ]
    assert [dev["did"] for dev in await client.async_list_devices()] == ["a", "b", "c"]


async def test_list_devices_skips_what_is_not_a_device(client, server) -> None:
    server.devices = [
        None, "x", {}, device(""), {"did": 5, "product_key": E8}, device("odd", key=["x"]),
        {"did": "e8", "product_key": E8, "dev_alias": 7, "mac": "a0b1c2d3e4f5"},
    ]
    assert await client.async_list_devices() == [
        {"did": "e8", "product_key": E8, "name": "7", "mac": "a0b1c2d3e4f5", "is_online": None},
    ]


async def test_list_devices_stops_when_the_server_repeats_a_page(client, server) -> None:
    page = {"devices": [device(f"d{n}") for n in range(20)]}
    server.queue["bindings"] = [page] * 5
    assert len(await client.async_list_devices()) == 20
    assert server.paths().count("/app/bindings") == 2


async def test_discover_takes_only_the_one_that_fits(client, server) -> None:
    server.devices = [device("foreign", key="foreign"), device("e8")]
    with pytest.raises(GizwitsCloudDeviceNotFoundError, match="not on this account"):
        await client.async_discover_device(frozenset({GYRE}))
    server.devices.append(device("pump", GYRE))
    assert await client.async_discover_device(frozenset({GYRE})) == client.did == "pump"
    server.devices.append(device("other pump", GYRE))
    with pytest.raises(GizwitsCloudDeviceNotFoundError, match="several"):
        await client.async_discover_device(frozenset({GYRE}))
    assert client.did == "pump"


# -- 8: online -------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "online"),
    [({"is_online": True}, True), ({"is_online": False}, False), ({"did": "d"}, None)],
)
async def test_is_online(client, server, reply, online) -> None:
    server.queue["devices"] = [reply]
    assert await client.async_is_online() is online
    assert server.paths()[-1] == "/app/devices/d"


# -- 9: logs ---------------------------------------------------------------


async def test_logs_hold_no_private_data(client, server, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger=cloud_module.__name__)
    server.devices = [device("did-1234", alias="Bedroom")]
    await client.async_discover_device(frozenset({E8}))
    await client.async_get_device_status()
    await client.async_set_attrs({"channel_1": 77})
    server.queue["login"] = [(400, {"error_code": 9020, "detail": "me@example.com"})]
    with pytest.raises(GizwitsCloudAuthError) as err:
        await client.async_login()
    ours = "\n".join(
        record.getMessage() for record in caplog.records if record.name == cloud_module.__name__
    ) + str(err.value)
    assert "channel_1" in ours and "password" in ours
    for private in ("me@example.com", "secret-pw", "hunter2", "77", "Bedroom", "did-1234", "token-1"):
        assert private not in ours

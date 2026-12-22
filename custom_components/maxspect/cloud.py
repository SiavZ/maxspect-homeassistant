"""Gizwits Cloud REST API client for Maxspect devices.

Handles authentication, token management, and device control via the
Gizwits Open API. Provides cloud control and fallback for optional confirmed
Gyre LAN commands. Cloud status supplements attributes received over LAN.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiohttp

from homeassistant.exceptions import HomeAssistantError

from .const import GIZWITS_KNOWN_PRODUCT_KEYS

_LOGGER = logging.getLogger(__name__)

# Gizwits Cloud API base URLs per region
REGION_URLS: dict[str, str] = {
    "eu": "https://euapi.gizwits.com",
    "us": "https://usapi.gizwits.com",
    "cn": "https://api.gizwits.com",
}

# Token refresh buffer — refresh 5 minutes before actual expiry
_TOKEN_REFRESH_BUFFER = 300
_DEFAULT_TOKEN_LIFETIME = 7200
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_PAGE_SIZE = 20

# Gizwits error codes
_TOKEN_REJECTED = {9004, 9005, 9006}
_WRONG_LOGIN = {9004, 9005, 9020}
_INVALID_ATTRIBUTE = 9025
_RATE_LIMITED = 9041
_DEVICE_OFFLINE = 9042


class GizwitsCloudError(HomeAssistantError):
    """Error communicating with the Gizwits Cloud API."""

    code: int | None = None


class GizwitsCloudAuthError(GizwitsCloudError):
    """Wrong user or password, or an account of another region."""


class GizwitsCloudDeviceNotFoundError(GizwitsCloudError):
    """Login succeeded but no matching device was found on the account."""


class GizwitsCloudClient:
    """Async client for the Gizwits Cloud REST API."""

    def __init__(
        self,
        app_id: str,
        username: str,
        password: str,
        region: str = "eu",
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._app_id = app_id
        self._username = username
        self._password = password
        self._base_url = REGION_URLS.get(region, REGION_URLS["eu"])
        self._owns_session = session is None
        self._session = session
        self._token: str | None = None
        self._token_expiry: float = 0
        self._token_lock = asyncio.Lock()
        self._did: str | None = None
        self._product_key: str | None = None
        self._device_name: str | None = None

    @property
    def did(self) -> str | None:
        """Return the device ID (set after bind/discover)."""
        return self._did

    @did.setter
    def did(self, value: str) -> None:
        """Set the device ID directly (e.g. from saved config)."""
        self._did = value

    @property
    def product_key(self) -> str | None:
        """Return the product key of the discovered device."""
        return self._product_key

    @property
    def device_name(self) -> str | None:
        """Return the device alias set in the Syna-G cloud app."""
        return self._device_name

    # -- Session management --------------------------------------------

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def async_close(self) -> None:
        """Close the HTTP session if we own it."""
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    # -- Requests ------------------------------------------------------

    async def _send(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send one request. Every failure is a GizwitsCloudError without server text."""
        headers = {"X-Gizwits-Application-Id": self._app_id}
        if token:
            headers["X-Gizwits-User-token"] = token
        try:
            async with self._get_session().request(
                method, f"{self._base_url}{path}",
                json=payload, params=params, headers=headers, timeout=_TIMEOUT,
            ) as resp:
                status = resp.status
                body = await resp.read()
        except TimeoutError as err:
            raise GizwitsCloudError("The cloud did not answer in time.") from err
        except aiohttp.ClientError as err:
            raise GizwitsCloudError(
                f"Cannot reach the cloud ({type(err).__name__})."
            ) from err

        try:
            # A successful control call has an empty body.
            data = json.loads(body) if body.strip() else {}
        except ValueError:
            data = None

        # Gizwits sometimes returns HTTP 200 with an error_code in the body
        # instead of a proper 4xx (e.g. error_code=9004 for bad credentials).
        code = data.get("error_code") if isinstance(data, dict) else None
        if status == 200 and not code:
            if not isinstance(data, dict):
                raise GizwitsCloudError("The cloud gave an answer that cannot be read.")
            return data

        if code == _DEVICE_OFFLINE:
            message = "The device is offline."
        elif code == _RATE_LIMITED or status == 429:
            message = "Too many requests. Try again in a minute."
        elif code == _INVALID_ATTRIBUTE:
            names = ", ".join((payload or {}).get("attrs", ()))
            message = f"The device does not accept: {names}."
        else:
            reason = f"error {code}" if code else f"HTTP {status}"
            message = f"The cloud refused the request ({reason})."
        error = GizwitsCloudError(message)
        error.code = code
        raise error

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        """Send a request with a token. Log in again once when the token is rejected."""
        token = await self._valid_token()
        try:
            return await self._send(method, path, token=token, **kwargs)
        except GizwitsCloudError as err:
            if err.code not in _TOKEN_REJECTED:
                raise
        token = await self._valid_token(rejected=token)
        return await self._send(method, path, token=token, **kwargs)

    # -- Authentication ------------------------------------------------

    async def async_login(self) -> None:
        """Log in and obtain a user token."""
        try:
            data = await self._send(
                "POST", "/app/login",
                payload={"username": self._username, "password": self._password},
            )
        except GizwitsCloudError as err:
            if err.code in _WRONG_LOGIN:
                raise GizwitsCloudAuthError(
                    f"Wrong user, password or region (error {err.code})."
                ) from err
            raise
        if not data.get("token"):
            raise GizwitsCloudError("The cloud gave no login token.")

        self._token = data["token"]
        # expire_at is a date in Unix seconds, not a duration.
        expire_at = data.get("expire_at")
        self._token_expiry = (
            expire_at if isinstance(expire_at, (int, float))
            else time.time() + _DEFAULT_TOKEN_LIFETIME
        )
        _LOGGER.debug("Cloud login OK")

    async def _valid_token(self, rejected: str | None = None) -> str:
        """Return a token, after a new login if it is missing, old or the rejected one."""
        async with self._token_lock:
            if (
                not self._token
                or self._token == rejected
                or time.time() >= self._token_expiry - _TOKEN_REFRESH_BUFFER
            ):
                await self.async_login()
            return self._token

    # -- Device discovery ----------------------------------------------

    async def async_list_devices(self) -> list[dict[str, Any]]:
        """Return every known Maxspect device on the account."""
        found: dict[str, dict[str, Any]] = {}
        skip = 0
        while True:
            data = await self._request(
                "GET", "/app/bindings", params={"limit": _PAGE_SIZE, "skip": skip},
            )
            page = data.get("devices")
            if not isinstance(page, list):
                raise GizwitsCloudError("The cloud gave no device list.")
            new = {
                dev["did"]: dev for dev in page
                if dev.get("did") and dev["did"] not in found
            }
            found.update(new)
            skip += len(page)
            # "not new": a server that ignores skip must not keep us here.
            if len(page) < _PAGE_SIZE or not new:
                break

        devices = [
            {
                "did": did,
                "product_key": dev["product_key"],
                "name": dev.get("dev_alias") or "",
                "is_online": dev.get("is_online"),
            }
            for did, dev in found.items()
            if dev.get("product_key") in GIZWITS_KNOWN_PRODUCT_KEYS
        ]
        _LOGGER.debug(
            "Cloud account has %d devices, %d known. Unknown product keys: %s",
            len(found), len(devices),
            sorted({str(dev.get("product_key")) for dev in found.values()}
                   - GIZWITS_KNOWN_PRODUCT_KEYS),
        )
        return devices

    async def async_discover_device(
        self,
        product_key: str | None = None,
        known_keys: frozenset[str] | None = None,
    ) -> str:
        """Select the first known device, for entries without a stored device id."""
        accepted_keys = known_keys or ({product_key} if product_key else GIZWITS_KNOWN_PRODUCT_KEYS)
        for dev in await self.async_list_devices():
            if dev["product_key"] in accepted_keys:
                self._did = dev["did"]
                self._product_key = dev["product_key"]
                self._device_name = dev["name"] or None
                return self._did
        raise GizwitsCloudDeviceNotFoundError(
            "No known Maxspect device on this account. Check the account and the region."
        )

    async def async_is_online(self, did: str | None = None) -> bool | None:
        """Return whether the cloud sees the device, None when it does not say."""
        data = await self._request("GET", f"/app/devices/{self._target(did)}")
        online = data.get("is_online")
        return None if online is None else bool(online)

    def _target(self, did: str | None) -> str:
        target = did or self._did
        if not target:
            raise GizwitsCloudError("No device ID — call async_discover_device first")
        return target

    # -- Device control ------------------------------------------------

    async def async_set_attrs(self, attrs: dict[str, Any], did: str | None = None) -> None:
        """Send several attributes to the device in one call."""
        await self._request(
            "POST", f"/app/control/{self._target(did)}", payload={"attrs": attrs},
        )
        _LOGGER.debug("Cloud control OK: %s", ", ".join(attrs))

    async def async_set_attr(self, attr: str, value: Any, did: str | None = None) -> None:
        """Send a single attribute to the device."""
        await self.async_set_attrs({attr: value}, did)

    async def async_set_mode(self, mode: int, did: str | None = None) -> None:
        """Send a Mode control command to the device (Gyre devices)."""
        await self.async_set_attrs({"Mode": mode}, did)

    async def async_get_device_status(
        self, did: str | None = None,
    ) -> dict[str, Any]:
        """Get latest device attributes from the cloud."""
        data = await self._request("GET", f"/app/devdata/{self._target(did)}/latest")
        _LOGGER.debug("Cloud status: %s", ", ".join(data.get("attr") or ()))
        return data

    async def async_validate(
        self,
        product_key: str | None = None,
        known_keys: frozenset[str] | None = None,
    ) -> str:
        """Login, discover device, return DID."""
        await self.async_login()
        return await self.async_discover_device(product_key=product_key, known_keys=known_keys)

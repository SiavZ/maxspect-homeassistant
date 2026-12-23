"""Integration tests for the Maxspect config flow.

Tests all user-facing paths through the config flow:
  - Device protocol selection (Gizwits vs ICV6)
  - Gizwits: LAN connection → Cloud credentials → Entry created
  - ICV6: IP entry → Entry created
  - Light or aquarium: Cloud credentials → pick a device → Entry created
  - Error handling: cannot_connect, cloud_auth_failed, cloud_device_not_found
  - Reauth and options
  - Duplicate detection (abort already_configured)
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.integration

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.maxspect import config_flow
from custom_components.maxspect.api import MaxspectConnectionError
from custom_components.maxspect.cloud import (
    GizwitsCloudAuthError,
    GizwitsCloudError,
)
from custom_components.maxspect.const import (
    CONF_CLOUD_DID,
    CONF_CLOUD_MAC,
    CONF_CLOUD_DEVICE_NAME,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_PRODUCT_KEY,
    CONF_CLOUD_REGION,
    CONF_CLOUD_USERNAME,
    CONF_DEVICE_PROTOCOL,
    DEFAULT_PORT,
    DEVICE_PROTOCOL_GIZWITS,
    DEVICE_PROTOCOL_ICV6,
    DOMAIN,
    GIZWITS_APP_ID,
    GIZWITS_PRODUCT_KEY,
)
from custom_components.maxspect.icv6_api import ICV6ConnectionError

from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import GYRE_CONFIG_DATA
from .test_cloud import Server, device

L165_KEY = "401dff8180744f02b071f476edf6363b"
E8_KEY = "53a6a71bb6164ee1a0c230b01d20c03e"
GYRE_DEVICE = {
    "did": "test-did-001", "product_key": GIZWITS_PRODUCT_KEY, "name": "My Gyre", "mac": "a0b1c2d3e4f5",
    "is_online": True,
}
LAMP = {"did": "did-lamp-0001", "product_key": L165_KEY, "name": "Left", "mac": "", "is_online": True}
E8_LAMP = {"did": "did-lamp-0002", "product_key": E8_KEY, "name": "", "mac": "", "is_online": False}
ACCOUNT = {
    CONF_CLOUD_USERNAME: "test@example.com",
    CONF_CLOUD_PASSWORD: "testpass123",
    CONF_CLOUD_REGION: "us",
}


@pytest.fixture
def mock_cloud_client(mock_cloud_client: AsyncMock) -> AsyncMock:
    """Add the device list to the shared mock."""
    mock_cloud_client.async_list_devices = AsyncMock(return_value=[GYRE_DEVICE])
    return mock_cloud_client


@pytest.fixture(autouse=True)
def _bypass_setup_entry():
    """Prevent async_setup_entry/async_unload_entry from running.

    Config flow tests only validate the flow steps (forms, errors, entry creation).
    """
    with patch(
        "custom_components.maxspect.async_setup_entry",
        return_value=True,
    ), patch(
        "custom_components.maxspect.async_unload_entry",
        return_value=True,
    ), patch(
        "custom_components.maxspect.config_flow.async_get_clientsession",
        return_value=MagicMock(),
    ):
        yield


# ---------------------------------------------------------------------------
# Step 1: user step (protocol selection)
# ---------------------------------------------------------------------------

class TestStepUser:

    async def test_user_form_shown(self, hass: HomeAssistant) -> None:
        """First step shows the protocol selector form."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"

    async def test_user_selects_gizwits(self, hass: HomeAssistant) -> None:
        """Selecting Gizwits advances to gizwits_lan step."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "gizwits_lan"

    async def test_user_selects_icv6(self, hass: HomeAssistant) -> None:
        """Selecting ICV6 advances to icv6 step."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "icv6"


# ---------------------------------------------------------------------------
# Gizwits flow: LAN step → Cloud step → Create entry
# ---------------------------------------------------------------------------

class TestGizwitsFlow:

    async def test_full_gizwits_flow(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
        mock_gizwits_cloud: AsyncMock,
    ) -> None:
        """Complete Gizwits flow: user → gizwits_lan → cloud → entry created."""
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        # Step 1: select Gizwits
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        assert result["step_id"] == "gizwits_lan"

        # Step 2: LAN details
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "cloud"

        # Step 3: cloud credentials
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_USERNAME: "test@example.com",
                CONF_CLOUD_PASSWORD: "testpass123",
                CONF_CLOUD_REGION: "eu",
            },
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "Maxspect My Gyre"
        assert result["data"]["host"] == "192.168.1.100"
        assert result["data"][CONF_CLOUD_DID] == "test-did-001"
        assert result["data"][CONF_CLOUD_PRODUCT_KEY] == GIZWITS_PRODUCT_KEY

        # Clean up the entry created by the flow so teardown doesn't error.
        entry = result["result"]
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()

    async def test_lan_connection_failure(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
    ) -> None:
        """LAN connection failure shows cannot_connect error."""
        mock_maxspect_client.async_validate_connection.side_effect = (
            MaxspectConnectionError("Connection refused")
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "cannot_connect"}

    async def test_cloud_auth_failure(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
        mock_gizwits_cloud: AsyncMock,
    ) -> None:
        """Cloud auth failure shows cloud_auth_failed error."""
        mock_gizwits_cloud.async_list_devices.side_effect = GizwitsCloudAuthError(
            "Bad credentials"
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_USERNAME: "bad@example.com",
                CONF_CLOUD_PASSWORD: "wrong",
                CONF_CLOUD_REGION: "eu",
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "cloud_auth_failed"}

    async def test_cloud_device_not_found(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
        mock_gizwits_cloud: AsyncMock,
    ) -> None:
        """No matching device on account shows cloud_device_not_found error."""
        mock_gizwits_cloud.async_list_devices.return_value = []

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_USERNAME: "test@example.com",
                CONF_CLOUD_PASSWORD: "testpass123",
                CONF_CLOUD_REGION: "eu",
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "cloud_device_not_found"}

    async def test_cloud_generic_error(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
        mock_gizwits_cloud: AsyncMock,
    ) -> None:
        """A cloud fault is not reported as a wrong login."""
        mock_gizwits_cloud.async_list_devices.side_effect = GizwitsCloudError(
            "Network timeout"
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_USERNAME: "test@example.com",
                CONF_CLOUD_PASSWORD: "testpass123",
                CONF_CLOUD_REGION: "eu",
            },
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "cloud_cannot_connect"}

    @pytest.mark.parametrize("did", ["", GYRE_DEVICE["did"]])
    async def test_duplicate_entry_aborted(
        self,
        hass: HomeAssistant,
        mock_maxspect_client: MagicMock,
        mock_gizwits_cloud: AsyncMock,
        gyre_config_entry: MockConfigEntry,
        did: str,
    ) -> None:
        """The same pump is not offered again; an older entry without a device id is known by host:port."""
        gyre_config_entry.add_to_hass(hass)
        hass.config_entries.async_update_entry(
            gyre_config_entry, data={**gyre_config_entry.data, CONF_CLOUD_DID: did}
        )

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": "192.168.1.100", "port": DEFAULT_PORT},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CLOUD_USERNAME: "test@example.com",
                CONF_CLOUD_PASSWORD: "testpass123",
                CONF_CLOUD_REGION: "eu",
            },
        )
        if did:
            assert result["errors"] == {"base": "cloud_no_new_pump"}
        else:
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "already_configured"


# ---------------------------------------------------------------------------
# ICV6 flow
# ---------------------------------------------------------------------------

class TestICV6Flow:

    async def test_full_icv6_flow(self, hass: HomeAssistant) -> None:
        """Complete ICV6 flow: user → icv6 → entry created."""
        with patch(
            "custom_components.maxspect.config_flow.ICV6Client",
        ) as mock_icv6_cls:
            mock_icv6 = AsyncMock()
            mock_icv6_cls.return_value = mock_icv6

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6},
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"host": "192.168.1.200"},
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY
            assert result["title"] == "ICV6 192.168.1.200"
            assert result["data"][CONF_DEVICE_PROTOCOL] == DEVICE_PROTOCOL_ICV6

    async def test_icv6_connection_failure(self, hass: HomeAssistant) -> None:
        """ICV6 connection failure shows cannot_connect error."""
        with patch(
            "custom_components.maxspect.config_flow.ICV6Client",
        ) as mock_icv6_cls:
            mock_icv6 = AsyncMock()
            mock_icv6.async_validate_connection.side_effect = ICV6ConnectionError(
                "Connection refused"
            )
            mock_icv6_cls.return_value = mock_icv6

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6},
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"host": "192.168.1.200"},
            )
            assert result["type"] is FlowResultType.FORM
            assert result["errors"] == {"base": "cannot_connect"}

    async def test_icv6_duplicate_aborted(self, hass: HomeAssistant) -> None:
        """Adding the same ICV6 host again aborts."""
        existing = MockConfigEntry(
            domain=DOMAIN,
            data={"host": "192.168.1.200", "port": 4196, CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6},
            unique_id="icv6_192.168.1.200",
        )
        existing.add_to_hass(hass)

        with patch(
            "custom_components.maxspect.config_flow.ICV6Client",
        ) as mock_icv6_cls:
            mock_icv6 = AsyncMock()
            mock_icv6_cls.return_value = mock_icv6

            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6},
            )
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {"host": "192.168.1.200"},
            )
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "already_configured"


# ---------------------------------------------------------------------------
# Cloud path: account → device → entry without a host
# ---------------------------------------------------------------------------

async def _submit_account(hass: HomeAssistant, choice: str = "gizwits_cloud") -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE_PROTOCOL: choice}
    )
    if choice == DEVICE_PROTOCOL_GIZWITS:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "192.168.1.100", "port": DEFAULT_PORT}
        )
    assert result["step_id"] == "cloud"
    return await hass.config_entries.flow.async_configure(result["flow_id"], ACCOUNT)


class TestCloudFlow:

    async def test_only_lamp_is_taken(self, hass: HomeAssistant, mock_gizwits_cloud) -> None:
        """The pump is left out, so one lamp needs no question. No host is stored."""
        mock_gizwits_cloud.async_list_devices.return_value = [GYRE_DEVICE, LAMP]
        result = await _submit_account(hass)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "Maxspect Left"
        assert result["result"].unique_id == LAMP["did"]
        assert result["data"] == {
            **ACCOUNT,
            CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS,
            CONF_CLOUD_DID: LAMP["did"],
            CONF_CLOUD_PRODUCT_KEY: L165_KEY,
            CONF_CLOUD_DEVICE_NAME: "Left",
            CONF_CLOUD_MAC: "",
        }

    async def test_pick_one_of_several(self, hass: HomeAssistant, mock_gizwits_cloud) -> None:
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP, E8_LAMP]
        result = await _submit_account(hass)
        assert result["step_id"] == "device"
        labels = next(iter(result["data_schema"].schema.values())).container
        assert labels == {
            LAMP["did"]: "Left - LED L165 - 0001",
            E8_LAMP["did"]: "LED E8 - 0002",
        }
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLOUD_DID: E8_LAMP["did"]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["title"] == "Maxspect LED E8"
        assert result["data"][CONF_CLOUD_PRODUCT_KEY] == E8_KEY

    async def test_configured_lamp_is_left_out(self, hass: HomeAssistant, mock_gizwits_cloud) -> None:
        """Also when the old entry came from the LAN path and has a host:port id."""
        MockConfigEntry(
            domain=DOMAIN, unique_id="192.168.1.50:12416", data={CONF_CLOUD_DID: LAMP["did"]}
        ).add_to_hass(hass)
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP]
        result = await _submit_account(hass)
        assert result["errors"] == {"base": "cloud_no_new_device"}
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP, E8_LAMP]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ACCOUNT)
        assert result["data"][CONF_CLOUD_DID] == E8_LAMP["did"]

    async def test_lan_path_offers_only_pumps(
        self, hass: HomeAssistant, mock_maxspect_client, mock_gizwits_cloud
    ) -> None:
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP]
        result = await _submit_account(hass, DEVICE_PROTOCOL_GIZWITS)
        assert result["errors"] == {"base": "cloud_no_new_pump"}
        second = GYRE_DEVICE | {"did": "test-did-002"}
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP, GYRE_DEVICE, second]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], ACCOUNT)
        assert result["step_id"] == "device"
        labels = next(iter(result["data_schema"].schema.values())).container
        assert set(labels) == {GYRE_DEVICE["did"], second["did"]}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLOUD_DID: GYRE_DEVICE["did"]}
        )
        assert result["result"].unique_id == f"192.168.1.100:{DEFAULT_PORT}"
        assert result["data"][CONF_CLOUD_DID] == GYRE_DEVICE["did"]
        assert result["data"][CONF_CLOUD_MAC] == GYRE_DEVICE["mac"]
        # The other one is not simply taken: the address can be that of the pump that is set up already.
        result = await _submit_account(hass, DEVICE_PROTOCOL_GIZWITS)
        assert result["step_id"] == "device"
        labels = next(iter(result["data_schema"].schema.values())).container
        assert set(labels) == {second["did"]}

    async def test_device_added_by_another_form(self, hass: HomeAssistant, mock_gizwits_cloud) -> None:
        mock_gizwits_cloud.async_list_devices.return_value = [LAMP, E8_LAMP]
        result = await _submit_account(hass)
        MockConfigEntry(domain=DOMAIN, unique_id="x", data={CONF_CLOUD_DID: LAMP["did"]}).add_to_hass(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CLOUD_DID: LAMP["did"]})
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")


# ---------------------------------------------------------------------------
# The real cloud client on a fake server
# ---------------------------------------------------------------------------

class TestRealClient:

    @pytest.fixture
    def server(self):
        server = Server()
        with patch(
            "custom_components.maxspect.config_flow.async_get_clientsession", return_value=server
        ):
            yield server

    def _check_login(self, server: Server, host: str, password: str) -> None:
        assert {call[1].host for call in server.calls} == {host}
        method, url, body = server.calls[0]
        assert (method, url.path) == ("POST", "/app/login")
        assert body == {"username": ACCOUNT[CONF_CLOUD_USERNAME], "password": password}
        assert server.options[0]["headers"] == {"X-Gizwits-Application-Id": GIZWITS_APP_ID}

    async def test_setup(self, hass: HomeAssistant, server: Server) -> None:
        server.devices = [device("foreign", "foreign"), device("did-lamp-0001", L165_KEY, "Left")]
        result = await _submit_account(hass)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_CLOUD_DID] == "did-lamp-0001"
        self._check_login(server, "usapi.gizwits.com", ACCOUNT[CONF_CLOUD_PASSWORD])

    async def test_setup_refuses_an_unknown_product(self, hass: HomeAssistant, server: Server) -> None:
        server.devices = [device("foreign", "foreign")]
        result = await _submit_account(hass)
        assert result["errors"] == {"base": "cloud_device_not_found"}

    @pytest.mark.parametrize(
        ("stored", "product", "error"),
        [
            ("did-old", "foreign", None),  # the stored device counts even when its product is not known to us
            ("elsewhere", "foreign", {"base": "wrong_account"}),
            ("", GIZWITS_PRODUCT_KEY, None),
            ("", E8_KEY, {"base": "wrong_account"}),
        ],
    )
    async def test_reauth(self, hass: HomeAssistant, server: Server, stored, product, error) -> None:
        # The entries of the first versions name no product: those are pumps.
        await self._reauth(hass, server, {CONF_CLOUD_DID: stored}, product, error)

    @pytest.mark.parametrize(("product", "error"), [
        (E8_KEY, None), (GIZWITS_PRODUCT_KEY, {"base": "wrong_account"}),
    ])
    async def test_reauth_without_a_device_id(self, hass: HomeAssistant, server: Server, product, error) -> None:
        await self._reauth(hass, server, {CONF_CLOUD_PRODUCT_KEY: E8_KEY}, product, error)

    async def _reauth(self, hass: HomeAssistant, server: Server, data, product, error) -> None:
        entry = MockConfigEntry(domain=DOMAIN, data={**ACCOUNT, **data})
        entry.add_to_hass(hass)
        server.devices = [device("did-old", product)]
        result = await entry.start_reauth_flow(hass)
        assert result["data_schema"]({CONF_CLOUD_PASSWORD: "new"})[CONF_CLOUD_REGION] == "us"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLOUD_PASSWORD: "new"}
        )
        self._check_login(server, "usapi.gizwits.com", "new")
        assert result.get("errors") == error
        assert entry.data[CONF_CLOUD_PASSWORD] == ("new" if error is None else ACCOUNT[CONF_CLOUD_PASSWORD])


def test_every_error_has_a_text() -> None:
    folder = Path(config_flow.__file__).parent
    used = set(re.findall(r'errors\["base"\] = "(\w+)"', Path(config_flow.__file__).read_text()))
    assert "wrong_account" in used
    for name in ("strings.json", "translations/en.json"):
        texts = json.loads((folder / name).read_text())
        assert used <= {*texts["config"]["error"], *texts["options"]["error"]}, name


# ---------------------------------------------------------------------------
# Reauth
# ---------------------------------------------------------------------------

class TestReauth:

    async def test_new_password_is_saved_and_reloads(
        self, hass: HomeAssistant, gyre_config_entry: MockConfigEntry, mock_gizwits_cloud
    ) -> None:
        gyre_config_entry.add_to_hass(hass)
        result = await gyre_config_entry.start_reauth_flow(hass)
        assert result["step_id"] == "reauth_confirm"
        with patch.object(hass.config_entries, "async_schedule_reload") as reload:
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_CLOUD_PASSWORD: "new", CONF_CLOUD_REGION: "us"}
            )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reauth_successful"
        assert gyre_config_entry.data == {
            **GYRE_CONFIG_DATA, CONF_CLOUD_PASSWORD: "new", CONF_CLOUD_REGION: "us",
        }
        reload.assert_called_once_with(gyre_config_entry.entry_id)

    @pytest.mark.parametrize(
        ("answer", "error"),
        [
            ({"return_value": [LAMP]}, "wrong_account"),
            ({"return_value": []}, "wrong_account"),
            ({"side_effect": GizwitsCloudAuthError("x")}, "cloud_auth_failed"),
            ({"side_effect": GizwitsCloudError("x")}, "cloud_cannot_connect"),
        ],
    )
    async def test_failure_keeps_the_entry(
        self, hass: HomeAssistant, gyre_config_entry: MockConfigEntry, mock_gizwits_cloud, answer, error
    ) -> None:
        gyre_config_entry.add_to_hass(hass)
        mock_gizwits_cloud.async_list_devices.configure_mock(**answer)
        result = await gyre_config_entry.start_reauth_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CLOUD_PASSWORD: "new"}
        )
        assert result["errors"] == {"base": error}
        assert gyre_config_entry.data == GYRE_CONFIG_DATA


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

class TestOptions:

    @pytest.mark.parametrize(
        ("product_key", "defaults", "chosen"),
        [
            (E8_KEY, {"clock_sync": True}, {"clock_sync": False}),
            (
                L165_KEY,
                {"clock_sync": True, "edition": "regular"},
                {"clock_sync": False, "edition": "blue"},
            ),
        ],
    )
    async def test_lamp_options(self, hass: HomeAssistant, product_key, defaults, chosen) -> None:
        entry = MockConfigEntry(domain=DOMAIN, data={CONF_CLOUD_PRODUCT_KEY: product_key})
        entry.add_to_hass(hass)
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "device"
        assert result["data_schema"]({}) == defaults
        await hass.config_entries.options.async_configure(result["flow_id"], chosen)
        assert entry.options == chosen
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["data_schema"]({}) == chosen

    async def test_icv6_has_no_options(self, hass: HomeAssistant) -> None:
        entry = MockConfigEntry(domain=DOMAIN, data={CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6})
        entry.add_to_hass(hass)
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["reason"] == "options_not_supported"

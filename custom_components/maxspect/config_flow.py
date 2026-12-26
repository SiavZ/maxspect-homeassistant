"""Config flow for Maxspect integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MaxspectClient, MaxspectConnectionError
from .cloud import (
    GizwitsCloudAuthError,
    GizwitsCloudClient,
    GizwitsCloudError,
)
from .const import (
    CONF_CLOUD_DEVICE_NAME,
    CONF_CLOUD_DID,
    CONF_CLOUD_MAC,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_PRODUCT_KEY,
    CONF_CLOUD_REGION,
    CONF_CLOUD_USERNAME,
    CONF_DEVICE_PROTOCOL,
    DEFAULT_CLOUD_REGION,
    DEFAULT_PORT,
    DEFAULT_LOCAL_CONTROL,
    DEVICE_PROTOCOL_GIZWITS,
    DEVICE_PROTOCOL_ICV6,
    DEVICE_TYPE_GYRE,
    DEVICE_TYPE_LED_6CH,
    DOMAIN,
    GIZWITS_APP_ID,
    GYRE_PRODUCT_KEYS,
    PRODUCT_KEY_TO_DEVICE_TYPE,
    PRODUCT_KEY_TO_MODEL_NAME,
)
from .icv6_api import ICV6Client, ICV6ConnectionError, ICV6_TCP_PORT

_LOGGER = logging.getLogger(__name__)

# Menu choice only: the entry stores DEVICE_PROTOCOL_GIZWITS and no host.
CHOICE_GIZWITS_CLOUD = "gizwits_cloud"

REGIONS = {"eu": "Europe", "us": "United States", "cn": "China"}

# Step 1: device-type selector
STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_DEVICE_PROTOCOL, default=DEVICE_PROTOCOL_GIZWITS): vol.In(
            {
                DEVICE_PROTOCOL_GIZWITS: "Gyre pump (local network and cloud)",
                CHOICE_GIZWITS_CLOUD: "Light or aquarium (cloud)",
                DEVICE_PROTOCOL_ICV6: "ICV6 controller",
            }
        )
    }
)

# Step 2a: Gizwits — LAN connection details
STEP_GIZWITS_LAN_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
    }
)

# Step 2b: ICV6 — just an IP address
STEP_ICV6_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
    }
)

# Step 3 (Gizwits only): cloud credentials
STEP_CLOUD_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLOUD_USERNAME): str,
        vol.Required(CONF_CLOUD_PASSWORD): str,
        vol.Optional(CONF_CLOUD_REGION, default=DEFAULT_CLOUD_REGION): vol.In(REGIONS),
    }
)


class MaxspectConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Maxspect."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise flow state."""
        # Holds no host on the cloud path.
        self._lan_data: dict[str, Any] = {}
        self._account: dict[str, Any] = {}
        self._devices: dict[str, dict[str, Any]] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MaxspectOptionsFlow:
        return MaxspectOptionsFlow()

    # ------------------------------------------------------------------
    # Step 1: device-type selection
    # ------------------------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask what kind of device the user is adding."""
        if user_input is not None:
            choice = user_input[CONF_DEVICE_PROTOCOL]
            if choice == DEVICE_PROTOCOL_ICV6:
                return await self.async_step_icv6()
            if choice == CHOICE_GIZWITS_CLOUD:
                self._lan_data = {CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS}
                return await self.async_step_cloud()
            return await self.async_step_gizwits_lan()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
        )

    # ------------------------------------------------------------------
    # ICV6 path: single IP step → discover → create entry
    # ------------------------------------------------------------------

    async def async_step_icv6(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle ICV6 IP entry and immediate discovery."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            client = ICV6Client(host=host, port=ICV6_TCP_PORT)

            try:
                await client.async_validate_connection()
            except ICV6ConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error validating ICV6 connection")
                errors["base"] = "unknown"
            else:
                unique_id = f"icv6_{host}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                return self.async_create_entry(
                    title=f"ICV6 {host}",
                    data={
                        CONF_HOST: host,
                        CONF_PORT: ICV6_TCP_PORT,
                        CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_ICV6,
                    },
                )

        return self.async_show_form(
            step_id="icv6",
            data_schema=STEP_ICV6_DATA_SCHEMA,
            errors=errors,
        )

    # ------------------------------------------------------------------
    # Gizwits path: LAN (pump only) → Cloud → Device
    # ------------------------------------------------------------------

    async def async_step_gizwits_lan(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate Gizwits LAN connection details."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            client = MaxspectClient(host=host, port=port)

            try:
                await client.async_validate_connection()
            except MaxspectConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"
            else:
                self._lan_data = {
                    **user_input,
                    CONF_DEVICE_PROTOCOL: DEVICE_PROTOCOL_GIZWITS,
                }
                return await self.async_step_cloud()

        return self.async_show_form(
            step_id="gizwits_lan",
            data_schema=STEP_GIZWITS_LAN_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle Gizwits Cloud credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            devices = await self._async_list_devices(user_input, errors)
            pump = CONF_HOST in self._lan_data
            pumps = sum(dev["product_key"] in GYRE_PRODUCT_KEYS for dev in devices)
            configured = {entry.data.get(CONF_CLOUD_DID) for entry in self._async_current_entries()}
            new = [
                dev for dev in devices
                if dev["did"] not in configured and (dev["product_key"] in GYRE_PRODUCT_KEYS) == pump
            ]
            if devices and not new:
                errors["base"] = "cloud_no_new_pump" if pump else "cloud_no_new_device"
            devices = new
            if not errors and not devices:
                errors["base"] = "cloud_device_not_found"
            if not errors:
                self._account = user_input
                self._devices = {dev["did"]: dev for dev in devices}
                # With several pumps the user must say which one has this address, also if the others are set up.
                if len(devices) == 1 and not (pump and pumps > 1):
                    return await self._async_create_gizwits_entry(devices[0])
                return await self.async_step_device()

        return self.async_show_form(
            step_id="cloud",
            data_schema=STEP_CLOUD_DATA_SCHEMA,
            errors=errors,
        )

    async def _async_list_devices(
        self, account: Mapping[str, Any], errors: dict[str, str], every: bool = False
    ) -> list[dict[str, Any]]:
        """Return the devices of the account. A failure goes into errors."""
        cloud = GizwitsCloudClient(
            app_id=GIZWITS_APP_ID,
            username=account[CONF_CLOUD_USERNAME],
            password=account[CONF_CLOUD_PASSWORD],
            region=account.get(CONF_CLOUD_REGION, DEFAULT_CLOUD_REGION),
            session=async_get_clientsession(self.hass),
        )
        try:
            return await cloud.async_list_devices(every)
        except GizwitsCloudAuthError as err:
            _LOGGER.warning("Cloud login failed: %s", err)
            errors["base"] = "cloud_auth_failed"
        except GizwitsCloudError as err:
            _LOGGER.warning("Cloud error during setup: %s", err)
            errors["base"] = "cloud_cannot_connect"
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error during cloud setup")
            errors["base"] = "unknown"
        finally:
            await cloud.async_close()
        return []

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick one of several devices."""
        if user_input is not None:
            return await self._async_create_gizwits_entry(
                self._devices[user_input[CONF_CLOUD_DID]]
            )

        # The end of the device id tells two lamps with the same name apart.
        labels = {
            did: " - ".join(filter(None, (
                dev["name"], PRODUCT_KEY_TO_MODEL_NAME.get(dev["product_key"]), did[-4:],
            )))
            for did, dev in self._devices.items()
        }
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema({vol.Required(CONF_CLOUD_DID): vol.In(labels)}),
        )

    async def _async_create_gizwits_entry(self, device: dict[str, Any]) -> ConfigFlowResult:
        # Another form may have added it since the list was made.
        self._async_abort_entries_match({CONF_CLOUD_DID: device["did"]})
        host = self._lan_data.get(CONF_HOST)
        # Use host:port as stable unique_id to avoid collisions from user-editable device names
        unique_id = (
            f"{host}:{self._lan_data.get(CONF_PORT, DEFAULT_PORT)}" if host else device["did"]
        )
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        name = device["name"] or host or PRODUCT_KEY_TO_MODEL_NAME.get(
            device["product_key"], device["did"]
        )
        return self.async_create_entry(
            title=f"Maxspect {name}",
            data={
                **self._lan_data,
                **self._account,
                CONF_CLOUD_DID: device["did"],
                CONF_CLOUD_PRODUCT_KEY: device["product_key"],
                CONF_CLOUD_DEVICE_NAME: device["name"],
                CONF_CLOUD_MAC: device["mac"],
            },
        )

    # ------------------------------------------------------------------
    # New password after the cloud refused the stored one
    # ------------------------------------------------------------------

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start when the cloud no longer accepts the stored login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password and check that it reaches the same device."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            data = {**entry.data, **user_input}
            # Every device: the product of an older entry may be one we do not know.
            devices = await self._async_list_devices(data, errors, every=True)
            did = entry.data.get(CONF_CLOUD_DID)
            product_key = entry.data.get(CONF_CLOUD_PRODUCT_KEY)
            products = {product_key} if product_key else GYRE_PRODUCT_KEYS
            if not errors and not any(
                dev["did"] == did if did else dev["product_key"] in products for dev in devices
            ):
                errors["base"] = "wrong_account"
            if not errors:
                changed = self.hass.config_entries.async_update_entry(entry, data=data)
                # The update listener of a running entry reloads it already.
                if not (changed and entry.update_listeners):
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        region = entry.data.get(CONF_CLOUD_REGION, DEFAULT_CLOUD_REGION)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CLOUD_PASSWORD): str,
                    vol.Optional(CONF_CLOUD_REGION, default=region): vol.In(REGIONS),
                }
            ),
            description_placeholders={"account": entry.data[CONF_CLOUD_USERNAME]},
            errors=errors,
        )


class MaxspectOptionsFlow(OptionsFlow):
    """Pump identification for the Gyre, clock and edition for the other devices."""

    @property
    def _device_type(self) -> str:
        return PRODUCT_KEY_TO_DEVICE_TYPE.get(
            self.config_entry.data.get(CONF_CLOUD_PRODUCT_KEY, ""), DEVICE_TYPE_GYRE
        )

    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Options of every cloud device but the Gyre."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        options = self.config_entry.options
        schema: dict[vol.Marker, Any] = {
            vol.Required("clock_sync", default=options.get("clock_sync", True)): bool,
        }
        if self._device_type == DEVICE_TYPE_LED_6CH:
            schema[vol.Required("edition", default=options.get("edition", "regular"))] = vol.In(
                {"regular": "Regular", "blue": "Blue"}
            )
        return self.async_show_form(step_id="device", data_schema=vol.Schema(schema))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self.config_entry.data.get(CONF_DEVICE_PROTOCOL) == DEVICE_PROTOCOL_ICV6:
            return self.async_abort(reason="options_not_supported")
        if self._device_type != DEVICE_TYPE_GYRE:
            return await self.async_step_device()
        models = {-1: "Automatic", 0: "XF330CE", 1: "XF350CE"}
        schema = {
                vol.Required(key, default=self.config_entry.options.get(key, -1)): vol.In(models)
                for key in ("model_a", "model_b")
        }
        schema[vol.Required("local_control", default=self.config_entry.options.get("local_control", DEFAULT_LOCAL_CONTROL))] = bool
        schema[vol.Optional("device_mac", default=self.config_entry.options.get("device_mac", ""))] = vol.Any(
            "", vol.Match(r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$"),
        )
        schema[vol.Optional("firmware_version", default=self.config_entry.options.get("firmware_version", ""))] = str
        data_schema = vol.Schema(schema)
        errors = {}
        if user_input is not None:
            try:
                validated = data_schema(user_input)
            except vol.Invalid as err:
                _LOGGER.warning("Invalid Gyre options: %s", err)
                errors["base"] = "invalid_options"
            else:
                return self.async_create_entry(title="", data=validated)
        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
        )

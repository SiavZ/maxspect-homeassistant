"""Data coordinator for Maxspect devices."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager, nullcontext, suppress
from datetime import datetime, timedelta
import logging
import asyncio
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from .gyre_program import decode_program, active_entry, decode_serial_number

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    MaxspectClient,
    MaxspectConnectionError,
    MaxspectDeviceState,
    MaxspectWriteStopped,
    _mode_from_report,
    _mode_matches_request,
    _report_confirms,
    changed_elsewhere,
    protection,
)
from .cloud import GizwitsCloudAuthError, GizwitsCloudClient, GizwitsCloudError
from .const import (
    CONF_CLOUD_DID,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_PRODUCT_KEY,
    CONF_CLOUD_REGION,
    CONF_CLOUD_USERNAME,
    DEFAULT_CLOUD_REGION,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_LOCAL_CONTROL,
    DEVICE_CONTROL,
    DEVICE_TYPE_GYRE,
    DOMAIN,
    GIZWITS_APP_ID,
    GYRE_PRODUCT_KEYS,
    MODE_FEED,
    MODE_OFF,
    MODE_ON,
    MODE_NAMES,
    PRODUCT_KEY_TO_DEVICE_TYPE,
)
from .devices import PRODUCTS
from .devices.base import Attrs, Changes, Product, refuse
from .devices.gyre import RUN_MODES, set_mode
from .devices.values import SECRET_NAMES, decode, decode_value, encode

_LOGGER = logging.getLogger(__name__)

# Seconds to suppress stale LAN push notifications after a cloud write.
# The device takes 1-5 s to receive and process cloud commands; old
# compact-telemetry pushes arriving in that window would otherwise flip
# is_on back to the pre-write value.
_WRITE_COOLDOWN = 8.0

# Seconds a sent value wins over a poll that still says something else.
_HOLD = 20.0

_CLOCK_INTERVAL = timedelta(days=1)
_CLOCK_RETRY = timedelta(hours=1)

_NO_PRODUCT = Product(
    entities=(),
    is_on=lambda attrs: None,
    power=lambda attrs, on: refuse("Power control is not supported for this device."),
)


class MaxspectCoordinator(DataUpdateCoordinator[MaxspectDeviceState]):
    """Coordinator to manage fetching Maxspect device data."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
            config_entry=entry,
        )
        product_key = entry.data.get(CONF_CLOUD_PRODUCT_KEY)
        if product_key and product_key not in PRODUCT_KEY_TO_DEVICE_TYPE:
            _LOGGER.warning("Unknown product key %s: treating the device as a Gyre pump", product_key)
        self.product = PRODUCTS.get(self.device_type, _NO_PRODUCT)
        # What the product modules work with: reported values, sent values, keys that start with "_".
        self.attrs: dict[str, Any] = {}
        self.online = True
        # Sent value, until when it is shown, and the values from before that a late report can still have.
        self._held: dict[str, tuple[Any, float, list[Any]]] = {}
        self._memory: dict[str, Any] = {}
        # Pump values that are shown but do not come from the pump: read from disk, or only sent.
        self._unreported: set[str] = set()
        # When the pump itself reported a value last (monotonic), and the same by the clock that can be set.
        self._pushed_at: dict[str, float] = {}
        self._pushed_wall: dict[str, float] = {}
        # When a mode was last sent to the pump through the cloud (monotonic).
        self._mode_sent_at: float = -1
        # The mode of the pump that the pump or a poll of the cloud told last, and when.
        self._told_mode: tuple[float, int | None] = (-1, None)
        self._mode_read: asyncio.Task[tuple[dict[str, Any], float | None]] | None = None
        self._cancel_follow_up: CALLBACK_TYPE | None = None
        self._shown_info: dict[str, str] = {}
        self._clock_due: datetime | None = None
        self._clock_offset: timedelta | None = None
        self._clock_step = 0.0

        # Only the Gyre ever connects; for the others this holds the state.
        self.client = MaxspectClient(
            host=entry.data.get(CONF_HOST, ""),
            port=entry.data.get(CONF_PORT, DEFAULT_PORT),
            polling=self.device_type == DEVICE_TYPE_GYRE,
        )
        self.client.set_update_callback(self._on_device_push)
        self._program_store = Store(hass, 1, f"maxspect_program_{entry.entry_id}")
        self.saved_settings: dict = {}
        self.settings_received: dict = {}
        self.refresh_status = "Saved values; awaiting device report"
        self._program_refresh_lock = asyncio.Lock()
        self._control_lock = asyncio.Lock()
        self._writes = 0
        self._refused_since: float | None = None  # first failed poll request since the last success
        self._reported_at: dict[str, tuple[Any, float]] = {}  # each value of the cloud, and when a poll first found it
        self._local_pending_mode: int | None = None
        self._program_generation = 0
        self._cloud_ready = False
        self._cloud_login_lock = asyncio.Lock()
        self._login_error: GizwitsCloudAuthError | None = None

        for dp_id, field_name in ((20, "model_a"), (21, "model_b")):
            model = entry.options.get(field_name, -1)
            if model in (0, 1):
                setattr(self.client.state, field_name, model)
                self.client.state._initialized_models.add(dp_id)
        self.client.state._model_initialized = self.client.state._initialized_models == {20, 21}

        # Monotonic deadline below which stale LAN pushes are suppressed.
        self._write_lock_until: float = 0.0
        # The mode value written by the last cloud command (used to reapply
        # the optimistic state when a stale LAN push arrives during cooldown).
        self._pending_mode: int = MODE_ON
        # The modes from before the writes of this cooldown: only a report of these can be stale.
        self._stale_modes: set[int] = set()

        # Cloud client for write operations (may be None for legacy entries)
        self.cloud: GizwitsCloudClient | None = None
        self._cloud_did: str = entry.data.get(CONF_CLOUD_DID, "")
        if CONF_CLOUD_USERNAME in entry.data:
            self.cloud = GizwitsCloudClient(
                app_id=GIZWITS_APP_ID,
                username=entry.data[CONF_CLOUD_USERNAME],
                password=entry.data[CONF_CLOUD_PASSWORD],
                region=entry.data.get(CONF_CLOUD_REGION, DEFAULT_CLOUD_REGION),
                session=async_get_clientsession(hass),
            )

    @property
    def device_type(self) -> str:
        """Return the device type derived from the stored product key."""
        pk = self.config_entry.data.get(CONF_CLOUD_PRODUCT_KEY, "")
        return PRODUCT_KEY_TO_DEVICE_TYPE.get(pk, DEVICE_TYPE_GYRE)

    def _on_device_push(self) -> None:
        report = self.client.last_report_attrs
        self._end_holds(report)
        # A value that is still held is a late report from before the write.
        names = report.keys() - self._held.keys()
        self._remember_settings({name: report[name] for name in names})
        reported_mode = _mode_from_report(report)
        if (
            self._local_pending_mode is not None and reported_mode is not None
            and _mode_matches_request(self._local_pending_mode, reported_mode)
        ):
            self._pending_mode = self.client.state.mode
            self._write_lock_until = 0.0
        if reported_mode is not None:
            names.add("Mode")
        if time.monotonic() < self._write_lock_until:
            state = self.client.state
            if reported_mode is not None and self._mode_counts(reported_mode, self._pending_mode):
                # Device confirmed our write via LAN, or somebody turned it off or feeds — lift cooldown early.
                _LOGGER.debug(
                    "Device reported mode=%d after mode=%d, lifting write cooldown",
                    reported_mode, self._pending_mode,
                )
                self._write_lock_until = 0.0
            else:
                # Stale push — re-apply the pending state so the shared state
                # object stays consistent with the optimistic update.
                _LOGGER.debug(
                    "Suppressing stale LAN push (mode=%d), reapplying pending mode=%d",
                    state.mode, self._pending_mode,
                )
                state.mode = state.generic_attrs["Mode"] = self._pending_mode
                state.is_on = self._pending_mode != MODE_OFF
                names.discard("Mode")
        self._unreported -= names & report.keys()
        self._pushed_at.update(dict.fromkeys(names, time.monotonic()))
        self._pushed_wall.update(dict.fromkeys(names, time.time()))
        if "Mode" in names:
            self._told_mode = (time.monotonic(), self.client.reported_mode)
        self.async_set_updated_data(self.client.state)

    def _mode_counts(self, reported: int, sent: int) -> bool:
        """After a mode was sent: the pump confirms it, or somebody turned the pump off or feeds."""
        return _mode_matches_request(sent, reported) or (
            reported in (MODE_FEED, MODE_OFF) and reported not in self._stale_modes
        )

    async def async_cloud_login(self) -> None:
        """Log in to the cloud and discover the device if needed."""
        if self.cloud is None:
            return
        await self.cloud.async_login()
        if not self._cloud_did:
            product_key = self.config_entry.data.get(CONF_CLOUD_PRODUCT_KEY)
            self._cloud_did = await self.cloud.async_discover_device(
                frozenset({product_key}) if product_key else GYRE_PRODUCT_KEYS
            )
        else:
            # Store the known DID so control works without discovery
            self.cloud.did = self._cloud_did
        self._cloud_ready = True

    async def _ensure_cloud_ready(self) -> None:
        if self.cloud is None:
            raise GizwitsCloudError("Cloud credentials not configured")
        seen = self._login_error
        async with self._cloud_login_lock:
            # Calls that waited here get the refusal too, so that a wrong password is sent only once.
            if self._login_error is not seen:
                raise self._login_error
            if not self._cloud_ready:
                try:
                    await self.async_cloud_login()
                except GizwitsCloudAuthError as err:
                    self._login_error = err
                    raise

    async def async_set_mode(self, mode: int) -> None:
        """Change the mode of the pump. Power off ends the write that runs and those that wait."""
        if type(mode) is not int or mode not in MODE_NAMES:
            _LOGGER.error("Unsupported Gyre mode: %r", mode)
            raise ValueError("Unsupported Gyre mode")
        with self.client.power_off() if mode == MODE_OFF else nullcontext():
            if mode == MODE_OFF and self._mode_read:
                self._mode_read.cancel()
            # Without a duration from the pump, also not an old one: the longest it can have.
            minutes = self.saved_settings.get("Time_Feed", 120)
            try:
                await self.async_write(lambda attrs: set_mode({"Time_Feed": minutes, **attrs}, mode))
            except GizwitsCloudError as err:
                if mode != MODE_FEED:
                    raise
                raise HomeAssistantError(
                    f"{str(err).rstrip('.')}. The pumps may pause all the same. Then resume them yourself: "
                    "Home Assistant will not do it."
                ) from err
            finally:
                # It may have waited longer than the unload did: do not leave its connection open.
                if mode == MODE_OFF and self._shutdown_requested:
                    await self.client.async_disconnect()

    @property
    def _pump_mode(self) -> int | None:
        """The mode the pump reported last, or the one that was sent through the cloud after that."""
        state = self.client.state
        return state.mode if state.mode in (MODE_FEED, MODE_OFF) else state.generic_attrs.get("Mode")

    # -- Described entities and actions ---------------------------------

    def _raw_attrs(self) -> Mapping[str, Any]:
        """The values, as the cloud or the pump writes them, that `attrs` is made from."""
        state = self.client.state
        if self.device_type != DEVICE_TYPE_GYRE:
            return state.generic_attrs
        raw = {name: value for name, value in state.generic_attrs.items() if name not in self._unreported}
        # Off and feeding protect the pump, so telemetry alone is enough for them. Its "on" does not say
        # which run mode, only that an earlier off or feeding is over.
        if state.mode in (MODE_FEED, MODE_OFF):
            raw["Mode"] = state.mode
        elif raw.get("Mode") not in RUN_MODES and (
            "Mode" in raw or self._pushed_at.get("Mode", -1) > self._mode_sent_at
        ):
            raw["Mode"] = MODE_ON
        return raw

    @callback
    def async_update_listeners(self) -> None:
        self._rebuild_attrs()
        self._update_device_info()
        super().async_update_listeners()

    def _update_device_info(self) -> None:
        """The first answer of the cloud can lack the model, the serial number or the firmware."""
        info = self.product.info(self.attrs)
        if info != self._shown_info and self._update_device(**info):
            self._shown_info = info

    def _update_device(self, **info: str) -> bool:
        registry = dr.async_get(self.hass)
        own = (DOMAIN, self.config_entry.unique_id or self.client.host)
        for device in dr.async_entries_for_config_entry(registry, self.config_entry.entry_id):
            if own in device.identifiers:
                registry.async_update_device(device.id, **info)
                return True
        return False

    def _rebuild_attrs(self) -> None:
        # Without a poll nothing newer than the sent value is known. The pump reports by itself.
        if self.device_type == DEVICE_TYPE_GYRE:
            self._end_holds({})
        self.attrs = {
            **decode(self.product, self._raw_attrs()),
            **{name: value for name, (value, _, _) in self._held.items()},
            **self._memory,
            "_edition": self.config_entry.options.get("edition", "regular"),
            "_held": list(self._held),
        }
        if self.config_entry.pref_disable_polling:
            self.attrs["_polling_off"] = True
        if values := self.product.remember(self.attrs):
            self._remember(values)
            self._plan_follow_up({})

    def _remember(self, values: Mapping[str, Any]) -> None:
        """Keep "_" keys, also across restarts."""
        self.attrs.update(values)
        if any(name not in self._memory or self._memory[name] != value for name, value in values.items()):
            self._memory.update(values)
            self._save_soon()

    def _end_holds(self, reported: Mapping[str, Any]) -> None:
        """A hold ends after some seconds, or with a report that is not one from before the write."""
        now = time.monotonic()
        self._held = {
            name: (value, until, older) for name, (value, until, older) in self._held.items()
            if until > now and not (
                name in reported and self._is_news(name, decode_value(self.product, name, reported[name]), value, older)
            )
        }

    def _is_news(self, name: str, reported: Any, sent: Any, older: Collection[Any]) -> bool:
        """Whether a report counts after a write: it has the sent value, or one that is not from before."""
        def same(value: Any) -> bool:
            # The pump can write the same program in another form.
            return _report_confirms(name, value, reported) if self.device_type == DEVICE_TYPE_GYRE else value == reported

        return same(sent) or reported is not None and bool(older) and not any(map(same, older))

    async def async_write(self, build: Callable[[Attrs], Changes | None]) -> None:
        """Send what `build` makes of the newest known values, one write at a time."""
        sent: dict[str, Any] = {}
        unloaded = self._shutdown_requested
        async with self._control_lock:
            # Waited here while the entry was unloaded: what this write remembers would be lost.
            # A power off remembers nothing, and it must not get lost.
            if unloaded or self._shutdown_requested and not self.client.turning_off:
                raise HomeAssistantError("The integration was just reloaded. Try again.")
            self._rebuild_attrs()
            before = self.attrs
            # The cloud and the pump can still tell the values from before the writes of a moment ago.
            known = [before, *({name: one} for name, (_, _, older) in self._held.items() for one in older)]
            changes = build(before)
            if changes is None:
                return
            calls = changes if isinstance(changes, list) else [changes]
            wires = [encode(self.product, call) for call in calls]
            undo: dict[str, Any] = {}
            try:
                for call, wire in zip(calls, wires):
                    if self._shutdown_requested and not self.client.turning_off:
                        raise HomeAssistantError("The integration was reloaded before everything was sent.")
                    if wire:
                        with self._reauth_on_wrong_login():
                            await self._async_send(wire, known)
                        undo = {}
                    else:
                        undo |= {name: self._memory.get(name) for name in call}
                    self._remember({name: value for name, value in call.items() if name.startswith("_")})
                    sent.update(call)
                self._keep_model_choice(before, sent)
            except (GizwitsCloudError, HomeAssistantError) as err:
                if undo and (isinstance(err, GizwitsCloudAuthError) or getattr(err, "code", None)):
                    # Refused for certain: forget what was stored for the step that did not happen.
                    kept = {**self._memory, **undo}
                    self._memory = {name: value for name, value in kept.items() if value is not None}
                    self._save_soon()
                stopped = not isinstance(err, GizwitsCloudError)
                if text := await self._async_restore_run_mode(before.get("Mode"), sent, stopped):
                    raise HomeAssistantError(f"{str(err).rstrip('.')}.{text}") from err
                raise
            finally:
                self._writes += 1
                if sent:
                    self.async_update_listeners()
                    self._plan_follow_up(sent)

    async def _async_send(self, wire: dict[str, Any], known: Iterable[Mapping[str, Any]] | None = None) -> None:
        """Called under the control lock.

        `known` is what the values were made from, see changed_elsewhere(). Without it they are not held.
        """
        if self.device_type == DEVICE_TYPE_GYRE:
            await self._async_send_gyre(wire, known or ())
            return
        await self._ensure_cloud_ready()
        await self.cloud.async_set_attrs(wire, did=self._cloud_did)
        if known is not None:
            self._hold(wire, known)

    async def _async_send_gyre(self, wire: dict[str, Any], known: Iterable[Mapping[str, Any]]) -> None:
        """Send over the LAN when that is selected, else or after that through the cloud."""
        changes = decode(self.product, wire)
        mode = changes.get("Mode")
        only_mode = len(changes) == 1 and mode is not None
        started = time.monotonic()
        told_before = self._told_mode
        lan_failed = False
        if mode == MODE_FEED:
            self._pushed_at.pop("Countdown_Feed", None)  # the pump keeps the one of the last feeding
        if self.config_entry.options.get("local_control", DEFAULT_LOCAL_CONTROL):
            self._local_pending_mode = mode
            try:
                if only_mode:
                    await self.client.async_set_mode(mode)
                else:
                    await self.client.async_write_attrs(changes, known)
            except MaxspectWriteStopped as err:
                raise HomeAssistantError(str(err)) from err
            except (MaxspectConnectionError, OSError) as err:
                _LOGGER.warning("LAN control failed; trying cloud: %s", err)
                lan_failed = True
            else:
                if mode is not None:
                    self._pending_mode = self.client.state.mode
                    self._write_lock_until = 0.0
                # Confirmed, also when it is the value from before an earlier write.
                for name in changes:
                    self._held.pop(name, None)
                self._unreported -= changes.keys()
                self._remember_settings(
                    {name: value for name, value in self.client.state.generic_attrs.items() if name in changes}
                )
                self.async_set_updated_data(self.client.state)
                return
            finally:
                self._local_pending_mode = None
        if self.cloud is None:
            _LOGGER.error("Cloud control unavailable: credentials not configured")
            raise GizwitsCloudError("Cloud credentials not configured")
        guarded = changes != {"Mode": MODE_OFF}
        status: Mapping[str, Any] = {}
        age: float | None = None
        if guarded:
            self._stop_if_turning_off()
            try:
                status, age = await self._async_status_before_cloud_write(lan_failed)
            except GizwitsCloudError:
                if protection(None, changes):
                    raise  # only power on does not need to know
            else:
                told_before = self._told_mode

        def mode_now() -> int | None:
            return status.get("Mode") if self._told_mode is told_before else self._told_mode[1]

        def check() -> None:
            """Directly before each request: somebody may have changed something during the one before."""
            if mode is not None:
                if time.monotonic() >= self._write_lock_until:
                    self._stale_modes.clear()
                self._stale_modes.add(self.client.state.mode)
            if not guarded:
                return
            self._stop_if_turning_off()
            if self._shutdown_requested:
                raise HomeAssistantError("The integration was just reloaded. Try again.")
            reported = decode(self.product, self._raw_attrs())
            if text := (
                protection(mode_now(), changes)
                or changed_elsewhere(changes, status, known) or changed_elsewhere(changes, reported, known)
            ):
                raise HomeAssistantError(text)

        # Else the start of the feeding did arrive over the LAN, and only the pump's answer got lost.
        if not (lan_failed and self.client.write_sent and mode == mode_now() == MODE_FEED):
            await self._ensure_cloud_ready()
            check()
            self.client.expect_models(changes)  # before the request: the pump can report sooner than the cloud answers
            try:
                if only_mode:
                    await self.cloud.async_set_mode(mode, did=self._cloud_did, check=check)
                else:
                    await self.cloud.async_set_attrs(wire, did=self._cloud_did, check=check)
            except GizwitsCloudError as err:
                _LOGGER.error("Cloud control failed: %s", err)
                raise
        if mode is not None:
            self._mode_sent_at = time.monotonic()
        if mode == MODE_FEED and "Time_Feed" in status:
            # The pump took the command from the cloud, so the duration that the cloud has is not an old one.
            self._take_cloud_status({"Time_Feed": status["Time_Feed"]}, started, age)
        self._remember_settings({name: value for name, value in wire.items() if name == "Time_Feed"}, fresh=False)
        state = self.client.state
        # What the pump reported meanwhile counts already.
        during = {name: state.generic_attrs.get(name) for name in changes if self._pushed_at.get(name, -1) >= started}
        self._hold(wire, known)
        self._end_holds(during)
        told = during.keys() - self._held.keys() - {"Mode"}
        when, told_mode = self._told_mode
        if mode is not None and when >= started and self._mode_counts(told_mode, mode):
            told.add("Mode")
        if (
            not lan_failed and mode is not None and "Mode" not in self._unreported
            and status.get("Mode") == self.client.live_mode == mode
        ):
            told.add("Mode")  # the open LAN connection told this mode before, and a pump need not repeat it
        self._unreported.update(changes.keys() - told)
        if "Mode" in told:
            self._write_lock_until = 0.0
        elif mode is not None:
            # Suppress stale LAN pushes until the device confirms the new mode.
            self._pending_mode = mode
            self._write_lock_until = time.monotonic() + _WRITE_COOLDOWN
            # Optimistic state update so the UI reflects the change immediately.
            state.mode = mode
            state.is_on = mode != MODE_OFF
            state.generic_attrs["Mode"] = mode
            if mode == MODE_FEED:
                state.generic_attrs.pop("Countdown_Feed", None)
        self.async_set_updated_data(state)

    async def _async_status_before_cloud_write(self, lan_failed: bool) -> tuple[Mapping[str, Any], float | None]:
        """A mode remembered from an earlier connection could start a pump that is off by now.

        With the age of the cloud's answer, if the cloud was asked.
        """
        started = time.monotonic()
        if started < self._write_lock_until:
            return {"Mode": self._pump_mode}, None  # just sent from here, nobody else shows it yet

        # After a failed LAN write the connection may be dead without a sign of it.
        if not lan_failed and (mode := self.client.live_mode) is not None:
            return {"Mode": mode}, None
        # A task of its own, because a power off must not wait for the answer.
        self._mode_read = read = self.hass.async_create_task(self._async_cloud_attrs())
        try:
            await asyncio.wait({read})
        finally:
            self._mode_read = None
            read.cancel()
        if read.cancelled():
            raise HomeAssistantError("The pump is being turned off.")
        # Only looked at: without a connection to the pump the cloud keeps values from long ago.
        status, age = read.result()
        mode = _mode_from_report(status)
        if mode is not None and "Mode" in self._newer_than_cloud(mode, started):
            mode = self._told_mode[1]
        return {**decode(self.product, status), "Mode": mode}, age

    def _stop_if_turning_off(self) -> None:
        if self.client.turning_off:
            raise HomeAssistantError("The pump is being turned off.")

    async def _async_restore_run_mode(self, before: int | None, sent: Mapping[str, Any], stopped: bool) -> str:
        """A later step of a pump write failed: go back to the run mode from before. What to tell the user.

        Not when the step was stopped because of a change made elsewhere: that one counts.
        """
        mode = sent.get("Mode")
        if (
            self.device_type != DEVICE_TYPE_GYRE or mode == before
            or mode not in RUN_MODES or before not in RUN_MODES
            or self.client.turning_off or self._pump_mode != mode
        ):
            return ""
        try:
            if stopped or self._shutdown_requested:
                raise HomeAssistantError
            await self._async_send({"Mode": before})
        except (GizwitsCloudError, HomeAssistantError):
            return f" The run mode of the pump is now {RUN_MODES[mode]}."
        return f" The run mode of the pump is {RUN_MODES[before]} again."

    def _keep_model_choice(self, before: Attrs, sent: Mapping[str, Any]) -> None:
        """A model in the options wins over the pump's report, so a newly chosen one goes there too."""
        options = self.config_entry.options
        chosen = {
            option: sent[name] for name, option in (("Model_A", "model_a"), ("Model_B", "model_b"))
            if name in sent and sent[name] != before.get(name) and options.get(option, -1) in (0, 1)
        }
        if chosen:
            self.hass.config_entries.async_update_entry(self.config_entry, options={**options, **chosen})

    def _hold(self, wire: dict[str, Any], known: Iterable[Mapping[str, Any]]) -> None:
        """Show the sent values until the device reports them, or something else that is new."""
        wire = {name: value for name, value in wire.items() if name not in self.product.momentary}
        until = time.monotonic() + _HOLD
        for name, value in decode(self.product, wire).items():
            older = [one[name] for one in known if name in one]
            if name in self._held:
                older.append(self._held[name][0])
            self._held[name] = (value, until, older)
        # The pump's own values change only when it reports them.
        if self.device_type != DEVICE_TYPE_GYRE:
            self.client.state.generic_attrs.update(wire)

    def _plan_follow_up(self, sent: dict[str, Any], at_least: float = 0) -> None:
        if self._shutdown_requested or (later := self.product.follow_up(self.attrs, sent)) is None:
            return
        seconds, build = later

        async def _run() -> None:
            try:
                await self.async_write(build)
            except (GizwitsCloudError, HomeAssistantError) as err:
                _LOGGER.warning("The later write that ends an earlier one failed: %s", err)
            if self._cancel_follow_up is None:  # failed, or not due because the clock was set back
                self._plan_follow_up({}, 60)

        @callback
        def _start(_now: datetime) -> None:
            self._cancel_follow_up = None
            # A background task of the entry is cancelled when the entry unloads.
            self.config_entry.async_create_background_task(self.hass, _run(), "maxspect_follow_up")

        if self._cancel_follow_up:
            self._cancel_follow_up()
        self._cancel_follow_up = async_call_later(self.hass, max(seconds, at_least), _start)

    @contextmanager
    def _reauth_on_wrong_login(self) -> Iterator[None]:
        try:
            yield
        except GizwitsCloudAuthError:
            self.config_entry.async_start_reauth(self.hass)
            raise

    # -- Cloud polling of everything but the pump ------------------------

    async def _async_poll_cloud(self) -> None:
        try:
            await self._ensure_cloud_ready()
            try:
                self.online = await self.cloud.async_is_online(did=self._cloud_did) is not False
            except GizwitsCloudAuthError:
                raise
            except GizwitsCloudError as err:
                self.online = True  # not known counts as online
                _LOGGER.debug("Online state not received: %s", err)
            if not self.online:
                self._clock_due = None
            # Read last, so that the request below acts on new values.
            writes = self._writes
            reported, _ = await self._async_cloud_attrs()
        except GizwitsCloudAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GizwitsCloudError as err:
            raise UpdateFailed(str(err)) from err
        if not reported:
            raise UpdateFailed("The cloud has no values of this device yet")
        self._end_holds(reported)
        now = time.monotonic()
        self._reported_at = {
            name: old if (old := self._reported_at.get(name)) and old[0] == value else (value, now)
            for name, value in reported.items()
        }
        # A late report of the old value must not come back when the hold ends.
        self.client.state.generic_attrs.update(
            {name: value for name, value in reported.items() if name not in self._held}
        )
        self._rebuild_attrs()

        try:
            if self.online:
                await self._async_sync_clock()
            # After a write that ended since the read, also one whose answer got lost, the next poll decides.
            now = time.monotonic()
            refused_for = 0 if self._refused_since is None else now - self._refused_since
            same_for = {name: now - when for name, (_, when) in self._reported_at.items()}
            if await self._async_request(
                lambda attrs: self.product.poll(
                    {
                        **attrs, "_reported": reported, "_online": self.online, "_refused_for": refused_for,
                        "_same_for": same_for,
                    }
                ) if self._writes == writes else None
            ):
                self._refused_since = None
        except (GizwitsCloudError, HomeAssistantError) as err:
            if self._refused_since is None:
                self._refused_since = time.monotonic()
            _LOGGER.warning("Request to the device failed: %s", err)

    async def _async_cloud_attrs(self) -> tuple[dict[str, Any], float | None]:
        """The values in the cloud, and for how many seconds the cloud had not heard from the device."""
        await self._ensure_cloud_ready()
        data = await self.cloud.async_get_device_status(did=self._cloud_did)
        attrs = {name: value for name, value in (data.get("attr") or {}).items() if name not in SECRET_NAMES}
        return attrs, data.get("age")

    async def _async_request(self, build: Callable[[Attrs], Changes | None]) -> bool:
        """Send what `build` makes of the newest known values. It is neither held nor shown. True: something went out.

        Of a list, what comes before a call is kept also when that call fails.
        """
        sent = False
        async with self._control_lock:
            if self._shutdown_requested:
                return False
            self._rebuild_attrs()
            changes = build(self.attrs) or []
            for call in changes if isinstance(changes, list) else [changes]:
                if wire := encode(self.product, call):
                    await self._async_send(wire)
                    sent = True
                self._remember({name: value for name, value in call.items() if name.startswith("_")})
        return sent

    async def _async_sync_clock(self) -> None:
        if self.product.clock is None or not self.config_entry.options.get("clock_sync", True):
            return
        now = dt_util.now()
        step = time.time() - time.monotonic()  # jumps when Home Assistant's own clock is set
        if (
            self._clock_due and now < self._clock_due and now.utcoffset() == self._clock_offset
            and abs(step - self._clock_step) < 60
        ):
            return
        self._clock_step = step
        self._clock_offset = now.utcoffset()
        self._clock_due = now + _CLOCK_RETRY
        await self._async_request(lambda attrs: self.product.clock(dt_util.now()))
        self._clock_due = now + _CLOCK_INTERVAL

    # -- Gyre status -----------------------------------------------------

    async def async_seed_from_cloud(self, *, fallback: bool = False) -> None:
        """Fetch the latest pump data from the cloud and seed state."""
        if self.cloud is None:
            if fallback:
                raise GizwitsCloudError("Cloud fallback is not configured")
            return
        started = time.monotonic()
        try:
            with self._reauth_on_wrong_login():
                attrs, age = await self._async_cloud_attrs()
        except GizwitsCloudError as err:
            _LOGGER.warning("Cloud status fetch failed: %s", err)
            if fallback:
                raise
            return

        if not attrs:
            _LOGGER.debug(
                "Cloud status for did=%s returned no new attributes",
                self._cloud_did,
            )
            if fallback:
                raise GizwitsCloudError("Cloud fallback returned no status attributes")
            return

        self._take_cloud_status(attrs, started, age, everything=fallback)
        if fallback and _mode_from_report(attrs) is None:
            raise GizwitsCloudError("Cloud fallback did not return a valid operating mode")

    def _newer_than_cloud(self, mode: int | None, started: float) -> set[str]:
        """What the pump said, or was told through the cloud, since shortly before the request of `started`.

        The cloud can be some seconds behind both. `mode` is the one in its answer.
        """
        lately = started - _WRITE_COOLDOWN
        newer = {name for name, when in self._pushed_at.items() if when >= lately}
        # In doubt the mode that protects hands in the tank counts.
        if mode == MODE_OFF or mode == MODE_FEED and self._told_mode[1] != MODE_OFF:
            newer.discard("Mode")
        if self._mode_sent_at > lately:
            newer.add("Mode")
        return newer

    def _take_cloud_status(
        self, attrs: dict[str, Any], started: float, age: float | None, *, everything: bool = True
    ) -> None:
        """Use what the cloud answered to a request of `started`.

        `age`: for how many seconds the cloud had not heard from the pump, by that same answer.
        """
        state = self.client.state
        self._end_holds(attrs)
        newer = self._held.keys() | self._newer_than_cloud(_mode_from_report(attrs), started)
        if not everything:
            newer |= self.client.received_attribute_names - self._unreported
        # A pump without a connection to the cloud leaves old values there. What it told here clearly later
        # stays, an off or a feeding in the old copy included. Not what was sent since: the pump did not tell that.
        if age is not None:
            now, wall = time.monotonic(), time.time()
            newer |= {
                name for name, when in self._pushed_at.items()
                # The larger age of both clocks: one stands still while the computer sleeps, the other can be set.
                if max(now - when, wall - self._pushed_wall[name]) + _WRITE_COOLDOWN < age
            } - {
                # A mode that was only sent, until the pump tells one, be it only "on", "off" or "feeding".
                name for name in self._unreported
                if name != "Mode" or self._pushed_at.get("Mode", -1) <= self._mode_sent_at
            }
        if self._memory.get("_feeding_until") and "Countdown_Feed" in self._pushed_at:
            # The end of the feeding started here follows the countdown that the pump told during it. The cloud
            # can still have the one of an earlier feeding, or an old duration, in a copy that is new otherwise.
            newer |= {"Countdown_Feed", "Time_Feed"}
            if everything:
                state.generic_attrs.pop("Countdown_Feed", None)  # without the LAN it would stand still
        if "Mode" in newer:
            newer.add("Bak24")  # it has a mode too
        attrs = self.client.apply_attributes({key: value for key, value in attrs.items() if key not in newer})
        self._unreported -= attrs.keys()
        if (mode := _mode_from_report(attrs)) is not None:
            self._told_mode = (time.monotonic(), mode)
        self._remember_settings(attrs, fresh=False)
        _LOGGER.debug("Seeded Gyre state from cloud: mode=%d is_on=%s", state.mode, state.is_on)
        self.async_set_updated_data(state)

    async def async_initialize(self) -> MaxspectDeviceState:
        state = await self._async_first_status()
        self._rebuild_attrs()
        # What was planned before a restart.
        self._plan_follow_up({})
        return state

    async def _async_first_status(self) -> MaxspectDeviceState:
        if self.device_type != DEVICE_TYPE_GYRE:
            return await self._async_update_data()
        try:
            await self.client.async_connect()
        except MaxspectConnectionError as err:
            return await self._async_cloud_fallback(err)
        return await self._async_update_data()

    async def _async_cloud_fallback(self, reason: Exception) -> MaxspectDeviceState:
        _LOGGER.warning("LAN status unavailable; using cloud fallback: %s", reason)
        try:
            await self.async_seed_from_cloud(fallback=True)
        except GizwitsCloudError as err:
            # Not ConfigEntryAuthFailed: that would also stop the attempts to reach the pump over the LAN.
            raise UpdateFailed(f"LAN and cloud status unavailable: {reason}; {err}") from err
        return self.client.state

    async def async_load_settings(self) -> None:
        """Restore configuration, never old live telemetry or error flags."""
        saved = await self._program_store.async_load() or {}
        self.saved_settings = saved.get("settings", {})
        self.settings_received = saved.get("received", {})
        self._memory = saved.get("memory", {})
        if self.device_type == DEVICE_TYPE_GYRE:
            # As after a feeding start: the first countdown that comes can be an old one of the cloud.
            self._memory.pop("_countdown_before", None)
        self._unreported.update(self.client.apply_attributes(self.saved_settings))

    def _stored(self) -> dict[str, Any]:
        return {
            "settings": self.saved_settings, "received": self.settings_received, "memory": self._memory,
        }

    def _save_soon(self) -> None:
        # After a reload the file belongs to the next coordinator.
        if not self._shutdown_requested:
            self._program_store.async_delay_save(self._stored, 2)

    def _remember_settings(self, attrs: dict, *, fresh: bool = True) -> None:
        changed = False
        for key in ("Manual", "Auto", "Time_Feed", "Model_A", "Model_B", "Version_Firmware", "Serial_Number", "Wash"):
            if key not in attrs:
                continue
            value = attrs[key]
            if key in ("Manual", "Auto") and not decode_program(value, scheduled=key == "Auto"):
                _LOGGER.debug("Ignoring invalid or empty %s program", key)
                continue
            ranges = {"Time_Feed": (5, 120), "Model_A": (0, 1), "Model_B": (0, 1),
                      "Wash": (0, 100), "Version_Firmware": (0, 255)}
            if key in ranges and (
                type(value) is not int or not ranges[key][0] <= value <= ranges[key][1]
            ):
                _LOGGER.warning("Not saving invalid %s", key)
                continue
            if key == "Serial_Number":
                serial = decode_serial_number(value)
                if serial is None:
                    continue
                self._update_device(serial_number=serial)
            self.saved_settings[key] = value
            if fresh:
                self.settings_received[key] = dt_util.utcnow().isoformat()
                if key == "Auto":
                    self._program_generation += 1
            changed = True
        if changed:
            self._save_soon()

    @property
    def countdown_is_of_this_feeding(self) -> bool:
        """Require LAN status and, while our timer runs, a countdown reported since the command. It may still be old."""
        return self.client.lan_status_available and (not self._memory.get("_feeding_until") or "Countdown_Feed" in self._pushed_at)

    def current_program_entry(self) -> dict | None:
        state = self.client.state
        if state.mode == 0:
            entries = decode_program(self.saved_settings.get("Manual"), scheduled=False)
            return entries[0] if entries else None
        if state.mode != 1:
            return None
        # Advance the last reported controller clock by elapsed monotonic time.
        clock = self.client.controller_time_now()
        if clock is None:
            clock = dt_util.now()
        return active_entry(decode_program(self.saved_settings.get("Auto"), scheduled=True), clock.hour * 60 + clock.minute)

    async def async_refresh_program(self) -> None:
        """Request a fresh report; never clear saved data on missing responses."""
        async with self._program_refresh_lock:
            before = self._program_generation
            self.refresh_status = "Requesting schedule from controller"
            self.async_set_updated_data(self.client.state)
            try:
                await self.client.async_request_full_status()
                for _ in range(10):
                    await asyncio.sleep(1)
                    if self._program_generation != before:
                        break
                # The pump does not always answer with everything.
                await self.async_seed_from_cloud()
                self.refresh_status = (
                    "Schedule received from controller" if self._program_generation != before
                    else "No schedule received from controller; showing the last known one"
                )
            except (MaxspectConnectionError, OSError) as err:
                self.refresh_status = "Refresh failed; saved values retained"
                _LOGGER.warning("Program refresh failed: %s", err)
                self.async_set_updated_data(self.client.state)
                raise UpdateFailed(f"Program refresh failed: {err}") from err
            finally:
                await self._async_close_after_unload()
            self.async_set_updated_data(self.client.state)

    async def _async_close_after_unload(self) -> None:
        """A request that outlives the unload can have connected after it: do not leave that connection open."""
        if self._shutdown_requested:
            # Not under a write that the unload waits for.
            async with self._control_lock:
                await self.client.async_disconnect()

    async def async_set_power(self, on: bool) -> None:
        """Turn the device on or off."""
        if self.device_type != DEVICE_TYPE_GYRE:
            await self.async_write(lambda attrs: self.product.power(attrs, on))
            return
        if self.cloud is None and not self.config_entry.options.get("local_control", DEFAULT_LOCAL_CONTROL):
            raise GizwitsCloudError("Cloud credentials not configured")
        # The pump uses the cooldown and the optimistic LAN path.
        await self.async_set_mode(DEVICE_CONTROL[DEVICE_TYPE_GYRE]["on" if on else "off"])

    async def _async_update_data(self) -> MaxspectDeviceState:
        if self.device_type == DEVICE_TYPE_GYRE:
            try:
                if not self.client.connected:
                    await self.client.async_connect()
                return await self.client.async_request_status()
            except (MaxspectConnectionError, OSError) as err:
                if time.monotonic() < self._write_lock_until:
                    _LOGGER.warning("LAN unavailable during command cooldown: %s", err)
                    return self.client.state
                return await self._async_cloud_fallback(err)
            finally:
                await self._async_close_after_unload()  # an update asked for by hand
        await self._async_poll_cloud()
        return self.client.state

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        if self._cancel_follow_up:
            self._cancel_follow_up()
            self._cancel_follow_up = None
        # A write that runs ends after its current step. What it remembers belongs in the file.
        with suppress(TimeoutError):
            async with asyncio.timeout(30), self._control_lock:
                pass
        try:
            await self._program_store.async_save(self._stored())
        finally:
            await self.client.async_disconnect()
            if self.cloud is not None:
                await self.cloud.async_close()

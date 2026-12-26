---
description: Guidelines for working on the Maxspect Home Assistant integration, mainly the Gyre pump — architecture, protocol, known pitfalls, testing
applyTo: "custom_components/maxspect/**,tests/**,_agent_workdir/**"
---

## File organisation

- Temporary, working, and diagnostic scripts belong in `_agent_workdir/` (git-ignored).
- Tests belong in `tests/` and must run with `pytest` from the project root.
- `DEV.md` describes the files, the products in `devices/`, how a write travels, and the tests. Read it first.
- Protocol documentation lives in `MAXSPECT_PROTOCOL.MD`. Update it whenever you reverse-engineer new behaviour from the device.

---

## Architecture — know before touching anything

The Gyre pump uses **two separate channels**. All other Gizwits devices use the cloud only. The ICV6 hub has its own local protocol (`icv6_api.py`).

| Channel | Direction | Client | Purpose |
|---|---|---|---|
| LAN TCP :12416 | Read and write | `api.py::MaxspectClient` | Reports of the pump, and confirmed writes of the mode and the settings |
| Gizwits Cloud HTTPS | Read and write | `cloud.py::GizwitsCloudClient` | Second way for the pump; the only way for lights and aquariums |

**The pump is written over the LAN first**, unless the option for local control is off. A LAN write counts only when the pump reports the new value (the clock and the factory reset are only sent). Without that, the write goes through the cloud, except after `MaxspectWriteStopped`: then nothing more is sent. Action `0x11` is a write, `0x12` a read: a wrong action byte changes settings on the pump.

### Data flow

```
Device (TCP push) → MaxspectClient._process_push()
  → apply_attributes(): checks the values, then _parse_compact_telemetry() / _parse_state_notify()
  → MaxspectDeviceState (mutable dataclass, shared object)
  → _update_callback() → coordinator._on_device_push()
  → coordinator.async_set_updated_data()
  → async_update_listeners(): rebuilds coordinator.attrs → HA entity update
```

`coordinator.data` and `client.state` **point to the same `MaxspectDeviceState` instance**. Mutating `client.state` also mutates `coordinator.data`. Never assume they are independent snapshots. The described entities of `devices/` read `coordinator.attrs` instead: decoded values, with the values that were just sent on top.

---

## Device modes (DP 18)

| Value | Constant | Pumps spinning? | `is_on` |
|---|---|---|---|
| 0 | `MODE_WATER_FLOW` | Yes | `True` |
| 1 | `MODE_PROGRAMMING` | Yes (on schedule) | `True` |
| 2 | `MODE_FEED` | **No** (paused) | `True` |
| 3 | `MODE_OFF` | No | `False` |
| 4 | `MODE_EXIT_FEED` | Transitional | `True` |
| 5 | `MODE_ON` | Yes | `True` |

`is_on = mode != MODE_OFF` — it reflects "device on", not "gyres spinning". **Feed mode (2) is intentionally `is_on=True`**: the device is on, just paused for feeding. The mode sensor (`"Feed"`) disambiguates this in the UI. Do not change this without a deliberate UX decision.

---

## Known flakiness pattern — write cooldown

This is about a mode that was sent **through the cloud**. A LAN write is confirmed by the pump and starts no cooldown.

**Symptom**: switch shows ON while gyres are physically OFF (or vice versa) for a few seconds after a user toggle.

**Root cause**: after `coordinator.async_set_mode(MODE_OFF)` through the cloud:
1. Cloud API responds (HTTP 200) — command sent.
2. Coordinator applies optimistic update: `state.is_on = False`.
3. Device takes 1–5 s to process the cloud command.
4. During that window the LAN listener can still receive old compact-telemetry pushes (mode=5 ON), which mutate the shared `state` object back to `is_on=True` via `_parse_compact_telemetry`.
5. Because `coordinator.data is client.state` (same object), entity reads pick up the flipped value.

**Fix in place** (`coordinator.py`):
- `_pending_mode` holds the mode that was sent.
- `_write_lock_until` is set to `time.monotonic() + 8.0` after a mode was sent through the cloud, unless the pump confirmed it already.
- `_on_device_push` during cooldown:
  - If the reported mode **confirms** the pending one → lift cooldown early.
  - If it is an **off or a feeding** that is not the mode from before the write → somebody did that on purpose; it counts, lift cooldown early.
  - Any other mode → stale push; re-apply `_pending_mode` onto `state`. The other values of the push are used, and entities are updated.

**Do not remove or weaken this cooldown** without a clear alternative. Settings other than the mode have their own hold of 20 seconds (`_held`).

---

## LAN push types — how to tell them apart

Pushes arrive as `CMD_DATA_RECV (0x0091)` frames, answers to a numbered read as `0x0094` with 4 more bytes in front. The payload starts with `action` + 6-byte `attr_flags`. Only the actions `0x13` (read response) and `0x14` (report) are used. One frame can carry any set of data points; a frame with a wrong length is ignored as a whole.

| Data point | Updates |
|---|---|
| DP 44 `Bak24` (`flags[0] & 0x10`), compact telemetry | `mode`, `is_on`, RPMs, voltages, power |
| DP 34 `Time`, state notify | `timestamp` and the controller clock — **never `is_on`** |
| DP 18 `Mode` | `mode`, `is_on` |
| DPs 19–22 | `feed_duration`, `model_a/b`, `wash_reminder` |
| Every valid data point | `generic_attrs`, by the names in `GYRE_DP_NAMES` |

Telemetry says only "On" while a program runs. That does not replace a known run mode (0 or 1).

**DP 34 (Time/state notify) does NOT affect `is_on`.** The `data[0]` byte contains a hardware power flag (wall power, not pump state). Do not use it to derive `is_on`. Pump on/off state comes exclusively from `mode`.

---

## Adding or changing push parsing (`api.py`)

- Parse functions (`_parse_compact_telemetry`, `_parse_state_notify`) are pure: they take `data: bytes` and only change `state`. Keep them that way — no I/O, no logging inside.
- `_process_push` splits a frame into named values. `apply_attributes` checks them and calls the parsers, also for values from the cloud. Logging belongs in these two.
- `_dp_is_flagged` reads the attr_flags bitmap. Use it; do not hardcode byte offsets.
- `DP_LENGTHS` in `const.py` must stay accurate — it drives offset calculation for all non-bool DPs.
- **Model immutability**: a report must not change `model_a` and `model_b` (DPs 20/21) after the first valid value, which comes from the options, the saved settings, the cloud or the LAN. The only exception is a model that Home Assistant itself wrote: `expect_models()` accepts it when the pump reports it. This prevents the device model from incorrectly flipping between XF330CE and XF350CE.

---

## Adding or changing control logic (`coordinator.py`)

- Everything a user writes goes through `coordinator.async_write(build)`, one at a time. The power switch and the feeding buttons of the pump get there through `async_set_mode(mode)`.
- `_async_send_gyre` sends for the pump: LAN first, then the cloud. Never call the clients from an entity.
- Off and feeding protect hands in the tank. Keep `protection()` and `changed_elsewhere()` (`api.py`) in front of every write of the pump, also directly before a second attempt.
- A new writable data point of the pump must be allowed in `_WRITE_RANGES` or `_WRITE_BLOBS` (`api.py`). The hold after a write works for every name.
- `async_seed_from_cloud` is used when the LAN gives no status, and after a refresh of the settings. The cloud can have old values: what the pump told later stays. Never treat the cloud's copy as ground truth.

---

## Testing

Run tests:
```bash
source ha-venv/bin/activate
pytest tests/ -v
```

Install test dependencies if missing:
```bash
pip install pytest pytest-asyncio pytest-homeassistant-custom-component
```

The versions for Python 3.12 and 3.14 are in section 6 of `DEV.md`. Tests open sockets only on `127.0.0.1`. Never connect to `192.168.1.100`, the placeholder in `tests/conftest.py`.

### Test files

| File | Covers |
|---|---|
| `tests/test_api_parsing.py` | Pure parsing functions — no HA dependency |
| `tests/test_coordinator_behaviour.py` | Race-condition demonstration + write-cooldown fix, on a small copy of the coordinator |
| `tests/test_coordinator_integration.py` | The write cooldown in the real coordinator |
| `tests/test_gyre_write.py` | LAN writes against a pretend pump on `127.0.0.1` |
| `tests/test_gyre_coordinator.py` | How writes reach the pump: LAN, cloud, or not at all |
| `tests/test_products.py`, `tests/test_every_product.py` | The generic layer for all products |
| `tests/test_device_<name>.py` | One product each |

### Test invariants to maintain

- `_parse_state_notify` must **never** set `is_on`. Tests assert this explicitly.
- `_parse_compact_telemetry` with `MODE_FEED` must set `is_on=True` (by design).
- After `async_set_mode(MODE_OFF)`, a stale LAN push during cooldown must not change `coordinator.data.is_on` to `True`.
- After cooldown expires, LAN pushes must be accepted normally.

---

## Diagnostic scripts (`_agent_workdir/`)

This directory is git-ignored, so its scripts are not part of the repository.

- `validate_state_race.py` — connects to the device, logs every LAN push with timestamps, optionally sends a cloud write and shows the race-condition window. Run this against the real device before and after any change to the coordinator's push-handling logic.

Usage:
```bash
python3 _agent_workdir/validate_state_race.py \
  --host 192.168.50.180 \
  --cloud-user EMAIL --cloud-pass PASSWORD --cloud-did DEVICE_DID
```

---

## Development environment

```bash
# Run Home Assistant with the integration loaded
source ha-venv/bin/activate
hass -c ha-config

# Enable debug logging (ha-config/configuration.yaml):
logger:
  default: warning
  logs:
    custom_components.maxspect: debug
```

After a change of Python code, restart Home Assistant. **Reload** in the UI only runs the setup again, with the code that is already loaded.
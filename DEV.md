# Local Development & Troubleshooting Guide

## 1. Set Up a Local Home Assistant Dev Environment

### Option A: Home Assistant Container (quickest)

```bash
docker run -d \
  --name homeassistant \
  --restart=unless-stopped \
  -v /home/raphael/ha-config:/config \
  -v /home/raphael/Coded/maxspect-homeassistant/custom_components:/config/custom_components \
  --network=host \
  ghcr.io/home-assistant/home-assistant:stable
```

This mounts your working code directly into HA's config, so edits are reflected on restart.

### Option B: HA Core in a Python venv (best for debugging)

```bash
python3 -m venv ha-venv
source ha-venv/bin/activate
pip install homeassistant

mkdir -p ha-config/custom_components
ln -s /home/raphael/Coded/maxspect-homeassistant/custom_components/maxspect \
      ha-config/custom_components/maxspect

hass -c ha-config
```

HA will start on `http://localhost:8123`.

---

## 2. Enable Debug Logging

Add to `ha-config/configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.maxspect: debug
```

Logs appear in the terminal, in **Settings → System → Logs**, and in `ha-config/home-assistant.log`.

---

## 3. Project Structure

```
custom_components/maxspect/
├── __init__.py           # Integration setup / teardown (branches on protocol)
├── api.py                # Gizwits LAN client of the Gyre pump: reports, writes, confirmation
├── cloud.py              # Gizwits Cloud REST API client: login, device list, status, control
├── config_flow.py        # Setup, new password, options
├── const.py              # Constants, product key → device type and model name
├── coordinator.py        # DataUpdateCoordinator for Gizwits devices; every write goes through it
├── gyre_program.py       # Decodes and encodes the Manual and Auto programs of the pump
├── devices/              # One description per product, see section 9
│   ├── __init__.py       # PRODUCTS: device type → Product
│   ├── base.py           # The classes a product is described with, and refuse()
│   ├── values.py         # Decodes and encodes the values of the cloud
│   ├── lights.py         # Schedule points, shared by the three lights
│   ├── gyre.py           # Gyre XF330CE / XF350CE
│   ├── l165.py           # LED L165
│   ├── mj2.py            # LED L260 / L265 / L290
│   ├── e8.py             # LED E8
│   ├── c20.py            # Aquarium 20
│   └── tg.py             # Aquarium system
├── entity.py             # Base entities (MaxspectEntity, DescribedEntity, ICV6Entity)
├── binary_sensor.py, button.py, light.py, number.py, select.py, time.py  # Gizwits platforms
├── sensor.py             # Sensor platform (Gizwits + ICV6)
├── switch.py             # Switch platform (Gizwits + ICV6); registers the actions
├── icv6_api.py           # ICV6 binary protocol + async client
├── icv6_coordinator.py   # DataUpdateCoordinator for ICV6 hub
├── services.yaml         # Forms of the actions
├── strings.json          # UI strings (source)
├── translations/en.json  # English translations
├── manifest.json         # Integration metadata
├── brand/                # Icon and logo
└── models/               # Product schemas and captures, for reference. No code reads them.
```

---

## 4. ICV6 Protocol Overview

The ICV6 controller communicates over **TCP port 80** using a proprietary binary protocol.

### Packet format (new protocol `DD EE FF`)

```
[DD EE FF] [len 2B BE] [FF] [device_id 11B] [module] [cmd] [sub] [payload…] [checksum]
```

- Sub-command byte is at offset 19; payload starts at offset 20.
- Response packets echo the sub-command back (cmd gets `+0x50`).
- `_find_new_packet(resp, expected_sub)` scans a raw TCP buffer and returns the first packet whose sub-command matches.

### Startup behaviour

ICV6 setup is deliberately non-blocking:

1. A quick TCP reachability check is performed (`async_validate_connection`).
2. The integration loads and platforms register immediately with empty coordinator data.
3. Device discovery runs in the background (first coordinator poll).  
   It opens 4 connections to wake the serial bus, then searches up to 12 times (about 35 s on a cold bus).
4. Entities appear dynamically once discovery completes.

### Auto Schedule interpolation

When a device is in **Auto Schedule mode**, `compute_current_levels()` in `icv6_api.py` linearly interpolates between the two bracketing schedule points using wall-clock time. Channel sensors report this live interpolated value; the stored manual setpoint is available as the `manual` extra state attribute.

### Discovery script

A standalone CLI tool for testing ICV6 discovery against real hardware can be created in `_agent_workdir/icv6_devices.py`:

```bash
python3 _agent_workdir/icv6_devices.py --ip 192.168.50.247          # discover all devices
python3 _agent_workdir/icv6_devices.py --ip 192.168.50.247 --device R5S2A001602  # specific device
```

---

## 5. Key Troubleshooting Points

| Area | What to check |
|---|---|
| **ICV6 not found** | Check IP, ensure hub is on the same network. Entities appear after the first poll (~35 s). |
| **ICV6 channel values wrong** | Check mode: Manual → stored setpoint; Auto → interpolated. Look at `extra_state_attributes` for the schedule. |
| **ICV6 warning: no data returned** | Device may be off or unreachable. Check power and cable connections. |
| **Gizwits login/auth** | `cloud.py` logs `Cloud login OK` (debug). When the cloud refuses the login during setup, `config_flow.py` logs `Cloud login failed` with the error code. A running device does not send a refused password again for 15 minutes; a reload or a new password ends that earlier. |
| **Gizwits product keys** | `const.py` lists the known product keys. Setup offers only devices with a known key; `cloud.py` logs the others (debug): `Cloud account has 1 devices. Unknown product keys: ['<KEY>']`. An existing entry with an unknown key is treated as a Gyre pump, with a warning. |
| **Gyre LAN monitoring** | Pushes plus `0x12` reads on **TCP port 12416**: timestamp every 3 s and settings every 60 s. Partial responses may omit the full program. Keep one connection; both models use the same schema. |
| **Gyre control and fallback** | Confirmed `0x11` writes over the LAN are the default, for the mode and for settings. The cloud is the second way when the LAN status or the confirmation fails; a wrong password or region prevents that. See section 11. All other Gizwits devices use the cloud only. |

---

## 6. Running Tests

```bash
# Python 3.12: Home Assistant 2024.12
pip install pytest pytest-asyncio "pytest-homeassistant-custom-component==0.13.195"

# Python 3.14: a current Home Assistant (the plugin 0.13.368 installs 2026.10.0b0)
pip install pytest pytest-asyncio "habluetooth==7.1.2" \
  "pytest-homeassistant-custom-component @ git+https://github.com/MatthewFlamm/pytest-homeassistant-custom-component.git@0.13.368"

python3 -m pytest tests/ -v
```

Use one virtual environment for each Python version and run the suite in both.
`habluetooth` is pinned because that Home Assistant version asks for 7.1.2 in its
constraints file, which pip does not read, and the test plugin patches a function
of it. The CI workflow does not pin it.

No real hardware or account is needed:

- The Home Assistant tests replace the LAN client and the cloud client with mocks
  (`tests/conftest.py`). `tests/test_cloud.py` uses a made-up HTTP session.
- Only `tests/test_protocol_sim.py` and `tests/test_gyre_write.py` open sockets. They
  start a pretend pump on `127.0.0.1`. A new test must not use any other address.
- `192.168.1.100` in `tests/conftest.py` is a placeholder. Never connect to it: in
  somebody's network it can be a real device.
- `tests/test_coordinator_behaviour.py` and `tests/test_all_devices.py` test a small copy of the
  coordinator. For a change in `coordinator.py`, add tests with the real one: `test_products.py`
  (devices that use only the cloud) or `test_gyre_coordinator.py`.
- `tests/test_every_product.py` sets up every product, calls every action of the devices that
  use only the cloud, and compares the fields of all actions with `services.yaml` and the texts.

CI tests two environments without raising the integration's existing syntax
floor: Python **3.12** with `pytest-homeassistant-custom-component==0.13.195`
and Python **3.14** with the current Git tag `0.13.368`. The latter plugin
requires Python 3.14 or newer; installing it under 3.12 fails before tests run.
Use the matching interpreter and plugin when reproducing CI. Python 3.13 is
not part of this test matrix. Home Assistant's own runtime requirements still
apply.

---

## 7. Live Editing & Reloading

For the Gyre protocol and LAN-first changes, fully restart Home Assistant after copying
the updated files. Reloading a config entry can reuse already imported Python
modules; do not re-enable a client with the reversed read/write opcodes.

After code changes:

1. **Full restart**: stop and re-run `hass -c ha-config`. Needed for every change of Python code or `manifest.json`.
2. **Reload**: HA UI → Settings → Integrations → Maxspect → ⋮ → **Reload**. It only runs the setup again, with the Python code that is already loaded.

---

## 8. Interactive Debugging (Option B only)

```bash
pip install debugpy
python -m debugpy --listen 5678 --wait-for-client -m homeassistant -c ha-config
```

Then attach VS Code:

```json
{
  "name": "Attach to HA",
  "type": "debugpy",
  "request": "attach",
  "connect": { "host": "localhost", "port": 5678 }
}
```

---

## 9. How a Product Is Described

The product key of an entry selects a `Product` from `devices/__init__.py`. A product module only
describes: it sends nothing itself. Its functions get `attrs`, the decoded values by attribute name.
**A missing name means: not known.** Names that start with `_` stay in Home Assistant.

| Part (`devices/base.py`) | Meaning |
|---|---|
| `Switch`, `Number`, `Select`, `Button`, `Time`, `Light`, `Sensor`, `BinarySensor` | One entity. `read(attrs)` gives the state. `write(attrs, value)` returns what to send, or calls `refuse("why")`. |
| `exists`, `usable` | `exists`: this model or firmware has the part, else no entity is created. `usable`: false makes the entity unavailable for now. |
| `Action` | One action (service): a `schema`, and `build(attrs, fields)`, which returns what to send. Its target is the power switch. |
| `blobs`, `bools`, `floats`, `enums`, `texts` | How the cloud carries a value. A name that is not listed is a whole number. A value that does not fit counts as not known. |
| `is_on`, `power` | State and writes of the power switch, which every product has. |
| `info`, `clock` | Device page; the write that sets the clock: once a day, after a change of the UTC offset, and after Home Assistant's own clock was set (option of the lights and aquariums). |
| `momentary` | Names that are a press, not a setting: sent, but neither held nor shown. |
| `remember` | `_` values to keep, also after a restart. |
| `poll` | Asked after each poll of the cloud, also while the device is offline (`_online` is false): a request that the device needs before it reports something. Not used for the pump. |
| `follow_up` | Asked after each write: a later write and the seconds until then, for example the end of a feeding. |

The older entities of the pump (power, feeding buttons, sensors) have their own classes in the platform files.

**Add a control:** add its description to `entities` of the product. The `key` becomes part of the
unique ID, so do not change it later. For the pump, `api.py` must also allow the data point
(`_WRITE_RANGES`, `_WRITE_BLOBS`). A new action also needs its form in `services.yaml` and its texts
in `strings.json` and `translations/en.json`. Add a test to `tests/test_device_<name>.py`.

**Add a product:**

1. `const.py`: a device type, and the product key in `GIZWITS_KNOWN_PRODUCT_KEYS`,
   `PRODUCT_KEY_TO_DEVICE_TYPE` and `PRODUCT_KEY_TO_MODEL_NAME`.
2. `devices/<name>.py` with a `PRODUCT`, and its line in `PRODUCTS` in `devices/__init__.py`.
3. `switch.py`: the name of the power switch in `_TRANSLATION_KEY_BY_DEVICE_TYPE`.
4. `tests/test_device_<name>.py`, and a case in `CASES` in `tests/test_every_product.py`.
5. The device tables in `README.md`.

---

## 10. How a Write Travels: Devices That Use Only the Cloud

1. An entity or action calls `coordinator.async_write(build)`. Only one write runs at a time.
2. `build` gets the newest known values: the last poll, and over it what was sent a moment ago.
3. It returns one call, or a list of calls that are sent in that order. All of them are encoded
   before the first is sent, so a value that is not valid stops everything.
4. `cloud.py` sends each call. If the cloud rejects the token, it logs in again and repeats the call once.

**Shared values.** Many settings are parts of one longer value (`blobs`). A write copies the newest
known value, changes its part and sends the whole. That is why `build` must work from the `attrs` it
gets and never from an older copy.

**After a write** the sent value is held for 20 seconds: it is shown even if a poll still tells the old
one. The hold ends earlier when a poll tells the sent value, or one that is not from before the write.
An accepted call does not prove that the device did it. Only a later poll shows that.

**Refused when not known.** A write that needs the current value (the rest of a shared value, the mode
of a light, the run mode of a tank) calls `refuse()` while that value is missing. Do not fill in a
default: it would overwrite settings on the device. The user sees the text, and nothing is sent.

**Feeding of the Aquarium system** (`devices/tg.py`). The start remembers the end and how long the feeding lasts
(`_feeding_until`, `_feeding_seconds`). `_feeding_is_over` counts it as over 45 seconds after the end, and also when
more time is left than the feeding lasts: then the clock of Home Assistant was set back. That second rule counts only
once the tank showed the feeding (`_feeding_seen`): before that the tank has no countdown of it, and its start can
still be on the way. From the first poll that finds a feeding over while the tank still feeds, the tank's countdown
decides. A poll that then asks for a new countdown sets the stored end to 1 if the request
succeeds or is the last one: over stays over, also when the clock
catches up with the old end. A poll that sends Normal at once keeps the old end: if that Normal gets lost after a clock
set back, and the clock is past the start again at the next poll, the feeding counts as running and ends late by the
step. The clock is compared at the polls, not when it is set. A step back is noticed only if a poll after the tank
showed the feeding finds the clock before the start. Otherwise the feeding ends that much later: after a step smaller
than the time the feeding has run, and after a larger one when the clock is past the start again at that poll. A
feeding stored without a length uses 6 hours for the clock comparison.
Once the tank's countdown decides, `_end_or_ask` sends Normal in two cases: the last countdown in the cloud is 60 s or
less, or the tank is silent and `_feeding_last_ask` is set. While countdown requests fail, the last countdown runs on (see
below). The tank counts as silent when its countdown cannot be read (`_seconds` gives `None`) or has the same bytes as
`_countdown_before`. This starts with the value from before the feeding. A fresh countdown replaces it when
the feeding is over or the request is marked as the last one. The order of writes matters here (see below).

`_feeding_last_ask` says that the next silence ends the feeding once its time is over. Mark a request as
the last one if the tank is silent and the feeding has been seen before or is already over. Also mark it
for a fresh countdown with at most 90 s left by the estimate below. An accepted request with more than
90 s left on a fresh countdown clears the mark. Silence can count before the end. A tank that never
answered normally gets Normal at the first poll after the 45 s allowance. A tank that answered and
then fell silent can take two more polls.

Things to know before changing `_poll`.

- **The order of the calls matters.** `_async_request` stores the `_` values of a call only after that call went out.
  So `_poll` returns a list when the next silence is the last one: first what to remember, then the request. If the
  flag were stored with the request, a cloud that refuses every request for the countdown could keep the pumps stopped
  for good. While the flag is not set, a request that failed is not counted: a timeout leaves delivery uncertain.
- **Countdown requests can fail while Normal still works.** The coordinator counts from the first failed poll
  request, including a failed clock sync. A successful clock sync or a poll that sends nothing leaves that time
  alone. A successful command from `product.poll` clears it. The time spent setting the clock counts too.
  From the last countdown subtract the smaller of this time (`_refused_for`) and the age of the reported countdown (`_same_for`).
  A request that timed out can still have reached the tank. With 90 s or less left by this estimate, mark the
  next request as the last one even if it fails. A reload or restart resets both ages. Sleep can pause their
  monotonic clock. The end can then take many polls after waking or reloading.
  A feeding restarted on the phone can be cut short even if the new duration is visible. The old countdown can still
  trigger Normal three minutes into a new hour. The same risk applies to equal or shorter feedings.
- **The last poll can be too late.** Waiting another poll exposes the end to failed reads, an offline tank or
  refusal of all commands. The pumps stay stopped until Normal gets through. Even without a failure, a slow
  cloud stretches the poll interval and can delay Normal past zero.
- **The Normal that `_poll` sends stores nothing** but, at a first sight, `_feeding_seen`. The end is dropped only at a
  poll that shows another mode, so that a Normal that got lost is sent again.
- **The entity can show Normal while the end is still stored.** A Normal that is selected in Home Assistant does not
  drop the end, and `_async_poll_cloud` leaves out `product.poll` at a poll during which a write of `async_write` ended,
  and at one whose clock sync failed. A clock sync that works is no such write. A feeding that is started on the phone
  before the end is dropped is taken for the own one. If the old end has passed, it can end at once, because the cloud
  still has the old countdown, usually 0:00:00.
- **The clock does not drop the end.** While the tank does not show the feeding, the end is dropped at the second report
  of another mode (`_feeding_missed`), or at the first one after a poll that showed the feeding, also when its time is
  over. So a start that shows up at the second report, after the clock was set past the end, is still ended from here.
  With 60 s or less left that happens at the poll that shows it. The price: the end
  of a feeding that no poll showed is kept for one more poll.
- **A first report that already shows the feeding**, once the 45 s allowance has passed, ends it at that poll
  if the current readable countdown is 60 s or less. Otherwise the tank is asked again.

---

## 11. How a Write Travels: the Gyre Pump

`async_write` works as in section 10, but the coordinator then sends in another way.

**First the LAN**, unless the option for local control is off. `api.py` looks at the mode that the pump
reported on this connection and asks for it if there is none (not for power on or off). It sends the
values and waits until the pump reports them; it asks for a full report in between. If no confirmation
comes, settings (but not the mode alone) are sent once more in a second frame form. The clock and the
factory reset are only sent: the pump does not report them back as sent. A confirmed write is not held.

**Then the cloud**, if the connection or the confirmation failed. `MaxspectWriteStopped` means the
opposite: the write was stopped on purpose or may have arrived, and must not be sent another way.
Before a write through the cloud the coordinator needs the mode: the one just sent, else the one from a
live LAN connection (not after a failed LAN write), else it asks the cloud. It checks again directly
before each request, because a login takes time. `expect_models` runs before the request too: the pump can
report a new model sooner than the cloud answers. Afterwards the mode is held for 8 seconds, other values
for 20. An off or a feeding that the pump reports meanwhile, and that is not from before the write, counts at once.

**When a write is refused:**

| Situation | Still allowed | Why |
|---|---|---|
| Pump off | Power on, power off | It protects hands in the tank |
| Feeding | Resume, power off | The same |
| Mode not known | Power on, power off | The pump could be off or feeding |
| "… was changed somewhere else" | | See below |

*Power off* is never refused because of the mode, and it ends the write that runs and those that wait.

"Changed somewhere else": a program holds the settings of both pumps, so a write also carries values that
nobody edited. If the newest report is neither what the edit was made from nor what it sends, somebody
changed it meanwhile, and the write would undo that.

**Feeding timer.** Home Assistant ends only a feeding that it started. The end is stored, so it survives
a restart. It is the feeding duration plus 15 seconds, and it follows the countdown once the pump
reports a new one. Then *resume* is sent, but only if the pump still feeds. After a failure it is tried
again every minute, until 10 minutes after the end. Another mode reported by the pump ends the timer,
except in the first 30 seconds, when it can be a late report.
The timer and the end use two clocks. The end (`_feeding_until`) is a time of day. `_plan_follow_up` waits with
`async_call_later`, the clock of the event loop, which a change of the time of day does not move and which
stands still while the computer sleeps. The length of the wait is worked out from the time of day when the timer is
planned. It is planned again each time `_remember` returns something (`_rebuild_attrs`): for the first countdown of
a feeding, which is only noted; for a changed countdown with time left (the cloud's too, if the pump told none),
which also corrects the end; and for a changed feeding duration before that. A countdown of 0:00:00 plans nothing.
A restart or a reload plans it too, from the time of day (`async_initialize`).

- Step forward. A plan made after it, without a corrected end, fires early by the step. The plan for the first
  countdown is such a one, so a step before that countdown ends the feeding early. So are the plan after a restart
  or a reload, which can fire at once, and the plan for a changed feeding duration. A plan made before the step
  fires at the old moment, and `_remember` has dropped the end by then if the time of day is more than 10 minutes
  past it. Steps forward and sleeps count together for those 10 minutes.
- Sleep. The timer fires late by the sleep, and sleeps add up. After a sleep past the end of the feeding the pump
  tells 0:00:00, so nothing corrects the timer, and the end is dropped once the time of day is 10 minutes past it.
- Step back. The timer finds the end not due and waits again for what is left by the time of day, at least a
  minute. A report of another mode does not drop the end while the start still looks recent by the clock
  (`starting`), which is for about as long as the clock was set back and only before the first changed countdown.
  A feeding that is started on the phone in that time can be ended.

The limits are in the README ("Clock of Home Assistant set during a feeding").

**The pump's own word against an older copy in the cloud.** Values from the cloud are taken over when the
LAN gives no status; after *Refresh schedule and settings* only those that the pump did not report on this
connection. A pump without a connection to the cloud leaves old values there. So `cloud.py` adds an `age` to
the status: for how many seconds the cloud had not heard from the device. Both times are the cloud's own
(`updated_at` and the `Date` header), so a wrong clock here does not matter. A value that the pump told over
the LAN clearly later than that stays, also against an off or a feeding in the old copy. A value that was only
sent, and that the pump never told, does not have this protection. Without both times there is no `age`: then
only what the pump told in the last seconds stays, and in doubt the mode that protects hands in the tank counts.

Four details of that rule:

- The `age` travels with the answer it belongs to (`_async_cloud_attrs` returns both). Do not keep it in a field:
  a poll during a write would replace it.
- The look before a write through the cloud does **not** use the rule. An off or a feeding in the cloud stops the
  write even when the copy is old: in doubt nothing is sent to a pump that may be off. So the shown mode and the
  refusal can disagree for a few minutes (see "Good to know" in `README.md`).
- A run mode that was only sent is not the pump's word. An off or a feeding that the pump tells after it, also in
  telemetry alone, is.
- A run mode that the open LAN connection told before stays known after the same mode went through the cloud,
  because the pump need not repeat it. Not after a failed LAN write, and not while an earlier mode that was sent
  is still not told by the pump (`"Mode"` in `_unreported`).

**The countdown.** The cloud's copy has one age for all values, but its countdown can be the one of an earlier
feeding. For a feeding started here (`_feeding_until` is set):

- The start forgets when the pump last told a countdown (`_pushed_at`), for a start over the LAN and through the
  cloud alike. A report since the command can still predate the actual start on the pump.
- If the pump told one, the cloud's countdown and feeding duration are not taken: both can be old. That holds for a
  refresh with the LAN up as well, so the cloud does not fill in a duration that the pump left out of its own
  report, until the feeding is over. When the LAN gives no status and a poll uses the cloud, the shown countdown is
  removed as well: the sensor is unknown and does not stand still. The planned end stays.
- If the pump told none, the cloud's countdown is taken for the end (next point) but not shown: the sensor asks
  `countdown_is_of_this_feeding`. The first one can be old, and each one stands still until the cloud gets the next.
- The start empties `_countdown_before`. The first countdown that comes is only noted, because it can be an old one.
  Only a changed one sets the end. It is the same after a restart: `async_load_settings` drops the stored value.

During feeding, `countdown_is_of_this_feeding` also requires `lan_status_available` on each sensor read.
The connection must be open, with a reported mode and traffic in the last 60 seconds. Without that status even
a correct cloud countdown reads as unknown. The display can lag a loss of status.
A heartbeat reply can restore LAN status while the display stays unknown until the next update.

Without a stored end (for example after a phone start or a dropped timer), a refresh or a new connection can
show the old cloud countdown once LAN status is available. The pump's last report can also stand still.
Even with a stored end, a read before a cloud start reaches the pump can put the old countdown back into
`_pushed_at`. A stop and another start on the phone during a LAN outage can leave the earlier report in place.
See "Feeding time remaining on the Gyre" in README.md for measured examples. The sensor check does not
decide when to resume the pumps.

**Unload during a request.** `async_shutdown` does not wait for `async_refresh_program` or for an update asked for
by hand (`homeassistant.update_entity`). Both can open a new connection. So both close the connection themselves at
their end when a shutdown was asked for (`_async_close_after_unload`). They take `_control_lock` for it: the unload
waits for a write that runs, and the pump confirms that write over this connection.

---

## 12. Longer Documents

- [`docs/apk-parity/README.md`](docs/apk-parity/README.md): record of the work that brought the functions of the app here
- [`docs/apk-parity/app/`](docs/apk-parity/app/): what the app contains
- [`docs/apk-parity/design.md`](docs/apk-parity/design.md): the design
- [`docs/apk-parity/reviews.md`](docs/apk-parity/reviews.md): the reviews
- [`MAXSPECT_PROTOCOL.MD`](MAXSPECT_PROTOCOL.MD): the LAN protocol

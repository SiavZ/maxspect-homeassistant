# Maxspect for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

Home Assistant integration for Maxspect aquarium devices, with fully local ICV6 support and Gizwits cloud + LAN hybrid control.

## How It Works

This integration supports two different Maxspect device families:

### ICV6 controller (fully local)

The Maxspect ICV6 is an aquarium hub that controls LED ramps and pumps over a proprietary serial bus.  
All communication happens **locally over TCP port 80** — no cloud account or app is needed.

| Capability | How it works |
|---|---|
| Device discovery | TCP binary protocol, auto-discovered from the hub |
| State polling | Every 30 s (local, no cloud) |
| LED brightness | Current live value, interpolated from the schedule if in Auto mode |
| On/Off control | Local TCP command |

### Gizwits devices (cloud + LAN hybrid)

Maxspect Gyre pumps and LED fixtures use the **Gizwits IoT platform**.

| Capability | Gyre XF330CE / XF350CE | Other devices |
|---|---|---|
| State monitoring | LAN pushes and periodic reads; cloud fallback | Cloud polling |
| Commands | Confirmed LAN control by default; cloud fallback | Cloud API |

**Cloud credentials are required** for all Gizwits devices.

#### Gyre LAN safety and update timing

Older versions reversed the action bytes: their nominal reads used `0x11`,
which is actually a **write**. A live test reproduced a physical change from
XF330CE to XF350CE during that sequence. The corrected client uses **`0x12`
for reads, `0x11` for deliberate writes, and `0x13` for read responses**. Over
the LAN the client writes the mode, the feeding duration, the pump models, the
cleaning reminder, the clock, the flow, the schedule and the factory reset, and
nothing else. See the
[captured protocol evidence](MAXSPECT_PROTOCOL.MD#104-physical-pump-profile-change-during-current-lan-read-sequence-2026-10-02).

LAN is the default for monitoring and controls. The client keeps one
connection, receives pushes, polls timestamp/liveness every **3 seconds**, and
requests settings every **60 seconds**. Writes wait for a matching controller
report; a transport failure or missing confirmation triggers cloud fallback.
Healthy Gyre LAN monitoring does not log in to or routinely poll the cloud.

- Startup requests LAN status first; cached cloud status is used only if LAN
  cannot provide an operating mode. Cloud status may be stale.
- Autonomous full status normally arrives within **60-120 seconds**.
- Compact RPM, voltage, and power updates typically arrive every **3-5 minutes**.
- Read responses can be partial. A successful read or acknowledgement does
  not guarantee a fresh schedule or every telemetry field.

If you used an older version, **check both pump profiles on the physical
controller or in Syna-G** and restore the correct models manually if necessary.
Installing this change does not restore controller settings. Home Assistant's
cached model sensors are not proof that the physical profiles are unchanged.
After installing the updated integration, **restart Home Assistant before
re-enabling it**, so the old Python client is no longer loaded.

## Features

- **ICV6 hub** — fully local, no cloud account; connected LEDs and pumps discovered automatically
- **Live LED brightness** — in Auto Schedule mode the channel sensor shows the interpolated live value, not the stored manual setpoint
- **Schedule visibility** — per-channel schedule points exposed as extra state attributes
- **Cloud + LAN hybrid** — for Gizwits devices, state updates via LAN push and cloud deltas; Gyre commands can use confirmed LAN control with cloud fallback
- **Pump control** — on/off for Maxspect Gyre pumps and ICV6-connected pumps
- **Light control** — modes, channels, schedules, moonlight, acclimation and more for Maxspect LED fixtures
- **Aquarium control** — pumps, feeding, heater, light and alarms of the Aquarium 20 and the Aquarium system

## Supported Devices

### ICV6-connected devices (local only)

| Status | Device | Type |
|---|---|---|
| ✅ Confirmed | RSX R5 LED | LED (4 channels) |
| ❓ Unknown | RSX R6 LED | LED (6 channels) |
| ❓ Unknown | Ethereal E5 LED | LED (5 channels) |
| ❓ Unknown | Floodlight LED | LED (4 channels) |
| ❓ Unknown | Turbine Pump T1 | Pump |
| ❓ Unknown | Gyre 2 / Gyre 3 Pump | Pump |
| ❓ Unknown | EggPoints A1 | Pump |

### Gizwits devices (cloud required)

| Status | Device | Type |
|---|---|---|
| ✅ Supported | Gyre XF330CE | Pump: LAN push/read/write, feeding/resume, schedules, diagnostics, cloud fallback |
| ✅ Supported | Gyre XF350CE | Pump: LAN push/read/write, feeding/resume, schedules, diagnostics, cloud fallback |
| 🔄 Testing | LED L165 | Light |
| ❓ Unknown | LED L260 / L265 / L290 | Light |
| ❓ Unknown | LED E8 | Light |
| ❓ Unknown | Aquarium 20 (20 litre tank, "Pico 2" in the app) | Combo |
| ❓ Unknown | Aquarium system ("Smart Aquariums" in the app) | Combo |

**Legend:** ✅ tested and confirmed working — 🔄 testing in progress — ❓ implemented but untested

Both Gyre models share the same product key and implementation. A mixed
XF330CE/XF350CE pair has the same capabilities: on/off, feeding and resume are
**controller-wide actions affecting both connected pumps**, while telemetry
and scheduled settings are exposed separately for A and B. The models chosen
under **Configure** do not enable or disable features and are never sent. The
selects *Pump A model* and *Pump B model* of the device are something else: as
in the app, they write the model to the controller.

The shared behavior is covered by tests for both model codes and mixed pairs.
Corrected LAN feeding/resume hardware validation on XF350CE is reported in
[#22](https://github.com/rbickel/maxspect-homeassistant/pull/22); XF330CE's
captured full report has also been replayed against the same 47-field decoder.
This is not a claim that every corrected LAN operation has been independently
tested on both models in this environment.

### What each device can do

Built from the Syna-G+ app (version 1.6.7): what the app's control screens can
set or show for a device is available here. **Only the Gyre pump has been
tested on real hardware.** The others follow the app's code and pass tests with
made-up data, so please read [First test on a real device](#first-test-on-a-real-device).

| Device | Controls and sensors |
|---|---|
| Gyre XF330CE / XF350CE | Power, run mode, wave pattern and speed per pump, feeding and its duration, pump models, cleaning reminder, clock, factory reset (off by default), schedules |
| LED L165 | Power, mode, 6 channels, color temperature mode, moonlight with lunar cycle, acclimation, schedule, demo and preview, temperature warning |
| LED L260 / L265 / L290 | Power, mode, 6 channels, color temperature level, moonlight with lunar cycle, acclimation, photo light, schedule, demo and preview, key sound, identify |
| LED E8 | Power, mode, 8 channels, color temperature level, mood light with auto on/off, moon cycle, auto programmes (cloud pattern, power saving, acclimation), photo light, schedule, demo and preview, fan speed, key sound, flip up turn off, identify |
| Aquarium 20 | Power, light with its mode, colors and times, night light, circulation pump, night mode, heater, probes and their correction, alarms, child lock |
| Aquarium system | Run mode (normal, off, water change, feeding), main pump, skimmer, Gyre flow pumps, presets, refugium light, temperature and water level alarms, child lock |

**Not included**

- Saved presets, sharing by QR code and profiles. They live on Maxspect's own
  server. Use scenes, scripts and the actions below.
- Groups, rooms, names, themes, account pages and Wi-Fi setup. Also the
  function tips, the warranty activation and sharing a device with another
  account.
- Firmware updates, restarting a device and its password lock.
- LAN control of anything but the Gyre pump and the ICV6 devices.
- The app's alarm messages on the phone. Make an automation on the problem
  sensors instead.
- Trying a value before saving it: the fan speed of the E8, the custom colors of
  the Aquarium 20 and the brightness of all channels in mode Manual (E8 and
  L260/L290). Home Assistant stores the value at once.

## Installation

### HACS (Recommended)


1. Open HACS in Home Assistant
2. Go to **Integrations** → **⋮** → **Custom repositories**
3. Add this repository URL and select **Integration** as the category
4. Search for "Maxspect" and install
5. Restart Home Assistant

### Manual

1. Copy the `custom_components/maxspect` folder to your Home Assistant `config/custom_components/` directory
2. Restart Home Assistant

## Configuration

### ICV6 controller

1. Go to **Settings** → **Devices & Services** → **Add Integration**
2. Search for "Maxspect"
3. Select **ICV6 Controller**
4. Enter the **IP address** of the ICV6 hub

Connected LEDs and pumps are discovered automatically after HA starts. Discovery can take up to ~35 seconds on a cold bus — entities will appear once the first poll completes.

### Gizwits devices

XF330CE and XF350CE controllers share a Gizwits product key. The device
registry therefore shows the family name; per-pump model sensors remain
unknown until model metadata is received.

**Protocol correction:** older versions reversed the read/write action bytes.
`0x11` is a write; `0x12` is a read; `0x13` is a read response. The old polling
requests could change device settings. Check the controller's clock, model
selection and feeding duration after upgrading. Invalid feeding values are
ignored by the display; this does not repair already altered settings.

If the controller reports missing or incorrect pump models, open the
integration's **Configure** options and select **XF330CE** or **XF350CE**
for each pump. **Automatic** uses device metadata. These options only
identify the hardware in Home Assistant; they do not reprogram the pumps.

Choose the region where your app account is hosted, which may differ from
your physical location. If the form says "Wrong login", check the
region as well as the credentials. An XF350CE account used in Europe was
successfully authenticated using the United States region. The app itself uses
United States, or China on a phone set to Chinese, unless you chose another region
there; the form starts with Europe.

1. Go to **Settings** → **Devices & Services** → **Add Integration**
2. Search for "Maxspect"
3. Select **Gyre pump (local network and cloud)** and enter its **IP address**,
   or select **Light or aquarium (cloud)**, which needs no address
4. Enter your **Syna-G+ app login** (email or phone number, password, region).
   An account that you open with the Google or Facebook button has no password and
   does not work here
5. If the account has several devices of this kind, choose the one to add: for a
   pump, the one that has the IP address you entered. Repeat these steps for the
   next one

If the password changes, Home Assistant asks for the new one. Until then a device
does not send the refused password again for 15 minutes, or until it is reloaded.

**Options of lights and aquariums** (Configure): *Set the device clock
automatically* writes the time once a day, after a time change, and after the
clock of Home Assistant itself was set, because schedules run on the clock of
the device. It is on by default. For the L165,
*Edition* chooses between the regular and the Blue lamp.

#### Feeding and diagnostics

The **Start feeding pause** button uses the duration stored on the controller.
**Resume pumps** exits feeding early. Confirmed local control is **enabled by
default**; no opt-in is needed. Home Assistant waits for a matching device mode
report and falls back to cloud control on failure. An explicitly saved
disabled local-control option is respected. No separate maintenance button is
added; the existing power switch can stop pumps outside a timed feeding pause.

All 47 schema data points are parsed internally. Useful decoded values and
remaining diagnostics are exposed as entities. Reserved `Bak` fields and the
redundant raw Auto, Manual, Backup, Model A/B, Time, Countdown Feed and Upgrade
License entities are not created. Raw Reboot, Factory Settings and Current A/B
diagnostics are also omitted. Existing entries are removed on
upgrade.
Their underlying data remains available to the decoded sensors and saved
programs. Unreported diagnostics stay unknown and hidden until reported.
Connection/error sensors remain visible even when unknown, and appear in the
device Sensors section alongside the raw channel power sensors. A user-hidden
entity remains hidden when new reports arrive.

**Feeding time remaining** decodes `Countdown_Feed` as three bytes: hours,
minutes, seconds. It reports seconds with a readable `remaining_hms` attribute,
and returns zero after leaving Feed mode so an old countdown is not displayed.
During feeding it needs recent LAN status. Even then it may show the time of
an earlier feeding (see *Good to know*).
`Time_Feed` is minutes. Firmware is formatted as in Syna-G (`36` → `3.6`), and
serial-number bytes are ASCII. Optional MAC and app-confirmed firmware fields
populate device information; the firmware fallback is labeled as user-confirmed
and a received controller version takes precedence in the sensor.

Controller modes are Water Flow/manual (0), Programming/schedule (1), Feed (2)
and Off (3). Exit Feed (4) and On (5) are commands. Per-pump movement patterns
are separate fields inside the Manual/Auto program blobs.

### Actions

The target is always the **power switch** of the device. Every action has a form
in **Developer tools → Actions**.

| Action | Device |
|---|---|
| `maxspect.set_schedule`, `maxspect.easy_setup`, `maxspect.start_demo` | All three lights |
| `maxspect.adjust_schedule`, `maxspect.adjust_brightness`, `maxspect.set_photo_light` | L260/L265/L290, E8 |
| `maxspect.preview_light` | All three lights |
| `maxspect.set_cloud_pattern` | E8 |
| `maxspect.set_gyre_flow`, `maxspect.set_gyre_schedule` | Gyre pump |
| `maxspect.set_wave_pumps` | Aquarium system |

```yaml
action: maxspect.set_schedule
target:
  entity_id: switch.maxspect_reef_light
data:
  points:
    - {time: "09:00", level: 0}
    - {time: "12:00", values: [80, 100, 100, 40, 30, 20]}   # the E8 takes 8 values
    - {time: "20:00", level: 0}
```

```yaml
action: maxspect.easy_setup
target:
  entity_id: switch.maxspect_reef_light
data: {mode: auto, species: lps, sunrise: "10:00", sunset: "20:00"}
```

```yaml
action: maxspect.adjust_schedule   # or adjust_brightness with only brightness
target:
  entity_id: switch.maxspect_reef_light
data: {move: 30}   # minutes; or stretch: 60, or brightness: -10
```

```yaml
action: maxspect.set_cloud_pattern
target:
  entity_id: switch.maxspect_e8_light
data: {season: Summer, region: Bali}
```

```yaml
action: maxspect.preview_light   # set_photo_light takes the same values
target:
  entity_id: switch.maxspect_reef_light
data: {values: [80, 100, 100, 40, 30, 20]}   # the E8 takes 8 values
```

```yaml
action: maxspect.start_demo
target:
  entity_id: switch.maxspect_reef_light
data: {loop: false, time: "06:00"}
```

```yaml
action: maxspect.set_gyre_flow
target:
  entity_id: switch.maxspect_gyre_pump_power
data:
  pump_a: {pattern: Pulsing, speed: 60, pulse_time: 1}
  pump_b: {pattern: Synchronized, speed: 60}
```

```yaml
action: maxspect.set_gyre_schedule
target:
  entity_id: switch.maxspect_gyre_pump_power
data:
  points:
    - time: "08:00"
      pump_a: {pattern: Constant speed, speed: 50}
      pump_b: {pattern: Constant speed, speed: 50}
    - time: "22:00"
      pump_a: {pattern: Constant speed, speed: 30}
      pump_b: {pattern: Constant speed, speed: 30}
```

```yaml
action: maxspect.set_wave_pumps
target:
  entity_id: switch.maxspect_reef_tank_power
data: {mode_a: Pulsing, flow_a: 60, time_a: 1, mode_b: Synchronized, flow_b: 60}
```

### Good to know

- **The mode comes first.** As in the app, a light takes channel values only in
  mode Manual and a schedule only in mode Auto. A scene that sets the mode and
  the channels together can fail: use a script that sets the mode first. As in the
  app, the L165 forgets the color of a moonlight that is turned off, so a scene
  can bring it back in Blue.
- **No questions asked.** Where the app asks "are you sure?" (power on, pump
  off, forced heating, heater off), Home Assistant does it at once.
- **A Gyre pump that is off stays off** until you turn it on, and one that is
  paused for feeding stays paused until its time is over or you press *Resume
  pumps*. Everything else but power off is refused, also turning on a paused
  pump and *Start feeding pause* on a pump that is off.
- **The pump has to say its mode first.** Right after a connection Home Assistant
  waits up to 10 seconds for it before it sends anything but power on or off.
- **Changed the pump in the app while Home Assistant was not connected to it?**
  Press *Refresh schedule and settings* before you change its flow here.
- **The clock of the Gyre.** The app can set it when you open the pump there.
  Home Assistant sets it only with *Sync pump clock* and `set_gyre_schedule`.
  If you run a schedule without the app, press that button after a change to or
  from summer time, or let an automation press it once a day.
- **Feeding.** Home Assistant normally ends a feeding that it started: on the Gyre 15
  seconds after its countdown, on the Aquarium system usually with the first poll that
  comes 45 seconds or more after its duration, or up to two polls later if the tank
  does not answer. The Aquarium system therefore
  needs "Enable polling for updates" switched on. After a feeding of the
  Aquarium system that was started in Home Assistant, start one on the phone
  only when Home Assistant has shown the run mode *Normal* for a minute and
  nothing of the tank was changed here in that minute: a feeding started
  sooner can be taken for the old one and ended. A minute is usually enough.
  After a feeding that you stopped here within its first minute, wait two
  minutes. That it shows *Normal* is not enough: it shows a *Normal* that you
  select here at once. If the Gyre cannot be reached when its feeding should
  end, Home Assistant tries again every minute for 10 minutes. After
  that, press *Resume pumps*. Do the same if Home Assistant was restarted during
  a feeding while it could not reach the pump: it may not end that feeding. If it
  shows the pump as off, turn the pump on instead.
- **Aquarium system, stopping and starting again.** If you stop a feeding
  near its end and start another within a minute in Home Assistant,
  and the cloud is about 35 seconds or more behind, Home Assistant can
  lose track of the new end. A clock change during the feeding is not needed.
  **The pumps can stay stopped indefinitely.** Set the run mode to
  *Normal* to restart them.
  This happened in simulations with and without a clock change. The table
  shows how many feedings never ended in 704 tries at each delay.

  | Cloud delay | Clock changed, previous version (`76e8ed1`) | Clock changed, this version | Clock unchanged, either version |
  |---|---:|---:|---:|
  | 35 seconds | 65 | 77 | 84 |
  | 45 seconds | 138 | 162 | 180 |
  | 60 seconds | 218 | 200 | 200 |

- **Aquarium system, late restart.** Even without an outage, the pumps
  can restart one or two polls later than with the previous version.
  This happened in simulations for 1,810 of 79,848 feedings started in
  Home Assistant. The worst case added 89.1 seconds past the planned end.
  To end a feeding yourself, set the run mode to *Normal*.
- **Aquarium system, feeding started on the phone.**
  If you start another feeding on the phone while Home Assistant still
  remembers the old one, you can lose almost the whole feeding. In two
  simulations the cloud kept showing two minutes left for at least two
  minutes. Then the cloud refused two countdown requests in a row.
  Neither request reached the tank. Home Assistant saw the new duration
  both times but ended one phone feeding **57 minutes early** and the
  other **59 minutes 30 seconds early**. Both were set for an hour.
  In a separate simulation with the tank answering all other requests,
  the second feeding ended **59 minutes 29 seconds early** even with
  the previous version (`76e8ed1`). A feeding of the same or a shorter
  length can also end early.

  If Home Assistant has already finished its own feeding, it can leave
  the phone feeding alone. In simulations, this left a phone feeding
  running indefinitely in 12 of 60,000 random runs. The previous version
  ended it in all 12. Across all runs, fewer phone feedings went on
  indefinitely with this version (1,955 against 1,991). If the pumps
  stay stopped, set the run mode to *Normal*. These simulations used no real tank
  and cannot tell you how often this happens at home.
- **Feeding time remaining on the Gyre.** During feeding the sensor reads
  *unknown* when Home Assistant has no recent LAN status, even if the cloud
  has the right time. A value already on screen can stay until the next update.
  After LAN status returns, the sensor can still show *unknown* until the
  pump's next report or the next refresh, even if the cloud has the right time.
  In a test with no further pump reports, the next refresh showed the time
  30 seconds after the pump answered a heartbeat.
  While Home Assistant times a feeding it also waits for a countdown from the
  pump after the start command.
  With the LAN up, the display can freeze on an earlier feeding's time.
  This can also happen if Home Assistant restarts during a feeding that
  you started on the phone.
  In tests with a model pump it showed for 240 seconds after a refresh and
  273 seconds on a new connection. With *Use confirmed LAN control* off, the
  pump answered a read before the start reached it through the cloud. The old
  time showed for 59 seconds, or 912 seconds when the pump left the countdown
  out while feeding. After a stop and a new start on the phone during a short
  LAN outage it showed for 700 to 714 seconds. Check the feeding in the app.
  If Home Assistant started the feeding and then loses the LAN, it keeps
  the planned end if the pump already reported a countdown. Otherwise it
  uses the set duration plus 15 seconds, or the countdown in the cloud
  once that changes.
- **Clock of Home Assistant set during a feeding, or its computer asleep.**
  After either, look whether the pumps run again when the feeding should be
  over. To end a feeding yourself, press *Resume pumps*, or set the run mode of
  the Aquarium system to *Normal*.
  - Aquarium system: after a clock set back, the feeding can end as much later
    as the clock was set back, and the pumps stay stopped that long. That is
    not so if a poll, after the tank showed the feeding, finds the clock before
    the start of that feeding: from then on the tank's own countdown decides.
    Set forward, the countdown decides from the first poll at which the clock
    is 45 seconds or more past the planned end. When the countdown decides, the
    feeding usually ends up to a minute early.
    While the computer sleeps, Home Assistant cannot restart the pumps.
    In one simulation it slept for an hour starting 50 seconds before
    a one-hour phone feeding was due to end. The pumps restarted 3,579
    seconds late even though the cloud refused no requests. With the
    previous version (`76e8ed1`) they restarted 51 seconds early.
    Reloading the integration or restarting Home Assistant while the
    cloud refuses requests can also delay the end.
    Check the pumps after the computer wakes.
    If Home Assistant cannot reach the cloud or the cloud answers slowly,
    the feeding can end late. If an outage starts at the last poll,
    **the pumps stay stopped until contact returns and the tank accepts
    *Normal*.** This can happen if the tank goes offline, Home Assistant
    cannot read its status or the cloud refuses all commands.
    If the clock jumps past the end in the first half minute, before the
    tank showed the feeding, Home Assistant can end it right after its start
    or, if the cloud is slow, miss it altogether.
  - Gyre: the countdown that the pump tells over the LAN keeps correcting the
    planned end while it has time left. In between, and without the LAN, Home
    Assistant goes by its own clock. A clock set back, or a sleep, can end the
    feeding that much later. After a clock set back, Home Assistant can also
    end a feeding that you start on the phone later. A clock set forward can
    end the feeding that much earlier, at worst right after its start: the
    pumps then start. After steps forward and sleeps of more than 10 minutes
    together, Home Assistant may not end the feeding at all, in rare cases
    also after less.
- **Gyre without a LAN connection: turning on and resuming are both refused?**
  The pump told one thing over the LAN and the cloud still has an older state.
  It ends when the pump reports again, within a few minutes. To try it sooner,
  call the action `switch.turn_off` for the power switch and turn the pump on
  within a few seconds: after 8 seconds the old state in the cloud can count
  again. If that is refused too, wait for the pump's next report, or reload the
  integration and use what fits the state it then shows, *Resume pumps* or the
  power switch.
- **Aquarium 20, power.** *Power* sends 1 for on and 0 for off, as the app does.
  The version before this one sent the reverse. The vendor's own description of
  the value says the opposite of the app, and nobody has checked it on a real
  tank. If the switch works the wrong way round, [open an issue](../../issues) and
  use the app until it is fixed.
- **Aquarium 20.** After turning the circulation pump on again, check that the
  water moves. The direction of its power switch comes from the app and has not
  been checked on a real tank. The light must stay on for at least 4 hours, also
  between two changes: to move the period later, set the off time first. If that
  is refused too, go through a time in between. Between two presses of *Toggle
  light*, wait until *Light on* has changed.
- **Photo light of L260/L265/L290 and E8.** Opening the light in the app while it
  is in Photo mode sends the app's own photo light, which replaces the values
  you set here. Change to Manual or Auto before you open the app.
- **E8.** After a schedule change, set power saving again if you use it.
- **Turning off a whole area while the demo or a preview of a light runs** can
  end with the error "Stop it first" for that light, because its other switches
  are refused then. The light still goes off, but a script stops at that step.
  Stop the demo first, or turn off only the switch *Light*.
- **L165.** The app has no off button for this light. *Light* uses the off mode
  from the light's own list of modes, which has not been checked on a real light.
  Opening the light in the app while it is off sets it to mode Manual.

### First test on a real device

1. Press the clock button (*Sync clock*, *Sync time* or *Sync pump clock*).
2. Open the app and check that the clock is right and no schedule changed. For
   the Gyre this does not prove that the button works, because the app can set
   the clock itself.
3. Change one harmless value, such as the feeding duration or the moonlight
   brightness, and check it in the app.
4. Then try the rest while you can see the tank. Do not start with the factory
   reset, the heater or the power of the main pump.

Please [open an issue](../../issues) with what worked and what did not.

### Saved schedules and programmed power

Gyre schedules and manual settings are saved using Home Assistant storage and
restored before connecting. Old RPM, connection/error flags and operating mode
are not restored as live readings. Invalid or missing program responses never
replace the last valid saved program.

The **Saved schedule** sensor exposes all daily entries in its `entries`
attribute. **Pump A/B active pattern** and **Pump A/B programmed power** select
the active entry using the controller clock, or Home Assistant local time until
the controller reports its clock after startup. Percentages are programmed
settings, not instantaneous output or electrical watts. Alternating settings
include the signed secondary percentage in `alternate_power_percent`. If the
pump has an Alternating setting that cannot work, because its speed is not above
its lowest speed, the entry has a `problem` attribute, where the app shows a
warning.

**Refresh schedule and settings** requests data without writing settings. The
integration also requests settings over LAN every minute. The refresh status
and last received timestamp distinguish saved values from a fresh report.
On the tested XF350CE firmware, these reads can receive only an acknowledgement
and live deltas; opening the device page in Syna-G triggers a full program
report. The integration preserves saved values when that report is absent.
Reliable app-independent full-program refresh remains unverified, including
when tested through the documented cloud WebSocket read API.

[Example Gyre dashboard](examples/gyre-dashboard.yaml) includes the schedule,
per-pump patterns and percentages, feeding controls, and on-screen renewal
instructions. Adjust its entity IDs to match your installation.

The original channel power sensors remain enabled as **raw** electrical values.
Their former watt unit was unverified. Maxspect specifies **5–52 W for XF350CE**,
but the app defines `Current_A/B` as firmware-specific and `Bak24` as reserved;
there is no documented conversion from these bytes to watts. Do not infer a
scale merely from rated maximum power. Voltage and RPM decoding is unchanged.
See [Maxspect's specifications](https://www.maxspect.com/en/innovate-series/617-gyre-300-ce).

## Contributing & Adding New Devices

**ICV6 device owners:** if you own an ICV6-connected device marked ❓, please try the integration and open an issue with your experience.

**Gizwits device owners:** I only own a Gyre XF330CE. To test other Gizwits devices:

1. **Enable debug logging** in `configuration.yaml`:

   ```yaml
   logger:
     default: warning
     logs:
       custom_components.maxspect: debug
   ```

2. Restart HA and add the integration. Look for your device's product key in the logs:

   ```
   Cloud account has 1 devices. Unknown product keys: ['<KEY>']
   ```

3. **[Open a New Device Support issue](../../issues/new?template=new_device_support.md)** with:
   - Your device model and product key
   - The debug log from startup through a control action, without your email
     address, IP addresses and device ids
   - Which entities appeared and whether they responded correctly

### Submit a PR

Code fixes and improvements are welcome. Key files:

- ICV6 protocol: [`icv6_api.py`](custom_components/maxspect/icv6_api.py), [`icv6_coordinator.py`](custom_components/maxspect/icv6_coordinator.py)
- Gizwits devices: one file per product in [`devices/`](custom_components/maxspect/devices), [`const.py`](custom_components/maxspect/const.py), [`coordinator.py`](custom_components/maxspect/coordinator.py)

---

MIT

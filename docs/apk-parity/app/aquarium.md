# Aquarium: what the Syna-G app does with the two aquarium products

> **About this file.** What the vendor's app does with the aquarium system T-60A to T-180A (Tg) and the 20 L aquarium (C20).
>
> - **Source.** Written from the decompiled Syna-G+ 1.6.7 app: the APK `Syna_G_Cloud_P_com.maxspect.synag.cloud.cn_V_v1.6.7.apk`, decompiled with jadx. It was written before the integration was extended. Nothing in it was tried on a real device by the author. "I" is the author of the report.
> - **App paths.** jadx writes two folders, `sources/` (Java) and `resources/` (layouts, texts). `B` is the app's own package, `sources/com/maxspect/synag/cloud/cn`. A bare Java file name such as `Foo.java:12` is a file in that package. A bare Python file name is a file of this integration. The decompiled app is not in this project.
> - **Other short names** (T, TS, NG, C, CS, CM, STR, HA and so on) are in the table under "Path aliases used in every citation". SO is a file inside the APK.
> - **Integration paths.** Line numbers of files of this integration, of its tests, of `README.md` and of `MAXSPECT_PROTOCOL.MD`, and everything said about what the integration "has today", describe commit `45683a3`, before this work.
> - **Corrections from review** are at the end of the file. They win over the text above them.
> - **Plan.** Sections A8 and B8 are the first build plan. [design.md](../design.md) wins over them.
> - **The code of the integration is the truth** where it differs from this file.

Two products, two parts. A shared part comes first because the number and byte rules are the same for both.

- **Part A**: aquarium system "SleeveBarrel" (套缸, app name "Smart Aquariums"), T-60A to T-180A, key `11c81d63c4194a81aa05e297b94bd493`. Called **Tg** below.
- **Part B**: 20 L aquarium (20缸, app name "Pico 2" / "Smart Pico Tank-FUN"), key `254085a8db274ffaa4add3be7f8f2af6`. Called **C20** below.

SEEN = read in code. GUESS = inferred, needs a live check.

## Path aliases used in every citation

| Alias | File or directory |
|---|---|
| B | `sources/com/maxspect/synag/cloud/cn` |
| T | `B/ControlModule/TgModule` |
| TS | `T/ControlSettingsModule` |
| NG | `T/NewGosSleeveBarrelControlActivity.java` (Tg main screen) |
| VB | `T/GosVatControlModuleBaseActivity.java` (Tg parser) |
| C | `B/ControlModule/C20Module` |
| CS | `C/ControlSettingsModule` |
| CM | `C/GosWeiquDeviceHXSA1ControlActivity.java` (C20 main screen) |
| CB | `C/GosC20ControlModuleBaseActivity.java` (C20 parser) |
| D | `B/view/dialog` |
| BA | `B/CommonModule/GosBaseActivity.java` (sendCommand) |
| STR | `resources/res/values-en/strings.xml` (`values/strings.xml` is Chinese) |
| LAY | `resources/res/layout` |
| SDK | `sources/com/gizwits/gizwifisdk/api/GizWifiDevice.java` |
| SO | `lib/arm64-v8a/libGizWifiDaemon.so` (addresses, disassembled with rizin) |
| HA | `custom_components/maxspect` |
| LS-Tg, LS-C20 | the data point schema that the vendor's cloud (US server) returned for the Tg key and for the C20 key on 2026-12-22. The Tg one is not in this project. The C20 one is the same file as `custom_components/maxspect/models/254085a8db274ffaa4add3be7f8f2af6.json` |

The us, eu and zh live schemas are byte-identical for both products (checked with `cmp`).

---

# Shared part: numbers, booleans and bytes

## S1. Ratio attributes: real degrees everywhere except the binary wire

**The app puts real degrees in the map and reads real degrees back. It never scales.**

| Step | What happens | Source |
|---|---|---|
| Write, Java | Values go unchanged into the JSON that is passed to the native daemon. No ratio. | SEEN SDK:1694-1751 |
| Write, daemon, binary protocol (LAN and MQTT) | `raw = (value - addition) / ratio`, rounded, then checked against the schema min and max in raw units. Outside: error 8037. Strings are parsed with `atof` first. | SEEN SO 0x122874, 0x122c10, 0x122c7c |
| Read, daemon, binary protocol | `value = raw * ratio + addition` for uint8 and big-endian uint16. The app gets the result. | SEEN SO 0x1280bc-0x1280c4 |
| Read, daemon, cloud JSON (`/app/devdata/<did>/latest`) | JSON numbers are copied unchanged to the app, which shows them unchanged. So the cloud JSON carries real degrees. | SEEN SO 0xe7e30, 0xe81c8, 0x124ee8 |
| Write, daemon, cloud JSON (websocket) | Numbers are sent unchanged. | SEEN SO 0x11edc8, 0x11f040-0x11f060 |
| Read, app | Tg temperatures and C20 temperatures and calibrations accept Integer or Double and are stored as they are. | SEEN VB:433-460, CB:876-888, CB:941-954 |
| Constants `CALIBRATION1_RATIO`, `TEMPERATURE1_RATIO` and so on | Declared, never used. | SEEN CB:79-84, CB:248-253 |

Limit of this evidence: the daemon uses the JSON paths only for some device types, and I did not resolve the check it makes for these two products. That REST `/latest` returns real degrees **for these two products** is therefore a strong GUESS: same endpoint the integration uses, and no other step in the daemon or app could convert the number. One live reading settles it: a tank reports about 25, not about 50.

**Is `MaxspectGenericTempSensor` right to halve? No.** HA/sensor.py:326 does `round(int(val) / 2.0, 1)`. A cloud value of 25.5 becomes `int(25.5)` = 25, then 12.5. It must be `float(val)`. Halving is only right for a raw byte taken from the LAN binary payload, and the integration does not parse that for these products (HA/coordinator.py:121-128).

| Attribute | Product | ratio / addition | App and cloud value | Raw on the binary wire |
|---|---|---|---|---|
| Temp_051, Temp_052, Temp_High_Alert_05, Temp_Low_Alert_05 | Tg | 0.5 / 0, uint8 | 26.5 | 53 = `35` |
| same | Tg | | 23.0 | 46 = `2E` |
| Temperature1, Temperature2 | C20 | 0.5 / 0, uint16 big endian | 25.5 | 51 = `00 33` |
| same | C20 | | 24.0 | 48 = `00 30` |
| Calibration1, Calibration2 | C20 | 0.5 / -10, uint8 | -0.5 | (-0.5 + 10) / 0.5 = 19 = `13` |
| same | C20 | | +1.0 | 22 = `16` |
| same | C20 | | 0 / -5 / +5 | 20 = `14` / 10 = `0A` / 30 = `1E` |

**Example, Tg high alarm 26.5:** map value is Double `26.5`, JSON `26.5`, raw wire byte `35`. But the app's own alarm screen cannot reach 26.5: it allows 28 to 31 only (see A5).

## S2. Booleans

- Reads: bool attributes arrive as Boolean. SEEN VB:324-420.
- Writes: the app sends Boolean for most bools, but Integer 0/1 for some (`Switch_NIght_Lamp`, `Open_On_Lamp`, `Switch_Temperature`). The daemon accepts both: non-zero becomes 1. SEEN SO 0x122918.
- One reverse case: Tg `bak5` is uint8 in the schema, and the app sends a Boolean (TS/SetAlarmActivity.java:174). The daemon turns true into 1.0 and false into 0 before encoding. SEEN SO jump table 0x288498, 0x12017c, 0x1200e4. In HA send Integer 1 or 0 for `bak5`.
- On the JSON path a map Boolean becomes JSON `true`/`false`, and an Integer stays a number. SEEN SO jump table 0x288484 to `CreateFalse`/`CreateTrue`.

## S3. Binary attributes

- The app usually sends **short, unpadded** arrays. On the binary path the daemon pads with zero bytes **on the right** to the schema length. SEEN SO 0x1226c0-0x122714. Longer arrays are cut to the schema length. SEEN SO 0x1226cc, 0x1233d8.
- On cloud JSON, binaries are **hex strings without spaces**, in both directions. SEEN SO 0x11ef84-0x11efc0 (write), 0x124c34 (read). That REST `/app/control` takes the same form is a strong GUESS.
- Safe choice for HA: send the array padded with zeros to the schema length as a hex string. This gives the same bytes the device gets from the app on the LAN path. GUESS that the server pads by itself if you do not.
- Java bytes are signed, but no value in this report is above 0x7F.

## S4. How a write leaves the app

`sendCommand(device, key, sn, value)` makes a one-key map; a varargs form and an entity form make a map with several keys. A null value sends nothing. SEEN BA:342-350, BA:352-362, BA:364-562. The `sn` number is only a sequence number that comes back in the reply; HA does not need it.

## S5. Clock write (both products)

`Time`, 7 bytes: `[0 = write, year % 100, month 1-12, day, hour, minute, second]`, local phone time. SEEN NG:1991-1995, CM:958-962.

- 2026-12-22 14:05:09 → `00 1A 0C 16 0E 05 09`
- 2027-01-03 07:30:00 → `00 1B 01 03 07 1E 00`

Tg: sent when the screen opens and again after 10 s (LAN) or 20 s (cloud). C20: sent on the first data and when the device becomes controllable. Timers inside both devices depend on this clock (GUESS), so HA should offer it.

---

# Part A: aquarium system (Tg)

## A0. Which screen is real

| Class | Reachable? | Evidence |
|---|---|---|
| `NewGosSleeveBarrelControlActivity` | **Yes** | Started from B/DeviceModule/NewMainActivity/RenewFragment/DevicesFragment.java:508, B/DeviceModule/GosDeviceListFragment.java:214, B/PushModule/JPushReceiver.java:218. SEEN |
| `GosSleeveBarrelControlActivity` (old) | **No** | Only a manifest entry (resources/AndroidManifest.xml:303), no code starts it. SEEN |
| `AlgaeCylinderLampActivity` | **No** | Started only from the old activity, T/GosSleeveBarrelControlActivity.java:243. SEEN |
| Password dialog | **No** | Listener wired (TS/SleeveBarrelSettingsActivity.java:190-198), dialog never shown. SEEN |

The bundled schema (86 attributes) and the live one (63) differ in ids, types and names. Use the live one only. Old-only names include `Switch_All`, `Level_Skimmer`, `Maunal_Algal_Lamp`, `Auto_Algal_Lamp`, `Auto_Feed`, `Stop_Feed`, `Position_01-03`, `bak16-27`. Changed: `Maunal_Wave_Pump` 9 → 19 bytes, `Auto_Wave_Pump` 68 → 254, `Manual_Feed` 12 → 21, `Time_Water_Exchange` binary → uint8, `bak11`-`bak15` uint8 → binary.

## A1. Screens and features

**Main screen** (NG)

| Label | String | What it does | Source |
|---|---|---|---|
| FOT / LPS/Hybrid / SPS | STR:536-538 | Quick presets. Confirm first: "Please select the type of corals kept in your aquarium" + "Are you sure to use the … settings?" | SEEN NG:767-801, NG:803-872 |
| Feeding mode | STR:1047 | Dialog: duration, Start, Exit | SEEN NG:473-503 |
| Water change | STR:1057 | Dialog: duration, start/stop, finish tone | SEEN NG:504-537 |
| Save settings | STR:529 | Save, load or share a preset (3 attributes) | SEEN NG:638-704, NG:967-980 |
| Child Safety | STR:456 | Toggles the child lock | SEEN NG:916-930 |
| Turn off | STR:1068 | Power off, no confirm | SEEN NG:931-934 |
| (scene button) | | Does nothing, hidden | SEEN NG:907-910 |
| Temperature monitor | STR:1079 | "Main tank" and "Sump tank" in °C and one status text | SEEN T/adapter/NewTempStateAdapter.java:49-94 |
| Temperature alert settings | STR:1106 | Shows "Lowest temp." and "Highest temp."; opens the alarm screen | SEEN T/adapter/NewTempStateAdapter.java:34-48 |
| Gyre flow pumps | STR:1110 | Pump A and B mode and flow; opens its screen | SEEN T/adapter/NewDeviceStateAdapter.java:99-158 |
| Protein skimmer | | Level, error picture, collection cup picture | SEEN T/adapter/NewDeviceStateAdapter.java:159-178 |
| Return pump | STR:1111 | Level, error picture | SEEN T/adapter/NewDeviceStateAdapter.java:179-194 |
| Water Level Sensor | STR:525 | Firmware 4.7+ only | SEEN T/adapter/NewDeviceStateAdapter.java:195-209 |
| Refugium Light | | Firmware 4.7+ only | SEEN T/adapter/NewDeviceStateAdapter.java:210-252 |
| Main lights | STR:1109 | A separate grouped MJ lamp, **not** this device's attributes | SEEN NG:356, NG:418 |

**"Aquarium Settings" menu** (STR:1269, TS/SleeveBarrelSettingsActivity.java): Main pump settings, Gyre flow pumps settings, Skimmer settings, Alarm & warning tone settings, Rename device, Hardware information.

## A2. Writes

| Label | Attribute | Exact value in the map | Range and step in the UI | Notes | Source |
|---|---|---|---|---|---|
| Turn off | `Mode_Run` | Integer 1 | | No confirm | SEEN NG:932 |
| Start (after "The current device is turned off, do you want to turn it on?") | `Mode_Run` | Integer 0 | | Dialog appears by itself when Mode_Run is 1; Cancel leaves the screen | SEEN NG:1223-1238 |
| Feeding: Start / Exit | `Mode_Run` | Integer 3 / 0 | | App also sends 0 when its own countdown ends | SEEN NG:478, NG:485, D/SetFeedTimeDialog.java:196-204 |
| Feeding mode duration | `Manual_Feed` | byte[], byte 1 = minutes / 5, other bytes unchanged | 5, 10, 15, 20, 25, 30 min, 1, 2, 3, 6 h | See A2.1 | SEEN NG:486-502, D/SetTimeDataDialog.java:124-134 |
| Water change: start / stop | `Mode_Run` | Integer 2 / 0 | | Counts **up**, never stops by itself | SEEN NG:509, NG:516, D/SetWaterChangeTimeDialog.java:226-232 |
| Water change duration | `Time_Water_Exchange` | Integer = minutes / 10 | 30 min, 1, 1.5, 2, 3 h → 3, 6, 9, 12, 18 | Default 3 | SEEN NG:519-530, D/SetTimeDataDialog.java:136-140 |
| Water change finish tone | `Switch_Buzzer_Water_Exchange` | Boolean | | Also on the alarm screen | SEEN NG:535, TS/SetAlarmActivity.java:145-175 |
| Read feed countdown | `Countdown_Feed` | `01 00 00 00` | | Sent once when Mode_Run is 3 | SEEN NG:1239-1242 |
| Read water-change time | `Countdown_Water_Exchange` | `01 00 00 00` | | Sent once when Mode_Run is 2 | SEEN NG:1243-1246 |
| Child Safety | `Switch_Child_Lock` | Boolean, toggled | | | SEEN NG:927 |
| Presets | 5 attributes in one map | See A2.2 | | Confirm dialog | SEEN NG:803-872 |
| Load a saved or scanned preset | `Maunal_Wave_Pump`, `Maunal_Skimmer`, `Level_Main_Pump` in one map | byte[] each | not range checked | The values come from the vendor's server, see A2.7 | SEEN NG:692, NG:979 |
| Load gallery entry 1, 2 or 3 (FOT, LPS, SPS) | the 5 attributes of A2.2 | See A2.2 | | **No** confirm dialog | SEEN NG:650-652, B/RecordModule/RecordLoadActivity.java:430-441, B/GosApplication.java:368-375 |
| Main pump (Apply) | `Level_Main_Pump` | 2 bytes `[on 0/1, level]` | level 1-10, step 1 | Toast "Settings updated successfully" | SEEN TS/PrimaryPumpActivity.java:198-203 |
| Skimmer (Apply) | `Maunal_Skimmer` | 2 bytes `[on 0/1, level]` | level 1-10, step 1 | Same screen class | SEEN TS/PrimaryPumpActivity.java:204-210 |
| Skimmer overflow alarm tone | `Switch_Buzzer_01` | Boolean | | Sent at once, no Apply | SEEN TS/PrimaryPumpActivity.java:193 |
| Gyre pumps on / off | `Mode_Wave_Pump` | Integer 0 = running, 2 = off | | The schema only names 0 and 1; 2 is what the app uses | SEEN TS/MakeWavePumpActivity.java:786, :796, read :332-344 |
| Gyre pumps (Apply) | `Maunal_Wave_Pump` | 7 to 9 bytes | See A2.3 | | SEEN TS/MakeWavePumpActivity.java:693-777 |
| High temp. alarm value(℃) | `Temp_High_Alert_05` | Double, real degrees | 28-31, step 0.5 | | SEEN TS/SetAlarmActivity.java:95, LAY/activity_set_alarm.xml:32-40 |
| Low temp. alarm value(℃) | `Temp_Low_Alert_05` | Double, real degrees | 20-23, step 0.5 | | SEEN TS/SetAlarmActivity.java:106, LAY/activity_set_alarm.xml:57-64 |
| Key tone | `bak5` | Boolean (use 1/0) | | | SEEN TS/SetAlarmActivity.java:145-175 |
| Temp. probe (tone) | `Switch_Buzzer_05` | Boolean | | | same |
| Overflow sensor (tone) | `Switch_Buzzer_01` | Boolean | | | same |
| Water Level Sensor (tone) | `Switch_Buzzer_02` | Boolean | | | same |
| Low Water Level Alarm | `bak8` | Integer 1 / 0 | | Firmware 4.7+ | SEEN TS/WaterLevelActivity.java:122-125 |
| Refugium light power, timer, start, duration | `bak11` | whole array, see A2.4 | | Firmware 4.7+ | SEEN TS/AlgalLampActivity.java:226, :268, :285, :289, :305, :330 |
| Confirm update and reboot | `bak7` | Integer 2 | | **Firmware upgrade. Do not build.** | SEEN NG:1304-1319 |
| Clock | `Time` | S5 | | | SEEN NG:1994 |
| Password | `Password` | `[length][UTF-8]` | 0-16 characters | **Unreachable. Do not build.** | SEEN TS/SleeveBarrelSettingsActivity.java:196, D/SetDevicePasswordDialog.java:114-124 |

Writes that the first list of this work did not have: `Switch_Buzzer_05`, `Switch_Buzzer_02`, `bak5`, `Time`.

### A2.1 `Manual_Feed` (21 bytes)

Schema: `[content length][duration][skimmer][wave pump …]`. The app changes **only byte 1** (duration in units of 5 min) and sends back the rest as received. If it has no array yet, it makes a 2-byte one, `00 01`. SEEN NG:285-291, NG:499, NG:879-883.

Values: 5 min `01`, 10 `02`, 15 `03`, 20 `04`, 25 `05`, 30 `06`, 1 h `0C`, 2 h `18`, 3 h `24`, 6 h `48`.

- 10 min, nothing received before → `00 02`
- 3 h, nothing received before → `00 24`

What the skimmer and pumps do during feeding (bytes 0 and 2 onward) is not settable in the app.

### A2.2 Presets (all SEEN NG:803-872)

| Preset | `Maunal_Wave_Pump` | `Maunal_Skimmer` | `Level_Main_Pump` | Low | High |
|---|---|---|---|---|---|
| FOT | `06 00 01 07 00 01 07` | `01 07` | `01 09` | 23.0 | 27.0 |
| LPS/Hybrid | `07 01 01 06 02 05 01 06` | `01 07` | `01 09` | 23.0 | 27.0 |
| SPS | `06 04 01 09 06 01 09` | `01 07` | `01 09` | 23.0 | 26.0 |

Meaning: FOT = both pumps constant +70 %. LPS = A pulsing +60 % with time byte `02` (0.2 s, shorter than the UI allows), B synchronized +60 %. SPS = A random +90 %, B anti-synchronized +90 %. Skimmer on at 7, main pump on at 9.

### A2.3 `Maunal_Wave_Pump` (19 bytes in the schema, 7 to 9 used)

| Offset | Content |
|---|---|
| 0 | number of bytes that follow (6, 7 or 8) |
| 1 | mode A |
| 2 | direction A: 1 = plus, 0 = minus. 0 % is sent with direction 0 |
| 3 | speed A in tens of percent, 0-10 |
| (4) | time A, **only if mode A is 1 or 2** |
| next | mode B, direction B, speed B |
| (next) | time B, **only if mode B is 1 or 2** |

Time byte: `(unit << 6) | number`. Unit 0 = tenths of a second, unit 1 = whole seconds.

| s | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 | 0.9 | 1 | 1.5 | 2 | 4 | 6 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| byte | 04 | 05 | 06 | 07 | 08 | 09 | 41 | 0F | 42 | 44 | 46 | 4A |

Modes:

| Value | Label | A | B |
|---|---|---|---|
| 0 | Constant Speed Mode | yes | yes |
| 1 | Pulsing Mode | yes | yes |
| 2 | Gradual Pulsing Mode | yes | yes |
| 3 | Alternating Mode | not selectable | not selectable |
| 4 | Random mode | yes | yes |
| 5 | Synchronized | no | only if mode A is not 0 |
| 6 | Anti-Synchronized | no | only if mode A is not 0 |

Choosing A = 0 while B is 5 or 6 resets B to constant +50 %. SEEN TS/MakeWavePumpActivity.java:211-223.

Speed ("The max flow", STR:736): mode 0 allows -100 to +100 % in steps of 10, including 0. All other modes allow only ±20 to ±100 %. SEEN D/SetWavePumpNumDialog.java:96-141. Times ("The max flow duration", STR:747): SEEN D/SetWavePumpNumDialog.java:143-157.

Worked examples (from TS/MakeWavePumpActivity.java:693-777):

- A constant +70 %, B constant +70 % → `06 00 01 07 00 01 07`
- A pulsing +60 % 0.4 s, B synchronized +60 % → `07 01 01 06 04 05 01 06`
- A gradual -50 % 2 s, B pulsing +100 % 1.5 s → `08 02 00 05 42 01 01 0A 0F`

The third one padded to 19 bytes: `08 02 00 05 42 01 01 0A 0F` + ten `00`.

### A2.4 `bak11` = refugium lamp (10 bytes)

| Offset | Content |
|---|---|
| 0 | 0 off, 1 on by hand, 2 on with timer |
| 1, 2 | start hour 0-23, start minute 0-59 |
| 3, 4 | end hour, end minute = (start + duration) mod 24 h |
| 5-9 | unknown; the app sends them back as received |

- Power button: 0 ↔ 1. Turning on always gives 1 (timer off). SEEN TS/AlgalLampActivity.java:301-346
- "Timer" (STR:655): on → 2, off → 1. Only usable while the lamp is on. SEEN TS/AlgalLampActivity.java:281-292
- "Start Time": keeps the duration and moves the end. SEEN TS/AlgalLampActivity.java:195-235
- "Duration" (STR:653): whole hours 1-23. SEEN TS/AlgalLampActivity.java:242-277, D/SetAlgalDurationTimeDialog.java:66-69

Examples (last five bytes zero):

- timer, 09:00 for 9 h → `02 09 00 12 00 00 00 00 00 00`
- timer, 20:30 for 9 h (ends 05:30) → `02 14 1E 05 1E 00 00 00 00 00`

HA must read the current array first and refuse to write if it is not known.

### A2.5 Two-byte levels

- `Level_Main_Pump` or `Maunal_Skimmer`: off, level 7 → `00 07`; on, level 10 → `01 0A`.

### A2.6 The other `bak*` attributes the app uses

| Attribute | Meaning | Source |
|---|---|---|
| `bak1` (alert, the only one the app reads from the `alerts` map) | 1 = water level too low | SEEN VB:537-546, TS/WaterLevelActivity.java:122-175 |
| `bak5` | key tone, 0/1 | SEEN TS/SetAlarmActivity.java:145 |
| `bak6` | firmware version, dot after the first digit: 46 → 4.6 | SEEN NG:1259-1261 |
| `bak7` | 1 = update available; app writes 2 to start it | SEEN NG:1304-1319 |
| `bak8` | low-water alarm on, 0/1 | SEEN TS/WaterLevelActivity.java:122-125 |
| `bak11` | refugium lamp | A2.4 |

### A2.7 Saved presets use the vendor's server: do NOT build

- Save and Share upload the settings to `http://api.maxspect.com/maxspect/share/auth/save.do`, plain http (NG:593, B/GosApplication.java:235). The saved picture holds only a QR code with the server's id (B/RecordModule/NewRecordSaveActivity.java:240, :317).
- Loading, also your own preset, asks the same server for that id (NG:599, B/RecordModule/RecordLoadActivity.java:283).
- HA must not contact this server. HA scenes do the same job; the built-in presets of A2.2 need no server.

## A3. Reads

| Attribute | Parsing | Shown as |
|---|---|---|
| `Temp_051` / `Temp_052` | real °C | "Main tank" / "Sump tank". SEEN NG:1253-1254 |
| `Temp_Low_Alert_05` / `Temp_High_Alert_05` | real °C | "Lowest temp." / "Highest temp." |
| `Level_Low_051`, `Level_Low_052` | bool | "Temp. is too low" |
| `Level_High_051`, `Level_High_052` | bool | "Temp. is too high" (wins over low) |
| `Level_Temp_Error_05` | bool | "Temp. error" (wins over all) |
| none of these | | "Ideal temperature". Order: SEEN T/adapter/NewTempStateAdapter.java:59-94 |
| `Mode_Run` | 0 normal, 1 off, 2 water change, 3 feeding, 4 scene (schema; app has no handling for 4) | SEEN NG:1223-1246 |
| `Manual_Feed` | byte 1 × 5 min | SEEN D/SetFeedTimeDialog.java:187 |
| `Countdown_Feed` | bytes 1, 2, 3 = h, m, s **left** | SEEN D/SetFeedTimeDialog.java:190-191 |
| `Countdown_Water_Exchange` | bytes 1, 2, 3 = h, m, s **elapsed** | SEEN D/SetWaterChangeTimeDialog.java:226-232 |
| `Time_Water_Exchange` | × 10 min; 0 or less → app uses 3 | SEEN NG:893-898 |
| `Level_Main_Pump`, `Maunal_Skimmer` | byte 0 = on, byte 1 = level; off shows level 0 | SEEN NG:1274-1290 |
| `Maunal_Wave_Pump` | A2.3 | SEEN T/adapter/NewDeviceStateAdapter.java:117-157 |
| `Mode_Wave_Pump` | 0 running, 2 off | SEEN TS/MakeWavePumpActivity.java:332-344 |
| `Push_A_Wave_Pump`, `Push_B_Wave_Pump` | alert | Error picture on the Gyre card. SEEN T/adapter/NewDeviceStateAdapter.java:104 |
| `Push_Skimmer` | alert | Error picture on the skimmer card |
| `Push_Main_Pump` | alert | Error picture on the return pump card |
| `Level_Water_01` | bool, 1 = collection cup full | Cup error picture |
| `bak1` | 1 = low | "Water level is too low, please replenish water." / "Normal water level" |
| `Serial_Number` | 12 bytes, one character each | "Hardware information". SEEN TS/SleeveBarrelSettingsActivity.java:228-241 |

Phone alarm texts for the same events (STR:417-424): High Temperature Alarm, Low Temperature Alarm, Low Water Level Alarm, Collection Cup Overflow Alarm ("The collection cup is full, the protein skimmer has stopped working…"). Other alerts are only logged.

**Pump fault alerts may never light up in the app.** `Push_Main_Pump`, `Push_Skimmer`, `Push_A_Wave_Pump` and `Push_B_Wave_Pump` are type `alert` in the live schema. The SDK delivers alerts in a separate `alerts` map (SEEN SDK:853-1010), but the Tg parser looks for these four only in the `data` map (SEEN VB:334-344) and takes only `bak1` from `alerts` (SEEN VB:537-546). So the error pictures probably stay normal on Wi-Fi devices (GUESS: an app bug left from the old schema). The meaning is clear from the schema (0 normal, 1 fault), so HA should still show them. In cloud JSON they should be in `attr` next to the others (GUESS, check live).

There is no "not available" value in the code. A missing array is null and the card stays empty.

## A4. Differences by model and version

- Firmware (`bak6`) **4.7 or higher** adds the "Water Level Sensor" and "Refugium Light" rows. Until data arrives the app assumes 4.6. SEEN NG:280-281, NG:305-329, NG:1291-1302.
- `Model_Product` (T-60A … T-180A, T-S) is parsed and never used. No model hides or limits anything. SEEN VB:424.
- No check on serial number.

## A5. Limits and safety rules

- **Alarm ranges: high 28-31 °C, low 20-23 °C, step 0.5.** Presets go lower: 27.0 and 26.0. So the app's lowest high-alarm value anywhere is 26.0.
- **What the app blocks:** Gyre pumps off (`Mode_Wave_Pump` 2): a full-screen view stops every change and Apply (TS/MakeWavePumpActivity.java:299, :343, :795; LAY/activity_make_wave_pump.xml:408-414). Main pump or skimmer off: the level slider is disabled (TS/PrimaryPumpActivity.java:128, :191). Refugium: start time and duration only while the timer is on, `bak11[0]` = 2 (TS/AlgalLampActivity.java:286-290, :437, :452, :467).
- **Side effect in the app:** opening the alarm screen writes the alarm values back. A value outside the range is moved into it first, both below and above, so opening the screen after the SPS preset silently changes the high alarm from 26.0 to 28.0. In the same way the pump and skimmer screen turns a stored level 0 into 1 on Apply (TS/PrimaryPumpActivity.java:129). SEEN TS/SetAlarmActivity.java:138-146, B/view/CustomizeGoodsAddView.java:122-125, :154-182. Do not copy this.
- Levels 1-10. Zero is not a level; use the on byte.
- Water change has no automatic end in the app: its timer counts up and never sends stop. GUESS: the pumps stand still in this mode. Whether the device resumes by itself is unknown, so HA should show the mode clearly.
- Presets ask for confirmation. Power off does not.
- There is no heater or thermostat in this product, and no minimum flow rule in the app.

## A6. Live attributes the app never writes or shows: do NOT build

`Restore` (factory reset), `Switch_Feed`, `Switch_Water_Exchange`, `Model_Product`, `Mode_Skimmer`, **`Auto_Skimmer`** (skimmer schedule), **`Auto_Wave_Pump`** (wave pump schedule), `Display_Wave_Pump`, `Level_Water_02`, `Push_Alert_01`, `Push_Alert_02`, `Push_High_051`, `Push_Low_051`, `Push_High_052`, `Push_Low_052`, `Push_Temp_Error_05`, `Push_Alert_Water_Exchange`, `bak2`, `bak3`, `bak4`, `bak9`, `bak10`, `bak12`, `bak13`, `bak14`, `bak15`. Also not to build although the app has code: `bak7` (firmware), `Password` (unreachable).

Checked by a search for each name outside the parser: no use. SEEN.

**So there is no skimmer schedule and no wave pump schedule in the app.** Schema text for reference only: `Auto_Skimmer` 50 bytes `length, count, (no, hour, minute, level) × N`; `Auto_Wave_Pump` 254 bytes `length, count, (no, hour, minute, 18-byte manual block) × up to 12`.

## A7. What the integration has today

| Finding | Where |
|---|---|
| **Power switch writes `Switch_All`, which is not in the live schema.** Must be `Mode_Run`: on 0, off 1. | HA/const.py:75 |
| On/off state is therefore never read; it stays at its default. | HA/coordinator.py:268-271 |
| Temperatures are halved and the half degree is cut. | HA/sensor.py:326, used at HA/sensor.py:151-152 |
| Bundled schema is the old 86-attribute one. | HA/models/11c81d63c4194a81aa05e297b94bd493.json |
| Cloud write takes one attribute only; presets need five in one call. | HA/cloud.py:238 |
| No binary writes. LAN data is ignored for this product, so state comes only from cloud polling every 30 s. | HA/coordinator.py:121-128, HA/const.py:6 |
| Model name shown in Chinese ("Aquarium 套缸"). | HA/const.py:65 |
| Tests lock in the wrong facts (`Switch_All`, 52 → 26.0). | tests/test_all_devices.py:266-279, :919-954, :1043 |
| Missing: everything else in A2 and A3. | |

## A8. HA mapping

RMW = read the current array, change the named bytes, write the whole array; refuse if unknown.

**When to refuse** (the app blocks the same, A5): pump modes and flow while `Mode_Wave_Pump` is 2 or unknown; main pump or skimmer level while that pump is off; refugium start and duration while `bak11[0]` is not 2. The three presets are allowed, because they switch the pumps on themselves; whether they also undo `Mode_Wave_Pump` 2 is not known, the app does not write it.

| Feature | Platform | Range, unit | Category | Write |
|---|---|---|---|---|
| Power | switch | | | `Mode_Run` 0 on, 1 off; is_on = value ≠ 1 |
| Run mode | select | Normal, Off, Water change, Feeding | | `Mode_Run` 0, 1, 2, 3 |
| Feeding duration | select | 5, 10, 15, 20, 25, 30, 60, 120, 180, 360 min | config | `Manual_Feed` RMW byte 1 |
| Water change duration | select | 30, 60, 90, 120, 180 min | config | `Time_Water_Exchange` 3, 6, 9, 12, 18 |
| Feeding time left | sensor | s | | request `Countdown_Feed` `01000000`, read h, m, s |
| Water change running time | sensor | s | | request `Countdown_Water_Exchange` `01000000` |
| Main pump | switch | | | `Level_Main_Pump` RMW byte 0 |
| Main pump level | number | 1-10, step 1 | | `Level_Main_Pump` RMW byte 1 |
| Skimmer | switch | | | `Maunal_Skimmer` RMW byte 0 |
| Skimmer level | number | 1-10, step 1 | | `Maunal_Skimmer` RMW byte 1 |
| Gyre flow pumps | switch | | | `Mode_Wave_Pump` 0 on, 2 off |
| Set Gyre flow pumps | **action** | mode, flow, time for A and B; rules of A2.3 | | `Maunal_Wave_Pump` |
| Pump A / B mode and flow | sensor ×4 | text, % | | none |
| Presets FOT, LPS/Hybrid, SPS | button ×3 | | config | A2.2, five attributes in one call; name must say it also changes the alarms |
| High temperature alarm | number | **26-31**, 0.5, °C | config | `Temp_High_Alert_05` as float |
| Low temperature alarm | number | 20-23, 0.5, °C | config | `Temp_Low_Alert_05` as float |
| Child lock | switch | | config | `Switch_Child_Lock` |
| Key tone | switch | | config | `bak5` 1/0 |
| Temperature alarm tone | switch | | config | `Switch_Buzzer_05` |
| Skimmer overflow alarm tone | switch | | config | `Switch_Buzzer_01` |
| Water level alarm tone | switch | | config | `Switch_Buzzer_02` |
| Water change finish tone | switch | | config | `Switch_Buzzer_Water_Exchange` |
| Low water level alarm | switch | fw ≥ 4.7 | config | `bak8` 1/0 |
| Refugium light | light (on/off) | fw ≥ 4.7 | | `bak11` RMW byte 0: 1 / 0 |
| Refugium light timer | switch | fw ≥ 4.7, only while on | config | `bak11` RMW byte 0: 2 / 1 |
| Refugium light start | time | fw ≥ 4.7, only while the timer is on | config | `bak11` RMW bytes 1-4 |
| Refugium light duration | number | 1-23 h, only while the timer is on | config | `bak11` RMW bytes 3-4 |
| Main tank, Sump tank temperature | sensor ×2 | °C, `float(value)` | | none |
| Temperature low / high, per probe | binary_sensor ×4 | problem | | none |
| Temperature probe error | binary_sensor | problem | | `Level_Temp_Error_05` |
| Pump A, Pump B, Skimmer, Return pump fault | binary_sensor ×4 | problem | diagnostic | `Push_*` |
| Collection cup full | binary_sensor | problem | | `Level_Water_01` |
| Water level low | binary_sensor | fw ≥ 4.7 | | `bak1` |
| Firmware, Serial number | device info or sensor | | diagnostic | none |
| Sync clock | button | | config | `Time` |

Why 26-31 for the high alarm: it covers every value the app itself ever writes (presets 26.0 and 27.0, screen 28-31) with the values between them. This is my recommendation, not the app's screen range.

## A9. Open questions (Tg)

1. Does the device end feeding by itself, or only when the app sends `Mode_Run` 0? The app sends it only while its dialog is open.
2. Does the device end the water change when `Time_Water_Exchange` is over, or only sound the tone?
3. Is `Mode_Wave_Pump` 2 kept and reported back? The schema names only 0 and 1.
4. What `Manual_Feed` bytes 0 and 2-20 hold on a real device. If byte 0 is a length, the app's own fallback array `00 01` is odd.
5. `bak11` bytes 5-9.
6. Whether the four pump fault alerts appear in the cloud `attr` object.

---

# Part B: 20 L aquarium (C20)

## B0. Which code is real

- `GosWeiquDeviceHXSA1ControlActivity` is the main screen. It reads through **`getNewDataFromReceiveDataMap`** (CB:705-1035). The older `getDataFromReceiveDataMap` (CB:448-700) belongs to another product and is the only place that reads `Auto_Feed` and similar names. SEEN
- The live schema (90 attributes) equals the bundled one. **`Auto_Feed` and `Password` are not in it.** Both writes sit behind hidden views. Do not build.
- **This product has no feeding feature in the app, and no maintenance counters or resets.** The attributes exist in the schema, but the C20 screens never show or write them.
- `Bak9` is an *alert* in the schema, so not writable; its switch is hidden (LAY/activity_thermostat_set.xml:113-114).

## B1. Screens and features

**Main screen** (CM)

| Label | What it does | Source |
|---|---|---|
| On/Off (STR:686) | Start or standby, with a confirm dialog each way | SEEN CM:283-351, CM:386-436 |
| lock button | Child lock | SEEN CM:475-497 |
| light button | Temporary light switch | SEEN CM:498-519 |
| temperature area | Main probe large, "Secondary Probe:" below, status text | SEEN CM:638-667 |
| Heater, Pumps, Light tiles, gear | Open the screens below | SEEN CM |

**"General Setting" list** (CS/SettingsListActivity.java:72-81): Light setting, Pumps Setting, Heater Control, Temperature Unit Setting, Key Tone, Alarm, Correcting Temperature, Device Name, Unbinding Device, About.

| Screen | Content |
|---|---|
| Light setting | "Light on Cycle" times, "Lighting Mode" (Nature, Enhance, Custom), "Night Light", "Automatic light off" |
| Aquarium Light Customized | Green, Blue, Red sliders, "Sunrise and sunset" with duration |
| Heater Control | "Operating mode", "Main Probe" |
| Pumps Setting | circulation pump speed, "Night Mode" and its period. The skimmer row is hidden in code (CS/SetCycleActivity.java:234) |
| Correcting Temperature | offsets for "Probe A" and "Probe B" |
| Key tone, Alarm, Temperature Unit Setting | one switch each |
| About | firmware, serial number, MAC, "Automatic Upgrades" |

## B2. Writes

| Label | Attribute | Exact value in the map | Range and step in the UI | Notes | Source |
|---|---|---|---|---|---|
| On/Off → on | `Mode` | Integer **1** | | Confirm: "The tank is filled with water, it is safe to turn it on now" | SEEN CM:295, CM:394 |
| On/Off → standby | `Mode` | Integer **0** | | Confirm: "The tank is entering standby mode, devices will stop running" | SEEN CM:330, CM:431 |
| lock | `Switch_Child_Lock` | Boolean, toggled | | | SEEN CM:490-492 |
| light | `Apply_Temp_Lamp` | Integer 1 if it is 0 now, else 0 | | Icon follows `State_Lamp` | SEEN CM:512-514 |
| Light on Cycle: on | `Time_On_Lamp` | 2 bytes `[hour, minute]` | hour 0-23; minute 0, 15, 30, 45 | Two separate writes, on first, then off | SEEN CS/LightSetModule/LightSetActivity.java:181 |
| Light on Cycle: off | `Time_Off_Lamp` | 2 bytes `[hour, minute]` | same; at least 4 h of light | | SEEN CS/LightSetModule/LightSetActivity.java:184, D/C20SetTimeDialog.java:423-448 |
| Nature Mode / Enhance Mode / Custom Mode | `Level_Lamp` | Integer 1 / 2 / 0 | | Custom also opens the slider screen | SEEN CS/LightSetModule/LightSetActivity.java:238-253 |
| Night Light | `Switch_NIght_Lamp` | Integer 1 / 0 | | "The Night Light is turned on when the light is off." | SEEN CS/LightSetModule/LightSetActivity.java:492-497 |
| Automatic light off | `Open_On_Lamp` | Integer 1 / 0 | | "The light is turned off when the cover of the aquarium is lifted up." | SEEN CS/LightSetModule/LightSetActivity.java:505-509 |
| Green / Blue / Red | `Auto_Lamp` | 4 bytes, B2.1 | 0-100 %, step 1 | Preview on each release, stored on leaving | SEEN CS/LightSetModule/CustomLightActivity.java:286-301, :332-350 |
| Sunrise and sunset | `Switch_Fade` | Boolean | | | SEEN CS/LightSetModule/CustomLightActivity.java:319 |
| Duration | `Time_Fade` | Integer 1, 2, 3, 4 = 1, 5, 10, 30 min | | 0 = 30 s is shown as 0.5 but cannot be chosen | SEEN CS/LightSetModule/CustomLightActivity.java:177-189, D/SetThermostatDialog.java:415-436 |
| Operating mode | `Mode_Thermosta` | Integer 1 Smart mode, 3 Forced heating mode, 4 Forced close | | Confirm for each; 2 (forced cooling) is not offered | SEEN CS/ThermostatSetActivity.java:183-262, D/SetThermostatDialog.java:257-275 |
| Main Probe | `Switch_Temperature` | Integer 0 = Probe A, 1 = Probe B | | | SEEN CS/ThermostatSetActivity.java:184-197 |
| Pump speed 1-3 | `Level_Pump` | Integer 1, 2, 3 | | Blocked in the quiet window | SEEN CS/SetCycleActivity.java:269 |
| Pump speed 0 | `Switch_Pump` | Boolean false | | Confirm, see B5. **true is never sent** | SEEN CS/SetCycleActivity.java:262-265, :364 |
| Night Mode | `Switch_Quiet_Mode` | Boolean | | | SEEN CS/SetCycleActivity.java:445 |
| Night Mode Period | `Time_On_Mode` + `Time_Off_Mode` in **one** map | 2 bytes `[hour, minute]` each | minute 0, 15, 30, 45 | Start and end must differ | SEEN CS/SetCycleActivity.java:314-353, D/SetThermostatDialog.java:341-369 |
| Probe A / Probe B offset | `Calibration1` / `Calibration2` | **String** such as "-0.5", real degrees | -5.0 to +5.0, step 0.5 °C | HA: send a float | SEEN CS/TempRectifyActivity.java:176-221, D/SetThermostatDialog.java:317-339 |
| Key tone | `Switch_Buzzer_Button` | Boolean | | | SEEN CS/PromptToneSwitchSetActivity.java:113 |
| Alarm | `Switch_Buzzer_Temperature` | Boolean | | | SEEN CS/NewAlarmPushSetActivity.java:87 |
| Temperature Unit Setting | `Bak1` | Boolean, true = °F | | | SEEN CS/TempSetFahrenheitActivity.java:143 |
| Automatic Upgrades | `Upgrade_License` | Boolean, inverted: false = allowed | | Confirm: tank restarts. **Firmware, do not build** | SEEN CS/DeviceInfoActivity.java:83, :136-142 |
| Clock | `Time` | S5 | | | SEEN CM:961 |

Code that cannot be reached: `Switch_Skimmer`, `Level_Skimmer` (CS/SetCycleActivity.java:254-258), `Bak9` (CS/ThermostatSetActivity.java:282), `Auto_Feed` (CS/LightSetModule/CustomLightActivity.java:297), `Password` (CS/TempRectifyActivity.java:169), and the colour dialog that would write other `Level_Lamp` values (CS/LightSetModule/LightSetActivity.java:215; created, never shown).

### B2.1 `Auto_Lamp` (4 bytes)

`[flag, green %, blue %, red %]`. Flag 1 = preview, flag 0 = store and run.

- 60 / 80 / 100: preview `01 3C 50 64`, store `00 3C 50 64`
- 0 / 50 / 100: store `00 00 32 64`

When the screen opens with the lamp on, the app sends a preview at once. With the lamp off it asks first; Yes sends the preview, No closes the screen (CS/LightSetModule/CustomLightActivity.java:158-160, :230-232). HA needs only flag 0. The values matter only in Custom Mode (`Level_Lamp` 0).

### B2.2 Times (2 bytes, hour then minute)

- Light 10:30 to 20:00 → `Time_On_Lamp` `0A 1E`, `Time_Off_Lamp` `14 00`
- Light 13:15 to 01:45 → `0D 0F`, `01 2D` (off at or before on means next day)
- Quiet 22:00 to 07:30 → `Time_On_Mode` `16 00`, `Time_Off_Mode` `07 1E`
- Quiet 13:15 to 14:45 → `0D 0F`, `0E 2D`

### B2.3 `Bak*`

Only `Bak1` has a reachable use (°F display). The app ignores all others.

## B3. Reads

| Attribute | Parsing | Shown as |
|---|---|---|
| `Mode` | **1 = running**; anything else = standby, all tiles show "- -" | SEEN CM:615, CM:753-789 |
| `Temperature1` / `Temperature2` | real °C | main probe / "Secondary Probe:". In °F: × 1.8 + 32, no decimals. SEEN CM:638-646 |
| `Push_Error_Temperature` | from the `alerts` map | "Abnormal temperature of probe" (wins) |
| `Push_High_Temperature` | alert | "Temp. is too high" |
| `Push_Low_Temperature` | alert | "Temp. is too low"; none: "Normal". SEEN CM:647-667, CB:1006-1021 |
| `Mode_Thermosta` | 0 or 1 smart, 2 forced cooling, 3 forced heating, 4 closed | SEEN CM:626-637, CS/ThermostatSetActivity.java:120-135 |
| `Switch_Temperature` | true = probe B is the main probe | SEEN CS/TempRectifyActivity.java:273-333 |
| `Calibration1` / `Calibration2` | real offset of probe A / B; already included in the temperature (raw reading = temperature - offset) | SEEN CS/TempRectifyActivity.java:273-333 |
| `State_Lamp` | 1 = light on | SEEN CM:678 |
| `Level_Lamp` | 0 Custom, 1 Nature, other Enhance | SEEN CM:707-752 |
| `Time_On_Lamp`, `Time_Off_Lamp` | hour, minute | "Light on：HH:MM—HH:MM" |
| `Switch_NIght_Lamp` | bool | "Night light：On/Off" |
| `Switch_Pump`, `Level_Pump` | speed = 0 if the switch is off, else level; in the quiet window "Night Mode", speed 1 | SEEN CM:707-752, CS/SetCycleActivity.java:369-384 |
| `Version_Firmware` | dot after the first digit: 11 → 1.1 | SEEN CS/DeviceInfoActivity.java:123 |
| `Serial_Number` | 12 characters | SEEN CS/DeviceInfoActivity.java:125-133 |

Which probe is which: `Temperature1` is always the **main** probe. With `Switch_Temperature` = 0, main = A. With 1, main = B. So `Temperature1` belongs with `Calibration1` only while the main probe is A.

## B4. Differences by model and version

- Hardware "HXS-A1" hides the "Automatic Upgrades" row, but the About page is opened without that value, so in practice nothing is hidden. SEEN CS/DeviceInfoActivity.java:60-64, CS/SettingsListActivity.java:176-179.
- No limits by firmware version, serial number or `Mode_Product` (sea or fresh water).

## B5. Limits and safety rules

- **Running dry:** first use shows "Please follow the instructions to complete the operation and start the device properly, as running the pump dry will damage it" (STR:685). Each start asks if the tank is filled. **HA power must never turn on by itself**, for example at start-up or on a restored state.
- **Pump off** asks: "Are you sure you want to turn off the pump? This will cause warm water to stop circulating throughout the tank and water temperature may drop." (STR:994)
- **Heater: no target temperature can be set.** Fixed: heats below 24.5 °C until 26 °C (STR:788).
- **Forced heating** switches off the automatic control. The app warns to do it only with a service consultant and a thermometer (STR:786). It has no time limit in the app. Forced close has the same kind of warning (STR:805).
- **Alarm** thresholds are fixed: below 22 °C, or more than 3 °C between the probes (STR:770).
- Calibration at most ±5 °C.
- Light period at least 4 h. Start equal to end is refused ("Start time and end time cannot be the same."). The 4 h message is Chinese even in the English app (STR:1260).
- Pump speed cannot be changed inside the quiet window; the device runs at speed 1 (CS/SetCycleActivity.java:126).
- The night period is shown only while night mode is on (CS/SetCycleActivity.java:122, :140), the fade duration only while "Sunrise and sunset" is on (CS/LightSetModule/CustomLightActivity.java:247-250).
- In standby the main screen is blocked (CM:754-755), but the settings behind the gear are not.
- App text suggests each colour above 50 %; it is advice, not a limit.

## B6. Live attributes the app never writes or shows: do NOT build

`Reboot`, `Factory_Settings`, `Reset_Filter_Material`, `Reset_Filter_Cotton`, `Reset_Activated_Carbon`, `Reset_Change_Water`, `Reset_Nutrient_Solution`, `Filter_Material`, `Filter_Cotton`, `Activated_Carbon`, `Change_Water`, `Nutrient_Solution`, `Mode_Product`, `Switch_heater`, `Switch_led_Temperature`, `Switch_App_Temperature`, `Switch_App_Pump`, `Switch_App_Thermosta`, `Switch_App_Error_Temperature`, `Push_Error_Pump`, `Push_Error_Thermosta`, `Push_Thermosta`, all five `Push1_*`, `Current_heater`, `Current_Pump`, `Current_Thermosta`, `Bak2`-`Bak26`.

Has code but is hidden: `Switch_Skimmer`, `Level_Skimmer`. Firmware: `Upgrade_License`.

## B7. What the integration has today

| Finding | Where |
|---|---|
| **Power is inverted.** It sends `Mode` 0 for on and 1 for off; the app does the opposite. "Turn off" starts the pump, possibly in an empty tank. | HA/const.py:74 |
| Mode sensor names are swapped too (0 "Running", 1 "Standby"). | HA/const.py:81 |
| Cause: the schema text itself says 0 = on, 1 = standby. The app's dialogs and screen logic say the reverse. | LS-C20, CM:295, CM:330, CM:615 |
| Temperatures are halved and the half degree is cut. | HA/sensor.py:326, used at HA/sensor.py:142-143 |
| Skimmer level sensor exists; the app hides the skimmer. | HA/sensor.py:145 |
| Pump level sensor ignores `Switch_Pump`, so it shows a speed while the pump is off. | HA/sensor.py:144 |
| Cloud write takes one attribute only; the quiet period needs two in one call. | HA/cloud.py:238 |
| Model name shown in Chinese ("Aquarium 20缸"). | HA/const.py:64 |
| Tests lock in the wrong facts (Mode 0 = running, 50 → 25.0). | tests/test_all_devices.py:247-259, :848-856 |
| Missing: everything else in B2 and B3. | |

## B8. HA mapping

| Feature | Platform | Range, unit | Category | Write |
|---|---|---|---|---|
| Power | switch | | | `Mode` 1 on, 0 standby; never automatic |
| Light (temporary) | button "Toggle light" | | | as the app: 1 if `Apply_Temp_Lamp` is 0 now, else 0; refuse if it was not reported. Not an on/off switch: the schema says "0 no meaning, 1 temporary switch", so an "off" may do nothing |
| Light on | binary_sensor | light | | `State_Lamp`. This is the only true state |
| Lighting mode | select | Nature, Enhance, Custom | | `Level_Lamp` 1, 2, 0 |
| Green, Blue, Red | number ×3 | 0-100 %, 1 | | `Auto_Lamp` RMW, flag byte 0 |
| Light on time, Light off time | time ×2 | app: 15 min steps, at least 4 h | config | `Time_On_Lamp`, `Time_Off_Lamp` |
| Sunrise and sunset | switch | | config | `Switch_Fade` |
| Sunrise and sunset duration | select | 1, 5, 10, 30 min | config | `Time_Fade` 1-4 (show 0 as 30 s). Only while `Switch_Fade` is on |
| Night light | switch | | | `Switch_NIght_Lamp` |
| Light off when the cover opens | switch | | config | `Open_On_Lamp` |
| Circulation pump speed | select | Off, 1, 2, 3 | | Off: `Switch_Pump` false; else `Level_Pump` (see B9.1). Refuse while `Switch_Quiet_Mode` is on and the local time is inside the night period, or the period is unknown |
| Night mode | switch | | config | `Switch_Quiet_Mode` |
| Night mode start, end | time ×2 | app: 15 min steps, must differ | config | both `Time_On_Mode` and `Time_Off_Mode` in one call. Refuse if the other one was not reported, or while night mode is off |
| Heater mode | select | Smart, Forced heating, Off | | `Mode_Thermosta` 1, 3, 4; show 2 if the device reports it |
| Main probe | select | Probe A, Probe B | config | `Switch_Temperature` 0, 1 |
| Probe A / B correction | number ×2 | -5 to +5, 0.5 °C | config | `Calibration1`, `Calibration2` as float |
| Child lock | switch | | config | `Switch_Child_Lock` |
| Key tone | switch | | config | `Switch_Buzzer_Button` |
| Temperature alarm | switch | | config | `Switch_Buzzer_Temperature` |
| Show Fahrenheit | switch, off by default | | config | `Bak1` |
| Main probe, Secondary probe temperature | sensor ×2 | °C, `float(value)` | | none |
| Temperature too high, too low, Probe error | binary_sensor ×3 | problem | | `Push_High_Temperature`, `Push_Low_Temperature`, `Push_Error_Temperature` |
| Firmware, Serial number | device info or sensor | | diagnostic | none |
| Sync clock | button | | config | `Time` |

No service action is needed for this product.

## B9. Open questions (C20)

1. **How the pump comes back on.** The app sends only `Level_Pump` 1-3 and never `Switch_Pump` true. GUESS: the device switches the pump on when it gets a level. Test it live. If not, send `Switch_Pump` true together with the level.
2. `Mode`: the app is clear (1 = on), the schema text says the opposite. Confirm on a real tank **filled with water** before release.
3. `Apply_Temp_Lamp` 1: does it turn the light on, or flip the current state until the next timer event? The schema calls it a temporary switch. Until that is tested on a tank, HA offers a button and shows `State_Lamp`.
4. Whether `Bak1` also changes the unit on the tank's own display.
5. Whether the device takes minutes other than 0, 15, 30, 45.

---

# What was not checked

- **No live device, no cloud account, no captured traffic.** Everything here comes from the APK and the schemas.
- Which JSON or binary path the daemon picks for these two products (S1). It does not change the values, only the encoding.
- The REST `/app/control` form for binaries and the effect of several attributes in one call. The app uses the native daemon, not REST control, so there is no example in the APK.
- LAN frame format and flag bytes for these products.
- Preset sharing through QR codes, cloud preset storage, rooms, accounts, phone push setup: out of scope.
- No class read for this report needed `--show-bad-code`; the native daemon was read as ARM64 assembly, because the decompiler gave no output.

---

## Corrections from review (they win over the text above)

Tg:
- **`Mode_Run` gates everything.** 1 (off): the app offers only turn on. 2 or 3 (water change, feeding): only Stop, plus the finish tone for water change (NG:1223-1246, SetFeedTimeDialog.java:180-182). So refuse every other Tg write unless `Mode_Run` is 0, and refuse when it is unknown. Exceptions, our choice: the tones, child lock and the clock. Allowed changes: 0 to 1, 2 or 3, and back to 0; also 2 or 3 to 1, because power off must always work.
- **End of feeding.** The app sends `Mode_Run` 0 when its countdown reaches zero (SetFeedTimeDialog.java:200-203, NG:483-487). HA does the same after the `Manual_Feed` duration when it started the feeding and the tank still reports 3.
- **`Countdown_Feed`** is requested only in mode 3, **`Countdown_Water_Exchange`** only in mode 2.
- **Presets** switch the skimmer and main pump on. They do not write `Mode_Wave_Pump`.
- `bak7` = 1 means a firmware update is available: a read-only binary sensor. Never write `bak7`.

C20:
- **Light on/off time:** refuse if the other time was not reported. Span = (off - on) mod 24 h; refuse 0 or under 240 min.
- **Pump speed:** also refuse when `Switch_Quiet_Mode` is unknown.
- The home cards of both products are read-only and need no new entity.

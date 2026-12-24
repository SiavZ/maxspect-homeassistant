# Gyre pumps XF330CE / XF350CE (app name "CoolShadow")

> **About this file.** What the vendor's app does with the Gyre pumps XF330CE and XF350CE.
>
> - **Source.** Written from the decompiled Syna-G+ 1.6.7 app: the APK `Syna_G_Cloud_P_com.maxspect.synag.cloud.cn_V_v1.6.7.apk`, decompiled with jadx. It was written before the integration was extended. Nothing in it was tried on a real device by the author. "I" is the author of the report.
> - **App paths.** jadx writes two folders, `sources/` (Java) and `resources/` (layouts, texts). `B` is the app's own package, `sources/com/maxspect/synag/cloud/cn`. A bare Java file name such as `Foo.java:12` is a file in that package. `DashBoardFragment.java` is in `sources/defpackage/`. A bare Python file name is a file of this integration. The decompiled app is not in this project.
> - **Other short names** (C, D, STR, SO, M, DOC and so on) are in the table under "How to read this report". SO is a file inside the APK.
> - **Integration paths.** Line numbers of files of this integration, of its tests, of `README.md` and of `MAXSPECT_PROTOCOL.MD`, and everything said about what the integration "has today", describe commit `45683a3`, before this work.
> - **Corrections from review** are at the end of the file. They win over the text above them.
> - **Plan.** Section 8 is the first build plan. [design.md](../design.md) wins over it.
> - **The code of the integration is the truth** where it differs from this file.

Product key `cd01d1f3ab2647ea9da51e045cf53d61`, protocol `var_len`, 47 attributes. App title "Gyre 300 Wi-Fi Edition" (values-en/strings.xml:611).

## How to read this report

**Path short names**

| Short | Full path |
|---|---|
| B | `sources/com/maxspect/synag/cloud/cn` |
| C | `B/ControlModule/CsModule` |
| D | `B/view/dialog` |
| STR | `resources/res/values-en/strings.xml` (English; the default `values/strings.xml` is Chinese) |
| SO | `lib/arm64-v8a/libGizWifiDaemon.so` (the vendor SDK's native network code; numbers are addresses) |
| SCHEMA | the data point schema that the vendor's cloud (US server) returned for this product key on 2026-12-22. The file is not in this project |
| HA | the root of this repository |
| M | `HA/custom_components/maxspect` |
| DOC | `HA/MAXSPECT_PROTOCOL.MD` |

**Marks**

- SEEN: I read it in the app code, schema, vendor library or HA code.
- CAPTURED: seen on the wire from a real pump, recorded in DOC. Strongest proof.
- GUESS: reasoned, not read and not captured.

Everything in a table is SEEN unless the row says otherwise. Nothing here was tried on a real pump by me.

**The most important things first**

1. The app writes only nine attributes on this pump: `Mode`, `Time_Feed`, `Time`, `Manual`, `Auto`, `Wash`, `Model_A`, `Model_B`, `Factory_Settings`. A search of every write site found no others.
2. A LAN write must carry a value of the **full schema length** for every flagged attribute. A short write makes the pump use leftover bytes. This has already changed the pump models on a real unit (CAPTURED, DOC:708-770).
3. Binary values have no added length prefix on the LAN and are padded with zeros to the schema length. `Manual` and `Auto` do start with a length byte, but that byte is part of the value itself.

---

## 1. Screens and features

Main screen: `C/CoolShadowControlActivity.java`, three tabs.

### 1.1 Tab "Dashboard" (STR:552; tab set at CoolShadowControlActivity.java:552)

File: `sources/defpackage/DashBoardFragment.java`

| Item | What it does | Source |
|---|---|---|
| Mode switch, text "Water movement mode" (STR:566) or "User program mode" (STR:568) | Toggles manual flow and the saved schedule. Writes `Mode` 0 or 1 | DashBoardFragment.java:583-587, 609-613 |
| Pump A and Pump B pattern icon and speed arc | Shows the values in `Manual`, or those of the selected schedule slot. These are settings, not measurements | DashBoardFragment.java |
| 24-hour ring | Schedule slots around a day. Outer ring is Pump A, inner ring is Pump B (help text STR:620). The last slot runs past midnight until the first slot | B/view/CoolShadowView/MyDiscView.java:193-215 |
| Next button | Opens the edit screen, only when `Mode` < 3 | DashBoardFragment.java:492-500 |
| Warning "The max/mini speed setting for Alternating Mode is invalid, please set it again." (STR:647) | Shown when an Alternating pump has max speed ≤ min speed | DashBoardFragment.java:317-409 |

### 1.2 Tab "Quick setup" (STR:553)

File: `C/FragmentModule/QuicklySettingFragment.java:88-158`

| Item | What it does | Source |
|---|---|---|
| "Feeding mode" (STR:555) | Opens the feeding screen. Pick "Feeding mode duration" (STR:573) in "Minutes" (STR:572), then start | C/FeatureModule/CoolFeedActivity.java:80-110 |
| "On/Off" (STR:557) | Opens the power screen. "Slide down to turn off device" (STR:575), "Slide up to turn on device" (STR:576) | C/FeatureModule/CoolPowerOffActivity.java:122, 135 |
| Popup "Feeding mode is activated" (STR:578) | Countdown with a Cancel button. Cancel, or reaching zero, ends feeding | D/CoolFeedCountDownDialog.java:77-147 |
| Popup "Turned off" (STR:569) with "Turn on again" (STR:571) | Shown while `Mode` is 3. Its button opens the power screen | CoolShadowControlActivity.java:534-548 |

### 1.3 Tab "System Settings" (STR:554)

File: `C/FragmentModule/SystemSettingFragment.java:354-379, 404-482`

| Item | What it does |
|---|---|
| "Turn on Useful tips when app startup" (STR:558) | App only |
| "Model settings" (STR:559) | Choose "XF 330CE" (STR:609) or "XF 350CE" (STR:610) for each pump. Writes both models |
| "Reset the cleaning reminder" (STR:560) | Asks "Do you want to reset the cleaning reminder?" (STR:599), then writes `Wash` = 90 |
| "Username" (STR:561) | App only |
| "Reset the device" (STR:562) | Asks "Do you want to reset the device to factory settings? The device will restart after reset." (STR:600), then writes `Factory_Settings` |
| "Hardware information" (STR:44) | Popup: firmware version, MAC address, serial number |
| "Rename device" (STR:47) | Changes the cloud alias, not a pump attribute (CoolShadowControlActivity.java:1989-1991) |

### 1.4 Edit screen (`C/FeatureModule/PumpEditActivity.java`)

Two pages: manual flow (page 0) and schedule (page 1).

| Item | What it does | Source |
|---|---|---|
| Switch page | **Writes `Mode` at once** with the page number (0 or 1), before anything is saved | PumpEditActivity.java:1240-1248 |
| Manual page, "Change water movement mode" (STR:587) | Pick a pattern for A and B, a link-up method, speeds and times | C/FeatureModule/FragmentModule/PumpManualFragment.java |
| Schedule page, "Add a time point" (STR:580), "Modify Time-Point" (STR:602), swipe to delete | Up to 12 slots | C/FeatureModule/FragmentModule/PumpAutoFragment.java:400-480 |
| "Apply" (STR:1305) | Sends `Mode`, then the program | PumpEditActivity.java:1274-1297 |
| Leave with unsaved changes | "Setting has been changed, but the data has not been transmitted to the device(s)" (STR:32); "Apply" there sends only the program, not `Mode` | PumpEditActivity.java:1093-1113 |
| Menu "Load setting" (STR:321), "Save/share profile" (STR:612), "Profile management" (STR:1221) | Cloud profiles, QR sharing and five built-in schedules. Loading a built-in schedule sends `Auto` at once | PumpEditActivity.java:985-987, 1535-1544 |
| Progress texts "Transmitting…" (STR:468), "Transmission successful!" (STR:57), "Transmission failed!" (STR:56) with "Retry" (STR:467) | Result of a send | PumpEditActivity.java:421, 448, 629 |

---

## 2. Writes

### 2.1 Every write the app makes

All go through `sendCommand` (B/CommonModule/GosBaseActivity.java:342-562). One map per write. Only the model write carries two attributes.

| User action | Attribute(s) and exact value | UI range | Before / after | Source |
|---|---|---|---|---|
| Water movement mode | `Mode` = Integer 0 | – | – | DashBoardFragment.java:609-613 |
| User program mode | `Mode` = 1 | – | – | DashBoardFragment.java:583-587 |
| Set feeding time and start | `Time_Feed` = Integer minutes; then `Mode` = 2 | 5 to 120, step 5, default 5 (D/SetCoolFeedTimeDialog.java:48-53) | Two separate writes, `Mode` follows after **1000 ms** | CoolFeedActivity.java:87-106 |
| Stop feeding | `Mode` = 4 | – | Also sent by the app when its own countdown reaches 0 | CoolShadowControlActivity.java:917-920 |
| Turn off | `Mode` = 3 | – | – | CoolPowerOffActivity.java:135 |
| Turn on | `Mode` = 5 | – | App then treats the pump as mode 0 until a report arrives (CoolShadowControlActivity.java:1834) | CoolPowerOffActivity.java:122 |
| Apply manual flow | `Mode` = 0, then `Manual` = byte[] | see 2.4 | Back to back, no delay | PumpEditActivity.java:1291-1297; PumpManualFragment.java:1087-1095 |
| Apply schedule | `Mode` = 1, then `Auto` = byte[] | see 2.4 | Back to back, no delay. Slots are sorted by time and renumbered from 1 first | PumpEditActivity.java:1281-1289; PumpAutoFragment.java:536-549, 585-593 |
| Load a built-in schedule | `Auto` = byte[] | 5 choices | Only `Auto`; page 1 is already open, so `Mode` is already 1 | PumpEditActivity.java:1535-1544 |
| Pump models | `Model_A` and `Model_B`, Integer 0 (330) or 1 (350), **one write with both** | 2 choices each | – | SystemSettingFragment.java:577-593; GosBaseActivity.java:448-451 |
| Reset cleaning reminder | `Wash` = Integer 90 | fixed | Confirm dialog first | SystemSettingFragment.java:500-508 |
| Factory reset | `Factory_Settings` = Integer 1 (not Boolean) | fixed | Confirm dialog first. Shows "has been reset" at once, without waiting for the pump | SystemSettingFragment.java:534-541 |
| Clock sync (automatic) | `Time` = 7 bytes, see 2.3 | – | See 3.1 | CoolShadowControlActivity.java:2053-2076; PumpEditActivity.java:1731-1736; B/DeviceModule/NewMainActivity/RenewFragment/ApDevicesFragment.java (about line 1395) |
| Re-send of current mode (automatic) | `Mode` = the mode just read | – | Once on opening the main screen if the cached data is older than 20 min; once on opening the edit screen. **Do not copy this in HA** | CoolShadowControlActivity.java:588-592; PumpEditActivity.java:852-855 |

`KEY_TIME_FEED_AND_MODE_INT` (both in one write, GosBaseActivity.java:444-447) exists but nothing calls it.

### 2.2 LAN write format

HA talks to the pump on TCP 12416. The write payload is:

```
11 | flags (6 bytes) | packed bools (0-3 bytes) | values
```

| Rule | Detail | Proof |
|---|---|---|
| Action | `0x11` = write. `0x12` = read, `0x13` = read answer, `0x14` = report. DOC:568 still calls 0x12 a write, which is wrong | CAPTURED (DOC:1-8, 31); SO 0x11ff24 |
| Flag bits | Attribute `id` sets bit `id % 8` of flag byte `5 - id // 8`. So the six bytes are one big-endian number with bit `id` set | CAPTURED for id 34 (DOC:383), id 18 (DOC:400-401), ids 20 + 21 (DOC:728); SO 0x120ab0 |
| Value order | Bools first, then all others in **ascending id order**, whatever order you list them in | CAPTURED in the 1049-byte report (DOC:223, 336-345); SO 0x11ff9c (list sorted by id) |
| Bool packing | `ceil(n/8)` bytes for n flagged bools, as one big-endian number. The flagged bool with the lowest id is the lowest bit of the last byte | SO 0x120ab0. Not captured: every captured bool was 0 |
| Flag bit is not the bool's value | DOC:572 says it is. Wrong: the full report has 3 separate bool bytes | CAPTURED; SO |
| uint8 | 1 byte. The app's library refuses values outside the schema min/max | CAPTURED for `Mode`; SO 0x120ab0 |
| Binary | Raw bytes, **no length prefix, padded with 0x00 to the full schema length**. The library cuts longer values | Reports: CAPTURED (1049 = 1 + 6 + 3 + 16 + 1023). Writes: SO 0x120ab0 |
| Several attributes | Set all flag bits, then values in the order above | SO; CAPTURED for reports only |
| Read-only attributes | The library refuses to write ids of type alert or readonly | SO 0x11ff9c |

Schema lengths needed: `Time` (34) 7, `Manual` (35) 62, `Auto` (36) 781.

**Frame around the payload:** `00 00 00 03` + length (LEB128) + `00` + 2-byte command + optional 4-byte serial number + payload. The length counts everything after itself.

- HA sends writes with command `0x0090`, no serial number. CAPTURED as working for `Mode` (DOC:832).
- The vendor app sends command `0x0093` + 4-byte big-endian serial number (SO 0xb0e84, 0xb2768, 0xb0f4c). DOC:139-150 calls 0x0093 "not useful"; that test sent `02`, not a real write.
- Start with `0x0090`, because it is proven for `Mode`. If a long write is ignored, try `0x0093` with a serial number. (GUESS that `0x0090` also takes binaries.)

**Worked examples: payload, then full `0x0090` frame**

| Action | Payload | Frame |
|---|---|---|
| `Mode` 1 | `11 00 00 00 04 00 00 01` | `00 00 00 03 0b 00 00 90 11 00 00 00 04 00 00 01` |
| `Mode` 5 | `11 00 00 00 04 00 00 05` | `00 00 00 03 0b 00 00 90 11 00 00 00 04 00 00 05` |
| `Time_Feed` 30 | `11 00 00 00 08 00 00 1e` | `00 00 00 03 0b 00 00 90 11 00 00 00 08 00 00 1e` |
| `Time_Feed` 15 | `11 00 00 00 08 00 00 0f` | `00 00 00 03 0b 00 00 90 11 00 00 00 08 00 00 0f` |
| `Wash` 90 | `11 00 00 00 40 00 00 5a` | `00 00 00 03 0b 00 00 90 11 00 00 00 40 00 00 5a` |
| A = 330, B = 350 | `11 00 00 00 30 00 00 00 01` | `00 00 00 03 0c 00 00 90 11 00 00 00 30 00 00 00 01` |
| A = 350, B = 330 | `11 00 00 00 30 00 00 01 00` | `00 00 00 03 0c 00 00 90 11 00 00 00 30 00 00 01 00` |
| `Factory_Settings` 1 | `11 00 00 00 00 00 04 01` | `00 00 00 03 0b 00 00 90 11 00 00 00 00 00 04 01` |

`Mode` 1 as the vendor app frames it, serial number 1: `00 00 00 03 0f 00 00 93 00 00 00 01 11 00 00 00 04 00 00 01`.

Bool packing, format illustration only, never send: ids 0 = 1, 2 = 1, 3 = 0 gives `11 00 00 00 00 00 0d 03` (flags 0b1101, values 0b011).

### 2.3 `Time` (id 34, 7 bytes)

`[flag=0][year % 100][month 1-12][day][hour 0-23][minute][second]`, local phone time, no time zone (CoolShadowControlActivity.java:2053-2076).

| Local time | Value | Payload |
|---|---|---|
| 2026-12-22 14:05:09 | `00 1a 0c 16 0e 05 09` | `11 00 04 00 00 00 00 00 1a 0c 16 0e 05 09` |
| 2027-01-03 00:30:00 | `00 1b 01 03 00 1e 00` | `11 00 04 00 00 00 00 00 1b 01 03 00 1e 00` |

Two attributes at once, `Mode` = 1 with the first time (order is `Mode`, then `Time`): `11 00 04 00 04 00 00 01 00 1a 0c 16 0e 05 09`.

### 2.4 `Manual` (id 35) and `Auto` (id 36)

Source: B/utils/ParseCoolDataUtil.java. Reader 16-363, writer 365-569, built-in schedules 577-1018. All fields are single bytes, so byte order does not matter.

```
Manual: [len] [block A] [block B]                       len = bytes after it. Pad to 62.
Auto:   [len] [count] then per slot:
        [number] [hour] [minute] [block A] [block B]    len = bytes after it. Pad to 781.
```

`len` is unsigned. 12 slots of the largest kind give 254 used bytes and `len` = 0xFD, so one byte is always enough.

**Blocks**

| Pattern byte | English label (STR) | Block layout | Size |
|---|---|---|---|
| 0 | Constant Speed Mode (669) | `0, dir, speed` | 3 |
| 1 | Pulsing mode (626) | `1, dir, speed, hold` | 4 |
| 2 | Gradual pulsing mode (627) | `2, dir, speed, hold` | 4 |
| 3 | Alternating Mode (714) | `3, maxDir, maxSpeed, rampUp, rampDown, minDir, minSpeed, holdHigh, holdLow` | 9 |
| 4 | Random mode (681) | `4, dir, speed` | 3 |
| 5 | Synchronized (581), B only | A not Alternating: `5, dir, speed`. A Alternating: `5, maxDir, maxSpeed, minDir, minSpeed` | 3 or 5 |
| 6 | Anti-Synchronized (582), B only | same as 5 | 3 or 5 |
| 7 | Timed Delay (583), B only | same as 5 | 3 or 5 |
| 8 | Reversed Timed Delay (584), B only | `8, dir, speed` | 3 |

Label order: B/GosApplication.java:263. A linked pump B has no times of its own; it uses pump A's.

**Direction and speed:** direction 1 = forward (+), 0 = reverse (−). Speed 0 to 10, each step 10 %. Zero is written as `00 00`.

**Time byte** = `unit << 6 | number`, number 0 to 63:

| Unit | Meaning | Example |
|---|---|---|
| 0 | number × 0.1 s; `0x0F` means 1.5 s | `06` = 0.6 s |
| 1 | seconds | `44` = 4 s, `4a` = 10 s, `54` = 20 s |
| 2 | minutes | `81` = 1 min |
| 3 | hours | `c1` = 1 h, `c8` = 8 h |

**Allowed values in the app** (D/SetPumpDataDialog.java)

| Field | Allowed | Lines |
|---|---|---|
| Speed, pattern 0 | −100 to +100 %, step 10, zero allowed | 368-390 |
| Speed, patterns 1, 2, 4 and a linked B with those | −100 to −20 and +20 to +100, step 10. No −10, 0, +10 | 97-103, 393-412 |
| Max speed, pattern 3 and its linked B | −90 to +100, step 10 | 320-341 |
| Min speed, pattern 3 and its linked B | −100 up to one step below max | 156-180, 219-231 |
| "Ramping up" / "Ramping down" (STR:593, 594) | 2, 4, 6, 8, 10, 15, 20, 30, 40 s, 1 min | 415-426 |
| "Duration" (STR:565), patterns 1 and 2 | 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.5, 2, 4, 6, 10 s | 429-442 |
| Hold at "Max speed" / "Min speed" (STR:595, 596), pattern 3 | 2, 4, 6, 8, 10, 15, 20, 30, 40 s; 1, 2, 5, 10, 30 min; 1, 4, 8 h | 445-463 |
| Slot start time | hour 0-23, minute 0 or 30 only | D/SetCoolTimeDialog.java:66-91 |

**Which link-up methods are allowed** (B/GosApplication.java:287-296)

| Pump A pattern | Pump B may be linked as |
|---|---|
| 0 Constant | none (switch hidden, D/ChangePumpModeDialog.java:515-516) |
| 1 Pulsing | 5, 6, 7 |
| 2 Gradual pulsing | 5, 6, 7, 8 |
| 3 Alternating | 5, 6, 7 |
| 4 Random | 5, 6 |

Unlinked, pump B may use 0 to 4 with any pump A pattern.

**Defaults in the editor:** new pattern: max +50 %, ramps 10 s, holds 4 s, min −50 % (ChangePumpModeDialog.java:560-603). Link on: B = 5 at +50 %, min −50 % (192-205). Link off: B = 0 at +50 % (180-185). Changing A's pattern switches the link off (216-223, 604-606). An empty `Manual` or `Auto` is shown as both pumps constant +50 %, one slot at 00:00 (ParseCoolDataUtil.java:18-26, 179-190).

**App quirk, do not copy:** for pump A in patterns 1 and 2 the writer drops the unit when number is 15 (393-397, 499-503). It has no effect in the app, since 15 s is not offered there.

#### Worked examples: `Manual`

| Meaning | Value (then zeros to 62 bytes) |
|---|---|
| A constant +50 %; B constant −30 % | `06 00 01 05 00 00 03` |
| A alternating max +80 %, ramps 10 s, min −60 %, hold high 4 s, hold low 1 min; B synchronized max +70 %, min −40 % | `0e 03 01 08 4a 4a 00 06 44 81 05 01 07 00 04` |
| A pulsing +100 %, 1.5 s; B timed delay +80 % | `07 01 01 0a 0f 07 01 08` |

First row on the LAN: payload 69 bytes, `11 00 08 00 00 00 00 06 00 01 05 00 00 03` + 55 zeros. Frame 77 bytes, starts `00 00 00 03 48 00 00 90 11 …`.

#### Worked examples: `Auto`

| Meaning | Value (then zeros to 781 bytes) |
|---|---|
| One slot 00:00, both constant +50 % | `0a 01 01 00 00 00 01 05 00 01 05` |
| 08:00 A pulsing +60 % 0.6 s, B anti-sync +60 %; 20:30 A alternating +50/−50 %, ramps 10 s, holds 4 s, B sync +50/−50 % | `1c 02 01 08 00 01 01 06 06 06 01 06 02 14 1e 03 01 05 4a 4a 00 05 44 44 05 01 05 00 05` |

First row on the LAN: payload 788 bytes, `11 00 10 00 00 00 00 0a 01 01 …`. Frame 797 bytes, starts `00 00 00 03 97 06 00 00 90 11 …` (`97 06` = 791).

#### Real captured values

- `Auto` (CAPTURED, DOC:325-331): `31 04 | 01 00 00 04 01 05 06 01 05 | 02 06 00 04 01 08 06 01 08 | 03 0a 00 03 01 0a 4a 4a 00 0a 44 44 03 01 0a 4a 4a 00 0a 44 44 | 04 12 00 04 01 08 05 01 08`. Matches the layout exactly.
- `Manual` (CAPTURED, DOC:341): `08 01 01 0a 44 05 01 0a 00 …`. A pulsing +100 % 4 s, B synchronized +100 %. The length byte says 8 but the layout needs 7. The app would write 7, so a reader must accept one trailing zero.

#### Built-in schedules

The app shows these as pictures only, without names (B/RecordModule/RecordLoadActivity.java:135-141; five kept by B/GosApplication.java:853-861). The normal decompile of this method looked broken, so I also read jadx's raw output of that class and both agree. Slot numbers start at 0 here, but at 1 in edited schedules.

| # | Value before padding (first byte is `len`) |
|---|---|
| 0 | `54 08 00 00 00 01 01 05 06 06 01 05 01 02 00 04 01 05 06 01 05 02 08 00 01 01 06 06 06 01 06 03 0a 00 04 01 08 06 01 08 04 0c 00 03 01 08 54 54 00 06 81 81 06 01 08 00 06 05 12 00 04 01 08 06 01 08 06 14 00 01 01 06 06 06 01 06 07 16 00 04 01 06 06 01 06` |
| 1 | `54 08 00 00 00 01 01 06 06 06 01 06 01 02 00 04 01 06 06 01 06 02 08 00 01 01 07 06 06 01 07 03 0a 00 04 01 08 06 01 08 04 0c 00 03 01 0a 54 54 00 06 81 81 06 01 0a 00 06 05 12 00 04 01 08 06 01 08 06 14 00 01 01 07 06 06 01 07 07 16 00 04 01 06 06 01 06` |
| 2 | `3b 06 00 00 00 04 01 05 06 01 05 01 08 00 01 01 05 4a 06 01 05 02 0a 00 01 01 07 06 06 01 07 03 0c 00 04 01 08 06 01 08 04 14 00 01 01 07 06 06 01 07 05 16 00 01 01 05 4a 06 01 05` |
| 3 | `45 04 00 00 00 03 01 03 4a 4a 00 03 4a 4a 06 01 03 00 03 01 06 00 03 01 05 4a 4a 00 05 4a 4a 06 01 05 00 05 02 0a 00 03 01 08 54 54 00 08 54 54 06 01 08 00 08 03 12 00 03 01 05 4a 4a 00 05 4a 4a 06 01 05 00 05` |
| 4 | `26 04 00 00 00 04 01 03 06 01 03 01 06 00 04 01 05 06 01 05 02 0a 00 01 01 08 4a 06 01 08 03 12 00 04 01 05 06 01 05` |

### 2.5 Reference encoder

I ran this with Python 3.14. It gives back the captured `Auto` byte for byte, and the five built-in schedules byte for byte except the slot numbers (1 instead of 0). It reproduces the examples above. It does **not** check speeds, times and minutes against the allowed-values table; the HA code must do that first.

```python
# DP id -> value length on the wire (binaries); uint8 ids 17..32 are 1 byte; ids 0..16 are bools
BINARY_LEN = {34: 7, 35: 62, 36: 781}          # Time, Manual, Auto
SYNC_FOR_A = {0: (), 1: (5, 6, 7), 2: (5, 6, 7, 8), 3: (5, 6, 7), 4: (5, 6)}

def time_byte(seconds: float) -> int:
    """0.4..0.9 and 1.5 s -> unit 0; whole seconds -> 1; minutes -> 2; hours -> 3."""
    if seconds == 1.5:
        return 0x0F
    if seconds < 1:
        return round(seconds * 10)
    for unit, size in ((3, 3600), (2, 60)):
        if seconds >= size and seconds % size == 0:
            return unit << 6 | int(seconds // size)
    return 1 << 6 | int(seconds)

def speed(percent: int) -> bytes:              # -100..100, step 10 -> [direction][0..10]
    return bytes([1 if percent > 0 else 0, abs(percent) // 10])

def block(p: dict, a_pattern: int) -> bytes:   # one pump
    n = p["pattern"]
    out = bytes([n]) + speed(p["max"])
    if n in (1, 2):
        out += bytes([time_byte(p["high_hold"])])
    elif n == 3:
        out += bytes([time_byte(p["ramp_up"]), time_byte(p["ramp_down"])]) + speed(p["min"])
        out += bytes([time_byte(p["high_hold"]), time_byte(p["low_hold"])])
    elif n >= 5:
        if n not in SYNC_FOR_A[a_pattern]:
            raise ValueError("link-up method not allowed for pump A's pattern")
        if a_pattern == 3:
            out += speed(p["min"])
    return out

def encode_manual(a: dict, b: dict) -> bytes:
    body = block(a, a["pattern"]) + block(b, a["pattern"])
    return bytes([len(body)]) + body

def encode_auto(slots: list) -> bytes:         # slots: (hour, minute, a, b)
    slots = sorted(slots, key=lambda s: (s[0], s[1]))
    if not 1 <= len(slots) <= 12 or len({s[:2] for s in slots}) != len(slots):
        raise ValueError("1 to 12 time points, each at a different time")
    body = bytes([len(slots)])
    for number, (hour, minute, a, b) in enumerate(slots, 1):
        body += bytes([number, hour, minute]) + block(a, a["pattern"]) + block(b, a["pattern"])
    return bytes([len(body)]) + body

def write_payload(values: dict) -> bytes:      # {dp id: bool | int | bytes}
    flags = sum(1 << dp for dp in values)
    bools = [dp for dp in sorted(values) if dp < 17]
    packed = sum(bool(values[dp]) << n for n, dp in enumerate(bools))
    out = b"\x11" + flags.to_bytes(6, "big") + packed.to_bytes((len(bools) + 7) // 8, "big")
    for dp in sorted(values):
        if dp in BINARY_LEN:
            if len(values[dp]) > BINARY_LEN[dp]:
                raise ValueError("value too long")
            out += values[dp].ljust(BINARY_LEN[dp], b"\0")
        elif 17 <= dp <= 32:
            out += bytes([values[dp]])
        elif dp > 16:
            raise ValueError("attribute not writable")
    return out
```

### 2.6 Cloud write

`POST /app/control/<did>` with `{"attrs": {name: value}}` already works in HA for one attribute (M/cloud.py:238-265). For binaries send a hex string. The app's own HTTP code does so for groups of other products (`Bytes2HexString`, B/CommonModule/GosBaseActivity.java:580-625). That this also holds for one Gyre is a GUESS; for a single pump the app always goes through the SDK. Whether the cloud pads short binaries is unknown, so send the full padded length.

---

## 3. Reads

### 3.1 How the app refreshes

SEEN in CoolShadowControlActivity.java:

1. If the cached data is missing or older than 20 minutes (855-861), write `Time` with first byte 0 (2053-2076).
2. Wait up to 10 s for a reported `Time` whose first byte is 0 (1009-1019). If none comes: "The device is not responding, please check and make sure the device is working properly" (STR:1302), and the screen closes.
3. Then ask for everything (1026). The SDK sends `12 ff ff ff ff ff ff` (SO 0x11d680).
4. If the data is fresh, do step 3 only (864).

HA does only step 3, with mask `7f ff ff ff ff ff` (M/api.py:64). HA's mask is the cleaner one, because attribute 47 does not exist.

GUESS: step 1 is why opening the app makes the pump send its full schedule, which HA often cannot get (HA/README.md:216-222). This is worth the first real-pump test.

### 3.2 Attributes the app reads

| Attribute (id) | Parsing | Shown as |
|---|---|---|
| `Mode` (18) | uint8: 0 water movement, 1 user program, 2 feeding, 3 off, 4 end feeding, 5 on (SCHEMA) | Mode switch: 0 shows "Water movement mode", **every other value** shows "User program mode" (DashBoardFragment.java:161-171, 270-279). Popups for 2 and 3 |
| `Manual` (35), `Auto` (36) | Section 2.4 | Patterns, speeds, schedule ring |
| `Time_Feed` (19) | uint8, minutes | Feeding screen |
| `Countdown_Feed` (37) | 3 bytes `[hours][minutes][seconds]`; left = h×3600 + m×60 + s (D/CoolFeedCountDownDialog.java:128-131). The schema text says "flag+h+m+s", but the app and the capture (`00 1d 35` = 29 min 53 s with a 30 min setting) agree on h, m, s | Countdown. The app counts down by itself; used only while `Mode` = 2 (1045) |
| `Model_A` (20), `Model_B` (21) | 0 = XF 330CE, 1 = XF 350CE | Model settings |
| `Version_Firmware` (17) | Decimal digits with "." after the first: 11 → "1.1" (1089-1090) | Hardware information |
| `Serial_Number` (33) | 12 ASCII bytes (1108-1110) | Hardware information |
| `Time` (34) | Only byte 0 is checked (1013-1016) | Not shown |

No attribute has a "not available" value in the app. Only `Auto` has an empty case: no value, or a zero length or count, is shown as one 00:00 slot with both pumps constant +50 % (B/utils/ParseCoolDataUtil.java:174-190). `Manual` gets +50 % only when no value was received at all (:16-28). An all-zero `Manual` is read as both pumps constant 0 %, and no caller filters it.

### 3.3 Alerts and messages

| Text | When |
|---|---|
| "The max/mini speed setting for Alternating Mode is invalid, please set it again." (STR:647) | Alternating with max ≤ min |
| "Maximum 12 time points can be assigned at once" (STR:4) | Adding a 13th slot |
| "There must be at least one time point" (STR:629) | Deleting the last slot |
| "Time points overlapped, please select another time point." (STR:386) | Two slots at the same time |
| "The device is not responding, …" (STR:1302) | No answer within 10 s |

The app shows **no** message for a due cleaning, a pump fault (`Error_A/B`) or a disconnected pump (`State_A/B`). It only stores those values (C/CoolShadowControlModuleBaseActivity.java:216-350).

---

## 4. Differences by model or variant

- The only difference is the `Model_A` / `Model_B` label. No screen, range or pattern changes with it. SEEN.
- I found no check of serial prefix, product number or firmware version for this product. SEEN.
- Changing the model in the app writes it to the pump. What the pump does with it (power curve, for example) is not visible in the app.

---

## 5. Limits and safety rules

| Rule | Source |
|---|---|
| 1 to 12 slots, all at different times, minutes 0 or 30 | PumpAutoFragment.java:405-407, 472-473; ChangePumpModeDialog.java:475-480, 732-739; SetCoolTimeDialog.java:66-91 |
| Feeding 5 to 120 min, step 5. The schema also says 5-120, although its raw range is 0-255 | SetCoolFeedTimeDialog.java:48-53; SCHEMA |
| No −10, 0 or +10 % except in Constant. No lowest-flow rule beyond that; Constant may be 0 % | SetPumpDataDialog.java:368-412 |
| Alternating: max speed above min speed | SetPumpDataDialog.java:156-180, 219-231 |
| Link-up only in the combinations of 2.4 | GosApplication.java:287-296 |
| Confirm before factory reset, cleaning reset, deleting a slot | SystemSettingFragment.java:96-97; PumpAutoFragment.java:161 |
| Wait 1 s between `Time_Feed` and `Mode` = 2 | CoolFeedActivity.java:93-106 |
| No editing while off, or while the pump reports mode 4 or 5 | sources/defpackage/DashBoardFragment.java:492-500 |
| Nothing else can be done while off or feeding: both popups cannot be dismissed. Off offers only "Turn on again", feeding only its countdown | CoolShadowControlActivity.java:534-548, 549-1070; CoolOffStateDialog.java:26-28; CoolFeedCountDownDialog.java:41-43 |

**LAN safety for the builder** (CAPTURED, DOC:655-770)

- Never flag an attribute without its full value. `11 00 00 00 78 00 00` made the pump report `Model_A/B`, `Time_Feed` and `Wash` from leftover bytes, and both pumps changed to 350 during a run of six `11 00 04 00 00 00 00` frames. The exact cause is not proven (DOC 10.4); the rule is right either way.
- Never try unknown flag masks. One such test ended in a factory reset (DOC:659-693). With the flag order above, none of those masks selected `Factory_Settings`: its flag is in the last byte, which was always 00. They did select writable attributes such as `Mode`, `Auto`, `Manual` and the `Bak` fields without giving values. So the exact cause is still not known.
- Refuse in code to write any id outside this list: 2, 18, 19, 20, 21, 22, 34, 35, 36.

---

## 6. Attributes the app never writes or shows: do NOT build

`Upgrade_License` (0), `Reboot` (1), `State_A` (3), `State_B` (4), `Error_A` (5), `Error_B` (6), `Bak1`-`Bak5` (7-11), `Bak6`-`Bak10` (12-16), `Bak11`-`Bak20` (23-32), `Backup` (38), `Current_A` (39), `Current_B` (40), `Bak21`-`Bak26` (41-46).

- HA already shows `State_A/B`, `Error_A/B` and `Bak24` (speed, voltage, power). They work from the pump's own reports, so keep them, but do not add more of this kind.
- The current `Wash` value is also never shown by the app. HA already has a sensor for it.

---

## 7. What HA has today

### 7.1 Present and correct

- Power switch: 5 on, 3 off, same as the app (M/const.py:70, M/coordinator.py:380-409).
- Buttons for start feeding (`Mode` 2), resume (`Mode` 4) and refresh (M/button.py:21-25).
- Report parsing: flags, order and bool packing match the vendor library (M/api.py:472-515).
- Feeding time remaining as h, m, s (M/sensor.py:221-246).
- Serial number and firmware text (M/sensor.py:172-206).
- Active slot over midnight (M/gyre_program.py:65-70).
- Pattern labels, pattern numbers and block sizes for all valid programs (M/gyre_program.py:3-7, 35).

### 7.2 Wrong

| # | Problem | Where |
|---|---|---|
| 1 | The pump model is frozen after the first value. A model changed in the app, or by a future HA write, is logged and ignored. A test pins this and must change too | M/api.py:577-593; HA/tests/test_model_immutability.py |
| 2 | "Wash reminder" shows unknown when the value is 0, which is exactly when cleaning is due | M/sensor.py:497-499 |
| 3 | It is described as an "interval". It is days left: it drops by 1 every midnight (SCHEMA) and is reset to 90 | M/sensor.py:483 |
| 4 | `Wash` accepts 0-255; the schema maximum is 100 | M/api.py:521 |
| 5 | The decoder accepts programs the app cannot write: B = 7 or 8 with A = 0 or 4, and B = 8 with A = 3. I ran it and it accepts them. The block sizes HA assumes for these pairs are unproven, and a wrong size shifts every later slot (GUESS) | M/gyre_program.py:33-35 |
| 6 | Same values shown twice: `Time_Feed` as "Feed duration" and "Feeding pause duration", plus raw `Mode` and raw `Wash` next to the real sensors | M/sensor.py:89-93, 160-180, 441, 482 |
| 7 | Small: program sensors are empty while `Mode` is 4 or 5, because only 0 and 1 are handled. After switching on, the captured pump reported `Mode` 1 (DOC:401), so this is probably brief (GUESS) | M/coordinator.py:341-352 |
| 8 | DOC errors that would mislead a builder: 0x12 as write (568), flag bit as bool value (572), the "Power / MinSpeed / MaxSpeed / Mode / Interval" table (288-295; these are the first `Time` byte and the `Manual` blob), program blocks "not decoded" (section 5.2), 0x0093 "not useful" (139-150) | DOC |

### 7.3 Decoder `gyre_program.py`: missing parts

- Ramp up, ramp down, hold high, hold low and pulse duration are not decoded. They are only in `raw_hex` (line 47).
- There is no encoder.
- No upper limit of 12 slots (line 20). Not a danger when reading.
- An empty program gives `[]` (I ran it), where the app shows a default slot. For HA, unknown is the better answer.
- `minute` up to 59 is accepted (line 26). Keep that for reading; allow only 0 and 30 for writing.
- The trailing-zero tolerance (57-59) is needed for the captured `Manual`. Keep it.

### 7.4 Missing features

- Only `Mode` can be written. `_build_write_payload` handles one byte and one attribute, and `value & 0xFF` hides bad input (M/api.py:183-185).
- No feeding duration, run mode choice, manual flow, schedule, model, cleaning reset, factory reset or clock sync.
- "Start feeding pause" uses whatever duration is already in the pump (M/button.py:23).
- The cloud helper sends one attribute at a time (M/cloud.py:238-247), so both models in one write need a small change.
- No number or select platform is loaded (M/__init__.py:21), and there are no actions (`services.yaml`).

---

## 8. HA mapping

| Feature | Platform | Name | Range / options | Category | Write |
|---|---|---|---|---|---|
| Feeding duration | number | Feeding duration | 5-120, step 5, min | config | `Time_Feed` |
| Start feeding | button (exists) | Start feeding pause | – | – | `Mode` 2 |
| Stop feeding | button (exists) | Resume pumps | – | – | `Mode` 4 |
| Run mode | select | Run mode | Water movement, User program | – | `Mode` 0 / 1. Unknown while feeding or off |
| Power | switch (exists) | Pump power | on, off | – | `Mode` 5 / 3 |
| Pump A pattern | select | Pump A wave pattern | patterns 0-4 | – | whole `Manual` |
| Pump B pattern | select | Pump B wave pattern | patterns 0-4 plus links allowed by 2.4 | – | whole `Manual` |
| Pump A / B speed | number × 2 | Pump A speed, Pump B speed | −100 to 100, step 10, % ; refuse −10, 0, 10 outside Constant | – | whole `Manual` |
| All manual details (min speed, ramps, holds) | action | `maxspect.set_gyre_flow` | table in 2.4 | – | `Mode` 0, then `Manual` |
| Schedule | action | `maxspect.set_gyre_schedule` | 1-12 slots | – | `Mode` 1, then `Auto` |
| Built-in schedules | option of the same action | `preset` 1-5 (no vendor names exist) | – | – | `Mode` 1, then `Auto` |
| Read schedule | sensor (exists) | Saved schedule | add the missing times to its attributes | – | none |
| Pump A / B model | select × 2 | Pump A model, Pump B model | XF330CE, XF350CE | config | `Model_A` + `Model_B`, always both. Refused until both were reported (rule 9) |
| Cleaning days left | sensor (exists) | Cleaning due in | 0-100 days; show 0 | diagnostic | none |
| Reset cleaning reminder | button | Reset cleaning reminder | – | config | `Wash` 90 |
| Set clock | button | Sync pump clock | – | config | `Time`, HA local time |
| Factory reset | button, **disabled by default** | Factory reset | – | config | `Factory_Settings` 1 |
| Firmware, serial, feeding time left | sensors (exist) | – | – | diagnostic | none |

**Rules for the builder**

1. **Manual entities change one part of a larger value.** Take the current `Manual`, change one field, write it all. Current means: received from the pump in this session, or fetched from the cloud right before the write, and not older than HA's own last write. Never use the copy HA restores from disk at start (M/coordinator.py:295-300) or an old cloud copy (`fresh=False`, 249-254): that would undo changes made in the app. Without a current `Manual`, ask for it once, then refuse; never start from defaults. A pattern change is the exception for that pump's own block, see rule 2.
2. **A pattern change starts that pump from the app's defaults:** max +50 %, ramps 10 s, holds 4 s, min −50 % (ChangePumpModeDialog.java:560-601). Do not carry the old speed over: Constant's 0 or ±10 % is not allowed in the other patterns. Changing pump A's pattern while B is linked also unlinks B and sets it to Constant +50 %, even if the old link would still be legal (:212-226, 604-606).
3. **Do not switch mode by surprise.** The app sets `Mode` 0 or 1 on "Apply". For the plain number and select entities I suggest writing only `Manual`, so a user on a schedule stays on it. For the two actions offer `activate` (default true).
4. **Confirm each write.** Wait for a report of that attribute and compare it with what was sent, as `Mode` does today (M/api.py:635-661). For `Manual` and `Auto` compare up to the length byte. Then read it back.
5. **Send writes one at a time** under the existing lock. Keep the 1 s wait between `Time_Feed` and `Mode` 2 if both are sent.
6. **Schedule checks before sending:** sort, renumber from 1, 1-12 slots, unique times, minutes 0 or 30, allowed speeds, times and links.
7. **The schedule uses the pump's own clock.** Offer the clock sync before or with a schedule write.
8. **Off and feeding are protected.** While `Mode` is 2, 3, 4, 5 or unknown, refuse run mode, `Manual`, `Auto`, preset and model writes, also with `activate`. Only Power on (5), Power off (3) and Resume (4) may change that state. Otherwise an automation could restart a pump during maintenance or end a feeding pause.
9. **Models:** write only when both `Model_A` and `Model_B` were reported by the pump. HA's defaults are 0 = XF330CE (M/api.py:86-87), so an early write would relabel an XF350CE.
10. **Check every block before sending, also the parts that were kept:** Alternating needs max above min. The app itself can store a wrong minimum (SetPumpDataDialog.java:253-258 stores one step above what it shows), so a stored block may be invalid. Refuse it with a clear message; do not copy this app bug.
11. **With `local_control` off, all writes go through the cloud,** as `Mode` does today (M/coordinator.py:186-201). If the cloud client is missing, refuse.

---

## 9. Open questions and what was not checked

**Needs a real pump**

1. Does the firmware accept `Manual`, `Auto`, `Time` and two-attribute writes over `0x0090`, or only over `0x0093` with a serial number? Only a `Mode` write is captured.
2. Does writing `Time` with first byte 0 make the pump send its full report?
3. What does the pump do with more than 12 slots, other minutes, or forbidden combinations?
4. Does it ever report `Mode` 4 or 5 itself, or always go straight back to 0 or 1? The one captured switch-on gave 1 (DOC:401).
5. Does a rejected write give any answer?

Suggested safe order: `Time_Feed` (same value it already has), `Wash`, `Time`, then `Manual` with the exact bytes just read, then `Auto` the same way. Do not test `Factory_Settings`.

**Could not determine**

- Why the captured `Manual` has length 8 instead of 7.
- What caused the factory reset in DOC:659-693.
- Meaning and scale of `Current_A/B` and most of `Bak24`.
- Names of the five built-in schedules.
- The cloud format for binaries on a single Gyre (2.6 is a GUESS).

**Not checked**

- Account, provisioning, sharing, push messages and firmware update, which are outside this task.
- `HA/custom_components/maxspect/models/xf330ce_raw_capture.json` holds only discovery, login, heartbeat and empty requests. It proves nothing about writes.
- I did not run the HA tests, and did not contact any pump, account or vendor server.

---

## Corrections from review (they win over the text above)

- **Speeds.** -10, 0 and +10 % are refused only in Pulsing, Gradual pulsing, Random and a pump B linked to them. Constant and Alternating (max, min, linked B) may use them. The speed number is the max speed in Alternating. Ranges: Constant -100..100; Alternating max -90..100 and above min; patterns 1, 2, 4: -100..-20 and 20..100. (SetPumpDataDialog.java:150-172, 304-309)
- **Off and feeding (replaces rule 8).** `Mode` 3: allow only Power on (5). `Mode` 2: allow only Resume (4) and Power off (3). `Mode` unknown: allow only Power off. Refuse every other write, also Start feeding, `Time_Feed`, `Wash`, `Time` and factory reset. (CoolOffStateDialog.java:26-28)
- **Models.** HA's own option `model_a`/`model_b` (coordinator.py:89-94) only changes the display and must never reach the pump. For a model write take the other pump's value from a live report (`generic_attrs` with `received_attribute_names`), never from `state.model_a/b` or `_initialized_models`. Keep the option as a display override.
- **Confirming.** `Manual`, `Auto`, `Time_Feed`, `Wash`, `Model_A/B`: by value. `Mode`: keep `_mode_matches_request`. `Time` and `Factory_Settings`: do not confirm by value, only the send must succeed.
- **End of feeding.** The app sends `Mode` 4 when its own countdown reaches zero (CoolFeedCountDownDialog.java:80-87). Not known whether the pump ends feeding itself. HA sends 4 when a feeding it started has run its `Time_Feed` and the pump still reports 2.
- **Stored values out of range** inside a block that is kept: refuse with a clear message.
- **Profiles** (load, save, share by QR): vendor server over plain HTTP, not the pump. Not built. HA scripts replace them.

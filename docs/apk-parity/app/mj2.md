# MJ L265/L290 light: what the app does, and what Home Assistant needs

> **About this file.** What the vendor's app does with the MJ L265/L290 light (called L260/L290 in the app).
>
> - **Source.** Written from the decompiled Syna-G+ 1.6.7 app: the APK `Syna_G_Cloud_P_com.maxspect.synag.cloud.cn_V_v1.6.7.apk`, decompiled with jadx. It was written before the integration was extended. Nothing in it was tried on a real device by the author. "I" is the author of the report.
> - **App paths.** jadx writes two folders, `sources/` (Java) and `resources/` (layouts, texts). `B` is the app's own package, `sources/com/maxspect/synag/cloud/cn`. A bare Java file name such as `Foo.java:12` is a file in that package. A bare Python file name is a file of this integration. The decompiled app is not in this project.
> - **Other short names** (ACT, MAN, DEC, EN, HA/x and so on) are in the table under "Short names for paths". APOW.smali is output of apktool, not of jadx.
> - **Integration paths.** Line numbers of files of this integration, of its tests, of `README.md` and of `MAXSPECT_PROTOCOL.MD`, and everything said about what the integration "has today", describe commit `45683a3`, before this work.
> - **Corrections from review** are at the end of the file. They win over the text above them.
> - **Plan.** Section 8 is the first build plan. [design.md](../design.md) wins over it.
> - **Demo runs:** [demo-rule.md](../demo-rule.md) wins over what this file says about them.
> - **The code of the integration is the truth** where it differs from this file.

Product key `5dc78a56545d49259d294dbddcd948ec` (`CLOUD_LIGHT_MJ2_KEY`, APP:58). The app calls the lamps **L260** and **L290**. "L265" occurs only in the vendor's product name.

Every claim is marked SEEN (I read the code, layout or schema) or GUESS. A table row or bullet with a source and no mark is SEEN. Nothing was tested on a lamp, on an account, or against a vendor server.

## Short names for paths

B = `sources/com/maxspect/synag/cloud/cn`.

| Short | File |
|---|---|
| ACT | B/ControlModule/Mj2Module/GosMJ2CloudLightControlActivity.java |
| BASE | B/ControlModule/Mj2Module/GosControlModuleBaseActivity.java |
| MAN | B/ControlModule/Mj2Module/FragmentModule/GosMJ2ManualFragment.java |
| AUTO | B/ControlModule/Mj2Module/FragmentModule/GosMJ2AutoFragment.java |
| PHOTO | B/ControlModule/Mj2Module/Mj2PhotoModeActivity.java |
| MPOW | B/ControlModule/Mj2Module/PowerModule/Mj2manualPowerActivity.java |
| APOW | B/ControlModule/Mj2Module/PowerModule/Mj2AutoPowerActivity.java |
| APOW.smali | smali_classes2/com/maxspect/synag/cloud/cn/ControlModule/Mj2Module/PowerModule/Mj2AutoPowerActivity.smali in the output of apktool for the same APK |
| QS1, QS2, QS3 | B/ControlModule/Mj2Module/QuicklySetUpModule/Mj2QuicklySetUpActivity1/2/3.java |
| MOON | B/view/dialog/SetE8LightModelDialog.java |
| ADAPT | B/view/dialog/SetE8AdaptModeDialog.java |
| TEMP | B/view/dialog/SetE8ColorTempDialog.java |
| POINT | B/view/dialog/SetMJ2AutoKingLightDialog.java |
| PCUST | B/view/dialog/dialogAnim/SetMj2PhotoCustomDialog.java |
| DEC | B/utils/DataDecodeUtil.java |
| SPEC | B/utils/SpectrumMJ2.java |
| GBA | B/CommonModule/GosBaseActivity.java (there is no B/ControlModule/CommonModule) |
| APP | B/GosApplication.java |
| DF, RDA | B/DeviceModule/NewMainActivity/RenewFragment/DevicesFragment.java, .../adapter/RoomDelAdapter.java |
| SDK | sources/com/gizwits/gizwifisdk/api/GizWifiDevice.java |
| EN | resources/res/values-en/strings.xml (`values/strings.xml` is the Chinese file) |
| LAY/x | resources/res/layout/x.xml |
| SCHEMA | the data point schema that the vendor's cloud (US server) returned for this product key on 2026-12-22. Not in this project, but custom_components/maxspect/models/5dc78a56545d49259d294dbddcd948ec.json has the same 39 attributes. "SCHEMA 24" = the attribute with id 24 |
| HA/x | custom_components/maxspect/x |

The live schema and the copy inside the APK both have 39 attributes and do not differ (SEEN, compared attribute by attribute).

**Decompiler.** jadx left type warnings in ACT near 235, 255, 1911, 4182-4189, 4680-4704, 4863 and 4883. I read those places again: none hides a write. I used smali (apktool) for three things: the byte order of the preview in APOW, the stretch formula in APOW, and the full list of attribute names used by the module.

## Read this first

1. **All attributes the app writes to this light:** `MODE`, `Tc`, `channel_1`, `channel_2`, `channel_3`, `channel_5`, `channel_7`, `channel_8`, `channel_all`, `auto`, `display`, `quick_display`, `time`, `energy_saving`, `moon`, `photo_lighting`, `jump_btn`, `BK1`, `BK2`, `identification`. Nothing else.
2. **The variable `commandKey` is only ever `BK1`** ("Key sound"). `sendDeviceCommand` (ACT:3553-3607) has one caller, ACT:1556. Two other writes are easy to miss: `BK2` (photo mode's auto return, PHOTO:583-610) and `identification` (find the lamp, DF:3064).
3. **This light has six colours, not eight.** Wire channels 1, 2, 3, 5, 7, 8 are used. Channels 4 and 6 are never written on their own and are always 0 inside `auto`, `display` and `photo_lighting`. On the 8-colour E8 those two numbers are Cyan and Cool white.
4. **`Tc` is only a number 0-9.** The app does not calculate channel values from it and has no Kelvin value. The one table it has is for the drawn chart.
5. **The user can choose modes 0 Manual, 1 Auto, 2 Off and 3 Photo.** If the lamp reports 4-9 while the control screen is open, the app writes `MODE` 0 by itself. If it reports 3, the app opens the Photo screen, see 3.2.
6. **Power on restores the mode that was active when this screen turned the lamp off**, else 0. The app keeps it in memory only (ACT:187, 2803, 2812). HA should keep the last 0 or 1 across restarts.
7. **`moon` and `energy_saving` are read, changed and written back whole.** Several bytes are only echoed. Do not write them when the current value is unknown.
8. **The "first full moon day" is never calculated or set by the app.** It sends back the byte the lamp reported.
9. **The app allows 12 schedule points**, although the schema says 24. With 24 points the length byte would have to be 265, which does not fit in one byte.
10. **The app shows no alert, temperature or fan state for this light**, although the schema has them.

---

## 1. Screens and features

### 1.1 Device list card

| Item | What it does | Source |
|---|---|---|
| Name | The alias. Without one: "L290" for `product` 0 or 1, "L260" for 2 or 3, otherwise "L260/L290" | RDA:1934-1950, EN:1103-1105 |
| Serial number | The serial number, or the MAC when it is empty | RDA:1929-1933 |
| Status dot | red after 3 failed reads, grey not read yet, blue reading, green read | RDA:1952-1968 |
| Six bars, `MODE` 0 | the stored channel values | RDA:2001-2057 |
| Six bars, `MODE` 1 | the schedule worked out for the phone's current time | RDA:2058-2244 |
| Six bars, any other mode | six zeros. So also in Off and Photo mode | RDA:2261-2279 |
| Moon icon | only in `MODE` 1 with `moon[0]` = 1 | RDA:2059-2069, 2262 |
| Find icon | makes the lamp flash: `identification` = 1. Only visible in the list's "find" view | RDA:1921-1928, 1980, 2458-2466; DF:1651-1661, 3052-3064 |

The Wi-Fi setup screen also writes `identification` = 1 once, right after the Bluetooth connection (B/ConfigModule/NewConfigModule/NetStep1Activity.java:612-619). SEEN. That this screen is used for this light: GUESS.

### 1.2 Control screen

| Control | English label | What it does | Source |
|---|---|---|---|
| Two tabs | "Manual Mode" / "Auto Mode" (EN:1155, 438) | writes `MODE` 0 or 1 | ACT:1657-1705, 1949-1971 |
| Power | "Turn off" (EN:1068) | writes `MODE` 2. When off: writes the last mode, default 0. While off a mask covers the controls | ACT:2794-2849, 1282-1284 |
| Colour temperature | "Color Temp" (EN:929), dialog "Color temperature setting" (EN:989) | 10 positions, writes `Tc` | ACT:2734-2787, TEMP |
| Moon, auto mode only | "Moon light setting" (EN:965) | writes `moon` | ACT:1193, 1234, 2052-2077 |
| Acclimation, auto mode only | "Acclimation period" (EN:945) | writes `energy_saving` | ACT:1194, 1235, 703-771 |
| Camera | "Photo mode" (EN:1070) | writes `MODE` 3, opens section 1.6 when the lamp confirms | ACT:1604-1653, 4305-4336 |
| Menu 1 | "Get device hardware info" (EN:290) | shows firmware version, MAC, serial number | ACT:1487, 1519-1530, 4648-4709 |
| Menu 2 | "Set device alias" (EN:361) | stores a name in the account, not in the lamp | ACT:1488, 1532-1542, 3721 |
| Menu 3 | "Key sound" (EN:1064) | writes `BK1` | ACT:1489, 1552-1572 |
| Menu 4 | "Function tips" (EN:1066) | phone setting only | ACT:1490, 1574-1595 |

Menu rows 1 and 2 are hidden for groups (ACT:2000-2007). The moon and acclimation buttons need a login (ACT:2851-2949; the method `isLogin()` returns true when nobody is logged in, ACT:5179-5194). Text: "You need to log in to your account to use this function." (EN:1050).

### 1.3 Manual page

| Control | English label | What it does | Source |
|---|---|---|---|
| 6 sliders with + and - | Purple, Deep Blue, Blue, Green, White, Red | writes all six channels and `Tc` on release or tap | MAN:834-905 |
| Switch | "Auto Switch" (EN:938) | writes `jump_btn`. The lamp goes back to Auto after 1 hour in Manual (meaning from SCHEMA 0) | MAN:534-574 |
| Button | "Dynamic Scheduling" (EN:932) | opens "Dynamic scheduling of brightness" (EN:990): raise or lower all channels together with `channel_all` | MAN:462-483, MPOW |
| Button | "Easy Setup" (EN:354) | see 1.5 | MAN:486-522 |
| Button | "More" (EN:940) | load, save or share presets, all through the vendor's server, see 1.7 | MAN:418-460 |

### 1.4 Auto page

| Control | English label | What it does | Source |
|---|---|---|---|
| Chart | "Timeline" (EN:941) | 6 lines, time 0-1440 min, 0-100 %. Tap to add a point (time snaps to 5 min). Drag to move a point (1 min steps) | AUTO:3545-3572, 108-118, 292-303 |
| Point dialog | "Edit time point", "Time point" (EN:949-950) | sliders for one point, each release previews on the lamp | POINT:478-498 |
| Button | "Transmit" (EN:503) | writes the whole schedule | AUTO:2456-2473, 3688-3830 |
| Delete, delete all | "Are you sure to delete this time point？", "Are you sure to delete all the time points?" (EN:518, 461) | changes the schedule and writes it at once | AUTO:2520-2552 |
| Play | "Demo" (EN:943) | plays the day in 180 s | APOW, power type 0 |
| Power | "Dynamic Scheduling" (EN:932) | tabs "Brightness adjustment", "Overall movement", "Expansion & compression" (EN:952, 954, 955) | APOW:650, power type 1 |

Leaving with unsent changes asks: "Setting has been changed, but the data has not been transmitted to the device(s). Please select:" (EN:32). Execute writes the schedule. Cancel writes `MODE` 0 when the user was switching to manual (ACT:2097-2156, 2189).

### 1.5 Easy Setup

1. Choose manual or auto (SelectE8QsModeDialog.java:90-112).
2. "Select the type of corals you keep in your tank." (EN:1273). This sets **one strength for all six channels** (QS1:36, 86-116, 142):

| Type | Strength |
|---|---|
| SPS | 100 % |
| LPS | 80 % |
| Soft Coral | 60 % |
| SPS/LPS | 80 % |
| Soft Coral/LPS | 70 % |
| Fish Only | 60 % |

3. "Select color temperature" (EN:344), 0-9.
4. Manual: writes `MODE` 0, `Tc` and the six channels (QS2:193-232).
5. Auto: "The sunrise time" default 06:00, "The sunset time" default 18:00 (LAY/activity_mj2_quickly_set_up3:43, 79). At least 4 hours apart, otherwise "The time difference between Dawn and Dusk cannot be less than 4 hours." (EN:879, QS3:245-279). Writes `MODE` 1, `Tc` and a 6-point schedule (QS3:445-640):

| Point | Time | All six channels |
|---|---|---|
| 1 | sunrise | 0 |
| 2 | sunrise + 60 min | (int)(strength × 0.8) |
| 3 | sunrise + 120 min | strength |
| 4 | sunset - 120 min | strength |
| 5 | sunset - 60 min | (int)(strength × 0.8) |
| 6 | sunset | 0 |

**Two app faults, do not copy.** The sunset times use `<= 0` (QS3:511-519), so sunset 01:00 or 02:00 gives a point at hour 24: calculate every time modulo 1440. Exactly 4 h is accepted (QS3:249), and then points 3 and 4 have the same time and the same values: send that point once.

When the lamp confirms, a last page says "Easy setup succeeded" (EN:988) and closes the steps. It sends nothing (Mj2QuicklySetUpActivity4.java:52-58, QS2:104-106, QS3:103).

### 1.6 Photo mode

Presets LPS, SPS and "Custom" (EN:1097), each written as `photo_lighting` (PHOTO:75-76, 617-651). The last preset is sent again when the screen opens (PHOTO:197-232). Custom values are stored on the phone, default all 0.

A switch with the hard-coded Chinese label "自动跳转" (auto return; LAY/activity_mj2_photo_mode:145) and the help text "After turning on, it will automatically revert to automatic mode in 60 minutes" (EN:1100) writes `BK2`. The app never reads `BK2` back, so its switch does not show the real state.

Leaving the screen writes the earlier mode back (PHOTO:184-188, 354-370, 674-677; ACT:3911-3925 after 500 ms, 3966-3974).

### 1.7 Things that touch no lamp data

- **Save and Share both upload the preset** to `http://api.maxspect.com/maxspect/share/auth/save.do`, plain http (MAN:459, AUTO:1713, APP:235). The phone keeps only a picture whose QR code holds the server's id (`Mj2_Manual_Data`, `Mj2_Auto_Data`; B/RecordModule/Mj2RecordSaveActivity.java:183-196). Loading any preset, also your own, fetches it from that server (B/RecordModule/RecordLoadActivity.java:283, APP:74). HA must not contact it.
- Share by QR code: a code `MJ2;product;id` is looked up on the vendor's server (ACT:3089-3142), then shown on the page. Import only works when its mode equals the current mode (ACT:825-900).
- Groups: the app sends the same command to each member. Opening a group copies `MODE`, `Tc`, the six channels and `auto` from the first lamp to the others (ACT:1114-1151). Moon and acclimation are not copied.

### 1.8 Code shared with the E8

Shared classes: MOON, ADAPT, TEMP, SelectE8QsModeDialog, E8MoreOperateDialog (all B/view/dialog) and the sender GBA. Only for this light: POINT, PCUST, DEC `parseMj2AutoByteToBean` and `parseMJ2BeanToString`, SPEC. The E8 versions of the schedule functions use all eight channels (DEC:220-239), so they must not be used here.

---

## 2. Writes

### 2.1 How values leave the app

- Whole numbers go into the map as Integer. Switches are written as Integer **1 or 0**, not true/false (MAN:550, ACT:3574, PHOTO:590, DF:3064).
- Binary values go in as byte arrays. The SDK turns exactly those bytes into base64 for its own native part, with no padding or shortening (SDK:1698-1751). What the native part does next is not visible.
- All attributes in one table row go out in **one** command (GBA:480-507).
- Channel names below are the wire names. In the app's own code the six are numbered 1-6, which map to 1, 2, 3, 5, 7, 8.

### 2.2 Table of writes

| Action | Attribute(s), in one command | Value | Range and step | Mode, before/after, delays | Source |
|---|---|---|---|---|---|
| Manual / Auto tab | `MODE` | int 0 / 1 | - | unsent schedule changes first ask | ACT:1949-1971 |
| Turn off | `MODE` | int 2 | - | remembers the mode it left, while the screen is open | ACT:2811-2822 |
| Load a preset, Manual | `Tc` + six channels | seven ints | from the server | sent at once. A preset loads only in the mode it was saved in | ACT:855-897, MAN:834-858 |
| Load a preset, Auto | nothing | - | - | only fills the chart; Transmit sends it | AUTO:3165-3184 |
| Each step in Dynamic Scheduling | `Tc`, `display` | int, 6 bytes reversed (app fault, 2.5) | - | live preview | APOW:1283, 2217, 2471 |
| Turn on | `MODE` | int, last mode, default 0 | 0 or 1 in practice | - | ACT:2802-2822 |
| Photo mode on | `MODE` | int 3 | - | waits for the lamp to report 3. Groups: 100 ms between lamps | ACT:1604-1653 |
| Photo mode off | `MODE` | int, earlier mode | - | on close | PHOTO:354-370 |
| Unknown mode seen | `MODE` | int 0 | - | automatic, see 3.2 | ACT:1285-1316 |
| Colour temperature | `Tc` | int | 0-9, step 1 | Manual and Auto. Sent on release; + and - at most once a second | ACT:2765, TEMP:142-220 |
| Channel sliders | `Tc`, `channel_1`, `_2`, `_3`, `_5`, `_7`, `_8` | seven ints | 0-100, step 1 | Manual page. `MODE` is not sent | MAN:834-858, GBA:480-488 |
| All channels up/down, preview | `channel_all` | 3 bytes, 2.3 | -100..100, step 1 | Manual. When the ruler stops | MPOW:582-686, 806-822 |
| Same, save | `channel_all` | 3 bytes, 2.3 | same | - | MPOW:775-797 |
| Same, cancel | `channel_all` | `00 00 00` | - | - | MPOW:720-752 |
| Auto Switch | `jump_btn` | int 1 / 0 | - | Manual page | MAN:534-574 |
| Easy Setup manual | `MODE`, `Tc`, six channels | ints, `MODE` = 0 | 1.5 | - | QS2:193-232, GBA:489-498 |
| Easy Setup auto | `MODE`, `Tc`, `auto` | 1, int, bytes 2.4 | 1.5 | - | QS3:445-640, GBA:499-503 |
| Transmit, delete, delete all | `Tc`, `auto` | int, bytes 2.4 | 1-12 points | Auto page. `MODE` is not sent. 1 s between taps | AUTO:3688-3830, GBA:504-507 |
| Dynamic Scheduling, save | `auto` only | bytes 2.4 | section 2.12 | Auto | APOW:1833-1868 |
| Preview of a point | `Tc`, `display` | int, 8 bytes 2.5 | 0-100 | Auto page. Schema: shown for 30 s | AUTO:3576-3680, POINT:478-498 |
| Demo play, stop, loop, seek | `quick_display` | 3 bytes 2.6 | - | Auto page | APOW:2485-2577, 5464-5500, 795-920 |
| Clock | `time` | 7 bytes 2.7 | - | once per visit, 2.7 | ACT:4051-4078, 5049-5112 |
| Acclimation | `energy_saving` | 10 bytes 2.8 | 5-30 days, 50-90 % step 5 | Auto, login | ACT:703-771, ADAPT:604-635 |
| Moon | `moon` | 7 bytes 2.9 | - | Auto, login. Refused during demo | ACT:2052-2077, MOON |
| Photo light | `photo_lighting` | 8 bytes 2.10 | 0-100, step 1 | `MODE` 3 | PHOTO:617-651, PCUST:1406-1450 |
| Photo auto return | `BK2` | int 1 / 0 | - | Photo screen | PHOTO:583-610 |
| Key sound | `BK1` | int 1 / 0 | - | any mode, lamp online | ACT:3553-3607 |
| Find the lamp | `identification` | int 1. **0 is never sent** | - | from the device list | DF:3052-3064 |
| Group opened | `MODE`, `Tc`, six channels, `auto` | - | - | copies the first lamp | ACT:1114-1151, GBA:546-556 |

### 2.3 `channel_all`, 3 bytes

| Byte | Meaning |
|---|---|
| 0 | 0 = change (preview), 1 = save, 2 = leave without saving |
| 1 | 0 = lower, 1 = raise |
| 2 | amount in percent, 0-100 |

Source: MPOW:806-822, meaning from SCHEMA 24. The schema adds: in state 0 the lamp saves by itself after 30 s without a command, and this is for manual mode.

- The app never sends 2. Its cancel is `00 00 00`, a change of zero (MPOW:720-752).
- The amount counts from the values before editing, not from the last preview. The app shows clamp(channel + amount, 0, 100) (MPOW:642-680, 894-961). That the lamp does the same: GUESS.

| Action | Hex |
|---|---|
| +10 %, preview | `00 01 0A` |
| -25 %, save | `01 00 19` |
| cancel | `00 00 00` |

### 2.4 `auto`, the schedule

| Byte | Meaning |
|---|---|
| 0 | length without itself = count × 11 + 1, unsigned |
| 1 | number of points |
| 2 + 11·i | point number, 1-based |
| 3 + 11·i | hour 0-23 |
| 4 + 11·i | minute 0-59 |
| 5 + 11·i | channel 1 |
| 6 + 11·i | channel 2 |
| 7 + 11·i | channel 3 |
| 8 + 11·i | 0 (channel 4) |
| 9 + 11·i | channel 5 |
| 10 + 11·i | 0 (channel 6) |
| 11 + 11·i | channel 7 |
| 12 + 11·i | channel 8 |

Source: DEC:242-261, SCHEMA 25.

- **The app always sends 255 bytes**, the unused rest is 0 (DEC:243). The schema says 266. Whether something pads it to 266: GUESS, not visible.
- Points are sorted by time and numbered 1..N first. An empty schedule is sent as one point, 00:00, all 0 (AUTO:3693-3699).
- No duplicate times: "Time points overlapped, please select another time point." (EN:386, AUTO:1931-1937, 2706-2708).
- At most 12 points: "Maximum 12 time points can be assigned at once" (EN:4, AUTO:2684-2686). 12 points give length byte 0x85, so read that byte unsigned.
- The app sends single-point schedules, although the schema says 2-24.
- Dragging can reach minute 1440, which would be hour 24 (AUTO:292-303). Do not copy that; the schema allows 0-23.

Example 1, Easy Setup, SPS, 06:00 to 18:00:

```
43 06
01 06 00  00 00 00 00 00 00 00 00
02 07 00  50 50 50 00 50 00 50 50
03 08 00  64 64 64 00 64 00 64 64
04 10 00  64 64 64 00 64 00 64 64
05 11 00  50 50 50 00 50 00 50 50
06 12 00  00 00 00 00 00 00 00 00
then 187 × 00   (255 bytes in total)
```

Example 2, 08:30 with Purple 10, Deep Blue 20, Blue 30, Green 40, White 50, Red 60, then 20:00 all 0:

```
17 02
01 08 1E  0A 14 1E 00 28 00 32 3C
02 14 00  00 00 00 00 00 00 00 00
then 231 × 00
```

Example 3, empty schedule: `0C 01 01 00 00 00 00 00 00 00 00 00 00`, then 242 × 00.

### 2.5 `display`, 8 bytes

One byte per wire channel: `c1 c2 c3 00 c5 00 c7 c8` (AUTO:3576-3680, POINT:478-498). The schema says the lamp shows it for 30 s while a schedule is edited (SCHEMA 29).

| Values | Hex |
|---|---|
| 10, 20, 30, 40, 50, 60 | `0A 14 1E 00 28 00 32 3C` |
| all 100 | `64 64 64 00 64 00 64 64` |

**App bug, do not copy:** in Dynamic Scheduling the preview is built with only 6 bytes in reversed order: red, white, green, blue, deep blue, purple (APOW:2109, confirmed in APOW.smali). Use the 8-byte form everywhere.

### 2.6 `quick_display`, 3 bytes

Byte 0: 0 stop, 1 play once, 2 loop. Byte 1 hour, byte 2 minute (DEC:272-274, SCHEMA 30).

| Action | Hex | Source |
|---|---|---|
| Play from the start | `01 00 00` | APOW:2485-2512 |
| Loop from 12:00 | `02 0C 00` | APOW:2522-2577 |
| Stop at 18:30 | `00 12 1E` | APOW:5464-5500 |
| Stop when leaving the screen | `00 00 00` | ACT:3181-3211 |

A full day takes 180 s on the app's slider; minute of day = (int)(position / 180 × 1440) (LAY/activity_mj2_auto_power:39, APOW:795-920). If a demo is running when the screen opens, the app asks "To perform other operations, please turn off the demo function firstly." and sends the reported bytes with byte 0 set to 0 (EN:1046, ACT:2277-2310).

### 2.7 `time`, 7 bytes

`01 yy MM dd HH mm ss`: year modulo 100, month 1-12, 24-hour clock, the phone's local time (ACT:4051-4057). Plain binary, not BCD. Schema: first byte 0 = get, 1 = set.

| Moment | Hex |
|---|---|
| 2026-12-22 15:04:05 | `01 1A 0C 16 0F 04 05` |
| 2027-01-01 00:00:00 | `01 1B 01 01 00 00 00` |

When the app writes it, once per visit to the screen (ACT:5049-5112):

- Lamp clock not valid, or more than 365 days wrong: written silently.
- 1 hour or more wrong: asks first, buttons "Sync" and "Do not sync" (EN:1328, 922, 931).
- Otherwise written silently, unless the user turned automatic sync off. In that case, when the clock is within 10 minutes and the user had refused a sync before, the app asks whether to turn automatic sync on again (EN:1320, ACT:5088-5090).

The pairing screens also write a clock, but to an attribute named `Time` and only for another product (ApDevicesFragment.java:1373-1395, APP:222). Not this light.

### 2.8 `energy_saving`, 10 bytes, used for acclimation

| Byte | Meaning (SCHEMA 26) | What the app writes |
|---|---|---|
| 0 | 0 normal, 1 weather, 2 power saving, 3 acclimation | 3 or 0 only |
| 1 | weather place | echoed |
| 2 | highest brightness, power saving | echoed |
| 3-4 | start hour, minute, power saving | echoed |
| 5-6 | end hour, minute, power saving | echoed |
| 7 | days, 5-30 | chosen; 5 when off |
| 8 | starting brightness, 50-90 % | chosen; 50 when off |
| 9 | days left, read only | echoed |

The app sends back stored bytes it did not edit as they are, here and in `moon`, also when they are out of range (ADAPT:150-285, 590-620). HA: the same for bytes the user did not change, but refuse to switch acclimation **on** while byte 7 is outside 5-30 or byte 8 outside 50-90.

Source: ADAPT:604-635. The slider allows 5-30 step 1 and 50-90 step 5, but the + and - buttons allow 1-30 and 5-100 (ADAPT:532-594). That is outside the schema. **HA must keep to 5-30 and 50-90.**

| Action (all echoed bytes 0) | Hex |
|---|---|
| On, 10 days, 60 % | `03 00 00 00 00 00 00 0A 3C 00` |
| Off | `00 00 00 00 00 00 00 05 32 00` |

Weather and power saving are in the schema but the app never sends them for this light.

### 2.9 `moon`, 7 bytes

| Byte | Meaning | What the app writes | Source |
|---|---|---|---|
| 0 | "ON/OFF" | 1 / 0 | MOON:259-284 |
| 1 | "Wax and wane": follow the lunar cycle | 1 / 0. With 1 the brightness slider is hidden | MOON:288-313 |
| 2 | night lamp A = blue | 1 for blue, else 0 | MOON:471-491 |
| 3 | night lamp B = warm white | 1 for warm white, else 0 | MOON:494-514 |
| 4 | brightness level | 1-5 | MOON:225-230 |
| 5 | first full moon day of the year | **echoed, never changed** | no write in MOON |
| 6 | lunar day (app) or moon brightness level (schema), read only | echoed | MOON:434-462 |

OK sends all 7 bytes (MOON:525-529). A and B are never both 1 in the app. While byte 0 is not 1 the app hides colour, lunar cycle and brightness (MOON:262-284, 343-361).

**First full moon day.** The schema says "issued by the cloud (firmware default 26)" (SCHEMA 32). No code in the app calculates, asks for or changes it. So the vendor's cloud supplies it, or the lamp keeps 26. GUESS: it is a day in January. The first full moon of 2024 fell on 26 January in China, which would explain the default. HA must echo byte 5.

**Byte 6 conflict.** The schema calls it "moon-phase brightness level, read only". The app shows it, limited to 1-30, as "Day %1$d in the lunar cycle" (EN:38). I follow the app for display. Which is right: not known.

| Settings (byte 5 = 26, byte 6 = 12 as reported) | Hex |
|---|---|
| On, fixed, blue, level 3 | `01 00 01 00 03 1A 0C` |
| On, lunar cycle, warm white, level 5 | `01 01 00 01 05 1A 0C` |

### 2.10 `photo_lighting`, 8 bytes

`c1 c2 c3 00 c5 00 c7 c8`, each 0-100 (PCUST:1406-1408).

| Preset | Purple | Deep Blue | Blue | Green | White | Red | Hex |
|---|---|---|---|---|---|---|---|
| LPS | 100 | 100 | 100 | 13 | 17 | 4 | `64 64 64 00 0D 00 11 04` |
| SPS | 60 | 80 | 70 | 70 | 70 | 10 | `3C 50 46 00 46 00 46 0A` |

Source: PHOTO:75-76.

### 2.11 `Temperature`, 2 bytes, read only

Schema: "lamp body temperature value", 2 bytes, no unit, byte order or scale (SCHEMA 35). The app stores the raw bytes (BASE:311) and never uses them. **The layout cannot be found from the app.** Do not show a number in °C until a real value has been compared with a thermometer.

### 2.12 How Dynamic Scheduling changes the schedule

Always calculated from the schedule as it was when the screen opened, not step on step.

- **Brightness**, -100..100: every channel of every point becomes clamp(value + v, 0, 100). **A channel that is 0 stays 0** (APOW:1145-1283).
- **Overall movement**, "Advance" or "Delay" by 0-23 h and 0 or 30 min (EN:956-957, APOW:1469-1483, 2144-2218): t - Δ (+1440 if below 0), or t + Δ (-1440 if above 1440). HA should use modulo 1440, because the app's version lets exactly 1440 through.
- **Expansion & compression**, 0-23 h and 0-50 min in steps of 10 (APOW:1574-1582, 2222-2448). The first point stays. span = last - first (+1440 if negative). Factor = (span + Δ) / span or (span - Δ) / span. New time = (int)((t - first) × factor) + first, modulo 1440. A point less than 5 min after the previous one goes to previous + 5.
  - jadx shows a whole-number division here. The smali shows a **real (float) division** (APOW.smali:6079-6083, 6452-6458).
  - Needs two points: "Expansion & compression function requires two time points" (EN:1012). Compressing is refused when span ≤ Δ (APOW.smali:6438).
  - Example 06:00-18:00: point 08:00 becomes 08:20 with +2 h and 07:40 with -2 h; 18:00 becomes 20:00 and 16:00.

---

## 3. Reads

### 3.1 What the app parses and shows

All parsing is in BASE:196-351.

| Attribute | Parsed as | Shown as | Source |
|---|---|---|---|
| `MODE` | int | tab, mask, list bars | ACT:1170-1323 |
| `product` | int | default name only | ACT:3019-3085, RDA:1938-1949 |
| `channel_1,2,3,5,7,8` | int, % | sliders, bars | ACT:1081, 4835, 4948 |
| `channel_4`, `channel_6` | int | **stored, never shown** | BASE:245, 251 |
| `Tc` | int 0-9 | colour of the button | ACT:2734-2763 |
| `auto` | 2.4 | chart. Length 0, count 0 or missing = one point 00:00, all 0 | DEC:190-218 |
| `moon` | 2.9 | dialog; button lit when byte 0 = 1 | ACT:1054, MOON:425-462 |
| `energy_saving` | 2.8 | dialog; button lit when byte 0 = 3 | ACT:1069, ADAPT:112-142 |
| `quick_display` | 2.6 | byte 0 > 0 = demo running | ACT:2277-2310 |
| `time` | bytes 1-6 | not shown, only compared | ACT:5049-5112 |
| `jump_btn`, `BK1` | bool | switch | MAN, ACT:4472-4502 |
| `serial_number` | 10 characters | "Serial Number:" | ACT:4648-4709 |
| `FW_Version` | 8 characters, such as MJS00001 | "Firmware version:" | ACT:4648-4709 |
| `BK2`, `angle_sensor`, `RGB_btn`, `Temperature`, `Temp_alarm`, `FAN`, `channel_all`, `display`, `identification`, others | stored | never shown. `angle_sensor` and `RGB_btn` only go to a debug log (ACT:987-988) | BASE:200-323 |

**Acclimation display:** text = "Days left:" + byte 9 + "/" + byte 7 + "Day". Progress ring = round(100 - ((100 - byte 8) / byte 7) × byte 9), kept within 0-100 (ADAPT:119-137). Example: 10 days, 60 %, 5 left gives 80 %.

**Alerts:** the app collects alerts and faults in a text that nothing uses (BASE:328-347). So **no alert text exists for this light**. `Temp_alarm` is 0 normal, 1 too hot (SCHEMA 5).

### 3.2 `MODE` values

| Value | Schema name | In the app | User can choose |
|---|---|---|---|
| 0 | manual | Manual page | yes |
| 1 | auto | Auto page, moon and acclimation visible | yes |
| 2 | shutDown | off | yes, power button |
| 3 | photograph | Photo screen, then back to the earlier mode | yes, camera button |
| 4 | clouds | no code | no |
| 5 | night | no code | no |
| 6 | boot | no code | no |
| 7, 8, 9 | bk1, bk2, bk3 | no code ("spare") | no |

If the lamp reports 4-9, the app writes `MODE` 0, except while a demo is running (ACT:1285-1316). If it reports 3, the app opens the Photo screen and returns before that code (ACT:4303-4337, 4384-4391). The Photo screen writes the phone's last photo preset when it opens (PHOTO:197-232) and the earlier mode, 0 if none, when it closes (PHOTO:354-370). So if HA leaves the lamp in Photo mode, opening the app can overwrite the photo values.

### 3.3 Channels, names and colours

| App slider | Wire attribute | English name | Colour | Name source |
|---|---|---|---|---|
| 1 | `channel_1` | Purple | #7600FF | LAY/mj2_spectrum_layout:43 |
| 2 | `channel_2` | Deep Blue | #0274FF | :79 |
| 3 | `channel_3` | Blue | #00BBFF | :115 |
| 4 | `channel_5` | Green | #00FF00 | :151 |
| 5 | `channel_7` | White (the Chinese label says warm white) | #FFF591 | :187 |
| 6 | `channel_8` | Red | #FA3F00 | :223 |

Colours: B/view/colorBarView/MJ2BackColorBarView.java:37-38, AUTO:1152, APOW:2888.

**Why 4 and 6 are missing:** the E8 screen has eight sliders; its number 4 is Cyan and number 6 is Cool white (LAY/e8_spectrum_layout:161, 241). SEEN. This light has no such colours and keeps the common numbering: GUESS, but the two layouts match exactly otherwise.

### 3.4 Colour temperature and the drawn spectrum

`Tc` 0-9, from warm to blue. Button colours in order: `#FDF2BC #F2FCFD #B2F2FE #73E2FE #3BDBFF #0DCDFC #00ACFF #018AFC #006CFD #0140FF` (TEMP:60). Help text: "Color temperature control, with 10 color temperature levels available." (EN:1076). Note in the app: "Note: All channels should be at the same intensity to apply the setting." (EN:464).

For the chart only, each colour gets a weight = white + (blue - white) × Tc / 9, rounded to 2 decimals (SPEC, MySpectrumView `setProgressMJ` :218-227):

| | Purple | Deep Blue | Blue | Green | White | Red |
|---|---|---|---|---|---|---|
| white, Tc 0 | 0.10 | 0.48 | 0.33 | 0.02 | 0.02 | 0.05 |
| blue, Tc 9 | 0.10 | 0.53 | 0.33 | 0.01 | 0.01 | 0.02 |

**None of this is sent.** The lamp itself applies `Tc` to the light: GUESS.

### 3.5 Current brightness in Auto

The app calculates it from the schedule: straight line between two points, across midnight between the last and the first point, cut to a whole number. One point means a constant value. It uses the phone's clock (RDA:2058-2244, APOW:1958-2110).

---

## 4. Differences by model or variant

| `product` | Schema | Name in the app |
|---|---|---|
| 0 | L290 marine | L290 |
| 1 | L290 freshwater | L290 |
| 2 | L260 marine | L260 |
| 3 | L260 freshwater | L260 |
| other | - | L260/L290 |

- **Channel names, colours, limits and presets are the same for all four.** The names are fixed in the layout and no code reads `product` for them. SEEN.
- Serial number start, from the schema text only (SCHEMA 33): `MJ_F9` L290 freshwater, `MJ_F6` L260 freshwater, `MJ_M9` L290 marine, `MJ_M6` L260 marine. No app code uses it for this light.
- No check on the firmware version anywhere in the module.
- While pairing with a non-Chinese phone, the app checks the last five digits of the serial number against 50000 to find lamps from another market (ApDevicesFragment.java:609-634, APP:227). Not relevant for HA.

---

## 5. Limits and safety rules

| Rule | Value | Source |
|---|---|---|
| Channel, `display`, photo values | 0-100, step 1 | LAY/mj2_spectrum_layout:57 |
| `Tc` | 0-9 (the schema would allow 100) | TEMP |
| Schedule points | 1-12, no duplicate time | AUTO:2684-2686, 1931-1937 |
| Sunrise to sunset in Easy Setup | at least 240 min | QS3:245-279 |
| Acclimation | 5-30 days, 50-90 % | ADAPT, SCHEMA 26 |
| Moon level | 1-5 | LAY/set_e8_light_model_layout:309-319 |
| + and - buttons | one write per 500 ms (POINT) or 1 s (TEMP, MPOW) | POINT:478-498, TEMP:162-220, MPOW:850-882 |
| Nothing else during a demo | stop it first | ACT:2055, 2277 |
| Waiting for a reply | SDK 4 s on LAN, 20 s through the cloud | SDK:1745-1749 |
| Failure text | "Transmission failed!" | EN:56 |

There is no temperature limit, no dimming when hot and no wait after switching off in the app.

---

## 6. In the schema, never written or shown by the app: do NOT build

`cloud_btn`, `angle_sensor`, `RGB_btn`, `RGB`, `BK3`, `BK4`, `BK5`, `BK6`, `BK7`, `BK8`, `BK9`, `channel_4`, `channel_6`, `Temp_alarm`, `FAN`, `Temperature`.

Also not to be built, because the app never sends them: `MODE` 4-9, `energy_saving` states 1 and 2, `channel_all` state 2, `identification` 0.

`Temp_alarm` and `FAN` have a clear meaning in the schema (too hot; fan on). By the rule of this work (build only what the app writes or shows) they are out. If the owner wants them as read-only diagnostics, that goes beyond what the app does.

---

## 7. What the HA integration has today

A power switch "Light" (HA/switch.py:75-103), a mode sensor and eight channel sensors (HA/sensor.py:94-95, 128-136). State comes from the cloud every 30 s (HA/coordinator.py:433, HA/const.py:6).

### Wrong

| # | Problem | Where |
|---|---|---|
| 1 | Turning on always writes `MODE` 0. A lamp on its schedule stays in Manual after off and on. The app goes back to the last mode | HA/const.py:72, HA/coordinator.py:398 |
| 2 | Mode 3 is called "Interaction". It is Photo mode | HA/const.py:80 |
| 3 | Eight channel sensors. `channel_4` and `channel_6` do not exist on this lamp | HA/const.py:86, HA/sensor.py:132-135 |
| 4 | Names "Channel 1".."Channel 8" instead of the colours | HA/strings.json:90-97 |
| 5 | In Auto and Off the channel sensors show the stored manual values, not what the lamp does | HA/sensor.py:284-293 |
| 6 | The serial number is read from `Serial_Number`. This lamp calls it `serial_number`, so it is never shown. `FW_Version` is not used either | HA/entity.py:45, 51 |
| 7 | LAN data from this lamp is ignored (coordinator.py:120-127), but the LAN connection is still opened (:280-285) and every report is decoded with the Gyre pump's table first (HA/api.py:472-515). Usually the length check rejects it. If a length happens to match, wrong values enter the shared state. That it ever happens: GUESS | as listed |
| 8 | After a write the new state is shown at once with no protection, so a cloud read with old data can flip it back for up to 30 s | HA/coordinator.py:416-420 |

### Missing

- Sending several attributes in one command: `async_set_attr` takes one (HA/cloud.py:238-246). The app needs it for the channels, the schedule and Easy Setup.
- Everything else in section 8.
- README.md:93 lists the lamp as unknown/untested. MAXSPECT_PROTOCOL.MD says nothing about it.

### To keep

- Unique ids of existing entities.
- The present tests expect `MODE` 2 for off and `MODE` 0 for on when no earlier mode is known (tests/test_all_devices.py:708-718). Restoring the last mode fits with that: use 0 only when nothing is known.

---

## 8. HA mapping

"RMW" = read the reported value, change only the named bytes, write all of it. **If the lamp has not reported the value, or its length is wrong, refuse with a clear message.** This holds for every value a write must carry along, not only for the RMW rows: `Tc` and the other five channels for a channel change, `Tc` for `set_schedule` without a `Tc` and for the preview, the current `auto` for `adjust_schedule`. A missing `auto` is not an empty schedule (DEC:190-218 turns it into one dark point). The only exception is the earlier mode at power on (0).

**While `MODE` is 2 or unknown**, refuse every write except power on, `BK1`, `identification` and `time`, as the app does (ACT:1282-1284).

| Feature | Platform | Name | Range, unit | Category | Write |
|---|---|---|---|---|---|
| Power | switch (exists) | Light | - | - | off `MODE`=2; on `MODE`= last mode that was 0 or 1, else 0 |
| Mode | select | Mode | Manual, Auto, Photo mode. No selection while off | - | `MODE` 0, 1, 3 |
| Mode text | sensor (exists) | Mode | add 3 = Photo mode; 4-9 only as names, read-only | - | - |
| Six channels | number ×6 | Purple, Deep Blue, Blue, Green, White, Red | 0-100 %, step 1 | - | `Tc` + all six channels in one command. Only in Manual |
| Current output | sensor ×6 (exist for 1, 2, 3, 5, 7, 8) | same names | % | - | Manual: stored. Auto: from the schedule (3.5). Off: 0. Photo: `photo_lighting` (GUESS, the app shows 0) |
| Colour temperature | number | Color temperature level | 0-9, step 1, **no unit, not Kelvin** | - | `Tc` |
| Return to Auto after 1 h | switch | Auto Switch | - | config | `jump_btn` 1/0 |
| Key sound | switch | Key sound | - | config | `BK1` 1/0 |
| Photo auto return | switch | Photo mode auto return | - | config | `BK2` 1/0 |
| Photo preset | select | Photo preset | LPS, SPS, Custom when the bytes match neither | - | `photo_lighting`, 2.10 |
| Photo, own values | action | set_photo_light | six values 0-100 | - | `photo_lighting` |
| Moon light | switch | Moonlight | - | - | `moon` byte 0, RMW |
| Follow the lunar cycle | switch | Moonlight follows lunar cycle | - | config | `moon` byte 1, RMW. Unavailable while byte 0 is not 1 |
| Moon colour | select | Moonlight color | Blue, Warm white | config | `moon` bytes 2 and 3, RMW. Same |
| Moon brightness | number | Moonlight brightness | 1-5, step 1 | config | `moon` byte 4, RMW. Same, and unavailable while byte 1 is 1 |
| Lunar day | sensor | Lunar day | 1-30 | diagnostic | - (`moon` byte 6) |
| Acclimation | switch | Acclimation period | - | config | `energy_saving`, RMW. On: 3, days, %. Off: 0, 5, 50 |
| Acclimation days | number | Acclimation days | 5-30 d, step 1 | config | byte 7, RMW. While off: keep in HA, send with the next "on" |
| Acclimation start | number | Acclimation initial brightness | 50-90 %, step 5 | config | byte 8, same rule |
| Days left | sensor | Acclimation days left | d | diagnostic | - (byte 9). Only when byte 0 = 3 |
| Acclimation progress | sensor | Acclimation brightness | % | diagnostic | - (3.1). Only when byte 0 = 3 |
| Schedule, read | sensor | Schedule | number of points, points as attributes | diagnostic | - |
| Schedule, write | action | set_schedule | 1-12 points: time + six values; optional `Tc` | - | `Tc` + `auto`. No `MODE` |
| Easy Setup | action | easy_setup | type (1.5), `Tc`, manual or auto, sunrise, sunset | - | 2.2 |
| Dynamic Scheduling, auto | action | adjust_schedule | brightness -100..100, move, or stretch (2.12) | - | `auto` only |
| Dynamic Scheduling, manual | action | adjust_brightness | -100..100 % | - | App: `channel_all`, save form `01 sign amount`. Only in Manual. Home Assistant sends `Tc` plus all channels instead, on purpose: after `channel_all` the levels of the lamp would not be known until the next poll |
| Preview a point | action | preview_light | six values | - | `Tc` + `display` (8 bytes), Auto |
| Demo | switch | Demo | - | - | on `quick_display` `01 00 00`; off `00 00 00`. State: byte 0 > 0 |
| Demo loop and start time | action | start_demo | loop yes/no, time | - | `quick_display` |
| Clock | button | Sync time | - | config | `time`, 2.7, in Home Assistant's local time |
| Find the lamp | button | Identify | - | config | `identification` = 1 |
| Serial number, firmware, model | device info | - | - | - | `serial_number`, `FW_Version`, `product` (L290/L260, marine/freshwater) |

Not needed in HA: saved presets (vendor server, 1.7), QR sharing, alias, function tips, groups. HA scenes, scripts and multi-device targets do the same.

**Writing binary values from HA.** HA uses the vendor's web API, not the app's SDK. Binary values that come from the cloud are read as hex text in this repo (HA/gyre_program.py:15), and the repo writes no binary value today. So:

- GUESS: writes also take hex text, not base64.
- GUESS: pad `auto` with zeros to the schema's 266 bytes. The app hands over 255 and the lamp can find the end from byte 0.
- The app's SDK sends switches as 1/0 although the schema type is bool. Whether the web API wants 1/0 or true/false: GUESS, both.
- All three need one test on a real lamp before release.

---

## 9. Open questions and what I did not check

1. **How the web API wants binary values** (hex or base64, exact length or not). See above.
2. **`Temperature`**: unit, scale and byte order. Not in the app, not in the schema.
3. **`moon` byte 6**: lunar day (app) or brightness level (schema).
4. **`moon` byte 5**: whether the vendor's cloud really updates it every year, and that it is a day in January.
5. **Whether writing `energy_saving` again restarts the countdown.** The app writes it on every OK.
6. **Whether the lamp takes moon or acclimation writes in Manual.** The app only offers them in Auto.
7. **Whether the lamp accepts `Tc` on its own in Photo mode**, and how `Tc` changes the light.
8. **What modes 4-9 do in the lamp.** No app code.
9. **Whether `identification` goes back to 0 by itself.** The app never sends 0.
10. **Whether the lamp adds `channel_all` the way the app draws it** (clamped at 0 and 100; what happens with channels at 0).
11. **`BK1` and `BK2`** are only "spare 1" and "spare 2" in the schema. Their meaning comes from the app alone, so old firmware may ignore them. GUESS.
12. LAN protocol for this lamp: not studied. No packet was captured.

---

## Corrections from review (they win over the text above)

- **Stretching a schedule (2.12).** App fault, do not copy: a stretch past 24 h wraps onto earlier points, and a strong compression reorders points (APOW:2322-2332, 2380-2390). HA refuses when the new span is 1440 min or more, or under 5 min x (points - 1), and refuses any result with two points at one time.
- **Modes.** `photo_lighting` and `BK2` only in `MODE` 3. `Tc` in 0 or 1. `jump_btn`, channels, `channel_all` only in 0. `auto`, `display`, `quick_display`, `adjust_schedule`, `moon`, `energy_saving` only in 1. Outside its mode HA refuses. While a demo runs (`quick_display[0]` > 0) refuse everything except stopping it, power off, and the settings the app allows while off.
- **Closing the Photo screen** writes the earlier mode, or the one saved at the last photo visit, else 0 (PHOTO:112-133). HA: the last 0 or 1.
- **`Tc` above 9** counts as unknown: refuse writes that would carry it, unless the user gives a Tc.
- **Checks for every schedule the user enters** (also Easy Setup): sort by time, no two points at one time, minutes 0-1439, values 0-100. Easy Setup: sunrise and sunset at least 240 min apart, counted forward over midnight.

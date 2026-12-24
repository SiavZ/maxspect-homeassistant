# Platform: value encoding, transport, app-wide features, HA audit

> **About this file.** What all product families share: value encoding, transport, app-wide features, and an audit of the integration as it was.
>
> - **Source.** Written from the decompiled Syna-G+ 1.6.7 app: the APK `Syna_G_Cloud_P_com.maxspect.synag.cloud.cn_V_v1.6.7.apk`, decompiled with jadx. It was written before the integration was extended. Nothing in it was tried on a real device by the author. "I" is the author of the report.
> - **App paths.** jadx writes two folders, `sources/` (Java) and `resources/` (layouts, texts). `B` is the app's own package, `sources/com/maxspect/synag/cloud/cn`. A bare Java file name such as `Foo.java:12` is a file in that package. A bare Python file name is a file of this integration, or of the public client that the sentence names. The decompiled app is not in this project.
> - **Other short names** (SDK, DOC/x, SRC/x, HA/x, GBA, E8, MJ2 and so on) are in the table under "Short names". Line numbers in DOC/x are lines of a text copy of the page. The copies are not in this project.
> - **Integration paths.** Line numbers of files of this integration, of its tests, of `README.md` and of `MAXSPECT_PROTOCOL.MD`, and everything said about what the integration "has today", describe commit `45683a3`, before this work.
> - **Corrections from review** are at the end of the file. They win over the text above them.
> - **Plan.** The list in 3.10, the "Add" verdicts in Part 3 and "What new controls need from the shared code" in Part 4 are the first plan. [design.md](../design.md) wins over them.
> - **The code of the integration is the truth** where it differs from this file.

Covers what is shared by all seven product keys. The device screens are in the other reports: [gyre.md](gyre.md), [l165.md](l165.md), [mj2.md](mj2.md), [e8.md](e8.md), [aquarium.md](aquarium.md).

How sure each claim is:
- **DOC**: official Gizwits documentation says it.
- **CLIENT**: seen in working open-source client code.
- **SEEN**: I read the app, SDK, schema or HA code.
- **RUN**: I ran HA's code offline with a fake session and saw the result (section 4).
- **GUESS**: inferred.

No vendor server, account or device was contacted. Nothing here was tested on hardware.

## Short names

| Short | Path |
|---|---|
| B | sources/com/maxspect/synag/cloud/cn |
| SDK | sources/com/gizwits/gizwifisdk/api/GizWifiDevice.java |
| DOC/x | text copy x of a public page, see "Public sources" below |
| SRC/x | file x in a public client repository. `SRC/<owner>__<repo>/…` is `https://github.com/<owner>/<repo>`, read at these commits: chrisc123/jebao_aqua-homeassistant 76f98ea, Elwinmage/ha-aquamedic-component 826a5b2, ttsgit/fujitsu_fgcair ca4e781, HaloWww/FGCAIR acddf46, lsl9119/ha-zhongguang-gizwits de11305, Detoil/KeloFred d9df88d, cdpuk/ha-bestway c011fae |
| HA/x | custom_components/maxspect/x |
| GBA | B/CommonModule/GosBaseActivity.java |
| DF | B/DeviceModule/NewMainActivity/RenewFragment/DevicesFragment.java |
| E8 | B/ControlModule/E8Module/GosE8ControlActivity.java |
| MJ2 | B/ControlModule/Mj2Module/GosMJ2CloudLightControlActivity.java |
| L165 | B/ControlModule/MjModule/GosCloudLightControlActivity.java |
| TG | B/ControlModule/TgModule/NewGosSleeveBarrelControlActivity.java |
| C20 | B/ControlModule/C20Module/GosWeiquDeviceHXSA1ControlActivity.java |
| GYRE | B/ControlModule/CsModule/CoolShadowControlActivity.java |
| LIVE | the data point schema that the vendor's cloud returned for a product key on 2026-12-22, written as `<server>-<product key>` with server us, eu or zh. The files are not in this project |

Public sources: https://docs.gizwits.com/en-us/cloud/OpenAPI.html (DOC/openapi_en.txt), https://docs.gizwits.com/en-us/cloud/WebsocketAPI.html (DOC/ws_en.txt), an older official Chinese API text (DOC/ax003d_openapi.txt), and pages of https://gizwits-docs.github.io (DOC/gh_*.txt).

## Read this first

1. **Enums**: `MODE` on L260/L290 and E8 is the only enum in any live schema. The Open API returns its **name** (`"manual"`), and HA calls `int()` on it, so setup fails. Write the name, accept name or index when reading.
2. **Scaled numbers**: the Open API uses real values, not raw bytes. HA halves the Tg and C20 temperatures again: 25 °C shows as 12.5.
3. **Binary**: hex string, exactly the schema length, zero-padded on the right.
4. **Several attributes fit in one call.** The app relies on this. HA's client can send only one.
5. **Tg power is wrong in HA.** `Switch_All` is in no live schema. The app uses `Mode_Run` 1 = off, 0 = normal.
6. **HA's token is never renewed.** `expire_at` is a date, and HA adds it to the current time. After 7 days every call fails until the entry is reloaded.
7. **The app sets the device clock** every time a control screen opens. HA never does. Schedules run on that clock.
8. The second L165 key `8807278a4d80462e9fe8329a678ed915` is unknown to HA and is treated as a Gyre pump.

---

# Part 1. Value encoding

## 1.1 The table

| Type | App puts in the SDK map | App gets back | Open API write | Open API read |
|---|---|---|---|---|
| bool | `Boolean`, sometimes `Integer` 0/1 | `Boolean` | `true` / `false`. DOC | `0` / `1`. DOC. Clients also meet `true` / `false`, so parse both. CLIENT |
| enum (`MODE` only) | `Integer` index | `Integer` index | name string, e.g. `"auto"`. DOC. Index also used by two clients. CLIENT | name string. DOC, CLIENT. Accept an index too |
| uint8/16/32 | `Integer`, `Double`, sometimes `String` | `Integer`, `Long` or `Double`, real value | number, real value after ratio and addition | number, real value |
| binary | `byte[]` | `byte[]` | hex string, full schema length, zero-padded right. DOC | hex string, either letter case, full length. CLIENT |
| alert | cannot be written | `Boolean` in a separate `alerts` map | cannot be written. DOC | `0` / `1` in the same flat `attr` object. DOC |
| fault | none of the seven products has one. SEEN LIVE | | | `0` / `1` in the same flat object. DOC |

L165 `mode` is lower case and a plain uint8, not an enum. Send a number. SEEN LIVE (id 2).

## 1.2 Evidence per type

**bool**
- Write `true`/`false`: DOC ax003d_openapi.txt:900.
- Read `0`/`1`: DOC openapi_en.txt:1795-1810 (`"fan_swing": 0`, `"switch": 0`).
- CLIENT: SRC/chrisc123__jebao_aqua-homeassistant/custom_components/jebao_aqua/switch.py:78,81 writes True/False and reads `bool(val)`. SRC/Elwinmage__ha-aquamedic-component/custom_components/aquamedic/coordinator.py:33 says "The cloud answers booleans as 0/1 or true/false".
- The app sends `Integer` 1/0 on a few bool attributes: `jump_btn` (E8ManualFragment.java:510, GosMJ2ManualFragment.java:550), `BK1` (E8:3270-3290, MJ2:3574), `identification` (DF:3064), Gyre `Factory_Settings` (SystemSettingFragment, case doRight). In Open API JSON send `true`/`false`. SEEN.

**enum**
- Write the name: DOC ax003d_openapi.txt:901 ("set enum data points to the enum's string"). CLIENT: SRC/ttsgit__fujitsu_fgcair/custom_components/fgcair/const.py:20-25 and gizwits_api.py:289-293.
- Write the index: CLIENT jebao select.py:125-136 and aquamedic select.py:~211-218. The Android daemon also accepts index, numeric string or name (lines 31787-31789 of the `strings` output of lib/arm64-v8a/libGizWifiDaemon.so, strings only). No document promises the index for the Open API.
- Read the name: DOC openapi_en.txt:1799 (`"mode": "制冷"`). CLIENT jebao select.py:153-154: "the LAN protocol reports enums as integer indexes; the cloud API reports the native enum value string. Accept either."
- A tolerant reader to copy the idea from: jebao select_mapping.py:80-99.
- `MODE` values, same on both keys, SEEN LIVE us-5dc78a56…, us-53a6a71b… (id 10):

| Index | Name | Meaning in the schema |
|---|---|---|
| 0 | manual | manual |
| 1 | auto | auto |
| 2 | shutDown | power off |
| 3 | photograph | photo mode |
| 4 | clouds | cloud mode |
| 5 | night | night view |
| 6 | boot | power on |
| 7, 8, 9 | bk1, bk2, bk3 | spare |

**numbers, ratio and addition**
- DOC: the example answer has `"room_temp": -10` (openapi_en.txt:1795-1810). Gizwits numbers are unsigned on the wire, so a negative value means addition was applied. That last step is GUESS but strong.
- DOC: ratio is called "Resolution k" and addition "Increment" (openapi_en.txt:1915-1970). No page states `y = k·x + m` in words.
- CLIENT: SRC/HaloWww__FGCAIR/tools/fgcair_cli.py:226-231 and ttsgit gizwits_api.py:287 write degrees as real values, while the same device's wire byte is twice that (ttsgit gizwits_api.py:459). Both use a vendor-hosted Gizwits cloud, not the public one.
- SDK: applies them too. The app prints `data_Temp_051 + "℃"` unchanged (B/ControlModule/TgModule/GosSleeveBarrelControlActivity.java:483). SEEN.
- Attributes where it matters, SEEN LIVE:

| Product | Attribute | Raw | Open API value |
|---|---|---|---|
| Tg | `Temp_051`, `Temp_052`, `Temp_High_Alert_05`, `Temp_Low_Alert_05` | uint8, ratio 0.5, 0-200 | 0-100 °C in 0.5 steps |
| C20 | `Temperature1`, `Temperature2` | uint16, ratio 0.5, 0-510 | 0-255 °C in 0.5 steps |
| C20 | `Calibration1`, `Calibration2` | uint8, ratio 0.5, addition -10 | -10 to +10 °C in 0.5 steps |

All other numbers have ratio 1 and addition 0, so raw equals real.

**binary**
- Hex by default; `"binary_coding"` may be set to `base64`. Pad to the defined length: `1234567` becomes `1234567000`. DOC openapi_en.txt:2460-2484. The older text says the same: "send as much data as the defined length" (ax003d_openapi.txt:903-905).
- Letter case on write: the docs show digits only. CLIENT lower case works: SRC/lsl9119__ha-zhongguang-gizwits/custom_components/zhongguang_gizwits/coordinator.py:582. The app's own unused Open API builder writes upper case (GBA:564-630 with B/utils/DataDecodeUtil.java:14,43-55). Either should do.
- Reads: hex, either case (aquamedic coordinator.py:33-35). The full length comes back: zhongguang decodes a whole block, changes bytes and writes it back (coordinator.py:555-582). One client met base64 on some firmware (jebao sensor.py:27-46). No document states the read format, so check the length after decoding.
- Too short on write: DOC says no. The app itself sends short arrays through the SDK for the password (length + 1 bytes for a 17-byte attribute, B/view/dialog/SetDevicePasswordDialog.java onClick) and 4-byte reads such as `Countdown_Feed`. So do not copy the app's array length. Take the length from the schema.
- Websocket differs: binary is a byte array there, `[23,2,3]`. DOC ws_en.txt.

Binary lengths, SEEN LIVE:

| Product | Lengths in bytes |
|---|---|
| L165, both keys | auto 255, display 6, quick_display 7, time 6, other 255, serial_number 12, password 17 |
| L260/L290 and E8 | channel_all 3, auto 266, energy_saving 10, time 7, photo_lighting 8, display 8, quick_display 3, RGB 37, moon 7, serial_number 10, FW_Version 8, Temperature 2, BK7 50, BK8 50, BK9 100 |
| Tg | Serial_Number 12, Password 17, Time 7, Level_Main_Pump 2, Maunal_Skimmer 2, Auto_Skimmer 50, Maunal_Wave_Pump 19, Auto_Wave_Pump 254, Display_Wave_Pump 19, Manual_Feed 21, Countdown_Feed 4, Countdown_Water_Exchange 4, bak11-12 10, bak13-14 50, bak15 100 |
| C20 | Serial_Number 12, Time 7, Time_On_Mode, Time_Off_Mode, Time_On_Lamp, Time_Off_Lamp 2 each, Auto_Lamp 4, Current_heater, Current_Pump, Current_Thermosta 2 each, Bak21-22 10, Bak23 25, Bak24-26 50 |
| Gyre | Serial_Number 12, Time 7, Manual 62, Auto 781, Countdown_Feed 3, Backup 4, Current_A, Current_B 2 each, Bak21 5, Bak22-23 10, Bak24 25, Bak25-26 50 |

`Maunal_` is the vendor's spelling. Keep it.

**alerts**
- Same flat object, `0`/`1`: DOC openapi_en.txt:1795-1810 (`"alert_full": 0`, `"fault_roomtemp": 0`).
- L165 `temperature` is an over-temperature **alert**, not a temperature. SEEN LIVE.

## 1.3 The control call

- Several attributes in one `attrs` object are allowed. DOC ax003d_openapi.txt:930-945 (`temp` and `humi` together). The SDK does the same (SDK:1699-1715), and the app sends up to 18 at once when it copies one E8 to another (GBA:526-545). SEEN.
- One caution, GUESS: this shows the cloud accepts one call. It does not prove the device applies all attributes at the same moment.
- Only writable data points may be sent. DOC ax003d_openapi.txt:899.
- `raw` sends the device's own frame as a list of decimal bytes, or hex/base64 with `binary_coding`. DOC openapi_en.txt:2460-2475. Not needed: `attrs` covers everything the app writes, and `raw` would need a codec per product.
- Success is HTTP 200 with an empty body. DOC gh_UseOpenAPI.txt:153. It means "sent", not "device did it". Read the value back.
- Never use `/latest` right after a write as proof. It lags some seconds, and aquamedic keeps the written value for 20 s (coordinator.py:21-25).
- `/latest` holds values from the last 24 hours only. DOC openapi_en.txt:1754. A device that was offline longer can return an empty `attr`.

## 1.4 Error codes

DOC openapi_en.txt:5965-6170; HTTP status from ax003d_openapi.txt:1186-1237.

| Code | HTTP | Meaning | What HA should do |
|---|---|---|---|
| 9004, 9005, 9006 | 400 or 401 | token invalid, user not found, token expired | log in once under a lock, repeat the call once, then ask for new credentials |
| 9014 | 404 | device not found | error |
| 9015 | 400 | bad form | error |
| 9017 | 401 | device not bound to this account | error |
| 9020 | 400 | wrong user or password | reauth |
| 9021, 9024 | | send failed | error, no blind repeat |
| **9025** | 400 | **attribute or value invalid** | error, show the attribute name |
| 9029 | | no data | treat as no data yet |
| **9041** | 429 | **too many requests** | wait, then continue |
| **9042** | 400 | **device offline** | error, mark offline |

CLIENT: zhongguang const.py:28-29 found 9004 with HTTP 400 and treats 9004, 9005 and 9006 as "log in again" (coordinator.py:154-176, 299-345).

## 1.5 Rate limits

Not published for the Open API. I found only the code 9041. Related facts:
- The *Enterprise* API allows 3600 calls per hour. DOC gh_en-us_cloud_enterprise_api.txt:228. That is a different API.
- One client spaces writes 0.25 s apart per device (SRC/Detoil__KeloFred/keloray-control/README.md:200-204). CLIENT.
- Another found that login is limited (SRC/cdpuk__ha-bestway api.py:118-121). Do not log in per call. CLIENT.
- A device should report at most 6 times a second. DOC gh_GAgent.txt:~120-141.

Advice: one write at a time per device, merge changes made within about 0.3 s into one call, do not send live slider steps.

## 1.6 Translating app code to JSON

SEEN SDK:1694-1751 (write), 853-1009 (callback).

- Every map entry goes into one `data` object. `byte[]` becomes base64 for the native daemon; everything else is passed on unchanged.
- In the callback, a string with a dot becomes `Double` and another string becomes `Long` (SDK:897-905); binary becomes `byte[]` (906-922); an enum becomes its `Integer` index (924-938); alerts and faults are separate maps (953-1004).

| App code | Open API body |
|---|---|
| `sendCommand(dev, {"MODE"}, sn, 1)` | `{"attrs": {"MODE": "auto"}}` |
| `sendCommand(dev, {"mode"}, sn, 1)` (L165) | `{"attrs": {"mode": 1}}` |
| `sendCommand({"angle_sensor"}, sn, true)` | `{"attrs": {"angle_sensor": true}}` |
| `sendCommand(dev, {"BK1"}, sn, 1)` | `{"attrs": {"BK1": true}}` |
| `sendCommand(dev, "Time", 20, new byte[]{0,26,12,22,14,30,0})` | `{"attrs": {"Time": "001a0c160e1e00"}}` |
| channel_1 to channel_6 as six `Integer` | one `attrs` object with six numbers |

The `sn` number is only an app-side tag. It is not sent as a value.

The app has its own unused Open API builder, `sendHttpCommand` (GBA:564-630). It confirms the shape: ints as numbers, binary as hex, several attributes in one `attrs`. For device control it is dead code; its only live relative is CodeActivity.java:119. SEEN.

---

# Part 2. Transport

## 2.1 LAN

- The Java SDK is a thin layer over a native daemon. The daemon does discovery, LAN sessions, MQTT and REST. Its strings hold MQTT topics `app2dev/…` and `dev2app/…` and many REST paths, but **no `/app/control`**. So the app controls over LAN or MQTT, never through the Open API call HA uses. SEEN in the `strings` output of lib/arm64-v8a/libGizWifiDaemon.so; behaviour GUESS.
- The SDK treats every product as LAN-capable. Each control screen asks `isLAN()` and uses it only to choose a 10 s or 20 s wait (E8:3871, MJ2:4024, GYRE:1881, 1903, TG:1943, L165:1740, C20:915). SEEN. Whether each device's firmware really answers on the LAN is not known.
- One feature is LAN-only: L165 hardware info (L165:1739-1746). SEEN.
- LAN or cloud is decided by a UDP broadcast that the device sends each second. DOC gh_AppDevFAQ.txt:132-133.

HA's LAN client compared:

| Point | HA/api.py | For other products |
|---|---|---|
| Port 12416, frame header, handshake, heartbeat | HA/const.py:91-107, api.py:319 | the same protocol. GUESS |
| Attribute flags | fixed 6 bytes, HA/const.py:110 | one bit per attribute, rounded up to bytes: 3, 5, 8 or 12 bytes for 17, 39, 63 or 90 attributes |
| Names, types, lengths | Gyre tables, HA/const.py:130-144 | wrong for all others |
| Mode write | one uint8, api.py:183-185 | no enum, scaling or binary write |
| Discovery | none, the user types the IP | app uses UDP |

A general codec could be built from `id`, `position` and `uint_spec` in the live schemas. It would be new, untested code on real hardware. Not needed to match the app. Do it later, if at all.

## 2.2 Websocket push

DOC ws_en.txt. An alternative to the 30 second poll:

- Address `wss://<host>:<wss_port>/ws/app/v1`. Take `host` and `wss_port` from `/app/bindings` (openapi_en.txt:2110-2230).
- `login_req` with app id, uid, token, `p0_type: "attrs_v4"`, `heartbeat_interval` up to 180, `auto_subscribe`.
- `subscribe_req` with the device ids.
- Then `s2c_noti` brings changed values, `s2c_online_status` brings online/offline, `s2c_binding_changed` brings added or removed devices.
- `c2s_read` asks a device for fresh values. This is the nearest match to the app's `getDeviceStatus`. The REST `/latest` only returns what the cloud already has.
- Enums are names, bools true/false, **binary is a byte array**, not hex.

The Android app does not use this API for these products: the daemon's websocket strings are for NB devices only. GUESS from strings.

Advice: keep REST for writes and as fallback. Websocket is worth adding for quick updates and a true online status, but no control depends on it. Do it after the controls work.

Reading fresh values without websocket is a real gap: REST has no "ask the device now" call. HA sees what the device last reported. For schedules and other blocks changed on the device itself the cloud copy should be current, because devices report changes. GUESS.

## 2.3 Region

- The user picks the region. SEEN B/SelectServerModule/SelectServerActivity.java:88-100: position 0 = US, 1 = EU, 2 = China, 3 = "Direct connect" without an account.
- On first install the app picks China for language zh_CN and **US for everyone else** (B/GosApplication.java:308-317). There is no automatic country choice. SEEN.
- Changing the region logs the user out (SelectServerActivity.java:152-222). Accounts are per region.
- HA has the same three hosts (HA/cloud.py:19-23) but its default is `eu` (HA/const.py:36). A European who never touched the setting has a US account, and HA's default then says "login failed". HA should try the default US first, or try all three and keep the one that has the devices.
- `8807278a…` has no data points on the EU server: LIVE eu-8807278a… is error 10010 "Datapoints not defined". That lamp can work through US and China only. SEEN.

## 2.4 HA's cloud.py compared

| Topic | App / API | HA |
|---|---|---|
| Token | 7 days, `expire_at` is a date | never renewed, 4.1 |
| Expired token | log in again | no retry |
| Attributes per call | many | one, HA/cloud.py:238 |
| Values | push plus on-demand read | poll `/latest` every 30 s |
| Online status | shown per device | ignored |
| Devices | all on the account | the first known one |
| Groups | client side, one call per device | HA scenes, areas and groups do this |

---

# Part 3. Everything outside the device screens

"HA has it" = Home Assistant or its companion app does this already. "Add" = the integration should add it. "No" = makes no sense in HA.

## 3.1 What the app does by itself. HA must copy the clock part

No wake command exists. SEEN: the app subscribes, waits until the device is "Controlled" (10 s LAN, 20 s cloud), asks for all values, and sets the clock.

The clock is the phone's **local** time (`Calendar.getInstance()`).

| Product | Attribute | Bytes | When | Where |
|---|---|---|---|---|
| L165 | `time` | YY MM DD hh mm ss (6, no flag) | once per screen, after reading `time` | L165:2150-2155, 2436-2480 |
| L260/L290 | `time` | **01** YY MM DD hh mm ss | once per screen, after reading `time` | MJ2:4052-4058, 5048-5115 |
| E8 | `time` | **01** YY MM DD hh mm ss | each time the screen opens or resumes, after the first full report, no question asked | E8:4410-4412, 5548, 6498-6503 |
| Tg | `Time` | **00** YY MM DD hh mm ss | each time the screen opens, right after asking for values | TG:1939-1940, 1991-1994 |
| C20 | `Time` | **00** YY MM DD hh mm ss | when the device becomes reachable, and after the first data | C20:838-840, 952, 958-961 |
| Gyre | `Time` | **00** YY MM DD hh mm ss | *before* asking for values; it waits for the echo | GYRE:1010-1035, 2053-2076 |

Mind the first byte. For E8 and L260/L290, 1 = set and 0 = read. For Tg it is the opposite: 0 = set and 1 = read. Both are stated in the live schemas (`time` id 27, Tg `Time` id 48). For C20 and Gyre the schema does not explain it; the app writes 0.

L165 and L260/L290 differ from the rest (L165:2465-2475, MJ2:5086-5105):
- one hour or more wrong: the app asks the user first;
- otherwise it sets the clock if "Automatic time synchronization" is on, which is the default;
- L260/L290 only: a clock that is clearly invalid (year 2000, 0:0:0, more than a year off) is set without asking.

**Add**: set the clock when the entry loads, when the device comes back online, once a day, and after a daylight-saving change. Use HA's local time. Plus one option to turn it off, matching the app's setting, and a "Sync clock" button. Do not send it with every poll.

Risk to state in the code: this is a write the user did not press. The app does the same, so the device expects it.

## 3.2 Home and devices

Live home screen: B/DeviceModule/NewMainActivity/RenewMainActivity.java, tabs "The front page", "Profile", "My" (:719-723). The older `GosMainActivity` is reached only at the end of Pico 2 Wi-Fi setup (ConfigModule/C20ConfigModule/GosC20AirlinkChooseDeviceWorkWiFiActivity.java:310, GosC20AirlinkConfigCountdownActivity.java:118).

| Feature, English label | Where | Does | Verdict |
|---|---|---|---|
| Device list | DF:471-544 | all bound devices; tap opens the product's screen | **Add**: let the user choose among all devices of the account |
| Online/offline dot | DF, SDK:761-797 | net status | **Add**: `is_online` from bindings, used for `available` |
| "Create an aquarium", "Aquarium management" | RenewMainActivity.java:1282-1290, ManageRoomActivity, AddRoomActivity, RoomInfoActivity | named rooms, saved in the account profile (`PUT /app/users`, fields `remark`, `address`; DF:~2749-2767) | HA has it (areas) |
| Move device | RenewMainActivity.java:1963-2021 | moves between rooms | HA has it (areas) |
| Group devices (hint621 "After being grouped, the settings of the selected device(s) have changed…") | E8:1207, MJ2:1145 | copies one lamp's settings to the others, then sends every command to each lamp | HA has groups and scenes. Optional later: "copy settings from" action |
| Older server groups | GroupsModule/DeviceGroupsActivity, SetDeviceGroupsActivity | `/app/group` REST | No. Old home only |
| Lights attached to a Tg tank | ControlSettingsModule/AddKingLightActivity.java:955-971, TG:1087, 1916-1921 | uses a server group | HA has it (add the lamp as its own device) |
| Find device | DF:3064 | writes `identification` = 1, lamp blinks | **Add**: identify button for L260/L290 and E8. Only their home cards have the find icon (`e8_find_iv`, `mj2_find_iv`; B/DeviceModule/NewMainActivity/RenewFragment/adapter/RoomDelAdapter.java:1562, 1921, 2458-2466). L165 has the attribute too, but the app writes it only while a new device is being set up, so no button there |
| Rename, "Set device alias", "Rename device" | DF:3259, L165:1787, MJ2:3721, E8:5068, GYRE:1991, C20 SettingsListActivity.java:271, Tg SleeveBarrelSettingsActivity.java:329 | `setCustomInfo("", alias)` | HA has it (rename in HA). Keep reading `dev_alias` as the first name |
| Delete device ("Are you sure to delete the device?") | DF:1862, 2209, 2410, 4283, C20 SettingsListActivity.java:169 | unbinds from the account | No. Removing the HA entry must not unbind |
| Add device | ConfigModule/* (about 25 screens) | Wi-Fi or Bluetooth setup of a new device | No. It needs a phone next to the device, once |
| "Direct connect" mode, ApDevicesFragment | SelectServerActivity.java:101-117 | controls a device over its own Wi-Fi without account | No. HA is on the home network |
| Activation / warranty | DF:365-437, 3676-3700, ActivationDeviceActivity.java:855-1034 | sends purchase data to a vendor server; no device value written | No. Not a control. HA must not contact that server |
| China-only device notice | DF:1808, 2049, 2485 | app blocks some devices by language | No |

## 3.3 Presets ("Profile" tab)

RecordModule/*. SEEN.

- "Save setting", "Load setting", "Profile management", "Share". Save and Share BOTH upload the values to Maxspect's server over plain http (`…/share/auth/save.do`, B/GosApplication.java:235; E8ManualFragment.java:478-488; E8AutoFragment.java:1125). The phone keeps only a picture with a QR code that holds `type;edition;id` (utils/GsonUtil.java, keys such as `E8_Auto_Data`; RecordSaveActivity.java:152-155, 222-236).
- Load fetches the values by that id (B/GosApplication.java:74; RecordLoadActivity.java:283, 454). HA must not contact that server.
- Loading writes the normal attributes. There is no "preset" attribute.

Verdict: HA has it (scenes) for simple values. For schedules, **add** actions that read and write a whole schedule as data. Then a script or scene can load a preset. QR sharing through the vendor's server: No.

## 3.4 Schedules on the server

None. No use of the SDK's scheduler, group or scene classes in the app package. SEEN. All schedules live in the device (`auto`, `Auto`, `Auto_*`). So HA needs no scheduler API and must keep the device's clock right.

## 3.5 Alarms and notifications

- Push goes through JPush (B/PushModule/JPushReceiver.java:60-330; GosPushManager.java:112, 163). Phone only.
- The alarm texts are "Low Water Level Alarm", "Collection Cup Overflow Alarm", "High Temperature Alarm", "Low Temperature Alarm" (B/view/dialog/AlarmDialogFragment.java).
- Alarms are muted during a water change (JPushReceiver `handleSystemModeMessage`).
- There is **no alarm history**. The message screens hold sharing invitations only, and no live screen opens them (MessageCenterFragment.java:69, 85).

**Add**: one `problem` binary sensor per alert attribute. HA's own notifications and history do the rest.

| Product | Alert attributes. SEEN LIVE |
|---|---|
| L165 | `temperature` (over-temperature) |
| L260/L290, E8 | `Temp_alarm` |
| Tg | `Push_Main_Pump`, `Push_Skimmer`, `Push_A_Wave_Pump`, `Push_B_Wave_Pump`, `Push_Alert_01` (skimmer level probe), `Push_Alert_02` (sump level probe), `Push_High_051`, `Push_Low_051`, `Push_High_052`, `Push_Low_052`, `Push_Temp_Error_05`, `Push_Alert_Water_Exchange`. `bak1`-`bak4` are spare |
| C20 | `Push_Thermosta`, `Push_Low_Temperature`, `Push_High_Temperature`, `Push_Error_Pump`, `Push_Error_Thermosta`, `Push_Error_Temperature`, and `Push1_` versions of the last five. `Bak6`-`Bak10` are spare |
| Gyre | already in HA |

A bundled automation blueprint is not needed.

## 3.6 Device info, firmware

| Product | Firmware | Serial | Where |
|---|---|---|---|
| L260/L290, E8 | `FW_Version`, 8 ASCII bytes, e.g. "E8S00001" | `serial_number`, 10 ASCII bytes | E8:4187-4215, MJ2:4654-4680 |
| Tg | `bak6`, dot after the first digit: 11 = "1.1" | `Serial_Number`, 12 ASCII bytes | SleeveBarrelSettingsActivity.java:228-245 |
| C20 | `Version_Firmware`, same rule | `Serial_Number`, 12 | C20Module/ControlSettingsModule/DeviceInfoActivity.java:~107-140 |
| Gyre | `Version_Firmware`, same rule | `Serial_Number`, 12 | GYRE:1088-1104 |
| L165 | only through the LAN hardware query | `serial_number`, 12 | L165:2120-2135 |

**Add**: `sw_version`, `serial_number` and the MAC (from `/app/bindings`) in the device page for every product. Today HA fills the serial only from `Serial_Number`, so the lights show none (HA/entity.py:42), and MAC and version only from typed options (entity.py:45-49). L165's IP and Wi-Fi version: No, the cloud does not offer them as attributes.

The serial prefix tells the exact model. SEEN LIVE descriptions: `E8_F1` 150 freshwater, `E8_F2` 230 freshwater, `E8_M1` 150 marine, `E8_M2` 230 marine; `MJ_F9` L290 freshwater, `MJ_F6` L260 freshwater, `MJ_M9` L290 marine, `MJ_M6` L260 marine.

Firmware update:
- C20 "Automatic Upgrades" (DeviceInfoActivity.java:~56-90) writes `Upgrade_License`, **inverted**: false = on. Hidden for hardware "HXS-A1". **Add** as a config switch. Gyre has the same attribute; the app shows no switch for it.
- L165 update screens exist but cannot be opened: `checkDeviceUpdate` is called only from its own failure callback (L165:205-255, UpgradeProcessActivity.java:91). No.
- There is no update check for the other products. An HA `update` entity has nothing to show. No.

## 3.7 Device menus shared by several products

| Label | Product | Attribute | Verdict |
|---|---|---|---|
| "Get device hardware info" | all | see 3.6 | Add to device info |
| "Flip Up Turn Off" | E8 | `angle_sensor` bool (E8:3225) | Add switch |
| "Mood Light Auto Turn Off" | E8, hidden when `product` is 2 or 3 (E8:2578-2583) | `RGB_btn` bool (E8:3318, 3341) | Add switch |
| "Key sound" | E8, L260/L290 | `BK1` bool (E8:3270-3290, MJ2:1556) | Add switch |
| "Fan Speed Setting" | E8 | `BK9`, 100 bytes, byte 1 = level (E8:3100-3180) | Add, needs read-modify-write |
| "Function tips", "Turn on Useful tips when app startup" | E8, L260/L290, Gyre | phone setting only (E8:3229-3247) | No |
| "Model settings" | Gyre | `Model_A`, `Model_B` | See [gyre.md](gyre.md) |
| "Reset the cleaning reminder" | Gyre | `Wash` = 90 | See [gyre.md](gyre.md) |
| "Reset the device" | Gyre | `Factory_Settings` = 1, device restarts | See [gyre.md](gyre.md). If added, a config button that is disabled by default |
| "Username" | Gyre | phone only | No |

`Reboot` (Gyre, C20), Tg `Restore` and C20 `Factory_Settings` exist in the schemas, but the app only reads them. No code writes them. SEEN (grep over B). Matching the app does not need them. Leave factory resets out: they erase the user's schedules and nobody has seen what they do.

## 3.8 Password lock

L165 `password` and Tg `Password`: one length byte plus up to 16 characters.

- The "set password" dialog is created in L165:868 and SleeveBarrelSettingsActivity.java:104, but nothing ever shows it. The "enter password" dialog is shown only in the old home, the old group screens and AddKingLightActivity.java:897. SEEN.
- The check happens in the app only. The device and the cloud do not enforce it (VerifyDevicePasswordDialog.java onClick compares with the value read from the device).

Verdict: No. It would protect nothing in HA. The value is a readable password, so **never** put `password`/`Password` in an entity, attribute, diagnostics file or log. HA's debug line prints all attributes today (HA/coordinator.py:263-266, cloud.py:291-294), including this one.

## 3.9 "My" tab and account

| Label | Where | Verdict |
|---|---|---|
| Automatic time synchronization | B/DeviceModule/GosSettiingsFragment.java:106-117 | Add, see 3.1 |
| User Management: change password, log out, delete account | B/UserModule/GosUserManager.java:146 | No. Account care belongs in the app |
| Register, forgot password, Google/Facebook login | UserModule/* | No. HA needs an e-mail or phone login with password. Say in the docs that social logins do not work |
| Select server | SelectServerActivity.java | Add: a better default or try all regions, 2.3 |
| Light/Dark mode, Select language | ColorModeActivity, languageSettingModule | HA has it |
| About | SettingsModule/GosAboutActivity.java:30-75 | No, app version only |
| Authorization code (label not translated) | CodeModule/CodeActivity.java:119 | No. Web login code for the vendor's site |
| Agreement, splash, first use, help texts | CommonModule/ProtocolActivity, SplashActivity, FirstUseActivity, HintActivity | No |
| Share a device by account or QR code | sharingdevice/*, QRcode/activity/GenerateQrCodesActivity | HA has it (HA users). Only the old home opens these screens: GosDeviceListAdapter.java:247, GosDeviceListFragment.java:248 |

Temperature unit: the C20 "Temperature Unit Setting" only changes the display in the app. HA has it (unit per user or entity).

## 3.10 What the integration should add, in order

1. Fix the blocking bugs: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.24.
2. Client: `async_set_attrs(dict)`, `error_code` check, one login retry, then a reauth request (4.25), network errors turned into the integration's own error.
3. One place that knows each attribute's type, length, ratio and enum list. Reads and writes go through it.
4. Clock sync for the five non-Gyre products and, if [gyre.md](gyre.md) agrees, the Gyre.
5. Device picker, `is_online`, region help.
6. Problem binary sensors for all alerts.
7. Firmware, serial and MAC in device info.
8. Identify button on L260/L290 and E8; C20 automatic upgrade switch; the menu switches in 3.7.
9. Schedule read and write actions, which also replace presets.
10. Later: websocket push, "copy settings" action, LAN for other products.

---

# Part 4. HA integration audit

I ran the marked cases (RUN) in a copy of the repo with a fake HTTP session, on Python 3.12 with Home Assistant 2024.12.5. The repo was not changed. The fake answers follow the documentation, not a capture from a real account.

The test file of these runs is not in this project. Each case below gives its input and its result.

## Blocks or breaks non-Gyre devices

**4.1 The login token is never renewed.** HA/cloud.py:152 adds `expire_at` to the current time, but `expire_at` is already a date (DOC openapi_en.txt:285-302, 425).
Input: `{"token":"t","expire_at":<now + 7 days>}`. Result: renewal due in 57 years. After the token dies, every poll fails with HTTP 400 / 9006, and no second login happens. RUN. Nothing handles 9004/9005/9006 (cloud.py:178-182, 254-261, 284-288), and `_cloud_ready` stays true (coordinator.py:169, 175). Only a reload helps.

**4.2 `int()` on an enum name.** HA/coordinator.py:270-271.
Input: product 5dc78a56… or 53a6a71b…, `{"attr":{"MODE":"manual","channel_1":50}}`. Result: `ValueError: invalid literal for int()`, setup state SETUP_ERROR, no entities. RUN. If the server ever sends an index it works, which may be why the tests pass.

**4.3 Cloud errors at setup are fatal when the LAN port answers.** HA/coordinator.py:433 calls the cloud without turning `GizwitsCloudError` into `UpdateFailed`. HA/__init__.py:107-111 catches only `UpdateFailed`. The wrapper exists only on the "LAN down" path (coordinator.py:287-293).
Inputs: `{"attr":{}}` (device offline over 24 h), HTTP 500, or no internet. Result each time: SETUP_ERROR, and HA does **not** retry. RUN. During normal running the same errors are logged as "Unexpected error fetching maxspect data" with a stack trace.

**4.4 Tg power does nothing.** HA/const.py:75 uses `Switch_All`. No live schema has it (all three regions, SEEN); only the old bundled one does. The app uses `Mode_Run`: 1 = off (TG:932), 0 = normal (TG:1230).
Input: `{"attr":{"Mode_Run":0}}`. Result: the switch shows "off" for a running tank, and turning it off sends `{"attrs":{"Switch_All":0}}`. RUN. The server should answer 9025. GUESS.
`Mode_Run` values: 0 normal, 1 off, 2 water change, 3 feeding, 4 scene.

**4.5 Temperatures are halved.** HA/sensor.py:326 does `round(int(val) / 2.0, 1)` for Tg `Temp_051`/`Temp_052` and C20 `Temperature1`/`Temperature2`.
Inputs: 25 → 12.5, 25.5 → 12.5, 26 → 13.0. RUN. The Open API already returns degrees (1.2). `int()` also drops the half degree. The fix is `float(val)`. Existing tests probably expect the halved value. If anyone has a real answer from `/latest`, check it before changing; this is the one claim here where a real capture would settle it.

**4.6 The second L165 key is a Gyre.** `8807278a…` is missing in HA/const.py:28-35, 50-57, 59-66, and an unknown key falls back to Gyre (coordinator.py:118, sensor.py:100-101, config_flow.py:256-258).
Input: `{"attr":{"mode":1,"channel_1":50}}`. Result: "Cloud fallback did not return a valid operating mode", SETUP_RETRY for ever. RUN. If the LAN port answers, its frames are decoded with the Gyre layout. An unknown key should be refused, not guessed.

**4.7 Only the first device.** HA/cloud.py:198-207 returns the first known device.
Input: bindings with an L260 "left" and a tank "B". Result: always "left". RUN. A second entry with the tank's IP again gets "left". Nothing compares the typed IP with the device. HA/config_flow.py:208-239 stores the pair, and the unique id is `host:port` (:224), so the same lamp can be added twice. `/app/bindings` returns pages (`limit`, `skip`; DOC openapi_en.txt:1352); HA reads the first page only.

**4.8 Any other brand's device is accepted.** HA/cloud.py:211-223 falls back to the first bound device.
Input: one device with an unknown product key. Result: accepted, then treated as a Gyre. RUN.

**4.9 One attribute per call.** HA/cloud.py:238-247. Six channels need six calls. Between calls a poll can show a mix.

**4.10 Success is not checked.** HA/cloud.py:252-265 and 283-289 ignore `error_code` in an HTTP 200 answer, although login checks it (:133-143) because "Gizwits sometimes returns HTTP 200 with an error_code".
Input: 200 with `{"error_code":9025}`. Result: treated as success. RUN.

**4.11 Network errors escape.** `aiohttp.ClientError` and `TimeoutError` are never turned into `GizwitsCloudError` (cloud.py:116, 177, 252, 283). RUN. `GizwitsCloudError` is a plain `Exception` (cloud.py:29), not `HomeAssistantError`, so a failed button press shows a generic error. No timeout is set.

**4.12 LAN is required for cloud-only devices.** HA/config_flow.py:174-178 refuses setup if port 12416 does not answer, though non-Gyre devices take nothing from the LAN. HA/coordinator.py:282 still opens the connection. Every pushed frame is decoded with Gyre tables and written into the shared state (api.py:472-515, 517-593) *before* coordinator.py:121-127 ignores it.
Input: a frame whose length happens to fit the Gyre tables. Result: false `Mode`, `Time` or `Bak24` values in `generic_attrs`. GUESS, not run.

## Wrong or confusing, but does not block

**4.13 A stale poll undoes the switch.** HA/coordinator.py:416-420 updates at once for non-Gyre, with no waiting time (the Gyre has 8 s, :56).
Input: turn off, then a poll that still has the old value. Result: off → on. RUN. Keep the written value about 20 s or until the cloud confirms it.

**4.14 Turning a light on always means manual.** HA/const.py:71-73: "on" = 0.
Input: L165 in `mode` 1, turn off, turn on. Result: writes 3 then 0; the schedule no longer runs. RUN. Remember the mode before "off" and restore it. For E8 and L260/L290 the enum also has 6 `boot`; [e8.md](e8.md) and [mj2.md](mj2.md) say whether the app sends it. L165 `mode` 3 = off is only a remark in the schema ("for example 3 = off", id 2).

**4.15 The mode names.** HA/const.py:80 maps `{0: Manual, 1: Auto, 2: Off, 3: Interaction}` for both 5dc78a56… and 53a6a71b… (sensor.py:131). Sharing one map is right, because the two live schemas are the same. The content is wrong: 3 is photo mode, and 4, 5, 6 are missing.
Input: `{"attr":{"MODE":4}}`. Result: `Unknown (4)`. RUN.

**4.16 Two empty channels on L260/L290.** HA/const.py:86 creates 8. The schema has 8, but the app uses six: `channel_1`, 2, 3, 5, 7 and 8 (B/ControlModule/Mj2Module/FragmentModule/GosMJ2ManualFragment.java:858). `channel_4` and `channel_6` are the unused ones. Keep the unique ids of the six used channels. SEEN.

**4.17 Offline looks online.** `is_online` and `updated_at` are never used. An offline device keeps its last values for up to 24 h.

**4.18 `Tg` has no mode.** `state.mode` is never set for it, because `Switch_All` never arrives.

**4.19 `is_on` starts as false** (HA/api.py:75). Until the attribute arrives a switch says "off" instead of "unknown" (HA/switch.py:93-97).

**4.20 Debug log holds private data.** cloud.py:188-196 logs the account name and device ids. cloud.py:291-294 and coordinator.py:263-266 log every attribute, including `password`.

**4.21 Default region `eu`** (HA/const.py:36), while the app's default is US. See 2.3.

**4.22 Old files.** HA/models/*.json are not read by any code (grep: no use), although DEV.md:122 says `__init__.py` loads them. The Tg file is out of date. Do not build on them; use the live schemas.

**4.23 Missing platforms.** HA/__init__.py:21 loads switch, sensor, button, binary_sensor. New controls need `number`, `select`, `time` or `light`. HA/button.py:19 and binary_sensor.py:13 stop at anything that is not a Gyre.

## What new controls need from the shared code

- A lock per device around read, change, write. `_control_lock` exists but only the Gyre mode uses it (coordinator.py:183).
- For every binary block: refuse to write before a valid value of the right length has been read. zhongguang does this (coordinator.py:555-582).
- After a write, hold the value, then confirm.
- Range checks before sending. The server answers 9025, but only for what the schema forbids.

Checked and fine: `Level_Pump` and `Level_Skimmer` are in the live C20 schema (ids 47, 48), and `channel_1`… match the light schemas.

**4.24 C20 power is inverted.** HA/const.py:74 sends 0 for on and 1 for off, and const.py:80-82 names 0 "Running". The app does the opposite: at `Mode` 0 it asks "filled with water, it is safe to turn it on now" and writes 1 (C20:286-295); standby writes 0 (C20:322-330); the controls are active only at 1 (C20:615); the device list says "Turned off" at 0 (B/DeviceModule/NewMainActivity/RenewFragment/adapter/RoomDelAdapter.java:717-726). So HA's "off" starts the tank. Send 1 for on and 0 for off, and name 1 "Running". The schema text (id 46) says the reverse, so a real tank must confirm it.

**4.25 No way to enter a new password.** There is no reauth flow. After a password change every poll fails (coordinator.py:287-293) until the user deletes and adds the entry again. Login errors must raise `ConfigEntryAuthFailed`, and the config flow needs `async_step_reauth`.

---

# Part 5. Not known

1. Whether the Open API accepts an enum index for these products. Two public clients rely on it, no document does. Sending the name avoids the question.
2. A real `/latest` answer for Tg, C20, E8, L260/L290. Scaling, hex case, full length and bool form come from documents and other clients.
3. The number of calls allowed before 9041.
4. Whether devices apply several attributes of one call at once.
5. Whether the clock drifts, or is lost at power-off, without the app.
6. Whether non-Gyre firmware answers on LAN port 12416.
7. What `Reboot`, Tg `Restore` and C20 `Factory_Settings` do in practice.
8. The meaning of the first `Time` byte on C20 and Gyre. The schema does not say; the app writes 0.

Not read: HA/icv6_api.py, HA/translations, README.md, most of DEV.md and the existing tests in detail. The native daemon was read as strings only. The app's Wi-Fi and Bluetooth setup screens were listed, not studied.

---

## Corrections from review (they win over the text above)

- **C20 power is inverted in HA (4.24).** HA's "off" starts the tank. This belongs in "Read this first".
- **3.5:** Tg `bak1` is the low-water alarm (firmware 4.7+): a problem sensor. Only `bak2`-`bak4` are spare.
- **3.6:** Tg reports an available update in `bak7`. Read-only sensor, never write it. C20 `Upgrade_License` is firmware too and is not built.
- **3.7:** Tg also has a key tone (`bak5`). For the E8 mood light [e8.md](e8.md) wins: hide it only when `product` is 2 or 3 and the serial's last five characters are above 50000.
- **4.25:** `ConfigEntryAuthFailed` only for a wrong user or password at login (9020, 9005, 9004, HTTP 400/401 with those codes). A server fault, a rate limit (9041) or bad JSON at login stays retryable.
- **4.20:** the account name is also logged at warning level.
- `Countdown_Feed` is 4 bytes and written whole; it is no example of a short block.
- **First write test on a real device:** write only the clock, read it back, and check in the app that no schedule changed.

# One demo rule for l165, mj2 and e8

> **About this file.** How the integration treats a running demo (schedule preview) of the three lights. The facts come from the decompiled Syna-G+ 1.6.7 app (the APK `Syna_G_Cloud_P_com.maxspect.synag.cloud.cn_V_v1.6.7.apk`, decompiled with jadx); see [app/l165.md](app/l165.md), [app/mj2.md](app/mj2.md) and [app/e8.md](app/e8.md).
>
> - **Names:** l165, mj2 and e8 are the modules `l165.py`, `mj2.py` (L260/L290) and `e8.py` in `custom_components/maxspect/devices/`.
> - **Order:** this rule was made after [design.md](design.md) and the reports. It wins over them, also over the corrections from review.
> - **The code of the integration is the truth** where it differs from this file.

The app sends no stop when a single run ends by itself, and the reported byte blocks nothing in the app.
1. **Known to run** means: the lamp reports a loop, or a single run was started from here and its end time (`_preview_until` in l165, `_demo_until` in mj2 and e8; UTC timestamp) has not passed and the lamp does not report "stopped". Only this blocks other writes. A single run started on the phone does not block. A loop needs no end time.
2. **Start while a demo is known to run** (mode Auto): send only the wanted form. Else the plain start first, then the wanted form when it differs.
3. **Power off while a demo is known to run or a loop is reported**: two calls, mode off first (with the end time set to 0), then the stop. Otherwise only mode off. Power off is never refused.
4. **No follow-up stop.** The switch or select shows what the lamp reports.
5. Stop always works and sets the end time to 0.
6. "Turn on" for a lamp that is already on returns its current mode and is never refused, also while a demo runs.

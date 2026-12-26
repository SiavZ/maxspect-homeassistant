# Review rounds

The record of the work is in [README.md](README.md). This file lists the reviews, the findings that were declined, and one dispute.

**Words**

- **Blocker**: a wrong or dangerous write, a crash, lost data, a leak, a lockout, or a pump that works worse than before.
- **Should**: a missing function of the app, or a misleading value that a user would really meet.
- **Nit**: everything else.
- **B/S/N** is the number of blockers, shoulds and nits. "Not recorded" means that no file states it.
- The orchestrator checked the findings in the code and decided on each: accepted, declined, or kept as a limit.

**Who reviewed.** The research rounds, `outside-r7` to `r10`, `pump-b10`, `pump-b11` and all rounds on 2470ad6, d889648, 968833a, 2321688, f69f171, 0e0e595 and 8eb93b5, and `texts-b19` and `texts-b21` to `texts-b23`, were done by reviewers with Opus 5.6, the last three with the reasoning effort xhigh as the owner ordered. The `astra` rounds were done by Astra (gpt-6.3-astra), `astra-r10` to `astra-r14` with medium reasoning effort as the owner ordered. For the other rounds the model is not recorded. The rounds from `c20-b1` to `gyre-b3` were done by fresh Claude reviewers.

**Names.** gyre and pump = Gyre pump, l165 = L165, mj2 = L260/L265/L290, e8 = E8, lights = all three lights, tg = Aquarium system (in `tg-b14` and `tg-b15`: its feeding and the clock), c20 = Aquarium 20, cloud = cloud client and setup, core = the shared layer, rest = everything but the pump, outside = the whole branch, clock = clock sync, docs = documentation, limits and texts = the written limits and the corrected texts, run against the code. A `camp` round is one of several reviews that run at the same time on one commit: `cases` runs a fixed list of hidden cases, `order` compares with the app, `bugs` looks for any fault.

## Rounds with a result

### Reports about the app

These rounds checked the reports in [app/](app/), not code.

| Round | Reviewed | Commit | B/S/N | Outcome |
|---|---|---|---|---|
| l165-a1 | L165 report | none | 2/3/9 | All agreed, report corrected |
| gyre-a1f | Gyre report | none | 0/5/3 | All accepted, report corrected |
| mj2-a1f | L260/L290 report | none | 0/6/3 | All accepted, report corrected |
| e8-a1f | E8 report | none | 2/2/2 | All accepted, report corrected |
| aquarium-a1f | Aquarium report | none | 0/4/1 | All accepted, report corrected |
| platform-a1f | Platform report | none | 1/3/2 | All accepted, report corrected |
| l165-a2f | L165 report | none | 0/3/3 | All accepted, report corrected |
| gyre-a2 | Gyre report | none | 0/5/2 | All accepted, report corrected |
| mj2-a2 | L260/L290 report | none | 0/2/3 | All accepted, report corrected |
| e8-a2 | E8 report | none | 1/2/3 | All accepted, report corrected |
| aquarium-a2 | Aquarium report | none | 0/3/3 | All accepted, report corrected |
| platform-a2 | Platform report | none | 1/3/3 | All accepted, report corrected |
| l165-a3 | L165 report | none | 0/4/2 | All accepted, report corrected |

### Parts of the code, before and after they were joined

| Round | Reviewed | Commit | B/S/N | Outcome |
|---|---|---|---|---|
| c20-b1 | Aquarium 20 | 0f2912f | 0/5/3 | 3 declined, rest accepted |
| l165-b1 | L165 | 2080062 | 0/4/3 | 1 declined, rest accepted |
| tg-b1 | Aquarium system | 42c8746 | 1/5/4 | 3 declined, rest accepted |
| cloud-b1 | Cloud client and setup | c5d7cd9 | 0/4/3 | All accepted |
| mj2-b1 | L260/L290 | 0377a9b | 1/3/5 | 4 declined, rest accepted |
| c20-b2 | Aquarium 20 | 5ddb702 | 0/2/1 | All accepted. One earlier ruling was wrong and was withdrawn |
| gyre-b1 | Gyre pump, first part | 4d20866, a4b9933 | 1/7/3 | Accepted, one in part |
| e8-b1 | E8 | fc06a63 | 0/5/8 | 7 declined, rest accepted |
| l165-b2 | L165 | 5ba8724 | 0/2/2 | All accepted |
| c20-b3 | Aquarium 20 | 9ade367 | 0/0/1 | Accepted (a README line) |
| core-b1 | Shared layer | 88829dc | 1/2/7 | Blocker and shoulds fixed. What happened to each nit is not recorded. The reviewer could not run all tests |
| core-b2 | Shared layer | Not recorded | Not recorded | A message only. Accepted and fixed |
| mj2-b2 | L260/L290 | ef52a47 | 0/0/4 | Accepted findings fixed. Not recorded per finding |
| e8-b2 | E8 | 0678599 | 2/0/1 | Accepted findings fixed. Not recorded per finding |
| tg-b2 | Aquarium system | Not recorded | Not recorded | A message only. Accepted and fixed |
| core-b3 | Shared layer | Not recorded | 4 findings, severity not recorded | A message only. All fixed in ec75768 |
| tg-b3 | Aquarium system | Not recorded | 3 findings, severity not recorded | A message only. 2 fixed in 3931b39, 1 declined |
| lights-b3 | Three lights | Not recorded | 6 findings, severity not recorded | A message only. 5 fixed, 1 declined |
| cloud-b2 | Cloud client and setup | 8117c8a | 0/1/4 | 2 declined and 1 in part, rest fixed in d460d48 |
| core-b4 | Shared layer, Aquarium system | ec75768 | 0/2/2 | 1 declined, rest fixed in 638c9fe and ebedb39 |
| lights-b4 | Three lights | c15befc, 5f98957, 4108d4e | 0/1/4 | The should fixed, 4 nits left as they are |
| gyre-b2 | Gyre pump, both parts | 92393d5 | 2/4/1 | Accepted, one in part |
| gyre-b3 | Gyre pump | 901ea7e | 2/2/1 | All fixed. It also showed that one ruling of gyre-b1 was wrong |

### The whole branch

| Round | Reviewed | Commit | B/S/N | Outcome |
|---|---|---|---|---|
| astra-r1 | Whole branch | 9e3a1c5 | 14/7/2 | All accepted |
| pump-b4 | Gyre pump | bbc3442 | 2/0/5 | 1 declined, rest fixed in 1ed9231 |
| rest-b4 | Everything but the pump | bbc3442 | 0/0/4 | 2 declined, 2 fixed in 1ed9231 |
| camp1-cases | Hidden cases | 1ed9231 | 0/0/0 | Clean |
| camp1-order | Comparison with the app | 1ed9231 | 0/0/1 | Fixed |
| camp1-bugs | Any fault | 1ed9231 | 0/1/3 | 2 declined, 1 solved by a text, 1 fixed |
| pump-b5 | Gyre pump | 1ed9231 | 0/1/4 | 1 declined, rest accepted |
| astra-r2 | Whole branch | 1ed9231 | 10/4/1 | All accepted, some limits kept |
| camp2-cases | Hidden cases | 4f14748 | 0/0/1 | Fixed (a test helper) |
| camp2-bugs | Any fault | 4f14748 | 0/2/2 | All fixed |
| camp2-order | Comparison with the app | 4f14748 | 0/1/1 | All fixed |
| pump-b6 | Gyre pump | 4f14748 | 0/1/5 | All accepted, one case kept as a limit |
| astra-r3 | Whole branch | 4f14748 | 7/3/0 | All accepted, some limits kept |
| camp3-cases | Hidden cases | 60348e7 | 0/0/2 | Both declined |
| camp3-bugs | Any fault | 60348e7 | 0/2/2 | 1 declined, rest fixed |
| camp3-order | Comparison with the app | 60348e7 | 0/0/0 | Clean |
| pump-b7 | Gyre pump | 60348e7 | 0/2/5 | 4 nits declined. The shoulds and the fifth nit fixed |
| astra-r4 | Whole branch | 60348e7 | 7/2/1 | All accepted, one limit kept |
| camp4-cases | Hidden cases | 8032c75 | 0/0/1 | Verdict clean, the one remark declined |
| camp4-bugs | Any fault | 8032c75 | 0/1/2 | 1 declined, rest fixed |
| camp4-order | Comparison with the app | 8032c75 | 0/1/1 | All fixed |
| pump-b8 | Gyre pump | 8032c75 | 0/1/3 | 1 declined, 1 declined in part, rest fixed |
| astra-r5 | Whole branch | 8032c75 | 5/2/1 | All accepted, except a part of one |
| camp5-cases | Hidden cases | 455f501 | 0/0/1 | Declined |
| camp5-bugs | Any fault | 455f501 | 0/0/3 | Verdict clean, small fixes made |
| camp5-order | Comparison with the app | 455f501 | 0/0/1 | Fixed (texts) |
| pump-b9 | Gyre pump | 455f501 | 0/1/2 | 1 declined, rest fixed |
| outside-r7 | Whole branch | 6876e87 | 0/0/0 | Clean |
| pump-b10 | Gyre pump | 6876e87 | 0/1/4 | 2 declined, 1 solved by a text, 2 fixed |
| outside-r8 | Whole branch | d0b4c86 | 0/0/2 | 1 solved by a text, 1 fixed |
| pump-b11 | Gyre pump | d0b4c86 | 0/1/3 | Fixed. For one only the text changed, the refusal stays |
| outside-r9 | Whole branch | 2470ad6 | 0/0/0 | Clean |
| camp6-order | Comparison with the app | 2470ad6 | 0/0/1 | Fixed (region text) |
| camp6-cases-lights | Hidden cases, lights | 2470ad6 | 0/0/1 | Verdict clean, the nit declined |
| camp6-cases-aqua | Hidden cases, aquariums | 2470ad6 | 0/0/1 | Declined |
| camp6-cases-gyre | Hidden cases, Gyre pump | 2470ad6 | 0/0/2 | 1 fixed, 1 declined |
| camp6-bugs-life | Start, reload, stop, long run | 2470ad6 | 0/0/3 | 1 declined and [disputed](#disputed), 2 fixed (developer texts) |
| camp6-bugs-cross | Faults across products | 2470ad6 | 0/1/0 | Fixed (clock sync) |
| pump-b12a | Gyre pump: the cloud client | 2470ad6 | 0/0/1 | Fixed |
| pump-b12b | Gyre pump: newer and older values | 2470ad6 | 0/0/4 | 1 fixed, 2 kept as limits, 1 declined |
| pump-b12c | Gyre pump: what can start it | 2470ad6 | 0/1/3 | The should fixed, 1 kept as a limit, 1 without a change, 1 declined |
| pump-b12d | Gyre pump: refusals and settings | 2470ad6 | 0/0/2 | Both kept as limits |
| pump-b12e | Gyre pump: timing, deliberate breaks | 2470ad6 | 0/0/3 | 1 fixed (tests), 2 without a change |
| outside-r10 | Whole branch | d889648 | 0/0/2 | Both fixed. One is the same as `docs-b13a` F3, the other a text |
| camp7-order | Comparison with the app | d889648 | 0/0/1 | Verdict clean, the nit fixed (a README line) |
| camp7-cases-lights | Hidden cases, lights | d889648 | 0/0/0 | Clean |
| camp7-cases-aqua | Hidden cases, aquariums | d889648 | 0/0/2 | 1 declined, 1 fixed in part (feeding after the clock was set back). `docs-b14` F1 showed the gap, and the commit after 968833a closed it |
| camp7-cases-gyre | Hidden cases, Gyre pump | d889648 | 0/0/1 | Fixed (model sensor) |
| camp7-bugs-life | Start, reload, stop, long run | d889648 | 0/0/1 | Fixed (a connection left open). Two remarks are now [follow-ups](README.md#7-not-checked-and-still-owed) |
| camp7-bugs-cross | Faults across products | d889648 | 0/0/1 | The same as `camp7-cases-aqua` N2. Its other half, the clock set forward, is a limit since `docs-b14` N1 |
| pump-b13a | Gyre pump: newer and older values | d889648 | 0/0/1 | Verdict clean, the nit fixed (tests). The [disputed](#disputed) ruling upheld |
| pump-b13b | Gyre pump: feeding timer, known run mode | d889648 | 0/2/3 | All fixed |
| clock-b13 | Clock sync | d889648 | 0/0/1 | Fixed (a test) |
| docs-b13a | Documentation against the code | d889648 | 0/5/6 | All fixed, one of them in the code, the others in the texts |
| docs-b13b | App reports, private data | d889648 | 0/0/3 | 2 fixed (texts), 1 left to the owner |
| outside-r11 | Whole branch | 968833a | 0/0/1 | Fixed (a help text) |
| camp8-order | Comparison with the app | 968833a | 0/0/0 | Clean |
| camp8-cases-lights | Hidden cases, lights | 968833a | 0/0/0 | Clean |
| camp8-cases-aqua | Hidden cases, aquariums | 968833a | 0/0/0 | Clean |
| camp8-cases-gyre | Hidden cases, Gyre pump | 968833a | 0/0/1 | Declined: the same on main, added to a [follow-up](README.md#7-not-checked-and-still-owed) |
| camp8-bugs-life | Start, reload, stop, long run | 968833a | 0/0/2 | 1 fixed (a connection left open), 1 solved by a text |
| camp8-bugs-cross | Faults across products | 968833a | 0/0/2 | 1 kept as a limit, 1 declined and noted as a [follow-up](README.md#7-not-checked-and-still-owed) |
| pump-b14a | Gyre pump: end of a feeding, countdown | 968833a | 0/1/2 | All fixed |
| pump-b14b | Gyre pump: known run mode, models, refresh | 968833a | 0/0/3 | 1 fixed, 1 kept as a limit, 1 fixed in part (tests) |
| tg-b14 | Aquarium system: feeding and the clock | 968833a | 0/0/3 | All fixed. F1 is the same as `docs-b14` F1 |
| docs-b14 | Documentation against the code | 968833a | 0/1/2 | All fixed, the should in the code and in the text |
| outside-r12 | Whole branch | 2321688 | 0/0/1 | Kept as a limit (a mode shown for some seconds) |
| camp9-order | Comparison with the app | 2321688 | 0/0/0 | Clean. Two remarks went into README.md |
| camp9-cases-lights | Hidden cases, lights | 2321688 | 0/0/0 | Clean |
| camp9-cases-aqua | Hidden cases, aquariums | 2321688 | 0/0/0 | Clean |
| camp9-cases-gyre | Hidden cases, Gyre pump | 2321688 | 0/0/0 | Clean |
| camp9-bugs-life | Start, reload, stop, long run | 2321688 | 0/0/1 | Fixed (the name of a switch in README.md) |
| camp9-bugs-cross | Faults across products | 2321688 | 0/0/0 | Clean |
| pump-b15a | Gyre pump: feeding sensor, the cloud's copy | 2321688 | 0/1/3 | The should and 1 nit solved by a text, 1 noted in DEV.md, 1 fixed in part (tests) |
| pump-b15b | Gyre pump: a request that outlives the unload | 2321688 | 0/0/1 | Declined |
| tg-b15 | Aquarium system: feeding and the clock | 2321688 | 0/0/2 | 1 kept as a limit, 1 fixed (text) |
| docs-b15 | Documentation against the code | 2321688 | 0/1/4 | All fixed in the texts |
| docs-b16 | The texts of the round on 2321688 against the code and the reports | f69f171 | 0/2/4 | All fixed in the texts |
| limits-b16 | The new limits, run with a model pump and tank and three clocks | f69f171 | 0/2/6 | 1 should and 2 nits kept as limits, the rest fixed in the texts and in one test |
| texts-b17 | The corrected texts, read and run in the same way | 0e0e595 | 0/2/6 | All fixed in the texts |
| texts-b18 | The corrections of texts-b17, read and run | 8eb93b5 | 0/0/2 | Both fixed in the texts |
| astra-r10 | Whole branch | 563b69b | 0/1/0 | Accepted in part: the texts are corrected, the rule stays |
| astra-r11 | The answer to astra-r10, read and run | e962a25 | 0/0/1 | Declined in part: its case is in the record now |
| texts-b19 | The answer to astra-r10, read and run | e962a25 | 0/1/2 | All fixed in the texts |
| astra-r12 | The answer to astra-r11 and texts-b19, read and run | 62f3aeb | 0/1/1 | Both fixed in the texts |
| texts-b21 | The answer to astra-r11 and texts-b19, read and run | 62f3aeb | 0/1/4 | All fixed in the texts |
| astra-r13 | The answer to astra-r12 and texts-b21, read and run | 480eb3a | 0/2/2 | All fixed in the texts |
| texts-b22 | The answer to astra-r12 and texts-b21, read and run | 480eb3a | 0/1/2 | All fixed in the texts |
| astra-r14 | The answer to astra-r13 and texts-b22, read and run | 1723b46 | 0/0/4 | All fixed in the texts |
| texts-b23 | The answer to astra-r13 and texts-b22, read and run | 1723b46 | 0/0/6 | All fixed in the texts |

These are 126 rounds. The 121 rounds with a recorded severity have 62 blockers, 154 shoulds and 270 nits, 486 findings in all. For the other five the files give only 13 findings in three rounds, and no number for `core-b2` and `tg-b2`.

**Void attempts: at least 34, not in the tables.** 18 delegated tasks never started, among them the first tries of `outside-r7` and `pump-b10`, `astra-r9`, the first two starts of `astra-r10`, a second reviewer for e962a25, and the first starts of `texts-b21`, `texts-b22` and `texts-b23`. 6 reviewers could not work because their tools were refused. 5 were stopped before they wrote a report (`pump-b4` and `rest-b4` twice each, `pump-b12` once). 4 stopped at the weekly limit of an account. 1 (`astra-r6`) was stopped before it began.

## Declined findings

57 findings were declined in whole and 9 in part. Two of the 57 are the same finding (`camp3-cases` N1 and `pump-b7` N1).

| Round | Finding | What it was | Why it was declined |
|---|---|---|---|
| c20-b1 | F1 | Turning the circulation pump on again rests on a write that nobody has proven | It is the only write known to work, and the select shows what the tank reports. The README tells the user to check the water |
| c20-b1 | F6 | Colors can be set while the light is off | The stored bytes are the same. The app only asks for a confirmation |
| c20-b1 | F8 | Two stored colors above 100 cannot be repaired from Home Assistant | A tank with two impossible colors. The refusal names the cure: the app |
| l165-b1 | B1-7 | *Preview schedule* can be pressed while a preview runs | Starting again is harmless |
| tg-b1 | F8 | Refugium light times that are not whole hours end at another minute than in the app | The result here is the better one |
| tg-b1 | F9 | A new feeding can first show the old countdown | Gone at the next poll |
| tg-b1 | F10 | Numbers have no range check of their own | Home Assistant checks the range |
| gyre-b1 | F11, in part | Small remarks about values out of range and texts | Such values are filtered earlier, or the text explains it |
| e8-b1 | F6 | A lamp that does not report its demo state counts as "no demo" | On purpose: such a lamp must not be locked |
| e8-b1 | F7 | Two points at the same time with different levels | No wrong write, nothing a user meets |
| e8-b1 | F8 | Power saving always needs 2 points; the app checks this less often | Same reason as F7 |
| e8-b1 | F9 | Acclimation "Off" keeps two stored bytes | Same reason as F7 |
| e8-b1 | F10 | A mood light value outside the schema is sent back as it is | Same reason as F7 |
| e8-b1 | F11 | A demo that starts late in the day differs from the app | Same reason as F7 |
| e8-b1 | F13 | *Identify* is not marked as a press | Same reason as F7 |
| mj2-b1 | N2 | Power on uses Manual when no mode is known | Rare, no wrong write |
| mj2-b1 | N3 | A lunar day of 128 or more is shown as day 30, in the app as day 1 | Rare, no wrong write |
| mj2-b1 | N4 | Acclimation values outside the normal range are shown as unknown | The stored value is not changed |
| mj2-b1 | N5 | An empty schedule shows 0 points, the app shows one dark point | The shown value is what the lamp reports |
| tg-b3 | T3 | Flow pump settings are sent while the state of those pumps is unknown | The app blocks only when the pumps are reported as off |
| lights-b3 | R3-6 | Not recorded (the review was only a message) | Not recorded |
| cloud-b2 | D3 | Calls that waited for a login that failed (not because of the password) each try again | Rare. A stored failure would also refuse a power off right after a short outage |
| cloud-b2 | D4 | Some odd answers of the cloud end in a TypeError | No sign that the server sends them |
| cloud-b2 | D5, in part | Deliberate breaks that no test notices | Two cheap cases were added, the rest was declined |
| core-b4 | F3 | An old end time can end a feeding that was started later on the phone | It needs three days without a connection. The pumps then only start early. A nearer case was found later (`texts-b21` F1) and is a [known limit](README.md#5-known-limits) |
| lights-b4 | B4-2 | A stretched L260/L290 schedule can differ from the app by one minute | The value here is the exact one. The reviewer agrees |
| lights-b4 | B4-3 | 3 deliberate breaks that no test notices | The behavior itself is right and ruled |
| lights-b4 | B4-4 | The three lights show an empty or invalid schedule in different ways | A state that no lamp is known to reach |
| lights-b4 | B4-5 | "Turn on" changes the mode of a lamp in modes 4 to 9 | A state that no lamp is known to reach |
| gyre-b2 | G5, in part | After a reconnect a pump that says nothing gets no LAN write | Power on goes out at once. For the rest: starting a pump that is off without knowing it is the greater risk |
| pump-b4 | N3 | A missing test | Another test file already notices the fault |
| rest-b4 | N2 | The example of `preview_light` has 6 values, the E8 needs 8 | One example cannot fit both. The text of the field says 6 or 8. After `docs-b13a` N6 the README says it too |
| rest-b4 | N3 | A new feeding on the phone within one poll of our end can be ended | The accepted rest risk of one 30 s poll |
| camp1-bugs | N2 | The stop of the L165 moonlight preview is sent only once | As in the app. Only the look of the moonlight is affected, and the failure is in the log |
| camp1-bugs | N3 | An unknown pump model code would raise an error | Not reachable: such values are dropped before |
| pump-b5 | N4 | One refusal after a reconnect, when the pump reports the same program in another form | At most one, and the second try works |
| camp3-cases | N1 | A value changed three times (A, B, A) within 20 s and two late polls show a wrong value | It needs several quick changes, and the next poll puts it right |
| camp3-cases | N2 | A late L165 report that differs only in cleared "apply" bytes | Not known whether a real lamp clears them. The next poll puts it right |
| camp3-bugs | F4 | An action aimed at an area raises an error for a device that does not have it | The README says that the target is always the power switch |
| pump-b7 | N1 | The same as `camp3-cases` N1, on the pump | The same reason |
| pump-b7 | N3 | On and off again on the phone within one request is hidden | For at most 8 s |
| pump-b7 | N4 | Two people change a value within 30 s | Rare |
| pump-b7 | N5 | An edit is refused once after a LAN write failed | The second try works |
| camp4-cases | O1 | The E8 mood light with black as its color is shown as on with brightness 0 | The same bytes as the app |
| camp4-bugs | N2 | An edit can reach a pump that was turned off a moment before a reload | The pump stays off |
| pump-b8 | N2, in part | *Refresh* can take an old cloud status of a pump without internet | Declined at first. The age rule of `pump-b10` F1 later covered it |
| pump-b8 | N3 | A feeding ends late when the cloud gets the countdown less often than the LAN | It needs that case, and the pump has its own timer (that the real pump ends a feeding by itself is not proven) |
| astra-r5 | S01, in part | Aquarium 20: a temperature computed from a new correction and an old value | The cloud answers with all values, and the next poll is right |
| pump-b9 | N1 | After a power on over the LAN an older "off" of the cloud can be shown | On purpose: an off that somebody else sent just after it must still count. It ends with the next report |
| camp5-cases | N1 | LAN down: after a run mode sent through the cloud the next edit waits for the next poll | The refusal is the safe side and says "Try again in a moment" |
| pump-b10 | F3 | An older report of the pump can confirm a LAN write | A rare order of events. The other choice makes the opposite case worse |
| pump-b10 | F4 | An old feeding in the cloud can be taken for our own start | Several rare things within seconds. The pump keeps running and the next poll ends it |
| camp6-cases-lights | N1 | A fraction such as 3.7 in a light action is cut to 3 | Home Assistant's own whole-number fields do the same. The value is always inside the range |
| camp6-cases-aqua | N1 | A feeding started here and replaced on the phone by a longer one ends 35 to 60 s before the phone's end | A smaller margin risks that nobody ends the feeding. Pumps that start a minute early are the safe side |
| camp6-cases-gyre | N2 | `set_gyre_schedule` with 08:00:30 writes 08:00 | A slot has no seconds, and a refusal would help nobody |
| camp6-bugs-life | N2 | No lock around `async_connect` | Disputed, and upheld by `pump-b13a`. See [Disputed](#disputed) |
| pump-b12b | B4 | After some LAN writes a run mode or a feeding duration wrongly counts as told by the pump | No off or feeding is hidden, and a report is asked for every 60 s. The reviewer: "Not worth a change alone." |
| pump-b12c | N3 | An off or a feeding that the cloud has only in its telemetry does not stop a write | After each power on the telemetry in the cloud is the older value. Letting it win would refuse writes for minutes |
| camp7-cases-aqua | N1 | `nan` as a temperature alarm of the Aquarium system ends in a raw ValueError | Only a hand-written action call gets there. Nothing is sent, and an error is shown either way |
| pump-b14b | N3, in part | Deliberate breaks that no test notices | Three tests were added. The fourth break is the limit of `pump-b14b` N2 |
| camp8-bugs-cross | N2 | One broken LAN frame can leave the pump's LAN client out of step for good | The same on main, and no real pump is known to pause inside a frame. A change to the framing cannot be tried on a pump here. Noted as a follow-up |
| camp8-cases-gyre | N1 | On the beta 2026.10.0b0 of Home Assistant, renaming the entity id of an ICV6 entity leaves it without a state until a reload | The same on main, in ICV6 code that this work did not change, and a reload repairs it. Added to the follow-up about `via_device` |
| pump-b15a | N3, in part | Deliberate breaks that no test notices | Two tests were added, for the two breaks with a wrong result. The other three change nothing that a user sees, or only what `pump-b15a` N2 describes |
| astra-r10 | S01, in part | Aquarium system: once the tank's countdown decides, the feeding must not end before that countdown is over | The margin of 90 s was ruled in `tg-b1` and upheld for `camp6-cases-aqua` N1: pumps that start early are the safe side. Nobody has seen what a real tank tells in its last minute. The number in the texts was corrected, and a smaller margin is in the [record](README.md#7-not-checked-and-still-owed) |
| astra-r11 | N01, in part | Aquarium system: with a margin of 60 s the end would not come one poll later when the tank leaves a request unanswered | A run with its input, a last told countdown of 90 s, showed that it does: the code ends the feeding at that poll, the smaller margin at the next. Above 90 s both end at the same poll. Both cases are in the [record](README.md#7-not-checked-and-still-owed), and Astra withdrew the nit in `astra-r12` |
| pump-b15b | N1 | No test notices a close that gives up waiting for a running write after one second | The break is new code, not an undo of the fix. A test for it would have to wait real seconds, and for any wait there is a longer give-up that passes |

Three more nits of the round on 2470ad6 were accepted as true but changed nothing, because an earlier ruling already covers them: `pump-b12c` N2 (power on can end a feeding that is not shown), `pump-b12e` N1 (power on waits for the cloud) and `pump-b12e` N2 (15 minutes without a login after a refused password). They are in the [known limits](README.md#5-known-limits).

The Astra round on 563b69b changed no code. Its one should (`astra-r10` S01) was a limit of the Aquarium system that the texts named too small: once the tank's countdown decides, a feeding that ends the regular way can have up to 90 s left, not 35 to 60 s. A run in a copy confirmed it, and the texts were corrected. The two readings of that correction (e962a25) changed no code either. Their one should (`texts-b19` F1): the corrected limit had left out that a poll without a new countdown from the tank ends the feeding too, however much time is left. The two readings of that second correction (62f3aeb) changed no code either. Their two shoulds: the rule in the texts was still not the one of the code (`astra-r12` S01: the countdown is compared with a noted one, which at the first such poll is from before the feeding), and a third way to an early end was in no text (`texts-b21` F1: a feeding started on the phone before Home Assistant has seen the tank in another run mode is taken for its own). The record then gave the rule as the code had it and named the cases. The two readings of that third correction (480eb3a) changed no code either. Their three shoulds: the way out of the new limit did not hold (`astra-r13` S01 and `texts-b22` F1: Home Assistant shows a *Normal* that is selected in it at once and keeps the stored end until a later poll), and the limit for a clock set back was split at the wrong moment (`astra-r13` S02: the clock is compared at the next poll, so after a step a few seconds larger than the time the feeding has run, the pumps stay stopped for the length of the step). The texts were corrected. The two readings of that fourth correction (1723b46) returned no blocker and no should. Their 10 nits, two of them found by both reviewers, are corrected in the texts of the commit after it, which no reviewer has read. The row `camp6-cases-aqua` N1 above keeps the reviewer's own number.

At the reading of 2321688 the code stayed unchanged. The sensor could then show a cloud countdown during a phone feeding without the LAN. The owner later chose the plain sensor check and the Aquarium changes and dropped the Gyre timer proposals. Its two shoulds, `docs-b15` F1 and `pump-b15a` F1, were limits that the texts did not name or named too small. The texts were corrected, and the changes to the code that would make these limits smaller are listed in the [record](README.md#7-not-checked-and-still-owed). Two of its nits were recorded as limits at the time. `tg-b15` N1: after a clock set forward past the end in the first seconds of a feeding of the Aquarium system, a start that shows up late is not ended from here. `outside-r12` N1: after three quick mode changes of the pump through the cloud, the mode before the last can show for some seconds. A third, `pump-b15a` N2, is a note in DEV.md: during a feeding started here in which the pump told a countdown, a refresh does not take the feeding duration from the cloud, so a pump that leaves it out of its own report shows none until the feeding is over.

The reading of 0e0e595 changed no code. Its two shoulds were in the record: the early end of a feeding of the pump after a clock set forward has more known cases than the one it named (`texts-b17` F1: also a restart or a reload after the step, and a changed feeding duration), and the list of changes to the code had three errors (`texts-b17` F2). Both were corrected there.

The reading of f69f171 changed no code either. Its four shoulds were about texts: the limit for a clock change or a sleep during a feeding of the pump was too small in three ways (`docs-b16` F1, `limits-b16` F1 and F2), and the three changes to the code in the record were each described wrongly in one point (`docs-b16` F2). Three of its findings are [known limits](README.md#5-known-limits) now. `limits-b16` F1: a clock set forward before the first countdown of a feeding of the pump has come can end the feeding that much early, so the pumps start. `limits-b16` N2: after a clock set back, the stored end can stay for about as long as the clock was set back, and Home Assistant can then end a feeding that is started on the phone in that time. `limits-b16` N5: if the cloud shows the old run mode of the Aquarium system for about 50 s or more after the start (from 30 s if the start showed an error), that feeding is not ended from here.

Two nits of the round on 968833a changed no code and are [known limits](README.md#5-known-limits). `pump-b14b` N2: a model choice that the cloud refused stays expected, so one wrong model report can change the model sensor until a reload. It is display only, and with local control on it was so before. `camp8-bugs-cross` N1: a clock set forward, or a sleep, to more than 10 minutes after the end of a Gyre feeding drops the timer. That is the ruled way to treat an end that was missed, *Resume pumps* works, and the app itself ends a feeding only while its countdown is on the screen.

One nit of the round on d889648 changed nothing: `docs-b13b` N3 (the record has notes about the accounts of the reviewers; no account is named). The owner decides about it.

## Disputed

**`camp6-bugs-life` N2: `async_connect` in `api.py` has no lock.** A write that starts while the 30 s poll opens a new connection to the pump can fail over the LAN ("Connection to the pump was lost." in the log). It then goes through the cloud, and without a cloud login an error is shown. The orchestrator declined it. Because it touches power off, a reviewer of the next round (`pump-b13a`) was asked to uphold or reject that ruling, and upheld it.

- **For the ruling (orchestrator).** The same race is on main. The window is only the time to open the connection, the error is shown, a second press worked 3 of 3 times, and with a cloud login the power off goes through the cloud. A lock would make a power off wait for the poll's attempt, up to 10 s.
- **Against it (reviewer).** On main the failed power off had still reached the pump at 4 of 5 moments tried, here at none. So for an owner without a cloud login, one press of off in that window does less than on main.
- **Measured (`pump-b13a`).** One press of off at 19 moments around the window, against three kinds of pretend pump. Without a cloud login it reached the pump 8, 9 and 8 times here, and 7, 9 and 14 times on main. With a cloud login 19 of 19 on both. An off that was not sent was never shown as done, and a second press worked every time. The finding stays declined and is a [known limit](README.md#5-known-limits).

Later rounds are added below.

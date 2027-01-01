# hassnvr – acceptance test (specification)

This file describes what is tested before and after every release of hassnvr. It is written so Thomas can read,
review and extend it. Every item has an ID (e.g. **D3**) that also appears in the test code and in the test report.

**Rules**
- The test runs before every release (part 1, locally) and after every installation in Home Assistant (part 2, smoke
  test on the real system). A release must not be installed if part 1 has failures.
- Claude iterates by itself: a failing test or smoke test is fixed and run again until everything passes, before the
  release is reported as done. A test is never weakened to make it pass.
- When functionality is added or changed, items are added or changed here **and** in the test code in the same
  release. New items get the next free number in their section.
- Status per item: **[auto]** = tested automatically, **[manual]** = checked by a person (cannot reasonably be
  automated), **[planned]** = described but not implemented yet.

## How to run it

```
tests/acceptance/run.sh            # part 1: the whole local acceptance test (about 12 min)
tests/acceptance/run.sh -k D       # section D only
```

The result is in `tests/acceptance/out/report.md` (one ✅/❌ per ID), with screenshots and logs in the same folder.
Part 2 (smoke test) is run by Claude after installation, with `tests/acceptance/smoke_prod.md` as the checklist.

## Test environment (part 1)

The test starts a complete hassnvr on the test machine, without real cameras and without a real Home Assistant:

| Part | Replaced by |
|---|---|
| Cameras | Test videos (`harness/samples.py`): each camera has its own background colour and a white "person" moving across the picture. 10 fps, key frame every 2 s, H.264. |
| go2rtc | `harness/bin/go2rtc` – the parts of go2rtc's API that hassnvr uses (live video, still picture, stream changes). |
| ffmpeg/ffprobe | `harness/bin/ffmpeg`, `ffprobe` – call the real ffmpeg, but read the test video instead of the camera. |
| Home Assistant | `harness/fakes.py` – websocket with entities, service calls (AI Task, to-do, notifications) and states. |
| The camera's own AI (ONVIF), Foscam | `harness/fakes.py` – ONVIF cameras where the test switches "person/car" AI on and off; Foscam cameras (CGI). |
| Browser | Headless Chrome (Playwright), pc size 1400×900 and phone 390×800 / 800×360. |

Test cameras:

| ID | Name | Type | Colour | Records | Event sources |
|---|---|---|---|---|---|
| indkorsel | Indkørsel | Milesight | blue | on events | `binary_sensor.test_pir` (motion), the camera's AI (ONVIF), number plates |
| have | Have | Hikvision | green | all the time | `binary_sensor.test_have` (person) |
| dor | Dør | Reolink | red | all the time | – |
| offline | Offline | Milesight | – | all the time | – (the camera does not answer) |

The colours are used to check that a picture comes from the right camera (an earlier bug mixed cameras up). The moving
"person" is used to check that video really moves (not still pictures).

For all browser tests: **no JavaScript errors** on the page (the test fails otherwise).

---

## Part 1 – local acceptance test

### A. Start-up and basics
- **A1** [auto] hassnvr answers, shows its version and has the 4 test cameras.
- **A2** [auto] The 3 working cameras report "recording"; Offline reports an error with a Danish explanation.
- **A3** [auto] The camera check finds codec and resolution for the working cameras (h264 640×360).
- **A4** [auto] Cameras recording "all the time" get new recordings (segments) continuously; the files can be fetched.
- **A5** [auto] Frame rate and key frames are measured (10 fps, key frame every 2 s).

### B. Video wall (live)
- **B1** [auto] The wall shows one tile per active camera with the camera's name.
- **B2** [auto] Live pictures appear on all working cameras, and each tile shows **the right camera** (colour).
- **B3** [auto] The live picture updates smoothly: at least 4 pictures/s per camera on a pc.
- **B4** [auto] The offline camera shows a message instead of a picture.
- **B5** [auto] Advanced: one click selects a camera (highlighted), another click deselects it.
- **B6** [auto] Double-click and ⤢ open the camera enlarged.

### C. Timeline (wall and enlarged)
- **C1** [auto] The timeline shows ±12 hours around the marker when the page opens.
- **C2** [auto] Zooming with the mouse wheel changes the time span; the labels are round times (e.g. whole hours,
  quarters).
- **C3** [auto] Dragging the timeline moves time back (playback of recordings), and "● Live" returns to live.
- **C4** [auto] Recorded periods and events are fetched and drawn for the time span shown.
- **C5** [auto] −10s / +10s move the time by 10 seconds.
- **C6** [auto] ⏮ / ⏭ jump to the previous/next event.
- **C7** [auto] When the wall shows a recording, each tile shows a picture from the right camera at that time.
- **C8** [auto] Minutes without an event on a camera recording "on events" are not shown as recorded.
- **C9** [auto] Dragging the timeline back into time without recordings, clearly away from the current event (more
  than 30 s or 2 % of the view): goes to the previous event – also when it is outside the timeline's view.
- **C10** [auto] Dragging forward into time without recordings: goes to the next event, not back to the one you came
  from. A short drag stays where you let go.

### D. Enlarged camera ("zoom")
- **D1** [auto] Live: real video that moves (frames are counted), the badge shows "● LIVE", the button shows ⏸.
- **D2** [auto] Pause freezes the live picture ("LIVE (pause)"), ▶ returns to live.
- **D3** [auto] Playback of a recording: video starts within 8 s, moves (at least 5 frames/s, measured inside one
  recording), shows the right camera, and the clock follows the video (no more than ±3 s from the expected time).
- **D4** [auto] Playback continues across the boundary between two recordings (segments).
- **D5** [auto] Speed 2× plays about twice as fast.
- **D6** [auto] "← Tilbage" (and Esc) returns to the wall.
- **D7** [auto] ⬇ downloads the current clip (answers with a video file).
- **D8** [auto] Deep link `#play=<camera>@<time>` opens the camera's recording at that time.
- **D9** [auto] 👍/👎 on the video at an event stores the verdict on the event (and it can be removed again).
- **D10** [auto] If a recording file is missing (deleted), playback skips ahead instead of getting stuck.
- **D11** [manual] Full screen (⛶ / F), and that buttons/timeline become visible when there is room.
- **D12** [manual] H.265 cameras in a browser without (or with slow) H.265 switch to H.264 by themselves (needs real
  cameras).
- **D13** [auto] A notification link (`/app/<slug>#play=<camera>@<time>` on Home Assistant's page around the NVR)
  opens the NVR zoomed in on that event, with the event's 👍/👎; the link is removed from the address afterwards.
- **D14** [auto] In Avanceret, 👍/👎 are shown in every enlarged view at an event of the camera – also live during an
  ongoing event – on a pc and on a phone upright and sideways, and inside the screen. In Enkel they are never shown.
- **D15** [auto] Overlapping events (e.g. the PIR's "bevægelse" and an AI event): one 👍/👎 row per event with its
  type, the event opened from its card first, and 👍 marks only that event.
- **D16** [auto] A tap on 👍/👎 shows at once, also when saving is slow (2.5 s network delay), and a reload meanwhile
  does not undo it.

### E. Events page
- **E1** [auto] Events are shown as cards with camera, type, time and picture.
- **E2** [auto] The filters (camera and type) are folded away under "Filtre" (a filter in use shows on that line) and
  work. There is no time-span or verdict filter.
- **E3** [auto] Clicking an event opens the camera enlarged at the event, and "← Tilbage" returns to the Events page.
- **E4** [auto] 👍/👎 on each event card save the verdict (a second tap removes it) without opening the event. Not in
  Enkel.
- **E5** [auto] Back from an enlarged event, the list is where it was (same scroll position, the card in view) – on a
  phone and a pc.
- **E6** [auto] One folded section per day with events (newest first, with the number of events); today is open, older
  days open on a tap; a day the user folds stays folded after "Opdater".

### F. Settings
- **F1** [auto] Version at the top, "Visning for mig" (Enkel/Avanceret), storage with a bar.
- **F2** [auto] Camera cards with picture, name, IP, type, codec/resolution and recording status; Offline with its
  error in red.
- **F3** [auto] Add a camera: "Vis billede" shows a picture; "Gem" saves and the camera appears on the wall.
- **F4** [auto] Edit a camera (name) – the change takes effect without the other cameras stopping recording.
- **F5** [auto] Two cameras with the same IP are refused with an understandable message.
- **F6** [auto] Deleting a camera removes it from the wall and the list.
- **F7** [auto] Passwords are never sent back to the browser.
- **F8** [auto] If the NVR loses its connection to Home Assistant's events, a red warning is shown at the top.

### G. Event sources
- **G1** [auto] A Home Assistant sensor (`binary_sensor.test_have` → on) gives an event with the right type ("person")
  and a picture from the right camera; the event ends when the sensor goes off.
- **G2** [auto] The camera's own AI (ONVIF) gives a "kamera-AI" event, which ends when the AI ends.
- **G3** [auto] Camera recording "on events": the recording around the event is kept and can be played.
- **G4** [auto] Number plates: on an event on Indkørsel, 3 pictures are sent to AI Task; a foreign plate is added to
  the to-do list, one of the household's own plates is not.
- **G5** [auto] At most one number-plate check per camera per 20 s.
- **G6** [auto] When a camera stops working, a Home Assistant notification "x af y kameraer virker" is sent.

### H. Simple view (Rikke)
- **H1** [auto] The view follows the Home Assistant user (Enkel for one user, Avanceret for another).
- **H2** [auto] Enkel: the wall shows live only, no timeline or buttons.
- **H3** [auto] Enkel: one click opens the camera enlarged and live; buttons and timeline are visible; ⏮/⏭ exist.
- **H4** [auto] Enkel: "← Tilbage" always returns to the live wall.

### I. Phone
- **I1** [auto] Portrait 390×800: the wall has no horizontal scrolling, the tiles are visible.
- **I2** [auto] Portrait, enlarged, Enkel: the whole picture is shown, the button row fits on one line, the page is not
  turned.
- **I3** [auto] Portrait, enlarged, Avanceret: the camera is shown upright (the page never turns itself), and turning
  the phone switches to the landscape layout and back.
- **I4** [auto] Landscape 800×360: buttons and timeline are inside the screen.
- **I5** [manual] The Home Assistant app on Android and iPhone: live, enlarged and playback work.

**Zoom must fill as much as possible.** In the enlarged view, the video picture (measured inside the element, in the
camera's own aspect ratio) must be at least 90 % of the largest picture the screen allows while buttons and timeline
stay visible (the screen minus the strip they take).
- **I6** [auto] Pc 1400×900, Enkel and Avanceret.
- **I7** [auto] Phone portrait 390×800, Enkel (the page is not turned; the picture fills the width).
- **I8** [auto] Phone portrait 390×800, Avanceret (not turned; the picture fills the width).
- **I9** [auto] Phone landscape 800×360, Enkel and Avanceret, both live and playback.
- **I10** [auto] Phone portrait 390×800, Avanceret: a double tap on a wall tile opens the camera exactly as from the Events page (no full screen; same picture size, fills the width). Full screen in portrait never crops/zooms the picture.

### J. General
- **J1** [auto] No JavaScript errors on any page (applies to all browser tests).
- **J2** [auto] The page responds: switching between Video, Hændelser and Indstillinger takes under 2 s.
- **J3** [auto] hassnvr's log has no Python errors (Traceback) after the test run.

### M. Local access (only the NVR moves to the local network)
At home over Nabu Casa, the Kameraer page opens itself alone on the NVR's own port on the local network
(`http://<HA's address>:8098`). The rest of Home Assistant, other tabs and the HA app stay on their address. The port
needs a login cookie, which can only be had with a one-time ticket from the Kameraer page inside Home Assistant.
- **M1** [auto] The local port answers 401 without login (page, API, recordings, live); the ticket can only be fetched
  through Home Assistant and only by an HA user.
- **M2** [auto] The ticket works once and gives a cookie; a forged ticket is refused, and a ticket cannot be used as a
  cookie.
- **M3** [auto] The cookie is HttpOnly/SameSite; the local page knows the HA user (Enkel/Avanceret follows along) and
  the Nabu Casa address it came from.
- **M4** [auto] At home over Nabu Casa: a message with "Bliv her", and after 3 s only the Kameraer page moves to the
  local port (the video wall works there). Away: no switch.
- **M5** [auto] On the local page: a "Home Assistant" button back, and when the local network disappears (leaving the
  house), the page goes back to the Nabu Casa address by itself within about 10 s.
- **M6** [auto] The Home Assistant app does not switch (it has its own switch between local and external address).
- **M7** [manual] On a real phone/pc: at home over Nabu Casa → local page; leave the wifi → back to Nabu Casa.

### K. Vemmingbund (Foscam and ONVIF cameras, from 0.17.0)
The test environment has two extra cameras that the test adds itself through Settings: a Foscam camera (orange,
127.0.0.6, motion through the camera's CGI) and an ONVIF camera (cyan, 127.0.0.7, which reports three streams:
1920×1080, 640×360 and a 320×180 one that gives no video).
- **K1** [auto] A Foscam camera can be added as type Foscam, records and is shown on the wall (right colour).
- **K2** [auto] If motion detection is switched off in the Foscam camera, this is shown on the camera card and in the
  camera's form; the button "Slå bevægelse til" switches it on in the camera (and fills an empty schedule), after which
  the status is "forbundet".
- **K3** [auto] Motion in the Foscam camera gives a "bevægelse" event, which ends when the motion stops.
- **K4** [auto] A wrong password on Foscam gives the error "forkert brugernavn eller kodeord"; the password never
  appears in answers to the browser or in the log.
- **K5** [auto] ONVIF camera: the stream addresses are fetched from the camera, but with the IP address we know; the
  largest stream becomes the main stream.
- **K6** [auto] ONVIF: a sub stream that gives no video is skipped; the smallest one that works is used on the wall.
- **K7** [auto] A camera that is switched off is also tested on Save (the error is shown), and it says that it does not
  record.
- **K9** [auto] Foscam: the sensitivity is shown with the camera's own steps (Lavest … Høj) and can be saved in the
  camera.
- **K10** [auto] ONVIF: the sensitivity (0–100) is read from the camera and can be saved in the camera.

**Vemmingbund has no NUC and therefore no AI detector.** Events come only from the cameras themselves (Foscam motion,
the ONVIF camera's motion alarm through an HA sensor). This is covered by K3, K11 and K12:
- **K11** [auto] Without the AI detector: a Foscam camera recording on events shows and keeps only the recording around
  the camera's own motion.
- **K12** [auto] If the AI detector disappears (its sensor becomes "unavailable", e.g. when the NUC is off), no event is
  made, recording goes on, and events come again when the sensor is back.
- **K13** [auto] Cameras with the password inside the RTSP address (e.g. `/user=…_password=…_channel=…`, like
  Vemmingbund's terrace camera): the password is never sent to the browser and is not in the log, and the real address
  is kept when the camera is saved from the form.
- **K14** [auto] Foscam: blind zones are clicked in the camera's grid (10×10) on top of the picture from the right
  camera, saved in the camera without changing other settings, shown again afterwards and can be removed.
- **K15** [auto] ONVIF: blind zones can be dragged and saved in the camera's own grid (22×18); the sensitivity is
  unchanged.
- **K16** [auto] Not all cells can be made blind, "Fortryd" works, and a camera without zones still shows the
  sensitivity.
- **K17** [auto] Phone: the zone picture fits the screen width, and a tap toggles a cell.
- **K18** [manual] On a real camera: walk through a blind zone (no event) and outside it (event).
- **K19** [auto] When a camera stops answering, go2rtc writes its address in hassnvr's log; the password in it is hidden,
  wherever it stands in the address (also when the password contains "_").
- **K8** [manual] `cache_in_ram` switched on (Vemmingbund, SD card): recordings still reach the storage, and memory does
  not fill up (checked in the smoke test at Vemmingbund).

### N. The cameras' clocks (the time in the picture)
- **N1** [auto] A Foscam camera without internet whose clock is years behind gets the right time by itself; the date
  and time format are kept.
- **N2** [auto] ONVIF camera: a clock that is more than 5 s off is corrected; a clock that is right is left alone.
- **N3** [auto] The camera card shows when the clock was set and how far off it was.
- **N4** [auto] If the camera does not keep the time, this is shown on the card, and recording goes on.
- **N6** [auto] Reolink ignores the time over ONVIF; the clock is set through the camera's own API, and time zone,
  daylight saving and date format are kept.
- **N7** [auto] A clock that drifts again later (no time server) is corrected by itself by the recurring check (every
  hour; every 20 s in the test).
- **N5** [manual] The time in the picture itself is right on every camera type (smoke test L15), also after the switch
  to daylight saving time.

### O. The person and animal model on the machine itself (hassnvr detektor, 0.22.0)
The model only marks events. It must never remove anything or disturb the recording.
- **O1** [auto] Off by default; then no pictures are sent.
- **O2** [auto] Person found: the event is marked, the search stops, and its picture is replaced by the one with the person.
- **O3** [auto] Nobody found: the event is marked; event and recording stay.
- **O4** [auto] The Hændelser page shows the answer, counts what the model would have sorted out, and can filter on it.
- **O5** [auto] The detector fails: event, picture and recording are unaffected, and it works again afterwards.
- **O6** [auto] Many events at once: the queue does not grow; the surplus is marked "ikke nået".
- **O7** [auto] The real model finds a person and a dog, and nobody in an empty picture.
- **O8** [auto] A small person who moves is found, and in the right place.
- **O9** [auto] Movement in the camera's blind zone does not decide where the model looks.
- **O10** [auto] A change of light in the whole picture is not taken for movement in one place.
- **O11** [auto] Broken pictures are refused, and memory stays under the limit after many 4K pictures.
- **O12** [manual] After some days: go through events marked "ingen person/dyr" and find the ones that are wrong.

---

## The AI detector (NUC)
The AI detector has its own acceptance test in the repo `taugusti/hassnvr-AIdetektor` (`tests/acceptance/SPEC.md`,
items NA–ND and smoke test L-N1–L-N10). Here in hassnvr only what hassnvr sees of it is tested: ordinary HA sensors
(G1, K12).

## Part 2 – smoke test on the real system (after installation)

See `smoke_prod.md`. Run on both Home Assistant systems where hassnvr is installed (Omøvænget and Vemmingbund). In
short: the version matches, all cameras (except known offline ones) record, the event listener and camera AI are
connected, new recordings in the last 5 min, a clip can be fetched, no errors in the log since start.

## Change log of the test
- 2026-12-28: first version (A–K).
- 2026-12-28: M1–M7 (only the NVR moves to the local address).
- 2026-12-28: K11–K13 (Vemmingbund without the AI detector, password in the RTSP address).
- 2026-12-28: I6–I9 (zoom fills the screen on pc and phone, portrait and landscape). K covers the Vemmingbund changes
  in 0.17.0–0.18.0.
- 2026-12-28: N1–N5 and L15 (the cameras' clocks, 0.21.0). N6 (Reolink, 0.21.1).
- 2026-12-28: K14–K18 and L14 (blind zones, 0.19.0). D3 now measures inside one recording; it failed at random at the
  file change (also in 0.18.2). The file change is tested in D4.
- 2026-12-29: N7 (clocks that drift again), O1–O12 and L16 (the person and animal model, 0.22.0).
- 2026-12-29: the spec, smoke test and test descriptions are in English; rule that Claude iterates until all pass.
- 2026-12-29: D13 and L17 (notification links open the NVR zoomed in on the event; the notification picture).
- 2026-12-29: I3/I8 changed (no forced landscape), D14, E4, E5 (0.22.1).
- 2026-12-29: D14/E4: no 👍/👎 in Enkel (0.22.2).
- 2026-12-30: C9, C10, D15, D16, E2 changed, E6 (0.23.0).
- 2026-12-30: smoke L18 (animal notifications: no cats/birds, yes rådyr/rotter).
- 2026-12-30: I10 (double tap from the wall in portrait lands as from the Events page) – 0.23.1.
- 2027-01-01: K19 and L19 (no passwords in the log, 0.23.2); the stand-in go2rtc now logs addresses like the real one, so K13 covers it too.

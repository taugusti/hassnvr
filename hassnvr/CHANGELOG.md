# Changelog

## 0.23.2
- Security: when a camera with the password inside its RTSP address stopped answering, go2rtc's log line with that address was passed on to the add-on's log with the password in it. Every line the add-on logs now goes through the same filter, also lines from go2rtc and ffmpeg and error messages. Lines already in the log are not changed.
- A password containing "_" inside the address is now hidden completely (before, the part after "_" was shown).
- Acceptance test K19, smoke test L19.

## 0.23.1
- Phone held upright: a double tap (or ⤢) on a wall tile now opens the camera exactly as from the Events page. Before, it went to full screen, where the picture was stretched to the screen height and cropped, so it looked oddly zoomed.
- Full screen in portrait no longer crops the picture.

## 0.23.0
- 👍/👎 show at once when tapped (the save happens in the background); before, the mark only came when the server had answered, and a reload in flight could take it away again, so it took several taps.
- Overlapping events (e.g. the PIR's "bevægelse" and the AI detector's "AI køretøj" at the same time): the enlarged view shows one 👍/👎 row per event with its type, the event opened from the Events page first. Before, only the latest of them was shown, so the label could change while watching (29/12 11:54 and 11:38).
- Timeline: letting go of a drag where nothing is recorded, clearly away from the current event, goes to the previous/next event in the direction dragged – also when it is outside the timeline's view. Before, the player went to the next recording after that point, often back to where you came from.
- Events page: the filters are folded away under "Filtre"; the time-span and verdict filters are gone; the events of the last 31 days are shown in one folded section per day, today open.
- Acceptance test: C9, C10, D15, D16, E2 changed, E6.

## 0.22.2
- Enkel: no 👍/👎 – neither in the enlarged view nor on the event cards.
- Acceptance test D14/E4 check that Enkel has none.

## 0.22.1
- Phones: the enlarged camera is no longer forced into landscape (no page turning, no orientation lock). It is shown upright, and turning the phone switches to the landscape layout.
- 👍/👎 are shown in every enlarged view at an event: also live while an event is going on (new events show up within ~10 s), in Enkel and Avanceret, upright and sideways.
- Events page: 👍/👎 on each card. Coming back from an enlarged event keeps the list where it was instead of jumping to the top.
- Acceptance test: I3/I8 changed, D14, E4, E5.

## 0.22.0
- Optional second opinion on events (option `detector`, default off): when a camera reports motion, a few pictures are sent to the new separate add-on **hassnvr detektor**, which runs a person and animal model on the same machine. The event gets a mark ("🤖 person 82 %", "🤖 ingen person/dyr") and, with a find, the picture where it was found. Nothing is left out or deleted yet: the Events page counts how many events the model would have sorted out, and can filter on it. If the detector is missing or slow, events and recording go on as before.
- Test: a camera clock that drifts again later is set again by the hourly check (it already was; now it is tested).

## 0.21.1
- Camera clocks: Reolink cameras ignore a time set over ONVIF, so it is set through Reolink's own API (https or http). Time zone, summer time rule and formats in the camera are kept.

## 0.21.0
- The cameras' own clocks (the time printed in the picture) are kept right: once an hour each camera's clock is read, and set from Home Assistant's clock when it is more than 5 seconds wrong. Meant for cameras without internet, which cannot use a time server; summer time is handled. Foscam through its own interface, all other types over ONVIF. A camera whose clock is right is not touched. The camera card shows when a clock was set or why it could not be. Switch off with the option `set_camera_clock`.
- API: `GET api/config/cameras/<id>/clock` reads the clock, `POST` also sets it if it is wrong.

## 0.20.0
- At home over Nabu Casa, only the NVR moves to the local network – not the whole of Home Assistant. Before, the whole tab moved to Home Assistant's internal address, which stopped working when you left the house. Now the Kameraer page opens itself alone on the add-on's own port on the local network (`http://<HA's address>:8098`); other Home Assistant pages, tabs and the HA app stay where they are. When the local address stops answering (you left the house), the page goes back to the Nabu Casa address by itself; a "Home Assistant" button takes you back too.
- Port 8098 needs a login cookie, which can only be had with a one-time ticket (valid 60 s) from the Kameraer page inside Home Assistant. The cookie (HttpOnly, 30 days) carries the Home Assistant user, so Enkel/Avanceret follows along.
- Acceptance test M1–M6.

## 0.19.0
- Blind zones for Foscam and ONVIF cameras: Indstillinger → click the camera → "Blinde zoner …" shows the camera's own detection grid on top of its picture; click or drag over the fields where motion is to be ignored. Stored in the camera itself, like the sensitivity. Cameras that do not offer their grid only show the sensitivity as before.
- API: `GET api/config/cameras/<id>/motion` also gives `zones` (`cols`, `rows`, `cells`), and `POST` takes `{"cells": "1101…"}` – one character per field, row by row from the top left, `0` = blind.

## 0.18.3
- Security: a camera password inside the RTSP address itself (e.g. `/user=…_password=…_channel=0…`, as some ONVIF cameras report it) was sent to the browser on the settings page. It is now shown as `***`; saving or testing the camera from the form keeps the real address.
- Acceptance test K11–K13: Vemmingbund without the AI detector (events only from the cameras' own motion; a detector sensor going "unavailable" makes no event and recording goes on) and the password-in-address case.

## 0.18.2
- Phone held upright, enlarged camera in Avanceret (the page turns itself): the video only used half the screen's height, because a layout rule capped the turned page at the screen's width. It now uses the whole height.
- Acceptance test I6–I9: in the enlarged view the video must be at least 90 % of the largest picture the screen allows with buttons and timeline visible – pc, phone upright (Enkel and Avanceret) and phone sideways (live and playback).

## 0.18.1
- Acceptance test (`tests/acceptance`, readable spec in `SPEC.md`): starts the whole NVR with sample videos instead of cameras, a stand-in Home Assistant and stand-in ONVIF/Foscam cameras, and checks every view and function in a browser (pc and phone). Run before each release; checked on the real system after each installation (`smoke_prod.md`).
- Fixed: a link straight to the NVR page with `#play=<camera>@<time>` opened the wall instead of the recording (it only worked through the Home Assistant page around it).
- Paths and addresses can be overridden with environment variables for the test; no change in the add-on.

## 0.18.0
- The motion sensitivity of a Foscam or ONVIF camera can be read and set on the camera page (Indstillinger → click the camera). It is stored in the camera itself. API: `GET/POST api/config/cameras/<id>/motion {"sensitivity": …}`.

## 0.17.1
- "Gem" also tests a camera that is switched off and shows its picture or the error. The text after saving now says what the camera really does (it said "optager" even when the camera was switched off).
- Camera type ONVIF: the substream is tried before it is chosen, smallest first. Some cameras list streams that give no video.

## 0.17.0
- New option `cache_in_ram` (default off): keep recordings in memory until they are moved to the share, so an SD card is not worn. The cache is then at most 15 % of the memory (max 1 GB) instead of 4 GB, so a share that is away for long loses more. Without it the cache stays on disk as before (now in `/var/cache/hassnvr`).
- New camera types: **Foscam** (`/videoMain` and `/videoSub`, port 88) and **ONVIF** (asks the camera for its stream addresses; set the ONVIF port under Avanceret).
- Foscam motion gives events: the camera is asked every 2 s (`getDevState`). A button on the camera switches motion detection on in the camera itself.
- ONVIF port can be set on the camera page; before, saving a camera there removed it.

## 0.16.1
- 👍/👎 moved from the event cards to the video: while an enlarged camera plays one of its events, the event's label and 👍/👎 show in the lower right corner of the picture. The event cards show the mark (👍/👎 and a green/red frame) and keep the filter.

## 0.16.0
- Events can be marked 👍 Korrekt / 👎 Forkert on the Hændelser page (tap again to clear). Stored with the event (`verdict`, `verdict_ts`); new filter "Ikke markeret / Korrekt / Forkert". API: `POST api/events/<id>/verdict {"verdict": "ok"|"fail"|null}`, `GET api/events/near?camera=&t=`.
- Deep link `#play=<camera>@<unix time>` opens that camera's recording 5 s before the time. Also read from the Home Assistant page around the ingress frame, so a notification can link to `/hassio/ingress/<slug>#play=...`.

## 0.15.2
- Camera cards no longer show ffmpeg's harmless warnings in red ("Non-monotonic DTS … changing to …" = a timestamp one tick out of order that ffmpeg corrects; "RTP: … bad cseq" = an unexpected RTSP keep-alive answer). They are counted, not shown. A red line now only appears while a camera is actually not recording, with the reason it stopped. Restarts show as "genstartet N×, sidst <tid>" with the reason on hover; watchdog reasons in Danish.

## 0.15.1
- Local address: when no internal URL is set in Home Assistant, use the one HA works out itself (`network/url`).

## 0.15.0
- Enlarged playback fetches recordings in pieces of ~8 s (key frame to key frame, copied, exact packet count; new `api/pieces` lists the key frames) into an MSE buffer, about 20 s ahead. Over Nabu Casa a long fast download (a 4K minute is ~30 MB) was cut off after ~10 MB, the video failed and playback fell back to still pictures (one per key frame ≈ every 2 s). A failed piece is now fetched again (3 tries).
- If the video still breaks, playback goes on from where it stopped; still pictures only after 3 failures within 30 s.
- Still pictures in enlarged view show the picture at the actual time (`api/frame?exact=1`, decoded from the key frame), not only key frames.
- Low bandwidth: when two pieces in a row take more than 75 % of their play time to arrive, the camera is re-encoded to H.264 at 1280 px, then 640 px (`api/h264?w=`, lower bit rate), for the rest of that opening.
- At home over Nabu Casa (the viewer's IP is the home's public IP), the page switches to Home Assistant's internal URL after 3 s – "Bliv her" stops it and is remembered in that browser. Not in the Home Assistant app. New `api/where`.
- H.265 slow-decode check counts shown pictures (dropped frames excluded) and no longer mistakes waiting for the network for a decoding problem.

## 0.14.3
- Enlarged playback measures the pictures the browser actually shows. If a browser that claims H.265 support shows fewer than 4 pictures per second (or stalls) for 3 s, the camera switches to the NVR's H.264 version for the rest of the visit (also live).

## 0.14.2
- Diagnostics: `api/diag/motion?path=` counts how many frames of a recording actually differ.

## 0.14.1
- Enlarged playback streams the recording from the server starting at a key frame (`api/clip`, copied – no re-encoding) instead of letting the browser seek inside the index-less recording file, which made it hunt through the file, start slowly and stall (≈1 picture per 2 s). New `api/keyframe` finds the start point.

## 0.14.0
- Fix: enlarged playback fell back to still pictures (one per key frame ≈ every 2 s) for the rest of the browser session after a single failure – typically a minute that was recorded but then deleted because it had no event (file gone → error). Now:
  - minutes without an event (on "record on events" cameras) are never shown on the timeline or played;
  - a missing file skips to the next recording; only a real decoding problem falls back to pictures, and only for that opening;
  - "Henter video …" while loading; pictures only after 25 s without video (live: 15 s).
- H.264 re-encoding for browsers without H.265: ultrafast preset, CRF 27, max 3 Mbit/s – faster and lighter on the phone's connection.

## 0.13.1
- Camera AI status shows received ONVIF topics, rules and pull count (diagnostics).

## 0.13.0
- Number-plate log in the NVR (replaces the HA automation "Nummerplader: log fremmede biler i indkørslen"): per camera "Læs nummerplader (Claude)". When an event starts, three pictures (≈ +1, +3, +6 s) go to HA's AI Task; plates that are not in `input_text.egne_nummerplader` are added to `todo.nummerplader`. At most one check per camera per 20 s. Pictures in /media/nummerplader, kept 30 days. Options: plate_ai_task, plate_todo, plate_own_entity.

## 0.12.0
- Camera AI read directly from the cameras over ONVIF (PullPoint subscription with renew), replacing the separate ONVIF AI Bridge app. Per camera: "Kameraets egen AI (person/køretøj) giver hændelser" (on by default for Milesight). While any AI rule reports motion the camera has a "kamera-AI" event. Status on the camera card. Bridge events are ignored for cameras that use their own AI.

## 0.11.0
- Timeline default ±12 hours around the playhead (24 h shown).
- Events visible again: long events (over 10 min – e.g. camera AI reporting motion for hours in fog) are drawn as a faint strip at the bottom; short events are drawn full height on top of them.
- Simple mode has ⏮ / ⏭ (previous/next event) again.
- Back button "← Tilbage" in the accent colour, set apart from the video controls.

## 0.10.8
- Timeline zoom is back at 12 hours every time a camera is enlarged, on returning to the wall and when the Video page is opened.
- Sidebar name and page title "Kameraer" instead of "NVR".

## 0.10.7
- Indstillinger: the "Hændelser fra HA" card is gone; a red warning appears only if the connection to Home Assistant's events is lost.

## 0.10.6
- Indstillinger: version number at the top, then "Visning for mig" as two radio buttons (Enkel / Avanceret, no description), storage and HA events. The frame-rate card and "Mål nu" are gone.
- Frame rate / key frames are measured once when the add-on starts (no longer every 6 hours); a camera card only shows a ⚠ line if its settings deviate from the recommendation.

## 0.10.5
- Enlarged camera opens playing: live from the wall, or the recording playing from an event / a past time.
- The play button shows ⏸ while something moves (also live in the enlarged view) and ▶ only when still. ⏸ on live freezes the picture ("❚❚ LIVE (pause)"), ▶ returns to live. The badge shows ▶/❚❚ for recordings too.

## 0.10.4
- Simple mode on phones: a camera opens enlarged without browser full screen (full screen in the HA app showed only part of the picture); the whole picture is shown at full width. ⛶ still works by hand.
- Flex layouts can no longer be widened by the timeline canvas or the button row.

## 0.10.3
- Timeline: times only (also 00:00 at midnight) – the date is under the playhead; as many round times as fit (labels from ~36 px apart). Only at 12-hour steps midnight shows the date, and day steps show dates.

## 0.10.2
- Simple mode: no automatic landscape (neither page turning nor screen lock) – the phone stays in portrait unless turned by hand.
- Phone landscape: the picture uses what is left of the actually visible height, so buttons and timeline are always on screen.
- Back button is just "←" (it returns to the wall or the events page, wherever the camera was opened from).
- Phones: fewer buttons so the row fits; simple mode shows only ←, −10s, ▶, +10s, Live and ⛶.

## 0.10.1
- The view mode (Enkel / Avanceret) is now stored per Home Assistant user in the add-on, so it follows the user to all their devices (Indstillinger → "Visning for mig"). API: GET/POST `api/ui-mode` (on the add-on port a `user_id` may be given).

## 0.10.0
- View mode per device (Indstillinger → "Visning på denne enhed"): **Enkel** or **Avanceret** (as before). Stored in the browser / app on that device only.
  - Enkel: the wall is always live with no timeline or buttons; one click on a camera opens it enlarged (full screen); controls and timeline in the enlarged view never hide; going back always returns to the live wall.
- Back from an enlarged camera returns to where it was opened from (events page or wall), in both modes.

## 0.9.3
- Full screen: controls and timeline stay visible below the picture whenever there is room; they only float on the picture (and hide after 3 s) when the picture fills the whole screen. Fixes the timeline/back button not reacting on phones (taps hit hidden controls).
- Back button moved into the controls row ("← Væg"); the camera name is a small label on the picture, away from the phone's status bar.
- Default timeline zoom 12 hours (also when a camera is enlarged).

## 0.9.2
- Phones where the screen can't be turned by the page (e.g. the Home Assistant app on Android): an enlarged camera held upright is shown turned 90° in the landscape layout; timeline dragging follows the turned picture. Turning the phone yourself, or Chrome turning it, switches to the normal landscape layout.

## 0.9.1
- Double-click (or ⤢) on a camera on the wall opens it straight in full screen; Esc / ← goes back to the wall. ⛶ leaves full screen but keeps the camera enlarged.
- Phones: full screen turns the picture to landscape where the browser allows it (Android Chrome); the screen orientation is released again afterwards.

## 0.9.0
- PC: an enlarged camera gets much more room – menu hidden, back button and name on the picture, legend hidden (video ~650 → ~790 px high in a 900 px window).
- Full screen (⛶ or F): picture fills the screen, controls and timeline float at the bottom and hide after 3 s without mouse movement.
- Timeline: labels on round times that follow the zoom (1, 5, 10, 15, 30 min, 1, 3, 6, 12 h, 1, 7, 14, 30 days); short date (20/12) in the same row, the playhead's date and time in the middle of that row; no separate top line. Zoom out to 45 days.

## 0.8.0
- "Kameraer" and "Status" merged into one tab, **Indstillinger**: storage, HA events and "Mål nu" at the top; each camera card also shows recording state, stored segments/size, latest recording and errors. Old #status links open Indstillinger.

## 0.7.0
- Smoother video wall: up to 10 pictures per second per camera on PC, 6 on phones. Flow control: the server sends the next picture only when the browser has shown the previous one, so a slow phone or link gets fewer pictures instead of delay.
- New: frame rate, key-frame interval and bitrate of each camera's main and substream are measured (via go2rtc, no extra camera connection) at start, every 6 h and with "Mål nu" on the Status page. Shown on Status and on the camera cards, with a warning when they deviate from the recommendation (10 fps, Indkørsel 15 fps, key frame every 1–2 s).

## 0.6.1
- The event list is removed from the Video page (it lives only on the Events page); the video uses the full width. Events are still shown on the timeline.
- ⏮ / ⏭ find the nearest event even when it is far outside the loaded window (asks the server; before, only ±12 h around the playhead).

## 0.6.0 – UI cleanup
- Timeline: the playhead ("now playing") stays in the middle and everything moves under it; zoom (wheel, touchpad, pinch) is around the playhead; drag to move in time, click/tap to jump. In live the playhead is "live" (red). Date + time are shown above the playhead.
- Recorded periods and events share one row (grey before/after an event). The date is written at every 12:00 instead of a separate date picker; the data window follows the playhead across days.
- Removed: the info bar above the wall (selected/date/columns), the text + zoom row above the timeline, the time field in the button row.
- Enlarged camera: "←" and the camera name on one line; Live sits in the button row. Phone in landscape: video fills the screen with buttons and timeline still visible (header and event list hidden); browser pinch-zoom still works.
- Phones: menu on one line, wall in 2 columns, buttons and timeline stay docked at the bottom while scrolling. Event list shows day headings and a title for the selected camera.

## 0.5.2
- Fix: enlarged live camera showed nothing. go2rtc's `<video-stream>` player is replaced by a small built-in MSE player for go2rtc's websocket (also supports iPhone's ManagedMediaSource). The server side was fine (Gårdhave's H.264 stream delivered video after ~5 s). Falls back to pictures with the reason if video can't start within 15 s.
- The live player is closed when the camera is closed or the page is hidden.

## 0.5.1
- Fix: the live wall showed no pictures. Each tile held its own MJPEG connection open, and browsers allow only ~6 connections per address over plain HTTP – with 9 cameras everything else (pictures, API) queued forever. All live pictures now come through **one websocket** (`api/live/ws`), so the number of cameras no longer matters. It is closed when you leave the page or it is hidden.

## 0.5.0
- **Stable live video wall:** a small picture service keeps one steady connection per camera (substream) while somebody is watching and makes ~2 pictures per second, sent as a continuous MJPEG stream that every browser and the HA app can show. It stops by itself 20 s after the last viewer. If a proxy should buffer the stream, the wall falls back to fetching the latest picture (instant, from the same service). Before, every picture opened a new camera connection and waited for a key frame (several seconds, often nothing).
- **H.264 for one enlarged camera** when the browser cannot play H.265: live via go2rtc (`<camera>_h264`, 1280 px, only runs while watched) and recordings re-encoded on the fly (`api/h264`, 1280 px). Real, smooth video instead of pictures.
- New: `api/live/<stream>.mjpeg`, `api/live/<stream>.jpg`, `api/h264?path=&ss=`; status shows the picture service.

## 0.4.6
- Enlarging a camera is near-instant: the browser is asked up front whether it can play H.265; if not (most Windows Chrome/Edge and many phones), pictures are used right away instead of waiting 6–7 s for a video that never starts. The tile's picture is shown immediately while the big one loads.
- The clock no longer runs while a camera/picture is loading – after a jump or enlarging you start exactly where you were.
- Nothing runs while the page/app is not visible (no picture requests, clock paused); it resumes when you come back. Saves CPU on the NVR host.

## 0.4.5
- The badge on an enlarged camera only says "● LIVE" (or "OPTAGELSE"), without "· billeder".

## 0.4.4
- Enlarging a camera from the wall starts exactly at the time of the picture the tile showed (the wall uses the nearest key frame, which can be seconds before the clock; the server now reports the picture's real time in `X-Frame-Time`, and the tile label shows it). Playing/paused is kept.
- Touchpad on the timeline: much calmer zoom (a two-finger swipe ≈ ×1.8 instead of ×12), sideways swipe moves the timeline, pinch zooms. Mouse wheel unchanged (×1.28 per notch).

## 0.4.3
- Mobile layout: menu and toolbars wrap, video wall uses 2 columns (1 on very narrow phones), bigger buttons, event list below the timeline, camera form in one column, ⤢ always visible on touch screens.
- Timeline on touch screens: tap = jump to that time, drag = move, pinch = zoom. Time labels never overlap.
- Back button: enlarging a camera adds a history step, so the phone's / browser's Back (and "← Videovæg", Esc) returns to the video wall instead of leaving the NVR.
- No broken-image placeholder on tiles before the first picture has arrived.

## 0.4.2
- Timeline zoom with the scroll wheel is much gentler and proportional to the scroll (touchpads no longer jump), and the time under the mouse stays in place while zooming.

## 0.4.1
- go2rtc config is written as block YAML so go2rtc can update it when a camera is added/changed via its API (the JSON file made go2rtc answer HTTP 400 and the NVR fell back to restarting go2rtc, pausing all recordings briefly). go2rtc's answer is now logged if it still refuses.

## 0.4.0
- **Live and Afspilning are one page: Video.** The wall shows every camera as pictures that refresh every ~2 s (stable, works for H.265 in every browser) – live, or from the recordings at the chosen time. Cameras without a recording at that time show "ingen optagelse".
- **Click a camera to select it:** the timeline and the event list then show only that camera; the wall still shows all. Click again, "Vis alle" or Esc to go back to all cameras.
- **Double-click (or ⤢) to fill the page** with one camera: real video for live and recordings, its own timeline; "← Videovæg" or Esc returns. If the browser cannot show the video (e.g. H.265), it switches to pictures by itself.
- Combined timeline for all cameras (recorded periods + all events). Playing on the wall moves all cameras forward together.
- Saving a camera no longer restarts the video service: only that camera is re-connected (before, every save paused all recordings for ~5 s).
- No more tracebacks in the log when the video service is briefly unavailable; an offline camera is logged once instead of every minute and retried less often (up to 5 min).
- New API: `api/frame?camera=&t=&w=` (picture from a recording), `api/coverage`.

## 0.3.3
- Camera cards update by themselves: right after "Gem" the card shows the picture and ✅ from the test; pictures refresh every 5 s and status changes are picked up without clicking.
- A changed camera forgets its old check result (no stale "forkert brugernavn") and is re-checked within seconds instead of waiting for the full round.

## 0.3.2
- Clearer camera form: the save button is greyed out until something has changed since the last save, and says what it does ("Tilføj kamera" / "Gem ændringer" → "Tester…" → "Gemmer…"). A status line shows *Ingen ændringer*, *● Ikke gemte ændringer* or *✓ Gemt*.
- "Test forbindelse" renamed to "Vis billede" (shows a picture without saving). Close asks before discarding unsaved changes; the selected camera is highlighted.
- Saving answers immediately; the camera restarts in the background.

## 0.3.1
- Fix: clicking another camera while "Gem" was testing made the next save overwrite the previous camera. The camera list is now locked while testing/saving, and the form can no longer be re-pointed after a save.
- Two cameras can no longer have the same IP address (the server refuses it with a clear message).
- Repair endpoint `POST api/config/rename {from,to}` gives a camera a new internal id; its recordings follow.

## 0.3.0
- Cameras are managed in the NVR itself (new **Kameraer** page) instead of the add-on configuration: add, edit, delete – changes apply immediately without restart.
- **Test forbindelse** (and Gem) shows a live picture from the camera with codec/resolution and substream status, or the reason it fails.
- Cameras from the 0.2.0 add-on configuration are imported on first start. Stored in `/data/cameras.json` (included in backups); passwords are never sent back to the browser.

## 0.2.0
- Shorter camera config: `host` (IP) + `type` (milesight/hikvision/reolink) instead of full RTSP URLs; `url`/`sub_url` still work and win if set.
- `name` is optional – the IP is used when it is empty.
- Camera check: every camera is tested at start and failing ones every 2 minutes. A Home Assistant notification ("NVR: x af y kameraer virker") lists ✅/❌ with the reason (wrong password, wrong path, not reachable) whenever a result changes – e.g. right after adding a camera. Status page shows the same.
- If a substream does not work, the video wall falls back to the main stream.

## 0.1.1
- `bridge_camera`: camera AI from ONVIF AI Bridge (HA event `onvif_ai_bridge_ai`) becomes NVR events (label "kamera-AI").
- go2rtc start errors are logged instead of crashing the task.

## 0.1.0
- First version: continuous/event recording via go2rtc + ffmpeg (copy) to network storage,
  video wall, timeline playback with events, events page with snapshots, retention by age and disk usage.

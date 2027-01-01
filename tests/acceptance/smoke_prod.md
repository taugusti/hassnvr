# Part 2 – smoke test on the real system (after installation)

Run by Claude through Home Assistant (ha-mcp `ha_manage_app slug=844b7461_hassnvr port=8099 path=...`) right after a
new version is installed – on every system where hassnvr is installed (Omøvænget: hass-omo, Vemmingbund: hass-vb).
Every item must pass. If one fails, Claude fixes it, makes a new release and runs part 1 and this smoke test again,
before reporting the release as done.

| ID | Check | Call | Expected |
|---|---|---|---|
| L1 | The version is the new one | `api/status` | `version` = the version in `config.yaml` |
| L2 | The cameras record | `api/cameras` | all active cameras `recorder.state = recording`, except known offline ones (currently Vest 10.99.98.52) |
| L3 | Camera check OK | `api/cameras` | `check.ok = true` for the same cameras |
| L4 | Events from HA connected | `api/status` | `events.connected = true` |
| L5 | Camera AI connected | `api/cameras` | every camera with camera AI switched on: `camera_ai.state = forbundet` (Omøvænget currently has camera AI switched off – the AI detector is used instead) |
| L6 | New recordings | `api/cameras` | `last` within 3 min for cameras recording all the time |
| L7 | Playback works | `api/segments?camera=<id>&start=…&end=…`, then `api/clip?path=<segment>&ss=10&n=1` | HTTP 200, video/mp4 (ftyp) |
| L8 | Live works | `api/live/<id>_sub.jpg` | HTTP 200, image/jpeg |
| L9 | No errors in the log | `ha_get_logs source=supervisor latest=true search=Traceback` | empty |
| L10 | The UI loads | `/` | HTTP 200, contains the version |
| L11 | Vemmingbund: Foscam motion | `api/status` | Foscam cameras: `camera_ai.<id>.state = forbundet` |
| L12 | Vemmingbund: cache in memory | `api/cameras` | with `cache_in_ram`: segments still move to the storage (L6) |
| L13 | No passwords to the browser | `api/config/cameras` | no `password=` with anything but `***` in `url`/`sub_url` |
| L14 | Vemmingbund: sensitivity and zones can be read | `api/config/cameras/<id>/motion` for every Foscam/ONVIF camera | `sensitivity` filled in and `zones` with the camera's grid (Foscam 10×10, Terrasse 22×18) |
| L15 | The cameras' clocks | `api/cameras` and a picture from each camera | `clock.state = ok`, and the time in the picture is right (except known offline ones) |
| L16 | The detector (only where `detector` is on) | `api/status` and the newest events | `detector.on = true`, `error` empty, `ms` under 2000, and new events have `ai` |
| L17 | Notifications: link and picture | Every automation that sends NVR notifications (now `automation.vildt_claude_tjek_af_ai_dyr_og_notifikation`); open its link in Chrome on the real HA, and fetch its picture | the link is `/app/844b7461_hassnvr#play=<camera>@<time>` (not `/hassio/ingress/…`, which gives 404), it opens the NVR zoomed in on the event with 👍/👎; the picture `/media/local/nvr/aidetektor/…` answers 200 image/jpeg |
| L18 | Animal notifications: only wild animals | Render the condition of `automation.vildt_claude_tjek_af_ai_dyr_og_notifikation` (the `husdyr` variable) with `ha_eval_template` for the answers: gruppe fugl / art "fugl (sandsynligvis krage)", art "sort fugl (sandsynligvis solsort)", kat, "huskat", hund, rådyr, "rotte eller mus", ræv, ukendt; and read the newest runs in its traces | cats, birds (also when the type is only in the free-text art), dogs and people give no notification; rådyr, rotter/mus, ræv and ukendt do |
| L19 | No passwords in the log | `ha_get_logs source=supervisor slug=844b7461_hassnvr latest=true search=password=` | every hit shows `password=***` (no hits is fine too) |

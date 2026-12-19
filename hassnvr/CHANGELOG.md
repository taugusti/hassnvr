# Changelog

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

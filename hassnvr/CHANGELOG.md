# Changelog

## 0.1.1
- `bridge_camera`: camera AI from ONVIF AI Bridge (HA event `onvif_ai_bridge_ai`) becomes NVR events (label "kamera-AI").
- go2rtc start errors are logged instead of crashing the task.

## 0.1.0
- First version: continuous/event recording via go2rtc + ffmpeg (copy) to network storage,
  video wall, timeline playback with events, events page with snapshots, retention by age and disk usage.

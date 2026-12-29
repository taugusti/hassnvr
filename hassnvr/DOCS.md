# hassnvr

NVR inside Home Assistant:

- **Recording** – each camera is copied (no re-encoding) into MP4 segments (default 60 s) on the
  storage share (`/media/nvr` = Settings → System → Storage → network storage "nvr", usage *Media*).
- **Video wall** – live view of all cameras (substream if configured), click for full-size main stream.
- **Playback** – 24 h timeline per camera with recordings and events; click/scroll to seek and zoom,
  play/pause, ±10 s, previous/next event, 0.5–16× speed, download the current clip.
- **Events** – Home Assistant entities (binary_sensor, input_boolean …) mark events: `on` starts,
  `off` ends. A snapshot is saved at the start. Events page shows all cameras with thumbnails.
- **Retention** – deletes recordings older than `retention_days`, and the oldest ones when the share is
  fuller than `max_disk_percent`.

One camera connection is shared by recording, live view and snapshots (go2rtc).

## Options

| Option | Meaning |
|---|---|
| `storage_path` | Where recordings go. Default `/media/nvr`. |
| `retention_days` | Delete recordings older than this. |
| `max_disk_percent` | Delete the oldest recordings when the share is fuller than this. |
| `segment_seconds` | Length of each recorded file. |
| `cache_in_ram` | Keep recordings in memory until they are moved to the share. Use it when Home Assistant runs from an SD card. |
| `set_camera_clock` | Check each camera's clock once an hour and set it when it is more than 5 s wrong (default on). For cameras without internet. |
| `detector` / `detector_url` | Ask the add-on *hassnvr detektor* whether there is a person or an animal in the picture when a camera reports motion (default off). Only marks the events. The address is only needed when the detector runs elsewhere. |
| `pre_event_seconds` / `post_event_seconds` | For `record: events` cameras: how much to keep around events. |
| `default_username` / `default_password` | Camera login used when a camera has none of its own. |

## Cameras

Cameras are added on the **Kameraer** page in the NVR (sidebar → NVR). Enter name (optional – the IP is used
if empty), IP address, type (Milesight / Hikvision / Reolink / other with RTSP URL), username and password.
**Test forbindelse** shows a picture from the camera and its resolution, or why it fails. **Gem** tests
and saves; recording starts immediately. Advanced: RTSP port, own stream URLs, events from HA entities,
camera name in ONVIF AI Bridge, audio, active.

Common stream paths: Milesight `/main` and `/sub`; Hikvision `/Streaming/Channels/101` and `/102`;
Reolink `/h264Preview_01_main` and `/h264Preview_01_sub`; Foscam `/videoMain` and `/videoSub` on port 88.

For Foscam and ONVIF cameras, the camera page also shows the camera's own motion sensitivity and "Blinde zoner …":
click or drag over the fields in the picture where motion is to be ignored. Both are stored in the camera.
Type ONVIF asks the camera for its addresses.

## Camera check

At start, and every 2 minutes for cameras that fail, each camera is tested. When a result changes
(for example right after a camera is added) a notification **"NVR: x af y kameraer virker"** appears in
Home Assistant with ✅ (codec and resolution) or ❌ and the reason: wrong username/password, wrong stream
path (check `type`), or camera not reachable. The Status page in the NVR shows the same.

## Notes

- The index (which file holds which time, events) is a SQLite database in the add-on's own `/data`,
  not on the share.
- If the share is unreachable, segments wait in a local cache (max 4 GB) and are moved when it is back.
- H.265 cameras play in browsers that support HEVC (Chrome/Edge on Windows with hardware support,
  Safari). H.264 plays everywhere.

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
| `pre_event_seconds` / `post_event_seconds` | For `record: events` cameras: how much to keep around events. |
| `default_username` / `default_password` | Camera login used when a camera has none of its own. |

Per camera:

| Option | Meaning |
|---|---|
| `name` | Display name (optional – the IP is used if empty). |
| `host` | Camera IP, e.g. `10.99.98.125`. |
| `type` | `milesight`, `hikvision` or `reolink` – sets the main/sub stream paths. |
| `rtsp_port` | Only if not 554. |
| `url` / `sub_url` | Optional full RTSP URLs (without login) for other cameras; win over host/type. |
| `username` / `password` | Camera login (else the defaults). |
| `record` | `continuous` (default), `events` (only keep segments near events) or `off` (live only). |
| `audio` | Record audio (converted to AAC). Default off. |
| `events` | Entities that mark events, comma separated, optional label: `binary_sensor.indkorsel_person=person, binary_sensor.carport_pir=bevægelse` |
| `bridge_camera` | Name of the camera in ONVIF AI Bridge (e.g. `Indkørsel AI`): its camera AI (person/vehicle) becomes events. Needs `fire_ha_events: true` in the bridge. |
| `enabled` | Set false to skip the camera. |

Common stream paths: Milesight `/main` and `/sub`; Hikvision `/Streaming/Channels/101` and `/102`;
Reolink `/h264Preview_01_main` and `/h264Preview_01_sub`.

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

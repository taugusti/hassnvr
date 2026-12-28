# Del 2 – røgtest på det rigtige system (efter installation)

Køres af Claude via Home Assistant (ha-mcp `ha_manage_app slug=844b7461_hassnvr port=8099 path=...`) lige efter
en ny version er installeret – på hvert system hvor hassnvr er installeret (Omøvænget: hass-omo, Vemmingbund: hass-vb). Hvert punkt skal være opfyldt; ellers meldes det til Thomas med det samme.

| ID | Tjek | Kald | Forventet |
|---|---|---|---|
| L1 | Versionen er den nye | `api/status` | `version` = versionen i `config.yaml` |
| L2 | Kameraerne optager | `api/cameras` | alle aktive kameraer `recorder.state = recording`, undtagen kendte offline (p.t. Vest 10.99.98.52) |
| L3 | Kameratjek OK | `api/cameras` | `check.ok = true` for de samme kameraer |
| L4 | Hændelser fra HA forbundet | `api/status` | `events.connected = true` |
| L5 | Kamera-AI forbundet | `api/status` | hvert kamera med kamera-AI: `camera_ai.<id>.state` er ikke `fejl` |
| L6 | Nye optagelser | `api/cameras` | `last` inden for 3 min for kameraer der optager hele tiden |
| L7 | Afspilning virker | `api/clip?camera=<et kamera>&t=<nu-120>` | HTTP 200, video (ftyp) |
| L8 | Live virker | `api/live/<stream>.jpg` for et kamera | HTTP 200, JPEG |
| L9 | Ingen fejl i loggen | `ha_get_logs` (add-on log siden start) | ingen `Traceback` |
| L10 | Brugerfladen indlæses | `/` | HTTP 200, indeholder versionen |
| L11 | Vemmingbund: Foscam-bevægelse | `api/status` | Foscam-kameraer: `camera_ai.<id>.state = forbundet` |
| L12 | Vemmingbund: cache i hukommelsen | `api/cameras` | med `cache_in_ram`: segmenter flyttes stadig til lageret (L6) |

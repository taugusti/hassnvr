# Del 2 – røgtest på det rigtige system (efter installation)

Køres af Claude via Home Assistant (ha-mcp `ha_manage_app slug=844b7461_hassnvr port=8099 path=...`) lige efter
en ny version er installeret – på hvert system hvor hassnvr er installeret (Omøvænget: hass-omo, Vemmingbund: hass-vb). Hvert punkt skal være opfyldt; ellers meldes det til Thomas med det samme.

| ID | Tjek | Kald | Forventet |
|---|---|---|---|
| L1 | Versionen er den nye | `api/status` | `version` = versionen i `config.yaml` |
| L2 | Kameraerne optager | `api/cameras` | alle aktive kameraer `recorder.state = recording`, undtagen kendte offline (p.t. Vest 10.99.98.52) |
| L3 | Kameratjek OK | `api/cameras` | `check.ok = true` for de samme kameraer |
| L4 | Hændelser fra HA forbundet | `api/status` | `events.connected = true` |
| L5 | Kamera-AI forbundet | `api/cameras` | hvert kamera med kamera-AI slået til: `camera_ai.state = forbundet` (Omøvænget har p.t. kamera-AI slået fra – AI-detektoren bruges i stedet) |
| L6 | Nye optagelser | `api/cameras` | `last` inden for 3 min for kameraer der optager hele tiden |
| L7 | Afspilning virker | `api/segments?camera=<id>&start=…&end=…`, derefter `api/clip?path=<segment>&ss=10&n=1` | HTTP 200, video/mp4 (ftyp) |
| L8 | Live virker | `api/live/<id>_sub.jpg` | HTTP 200, image/jpeg |
| L9 | Ingen fejl i loggen | `ha_get_logs source=supervisor latest=true search=Traceback` | tom |
| L10 | Brugerfladen indlæses | `/` | HTTP 200, indeholder versionen |
| L11 | Vemmingbund: Foscam-bevægelse | `api/status` | Foscam-kameraer: `camera_ai.<id>.state = forbundet` |
| L12 | Vemmingbund: cache i hukommelsen | `api/cameras` | med `cache_in_ram`: segmenter flyttes stadig til lageret (L6) |
| L13 | Ingen kodeord til browseren | `api/config/cameras` | ingen `password=` med andet end `***` i `url`/`sub_url` |
| L14 | Vemmingbund: følsomhed og zoner kan læses | `api/config/cameras/<id>/motion` for hvert Foscam-/ONVIF-kamera | `sensitivity` udfyldt og `zones` med kameraets gitter (Foscam 10×10, Terrasse 22×18) |
| L15 | Kameraernes ur | `api/cameras` og et billede fra hvert kamera | `clock.state = ok`, og tiden i billedet passer (undtagen kendte offline) |

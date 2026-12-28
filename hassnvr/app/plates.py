"""Number-plate log: when an event starts on a camera with "Læs nummerplader" on, the NVR takes three pictures
(about +1, +3 and +6 s), asks Home Assistant's AI Task (Claude) to read the plates, and adds plates that are not
the household's own to a to-do list in Home Assistant (default todo.nummerplader).

Replaces the HA automation "Nummerplader: log fremmede biler i indkørslen". Only the own driveway/carport
(TV-overvågningsloven § 1) – the prompt tells the AI to ignore the public road.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

import aiohttp

LOG = logging.getLogger("plates")
CORE = os.environ.get("HASSNVR_SUPERVISOR", "http://supervisor") + "/core/api"
PICTURE_DIR = os.environ.get("HASSNVR_PLATE_DIR", "/media/nummerplader")         # HA reads them as media-source://media_source/local/nummerplader/…
KEEP_DAYS = 30
QUIET = 20            # seconds: a new check for the same camera at most this often
MAX_PARALLEL = 3

INSTRUCTIONS = (
    "Tre billeder fra et kamera over en privat indkørsel/carport, taget ca. 1, 3 og 6 sekunder efter at en "
    "bevægelsessensor eller kameraets AI slog til. Det kan være mørkt, og bilerne kan være mørke (fx en mørkegrå "
    "Tesla Model 3) - se efter forlygter, baglygter, reflekser og former. Find nummerplader på biler der står eller "
    "kører PÅ INDKØRSLEN eller i carporten. Ignorer biler ude på den offentlige vej i baggrunden. Returnér kun "
    "plader hvor du kan læse alle tegn sikkert - gæt aldrig.")
STRUCTURE = {
    "plates": {"description": "Sikkert læste nummerplader, store bogstaver uden mellemrum, fx AB12345",
               "selector": {"text": {"multiple": True}}},
    "vehicles": {"description": "Antal køretøjer på indkørslen/i carporten", "selector": {"number": {}}},
    "beskrivelse": {"description": "Kort beskrivelse på dansk (max ca. 20 ord) af hvad der sker på billederne.",
                    "selector": {"text": {}}},
}


def normalise(plate: str) -> str:
    return "".join(ch for ch in str(plate).upper() if ch.isalnum())


def foreign(read: list, own: list[str]) -> list[str]:
    """Plates read by the AI that are not the household's own (at least 4 characters, no duplicates)."""
    owns = {normalise(p) for p in own if p}
    out: list[str] = []
    for p in read or []:
        q = normalise(p)
        if len(q) >= 4 and q not in owns and q not in out:
            out.append(q)
    return out


class Plates:
    def __init__(self, get_settings, rtsp_base: str = "rtsp://127.0.0.1:8554"):
        self.get_settings = get_settings
        self.rtsp_base = rtsp_base
        self.last: dict[str, float] = {}
        self.sem = asyncio.Semaphore(MAX_PARALLEL)
        self.recent: list[dict] = []          # last checks, newest first (shown in the UI / for debugging)

    def trigger(self, http: aiohttp.ClientSession, cam_id: str, source: str) -> None:
        now = time.time()
        if now - self.last.get(cam_id, 0) < QUIET:
            return
        self.last[cam_id] = now
        asyncio.create_task(self._check(http, cam_id, source))

    async def _frame(self, cam_id: str, path: str) -> bool:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
            "-i", f"{self.rtsp_base}/{cam_id}", "-frames:v", "1", "-q:v", "3", "-y", path,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(proc.wait(), 20)
        except asyncio.TimeoutError:
            proc.kill()
            return False
        return proc.returncode == 0 and os.path.exists(path)

    async def _call(self, http: aiohttp.ClientSession, domain: str, service: str, data: dict,
                    response: bool = False) -> dict:
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        url = f"{CORE}/services/{domain}/{service}" + ("?return_response" if response else "")
        async with http.post(url, json=data, headers={"Authorization": f"Bearer {token}"},
                             timeout=aiohttp.ClientTimeout(total=120)) as r:
            body = await r.json(content_type=None) if r.content_type == "application/json" else await r.text()
            if r.status != 200:
                raise RuntimeError(f"{domain}.{service}: HTTP {r.status} {str(body)[:200]}")
            return body if isinstance(body, dict) else {}

    async def _state(self, http: aiohttp.ClientSession, entity_id: str) -> str:
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        async with http.get(f"{CORE}/states/{entity_id}", headers={"Authorization": f"Bearer {token}"},
                            timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                return ""
            return (await r.json()).get("state", "")

    async def _check(self, http: aiohttp.ClientSession, cam_id: str, source: str) -> None:
        cfg = self.get_settings()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        os.makedirs(PICTURE_DIR, exist_ok=True)
        files = []
        async with self.sem:
            try:
                for i, wait in enumerate((1, 2, 3)):               # ≈ +1, +3, +6 s
                    await asyncio.sleep(wait)
                    p = f"{PICTURE_DIR}/{stamp}-{'abc'[i]}.jpg"
                    if await self._frame(cam_id, p):
                        files.append(p)
                if not files:
                    raise RuntimeError("intet billede fra kameraet")
                res = await self._call(http, "ai_task", "generate_data", {
                    "entity_id": cfg.plate_ai_task, "task_name": "nummerplade",
                    "instructions": INSTRUCTIONS, "structure": STRUCTURE,
                    "attachments": [{"media_content_id": "media-source://media_source/local/nummerplader/"
                                     + os.path.basename(f), "media_content_type": "image/jpeg"} for f in files],
                }, response=True)
                data = ((res.get("service_response") or {}).get("data")) or {}
                own = (await self._state(http, cfg.plate_own_entity)).split(",") if cfg.plate_own_entity else []
                new = foreign(data.get("plates") or [], own)
                for plate in new:
                    await self._call(http, "todo", "add_item", {
                        "entity_id": cfg.plate_todo, "item": f"{plate} – {time.strftime('%d/%m %H:%M')}",
                        "due_date": time.strftime("%Y-%m-%d"),
                        "description": f"Kamera {cam_id}, udløst af {source}. Billeder: {', '.join(files)}"})
                entry = {"at": time.time(), "camera": cam_id, "source": source, "plates": data.get("plates") or [],
                         "foreign": new, "vehicles": data.get("vehicles"), "text": data.get("beskrivelse", ""),
                         "pictures": files}
                LOG.info("plates %s (%s): read %s, logged %s – %s", cam_id, source, entry["plates"], new, entry["text"])
            except Exception as exc:  # noqa: BLE001
                entry = {"at": time.time(), "camera": cam_id, "source": source, "error": str(exc), "pictures": files}
                LOG.warning("plates %s: %s", cam_id, exc)
        self.recent = ([entry] + self.recent)[:50]

    async def cleanup_loop(self) -> None:
        """Pictures are kept 30 days."""
        while True:
            try:
                limit = time.time() - KEEP_DAYS * 86400
                for name in os.listdir(PICTURE_DIR) if os.path.isdir(PICTURE_DIR) else []:
                    p = os.path.join(PICTURE_DIR, name)
                    if os.path.isfile(p) and os.path.getmtime(p) < limit:
                        os.remove(p)
            except OSError as exc:
                LOG.debug("plate picture cleanup: %s", exc)
            await asyncio.sleep(3600)

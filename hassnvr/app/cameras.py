"""Camera list managed from the NVR UI, stored in /data/cameras.json (survives updates, part of backups)."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import threading

import camcheck
from settings import camera_urls, slugify, with_credentials

FIELDS = ("name", "host", "type", "rtsp_port", "url", "sub_url", "username", "password",
          "record", "audio", "events", "bridge_camera", "enabled", "camera_ai", "onvif_port", "plates")


class CameraStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._cams: list[dict] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self._cams = json.load(fh)

    def exists(self) -> bool:
        return os.path.exists(self.path)

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(c) for c in self._cams]

    def public(self) -> list[dict]:
        """For the UI: never send passwords back, only whether one is set."""
        out = []
        for c in self.list():
            c["has_password"] = bool(c.pop("password", ""))
            out.append(c)
        return out

    def get(self, cam_id: str) -> dict | None:
        return next((c for c in self.list() if c["id"] == cam_id), None)

    def _write(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._cams, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def replace_all(self, cams: list[dict]) -> None:
        with self._lock:
            self._cams = []
            used: set[str] = set()
            for c in cams:
                c = clean(c)
                c["id"] = c.get("id") or unique_id(display_name(c), used)
                used.add(c["id"])
                self._cams.append(c)
            self._write()

    def save(self, data: dict) -> dict:
        """Create (no id) or update (id). An empty password keeps the stored one."""
        data = clean(data)
        with self._lock:
            used = {c["id"] for c in self._cams}
            if data.get("id") and data["id"] in used:
                old = next(c for c in self._cams if c["id"] == data["id"])
                if not data.get("password") and old.get("password"):
                    data["password"] = old["password"]
                self._cams[self._cams.index(old)] = data
            else:
                data["id"] = unique_id(display_name(data), used)
                self._cams.append(data)
            self._write()
            return dict(data)

    def rename(self, old: str, new: str) -> bool:
        with self._lock:
            ids = {c["id"] for c in self._cams}
            if old not in ids or new in ids:
                return False
            for c in self._cams:
                if c["id"] == old:
                    c["id"] = new
            self._write()
            return True

    def delete(self, cam_id: str) -> bool:
        with self._lock:
            n = len(self._cams)
            self._cams = [c for c in self._cams if c["id"] != cam_id]
            if len(self._cams) != n:
                self._write()
                return True
            return False


def clean(c: dict) -> dict:
    out = {k: c[k] for k in FIELDS if k in c and c[k] not in (None, "")}
    if "id" in c and c["id"]:
        out["id"] = c["id"]
    for k in ("name", "host", "url", "sub_url", "username", "events", "bridge_camera"):
        if k in out:
            out[k] = str(out[k]).strip()
    for k in ("rtsp_port", "onvif_port"):
        if k in out:
            out[k] = int(out[k])
    for k in ("audio", "enabled", "camera_ai", "plates"):
        if k in out:
            out[k] = bool(out[k])
    return {k: v for k, v in out.items() if v not in (None, "")}


def display_name(c: dict) -> str:
    return c.get("name") or c.get("host") or "kamera"


def unique_id(name: str, used: set[str]) -> str:
    base = slugify(name)
    cid, n = base, 2
    while cid in used:
        cid, n = f"{base}_{n}", n + 1
    return cid


async def grab_frame(url: str) -> bytes | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-timeout", "15000000",
            "-i", url, "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "4", "-f", "image2", "-c:v", "mjpeg",
            "pipe:1", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 30)
        return out or None
    except (asyncio.TimeoutError, OSError):
        return None


async def test_camera(data: dict, stored: dict | None, default_user: str | None,
                      default_pw: str | None) -> dict:
    """Probe main (+ sub) stream and grab a picture. Uses the stored password if none is given."""
    c = clean(data)
    if stored and not c.get("password") and stored.get("password"):
        c["password"] = stored["password"]
    url, sub = camera_urls(c)
    if not url:
        return {"ok": False, "error": "angiv IP-adresse og type (eller en fuld RTSP-URL)"}
    user = c.get("username") or default_user
    pw = c.get("password") or default_pw
    full, full_sub = with_credentials(url, user, pw), with_credentials(sub, user, pw)
    res = await camcheck.probe(full)
    res["url"] = url
    if not res["ok"]:
        return res
    if sub:
        res["sub"] = await camcheck.probe(full_sub)
        res["sub"]["url"] = sub
    jpg = await grab_frame(full)
    if jpg:
        res["image"] = "data:image/jpeg;base64," + base64.b64encode(jpg).decode()
    return res

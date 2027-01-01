"""hassnvr – entry point: starts go2rtc, recorders, event listener, retention and the ingress web UI."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import os
import signal
import sys
import time

from urllib.parse import quote

import aiohttp
from aiohttp import web

import camcheck
import chunks
import streaminfo
import foscam_events
import onvif_events
import onvif_media
import plates as plates_mod
import cameras as cameras_mod
import clock as clock_mod
import go2rtc
import ha_events
import live as live_mod
import localaccess
import retention
import settings as settings_mod
import verify as verify_mod
import where as where_mod
import recorder as recorder_mod
from recorder import Recorder
from store import Store

LOG = logging.getLogger("hassnvr")
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
VERSION = os.environ.get("HASSNVR_VERSION", "dev")


class App:
    def __init__(self, options: dict, data_dir: str):
        self.options = options
        self.cams = cameras_mod.CameraStore(os.path.join(data_dir, "cameras.json"))
        self.ui_modes_file = os.path.join(data_dir, "uimodes.json")
        if not self.cams.exists():
            # first start of 0.3.0: take over cameras from the add-on configuration
            self.cams.replace_all(options.get("cameras") or [])
            LOG.info("imported %d cameras from the add-on configuration", len(self.cams.list()))
        self.cfg = self._build_settings()
        self.store = Store(os.path.join(data_dir, "hassnvr.db"))
        recorder_mod.configure_cache(self.cfg.cache_in_ram)
        self.recorders: dict[str, Recorder] = {}
        self.events = ha_events.HaEvents(self.cfg, self.store, self.snapshot)
        self.onvif = onvif_events.OnvifEvents(self._camera_motion)
        self.check = camcheck.CamCheck(self.cfg)
        self._events_task: asyncio.Task | None = None
        self._check_task: asyncio.Task | None = None
        self._apply_lock = asyncio.Lock()
        self.http: aiohttp.ClientSession | None = None
        self.started = time.time()
        self._frame_sem = asyncio.Semaphore(3)
        self.live = live_mod.Live()
        self.sinfo = streaminfo.StreamInfo()
        self.plates = plates_mod.Plates(lambda: self.cfg)
        self._h264_sem = asyncio.Semaphore(2)
        self._frame_cache: dict = {}
        self._pieces_cache: dict = {}
        self.where = where_mod.Where()
        self.local = localaccess.LocalAccess(data_dir)
        self.verify = verify_mod.Verifier(lambda: self.cfg, self.store)
        self.clocks = clock_mod.Clocks(lambda: self.cfg.cameras, lambda: self.cfg.set_camera_clock)

    async def _camera_motion(self, cam_id: str, on: bool) -> None:
        cam = next((c for c in self.cfg.cameras if c.id == cam_id), None)
        await self.events.apply_ai(cam_id, on, "bevægelse" if cam and cam.type == "foscam" else "kamera-AI")

    def _build_settings(self) -> settings_mod.Settings:
        return settings_mod.from_dict({**self.options, "cameras": self.cams.list()})

    # snapshots --------------------------------------------------------------
    async def snapshot(self, cam_id: str, ev_id: int) -> None:
        cam = next((c for c in self.cfg.cameras if c.id == cam_id), None)
        if not cam or not self.http:
            return
        if cam.plates:
            self.plates.trigger(self.http, cam_id, f"hændelse {ev_id}")
        rel = f"snapshots/{cam_id}/{time.strftime('%Y-%m-%d', time.gmtime())}/{ev_id}.jpg"
        dst = os.path.join(self.cfg.storage_path, rel)
        try:
            async with self.http.get(f"{go2rtc.API}/api/frame.jpeg", params={"src": cam.live_stream},
                                     timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    raise RuntimeError(f"HTTP {r.status}")
                data = await r.read()
            await asyncio.to_thread(_write, dst, data)
            self.store.set_snapshot(ev_id, rel)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("snapshot %s failed: %s", cam_id, exc)
        self.verify.trigger(cam, ev_id)

    # startup ----------------------------------------------------------------
    async def start(self) -> None:
        self.http = aiohttp.ClientSession()
        asyncio.create_task(go2rtc.run(lambda: self.cfg))
        await asyncio.sleep(2)
        self._start_recorders(self.cfg.cameras)
        self._restart_watchers()
        asyncio.create_task(retention.loop(lambda: self.cfg, self.store))
        asyncio.create_task(self.plates.cleanup_loop())
        asyncio.create_task(self.clocks.run())
        asyncio.create_task(self.verify.run(self.http))
        asyncio.create_task(self.sinfo.run(lambda: [s for c in self.cfg.cameras
                                                    for s in ([c.id, c.live_stream] if c.sub_url else [c.id])]))

    def _start_recorders(self, cams) -> None:
        for cam in cams:
            LOG.info("camera %s (%s): record=%s url=%s sub=%s events=%s", cam.name, cam.id, cam.record,
                     settings_mod.redact(cam.url), settings_mod.redact(cam.sub_url) or "-",
                     ", ".join(f"{e.entity_id}={e.label}" for e in cam.events) or "-")
            if cam.record == "off":
                continue
            rec = Recorder(cam, self.store, self.cfg.storage_path, self.cfg.segment_seconds,
                           f"{go2rtc.RTSP}/{cam.id}")
            self.recorders[cam.id] = rec
            asyncio.create_task(rec.run())

    def _restart_watchers(self) -> None:
        for t in (self._events_task, self._check_task):
            if t:
                t.cancel()
        self.events = ha_events.HaEvents(self.cfg, self.store, self.snapshot)
        old = self.check.results
        self.check = camcheck.CamCheck(self.cfg)
        self.check.results = {k: v for k, v in old.items() if any(c.id == k for c in self.cfg.cameras)}
        self._events_task = asyncio.create_task(self.events.run())
        self._check_task = asyncio.create_task(self.check.run(self.http))
        self.onvif.apply(self.cfg.cameras)

    async def apply_cameras(self) -> None:
        """Hot-apply the camera list: restart go2rtc and the recorders whose camera changed."""
        async with self._apply_lock:
            old = {c.id: c for c in self.cfg.cameras}
            self.cfg = self._build_settings()
            new = {c.id: c for c in self.cfg.cameras}
            changed = [cid for cid in old if cid not in new or old[cid] != new[cid]]
            for cid in changed:
                self.check.results.pop(cid, None)
                rec = self.recorders.pop(cid, None)
                if rec:
                    await rec.stop()
            go2rtc.write_config(self.cfg)  # used if go2rtc restarts later
            remove = [n for cid in changed for n in (cid, f"{cid}_sub", f"{cid}_h264")]
            add: dict[str, str] = {}
            for cid, cam in new.items():
                if cid in old and cid not in changed:
                    continue
                add[cid] = cam.url
                if cam.sub_url:
                    add[f"{cid}_sub"] = cam.sub_url
                add[f"{cid}_h264"] = go2rtc.h264_source(cid)
            if not await go2rtc.update_streams(self.http, add, remove):
                LOG.warning("go2rtc API update failed – restarting go2rtc")
                go2rtc.restart()
                await asyncio.sleep(2)
            self._start_recorders([c for cid, c in new.items() if cid not in old or cid in changed])
            self._restart_watchers()
            LOG.info("camera list applied: %d cameras (%d changed/removed)", len(new), len(changed))

    async def stop(self) -> None:
        await asyncio.gather(*(r.stop() for r in self.recorders.values()), return_exceptions=True)
        if self.http:
            await self.http.close()

    # web --------------------------------------------------------------------
    def routes(self) -> web.Application:
        app = web.Application(client_max_size=1024**2, middlewares=[self.local.middleware])
        app.add_routes([
            web.get("/api/local-ticket", self.api_local_ticket),
            web.get("/", self.index),
            web.get("/api/cameras", self.api_cameras),
            web.get("/api/status", self.api_status),
            web.get("/api/segments", self.api_segments),
            web.get("/api/events", self.api_events),
            web.post("/api/events/{id}/verdict", self.api_event_verdict),
            web.get("/api/events/near", self.api_event_near),
            web.get("/api/hours", self.api_hours),
            web.get("/api/coverage", self.api_coverage),
            web.get("/api/frame", self.api_frame),
            web.get("/api/live/ws", self.live_ws),
            web.get("/api/live/{stream}.mjpeg", self.live_mjpeg),
            web.get("/api/live/{stream}.jpg", self.live_jpg),
            web.get("/api/h264", self.h264),
            web.get("/api/keyframe", self.keyframe),
            web.get("/api/pieces", self.pieces),
            web.get("/api/where", self.api_where),
            web.get("/api/clip", self.clip),
            web.get("/api/diag/motion", self.diag_motion),
            web.post("/api/streaminfo", self.streaminfo_run),
            web.get("/api/ui-mode", self.ui_mode_get),
            web.post("/api/ui-mode", self.ui_mode_set),
            web.get("/api/config/cameras", self.cfg_list),
            web.post("/api/config/cameras", self.cfg_save),
            web.post("/api/config/test", self.cfg_test),
            web.delete("/api/config/cameras/{id}", self.cfg_delete),
            web.get("/api/config/cameras/{id}/motion", self.cfg_motion),
            web.post("/api/config/cameras/{id}/motion", self.cfg_motion),
            web.get("/api/config/cameras/{id}/clock", self.cfg_clock),
            web.post("/api/config/cameras/{id}/clock", self.cfg_clock),
            web.post("/api/config/rename", self.cfg_rename),
            web.get("/rec/{path:.+}", self.recording),
            web.get("/go2rtc/{tail:.*}", self.go2rtc_proxy),
            web.static("/static", WEB_DIR),
        ])
        return app

    async def index(self, _req: web.Request) -> web.Response:
        with open(os.path.join(WEB_DIR, "index.html"), encoding="utf-8") as fh:
            html = fh.read().replace("{{VERSION}}", VERSION)
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def api_cameras(self, _req: web.Request) -> web.Response:
        stats = self.store.camera_stats()
        out = []
        for cam in self.cfg.cameras:
            st = stats.get(cam.id, {})
            rec = self.recorders.get(cam.id)
            chk = self.check.results.get(cam.id)
            live = cam.live_stream
            if chk and chk.get("sub") and not chk["sub"].get("ok"):
                live = cam.id  # substream broken: show the main stream on the wall
            out.append({
                "id": cam.id, "name": cam.name, "record": cam.record,
                "host": settings_mod.host_of(cam.url), "check": chk,
                "live": live, "main": cam.id, "h264": f"{cam.id}_h264",
                "first": st.get("first"), "last": st.get("last"),
                "bytes": st.get("bytes") or 0, "segments": st.get("n") or 0,
                "recorder": rec.status() if rec else {"state": "off"},
                "events": [e.entity_id for e in cam.events],
                "camera_ai": self.onvif.status().get(cam.id),
                "clock": self.clocks.public(cam.id),
                "stream": {"main": self.sinfo.results.get(cam.id),
                           "sub": self.sinfo.results.get(cam.live_stream) if cam.sub_url else None,
                           "advice": streaminfo.advice(self.sinfo.results.get(cam.id), cam.id)},
            })
        return web.json_response(out)

    # camera configuration -----------------------------------------------------
    async def cfg_list(self, _req: web.Request) -> web.Response:
        return web.json_response({"cameras": self.cams.public(),
                                  "default_username": self.options.get("default_username") or "",
                                  "has_default_password": bool(self.options.get("default_password"))})

    async def cfg_test(self, req: web.Request) -> web.Response:
        data = await req.json()
        stored = self.cams.get(data.get("id", "")) if data.get("id") else None
        res = await cameras_mod.test_camera(data, stored, self.options.get("default_username"),
                                            self.options.get("default_password"))
        return web.json_response(res)

    async def cfg_save(self, req: web.Request) -> web.Response:
        data = await req.json()
        if not (data.get("host") or data.get("url")):
            return web.json_response({"error": "IP-adresse mangler"}, status=400)
        key = (data.get("host") or settings_mod.host_of(data.get("url") or "")).strip()
        for c in self.cams.list():
            other = (c.get("host") or settings_mod.host_of(c.get("url") or "")).strip()
            if c["id"] != data.get("id") and other == key:
                return web.json_response(
                    {"error": f"IP-adressen {key} bruges allerede af kameraet \"{c.get('name') or other}\""},
                    status=409)
        stored = self.cams.get(data.get("id", "")) if data.get("id") else None
        data = cameras_mod.unmask(data, stored)
        try:
            data = await cameras_mod.resolve_onvif(data, stored, self.options.get("default_username"),
                                                   self.options.get("default_password"))
        except Exception as exc:  # noqa: BLE001
            return web.json_response({"error": f"ONVIF: {str(exc) or 'kameraet svarer ikke'}"}, status=502)
        saved = self.cams.save(data)
        asyncio.create_task(self.apply_cameras())
        saved.pop("password", None)
        return web.json_response(saved)

    async def cfg_rename(self, req: web.Request) -> web.Response:
        """Repair: give a camera a new internal id (its recordings follow)."""
        data = await req.json()
        old, new = data.get("from", ""), settings_mod.slugify(data.get("to", ""))
        if not self.cams.rename(old, new):
            return web.json_response({"error": "unknown id or new id already used"}, status=400)
        rec = self.recorders.pop(old, None)
        if rec:
            await rec.stop()
        self.store.rename_camera(old, new)
        await self.apply_cameras()
        return web.json_response({"ok": True, "from": old, "to": new})

    async def cfg_motion(self, req: web.Request) -> web.Response:
        """GET: the camera's own motion settings. POST {"sensitivity": …, "cells": "1101…"}: change them in the
        camera itself; cells has one character per field of "zones", "0" = blind."""
        cam = next((c for c in self.cfg.cameras if c.id == req.match_info["id"]), None)
        if not cam:
            raise web.HTTPNotFound()
        value = cells = None
        if req.method == "POST" and req.can_read_body:
            body = await req.json()
            value, cells = (str(body[k]) if body.get(k) not in (None, "") else None for k in ("sensitivity", "cells"))
        try:
            fc = foscam_events.FoscamCamera(cam.id, cam.name, cam.url, cam.onvif_port, None)
            if cam.type == "foscam":
                res = await (fc.set_motion(value, cells) if req.method == "POST" else fc.motion_config())
            elif cam.type == "onvif":
                res = await onvif_media.motion_settings(fc.host, cam.onvif_port, fc.user, fc.password, value, cells)
            else:
                return web.json_response({"error": "kun for Foscam- og ONVIF-kameraer"}, status=400)
        except Exception as exc:  # noqa: BLE001
            return web.json_response({"error": str(exc) or exc.__class__.__name__}, status=502)
        if value is not None:
            LOG.info("%s: motion sensitivity in the camera set to %s", cam.name, value)
        if cells is not None:
            LOG.info("%s: blind zones in the camera changed: %d of %d fields are blind", cam.name, cells.count("0"), len(cells))
        return web.json_response(res)

    async def cfg_clock(self, req: web.Request) -> web.Response:
        """GET: read the camera's clock. POST: also set it if it is wrong."""
        cam = next((c for c in self.cfg.cameras if c.id == req.match_info["id"]), None)
        if not cam:
            raise web.HTTPNotFound()
        return web.json_response(await self.clocks.check(cam, change=req.method == "POST", force=True))

    async def cfg_delete(self, req: web.Request) -> web.Response:
        if not self.cams.delete(req.match_info["id"]):
            raise web.HTTPNotFound()
        asyncio.create_task(self.apply_cameras())
        return web.json_response({"ok": True})

    async def api_status(self, _req: web.Request) -> web.Response:
        return web.json_response({
            "version": VERSION,
            "uptime": time.time() - self.started,
            "disk": retention.disk_usage(self.cfg.storage_path),
            "storage": self.cfg.storage_path,
            "retention_days": self.cfg.retention_days,
            "max_disk_percent": self.cfg.max_disk_percent,
            "events": self.events.status(),
            "camera_ai": self.onvif.status(),
            "plates": self.plates.recent[:20],
            "live": self.live.status(),
            "detector": self.verify.status(),
        })

    def _kept(self, seg: dict, camera: str | None = None) -> bool:
        """For "record on events" cameras every minute is recorded, but minutes without an event are deleted a
        few minutes later. Those are never shown: playing them would end in a missing file."""
        cid = camera or seg.get("camera")
        cam = next((c for c in self.cfg.cameras if c.id == cid), None)
        if not cam or cam.record != "events":
            return True
        return self.store.has_event_overlap(cid, seg["start"], seg["end"],
                                            self.cfg.pre_event_seconds, self.cfg.post_event_seconds)

    async def api_segments(self, req: web.Request) -> web.Response:
        cam = req.query.get("camera", "")
        start, end = float(req.query.get("start", 0)), float(req.query.get("end", time.time()))
        return web.json_response([s for s in self.store.segments(cam, start, end) if self._kept(s, cam)])

    async def api_events(self, req: web.Request) -> web.Response:
        cam = req.query.get("camera") or None
        start = float(req.query.get("start", time.time() - 86400))
        end = float(req.query.get("end", time.time()))
        limit = min(int(req.query.get("limit", 500)), 2000)
        return web.json_response([verify_mod.info(e) for e in self.store.events(cam, start, end, limit)])

    async def api_event_verdict(self, req: web.Request) -> web.Response:
        """Mark an event as correct ("ok") or wrong ("fail"); null clears the mark."""
        try:
            ev_id = int(req.match_info["id"])
            body = await req.json()
        except (ValueError, json.JSONDecodeError):
            return web.json_response({"error": "bad request"}, status=400)
        verdict = body.get("verdict")
        if verdict not in ("ok", "fail", None):
            return web.json_response({"error": "verdict must be ok, fail or null"}, status=400)
        if not self.store.set_verdict(ev_id, verdict, time.time()):
            return web.json_response({"error": "no such event"}, status=404)
        LOG.info("event %s marked %s", ev_id, verdict)
        return web.json_response(verify_mod.info(self.store.event(ev_id)))

    async def api_event_near(self, req: web.Request) -> web.Response:
        try:
            cam, t = req.query["camera"], float(req.query["t"])
        except (KeyError, ValueError):
            return web.json_response({"error": "camera and t required"}, status=400)
        ev = self.store.event_near(cam, t, float(req.query.get("window", 120)))
        return web.json_response(ev or {}, status=200 if ev else 404)

    async def api_coverage(self, req: web.Request) -> web.Response:
        start, end = float(req.query.get("start", 0)), float(req.query.get("end", time.time()))
        return web.json_response(self.store.coverage(start, end, keep=self._kept))

    async def api_frame(self, req: web.Request) -> web.Response:
        """JPEG from a recording at time t: the nearest key frame at or before t (fast), or with exact=1
        the picture at t itself (decodes from the key frame; used when one camera is shown without video)."""
        cam, t = req.query.get("camera", ""), float(req.query.get("t", 0))
        w = max(160, min(int(req.query.get("w", 640)), 1920))
        exact = req.query.get("exact") == "1"
        seg = self.store.segment_at(cam, t)
        if not seg or not self._kept(seg, cam):
            return web.Response(status=404, text="no recording")
        key = (seg["path"], round(t - seg["start"], 1) if exact else round(t - seg["start"]), w, exact)
        hit = self._frame_cache.get(key)
        if hit is None:
            async with self._frame_sem:
                data, pts = await _extract_frame(os.path.join(self.cfg.storage_path, seg["path"]), t - seg["start"], w,
                                                 exact)
            if not data:
                return web.Response(status=404, text="no frame")
            hit = (data, seg["start"] + pts if pts is not None else t)
            self._frame_cache[key] = hit
            while len(self._frame_cache) > 300:
                self._frame_cache.pop(next(iter(self._frame_cache)))
        data, frame_time = hit
        # X-Frame-Time: the real time of the picture (nearest key frame at or before t)
        return web.Response(body=data, content_type="image/jpeg",
                            headers={"Cache-Control": "max-age=3600", "X-Frame-Time": f"{frame_time:.2f}"})

    def _stream_ok(self, stream: str) -> bool:
        return any(stream in (c.id, f"{c.id}_sub") for c in self.cfg.cameras)

    async def live_mjpeg(self, req: web.Request) -> web.StreamResponse:
        """Continuous picture stream (multipart/x-mixed-replace) for one camera."""
        stream = req.match_info["stream"]
        if not self._stream_ok(stream):
            raise web.HTTPNotFound()
        resp = web.StreamResponse(headers={
            "Content-Type": "multipart/x-mixed-replace; boundary=frame",
            "Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        await resp.prepare(req)
        last = 0.0
        try:
            while True:
                prod = self.live.get(stream)            # keeps the producer alive while we stream
                frame, last = await prod.next_frame(last, timeout=10)
                if frame is None:
                    continue
                await resp.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")
        except (ConnectionResetError, asyncio.CancelledError, RuntimeError):
            pass
        return resp

    async def live_ws(self, req: web.Request) -> web.WebSocketResponse:
        """One connection for the whole wall: the client sends {"streams": [...]}, the server pushes
        each new picture as a binary message: 2-byte header length, JSON header {"s": stream, "t": time}, JPEG."""
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=0)
        await ws.prepare(req)
        tasks: dict[str, asyncio.Task] = {}
        send_lock = asyncio.Lock()

        fps = {"v": live_mod.FPS}
        acks: dict[str, asyncio.Event] = {}

        async def pump(stream: str) -> None:
            last = 0.0
            ack = acks.setdefault(stream, asyncio.Event())
            ack.set()
            while not ws.closed:
                # flow control: wait until the browser has shown the previous picture, so a slow link or
                # phone gets fewer pictures instead of a growing delay
                try:
                    await asyncio.wait_for(ack.wait(), 4)
                except asyncio.TimeoutError:
                    pass
                prod = self.live.get(stream)
                frame, at = await prod.next_frame(last, timeout=10)
                if frame is None or ws.closed:
                    continue
                gap = 1 / max(1, fps["v"])
                if at - last < gap * 0.8:
                    await asyncio.sleep(gap - (at - last))
                    continue
                last = at
                ack.clear()
                head = json.dumps({"s": stream, "t": round(at, 2)}).encode()
                async with send_lock:
                    await ws.send_bytes(len(head).to_bytes(2, "big") + head + frame)

        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if "a" in data:                       # picture shown
                    ev = acks.get(data["a"])
                    if ev:
                        ev.set()
                    continue
                if "fps" in data:
                    fps["v"] = max(1, min(live_mod.FPS, int(data["fps"] or live_mod.FPS)))
                if "streams" not in data:
                    continue
                wanted = {x for x in data["streams"] if self._stream_ok(x)}
                for name in list(tasks):
                    if name not in wanted:
                        tasks.pop(name).cancel()
                for name in wanted:
                    if name not in tasks:
                        tasks[name] = asyncio.create_task(pump(name))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            for t in tasks.values():
                t.cancel()
        return ws

    # view mode (simple / advanced) per Home Assistant user – ingress tells us who is looking
    def _ui_modes(self) -> dict:
        try:
            with open(self.ui_modes_file, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    async def ui_mode_get(self, req: web.Request) -> web.Response:
        user = req.headers.get("X-Remote-User-Id", "")
        modes = self._ui_modes()
        return web.json_response({"user": user, "name": req.headers.get("X-Remote-User-Display-Name", ""),
                                  "mode": modes.get(user) if user else None, "all": modes if not user else None})

    async def ui_mode_set(self, req: web.Request) -> web.Response:
        data = await req.json()
        mode = data.get("mode")
        if mode not in ("simple", "advanced"):
            return web.json_response({"error": "mode skal være simple eller advanced"}, status=400)
        # from the UI: the signed-in user; without ingress (admin tools on the add-on port) a user_id may be given
        user = req.headers.get("X-Remote-User-Id") or data.get("user_id") or ""
        if not user:
            return web.json_response({"error": "ukendt bruger"}, status=400)
        modes = self._ui_modes()
        modes[user] = mode
        with open(self.ui_modes_file, "w", encoding="utf-8") as fh:
            json.dump(modes, fh)
        return web.json_response({"user": user, "mode": mode})

    async def streaminfo_run(self, _req: web.Request) -> web.Response:
        if not self.sinfo.running:
            self.sinfo.request()
        return web.json_response({"running": True})

    async def live_jpg(self, req: web.Request) -> web.Response:
        stream = req.match_info["stream"]
        if not self._stream_ok(stream):
            raise web.HTTPNotFound()
        prod = self.live.get(stream)
        frame, at = (prod.latest, prod.latest_at) if prod.latest and time.time() - prod.latest_at < 5 \
            else await prod.next_frame(prod.latest_at, timeout=12)
        if not frame:
            return web.Response(status=504, text=prod.error or "no picture yet")
        return web.Response(body=frame, content_type="image/jpeg",
                            headers={"Cache-Control": "no-store", "X-Frame-Time": f"{at:.2f}"})

    def _rec_path(self, rel: str) -> str:
        root = os.path.realpath(self.cfg.storage_path)
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            raise web.HTTPNotFound()
        return full

    async def keyframe(self, req: web.Request) -> web.Response:
        """Time (s, from the segment's start) of the last key frame at or before t – where a clip can start."""
        full = self._rec_path(req.query.get("path", ""))
        t = max(0.0, float(req.query.get("t", 0)))
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags",
            "-read_intervals", f"{max(0.0, t - 6):.2f}%{t + 0.05:.2f}", "-of", "csv=p=0", full,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await proc.communicate()
        kf = 0.0
        for ln in out.decode(errors="replace").splitlines():
            p = ln.split(",")
            try:
                pt = float(p[0])
            except (ValueError, IndexError):
                continue
            if len(p) > 1 and "K" in p[1] and pt <= t + 0.01:
                kf = max(kf, pt)
        return web.json_response({"t": round(kf, 3)})

    async def diag_motion(self, req: web.Request) -> web.Response:
        """Diagnostics: how many of a recording's frames actually differ (a camera can send 15 fps but repeat
        the same picture, e.g. with a long night exposure)."""
        full = self._rec_path(req.query.get("path", ""))
        secs = min(60.0, float(req.query.get("seconds", 20)))
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-nostdin", "-t", f"{secs}", "-i", full, "-an",
            "-vf", "scale=640:-2,mpdecimate=hi=64*4:lo=64*2:frac=0.1,showinfo", "-f", "null", "-",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        txt = err.decode(errors="replace")
        kept = len(re.findall(r"Parsed_showinfo[^\n]*\bn:\s*\d+", txt))
        total = re.findall(r"frame=\s*(\d+)", txt)
        times = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", txt)]
        return web.json_response({"seconds": secs, "distinct_frames": kept,
                                  "distinct_fps": round(kept / secs, 2) if secs else None,
                                  "last_frame_counter": int(total[-1]) if total else None,
                                  "distinct_times": [round(t, 2) for t in times[:40]]})

    async def api_where(self, req: web.Request) -> web.Response:
        """Where is the viewer: local / home (via Nabu Casa) / remote – see where.py."""
        if self.http:
            await self.where.refresh(self.http)
        ip = where_mod.client_ip(req.headers.get("X-Forwarded-For"), req.remote)
        res = {"where": where_mod.classify(ip, self.where.home_ip), "internal_url": self.where.internal_url,
               "local_port": localaccess.PORT, "back": req.headers.get("X-Hassnvr-Back") or None}
        LOG.debug("where: %s (xff=%s) -> %s", ip, req.headers.get("X-Forwarded-For"), res["where"])
        return web.json_response(res, headers={"Cache-Control": "no-store"})

    async def api_local_ticket(self, req: web.Request) -> web.Response:
        """Ingress only: a one-time link that opens the NVR alone on the local network (see localaccess.py)."""
        from urllib.parse import urlsplit
        user = req.headers.get("X-Remote-User-Id", "")
        if not user:
            return web.json_response({"error": "ukendt bruger"}, status=403)
        if self.http:
            await self.where.refresh(self.http)
        host = urlsplit(self.where.internal_url or "").hostname
        if not host:
            return web.json_response({"error": "Home Assistant har ingen lokal adresse"}, status=404)
        back = req.query.get("back", "")
        if not back.startswith("https://"):
            back = ""
        t = self.local.ticket(user, req.headers.get("X-Remote-User-Display-Name", ""), back)
        h = req.query.get("h", "")
        url = f"http://{host}:{localaccess.PORT}/local/login?t={t}" + (f"&h={quote(h)}" if h else "")
        return web.json_response({"url": url}, headers={"Cache-Control": "no-store"})

    async def pieces(self, req: web.Request) -> web.Response:
        """Key frames of one recording, so the browser can fetch it in small pieces (see chunks.py)."""
        full = self._rec_path(req.query.get("path", ""))
        key = (full, os.path.getmtime(full))
        hit = self._pieces_cache.get(key)
        if hit is None:
            try:
                hit = await chunks.probe(full)
            except (asyncio.TimeoutError, OSError) as exc:
                return web.json_response({"error": str(exc)}, status=500)
            self._pieces_cache[key] = hit
            while len(self._pieces_cache) > 200:
                self._pieces_cache.pop(next(iter(self._pieces_cache)))
        return web.json_response(hit, headers={"Cache-Control": "no-store"})

    async def clip(self, req: web.Request) -> web.StreamResponse:
        """A recorded segment from key frame ss on, copied (no re-encoding) as one sequential fragmented MP4.
        Plays at once in the browser instead of the browser hunting through the whole file to seek."""
        full = self._rec_path(req.query.get("path", ""))
        ss = max(0.0, float(req.query.get("ss", 0)))
        # n: number of video packets (a piece from one key frame up to the next piece's key frame)
        n = int(req.query.get("n", 0) or 0)
        resp = web.StreamResponse(headers={"Content-Type": "video/mp4", "Cache-Control": "no-store"})
        proc = await asyncio.create_subprocess_exec(
            *chunks.clip_cmd(full, ss, n),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            await resp.prepare(req)
            assert proc.stdout
            while True:
                chunk = await proc.stdout.read(256 * 1024)
                if not chunk:
                    break
                await resp.write(chunk)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if proc.returncode is None:
                proc.kill()
        return resp

    async def h264(self, req: web.Request) -> web.StreamResponse:
        """A recorded segment re-encoded to H.264 (1280 px) on the fly, from offset ss, as fragmented MP4."""
        rel = req.query.get("path", "")
        ss = max(0.0, float(req.query.get("ss", 0)))
        dur = float(req.query.get("t", 0) or 0)          # piece length; 0 = to the end of the file
        limit = ["-t", f"{dur:.3f}"] if dur > 0 else []
        # w: picture width – smaller on a slow connection (the browser asks for 640 when 1280 is too much)
        width = max(320, min(int(req.query.get("w", 1280) or 1280), 1280))
        maxrate = 3.0 if width >= 1280 else max(0.6, 3.0 * width / 1280)
        root = os.path.realpath(self.cfg.storage_path)
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            raise web.HTTPNotFound()
        resp = web.StreamResponse(headers={"Content-Type": "video/mp4", "Cache-Control": "no-store"})
        async with self._h264_sem:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss", f"{ss:.2f}", "-i", full, *limit,
                "-an", "-vf", f"scale={width}:-2", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-crf", "27", "-maxrate", f"{maxrate:.1f}M", "-bufsize", f"{2 * maxrate:.1f}M",
                "-g", "25", "-pix_fmt", "yuv420p",
                "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                await resp.prepare(req)
                while True:
                    chunk = await proc.stdout.read(65536)
                    if not chunk:
                        break
                    await resp.write(chunk)
            except (ConnectionResetError, asyncio.CancelledError, RuntimeError):
                pass
            finally:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
        return resp

    async def api_hours(self, req: web.Request) -> web.Response:
        return web.json_response(self.store.days(req.query.get("camera", "")))

    async def recording(self, req: web.Request) -> web.StreamResponse:
        rel = req.match_info["path"]
        root = os.path.realpath(self.cfg.storage_path)
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            raise web.HTTPNotFound()
        ctype = "image/jpeg" if full.endswith(".jpg") else "video/mp4"
        return web.FileResponse(full, headers={"Content-Type": ctype, "Cache-Control": "max-age=86400"})

    async def go2rtc_proxy(self, req: web.Request) -> web.StreamResponse:
        assert self.http
        tail = req.match_info["tail"]
        url = f"{go2rtc.API}/{tail}"
        if req.headers.get("Upgrade", "").lower() == "websocket":
            return await self._ws_proxy(req, url.replace("http://", "ws://"))
        try:
            async with self.http.get(url, params=req.query, timeout=aiohttp.ClientTimeout(total=20)) as r:
                body = await r.read()
                headers = {k: v for k, v in r.headers.items()
                           if k.lower() in ("content-type", "cache-control")}
                return web.Response(body=body, status=r.status, headers=headers)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            LOG.debug("go2rtc proxy %s: %s", tail, exc)
            return web.Response(status=502, text="video service unavailable")

    async def _ws_proxy(self, req: web.Request, url: str) -> web.WebSocketResponse:
        assert self.http
        client = web.WebSocketResponse(max_msg_size=0)
        await client.prepare(req)
        try:
            async with self.http.ws_connect(url, params=req.query, max_msg_size=0) as upstream:
                async def pump(src, dst):
                    async for msg in src:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await dst.send_str(msg.data)
                        elif msg.type == aiohttp.WSMsgType.BINARY:
                            await dst.send_bytes(msg.data)
                        else:
                            break
                tasks = [asyncio.create_task(pump(client, upstream)), asyncio.create_task(pump(upstream, client))]
                _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in pending:
                    t.cancel()
        except Exception as exc:  # noqa: BLE001
            LOG.debug("ws proxy: %s", exc)
        finally:
            await client.close()
        return client


def _frame_cmd(path: str, offset: float, width: int, exact: bool = False) -> list[str]:
    seek = ["-copyts"] if exact else ["-noaccurate_seek", "-skip_frame", "nokey", "-copyts"]
    return ["ffmpeg", "-hide_banner", "-loglevel", "info", *seek,
            "-ss", f"{max(0.0, offset):.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2,showinfo",
            "-q:v", "5", "-f", "image2", "-c:v", "mjpeg", "pipe:1"]


async def _extract_frame(path: str, offset: float, width: int,
                         exact: bool = False) -> tuple[bytes | None, float | None]:
    """Nearest key frame at or before offset (fast), or with exact the picture at offset itself (decoded from
    the key frame before it); also returns that frame's time in the file."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *_frame_cmd(path, offset, width, exact),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), 20)
        m = re.search(rb"pts_time:\s*(-?[0-9.]+)", err or b"")
        return (out or None), (float(m.group(1)) if m else None)
    except (asyncio.TimeoutError, OSError):
        return None, None


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


async def amain(options_path: str) -> None:
    with open(options_path, encoding="utf-8") as fh:
        options = json.load(fh)
    logging.getLogger().setLevel(str(options.get("log_level", "info")).upper())
    data_dir = os.environ.get("HASSNVR_DATA") or ("/data" if os.path.isdir("/data") else "/tmp")
    app = App(options, data_dir)
    cfg = app.cfg
    if not cfg.cameras:
        LOG.warning("no cameras yet – add them on the Kameraer page in the NVR")
    if not os.path.isdir(cfg.storage_path):
        LOG.error("storage path %s does not exist – is the network storage mounted?", cfg.storage_path)
    await app.start()
    runner = web.AppRunner(app.routes(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8099).start()              # ingress (Home Assistant checks the user)
    await web.TCPSite(runner, "0.0.0.0", localaccess.PORT).start()  # local network, session cookie (localaccess.py)
    LOG.info("hassnvr %s running: %d cameras, storage %s", VERSION, len(cfg.cameras), cfg.storage_path)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    LOG.info("stopping – flushing segments")
    await app.stop()
    await runner.cleanup()


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(settings_mod.RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    asyncio.run(amain(sys.argv[1] if len(sys.argv) > 1 else "/data/options.json"))


if __name__ == "__main__":
    main()

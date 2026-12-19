"""hassnvr – entry point: starts go2rtc, recorders, event listener, retention and the ingress web UI."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time

import aiohttp
from aiohttp import web

import camcheck
import go2rtc
import ha_events
import retention
import settings as settings_mod
from recorder import Recorder
from store import Store

LOG = logging.getLogger("hassnvr")
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
VERSION = os.environ.get("HASSNVR_VERSION", "dev")


class App:
    def __init__(self, cfg: settings_mod.Settings, db_path: str):
        self.cfg = cfg
        self.store = Store(db_path)
        self.recorders: dict[str, Recorder] = {}
        self.events = ha_events.HaEvents(cfg, self.store, self.snapshot)
        self.check = camcheck.CamCheck(cfg)
        self.http: aiohttp.ClientSession | None = None
        self.started = time.time()

    # snapshots --------------------------------------------------------------
    async def snapshot(self, cam_id: str, ev_id: int) -> None:
        cam = next((c for c in self.cfg.cameras if c.id == cam_id), None)
        if not cam or not self.http:
            return
        rel = f"snapshots/{cam_id}/{time.strftime('%Y-%m-%d', time.gmtime())}/{ev_id}.jpg"
        dst = os.path.join(self.cfg.storage_path, rel)
        try:
            async with self.http.get(f"{go2rtc.API}/api/frame.jpeg", params={"src": cam.live_stream},
                                     timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    LOG.debug("snapshot %s: HTTP %s", cam_id, r.status)
                    return
                data = await r.read()
            await asyncio.to_thread(_write, dst, data)
            self.store.set_snapshot(ev_id, rel)
        except Exception as exc:  # noqa: BLE001
            LOG.debug("snapshot %s failed: %s", cam_id, exc)

    # startup ----------------------------------------------------------------
    async def start(self) -> None:
        self.http = aiohttp.ClientSession()
        asyncio.create_task(go2rtc.run(self.cfg))
        await asyncio.sleep(2)
        for cam in self.cfg.cameras:
            LOG.info("camera %s (%s): record=%s url=%s sub=%s events=%s", cam.name, cam.id, cam.record,
                     settings_mod.redact(cam.url), settings_mod.redact(cam.sub_url) or "-",
                     ", ".join(f"{e.entity_id}={e.label}" for e in cam.events) or "-")
            if cam.record == "off":
                continue
            rec = Recorder(cam, self.store, self.cfg.storage_path, self.cfg.segment_seconds,
                           f"{go2rtc.RTSP}/{cam.id}")
            self.recorders[cam.id] = rec
            asyncio.create_task(rec.run())
        asyncio.create_task(self.events.run())
        asyncio.create_task(self.check.run(self.http))
        asyncio.create_task(retention.loop(self.cfg, self.store))

    async def stop(self) -> None:
        await asyncio.gather(*(r.stop() for r in self.recorders.values()), return_exceptions=True)
        if self.http:
            await self.http.close()

    # web --------------------------------------------------------------------
    def routes(self) -> web.Application:
        app = web.Application(client_max_size=1024**2)
        app.add_routes([
            web.get("/", self.index),
            web.get("/api/cameras", self.api_cameras),
            web.get("/api/status", self.api_status),
            web.get("/api/segments", self.api_segments),
            web.get("/api/events", self.api_events),
            web.get("/api/hours", self.api_hours),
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
                "live": live, "main": cam.id,
                "first": st.get("first"), "last": st.get("last"),
                "bytes": st.get("bytes") or 0, "segments": st.get("n") or 0,
                "recorder": rec.status() if rec else {"state": "off"},
                "events": [e.entity_id for e in cam.events],
            })
        return web.json_response(out)

    async def api_status(self, _req: web.Request) -> web.Response:
        return web.json_response({
            "version": VERSION,
            "uptime": time.time() - self.started,
            "disk": retention.disk_usage(self.cfg.storage_path),
            "storage": self.cfg.storage_path,
            "retention_days": self.cfg.retention_days,
            "max_disk_percent": self.cfg.max_disk_percent,
            "events": self.events.status(),
        })

    async def api_segments(self, req: web.Request) -> web.Response:
        cam = req.query.get("camera", "")
        start, end = float(req.query.get("start", 0)), float(req.query.get("end", time.time()))
        return web.json_response(self.store.segments(cam, start, end))

    async def api_events(self, req: web.Request) -> web.Response:
        cam = req.query.get("camera") or None
        start = float(req.query.get("start", time.time() - 86400))
        end = float(req.query.get("end", time.time()))
        limit = min(int(req.query.get("limit", 500)), 2000)
        return web.json_response(self.store.events(cam, start, end, limit))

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
        async with self.http.get(url, params=req.query) as r:
            body = await r.read()
            headers = {k: v for k, v in r.headers.items()
                       if k.lower() in ("content-type", "cache-control")}
            return web.Response(body=body, status=r.status, headers=headers)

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


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


async def amain(options_path: str) -> None:
    cfg = settings_mod.load(options_path)
    logging.getLogger().setLevel(cfg.log_level.upper())
    if not cfg.cameras:
        LOG.error("no cameras configured – add cameras in the add-on configuration")
    if not os.path.isdir(cfg.storage_path):
        LOG.error("storage path %s does not exist – is the network storage mounted?", cfg.storage_path)
    db_dir = "/data" if os.path.isdir("/data") else "/tmp"
    app = App(cfg, os.path.join(db_dir, "hassnvr.db"))
    await app.start()
    runner = web.AppRunner(app.routes(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8099).start()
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stdout)
    asyncio.run(amain(sys.argv[1] if len(sys.argv) > 1 else "/data/options.json"))


if __name__ == "__main__":
    main()

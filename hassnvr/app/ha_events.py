"""Turns Home Assistant entity states (binary_sensor / input_boolean …) into NVR events.

on  -> event starts (snapshot taken)
off -> event ends
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Awaitable, Callable

import aiohttp

from settings import Settings
from store import Store

LOG = logging.getLogger("ha_events")
WS_URL = os.environ.get("HASSNVR_SUPERVISOR", "http://supervisor") + "/core/websocket"
ACTIVE = {"on", "detected", "home", "open", "true"}
BRIDGE_EVENT = "onvif_ai_bridge_ai"


class HaEvents:
    def __init__(self, settings: Settings, store: Store,
                 snapshot: Callable[[str, int], Awaitable[None]]):
        self.settings = settings
        self.store = store
        self.snapshot = snapshot
        self.watch: dict[str, list[tuple[str, str]]] = {}
        for cam in settings.cameras:
            for src in cam.events:
                self.watch.setdefault(src.entity_id, []).append((cam.id, src.label))
        self.bridge: dict[str, list[str]] = {}
        for cam in settings.cameras:
            if cam.bridge_camera and not cam.camera_ai:     # the NVR reads the camera's AI itself
                self.bridge.setdefault(cam.bridge_camera.lower(), []).append(cam.id)
        self.open: dict[tuple[str, str], int] = {}
        self.connected = False
        self.last_error = ""

    async def run(self) -> None:
        if not self.watch and not self.bridge:
            LOG.info("no event entities configured")
            return
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            LOG.error("SUPERVISOR_TOKEN missing – events disabled")
            return
        self.store.close_dangling(time.time())
        backoff = 2
        while True:
            try:
                await self._session(token)
                backoff = 2
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)
                LOG.warning("HA websocket: %s – reconnecting in %ss", exc, backoff)
            self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)

    async def _session(self, token: str) -> None:
        async with aiohttp.ClientSession() as http, http.ws_connect(WS_URL, heartbeat=30) as ws:
            msg = await ws.receive_json()
            if msg.get("type") != "auth_required":
                raise RuntimeError(f"unexpected {msg}")
            await ws.send_json({"type": "auth", "access_token": token})
            msg = await ws.receive_json()
            if msg.get("type") != "auth_ok":
                raise RuntimeError(f"auth failed: {msg}")
            if self.watch:
                await ws.send_json({"id": 2, "type": "subscribe_entities", "entity_ids": sorted(self.watch)})
            if self.bridge:
                await ws.send_json({"id": 3, "type": "subscribe_events", "event_type": BRIDGE_EVENT})
            self.connected = True
            LOG.info("connected to Home Assistant, watching %d entities and %d bridge cameras",
                     len(self.watch), len(self.bridge))
            first = True
            async for raw in ws:
                if raw.type != aiohttp.WSMsgType.TEXT:
                    if raw.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
                    continue
                data = json.loads(raw.data)
                if data.get("type") == "result" and not data.get("success", True):
                    raise RuntimeError(f"subscribe failed: {data.get('error')}")
                if data.get("type") == "event" and data.get("id") == 2:
                    ev = data.get("event") or {}
                    for ent, st in (ev.get("a") or {}).items():
                        await self._apply(ent, st.get("s"), initial=first)
                    first = False
                    for ent, diff in (ev.get("c") or {}).items():
                        plus = diff.get("+") or {}
                        if "s" in plus:
                            await self._apply(ent, plus["s"])
                elif data.get("type") == "event" and data.get("id") == 3:
                    d = (data.get("event") or {}).get("data") or {}
                    await self._apply_bridge(str(d.get("camera", "")), bool(d.get("motion")))

    async def _apply(self, entity_id: str, state: str | None, initial: bool = False) -> None:
        if state is None:
            return
        active = str(state).lower() in ACTIVE
        now = time.time()
        for cam_id, label in self.watch.get(entity_id, []):
            key = (cam_id, entity_id)
            if active and key not in self.open:
                if initial:
                    continue  # already on at startup – do not invent a start time
                ev_id = self.store.open_event(cam_id, label, entity_id, now)
                self.open[key] = ev_id
                LOG.info("event start: %s %s (%s)", cam_id, label, entity_id)
                asyncio.create_task(self.snapshot(cam_id, ev_id))
            elif not active and key in self.open:
                self.store.close_event(self.open.pop(key), now)
                LOG.debug("event end: %s %s", cam_id, entity_id)

    async def _apply_bridge(self, camera: str, motion: bool) -> None:
        now = time.time()
        for cam_id in self.bridge.get(camera.lower(), []):
            key = (cam_id, "bridge:" + camera.lower())
            if motion and key not in self.open:
                ev_id = self.store.open_event(cam_id, "kamera-AI", key[1], now)
                self.open[key] = ev_id
                LOG.info("event start: %s kamera-AI (%s)", cam_id, camera)
                asyncio.create_task(self.snapshot(cam_id, ev_id))
            elif not motion and key in self.open:
                self.store.close_event(self.open.pop(key), now)

    async def apply_ai(self, cam_id: str, motion: bool, label: str = "kamera-AI") -> None:
        """Camera AI or motion (read from the camera by the NVR itself) -> one event while it is on."""
        now = time.time()
        key = (cam_id, "onvif-ai")
        if motion and key not in self.open:
            ev_id = self.store.open_event(cam_id, label, "kamera-AI", now)
            self.open[key] = ev_id
            LOG.info("event start: %s %s (from the camera)", cam_id, label)
            asyncio.create_task(self.snapshot(cam_id, ev_id))
        elif not motion and key in self.open:
            self.store.close_event(self.open.pop(key), now)

    def status(self) -> dict:
        return {"connected": self.connected, "entities": sorted(self.watch) + [f"bridge:{b}" for b in self.bridge], "open": len(self.open),
                "last_error": self.last_error}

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
WS_URL = "http://supervisor/core/websocket"
ACTIVE = {"on", "detected", "home", "open", "true"}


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
        self.open: dict[tuple[str, str], int] = {}
        self.connected = False
        self.last_error = ""

    async def run(self) -> None:
        if not self.watch:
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
            await ws.send_json({"id": 2, "type": "subscribe_entities", "entity_ids": sorted(self.watch)})
            self.connected = True
            LOG.info("connected to Home Assistant, watching %d entities", len(self.watch))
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

    def status(self) -> dict:
        return {"connected": self.connected, "entities": sorted(self.watch), "open": len(self.open),
                "last_error": self.last_error}

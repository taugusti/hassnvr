"""Is the viewer at home? Then the browser can switch from the Nabu Casa address to the local one.

A page on https://….ui.nabu.casa may not fetch video from http://<HA's own address> (mixed content /
private network access), so the switch is a change of the whole page's address. The client's IP comes from
X-Forwarded-For (Home Assistant's ingress passes it on; over Nabu Casa it is the client's public IP).
- private IP                  → already local
- the home's own public IP    → at home, but going out over Nabu Casa and back in → "home"
- anything else               → away
The home's public IP is looked up now and then (api.ipify.org, else checkip.amazonaws.com).
HA's internal URL comes from the Core API (/api/config).
"""
from __future__ import annotations

import ipaddress
import logging
import os
import time

import aiohttp

LOG = logging.getLogger("where")
CORE = os.environ.get("HASSNVR_SUPERVISOR", "http://supervisor") + "/core/api"
WS = os.environ.get("HASSNVR_SUPERVISOR", "http://supervisor") + "/core/websocket"
LOOKUP = ["https://api.ipify.org", "https://checkip.amazonaws.com"]
REFRESH = 900


def client_ip(xff: str | None, remote: str | None) -> str:
    """First address in X-Forwarded-For (the original client), else the peer."""
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    return remote or ""


def is_private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_private or a.is_loopback or a.is_link_local


def classify(ip: str, home_ip: str | None) -> str:
    if not ip:
        return "unknown"
    if is_private(ip):
        return "local"
    if home_ip and ip == home_ip:
        return "home"
    return "remote"


class Where:
    def __init__(self):
        self.home_ip: str | None = None
        self.internal_url: str | None = None
        self._at = 0.0

    async def refresh(self, http: aiohttp.ClientSession) -> None:
        if time.time() - self._at < REFRESH:
            return
        self._at = time.time()
        if os.environ.get("HASSNVR_HOME_IP"):                  # acceptance test
            self.home_ip = os.environ["HASSNVR_HOME_IP"]
        for url in ([] if self.home_ip and os.environ.get("HASSNVR_HOME_IP") else LOOKUP):
            try:
                async with http.get(url, timeout=aiohttp.ClientTimeout(total=5)) as r:
                    if r.status == 200:
                        ip = (await r.text()).strip()
                        ipaddress.ip_address(ip)
                        self.home_ip = ip
                        break
            except Exception as exc:  # noqa: BLE001
                LOG.debug("public IP via %s: %s", url, exc)
        token = os.environ.get("SUPERVISOR_TOKEN", "")
        if token:
            try:
                async with http.get(f"{CORE}/config", headers={"Authorization": f"Bearer {token}"},
                                    timeout=aiohttp.ClientTimeout(total=5)) as r:
                    if r.status == 200:
                        self.internal_url = ((await r.json()).get("internal_url") or "").rstrip("/") or None
            except Exception as exc:  # noqa: BLE001
                LOG.debug("internal URL: %s", exc)
            if not self.internal_url:
                # no internal URL set in HA: ask for the one HA works out itself (as its own frontend does)
                try:
                    async with http.ws_connect(WS, timeout=aiohttp.ClientWSTimeout(ws_close=5)) as ws:
                        await ws.receive_json(timeout=5)                       # auth_required
                        await ws.send_json({"type": "auth", "access_token": token})
                        if (await ws.receive_json(timeout=5)).get("type") == "auth_ok":
                            await ws.send_json({"id": 1, "type": "network/url"})
                            msg = await ws.receive_json(timeout=5)
                            url = ((msg.get("result") or {}).get("internal") or "").rstrip("/")
                            self.internal_url = url or None
                except Exception as exc:  # noqa: BLE001
                    LOG.debug("network/url: %s", exc)
            if not self.internal_url:
                self._at = time.time() - REFRESH + 60          # try again in a minute

"""Camera AI events straight from the cameras over ONVIF (replaces the separate ONVIF AI Bridge app).

For every camera with "Kameraets egen AI" switched on, the NVR keeps an ONVIF PullPoint subscription and
reads the camera's analytics events (Milesight: tns1:RuleEngine/MotionDetector/Motion = person/vehicle AI).
While any rule reports motion, the camera has an open "kamera-AI" event in the NVR.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import re
import time
import uuid
from typing import Awaitable, Callable
from urllib.parse import unquote, urlsplit

import aiohttp

from foscam_events import FoscamCamera

LOG = logging.getLogger("onvif_events")

AI_TOPICS = {"tns1:RuleEngine/MotionDetector/Motion"}
TRUE_VALUES = {"true", "1"}
SUB_SECONDS = 300          # PullPoint lifetime asked for (Milesight grants only 10 s by default)
RENEW_EVERY = 60
PULL_TIMEOUT = 20

NOTIF_RE = re.compile(r"<(?P<p>[\w.-]+:)?NotificationMessage\b[^>]*>.*?</(?P=p)?NotificationMessage>", re.S)
TOPIC_RE = re.compile(r"<(?P<p>[\w.-]+:)?Topic\b[^>]*>\s*(?P<t>[^<]+?)\s*</(?P=p)?Topic>", re.S)
SIMPLE_ITEM_RE = re.compile(r'<(?:[\w.-]+:)?SimpleItem\b[^>]*?Name="([^"]+)"[^>]*?Value="([^"]*)"')
SIMPLE_ITEM_RE2 = re.compile(r'<(?:[\w.-]+:)?SimpleItem\b[^>]*?Value="([^"]*)"[^>]*?Name="([^"]+)"')
ADDR_RE = re.compile(r"<(?:[\w.-]+:)?SubscriptionReference\b[^>]*>.*?<(?:[\w.-]+:)?Address\b[^>]*>\s*([^<\s]+)\s*<", re.S)
XADDR_EVENTS_RE = re.compile(r"<(?:[\w.-]+:)?Events\b[^>]*>.*?<(?:[\w.-]+:)?XAddr>\s*([^<\s]+)\s*<", re.S)
FAULT_RE = re.compile(r"<(?:[\w.-]+:)?(?:Text|faultstring)\b[^>]*>([^<]+)<", re.S)


def simple_items(xml: str) -> dict[str, str]:
    items = {n: v for n, v in SIMPLE_ITEM_RE.findall(xml)}
    for v, n in SIMPLE_ITEM_RE2.findall(xml):
        items.setdefault(n, v)
    return items


def parse_ai(body: str) -> list[tuple[str, bool]]:
    """(rule, state) for every AI notification in a PullMessages response."""
    out = []
    for m in NOTIF_RE.finditer(body):
        block = m.group(0)
        tm = TOPIC_RE.search(block)
        if not tm or tm.group("t").strip() not in AI_TOPICS:
            continue
        items = simple_items(block)
        value = next((items[k] for k in ("IsMotion", "State", "IsInside", "IsCrossed", "IsPeople", "IsVehicle")
                      if k in items), None)
        if value is None:
            continue
        out.append((items.get("Rule", "-"), value.strip().lower() in TRUE_VALUES))
    return out


def ws_security(user: str, password: str, skew: float = 0) -> str:
    """skew: seconds the camera's clock is ahead; some cameras refuse a login whose time does not match theirs."""
    nonce = os.urandom(16)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + skew))
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()
    u = user.replace("&", "&amp;").replace("<", "&lt;")
    return ('<wsse:Security s:mustUnderstand="1" '
            'xmlns:wsse="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd" '
            'xmlns:wsu="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
            f'<wsse:UsernameToken><wsse:Username>{u}</wsse:Username>'
            '<wsse:Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
            f'{digest}</wsse:Password>'
            '<wsse:Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
            f'{base64.b64encode(nonce).decode()}</wsse:Nonce>'
            f'<wsu:Created>{created}</wsu:Created></wsse:UsernameToken></wsse:Security>')


def envelope(user: str, password: str, body: str, action: str = "", to: str = "", skew: float = 0) -> str:
    addressing = ""
    if action:
        addressing = (f'<wsa:Action xmlns:wsa="http://www.w3.org/2005/08/addressing">{action}</wsa:Action>'
                      f'<wsa:MessageID xmlns:wsa="http://www.w3.org/2005/08/addressing">urn:uuid:{uuid.uuid4()}</wsa:MessageID>'
                      f'<wsa:To xmlns:wsa="http://www.w3.org/2005/08/addressing">{to}</wsa:To>')
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:tev="http://www.onvif.org/ver10/events/wsdl" '
            'xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2" '
            'xmlns:tds="http://www.onvif.org/ver10/device/wsdl">'
            f'<s:Header>{ws_security(user, password, skew)}{addressing}</s:Header>'
            f'<s:Body>{body}</s:Body></s:Envelope>')


class OnvifCamera:
    """One camera's PullPoint loop. Calls on_motion(cam_id, bool) when the combined AI state changes."""

    def __init__(self, cam_id: str, name: str, rtsp_url: str, port: int,
                 on_motion: Callable[[str, bool], Awaitable[None]]):
        u = urlsplit(rtsp_url)
        self.cam_id, self.name = cam_id, name
        self.host = u.hostname or ""
        self.user, self.password = unquote(u.username or ""), unquote(u.password or "")
        self.port = port
        self.on_motion = on_motion
        self.rules: dict[str, bool] = {}
        self.motion = False
        self.state = "starter"            # shown on the camera card
        self.last_error = ""
        self.last_event: float | None = None
        self.topics: dict[str, int] = {}      # topic -> messages received (shows the subscription is alive)
        self.pulls = 0

    async def _post(self, http: aiohttp.ClientSession, url: str, body: str, timeout: float = 15) -> str:
        async with http.post(url, data=body.encode(),
                             headers={"Content-Type": "application/soap+xml; charset=utf-8"},
                             timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            text = await r.text(errors="replace")
            if r.status != 200:
                f = FAULT_RE.search(text)
                raise RuntimeError(f"HTTP {r.status}" + (f": {f.group(1).strip()}" if f else ""))
            return text

    async def _event_xaddr(self, http: aiohttp.ClientSession) -> str:
        dev = f"http://{self.host}:{self.port}/onvif/device_service"
        body = '<tds:GetCapabilities><tds:Category>Events</tds:Category></tds:GetCapabilities>'
        text = await self._post(http, dev, envelope(self.user, self.password, body))
        m = XADDR_EVENTS_RE.search(text)
        if not m:
            raise RuntimeError("kameraet har ingen ONVIF-hændelsestjeneste")
        # cameras sometimes report their own (other) IP or port; always talk to the address we know
        x = urlsplit(m.group(1))
        return f"http://{self.host}:{x.port or self.port}{x.path}"

    async def _set(self, motion: bool) -> None:
        if motion != self.motion:
            self.motion = motion
            self.last_event = time.time()
            await self.on_motion(self.cam_id, motion)

    async def _session(self, http: aiohttp.ClientSession) -> None:
        events = await self._event_xaddr(http)
        body = (f'<tev:CreatePullPointSubscription><tev:InitialTerminationTime>PT{SUB_SECONDS}S'
                '</tev:InitialTerminationTime></tev:CreatePullPointSubscription>')
        text = await self._post(http, events, envelope(self.user, self.password, body))
        m = ADDR_RE.search(text)
        if not m:
            raise RuntimeError("kameraet gav ingen PullPoint-adresse")
        x = urlsplit(m.group(1))
        pull = f"http://{self.host}:{x.port or self.port}{x.path}" + (f"?{x.query}" if x.query else "")
        LOG.info("%s: subscribed to camera AI events (%s)", self.name, pull)
        self.state, self.last_error = "forbundet", ""
        last_renew = time.monotonic()
        try:
            while True:
                if time.monotonic() - last_renew > RENEW_EVERY:
                    rb = f'<wsnt:Renew><wsnt:TerminationTime>PT{SUB_SECONDS}S</wsnt:TerminationTime></wsnt:Renew>'
                    await self._post(http, pull, envelope(self.user, self.password, rb,
                                     "http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/RenewRequest", pull))
                    last_renew = time.monotonic()
                pb = (f'<tev:PullMessages><tev:Timeout>PT{PULL_TIMEOUT}S</tev:Timeout>'
                      '<tev:MessageLimit>100</tev:MessageLimit></tev:PullMessages>')
                text = await self._post(http, pull, envelope(
                    self.user, self.password, pb,
                    "http://www.onvif.org/ver10/events/wsdl/PullPointSubscription/PullMessagesRequest", pull),
                    timeout=PULL_TIMEOUT + 15)
                self.pulls += 1
                for m in NOTIF_RE.finditer(text):
                    tm = TOPIC_RE.search(m.group(0))
                    if tm:
                        t = tm.group("t").strip()
                        self.topics[t] = self.topics.get(t, 0) + 1
                for rule, state in parse_ai(text):
                    self.rules[rule] = state
                await self._set(any(self.rules.values()))
        finally:
            try:
                ub = '<wsnt:Unsubscribe/>'
                await self._post(http, pull, envelope(self.user, self.password, ub,
                                 "http://docs.oasis-open.org/wsn/bw-2/SubscriptionManager/UnsubscribeRequest", pull), 5)
            except Exception:  # noqa: BLE001
                pass

    async def run(self) -> None:
        backoff = 5
        async with aiohttp.ClientSession() as http:
            while True:
                try:
                    await self._session(http)
                    backoff = 5
                except asyncio.CancelledError:
                    await self._set(False)
                    raise
                except Exception as exc:  # noqa: BLE001
                    msg = str(exc) or exc.__class__.__name__
                    if msg != self.last_error:
                        LOG.warning("%s: camera AI events: %s – retrying", self.name, msg)
                    self.state, self.last_error = "fejl", msg
                    self.rules.clear()
                    await self._set(False)       # never leave an event open while blind
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 300)

    def status(self) -> dict:
        return {"state": self.state, "error": self.last_error, "motion": self.motion, "last_event": self.last_event,
                "rules": self.rules, "pulls": self.pulls, "topics": self.topics}


class OnvifEvents:
    """Runs one OnvifCamera (Foscam: FoscamCamera) per camera with camera AI on; restarted when the camera list changes."""

    def __init__(self, on_motion: Callable[[str, bool], Awaitable[None]]):
        self.on_motion = on_motion
        self.cams: dict[str, OnvifCamera] = {}
        self.tasks: dict[str, asyncio.Task] = {}

    def apply(self, cameras) -> None:
        want = {c.id: c for c in cameras if c.camera_ai}
        for cid in list(self.tasks):
            c = want.get(cid)
            old = self.cams[cid]
            if not c or c.url != old_url(old) or c.onvif_port != old.port or kind(c) is not type(old):
                self.tasks.pop(cid).cancel()
                self.cams.pop(cid)
        for cid, c in want.items():
            if cid in self.tasks:
                continue
            oc = kind(c)(c.id, c.name, c.url, c.onvif_port, self.on_motion)
            oc._url = c.url
            self.cams[cid] = oc
            self.tasks[cid] = asyncio.create_task(oc.run())

    def status(self) -> dict:
        return {cid: oc.status() for cid, oc in self.cams.items()}


def kind(c) -> type:
    return FoscamCamera if c.type == "foscam" else OnvifCamera


def old_url(oc) -> str:
    return getattr(oc, "_url", "")

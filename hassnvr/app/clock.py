"""Keeps the cameras' own clocks right (the time printed in the picture).

Cameras without internet cannot use NTP. Once an hour every camera's clock is read, and set from this machine's clock
when it is more than MAX_DRIFT seconds wrong. Foscam: the camera's CGI. All other types: ONVIF. Reolink answers over
ONVIF but ignores the time it is given there, so it is set through its own HTTP API.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import aiohttp

from foscam_events import FoscamCamera
from onvif_events import OnvifCamera, envelope

LOG = logging.getLogger("clock")
MAX_DRIFT = 5
CHECK_EVERY = float(os.environ.get("HASSNVR_CLOCK_EVERY", "3600"))      # seconds; the test uses a shorter time
RETRY_SET = 86400            # a camera that does not keep the time it is given is only tried once a day
TICK = min(60, CHECK_EVERY)
REOLINK_PORTS = (443, 80)     # newer firmware has only https switched on
SANE = 1767225600            # 2026-01-01: never hand out a time from a machine that has lost its own clock


def posix_tz() -> str:
    """This machine's time zone with its summer time rule, e.g. CET-1CEST,M3.5.0,M10.5.0/3 (last line of a tz file)."""
    for path in (f"/usr/share/zoneinfo/{os.environ.get('TZ') or '-'}", "/etc/localtime"):
        try:
            with open(path, "rb") as fh:
                rule = fh.read().rsplit(b"\n", 2)[-2].decode("ascii")
            if re.fullmatch(r"[A-Za-z<][\w<>+\-:,./]*", rule):
                return rule
        except (OSError, IndexError, UnicodeDecodeError):
            continue
    return fixed_tz()


def fixed_tz() -> str:
    """The offset right now without a rule; POSIX counts west as positive."""
    m = -utc_offset() // 60
    return f"GMT{'-' if m < 0 else '+'}{abs(m) // 60:02d}:{abs(m) % 60:02d}"


def utc_offset() -> int:
    return time.localtime().tm_gmtoff


def local_now() -> datetime:
    return datetime.fromtimestamp(time.time())


def utc_now() -> datetime:
    return datetime.fromtimestamp(time.time(), timezone.utc).replace(tzinfo=None)


def drift(camera: datetime | None, real: datetime) -> float | None:
    return None if camera is None else (camera - real).total_seconds()


class Clock:
    """What a camera's clock says. shown = seconds the time in the picture is ahead of the real local time."""

    def __init__(self, shown: float, ok: bool, raw: dict):
        self.shown, self.ok, self.raw = shown, ok, raw


# Foscam ---------------------------------------------------------------------------------------------------------
def _foscam_time(d: dict) -> datetime:
    try:
        return datetime(*(int(d[k]) for k in ("year", "mon", "day", "hour", "minute", "sec")))
    except (KeyError, ValueError):
        raise RuntimeError("kameraet viser ikke sit ur") from None


async def read_foscam(cam: FoscamCamera, http: aiohttp.ClientSession) -> Clock:
    d = await cam.call(http, "getSystemTime")
    off = drift(_foscam_time(d), local_now())
    # Foscam's guide does not say whether the time is local or UTC, so the camera is run at time zone 0 with the local
    # time: then the picture is right either way. Any other setting counts as "not set by us yet".
    ours = d.get("timeSource") == "1" and d.get("timeZone") == "0" and d.get("isDst", "0") == "0"
    return Clock(off, ours and abs(off) <= MAX_DRIFT, {k: v for k, v in d.items() if k != "result"})


async def set_foscam(cam: FoscamCamera, http: aiohttp.ClientSession, _attempt: int) -> None:
    d = await cam.call(http, "getSystemTime")
    n = local_now() + timedelta(seconds=0.5)
    keep = {k: d[k] for k in ("ntpServer", "dateFormat", "timeFormat") if k in d}
    await cam.call(http, "setSystemTime", timeSource="1", **keep, timeZone="0", isDst="0", dst="0", year=str(n.year),
                   mon=str(n.month), day=str(n.day), hour=str(n.hour), minute=str(n.minute), sec=str(n.second))


# ONVIF ----------------------------------------------------------------------------------------------------------
def _tag(name: str, text: str) -> str | None:
    m = re.search(rf"<(?:[\w.-]+:)?{name}\b[^>]*>(.*?)</(?:[\w.-]+:)?{name}>", text, re.S)
    return m.group(1).strip() if m else None


def parse_onvif_time(text: str, name: str) -> datetime | None:
    block = _tag(name, text)
    try:
        return datetime(*(int(_tag(k, block)) for k in ("Year", "Month", "Day", "Hour", "Minute", "Second")))
    except (TypeError, ValueError):
        return None


async def _onvif(cam: OnvifCamera, http: aiohttp.ClientSession, body: str, skew: float = 0) -> str:
    return await cam._post(http, f"http://{cam.host}:{cam.port}/onvif/device_service",
                           envelope(cam.user, cam.password, body, skew=skew))


async def read_onvif(cam: OnvifCamera, http: aiohttp.ClientSession) -> Clock:
    text = await _onvif(cam, http, "<tds:GetSystemDateAndTime/>")
    utc, local = parse_onvif_time(text, "UTCDateTime"), parse_onvif_time(text, "LocalDateTime")
    if not utc and not local:
        raise RuntimeError("kameraet viser ikke sit ur")
    off = drift(local, local_now()) if local else drift(utc, utc_now())
    return Clock(off, abs(off) <= MAX_DRIFT, {
        "source": _tag("DateTimeType", text), "timezone": _tag("TZ", text), "daylight": _tag("DaylightSavings", text),
        "utc": utc.isoformat() if utc else None, "local": local.isoformat() if local else None,
        "utc_drift": drift(utc, utc_now())})


async def set_onvif(cam: OnvifCamera, http: aiohttp.ClientSession, attempt: int) -> None:
    """attempt 0: the time zone with its summer time rule; 1: only today's offset; 2: time zone 0 and the local time
    (for cameras that ignore the time zone or mix up UTC and local time)."""
    tz = (posix_tz, fixed_tz, lambda: "GMT+00:00")[attempt]()
    n = (local_now() if attempt == 2 else utc_now()) + timedelta(seconds=0.5)
    dst = "true" if attempt == 0 and time.localtime().tm_isdst > 0 else "false"
    body = ('<tds:SetSystemDateAndTime xmlns:tt="http://www.onvif.org/ver10/schema"><tds:DateTimeType>Manual</tds:DateTimeType>'
            f"<tds:DaylightSavings>{dst}</tds:DaylightSavings><tds:TimeZone><tt:TZ>{tz}</tt:TZ></tds:TimeZone><tds:UTCDateTime>"
            f"<tt:Time><tt:Hour>{n.hour}</tt:Hour><tt:Minute>{n.minute}</tt:Minute><tt:Second>{n.second}</tt:Second></tt:Time>"
            f"<tt:Date><tt:Year>{n.year}</tt:Year><tt:Month>{n.month}</tt:Month><tt:Day>{n.day}</tt:Day></tt:Date>"
            "</tds:UTCDateTime></tds:SetSystemDateAndTime>")
    try:
        await _onvif(cam, http, body)
    except RuntimeError:
        # the login carries a timestamp, and a camera whose clock is wrong may refuse ours: use the camera's own time
        skew = (await read_onvif(cam, http)).raw["utc_drift"]
        if not skew or abs(skew) <= MAX_DRIFT:
            raise
        await _onvif(cam, http, body, skew)


# Reolink --------------------------------------------------------------------------------------------------------
async def set_reolink(cam: OnvifCamera, http: aiohttp.ClientSession, _attempt: int) -> None:
    """Only the time itself is changed; the camera's time zone, summer time rule and formats are sent back as read."""
    base, token = "", "null"

    async def cmd(name: str, param: dict) -> dict:
        async with http.post(f"{base}/cgi-bin/api.cgi", params={"cmd": name, "token": token}, ssl=False,
                             json=[{"cmd": name, "action": 0, "param": param}], timeout=aiohttp.ClientTimeout(total=10)) as r:
            res = (await r.json(content_type=None))[0]
        if res.get("code") != 0:
            raise RuntimeError(f"Reolink {name}: {(res.get('error') or {}).get('detail') or 'afvist af kameraet'}")
        return res.get("value") or {}

    for port in REOLINK_PORTS:
        base = f"{'https' if port == 443 else 'http'}://{cam.host}:{port}"
        try:
            login = await cmd("Login", {"User": {"Version": "0", "userName": cam.user, "password": cam.password}})
            break
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            continue
    else:
        raise RuntimeError("Reolink: http(s) er slået fra i kameraet")
    token = login["Token"]["name"]
    try:
        cfg = await cmd("GetTime", {})
        n = local_now() + timedelta(seconds=0.5)
        cfg["Time"].update(year=n.year, mon=n.month, day=n.day, hour=n.hour, min=n.minute, sec=n.second)
        await cmd("SetTime", {k: cfg[k] for k in ("Dst", "Time") if k in cfg})
    finally:
        try:
            await cmd("Logout", {})        # a camera only has room for a few logins
        except Exception:  # noqa: BLE001
            pass


# all cameras ----------------------------------------------------------------------------------------------------
class Clocks:
    def __init__(self, cameras, enabled):
        self.cameras, self.enabled = cameras, enabled      # callables: the camera list and the setting can change
        self.status: dict[str, dict] = {}

    async def check(self, cam, change: bool = True, force: bool = False) -> dict:
        """Read one camera's clock and, with change, set it when it is wrong. Never raises."""
        st = self.status.setdefault(cam.id, {})
        old_error = st.get("error")
        foscam = cam.type == "foscam"
        c = (FoscamCamera if foscam else OnvifCamera)(cam.id, cam.name, cam.url, cam.onvif_port, None)
        read, put = (read_foscam, set_foscam) if foscam else (read_onvif, set_reolink if cam.type == "reolink" else set_onvif)
        try:
            async with aiohttp.ClientSession() as http:
                now = await read(c, http)
                before = now.shown
                if not now.ok and change:
                    if time.time() < SANE:
                        raise RuntimeError("Home Assistants eget ur er forkert")
                    if not force and time.time() - st.get("tried", 0) < RETRY_SET and st.get("gave_up"):
                        raise RuntimeError(old_error or "kameraet beholdt ikke tiden")
                    st["tried"] = time.time()
                    for attempt in range(3 if put is set_onvif else 1):
                        await put(c, http, attempt)
                        await asyncio.sleep(1)
                        now = await read(c, http)
                        if now.ok:
                            break
                    st["gave_up"] = not now.ok
                    if not now.ok:
                        raise RuntimeError(f"kameraet beholdt ikke tiden (går {human(now.shown)} forkert)")
                    st.update(set_at=time.time(), was=round(before, 1))
                    LOG.info("%s: camera clock set (was %s wrong)", cam.name, human(before))
                st.update(state="ok" if now.ok else "wrong", drift=round(now.shown, 1), error="", raw=now.raw)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc) or exc.__class__.__name__
            if isinstance(exc, asyncio.TimeoutError):
                msg = "kameraet svarer ikke"
            elif isinstance(exc, aiohttp.ClientError):
                msg = f"kameraet svarer ikke på port {cam.onvif_port}"
            if msg != old_error:
                LOG.warning("%s: camera clock: %s", cam.name, msg)
            st.update(state="fejl", error=msg)
        st["checked"] = time.time()
        return st

    async def run(self) -> None:
        while True:
            cams = list(self.cameras()) if self.enabled() else []
            for gone in set(self.status) - {c.id for c in cams}:
                self.status.pop(gone)
            due = [c for c in cams if time.time() - self.status.get(c.id, {}).get("checked", 0) >= CHECK_EVERY]
            await asyncio.gather(*(self.check(c) for c in due))
            await asyncio.sleep(TICK)

    def public(self, cam_id: str) -> dict | None:
        st = self.status.get(cam_id)
        return {k: st.get(k) for k in ("state", "error", "drift", "set_at", "was", "checked")} if st else None


def human(seconds: float) -> str:
    s = abs(seconds)
    for size, one, many in ((365.25 * 86400, "år", "år"), (86400, "dag", "dage"), (3600, "time", "timer"), (60, "minut", "minutter")):
        if s >= size:
            n = round(s / size)
            return f"{n} {one if n == 1 else many}"
    return f"{round(s)} sekunder"

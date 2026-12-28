"""Motion from Foscam cameras, which have no ONVIF events: asks the camera's own CGI every few seconds.

getDevState -> motionDetectAlarm: 0 = motion detection is off, 1 = on and quiet, 2 = motion now.
The CGI wants the login in the address, so addresses must never be logged or shown.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Awaitable, Callable
from urllib.parse import unquote, urlsplit

import aiohttp

LOG = logging.getLogger("foscam_events")
POLL_SECONDS = 2
FIELD_RE = re.compile(r"<(\w+)>([^<]*)</\1>")
ALWAYS = 2 ** 48 - 1        # one bit per half hour of the day
ERRORS = {"-1": "ugyldig forespørgsel", "-2": "forkert brugernavn eller kodeord", "-3": "brugeren har ikke adgang (kræver administrator)",
          "-4": "kameraet kunne ikke udføre kommandoen", "-5": "timeout i kameraet"}


def parse(text: str) -> dict[str, str]:
    return {k: v.strip() for k, v in FIELD_RE.findall(text)}


def enabled_config(cfg: dict[str, str]) -> dict[str, str]:
    """The camera's own motion settings with detection switched on. Everything the user has set is kept;
    only an empty schedule or an empty detection area (which would never trigger) is filled in."""
    out = {k: v for k, v in cfg.items() if k != "result"}
    out["isEnable"] = "1"
    sched = [f"schedule{i}" for i in range(7)]
    if all(out.get(k, "0") in ("", "0") for k in sched):
        out.update({k: str(ALWAYS) for k in sched})
    areas = [k for k in out if re.fullmatch(r"area\d", k)]
    if areas and all(out[k] in ("", "0") for k in areas):
        out.update({k: "1023" for k in areas})
    valid = [k for k in out if re.fullmatch(r"valid\d", k)]
    if valid and all(out[k] in ("", "0") for k in valid):
        out.update({"valid1": "1", "x1": "0", "y1": "0", "width1": "10000", "height1": "10000"})
    return out


# the camera's own numbers, from least to most sensitive
LEVELS = {"4": "Lavest", "3": "Lavere", "0": "Lav", "1": "Mellem", "2": "Høj"}


def sensitivity_keys(cfg: dict[str, str]) -> list[str]:
    """One for the whole picture, or one per detection area that is in use."""
    if "sensitivity" in cfg:
        return ["sensitivity"]
    return [k for k in cfg if re.fullmatch(r"sensitivity\d", k) and cfg.get("valid" + k[-1], "1") == "1"]


AREA = 10       # area0–area9 are the rows from the top; in each, bit 0 is the leftmost of 10 columns


def zones(cfg: dict[str, str]) -> dict | None:
    """The detection area as {"cols", "rows", "cells"}: cells is one character per field, row by row from the
    top left, "1" = watched, "0" = blind. None for models that use rectangles instead of the grid."""
    if not all(cfg.get(f"area{r}", "").isdigit() for r in range(AREA)):
        return None
    return {"cols": AREA, "rows": AREA,
            "cells": "".join(str(int(cfg[f"area{r}"]) >> c & 1) for r in range(AREA) for c in range(AREA))}


def check_cells(cells: str, cols: int, rows: int) -> str:
    if len(cells) != cols * rows or set(cells) - {"0", "1"}:
        raise RuntimeError(f"zonerne passer ikke til kameraets {cols}×{rows} felter")
    if "1" not in cells:
        raise RuntimeError("mindst ét felt skal være aktivt")
    return cells


def area_fields(cells: str) -> dict[str, str]:
    check_cells(cells, AREA, AREA)
    return {f"area{r}": str(sum(1 << c for c in range(AREA) if cells[r * AREA + c] == "1")) for r in range(AREA)}


def describe(cfg: dict[str, str]) -> dict:
    keys = sensitivity_keys(cfg)
    return {"zones": zones(cfg), "enabled": cfg.get("isEnable") == "1", "sensitivity": cfg.get(keys[0]) if keys else None,
            "choices": [[k, v] for k, v in LEVELS.items()], "raw": {k: v for k, v in cfg.items() if k != "result"}}


class FoscamCamera:
    """Same interface as onvif_events.OnvifCamera."""

    def __init__(self, cam_id: str, name: str, rtsp_url: str, port: int,
                 on_motion: Callable[[str, bool], Awaitable[None]] | None):
        u = urlsplit(rtsp_url)
        self.cam_id, self.name, self.port = cam_id, name, port
        self.host = u.hostname or ""
        self.user, self.password = unquote(u.username or ""), unquote(u.password or "")
        self.on_motion = on_motion
        self.motion = False
        self.state, self.last_error = "starter", ""
        self.last_event: float | None = None
        self.polls = 0

    async def call(self, http: aiohttp.ClientSession, cmd: str, **params: str) -> dict[str, str]:
        try:
            async with http.get(f"http://{self.host}:{self.port}/cgi-bin/CGIProxy.fcgi",
                                params={"cmd": cmd, **params, "usr": self.user, "pwd": self.password},
                                timeout=aiohttp.ClientTimeout(total=10)) as r:
                text, status = await r.text(errors="replace"), r.status
        except asyncio.TimeoutError:
            raise RuntimeError("kameraet svarer ikke (timeout)") from None
        except aiohttp.ClientError as exc:      # never pass the text on: it can hold the address with the login
            raise RuntimeError(f"kameraet svarer ikke ({exc.__class__.__name__})") from None
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        res = parse(text)
        if res.get("result") != "0":
            raise RuntimeError(ERRORS.get(res.get("result", ""), f"uventet svar på {cmd}"))
        return res

    async def _set(self, motion: bool) -> None:
        if motion != self.motion:
            self.motion, self.last_event = motion, time.time()
            if self.on_motion:
                await self.on_motion(self.cam_id, motion)

    async def run(self) -> None:
        backoff = 5
        async with aiohttp.ClientSession() as http:
            while True:
                try:
                    val = (await self.call(http, "getDevState")).get("motionDetectAlarm")
                    self.polls += 1
                    backoff = 5
                    if val == "0":
                        self.state, self.last_error = "fejl", "bevægelsesdetektering er slået fra i kameraet"
                    elif val not in ("1", "2"):
                        self.state, self.last_error = "fejl", "kameraet melder ikke bevægelse"
                    else:
                        self.state, self.last_error = "forbundet", ""
                    await self._set(val == "2")
                    await asyncio.sleep(POLL_SECONDS if val in ("1", "2") else 30)
                except asyncio.CancelledError:
                    await self._set(False)
                    raise
                except Exception as exc:  # noqa: BLE001
                    msg = str(exc) or exc.__class__.__name__
                    if msg != self.last_error:
                        LOG.warning("%s: motion: %s – retrying", self.name, msg)
                    self.state, self.last_error = "fejl", msg
                    await self._set(False)       # never leave an event open while blind
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 300)

    async def _config(self, http: aiohttp.ClientSession) -> tuple[str, dict[str, str]]:
        """(command suffix, the camera's motion settings). Newer models use the ...Config1 commands."""
        error = None
        for suffix in ("1", ""):
            try:
                cfg = await self.call(http, f"getMotionDetectConfig{suffix}")
            except RuntimeError as exc:
                error = exc
                continue
            if "isEnable" in cfg:
                return suffix, cfg
        raise error or RuntimeError("kameraet har ingen bevægelsesdetektering")

    async def motion_config(self) -> dict:
        async with aiohttp.ClientSession() as http:
            return describe((await self._config(http))[1])

    async def set_motion(self, sensitivity: str | None = None, cells: str | None = None) -> dict:
        """Switch motion detection on in the camera and, if given, set the sensitivity and the blind zones."""
        if sensitivity is not None and sensitivity not in LEVELS:
            raise RuntimeError("ukendt følsomhed")
        async with aiohttp.ClientSession() as http:
            suffix, cfg = await self._config(http)
            new = enabled_config(cfg)
            if sensitivity is not None:
                new.update({k: sensitivity for k in sensitivity_keys(new)})
            if cells is not None:
                if not zones(new):
                    raise RuntimeError("kameraet har ikke et felt-gitter, som zonerne kan gemmes i")
                new.update(area_fields(cells))
            await self.call(http, f"setMotionDetectConfig{suffix}", **new)
            res = describe(await self.call(http, f"getMotionDetectConfig{suffix}"))
            if not res["enabled"] or (sensitivity is not None and res["sensitivity"] != sensitivity):
                raise RuntimeError("kameraet gemte ikke indstillingen")
            if cells is not None and res["zones"]["cells"] != cells:
                raise RuntimeError("kameraet gemte ikke zonerne")
            return res

    def status(self) -> dict:
        return {"state": self.state, "error": self.last_error, "motion": self.motion, "last_event": self.last_event,
                "pulls": self.polls, "source": "bevægelse"}

"""Asks a camera over ONVIF for its RTSP addresses (camera type "onvif"), so nobody has to know the stream paths."""
from __future__ import annotations

import base64
import html
import re
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from foscam_events import check_cells
from onvif_events import OnvifCamera, envelope

MEDIA_XADDR_RE = re.compile(r"<(?:[\w.-]+:)?Media\b[^>]*>.*?<(?:[\w.-]+:)?XAddr>\s*([^<\s]+)\s*<", re.S)
PROFILE_RE = re.compile(r"<(?P<p>[\w.-]+:)?Profiles\b[^>]*?\btoken=\"(?P<t>[^\"]+)\"[^>]*>(?P<b>.*?)</(?P=p)?Profiles>", re.S)
ENC_RE = re.compile(r"<(?P<p>[\w.-]+:)?VideoEncoderConfiguration\b.*?</(?P=p)?VideoEncoderConfiguration>", re.S)
WIDTH_RE = re.compile(r"<(?:[\w.-]+:)?Width>\s*(\d+)\s*<")
HEIGHT_RE = re.compile(r"<(?:[\w.-]+:)?Height>\s*(\d+)\s*<")
URI_RE = re.compile(r"<(?:[\w.-]+:)?Uri>\s*([^<\s]+)\s*<", re.S)


def parse_profiles(text: str) -> list[tuple[str, int]]:
    """[(token, pixels)], largest picture first."""
    out = []
    for m in PROFILE_RE.finditer(text):
        enc = ENC_RE.search(m.group("b"))
        block = enc.group(0) if enc else ""
        w, h = WIDTH_RE.search(block), HEIGHT_RE.search(block)
        out.append((m.group("t"), int(w.group(1)) * int(h.group(1)) if w and h else 0))
    return sorted(out, key=lambda x: -x[1])


def fix_uri(uri: str, host: str) -> str:
    """The address the camera gave, but with the IP we know and without login."""
    u = urlsplit(html.unescape(uri))
    return urlunsplit((u.scheme or "rtsp", f"{host}:{u.port or 554}", u.path, u.query, ""))


async def stream_urls(host: str, port: int, user: str, password: str) -> list[str]:
    """RTSP addresses without login, largest picture first."""
    cam = OnvifCamera("", host, f"rtsp://{host}", port, None)
    dev = f"http://{host}:{port}/onvif/device_service"

    async def call(http, url: str, body: str) -> str:
        return await cam._post(http, url, envelope(user, password, body))

    async with aiohttp.ClientSession() as http:
        text = await call(http, dev, "<tds:GetCapabilities><tds:Category>Media</tds:Category></tds:GetCapabilities>")
        m = MEDIA_XADDR_RE.search(text)
        if not m:
            raise RuntimeError("kameraet har ingen ONVIF-videotjeneste")
        x = urlsplit(m.group(1))
        media = f"http://{host}:{x.port or port}{x.path}"
        ns = 'xmlns:trt="http://www.onvif.org/ver10/media/wsdl"'
        profiles = parse_profiles(await call(http, media, f"<trt:GetProfiles {ns}/>"))
        if not profiles:
            raise RuntimeError("kameraet gav ingen videoprofiler")
        urls = []
        for token, _pixels in profiles:
            text = await call(http, media, (
                f'<trt:GetStreamUri {ns} xmlns:tt="http://www.onvif.org/ver10/schema"><trt:StreamSetup>'
                "<tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>"
                f"</trt:StreamSetup><trt:ProfileToken>{html.escape(token)}</trt:ProfileToken></trt:GetStreamUri>"))
            m = URI_RE.search(text)
            if not m:
                raise RuntimeError("kameraet gav ingen RTSP-adresse")
            uri = fix_uri(m.group(1), host)
            if uri not in urls:
                urls.append(uri)
    return urls


# motion sensitivity and blind zones (ONVIF analytics) --------------------------------------------
ANALYTICS_XADDR_RE = re.compile(r"<(?:[\w.-]+:)?Analytics\b[^>]*>.*?<(?:[\w.-]+:)?XAddr>\s*([^<\s]+)\s*<", re.S)
VAC_RE = re.compile(r"<(?:[\w.-]+:)?VideoAnalyticsConfiguration\b[^>]*?\btoken=\"([^\"]+)\"")
MODULE_RE = re.compile(r"<(?P<p>[\w.-]+:)?AnalyticsModule\b[^>]*>.*?</(?P=p)?AnalyticsModule>", re.S)
SENS_RE = re.compile(r'(<(?:[\w.-]+:)?SimpleItem\b(?=[^>]*\bName="Sensitivity")[^>]*?\bValue=")([^"]*)(")')
XMLNS_RE = re.compile(r'\sxmlns:[\w.-]+="[^"]*"')


RULE_RE = re.compile(r'<(?P<p>[\w.-]+:)?Rule\b(?=[^>]*\bType="[^"]*CellMotionDetector")[^>]*>.*?</(?P=p)?Rule>', re.S)
CELLS_RE = re.compile(r'(<(?:[\w.-]+:)?SimpleItem\b(?=[^>]*\bName="ActiveCells")[^>]*?\bValue=")([^"]*)(")')
LAYOUT_RE = re.compile(r"<(?:[\w.-]+:)?CellLayout\b([^>]*)>")


def unpack_cells(value: str, cols: int, rows: int) -> str:
    """ActiveCells (base64 of a PackBits-compressed bitmap, first bit = top left) as one "0"/"1" per field."""
    raw, out, i = base64.b64decode(value), bytearray(), 0
    while i < len(raw):
        n = raw[i]
        if n < 128:
            out += raw[i + 1:i + 2 + n]
            i += n + 2
        else:
            if n > 128:
                out += raw[i + 1:i + 2] * (257 - n)
            i += 2 if n > 128 else 1
    bits = "".join(f"{b:08b}" for b in out)
    if len(bits) < cols * rows:
        raise RuntimeError("kameraets zoner kan ikke læses")
    return bits[:cols * rows]


def pack_cells(cells: str) -> str:
    bits = cells + "0" * (-len(cells) % 8)
    data = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    out, lit, i = bytearray(), bytearray(), 0

    def flush() -> None:
        if lit:
            out.append(len(lit) - 1)
            out.extend(lit)
            lit.clear()

    while i < len(data):
        n = 1
        while i + n < len(data) and data[i + n] == data[i] and n < 128:
            n += 1
        if n > 1:
            flush()
            out += bytes((257 - n, data[i]))
        else:
            lit.append(data[i])
            if len(lit) == 128:
                flush()
        i += n
    flush()
    return base64.b64encode(bytes(out)).decode()


async def motion_settings(host: str, port: int, user: str, password: str, value: str | None = None,
                          cells: str | None = None) -> dict:
    """Read, or with value/cells change, the sensitivity and the blind zones of the camera's motion detection.
    Everything else is sent back as read. A camera without zones still gives its sensitivity (zones = None)."""
    cam = OnvifCamera("", host, f"rtsp://{host}", port, None)

    async def call(http, url: str, body: str) -> str:
        return await cam._post(http, url, envelope(user, password, body))

    async with aiohttp.ClientSession() as http:
        caps = await call(http, f"http://{host}:{port}/onvif/device_service",
                          "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>")
        am, mm = ANALYTICS_XADDR_RE.search(caps), MEDIA_XADDR_RE.search(caps)
        if not am or not mm:
            raise RuntimeError("kameraet kan ikke indstilles over ONVIF")
        addr = [f"http://{host}:{urlsplit(m.group(1)).port or port}{urlsplit(m.group(1)).path}" for m in (am, mm)]
        text = await call(http, addr[1], '<trt:GetProfiles xmlns:trt="http://www.onvif.org/ver10/media/wsdl"/>')
        tok = VAC_RE.search(text)
        if not tok:
            raise RuntimeError("kameraet har ingen bevægelsesdetektering over ONVIF")
        ns = 'xmlns:tan="http://www.onvif.org/ver20/analytics/wsdl"'
        token = f"<tan:ConfigurationToken>{html.escape(html.unescape(tok.group(1)))}</tan:ConfigurationToken>"

        def decl(answer: str) -> str:       # the namespaces the camera used, so its own XML can be sent back
            return " ".join(sorted({x.strip() for x in XMLNS_RE.findall(answer)} | {ns}))

        async def read() -> tuple[str, str, str]:
            t = await call(http, addr[0], f"<tan:GetAnalyticsModules {ns}>{token}</tan:GetAnalyticsModules>")
            for m in MODULE_RE.finditer(t):
                s = SENS_RE.search(m.group(0))
                if s:
                    return t, m.group(0), s.group(2)
            raise RuntimeError("kameraet viser ikke sin følsomhed over ONVIF")

        async def read_zones(module: str) -> tuple[str, str, dict]:
            size = LAYOUT_RE.search(module)
            dim = dict(re.findall(r'\b(Columns|Rows)="(\d+)"', size.group(1))) if size else {}
            if len(dim) != 2:
                raise RuntimeError("kameraet oplyser ikke sit felt-gitter")
            cols, rows = int(dim["Columns"]), int(dim["Rows"])
            t = await call(http, addr[0], f"<tan:GetRules {ns}>{token}</tan:GetRules>")
            for m in RULE_RE.finditer(t):
                a = CELLS_RE.search(m.group(0))
                if a:
                    return t, m.group(0), {"cols": cols, "rows": rows,
                                           "cells": unpack_cells(html.unescape(a.group(2)), cols, rows)}
            raise RuntimeError("kameraet viser ikke sine zoner over ONVIF")

        text, module, current = await read()
        if cells is not None:               # first: if the zones are refused, nothing has been changed
            answer, rule, z = await read_zones(module)
            check_cells(cells, z["cols"], z["rows"])
            changed = CELLS_RE.sub(lambda m: m.group(1) + pack_cells(cells) + m.group(3), rule, count=1)
            await call(http, addr[0], f"<tan:ModifyRules {decl(answer)}>{token}{changed}</tan:ModifyRules>")
            if (await read_zones(module))[2]["cells"] != cells:
                raise RuntimeError("kameraet gemte ikke zonerne")
        if value is not None and value != current:
            changed = SENS_RE.sub(lambda m: m.group(1) + html.escape(value) + m.group(3), module, count=1)
            await call(http, addr[0], f"<tan:ModifyAnalyticsModules {decl(text)}>{token}{changed}</tan:ModifyAnalyticsModules>")
            _, module, current = await read()
            if current != value:
                raise RuntimeError(f"kameraet beholdt følsomheden {current}")
        rule, z, why = "", None, ""
        try:
            _, rule, z = await read_zones(module)
        except Exception as exc:  # noqa: BLE001 – zones are optional
            why = str(exc) or exc.__class__.__name__
    return {"enabled": True, "sensitivity": current, "choices": None, "zones": z, "zones_error": why,
            "raw": {"module": module, "rule": rule}}

"""Asks a camera over ONVIF for its RTSP addresses (camera type "onvif"), so nobody has to know the stream paths."""
from __future__ import annotations

import html
import re
from urllib.parse import urlsplit, urlunsplit

import aiohttp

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


async def stream_urls(host: str, port: int, user: str, password: str) -> tuple[str, str]:
    """(main, sub) RTSP addresses without login; sub is '' if the camera has only one profile."""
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
        for token in [profiles[0][0]] + ([profiles[-1][0]] if len(profiles) > 1 else []):
            text = await call(http, media, (
                f'<trt:GetStreamUri {ns} xmlns:tt="http://www.onvif.org/ver10/schema"><trt:StreamSetup>'
                "<tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>"
                f"</trt:StreamSetup><trt:ProfileToken>{html.escape(token)}</trt:ProfileToken></trt:GetStreamUri>"))
            m = URI_RE.search(text)
            if not m:
                raise RuntimeError("kameraet gav ingen RTSP-adresse")
            urls.append(fix_uri(m.group(1), host))
    return urls[0], (urls[1] if len(urls) > 1 and urls[1] != urls[0] else "")

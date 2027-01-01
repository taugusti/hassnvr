"""Reads /data/options.json into typed settings."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit, urlunsplit

_DANISH = str.maketrans({"æ": "ae", "Æ": "ae", "ø": "o", "Ø": "o", "å": "aa", "Å": "aa"})


def slugify(name: str) -> str:
    s = name.translate(_DANISH)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return s or "camera"


def with_credentials(url: str, username: str | None, password: str | None) -> str:
    """Insert user:password into an rtsp:// URL unless it already has credentials."""
    if not url or not username:
        return url
    parts = urlsplit(url)
    if "@" in parts.netloc:
        return url
    auth = quote(username, safe="")
    if password:
        auth += ":" + quote(password, safe="")
    return urlunsplit((parts.scheme, f"{auth}@{parts.netloc}", parts.path, parts.query, parts.fragment))


# some cameras put the password in the path: /user=…_password=…_channel=0…  A password may itself contain "_"
_PW_PARAM = re.compile(r"""(?i)((?:password|passwd|pwd)=)(?:(?!_[a-z]+=)[^&/?;\s"'<>])*""")
_PW_USERINFO = re.compile(r"""(?i)\b([a-z][a-z0-9+.-]*://)[^/\s"'<>]*@""")


def redact_text(text: str) -> str:
    """Hide camera passwords in any text (log lines from go2rtc and ffmpeg, error messages)."""
    return _PW_USERINFO.sub(r"\1***@", _PW_PARAM.sub(r"\1***", text))


class RedactingFormatter(logging.Formatter):
    """Everything the app logs goes through here, so a password cannot reach the log, whoever wrote the line."""
    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def redact(url: str) -> str:
    url = _PW_PARAM.sub(r"\1***", url)
    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    host = parts.netloc.split("@", 1)[1]
    return urlunsplit((parts.scheme, f"***@{host}", parts.path, parts.query, parts.fragment))


@dataclass
class EventSource:
    entity_id: str
    label: str


def parse_events(spec: str | None) -> list[EventSource]:
    """'binary_sensor.x=person, input_boolean.y' -> [EventSource]."""
    out: list[EventSource] = []
    for part in re.split(r"[,;\n]+", spec or ""):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            ent, label = (p.strip() for p in part.split("=", 1))
        else:
            ent, label = part, "bevægelse"
        if "." in ent:
            out.append(EventSource(ent, label or "bevægelse"))
    return out


@dataclass
class Camera:
    id: str
    name: str
    url: str
    sub_url: str
    record: str
    audio: bool
    events: list[EventSource] = field(default_factory=list)
    bridge_camera: str = ""
    camera_ai: bool = False     # read the camera's own person/vehicle AI over ONVIF
    plates: bool = False        # read number plates with HA's AI Task when an event starts
    onvif_port: int = 80
    type: str = ""

    @property
    def live_stream(self) -> str:
        return f"{self.id}_sub" if self.sub_url else self.id


@dataclass
class Settings:
    storage_path: str
    retention_days: int
    max_disk_percent: int
    segment_seconds: int
    pre_event_seconds: int
    post_event_seconds: int
    log_level: str
    cameras: list[Camera]
    plate_ai_task: str = "ai_task.claude_ai_task"
    plate_todo: str = "todo.nummerplader"
    plate_own_entity: str = "input_text.egne_nummerplader"
    cache_in_ram: bool = False
    set_camera_clock: bool = True
    detector: bool = False
    detector_url: str = ""


def load(path: str) -> Settings:
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    return from_dict(raw)


STREAM_PATHS = {
    "milesight": ("/main", "/sub"),
    "hikvision": ("/Streaming/Channels/101", "/Streaming/Channels/102"),
    "reolink": ("/h264Preview_01_main", "/h264Preview_01_sub"),
    "foscam": ("/videoMain", "/videoSub"),
}


def default_rtsp_port(c: dict) -> int:
    return 88 if (c.get("type") or "").lower() == "foscam" else 554     # Foscam: same port as its web page


def default_event_port(c: dict) -> int:
    t = (c.get("type") or "").lower()
    if t == "foscam":
        return int(c.get("rtsp_port") or 88)
    return 8000 if t == "reolink" else 80


def camera_urls(c: dict) -> tuple[str, str]:
    """Explicit url/sub_url win; otherwise built from host (+ port) and type."""
    url, sub = c.get("url") or "", c.get("sub_url") or ""
    host = (c.get("host") or "").strip()
    paths = STREAM_PATHS.get((c.get("type") or "").lower())
    if host and paths:
        base = f"rtsp://{host}:{int(c.get('rtsp_port') or default_rtsp_port(c))}"
        url = url or base + paths[0]
        sub = sub or base + paths[1]
    return url, sub


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def from_dict(raw: dict) -> Settings:
    du, dp = raw.get("default_username"), raw.get("default_password")
    cams: list[Camera] = []
    seen: set[str] = set()
    for c in raw.get("cameras") or []:
        if c.get("enabled") is False:
            continue
        url, sub = camera_urls(c)
        if not url:
            continue
        name = (c.get("name") or "").strip() or (c.get("host") or "").strip() or host_of(url)
        cid = c.get("id") or slugify(name)
        base, n = cid, 2
        while cid in seen:
            cid, n = f"{base}_{n}", n + 1
        seen.add(cid)
        user = c.get("username") or du
        pw = c.get("password") or dp
        cams.append(Camera(
            id=cid,
            name=name,
            url=with_credentials(url, user, pw),
            sub_url=with_credentials(sub, user, pw),
            record=c.get("record") or "continuous",
            audio=bool(c.get("audio", False)),
            events=parse_events(c.get("events")),
            bridge_camera=(c.get("bridge_camera") or "").strip(),
            camera_ai=bool(c["camera_ai"]) if c.get("camera_ai") is not None else (c.get("type") or "").lower() in ("milesight", "foscam"),
            plates=bool(c.get("plates", False)),
            onvif_port=int(c.get("onvif_port") or default_event_port(c)),
            type=(c.get("type") or "").lower(),
        ))
    return Settings(
        storage_path=(raw.get("storage_path") or "/media/nvr").rstrip("/"),
        retention_days=int(raw.get("retention_days", 30)),
        max_disk_percent=int(raw.get("max_disk_percent", 90)),
        segment_seconds=int(raw.get("segment_seconds", 60)),
        pre_event_seconds=int(raw.get("pre_event_seconds", 10)),
        post_event_seconds=int(raw.get("post_event_seconds", 20)),
        log_level=raw.get("log_level", "info"),
        plate_ai_task=raw.get("plate_ai_task") or "ai_task.claude_ai_task",
        plate_todo=raw.get("plate_todo") or "todo.nummerplader",
        plate_own_entity=raw.get("plate_own_entity") or "input_text.egne_nummerplader",
        cache_in_ram=bool(raw.get("cache_in_ram", False)),
        set_camera_clock=raw.get("set_camera_clock") is not False,
        detector=raw.get("detector") is True,
        detector_url=str(raw.get("detector_url") or "").rstrip("/"),
        cameras=cams,
    )

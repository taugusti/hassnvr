"""Local access: only the NVR moves to the home's own network, not the whole of Home Assistant.

At home over Nabu Casa, video is slow (it goes out to the internet and back). The NVR page then opens itself on the
add-on's own port on the local network (http://<HA's address>:8098), alone – the rest of Home Assistant and the HA app
stay where they are. Leaving the house only breaks that one page, and it goes back to the Nabu Casa address by itself.

Port 8098 is reachable on the local network, so everything on it needs a session cookie. The cookie can only be
had with a ticket that is handed out on the ingress port (8099), i.e. to someone signed in to Home Assistant:
  1. ingress page:  GET api/local-ticket            -> {"url": "http://<ha>:8098/local/login?t=<ticket>"}
  2. browser goes to that url (ticket valid 60 s, once)  -> cookie (signed: HA user id + name, 30 days)
Requests on 8098 then carry the user as X-Remote-User-Id / X-Remote-User-Display-Name, like ingress does.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import quote

from aiohttp import web

PORT = 8098
COOKIE = "hassnvr_local"
TICKET_SECONDS = 60
SESSION_SECONDS = 30 * 86400


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class LocalAccess:
    def __init__(self, data_dir: str):
        path = os.path.join(data_dir, "local_secret")
        try:
            with open(path, "rb") as fh:
                self.key = fh.read()
        except OSError:
            self.key = b""
        if len(self.key) < 32:
            self.key = secrets.token_bytes(32)
            with open(path, "wb") as fh:
                fh.write(self.key)
            os.chmod(path, 0o600)
        self.used: dict[str, float] = {}       # ticket nonces already used -> expiry

    # signed tokens ---------------------------------------------------------
    def _sign(self, payload: dict) -> str:
        body = _b64(json.dumps(payload, separators=(",", ":")).encode())
        return body + "." + _b64(hmac.new(self.key, body.encode(), hashlib.sha256).digest())

    def _verify(self, token: str, kind: str) -> dict | None:
        try:
            body, sig = token.split(".", 1)
            if not hmac.compare_digest(_b64(hmac.new(self.key, body.encode(), hashlib.sha256).digest()), sig):
                return None
            p = json.loads(_unb64(body))
        except (ValueError, TypeError):
            return None
        if p.get("k") != kind or p.get("exp", 0) < time.time():
            return None
        return p

    def ticket(self, user: str, name: str, back: str) -> str:
        return self._sign({"k": "t", "u": user, "n": name, "b": back, "x": secrets.token_hex(8),
                           "exp": time.time() + TICKET_SECONDS})

    def user_of(self, req: web.Request) -> dict | None:
        tok = req.cookies.get(COOKIE)
        return self._verify(tok, "s") if tok else None

    # handlers / middleware --------------------------------------------------
    async def login(self, req: web.Request) -> web.StreamResponse:
        p = self._verify(req.query.get("t", ""), "t")
        now = time.time()
        self.used = {k: v for k, v in self.used.items() if v > now}
        if not p or p["x"] in self.used:
            return web.Response(status=403, content_type="text/html", text=_page(
                "Linket er udløbet", "Åbn <b>Kameraer</b> i Home Assistant igen."))
        self.used[p["x"]] = p["exp"]
        resp = web.HTTPFound("/" + (req.query.get("h") or ""))
        resp.set_cookie(COOKIE, self._sign({"k": "s", "u": p["u"], "n": p["n"], "b": p["b"],
                                            "exp": now + SESSION_SECONDS}),
                        max_age=SESSION_SECONDS, httponly=True, samesite="Lax", path="/")
        raise resp

    @web.middleware
    async def middleware(self, req: web.Request, handler):
        sock = req.transport.get_extra_info("sockname") if req.transport else None
        if not sock or sock[1] != PORT:
            return await handler(req)                       # ingress port: Home Assistant has checked the user
        if req.path == "/local/login":
            return await self.login(req)
        if req.path == "/api/local-ticket":
            raise web.HTTPForbidden(text="kun via Home Assistant")
        s = self.user_of(req)
        if not s:
            if req.path.startswith("/api/") or req.path.startswith("/rec/") or req.path.startswith("/go2rtc/"):
                raise web.HTTPUnauthorized(text="log ind via Home Assistant")
            return web.Response(status=401, content_type="text/html", text=_page(
                "Kameraer", "Åbn <b>Kameraer</b> i Home Assistant – så kommer du hertil af sig selv, "
                            "når du er hjemme."))
        headers = req.headers.copy()
        headers["X-Remote-User-Id"] = s["u"]
        headers["X-Remote-User-Display-Name"] = quote(s.get("n") or "")
        headers["X-Hassnvr-Back"] = s.get("b") or ""
        return await handler(req.clone(headers=headers))


def _page(title: str, text: str) -> str:
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{title}</title><body style="font-family:sans-serif;background:#111;color:#ddd;padding:2em">'
            f"<h2>{title}</h2><p>{text}</p>")

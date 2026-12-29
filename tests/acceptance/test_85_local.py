"""M. Local access: only the NVR moves to the local network when you are at home"""
import json
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

from conftest import BASE, LOCAL, HOME_IP, api, http, wait_for

NABU = "https://abcd1234.ui.nabu.casa/a1b2_hassnvr"      # the Home Assistant panel as seen over Nabu Casa


def get(url, cookie=None):
    req = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def login(ticket_url):
    """Follow the ticket link without a browser: returns (status, cookie)."""
    u = urlsplit(ticket_url)
    url = LOCAL.rstrip("/") + u.path + "?" + u.query
    op = urllib.request.build_opener(NoRedirect)
    try:
        r = op.open(url, timeout=10)
        return r.status, None
    except urllib.error.HTTPError as e:
        c = e.headers.get("Set-Cookie", "")
        return e.code, c.split(";")[0] if c else None


def ticket(user="thomas"):
    status, body = http("GET", BASE + f"api/local-ticket?back={NABU}", headers={"X-Remote-User-Id": user})
    return status, body


def test_m1(world):
    """M1 The local port needs login: page, API, recordings and live answer 401 without; the ticket only through HA"""
    for path in ("", "api/cameras", "api/config/cameras", "rec/dor/x.mp4", "api/live/dor_sub.jpg"):
        assert get(LOCAL + path)[0] == 401, path
    assert get(LOCAL + "api/local-ticket")[0] == 403
    assert get(BASE + "api/local-ticket")[0] == 403      # through ingress, but no Home Assistant user


def test_m2(world):
    """M2 The ticket from HA opens the local page once and gives a secure cookie; a forged ticket is refused"""
    status, t = ticket()
    assert status == 200 and t["url"].startswith("http://127.0.0.1:8098/local/login?t="), t
    code, cookie = login(t["url"])
    assert code == 302 and cookie and cookie.startswith("hassnvr_local=")
    assert get(LOCAL + "api/cameras", cookie)[0] == 200
    assert login(t["url"])[0] == 403, "the ticket could be used twice"
    tok = parse_qs(urlsplit(t["url"]).query)["t"][0]
    assert login(LOCAL + "local/login?t=" + tok[:-3] + "AAA")[0] == 403
    assert get(LOCAL + "api/cameras", "hassnvr_local=" + tok)[0] == 401, "a ticket is not a cookie"
    world["local_cookie"] = cookie


def test_m3(world):
    """M3 The cookie is HttpOnly; the local page knows the user (view per HA user) and where it came from"""
    status, t = ticket(user="rikke")
    u = urlsplit(t["url"])
    r = urllib.request.build_opener(NoRedirect)
    try:
        r.open(LOCAL.rstrip("/") + u.path + "?" + u.query, timeout=10)
    except urllib.error.HTTPError as e:
        sc = e.headers.get("Set-Cookie", "")
        assert "HttpOnly" in sc and "SameSite=Lax" in sc, sc
        cookie = sc.split(";")[0]
    http("POST", BASE + "api/ui-mode", {"mode": "simple"}, headers={"X-Remote-User-Id": "rikke"})
    st, body, _ = get(LOCAL + "api/ui-mode", cookie)
    assert json.loads(body)["user"] == "rikke" and json.loads(body)["mode"] == "simple"
    st, body, _ = get(LOCAL + "api/where", cookie)
    w = json.loads(body)
    assert w["where"] == "local" and w["back"] == NABU, w


def test_m4(page, world):
    """M4 At home over Nabu Casa: only the Kameraer page moves to the local port (with "Bliv her"), not HA"""
    pg = page(headers={"X-Forwarded-For": HOME_IP}).open()
    assert api("api/where", headers={"X-Forwarded-For": HOME_IP})["where"] == "home"
    pg.js("""() => { window._went = null; goLocalIfHome({protocol: 'https:', hostname: 'abcd1234.ui.nabu.casa',
             origin: 'https://abcd1234.ui.nabu.casa', pathname: '/a1b2_hassnvr', set href(v) { window._went = v; } }); }""")
    pg.wait(1000)
    assert "Kameraer skifter til det lokale net" in pg.js("document.body.innerText")
    pg.wait(3000)
    went = pg.js("window._went")
    assert went and went.startswith("http://127.0.0.1:8098/local/login?t="), went
    # the page goes there and works with the user's view
    pg.p.goto(went); pg.wait(3000)
    assert pg.p.url.startswith(LOCAL) and pg.js("document.querySelectorAll('#wall .tile').length") >= 3
    assert pg.js("LOCAL_MODE") is True
    # away from home: no switch
    pg2 = page(headers={"X-Forwarded-For": "62.107.0.9"}).open()
    pg2.js("""() => { window._went = null; goLocalIfHome({protocol: 'https:', hostname: 'abcd1234.ui.nabu.casa',
             origin: 'https://abcd1234.ui.nabu.casa', pathname: '/a1b2_hassnvr', set href(v) { window._went = v; } }); }""")
    pg2.wait(4500)
    assert pg2.js("window._went") is None


def test_m5(page, world):
    """M5 The local page shows video, and when the local network disappears (leaving the house), it goes back by itself"""
    status, t = ticket()
    pg = page(user=None)
    pg.p.route("https://abcd1234.ui.nabu.casa/**", lambda r: r.fulfill(status=200, body="Nabu Casa", content_type="text/html"))
    pg.p.goto(t["url"]); pg.wait(5000)
    rgb = pg.js("__colour(document.querySelector(`#wall .tile[data-id='dor'] img`))")
    from conftest import colour_is
    assert colour_is(rgb, "dor"), rgb
    assert pg.js("[...document.querySelectorAll('a')].some(a => a.textContent === 'Home Assistant' && a.href.startsWith('https://abcd1234'))")
    pg.p.route("**/api/where*", lambda r: r.abort())          # the home network is gone
    pg.p.wait_for_url("https://abcd1234.ui.nabu.casa/**", timeout=20000)
    assert pg.p.url.startswith(NABU)


def test_m6(page, world):
    """M6 The Home Assistant app does not switch (it has its own switch between local and external address)"""
    pg = page(headers={"X-Forwarded-For": HOME_IP},
              user_agent="Mozilla/5.0 (Linux; Android 14) Home Assistant/2026.12.0-21000 (Android 14; Pixel 8)").open()
    pg.js("""() => { window._went = null; goLocalIfHome({protocol: 'https:', hostname: 'abcd1234.ui.nabu.casa',
             origin: 'https://abcd1234.ui.nabu.casa', pathname: '/a1b2_hassnvr', set href(v) { window._went = v; } }); }""")
    pg.wait(4500)
    assert pg.js("window._went") is None and "skifter til det lokale net" not in pg.js("document.body.innerText")

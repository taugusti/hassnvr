"""H. Enkel visning (Rikke) og I. Telefon"""
from conftest import BASE, http

VISIBLE_IN_VIEW = """() => [...document.querySelectorAll('.controls > *, #timeline')].filter(e => e.offsetParent)
  .map(e => { const r = e.getBoundingClientRect(); return [e.id, r.left, r.top, r.right, r.bottom]; })"""


def set_mode(user, mode):
    http("POST", BASE + "api/ui-mode", {"mode": mode}, headers={"X-Remote-User-Id": user})


def tile_click(pg, cam):
    pg.js(f"[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === '{cam}').click()")


def test_h1(page):
    """H1 Visningen følger Home Assistant-brugeren (Enkel for én, Avanceret for en anden)"""
    set_mode("rikke", "simple")
    a = page(user="rikke").open()
    b = page(user="thomas").open()
    assert a.js("document.body.classList.contains('simple')")
    assert not b.js("document.body.classList.contains('simple')")


def test_h2(page):
    """H2 Enkel: væggen viser kun live, ingen tidslinje eller knapper"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=3000)
    assert not pg.p.is_visible("#timeline")
    assert not pg.p.is_visible("#v-play")
    assert pg.js("Video.live")


def test_h3(page):
    """H3 Enkel: ét klik åbner kameraet forstørret i live; knapper, tidslinje og ⏮/⏭ er synlige"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=2000)
    tile_click(pg, "have"); pg.wait(3000)
    assert pg.js("[Video.mode, Video.cam, Video.live]") == ["single", "have", True]
    for sel in ("#v-play", "#v-prevev", "#v-nextev", "#v-back", "#timeline"):
        assert pg.p.is_visible(sel), sel


def test_h4(page):
    """H4 Enkel: ← Tilbage går altid tilbage til live-væggen"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=2000)
    tile_click(pg, "dor"); pg.wait(2000)
    pg.p.click("#v-rew"); pg.wait(1500)
    assert pg.js("Video.live") is False
    pg.p.click("#v-back"); pg.wait(1500)
    assert pg.js("[Video.mode, Video.live]") == ["wall", True]
    assert not pg.p.is_visible("#timeline")


def test_i1(page):
    """I1 Telefon portræt: væggen har ingen vandret rulning, felterne er synlige"""
    pg = page(width=390, height=800, mobile=True).open(wait=3000)
    assert pg.js("document.documentElement.scrollWidth <= innerWidth + 1")
    assert pg.js("[...document.querySelectorAll('#wall .tile')].every(t => t.getBoundingClientRect().width > 100)")


def test_i2(page):
    """I2 Telefon portræt, Enkel: hele billedet vises, knaprækken på én linje, siden drejes ikke"""
    set_mode("rikke", "simple")
    pg = page(width=390, height=800, mobile=True, user="rikke").open(wait=2000)
    tile_click(pg, "have"); pg.wait(4000)
    assert not pg.js("document.body.classList.contains('rot')")
    els = pg.js(VISIBLE_IN_VIEW)
    tops = {round(e[2] / 10) for e in els if e[0] != "timeline"}
    assert len(tops) == 1, els
    assert all(e[1] >= -1 and e[3] <= 391 for e in els), els
    v = pg.js("(() => { const r = document.querySelector('#v-live video').getBoundingClientRect(); return [r.left, r.right]; })()")
    assert v[0] >= -1 and v[1] <= 391, v


def test_i3(page):
    """I3 Telefon portræt, Avanceret: siden drejes til liggende visning"""
    pg = page(width=390, height=800, mobile=True).open(wait=2000)
    pg.js("Video.openCam('have', null)"); pg.wait(2000)
    assert pg.js("document.body.classList.contains('rot')")


def test_i4(page):
    """I4 Telefon liggende 800×360: knapper og tidslinje er inden for skærmen"""
    for user, mode in (("thomas", "advanced"), ("rikke", "simple")):
        set_mode(user, mode)
        pg = page(width=800, height=360, mobile=True, user=user).open(wait=2000)
        pg.js("Video.openCam('have', null)"); pg.wait(3000)
        els = pg.js(VISIBLE_IN_VIEW)
        assert els and all(e[1] >= -1 and e[3] <= 801 and e[2] >= -1 and e[4] <= 361 for e in els), (mode, els)

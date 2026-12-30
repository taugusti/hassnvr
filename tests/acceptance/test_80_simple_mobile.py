"""H. Simple view (Rikke) and I. Phone"""
from conftest import BASE, http

VISIBLE_IN_VIEW = """() => [...document.querySelectorAll('.controls > *, #timeline')].filter(e => e.offsetParent)
  .map(e => { const r = e.getBoundingClientRect(); return [e.id, r.left, r.top, r.right, r.bottom]; })"""


def set_mode(user, mode):
    http("POST", BASE + "api/ui-mode", {"mode": mode}, headers={"X-Remote-User-Id": user})


def tile_click(pg, cam):
    pg.js(f"[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === '{cam}').click()")


def test_h1(page):
    """H1 The view follows the Home Assistant user (Enkel for one, Avanceret for another)"""
    set_mode("rikke", "simple")
    a = page(user="rikke").open()
    b = page(user="thomas").open()
    assert a.js("document.body.classList.contains('simple')")
    assert not b.js("document.body.classList.contains('simple')")


def test_h2(page):
    """H2 Enkel: the wall shows live only, no timeline or buttons"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=3000)
    assert not pg.p.is_visible("#timeline")
    assert not pg.p.is_visible("#v-play")
    assert pg.js("Video.live")


def test_h3(page):
    """H3 Enkel: one click opens the camera enlarged and live; buttons, timeline and ⏮/⏭ are visible"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=2000)
    tile_click(pg, "have"); pg.wait(3000)
    assert pg.js("[Video.mode, Video.cam, Video.live]") == ["single", "have", True]
    for sel in ("#v-play", "#v-prevev", "#v-nextev", "#v-back", "#timeline"):
        assert pg.p.is_visible(sel), sel


def test_h4(page):
    """H4 Enkel: ← Tilbage always returns to the live wall"""
    set_mode("rikke", "simple")
    pg = page(user="rikke").open(wait=2000)
    tile_click(pg, "dor"); pg.wait(2000)
    pg.p.click("#v-rew"); pg.wait(1500)
    assert pg.js("Video.live") is False
    pg.p.click("#v-back"); pg.wait(1500)
    assert pg.js("[Video.mode, Video.live]") == ["wall", True]
    assert not pg.p.is_visible("#timeline")


def test_i1(page):
    """I1 Phone portrait: the wall has no horizontal scrolling, the tiles are visible"""
    pg = page(width=390, height=800, mobile=True).open(wait=3000)
    assert pg.js("document.documentElement.scrollWidth <= innerWidth + 1")
    assert pg.js("[...document.querySelectorAll('#wall .tile')].every(t => t.getBoundingClientRect().width > 100)")


def test_i2(page):
    """I2 Phone portrait, Enkel: the whole picture is shown, the button row on one line, the page is not turned"""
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
    """I3 Phone, Avanceret: the enlarged camera is shown upright in portrait, and turning the phone switches to landscape"""
    set_mode("thomas", "advanced")
    pg = page(width=390, height=800, mobile=True).open(wait=2000)
    pg.js("Video.openCam('have', null)"); pg.wait(3000)
    assert not pg.js("document.body.classList.contains('rot')"), "the page turned itself"
    f = pg.js(FILL_JS)
    assert f and not f["rot"] and f["ratio"] >= MIN_FILL, ("portrait", f)
    pg.p.set_viewport_size({"width": 800, "height": 360}); pg.wait(2000)      # the user turns the phone
    f = pg.js(FILL_JS)
    assert f and f["ratio"] >= MIN_FILL, ("landscape", f)
    els = pg.js(VISIBLE_IN_VIEW)
    assert els and all(e[1] >= -1 and e[3] <= 801 and e[2] >= -1 and e[4] <= 361 for e in els), els
    pg.p.set_viewport_size({"width": 390, "height": 800}); pg.wait(1500)      # and back upright
    assert not pg.js("document.body.classList.contains('rot')") and pg.js(FILL_JS)["ratio"] >= MIN_FILL


def test_i4(page):
    """I4 Phone landscape 800×360: buttons and timeline are inside the screen"""
    for user, mode in (("thomas", "advanced"), ("rikke", "simple")):
        set_mode(user, mode)
        pg = page(width=800, height=360, mobile=True, user=user).open(wait=2000)
        pg.js("Video.openCam('have', null)"); pg.wait(3000)
        els = pg.js(VISIBLE_IN_VIEW)
        assert els and all(e[1] >= -1 and e[3] <= 801 and e[2] >= -1 and e[4] <= 361 for e in els), (mode, els)


# ---- zoom: the video fills as much of the screen as possible ----
FILL_JS = """() => {
  const v = (Video.live && document.querySelector('#v-live video')) || Video.vids[Video.idx];
  if (!v || !v.videoWidth) return null;
  const rot = document.body.classList.contains('rot'), over = document.body.classList.contains('fs-over');
  const r = v.getBoundingClientRect(), d = document.querySelector('.v-dock').getBoundingClientRect();
  let a = v.videoWidth / v.videoHeight; if (rot) a = 1 / a;          // turned page: the picture stands up
  const pw = Math.min(r.width, r.height * a), ph = pw / a;            // the picture inside the element
  // largest possible picture: the whole screen less the strip the buttons + timeline need
  const aw = rot && !over ? innerWidth - d.width : innerWidth, ah = !rot && !over ? innerHeight - d.height : innerHeight;
  const mw = Math.min(aw, ah * a), mh = mw / a;
  return {rot, ratio: +(pw * ph / (mw * mh)).toFixed(2), picture: [Math.round(pw), Math.round(ph)],
          possible: [Math.round(mw), Math.round(mh)]};
}"""
MIN_FILL = 0.9      # at least 90 % of the largest picture the screen allows


def fill(pg, cam="have", t=None):
    pg.js(f"Video.openCam('{cam}', {'null' if t is None else t})")
    pg.wait(5000)
    f = pg.js(FILL_JS)
    assert f, "no video"
    return f


def test_i6(page):
    """I6 Zoom on a pc fills the screen (Enkel and Avanceret)"""
    for user, mode in (("thomas", "advanced"), ("rikke", "simple")):
        set_mode(user, mode)
        f = fill(page(user=user).open())
        assert f["ratio"] >= MIN_FILL, (mode, f)


def test_i7(page):
    """I7 Zoom on a phone in portrait, Enkel: the video fills the screen width"""
    set_mode("rikke", "simple")
    f = fill(page(width=390, height=800, mobile=True, user="rikke").open())
    assert not f["rot"] and f["ratio"] >= MIN_FILL, f


def test_i8(page):
    """I8 Zoom on a phone in portrait, Avanceret: not turned, the video fills the screen width"""
    set_mode("thomas", "advanced")
    f = fill(page(width=390, height=800, mobile=True).open())
    assert not f["rot"] and f["ratio"] >= MIN_FILL, f


def test_i9(page):
    """I9 Zoom on a phone in landscape (live and playback, Enkel and Avanceret): the video fills the rest of the screen"""
    import time
    for user, mode in (("thomas", "advanced"), ("rikke", "simple")):
        set_mode(user, mode)
        f = fill(page(width=800, height=360, mobile=True, user=user).open())
        assert f["ratio"] >= MIN_FILL, (mode, "live", f)
    f = fill(page(width=800, height=360, mobile=True).open(), "dor", time.time() - 40)
    assert f["ratio"] >= MIN_FILL, ("afspilning", f)


def test_i10(page):
    """I10 Phone portrait, Avanceret: a double tap on a wall tile opens the camera exactly as from the Events page
    (no full screen, the whole picture is shown at the screen width); full screen in portrait never crops the picture"""
    set_mode("thomas", "advanced")
    pg = page(width=390, height=800, mobile=True).open(wait=3000)
    box = pg.p.locator("#wall .tile[data-id='have']").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.p.touchscreen.tap(x, y); pg.p.wait_for_timeout(120); pg.p.touchscreen.tap(x, y)
    pg.wait(5000)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"], "double tap did not open the camera"
    assert not pg.js("!!document.fullscreenElement"), "double tap went to full screen in portrait"
    wall = pg.js(FILL_JS)
    ref = page(width=390, height=800, mobile=True).open(wait=3000)
    ref.js("Video.openAt('have', null)"); ref.wait(5000)
    ev = ref.js(FILL_JS)
    assert wall and ev and wall["picture"] == ev["picture"], ("wall vs events", wall, ev)
    assert wall["picture"][0] <= 390 and wall["ratio"] >= MIN_FILL, wall
    # full screen chosen with ⛶ in portrait: the picture still fits the screen (no crop/zoom)
    pg.js("document.querySelector('#view-video').requestFullscreen()"); pg.wait(2000)
    f = pg.js(FILL_JS)
    assert f and f["picture"][0] <= 391 and f["ratio"] >= MIN_FILL, ("full screen portrait", f)

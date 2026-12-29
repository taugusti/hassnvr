"""B. Video wall (live)"""
from conftest import colour_is


def tiles(pg):
    return pg.js("[...document.querySelectorAll('#wall .tile')].map(t => [t.dataset.id, t.innerText])")


def test_b1(page):
    """B1 The wall shows one tile per active camera with the camera's name"""
    pg = page().open()
    t = dict(tiles(pg))
    assert set(t) == {"indkorsel", "have", "dor", "offline"}
    assert "Indkørsel" in t["indkorsel"] and "Dør" in t["dor"]


def test_b2(page):
    """B2 Live pictures appear, and each tile shows the right camera (colour)"""
    pg = page().open(wait=6000)
    for cam in ("indkorsel", "have", "dor"):
        rgb = pg.js("(id) => __colour([...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === id).querySelector('img'))", cam)
        assert colour_is(rgb, cam), f"{cam}: farve {rgb}"


def test_b3(page):
    """B3 The live picture updates at least 4 times a second per camera on a pc"""
    pg = page().open(wait=4000)
    pg.js("window._n = {}; for (const [id, s] of Video.feedSubs) { const f = s.onFrame; s.onFrame = () => { window._n[id] = (window._n[id] || 0) + 1; f(); }; }")
    pg.wait(5000)
    n = pg.js("window._n")
    for cam in ("indkorsel", "have", "dor"):
        fps = sum(v for k, v in n.items() if k.startswith(cam)) / 5
        assert fps >= 4, f"{cam}: {fps:.1f} billeder/s ({n})"


def test_b4(page):
    """B4 The offline camera shows a message instead of a picture"""
    pg = page().open(wait=4000)
    txt = pg.js("[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === 'offline').innerText")
    assert any(w in txt.lower() for w in ("forbindelse", "svarer", "henter")), txt


def test_b5(page):
    """B5 Advanced: one click selects a camera, another click deselects it"""
    pg = page().open()
    pg.p.click("#wall .tile[data-id='have']") if pg.p.query_selector("#wall .tile[data-id='have']") else \
        pg.js("[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === 'have').click()")
    pg.wait(500)
    assert pg.js("Video.sel") == "have"
    pg.js("[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === 'have').click()")
    pg.wait(500)
    assert pg.js("Video.sel") in (None, "")


def test_b6(page):
    """B6 Double-click and ⤢ open the camera enlarged"""
    pg = page().open()
    pg.js("[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === 'dor').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    pg.wait(1500)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "dor"]
    pg.js("Video.back()"); pg.wait(1000)
    pg.js("[...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === 'have').querySelector('.maxbtn').click()")
    pg.wait(1500)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"]

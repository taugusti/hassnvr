"""E. Hændelser-siden"""


def cards(pg):
    return pg.js("[...document.querySelectorAll('#ev-grid .evcard')].map(c => c.innerText)")


def test_e1(page, world):
    """E1 Hændelser vises som kort med kamera, type, tid og billede"""
    assert world.get("ev_have"), "kræver G1"
    pg = page().open("events", 2500)
    c = cards(pg)
    assert any("Have" in x and "person" in x for x in c), c
    assert any("Indkørsel" in x and "kamera-AI" in x for x in c), c
    assert pg.js("[...document.querySelectorAll('#ev-grid .evcard img')].filter(i => i.naturalWidth > 0).length") >= 1


def test_e2(page, world):
    """E2 Filtrene kamera, type, markering og tidsrum virker"""
    pg = page().open("events", 2500)
    pg.p.select_option("#ev-camera", "have"); pg.wait(1200)
    assert cards(pg) and all("Have" in x for x in cards(pg))
    pg.p.select_option("#ev-camera", ""); pg.wait(1200)
    pg.p.select_option("#ev-label", "kamera-AI"); pg.wait(1200)
    assert cards(pg) and all("kamera-AI" in x for x in cards(pg))
    pg.p.select_option("#ev-label", ""); pg.wait(800)
    pg.p.select_option("#ev-verdict", "fail"); pg.wait(1200)
    assert not cards(pg)                                # nothing marked 👎 (D9 removes its 👍 again)
    pg.p.select_option("#ev-verdict", "none"); pg.wait(1200)
    assert cards(pg)
    pg.p.select_option("#ev-verdict", ""); pg.p.select_option("#ev-range", "3600"); pg.wait(1200)
    assert cards(pg)


def test_e3(page, world):
    """E3 Klik på en hændelse åbner den forstørret ved hændelsen; ← Tilbage går til Hændelser"""
    ev = world.get("ev_have")
    assert ev, "kræver G1"
    pg = page().open("events", 2500)
    pg.p.click(f"#ev-grid .evcard[data-ev='{ev['id']}']"); pg.wait(3000)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"]
    assert abs(pg.js("Video.cur()") - ev["start"]) < 15
    pg.p.click("#v-back"); pg.wait(1200)
    assert pg.js("document.querySelector('#view-events').classList.contains('active')")

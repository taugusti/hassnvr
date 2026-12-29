"""E. Events page"""


def cards(pg):
    return pg.js("[...document.querySelectorAll('#ev-grid .evcard')].map(c => c.innerText)")


def test_e1(page, world):
    """E1 Events are shown as cards with camera, type, time and picture"""
    assert world.get("ev_have"), "needs G1"
    pg = page().open("events", 2500)
    c = cards(pg)
    assert any("Have" in x and "person" in x for x in c), c
    assert any("Indkørsel" in x and "kamera-AI" in x for x in c), c
    assert pg.js("[...document.querySelectorAll('#ev-grid .evcard img')].filter(i => i.naturalWidth > 0).length") >= 1


def test_e2(page, world):
    """E2 The filters camera, type, verdict and time span work"""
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
    """E3 Clicking an event opens it enlarged at the event; ← Tilbage goes back to the Events page"""
    ev = world.get("ev_have")
    assert ev, "needs G1"
    pg = page().open("events", 2500)
    pg.p.click(f"#ev-grid .evcard[data-ev='{ev['id']}']"); pg.wait(3000)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"]
    assert abs(pg.js("Video.cur()") - ev["start"]) < 15
    pg.p.click("#v-back"); pg.wait(1200)
    assert pg.js("document.querySelector('#view-events').classList.contains('active')")


def test_e4(page, world):
    """E4 👍/👎 on an event card saves the verdict on the event (a second tap removes it); none in Enkel"""
    import time
    from conftest import api
    ev = world.get("ev_have")
    assert ev, "needs G1"
    pg = page().open("events", 2500)
    btn = f"#ev-grid .evcard[data-ev='{ev['id']}'] .vbtn"
    pg.p.click(btn + ":has-text('👎')"); pg.wait(800)
    get = lambda: next(e for e in api(f"api/events?camera=have&start={ev['start'] - 1}&end={ev['start'] + 1}") if e["id"] == ev["id"])  # noqa: E731
    assert get()["verdict"] == "fail"
    assert pg.js(f"document.querySelector(\"#ev-grid .evcard[data-ev='{ev['id']}']\").classList.contains('v-fail')")
    assert pg.js("[Video.mode]") == ["wall"] or not pg.js("document.querySelector('#view-video').classList.contains('active')"), \
        "the tap opened the event"
    pg.p.click(btn + ":has-text('👎')"); pg.wait(800)
    assert not get()["verdict"]
    # Enkel (Rikke): no 👍/👎 on the cards
    from test_80_simple_mobile import set_mode
    set_mode("rikke", "simple")
    pg2 = page(user="rikke").open("events", 2500)
    assert pg2.js("document.querySelectorAll('#ev-grid .evcard').length") > 0
    assert pg2.js("document.querySelectorAll('#ev-grid .vbtn').length") == 0, "👍/👎 on the cards in Enkel"


def test_e5(page, world):
    """E5 Back from an enlarged event, the events list is where it was (not back at the top)"""
    import time
    from conftest import fake
    # enough events for a long list on a phone
    for _ in range(8):
        fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "on"}); time.sleep(1.2)
        fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "off"}); time.sleep(6.5)
    for size in ({"width": 390, "height": 700, "mobile": True}, {"width": 800, "height": 500}):
        pg = page(**size).open("events", 2500)
        assert pg.js("document.documentElement.scrollHeight > innerHeight + 500"), "the list is too short to scroll"
        ids = pg.js("[...document.querySelectorAll('#ev-grid .evcard')].map(c => c.dataset.ev)")
        target = ids[min(len(ids) - 1, 8)]
        sel = f"#ev-grid .evcard[data-ev='{target}']"
        pg.js(f"document.querySelector(\"{sel}\").scrollIntoView({{block: 'center'}})"); pg.wait(500)
        y = pg.js("scrollY")
        assert y > 200, y
        pg.p.click(sel + " img"); pg.wait(2500)
        assert pg.js("Video.mode") == "single"
        pg.p.click("#v-back"); pg.wait(2000)
        assert pg.js("document.querySelector('#view-events').classList.contains('active')")
        assert abs(pg.js("scrollY") - y) < 80, (pg.js("scrollY"), y)
        r = pg.js(f"(() => {{ const r = document.querySelector(\"{sel}\").getBoundingClientRect(); return [r.top, r.bottom, innerHeight]; }})()")
        assert r[1] > 0 and r[0] < r[2], ("the card is not in view", r)

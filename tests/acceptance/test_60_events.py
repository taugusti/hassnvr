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
    """E2 The filters (camera and type) are folded away under "Filtre" and work; there is no time-span or verdict filter"""
    pg = page().open("events", 2500)
    assert not pg.js("document.querySelector('#ev-filters').open"), "the filters are not folded away"
    assert not pg.p.is_visible("#ev-camera")
    assert not pg.js("!!document.querySelector('#ev-range, #ev-verdict')"), "time-span/verdict filter still there"
    pg.p.click("#ev-filters summary"); pg.wait(300)
    pg.p.select_option("#ev-camera", "have"); pg.wait(1200)
    assert cards(pg) and all("Have" in x for x in cards(pg))
    assert "Have" in pg.js("$('#ev-filters summary').textContent"), "the folded line does not show the filter in use"
    pg.p.select_option("#ev-camera", ""); pg.wait(1200)
    pg.p.select_option("#ev-label", "kamera-AI"); pg.wait(1200)
    assert cards(pg) and all("kamera-AI" in x for x in cards(pg))
    pg.p.select_option("#ev-label", ""); pg.wait(800)


def test_e6(page, world):
    """E6 One folded section per day with events (newest first, with the number of events); today is open, older days open on a tap"""
    import os
    import sqlite3
    import time
    # an event from 3 days ago (the test cannot wait for one): written straight into hassnvr's database
    old = time.time() - 3 * 86400
    db = sqlite3.connect(os.path.join(world["data"], "hassnvr.db"))
    db.execute("INSERT INTO events (camera, label, source, start, end) VALUES ('dor', 'person', 'test', ?, ?)",
               (old, old + 20))
    db.commit(); db.close()
    pg = page().open("events", 2500)
    days = pg.js("[...document.querySelectorAll('#ev-grid details.evday')].map(d => [d.open, d.querySelector('summary').innerText, d.querySelectorAll('.evcard').length])")
    assert len(days) >= 2, days
    assert days[0][0] and days[0][1].startswith("I dag") and days[0][2] > 0, days
    assert not days[-1][0] and days[-1][2] == 0 and "1 hændelse" in days[-1][1], days
    pg.p.click("#ev-grid details.evday:last-child summary"); pg.wait(800)
    last = pg.js("(() => { const d = [...document.querySelectorAll('#ev-grid details.evday')].pop(); return [d.open, d.innerText]; })()")
    assert last[0] and "Dør" in last[1] and "person" in last[1], last
    # today can be folded, and stays as the user left it after "Opdater"
    pg.p.click("#ev-grid details.evday:first-child summary"); pg.wait(300)
    pg.p.click("#ev-filters summary"); pg.p.click("#ev-refresh"); pg.wait(1500)
    assert not pg.js("document.querySelector('#ev-grid details.evday').open")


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

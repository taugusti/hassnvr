"""C. Timeline"""
import re
import time

from conftest import api, colour_is

LABELS_JS = """() => { window._txt = []; const f = CanvasRenderingContext2D.prototype.fillText;
  CanvasRenderingContext2D.prototype.fillText = function (t, ...a) { window._txt.push(String(t)); return f.call(this, t, ...a); }; }"""


def labels(pg):
    pg.js("window._txt = []; Video.draw()")
    return [t for t in pg.js("window._txt") if re.match(r"^\d\d[:.]\d\d$", t)]


def a_recording(cam="dor", back=40):
    """a moment with recording on both sides (back seconds ago)"""
    from conftest import wait_for, world_started
    wait_for(lambda: time.time() - world_started() > back + 25, back + 60, 1, "enough recording")
    t = time.time() - back
    segs = api(f"api/segments?camera={cam}&start={t - 60}&end={t + 60}")
    assert any(s["start"] <= t <= s["end"] for s in segs), "no recording to test with"
    return t


def test_c1(page):
    """C1 The timeline shows ±12 hours around the marker when the page opens"""
    pg = page().open()
    assert pg.js("Video.span") == 24 * 3600
    assert abs(pg.js("Video.xToTime(0) - Video.cur()") + 12 * 3600) < 60


def test_c2(page):
    """C2 Zooming with the mouse wheel changes the time span; the labels are round times"""
    pg = page().open()
    pg.js(LABELS_JS)
    for span, step_min in ((24 * 3600, 60), (3600, 5)):
        pg.js(f"Video.setSpan({span})")
        txt = labels(pg)
        assert len(txt) >= 4, txt
        mins = [int(t[-2:]) for t in txt]
        assert all(m % step_min == 0 for m in mins) or all(m % 5 == 0 for m in mins), txt
    pg.p.query_selector("#timeline").scroll_into_view_if_needed()
    box = pg.p.query_selector("#timeline").bounding_box()
    pg.p.mouse.move(box["x"] + box["width"] / 2, box["y"] + 10)
    before = pg.js("Video.span")
    pg.p.mouse.wheel(0, -400); pg.wait(600)
    assert pg.js("Video.span") < before


def test_c3(page):
    """C3 Dragging the timeline moves time back, and "● Live" returns to live"""
    pg = page().open()
    pg.js("Video.setSpan(3600)")
    pg.p.query_selector("#timeline").scroll_into_view_if_needed()
    box = pg.p.query_selector("#timeline").bounding_box()
    y = box["y"] + 10
    pg.p.mouse.move(box["x"] + box["width"] * 0.3, y); pg.p.mouse.down()
    pg.p.mouse.move(box["x"] + box["width"] * 0.5, y, steps=8); pg.p.mouse.up()
    pg.wait(800)
    assert pg.js("Video.live") is False
    behind = pg.js("Date.now() / 1000 - Video.cur()")
    assert 400 < behind < 1000, behind          # 20 % of an hour ≈ 720 s
    pg.p.click("#v-golive"); pg.wait(800)
    assert pg.js("Video.live") is True


def test_c4(page, world):
    """C4 Recorded periods and events are fetched and drawn for the time span shown"""
    pg = page().open()
    pg.js("Video.select('have')"); pg.wait(1500)
    assert pg.js("Video.segs.length") > 2
    assert pg.js("Video.events.length") >= 1          # G1 made one


def test_c5(page):
    """C5 −10s / +10s move the time by 10 seconds"""
    pg = page().open()
    t = a_recording()
    pg.js(f"Video.seek({t})"); pg.wait(500)
    pg.js("Video.setPlaying(false)")
    a = pg.js("Video.cur()")
    pg.p.click("#v-rew"); pg.wait(300)
    assert abs(pg.js("Video.cur()") - (a - 10)) < 2
    pg.p.click("#v-fwd"); pg.p.click("#v-fwd"); pg.wait(300)
    assert abs(pg.js("Video.cur()") - (a + 10)) < 2


def test_c6(page, world):
    """C6 ⏮ / ⏭ jump to the previous/next event"""
    ev = world.get("ev_have")
    assert ev, "needs G1"
    pg = page().open()
    pg.js("Video.select('have')"); pg.wait(1200)
    pg.js(f"Video.seek({ev['start'] + 120})"); pg.wait(600)
    pg.p.click("#v-prevev"); pg.wait(1500)
    assert abs(pg.js("Video.cur()") - (ev["start"] - 3)) < 4
    pg.js(f"Video.seek({ev['start'] - 300})"); pg.wait(600)
    pg.p.click("#v-nextev"); pg.wait(1500)
    assert abs(pg.js("Video.cur()") - (ev["start"] - 3)) < 4


def test_c7(page):
    """C7 The wall in playback shows a picture from the right camera at that time"""
    pg = page().open()
    t = a_recording()
    pg.js(f"Video.seek({t})"); pg.wait(5000)
    for cam in ("have", "dor"):
        rgb = pg.js("(id) => __colour([...document.querySelectorAll('#wall .tile')].find(t => t.dataset.id === id).querySelector('img'))", cam)
        assert colour_is(rgb, cam), f"{cam}: {rgb}"


def test_c8(world):
    """C8 Minutes without an event on a camera recording on events are not shown as recorded"""
    ev = world.get("ev_ai")
    assert ev, "needs G2"
    now = time.time()
    segs = api(f"api/segments?camera=indkorsel&start={now - 3600}&end={now}")
    # everything shown must be near an event (pre 3 s / post 5 s, a segment is 10 s)
    evs = api(f"api/events?camera=indkorsel&start={now - 3600}&end={now + 60}")
    def near(s):
        return any(s["end"] >= e["start"] - 15 and s["start"] <= (e["end"] or now) + 15 for e in evs)
    assert segs and all(near(s) for s in segs), [(s["start"], s["end"]) for s in segs if not near(s)]

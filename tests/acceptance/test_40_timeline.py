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


def _two_events(world):
    """Two events on Indkørsel (records only on events) with ~65 s without recording between them"""
    from conftest import fake, wait_for
    if "two_events" in world:
        return world["two_events"]
    t0 = time.time() - 1
    for _ in range(2):
        fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "on"}); time.sleep(3)
        fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "off"}); time.sleep(75)
    evs = wait_for(lambda: (lambda l: l if len(l) >= 2 else None)(
        sorted([e for e in api(f"api/events?camera=indkorsel&start={t0}&end={time.time() + 60}")
                if e["end"] and e["label"] == "bevægelse"], key=lambda e: e["start"])), 30, what="two events")
    a, b = evs[0], evs[-1]
    # pre 3 s / post 5 s around an event, rounded to whole 10 s segments
    gap = [s for s in api(f"api/segments?camera=indkorsel&start={a['end'] + 20}&end={b['start'] - 20}")
           if s["end"] > a["end"] + 20 and s["start"] < b["start"] - 20]
    assert not gap, ("recording in the gap", gap)
    world["two_events"] = (a, b)
    return a, b


def _drag(pg, frac):
    """drag the timeline by frac of its width (positive = to the right = back in time)"""
    pg.p.query_selector("#timeline").scroll_into_view_if_needed()
    box = pg.p.query_selector("#timeline").bounding_box()
    y, x0 = box["y"] + box["height"] / 2, box["x"] + box["width"] * 0.5
    pg.p.mouse.move(x0, y); pg.p.mouse.down()
    pg.p.mouse.move(x0 + box["width"] * frac, y, steps=10); pg.p.mouse.up()


def test_c9(page, world):
    """C9 Dragging back into time without recordings, clearly away from the event: goes to the previous event – also when it is outside the timeline's view"""
    a, b = _two_events(world)
    pg = page().open()
    pg.js(f"Video.openCam('indkorsel', {b['start'] - 3})"); pg.wait(3000)
    pg.js("Video.setSpan(120)"); pg.wait(300)                         # a's start is outside the visible ±60 s
    assert pg.js(f"Video.xToTime(0) > {a['start']}"), "the previous event is visible – the test needs it outside"
    _drag(pg, 0.3)                                                     # ~36 s back: into the gap
    pg.wait(4000)
    assert abs(pg.js("Video.cur()") - (a["start"] - 3)) < 8, (pg.js("Video.cur()") - a["start"], "did not go to the previous event")


def test_c10(page, world):
    """C10 Dragging forward into time without recordings: goes to the next event – not back to the one you came from"""
    a, b = _two_events(world)
    pg = page().open()
    pg.js(f"Video.openCam('indkorsel', {a['start'] - 3})"); pg.wait(3000)
    pg.js("Video.setSpan(120)"); pg.wait(300)
    _drag(pg, -0.3)                                                    # ~36 s forward: into the gap
    pg.wait(4000)
    assert abs(pg.js("Video.cur()") - (b["start"] - 3)) < 8, (pg.js("Video.cur()") - b["start"], "did not go to the next event")
    # a short drag inside the event stays where you let go
    pg.js(f"Video.seek({b['start'] + 2})"); pg.wait(1500)
    t = pg.js("Video.cur()")
    _drag(pg, -0.02); pg.wait(2500)                                    # ~2 s forward
    assert abs(pg.js("Video.cur()") - (t + 2 + 2.5)) < 5, "a short drag jumped away"

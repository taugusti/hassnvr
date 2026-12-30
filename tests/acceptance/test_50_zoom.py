"""D. Enlarged camera ("zoom")"""
import time

from conftest import api, colour_is, BASE, http
from test_40_timeline import a_recording

CUR_VIDEO = "(() => { const l = document.querySelector('#v-live video'); if (Video.live && l) return l; return Video.vids[Video.idx]; })()"


def frames(pg):
    return pg.js(f"__frames({CUR_VIDEO})")


def colour(pg):
    return pg.js(f"__colour({CUR_VIDEO})")


def open_cam(pg, cam, t=None):
    pg.js(f"Video.openCam('{cam}', {'null' if t is None else t})")


def test_d1(page):
    """D1 Live: real video that moves, the badge shows ● LIVE and the button ⏸"""
    pg = page().open()
    open_cam(pg, "have"); pg.wait(5000)
    a = frames(pg); pg.wait(3000); b = frames(pg)
    assert (b - a) / 3 >= 5, f"{(b - a) / 3:.1f} billeder/s"
    assert colour_is(colour(pg), "have"), colour(pg)
    assert pg.js("$('#v-badge').textContent").startswith("● LIVE")
    assert pg.js("$('#v-play').textContent") == "⏸"


def test_d2(page):
    """D2 Pause freezes the live picture, ▶ returns to live"""
    pg = page().open()
    open_cam(pg, "dor"); pg.wait(4000)
    pg.p.click("#v-play"); pg.wait(500)
    assert "pause" in pg.js("$('#v-badge').textContent")
    a = pg.js("document.querySelector('#v-live video').currentTime"); pg.wait(1500)
    assert pg.js("document.querySelector('#v-live video').currentTime") == a
    pg.p.click("#v-play"); pg.wait(4000)
    assert pg.js("$('#v-badge').textContent").startswith("● LIVE")
    a = frames(pg); pg.wait(2000)
    assert frames(pg) > a


def test_d3(page):
    """D3 Playback: video within 8 s, it moves, right camera, the clock follows the video"""
    t = a_recording("dor", 60)
    # start 1 s into a recording: the frame counter belongs to one <video>, and the player changes to the other one
    # at the next recording, which made this measurement fail at random (crossing the boundary is D4)
    seg = next(s for s in api(f"api/segments?camera=dor&start={t - 60}&end={t + 60}")
               if s["start"] <= t <= s["end"] and s["end"] - s["start"] >= 8)
    t = seg["start"] + 1
    pg = page().open()
    open_cam(pg, "dor", t)
    t0 = time.time()
    while time.time() - t0 < 8 and not pg.js(f"{CUR_VIDEO}.currentTime > 0 && !{CUR_VIDEO}.paused"):
        pg.wait(250)
    assert pg.js(f"!{CUR_VIDEO}.paused"), "video did not start within 8 s"
    start_clock, start_wall = pg.js("Video.cur()"), time.time()
    a = frames(pg); pg.wait(4000); b = frames(pg)
    if (b - a) / 4 < 5:          # the 2-core test machine is sometimes busy with the other recordings: measure once more
        a = frames(pg); pg.wait(4000); b = frames(pg)
    assert (b - a) / 4 >= 5, f"{(b - a) / 4:.1f} billeder/s"
    assert colour_is(colour(pg), "dor"), colour(pg)
    assert abs(start_clock - t) < 3, start_clock - t
    moved = pg.js("Video.cur()") - start_clock
    assert abs(moved - (time.time() - start_wall)) < 3, moved


def test_d4(page):
    """D4 Playback continues across the boundary between two recordings"""
    t = a_recording("dor", 80)
    segs = api(f"api/segments?camera=dor&start={t - 30}&end={t + 30}")
    s = next(s for s in segs if s["start"] <= t <= s["end"])
    pg = page().open()
    open_cam(pg, "dor", s["end"] - 3); pg.wait(9000)
    assert pg.js("Video.cur()") > s["end"] + 2, "playback did not go on to the next recording"
    assert pg.js(f"!{CUR_VIDEO}.paused")


def test_d5(page):
    """D5 Speed 2× plays about twice as fast"""
    t = a_recording("dor", 120)
    pg = page().open()
    open_cam(pg, "dor", t); pg.wait(4000)
    pg.p.select_option("#v-speed", "2"); pg.wait(500)
    a = pg.js("Video.cur()"); pg.wait(4000)
    moved = pg.js("Video.cur()") - a
    assert 6 <= moved <= 10, moved


def test_d6(page):
    """D6 ← Tilbage (and Esc) returns to the wall"""
    pg = page().open()
    open_cam(pg, "have"); pg.wait(1500)
    assert pg.p.is_visible("#v-back")
    pg.p.click("#v-back"); pg.wait(1000)
    assert pg.js("Video.mode") == "wall"
    open_cam(pg, "have"); pg.wait(1500)
    pg.p.keyboard.press("Escape"); pg.wait(1000)
    assert pg.js("Video.mode") == "wall"


def test_d7(page):
    """D7 ⬇ downloads the current clip"""
    t = a_recording("dor", 60)
    pg = page().open()
    open_cam(pg, "dor", t); pg.wait(3000)
    with pg.p.expect_download() as dl:
        pg.p.click("#v-download")
    path = dl.value.path()
    assert open(path, "rb").read(8)[4:8] == b"ftyp"


def test_d8(page):
    """D8 Deep link #play=<camera>@<time> opens the recording at that time"""
    t = a_recording("have", 60)
    pg = page()
    pg.p.goto(BASE + f"#play=have@{int(t)}"); pg.wait(5000)
    assert pg.js("[Video.mode, Video.cam]") == ["single", "have"]
    assert abs(pg.js("Video.cur()") - t) < 8


def test_d13(page, world):
    """D13 A notification link (/app/<slug>#play=<camera>@<time> on the Home Assistant page) opens the NVR zoomed in on that event"""
    ev = world.get("ev_have")
    assert ev, "needs G1"
    pg = page()
    # Home Assistant's own page around the NVR: the link's #play=… is on that page, the NVR runs in an iframe in it
    outer = BASE + "__ha/app/a1b2_hassnvr"
    pg.p.route(BASE + "__ha/**", lambda r: r.fulfill(status=200, content_type="text/html", body=(
        '<!doctype html><body style="margin:0"><iframe id="nvr" src="/" '
        'style="border:0;width:100vw;height:100vh"></iframe>')))
    pg.p.goto(outer + f"#play=have@{int(ev['start'])}")
    pg.wait(6000)
    f = pg.p.frame_locator("#nvr")
    nvr = pg.p.frames[1]
    assert nvr.evaluate("[Video.mode, Video.cam]") == ["single", "have"], "the link did not zoom in on the camera"
    assert abs(nvr.evaluate("Video.cur()") - ev["start"]) < 12, "not at the event"
    nvr.evaluate("Video.setPlaying(false); Video.vids.forEach(v => v.pause()); Video.seek(%f); Video.verdictUpdate()" % (ev["start"] + 1))
    pg.wait(800)
    assert f.locator("#v-verdict").is_visible(), "the event's 👍/👎 are not shown"
    assert "play=" not in pg.p.evaluate("location.hash"), "the link stays on the page (a reload would jump back)"


def test_d14(page, world):
    """D14 👍/👎 are shown in every enlarged view at an event in Avanceret (live during an ongoing event, pc, portrait, landscape) – and never in Enkel"""
    import time
    from conftest import fake
    from test_80_simple_mobile import set_mode
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "on"})
    try:
        time.sleep(3)
        for user, mode in (("thomas", "advanced"), ("rikke", "simple")):
            set_mode(user, mode)
            for size in ({}, {"width": 390, "height": 800, "mobile": True}, {"width": 800, "height": 360, "mobile": True}):
                pg = page(user=user, **size).open(wait=1500)
                pg.js("Video.openCam('have', null)"); pg.wait(3000)
                assert pg.js("Video.live"), "not live"
                if mode == "simple":
                    assert not pg.p.is_visible("#v-verdict"), (size, "👍/👎 shown in Enkel")
                    continue
                assert pg.p.is_visible("#v-verdict"), (mode, size, "no 👍/👎 during the ongoing event")
                box = pg.p.query_selector("#v-verdict").bounding_box()
                vw = pg.js("[innerWidth, innerHeight]")
                assert box["x"] >= 0 and box["x"] + box["width"] <= vw[0] and box["y"] + box["height"] <= vw[1], (mode, size, box)
    finally:
        fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "off"})


def _overlap(world):
    """PIR "bevægelse" and, 4 s later, the camera AI on Indkørsel – two events at the same time (like 29/12 11:54)"""
    import time
    from conftest import fake, wait_for
    if "overlap" in world:
        return world["overlap"]
    t0 = time.time() - 1
    fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "on"}); time.sleep(4)
    fake("/_test/onvif/18080", {"motion": True}); time.sleep(8)
    fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "off"})
    fake("/_test/onvif/18080", {"motion": False})
    evs = wait_for(lambda: [e for e in api(f"api/events?camera=indkorsel&start={t0}&end={time.time() + 60}") if e["end"]]
                   if len([e for e in api(f"api/events?camera=indkorsel&start={t0}&end={time.time() + 60}") if e["end"]]) >= 2
                   else None, 30, what="two overlapping events")
    pir = next(e for e in evs if e["label"] == "bevægelse")
    ai = next(e for e in evs if e["label"] == "kamera-AI")
    world["overlap"] = (pir, ai)
    return pir, ai


def test_d15(page, world):
    """D15 Overlapping events (PIR "bevægelse" + AI): one 👍/👎 row each, the event opened from its card first, and 👍 marks only that event"""
    pir, ai = _overlap(world)
    pg = page().open("events", 2500)
    pg.p.click(f"#ev-grid .evcard[data-ev='{pir['id']}'] img"); pg.wait(3000)
    pg.js("Video.setPlaying(false); Video.vids.forEach(v => v.pause())")
    pg.js(f"Video.seek({ai['start'] + 2})"); pg.wait(1500)
    rows = pg.js("[...document.querySelectorAll('#v-verdict .vrow')].map(r => [+r.dataset.ev, r.innerText])")
    assert [r[0] for r in rows][:2] == [pir["id"], ai["id"]], rows
    assert "bevægelse" in rows[0][1] and "kamera-AI" in rows[1][1], rows
    pg.p.click(f"#v-verdict .vrow[data-ev='{pir['id']}'] .vbtn:has-text('👍')"); pg.wait(1500)
    got = {e["id"]: e["verdict"] for e in api(f"api/events?camera=indkorsel&start={pir['start'] - 1}&end={ai['start'] + 1}")}
    assert got[pir["id"]] == "ok" and not got[ai["id"]], got
    pg.p.click(f"#v-verdict .vrow[data-ev='{pir['id']}'] .vbtn:has-text('👍')"); pg.wait(1500)


def test_d16(page, world):
    """D16 A tap on 👍/👎 shows at once, even when saving is slow, and a reload meanwhile does not undo it"""
    import time
    pir, ai = _overlap(world)
    pg = page().open("events", 2500)
    pg.p.click(f"#ev-grid .evcard[data-ev='{ai['id']}'] img"); pg.wait(3000)
    pg.js("Video.setPlaying(false); Video.vids.forEach(v => v.pause())")
    pg.js(f"Video.seek({ai['start'] + 2})"); pg.wait(1500)
    cdp = pg.p.context.new_cdp_session(pg.p)                  # slow network from now on (like Nabu Casa on 4G)
    cdp.send("Network.enable")
    cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 2500,
                                                  "downloadThroughput": -1, "uploadThroughput": -1})
    first = pg.js("+document.querySelector('#v-verdict .vrow').dataset.ev")
    assert first == ai["id"], "opened from the AI card, but the AI event is not first (like 29/12 11:38)"
    btn = f"#v-verdict .vrow[data-ev='{ai['id']}'] .vbtn:has-text('👎')"
    t = time.time()
    pg.p.click(btn)
    pg.p.wait_for_selector(btn + ".on", timeout=1000)
    assert time.time() - t < 1.0
    pg.js("Video.reload()"); pg.wait(1000)                    # a reload while the save is still on its way
    assert pg.p.query_selector(btn + ".on"), "the mark disappeared again"
    pg.wait(6000)
    assert next(e for e in api(f"api/events?camera=indkorsel&start={ai['start'] - 1}&end={ai['start'] + 1}") if e["id"] == ai["id"])["verdict"] == "fail"
    pg.p.click(btn); pg.wait(7000)
    assert not next(e for e in api(f"api/events?camera=indkorsel&start={ai['start'] - 1}&end={ai['start'] + 1}") if e["id"] == ai["id"])["verdict"]


def test_d9(page, world):
    """D9 👍/👎 at an event is stored on the event and can be removed again"""
    ev = world.get("ev_have")
    assert ev, "needs G1"
    pg = page().open()
    open_cam(pg, "have", ev["start"] + 1); pg.wait(3000)
    pg.js("Video.setPlaying(false); Video.vids.forEach(v => v.pause())"); pg.wait(300)
    pg.js("Video.verdictUpdate()")
    assert pg.p.is_visible("#v-verdict")
    pg.p.click("#v-verdict .vbtn:has-text('👍')"); pg.wait(800)
    get = lambda: next(e for e in api(f"api/events?camera=have&start={ev['start'] - 1}&end={ev['start'] + 1}") if e["id"] == ev["id"])
    assert get()["verdict"] == "ok"
    pg.p.click("#v-verdict .vbtn:has-text('👍')"); pg.wait(800)
    assert not get()["verdict"]


def test_d10(page, world):
    """D10 If a recording file is missing, playback skips ahead"""
    import os
    t = a_recording("dor", 150)
    segs = api(f"api/segments?camera=dor&start={t - 30}&end={t + 40}")
    s = next(s for s in segs if s["start"] <= t <= s["end"])
    f = os.path.join(world["storage"], s["path"])
    os.rename(f, f + ".gone")
    try:
        pg = page().open()
        open_cam(pg, "dor", s["start"] + 1); pg.wait(9000)
        assert pg.js("Video.cur()") > s["end"], "playback got stuck at the missing file"
    finally:
        os.rename(f + ".gone", f)

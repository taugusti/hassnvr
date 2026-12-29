"""G. Event sources (run early, so the other sections have events to show)"""
import time

from conftest import api, fake, wait_for, BASE, http, colour_is
import io


def events(cam, since):
    return [e for e in api(f"api/events?camera={cam}&start={since}&end={time.time() + 60}")]


def jpeg_colour(body):
    from PIL import Image
    im = Image.open(io.BytesIO(body)).convert("RGB")
    w, h = im.size
    return list(im.crop((0, 0, int(w * 0.3), int(h * 0.3))).resize((1, 1), Image.BOX).getpixel((0, 0)))


def test_g1(world):
    """G1 An HA sensor gives an event with the right type and a picture from the right camera; it ends on off"""
    t0 = time.time() - 1
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "on"})
    ev = wait_for(lambda: [e for e in events("have", t0) if e["label"] == "person"], 15, what="event")[0]
    assert ev["end"] is None
    ev = wait_for(lambda: [e for e in events("have", t0) if e["snapshot"]], 20, what="picture")[0]
    status, body = http("GET", BASE + "rec/" + ev["snapshot"])
    assert status == 200 and colour_is(jpeg_colour(body), "have"), jpeg_colour(body)
    time.sleep(6)
    fake("/_test/state", {"entity_id": "binary_sensor.test_have", "state": "off"})
    ev = wait_for(lambda: [e for e in events("have", t0) if e["end"]], 20, what="afsluttet")[0]
    assert ev["end"] - ev["start"] >= 5
    world["ev_have"] = ev


def test_g2(world):
    """G2 The camera's own AI (ONVIF) gives a kamera-AI event, which ends when the AI ends"""
    fake("/_test/reset", {})
    fake("/_test/plates", {"plates": ["AB12345", "CJ 35 202"]})
    t0 = time.time() - 1
    fake("/_test/onvif/18080", {"motion": True})
    wait_for(lambda: [e for e in events("indkorsel", t0) if e["label"] == "kamera-AI"], 20, what="kamera-AI")
    time.sleep(8)
    fake("/_test/onvif/18080", {"motion": False})
    ev = wait_for(lambda: [e for e in events("indkorsel", t0) if e["label"] == "kamera-AI" and e["end"]], 20,
                  what="kamera-AI slut")[0]
    world["ev_ai"] = ev


def test_g4(world):
    """G4 Number plates: 3 pictures to AI Task; a foreign plate goes to the to-do list, an own plate does not"""
    assert "ev_ai" in world, "needs G2"
    calls = wait_for(lambda: [c for c in fake("/_test/calls")["calls"] if c["service"].startswith("todo.")], 90,
                     2, "to-do kald")
    ai = [c for c in fake("/_test/calls")["calls"] if c["service"] == "ai_task.generate_data"]
    assert ai and len(ai[0]["data"]["attachments"]) == 3, ai
    items = [c["data"]["item"] for c in calls]
    assert any(i.startswith("AB12345") for i in items), items
    assert not any("CJ" in i for i in items), items


def test_g5(world):
    """G5 At most one number-plate check per camera per 20 s"""
    fake("/_test/reset", {})
    for _ in range(3):
        fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "on"}); time.sleep(1.5)
        fake("/_test/state", {"entity_id": "binary_sensor.test_pir", "state": "off"}); time.sleep(1.5)
    time.sleep(15)
    ai = [c for c in fake("/_test/calls")["calls"] if c["service"] == "ai_task.generate_data"]
    assert len(ai) <= 1, f"{len(ai)} checks in 10 s"


def test_g3(world):
    """G3 Camera recording on events: the recording around the event is kept and can be played"""
    ev = world.get("ev_ai")
    assert ev, "needs G2"
    def kept():
        segs = api(f"api/segments?camera=indkorsel&start={ev['start'] - 30}&end={ev['end'] + 30}")
        return segs if any(s["start"] <= ev["start"] + 2 and s["end"] >= ev["start"] for s in segs) else None
    segs = wait_for(kept, 60, 2, "segment at the event")
    status, body = http("GET", BASE + "rec/" + segs[0]["path"])
    assert status == 200 and body[4:8] == b"ftyp"


def test_g6(world):
    """G6 Notification in HA when a camera stops working ("x af y kameraer virker")"""
    def note():
        for c in fake("/_test/calls")["all"]:
            if c["service"] == "persistent_notification.create":
                return c
    c = wait_for(note, 120, 3, "notification")
    assert "kameraer" in (c["data"].get("message", "") + c["data"].get("title", "")), c

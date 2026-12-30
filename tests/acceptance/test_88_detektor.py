"""O. The person and animal model (0.22.0): O1–O6 hassnvr with a stand-in detector, O7–O11 the real detector add-on"""
import asyncio
import io
import json
import os
import random
import subprocess
import sys
import time

import pytest
from conftest import APP, BASE, HERE, OUT, REPO, api, fake, http, wait_for
from PIL import Image, ImageFilter

PIR = "binary_sensor.test_have"
PY = os.environ.get("DETEKTOR_PY", os.path.join(OUT, "detektor-venv", "bin", "python"))     # made by run.sh
URL = "http://127.0.0.1:18098"


def mode(m):
    return fake("/_test/detector", {"mode": m})


def calls():
    return fake("/_test/detector", {})["calls"]


def event(seconds=1.0):
    """motion on and off again -> the new event's id"""
    t = time.time()
    fake("/_test/state", {"entity_id": PIR, "state": "on"})
    ev = wait_for(lambda: next((e for e in api(f"api/events?camera=have&start={t - 1}&end={t + 60}") if e["start"] >= t - 1), None), 15, .2, "the event")
    time.sleep(seconds)
    fake("/_test/state", {"entity_id": PIR, "state": "off"})
    wait_for(lambda: get(ev["id"])["end"], 10, .2, "the end of the event")
    return ev["id"]


def get(ev_id):
    now = time.time()
    return next(e for e in api(f"api/events?camera=have&start={now - 7200}&end={now + 5}&limit=2000") if e["id"] == ev_id)


def judged(ev_id, timeout=40):
    return wait_for(lambda: get(ev_id) if get(ev_id).get("ai") else None, timeout, .5, "the model's answer")


def test_o1(world):
    """O1 The model is off by default, and then no pictures are sent to it"""
    code = "import settings,verify;s=settings.from_dict({'cameras':[]});print(s.detector);" \
           "v=verify.Verifier(lambda:s,None);v.trigger(None,1);print(v.queue.qsize(),v.status()['on'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=APP, capture_output=True, text=True)
    assert out.stdout.split() == ["False", "0", "False"], out
    assert "\n  detector: false\n" in open(os.path.join(REPO, "hassnvr", "config.yaml")).read()


def test_o2(world):
    """O2 Person found: the event is marked, and its picture is replaced by the one where the person was found"""
    mode("person")
    ev = judged(event())
    assert ev["ai"] == "person" and ev["ai_info"]["score"] == .82 and ev["ai_info"]["frames"] == 2, ev
    c = calls()
    assert [x["first"] for x in c] == ["1", "0"] and all(x["jpeg"] and x["camera"] == "have" for x in c), "the search stops at the first find"
    r, g, b = Image.open(io.BytesIO(http("GET", BASE + "rec/" + ev["snapshot"])[1])).convert("RGB").resize((1, 1)).getpixel((0, 0))
    assert abs(r - 143) < 25 and g < 80 and b > 150, (r, g, b)
    world["ai_hit"] = ev["id"]


def test_o3(world):
    """O3 Nobody found: the event is marked, but neither event nor recording is removed"""
    mode("ingen")
    ev = judged(event())
    assert ev["ai"] == "ingen" and 1 <= ev["ai_info"]["frames"] <= 6 and ev["snapshot"] and not ev["verdict"], ev
    wait_for(lambda: [s for s in api(f"api/segments?camera=have&start={ev['start']}&end={ev['end']}")], 40, 2, "the recording")
    assert get(ev["id"])["ai"] == "ingen"
    world["ai_none"] = ev["id"]


def test_o4(page, world):
    """O4 The Hændelser page shows the model's answer, counts what it would sort out, and can filter"""
    assert world.get("ai_hit") and world.get("ai_none"), "needs O2 and O3"
    pg = page().open("events", 2500)
    txt = lambda i: pg.js(f"(document.querySelector(\"#ev-grid .evcard[data-ev='{i}']\") || {{}}).innerText || ''")  # noqa: E731
    assert "🤖 person 82 %" in txt(world["ai_hit"]) and "🤖 ingen person/dyr" in txt(world["ai_none"])
    total = [e for e in api(f"api/events?start={time.time() - 86400}&end={time.time()}&limit=1000") if e["ai"] in ("person", "dyr", "ingen")]
    hits = sum(e["ai"] != "ingen" for e in total)
    assert f"i {hits} af {len(total)} vurderede" in pg.js("document.querySelector('#ev-ai-sum').innerText")
    pg.shot("o4_haendelser")
    pg.p.click("#ev-filters summary"); pg.wait(300)          # the filters are folded away (0.23.0)
    pg.p.select_option("#ev-ai", "hit"); pg.wait(1200)
    assert txt(world["ai_hit"]) and not txt(world["ai_none"])
    pg.p.select_option("#ev-ai", "ingen"); pg.wait(1200)
    assert not txt(world["ai_hit"]) and txt(world["ai_none"])


def test_o5(world):
    """O5 The detector answers with an error: event and picture still come, recording goes on, and it works again afterwards"""
    mode("fejl")
    ev = judged(event())
    assert ev["ai"] == "fejl" and "hukommelse" in ev["ai_info"]["error"] and ev["snapshot"], ev
    assert "hukommelse" in api("api/status")["detector"]["error"]
    assert next(c for c in api("api/cameras") if c["id"] == "have")["recorder"]["state"] == "recording"
    mode("ingen")
    assert judged(event())["ai"] == "ingen" and api("api/status")["detector"]["error"] == ""


def test_o6(world):
    """O6 Many events at once: the queue does not grow, the surplus is marked "ikke nået", and all events are there"""
    mode("langsom")
    ids = [event(.1) for _ in range(8)]
    assert api("api/status")["detector"]["waiting"] <= 3
    mode("ingen")
    states = [judged(i, 90)["ai"] for i in ids]
    assert len(set(ids)) == 8 and "sprunget" in states and "ingen" in states and set(states) <= {"sprunget", "ingen"}, states


# the real detector app -----------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def detektor():
    log = open(os.path.join(OUT, "detektor.log"), "w")
    p = subprocess.Popen([PY, os.path.join(REPO, "hassnvr_detektor", "server.py")], env=dict(os.environ, PORT="18098"), stdout=log, stderr=log)
    try:
        wait_for(lambda: http("GET", URL + "/")[1]["ok"], 60, .5, "the detector")
        yield p
    finally:
        p.terminate()
        p.wait(10)


def scene(figure=None, height=0.0, x=.5, foot=.8, noise=0, size=(1280, 720)):
    """A lawn with a hedge, slightly different noise each time, and perhaps a figure (height as part of the picture's)."""
    rnd = random.Random(5)
    im = Image.new("RGB", (64, 36))
    im.putdata([(60 + rnd.randrange(30), (95 if y > 12 else 60) + rnd.randrange(30), 50 + rnd.randrange(20)) for y in range(36) for _ in range(64)])
    im = im.resize(size, Image.BICUBIC)
    grain = Image.effect_noise(size, 12 + noise).convert("RGB")
    im = Image.blend(im, grain, .12)
    if figure:
        f = Image.open(os.path.join(HERE, "..", "figures", figure + ".png"))
        h = round(size[1] * height)
        f = f.resize((round(f.width * h / f.height), h), Image.LANCZOS)
        im.paste(f, (round(size[0] * x - f.width / 2), round(size[1] * foot) - h), f)
    return im.filter(ImageFilter.GaussianBlur(.6))


def look(im, camera, first=False, zones=None):
    """through hassnvr's own code, so both ends of the call are tested"""
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    code = ("import asyncio,aiohttp,json,sys,verify\n"
            "async def go():\n"
            " async with aiohttp.ClientSession() as h:\n"
            f"  print(json.dumps(await verify.ask(h,{URL!r},sys.stdin.buffer.read(),{camera!r},{first},{zones!r})))\n"
            "asyncio.run(go())")
    r = subprocess.run([sys.executable, "-c", code], cwd=APP, input=buf.getvalue(), capture_output=True)
    assert r.returncode == 0, r.stderr.decode()[-600:]
    return json.loads(r.stdout)


def groups(res):
    return {d["group"] for d in res["dets"]}


def test_o7(detektor):
    """O7 The real model finds a person and a dog and sees nobody in an empty picture"""
    assert groups(look(scene("person1", .4), "a", True)) == {"person"}
    assert groups(look(scene("hund2", .3), "b", True)) == {"animal"}
    res = look(scene(), "c", True)
    assert not res["dets"] and "image" not in res and res["w"] == 1280, res


def test_o8(detektor):
    """O8 A small person who moves is found by cutting out around the movement; the find is in the right place"""
    look(scene(noise=1), "d", True)
    res = look(scene("person1", .10, x=.8, foot=.7, noise=2), "d")
    assert groups(res) == {"person"} and res["window"], res
    x1, y1, x2, y2 = res["dets"][0]["box"]
    assert abs((x1 + x2) / 2 - .8 * 1280) < 25 and abs(y2 - .7 * 720) < 25, res["dets"]
    im = Image.open(io.BytesIO(__import__("base64").b64decode(res["image"])))
    assert im.size == (1280, 720)


def test_o9(detektor):
    """O9 Movement in a blind zone does not draw the model's attention away from the rest of the picture"""
    blind = {"cols": 10, "rows": 10, "cells": ("0" * 4 + "1" * 6) * 10}
    big = lambda n: scene("hund1", .35, x=.18, foot=.9, noise=n)  # noqa: E731    something large moving in the blind part
    look(scene(noise=1), "e", True)
    assert look(big(2), "e")["window"][0] < 200                     # without zones the cut-out goes there
    look(scene(noise=1), "e", True, blind)
    assert look(big(2), "e", False, blind)["window"] is None


def test_o10(detektor):
    """O10 The light changes in the whole picture (cloud, night mode): not counted as movement in one place"""
    look(scene(noise=1), "f", True)
    assert look(scene(noise=1).point(lambda v: min(255, v + 45)), "f")["window"] is None


def test_o11(detektor):
    """O11 The detector survives broken pictures and stays under its memory limit after many large pictures"""
    import urllib.error
    import urllib.request
    try:
        urllib.request.urlopen(urllib.request.Request(URL + "/detect?camera=x&first=1", data=b"ikke et billede", method="POST"), timeout=10)
        raise AssertionError("should be refused")
    except urllib.error.HTTPError as exc:
        assert exc.code == 500 and "kan ikke læses" in exc.read().decode()
    big = scene("person1", .4, size=(3840, 2160))
    for i in range(12):
        assert groups(look(big, "g", i == 0)) == {"person"}
    st = http("GET", URL + "/")[1]
    assert st["ram_mb"] < 700 and detektor.poll() is None, st

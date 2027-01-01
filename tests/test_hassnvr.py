import asyncio
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hassnvr", "app"))

import recorder  # noqa: E402
import retention  # noqa: E402
import settings  # noqa: E402
import chunks  # noqa: E402
import where  # noqa: E402
from store import Store  # noqa: E402


def test_slug_and_credentials():
    assert settings.slugify("Indkørsel AI") == "indkorsel_ai"
    assert settings.slugify("Gårdhave") == "gaardhave"
    assert settings.slugify("Dørklokke") == "dorklokke"
    url = settings.with_credentials("rtsp://10.0.0.5:554/main", "admin", "p@ss:w/rd")
    assert url == "rtsp://admin:p%40ss%3Aw%2Frd@10.0.0.5:554/main"
    assert settings.with_credentials("rtsp://u:p@h/x", "a", "b") == "rtsp://u:p@h/x"
    assert settings.redact(url) == "rtsp://***@10.0.0.5:554/main"


def test_settings_defaults_and_events():
    s = settings.from_dict({
        "default_username": "admin", "default_password": "pw",
        "cameras": [
            {"name": "Øst", "url": "rtsp://1.2.3.4/a", "events": "binary_sensor.x=person, input_boolean.y"},
            {"name": "Øst", "url": "rtsp://1.2.3.5/a", "password": "other"},
            {"name": "Off", "url": "rtsp://x/a", "enabled": False},
        ]})
    assert [c.id for c in s.cameras] == ["ost", "ost_2"]
    assert s.cameras[0].url == "rtsp://admin:pw@1.2.3.4/a"
    assert s.cameras[1].url == "rtsp://admin:other@1.2.3.5/a"
    assert [(e.entity_id, e.label) for e in s.cameras[0].events] == [("binary_sensor.x", "person"),
                                                                       ("input_boolean.y", "bevægelse")]
    assert s.cameras[0].live_stream == "ost"


def test_segment_name_roundtrip():
    t = recorder.segment_start_from_name("20261219081500.mp4")
    assert time.gmtime(t)[:6] == (2026, 12, 19, 8, 15, 0)
    assert recorder.storage_relpath("cam", t) == "cam/2026-12-19/08-15-00.mp4"
    assert recorder.segment_start_from_name("foo.mp4") is None


def _cfg(tmp, **kw):
    raw = {"storage_path": tmp, "retention_days": 1, "max_disk_percent": 98, "segment_seconds": 60,
           "cameras": [{"name": "Cam", "url": "rtsp://x/a", "record": kw.get("record", "continuous")}]}
    return settings.from_dict(raw)


def test_retention_age_and_events_mode():
    with tempfile.TemporaryDirectory() as tmp:
        st = Store(os.path.join(tmp, "db.sqlite"))
        now = 1_800_000_000.0
        for i, start in enumerate([now - 3 * 86400, now - 7200, now - 3600 - 600]):
            rel = f"cam/{i}.mp4"
            os.makedirs(os.path.join(tmp, "cam"), exist_ok=True)
            open(os.path.join(tmp, rel), "wb").write(b"x" * 2000)
            st.add_segment("cam", start, start + 60, rel, 2000)
        cfg = _cfg(tmp, record="events")
        ev = st.open_event("cam", "person", "binary_sensor.x", now - 7200 + 30)
        st.close_event(ev, now - 7200 + 40)
        removed = retention.run_once(cfg, st, now)
        assert removed["age"] == 1
        assert removed["no_event"] == 1  # the segment at now-3600-600 had no event
        left = st.segments("cam", 0, now)
        assert [s["path"] for s in left] == ["cam/1.mp4"]
        assert not os.path.exists(os.path.join(tmp, "cam/0.mp4"))


def test_ffmpeg_segmenting_and_finalize():
    """Same segment muxer options as production, with a synthetic source instead of RTSP."""
    with tempfile.TemporaryDirectory() as tmp:
        cache, storage = os.path.join(tmp, "cache"), os.path.join(tmp, "storage")
        os.makedirs(cache)
        os.makedirs(storage)
        cmd = recorder.build_ffmpeg_cmd("IN", cache, 2, audio=False)
        i = cmd.index("-i")
        cmd = cmd[:cmd.index("-rtsp_transport")] + ["-re", "-f", "lavfi", "-i",
              "testsrc2=size=640x360:rate=15,format=yuv420p", "-t", "7", "-c:v", "libx264",
              "-preset", "ultrafast", "-g", "15"] + cmd[i + 2:]
        cmd = [c for c in cmd if c != "copy" or False]
        # replace "-c:v copy" (now "-c:v" followed by "-f") – encoding is needed for a lavfi source
        cmd = [c for j, c in enumerate(cmd) if not (c == "-c:v" and j > cmd.index("libx264"))]
        subprocess.run(cmd, check=True, env=dict(os.environ, TZ="UTC"), timeout=60)
        files = sorted(os.listdir(cache))
        assert len(files) >= 3, files
        st = Store(os.path.join(tmp, "db.sqlite"))
        cam = settings.from_dict({"cameras": [{"name": "Test", "url": "rtsp://x/a"}]}).cameras[0]
        rec = recorder.Recorder(cam, st, storage, 2, "IN")
        rec.cache = cache
        asyncio.run(rec.flush())
        segs = st.segments("test", 0, time.time() + 10)
        assert len(segs) == len(files)
        total = sum(s["end"] - s["start"] for s in segs)
        assert 5 <= total <= 9, total
        for s in segs:
            assert os.path.isfile(os.path.join(storage, s["path"]))
        assert os.listdir(cache) == []


def test_ha_events_entities_and_bridge():
    import ha_events
    with tempfile.TemporaryDirectory() as tmp:
        st = Store(os.path.join(tmp, "db.sqlite"))
        cfg = settings.from_dict({"cameras": [
            {"name": "Indkørsel", "url": "rtsp://x/a", "events": "binary_sensor.pir=bevægelse",
             "bridge_camera": "Indkørsel AI"}]})
        shots = []

        async def snap(cam, ev):
            shots.append((cam, ev))

        h = ha_events.HaEvents(cfg, st, snap)

        async def go():
            await h._apply("binary_sensor.pir", "on", initial=True)   # already on at start: ignored
            await h._apply("binary_sensor.pir", "off")
            await h._apply("binary_sensor.pir", "on")
            await h._apply_bridge("indkørsel ai", True)
            await asyncio.sleep(0)
            await h._apply("binary_sensor.pir", "off")
            await h._apply_bridge("Indkørsel AI", False)
        asyncio.run(go())
        evs = st.events(None, 0, time.time() + 1)
        assert sorted(e["label"] for e in evs) == ["bevægelse", "kamera-AI"]
        assert all(e["end"] for e in evs)
        assert len(shots) == 2


def test_host_type_and_name_fallback():
    s = settings.from_dict({"default_username": "admin", "default_password": "pw", "cameras": [
        {"host": "10.99.98.75", "type": "hikvision"},
        {"name": "Indkørsel", "host": "10.99.98.125", "type": "milesight"},
        {"name": "Dør", "host": "10.99.98.239", "type": "reolink", "url": "rtsp://10.99.98.239/custom"},
        {"name": "Ingen url"},
    ]})
    assert [c.name for c in s.cameras] == ["10.99.98.75", "Indkørsel", "Dør"]
    assert s.cameras[0].id == "10_99_98_75"
    assert s.cameras[0].url == "rtsp://admin:pw@10.99.98.75:554/Streaming/Channels/101"
    assert s.cameras[0].sub_url == "rtsp://admin:pw@10.99.98.75:554/Streaming/Channels/102"
    assert s.cameras[1].sub_url.endswith(":554/sub")
    assert s.cameras[2].url == "rtsp://admin:pw@10.99.98.239/custom"
    assert s.cameras[2].sub_url.endswith("/h264Preview_01_sub")


def test_camcheck_explain_and_probe():
    import camcheck
    assert "kodeord" in camcheck.explain("method DESCRIBE failed: 401 Unauthorized")
    assert "sti" in camcheck.explain("method DESCRIBE failed: 404 Not Found")
    res = asyncio.run(camcheck.probe("rtsp://127.0.0.1:1/x"))
    assert res["ok"] is False and "afviser" in res["error"], res
    cfg = settings.from_dict({"cameras": [{"name": "A", "host": "10.0.0.1", "type": "milesight"}]})
    cc = camcheck.CamCheck(cfg)
    cc.results = {"a": {"ok": True, "codec": "h264", "width": 1920, "height": 1080,
                        "sub": {"ok": False, "error": "forkert stream-sti"}}}
    msg = cc.message()
    assert "✅ **A** (10.0.0.1): H264 1920×1080" in msg and "substream" in msg


def test_camera_store_keeps_password_and_ids():
    import cameras
    with tempfile.TemporaryDirectory() as tmp:
        cs = cameras.CameraStore(os.path.join(tmp, "c.json"))
        cs.replace_all([{"name": "Øst", "host": "10.0.0.1", "type": "hikvision"}])
        a = cs.save({"host": "10.0.0.2", "type": "milesight", "password": "pw", "username": "admin"})
        assert a["id"] == "10_0_0_2"
        b = cs.save({"id": a["id"], "name": "Vest", "host": "10.0.0.2", "type": "milesight", "password": ""})
        assert b["password"] == "pw" and b["id"] == "10_0_0_2"  # id stable on rename, password kept
        assert [c.get("has_password") for c in cs.public()] == [False, True]
        assert all("password" not in c for c in cs.public())
        s = settings.from_dict({"default_password": "d", "default_username": "admin", "cameras": cs.list()})
        assert [c.id for c in s.cameras] == ["ost", "10_0_0_2"]
        assert s.cameras[1].name == "Vest" and "admin:pw@" in s.cameras[1].url
        assert cs.delete("ost") and not cs.delete("ost")
        assert len(cameras.CameraStore(os.path.join(tmp, "c.json")).list()) == 1


def test_store_rename_moves_recordings():
    import cameras
    with tempfile.TemporaryDirectory() as tmp:
        cs = cameras.CameraStore(os.path.join(tmp, "c.json"))
        cs.replace_all([{"id": "indkorsel", "name": "Dørklokke", "host": "10.0.0.9"}])
        st = Store(os.path.join(tmp, "db"))
        st.add_segment("indkorsel", 1, 2, "indkorsel/x.mp4", 10)
        assert cs.rename("indkorsel", "dorklokke") and not cs.rename("nope", "x")
        st.rename_camera("indkorsel", "dorklokke")
        assert st.segments("dorklokke", 0, 5)[0]["path"] == "indkorsel/x.mp4"
        assert cs.list()[0]["id"] == "dorklokke"


def test_streaminfo_analyse():
    import streaminfo
    lines = []
    for i in range(121):                       # 12 s at 10 fps, key frame every 2 s
        lines.append(f"{i / 10:.3f},{5000 if i % 20 == 0 else 1000},{'K__' if i % 20 == 0 else '___'}")
    r = streaminfo.analyse(lines)
    assert r["ok"] and r["fps"] == 10.0 and r["gop"] == 2.0
    assert streaminfo.advice(r, "gaardhave") == []
    assert streaminfo.advice(r, "indkorsel")          # 15 fps wanted there
    slow = streaminfo.analyse([f"{i / 10:.3f},1000,{'K' if i == 0 else '_'}" for i in range(121)])
    assert slow["gop"] is None and "nøglebillede" in streaminfo.advice(slow)[0]


def test_onvif_camera_ai():
    import asyncio
    from aiohttp import web
    import onvif_events

    msgs = [("MyMotionDetectorRule1", "true"), ("MyMotionDetectorRule1", "false")]

    def notif(rule, val):
        return ('<wsnt:NotificationMessage><wsnt:Topic Dialect="x">tns1:RuleEngine/MotionDetector/Motion</wsnt:Topic>'
                '<wsnt:Message><tt:Message UtcTime="2026-12-20T12:00:00Z" PropertyOperation="Changed">'
                f'<tt:Source><tt:SimpleItem Name="Rule" Value="{rule}"/></tt:Source>'
                f'<tt:Data><tt:SimpleItem Name="IsMotion" Value="{val}"/></tt:Data></tt:Message></wsnt:Message>'
                '</wsnt:NotificationMessage>')

    async def handler(req):
        body = await req.text()
        assert "PasswordDigest" in body and "<wsse:Username>admin</wsse:Username>" in body
        if "GetCapabilities" in body:
            return web.Response(text=f'<s:Envelope><s:Body><tds:Events><tt:XAddr>http://1.2.3.4:{req.url.port}/onvif/events</tt:XAddr></tds:Events></s:Body></s:Envelope>')
        if "CreatePullPointSubscription" in body:
            return web.Response(text=f'<s:Envelope><s:Body><tev:SubscriptionReference><wsa:Address>http://1.2.3.4:{req.url.port}/pull/1</wsa:Address></tev:SubscriptionReference></s:Body></s:Envelope>')
        if "PullMessages" in body:
            if msgs:
                r, v = msgs.pop(0)
                return web.Response(text="<s:Envelope><s:Body><tev:PullMessagesResponse>" + notif(r, v) + "</tev:PullMessagesResponse></s:Body></s:Envelope>")
            await asyncio.sleep(0.2)
            return web.Response(text="<s:Envelope><s:Body><tev:PullMessagesResponse/></s:Body></s:Envelope>")
        return web.Response(text="<ok/>")

    async def main():
        app = web.Application(); app.router.add_post("/{tail:.*}", handler)
        runner = web.AppRunner(app); await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0); await site.start()
        port = site._server.sockets[0].getsockname()[1]
        seen = []

        async def on_motion(cid, on):
            seen.append((cid, on))
        cam = onvif_events.OnvifCamera("indkorsel", "Indkørsel", "rtsp://admin:p%40ss@127.0.0.1/main", port, on_motion)
        assert cam.password == "p@ss"
        t = asyncio.create_task(cam.run())
        for _ in range(50):
            await asyncio.sleep(0.05)
            if len(seen) >= 2:
                break
        t.cancel()
        await runner.cleanup()
        return seen

    assert asyncio.run(main()) == [("indkorsel", True), ("indkorsel", False)]


def test_plates_foreign():
    import plates
    assert plates.foreign(["ab 12 345", "CD-67890", "AB12345", "X1"], ["CD67890", ""]) == ["AB12345"]


def test_chunks_parse_and_mime():
    keys, counts, end = chunks.parse_packets(["0.000000,K__", "0.1,___", "0.2,___", "2.0,K__", "2.1,___", "bad", "4.0,K_"])
    assert keys == [0.0, 2.0, 4.0] and counts == [3, 2, 1] and end == 4.0
    assert chunks.mime({"codec_name": "hevc", "profile": "Main", "level": 153, "codec_tag_string": "hev1"}) == \
        'video/mp4; codecs="hev1.1.6.L153.B0"'
    assert chunks.mime({"codec_name": "h264", "profile": "High", "level": 51}) == 'video/mp4; codecs="avc1.640033"'
    assert chunks.mime({"codec_name": "h264", "profile": "Constrained Baseline", "level": 31}) == \
        'video/mp4; codecs="avc1.42E01F"'


def test_chunks_pieces_are_exact():
    """Pieces cut at key frames with an exact packet count add up to the whole recording, frame for frame."""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "seg.mp4")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=10", "-t", "21", "-c:v", "libx264", "-preset", "ultrafast",
                        "-g", "20", "-bf", "0", "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
                        "-f", "mp4", src], check=True, timeout=60)
        info = asyncio.run(chunks.probe(src))
        assert info["keys"][:3] == [0.0, 2.0, 4.0] and sum(info["counts"]) == 210
        assert info["mime"].startswith('video/mp4; codecs="avc1.')
        # the browser's plan: key frame to key frame, ~8 s
        keys, counts, pieces = info["keys"], info["counts"], []
        i = 0
        while i < len(keys):
            j, n = i, 0
            while j < len(keys) and (j == i or keys[j] - keys[i] < 8):
                n += counts[j]
                j += 1
            pieces.append((keys[i], n if j < len(keys) else 0))
            i = j

        def md5s(cmd):
            out = subprocess.run(cmd, check=True, capture_output=True, timeout=60).stdout
            frames = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                                     "-f", "framemd5", "-"], input=out, capture_output=True, check=True).stdout
            return [ln.split(b",")[-1].strip() for ln in frames.splitlines() if ln and not ln.startswith(b"#")]

        whole = md5s(chunks.clip_cmd(src, 0.0))
        parts = [m for ss, n in pieces for m in md5s(chunks.clip_cmd(src, ss, n))]
        assert len(pieces) == 3 and len(whole) == 210 and parts == whole


def test_frame_cmd_exact_and_where():
    import main  # noqa: PLC0415
    fast = main._frame_cmd("f.mp4", 5.3, 640)
    exact = main._frame_cmd("f.mp4", 5.3, 640, exact=True)
    assert "-skip_frame" in fast and "-skip_frame" not in exact and "-noaccurate_seek" not in exact
    assert where.client_ip("80.62.1.5, 172.30.32.1", "172.30.32.2") == "80.62.1.5"
    assert where.client_ip(None, "10.99.99.20") == "10.99.99.20"
    assert where.classify("10.99.99.20", "80.62.1.5") == "local"
    assert where.classify("::ffff:192.168.1.4", None) == "local"
    assert where.classify("80.62.1.5", "80.62.1.5") == "home"
    assert where.classify("1.1.1.1", "80.62.1.5") == "remote"
    assert where.classify("", "80.62.1.5") == "unknown"


# 0.17.0 -----------------------------------------------------------------------
def test_foscam_settings():
    s = settings.from_dict({"cameras": [
        {"name": "Nord", "host": "10.0.0.8", "type": "foscam", "username": "u", "password": "p"},
        {"name": "Hik", "host": "10.0.0.9", "type": "hikvision"},
        {"name": "Reo", "host": "10.0.0.7", "type": "reolink"}]})
    f, h, r = s.cameras
    assert (f.url, f.sub_url) == ("rtsp://u:p@10.0.0.8:88/videoMain", "rtsp://u:p@10.0.0.8:88/videoSub")
    assert f.camera_ai and f.onvif_port == 88 and f.type == "foscam"
    assert h.url == "rtsp://10.0.0.9:554/Streaming/Channels/101" and h.onvif_port == 80 and not h.camera_ai
    assert r.onvif_port == 8000
    assert "hemmelig" not in settings.redact("rtsp://1.2.3.4:554/user=a_password=hemmelig_channel=0_stream=0.sdp")


def test_log_has_no_passwords():
    import logging
    f = settings.RedactingFormatter("%(name)s: %(message)s")
    def out(msg, exc=None):
        return f.format(logging.LogRecord("go2rtc", 20, "", 0, msg, (), exc))
    line = out('WRN producer.go:170 > error="read tcp 1.2.3.4:5->10.0.0.9:554: i/o timeout" '
               'url=rtsp://***@10.0.0.9:554/user=nb_password=ab_Cd9_channel=0_stream=0&onvif=0.sdp?real_stream')
    assert "ab_Cd9" not in line and "Cd9" not in line
    assert line.endswith("url=rtsp://***@10.0.0.9:554/user=nb_password=***_channel=0_stream=0&onvif=0.sdp?real_stream")
    assert out("open 'rtsp://u:p@ss1@10.0.0.8:88/videoMain' failed") == "go2rtc: open 'rtsp://***@10.0.0.8:88/videoMain' failed"
    assert "h3m" not in out("http://1.2.3.4:88/cgi?usr=a&pwd=h3m&cmd=getDevState")
    try:
        raise ValueError("rtsp://u:secret7@1.2.3.4/x")
    except ValueError:
        import sys
        assert "secret7" not in out("failed", sys.exc_info())
    for same in ("Terrasse: OK – hevc 3840x2160", "mail a@b.dk, see http://1.2.3.4:8098/x"):
        assert out(same) == "go2rtc: " + same


def test_cache_location():
    recorder.configure_cache(True, 4 * 1024**3)
    assert recorder.CACHE_ROOT.startswith("/tmp/") and recorder.CACHE_LIMIT_BYTES == 4 * 1024**3 * 15 // 100
    recorder.configure_cache(False)
    assert recorder.CACHE_ROOT.startswith("/var/cache/") and recorder.CACHE_LIMIT_BYTES == 4 * 1024**3


def test_foscam_motion_and_enable():
    from aiohttp import web
    import foscam_events as fe
    state = {"alarm": "0", "cfg": {"isEnable": "0", "linkage": "8", "sensitivity": "1",
                                   **{f"schedule{i}": "0" for i in range(7)}, **{f"area{i}": "0" for i in range(10)}}}

    def xml(d):
        return web.Response(text="<CGI_Result>" + "".join(f"<{k}>{v}</{k}>" for k, v in d.items()) + "</CGI_Result>")

    async def cgi(req):
        q = dict(req.query)
        cmd = q.pop("cmd")
        if (q.pop("usr"), q.pop("pwd")) != ("u", "p&w"):
            return xml({"result": "-2"})
        if cmd == "getDevState":
            return xml({"result": "0", "motionDetectAlarm": state["alarm"]})
        if cmd == "getMotionDetectConfig":
            return xml({"result": "0", **state["cfg"]})
        if cmd == "setMotionDetectConfig":
            state["cfg"] = q
            state["alarm"] = "1"
            return xml({"result": "0"})
        return xml({"result": "-3"})          # ...Config1 is not supported by this camera

    async def go():
        app = web.Application()
        app.router.add_get("/cgi-bin/CGIProxy.fcgi", cgi)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        seen = []

        async def on_motion(cid, on):
            seen.append((cid, on))

        fe.POLL_SECONDS = 0.02
        url = f"rtsp://u:p%26w@127.0.0.1:{port}/videoMain"
        off = fe.FoscamCamera("n", "Nord", url, port, on_motion)
        t = asyncio.create_task(off.run())
        await asyncio.sleep(0.2)
        assert off.state == "fejl" and "slået fra" in off.last_error
        t.cancel()
        one = fe.FoscamCamera("n", "Nord", url, port, None)
        assert (await one.motion_config())["enabled"] is False
        res = await one.set_motion()
        assert res["enabled"] and res["sensitivity"] == "1"
        assert (await one.set_motion("2"))["sensitivity"] == "2" and state["cfg"]["linkage"] == "8"
        # blind zones: rows from the top, bit 0 = leftmost column (Foscam CGI guide)
        cells = "0110" + "1" * 6 + "1" * 80 + "1" * 9 + "0"
        res = await one.set_motion(cells=cells)
        assert res["zones"] == {"cols": 10, "rows": 10, "cells": cells} and res["sensitivity"] == "2"
        assert state["cfg"]["area0"] == str(1023 - 1 - 8) and state["cfg"]["area9"] == "511" and state["cfg"]["area1"] == "1023"
        for wrong, text in (("0" * 100, "mindst ét"), ("1" * 99, "passer ikke")):
            try:
                await one.set_motion(cells=wrong)
                raise AssertionError("should fail")
            except RuntimeError as exc:
                assert text in str(exc)
        assert state["cfg"]["area0"] == str(1023 - 1 - 8)
        await one.set_motion("2", "1" * 100)
        assert fe.zones({"valid1": "1", "x1": "0"}) is None        # models with rectangles have no grid
        areas = {"isEnable": "1", "valid1": "1", "sensitivity1": "0", "valid2": "0", "sensitivity2": "1"}
        assert fe.sensitivity_keys(areas) == ["sensitivity1"] and fe.describe(areas)["sensitivity"] == "0"
        assert state["cfg"]["isEnable"] == "1" and state["cfg"]["linkage"] == "8"
        assert state["cfg"]["schedule3"] == str(2**48 - 1) and state["cfg"]["area9"] == "1023"
        cam = fe.FoscamCamera("n", "Nord", url, port, on_motion)
        t = asyncio.create_task(cam.run())
        for a in ("1", "2", "1"):
            state["alarm"] = a
            await asyncio.sleep(0.15)
        assert seen == [("n", True), ("n", False)] and cam.state == "forbundet"
        t.cancel()
        bad = fe.FoscamCamera("n", "Nord", url.replace("w@", "x@"), port, on_motion)
        try:
            await bad.set_motion()
            raise AssertionError("should fail")
        except RuntimeError as exc:
            assert "kodeord" in str(exc)
        await runner.cleanup()

    asyncio.run(go())


def test_onvif_stream_urls():
    from aiohttp import web
    import onvif_media

    async def dev(req):
        return web.Response(text=f'<tt:Media><tt:XAddr>http://192.168.1.10:{req.url.port}/onvif/media</tt:XAddr></tt:Media>')

    async def media(req):
        b = await req.text()
        if "GetProfiles" in b:
            def p(tok, w, h):
                return (f'<trt:Profiles fixed="true" token="{tok}"><tt:VideoSourceConfiguration><tt:Bounds width="9"/></tt:VideoSourceConfiguration>'
                        f'<tt:VideoEncoderConfiguration token="e"><tt:Resolution><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height>'
                        '</tt:Resolution></tt:VideoEncoderConfiguration></trt:Profiles>')
            return web.Response(text=p("001", 704, 576) + p("000", 3840, 2160) + p("002", 352, 288))
        n = 0 if ">000<" in b else 1 if ">001<" in b else 2
        return web.Response(text=f"<tt:Uri>rtsp://192.168.1.10:554/a?x=1&amp;stream={n}</tt:Uri>")

    async def go():
        app = web.Application()
        app.router.add_post("/onvif/device_service", dev)
        app.router.add_post("/onvif/media", media)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        s = "rtsp://127.0.0.1:554/a?x=1&stream="
        assert await onvif_media.stream_urls("127.0.0.1", port, "u", "p") == [s + "0", s + "1", s + "2"]
        import camcheck
        import cameras
        real = camcheck.probe

        async def probe(url):
            assert url.startswith("rtsp://u:p@")
            return {"ok": not url.endswith("stream=2")}      # the smallest stream gives no video

        camcheck.probe = probe
        try:
            c = {"type": "onvif", "host": "127.0.0.1", "onvif_port": port, "username": "u", "password": "p"}
            got = await cameras.resolve_onvif(c, None, None, None)
            assert (got["url"], got["sub_url"]) == (s + "0", s + "1")
            assert (await cameras.resolve_onvif({**got, "sub_url": "x"}, None, None, None))["sub_url"] == "x"
        finally:
            camcheck.probe = real
        await runner.cleanup()

    asyncio.run(go())


def test_onvif_sensitivity():
    from aiohttp import web
    import onvif_media
    st = {"v": "3", "cells": "0P8A8A==", "rules": True, "keep": False}

    async def h(req):
        b = await req.text()
        p = req.url.port
        if "GetCapabilities" in b:
            x = "".join(f"<tt:{n}><tt:XAddr>http://1.2.3.4:{p}/{n}</tt:XAddr></tt:{n}>" for n in ("Analytics", "Media"))
        elif "GetProfiles" in b:
            x = '<trt:Profiles token="0"><tt:VideoAnalyticsConfiguration token="VAC"></tt:VideoAnalyticsConfiguration></trt:Profiles>'
        elif "GetRules" in b:
            if not st["rules"]:
                return web.Response(status=400, text="<s:Text>not supported</s:Text>")
            x = ('<e xmlns:tt="t"><tan:Rule Name="T" Type="tt:TamperDetector"><tt:Parameters/></tan:Rule>'
                 '<tan:Rule Name="R" Type="tt:CellMotionDetector"><tt:Parameters><tt:SimpleItem Name="MinCount" Value="5"/>'
                 f'<tt:SimpleItem Name="ActiveCells" Value="{st["cells"]}"/></tt:Parameters></tan:Rule></e>')
        elif "ModifyRules" in b:
            assert 'xmlns:tt="t"' in b and 'Name="MinCount" Value="5"' in b and "Tamper" not in b
            if not st["keep"]:
                st["cells"] = onvif_media.CELLS_RE.search(b).group(2)
            x = "<ok/>"
        elif "ModifyAnalyticsModules" in b:
            assert 'xmlns:tt="t"' in b and "<tan:ConfigurationToken>VAC<" in b and "Layout" in b
            st["v"], x = onvif_media.SENS_RE.search(b).group(2), "<ok/>"
        else:
            x = ('<e xmlns:tt="t"><tan:AnalyticsModule Name="M" Type="tt:CellMotionEngine"><tt:Parameters>'
                 f'<tt:SimpleItem Name="Sensitivity" Value="{st["v"]}"/><tt:ElementItem Name="Layout"><tt:CellLayout Columns="22" Rows="18"/></tt:ElementItem></tt:Parameters></tan:AnalyticsModule></e>')
        return web.Response(text=x)

    async def go():
        app = web.Application()
        app.router.add_post("/{t:.*}", h)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        assert (await onvif_media.motion_settings("127.0.0.1", port, "u", "p"))["sensitivity"] == "3"
        assert (await onvif_media.motion_settings("127.0.0.1", port, "u", "p", "5"))["sensitivity"] == "5"
        ask = lambda **kw: onvif_media.motion_settings("127.0.0.1", port, "u", "p", **kw)  # noqa: E731
        assert (await ask())["zones"] == {"cols": 22, "rows": 18, "cells": "1" * 396}
        left = ("0" * 7 + "1" * 15) * 18
        res = await ask(cells=left)
        assert res["zones"]["cells"] == left and res["sensitivity"] == "5" and st["v"] == "5"
        st["keep"] = True                       # a camera that says yes but keeps its zones
        for cells, text in (("1" * 396, "gemte ikke"), ("0" * 396, "mindst ét"), ("1" * 100, "passer ikke")):
            try:
                await ask(cells=cells)
                raise AssertionError("should fail")
            except RuntimeError as exc:
                assert text in str(exc)
        st["rules"] = False                     # no zones offered: the sensitivity still works
        res = await ask(value="7")
        assert res["zones"] is None and res["zones_error"] and res["sensitivity"] == "7"
        await runner.cleanup()

    asyncio.run(go())


def test_onvif_active_cells_packing():
    import base64
    import random
    import onvif_media as om
    assert om.pack_cells("1" * 396) == "0P8A8A==" and om.unpack_cells("0P8A8A==", 22, 18) == "1" * 396
    assert base64.b64decode(om.pack_cells("0" + "1" * 7)) == b"\x00\x7f"       # first bit = top left field
    rnd = random.Random(1)
    for cols, rows in ((22, 18), (22, 15), (10, 10), (64, 48)):
        for p in (0.02, 0.5, 0.98):
            c = "".join("1" if rnd.random() < p else "0" for _ in range(cols * rows))
            assert om.unpack_cells(om.pack_cells(c), cols, rows) == c


def test_camera_clocks(monkeypatch=None):
    import re as _re
    import time as _t
    from datetime import datetime, timezone
    from types import SimpleNamespace as NS
    from aiohttp import web
    import clock
    assert _re.fullmatch(r"GMT[+-]\d\d:\d\d", clock.fixed_tz()) and clock.posix_tz()
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Copenhagen"
    try:
        assert clock.posix_tz() == "CET-1CEST,M3.5.0,M10.5.0/3"
    finally:
        os.environ.pop("TZ") if old is None else os.environ.__setitem__("TZ", old)
    assert [clock.human(x) for x in (-4, 61, 3600, -7300, 86400 * 2, 173000000)] == [
        "4 sekunder", "1 minut", "1 time", "2 timer", "2 dage", "5 år"]
    # an ONVIF camera with picky habits: strict = refuses a login not matching its own clock,
    # mixes = takes the "UTC" time it is given as local time and shows no change for the time zone
    st = {"off": -7200.0, "strict": True, "mixes": False, "sets": []}

    def fields(d):
        return (f"<tt:Time><tt:Hour>{d.hour}</tt:Hour><tt:Minute>{d.minute}</tt:Minute><tt:Second>{d.second}</tt:Second></tt:Time>"
                f"<tt:Date><tt:Year>{d.year}</tt:Year><tt:Month>{d.month}</tt:Month><tt:Day>{d.day}</tt:Day></tt:Date>")

    async def h(req):
        b = await req.text()
        now = _t.time() + st["off"]
        if "GetSystemDateAndTime" in b:
            return web.Response(text="<tt:DateTimeType>NTP</tt:DateTimeType><tt:UTCDateTime>" + fields(datetime.fromtimestamp(now, timezone.utc))
                                + "</tt:UTCDateTime><tt:LocalDateTime>" + fields(datetime.fromtimestamp(now)) + "</tt:LocalDateTime>")
        created = datetime.strptime(_re.search(r"Created>([^<]+)<", b).group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        if st["strict"] and abs(created - now) > 60:
            return web.Response(status=400, text="<s:Text>not authorized</s:Text>")
        g = lambda k: int(_re.search(rf"<tt:{k}>(\d+)<", b).group(1))  # noqa: E731
        d = datetime(g("Year"), g("Month"), g("Day"), g("Hour"), g("Minute"), g("Second"))
        st["sets"].append(_re.search(r"TZ>([^<]+)<", b).group(1))
        st["off"] = (d if st["mixes"] else d.replace(tzinfo=timezone.utc)).timestamp() - _t.time()
        return web.Response(text="<ok/>")

    async def go():
        app = web.Application()
        app.router.add_post("/onvif/device_service", h)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        cam = NS(id="a", name="A", type="onvif", url="rtsp://u:p@127.0.0.1/x", onvif_port=port)
        c = clock.Clocks(lambda: [cam], lambda: True)
        r = await c.check(cam, change=False)
        assert r["state"] == "wrong" and not st["sets"] and abs(r["drift"] + 7200) < 3        # only reading
        r = await c.check(cam)
        assert r["state"] == "ok" and len(st["sets"]) == 1 and abs(st["off"]) < 3, (r, st)
        await c.check(cam)
        assert len(st["sets"]) == 1                                                           # right: not touched
        st.update(off=900.0, mixes=True, strict=False, sets=[])
        r = await c.check(cam)
        assert r["state"] == "ok" and abs(st["off"]) < 3, (r, st)
        assert len(st["sets"]) == (1 if _t.localtime().tm_gmtoff == 0 else 3), st
        await runner.cleanup()
        r = await c.check(cam)
        assert r["state"] == "fejl" and "svarer ikke" in r["error"]
        assert c.public("a")["error"] and "raw" not in c.public("a")

    asyncio.run(go())

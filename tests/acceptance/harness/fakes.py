"""Fake Home Assistant (Supervisor proxy) and fake ONVIF cameras for the acceptance test.

Home Assistant  (http://127.0.0.1:18123, what hassnvr reaches as http://supervisor):
  WS  /core/websocket            auth, subscribe_entities, subscribe_events; pushes state changes
  GET /core/api/states/<id>      state of an entity
  GET /core/api/config           minimal config (internal/external URL)
  POST /core/api/services/<d>/<s>[?return_response]   recorded; ai_task.generate_data answers with
                                 the plates set by the test
Test control:
  POST /_test/state   {"entity_id": ..., "state": ...}   change an entity (pushed to subscribers)
  POST /_test/plates  {"plates": [...]}                  what the AI "reads" next
  GET  /_test/calls                                      service calls received
  POST /_test/reset                                      forget calls
  POST /_test/ws      {"down": true|false}               HA's websocket drops and refuses / works again
ONVIF cameras: one listener per camera on 127.0.0.1:<port> (device_service, events, pull point).
  POST /_test/onvif/<port> {"motion": true|false}        camera AI on/off for that camera
  POST /_test/foscam/<port> {"motion": .., "enabled": ..} Foscam motion now / detection switched on in the camera
  ONVIF cameras also answer GetProfiles/GetStreamUri (camera type "onvif"): profiles main 1920×1080,
  sub 640×360 and broken 320×180 (a stream that gives no video)
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone

from aiohttp import WSMsgType, web

STATES: dict[str, str] = {}
CALLS: list[dict] = []
ALL: list[dict] = []     # never reset
PLATES: dict = {"plates": [], "vehicles": 0, "beskrivelse": "testbillede"}
SUBS: list[tuple[web.WebSocketResponse, int]] = []      # (ws, subscription id) for subscribe_entities
WS_DOWN = [False]                                         # /_test/ws {"down": true}: HA's websocket refuses
ONVIF: dict[int, dict] = {}                               # port -> {"motion": bool, "queue": asyncio.Queue}


def six(ts: float, utc: bool) -> dict:
    d = datetime.fromtimestamp(ts, timezone.utc) if utc else datetime.fromtimestamp(ts)
    return dict(zip(("year", "mon", "day", "hour", "minute", "sec"), (d.year, d.month, d.day, d.hour, d.minute, d.second)))


# ---------------- Home Assistant ----------------
async def ha_ws(req: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(req)
    await ws.send_json({"type": "auth_required"})
    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        d = json.loads(msg.data)
        if d.get("type") == "auth":
            if WS_DOWN[0]:
                await ws.send_json({"type": "auth_invalid", "message": "test: HA nede"})
                await ws.close()
                break
            await ws.send_json({"type": "auth_ok"})
        elif d.get("type") == "subscribe_entities":
            ids = d.get("entity_ids") or list(STATES)
            await ws.send_json({"id": d["id"], "type": "result", "success": True, "result": None})
            await ws.send_json({"id": d["id"], "type": "event",
                                "event": {"a": {e: {"s": STATES.get(e, "off")} for e in ids}}})
            SUBS.append((ws, d["id"]))
        elif "id" in d:
            await ws.send_json({"id": d["id"], "type": "result", "success": True, "result": None})
    SUBS[:] = [s for s in SUBS if s[0] is not ws]
    return ws


async def set_state(req: web.Request) -> web.Response:
    d = await req.json()
    STATES[d["entity_id"]] = d["state"]
    for ws, sid in list(SUBS):
        if not ws.closed:
            await ws.send_json({"id": sid, "type": "event",
                                "event": {"c": {d["entity_id"]: {"+": {"s": d["state"]}}}}})
    return web.json_response({"ok": True, "subscribers": len(SUBS)})


async def ws_down(req: web.Request) -> web.Response:
    WS_DOWN[0] = bool((await req.json()).get("down"))
    if WS_DOWN[0]:
        for ws, _ in list(SUBS):
            await ws.close()
    return web.json_response({"down": WS_DOWN[0]})


async def states(req: web.Request) -> web.Response:
    e = req.match_info["entity"]
    if e not in STATES:
        return web.Response(status=404)
    return web.json_response({"entity_id": e, "state": STATES[e]})


async def config(req: web.Request) -> web.Response:
    return web.json_response({"internal_url": "http://127.0.0.1:8123", "external_url": None})


async def service(req: web.Request) -> web.Response:
    data = await req.json() if req.can_read_body else {}
    call = {"domain": req.match_info["domain"], "service": req.match_info["service"], "data": data}
    call["service"] = f'{call["domain"]}.{call["service"]}'
    CALLS.append(call)
    ALL.append(call)
    if call["domain"] == "ai_task":
        return web.json_response({"changed_states": [], "service_response": {"data": dict(PLATES)}})
    return web.json_response([])


async def set_plates(req: web.Request) -> web.Response:
    PLATES.update(await req.json())
    return web.json_response(PLATES)


async def calls(req: web.Request) -> web.Response:
    return web.json_response({"calls": CALLS, "all": ALL})


async def reset(req: web.Request) -> web.Response:
    CALLS.clear()
    return web.json_response({"ok": True})


# ---------------- ONVIF cameras ----------------
def soap(body: str) -> web.Response:
    return web.Response(text=f'<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">'
                             f'<s:Body>{body}</s:Body></s:Envelope>', content_type="application/soap+xml")


def notification(state: bool) -> str:
    v = "true" if state else "false"
    return ('<wsnt:NotificationMessage><wsnt:Topic Dialect="x">tns1:RuleEngine/MotionDetector/Motion</wsnt:Topic>'
            '<wsnt:Message><tt:Message PropertyOperation="Changed">'
            '<tt:Source><tt:SimpleItem Name="Rule" Value="MyMotionDetectorRule1"/></tt:Source>'
            f'<tt:Data><tt:SimpleItem Name="IsMotion" Value="{v}"/></tt:Data></tt:Message></wsnt:Message>'
            '</wsnt:NotificationMessage>')


def onvif_app(port: int) -> web.Application:
    cam = ONVIF[port]

    async def handler(req: web.Request) -> web.Response:
        body = await req.text()
        if "PasswordDigest" not in body:
            return web.Response(status=401, text="no auth")
        host = f"http://{cam['ip']}:{port}"
        if "GetCapabilities" in body:
            return soap(f"<tds:Capabilities><tt:Analytics><tt:XAddr>{host}/onvif/analytics</tt:XAddr></tt:Analytics>"
                        f"<tt:Events><tt:XAddr>{host}/onvif/events</tt:XAddr></tt:Events>"
                        f"<tt:Media><tt:XAddr>{host}/onvif/media</tt:XAddr></tt:Media></tds:Capabilities>")
        if "GetSystemDateAndTime" in body:                         # the camera's own clock (0.21.0)
            def block(name, d):
                return (f"<tt:{name}><tt:Time><tt:Hour>{d['hour']}</tt:Hour><tt:Minute>{d['minute']}</tt:Minute><tt:Second>{d['sec']}</tt:Second></tt:Time>"
                        f"<tt:Date><tt:Year>{d['year']}</tt:Year><tt:Month>{d['mon']}</tt:Month><tt:Day>{d['day']}</tt:Day></tt:Date></tt:{name}>")
            ts = time.time() + cam["clock"]
            return soap("<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:DateTimeType>Manual</tt:DateTimeType>"
                        "<tt:TimeZone><tt:TZ>CET-1</tt:TZ></tt:TimeZone>" + block("UTCDateTime", six(ts, True))
                        + block("LocalDateTime", six(ts, False)) + "</tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>")
        if "SetSystemDateAndTime" in body:
            g = lambda k: int(body.split(f"<tt:{k}>")[1].split("<")[0])  # noqa: E731
            ts = datetime(g("Year"), g("Month"), g("Day"), g("Hour"), g("Minute"), g("Second"), tzinfo=timezone.utc).timestamp()
            cam["clock_sets"] += 1
            if not cam["clock_stuck"]:
                cam["clock"] = ts - time.time()
            return soap("<tds:SetSystemDateAndTimeResponse/>")
        if "GetAnalyticsModules" in body:                          # motion sensitivity (0.18.0)
            return soap('<tan:GetAnalyticsModulesResponse><tan:AnalyticsModule Name="MyCellMotionModule" '
                        'Type="tt:CellMotionEngine"><tt:Parameters><tt:SimpleItem Name="Sensitivity" '
                        f'Value="{cam["sensitivity"]}"/><tt:ElementItem Name="Layout"><tt:CellLayout Columns="22" Rows="18"/>'
                        '</tt:ElementItem></tt:Parameters></tan:AnalyticsModule>'
                        "</tan:GetAnalyticsModulesResponse>")
        if "GetRules" in body:                                     # blind zones (0.19.0)
            if cam["cells"] is None:
                return web.Response(status=400, text="<s:Text>not supported</s:Text>")
            return soap('<tan:GetRulesResponse><tan:Rule Name="MyMotionDetectorRule" Type="tt:CellMotionDetector"><tt:Parameters>'
                        f'<tt:SimpleItem Name="ActiveCells" Value="{cam["cells"]}"/></tt:Parameters></tan:Rule></tan:GetRulesResponse>')
        if "ModifyRules" in body:
            cam["cells"] = body.split('Name="ActiveCells"')[1].split('Value="')[1].split('"')[0]
            return soap("<tan:ModifyRulesResponse/>")
        if "ModifyAnalyticsModules" in body:
            cam["sensitivity"] = body.split('Name="Sensitivity"')[1].split('Value="')[1].split('"')[0]
            return soap("<tan:ModifyAnalyticsModulesResponse/>")
        if "GetProfiles" in body:                                  # camera type "onvif": its video profiles
            return soap("<trt:GetProfilesResponse>" + "".join(
                f'<trt:Profiles token="{tok}"><tt:VideoAnalyticsConfiguration token="VAC{tok}"/><tt:VideoEncoderConfiguration><tt:Resolution><tt:Width>{w}</tt:Width>'
                f"<tt:Height>{h}</tt:Height></tt:Resolution></tt:VideoEncoderConfiguration></trt:Profiles>"
                for tok, w, h in (("sub", 640, 360), ("main", 1920, 1080), ("broken", 320, 180)))
                + "</trt:GetProfilesResponse>")
        if "GetStreamUri" in body:                                 # a different IP on purpose: the NVR must use ours
            tok = body.split("ProfileToken>")[1].split("<")[0]
            return soap(f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>rtsp://192.168.1.99:554/{tok}</tt:Uri>"
                        "</trt:MediaUri></trt:GetStreamUriResponse>")
        if "CreatePullPointSubscription" in body:
            await cam["queue"].put(cam["motion"])                 # initial state, like a real camera
            return soap(f"<tev:SubscriptionReference><wsa:Address>{host}/onvif/pull/1</wsa:Address>"
                        "</tev:SubscriptionReference>")
        if "PullMessages" in body:
            try:
                st = await asyncio.wait_for(cam["queue"].get(), 2)
                return soap("<tev:PullMessagesResponse>" + notification(st) + "</tev:PullMessagesResponse>")
            except asyncio.TimeoutError:
                return soap("<tev:PullMessagesResponse/>")
        return soap("<ok/>")

    app = web.Application()
    app.router.add_post("/{tail:.*}", handler)
    return app


async def set_onvif(req: web.Request) -> web.Response:
    port = int(req.match_info["port"])
    d = await req.json()
    if "cells" in d:                       # None: a camera that does not show its zones
        ONVIF[port]["cells"] = d["cells"]
    ONVIF[port].update({k: d[k] for k in ("clock", "clock_stuck") if k in d})
    if "motion" not in d:
        return web.json_response({k: ONVIF[port][k] for k in ("motion", "sensitivity", "cells", "clock", "clock_sets")})
    ONVIF[port]["motion"] = bool(d["motion"])
    await ONVIF[port]["queue"].put(bool(d["motion"]))
    return web.json_response({"ok": True})


# ---------------- Foscam cameras (CGI, no ONVIF events) ----------------
FOSCAM: dict[int, dict] = {}       # port -> {"enabled": motion detection on in the camera, "motion": bool}
FOSCAM_PWD = "test"


def foscam_app(port: int) -> web.Application:
    cam = FOSCAM[port]

    def res(**kw) -> web.Response:
        return web.Response(text="<CGI_Result>" + "".join(f"<{k}>{v}</{k}>" for k, v in {"result": 0, **kw}.items())
                                 + "</CGI_Result>", content_type="text/plain")

    async def cgi(req: web.Request) -> web.Response:
        q = req.query
        cam["requests"] += 1
        if q.get("pwd") != FOSCAM_PWD:
            return res(result=-2)
        cmd = q.get("cmd")
        if cmd == "getDevState":
            return res(motionDetectAlarm=(2 if cam["motion"] else 1) if cam["enabled"] else 0)
        if cmd == "getMotionDetectConfig1":
            return res(isEnable=int(cam["enabled"]), linkage=0, sensitivity=cam["sensitivity"],
                       **{f"schedule{i}": 0 for i in range(7)}, **cam["area"])
        if cmd == "setMotionDetectConfig1":
            cam["enabled"] = q.get("isEnable") == "1"
            cam["sensitivity"] = q.get("sensitivity", cam["sensitivity"])
            cam["area"] = {f"area{i}": q.get(f"area{i}", "0") for i in range(10)}
            cam["set"] = dict(q)
            return res()
        if cmd == "getSystemTime":                                  # no internet: years behind, wrong time zone
            return res(**{**cam["time"], **six(time.time() + cam["clock"], False)})
        if cmd == "setSystemTime":
            cam["time"] = {k: q.get(k, "") for k in cam["time"]}
            d = [int(q[k]) for k in ("year", "mon", "day", "hour", "minute", "sec")]
            cam["clock"] = datetime(*d).timestamp() - time.time()
            cam["clock_sets"] += 1
            return res()
        return res(result=-1)

    app = web.Application()
    app.router.add_get("/cgi-bin/CGIProxy.fcgi", cgi)
    return app


async def set_foscam(req: web.Request) -> web.Response:
    cam = FOSCAM[int(req.match_info["port"])]
    cam.update(await req.json())
    return web.json_response({k: v for k, v in cam.items() if k != "set"} | {"set": cam.get("set")})


async def _json(data) -> web.Response:
    return web.json_response(data)


# ---------------- Reolink API: the clock (0.21.1). Its ONVIF side is the ONVIF camera on port 8000 ----------------
REOLINK = {"Dst": {"enable": 1, "offset": 1}, "Time": {"timeFmt": "DD/MM/YYYY", "timeZone": -3600, "hourFmt": 0}}
REOLINK_LOG: list = []


async def reolink(req: web.Request) -> web.Response:
    c = (await req.json())[0]
    REOLINK_LOG.append(c["cmd"])
    ok = lambda v: web.json_response([{"cmd": c["cmd"], "code": 0, "value": v}], content_type="text/html")  # noqa: E731
    if c["cmd"] == "Login":
        u = c["param"]["User"]
        return ok({"Token": {"name": "tok", "leaseTime": 3600}}) if (u["userName"], u["password"]) == ("admin", "pw") else \
            web.json_response([{"cmd": "Login", "code": 1, "error": {"detail": "password wrong", "rspCode": -7}}])
    if req.query.get("token") != "tok":
        return web.json_response([{"cmd": c["cmd"], "code": 1, "error": {"detail": "please login first", "rspCode": -6}}])
    cam = ONVIF[8000]
    if c["cmd"] == "GetTime":
        d = six(time.time() + cam["clock"], False)
        return ok({**REOLINK, "Time": {**REOLINK["Time"], **{("min" if k == "minute" else k): v for k, v in d.items()}}})
    if c["cmd"] == "SetTime":
        t = c["param"]["Time"]
        cam["clock"] = datetime(*(t[k] for k in ("year", "mon", "day", "hour", "min", "sec"))).timestamp() - time.time()
        REOLINK_LOG.append(c["param"])
    return ok({"rspCode": 200})


# ---------------- hassnvr detektor: a stand-in for the model (0.22.0). The real one is tested in test_88 ----------------
DETECTOR = {"mode": "ingen", "calls": []}


async def detect(req: web.Request) -> web.Response:
    import base64
    body = await req.read()
    DETECTOR["calls"].append({**req.query, "jpeg": body[:2] == b"\xff\xd8"})
    if DETECTOR["mode"] == "fejl":
        return web.Response(status=503, text="for lidt ledig hukommelse")
    if DETECTOR["mode"] == "langsom":
        await asyncio.sleep(3)
    if DETECTOR["mode"] == "person" and req.query["first"] == "0":              # only seen in the second picture
        p = await asyncio.create_subprocess_exec("/usr/bin/ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=0x8f2fbf:s=640x360",
                                                 "-frames:v", "1", "-f", "mjpeg", "pipe:1", stdout=asyncio.subprocess.PIPE)
        pic = (await p.communicate())[0]
        return web.json_response({"dets": [{"class": "person", "group": "person", "score": 0.82, "box": [1, 2, 3, 4]}], "best": 0.82,
                                  "w": 1280, "ms": 600, "image": base64.b64encode(pic).decode()})
    return web.json_response({"dets": [], "best": 0.12, "w": 1280, "ms": 600})


async def set_detector(req: web.Request) -> web.Response:
    d = await req.json()
    if "mode" in d:
        DETECTOR.update(mode=d["mode"], calls=[])
    return web.json_response(DETECTOR)


async def main(onvif: list[tuple[str, int]], foscam: list[tuple[str, int]]) -> None:
    app = web.Application()
    app.add_routes([
        web.get("/core/websocket", ha_ws),
        web.get("/core/api/states/{entity}", states),
        web.get("/core/api/config", config),
        web.post("/core/api/services/{domain}/{service}", service),
        web.post("/_test/state", set_state), web.post("/_test/plates", set_plates),
        web.get("/_test/calls", calls), web.post("/_test/reset", reset), web.post("/_test/ws", ws_down),
        web.post("/_test/onvif/{port}", set_onvif), web.post("/_test/foscam/{port}", set_foscam),
        web.get("/_test/reolink", lambda _r: _json(REOLINK_LOG)),
        web.post("/detect", detect), web.post("/_test/detector", set_detector),
    ])
    runners = []
    r = web.AppRunner(app)
    await r.setup()
    await web.TCPSite(r, "127.0.0.1", 18123).start()
    runners.append(r)
    for ip, p in onvif:
        ONVIF[p] = {"motion": False, "queue": asyncio.Queue(), "ip": ip, "sensitivity": "50", "cells": "0P8A8A==",
                    "clock": 0.0, "clock_stuck": False, "clock_sets": 0}
        rr = web.AppRunner(onvif_app(p))
        await rr.setup()
        await web.TCPSite(rr, ip, p).start()
        runners.append(rr)
    for ip, p in foscam:
        FOSCAM[p] = {"enabled": False, "motion": False, "requests": 0, "sensitivity": "1",
                     "area": {f"area{i}": 0 for i in range(10)}, "clock": -173000000.0, "clock_sets": 0,
                     "time": {"timeSource": "0", "ntpServer": "time.nist.gov", "dateFormat": "0", "timeFormat": "1",
                              "timeZone": "-3600", "isDst": "0", "dst": "0"}}
        rr = web.AppRunner(foscam_app(p))
        await rr.setup()
        await web.TCPSite(rr, ip, p).start()
        runners.append(rr)
    if 8000 in ONVIF:
        ONVIF[8000].update(clock=-75.0, clock_stuck=True)          # says yes over ONVIF, but keeps its own time
        rapp = web.Application()
        rapp.router.add_post("/cgi-bin/api.cgi", reolink)
        rr = web.AppRunner(rapp)
        await rr.setup()
        await web.TCPSite(rr, ONVIF[8000]["ip"], 80).start()
        runners.append(rr)
    print("fakes ready", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    STATES.update(json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
    # argv[1]: "ip:port,ip:port" ONVIF cameras; argv[2]: JSON of initial entity states; argv[3]: Foscam cameras
    hp = lambda arg: [(x.split(":")[0], int(x.split(":")[1])) for x in arg.split(",") if x]  # noqa: E731
    asyncio.run(main(hp(sys.argv[1]), hp(sys.argv[3] if len(sys.argv) > 3 else "")))

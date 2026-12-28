"""J. Generelt (kører til sidst)"""
import os
import time

from conftest import OUT


def test_j1(page):
    """J1 Ingen JavaScript-fejl på nogen side"""
    pg = page().open()
    for v in ("events", "cameras", "video"):
        pg.js(f"show('{v}')"); pg.wait(1500)
    # the page fixture fails the test on any JavaScript error (and does so for every browser test)


def test_j2(page):
    """J2 Skift mellem Video, Hændelser og Indstillinger tager under 2 s"""
    pg = page().open(wait=2500)
    for v, sel in (("events", "#ev-grid .evcard, #ev-grid .muted"), ("cameras", ".camcard"), ("video", "#wall .tile")):
        t = time.time()
        pg.p.click(f"nav button[data-view='{v}']")
        pg.p.wait_for_selector(sel, timeout=2000)
        assert time.time() - t < 2, v


def test_j3(world):
    """J3 hassnvr's log har ingen Python-fejl (Traceback) efter testkørslen"""
    lines = open(os.path.join(OUT, "hassnvr.log"), encoding="utf-8", errors="replace").read().splitlines()
    log = "\n".join(l for l in lines if " go2rtc: " not in l)      # the test's stand-in go2rtc, not hassnvr
    assert "Traceback" not in log, log[log.index("Traceback") - 300: log.index("Traceback") + 1500]

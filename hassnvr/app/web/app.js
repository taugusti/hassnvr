/* hassnvr UI – vanilla JS. All URLs are relative so it works behind HA ingress. */
"use strict";

const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "html") e.innerHTML = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids) e.append(k);
  return e;
};
const api = async (path, params = {}) => {
  const q = new URLSearchParams(params).toString();
  const r = await fetch(path + (q ? "?" + q : ""));
  if (!r.ok) throw new Error(path + ": " + r.status);
  return r.json();
};
const pad = (n) => String(n).padStart(2, "0");
const fmtTime = (t) => { const d = new Date(t * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
const fmtDate = (t) => new Date(t * 1000).toLocaleDateString("da-DK", { weekday: "short", day: "numeric", month: "short" });
const fmtBytes = (b) => { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? 1 : 0) + " " + u[i]; };
const fmtDur = (s) => s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.floor(s / 3600)} t ${Math.floor((s % 3600) / 60)} min`;
const localMidnight = (t) => { const d = new Date(t * 1000); d.setHours(0, 0, 0, 0); return d.getTime() / 1000; };
const dateInputValue = (t) => { const d = new Date(t * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const labelColor = (label) => {
  const l = (label || "").toLowerCase();
  if (/(person|menneske|human|people)/.test(l)) return "var(--person)";
  if (/(bil|car|vehicle|køretøj|nummerplade)/.test(l)) return "var(--vehicle)";
  if (/(dyr|animal|hund|dog|rådyr|deer|kat|cat)/.test(l)) return "var(--animal)";
  return "var(--other)";
};
const cssVar = (v) => v.startsWith("var(") ? getComputedStyle(document.documentElement).getPropertyValue(v.slice(4, -1)).trim() : v;
const wsUrl = (stream) => new URL("go2rtc/api/ws?src=" + encodeURIComponent(stream), location.href).toString();

let CAMERAS = [];
const camName = (id) => (CAMERAS.find((c) => c.id === id) || {}).name || id;

/* ---------------- navigation ---------------- */
/* view mode for this device (browser / HA app): "simple" or "advanced" */
/* view mode: stored per Home Assistant user in the add-on (follows the user to all devices) */
let UI_MODE = "advanced", SIMPLE = false;
function applyUiMode(m) { UI_MODE = m === "simple" ? "simple" : "advanced"; SIMPLE = UI_MODE === "simple"; document.body.classList.toggle("simple", SIMPLE); }
async function setUiMode(m) {
  await fetch("api/ui-mode", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode: m }) }).catch(() => {});
  location.reload();
}

function show(view) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  if (view === "video") Video.activate(); else Video.deactivate();
  if (view === "events") Events.load();
  if (view === "cameras") Cams.load();
  history.replaceState(null, "", "#" + view);
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
setInterval(() => { $("#clock").textContent = new Date().toLocaleString("da-DK"); }, 1000);
const setAppH = () => document.documentElement.style.setProperty("--app-h", innerHeight + "px");
setAppH(); addEventListener("resize", setAppH);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const now = () => Date.now() / 1000;

/* load an image off-screen; resolves true when it arrived */
function loadInto(img, url, timeout = 15000) {
  return new Promise((resolve) => {
    const pre = new Image();
    const t = setTimeout(() => { pre.src = ""; resolve(false); }, timeout);
    pre.onload = () => { clearTimeout(t); img.src = pre.src; resolve(true); };
    pre.onerror = () => { clearTimeout(t); resolve(false); };
    pre.src = url;
  });
}

/* Minimal MSE player for go2rtc's websocket API (replaces go2rtc's <video-stream> element) */
const MSE = window.ManagedMediaSource || window.MediaSource;
const CODECS = ["avc1.640029", "avc1.64002A", "avc1.640033", "hvc1.1.6.L153.B0", "mp4a.40.2", "mp4a.40.5", "opus"];
class LivePlayer {
  constructor(video, stream) {
    this.video = video; this.stream = stream; this.queue = []; this.closed = false; this.gotData = false;
    if (!MSE) { this.failed = "MSE mangler"; return; }
    this.ms = new MSE();
    if (window.ManagedMediaSource) video.disableRemotePlayback = true;
    video.muted = true; video.playsInline = true;
    video.src = URL.createObjectURL(this.ms);
    this.ms.addEventListener("sourceopen", () => this.connect(), { once: true });
  }
  connect() {
    if (this.closed) return;
    const url = new URL("go2rtc/api/ws?src=" + encodeURIComponent(this.stream), location.href);
    url.protocol = url.protocol.replace("http", "ws");
    const ws = this.ws = new WebSocket(url); ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      const ok = CODECS.filter((c) => { try { return MSE.isTypeSupported(`video/mp4; codecs="${c}"`); } catch (e) { return false; } });
      ws.send(JSON.stringify({ type: "mse", value: ok.join(",") }));
    };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        const m = JSON.parse(e.data);
        if (m.type === "mse") {
          try { this.sb = this.ms.addSourceBuffer(m.value); this.sb.mode = "segments"; this.sb.addEventListener("updateend", () => this.pump()); }
          catch (err) { this.failed = "codec: " + m.value; }
        } else if (m.type === "error") this.failed = m.value;
        return;
      }
      this.queue.push(e.data); this.pump();
    };
    ws.onclose = () => { if (!this.closed) this.failed = this.failed || "forbindelsen lukkede"; };
  }
  pump() {
    const sb = this.sb, v = this.video;
    if (!sb || sb.updating || !this.queue.length || this.closed) return;
    try {
      // keep the buffer short and stay close to live
      if (v.buffered.length) {
        const end = v.buffered.end(v.buffered.length - 1), start = v.buffered.start(0);
        if (end - start > 20 && !sb.updating) { sb.remove(start, end - 10); return; }
        if (end - v.currentTime > 2.5) v.currentTime = end - 0.4;
      }
      sb.appendBuffer(this.queue.shift());
      if (!this.gotData) { this.gotData = true; v.play().catch(() => {}); }
    } catch (err) { this.queue = []; }
  }
  close() {
    this.closed = true;
    try { this.ws && this.ws.close(); } catch (e) {}
    try { this.video.pause(); this.video.removeAttribute("src"); this.video.load(); } catch (e) {}
  }
}

/* Recording player: fetches one recording in pieces of ~8 s (key frame to key frame, copied; or re-encoded
   H.264 pieces) and appends them to an MSE buffer. Over Nabu Casa a long fast download is cut off after
   ~10 MB; a piece that fails is simply fetched again, so playback goes on. currentTime 0 = the piece that
   starts at `base` (the key frame at or before the wanted time), like the old single-file clip. */
const PIECE_RETRIES = 3;
class RecPlayer {
  constructor(video, path, info, base, transcode, onFail, opts = {}) {
    this.video = video; this.path = path; this.onFail = onFail; this.closed = false; this.busy = false;
    this.onSlow = opts.onSlow; this.slowRuns = 0;
    this.ctl = null; this.ended = false;
    if (!transcode && !(info.keys && info.keys.length)) { this.unsupported = true; return; }
    this.queue = [];
    if (transcode) {
      // re-encoded pieces can start anywhere: fixed 8 s pieces from base to the end of the file
      this.mime = 'video/mp4; codecs="avc1.42E028"';
      const w = opts.width || 1280;
      for (let t = base; t < info.end + 0.05; t += 8) this.queue.push({ dur: 8, url: `api/h264?path=${encodeURIComponent(path)}&ss=${t.toFixed(2)}&t=8&w=${w}` });
    } else {
      // copied pieces run from a key frame to a later one (~8 s); n = exact number of packets in the piece
      this.mime = info.mime;
      const { keys, counts } = info;
      let i = 0;
      while (i + 1 < keys.length && keys[i + 1] <= base + 0.001) i++;
      while (i < keys.length) {
        let j = i, n = 0;
        while (j < keys.length && (j === i || keys[j] - keys[i] < 8)) { n += counts[j]; j++; }
        this.queue.push({ dur: (j < keys.length ? keys[j] : info.end + 0.1) - keys[i],
          url: `api/clip?path=${encodeURIComponent(path)}&ss=${keys[i].toFixed(6)}` + (j < keys.length ? `&n=${n}` : "") });
        i = j;
      }
    }
    if (!MSE || !this.mime || !MSE.isTypeSupported(this.mime)) { this.unsupported = true; return; }
    this.ms = new MSE();
    if (window.ManagedMediaSource) video.disableRemotePlayback = true;
    this.url = URL.createObjectURL(this.ms);
    video.src = this.url;
    this.ms.addEventListener("sourceopen", () => {
      if (this.closed) return;
      try { this.sb = this.ms.addSourceBuffer(this.mime); this.sb.mode = "sequence"; }
      catch (e) { this.fail("codec: " + this.mime); return; }
      this.onTime = () => this.fill();
      video.addEventListener("timeupdate", this.onTime);
      this.fill();
    }, { once: true });
  }
  /* low bandwidth: a piece takes most of its own play time to arrive (twice in a row) → ask for a smaller picture */
  measure(piece, secs) {
    if (!this.onSlow || this.slowSent || !piece.dur || piece.dur < 2) return;
    this.slowRuns = secs > piece.dur * 0.75 ? this.slowRuns + 1 : 0;
    if (this.slowRuns >= 2) { this.slowSent = true; this.onSlow(secs / piece.dur); }
  }
  ahead() {
    const v = this.video, b = v.buffered;
    return b.length ? b.end(b.length - 1) - v.currentTime : 0;
  }
  async fill() {
    if (this.busy || this.closed || !this.sb) return;
    this.busy = true;
    try {
      while (!this.closed && this.queue.length && this.ahead() < 20) {
        const piece = this.queue[0], t0 = performance.now();
        const buf = await this.fetchPiece(piece.url);
        if (this.closed) return;
        if (!buf) { this.fail("forbindelsen blev afbrudt"); return; }
        if (buf.byteLength) await this.append(buf);
        this.measure(piece, (performance.now() - t0) / 1000);
        this.queue.shift();
        this.trim();
      }
      if (!this.closed && !this.queue.length && !this.ended && this.ms.readyState === "open" && !this.sb.updating) {
        this.ended = true;
        try { this.ms.endOfStream(); } catch (e) {}
      }
    } catch (e) {
      if (!this.closed) this.fail(String(e && e.message || e));
    } finally { this.busy = false; }
  }
  async fetchPiece(url) {
    for (let i = 0; i < PIECE_RETRIES && !this.closed; i++) {
      if (i) await sleep(1000 * 2 ** (i - 1));
      const ctl = this.ctl = new AbortController();
      const to = setTimeout(() => ctl.abort(), 45000);
      try {
        const r = await fetch(url, { signal: ctl.signal });
        if (r.status === 404) return null;
        if (!r.ok) throw new Error("HTTP " + r.status);
        return await r.arrayBuffer();         // empty: nothing left in the file (last re-encoded piece)
      } catch (e) { /* retry */ } finally { clearTimeout(to); }
    }
    return null;
  }
  append(buf) {
    return new Promise((res, rej) => {
      const sb = this.sb;
      const done = () => { sb.removeEventListener("updateend", done); sb.removeEventListener("error", bad); res(); };
      const bad = () => { sb.removeEventListener("updateend", done); sb.removeEventListener("error", bad); rej(new Error("append")); };
      sb.addEventListener("updateend", done); sb.addEventListener("error", bad);
      try { sb.appendBuffer(buf); } catch (e) {
        sb.removeEventListener("updateend", done); sb.removeEventListener("error", bad);
        if (e.name === "QuotaExceededError") { this.trim(true); setTimeout(() => this.append(buf).then(res, rej), 500); }
        else rej(e);
      }
    });
  }
  trim(force) {
    const v = this.video, sb = this.sb;
    if (!sb || sb.updating || !v.buffered.length) return;
    const start = v.buffered.start(0), keep = force ? 5 : 30;
    if (v.currentTime - start > keep) { try { sb.remove(start, v.currentTime - keep); } catch (e) {} }
  }
  fail(why) {
    if (this.closed || this.failed) return;
    this.failed = why;
    if (this.onFail) this.onFail(why);
  }
  close() {
    this.closed = true;
    if (this.ctl) try { this.ctl.abort(); } catch (e) {}
    if (this.onTime) this.video.removeEventListener("timeupdate", this.onTime);
    if (this.url) URL.revokeObjectURL(this.url);
  }
}

/* can this browser play H.265 in MP4 / MSE? (most Chrome/Edge on Windows without HW support: no) */
const HEVC_TYPE = 'video/mp4; codecs="hvc1.1.6.L153.B0"';
const HEVC_OK = (() => {
  try { return !!((window.MediaSource && MediaSource.isTypeSupported(HEVC_TYPE)) || document.createElement("video").canPlayType(HEVC_TYPE)); }
  catch (e) { return false; }
})();
const hidden = () => document.visibilityState === "hidden";

/* load a recorded frame and its real time (X-Frame-Time) */
async function loadFrame(img, url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    const ts = parseFloat(r.headers.get("X-Frame-Time"));
    const blob = await r.blob();
    const obj = URL.createObjectURL(blob);
    await new Promise((res) => { img.onload = res; img.onerror = res; img.src = obj; });
    if (img._obj) URL.revokeObjectURL(img._obj);
    img._obj = obj;
    return isFinite(ts) ? ts : 0;
  } catch (e) { return null; }
}

/* ---------------- video: wall + single camera, live + recordings ---------------- */
const Video = {
  mode: "wall", cam: null, sel: null, live: true, t: now(), playing: false, rate: 1,
  span: 24 * 3600, DEFAULT_SPAN: 24 * 3600, loaded: [0, 0], cover: [], segs: [], events: [],
  gen: 0, active: false, frameMode: false, loading: false, seg: null, preloaded: null, vids: null, idx: 0, clock: null,

  init() {
    this.vids = [$("#v0"), $("#v1")];
    // "←" / Esc go through history so the phone's back button and ours behave the same
    $("#v-back").onclick = () => this.back();
    window.addEventListener("popstate", () => { if (this.mode === "single") { this.toWall(); this.returnFrom(); } });
    $("#v-play").onclick = () => this.toggle();
    $("#v-rew").onclick = () => this.seek(this.cur() - 10);
    $("#v-fwd").onclick = () => this.seek(this.cur() + 10);
    $("#v-prevev").onclick = () => this.jumpEvent(-1);
    $("#v-nextev").onclick = () => this.jumpEvent(1);
    $("#v-golive").onclick = () => this.goLive();
    $("#v-speed").onchange = () => { this.rate = +$("#v-speed").value; this.vids.forEach((v) => (v.playbackRate = this.rate)); };
    $("#v-mute").onclick = () => { const m = !this.vids[0].muted; this.vids.forEach((v) => (v.muted = m)); $("#v-mute").textContent = m ? "🔇" : "🔊"; };
    $("#v-download").onclick = () => { if (this.seg) el("a", { href: "rec/" + this.seg.path, download: `${this.cam}-${this.seg.path.split("/").slice(-2).join("_")}` }).click(); };

    /* timeline: the playhead stays in the middle; dragging moves time, zoom is around the playhead */
    const cv = $("#timeline");
    const W = () => cv.clientWidth;
    let drag = null;
    const scrubTo = (t) => {                         // move the playhead while dragging (no loading yet)
      t = Math.min(t, now());
      if (this.live && t < now() - 3) { this.live = false; this.updateBadges(); }
      if (!this.live) this.t = t;
      this.draw();
    };
    cv.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "touch") return;         // touch handled below (pinch needs two fingers)
      cv.setPointerCapture(e.pointerId);
      drag = { x0: e.offsetX, t0: this.cur(), moved: false };
      this.dragging = true;
    });
    cv.addEventListener("pointermove", (e) => {
      if (e.pointerType === "touch") return;
      if (drag) {
        const dx = e.offsetX - drag.x0;
        if (Math.abs(dx) > 4) drag.moved = true;
        if (drag.moved) scrubTo(drag.t0 - (dx / W()) * this.span);
      } else { this.hover = this.xToTime(e.offsetX); this.draw(); }
    });
    cv.addEventListener("pointerup", (e) => {
      if (e.pointerType === "touch" || !drag) return;
      const d = drag; drag = null; this.dragging = false;
      if (d.moved) this.dragEnd(d.t0, this.live ? now() : this.t);
      else this.seek(this.xToTime(e.offsetX));
    });
    cv.addEventListener("mouseleave", () => { this.hover = null; this.draw(); });
    let touch = null;
    const tx = (t) => this.rotated() ? t.clientY - cv.getBoundingClientRect().top : t.clientX - cv.getBoundingClientRect().left;
    cv.addEventListener("touchstart", (e) => {
      e.preventDefault();
      const ts = [...e.touches];
      touch = { x0: tx(ts[0]), t0: this.cur(), span0: this.span, moved: false, n: ts.length,
                d0: ts.length > 1 ? Math.abs(tx(ts[0]) - tx(ts[1])) : 0 };
      this.dragging = true;
    }, { passive: false });
    cv.addEventListener("touchmove", (e) => {
      e.preventDefault(); if (!touch) return;
      const ts = [...e.touches];
      if (ts.length > 1) {
        if (!touch.d0) { touch.d0 = Math.abs(tx(ts[0]) - tx(ts[1])); touch.span0 = this.span; }
        const d = Math.abs(tx(ts[0]) - tx(ts[1]));
        this.setSpan(touch.span0 * touch.d0 / Math.max(10, d)); touch.moved = true; touch.pinched = true;
      } else if (!touch.pinched) {
        const dx = tx(ts[0]) - touch.x0;
        if (Math.abs(dx) > 6) touch.moved = true;
        if (touch.moved) scrubTo(touch.t0 - (dx / W()) * this.span);
      }
    }, { passive: false });
    cv.addEventListener("touchend", (e) => {
      e.preventDefault();
      if (e.touches.length) return;
      const tch = touch; touch = null; this.dragging = false;
      if (!tch) return;
      if (tch.pinched) return;
      if (tch.moved) this.dragEnd(tch.t0, this.live ? now() : this.t);
      else this.seek(this.xToTime(tch.x0));
    }, { passive: false });
    let wheelCommit = null;
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      const k = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;
      const dx = e.deltaX * k, dy = e.deltaY * k;
      const mouseWheel = Math.abs(dy) >= 50 && Number.isInteger(e.deltaY) && Math.abs(dx) < 1;
      if (!mouseWheel && Math.abs(dx) > Math.abs(dy)) {               // sideways swipe = move time
        if (!this.dragging) this._wheelT0 = this.cur();
        this.dragging = true;
        scrubTo(this.cur() + (dx / W()) * this.span);
        clearTimeout(wheelCommit);
        wheelCommit = setTimeout(() => { this.dragging = false; this.dragEnd(this._wheelT0, this.live ? now() : this.t); }, 350);
        return;
      }
      const coef = mouseWheel ? 0.0025 : (e.ctrlKey ? 0.004 : 0.0006);
      this.setSpan(this.span * Math.exp(Math.max(-100, Math.min(100, dy)) * coef));
    }, { passive: false });
    for (const v of this.vids) {
      v.addEventListener("timeupdate", () => { if (v === this.vids[this.idx]) this.onVideoTime(); });
      v.addEventListener("ended", () => { if (v === this.vids[this.idx]) this.nextSegment(); });
      v.addEventListener("play", () => { if (v === this.vids[this.idx]) this.setPlaying(true); });
      v.addEventListener("pause", () => { if (v === this.vids[this.idx] && !v.ended) this.setPlaying(false); });
      v.addEventListener("error", () => { if (v === this.vids[this.idx] && !this.frameMode) this.videoFailed(v); });
    }
    document.addEventListener("keydown", (e) => {
      if (!this.active || ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
      if (e.code === "Escape") { if (this.mode === "single") this.back(); else if (this.sel) this.select(null); }
      else if (e.code === "Space") { e.preventDefault(); this.toggle(); }
      else if (e.code === "ArrowLeft") this.seek(this.cur() - (e.shiftKey ? 60 : 10));
      else if (e.code === "ArrowRight") this.seek(this.cur() + (e.shiftKey ? 60 : 10));
      else if (e.code === "PageUp") this.jumpEvent(-1);
      else if (e.code === "PageDown") this.jumpEvent(1);
      else if (e.code === "KeyF" && this.mode === "single") this.fullscreen();
    });
    // full screen for one camera: controls float on the picture and hide when the mouse rests
    if (!document.fullscreenEnabled) $("#v-full").remove();
    else $("#v-full").onclick = () => { this._fsFromWall = false; this.fullscreen(); };
    let idleT = null;
    const wake = () => {
      document.body.classList.remove("fs-idle"); clearTimeout(idleT);
      if (document.fullscreenElement && document.body.classList.contains("fs-over") && !SIMPLE)
        idleT = setTimeout(() => document.body.classList.add("fs-idle"), 3000);
    };
    this._wake = wake;
    $("#view-video").addEventListener("mousemove", wake);
    $("#view-video").addEventListener("touchstart", wake, { passive: true });
    document.addEventListener("fullscreenchange", () => {
      document.body.classList.toggle("fs", !!document.fullscreenElement);
      if (!document.fullscreenElement && screen.orientation && screen.orientation.unlock) { try { screen.orientation.unlock(); } catch (e) {} }
      // leaving full screen (Esc) after opening from the wall goes straight back to the wall
      if (!document.fullscreenElement && this._fsFromWall && this.mode === "single") { this._fsFromWall = false; this.back(); }
      this.fitDock(); wake(); setTimeout(() => this.resize(), 100);
    });
    window.addEventListener("resize", () => { this.resize(); this.updateRot(); });
    for (const [n, c] of [["Optaget", "var(--rec)"], ["Person", "var(--person)"], ["Køretøj", "var(--vehicle)"], ["Dyr", "var(--animal)"], ["Andet", "var(--other)"]])
      $("#legend").append(el("span", {}, el("i", { style: `background:${c}` }), n));
    document.addEventListener("visibilitychange", () => {
      if (!this.active) return;
      if (hidden()) {
        this.gen++;                                   // stops all picture loops
        if (this.mode === "single") { for (const v of this.vids) v.pause(); if (this.player) { this.player.close(); this.player = null; } $("#v-live").innerHTML = ""; }
      } else if (this.mode === "wall") this.renderWall();
      else this.renderSingle();
    });
    // playback clock for the wall and for picture mode
    this.clock = setInterval(() => this.tick(0.25), 250);
    setInterval(() => { if (this.active && !hidden() && now() - this.cur() < this.span) this.reload(); }, 30000);
    // enlarged and live: new events (and their 👍/👎) show up within ~10 s, and 👍/👎 follow the time
    setInterval(() => { if (this.active && !hidden() && this.mode === "single" && this.live) this.reload(); }, 10000);
    setInterval(() => { if (this.active && this.mode === "single") this.verdictUpdate(); }, 2000);
  },

  refreshCameras() { if (this.active && this.mode === "wall") this.renderWall(); },
  activate() { this.active = true; this.span = this.DEFAULT_SPAN; document.body.classList.toggle("mode-wall", this.mode === "wall"); document.body.classList.toggle("mode-single", this.mode === "single"); if (this.mode === "wall") this.renderWall(); else this.renderSingle(); this.reload(); this.resize(); this.updateRot(); },
  deactivate() { if (this.mode === "single") { this.toWall(); if (history.state && history.state.nvrSingle) history.replaceState(null, "", location.hash); } this.active = false; this.gen++; this.stopSingle(); $("#wall").innerHTML = ""; },

  cur() { return this.live ? now() : this.t; },
  camera() { return CAMERAS.find((c) => c.id === this.cam); },

  /* ---- modes ---- */
  back() {
    if (history.state && history.state.nvrSingle) history.back();   // popstate -> toWall (+ returnFrom)
    else { this.toWall(); this.returnFrom(); }
  },
  /* after leaving an enlarged camera: back to where it was opened from */
  returnFrom() {
    const from = this.from; this.from = null;
    if (from === "events") setTimeout(() => show("events"), 0);
  },
  toWall() {
    this._fsFromWall = false;
    this.focusEv = null;                                // the event opened from a card no longer comes first
    this.span = this.DEFAULT_SPAN;                      // back on the wall: ±12 h zoom again
    if (SIMPLE) { this.live = true; this.playing = false; this.sel = null; }
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    this.stopSingle();
    this.mode = "wall"; this.cam = null;
    document.body.classList.add("mode-wall"); document.body.classList.remove("mode-single");
    setTimeout(() => this.updateRot(), 0);
    $("#single").classList.add("hidden"); $("#wall").classList.remove("hidden"); $("#v-back").classList.add("hidden");
    this.updateTitle();
    this.renderWall(); this.reload();
  },
  openCam(id, t, from = null) {
    this.from = from;
    if (!(history.state && history.state.nvrSingle)) history.pushState({ nvrSingle: id }, "", "#video");
    else history.replaceState({ nvrSingle: id }, "", "#video");
    this.gen++;
    const prevTile = [...document.querySelectorAll(".tile")].find((x) => x.dataset.id === id);
    const prevImg = prevTile && prevTile.querySelector("img");
    const placeholder = prevImg && prevImg.style.visibility !== "hidden" && prevImg.src ? prevImg.src : null;
    const cam = CAMERAS.find((c) => c.id === id);
    const codec = cam && cam.check && cam.check.codec;
    this.mode = "single"; this.cam = id; this.sel = id;
    // the NVR re-encodes this one camera to H.264 when the browser can't play H.265 – or plays it too slowly
    this.transcode = codec === "hevc" && (!HEVC_OK || (this.slowDecode && this.slowDecode.has(id)));
    this.frameMode = false;                                   // always try real video first
    this.lowW = null; this.fails = [];                        // a slow link / failures only count for this opening
    this.loading = true;
    const fr = $("#v-frame");
    if (placeholder) { fr.src = placeholder; fr.classList.remove("hidden"); } else fr.classList.add("hidden");
    document.body.classList.add("mode-single"); document.body.classList.remove("mode-wall");
    setTimeout(() => this.updateRot(), 400);       // after a possible screen turn by the browser
    $("#wall").innerHTML = ""; $("#wall").classList.add("hidden"); $("#single").classList.remove("hidden"); $("#v-back").classList.remove("hidden");
    this.updateTitle();
    this.livePaused = false;
    this.span = this.DEFAULT_SPAN;                      // every enlarged camera starts at ±12 h zoom
    if (t != null) { this.live = false; this.t = t; this.playing = true; }
    this.updateBadges();
    this.reload().then(() => this.renderSingle());
  },
  async openAt(camId, t) {
    show("video");
    this.openCam(camId, t, "events");          // back returns to the events page
    this.setPlaying(true);
  },

  /* ---- wall ---- */
  renderWall() {
    const gen = ++this.gen;
    const wall = $("#wall"); wall.innerHTML = "";
    wall.style.setProperty("--cols", Math.min(4, Math.ceil(Math.sqrt(CAMERAS.length || 1))));
    if (!CAMERAS.length) { wall.append(el("div", { class: "muted" }, "Ingen kameraer – tilføj dem på siden Kameraer.")); return; }
    for (const c of CAMERAS) {
      const img = el("img", { alt: "" });
      img.style.visibility = "hidden";
      img.addEventListener("load", () => { img.style.visibility = ""; });
      const msg = el("div", { class: "msg" }, "henter billede …");
      const age = el("div", { class: "age" });
      let tile;
      const startAt = () => { if (this.live) return null; const s = parseFloat(tile.dataset.shown); return isFinite(s) && s > 0 ? s : this.t; };
      const max = el("button", { class: "maxbtn", title: "Vis stort (dobbeltklik)", onclick: (e) => { e.stopPropagation(); this.enterFull(); this.openCam(c.id, startAt()); } }, "⤢");
      tile = el("div", { class: "tile" + (this.sel === c.id ? " selected" : ""), title: SIMPLE ? `${c.name} – klik: stort billede` : `${c.name} – klik: vælg (hændelser og tidslinje for dette kamera) · dobbeltklik: stort billede`,
        onclick: () => { if (SIMPLE) { this.enterFull(); this.openCam(c.id, null); } else this.select(this.sel === c.id ? null : c.id); },
        ondblclick: () => { if (SIMPLE) return; this.enterFull(); this.openCam(c.id, startAt()); } },
        img, msg, el("div", { class: "name" }, c.name), age, max);
      tile.dataset.id = c.id;
      wall.append(tile);
      this.tileLoop(c, img, msg, age, gen);
    }
    this.updateBadges();
  },
  async tileLoop(c, img, msg, age, gen) {
    await sleep(Math.random() * 600);           // spread the requests
    let lastOk = 0;
    while (gen === this.gen && this.active) {
      if (hidden()) { await sleep(1000); continue; }
      const live = this.live, t = Math.floor(this.t);
      if (live) { await this.liveTile(c, img, msg, age, gen); continue; }
      let ok, shown = null;
      shown = await loadFrame(img, `api/frame?camera=${encodeURIComponent(c.id)}&t=${t}&w=640`); ok = shown !== null;
      if (gen !== this.gen) return;
      img.parentElement.dataset.shown = ok && !live ? shown : "";
      if (!live && ok !== undefined) this.loading = false;   // something (picture or "no recording") is on screen
      if (ok) { lastOk = Date.now(); msg.textContent = ""; msg.style.display = "none"; img.style.opacity = 1; img.style.visibility = ""; age.textContent = live ? "" : fmtTime(shown || t); }
      else if (!live) { msg.textContent = "ingen optagelse på dette tidspunkt"; msg.style.display = ""; img.style.visibility = "hidden"; age.textContent = ""; }
      else if (Date.now() - lastOk > 20000) { msg.textContent = c.recorder && c.check && !c.check.ok ? `ingen forbindelse: ${c.check.error}` : "ingen forbindelse – prøver igen"; msg.style.display = ""; img.style.opacity = .3; }
      await sleep(live ? (ok ? 2000 : 6000) : 900);
    }
  },

  /* live pictures for the whole wall come through ONE websocket (browsers allow only ~6 connections per host) */
  liveFeed: null,
  feedConnect() {
    if (this.liveFeed && this.liveFeed.readyState <= 1) return this.liveFeed;
    const url = new URL("api/live/ws", location.href); url.protocol = url.protocol.replace("http", "ws");
    const ws = new WebSocket(url); ws.binaryType = "arraybuffer";
    ws.onopen = () => this.feedSubscribe();
    ws.onmessage = (e) => {
      const buf = new Uint8Array(e.data), n = (buf[0] << 8) | buf[1];
      const head = JSON.parse(new TextDecoder().decode(buf.subarray(2, 2 + n)));
      const ack = () => { if (ws.readyState === 1) ws.send(JSON.stringify({ a: head.s })); };
      const sub = this.feedSubs.get(head.s); if (!sub) { ack(); return; }
      // decode off-screen first, then swap: no flicker, and the ack tells the server we are ready for the next one
      const url = URL.createObjectURL(new Blob([buf.subarray(2 + n)], { type: "image/jpeg" }));
      const pic = new Image(); pic.src = url;
      pic.decode().catch(() => {}).then(() => {
        const old = sub.img._obj; sub.img.src = url; sub.img._obj = url; if (old) URL.revokeObjectURL(old);
        sub.last = Date.now(); sub.onFrame();
        requestAnimationFrame(ack);
      });
    };
    ws.onclose = () => { if (this.liveFeed === ws) this.liveFeed = null; };
    this.liveFeed = ws;
    return ws;
  },
  feedSubs: new Map(),
  feedFps() {
    // phones and small screens get fewer pictures per second (battery, data, CPU); the server also slows down
    // by itself when the browser or the link can't keep up
    return matchMedia("(max-width: 760px), (pointer: coarse)").matches ? 6 : 10;
  },
  feedSubscribe() {
    if (this.liveFeed && this.liveFeed.readyState === 1) this.liveFeed.send(JSON.stringify({ streams: [...this.feedSubs.keys()], fps: this.feedFps() }));
  },
  feedClose() { this.feedSubs.clear(); if (this.liveFeed) { try { this.liveFeed.close(); } catch (e) {} this.liveFeed = null; } },

  async liveTile(c, img, msg, age, gen) {
    const still = () => gen === this.gen && this.active && this.live && !hidden();
    const showOk = () => { msg.style.display = "none"; img.style.opacity = 1; img.style.visibility = ""; age.textContent = ""; };
    const showErr = () => {
      msg.textContent = c.check && !c.check.ok ? `ingen forbindelse: ${c.check.error}` : "ingen forbindelse – prøver igen";
      msg.style.display = ""; img.style.opacity = .3;
    };
    const sub = { img, last: 0, onFrame: showOk };
    this.feedSubs.set(c.live, sub);
    this.feedConnect(); this.feedSubscribe();
    const started = Date.now();
    while (still()) {
      await sleep(1000);
      if (!this.liveFeed || this.liveFeed.readyState > 1) { this.feedConnect(); }   // reconnect after a drop
      const stale = Date.now() - (sub.last || started);
      if (stale > 12000) showErr();
    }
    if (this.feedSubs.get(c.live) === sub) this.feedSubs.delete(c.live);
    if (!this.feedSubs.size) this.feedClose(); else this.feedSubscribe();
  },

  select(id) {
    this.sel = id;
    document.querySelectorAll(".tile").forEach((x) => x.classList.toggle("selected", x.dataset.id === id));
    this.updateTitle();
    this.reload();
  },
  updateTitle() {
    const name = this.mode === "single" ? camName(this.cam) : this.sel ? camName(this.sel) : null;
    $("#v-title").textContent = this.mode === "single" ? camName(this.cam) : "";
    if ($("#v-evtitle")) $("#v-evtitle").textContent = name ? `Hændelser – ${name}` : "Hændelser – alle kameraer";
  },

  /* ---- single camera ---- */
  stopSingle(keepPicture) {
    if (this.player) { this.player.close(); this.player = null; }
    $("#v-live").innerHTML = "";
    for (const v of this.vids) { this.detachRec(v); v.pause(); v.removeAttribute("src"); v.load(); v.classList.add("hidden"); }
    if (!keepPicture) $("#v-frame").classList.add("hidden");
    this.seg = null; this.preloaded = null;
  },
  renderSingle() {
    if (this.mode !== "single") return;
    this.stopSingle(true);
    this.loading = true;
    const gen = ++this.gen;
    this.updateBadges();
    if (this.live) this.singleLive(gen);
    else if (this.frameMode) { this.seg = this.segAt(this.t); this.draw(); this.updateTime(); this.frameLoop(gen); }
    else this.seek(this.t, this.playing);
  },
  singleLive(gen) {
    const c = this.camera(); if (!c) return;
    $("#v-msg").classList.add("hidden");
    if (!this.frameMode) {
      const v = document.createElement("video");
      v.autoplay = true; v.muted = true; v.playsInline = true;
      $("#v-live").append(v);
      const player = new LivePlayer(v, this.transcode ? c.h264 : c.main);
      this.player = player;
      const t0 = Date.now(), limit = this.transcode ? 20000 : 15000;
      const watch = setInterval(() => {
        if (gen !== this.gen || player.closed) { clearInterval(watch); player.close(); return; }
        if (v.videoWidth && v.readyState >= 2) { clearInterval(watch); this.loading = false; $("#v-frame").classList.add("hidden"); return; }
        if (player.failed || Date.now() - t0 > limit) {
          clearInterval(watch); player.close();
          this.useFrames("live-video virker ikke" + (player.failed ? ": " + player.failed : ""));
        }
      }, 250);
    } else this.frameLoop(gen);
  },
  useFrames(reason) {
    if (this.mode !== "single") return;
    this.frameMode = true;        // only for this camera/opening; the next one tries video again
    const gen = ++this.gen;
    $("#v-live").innerHTML = "";
    for (const v of this.vids) { this.detachRec(v); v.pause(); v.classList.add("hidden"); }
    this.preloaded = null;
    $("#v-badge").title = reason;
    this.updateBadges();
    if (!this.live && this.seg == null) this.seg = this.segAt(this.t);
    this.frameLoop(gen);
  },
  async frameLoop(gen) {
    const img = $("#v-frame"); img.classList.remove("hidden");
    const c = this.camera();
    while (gen === this.gen && this.active && c) {
      const live = this.live;
      if (hidden()) { await sleep(1000); continue; }
      const ok = live ? await loadInto(img, `api/live/${encodeURIComponent(c.live)}.jpg?_=${Date.now()}`, 14000)
                      : (await loadFrame(img, `api/frame?camera=${encodeURIComponent(c.id)}&t=${this.t.toFixed(1)}&w=1280&exact=1`)) !== null;
      if (gen !== this.gen) return;
      if (ok) this.loading = false;
      $("#v-msg").classList.toggle("hidden", ok);
      if (!ok) $("#v-msg").textContent = live ? "ingen forbindelse – prøver igen" : "ingen optagelse på dette tidspunkt";
      await sleep(live ? (ok ? 500 : 3000) : 700);
    }
  },

  /* ---- recordings in single mode (real video) ---- */
  segAt(t) { return this.segs.find((s) => s.start <= t && t < s.end) || null; },
  segAfter(t) { return this.segs.find((s) => s.start >= t - 0.5) || null; },
  /* Recordings are fragmented MP4 without an index; seeking in them makes the browser hunt through the file
     (slow start, stalls). So they are streamed from the server starting at a key frame ("clip", copied, no
     re-encoding), and the few seconds up to the wanted time are skipped in the browser. */
  /* key frames of a recording (cached per visit) */
  recInfoCache: new Map(),
  async recInfo(path) {
    let p = this.recInfoCache.get(path);
    if (!p) {
      p = api("api/pieces", { path });
      this.recInfoCache.set(path, p);
      p.catch(() => this.recInfoCache.delete(path));
      if (this.recInfoCache.size > 100) this.recInfoCache.delete(this.recInfoCache.keys().next().value);
    }
    return p;
  },
  /* play recording s from key frame base in video element v: in pieces (RecPlayer) when the browser has MSE,
     otherwise as one streamed file */
  attachRec(v, s, base, info) {
    this.detachRec(v);
    if (info && MSE) {
      const p = new RecPlayer(v, s.path, info, base, this.transcode, (why) => {
        if (v === this.vids[this.idx] && v._rec === p && !this.frameMode && this.mode === "single") this.videoFailed(v, why);
      }, { width: this.lowW || 1280, onSlow: (ratio) => {
        if (v === this.vids[this.idx] && v._rec === p && !this.frameMode && this.mode === "single") this.slowLink(ratio);
      } });
      if (!p.unsupported) { v._rec = p; return; }
    }
    v.src = this.transcode ? `api/h264?path=${encodeURIComponent(s.path)}&ss=${base.toFixed(2)}&w=${this.lowW || 1280}`
                           : `api/clip?path=${encodeURIComponent(s.path)}&ss=${base.toFixed(3)}`;
  },
  /* the connection can't keep up: re-encode this camera to a smaller H.264 picture for the rest of this opening
     (1280 px, then 640 px) and go on from where playback is */
  slowLink(ratio) {
    const next = !this.transcode ? 1280 : (this.lowW || 1280) > 640 ? 640 : null;
    if (!next) return;
    this.transcode = true; this.lowW = next;
    $("#v-badge").title = `langsom forbindelse (${ratio.toFixed(1)}× realtid) – viser ${next} px H.264`;
    const at = this.t, s = this.segAt(at) || this.seg;
    if (s) this.loadSeg(s, Math.max(0, at - s.start), this.playing);
  },
  detachRec(v) { if (v._rec) { v._rec.close(); v._rec = null; } },
  async loadSeg(s, offset, play) {
    $("#v-msg").classList.add("hidden");
    const v = this.vids[this.idx], o = this.vids[1 - this.idx];
    if (this.preloaded && this.preloaded.seg === s && offset < 1 && !(o._rec && o._rec.failed)) {
      this.segBase = 0;
      o.playbackRate = this.rate;
      o.classList.remove("hidden"); v.classList.add("hidden"); v.pause();
      this.idx = 1 - this.idx; this.preloaded = null;
      if (play) o.play().catch(() => {});
      this.seg = s; this.t = s.start;
      this.draw(); this.updateTime(); this.highlight();
      return;
    }
    if (this.preloaded) { this.detachRec(o); o.removeAttribute("src"); }
    this.preloaded = null;
    const gen = ++this.gen;
    this.seg = s; this.t = s.start + offset;
    this.loading = true;
    this.draw(); this.updateTime(); this.highlight();
    let base = 0, info = null;
    try { info = await this.recInfo(s.path); } catch (e) { info = null; }
    if (gen !== this.gen) return;
    if (this.transcode) base = offset;
    else if (info && info.keys && info.keys.length) base = info.keys.filter((k) => k <= offset + 0.001).pop() || 0;
    else if (offset > 0.5) {
      try { base = (await api("api/keyframe", { path: s.path, t: offset.toFixed(2) })).t || 0; } catch (e) { base = 0; }
    }
    if (gen !== this.gen) return;
    this.segBase = base;
    v.classList.remove("hidden");
    this.attachRec(v, s, base, info);
    v.playbackRate = this.rate;
    const slow = setTimeout(() => { if (gen === this.gen && !v.videoWidth) { $("#v-msg").textContent = "Henter video …"; $("#v-msg").classList.remove("hidden"); } }, 1500);
    const guard = setTimeout(() => { if (gen === this.gen && !v.videoWidth && !this.frameMode) this.useFrames("videoen kom ikke inden 25 s"); }, 25000);
    const onData = () => {
      v.removeEventListener("loadeddata", onData); clearTimeout(guard); clearTimeout(slow);
      if (gen !== this.gen) return;
      $("#v-msg").classList.add("hidden");
      const skip = this.transcode ? 0 : Math.max(0, offset - base);
      if (skip > 0.05) v.currentTime = skip;
      v.playbackRate = this.rate; this.loading = false; $("#v-frame").classList.add("hidden");
      if (play) v.play().catch(() => {});
      this.watchDecode(v, gen);
    };
    v.addEventListener("loadeddata", onData);
  },
  /* Some browsers say they can play H.265 but decode a large camera picture far too slowly (a picture every
     second or two). Measure the pictures actually shown; if far below the camera's rate, switch this camera
     to the NVR's H.264 version for the rest of the visit. */
  watchDecode(v, gen) {
    if (this.transcode || !v.getVideoPlaybackQuality) return;
    let lastFrames = v.getVideoPlaybackQuality().totalVideoFrames - v.getVideoPlaybackQuality().droppedVideoFrames, lastT = v.currentTime, slowFor = 0, stuckFor = 0;
    const iv = setInterval(() => {
      if (gen !== this.gen || this.mode !== "single" || this.live) { clearInterval(iv); return; }
      const shown = () => { const q = v.getVideoPlaybackQuality(); return q.totalVideoFrames - q.droppedVideoFrames; };
      if (v.paused || hidden()) { lastFrames = shown(); lastT = v.currentTime; return; }
      const f = shown(), dt = v.currentTime - lastT;
      const fps = f - lastFrames;
      lastFrames = f; lastT = v.currentTime;
      // time not moving although playing and the data is there (waiting for the network is not a decoding problem)
      const b = v.buffered, ahead = b.length ? b.end(b.length - 1) - v.currentTime : 0;
      stuckFor = dt < 0.2 && ahead > 1 ? stuckFor + 1 : 0;
      if (dt < 0.2 && ahead <= 1) { lastFrames = f; return; }
      slowFor = fps < 4 * Math.min(1, this.rate || 1) ? slowFor + 1 : 0;   // fewer than 4 pictures per second shown
      if (slowFor >= 3 || stuckFor >= 6) {
        clearInterval(iv);
        (this.slowDecode = this.slowDecode || new Set()).add(this.cam);
        this.transcode = true;
        const at = this.cur();
        $("#v-badge").title = "browseren afspillede H.265 for langsomt – skiftet til H.264";
        this.loadSeg(this.segAt(at) || this.seg, Math.max(0, at - (this.segAt(at) || this.seg).start), true);
      }
    }, 1000);
  },
  /* a recording that won't play: if the file is gone (minute without event, deleted), skip to the next
     recording; only a real decoding problem falls back to pictures */
  async videoFailed(v, why) {
    const seg = this.seg; if (!seg) return;
    const gen = this.gen;
    let gone = false;
    try { gone = (await fetch("rec/" + seg.path, { method: "HEAD" })).status === 404; } catch (e) {}
    if (gen !== this.gen) return;
    if (gone) {
      await this.reload();
      const n = this.segAfter(seg.start + 1);
      if (n) this.loadSeg(n, 0, this.playing);
      else this.goLive();
      return;
    }
    // the connection broke (typical over Nabu Casa): go on from where it stopped; only if it keeps
    // failing (3 times within 30 s) fall back to pictures
    const ms = Date.now();
    this.fails = (this.fails || []).filter((x) => ms - x < 30000);
    this.fails.push(ms);
    if (this.fails.length < 3) {
      const at = this.t, s = this.segAt(at) || seg;
      $("#v-badge").title = "forbindelsen blev afbrudt – fortsætter" + (why ? ` (${why})` : "");
      this.loadSeg(s, Math.max(0, at - s.start), this.playing);
    } else this.useFrames("videoen blev ved med at falde ud" + (why ? `: ${why}` : (v.error ? `: ${v.error.message}` : "")));
  },
  onVideoTime() {
    const v = this.vids[this.idx];
    if (!this.seg || this.live || this.frameMode) return;
    this.t = this.seg.start + (this.segBase || 0) + v.currentTime;
    this.updateTime(); this.draw(); this.highlight();
    const len = this.seg.end - this.seg.start - (this.segBase || 0);     // streamed clips have no known duration
    if (len - v.currentTime < 8 && !this.preloaded) {
      const n = this.segAfter(this.seg.end - 1);
      if (n && n !== this.seg) {
        const o = this.vids[1 - this.idx], pre = this.preloaded = { seg: n };
        o.preload = "auto";
        this.recInfo(n.path).catch(() => null).then((info) => { if (this.preloaded === pre) this.attachRec(o, n, 0, info); });
      }
    }
  },
  async nextSegment() {
    if (!this.seg) return;
    let n = this.segs.find((s) => s.start > this.seg.start) || null;
    if (!n) { await this.reload(); n = this.segs.find((s) => s.start > this.seg.start) || null; }
    if (n) this.loadSeg(n, 0, true);
    else this.goLive();
  },

  /* ---- time ---- */
  tick(dt) {
    if (!this.active || hidden()) return;
    const videoDriven = this.mode === "single" && !this.frameMode && !this.live;
    if (!this.live && this.playing && !videoDriven && !this.loading && !this.dragging) {
      this.t += dt * this.rate;
      if (this.t >= now() - 3) { this.goLive(); return; }
      if (this.mode === "single") this.seg = this.segAt(this.t);
    }
    if (this.live || (this.playing && !videoDriven)) this.draw();
  },
  seek(t, autoplay) {
    if (t >= now() - 3) { this.goLive(); return; }
    const wasLive = this.live;
    this.live = false; this.t = t;
    if (autoplay) this.setPlaying(true);
    this.updateBadges(); this.highlight(); this.ensureData();
    if (this.mode === "wall") { this.loading = true; if (wasLive) this.renderWall(); this.draw(); this.updateTime(); return; }
    // single camera
    if (wasLive) { $("#v-live").innerHTML = ""; this.gen++; }
    if (this.frameMode) { this.seg = this.segAt(t); this.draw(); this.updateTime(); if (wasLive) this.frameLoop(this.gen); return; }
    let s = this.segAt(t);
    if (!s) { s = this.segAfter(t); if (s) t = s.start; }
    if (!s) { this.vids.forEach((v) => v.classList.add("hidden")); $("#v-msg").textContent = "Ingen optagelse her"; $("#v-msg").classList.remove("hidden"); this.seg = null; this.draw(); this.updateTime(); return; }
    this.loadSeg(s, t - s.start, this.playing);
  },
  goLive() {
    const was = this.live;
    this.live = true; this.livePaused = false; this.playing = false; this.setPlaying(false);
    this.updateBadges(); this.ensureData();
    if (!was || this.mode === "single") { if (this.mode === "wall") this.renderWall(); else this.renderSingle(); }
    this.draw(); this.updateTime();
  },
  toggle() {
    if (this.live && this.mode === "single") {               // enlarged live: ⏸ freezes the picture, ▶ goes back to live
      const lv = $("#v-live video");
      if (this.livePaused) { this.livePaused = false; this.renderSingle(); }
      else { this.livePaused = true; if (lv) lv.pause(); }
      this.setPlaying(this.playing);
      return;
    }
    if (this.live) { this.seek(now() - 60, true); return; }   // wall: from live play the last minute
    const videoDriven = this.mode === "single" && !this.frameMode;
    if (videoDriven && this.seg) { const v = this.vids[this.idx]; if (v.paused) v.play().catch(() => {}); else v.pause(); }
    else this.setPlaying(!this.playing);
  },
  setPlaying(p) { this.playing = p; this.updateBadges(); },
  /* ⏸ while something moves (playback, or live in the enlarged view), ▶ while still */
  updatePlayBtn() {
    const moving = this.live ? (this.mode === "single" && !this.livePaused) : this.playing;
    $("#v-play").textContent = moving ? "⏸" : "▶";
    $("#v-play").title = moving ? "Pause (mellemrum)" : "Afspil (mellemrum)";
  },
  /* the nearest event after (dir > 0) or before (dir < 0) time t – also outside the loaded window/timeline */
  async eventFrom(t, dir) {
    const cam = this.mode === "single" ? this.cam : this.sel;
    const mine = (e) => !cam || e.camera === cam;
    let target = dir > 0 ? this.events.find((e) => mine(e) && e.start > t + 4)
      : [...this.events].reverse().find((e) => mine(e) && e.start < t - 4);
    if (!target) {
      // nothing in the loaded window: ask the server for the nearest event further away
      const q = dir > 0 ? { start: t + 4, end: now(), limit: 2000 } : { start: t - 60 * 86400, end: t - 4, limit: 1 };
      if (cam) q.camera = cam;
      const evs = (await api("api/events", q).catch(() => [])).filter((e) => dir > 0 ? e.start > t + 4 : e.start < t - 4);
      target = dir > 0 ? evs[evs.length - 1] : evs[0];      // the API lists newest first
    }
    return target || null;
  },
  async jumpEvent(dir) {
    const target = await this.eventFrom(this.cur(), dir);
    if (target) await this.goEvent(target);
  },
  /* go to an event; outside the loaded window the recordings there are loaded first */
  async goEvent(ev) {
    const t = ev.start - 3;
    if (t < this.loaded[0] || t > this.loaded[1]) { this.live = false; this.t = t; this.draw(); await this.reload(); }
    this.seek(t, true);
  },
  /* end of a drag/swipe on the timeline. Let go where nothing is recorded, clearly away from where you started:
     go on to the previous/next event in the direction you dragged – also when it is outside the timeline's view
     (before: the player went to the next recording after that point, i.e. back to the event you came from). */
  async dragEnd(t0, t) {
    const far = Math.abs(t - t0) > Math.max(30, this.span * 0.02);
    if (this.mode !== "single" || this.live || this.frameMode || !far || this.segAt(t)) { this.seek(t); return; }
    const dir = t < t0 ? -1 : 1;
    // the event that covers the drop point counts as "there"
    const at = this.events.find((e) => e.camera === this.cam && t >= e.start - 5 && t <= (e.end || e.start) + 5);
    if (at && this.segAfter(at.start - 3)) { this.seek(Math.max(t, at.start - 3)); return; }
    const target = dir < 0 ? await this.eventFrom(t + 5, -1) : await this.eventFrom(t - 5, 1);
    if (target) { await this.goEvent(target); return; }
    this.seek(t);
  },
  updateBadges() {
    if (!this.live) this.livePaused = false;
    this.updatePlayBtn();
    $("#v-golive").classList.toggle("on", this.live);
    const b = $("#v-badge");
    b.className = "v-badge" + (this.live ? " live" : "");
    b.textContent = this.live ? (this.livePaused ? "❚❚ LIVE (pause)" : "● LIVE") : (this.playing ? "▶ OPTAGELSE" : "❚❚ OPTAGELSE");
  },
  updateTime() { this.draw(); },

  /* ---- data + timeline ---- */
  /* the data window follows the playhead: at least ±12 h, more when zoomed out */
  ensureData() {
    const c = this.cur(), half = Math.max(this.span / 2, 12 * 3600);
    if (c - this.span / 2 < this.loaded[0] || c + this.span / 2 > this.loaded[1] || c - 6 * 3600 < this.loaded[0]) this.reload();
  },
  async reload() {
    const c = this.cur(), half = Math.max(this.span / 2, 12 * 3600) + 2 * 3600;
    const a = c - half, b = c + half;
    const cam = this.mode === "single" ? this.cam : this.sel;
    const seq = (this._seq = (this._seq || 0) + 1);
    let segs = [], cover = [], events;
    if (cam) {
      [segs, events] = await Promise.all([
        api("api/segments", { camera: cam, start: a, end: b }),
        api("api/events", { camera: cam, start: a, end: b, limit: 3000 })]);
    } else {
      [cover, events] = await Promise.all([
        api("api/coverage", { start: a, end: b }),
        api("api/events", { start: a, end: b, limit: 3000 })]);
    }
    if (seq !== this._seq) return;                     // a newer reload won
    this.segs = segs; this.cover = cover; this.loaded = [a, b];
    this.events = events.sort((x, y) => x.start - y.start);
    for (const e of this.events) if (this.myVerdicts && e.id in this.myVerdicts) e.verdict = this.myVerdicts[e.id];
    this.renderEvents(); this.draw(); this.verdictUpdate();
  },
  renderEvents() {
    const list = $("#v-evlist");
    if (!list) { this.updateTitle(); return; }          // the event list now lives only on the Events page
    list.innerHTML = "";
    $("#v-evcount").textContent = `(${this.events.length})`;
    let lastDay = null;
    for (const ev of [...this.events].reverse()) {
      const day = new Date(ev.start * 1000).toDateString();
      if (day !== lastDay) { list.append(el("div", { class: "muted evday" }, fmtDate(ev.start))); lastDay = day; }
      const img = ev.snapshot ? el("img", { src: "rec/" + ev.snapshot, loading: "lazy" }) : el("div", { class: "noimg" });
      const row = el("div", { class: "evrow", onclick: () => this.seek(ev.start - 3, true) }, img,
        el("div", {}, el("div", {}, el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label)),
          el("div", {}, (this.mode === "wall" && !this.sel ? camName(ev.camera) + " · " : "") + fmtTime(ev.start)),
          el("div", { class: "muted" }, ev.end ? fmtDur(ev.end - ev.start) : "igangværende")));
      row.dataset.start = ev.start;
      list.append(row);
    }
    this.updateTitle();
  },
  // 👍/👎 on the picture while an event of this camera is playing (tap the chosen one again to clear it)
  /* 👍/👎 for the event(s) at the current time. Several events can overlap (e.g. the PIR's "bevægelse" and the
     AI detector's "AI køretøj"): each gets its own row, the event that was opened (from a card or a link) first.
     A tap shows at once; the save happens in the background, and a reload in flight cannot undo it. */
  verdictUpdate() {
    const box = $("#v-verdict");
    if (!box) return;
    if (SIMPLE || this.mode !== "single") { box.classList.add("hidden"); box.dataset.sig = ""; return; }   // Enkel: no 👍/👎
    const t = this.cur();
    const end = (e) => (e.end || Math.max(e.start, now())) + 10;
    let evs = this.events.filter((e) => e.camera === this.cam && t >= e.start - 5 && t <= end(e));
    evs.sort((a, b) => (b.id === this.focusEv) - (a.id === this.focusEv) || a.start - b.start);
    evs = evs.slice(0, 3);
    const mine = this.myVerdicts || (this.myVerdicts = {});
    const verdict = (e) => (e.id in mine ? mine[e.id] : e.verdict) || "";
    if (!evs.length) { box.classList.add("hidden"); box.dataset.sig = ""; return; }
    const sig = evs.map((e) => e.id + ":" + verdict(e)).join(",");
    box.classList.remove("hidden");
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.dataset.ev = evs[0].id;
    box.innerHTML = "";
    for (const ev of evs) {
      const mk = (v, txt, tip) => el("button", { class: "vbtn" + (verdict(ev) === v ? " on" : ""), title: tip,
        onclick: (e) => {
          e.stopPropagation();
          const nv = verdict(ev) === v ? null : v;
          mine[ev.id] = nv; ev.verdict = nv;              // shown at once
          this.verdictUpdate();
          post(`api/events/${ev.id}/verdict`, { verdict: nv })
            .then((r) => { if (mine[ev.id] === nv) { ev.verdict = r.verdict; } })
            .catch((err) => { delete mine[ev.id]; this.verdictUpdate(); alert("Kunne ikke gemme: " + err.message); });
        } }, txt);
      box.append(el("div", { class: "vrow", "data-ev": ev.id },
        el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label),
        mk("ok", "👍", "Rigtig detektion"), mk("fail", "👎", "Forkert detektion")));
    }
  },
  highlight() {
    this.verdictUpdate();
    const t = this.cur();
    if (!$("#v-evlist")) return;
    for (const r of $("#v-evlist").querySelectorAll(".evrow")) {
      const ev = this.events.find((e) => e.start == r.dataset.start);
      r.classList.toggle("current", !this.live && !!ev && t >= ev.start - 5 && t <= (ev.end || ev.start) + 5);
    }
  },
  /* The page no longer turns itself (Thomas 29/12: show the enlarged camera upright, and let the phone switch to
     landscape when it is turned). body.rot is kept off; the landscape layout follows the phone's own orientation. */
  updateRot() {
    const on = false;
    if (on !== document.body.classList.contains("rot")) {
      document.body.classList.toggle("rot", on);
      setTimeout(() => this.resize(), 50);
    }
    this.fitDock();
  },
  rotated() { return document.body.classList.contains("rot"); },
  /* opening a camera from the wall goes straight to full screen (must run inside the click) */
  enterFull() {
    if (!document.fullscreenEnabled || document.fullscreenElement) return;
    // simple mode on phones: no full screen – it can't be kept in portrait, and in the HA app it shows the picture cropped
    if (SIMPLE && matchMedia("(pointer: coarse)").matches) return;
    // phone held upright: open exactly as from the events page (full screen would crop the picture to the screen height)
    if (matchMedia("(pointer: coarse)").matches && innerHeight > innerWidth) return;
    this._fsFromWall = true;
    $("#view-video").requestFullscreen()
      .catch(() => { this._fsFromWall = false; });   // phones: no orientation lock – turning the phone turns the view   // e.g. not allowed in an app: normal enlarged view
  },
  /* full screen: if the picture leaves room for the controls + timeline below it, they stay there;
     only when the picture fills the whole screen do they float on it and hide after a while */
  fitDock() {
    const on = !!document.fullscreenElement && !this.rotated();
    let over = false;
    if (on) {
      const k = (this.camera() || {}).check || {};
      const v = this.vids && this.vids[this.idx];
      const w = (v && v.videoWidth) || k.width || 16, hh = (v && v.videoHeight) || k.height || 9;
      const picH = Math.min(innerHeight, innerWidth * hh / w);
      over = innerHeight - picH < $(".v-dock").offsetHeight;
    }
    document.body.classList.toggle("fs-over", over);
    if (!over) document.body.classList.remove("fs-idle");
    if (this._wake) this._wake();
  },
  fullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else $("#view-video").requestFullscreen().catch(() => {});
  },
  setSpan(span) {
    this.span = Math.max(120, Math.min(45 * 86400, span));
    this.ensureData(); this.draw();
  },
  resize() {
    const cv = $("#timeline");
    cv.width = (cv.clientWidth || 800) * devicePixelRatio; cv.height = (cv.clientHeight || 58) * devicePixelRatio;
    this.draw();
  },
  xToTime(x) { return this.cur() - this.span / 2 + (x / $("#timeline").clientWidth) * this.span; },
  draw() {
    const cv = $("#timeline"); if (!cv.clientWidth) return;
    if (cv.width !== Math.round(cv.clientWidth * devicePixelRatio) || cv.height !== Math.round(cv.clientHeight * devicePixelRatio)) {
      cv.width = Math.round(cv.clientWidth * devicePixelRatio); cv.height = Math.round(cv.clientHeight * devicePixelRatio);
    }
    const ctx = cv.getContext("2d"), W = cv.clientWidth, H = cv.clientHeight, r = devicePixelRatio;
    ctx.setTransform(r, 0, 0, r, 0, 0); ctx.clearRect(0, 0, W, H);
    const c = this.cur(), span = this.span, a = c - span / 2, b = c + span / 2, X = (t) => ((t - a) / span) * W;
    const barTop = 5, barH = Math.max(14, H - 22), labelY = H - 3, n = now();
    ctx.font = "11px system-ui";
    // future (nothing recorded yet)
    if (n < b) { ctx.fillStyle = "rgba(255,255,255,.04)"; ctx.fillRect(X(n), barTop, W - X(n), barH); }
    // recorded periods (grey) with events on top in the same row
    ctx.fillStyle = cssVar("var(--rec)");
    const rec = (this.mode === "single" || this.sel) ? this.segs.map((s) => [s.start, s.end]) : this.cover;
    for (const [s, e] of rec) { if (e < a || s > b) continue; ctx.fillRect(X(s), barTop, Math.max(1, X(e) - X(s) + 0.5), barH); }
    // long events (e.g. camera AI stuck on "motion" in fog for hours) are drawn as a thin, faint strip at the
    // bottom so they don't cover the short ones; the short ones are drawn last, full height, on top
    const LONG = 600;
    const evs = this.events.map((ev) => [ev, (ev.end || n) - ev.start]).sort((x, y) => y[1] - x[1]);
    for (const [ev, dur] of evs) {
      const e = ev.end || n; if (e < a || ev.start > b) continue;
      ctx.fillStyle = cssVar(labelColor(ev.label));
      if (dur > LONG) {
        ctx.globalAlpha = 0.45; ctx.fillRect(X(ev.start), barTop + barH - 6, Math.max(3, X(e) - X(ev.start)), 4); ctx.globalAlpha = 1;
      } else ctx.fillRect(X(ev.start), barTop + 3, Math.max(3, X(e) - X(ev.start)), barH - 6);
    }
    // ticks + labels on round local times; the step follows the zoom level
    const STEPS = [60, 300, 600, 900, 1800, 3600, 10800, 21600, 43200, 86400, 7 * 86400, 14 * 86400, 30 * 86400];
    const pxPer = (st) => (st / span) * W;
    const labStep = STEPS.find((st) => pxPer(st) >= (st >= 86400 ? 38 : 36)) || STEPS[STEPS.length - 1];   // as many as fit
    const minStep = [...STEPS].reverse().find((st) => st < labStep && labStep % st === 0 && pxPer(st) >= 8) || labStep;
    const ticks = (st) => {           // local-time aligned tick times in [a, b]
      const out = [];
      if (st < 86400) {
        const d = new Date(a * 1000); d.setHours(0, 0, 0, 0);
        for (let t = d.getTime() / 1000; t <= b; ) {      // walk local days so DST is handled
          const day = new Date(t * 1000), next = new Date(day); next.setDate(next.getDate() + 1);
          for (let s = 0; t + s < next.getTime() / 1000; s += st) if (t + s >= a && t + s <= b) out.push(t + s);
          t = next.getTime() / 1000;
        }
      } else {
        const d = new Date(a * 1000); d.setHours(0, 0, 0, 0);
        const days = st / 86400;
        for (;;) {
          const t = d.getTime() / 1000; if (t > b) break;
          const dayNo = Math.round((t - d.getTimezoneOffset() * -60) / 86400);
          if (t >= a && dayNo % days === 0) out.push(t);
          d.setDate(d.getDate() + 1);
        }
      }
      return out;
    };
    const shortDate = (t) => { const d = new Date(t * 1000); return `${d.getDate()}/${d.getMonth() + 1}`; };
    ctx.strokeStyle = cssVar("var(--line)");
    for (const t of ticks(minStep)) {
      const x = Math.round(X(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, barTop + barH); ctx.lineTo(x, barTop + barH + 3); ctx.stroke();
    }
    // the playhead time sits in the label row (date + time), so tick labels keep clear of it
    const px = Math.round(W / 2);
    const headText = `${shortDate(c)}  ${fmtTime(c)}` + (this.hover != null && !this.dragging ? `   → ${fmtTime(this.hover)}` : "");
    ctx.font = "bold 12px system-ui";
    const headW = ctx.measureText(headText).width + 16;
    ctx.font = "11px system-ui"; ctx.textAlign = "center";
    let firstLabel = true;
    for (const t of ticks(labStep)) {
      const x = Math.round(X(t)) + 0.5, d = new Date(t * 1000);
      const midnight = d.getHours() === 0 && d.getMinutes() === 0;
      // the date is under the playhead, so time views show only times (also at midnight); day views show dates
      // (at 12-hour steps "00:00" says nothing, so midnight shows the date there)
      const text = labStep >= 86400 || (labStep >= 43200 && midnight) ? shortDate(t) : `${pad(d.getHours())}:${pad(d.getMinutes())}`;
      const w = ctx.measureText(text).width;
      if (Math.abs(x - px) < headW / 2 + w / 2 + 4 || x - w / 2 < 0 || x + w / 2 > W) continue;
      firstLabel = false;
      ctx.beginPath(); ctx.moveTo(x, barTop + barH); ctx.lineTo(x, barTop + barH + 6); ctx.stroke();
      ctx.fillStyle = (midnight && labStep < 86400) ? "#cbd5e1" : cssVar("var(--muted)");   // midnight a little brighter
      ctx.fillText(text, x, labelY);
    }
    // hover
    if (this.hover != null && !this.dragging) {
      const hx = X(this.hover);
      ctx.fillStyle = "#ffffff66"; ctx.fillRect(hx, barTop, 1, barH);
    }
    // playhead in the middle (red when live); its date + time in the label row
    const headCol = this.live ? "#ef4444" : cssVar("var(--accent)");
    ctx.fillStyle = headCol;
    ctx.fillRect(px - 1, barTop - 2, 2, barH + 4);
    ctx.beginPath(); ctx.moveTo(px - 5, barTop - 4); ctx.lineTo(px + 5, barTop - 4); ctx.lineTo(px, barTop + 2); ctx.fill();
    ctx.font = "bold 12px system-ui"; ctx.fillStyle = this.live ? "#fca5a5" : "#e2e8f0";
    ctx.fillText(headText, px, labelY);
    ctx.textAlign = "start";
  },
};

/* ---------------- events ---------------- */
/* the detector's opinion (verify.py): only a mark, nothing is left out */
const aiHit = (ev) => ev.ai === "person" || ev.ai === "dyr";
function aiText(ev) {
  if (!ev.ai) return "";
  if (aiHit(ev)) return `🤖 ${ev.ai} ${Math.round((ev.ai_info || {}).score * 100)} %`;
  return { ingen: "🤖 ingen person/dyr", sprunget: "🤖 ikke nået", fejl: "🤖 fejl" }[ev.ai] || "";
}
const Events = {
  back: null,          // {y, id}: where the list was when an event was opened, restored on return
  openDays: null,      // days the user has opened/closed (key -> bool); today is open unless closed
  DAYS: 31,            // the list shows the stored days (recordings are kept 30 days)
  init() {
    for (const c of CAMERAS) $("#ev-camera").append(el("option", { value: c.id }, c.name));
    for (const id of ["#ev-camera", "#ev-label", "#ev-ai"]) if ($(id)) $(id).onchange = () => this.load();
    $("#ev-refresh").onclick = () => this.load();
    this.openDays = {};
  },
  dayKey(t) { const d = new Date(t * 1000); return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`; },
  dayTitle(t) {
    const k = this.dayKey(t), today = this.dayKey(now()), yday = this.dayKey(now() - 86400);
    const d = new Date(t * 1000);
    const name = d.toLocaleDateString("da-DK", { weekday: "long", day: "numeric", month: "numeric" });
    return k === today ? "I dag" : k === yday ? "I går – " + name : name.charAt(0).toUpperCase() + name.slice(1);
  },
  isOpen(key) { return key in this.openDays ? this.openDays[key] : key === this.dayKey(now()); },
  async load() {
    const t1 = now();
    const params = { start: t1 - this.DAYS * 86400, end: t1, limit: 5000 };
    if ($("#ev-camera").value) params.camera = $("#ev-camera").value;
    let evs = await api("api/events", params);
    const labels = [...new Set(evs.map((e) => e.label))].sort();
    const ls = $("#ev-label"), keep = ls.value;
    ls.innerHTML = ""; ls.append(el("option", { value: "" }, "Alle typer"));
    for (const l of labels) ls.append(el("option", { value: l }, l));
    ls.value = labels.includes(keep) ? keep : "";
    if (ls.value) evs = evs.filter((e) => e.label === ls.value);
    const looked = evs.filter((e) => aiHit(e) || e.ai === "ingen"), hits = looked.filter(aiHit).length;
    $("#ev-ai").classList.toggle("hidden", !evs.some((e) => e.ai));
    $("#ev-ai-sum").textContent = looked.length ? `🤖 Modellen fandt person eller dyr i ${hits} af ${looked.length} vurderede hændelser og ville have sorteret ${looked.length - hits} fra.` : "";
    const af = $("#ev-ai").classList.contains("hidden") ? "" : $("#ev-ai").value;
    if (af) evs = evs.filter((e) => af === "hit" ? aiHit(e) : af === "ingen" ? e.ai === "ingen" : !aiHit(e) && e.ai !== "ingen");
    // a filter in use is shown on the (closed) Filtre line
    const on = [$("#ev-camera").value && camName($("#ev-camera").value), ls.value, af && $("#ev-ai").selectedOptions[0].textContent].filter(Boolean);
    $("#ev-filters summary").textContent = "Filtre" + (on.length ? ": " + on.join(", ") : "");
    const grid = $("#ev-grid"); grid.innerHTML = "";
    if (!evs.length) { grid.append(el("div", { class: "muted" }, "Ingen hændelser.")); this.back = null; return; }
    // one closed section per day with events (newest first); today is open. Cards are made when a day is opened.
    const days = [];
    for (const ev of evs) {
      const k = this.dayKey(ev.start);
      if (!days.length || days[days.length - 1].key !== k) days.push({ key: k, t: ev.start, evs: [] });
      days[days.length - 1].evs.push(ev);
    }
    if (this.back) { const bk = days.find((d) => d.evs.some((e) => e.id === this.back.id)); if (bk) this.openDays[bk.key] = true; }
    for (const day of days) {
      const body = el("div", { class: "ev-grid" });
      const sec = el("details", { class: "evday", "data-day": day.key },
        el("summary", {}, el("span", {}, this.dayTitle(day.t)), el("span", { class: "muted" }, ` ${day.evs.length} ${day.evs.length === 1 ? "hændelse" : "hændelser"}`)), body);
      const fill = () => { if (!body.childElementCount) for (const ev of day.evs) body.append(this.card(ev)); };
      if (this.isOpen(day.key)) { sec.open = true; fill(); }
      sec.addEventListener("toggle", () => { this.openDays[day.key] = sec.open; if (sec.open) fill(); });
      grid.append(sec);
    }
    this.restoreScroll();
  },
  card(ev) {
    const img = ev.snapshot ? el("img", { src: "rec/" + ev.snapshot, loading: "lazy" }) : el("div", { class: "noimg" });
    if (aiHit(ev) && ev.snapshot) img.src += "?ai";       // the picture was replaced by the one with the find
    return el("div", { class: "evcard" + (ev.verdict ? " v-" + ev.verdict : ""), "data-ev": ev.id,
      onclick: () => { this.back = { y: scrollY, id: ev.id }; Video.focusEv = ev.id; Video.openAt(ev.camera, ev.start - 3); } }, img,
      el("div", { class: "meta" }, el("strong", {}, camName(ev.camera)),
        el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label)),
      el("div", { class: "meta muted" }, el("span", {}, fmtTime(ev.start)),
        el("span", {}, (SIMPLE ? "" : ev.verdict === "ok" ? "👍 " : ev.verdict === "fail" ? "👎 " : "") + (ev.end ? fmtDur(ev.end - ev.start) : "igangværende"))),
      ev.ai ? el("div", { class: "meta ai-" + (aiHit(ev) ? "hit" : "no"), title: (ev.ai_info || {}).error || "" }, aiText(ev)) : "",
      SIMPLE ? "" : this.verdictButtons(ev));
  },
  /* 👍/👎 on the card itself (tap the chosen one again to clear it) */
  verdictButtons(ev) {
    const box = el("div", { class: "meta v-verdict-card" });
    const draw = () => {
      box.innerHTML = "";
      for (const [v, txt, tip] of [["ok", "👍", "Rigtig detektion"], ["fail", "👎", "Forkert detektion"]])
        box.append(el("button", { class: "vbtn" + (ev.verdict === v ? " on" : ""), title: tip, onclick: async (e) => {
          e.stopPropagation();
          const old = ev.verdict, nv = ev.verdict === v ? null : v;
          const mark = () => {
            const card = box.closest(".evcard");
            if (card) { card.classList.remove("v-ok", "v-fail"); if (ev.verdict) card.classList.add("v-" + ev.verdict); }
            draw();
          };
          ev.verdict = nv; mark();                          // shown at once, saved in the background
          try { await post(`api/events/${ev.id}/verdict`, { verdict: nv }); }
          catch (err) { ev.verdict = old; mark(); alert("Kunne ikke gemme: " + err.message); }
        } }, txt));
    };
    draw();
    return box;
  },
  /* back from an enlarged event: the list is where it was (the same card in view) */
  restoreScroll() {
    const b = this.back; this.back = null;
    if (!b) return;
    const card = $(`#ev-grid .evcard[data-ev="${b.id}"]`);
    scrollTo(0, b.y);
    requestAnimationFrame(() => {
      scrollTo(0, b.y);
      if (card) {
        const r = card.getBoundingClientRect();
        if (r.bottom < 0 || r.top > innerHeight) card.scrollIntoView({ block: "center" });
      }
    });
  },
};

/* ---------------- cameras (configuration) ---------------- */
const post = async (path, body, method = "POST") => {
  const r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
};
const F = ["name", "host", "type", "username", "password", "record", "rtsp_port", "onvif_port", "url", "sub_url", "events"];
const OWN_EVENTS = ["milesight", "foscam"];      // camera types whose own detection is used by default
const Cams = {
  lastTest: {}, timer: null,
  list: [], editing: null, defUser: "", baseline: "", busyState: null, session: 0,
  init() {
    $("#cam-add").onclick = () => this.edit(null);
    $("#f-cancel").onclick = () => this.close();
    $("#f-test").onclick = () => this.test();
    $("#f-save").onclick = () => this.save();
    $("#f-delete").onclick = () => this.remove();
    $("#f-type").addEventListener("change", () => { if (!this.editing) $("#f-camera_ai").checked = OWN_EVENTS.includes($("#f-type").value); });
    for (const id of [...F.map((f) => "#f-" + f), "#f-audio", "#f-enabled", "#f-camera_ai", "#f-plates"]) {
      $(id).addEventListener("input", () => this.refresh());
      $(id).addEventListener("change", () => this.refresh());
    }
  },
  async load() {
    const [cfg, live] = await Promise.all([api("api/config/cameras"), api("api/cameras")]);
    this.list = cfg.cameras; this.defUser = cfg.default_username || "admin";
    CAMERAS = live;
    const box = $("#cam-list"); box.innerHTML = "";
    if (!this.list.length) box.append(el("div", { class: "muted" }, "Ingen kameraer endnu – tryk \"Tilføj kamera\"."));
    for (const c of this.list) {
      const st = live.find((x) => x.id === c.id);
      const lt = this.lastTest[c.id];
      const k = (st && st.check) || (lt && lt.res);
      const state = c.enabled === false ? el("span", { class: "muted" }, "slået fra")
        : !c.has_password && !cfg.has_default_password ? el("span", { class: "bad" }, "⚠ mangler kodeord")
        : !k ? el("span", { class: "muted" }, "tester…")
        : k.ok ? el("span", { class: "ok" }, `✅ ${k.codec.toUpperCase()} ${k.width}×${k.height}`)
        : el("span", { class: "bad" }, "❌ " + k.error);
      const thumb = el("div", { class: "thumb" });
      if (k && k.ok && c.enabled !== false) {
        const img = el("img", { alt: c.name || c.host });
        // show the picture from the test right away, then live frames from go2rtc
        if (lt && lt.res.image) img.src = lt.res.image;
        img.dataset.live = `go2rtc/api/frame.jpeg?src=${encodeURIComponent(st ? st.live : c.id)}`;
        if (!img.src) img.src = img.dataset.live + "&t=" + Date.now();
        thumb.append(img);
      } else thumb.append(c.host || "");
      const card = el("div", { class: "camcard" + (this.editing && this.editing.id === c.id ? " selected" : ""), onclick: () => this.edit(c) }, thumb,
        el("div", { class: "meta" }, el("strong", {}, c.name || c.host || c.url),
          el("div", { class: "sub" }, [c.name ? c.host : "", c.type || "RTSP", { continuous: "optager hele tiden", events: "optager ved hændelser", off: "optager ikke" }[c.record || "continuous"]].filter(Boolean).join(" · ")),
          el("div", {}, state),
          st && st.stream && st.stream.advice && st.stream.advice.length ? el("div", { class: "sub bad" }, "⚠ " + st.stream.advice.join("; ")) : "",
          el("div", { class: "sub rec", html: Status.recHtml(st) })));
      card.dataset.id = c.id;
      box.append(card);
    }
    this.startRefresh();
    Status.summary();
  },
  startRefresh() {
    clearInterval(this.timer);
    this.timer = setInterval(() => {
      if (!$("#view-cameras").classList.contains("active")) { clearInterval(this.timer); return; }
      if (hidden()) return;
      // new frame for every card that shows a picture (loaded off-screen, swapped when ready)
      document.querySelectorAll(".camcard img[data-live]").forEach((img) => {
        const pre = new Image();
        pre.onload = () => { img.src = pre.src; };
        pre.src = img.dataset.live + "&t=" + Date.now();
      });
      // pick up background check results (e.g. a camera that just got a password)
      if (!this.busyState) this.refreshStatus();
    }, 5000);
  },
  async refreshStatus() {
    const live = await api("api/cameras").catch(() => null);
    if (!live) return;
    CAMERAS = live;
    Status.summary();
    for (const card of document.querySelectorAll(".camcard")) {
      const st = live.find((x) => x.id === card.dataset.id);
      const rec = card.querySelector(".rec"); if (rec) rec.innerHTML = Status.recHtml(st);
      const hadPic = !!card.querySelector("img");
      const ok = st && st.check && st.check.ok;
      if (st && st.check && (!!ok !== hadPic)) { await this.load(); return; }  // status changed: redraw
    }
  },

  /* ---- form state ---- */
  edit(c) {
    if (this.busyState) return;                       // locked while testing/saving
    if (this.dirty() && !confirm("Du har ændringer der ikke er gemt. Kassér dem?")) return;
    this.session++;
    this.editing = c;
    $("#cam-form").classList.remove("hidden");
    for (const f of F) $("#f-" + f).value = c ? (c[f] ?? "") : "";
    if (!c) { $("#f-type").value = "milesight"; $("#f-record").value = "continuous"; $("#f-username").value = this.defUser; }
    if (c && c.type === undefined) $("#f-type").value = "";
    if (c && !c.record) $("#f-record").value = "continuous";
    $("#f-audio").checked = !!(c && c.audio);
    $("#f-plates").checked = !!(c && c.plates);
    $("#f-camera_ai").checked = c && c.camera_ai != null ? !!c.camera_ai : OWN_EVENTS.includes((c && c.type) || $("#f-type").value);
    $("#f-enabled").checked = !(c && c.enabled === false);
    this.baseline = c ? this.snapshot() : "";
    $("#f-result").classList.add("hidden"); $("#f-result").innerHTML = "";
    this.saved = false;
    document.querySelectorAll(".camcard").forEach((x) => x.classList.toggle("selected", !!c && x.dataset.id === c.id));
    this.refresh();
    this.motion();
    $("#cam-form").scrollIntoView({ behavior: "smooth", block: "nearest" });
    $(c ? "#f-password" : "#f-host").focus();
  },
  close() {
    if (this.busyState) return;
    if (this.dirty() && !confirm("Du har ændringer der ikke er gemt. Kassér dem?")) return;
    $("#cam-form").classList.add("hidden"); this.editing = null; this.baseline = "";
    document.querySelectorAll(".camcard").forEach((x) => x.classList.remove("selected"));
  },
  data() {
    const d = {};
    for (const f of F) { const v = $("#f-" + f).value.trim(); if (v) d[f] = f.endsWith("_port") ? +v : v; }
    d.audio = $("#f-audio").checked;
    d.camera_ai = $("#f-camera_ai").checked;
    d.plates = $("#f-plates").checked;
    if (!$("#f-enabled").checked) d.enabled = false;
    if (this.editing) d.id = this.editing.id;
    return d;
  },
  snapshot() { return JSON.stringify(this.data()); },
  dirty() { return !$("#cam-form").classList.contains("hidden") && this.snapshot() !== this.baseline && !!(this.editing || $("#f-host").value || $("#f-url").value); },

  /* one place that decides what every button and label shows */
  refresh() {
    const c = this.editing, busy = this.busyState, dirty = this.dirty();
    const hasAddr = !!($("#f-host").value.trim() || $("#f-url").value.trim());
    $("#cam-form-title").textContent = c ? `Ret kamera: ${c.name || c.host}` : "Nyt kamera";
    $("#f-username").placeholder = `${this.defUser} (standard)`;
    $("#f-password").placeholder = c && c.has_password ? "•••••• (gemt – udfyld kun for at ændre)" : "";
    const save = $("#f-save"), test = $("#f-test");
    save.textContent = busy === "test-save" ? "Tester…" : busy === "save" ? "Gemmer…" : c ? "Gem ændringer" : "Tilføj kamera";
    save.disabled = !!busy || !dirty || !hasAddr;
    test.textContent = busy === "test" ? "Tester…" : "Vis billede";
    test.disabled = !!busy || !hasAddr;
    $("#f-cancel").textContent = dirty ? "Fortryd" : "Luk";
    $("#f-cancel").disabled = !!busy;
    $("#f-delete").classList.toggle("hidden", !c);
    $("#f-delete").disabled = !!busy;
    $("#cam-add").disabled = !!busy;
    $("#cam-list").classList.toggle("locked", !!busy);
    const st = $("#f-state");
    if (busy === "test" || busy === "test-save") { st.className = "form-state muted"; st.textContent = "Tester forbindelsen og henter et billede – op til 30 sekunder …"; }
    else if (busy === "save") { st.className = "form-state muted"; st.textContent = "Gemmer …"; }
    else if (!hasAddr) { st.className = "form-state muted"; st.textContent = "Udfyld IP-adresse for at fortsætte"; }
    else if (dirty) { st.className = "form-state warn"; st.textContent = "● Ikke gemte ændringer"; }
    else if (this.saved) { st.className = "form-state ok"; st.textContent = "✓ Gemt – " + this.recText(c); }
    else { st.className = "form-state muted"; st.textContent = c ? "Ingen ændringer" : ""; }
  },
  recText(c) {
    if (!c || c.enabled === false) { $("#f-state").className = "form-state warn"; return "men kameraet er slået fra og optager ikke (slå \"Aktiv\" til under Avanceret)"; }
    return { events: "kameraet optager ved hændelser", off: "kameraet optager ikke (kun live)" }[c.record] || "kameraet optager";
  },
  setBusy(b) { this.busyState = b; this.refresh(); },

  show(res) {
    this.lastResult = res;
    const r = $("#f-result"); r.classList.remove("hidden"); r.innerHTML = "";
    if (res.ok) {
      r.append(el("div", { class: "ok" }, `✅ Forbindelse OK – ${res.codec.toUpperCase()} ${res.width}×${res.height}`));
      if (res.sub) r.append(el("div", { class: res.sub.ok ? "ok" : "bad" }, res.sub.ok ? `✅ Substream OK – ${res.sub.codec.toUpperCase()} ${res.sub.width}×${res.sub.height} (bruges på videovæggen)` : `⚠ Substream virker ikke: ${res.sub.error} – videovæggen bruger hovedstrømmen`));
      if (res.image) r.append(el("img", { src: res.image, alt: "Billede fra kameraet" }));
      else r.append(el("div", { class: "muted" }, "(kunne ikke hente et stillbillede)"));
    } else {
      r.append(el("div", { class: "bad" }, "❌ " + (res.error || "ukendt fejl")));
      if (res.url) r.append(el("div", { class: "muted" }, "Prøvede: " + res.url));
    }
    return res.ok;
  },
  async runTest(mode) {
    this.setBusy(mode);
    try { return this.show(await post("api/config/test", this.data())); }
    catch (e) { return this.show({ ok: false, error: e.message }); }
  },
  async test() {
    const session = this.session;
    try { await this.runTest("test"); } finally { if (session === this.session) this.setBusy(null); }
  },
  async save() {
    const session = this.session, d = this.data();
    try {
      const ok = await this.runTest("test-save");      // also when it is switched off, so a wrong login shows
      if (session !== this.session) return;
      if (!ok) { this.setBusy(null); if (!confirm("Kameraet svarer ikke med disse indstillinger (se fejlen). Gem alligevel?")) return; }
      const testRes = this.lastResult;
      this.setBusy("save");
      const saved = await post("api/config/cameras", d);
      if (session !== this.session) return;
      if (testRes) this.lastTest[saved.id] = { res: testRes, at: Date.now() };
      this.editing = { ...saved, has_password: !!(d.password || (this.editing && this.editing.has_password)) };
      $("#f-password").value = "";
      this.baseline = this.snapshot();
      this.saved = true;
      this.busyState = null;
      this.motion();
      await this.load();
      Video.refreshCameras();
    } catch (e) {
      this.show({ ok: false, error: "Kunne ikke gemme: " + e.message });
    } finally {
      if (session === this.session) this.setBusy(null);
    }
  },
  /* the motion settings in the camera itself (Foscam, ONVIF) – saved with their own buttons */
  async motion(change) {
    const c = this.editing, box = $("#f-motion"), session = this.session;
    const show = !!(c && ["foscam", "onvif"].includes(c.type) && c.enabled !== false);
    box.classList.toggle("hidden", !show); box.innerHTML = "";
    if (!show) return;
    box.append(el("span", { class: "muted" }, change ? "Gemmer i kameraet …" : "Henter kameraets bevægelsesindstilling …"));
    const url = `api/config/cameras/${encodeURIComponent(c.id)}/motion`;
    let m, note = "";
    try { m = change ? await post(url, change) : await api(url); if (change) note = "✓ Gemt i kameraet"; }
    catch (e) {
      if (session !== this.session) return;
      box.innerHTML = ""; box.append(el("span", { class: "muted" }, "Kameraets bevægelsesindstilling kan ikke " + (change ? "ændres" : "læses") + ": " + e.message));
      if (change) box.append(el("button", { onclick: () => this.motion() }, "Hent igen"));
      return;
    }
    if (session !== this.session) return;
    const inp = m.choices ? el("select", {}) : el("input", { type: "number", min: "0", max: "100" });
    for (const [v, t] of m.choices || []) inp.append(el("option", { value: v }, t));
    inp.value = m.sensitivity ?? "";
    const zones = m.zones && m.enabled ? this.zones(c, m.zones) : null;
    box.innerHTML = "";
    box.append(el("span", {}, "Bevægelse, følsomhed i kameraet"), inp,
      // zones that are drawn but not saved go along, so they are not lost when the box is redrawn
      el("button", { onclick: () => this.motion({ sensitivity: inp.value, ...(zones && zones.changed() ? { cells: zones.cells() } : {}) }) }, m.enabled ? "Gem følsomhed" : "Slå bevægelse til"),
      zones ? zones.button : "",
      el("span", { class: m.enabled ? "ok" : "bad" }, m.enabled ? note : "Bevægelse er slået fra i kameraet"),
      zones ? zones.editor : "");
  },
  /* blind zones: the camera's own grid on top of its picture; click or drag to switch fields between watched and blind */
  zones(c, z) {
    let cells = [...z.cells], paint = null;
    const st = CAMERAS.find((x) => x.id === c.id);
    const blind = () => cells.filter((v) => v === "0").length;
    const button = el("button", { class: "zones-open", onclick: () => { editor.classList.toggle("hidden"); draw(); } });
    const grid = el("div", { class: "zone-grid" });
    grid.style.gridTemplateColumns = `repeat(${z.cols}, 1fr)`; grid.style.gridTemplateRows = `repeat(${z.rows}, 1fr)`;
    cells.forEach((_, i) => { const d = el("div", {}); d.dataset.i = i; grid.append(d); });
    const info = el("span", { class: "muted" });
    const save = el("button", { class: "primary zones-save", onclick: () => this.motion({ cells: cells.join("") }) }, "Gem zoner");
    const changed = () => cells.join("") !== z.cells;
    const draw = () => {
      cells.forEach((v, i) => grid.children[i].classList.toggle("blind", v === "0"));
      button.textContent = blind() ? `Blinde zoner (${blind()} af ${cells.length} felter) …` : "Blinde zoner …";
      info.textContent = blind() === cells.length ? "Mindst ét felt skal være aktivt." : "Klik eller træk over de felter, hvor bevægelse skal ignoreres (røde).";
      save.disabled = !changed() || blind() === cells.length;
    };
    const at = (e) => { const d = document.elementFromPoint(e.clientX, e.clientY); return d && d.parentElement === grid ? +d.dataset.i : null; };
    grid.addEventListener("pointerdown", (e) => { const i = at(e); if (i === null) return; e.preventDefault(); grid.setPointerCapture(e.pointerId); paint = cells[i] === "1" ? "0" : "1"; cells[i] = paint; draw(); });
    grid.addEventListener("pointermove", (e) => { if (paint === null) return; const i = at(e); if (i !== null && cells[i] !== paint) { cells[i] = paint; draw(); } });
    for (const t of ["pointerup", "pointercancel"]) grid.addEventListener(t, () => { paint = null; });
    const img = el("img", { alt: "", draggable: "false", src: `go2rtc/api/frame.jpeg?src=${encodeURIComponent(st ? st.live : c.id)}&t=${Date.now()}` });
    const editor = el("div", { class: "zones hidden" }, el("div", { class: "zone-pic" }, img, grid),
      el("div", { class: "form-actions" }, save,
        el("button", { onclick: () => { cells = [...z.cells]; draw(); } }, "Fortryd"),
        el("button", { onclick: () => { cells = cells.map(() => "1"); draw(); } }, "Ingen blinde zoner"), info));
    draw();
    return { button, editor, changed, cells: () => cells.join("") };
  },
  async remove() {
    const c = this.editing; if (!c) return;
    if (!confirm(`Slet kameraet "${c.name || c.host}"? Optagelserne bliver liggende, til oprydningen sletter dem.`)) return;
    this.setBusy("save");
    try { await post("api/config/cameras/" + encodeURIComponent(c.id), null, "DELETE"); this.busyState = null; this.baseline = this.snapshot(); this.close(); await this.load(); Video.refreshCameras(); }
    catch (e) { this.show({ ok: false, error: "Kunne ikke slette: " + e.message }); }
    finally { this.setBusy(null); }
  },
};

/* ---------------- status ---------------- */
/* frame rate / key frames / bitrate as measured by the add-on */
function streamText(s) {
  if (!s) return "";
  if (!s.ok) return `ikke målt: ${s.error}`;
  const gop = s.gop != null ? `nøglebillede hvert ${s.gop} s` : `nøglebillede sjældnere end hvert ${s.gop_min} s`;
  return `${s.fps} fps · ${gop} · ${(s.kbps / 1000).toFixed(1)} Mbit/s`;
}
function streamHtml(st) {
  if (!st || (!st.main && !st.sub)) return `<span class="muted">måles…</span>`;
  const bad = st.advice && st.advice.length;
  return `<span class="${bad ? "bad" : "ok"}">${streamText(st.main)}</span>` +
    (st.sub ? `<br><span class="muted">væg: ${streamText(st.sub)}</span>` : "") +
    (bad ? `<br><span class="bad">⚠ ${st.advice.join("; ")}</span>` : "");
}

/* system summary at the top of Indstillinger: storage, HA events, stream measurement */
const Status = {
  async summary() {
    const st = await api("api/status").catch(() => null);
    const box = $("#sys-summary"); if (!st || !box) return;
    const d = st.disk;
    const days = CAMERAS.reduce((m, c) => c.first ? Math.min(m, c.first) : m, Infinity);
    box.innerHTML = `
      <div class="sys-version muted">hassnvr ${st.version}</div>
      <div class="sys-item"><strong>Visning for mig</strong><br>
        <label class="radio"><input type="radio" name="uimode" value="simple"> Enkel</label>
        <label class="radio"><input type="radio" name="uimode" value="advanced"> Avanceret</label></div>
      <div class="sys-item"><strong>Lager</strong> ${d.ok ? `<span class="ok">OK</span>` : `<span class="bad">IKKE TILGÆNGELIGT</span>`}
        ${fmtBytes(d.used)} af ${fmtBytes(d.total)} (${d.percent} %)<div class="bar"><div style="width:${d.percent}%"></div></div>
        <span class="muted">Slettes ved ${st.max_disk_percent} % eller efter ${st.retention_days} dage${isFinite(days) ? ` · ældste ${new Date(days * 1000).toLocaleDateString("da-DK")}` : ""}</span></div>
      ${st.events.connected ? "" : `<div class="sys-item bad">⚠ NVR'en får ingen hændelser fra Home Assistant – optagelse ved hændelser virker ikke${st.events.last_error ? ` (${st.events.last_error})` : ""}</div>`}`;
    for (const r of box.querySelectorAll('input[name="uimode"]')) {
      r.checked = r.value === UI_MODE;
      r.onchange = () => setUiMode(r.value);
    }
  },
  /* recording state of one camera, for its card */
  recHtml(c) {
    if (!c) return "";
    const r = c.recorder || {};
    const age = c.last ? Date.now() / 1000 - c.last : null;
    const label = { recording: "optager", starting: "starter", error: "fejl", off: "optager ikke" }[r.state] || r.state || "";
    const bad = r.state === "error";
    const when = (t) => new Date(t * 1000).toLocaleString("da-DK", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
    const restarts = r.restarts && r.last_restart_at
      ? ` <span class="muted" title="Seneste årsag: ${(r.last_restart_reason || "").replace(/"/g, "'")}">(genstartet ${r.restarts}×, sidst ${when(r.last_restart_at)})</span>` : "";
    return (r.state === "off" ? "" : `<span class="${bad ? "bad" : "muted"}">${label}</span>${restarts} · `) +
      `<span class="muted">${c.segments} segmenter, ${fmtBytes(c.bytes)}${c.last ? ` · seneste ${age < 86400 ? fmtTime(c.last) : new Date(c.last * 1000).toLocaleDateString("da-DK")}` : ""}</span>` +
      (r.last_error ? `<br><span class="bad">${r.last_error}</span>` : "") +
      (c.camera_ai ? (c.camera_ai.state === "fejl" ? `<br><span class="bad">${c.camera_ai.source || "kamera-AI"}: ${c.camera_ai.error}</span>`
        : `<br><span class="muted">${c.camera_ai.source || "kamera-AI"}: ${c.camera_ai.state}${c.camera_ai.motion ? " – bevægelse nu" : ""}</span>`) : "") +
      this.clockHtml(c.clock, when);
  },
  /* the time printed in the picture; silent while it is right and has not been touched the last week */
  clockHtml(k, when) {
    if (!k) return "";
    if (k.state === "fejl") return `<br><span class="muted">kameraets ur: ${k.error}</span>`;
    const was = (s) => { s = Math.abs(s); for (const [n, one, many] of [[31557600, "år", "år"], [86400, "dag", "dage"], [3600, "time", "timer"], [60, "min.", "min."]]) if (s >= n) { const x = Math.round(s / n); return `${x} ${x === 1 ? one : many}`; } return `${Math.round(s)} s`; };
    if (k.set_at && Date.now() / 1000 - k.set_at < 7 * 86400) return `<br><span class="muted">kameraets ur: sat ${when(k.set_at)} (gik ${was(k.was)} forkert)</span>`;
    return k.state === "wrong" ? `<br><span class="muted">kameraets ur går ${was(k.drift)} forkert</span>` : "";
  },
};

/* ---------------- at home over Nabu Casa? only the NVR moves to the local network ----------------
   Video over Nabu Casa goes out to the internet and back. At home, the NVR page opens itself alone on the add-on's
   own local port (http://<HA's address>:8098, see localaccess.py) – the rest of Home Assistant, other tabs and the
   HA app stay on their address. When the local address stops answering (you left the house), the page goes back
   to the Nabu Casa address by itself. Not in the Home Assistant app; "Bliv her" is remembered in this browser. */
const LOCAL_MODE = location.port === "8098";

function banner(text, ...extra) {
  const bar = el("div", { style: "position:fixed;left:50%;top:10px;transform:translateX(-50%);z-index:9999;background:#1f6feb;color:#fff;padding:8px 14px;border-radius:8px;font-size:14px;box-shadow:0 2px 8px #0006;max-width:92vw" },
    text, ...extra);
  document.body.append(bar);
  return bar;
}

function topLocation() {
  try { const l = window.top.location; void l.pathname; return l; } catch (e) { return location; }
}

async function goLocalIfHome(loc = topLocation()) {     // loc: given by the acceptance test (M4)
  if (LOCAL_MODE) return watchLocal();
  const host = loc.hostname;
  if (loc.protocol !== "https:" || /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.)/.test(host) || host.endsWith(".local")) return;
  if (/Home Assistant\//.test(navigator.userAgent)) return;
  try { if (localStorage.getItem("nvr-stay-remote") === "1") return; } catch (e) {}
  let w, t;
  try { w = await api("api/where"); } catch (e) { return; }
  if (w.where !== "home" || !w.internal_url) return;
  const back = loc.origin + loc.pathname;
  try { t = await api(`api/local-ticket?back=${encodeURIComponent(back)}&h=${encodeURIComponent(location.hash)}`); } catch (e) { return; }
  const bar = banner("Du er hjemme – Kameraer skifter til det lokale net (hurtigere video). Resten af Home Assistant bliver, hvor det er … ",
    el("button", { style: "margin-left:8px", onclick: () => { clearTimeout(go); bar.remove(); try { localStorage.setItem("nvr-stay-remote", "1"); } catch (e) {} } }, "Bliv her"));
  const go = setTimeout(() => { loc.href = t.url; }, 3000);
}

/* On the local port: notice when the home network is gone and go back to the Nabu Casa address. */
async function watchLocal() {
  let back = null, fails = 0, busy = false, warned = null;
  try { back = (await api("api/where")).back; } catch (e) {}
  if (back) {
    const home = el("a", { href: back, title: "Home Assistant via den almindelige adresse",
      style: "position:fixed;right:10px;bottom:10px;z-index:60;background:#0008;color:#fff;padding:4px 10px;border-radius:6px;font-size:13px;text-decoration:none" }, "Home Assistant");
    document.body.append(home);
  }
  const check = async () => {
    if (busy) return;
    busy = true;
    let ok = false;
    try {
      const r = await fetch("api/where", { cache: "no-store", signal: AbortSignal.timeout(3000) });
      ok = r.ok;
    } catch (e) { ok = false; }
    busy = false;
    fails = ok ? 0 : fails + 1;
    if (ok && warned) { warned.remove(); warned = null; }
    if (fails >= 2) {
      if (back) { location.href = back + location.hash; return; }
      if (!warned) warned = banner("Det lokale net svarer ikke – åbn Kameraer i Home Assistant.");
    }
  };
  setInterval(check, 5000);
  addEventListener("online", check);
  addEventListener("offline", check);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
}

/* Deep link: #play=<camera>@<unix time> (also read from the Home Assistant page around the ingress frame,
   so a notification can link to /hassio/ingress/<slug>#play=...). Opens that camera's recording there. */
function deepLink() {
  const hashes = [location.hash];
  try { if (window.parent !== window) hashes.push(window.parent.location.hash, window.parent.location.search); } catch (e) {}
  for (const h of hashes) {
    const m = /[#?&]play=([\w-]+)@(\d+(?:\.\d+)?)/.exec(h || "");
    if (m) return { cam: m[1], t: +m[2] };
  }
  return null;
}
function openDeepLink(d = deepLink()) {
  if (!d || !CAMERAS.find((c) => c.id === d.cam)) return false;
  Video.openAt(d.cam, d.t - 5);
  try { if (window.parent !== window) window.parent.history.replaceState(window.parent.history.state, "", window.parent.location.pathname); } catch (e) {}
  return true;
}

/* ---------------- boot ---------------- */
(async function boot() {
  const [cams, um] = await Promise.all([api("api/cameras").catch(() => []), api("api/ui-mode").catch(() => ({}))]);
  CAMERAS = cams;
  applyUiMode(um.mode);
  const link = deepLink();                             // before show() rewrites the hash
  Video.init();
  Events.init();
  Cams.init();
  let view = (location.hash || "#video").slice(1);
  if (["live", "playback"].includes(view)) view = "video";
  if (view === "status") view = "cameras";             // Status is now part of Indstillinger
  if (!["video", "events", "cameras"].includes(view)) view = "video";
  show(view === "video" && !CAMERAS.length ? "cameras" : view);
  if (!openDeepLink(link)) goLocalIfHome();
})();

/* hassnvr UI – vanilla JS. All URLs are relative so it works behind HA ingress. */
"use strict";

const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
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
function show(view) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  if (view === "video") Video.activate(); else Video.deactivate();
  if (view === "events") Events.load();
  if (view === "status") Status.load();
  if (view === "cameras") Cams.load();
  history.replaceState(null, "", "#" + view);
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
setInterval(() => { $("#clock").textContent = new Date().toLocaleString("da-DK"); }, 1000);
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
  day: localMidnight(now()), view: [0, 0], cover: [], segs: [], events: [],
  gen: 0, active: false, frameMode: false, loading: false, seg: null, preloaded: null, vids: null, idx: 0, clock: null,

  init() {
    this.vids = [$("#v0"), $("#v1")];
    this.view = [this.day, this.day + 86400];
    $("#v-date").value = dateInputValue(this.day);
    $("#v-date").onchange = () => { const [y, m, d] = $("#v-date").value.split("-").map(Number); this.setDay(new Date(y, m - 1, d).getTime() / 1000); };
    $("#v-prevday").onclick = () => this.shiftDay(-1);
    $("#v-nextday").onclick = () => this.shiftDay(1);
    $("#v-cols").onchange = () => this.renderWall();
    // "← Videovæg" / Esc go through history so the phone's back button and ours behave the same
    $("#v-back").onclick = () => this.back();
    window.addEventListener("popstate", () => { if (this.mode === "single") this.toWall(); });
    $("#v-all").onclick = () => this.select(null);
    $("#v-play").onclick = () => this.toggle();
    $("#v-rew").onclick = () => this.seek(this.cur() - 10);
    $("#v-fwd").onclick = () => this.seek(this.cur() + 10);
    $("#v-prevev").onclick = () => this.jumpEvent(-1);
    $("#v-nextev").onclick = () => this.jumpEvent(1);
    $("#v-golive").onclick = () => this.goLive();
    $("#v-speed").onchange = () => { this.rate = +$("#v-speed").value; this.vids.forEach((v) => (v.playbackRate = this.rate)); };
    $("#v-mute").onclick = () => { const m = !this.vids[0].muted; this.vids.forEach((v) => (v.muted = m)); $("#v-mute").textContent = m ? "🔇" : "🔊"; };
    $("#v-download").onclick = () => { if (this.seg) el("a", { href: "rec/" + this.seg.path, download: `${this.cam}-${this.seg.path.split("/").slice(-2).join("_")}` }).click(); };
    $("#v-zoom").onchange = () => this.zoom(+$("#v-zoom").value);
    const cv = $("#timeline");
    cv.addEventListener("click", (e) => this.seek(this.xToTime(e.offsetX)));
    cv.addEventListener("mousemove", (e) => { this.hover = this.xToTime(e.offsetX); this.draw(); });
    cv.addEventListener("mouseleave", () => { this.hover = null; this.draw(); });
    let touch = null;
    const tx = (t) => t.clientX - cv.getBoundingClientRect().left;
    cv.addEventListener("touchstart", (e) => {
      e.preventDefault();
      const ts = [...e.touches];
      touch = { start: [...this.view], moved: false, x0: tx(ts[0]), d0: ts.length > 1 ? Math.abs(tx(ts[0]) - tx(ts[1])) : 0, n: ts.length };
    }, { passive: false });
    cv.addEventListener("touchmove", (e) => {
      e.preventDefault(); if (!touch) return;
      const ts = [...e.touches], W = cv.clientWidth, span0 = touch.start[1] - touch.start[0];
      if (ts.length > 1 && touch.d0 > 10) {
        const d = Math.abs(tx(ts[0]) - tx(ts[1])), mid = (tx(ts[0]) + tx(ts[1])) / 2;
        const span = Math.max(300, Math.min(86400, span0 * touch.d0 / Math.max(10, d)));
        const tMid = touch.start[0] + (mid / W) * span0;
        this.zoomAt(span, tMid, mid / W); touch.moved = true;
      } else if (ts.length === 1 && touch.n === 1) {
        const dx = tx(ts[0]) - touch.x0;
        if (Math.abs(dx) > 6) touch.moved = true;
        if (touch.moved) { const shift = -dx / W * span0; this.zoomAt(span0, touch.start[0] + shift, 0); }
      }
    }, { passive: false });
    cv.addEventListener("touchend", (e) => {
      e.preventDefault();
      if (touch && !touch.moved && e.touches.length === 0) this.seek(this.xToTime(touch.x0));
      if (e.touches.length === 0) touch = null;
    }, { passive: false });
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      const W = cv.clientWidth, span0 = this.view[1] - this.view[0];
      const k = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1;          // lines/pages -> pixels
      const dx = e.deltaX * k, dy = e.deltaY * k;
      // touchpad: many small, often fractional steps; mouse wheel: big whole steps (100/120)
      const mouseWheel = Math.abs(dy) >= 50 && Number.isInteger(e.deltaY) && Math.abs(dx) < 1;
      if (!mouseWheel && Math.abs(dx) > Math.abs(dy)) {                         // sideways swipe = move
        this.zoomAt(span0, this.view[0] + (dx / W) * span0, 0);
        return;
      }
      const coef = mouseWheel ? 0.0025 : (e.ctrlKey ? 0.004 : 0.0006);          // ctrlKey = pinch on touchpad
      const factor = Math.exp(Math.max(-100, Math.min(100, dy)) * coef);
      const span = Math.max(300, Math.min(86400, span0 * factor));
      this.zoomAt(span, this.xToTime(e.offsetX), e.offsetX / W);
    }, { passive: false });
    for (const v of this.vids) {
      v.addEventListener("timeupdate", () => { if (v === this.vids[this.idx]) this.onVideoTime(); });
      v.addEventListener("ended", () => { if (v === this.vids[this.idx]) this.nextSegment(); });
      v.addEventListener("play", () => { if (v === this.vids[this.idx]) this.setPlaying(true); });
      v.addEventListener("pause", () => { if (v === this.vids[this.idx] && !v.ended) this.setPlaying(false); });
      v.addEventListener("error", () => { if (v === this.vids[this.idx] && !this.frameMode) this.useFrames("browseren kan ikke afspille videoen"); });
    }
    document.addEventListener("keydown", (e) => {
      if (!this.active || ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
      if (e.code === "Escape") { if (this.mode === "single") this.back(); else if (this.sel) this.select(null); }
      else if (e.code === "Space") { e.preventDefault(); this.toggle(); }
      else if (e.code === "ArrowLeft") this.seek(this.cur() - (e.shiftKey ? 60 : 10));
      else if (e.code === "ArrowRight") this.seek(this.cur() + (e.shiftKey ? 60 : 10));
      else if (e.code === "PageUp") this.jumpEvent(-1);
      else if (e.code === "PageDown") this.jumpEvent(1);
    });
    window.addEventListener("resize", () => this.resize());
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
    setInterval(() => { if (this.active && this.day + 86400 > now()) this.reload(); }, 30000);
  },

  refreshCameras() { if (this.active && this.mode === "wall") this.renderWall(); },
  activate() { this.active = true; document.body.classList.toggle("mode-wall", this.mode === "wall"); document.body.classList.toggle("mode-single", this.mode === "single"); if (this.mode === "wall") this.renderWall(); else this.renderSingle(); this.reload(); },
  deactivate() { if (this.mode === "single") { this.toWall(); if (history.state && history.state.nvrSingle) history.replaceState(null, "", location.hash); } this.active = false; this.gen++; this.stopSingle(); $("#wall").innerHTML = ""; },

  cur() { return this.live ? now() : this.t; },
  camera() { return CAMERAS.find((c) => c.id === this.cam); },

  /* ---- modes ---- */
  back() {
    if (history.state && history.state.nvrSingle) history.back();   // popstate -> toWall
    else this.toWall();
  },
  toWall() {
    this.stopSingle();
    this.mode = "wall"; this.cam = null;
    document.body.classList.add("mode-wall"); document.body.classList.remove("mode-single");
    $("#single").classList.add("hidden"); $("#wall").classList.remove("hidden"); $("#v-back").classList.add("hidden");
    this.updateTitle();
    this.renderWall(); this.reload();
  },
  openCam(id, t) {
    if (!(history.state && history.state.nvrSingle)) history.pushState({ nvrSingle: id }, "", "#video");
    else history.replaceState({ nvrSingle: id }, "", "#video");
    this.gen++;
    const prevTile = [...document.querySelectorAll(".tile")].find((x) => x.dataset.id === id);
    const prevImg = prevTile && prevTile.querySelector("img");
    const placeholder = prevImg && prevImg.style.visibility !== "hidden" && prevImg.src ? prevImg.src : null;
    const cam = CAMERAS.find((c) => c.id === id);
    const codec = cam && cam.check && cam.check.codec;
    this.mode = "single"; this.cam = id; this.sel = id;
    this.transcode = codec === "hevc" && !HEVC_OK;        // the NVR re-encodes this one camera to H.264
    this.frameMode = this.noVideo === true;                // only if video failed before in this browser
    this.loading = true;
    const fr = $("#v-frame");
    if (placeholder) { fr.src = placeholder; fr.classList.remove("hidden"); } else fr.classList.add("hidden");
    document.body.classList.add("mode-single"); document.body.classList.remove("mode-wall");
    $("#wall").innerHTML = ""; $("#wall").classList.add("hidden"); $("#single").classList.remove("hidden"); $("#v-back").classList.remove("hidden");
    this.updateTitle();
    if (t != null) { this.live = false; this.t = t; }
    this.reload().then(() => this.renderSingle());
  },
  async openAt(camId, t) {
    show("video");
    const d = localMidnight(t);
    if (d !== this.day) this.setDay(d, true);
    this.openCam(camId, t);
    this.zoom(3600, t);
    this.setPlaying(true);
  },

  /* ---- wall ---- */
  renderWall() {
    const gen = ++this.gen;
    const wall = $("#wall"); wall.innerHTML = "";
    const cols = +$("#v-cols").value || Math.min(4, Math.ceil(Math.sqrt(CAMERAS.length || 1)));
    wall.style.setProperty("--cols", cols);
    if (+$("#v-cols").value) wall.style.setProperty("--mcols", Math.min(cols, 2)); else wall.style.removeProperty("--mcols");
    if (!CAMERAS.length) { wall.append(el("div", { class: "muted" }, "Ingen kameraer – tilføj dem på siden Kameraer.")); return; }
    for (const c of CAMERAS) {
      const img = el("img", { alt: "" });
      img.style.visibility = "hidden";
      img.addEventListener("load", () => { img.style.visibility = ""; });
      const msg = el("div", { class: "msg" }, "henter billede …");
      const age = el("div", { class: "age" });
      let tile;
      const startAt = () => { if (this.live) return null; const s = parseFloat(tile.dataset.shown); return isFinite(s) && s > 0 ? s : this.t; };
      const max = el("button", { class: "maxbtn", title: "Vis stort (dobbeltklik)", onclick: (e) => { e.stopPropagation(); this.openCam(c.id, startAt()); } }, "⤢");
      tile = el("div", { class: "tile" + (this.sel === c.id ? " selected" : ""), title: `${c.name} – klik: vælg (hændelser og tidslinje for dette kamera) · dobbeltklik: stort billede`,
        onclick: () => this.select(this.sel === c.id ? null : c.id),
        ondblclick: () => this.openCam(c.id, startAt()) },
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
      else if (!live) { msg.textContent = "ingen optagelse på dette tidspunkt"; msg.style.display = ""; img.style.opacity = .15; age.textContent = ""; }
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
      const sub = this.feedSubs.get(head.s); if (!sub) return;
      const url = URL.createObjectURL(new Blob([buf.subarray(2 + n)], { type: "image/jpeg" }));
      const old = sub.img._obj; sub.img.src = url; sub.img._obj = url; if (old) setTimeout(() => URL.revokeObjectURL(old), 1000);
      sub.last = Date.now(); sub.onFrame();
    };
    ws.onclose = () => { if (this.liveFeed === ws) this.liveFeed = null; };
    this.liveFeed = ws;
    return ws;
  },
  feedSubs: new Map(),
  feedSubscribe() {
    if (this.liveFeed && this.liveFeed.readyState === 1) this.liveFeed.send(JSON.stringify({ streams: [...this.feedSubs.keys()] }));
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
    const name = this.sel ? camName(this.sel) : null;
    $("#v-title").textContent = this.mode === "single" ? camName(this.cam) : name ? `Valgt: ${name}` : "Alle kameraer";
    $("#v-all").classList.toggle("hidden", !(this.mode === "wall" && this.sel));
    $("#tl-label").textContent = name ? `Tidslinje og hændelser – ${name}` : "Tidslinje og hændelser – alle kameraer";
  },

  /* ---- single camera ---- */
  stopSingle(keepPicture) {
    if (this.player) { this.player.close(); this.player = null; }
    $("#v-live").innerHTML = "";
    for (const v of this.vids) { v.pause(); v.removeAttribute("src"); v.load(); v.classList.add("hidden"); }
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
      const t0 = Date.now(), limit = this.transcode ? 15000 : 8000;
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
    this.frameMode = true;
    this.noVideo = true;          // don't try video again in this browser session
    const gen = ++this.gen;
    $("#v-live").innerHTML = "";
    for (const v of this.vids) { v.pause(); v.classList.add("hidden"); }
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
                      : (await loadFrame(img, `api/frame?camera=${encodeURIComponent(c.id)}&t=${Math.floor(this.t)}&w=1280`)) !== null;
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
  loadSeg(s, offset, play) {
    $("#v-msg").classList.add("hidden");
    const v = this.vids[this.idx], o = this.vids[1 - this.idx];
    const segSrc = (seg, ss) => this.transcode
      ? `api/h264?path=${encodeURIComponent(seg.path)}&ss=${ss.toFixed(2)}`
      : "rec/" + seg.path;
    if (this.preloaded && this.preloaded.seg === s && (!this.transcode || offset < 1)) {
      if (!this.transcode) o.currentTime = offset;
      this.segBase = 0;
      o.playbackRate = this.rate;
      o.classList.remove("hidden"); v.classList.add("hidden"); v.pause();
      this.idx = 1 - this.idx; this.preloaded = null;
      if (play) o.play().catch(() => {});
    } else {
      this.preloaded = null;
      v.classList.remove("hidden");
      this.segBase = this.transcode ? offset : 0;
      v.src = segSrc(s, offset); v.playbackRate = this.rate;
      const gen = this.gen;
      const onData = () => { v.removeEventListener("loadeddata", onData); clearTimeout(guard); if (!this.transcode) v.currentTime = Math.max(0, offset); v.playbackRate = this.rate; this.loading = false; $("#v-frame").classList.add("hidden"); if (play) v.play().catch(() => {}); };
      v.addEventListener("loadeddata", onData);
      const guard = setTimeout(() => { if (gen === this.gen && !v.videoWidth && !this.frameMode) this.useFrames("browseren kan ikke afspille videoen"); }, this.transcode ? 15000 : 6000);
    }
    this.seg = s; this.t = s.start + offset;
    this.draw(); this.updateTime(); this.highlight();
  },
  onVideoTime() {
    const v = this.vids[this.idx];
    if (!this.seg || this.live || this.frameMode) return;
    this.t = this.seg.start + (this.segBase || 0) + v.currentTime;
    this.updateTime(); this.draw(); this.highlight();
    const len = this.transcode ? (this.seg.end - this.seg.start - (this.segBase || 0)) : (v.duration || 0);
    if (len - v.currentTime < 8 && !this.preloaded) {
      const n = this.segAfter(this.seg.end - 1);
      if (n && n !== this.seg) {
        const o = this.vids[1 - this.idx];
        o.src = this.transcode ? `api/h264?path=${encodeURIComponent(n.path)}&ss=0.00` : "rec/" + n.path;
        o.preload = "auto"; o.load(); this.preloaded = { seg: n };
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
    if (!this.live && this.playing && !videoDriven && !this.loading) {
      this.t += dt * this.rate;
      if (this.t >= now() - 3) { this.goLive(); return; }
      if (this.mode === "single") this.seg = this.segAt(this.t);
    }
    if (this.live || (this.playing && !videoDriven)) { this.updateTime(); this.draw(); }
  },
  seek(t, autoplay) {
    if (t >= now() - 3) { this.goLive(); return; }
    const d = localMidnight(t);
    if (d !== this.day) { this.setDay(d, true); }
    const wasLive = this.live;
    this.live = false; this.t = t;
    if (autoplay) this.setPlaying(true);
    if (t < this.view[0] || t > this.view[1]) this.zoom(this.view[1] - this.view[0], t);
    this.updateBadges(); this.highlight();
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
    this.live = true; this.playing = false; this.setPlaying(false);
    if (this.day !== localMidnight(now())) this.setDay(localMidnight(now()), true);
    this.updateBadges();
    if (!was || this.mode === "single") { if (this.mode === "wall") this.renderWall(); else this.renderSingle(); }
    this.draw(); this.updateTime();
  },
  toggle() {
    if (this.live) { this.seek(now() - 60, true); return; }   // from live: play the last minute
    const videoDriven = this.mode === "single" && !this.frameMode;
    if (videoDriven && this.seg) { const v = this.vids[this.idx]; if (v.paused) v.play().catch(() => {}); else v.pause(); }
    else this.setPlaying(!this.playing);
  },
  setPlaying(p) { this.playing = p; $("#v-play").textContent = p ? "⏸" : "▶"; this.updateBadges(); },
  jumpEvent(dir) {
    const t = this.cur();
    const evs = this.events;
    const target = dir > 0 ? evs.find((e) => e.start > t + 4) : [...evs].reverse().find((e) => e.start < t - 4);
    if (target) this.seek(target.start - 3, true);
  },
  updateBadges() {
    $("#v-golive").classList.toggle("on", this.live);
    const b = $("#v-badge");
    b.className = "v-badge" + (this.live ? " live" : "");
    b.textContent = this.live ? "● LIVE" : "OPTAGELSE";
  },
  updateTime() { const t = this.cur(); $("#v-time").textContent = `${this.live ? "LIVE  " : ""}${fmtDate(t)}  ${fmtTime(t)}`; },

  /* ---- data + timeline ---- */
  setDay(d, keepTime) {
    this.day = d; $("#v-date").value = dateInputValue(d);
    this.view = [d, d + 86400]; $("#v-zoom").value = "86400";
    if (!keepTime && d !== localMidnight(now())) { this.live = false; this.t = d + 12 * 3600; this.playing = false; this.setPlaying(false); this.updateBadges(); if (this.mode === "wall") this.renderWall(); else this.renderSingle(); }
    this.reload();
  },
  shiftDay(n) { const dt = new Date(this.day * 1000); dt.setDate(dt.getDate() + n); this.setDay(dt.getTime() / 1000); },
  async reload() {
    const a = this.day - 3600, b = this.day + 86400 + 3600;
    const cam = this.mode === "single" ? this.cam : this.sel;
    if (cam) {
      [this.segs, this.events] = await Promise.all([
        api("api/segments", { camera: cam, start: a, end: b }),
        api("api/events", { camera: cam, start: this.day, end: this.day + 86400, limit: 2000 })]);
    } else {
      this.segs = [];
      [this.cover, this.events] = await Promise.all([
        api("api/coverage", { start: a, end: b }),
        api("api/events", { start: this.day, end: this.day + 86400, limit: 2000 })]);
    }
    this.events.sort((x, y) => x.start - y.start);
    this.renderEvents(); this.resize();
  },
  renderEvents() {
    const list = $("#v-evlist"); list.innerHTML = "";
    $("#v-evcount").textContent = `(${this.events.length})`;
    for (const ev of [...this.events].reverse()) {
      const img = ev.snapshot ? el("img", { src: "rec/" + ev.snapshot, loading: "lazy" }) : el("div", { class: "noimg" });
      const row = el("div", { class: "evrow", onclick: () => this.seek(ev.start - 3, true) }, img,
        el("div", {}, el("div", {}, el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label)),
          el("div", {}, (this.mode === "wall" && !this.sel ? camName(ev.camera) + " · " : "") + fmtTime(ev.start)),
          el("div", { class: "muted" }, ev.end ? fmtDur(ev.end - ev.start) : "igangværende")));
      row.dataset.start = ev.start;
      list.append(row);
    }
  },
  highlight() {
    const t = this.cur();
    for (const r of $("#v-evlist").children) {
      const ev = this.events.find((e) => e.start == r.dataset.start);
      r.classList.toggle("current", !this.live && !!ev && t >= ev.start - 5 && t <= (ev.end || ev.start) + 5);
    }
  },
  /* zoom keeping time t at the same place (fraction f of the width) under the mouse */
  zoomAt(span, t, f) {
    let a = t - span * f;
    a = Math.max(this.day - 3600, Math.min(a, this.day + 86400 + 3600 - span));
    this.view = [a, a + span];
    const opt = [...$("#v-zoom").options].map((o) => +o.value).reduce((p, v) => Math.abs(v - span) < Math.abs(p - span) ? v : p);
    $("#v-zoom").value = String(opt);
    this.draw();
  },
  zoom(span, center) {
    const c = center ?? this.cur();
    let a = c - span / 2;
    a = Math.max(this.day - 3600, Math.min(a, this.day + 86400 + 3600 - span));
    this.view = [a, a + span];
    const opt = [...$("#v-zoom").options].map((o) => +o.value).reduce((p, v) => Math.abs(v - span) < Math.abs(p - span) ? v : p);
    $("#v-zoom").value = String(opt);
    this.draw();
  },
  resize() { const cv = $("#timeline"); const w = cv.clientWidth || 800; cv.width = w * devicePixelRatio; cv.height = 70 * devicePixelRatio; this.draw(); },
  xToTime(x) { return this.view[0] + (x / $("#timeline").clientWidth) * (this.view[1] - this.view[0]); },
  draw() {
    const cv = $("#timeline"); if (!cv.clientWidth) return;
    const ctx = cv.getContext("2d"), W = cv.clientWidth, H = 70, r = devicePixelRatio;
    ctx.setTransform(r, 0, 0, r, 0, 0); ctx.clearRect(0, 0, W, H);
    const [a, b] = this.view, span = b - a, X = (t) => ((t - a) / span) * W;
    const step = span > 43200 ? 3600 : span > 10800 ? 1800 : span > 3600 ? 600 : span > 1200 ? 300 : 60;
    ctx.fillStyle = cssVar("var(--muted)"); ctx.font = "11px system-ui"; ctx.strokeStyle = cssVar("var(--line)");
    const labelEvery = [1, 2, 3, 4, 6, 12, 24].find((k) => (k * step / span) * W >= 46) || 24;
    for (let t = Math.ceil(a / step) * step; t <= b; t += step) {
      const x = Math.round(X(t)) + 0.5; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H - 16); ctx.stroke();
      const d = new Date(t * 1000);
      if (Math.round((d.getHours() * 3600 + d.getMinutes() * 60) / step) % labelEvery) continue;
      ctx.fillText(`${pad(d.getHours())}:${pad(d.getMinutes())}`, x + 2, H - 4);
    }
    ctx.fillStyle = cssVar("var(--rec)");
    const rec = (this.mode === "single" || this.sel) ? this.segs.map((s) => [s.start, s.end]) : this.cover;
    for (const [s, e] of rec) { if (e < a || s > b) continue; ctx.fillRect(X(s), 8, Math.max(1, X(e) - X(s) + 0.5), 22); }
    for (const ev of this.events) {
      const e = ev.end || now(); if (e < a || ev.start > b) continue;
      ctx.fillStyle = cssVar(labelColor(ev.label)); ctx.fillRect(X(ev.start), 32, Math.max(3, X(e) - X(ev.start)), 18);
    }
    const n = now();
    if (n > a && n < b) { ctx.fillStyle = "#ef4444aa"; ctx.fillRect(X(n), 0, 1, H - 16); }
    if (this.hover != null) { ctx.fillStyle = "#ffffff88"; ctx.fillRect(X(this.hover), 0, 1, H - 16); ctx.fillStyle = "#fff"; ctx.fillText(fmtTime(this.hover), Math.min(X(this.hover) + 4, W - 54), 12); }
    if (!this.live && this.t >= a && this.t <= b) { ctx.fillStyle = cssVar("var(--accent)"); ctx.fillRect(X(this.t) - 1, 0, 2, H - 16); }
  },
};

/* ---------------- events ---------------- */
const Events = {
  init() {
    for (const c of CAMERAS) $("#ev-camera").append(el("option", { value: c.id }, c.name));
    for (const id of ["#ev-camera", "#ev-label", "#ev-range"]) $(id).onchange = () => this.load();
    $("#ev-refresh").onclick = () => this.load();
  },
  async load() {
    const range = +$("#ev-range").value; const now = Date.now() / 1000;
    const params = { start: now - range, end: now, limit: 1000 };
    if ($("#ev-camera").value) params.camera = $("#ev-camera").value;
    let evs = await api("api/events", params);
    const labels = [...new Set(evs.map((e) => e.label))].sort();
    const ls = $("#ev-label"), keep = ls.value;
    ls.innerHTML = ""; ls.append(el("option", { value: "" }, "Alle typer"));
    for (const l of labels) ls.append(el("option", { value: l }, l));
    ls.value = labels.includes(keep) ? keep : "";
    if (ls.value) evs = evs.filter((e) => e.label === ls.value);
    const grid = $("#ev-grid"); grid.innerHTML = "";
    if (!evs.length) { grid.append(el("div", { class: "muted" }, "Ingen hændelser i perioden.")); return; }
    let lastDay = null;
    for (const ev of evs) {
      const d = new Date(ev.start * 1000).toDateString();
      if (d !== lastDay) { grid.append(el("div", { class: "day-head" }, fmtDate(ev.start))); lastDay = d; }
      const img = ev.snapshot ? el("img", { src: "rec/" + ev.snapshot, loading: "lazy" }) : el("div", { class: "noimg" });
      grid.append(el("div", { class: "evcard", onclick: () => Video.openAt(ev.camera, ev.start - 3) }, img,
        el("div", { class: "meta" }, el("strong", {}, camName(ev.camera)),
          el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label)),
        el("div", { class: "meta muted" }, el("span", {}, fmtTime(ev.start)), el("span", {}, ev.end ? fmtDur(ev.end - ev.start) : "igangværende"))));
    }
  },
};

/* ---------------- cameras (configuration) ---------------- */
const post = async (path, body, method = "POST") => {
  const r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
};
const F = ["name", "host", "type", "username", "password", "record", "rtsp_port", "url", "sub_url", "events", "bridge_camera"];
const Cams = {
  lastTest: {}, timer: null,
  list: [], editing: null, defUser: "", baseline: "", busyState: null, session: 0,
  init() {
    $("#cam-add").onclick = () => this.edit(null);
    $("#f-cancel").onclick = () => this.close();
    $("#f-test").onclick = () => this.test();
    $("#f-save").onclick = () => this.save();
    $("#f-delete").onclick = () => this.remove();
    for (const id of [...F.map((f) => "#f-" + f), "#f-audio", "#f-enabled"]) {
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
          el("div", {}, state)));
      card.dataset.id = c.id;
      box.append(card);
    }
    this.startRefresh();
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
    for (const card of document.querySelectorAll(".camcard")) {
      const st = live.find((x) => x.id === card.dataset.id);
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
    $("#f-enabled").checked = !(c && c.enabled === false);
    this.baseline = c ? this.snapshot() : "";
    $("#f-result").classList.add("hidden"); $("#f-result").innerHTML = "";
    this.saved = false;
    document.querySelectorAll(".camcard").forEach((x) => x.classList.toggle("selected", !!c && x.dataset.id === c.id));
    this.refresh();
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
    for (const f of F) { const v = $("#f-" + f).value.trim(); if (v) d[f] = f === "rtsp_port" ? +v : v; }
    d.audio = $("#f-audio").checked;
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
    else if (this.saved) { st.className = "form-state ok"; st.textContent = "✓ Gemt – kameraet optager"; }
    else { st.className = "form-state muted"; st.textContent = c ? "Ingen ændringer" : ""; }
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
      let ok = true;
      if (d.enabled !== false) ok = await this.runTest("test-save");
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
      await this.load();
      Video.refreshCameras();
    } catch (e) {
      this.show({ ok: false, error: "Kunne ikke gemme: " + e.message });
    } finally {
      if (session === this.session) this.setBusy(null);
    }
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
const Status = {
  async load() {
    const [st, cams] = await Promise.all([api("api/status"), api("api/cameras")]);
    CAMERAS = cams;
    const d = st.disk;
    const days = cams.reduce((m, c) => c.first ? Math.min(m, c.first) : m, Infinity);
    const html = [];
    html.push(`<div class="card"><strong>Lager</strong> ${st.storage} – ${d.ok ? `<span class="ok">OK</span>` : `<span class="bad">IKKE TILGÆNGELIGT</span>`}<br>
      ${fmtBytes(d.used)} af ${fmtBytes(d.total)} brugt (${d.percent} %), ${fmtBytes(d.free)} fri.
      Slettes ved ${st.max_disk_percent} % eller efter ${st.retention_days} dage.
      ${isFinite(days) ? `Ældste optagelse: ${new Date(days * 1000).toLocaleString("da-DK")}` : ""}
      <div class="bar"><div style="width:${d.percent}%"></div></div></div>`);
    html.push(`<div class="card"><strong>Home Assistant-hændelser</strong> ${st.events.connected ? `<span class="ok">forbundet</span>` : `<span class="bad">ikke forbundet</span>`}
      – ${st.events.entities.length} entiteter${st.events.last_error ? ` – ${st.events.last_error}` : ""}</div>`);
    html.push(`<table><tr><th>Kamera</th><th>Forbindelse</th><th>Optager</th><th>Seneste segment</th><th>Gemt</th><th>Fejl</th></tr>`);
    for (const c of cams) {
      const r = c.recorder;
      const age = c.last ? Date.now() / 1000 - c.last : null;
      const ok = r.state === "recording" && age != null && age < 300;
      const k = c.check;
      const conn = !k ? `<span class="muted">tester…</span>` : k.ok
        ? `<span class="ok">✅ ${k.codec.toUpperCase()} ${k.width}×${k.height}</span>${k.sub && !k.sub.ok ? `<br><span class="bad">substream: ${k.sub.error}</span>` : ""}`
        : `<span class="bad">❌ ${k.error}</span>`;
      html.push(`<tr><td>${c.name}<br><span class="muted">${c.host} · ${c.record}</span></td><td>${conn}</td>
        <td class="${r.state === "off" ? "muted" : ok ? "ok" : "bad"}">${r.state}${r.restarts ? ` (${r.restarts} genstarter)` : ""}${r.cached_segments > 1 ? `<br>${r.cached_segments} i cache` : ""}</td>
        <td>${c.last ? new Date(c.last * 1000).toLocaleString("da-DK") : "–"}</td>
        <td>${fmtBytes(c.bytes)}<br><span class="muted">${c.segments} segmenter</span></td>
        <td class="muted">${r.last_error || ""}</td></tr>`);
    }
    html.push(`</table><p class="muted">hassnvr ${st.version}</p>`);
    $("#status").innerHTML = html.join("");
  },
};

/* ---------------- boot ---------------- */
(async function boot() {
  CAMERAS = await api("api/cameras").catch(() => []);
  Video.init();
  Events.init();
  Cams.init();
  let view = (location.hash || "#video").slice(1);
  if (["live", "playback"].includes(view)) view = "video";
  if (!["video", "events", "cameras", "status"].includes(view)) view = "video";
  show(view === "video" && !CAMERAS.length ? "cameras" : view);
})();

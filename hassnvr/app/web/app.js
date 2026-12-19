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
  if (view === "live") Live.start(); else Live.stop();
  if (view === "live" && !CAMERAS.length) { show("cameras"); return; }
  if (view === "events") Events.load();
  if (view === "status") Status.load();
  if (view === "cameras") Cams.load();
  if (view === "playback") Playback.resize();
  history.replaceState(null, "", "#" + view);
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));
setInterval(() => { $("#clock").textContent = new Date().toLocaleString("da-DK"); }, 1000);

/* ---------------- live ---------------- */
const Live = {
  running: false,
  start() {
    if (this.running) return;
    this.running = true;
    const cols = +$("#live-cols").value || Math.min(4, Math.ceil(Math.sqrt(CAMERAS.length || 1)));
    $("#wall").style.setProperty("--cols", cols);
    const wall = $("#wall");
    wall.innerHTML = "";
    for (const c of CAMERAS) {
      const vs = document.createElement("video-stream");
      vs.mode = "mse";
      vs.background = false;
      const tile = el("div", { class: "tile", title: c.name, onclick: () => this.open(c) },
        vs, el("div", { class: "name" }, c.name),
        el("div", { class: "rec" + (c.recorder.state === "recording" ? " on" : ""), title: "Optager: " + c.recorder.state }));
      wall.append(tile);
      vs.src = wsUrl(c.live);
    }
  },
  stop() {
    this.running = false;
    $("#wall").innerHTML = "";
    $("#single-video").innerHTML = "";
    $("#single").classList.add("hidden");
    $("#wall").classList.remove("hidden");
  },
  open(c) {
    $("#wall").innerHTML = "";
    $("#wall").classList.add("hidden");
    $("#single").classList.remove("hidden");
    $("#single-name").textContent = c.name;
    const vs = document.createElement("video-stream");
    vs.mode = "mse";
    $("#single-video").innerHTML = "";
    $("#single-video").append(vs);
    vs.src = wsUrl(c.main);
    $("#single-play").onclick = () => Playback.openAt(c.id, Date.now() / 1000 - 300);
    this.current = c;
  },
};
$("#single-back").onclick = () => { $("#single-video").innerHTML = ""; $("#single").classList.add("hidden"); $("#wall").classList.remove("hidden"); Live.running = false; Live.start(); };
$("#live-cols").onchange = () => { Live.running = false; Live.start(); };

/* ---------------- playback ---------------- */
const Playback = {
  cam: null, day: localMidnight(Date.now() / 1000), segs: [], events: [],
  view: [0, 86400], cur: null, seg: null, playing: false, rate: 1,
  vids: [$("#v0"), $("#v1")], active: 0, preloaded: null,

  refreshCameras() {
    const sel = $("#pb-camera");
    sel.innerHTML = "";
    for (const c of CAMERAS) sel.append(el("option", { value: c.id }, c.name));
    if (!CAMERAS.some((c) => c.id === this.cam)) this.cam = CAMERAS[0] && CAMERAS[0].id;
    if (this.cam) sel.value = this.cam;
  },

  init() {
    const sel = $("#pb-camera");
    this.refreshCameras();
    sel.onchange = () => { this.cam = sel.value; this.reload(true); };
    $("#pb-date").value = dateInputValue(this.day);
    $("#pb-date").onchange = () => { const [y, m, d] = $("#pb-date").value.split("-").map(Number); this.day = new Date(y, m - 1, d).getTime() / 1000; this.reload(true); };
    $("#pb-prevday").onclick = () => this.shiftDay(-1);
    $("#pb-nextday").onclick = () => this.shiftDay(1);
    $("#pb-zoom").onchange = () => this.zoom(+$("#pb-zoom").value);
    $("#pb-play").onclick = () => this.toggle();
    $("#pb-back").onclick = () => this.seek((this.cur ?? this.day) - 10);
    $("#pb-fwd").onclick = () => this.seek((this.cur ?? this.day) + 10);
    $("#pb-prevev").onclick = () => this.jumpEvent(-1);
    $("#pb-nextev").onclick = () => this.jumpEvent(1);
    $("#pb-speed").onchange = () => { this.rate = +$("#pb-speed").value; this.vids.forEach((v) => (v.playbackRate = this.rate)); };
    $("#pb-mute").onclick = () => { const m = !this.vids[0].muted; this.vids.forEach((v) => (v.muted = m)); $("#pb-mute").textContent = m ? "🔇" : "🔊"; };
    $("#pb-download").onclick = () => { if (this.seg) { const a = el("a", { href: "rec/" + this.seg.path, download: `${this.cam}-${this.seg.path.split("/").slice(-2).join("_")}` }); a.click(); } };
    $("#pb-live").onclick = () => { const c = CAMERAS.find((x) => x.id === this.cam); show("live"); if (c) Live.open(c); };
    const cv = $("#timeline");
    cv.addEventListener("click", (e) => this.seek(this.xToTime(e.offsetX)));
    cv.addEventListener("mousemove", (e) => { this.hover = this.xToTime(e.offsetX); this.draw(); });
    cv.addEventListener("mouseleave", () => { this.hover = null; this.draw(); });
    cv.addEventListener("wheel", (e) => { e.preventDefault(); const span = this.view[1] - this.view[0]; this.zoom(Math.max(300, Math.min(86400, span * (e.deltaY > 0 ? 1.5 : 1 / 1.5))), this.xToTime(e.offsetX)); }, { passive: false });
    for (const v of this.vids) {
      v.addEventListener("timeupdate", () => { if (v === this.vids[this.active]) this.onTime(); });
      v.addEventListener("ended", () => { if (v === this.vids[this.active]) this.next(); });
      v.addEventListener("play", () => { if (v === this.vids[this.active]) this.setPlaying(true); });
      v.addEventListener("pause", () => { if (v === this.vids[this.active] && !v.ended) this.setPlaying(false); });
      v.addEventListener("error", () => { if (v === this.vids[this.active]) { console.warn("video error", v.error); this.next(); } });
    }
    document.addEventListener("keydown", (e) => {
      if (!$("#view-playback").classList.contains("active") || e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
      if (e.code === "Space") { e.preventDefault(); this.toggle(); }
      else if (e.code === "ArrowLeft") this.seek((this.cur ?? this.day) - (e.shiftKey ? 60 : 10));
      else if (e.code === "ArrowRight") this.seek((this.cur ?? this.day) + (e.shiftKey ? 60 : 10));
      else if (e.code === "PageUp") this.jumpEvent(-1);
      else if (e.code === "PageDown") this.jumpEvent(1);
    });
    window.addEventListener("resize", () => this.resize());
    $("#legend").innerHTML = "";
    for (const [n, c] of [["Optaget", "var(--rec)"], ["Person", "var(--person)"], ["Køretøj", "var(--vehicle)"], ["Dyr", "var(--animal)"], ["Andet", "var(--other)"]])
      $("#legend").append(el("span", {}, el("i", { style: `background:${c}` }), n));
    setInterval(() => { if ($("#view-playback").classList.contains("active") && this.day + 86400 > Date.now() / 1000) this.reload(false); }, 30000);
  },

  shiftDay(d) { const dt = new Date(this.day * 1000); dt.setDate(dt.getDate() + d); this.day = dt.getTime() / 1000; $("#pb-date").value = dateInputValue(this.day); this.reload(true); },

  async reload(resetView) {
    if (!this.cam) return;
    if (resetView) { this.view = [this.day, this.day + 86400]; $("#pb-zoom").value = "86400"; }
    const [segs, evs] = await Promise.all([
      api("api/segments", { camera: this.cam, start: this.day - 3600, end: this.day + 86400 + 3600 }),
      api("api/events", { camera: this.cam, start: this.day, end: this.day + 86400, limit: 2000 }),
    ]);
    this.segs = segs;
    this.events = evs.sort((a, b) => a.start - b.start);
    this.renderEvents();
    this.resize();
  },

  async openAt(camId, t) {
    show("playback");
    this.cam = camId; $("#pb-camera").value = camId;
    this.day = localMidnight(t); $("#pb-date").value = dateInputValue(this.day);
    await this.reload(true);
    this.zoom(3600, t);
    this.seek(t, true);
  },

  renderEvents() {
    const list = $("#pb-evlist");
    list.innerHTML = "";
    $("#pb-evcount").textContent = `(${this.events.length})`;
    for (const ev of [...this.events].reverse()) {
      const img = ev.snapshot ? el("img", { src: "rec/" + ev.snapshot, loading: "lazy" }) : el("div", { class: "noimg" });
      const row = el("div", { class: "evrow", onclick: () => this.seek(ev.start - 3, true) }, img,
        el("div", {}, el("div", {}, el("span", { class: "badge", style: `background:${labelColor(ev.label)}` }, ev.label)),
          el("div", {}, fmtTime(ev.start)), el("div", { class: "muted" }, ev.end ? fmtDur(ev.end - ev.start) : "igangværende")));
      row.dataset.start = ev.start;
      list.append(row);
    }
  },

  zoom(span, center) {
    const c = center ?? this.cur ?? (this.view[0] + this.view[1]) / 2;
    let a = c - span / 2;
    a = Math.max(this.day - 3600, Math.min(a, this.day + 86400 + 3600 - span));
    this.view = [a, a + span];
    const opt = [...$("#pb-zoom").options].map((o) => +o.value).reduce((p, v) => Math.abs(v - span) < Math.abs(p - span) ? v : p);
    $("#pb-zoom").value = String(opt);
    this.draw();
  },

  resize() {
    const cv = $("#timeline");
    const w = cv.clientWidth || 800;
    cv.width = w * devicePixelRatio; cv.height = 70 * devicePixelRatio;
    this.draw();
  },

  xToTime(x) { const cv = $("#timeline"); return this.view[0] + (x / cv.clientWidth) * (this.view[1] - this.view[0]); },

  draw() {
    const cv = $("#timeline"); const ctx = cv.getContext("2d");
    const W = cv.clientWidth, H = 70, r = devicePixelRatio;
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const [a, b] = this.view; const span = b - a;
    const X = (t) => ((t - a) / span) * W;
    // ticks
    const step = span > 43200 ? 3600 : span > 10800 ? 1800 : span > 3600 ? 600 : span > 1200 ? 300 : 60;
    ctx.fillStyle = cssVar("var(--muted)"); ctx.font = "11px system-ui"; ctx.strokeStyle = cssVar("var(--line)");
    const first = Math.ceil(a / step) * step;
    for (let t = first; t <= b; t += step) {
      const x = Math.round(X(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H - 16); ctx.stroke();
      const d = new Date(t * 1000);
      if (step >= 3600 && d.getHours() % 2) continue;
      ctx.fillText(`${pad(d.getHours())}:${pad(d.getMinutes())}`, x + 2, H - 4);
    }
    // recordings
    ctx.fillStyle = cssVar("var(--rec)");
    for (const s of this.segs) { if (s.end < a || s.start > b) continue; ctx.fillRect(X(s.start), 8, Math.max(1, X(s.end) - X(s.start) + 0.5), 22); }
    // events
    for (const ev of this.events) {
      const e = ev.end || Date.now() / 1000;
      if (e < a || ev.start > b) continue;
      ctx.fillStyle = cssVar(labelColor(ev.label));
      ctx.fillRect(X(ev.start), 32, Math.max(3, X(e) - X(ev.start)), 18);
    }
    // now marker
    const now = Date.now() / 1000;
    if (now > a && now < b) { ctx.fillStyle = "#ffffff55"; ctx.fillRect(X(now), 0, 1, H - 16); }
    // hover
    if (this.hover != null) {
      ctx.fillStyle = "#ffffff88"; ctx.fillRect(X(this.hover), 0, 1, H - 16);
      ctx.fillStyle = "#fff"; ctx.fillText(fmtTime(this.hover), Math.min(X(this.hover) + 4, W - 54), 12);
    }
    // playhead
    if (this.cur != null && this.cur >= a && this.cur <= b) {
      ctx.fillStyle = cssVar("var(--accent)"); ctx.fillRect(X(this.cur) - 1, 0, 2, H - 16);
    }
  },

  segAt(t) { return this.segs.find((s) => s.start <= t && t < s.end) || null; },
  segAfter(t) { return this.segs.find((s) => s.start >= t - 0.5) || null; },

  async seek(t, autoplay) {
    if (!this.segs.length || t < this.day - 3600 || t > this.day + 86400 + 3600) {
      const d = localMidnight(t);
      if (d !== this.day) { this.day = d; $("#pb-date").value = dateInputValue(d); await this.reload(true); }
    }
    let s = this.segAt(t);
    if (!s) { s = this.segAfter(t); if (s) t = s.start; }
    if (!s) { this.cur = t; this.draw(); this.updateTime(); $("#pb-empty").textContent = "Ingen optagelse her"; $("#pb-empty").classList.remove("hidden"); return; }
    const play = autoplay || this.playing;
    this.load(s, t - s.start, play);
    if (t < this.view[0] || t > this.view[1]) this.zoom(this.view[1] - this.view[0], t);
  },

  load(s, offset, play) {
    $("#pb-empty").classList.add("hidden");
    const v = this.vids[this.active];
    const other = this.vids[1 - this.active];
    if (this.preloaded && this.preloaded.seg === s) {
      // swap to the preloaded element
      other.currentTime = offset;
      other.playbackRate = this.rate;
      other.classList.remove("hidden"); v.classList.add("hidden"); v.pause();
      this.active = 1 - this.active; this.preloaded = null;
      if (play) other.play().catch(() => {});
    } else {
      this.preloaded = null;
      v.src = "rec/" + s.path;
      v.playbackRate = this.rate;
      const onMeta = () => { v.removeEventListener("loadedmetadata", onMeta); v.currentTime = Math.max(0, offset); v.playbackRate = this.rate; if (play) v.play().catch(() => {}); };
      v.addEventListener("loadedmetadata", onMeta);
    }
    this.seg = s; this.cur = s.start + offset;
    this.draw(); this.updateTime(); this.highlight();
  },

  onTime() {
    const v = this.vids[this.active];
    if (!this.seg) return;
    this.cur = this.seg.start + v.currentTime;
    this.updateTime(); this.draw(); this.highlight();
    // preload next segment when close to the end
    const remain = (v.duration || 0) - v.currentTime;
    if (remain < 8 && !this.preloaded) {
      const n = this.segAfter(this.seg.end - 1);
      if (n && n !== this.seg) {
        const o = this.vids[1 - this.active];
        o.src = "rec/" + n.path; o.preload = "auto"; o.load();
        this.preloaded = { seg: n };
      }
    }
  },

  async next() {
    if (!this.seg) return;
    let n = this.segAfter(this.seg.end - 1);
    if (n === this.seg) n = this.segs[this.segs.indexOf(this.seg) + 1] || null;
    if (!n) { await this.reload(false); n = this.segs.find((s) => s.start > this.seg.start) || null; }
    if (n) this.load(n, 0, true); else this.setPlaying(false);
  },

  toggle() {
    const v = this.vids[this.active];
    if (!this.seg) { const last = this.segs[this.segs.length - 1]; if (last) this.seek(Math.max(this.day, last.end - 300), true); return; }
    if (v.paused) v.play().catch(() => {}); else v.pause();
  },

  setPlaying(p) { this.playing = p; $("#pb-play").textContent = p ? "⏸" : "▶"; },

  jumpEvent(dir) {
    if (!this.events.length) return;
    const t = this.cur ?? (dir > 0 ? this.day : this.day + 86400);
    const evs = this.events;
    const target = dir > 0 ? evs.find((e) => e.start > t + 4) : [...evs].reverse().find((e) => e.start < t - 4);
    if (target) this.seek(target.start - 3, true);
  },

  updateTime() { $("#pb-time").textContent = this.cur ? `${fmtDate(this.cur)}  ${fmtTime(this.cur)}` : "--:--:--"; },

  highlight() {
    if (this.cur == null) return;
    let best = null;
    for (const r of $("#pb-evlist").children) {
      const ev = this.events.find((e) => e.start == r.dataset.start);
      const on = ev && this.cur >= ev.start - 5 && this.cur <= (ev.end || ev.start) + 5;
      r.classList.toggle("current", !!on);
      if (on && !best) best = r;
    }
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
      grid.append(el("div", { class: "evcard", onclick: () => Playback.openAt(ev.camera, ev.start - 3) }, img,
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
      Playback.refreshCameras();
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
    try { await post("api/config/cameras/" + encodeURIComponent(c.id), null, "DELETE"); this.busyState = null; this.baseline = this.snapshot(); this.close(); await this.load(); Playback.refreshCameras(); }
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
  CAMERAS = await api("api/cameras");
  Playback.init();
  Events.init();
  Cams.init();
  const view = (location.hash || "#live").slice(1);
  show(["live", "playback", "events", "cameras", "status"].includes(view) ? view : "live");
  if (view === "playback") Playback.reload(true);
  else Playback.reload(true).catch(() => {});
})();

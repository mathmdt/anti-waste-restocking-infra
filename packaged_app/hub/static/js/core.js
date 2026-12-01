/* Popote Control Room: the core. Polls the hub, keeps the shared state, decides what each panel shows.

   A panel is LIVE when its service answers /health, PREVIEW when the Preview switch is on (the
   simulation stands in), otherwise a card says "not built yet: session N" (or "down", "waiting").
   Panels are small modules: Room.panel(name, {init(el), mode(m)}) and Room.on("sim" | "status", fn). */
"use strict";

const PANEL_SERVICE = {restock: "restock", customers: "churn", map: "route", phone: "notify", orders: "orders",
                       chat: "talk", search: "find", cloud: null, system: null};
const PANEL_INFO = {
  restock: {session: 3, icon: "basket", text: "Tomorrow's fresh order: model vs fallback, share of fallback orders, pipeline runs.",
            call: "GET /dashboard"},
  customers: {session: 1, icon: "people", text: "Churn risk and segment of every customer, from your churn service.",
              call: "GET /customers/{id}/risk"},
  map: {session: 3, icon: "map", text: "Shortest paths and live ETAs from your route service, drawn on the city.",
        call: "GET /eta/{order_id}"},
  phone: {session: 3, icon: "phone", text: "\u201cInes, your courier is 6 min away\u201d: push notifications from notify.",
          call: "GET /notifications?customer_id="},
  orders: {session: 4, icon: "queue", text: "Every order as events: queued, dispatched, retried, dead letters.",
           call: "GET /events?since="},
  chat: {session: 5, icon: "chat", text: "\u201cWhere is my order?\u201d answered by your own small LLM, with tools.",
         call: "POST /chat"},
  search: {session: 6, icon: "search", text: "\u201cSomething for a vegan raclette\u201d: search by meaning, not spelling.",
           call: "GET /search?q="},
  cloud: {session: 7, icon: "cloud", text: "Which box runs where, laptop or Google Cloud, and what it costs.",
          call: "/health \u2192 where, cost_eur_per_hour"},
};
const ICONS = {  // tiny line icons (SVG paths, 24x24)
  basket: "M3 9h18l-2 11H5zM8 9l4-6 4 6M9 13v4M15 13v4",
  people: "M8 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm8 1a3 3 0 1 0 0-6M2 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 14c3 0 6 2 6 6",
  map: "M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2zM9 4v14M15 6v14",
  phone: "M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM10 18h4",
  queue: "M4 6h16M4 12h10M4 18h13M18 10l3 2-3 2",
  chat: "M4 5h16v11H9l-5 4zM8 10h8M8 13h5",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L21 21",
  cloud: "M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1A3.5 3.5 0 0 0 7 18z",
};

const Room = {
  config: null, status: null, sim: null, services: {}, preview: false, followed: null,
  panels: {}, modes: {}, listeners: {},
  on(evt, fn) { (this.listeners[evt] = this.listeners[evt] || []).push(fn); },
  emit(evt, data) { (this.listeners[evt] || []).forEach(fn => { try { fn(data); } catch (e) { console.error(e); } }); },
  panel(name, mod) { this.panels[name] = mod; },
  mode(name) { return this.modes[name] || "off"; },
  customer(id) { return (this.customerIndex || {})[id]; },
};

/* ---------- small DOM helpers (textContent only: service answers are never parsed as HTML) ---------- */
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}
const SVGNS = "http://www.w3.org/2000/svg";
function svg(tag, attrs, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function icon(name, size) {
  const s = svg("svg", {viewBox: "0 0 24 24", width: size || 22, height: size || 22, class: "icon"});
  svg("path", {d: ICONS[name], fill: "none", stroke: "currentColor", "stroke-width": 1.7,
               "stroke-linecap": "round", "stroke-linejoin": "round"}, s);
  return s;
}
function fmtMs(ms) {
  if (ms === null || ms === undefined) return "\u2013";
  if (ms >= 1000) return (ms / 1000).toFixed(2) + " s";
  if (ms >= 100) return Math.round(ms) + " ms";
  if (ms >= 10) return ms.toFixed(0) + " ms";
  return ms.toFixed(1) + " ms";
}
async function getJSON(url, opts) {
  const r = await fetch(url, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.detail || r.statusText), {status: r.status, body});
  return body;
}
function postJSON(url, body) {
  return getJSON(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
}
function initials(name) { return (name || "?").split(" ").map(w => w[0]).join("").slice(0, 2).toUpperCase(); }
function sessionLabel(n) { return n ? `Session ${n} \u00b7 ${(Room.config.sessions || {})[n] || ""}` : ""; }

/* ---------- panel states ---------- */
function panelState(name) {
  if (name === "system" || name === "traffic") return "live";   // the hub's own panels
  if (name === "cloud") {
    const away = Object.values(Room.services).some(s => s.state === "up" && s.health && s.health.where && s.health.where !== "laptop");
    return away ? "live" : Room.preview ? "preview" : "todo";
  }
  const s = Room.services[PANEL_SERVICE[name]];
  if (s && s.state === "up") return "live";
  if (Room.preview && name !== "customers") return "preview";
  if (s && s.configured) return s.state;   // "down" or "starting"
  return "todo";
}

const PILL = {live: "live", preview: "preview", todo: "not built yet", down: "down", starting: "waiting"};

function cover(name, state) {
  const info = PANEL_INFO[name];
  const svcName = PANEL_SERVICE[name];
  const s = Room.services[svcName] || {};
  const c = el("div", "cover-card");
  const badge = el("div", "cover-icon");
  badge.appendChild(icon(info.icon, 30));
  c.appendChild(badge);
  if (state === "down") {
    c.appendChild(el("h3", "", `${svcName} is not answering`));
    c.appendChild(el("p", "", "The rest of the room goes on. Look at its logs:"));
    c.appendChild(el("code", "", `docker compose logs ${svcName} --tail 20`));
    if (s.error) c.appendChild(el("p", "cover-err", s.error.slice(0, 140)));
  } else if (state === "starting") {
    c.appendChild(el("h3", "", `Waiting for ${svcName}\u2026`));
    c.appendChild(el("p", "", "It is configured but has not answered /health yet."));
    c.appendChild(el("div", "spinner"));
  } else {
    c.appendChild(el("h3", "", "Not built yet"));
    c.appendChild(el("span", "chip chip-session", sessionLabel(info.session)));
    c.appendChild(el("p", "", info.text));
    c.appendChild(el("code", "", info.call));
  }
  return c;
}

function applyStates() {
  for (const sec of document.querySelectorAll(".panel")) {
    const name = sec.dataset.panel;
    const state = panelState(name);
    const was = sec.dataset.state;
    if (was === state && state !== "down") continue;
    sec.dataset.state = state;
    sec.querySelector(".pill").textContent = PILL[state];
    const cv = sec.querySelector(".cover");
    cv.textContent = "";
    if (!["live", "preview"].includes(state)) cv.appendChild(cover(name, state));
    const m = ["live", "preview"].includes(state) ? state : "off";
    if (Room.modes[name] !== m) {
      Room.modes[name] = m;
      const mod = Room.panels[name];
      if (mod && mod.mode) mod.mode(m);
    }
  }
}

/* ---------- header ---------- */
const COUNTERS = [
  ["orders", "orders today"], ["in_delivery", "on the way"], ["waiting", "being packed"],
  ["couriers", "couriers busy"], ["avg_delivery_min", "door to door"], ["late_pct", "late"],
];
function buildHeader() {
  const box = document.getElementById("counters");
  for (const [k, label] of COUNTERS) {
    const t = el("div", "counter");
    t.dataset.k = k;
    t.appendChild(el("b", "", "\u2013"));
    t.appendChild(el("span", "", label));
    box.appendChild(t);
  }
  const ses = document.getElementById("sessions");
  for (let n = 1; n <= 8; n++) {
    const d = el("span", "ses", "S" + n);
    d.dataset.n = n;
    d.title = sessionLabel(n);
    ses.appendChild(d);
  }
  const pv = document.getElementById("preview");
  pv.checked = Room.preview;
  pv.addEventListener("change", () => {
    Room.preview = pv.checked;
    localStorage.setItem("popote.preview", Room.preview ? "1" : "0");
    applyStates();
  });
}
function renderHeader(snap) {
  document.getElementById("clock").textContent = snap.clock;
  document.getElementById("day").textContent = snap.day;
  document.getElementById("speed").textContent = "\u00d7" + snap.speed;
  const c = snap.counters;
  const values = {orders: c.orders, in_delivery: c.in_delivery, waiting: c.waiting,
                  couriers: `${c.couriers_busy}/${c.couriers_total}`,
                  avg_delivery_min: c.avg_delivery_min === null ? "\u2013" : Math.round(c.avg_delivery_min) + " min",
                  late_pct: Math.round(c.late_pct) + "%"};
  for (const t of document.querySelectorAll(".counter")) {
    const b = t.querySelector("b");
    const v = String(values[t.dataset.k]);
    if (b.textContent !== v) {
      b.textContent = v;
      t.classList.remove("bump");
      void t.offsetWidth;
      t.classList.add("bump");
    }
    if (t.dataset.k === "late_pct") t.classList.toggle("warn", c.late_pct > 15);
  }
}
function renderSessions() {
  const up = n => Room.services[n] && Room.services[n].state === "up";
  const churn = Room.services.churn;
  const lit = {1: up("churn"), 2: up("churn") && churn.health && churn.health.session >= 2,
               3: up("route") || up("notify"), 4: up("orders"), 5: up("talk"), 6: up("find"),
               7: panelState("cloud") === "live"};
  lit[8] = [1, 2, 3, 4, 5, 6, 7].every(n => lit[n]);
  for (const d of document.querySelectorAll(".ses")) d.classList.toggle("on", !!lit[d.dataset.n]);
}

/* ---------- polling ---------- */
async function pollStatus() {
  try {
    Room.status = await getJSON("/api/status");
    Room.services = {};
    for (const s of Room.status.services) Room.services[s.name] = s;
    document.body.classList.remove("hub-lost");
  } catch (e) {
    document.body.classList.add("hub-lost");
  }
  applyStates();
  renderSessions();
  Room.emit("status", Room.status);
}
function openStream() {
  const es = new EventSource("/api/sim/stream");
  es.onmessage = ev => {
    Room.sim = JSON.parse(ev.data);
    renderHeader(Room.sim);
    Room.emit("sim", Room.sim);
  };
  es.onerror = () => document.body.classList.add("hub-lost");
  es.onopen = () => document.body.classList.remove("hub-lost");
}

Room.start = async function () {
  Room.preview = new URLSearchParams(location.search).has("preview") || localStorage.getItem("popote.preview") === "1";
  Room.config = await getJSON("/api/config");
  const idx = await getJSON("/api/world/customer_index");
  Room.customerIndex = {};
  for (const [id, name, district, store] of idx) Room.customerIndex[id] = {id, name, district, store};
  buildHeader();
  for (const sec of document.querySelectorAll(".panel")) {
    const body = sec.querySelector(".pbody");
    const live = el("div", "live");
    const cv = el("div", "cover");
    body.appendChild(live);
    body.appendChild(cv);
    const mod = Room.panels[sec.dataset.panel];
    if (mod && mod.init) mod.init(live, sec);
  }
  openStream();
  await pollStatus();
  setInterval(pollStatus, 2000);
};

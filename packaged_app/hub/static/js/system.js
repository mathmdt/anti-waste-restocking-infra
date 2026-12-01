/* System panel: every service of the course, one row each. Health (the dot), p50 and p95 of real
   requests over the last minute (from each service's /metrics), a 3-minute p95 sparkline (log
   scale: 1 ms and 1 s fit on the same line), requests per minute, errors, and the log tail. */
"use strict";
(function () {
  const S = {selected: "churn"};
  const LMIN = Math.log10(0.5), LMAX = Math.log10(5000);

  function spark(history) {
    const W = 120, H = 28;
    const root = svg("svg", {viewBox: `0 0 ${W} ${H}`, class: "spark", preserveAspectRatio: "none"});
    const y = ms => H - 3 - (Math.log10(Math.max(0.5, Math.min(5000, ms))) - LMIN) / (LMAX - LMIN) * (H - 6);
    svg("line", {x1: 0, x2: W, y1: y(100), y2: y(100), class: "spark-ref"}, root);
    for (const [key, cls] of [["p50_ms", "spark-p50"], ["p95_ms", "spark-p95"]]) {
      const vals = (history && history[key]) || [];
      const n = 90;
      let d = "", pen = false;
      const dots = [];
      vals.forEach((v, i) => {
        const x = (W * (n - vals.length + i) / (n - 1)).toFixed(1);
        if (v === null || v === undefined) { pen = false; return; }
        const nextMissing = vals[i + 1] === null || vals[i + 1] === undefined;
        if (!pen && nextMissing) dots.push([x, y(v).toFixed(1)]);   // a lone point: draw a dot
        d += (pen ? "L" : "M") + x + "," + y(v).toFixed(1);
        pen = true;
      });
      if (d) svg("path", {d, class: cls}, root);
      if (cls === "spark-p95") for (const [x, yy] of dots) svg("circle", {cx: x, cy: yy, r: 1.8, class: "spark-dot"}, root);
    }
    const last = ((history && history.p95_ms) || []).filter(v => v !== null).slice(-1)[0];
    root.classList.add(last > 200 ? "slow" : "fast");
    return root;
  }

  function cell(cls, text) { return el("span", "c " + cls, text); }

  function serviceRow(s) {
    const r = el("div", "srow st-" + s.state);
    const name = el("div", "c c-name");
    name.appendChild(el("i", "dot"));
    const t = el("div");
    t.appendChild(el("b", "", s.name));
    t.appendChild(el("small", "", s.role));
    name.appendChild(t);
    r.appendChild(name);
    if (s.state === "todo") {
      const n = el("span", "c c-todo");
      n.appendChild(el("span", "chip chip-session", "not built yet \u00b7 " + sessionLabel(s.session)));
      r.appendChild(n);
      return r;
    }
    const m = s.metrics || {};
    r.appendChild(cell("c-num", fmtMs(m.p50_ms)));
    r.appendChild(cell("c-num" + ((m.p95_ms || 0) > 200 ? " slow" : ""), fmtMs(m.p95_ms)));
    const sp = el("span", "c c-spark");
    sp.appendChild(spark(s.history));
    r.appendChild(sp);
    r.appendChild(cell("c-num", m.requests_last_window ?? "\u2013"));
    r.appendChild(cell("c-num" + (m.errors ? " warn" : ""), m.errors ?? "\u2013"));
    const notes = [];
    if (s.state === "down") notes.push("not answering");
    if (s.state === "starting") notes.push("starting\u2026");
    if (m.cache_hit_rate !== null && m.cache_hit_rate !== undefined) notes.push(`cache ${Math.round(m.cache_hit_rate * 100)}%`);
    if (m.in_flight !== undefined) notes.push(`${m.in_flight} in flight`);
    if (m.queue_depth !== null && m.queue_depth !== undefined) notes.push(`queue ${m.queue_depth}`);
    if (s.health && s.health.where && s.health.where !== "laptop") notes.push(s.health.where);
    r.appendChild(cell("c-note", notes.join(" \u00b7 ")));
    r.addEventListener("click", () => { S.selected = s.name; render(); });
    if (S.selected === s.name) r.classList.add("sel");
    return r;
  }

  function depRow(d) {
    const r = el("div", "srow dep st-" + (d.ok ? "up" : "down"));
    const name = el("div", "c c-name");
    name.appendChild(el("i", "dot"));
    const t = el("div");
    t.appendChild(el("b", "", d.name));
    t.appendChild(el("small", "", d.detail || ""));
    name.appendChild(t);
    r.appendChild(name);
    return r;
  }

  function render() {
    if (!Room.status) return;
    S.rows.textContent = "";
    const hub = Room.status.hub;
    const h = el("div", "srow st-up");
    const name = el("div", "c c-name");
    name.appendChild(el("i", "dot"));
    const t = el("div");
    t.appendChild(el("b", "", "hub"));
    t.appendChild(el("small", "", "Control Room + simulation (provided)"));
    name.appendChild(t);
    h.appendChild(name);
    h.appendChild(cell("c-note wide", `Popote ${hub.sim_clock} \u00b7 ${hub.proxied} calls forwarded \u00b7 ${hub.proxy_errors} failed`));
    S.rows.appendChild(h);
    const todo = [];
    for (const s of Room.status.services) {
      if (s.state === "todo") { todo.push(s); continue; }
      S.rows.appendChild(serviceRow(s));
      for (const d of (s.metrics && s.metrics.deps) || []) S.rows.appendChild(depRow(d));
    }
    if (todo.length) {
      const t = el("div", "srow todo-line");
      t.appendChild(el("span", "todo-label", "not built yet"));
      const chips = el("span", "todo-chips");
      for (const s of todo) {
        const c = el("span", "chip", `${s.name} \u00b7 S${s.session}`);
        c.title = `${s.role}: ${sessionLabel(s.session)}`;
        chips.appendChild(c);
      }
      t.appendChild(chips);
      S.rows.appendChild(t);
    }
    renderLogs();
  }

  function renderLogs() {
    const withLogs = Room.status.services.filter(s => s.metrics && s.metrics.logs);
    S.tabs.textContent = "";
    for (const s of withLogs) {
      const b = el("button", s.name === S.selected ? "on" : "", s.name);
      b.addEventListener("click", () => { S.selected = s.name; render(); });
      S.tabs.appendChild(b);
    }
    const s = withLogs.find(x => x.name === S.selected) || withLogs[0];
    S.log.textContent = "";
    if (!s) { S.log.appendChild(el("div", "ll muted", "no logs yet")); return; }
    for (const line of s.metrics.logs.slice(-5)) {
      let cls = "ll";
      if (/503|FAILED|unavailable|error/i.test(line)) cls += " bad";
      else if (/\bcache\b/.test(line)) cls += " hit";
      else if (/\blegacy\b|"from": "db"/.test(line)) cls += " miss";
      S.log.appendChild(el("div", cls, line));
    }
  }

  Room.panel("system", {
    init(live) {
      const head = el("div", "srow shead");
      for (const [cls, text] of [["c-name", "service"], ["c-num", "p50"], ["c-num", "p95"], ["c-spark", "p95 \u00b7 3 min"],
                                 ["c-num", "req/min"], ["c-num", "errors"], ["c-note", ""]]) head.appendChild(cell(cls, text));
      live.appendChild(head);
      S.rows = el("div", "srows");
      live.appendChild(S.rows);
      const logs = el("div", "logs");
      S.tabs = el("div", "log-tabs");
      logs.appendChild(S.tabs);
      S.log = el("div", "log");
      logs.appendChild(S.log);
      live.appendChild(logs);
      Room.on("status", render);
    },
  });
})();

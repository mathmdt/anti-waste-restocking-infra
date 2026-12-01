/* Restock panel (anti-waste restocking): what the dashboard must show, from restock's GET /dashboard
   (through the hub's forwarding, /api/svc/restock/dashboard; restock reads Postgres):
     - model vs fallback on the last 8 weeks: EUR thrown, missing units per 100 orders, total cost
     - share of fallback orders among the orders sent
     - status and duration of the last pipeline run, and the runs before it
     - tonight's order per store: model or fallback, sent or not */
"use strict";
(function () {
  const S = {};
  const CAT = {bread: "Bread", fruit_veg: "Fruit & veg", dairy: "Dairy"};

  function kpi(label) {
    const k = el("div", "kpi");
    k.appendChild(el("b", "", "–"));
    k.appendChild(el("span", "", label));
    k.appendChild(el("small", "kpi-sub", ""));
    return k;
  }
  function setKpi(k, value, sub, cls) {
    k.querySelector("b").textContent = value;
    k.querySelector(".kpi-sub").textContent = sub || "";
    k.className = "kpi" + (cls ? " " + cls : "");
  }
  const pct = (m, f) => (f ? `${m - f >= 0 ? "+" : ""}${Math.round(100 * (m - f) / f)}%` : "");

  function bars(ev) {
    S.bars.textContent = "";
    const rows = [["eur_total_cost_per_store_week", "Total cost, € per store per week"],
                  ["eur_thrown_per_store_week", "€ thrown away per store per week"],
                  ["missing_per_100_orders", "Units missing per 100 orders"]];
    for (const [k, label] of rows) {
      const m = ev.model[k], f = ev.fallback[k], max = Math.max(m, f) || 1;
      const g = el("div", "rbar");
      const head = el("div", "rbar-head");
      head.appendChild(el("span", "", label));
      head.appendChild(el("b", m <= f ? "good" : "worse", `model ${pct(m, f)}`));
      g.appendChild(head);
      for (const [pol, v] of [["model", m], ["fallback", f]]) {
        const line = el("div", "rbar-line");
        line.appendChild(el("span", "rbar-name", pol));
        const track = el("div", "rbar-track");
        const fill = el("div", "rbar-fill " + pol);
        fill.style.width = (100 * v / max).toFixed(1) + "%";
        track.appendChild(fill);
        line.appendChild(track);
        line.appendChild(el("span", "rbar-val", v.toFixed(1)));
        g.appendChild(line);
      }
      S.bars.appendChild(g);
    }
  }

  function tonight(d) {
    S.tonight.textContent = "";
    const t = el("table", "rtable");
    const hr = el("tr");
    for (const h of ["Store", "Order", "Sent", "Bread", "Fruit & veg", "Dairy"]) hr.appendChild(el("th", "", h));
    t.appendChild(hr);
    for (const o of d.tonight) {
      const tr = el("tr");
      tr.appendChild(el("td", "", o.store));
      const src = o.published ? o.published.source : o.source;
      tr.appendChild(el("td", "src " + src, src === "model" ? "model" : "fallback"));
      tr.appendChild(el("td", "", o.published ? o.published.at.slice(11, 16) : `at ${d.deadline}`));
      for (const l of o.lines) tr.appendChild(el("td", "num", l.quantity));
      t.appendChild(tr);
    }
    S.tonight.appendChild(t);
  }

  function runs(d) {
    S.runs.textContent = "";
    if (!d.pipeline_runs.length) { S.runs.appendChild(el("div", "rrun muted", "No pipeline run yet.")); return; }
    for (const r of d.pipeline_runs) {
      const row = el("div", "rrun " + r.status);
      row.appendChild(el("span", "at", r.started_at.slice(11, 19)));
      row.appendChild(el("b", "", `#${r.run_id} ${r.status}`));
      row.appendChild(el("span", "", r.seconds != null ? fmtMs(r.seconds * 1000) : "…"));
      row.appendChild(el("span", "rmsg", r.failed_step ? `${r.failed_step}: ${r.message}` : r.trigger));
      S.runs.appendChild(row);
    }
  }

  function render(d) {
    const ev = d.evaluation;
    if (ev && ev.model) {
      const m = ev.model, f = ev.fallback;
      setKpi(S.cost, `${m.eur_total_cost_per_store_week.toFixed(0)} €`,
             `fallback ${f.eur_total_cost_per_store_week.toFixed(0)} € · ${pct(m.eur_total_cost_per_store_week, f.eur_total_cost_per_store_week)}`,
             m.eur_total_cost_per_store_week <= f.eur_total_cost_per_store_week ? "good" : "warn");
      setKpi(S.thrown, `${m.eur_thrown_per_store_week.toFixed(0)} €`,
             `fallback ${f.eur_thrown_per_store_week.toFixed(0)} € · ${pct(m.eur_thrown_per_store_week, f.eur_thrown_per_store_week)}`);
      setKpi(S.missing, m.missing_per_100_orders.toFixed(1),
             `fallback ${f.missing_per_100_orders.toFixed(1)} · ${pct(m.missing_per_100_orders, f.missing_per_100_orders)}`,
             m.missing_per_100_orders > f.missing_per_100_orders ? "warn" : "");
      S.period.textContent = `Model vs fallback, scored on the same days: ${ev.from} → ${ev.to} ` +
                             `(${ev.weeks} weeks, ${ev.orders} orders, 3 stores × 3 categories)`;
      bars(ev);
    }
    const p = d.published;
    setKpi(S.share, p.fallback_share_pct == null ? "–" : `${p.fallback_share_pct}%`,
           `${p.fallback} of ${p.orders} orders sent`, p.fallback ? "warn" : "");
    const last = d.pipeline_runs[0];
    setKpi(S.run, last ? last.status : "none", last ? `run #${last.run_id} · ${last.seconds != null ? fmtMs(last.seconds * 1000) : "running"}` : "",
           last && last.status === "failed" ? "warn" : last && last.status === "success" ? "good" : "");
    S.when.textContent = `Orders for ${d.orders_for} · sent to the supplier at ${d.deadline}`;
    tonight(d);
    runs(d);
  }

  async function poll() {
    if (Room.mode("restock") === "live") {
      try { render(await getJSON("/api/svc/restock/dashboard")); } catch (e) { /* shown by the System panel */ }
    }
    setTimeout(poll, 3000);
  }

  Room.panel("restock", {
    init(live) {
      S.when = el("div", "rwhen", "");
      live.appendChild(S.when);
      const k = el("div", "kpis rkpis");
      S.cost = kpi("total cost / store / week (model)");
      S.thrown = kpi("€ thrown / store / week (model)");
      S.missing = kpi("missing units / 100 orders (model)");
      S.share = kpi("fallback orders sent");
      S.run = kpi("last pipeline run");
      for (const x of [S.cost, S.thrown, S.missing, S.share, S.run]) k.appendChild(x);
      live.appendChild(k);
      const cols = el("div", "rcols");
      const left = el("div", "rcol");
      S.period = el("div", "rnote", "");
      left.appendChild(S.period);
      const legend = el("div", "rlegend");
      for (const pol of ["model", "fallback"]) {
        const it = el("span", "");
        it.appendChild(el("i", "sw " + pol));
        it.appendChild(document.createTextNode(pol === "model" ? "Model: 8-week quantile + newsvendor" : "Fallback: same weekday, last 4 weeks"));
        legend.appendChild(it);
      }
      left.appendChild(legend);
      S.bars = el("div", "rbars");
      left.appendChild(S.bars);
      const right = el("div", "rcol");
      right.appendChild(el("h3", "rh", "Tonight's order"));
      S.tonight = el("div", "");
      right.appendChild(S.tonight);
      right.appendChild(el("h3", "rh", "Pipeline runs (18:30 DAG)"));
      S.runs = el("div", "rruns");
      right.appendChild(S.runs);
      cols.appendChild(left);
      cols.appendChild(right);
      live.appendChild(cols);
      poll();
    },
    mode(m) {           // render at once when the panel goes live, without waiting for the next poll
      if (m === "live") getJSON("/api/svc/restock/dashboard").then(render).catch(() => {});
    },
  });
})();

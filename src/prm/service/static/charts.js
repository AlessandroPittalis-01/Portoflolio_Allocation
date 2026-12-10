/* Small chart library: hand-made inline SVG, no external code, no innerHTML (CSP-safe). Colours come from CSS classes so dark mode works.
   Every chart has a text label (aria-label) with its main numbers and a hover readout. */
(function (root) {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  function s(tag, attrs, ...children) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined && v !== false) el.setAttribute(k, String(v));
    for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c.nodeType ? c : document.createTextNode(String(c)));
    return el;
  }
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined && v !== false) { if (k === "class") el.className = v; else el.setAttribute(k, String(v)); }
    for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c.nodeType ? c : document.createTextNode(String(c)));
    return el;
  }
  /* "nice" tick values between lo and hi */
  function niceTicks(lo, hi, n) {
    if (!(hi > lo)) { hi = lo + 1; }
    const raw = (hi - lo) / Math.max(1, n), mag = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / mag;
    const step = (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v / step) * step);
    return out;
  }
  const W = 640, H = 250, M = { l: 52, r: 12, t: 12, b: 26 };

  function frame(dates, lo, hi, fmt) {
    const n = dates.length, iw = W - M.l - M.r, ih = H - M.t - M.b;
    const x = (i) => M.l + (n <= 1 ? 0 : (i / (n - 1)) * iw), y = (v) => M.t + (1 - (v - lo) / (hi - lo)) * ih;
    const g = s("g", { class: "axes" });
    for (const v of niceTicks(lo, hi, 4)) {
      g.append(s("line", { class: "grid", x1: M.l, x2: W - M.r, y1: y(v), y2: y(v) }), s("text", { class: "tick", x: M.l - 6, y: y(v) + 4, "text-anchor": "end" }, fmt(v)));
    }
    const firsts = [];
    dates.forEach((d, i) => { if (i === 0 || d.slice(0, 4) !== dates[i - 1].slice(0, 4)) firsts.push([d.slice(0, 4), i]); });
    const every = Math.max(1, Math.ceil(firsts.length / 7));
    firsts.forEach(([yr, i], k) => { if (k % every === 0) g.append(s("text", { class: "tick", x: x(i), y: H - 8, "text-anchor": i === 0 ? "start" : "middle" }, yr)); });
    return { x, y, g, iw, ih };
  }

  /* lines: opts = { dates, series: [{id, label, values, cls}], fmt(v), label, readout(d, values) } */
  function lineChart(opts) {
    const { dates, series, fmt } = opts;
    let lo = Infinity, hi = -Infinity;
    for (const sr of series) for (const v of sr.values) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (opts.zeroTop) hi = Math.max(hi, 0);
    const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad; if (opts.zeroTop) hi = Math.min(hi, 0) || 0;
    const f = frame(dates, lo, hi, fmt);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.label, class: "chart" }, f.g);
    for (const sr of series) {
      const d = sr.values.map((v, i) => (i ? "L" : "M") + f.x(i).toFixed(1) + " " + f.y(v).toFixed(1)).join("");
      svg.append(s("path", { class: "ln " + sr.cls, d }));
    }
    const cursor = s("line", { class: "cursor", x1: 0, x2: 0, y1: M.t, y2: H - M.b, visibility: "hidden" });
    const hit = s("rect", { class: "hit", x: M.l, y: M.t, width: f.iw, height: f.ih, fill: "transparent" });
    const read = h("div", { class: "readout", "aria-hidden": "true" }, " ");
    function at(ev) {
      const r = svg.getBoundingClientRect(), px = ((ev.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(dates.length - 1, Math.round(((px - M.l) / f.iw) * (dates.length - 1))));
      cursor.setAttribute("x1", f.x(i)); cursor.setAttribute("x2", f.x(i)); cursor.setAttribute("visibility", "visible");
      read.textContent = dates[i] + "  " + series.map((sr) => sr.label + " " + fmt(sr.values[i])).join("  |  ");
    }
    hit.addEventListener("pointermove", at); hit.addEventListener("pointerdown", at);
    hit.addEventListener("pointerleave", () => { cursor.setAttribute("visibility", "hidden"); read.textContent = " "; });
    svg.append(cursor, hit);
    const legend = h("ul", { class: "legend" }, series.map((sr) => h("li", {}, s("svg", { viewBox: "0 0 24 8", width: 24, height: 8, "aria-hidden": "true" }, s("line", { class: "ln " + sr.cls, x1: 0, x2: 24, y1: 4, y2: 4 })), " " + sr.label)));
    return h("figure", { class: "chartbox" }, svg, legend, read);
  }

  /* stacked areas of shares that add to 1: opts = { dates, series: [{id, label, values, cls}], label } */
  function stackedChart(opts) {
    const { dates, series } = opts, n = dates.length;
    const f = frame(dates, 0, 1, (v) => Math.round(v * 100) + "%");
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.label, class: "chart" }, f.g);
    const base = new Array(n).fill(0);
    for (const sr of series) {
      const top = sr.values.map((v, i) => base[i] + v);
      const up = top.map((v, i) => (i ? "L" : "M") + f.x(i).toFixed(1) + " " + f.y(v).toFixed(1)).join("");
      const down = base.map((v, i) => "L" + f.x(n - 1 - i).toFixed(1) + " " + f.y(base[n - 1 - i]).toFixed(1)).join("");
      svg.append(s("path", { class: "area " + sr.cls, d: up + down + "Z" }));
      for (let i = 0; i < n; i++) base[i] = top[i];
    }
    const cursor = s("line", { class: "cursor", x1: 0, x2: 0, y1: M.t, y2: H - M.b, visibility: "hidden" });
    const hit = s("rect", { x: M.l, y: M.t, width: f.iw, height: f.ih, fill: "transparent" });
    const read = h("div", { class: "readout", "aria-hidden": "true" }, " ");
    function at(ev) {
      const r = svg.getBoundingClientRect(), px = ((ev.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.round(((px - M.l) / f.iw) * (n - 1))));
      cursor.setAttribute("x1", f.x(i)); cursor.setAttribute("x2", f.x(i)); cursor.setAttribute("visibility", "visible");
      read.textContent = dates[i] + "  " + series.map((sr) => sr.label + " " + Math.round(sr.values[i] * 100) + "%").join("  |  ");
    }
    hit.addEventListener("pointermove", at); hit.addEventListener("pointerdown", at);
    hit.addEventListener("pointerleave", () => { cursor.setAttribute("visibility", "hidden"); read.textContent = " "; });
    svg.append(cursor, hit);
    const legend = h("ul", { class: "legend" }, series.map((sr) => h("li", {}, s("svg", { viewBox: "0 0 14 14", width: 14, height: 14, "aria-hidden": "true" }, s("rect", { class: "area " + sr.cls, width: 14, height: 14 })), " " + sr.label)));
    return h("figure", { class: "chartbox" }, svg, legend, read);
  }

  /* one horizontal stacked bar (e.g. the split by asset class): items [{label, value, cls}] */
  function splitBar(items, label) {
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    const bar = h("div", { class: "splitbar", role: "img", "aria-label": label });
    for (const it of items) { const seg = h("span", { class: "seg " + it.cls, title: it.label + " " + Math.round((it.value / total) * 100) + "%" }); seg.style.width = (it.value / total) * 100 + "%"; bar.append(seg); }
    const legend = h("ul", { class: "legend" }, items.map((it) => h("li", {}, h("span", { class: "dot " + it.cls }), " " + it.label + " " + Math.round((it.value / total) * 100) + "%")));
    return h("div", { class: "splitbox" }, bar, legend);
  }

  /* paired bars per ETF: weight (money) and risk share, to show that they are different things */
  function pairBars(rows, labels) {
    const top = Math.max(0.01, ...rows.map((r) => Math.max(r.a, r.b)));
    const mk = (cls, v) => { const i = h("i", { class: cls }); i.style.width = (v / top) * 100 + "%"; return h("span", { class: "pbar" }, i, h("b", {}, Math.round(v * 100) + "%")); };
    return h("div", { class: "pairs", role: "img", "aria-label": labels.alt },
      h("div", { class: "pairs-legend" }, h("span", {}, h("span", { class: "dot k-money" }), " " + labels.a), h("span", {}, h("span", { class: "dot k-risk" }), " " + labels.b)),
      rows.map((r) => h("div", { class: "prow" }, h("span", { class: "pname" }, r.name), h("span", { class: "pbars" }, mk("k-money", r.a), mk("k-risk", r.b)))));
  }

  root.PRMCharts = { lineChart, stackedChart, splitBar, pairBars, niceTicks };
})(typeof window !== "undefined" ? window : globalThis);

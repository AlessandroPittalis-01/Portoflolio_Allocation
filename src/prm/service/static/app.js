/* The web page: draws what the API sends, never computes anything about risk. No innerHTML: text is always set as text. */
(function () {
  "use strict";
  const L = window.PRM, I18N = window.I18N;
  const state = { ccy: "EUR", universe: null, hmode: "new", holdings: [{ asset_id: "", amount: "" }], newCash: "", lang: "en", level: null, questionnaire: null, health: null, info: {}, lastRequest: null, view: "landing", method: "risk_budget", open: {}, bt: null };
  const CONCEPTS = ["long_only", "rebalancing", "diversification", "correlation", "covariance_shrinkage", "asset_classes", "etf_ucits"];
  const METHODS = ["risk_budget", "equal_weight", "inverse_vol", "risk_parity", "min_variance", "hrp"];
  const VIEWS = ["landing", "form", "result", "glossary"];
  const $ = (id) => document.getElementById(id);
  const t = (k) => (I18N[state.lang][k] !== undefined ? I18N[state.lang][k].replace("{ccy}", state.ccy).replace("{pair}", "EUR/" + state.ccy) : k);

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v; else if (k === "text") el.textContent = v; else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c.nodeType ? c : document.createTextNode(String(c)));
    return el;
  }
  function infoButton(topic, label) {
    return h("button", { type: "button", class: "info", "data-topic": topic, "aria-label": (t("more_info") + ": " + (label || topic)) }, "i");
  }
  /* ---- real formulas: LaTeX between $ signs inside a text, or a whole line as a display formula (KaTeX, MathML output: no style attributes, CSP-safe) ---- */
  function texInto(el, latex, display) {
    if (window.katex) {
      try { window.katex.render(latex, el, { displayMode: !!display, output: "mathml", throwOnError: false, strict: "ignore" }); return el; } catch (e) { /* fall through to the plain text */ }
    }
    el.textContent = latex;
    return el;
  }
  function rich(text) {
    const span = document.createElement("span");
    String(text).split(/(\$[^$]+\$)/).forEach((part) => {
      if (part.length > 2 && part[0] === "$" && part[part.length - 1] === "$") span.append(texInto(document.createElement("span"), part.slice(1, -1), false));
      else if (part) span.append(document.createTextNode(part));
    });
    return span;
  }
  function texBlock(latex) { return texInto(h("div", { class: "formula-block", role: "math" }), latex, true); }

  /* a heading with its info button: the text is set as text, the button re-created on every draw */
  function heading(el, text, topic) { el.replaceChildren(text, " ", infoButton(topic, text)); }
  function store(key, value) { try { if (value === undefined) return sessionStorage.getItem(key); sessionStorage.setItem(key, value); } catch (e) { return null; } return null; }

  /* ---------------- API ---------------- */
  async function call(path, opts) {
    let res;
    try { res = await fetch(path, opts); } catch (e) { throw { message: t("network") }; }
    let body = null;
    try { body = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok) throw { status: res.status, message: (body && body.message) || t("error"), field: body && body.field };
    return body;
  }
  function authHeaders(h) {
    const headers = Object.assign({}, h);
    const tok = ($("token").value || store("prm_token") || "").trim();
    if (tok) headers.Authorization = "Bearer " + tok;
    return headers;
  }
  const api = {
    health: () => call("/v1/health"),
    universe: () => call("/v1/universe", { headers: authHeaders() }),
    verify: () => call("/v1/access/verify?language=" + state.lang, { headers: authHeaders() }),
    askAccess: (payload) => call("/v1/access/request?language=" + state.lang, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) }),
    questionnaire: () => call("/v1/questionnaire?level=" + state.level + "&language=" + state.lang),
    info: () => call("/v1/info?language=" + state.lang),
    backtest: (req) => {
      const body = { schema_version: req.schema_version, level: req.level, language: req.language, answers: req.answers, options: { method: req.options.method, currency: req.options.currency } };
      return call("/v1/backtest", { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) });
    },
    allocate: (req) => {
      const headers = authHeaders({ "Content-Type": "application/json" });
      return call("/v1/allocate", { method: "POST", headers, body: JSON.stringify(req) });
    },
  };

  /* ---------------- static texts ---------------- */
  function renderChrome() {
    document.documentElement.lang = state.lang;
    $("t-title").textContent = t("title");
    $("t-tagline").textContent = " " + t("tagline");
    $("edu-banner").textContent = t("edu_banner");
    $("btn-notice").setAttribute("aria-label", t("info_button"));
    $("btn-glossary").textContent = t("glossary");
    document.querySelectorAll(".lang button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === state.lang)));
    $("info-close").textContent = t("close");
    const d = $("demo-banner");
    d.hidden = !(state.health && state.health.is_demo) || !!(state.unlock && state.unlock.online);
    d.textContent = t("demo_banner");
  }

  function renderLanding() {
    $("h-landing").textContent = t("title");
    $("landing-intro").textContent = t("landing_intro");
    $("h-modules").textContent = t("modules");
    const ul = $("modules");
    ul.replaceChildren(
      h("li", { class: "card module", "data-module": "allocation" }, h("div", { class: "row between" }, h("h3", {}, t("m_alloc")), infoButton("module_allocation", t("m_alloc"))),
        h("p", {}, t("m_alloc_d")), h("button", { type: "button", class: "button primary", id: "start" }, t("open"))),
      ...[["risk", "module_risk_metrics"], ["eq", "module_equity_research"]].map(([k, topic]) =>
        h("li", { class: "card module soon", "data-module": k }, h("div", { class: "row between" }, h("h3", {}, t("m_" + k)), infoButton(topic, t("m_" + k))),
          h("p", {}, t("m_" + k + "_d")), h("span", { class: "tag" }, t("coming")))));
    $("start").addEventListener("click", () => show("form"));
    renderAccess();
  }

  /* ---------------- questionnaire ---------------- */
  function renderLevels(levels) {
    const box = $("levels");
    box.replaceChildren(...levels.map((lv) => {
      const input = h("input", { type: "radio", name: "level", value: lv.id, id: "level-" + lv.id });
      if (state.level === lv.id) input.checked = true;
      return h("div", { class: "level" }, h("label", { for: "level-" + lv.id }, input, h("span", {}, h("strong", {}, lv.label), h("br"), h("span", { class: "muted" }, lv.description))),
        infoButton("level_" + lv.id, lv.label));
    }));
    box.querySelectorAll("input").forEach((i) => i.addEventListener("change", () => chooseLevel(i.value)));
  }

  function fieldFor(q) {
    const id = "q-" + q.id;
    const label = h("label", { for: id }, q.text, " ", q.required ? null : h("span", { class: "muted" }, "(" + t("optional") + ")"));
    let control;
    if (q.type === "choice") {
      control = h("div", { class: "choices", role: "radiogroup", "aria-labelledby": id + "-l" },
        ...q.options.map((o, i) => h("label", { class: "choice" }, h("input", { type: "radio", name: q.id, value: o.id, id: i === 0 ? id : null, checked: q.default === o.id }), " ", o.text)));
      label.id = id + "-l"; label.removeAttribute("for");
    } else if (q.type === "boolean") {
      control = h("div", { class: "choices", role: "radiogroup", "aria-labelledby": id + "-l" },
        h("label", { class: "choice" }, h("input", { type: "radio", name: q.id, value: "true", id }), " ", t("yes")),
        h("label", { class: "choice" }, h("input", { type: "radio", name: q.id, value: "false" }), " ", t("no")));
      label.id = id + "-l"; label.removeAttribute("for");
    } else {
      const b = L.displayBounds(q);
      control = h("div", { class: "row" }, h("input", { type: "text", inputmode: "decimal", id, name: q.id, autocomplete: "off" }),
        b.suffix ? h("span", {}, b.suffix) : (q.unit === "years" ? h("span", {}, state.lang === "it" ? "anni" : "years") : null),
        h("span", { class: "muted" }, t("range_hint") + " " + b.min + " - " + b.max));
    }
    return h("div", { class: "card q", "data-q": q.id, "data-showif": q.show_if ? JSON.stringify(q.show_if) : null },
      h("div", { class: "row between" }, label, infoButton(q.id, q.text)),
      q.help ? h("p", { class: "muted" }, rich(q.help)) : null,
      q.explain ? h("div", { class: "why-ask", "data-explain": q.id }, h("strong", {}, t("why_ask") + " "), rich(q.explain)) : null, control, h("div", { class: "error", id: id + "-e", role: "alert", hidden: true }));
  }

  /* a question with show_if (e.g. the currency-risk question) is shown only when the answers it depends on match */
  function isShown(q) {
    if (!q.show_if) return true;
    return Object.entries(q.show_if).every(([dep, ok]) => { const c = document.querySelector('input[name="' + dep + '"]:checked'); return !!c && ok.includes(c.value); });
  }
  function applyShowIf() {
    for (const q of state.questionnaire.questions) {
      if (!q.show_if) continue;
      const card = document.querySelector('[data-q="' + q.id + '"]');
      if (card) card.hidden = !isShown(q);
    }
  }

  function readValues() {
    const v = {};
    for (const q of state.questionnaire.questions) {
      if (!isShown(q)) continue;
      if (q.type === "choice" || q.type === "boolean") {
        const c = document.querySelector('input[name="' + q.id + '"]:checked');
        if (c) v[q.id] = q.type === "boolean" ? c.value === "true" : c.value;
      } else v[q.id] = $("q-" + q.id).value;
    }
    return v;
  }

  function showErrors(errors) {
    document.querySelectorAll(".q .error").forEach((e) => { e.hidden = true; e.textContent = ""; });
    let first = null;
    for (const [id, key] of Object.entries(errors)) {
      const e = $("q-" + id + "-e"); e.hidden = false; e.textContent = t(key);
      first = first || document.querySelector('[data-q="' + id + '"] input');
    }
    if (first) first.focus();
  }

  async function chooseLevel(level) {
    state.level = level;
    try {
      state.questionnaire = await api.questionnaire();
    } catch (e) { return formError(e.message); }
    $("questions").replaceChildren(...state.questionnaire.questions.map(fieldFor));
    state.formKey = level + "/" + state.lang;
    $("questions").addEventListener("change", applyShowIf);
    applyShowIf();
    $("submit").hidden = false;
    renderMethods();
    formError(null);
  }

  function renderMethods() {
    const sel = $("method");
    sel.replaceChildren(...METHODS.map((m) => h("option", { value: m }, state.info[m] ? state.info[m].title : m)));
    sel.value = state.method;
  }
  function formError(msg) { const e = $("form-error"); e.hidden = !msg; e.textContent = msg || ""; }

  /* ---------------- "I already have a portfolio" ---------------- */
  function holdingsError(code) {
    const e = $("holdings-error"); e.hidden = !code; e.textContent = code ? t("herr_" + code) : "";
  }
  function renderHoldings() {
    $("t-pmode-new").textContent = t("pmode_new");
    $("t-pmode-have").textContent = t("pmode_have");
    $("pmode-new").checked = state.hmode === "new";
    $("pmode-have").checked = state.hmode === "have";
    heading($("l-pf"), t("pf_legend"), "check_portfolio");
    $("pf-info-slot").replaceChildren();
    $("holdings").hidden = state.hmode !== "have";
    $("holdings-help").textContent = t("holdings_help");
    $("holdings-privacy").textContent = t("holdings_privacy");
    $("add-holding").textContent = t("add_holding");
    $("l-newcash").textContent = t("l_newcash");
    $("new-cash").value = state.newCash;
    const opts = [h("option", { value: "" }, t("pick_etf")), ...(state.universe || []).map((u) => h("option", { value: u.asset_id }, u.name + (u.isin ? " (" + u.isin + ")" : "")))];
    $("holding-rows").replaceChildren(...state.holdings.map((row, i) => {
      const sel = h("select", { class: "h-asset", "aria-label": t("h_asset") + " " + (i + 1) }, opts.map((o) => o.cloneNode(true)));
      sel.value = row.asset_id;
      sel.addEventListener("change", () => { state.holdings[i].asset_id = sel.value; });
      const amt = h("input", { class: "h-amount", inputmode: "decimal", autocomplete: "off", placeholder: t("h_amount"), "aria-label": t("h_amount") + " " + (i + 1), value: row.amount });
      amt.addEventListener("input", () => { state.holdings[i].amount = amt.value; });
      const rm = h("button", { type: "button", class: "button secondary small", "aria-label": t("h_remove") + " " + (i + 1) }, "×");
      rm.addEventListener("click", () => { state.holdings.splice(i, 1); if (!state.holdings.length) state.holdings.push({ asset_id: "", amount: "" }); renderHoldings(); });
      return h("div", { class: "row holding-row", "data-holding": String(i) }, sel, amt, rm);
    }));
  }
  function bindHoldings() {
    for (const v of ["new", "have"]) $("pmode-" + v).addEventListener("change", () => { state.hmode = v; renderHoldings(); });
    $("add-holding").addEventListener("click", () => { state.holdings.push({ asset_id: "", amount: "" }); renderHoldings(); });
    $("new-cash").addEventListener("input", () => { state.newCash = $("new-cash").value; });
  }

  async function renderForm() {
    if (!state.universe) { try { state.universe = (await api.universe()).etfs; } catch (e) { state.universe = []; } }
    renderHoldings();
    $("h-form").textContent = t("m_alloc");
    heading($("l-level"), t("choose_level"), "levels_def");
    $("level-note").textContent = t("level_note");
    $("l-method").textContent = t("method");
    $("l-method-help").textContent = t("method_help");
    $("submit").textContent = t("compute");
    try {
      const first = await call("/v1/questionnaire?level=" + (state.level || "beginner") + "&language=" + state.lang);
      renderLevels(first.levels);
      if (state.level) { const keep = state.level; state.questionnaire = first; if (keep !== first.level) await chooseLevel(keep); else { state.questionnaire = first; } }
      /* going back from a result keeps the answers: the questions are drawn again only for another level or language */
      if (!state.level) { $("questions").replaceChildren(); }
      else if (state.formKey !== state.level + "/" + state.lang) { const q = await api.questionnaire(); state.questionnaire = q; $("questions").replaceChildren(...q.questions.map(fieldFor)); state.formKey = state.level + "/" + state.lang; applyShowIf(); }
      $("submit").hidden = !state.level;
    } catch (e) { formError(e.message); }
    renderMethods();
  }

  /* ---------------- result ---------------- */
  function table(headers, rows, cls) {
    /* a header is a text, or [text, topic] when the column name is a definition with an info button */
    return h("table", { class: cls || "" }, h("thead", {}, h("tr", {}, headers.map((x) =>
      Array.isArray(x) ? h("th", { scope: "col" }, x[0], " ", infoButton(x[1], x[0])) : h("th", { scope: "col" }, x)))), h("tbody", {}, rows));
  }
  function statusBadge(s) { const k = L.statusKey(s); return h("span", { class: "badge " + k }, t(k)); }

  /* ---- collapsible groups: the first answer is short, everything else opens on demand ---- */
  function openAll() { return store("prm_expand") === "1"; }
  function group(id, title, ...nodes) {
    const d = h("details", { class: "more", id: "g-" + id, open: openAll() || !!state.open[id] }, h("summary", {}, title), ...nodes);
    d.addEventListener("toggle", () => { state.open[id] = d.open; });
    /* the comparison is computed on demand: opening its group the first time starts it, no second button to find */
    if (id === "compare") d.querySelector("summary").addEventListener("click", () => { if (!d.open) loadCompareOnce(); });
    return d;
  }
  function openGroup(id) { state.open[id] = true; const d = $("g-" + id); if (d) d.open = true; }

  function classTotals(r) {
    const by = {};
    for (const w of r.weights) by[w.asset_class] = (by[w.asset_class] || 0) + w.weight;
    return ["equity", "bond", "real", "cash"].filter((c) => by[c] > 0).map((c) => ({ label: t("class_" + c), value: by[c], cls: "k-" + c, id: c }));
  }
  function renderSimple(r) {
    const classes = classTotals(r), eq = (classes.find((c) => c.id === "equity") || { value: 0 }).value;
    const label = (id) => (state.info[id] ? state.info[id].title : id);
    const outside = r.limits.filter((x) => x.status === "RED").length;
    const rows = r.weights.slice(0, 7).map((w) => ({ name: w.name, a: w.weight, b: r.risk.risk_shares[w.asset_id] || 0 }));
    const keys = [[t("vol"), L.pct(r.risk.vol_model), "portfolio_vol"], [t("equity_w"), L.pct(eq, 0), "equity_weight"], [t("dd"), L.pct(r.risk.max_dd_insample), "max_dd"], [t("limits_check"), outside ? t("n_outside").replace("{n}", outside) : t("all_inside"), "limit_status"]];
    return h("div", { class: "card simple", id: "simple" },
      h("h2", {}, t("simple_title"), " ", infoButton("how_it_works", t("simple_title"))),
      h("p", { class: "big", id: "simple-text" }, t("simple_text").replace("{profile}", label(r.profile.name)).replace("{n}", r.weights.length).replace("{eq}", L.pct(eq, 0)).replace("{vol}", L.pct(r.risk.vol_model))),
      h("div", { class: "keys" }, keys.map(([name, val, topic]) => h("div", { class: "key" }, h("b", {}, val), h("span", {}, name, " ", infoButton(topic, name))))),
      PRMCharts.splitBar(classes, t("chart_classes")),
      h("h3", {}, t("chart_pairs_title"), " ", infoButton("risk_shares", t("chart_pairs_title"))),
      PRMCharts.pairBars(rows, { a: t("chart_money"), b: t("chart_risk"), alt: t("chart_pairs_title") }),
      h("p", { class: "bt-note" }, t("chart_pairs_note")),
      h("div", { class: "row" }, h("button", { type: "button", class: "button secondary", id: "expand-all" }, openAll() ? t("collapse_all") : t("expand_all"))));
  }

  function renderResult(r) {
    state.ccy = r.currency || "EUR";
    const sec = $("view-result");
    const info = (topic, label) => infoButton(topic, label);
    const metrics = [
      ["portfolio_vol", t("vol"), L.pct(r.risk.vol_model)], ...(state.ccy === "EUR" ? [] : [["fx_share", t("fx"), L.pct(r.risk.fx_share)]]),
      ["var99_1d", t("var"), L.pct(r.risk.var99_1d, 2)], ["es99_1d", t("es"), L.pct(r.risk.es99_1d, 2)],
      ["max_dd", t("dd"), L.pct(r.risk.max_dd_insample)], ["target_status", t("tstatus"), t("t_" + r.risk.target_status)],
    ];
    const label = (id) => (state.info[id] ? state.info[id].title : id);
    const hd = (text, topic) => h("h2", {}, text, " ", info(topic, text));
    if (r.check) state.open.check = state.open.check !== false;
    sec.replaceChildren(...[
      h("h1", { id: "h-result" }, t("result_title")),
      renderSimple(r),
      r.warnings.length ? h("div", { class: "card warn" }, hd(t("warnings"), "cautions"), h("ul", { id: "warnings" }, r.warnings.map((x) => h("li", {}, x)))) : null,
      h("div", { class: "card backtest", id: "backtest" }, h("h2", {}, t("bt_title"), " ", infoButton("backtest", t("bt_title"))), h("p", { class: "muted" }, t("bt_loading"))),
      group("numbers", t("g_numbers"),
        h("div", { class: "card summary" },
          h("div", { class: "row between" }, h("h2", {}, t("profile") + ": ", h("span", { id: "profile-name" }, label(r.profile.name)), " ", info(r.profile.name, r.profile.name)),
            h("span", { class: "muted" }, t("data_as_of") + " " + r.data_as_of, " ", info("data_as_of", t("data_as_of")))),
          h("p", {}, "Target vol " + L.pct(r.profile.target_vol) + " | equity ≤ " + L.pct(r.profile.equity_cap, 0) + " | ETF ≤ " + L.pct(r.profile.max_weight_per_etf, 0) +
            " | " + L.pct(r.profile.dd_alert, 0) + " / " + L.pct(r.profile.dd_review, 0) + " ", info("profile_params", t("profile_params")), info("dd_levels", t("dd_levels"))),
          h("h3", {}, t("why"), " ", info("why_profile", t("why"))), h("ul", {}, r.profile.why.map((x) => h("li", {}, x))),
          h("p", {}, t("overall") + ": ", statusBadge(r.overall_status), " ", info("overall_status", t("overall")), " ", h("span", { class: "muted" }, label(r.method)), " ", info(r.method, r.method))),
        h("div", { class: "card" }, hd(t("weights"), "weight"),
          table([[t("etf"), "etf_ucits"], [t("isin"), "isin"], [t("class"), "asset_classes"], [t("weight"), "weight"]],
            [...r.weights.map((w) => h("tr", {}, h("td", {}, w.name), h("td", {}, w.isin || "–"), h("td", {}, t("class_" + w.asset_class)),
              h("td", { class: "num" }, h("span", { class: "bar", style: null }, h("i", { "data-w": String(w.weight) })), " ", L.pct(w.weight)))),
             h("tr", { class: "total" }, h("td", { colspan: "3" }, t("total")), h("td", { class: "num", id: "weights-total" }, L.pct(L.weightsTotal(r.weights))))], "weights")),
        h("div", { class: "card" }, hd(t("risk"), "risk_numbers"),
          table([t("metric"), t("value"), ""], metrics.map(([id, name, val]) => h("tr", {}, h("td", {}, name), h("td", { class: "num" }, val), h("td", {}, info(id, name)))), "risk"),
          h("p", {}, h("span", {}, t("rshare") + ": "), info("risk_shares", t("rshare")), " ",
            Object.entries(r.risk.risk_shares).sort((a, b) => b[1] - a[1]).map(([k, v]) => (r.weights.find((w) => w.asset_id === k) || { name: k }).name + " " + L.pct(v, 0)).join(" | "))),
        h("div", { class: "card" }, hd(t("limits"), "limits_def"),
          table([t("limit"), t("value"), [t("bound"), "limit_bound"], [t("status"), "limit_status"], ""], r.limits.map((x) => h("tr", {}, h("td", {}, x.label),
            h("td", { class: "num" }, L.pct(x.value, x.id === "var99_1d" ? 2 : 1)), h("td", {}, L.boundsText(x)), h("td", {}, statusBadge(x.status)),
            h("td", {}, info(x.id === "equity_cap" ? "equity_weight" : x.id, x.label)))), "limits"),
          r.limits.some((x) => x.note) ? h("div", { class: "limit-notes", id: "limit-notes" }, h("h3", {}, t("why_outside"), " ", info("limit_status", t("why_outside"))),
            h("ul", {}, r.limits.filter((x) => x.note).map((x) => h("li", { "data-limit": x.id }, h("strong", {}, x.label + ": "), statusBadge(x.status), " ", x.note)))) : null),
        renderBasis(r)),
      r.check ? group("check", t("g_check"), renderCheck(r.check)) : null,
      group("build", t("g_build"),
        h("div", { class: "card" }, hd(t("howto"), "how_to_build"), h("ol", { id: "howto" }, r.how_to.map((x) => h("li", {}, x)))),
        renderExplanation(r)),
      group("compare", t("g_compare"), renderCompare(r)),
      h("div", { class: "card concepts", id: "concepts" }, h("h2", { class: "plain" }, t("concepts_title")),
        h("ul", { class: "chips" }, CONCEPTS.map((c) => h("li", {}, h("span", {}, state.info[c] ? state.info[c].title : c), " ", info(c, state.info[c] ? state.info[c].title : c))))),
      h("div", { class: "card notice", id: "result-notice" }, h("p", {}, r.disclaimer), h("p", { class: "muted" }, info("in_sample", t("info_insample")), " " + t("info_insample") + "  ", info("general_data", t("info_data")), " " + t("info_data"))),
      h("div", { class: "row" }, h("button", { type: "button", class: "button secondary", id: "back" }, t("back")),
        h("button", { type: "button", class: "button secondary", id: "print" }, t("print")))].filter(Boolean));   /* filter: replaceChildren(null) would write the word "null" */
    sec.querySelectorAll("i[data-w]").forEach((i) => { i.style.width = Math.round(Number(i.dataset.w) * 100) + "%"; });
    $("back").addEventListener("click", () => show("form"));
    $("print").addEventListener("click", () => window.print());
    $("expand-all").addEventListener("click", () => {
      const on = !openAll(); store("prm_expand", on ? "1" : "0"); if (on) loadCompareOnce();
      sec.querySelectorAll("details.more").forEach((d) => { d.open = on; });
      $("expand-all").textContent = on ? t("collapse_all") : t("expand_all");
    });
    loadBacktest(r);
  }

  /* ---------------- backtest (loaded after the answer: it takes a couple of seconds) ---------------- */
  function btKey() { const q = state.lastRequest; return JSON.stringify([q.level, q.language, q.answers, q.options && q.options.method, q.options && q.options.currency]); }
  async function loadBacktest(r) {
    const box = $("backtest"); if (!box) return;
    const key = btKey();
    if (state.bt && state.bt.key === key) { renderBacktest(state.bt.data); return; }
    box.replaceChildren(h("h2", {}, t("bt_title"), " ", infoButton("backtest", t("bt_title"))), h("p", { class: "muted", role: "status" }, t("bt_loading")));
    try {
      const data = await api.backtest(state.lastRequest);
      if (btKey() !== key) return;                           // the user changed something while we waited
      state.bt = { key, data };
      renderBacktest(data);
    } catch (e) {
      const b = $("backtest"); if (b && btKey() === key) b.replaceChildren(h("h2", {}, t("bt_title"), " ", infoButton("backtest", t("bt_title"))), h("p", { class: "muted", id: "bt-error" }, t("bt_failed") + " " + (e.message || "")));
    }
  }
  function renderBacktest(d) {
    const box = $("backtest"); if (!box) return;
    const fmtW = (v) => Math.round(v), fmtP = (v) => (v * 100).toFixed(0) + "%";
    const names = { mine: t("bt_mine"), benchmark: t("bt_bench"), equal_weight: t("bt_eq") };
    const series = (src, keys) => keys.map((k) => ({ id: k, label: names[k], values: src[k], cls: k === "mine" ? "s-mine" : k === "benchmark" ? "s-bench" : "s-eq" }));
    const last = (k) => d.wealth[k][d.wealth[k].length - 1];
    const wealthLabel = t("bt_wealth_alt").replace("{mine}", fmtW(last("mine"))).replace("{bench}", fmtW(last("benchmark")));
    const worst = (k) => Math.min(...d.drawdown[k]);
    const ddLabel = t("bt_dd_alt").replace("{mine}", fmtP(worst("mine"))).replace("{bench}", fmtP(worst("benchmark")));
    const cls = ["equity", "bond", "real", "cash"].filter((c) => d.class_shares[c]);
    const mname = (id) => ({ benchmark_60_40: t("bt_bench") }[id] || (state.info[id] ? state.info[id].title : id));
    const rows = d.metrics.map((m) => h("tr", { class: m.id === d.method ? "model" : "" }, h("td", {}, mname(m.id) + (m.id === d.method ? " ★" : "")), h("td", { class: "num" }, L.pct(m.twr_ann)), h("td", { class: "num" }, L.pct(m.vol_ann)),
      h("td", { class: "num" }, L.pct(m.max_dd)), h("td", { class: "num" }, m.max_underwater_years.toFixed(1)), h("td", { class: "num" }, L.pct(m.turnover_ann, 0))));
    box.replaceChildren(
      h("h2", {}, d.title, " ", infoButton("backtest", d.title)),
      d.demo_note ? h("p", { class: "warn-inline" }, d.demo_note) : null,
      h("p", { class: "muted" }, d.intro),
      h("p", { class: "big", id: "bt-simple" }, d.simple),
      h("h3", {}, t("bt_wealth_title").replace("{start}", d.start)),
      PRMCharts.lineChart({ dates: d.dates, series: series(d.wealth, ["mine", "benchmark", "equal_weight"]), fmt: fmtW, label: wealthLabel }),
      h("h3", {}, t("bt_dd_title"), " ", infoButton("max_dd", t("bt_dd_title"))),
      PRMCharts.lineChart({ dates: d.dates, series: series(d.drawdown, ["mine", "benchmark", "equal_weight"]), fmt: fmtP, label: ddLabel, zeroTop: true }),
      h("h3", {}, t("bt_classes_title")),
      PRMCharts.stackedChart({ dates: d.class_dates, series: cls.map((c) => ({ id: c, label: t("class_" + c), values: d.class_shares[c], cls: "k-" + c })), label: t("bt_classes_title") }),
      h("div", { class: "why-bt", id: "bt-why" }, h("h3", {}, d.why_title), h("ul", {}, d.why.map((x) => h("li", {}, x)))),
      h("details", { class: "sub" }, h("summary", {}, t("bt_methods_title")),
        h("div", { class: "scroll" }, table([t("method_col"), t("bt_return"), t("vol"), t("dd"), t("bt_underwater"), t("turnover_col")], rows, "bt-table")),
        h("p", { class: "muted" }, t("bt_methods_note"))),
      h("details", { class: "sub" }, h("summary", {}, d.limits_title), h("ul", {}, d.limits.map((x) => h("li", {}, x))),
        h("p", { class: "muted" }, t("bt_params").replace("{bps}", d.cost_bps).replace("{n}", d.n_rebalances))));
  }

  /* ---------------- how the answers became limits ---------------- */
  function renderBasis(r) {
    if (!r.limit_basis || !r.limit_basis.length) return null;
    const lim = Object.fromEntries(r.limits.map((x) => [x.id, x]));
    return h("div", { class: "card basis", id: "limit-basis" }, h("h2", {}, r.limit_basis_title, " ", infoButton("limit_basis", r.limit_basis_title)), h("p", { class: "muted" }, r.limit_basis_intro),
      h("div", { class: "scroll" }, table([t("limit"), [t("bound"), "limit_bound"], t("b_rule"), t("b_why"), t("b_driver")],
        r.limit_basis.map((b) => h("tr", { "data-basis": b.id }, h("td", {}, h("strong", {}, lim[b.id].label)), h("td", {}, L.boundsText(lim[b.id])),
          h("td", {}, b.rule), h("td", {}, b.why), h("td", {}, b.driver))), "basis-table")));
  }

  /* ---------------- check of an existing portfolio ---------------- */
  function pctOrDash(x, d) { return x === null || x === undefined ? "–" : L.pct(x, d); }
  function renderCheck(c) {
    const act = (a) => t("act_" + a);
    const newCash = c.new_cash_pln > 0;
    const metricRows = [
      ["portfolio_vol", t("vol"), (m) => L.pct(m.vol)], ["cagr_insample", t("cagr"), (m) => L.pct(m.cagr)], ["fx_share", t("fx"), (m) => L.pct(m.fx_share, 0)],
      ["equity_weight", t("equity_w"), (m) => L.pct(m.equity_weight, 0)], ["max_weight", t("max_w"), (m) => L.pct(m.max_weight, 0)],
      ["var99_1d", t("var"), (m) => L.pct(m.var99_1d, 2)], ["es99_1d", t("es"), (m) => L.pct(m.es99_1d, 2)], ["max_dd", t("dd"), (m) => L.pct(m.max_dd)],
      ["risk_bets", t("risk_bets"), (m) => m.risk_bets.toFixed(1)],
    ];
    return h("div", { class: "card check", id: "check" },
      h("h2", {}, c.title, " ", infoButton("check_portfolio", c.title)),
      h("p", {}, t("c_total") + ": " + L.money(c.total_pln, c.currency) + (newCash ? " + " + L.money(c.new_cash_pln, c.currency) + " " + t("c_new") : "") + " | " + t("c_window") + " " + c.window_start + " → " + c.window_end),
      h("p", { id: "check-verdict" }, h("strong", {}, c.needs_rebalance ? t("c_needs") : t("c_ok")), " ", t("overall") + ": ", statusBadge(c.overall_status), " ", infoButton("overall_status", t("overall"))),
      h("h3", {}, t("c_compare_title"), " ", infoButton("check_portfolio", t("c_compare_title"))),
      table([t("metric"), t("c_yours"), t("c_model"), ""], metricRows.map(([id, name, f]) => h("tr", {}, h("td", {}, name), h("td", { class: "num" }, f(c.current)), h("td", { class: "num" }, f(c.target)), h("td", {}, infoButton(id, name)))), "metrics"),
      h("h3", {}, t("limits"), " ", infoButton("limits_def", t("limits"))),
      table([t("limit"), t("value"), [t("bound"), "limit_bound"], [t("status"), "limit_status"]], c.limits.map((x) => h("tr", {}, h("td", {}, x.label), h("td", { class: "num" }, pctOrDash(x.value, x.id === "var99_1d" ? 2 : 1)), h("td", {}, L.boundsText(x)), h("td", {}, statusBadge(x.status)))), "limits"),
      c.limits.some((x) => x.note) ? h("ul", { class: "limit-notes", id: "check-notes" }, c.limits.filter((x) => x.note).map((x) => h("li", {}, h("strong", {}, x.label + ": "), x.note))) : null,
      h("h3", {}, t("c_trades_title"), " ", infoButton("trade_plan", t("c_trades_title"))),
      table([[t("etf"), "etf_ucits"], [t("isin"), "isin"], t("c_now"), t("c_target"), [t("c_action"), "trade_plan"], t("c_amount"), ...(newCash ? [[t("c_buy_only"), "buy_only"]] : [])],
        c.rows.map((r) => h("tr", { "data-action": r.action }, h("td", {}, r.name), h("td", {}, r.isin || "–"), h("td", { class: "num" }, L.pct(r.current_weight)), h("td", { class: "num" }, L.pct(r.target_weight)),
          h("td", {}, h("span", { class: "act " + r.action }, act(r.action))), h("td", { class: "num" }, r.action === "hold" ? "–" : L.money(Math.abs(r.trade_pln), c.currency)),
          ...(newCash ? [h("td", { class: "num" }, r.buy_only_pln > 0.5 ? L.money(r.buy_only_pln, c.currency) : "–")] : []))), "trades"),
      h("p", { class: "muted" }, t("c_turnover") + ": " + L.pct(c.turnover, 0) + " (" + L.money(c.turnover_pln, c.currency) + ") ", infoButton("turnover", t("c_turnover")), " | " + t("c_band") + ": " + (c.band * 100).toFixed(0) + " " + t("c_pp") + " ", infoButton("rebalance_band", t("c_band")),
        " | " + t("c_drift") + ": " + (c.max_drift * 100).toFixed(1) + " " + t("c_pp")),
      ...c.steps.map((s) => h("section", { class: "step", "data-step": s.id }, h("h3", {}, s.title), s.body.map((p) => h("p", { class: "multiline" }, rich(p))))),
      h("details", { class: "formulas" }, h("summary", {}, t("c_math")), c.formulas.map(texBlock)));
  }

  /* ---------------- comparison of the methods ---------------- */
  function renderCompare(r) {
    const c = r.comparison;
    const toggle = h("button", { type: "button", class: "button secondary", id: "compare-toggle", "aria-expanded": String(!!c) }, c ? t("compare_hide") : t("compare_show"));
    if (!c) return h("div", { class: "card compare", id: "compare" }, h("h2", {}, t("compare_title"), " ", infoButton("method_compare", t("compare_title"))), h("p", { class: "muted" }, t("compare_intro")), toggle);
    const cols = [["portfolio_vol", t("vol"), (m) => L.pct(m.vol)], ["cagr_insample", t("cagr"), (m) => L.pct(m.cagr)], ["return_per_vol", t("rpv"), (m) => (m.return_per_vol === null ? "–" : m.return_per_vol.toFixed(2))],
      ["var99_1d", t("var"), (m) => L.pct(m.var99_1d, 2)], ["es99_1d", t("es"), (m) => L.pct(m.es99_1d, 2)], ["max_dd", t("dd"), (m) => L.pct(m.max_dd)], ["fx_share", t("fx"), (m) => L.pct(m.fx_share, 0)],
      ["top_risk_share", t("top_risk"), (m) => L.pct(m.top_risk_share, 0)], ["risk_bets", t("risk_bets"), (m) => m.risk_bets.toFixed(1)]];
    const head = [t("method_col"), [t("use_method"), "use_method"], ...cols.map(([id, name]) => [name, id]), t("limits"), t("gap_col"), [t("dist_col"), "noise_band"], [t("turnover_col"), "turnover"]];
    const rows = c.rows.map((x) => h("tr", { "data-row": x.id, class: x.is_model ? "model" : x.is_yours ? "yours" : "" },
      h("td", {}, x.label + (x.is_model ? " ★" : "")),
      h("td", {}, x.is_yours || x.is_model ? "" : h("button", { type: "button", class: "button secondary small", "data-use-method": x.id }, t("use_method"))), ...cols.map(([, , f]) => h("td", { class: "num" }, f(x.metrics))), h("td", {}, statusBadge(x.overall_status)),
      h("td", { class: "num" }, x.cagr_gap_vs_model === null ? "–" : (x.cagr_gap_vs_model >= 0 ? "+" : "") + L.pct(x.cagr_gap_vs_model) + " ±" + L.pct(x.gap_noise)),
      h("td", {}, x.distinguishable === null ? "–" : x.distinguishable ? t("yes") : t("no")), h("td", { class: "num" }, x.is_model ? "–" : L.pct(x.turnover_vs_model, 0))));
    return h("div", { class: "card compare", id: "compare" }, h("h2", {}, c.title, " ", infoButton("method_compare", c.title)),
      h("p", { class: "warn-inline" }, t("compare_warn") + " " + c.window_start + " → " + c.window_end + " (" + c.years.toFixed(1) + " " + t("years") + ")."),
      h("div", { class: "scroll" }, table(head, rows, "compare-table")),
      h("p", { class: "muted" }, "★ = " + t("compare_star")),
      h("h3", {}, t("math_diff_title"), " ", infoButton("method_compare", t("math_diff_title"))),
      ...c.methods.map((m) => h("section", { class: "mstep", "data-method": m.id }, h("h4", {}, m.title, " ", infoButton(m.id, m.title)), h("p", {}, rich(m.plain)), h("p", { class: "mathline" }, rich(m.math)),
        h("p", { class: "muted" }, h("strong", {}, t("assumes") + ": "), rich(m.assumes), " ", h("strong", {}, t("weak_point") + ": "), rich(m.weakness)))),
      h("h3", {}, t("perf_read_title"), " ", infoButton("noise_band", t("perf_read_title"))), h("ul", { class: "reading" }, c.reading.map((x) => h("li", {}, rich(x)))), toggle);
  }
  function loadCompareOnce() {
    const o = state.lastRequest && state.lastRequest.options;
    if (state.lastRequest && !(o && o.compare) && !state.comparing) setCompare(true);
  }
  async function setCompare(on, method) {
    if (!state.lastRequest) return;
    const req = Object.assign({}, state.lastRequest, { options: Object.assign({}, state.lastRequest.options, { compare: on }) });
    if (method) { req.options.method = method; state.method = method; $("method").value = method; }
    state.comparing = true;
    const slot = $("compare"); if (slot && on) slot.append(h("p", { class: "muted", id: "compare-wait" }, t("compare_wait")));
    try {
      const r = await api.allocate(req);
      state.lastRequest = req;
      renderResult(r);
      openGroup("compare"); const box = $("compare"); if (box) box.scrollIntoView(); const b = $("compare-toggle"); if (b) b.focus();
    } catch (e) {
      const w = $("compare-wait"); if (w) w.remove();
      const box = $("compare"); if (box) box.append(h("p", { class: "error", id: "compare-error" }, e.message));
    } finally { state.comparing = false; }
  }

  /* ---------------- final explanation (three levels) ---------------- */
  function renderExplanation(r) {
    const ex = r.explanation;
    const levels = ["beginner", "intermediate", "expert"];
    return h("div", { class: "card explain", id: "explain", "data-level": ex.level },
      h("h2", {}, ex.title, " ", infoButton("how_it_works", ex.title)),
      h("div", { class: "row levels-switch", role: "group", "aria-label": t("explain_level") },
        h("span", { class: "muted" }, t("explain_level") + ":"), infoButton("explain_levels", t("explain_level")),
        ...levels.map((lv) => h("button", { type: "button", class: "button secondary small", "data-explain-level": lv, "aria-pressed": String(lv === ex.level) }, t("lvl_" + lv)))),
      ...ex.steps.map((s) => h("section", { class: "step", "data-step": s.id }, h("h3", {}, s.title), s.body.map((p) => h("p", {}, rich(p))))),
      h("div", { class: "row" }, h("button", { type: "button", class: "button secondary", id: "theory-toggle", "aria-expanded": String(!!r.theory) }, r.theory ? t("theory_hide") : t("theory_show")),
        infoButton("theory_math", t("theory_show"))),
      r.theory ? renderTheory(r.theory) : null);
  }
  function renderTheory(th) {
    return h("div", { class: "theory", id: "theory" }, h("h3", {}, th.title, " ", infoButton("theory_math", th.title)), h("p", { class: "lead" }, rich(th.intro)),
      ...th.steps.map((s) => h("section", { class: "tstep", "data-tstep": s.id }, h("h4", {}, s.title), s.words.map((w) => h("p", {}, rich(w))),
        s.formulas.length ? s.formulas.map(texBlock) : null,
        s.example ? h("p", { class: "example" }, h("strong", {}, t("in_your_result") + " "), rich(s.example)) : null)));
  }
  async function setTheory(on) {
    if (!state.lastRequest) return;
    const req = Object.assign({}, state.lastRequest, { options: Object.assign({}, state.lastRequest.options, { theory: on }) });
    try {
      const r = await api.allocate(req);
      state.lastRequest = req;
      renderResult(r);
      const target = on ? $("theory") : $("explain"); if (target) target.scrollIntoView(); const b = $("theory-toggle"); if (b) b.focus();
    } catch (e) { /* keep the page as it is */ }
  }
  async function setExplainLevel(level) {
    if (!state.lastRequest) return;
    const req = Object.assign({}, state.lastRequest, { options: Object.assign({}, state.lastRequest.options, { explain_level: level }) });
    try {
      const r = await api.allocate(req);
      state.lastRequest = req;
      renderResult(r);
      const box = $("explain"); box.scrollIntoView(); const btn = box.querySelector('[data-explain-level="' + level + '"]'); if (btn) btn.focus();
    } catch (e) { /* keep the old explanation */ }
  }

  /* ---------------- info dialog ---------------- */
  function openInfo(topic) {
    const dlg = $("info-dialog");
    if (topic === "__notice") {
      $("info-title").textContent = t("info_button");
      $("info-what").textContent = state.questionnaire ? state.questionnaire.notice : (state.notice || "");
      $("info-body").replaceChildren();
    } else {
      const x = state.info[topic];
      if (!x) return;
      $("info-title").textContent = x.title;
      $("info-what").replaceChildren(rich(x.what));
      const fields = x.kind === "definition" ? ["read", "watch"] : ["pros", "assumptions", "cons"];
      $("info-body").replaceChildren(...fields.map((k) =>
        h("section", { class: "info-" + k }, h("h3", {}, t(k)), h("ul", {}, x[k].map((s) => h("li", {}, rich(s)))))));
    }
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
  }

  /* ---------------- glossary ---------------- */
  const CATEGORY_ORDER = ["modules", "risk_measures", "strategies", "profiles", "limits", "questionnaire", "concepts"];
  function renderGlossary() {
    const sec = $("view-glossary");
    const groups = CATEGORY_ORDER.map((c) => [c, Object.entries(state.info).filter(([, x]) => x.category === c).sort((p, q) => p[1].title.localeCompare(q[1].title, state.lang))]);
    sec.replaceChildren(
      h("h1", { id: "h-glossary" }, t("glossary")), h("p", { class: "lead" }, t("glossary_intro")),
      ...groups.filter(([, items]) => items.length).map(([c, items]) =>
        h("section", { class: "card gloss", "data-cat": c }, h("h2", { class: "plain" }, t("cat_" + c)),
          h("dl", {}, items.map(([id, x]) => h("div", { class: "gloss-item", "data-topic-id": id },
            h("dt", {}, x.title, " ", infoButton(id, x.title)), h("dd", {}, rich(x.what))))))),
      h("button", { type: "button", class: "button secondary", id: "gloss-home" }, t("home")));
    $("gloss-home").addEventListener("click", () => show("landing"));
  }

  /* ---------------- navigation ---------------- */
  async function show(view) {
    state.view = view;
    for (const v of VIEWS) $("view-" + v).hidden = v !== view;
    if (view === "glossary") renderGlossary();
    if (view === "landing") renderLanding();
    if (view === "form") await renderForm();
    window.scrollTo(0, 0);
    const heading = document.querySelector("#view-" + view + " h1"); if (heading) { heading.setAttribute("tabindex", "-1"); heading.focus(); }
  }

  async function loadTexts() {
    const i = await api.info();
    state.info = i.topics;
    const q = await call("/v1/questionnaire?level=beginner&language=" + state.lang);
    state.notice = q.notice;
  }

  async function submit(ev) {
    ev.preventDefault();
    const values = readValues();
    const errors = L.validate(state.questionnaire.questions, values);
    showErrors(errors);
    if (Object.keys(errors).length) return;
    state.method = $("method").value;
    const req = L.buildRequest(state.level, state.lang, L.collectAnswers(state.questionnaire.questions, values), state.method);
    holdingsError(null);
    if (state.hmode === "have") {
      const c = L.collectHoldings(state.holdings, state.newCash);
      if (c.error) { holdingsError(c.error); $("holdings").scrollIntoView(); return; }
      req.holdings = c.holdings;
      if (c.newCash > 0) req.new_cash_pln = c.newCash;
    }
    const btn = $("submit"); btn.disabled = true; btn.textContent = t("computing"); formError(null);
    try {
      const token = ($("token").value || "").trim(); if (token) store("prm_token", token);
      const r = await api.allocate(req);
      state.lastRequest = req;
      renderResult(r); show_result_only();
    } catch (e) { formError(e.message + (e.status === 401 ? "" : "")); }
    finally { btn.disabled = false; btn.textContent = t("compute"); }
  }
  function show_result_only() {
    state.view = "result";
    for (const v of VIEWS) $("view-" + v).hidden = v !== "result";
    window.scrollTo(0, 0);
    const hd = $("h-result"); hd.setAttribute("tabindex", "-1"); hd.focus();
  }

  async function setLanguage(lang) {
    state.lang = lang;
    try { localStorage.setItem("prm_lang", lang); } catch (e) { /* ignore */ }
    renderChrome();
    await loadTexts();
    if (state.view === "result" && state.lastRequest) {
      const req = Object.assign({}, state.lastRequest, { language: lang });
      state.lastRequest = req;
      try { renderResult(await api.allocate(req)); show_result_only(); } catch (e) { /* keep the old result */ }
    } else await show(state.view);
  }


  /* ---------------- access to real data ---------------- */
  function fmtUntil(iso) { try { return new Date(iso).toLocaleString(state.lang, { dateStyle: "short", timeStyle: "short" }); } catch (e) { return iso; } }
  function renderAccess() {
    heading($("h-access"), t("access"), "access_token");
    const h_ = state.health || {}, unlocked = !!state.unlock;
    $("l-token").textContent = t("token");
    $("token-unlock").textContent = t("token_unlock");
    $("token-clear").textContent = t("token_clear");
    $("token-clear").hidden = !unlocked;
    $("ask-open").textContent = t("real_button");
    $("token-show").textContent = t("token_show");
    const canAsk = !!h_.access_requests && !h_.requires_token;
    $("ask-open").hidden = unlocked || !canAsk;
    $("token-show").hidden = unlocked || !canAsk;
    $("access-token-row").hidden = !(h_.requires_token || unlocked || state.tokenOpen);
    const real = $("access-real");
    real.hidden = true;
    if (unlocked) $("access-text").textContent = state.unlock.online ? t("unlocked_text") : t("unlocked_text_demo");
    else if (h_.requires_token) $("access-text").textContent = t("access_need") + " " + (h_.contact_email ? t("access_contact") + " " + h_.contact_email : t("access_noemail"));
    else if (h_.is_demo) {
      $("access-text").textContent = t("access_open");
      real.hidden = false; real.textContent = canAsk ? t("real_text") : t("access_noemail");
    } else $("access-text").textContent = t("access_open");
  }
  async function unlockWithToken() {
    const tok = ($("token").value || "").trim(), st = $("access-status");
    if (!tok) { st.textContent = t("unlock_enter"); return; }
    const btn = $("token-unlock"); btn.disabled = true; st.textContent = t("unlock_building");
    try {
      const r = await api.verify();                                    /* may take minutes the first time: the server downloads the data */
      store("prm_token", tok);
      state.unlock = { until: r.expires_at, online: !!r.real_data_online };
      state.universe = null;                                           /* the list of ETFs may differ with real data */
      const key = r.real_data_online ? "unlock_ok" : r.real_data === "failed" || r.real_data === "idle" ? "unlock_failed" : "unlock_noreal";
      st.textContent = t(key).replace("{until}", r.expires_at ? fmtUntil(r.expires_at) : "-");
    } catch (e) {
      state.unlock = null; store("prm_token", "");
      st.textContent = e.status === 401 ? t("unlock_bad") : e.message;
    }
    btn.disabled = false;
    renderAccess(); renderChrome();
  }
  function clearToken() {
    $("token").value = ""; store("prm_token", ""); state.unlock = null; state.tokenOpen = false; state.universe = null;
    $("access-status").textContent = ""; renderAccess(); renderChrome();
  }
  function openAsk() {
    for (const [id, k] of [["ask-title", "ask_title"], ["ask-intro", "ask_intro"], ["l-ask-email", "ask_email"], ["l-ask-why", "ask_why"], ["ask-privacy", "ask_privacy"], ["ask-send", "ask_send"], ["ask-cancel", "ask_cancel"]]) $(id).textContent = t(k);
    $("ask-error").hidden = true; $("ask-done").hidden = true; $("ask-send").disabled = false;
    $("ask-dialog").showModal();
    $("ask-email").focus();
  }
  async function sendAsk(ev) {
    ev.preventDefault();
    const email = $("ask-email").value.trim(), why = $("ask-why").value.trim(), err = $("ask-error");
    err.hidden = true;
    if (!/^[^@\s,;<>]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(email)) { err.textContent = t("ask_email_bad"); err.hidden = false; return; }
    if (why.length < 20) { err.textContent = t("ask_why_short"); err.hidden = false; return; }
    $("ask-send").disabled = true; $("ask-send").textContent = t("ask_sending");
    try {
      await api.askAccess({ email, justification: why, language: state.lang });
      $("ask-done").textContent = t("ask_sent"); $("ask-done").hidden = false;
      $("ask-why").value = "";
      state.tokenOpen = true; renderAccess();
    } catch (e) { err.textContent = e.message; err.hidden = false; $("ask-send").disabled = false; }
    $("ask-send").textContent = t("ask_send");
  }

  async function init() {
    let lang = "en";
    try { lang = localStorage.getItem("prm_lang") || (navigator.language || "en").slice(0, 2); } catch (e) { /* ignore */ }
    state.lang = I18N[lang] ? lang : "en";
    try { state.health = await api.health(); } catch (e) { state.health = { requires_token: false }; }
    const saved = store("prm_token");
    if (saved) {
      $("token").value = saved;
      /* not awaited: the first check can take minutes (the server downloads the real data) and must not hold the page back */
      api.verify().then((r) => { state.unlock = { until: r.expires_at, online: !!r.real_data_online }; renderAccess(); renderChrome(); })
        .catch((e) => { if (e.status === 401) { store("prm_token", ""); $("token").value = ""; } });
    }
    renderChrome();
    try { await loadTexts(); } catch (e) { /* shown when the user starts */ }
    document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => setLanguage(b.dataset.lang)));
    document.addEventListener("click", (ev) => {
      const b = ev.target.closest("button.info"); if (b) return openInfo(b.dataset.topic);
      const l = ev.target.closest("button[data-explain-level]"); if (l) return setExplainLevel(l.dataset.explainLevel);
      const th = ev.target.closest("#theory-toggle"); if (th) return setTheory(th.getAttribute("aria-expanded") !== "true");
      const um = ev.target.closest("[data-use-method]"); if (um) return setCompare(true, um.getAttribute("data-use-method"));
      const cm = ev.target.closest("#compare-toggle"); if (cm) setCompare(cm.getAttribute("aria-expanded") !== "true");
    });
    $("form").addEventListener("submit", submit);
    $("ask-open").addEventListener("click", openAsk);
    $("ask-cancel").addEventListener("click", () => $("ask-dialog").close());
    $("ask-form").addEventListener("submit", sendAsk);
    $("token-show").addEventListener("click", () => { state.tokenOpen = true; renderAccess(); $("token").focus(); });
    $("token-unlock").addEventListener("click", unlockWithToken);
    $("token-clear").addEventListener("click", clearToken);
    bindHoldings();
    $("btn-glossary").addEventListener("click", () => show("glossary"));
    $("method").addEventListener("change", () => { $("method-info").dataset.topic = $("method").value; });
    await show("landing");
    document.body.dataset.ready = "1";
  }
  init();
})();

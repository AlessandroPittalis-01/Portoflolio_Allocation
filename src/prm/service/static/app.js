/* The web page: draws what the API sends, never computes anything about risk. No innerHTML: text is always set as text. */
(function () {
  "use strict";
  const L = window.PRM, I18N = window.I18N;
  const state = { lang: "en", level: null, questionnaire: null, health: null, info: {}, lastRequest: null, view: "landing", method: "risk_budget" };
  const CONCEPTS = ["long_only", "rebalancing", "diversification", "correlation", "covariance_shrinkage", "asset_classes", "etf_ucits"];
  const METHODS = ["risk_budget", "equal_weight", "inverse_vol", "risk_parity", "min_variance", "hrp"];
  const VIEWS = ["landing", "form", "result", "glossary"];
  const $ = (id) => document.getElementById(id);
  const t = (k) => (I18N[state.lang][k] !== undefined ? I18N[state.lang][k] : k);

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
  const api = {
    health: () => call("/v1/health"),
    questionnaire: () => call("/v1/questionnaire?level=" + state.level + "&language=" + state.lang),
    info: () => call("/v1/info?language=" + state.lang),
    allocate: (req) => {
      const headers = { "Content-Type": "application/json" };
      const tok = ($("token").value || store("prm_token") || "").trim();
      if (tok) headers.Authorization = "Bearer " + tok;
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
    d.hidden = !(state.health && state.health.is_demo);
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
    heading($("h-access"), t("access"), "access_token");
    const h_ = state.health || {};
    $("access-token-row").hidden = !h_.requires_token;
    $("l-token").textContent = t("token");
    $("access-text").textContent = h_.requires_token ? t("access_need") : t("access_open");
    const mail = $("access-mail");
    if (h_.requires_token) {
      if (h_.contact_email) {
        mail.hidden = false; mail.textContent = t("access_request");
        mail.href = "mailto:" + h_.contact_email + "?subject=" + encodeURIComponent("Portfolio Risk Manager - access request");
      } else { mail.hidden = true; $("access-text").textContent = t("access_need") + " " + t("access_noemail"); }
    } else mail.hidden = true;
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
        ...q.options.map((o, i) => h("label", { class: "choice" }, h("input", { type: "radio", name: q.id, value: o.id, id: i === 0 ? id : null }), " ", o.text)));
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
    return h("div", { class: "card q", "data-q": q.id },
      h("div", { class: "row between" }, label, infoButton(q.id, q.text)),
      q.help ? h("p", { class: "muted" }, q.help) : null,
      q.explain ? h("div", { class: "why-ask", "data-explain": q.id }, h("strong", {}, t("why_ask") + " "), q.explain) : null, control, h("div", { class: "error", id: id + "-e", role: "alert", hidden: true }));
  }

  function readValues() {
    const v = {};
    for (const q of state.questionnaire.questions) {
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

  async function renderForm() {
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
      if (state.level) { const q = await api.questionnaire(); state.questionnaire = q; $("questions").replaceChildren(...q.questions.map(fieldFor)); }
      else { $("questions").replaceChildren(); }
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

  function renderResult(r) {
    const sec = $("view-result");
    const info = (topic, label) => infoButton(topic, label);
    const metrics = [
      ["portfolio_vol", t("vol"), L.pct(r.risk.vol_model)], ["fx_share", t("fx"), L.pct(r.risk.fx_share)],
      ["var99_1d", t("var"), L.pct(r.risk.var99_1d, 2)], ["es99_1d", t("es"), L.pct(r.risk.es99_1d, 2)],
      ["max_dd", t("dd"), L.pct(r.risk.max_dd_insample)], ["target_status", t("tstatus"), t("t_" + r.risk.target_status)],
    ];
    const label = (id) => (state.info[id] ? state.info[id].title : id);
    const hd = (text, topic) => h("h2", {}, text, " ", info(topic, text));
    sec.replaceChildren(
      h("h1", { id: "h-result" }, t("result_title")),
      h("div", { class: "card summary" },
        h("div", { class: "row between" }, h("h2", {}, t("profile") + ": ", h("span", { id: "profile-name" }, label(r.profile.name)), " ", info(r.profile.name, r.profile.name)),
          h("span", { class: "muted" }, t("data_as_of") + " " + r.data_as_of, " ", info("data_as_of", t("data_as_of")))),
        h("p", {}, "Target vol " + L.pct(r.profile.target_vol) + " | equity ≤ " + L.pct(r.profile.equity_cap, 0) + " | ETF ≤ " + L.pct(r.profile.max_weight_per_etf, 0) +
          " | " + L.pct(r.profile.dd_alert, 0) + " / " + L.pct(r.profile.dd_review, 0) + " ", info("profile_params", t("profile_params")), info("dd_levels", t("dd_levels"))),
        h("h3", {}, t("why"), " ", info("why_profile", t("why"))), h("ul", {}, r.profile.why.map((x) => h("li", {}, x))),
        h("p", {}, t("overall") + ": ", statusBadge(r.overall_status), " ", info("overall_status", t("overall")), " ", h("span", { class: "muted" }, label(r.method)), " ", info(r.method, r.method))),
      r.warnings.length ? h("div", { class: "card warn" }, hd(t("warnings"), "cautions"), h("ul", { id: "warnings" }, r.warnings.map((x) => h("li", {}, x)))) : null,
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
      h("div", { class: "card" }, hd(t("howto"), "how_to_build"), h("ol", { id: "howto" }, r.how_to.map((x) => h("li", {}, x)))),
      renderExplanation(r),
      h("div", { class: "card concepts", id: "concepts" }, h("h2", { class: "plain" }, t("concepts_title")),
        h("ul", { class: "chips" }, CONCEPTS.map((c) => h("li", {}, h("span", {}, state.info[c] ? state.info[c].title : c), " ", info(c, state.info[c] ? state.info[c].title : c))))),
      h("div", { class: "card notice", id: "result-notice" }, h("p", {}, r.disclaimer), h("p", { class: "muted" }, info("in_sample", t("info_insample")), " " + t("info_insample") + "  ", info("general_data", t("info_data")), " " + t("info_data"))),
      h("div", { class: "row" }, h("button", { type: "button", class: "button secondary", id: "back" }, t("back")),
        h("button", { type: "button", class: "button secondary", id: "print" }, t("print"))));
    sec.querySelectorAll("i[data-w]").forEach((i) => { i.style.width = Math.round(Number(i.dataset.w) * 100) + "%"; });
    $("back").addEventListener("click", () => show("form"));
    $("print").addEventListener("click", () => window.print());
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
      ...ex.steps.map((s) => h("section", { class: "step", "data-step": s.id }, h("h3", {}, s.title), s.body.map((p) => h("p", {}, p)))),
      h("div", { class: "row" }, h("button", { type: "button", class: "button secondary", id: "theory-toggle", "aria-expanded": String(!!r.theory) }, r.theory ? t("theory_hide") : t("theory_show")),
        infoButton("theory_math", t("theory_show"))),
      r.theory ? renderTheory(r.theory) : null);
  }
  function renderTheory(th) {
    return h("div", { class: "theory", id: "theory" }, h("h3", {}, th.title, " ", infoButton("theory_math", th.title)), h("p", { class: "lead" }, th.intro),
      ...th.steps.map((s) => h("section", { class: "tstep", "data-tstep": s.id }, h("h4", {}, s.title), s.words.map((w) => h("p", {}, w)),
        s.formulas.length ? h("pre", { class: "formula" }, s.formulas.join("\n")) : null,
        s.example ? h("p", { class: "example" }, h("strong", {}, t("in_your_result") + " "), s.example) : null)));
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
      $("info-what").textContent = x.what;
      const fields = x.kind === "definition" ? ["read", "watch"] : ["pros", "assumptions", "cons"];
      $("info-body").replaceChildren(...fields.map((k) =>
        h("section", { class: "info-" + k }, h("h3", {}, t(k)), h("ul", {}, x[k].map((s) => h("li", {}, s))))));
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
            h("dt", {}, x.title, " ", infoButton(id, x.title)), h("dd", {}, x.what)))))),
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

  async function init() {
    let lang = "en";
    try { lang = localStorage.getItem("prm_lang") || (navigator.language || "en").slice(0, 2); } catch (e) { /* ignore */ }
    state.lang = I18N[lang] ? lang : "en";
    try { state.health = await api.health(); } catch (e) { state.health = { requires_token: false }; }
    const saved = store("prm_token"); if (saved) $("token").value = saved;
    renderChrome();
    try { await loadTexts(); } catch (e) { /* shown when the user starts */ }
    document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => setLanguage(b.dataset.lang)));
    document.addEventListener("click", (ev) => {
      const b = ev.target.closest("button.info"); if (b) return openInfo(b.dataset.topic);
      const l = ev.target.closest("button[data-explain-level]"); if (l) return setExplainLevel(l.dataset.explainLevel);
      const th = ev.target.closest("#theory-toggle"); if (th) setTheory(th.getAttribute("aria-expanded") !== "true");
    });
    $("form").addEventListener("submit", submit);
    $("btn-glossary").addEventListener("click", () => show("glossary"));
    $("method").addEventListener("change", () => { $("method-info").dataset.topic = $("method").value; });
    await show("landing");
    document.body.dataset.ready = "1";
  }
  init();
})();

/* Pure functions of the web page (no DOM): tested with `node --test tests/js`. */
(function (root) {
  "use strict";

  function parseNumber(text) {
    if (typeof text === "number") return text;
    const t = String(text === undefined || text === null ? "" : text).trim().replace(",", ".");
    if (t === "" || !/^[-+]?(\d+\.?\d*|\.\d+)$/.test(t)) return NaN;
    return Number(t);
  }

  /* The page shows percentages for questions whose unit is "fraction"; the API wants fractions. */
  function toApiValue(q, raw) {
    if (q.type === "boolean") return raw === true || raw === "true";
    if (q.type === "choice") return raw;
    let v = parseNumber(raw);
    if (Number.isNaN(v)) return NaN;
    if (q.unit === "fraction") {
      v = v / 100;
      if (q.max !== null && q.max <= 0) v = -Math.abs(v);       // drawdowns are negative: "25" means -25%
    }
    return Math.round(v * 1e9) / 1e9;
  }

  function isEmpty(raw) { return raw === undefined || raw === null || String(raw).trim() === ""; }

  /* answers = {id: apiValue}; empty optional answers are left out */
  function collectAnswers(questions, values) {
    const out = {};
    for (const q of questions) {
      const raw = values[q.id];
      if (q.type !== "boolean" && isEmpty(raw)) continue;
      if (q.type === "boolean" && raw === undefined) continue;
      out[q.id] = toApiValue(q, raw);
    }
    return out;
  }

  /* Same rules as the server (prm.service.questionnaire.validate_answers); returns {id: errorKey} */
  function validate(questions, values) {
    const errors = {};
    for (const q of questions) {
      const raw = values[q.id];
      const missing = q.type === "boolean" ? raw === undefined : isEmpty(raw);
      if (missing) { if (q.required) errors[q.id] = "required"; continue; }
      if (q.type === "choice") {
        if (!q.options.some((o) => o.id === raw)) errors[q.id] = "option";
      } else if (q.type === "integer" || q.type === "number") {
        const v = toApiValue(q, raw);
        if (Number.isNaN(v)) errors[q.id] = "number";
        else if (q.type === "integer" && q.unit !== "fraction" && !Number.isInteger(v)) errors[q.id] = "integer";
        else if (v < q.min - 1e-12 || v > q.max + 1e-12) errors[q.id] = "range";
      }
    }
    return errors;
  }

  function displayBounds(q) {
    if (q.unit !== "fraction") return { min: q.min, max: q.max, suffix: "" };
    const a = Math.abs(q.min * 100), b = Math.abs(q.max * 100);
    return { min: Math.min(a, b), max: Math.max(a, b), suffix: "%" };
  }

  function buildRequest(level, language, answers, method) {
    const req = { schema_version: "1", level: level, language: language, answers: answers };
    if (method) req.options = { method: method };
    return req;
  }

  function pct(x, digits) {
    if (x === null || x === undefined || Number.isNaN(x)) return "n/a";
    return (x * 100).toFixed(digits === undefined ? 1 : digits) + "%";
  }

  function boundsText(lim) {
    const lo = lim.lower, up = lim.upper, d = lim.id === "var99_1d" ? 2 : 1;
    if (lo !== null && up !== null) return pct(lo, d) + " to " + pct(up, d);
    if (up !== null) return "≤ " + pct(up, d);
    if (lo !== null) return "≥ " + pct(lo, d);
    return "";
  }

  function statusKey(s) { return { GREEN: "ok", AMBER: "watch", RED: "out" }[s] || "na"; }

  function weightsTotal(weights) { return Math.round(weights.reduce((a, w) => a + w.weight, 0) * 1000) / 1000; }

  const api = { parseNumber, toApiValue, collectAnswers, validate, displayBounds, buildRequest, pct, boundsText, statusKey, weightsTotal };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.PRM = api;
})(typeof window !== "undefined" ? window : globalThis);

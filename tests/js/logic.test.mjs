// Run with: node --test tests/js
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const L = require("../../src/prm/service/static/logic.js");
const I18N = require("../../src/prm/service/static/i18n.js");

const Q = [
  { id: "horizon_years", type: "integer", required: true, unit: "years", min: 1, max: 40, options: null },
  { id: "loss_reaction", type: "choice", required: true, unit: null, min: null, max: null, options: [{ id: "sell" }, { id: "wait" }] },
  { id: "needs_money_within_3y", type: "boolean", required: true, unit: null, min: null, max: null, options: null },
  { id: "var99_1d_tolerance", type: "number", required: true, unit: "fraction", min: 0.004, max: 0.04, options: null },
  { id: "max_drawdown_tolerance", type: "number", required: true, unit: "fraction", min: -0.4, max: -0.05, options: null },
  { id: "equity_cap", type: "number", required: false, unit: "fraction", min: 0, max: 0.85, options: null },
];

test("parseNumber accepts comma and rejects text", () => {
  assert.equal(L.parseNumber("1,5"), 1.5);
  assert.equal(L.parseNumber(" 12 "), 12);
  assert.ok(Number.isNaN(L.parseNumber("abc")));
  assert.ok(Number.isNaN(L.parseNumber("")));
  assert.ok(Number.isNaN(L.parseNumber("1e5")));
});

test("percent inputs become API fractions; drawdown is negative", () => {
  assert.equal(L.toApiValue(Q[3], "1.5"), 0.015);
  assert.equal(L.toApiValue(Q[4], "25"), -0.25);
  assert.equal(L.toApiValue(Q[4], "-25"), -0.25);
  assert.equal(L.toApiValue(Q[0], "12"), 12);
  assert.equal(L.toApiValue(Q[2], "true"), true);
  assert.equal(L.toApiValue(Q[2], "false"), false);
});

test("collectAnswers leaves out empty optional answers and keeps false", () => {
  const a = L.collectAnswers(Q, { horizon_years: "12", loss_reaction: "wait", needs_money_within_3y: false, var99_1d_tolerance: "2", max_drawdown_tolerance: "20", equity_cap: "" });
  assert.deepEqual(a, { horizon_years: 12, loss_reaction: "wait", needs_money_within_3y: false, var99_1d_tolerance: 0.02, max_drawdown_tolerance: -0.2 });
});

test("validate mirrors the server rules", () => {
  assert.deepEqual(L.validate(Q, {}), { horizon_years: "required", loss_reaction: "required", needs_money_within_3y: "required", var99_1d_tolerance: "required", max_drawdown_tolerance: "required" });
  const ok = { horizon_years: "12", loss_reaction: "sell", needs_money_within_3y: true, var99_1d_tolerance: "1.5", max_drawdown_tolerance: "25" };
  assert.deepEqual(L.validate(Q, ok), {});
  assert.equal(L.validate(Q, { ...ok, horizon_years: "0" }).horizon_years, "range");
  assert.equal(L.validate(Q, { ...ok, horizon_years: "2.5" }).horizon_years, "integer");
  assert.equal(L.validate(Q, { ...ok, horizon_years: "x" }).horizon_years, "number");
  assert.equal(L.validate(Q, { ...ok, loss_reaction: "panic" }).loss_reaction, "option");
  assert.equal(L.validate(Q, { ...ok, var99_1d_tolerance: "9" }).var99_1d_tolerance, "range");
  assert.equal(L.validate(Q, { ...ok, max_drawdown_tolerance: "2" }).max_drawdown_tolerance, "range");
  assert.equal(L.validate(Q, { ...ok, equity_cap: "90" }).equity_cap, "range");
  assert.equal(L.validate(Q, { ...ok, equity_cap: "60" }).equity_cap, undefined);
});

test("displayBounds shows percent magnitudes", () => {
  assert.deepEqual(L.displayBounds(Q[4]), { min: 5, max: 40, suffix: "%" });
  assert.deepEqual(L.displayBounds(Q[0]), { min: 1, max: 40, suffix: "" });
});

test("buildRequest follows contract v1", () => {
  assert.deepEqual(L.buildRequest("beginner", "it", { a: 1 }, "hrp"), { schema_version: "1", level: "beginner", language: "it", answers: { a: 1 }, options: { method: "hrp" } });
  assert.equal(L.buildRequest("beginner", "en", {}).options, undefined);
});

test("formatters", () => {
  assert.equal(L.pct(0.0912), "9.1%");
  assert.equal(L.pct(0.0206, 2), "2.06%");
  assert.equal(L.pct(null), "n/a");
  assert.equal(L.boundsText({ id: "fx_share", lower: null, upper: 0.3 }), "≤ 30.0%");
  assert.equal(L.boundsText({ id: "max_dd", lower: -0.2, upper: null }), "≥ -20.0%");
  assert.equal(L.boundsText({ id: "portfolio_vol", lower: 0.08, upper: 0.1 }), "8.0% to 10.0%");
  assert.deepEqual(["GREEN", "AMBER", "RED", "N/A"].map(L.statusKey), ["ok", "watch", "out", "na"]);
  assert.equal(L.weightsTotal([{ weight: 0.3 }, { weight: 0.7 }]), 1);
});

test("every page text exists in both languages", () => {
  assert.deepEqual(Object.keys(I18N.en).sort(), Object.keys(I18N.it).sort());
  for (const lang of ["en", "it"]) for (const [k, v] of Object.entries(I18N[lang])) assert.ok(String(v).trim(), `${lang}.${k} is empty`);
});

test("collectHoldings: valid rows, empty rows ignored, errors by code", () => {
  const ok = L.collectHoldings([{ asset_id: "A", amount: "1 000,5" }, { asset_id: "", amount: "" }, { asset_id: "B", amount: "200" }], "50");
  assert.equal(ok.error, null);
  assert.deepEqual(ok.holdings.map((h) => h.asset_id), ["A", "B"]);
  assert.equal(ok.newCash, 50);
  assert.equal(L.collectHoldings([{ asset_id: "A", amount: "" }], "").error, "incomplete");
  assert.equal(L.collectHoldings([{ asset_id: "A", amount: "-3" }], "").error, "amount");
  assert.equal(L.collectHoldings([{ asset_id: "A", amount: "1" }, { asset_id: "A", amount: "2" }], "").error, "duplicate");
  assert.equal(L.collectHoldings([{ asset_id: "", amount: "" }], "").error, "empty");
  assert.equal(L.collectHoldings([{ asset_id: "A", amount: "1" }], "x").error, "cash");
});

test("money groups thousands", () => { assert.equal(L.money(1234567.4), "1 234 567 PLN"); assert.equal(L.money(1000, "EUR"), "1 000 EUR"); });

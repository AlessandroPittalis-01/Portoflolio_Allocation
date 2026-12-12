# Web version of the calculator: design (draft v0.1, for review before any code)

Status: **v0.3**. Steps 1-3 and a first working page exist (see section 7). Step 1 (service layer: questionnaire, mapping, `allocate_request`, tests) is implemented in `src/prm/service/` and `config/questionnaire.yaml`; the API and the UI are not. It follows the owner's request of 2026-12-06 and three answers:
audience = educational, invitation only; the site returns RESULTS, never the underlying market data; a visible notice
that everything is for study. Four points were not answered and are ASSUMED (change them if wrong):
1. stack = **FastAPI (Python) for the calculator + React for the UI**;
2. first milestone = **JSON contract + API**, then the questionnaire, then the UI;
3. output = **model portfolios by profile** (prudent / balanced / dynamic) as default; tailored calculation later;
4. the existing engine is reused as it is: `allocate(...)` already takes a `Profile`, so the site only has to build one.

## 1. Architecture

```
React UI  --JSON request-->  FastAPI  -->  prm.service.allocate_request()  -->  prm.allocation.allocate()
          <--JSON response--              (validation, limits, rounding)        (data loaded from a snapshot)
```
- **Stateless API.** Each request is computed from a prepared data snapshot (parquet/CSV of PLN and local returns,
  the output of stages 01-03). No prices are downloaded while a user waits.
- **Refresh job.** A scheduled command (stage 01-03 + a snapshot export) updates the snapshot, for example once a day.
  The API never exposes prices or returns: only weights, risk numbers and limits.
- **No database of people.** The request is processed and forgotten. Logs keep a request id, time, profile name and
  status, never the answers of the questionnaire.
- **Same code, same tests.** The service layer is thin; the maths stays in `prm.*`.

## 2. Access: educational, authorised by the owner
- The site is not promoted. A visitor sees the landing page and a form "request access" (name, email, reason).
- The request arrives by email to the owner, who grants access by issuing an **invitation token** (CLI command
  `python -m prm.service.tokens create --email x@y --days 30`). Tokens are stored hashed with an expiry; the API
  checks `Authorization: Bearer <token>` and rate-limits per token.
- Revoking = deleting the token. No passwords, no accounts, no personal data beyond the email in the owner's inbox.

## 3. JSON contract (v1)
Questionnaire `GET /v1/questionnaire?level=beginner|intermediate|expert&language=en|it` returns the questions of that level
already translated (id, type, text, help, bounds, options) plus the notice text. The UI only draws what it receives.

Request `POST /v1/allocate`
```json
{
  "schema_version": "1",
  "level": "beginner | intermediate | expert",
  "language": "en | it",
  "answers": {"horizon_years": 12, "loss_reaction": "wait", "needs_money_within_3y": false},
  "options": {"method": "risk_budget"}
}
```
Expert answers use numbers (fractions): `{"horizon_years": 15, "var99_1d_tolerance": 0.015, "max_drawdown_tolerance": -0.25,
"equity_cap": 0.6, "max_weight_per_etf": 0.4, "needs_money_within_3y": false}` (the last two are optional).
Unknown, missing, mistyped or out-of-bounds answers are rejected, never ignored.

Response (all texts in the requested language)
```json
{
  "schema_version": "1", "request_id": "...", "data_as_of": "2026-12-04", "language": "en", "level": "beginner",
  "method": "risk_budget",
  "profile": {"name": "balanced", "target_vol": 0.09, "equity_cap": 0.60, "max_weight_per_etf": 0.40,
              "dd_alert": -0.12, "dd_review": -0.20, "why": ["Your answer on \"investment horizon\" points to the balanced profile."]},
  "weights": [{"asset_id": "allworld_vanguard", "name": "...", "isin": "...", "asset_class": "equity", "weight": 0.354}],
  "risk": {"vol_model": 0.09, "fx_share": 0.32, "var99_1d": 0.0206, "es99_1d": 0.0254, "max_dd_insample": -0.179,
           "risk_shares": {"allworld_vanguard": 0.479}, "risky_share": 0.97, "target_status": "on_target"},
  "limits": [{"id": "fx_share", "label": "...", "value": 0.323, "lower": null, "upper": 0.30, "status": "RED"}],
  "overall_status": "RED",
  "warnings": ["..."],
  "disclaimer_id": "edu-v1", "disclaimer": "Educational project. ..."
}
```
Errors: HTTP 400 with `{"error": "invalid_field", "field": "...", "message": "..."}` for bad input, 401 for a missing
or expired token, 429 for rate limits, 503 if the snapshot is older than a set age. Schemas are written with pydantic,
so the same file generates the OpenAPI documentation that the UI uses.

## 4. Questionnaire -> limits (IMPLEMENTED in step 1; numbers `[PROPOSED]`, to be confirmed by the owner)
The questionnaire **adapts to the experience level** (the level is the first choice of the user) and exists in English and
Italian (`config/questionnaire.yaml`, every text in both languages, checked by a test).

| Level | Questions | What the person states |
|---|---|---|
| beginner | horizon (years), reaction to a 20% loss (sell / wait / buy more), money needed within 3 years | no risk numbers: words only |
| intermediate | horizon, acceptable temporary loss (about 10 / 20 / 30%), money needed within 3 years | a loss level, no statistics |
| expert | horizon, 1-day VaR 99% tolerance, drawdown that triggers a review, optional equity cap and max weight per ETF, money needed within 3 years | the risk numbers themselves, inside hard bounds |

**Beginner / intermediate: the most prudent answer wins.** Each answer gives a rank (0 prudent, 1 balanced, 2 dynamic); the
final profile is the lowest rank. Horizon bands: under 5 years -> prudent, 5 to 10 -> balanced, over 10 -> dynamic.
Money needed within 3 years forces prudent. The parameters are those of `config/profiles.yaml`.

**Expert: numbers translated and bounded.**
- VaR -> volatility, normal approximation: vol = VaR x sqrt(252) / 2.326 (VaR 1.47% -> vol 10%, as in `config/limits.yaml`).
- Drawdown -> volatility, rule of thumb: vol <= |drawdown| / 1.8 (the three standard profiles have 1.85 to 2.5). Heuristic, not a theorem.
- target vol = the lower of the two, then bounded by: the ceiling of the horizon / liquidity rank (an expert with a 4-year horizon
  cannot exceed the prudent profile), a hard cap of 14% for any user, and a floor of 6% (EUR ETFs measured in PLN cannot go lower;
  the user is told). Equity cap: the lower of the stated one, the ceiling of the rank and 85%.
- Every cut is returned as a warning in the user's language: nothing is changed silently.

Why bounds for experts too: a stated number is not a suitability check, and an educational site must not output a portfolio
more aggressive than horizon and liquidity allow. This is a design choice the owner can relax (drawback: an expert who really
can take more risk gets a capped answer).

**Limits shown in the answer** (computed on the returned portfolio): volatility within target +/- 1 point, FX share <= 30%, equity
weight <= cap, largest ETF <= cap, class risk-share gap <= 10 points, in-sample historical VaR 99% <= Gaussian VaR at the target
volatility, worst historical drawdown not below the review level. The owner's accepted exception on the FX share (decision 45) is
personal: site users see a plain RED and the warning. Missing from the contract on purpose: income, wealth, tax data.

## 5. Notices and legal framing (draft; to check with a lawyer before any public opening)
I am not a lawyer. A disclaimer does not by itself keep a tool outside financial regulation: what counts is what the site
does. A tool that asks about a person's situation and returns a portfolio with named ETFs can be read as investment advice
(MiFID II; in Poland the KNF supervises it), whatever the label. Choices that lower the risk:
- model portfolios for profiles, not "buy this" for a person; no links to brokers; no order buttons;
- every result page repeats the notice; the info button opens the full text;
- invitation only, educational audience, no marketing;
- no personal data kept (GDPR: the less stored, the less to protect); a short privacy text says exactly this;
- market data are never returned, only computed results (provider licences usually forbid redistributing prices);
- a legal review before the site is opened beyond people the owner knows.

Draft text (edu-v1), shown in the info button and on every result:
> Educational project. This tool is a study of risk-based portfolio construction on historical data. It is not
> investment advice, not a recommendation and not a suitability assessment. Results are computed on past data, are
> not forecasts and can be very different from real outcomes. Access is by invitation of the author. Do not enter
> personal or sensitive data: answers are not stored. Do not make financial decisions on these results.
(An Italian version goes next to it: "Progetto didattico. ...")

## 6. Landing page (what the site offers)
1. **Portfolio allocation** (first module, built on this engine): questionnaire -> model portfolio, risk numbers, limits.
2. Ideas for later modules, each one shown as "coming" only when it exists, never promised before:
   risk report of a portfolio (VaR/ES, stress tests), drawdown simulator (bootstrap), FX hedge explorer, method
   comparison (equal weight vs risk parity vs HRP), a "how it works" page with the maths of `METHODOLOGY.md`.
3. Always visible: info button (notice), "request access", link to the methodology, and the date of the data.

## 7. Build order (each step small, tested, reviewed before the next)
1. **DONE** `prm.service`: pydantic schemas, adaptive bilingual questionnaire, answers -> profile, `allocate_request()`.
2. **DONE** snapshot export (`pipeline/16_export_snapshot.py`) and loader, staleness check (`PRM_MAX_AGE_DAYS`, default 10 days: the API answers 503).
3. **DONE** HTTP API on **Starlette** (the base of FastAPI; same pydantic contract): `/v1/health`, `/v1/questionnaire`, `/v1/info`, `/v1/allocate`;
   invitation tokens (hashed, expiry, CLI), rate limit, security headers, JSON errors. FastAPI itself was not installable in the
   build sandbox (PyPI blocked), so the thin HTTP layer uses Starlette; moving to FastAPI later changes only `api.py`.
4. **DONE (first version)** the page: plain HTML + JavaScript served by the API (no build step, no React yet): landing, adaptive
   questionnaire, result with limits, "how to build it", info buttons (pros / assumptions / cons from `config/info.yaml`), EN / IT.
   React can replace it later without touching the API, because the page only uses the JSON contract.
5. **DONE (files)** demo deployment on Google Cloud Run: `Dockerfile`, `docs/DEPLOY_CLOUD_RUN_it.md` (demo open, real data only with tokens). Next: your feedback on the page; real snapshot; a private instance with real data only after the legal check of section 5.

**Tests of the interface:** Python tests of every endpoint and of the flows the page performs (every option of every question
generates a valid request), JavaScript tests of the page logic (`node --test tests/js/logic.test.mjs`), and browser tests with
Playwright (landing, three levels, validation, info buttons, language switch, token, service down). Info texts are checked for completeness.

## 8. Risks and limits to keep in mind
- Results are in-sample on one history; the UI must say it next to every number (the engine already prints these cautions).
- With ~5-7 years of common data for some ETFs, the answers can change when the snapshot is refreshed: show the data date.
- The FX share limit is RED for the owner's own portfolio and accepted (IPS 45): for other profiles the same limit
  would apply as a warning, not as a block. To decide whether the site shows the owner's limits or its own.
- Security: tokens, rate limits, input validation, no secrets in the repo, dependencies pinned.

## v0.4 - modules and definitions

- Landing: three modules (allocation open; instrument risk metrics and equity research 'coming soon'), each with an info button.
- `config/info.yaml` topics have `kind` (decision | definition) and `category`; `GET /v1/info` returns both. A Glossary view (header button) lists every topic by category.
- Rule: any new heading or column that names a concept gets an info topic; `tests/test_site_guard.py` and the browser tests enforce it.

## v0.5 - longer questionnaire and final explanation

- Questions: beginner 6, intermediate 8, expert 11. Every question has `explain` (and optionally `explain_expert`) shown under it.
- `POST /v1/allocate` returns `explanation` (8 steps, level = `options.explain_level` or the questionnaire level) and `profile.fx_cap`.
- Texts: `config/explanation.yaml`; rendering and placeholders: `prm.service.explain`; tests render every method x level x language.

## v0.6 - theory view and reasons for limits

- `options.theory = true` adds `theory` (12 steps: words, formulas, example) to the answer; texts in `config/theory.yaml`.
- `limits[].note` explains why a limit is RED / AMBER. Open question: with the demo data every combination ends outside some limit (FX share, VaR, drawdown); to be decided whether limits or demo data change.

## v0.7 - portfolio check and comparison of methods

- `holdings` (max 20, ETFs of `GET /v1/universe`) and `new_cash_pln` in the request add `check` to the answer; `options.compare = true` adds `comparison` (user's portfolio + 6 methods). Stateless: holdings are never stored.
- Page: radio "start from scratch / I already have a portfolio", rows ETF + amount, check card (metrics, limits, trades, steps, formulas), compare card with toggle `#compare-toggle`. Texts: `config/portfolio_check.yaml`; 11 new definition topics.
- Honest limits: in-sample numbers, demo data synthetic, no taxes or costs, only the universe ETFs.

## v0.8 - currency question, limits explained, method choice

- `base_currency` (all levels, no rank): PLN or EUR. Response field `currency`; with EUR no `fx_share` limit row, `profile.fx_cap` is null, amounts of the check are in EUR (fields are still named `*_pln`, schema "1" unchanged).
- `limit_basis` (+ `limit_basis_title`, `limit_basis_intro`): per limit rule, reason and driver answers; card "How your answers became limits".
- Comparison table: button "Use this method" re-runs the request with `options.method` and `compare` on.
- Demo data: volatility clusters, fat tails (see IPS decision 52).

## v0.9 - USD and real-data request

- `base_currency` gets a third option `usd` (response `currency` = "USD"; texts and labels use `{pair}` = EUR/USD, `{ccy}` = USD). `EngineData.usdpln` is optional: without it the answer falls back to PLN with a warning (`warn_currency_fallback_usd`).
- Snapshot: optional `usdpln.csv.gz`; stage 03 writes `data/processed/usdpln.csv`. Schema "1" unchanged.
- Demo site: card "Access" explains real data and shows a button that opens a `mailto:` link to `contact_email` (from `/v1/health`, set with `PRM_CONTACT_EMAIL`). No form, no server-side email, nothing stored. Approval is manual: a 24-hour token created with the tokens CLI.

## v0.10 - EUR only

- Questions `base_currency` and `fx_tolerance` removed (6 / 7 / 10 questions). Currency is `options.currency` (EUR default, PLN or USD accepted by the API, not shown by the site). Schema "1" unchanged (new optional field).

## v0.11 - real-data request inside the site

- New endpoints: `POST /v1/access/request`, `GET|POST /v1/access/approve`, `GET /v1/access/verify`; `/v1/health` adds `access_requests` and `real_data_online`. `create_app(access=, real_ctx=, real_manifest=)`. Schema "1" unchanged.
- A signed token (`prm1.<email>.<expiry>.<signature>`) selects the real data set; an invalid or expired token is a 401, never a silent fallback to the demo.
- UI: popup (email, justification), token field with Unlock / Back to demo data. The `mailto:` button of v0.9 is gone.

## v0.12 - live real data

- `create_app(real_source=)`: `StaticReal` (data already in memory) or `LiveReal` (`PRM_REAL_LIVE=1`). `/v1/access/verify` returns `real_data`: ready | building | failed | idle | off (and `real_data_online` = ready) and, for a good token, triggers the build. `/v1/allocate` with a token while the data are not ready: 503 `real_data_building` / `real_data_failed`.
- UI: Unlock shows a waiting message, then "Real data active until ..." only when the data are really there; otherwise "token valid, but you are still on demo data".
- The Dockerfile now copies `pipeline/` (and `.dockerignore` no longer excludes it).

## v0.13 - profiles reach their targets in EUR

- The service loads `config/profiles_eur.yaml` (targets 5 / 7.5 / 10%). `allocate_request` first calls `solve_equity_budget` and uses the solved budgets for the allocation, the class-risk limit and the explanation; `profile.why` gets `why_equity_budget` or `why_equity_budget_unreachable`. Schema "1" unchanged.

## v0.14 - short answer, backtest, charts, real formulas

- The result page: (1) "Your answer in short" card (one sentence, four key numbers, class split bar, money-vs-risk bars), (2) warnings, (3) the backtest card, (4) four collapsible groups (numbers and limits / own portfolio / how it was built + mathematics / compare methods), (5) concepts and the notice. `Open all details` opens every group (flag `prm_expand` in sessionStorage, also used by the browser tests).
- `POST /v1/backtest` takes the same body as `/v1/allocate` and returns curves sampled weekly (growth of 100, drawdown, class shares), a metrics table and the four "why" sentences. About 2 seconds on 8 years of demo data; computed in the thread pool; same rate limit as the allocation. Only results leave the server, never prices or returns. Texts: `config/backtest_text.yaml`.
- Charts are hand-made SVG (`static/charts.js`, no library, no innerHTML), colours come from CSS variables (dark mode), every chart has an `aria-label` with its main numbers and a hover readout.
- Formulas: LaTeX in the YAML files (`$...$` inside texts, whole lines in `formulas` lists), rendered by KaTeX 0.19.1 (MIT, copy in `static/vendor/katex/`) with `output: "mathml"`, so no CSS, no fonts and no inline style are needed. If KaTeX fails to load, the LaTeX source is shown as text.
- Mobile layout: known to be rough on phones (tables, wide charts); postponed to "day 2".

## v0.15 - currency and currency-risk questions

- Two optional questions in every level: `base_currency` (preselected EUR) and `fx_hedge` (preselected "keep"). A question can carry `show_if: {question: [options]}` in questionnaire.yaml; the API passes it through and the page hides the card (and leaves it out of the request) until the condition holds. Questionnaire sizes are now 8 / 9 / 12 including the conditional one.
- The server reads the currency from the answer; `options.currency` stays as the default for API users.
- `fx_hedge = remove`: `base_returns(data, currency, hedge=True)` applies `hedged_pln_returns` with the ratios and cost of the `site` block of `config/fx_hedge.yaml`. Allocation, limits, comparison, check and backtest all use the hedged series.

## v0.52 - fixes after the owner's test

- The result page no longer writes the word "null" when there is no portfolio check (`replaceChildren` ignores nothing: empty slots are filtered).
- Opening the group "Compare the six methods" starts the comparison by itself (a loading line, an error line if the call fails); the inner button still works.
- All ASCII mathematics of `config/explanation.yaml` (w' S w, sigma_p, sqrt(...), sum_i, rho_ij, ...) is now LaTeX between `$` signs in English and Italian; a guard test (`TestNoPlainTextMath`) forbids ASCII notation outside `$`. The examples of the theory section are drawn with the same `rich()` function.
- Going back from a result keeps the answers of the questionnaire.

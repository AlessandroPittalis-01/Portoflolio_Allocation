# Web version of the calculator: design (draft v0.1, for review before any code)

Status: **proposal**. Nothing here is implemented yet. It follows the owner's request of 2026-12-06 and three answers:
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
Request `POST /v1/allocate`
```json
{
  "schema_version": "1",
  "questionnaire": {
    "experience": "none | some | experienced",
    "horizon_years": 10,
    "loss_tolerance": "stop_at_minus_10 | stop_at_minus_20 | stop_at_minus_30",
    "monthly_contribution_pln": 2000,
    "needs_money_within_3y": false
  },
  "options": {"method": "risk_budget"}
}
```
Response
```json
{
  "schema_version": "1",
  "request_id": "...",
  "data_as_of": "2026-12-04",
  "profile": {"name": "balanced", "target_vol": 0.09, "equity_cap": 0.60, "max_weight_per_etf": 0.40,
              "dd_alert": -0.12, "dd_review": -0.20, "why": ["horizon 10 years", "stop at -20%"]},
  "weights": [{"asset_id": "allworld_vanguard", "name": "...", "isin": "...", "class": "equity", "weight": 0.354}],
  "risk": {"vol_model": 0.09, "fx_share": 0.32, "var99_1d": 0.0206, "es99_1d": 0.0254, "max_dd_insample": -0.179,
           "risk_shares": {"allworld_vanguard": 0.479}},
  "limits": [{"id": "fx_share", "value": 0.323, "limit": 0.30, "status": "RED"}],
  "warnings": ["in-sample numbers, not a forecast", "volatility target not reachable without leverage"],
  "disclaimer_id": "edu-v1"
}
```
Errors: HTTP 400 with `{"error": "invalid_field", "field": "...", "message": "..."}` for bad input, 401 for a missing
or expired token, 429 for rate limits, 503 if the snapshot is older than a set age. Schemas are written with pydantic,
so the same file generates the OpenAPI documentation that the UI uses.

## 4. Questionnaire -> limits (PROPOSAL, to be decided by the owner)
Principle: **the most prudent answer wins**. Each answer gives a profile; the final profile is the most cautious of them.
| Answer | prudent | balanced | dynamic |
|---|---|---|---|
| experience | none | some | experienced |
| horizon | under 5 years | 5-10 years | over 10 years |
| loss tolerance (stop contributing at) | -10% | -20% | -30% |
| money needed within 3 years | yes -> forces prudent | | |
The profile parameters are those already in `config/profiles.yaml` (illustrative, `[CALIBRATE]`). Missing from the
contract on purpose: income, wealth, tax data. The tool does not assess suitability.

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
1. `prm.service`: pydantic schemas + `allocate_request()` + tests with synthetic data (no web yet).
2. Snapshot export from stages 01-03 and a loader; staleness check.
3. FastAPI app: `/v1/allocate`, `/v1/health`, token check, rate limit, error format; API tests.
4. Questionnaire mapping (section 4) after the owner decides the numbers.
5. React UI: landing page, access request, questionnaire, result page, info button.
6. Deployment (small container, HTTPS, secrets outside the repo) only after the legal check of section 5.

## 8. Risks and limits to keep in mind
- Results are in-sample on one history; the UI must say it next to every number (the engine already prints these cautions).
- With ~5-7 years of common data for some ETFs, the answers can change when the snapshot is refreshed: show the data date.
- The FX share limit is RED for the owner's own portfolio and accepted (IPS 45): for other profiles the same limit
  would apply as a warning, not as a block. To decide whether the site shows the owner's limits or its own.
- Security: tokens, rate limits, input validation, no secrets in the repo, dependencies pinned.

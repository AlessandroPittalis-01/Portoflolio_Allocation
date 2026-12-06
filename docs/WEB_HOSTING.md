# Where to see the site, and what it costs (checked 2026-12-06)

Free-tier rules change often: **check each provider's page before relying on them**. Sources: provider pages and comparison
articles found on 2026-12-06 (Render, Fly.io, SnapDeploy "state of free hosting 2026", KDnuggets); they disagree on some points
(one Render article says its free tier ended, others say it exists), so nothing below is a promise.

## 1. Now: on your computer or in the Codespace (free, no URL to buy)
```
PORT=8000 python -m prm.service.serve
```
In the Codespace, VS Code shows the forwarded port 8000 ("Ports" tab) with a link `https://<name>-8000.app.github.dev`. It is
**private** (only you, logged in to GitHub). To let one person look at it you can change the port visibility to public for a
short time: anyone with the link can then open it, so use the demo data only. Codespaces have a free monthly allowance and stop when idle.

## 2. A link that stays online (free or almost)
| Option | Cost | Notes |
|---|---|---|
| Render (web service) | free tier if still offered, otherwise a few USD / month | sleeps after ~15 min idle, first request slow (30-50 s) |
| Google Cloud Run | free monthly quota, needs a billing account | scales to zero; pay only above the quota |
| Fly.io | no free tier for new accounts (per Fly/Render pages) | pay-as-you-go, card required |
| Hugging Face Spaces | static free; Docker spaces reported as paid | check before use |
You get a free address such as `name.onrender.com`. **A custom domain is optional** (about 10 EUR per year); it is not needed to work.

## 3. Before any link leaves your circle
- Run with a token file (`PRM_TOKENS`), so only invited people can compute. Without tokens the server refuses to start on real data.
- Keep `snapshot/` and `tokens.json` out of git (already in `.gitignore`) and out of the hosting build; upload the snapshot as a private file or secret.
- Real data come from Yahoo Finance: its terms limit redistribution. The site returns results, never prices, but check this and
  the MiFID II / KNF points in `docs/WEB_DESIGN.md` section 5 (legal review) before opening to people you do not know.
- Use the **demo** mode (default) for anything public: it shows the whole site with invented data, clearly labelled.

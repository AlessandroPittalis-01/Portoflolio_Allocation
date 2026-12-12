# Portfolio Risk Manager — Complete Guide (with the mathematics)

*Version 0.53. Educational and methodological project, not investment advice. On the public site all prices are synthetic (demo) and the site says so on every page. Every number is computed on past data and is not a forecast.*

**How to read this guide.** Sections 1–3 explain what the system does and how data flow through it. Sections 4–12 give the mathematics of every step: definitions, derivations, and the exact choices made in the code. **Sections 6–9 (covariance, risk decomposition, the six allocation methods, volatility targeting) are written for a first reading: each topic starts with the idea in plain words, then a worked example with numbers on one small invented universe of four funds, and only then the formulas.** Section 13 explains the backtest and its statistical limits. Section 14 explains the discipline behind the numbers (frozen parameters, in-sample versus out-of-sample) and the research stages. Sections 15–17 cover architecture, security and operation. Section 18 is a tour of the website, and Section 19 explains how to present the project to a portfolio-allocation manager (one-minute pitch, the equations to know, likely questions and honest answers). Section 20 is the glossary. The **Appendices** are a complete reference: A code map (every file), B configuration (every parameter), C the technical risk toolkit (VaR models, backtests of VaR, factors, stress tests), D the decision log. Each step names the module that implements it, so the text can be checked against the code. Notation: vectors are columns, $\top$ is transpose, $\mathbf 1$ is a vector of ones, $\operatorname{diag}(\Sigma)$ is the vector of diagonal entries.

---

## 1. What the system is

A **risk-first allocator** of UCITS ETFs (exchange-traded funds that follow European rules and can be bought by EU investors; Section 5.1 explains what they are). It answers four questions:

1. *Which portfolio fits the risk I accept?* (questionnaire → profile → weights)
2. *Does it respect its risk limits?* (traffic lights: green / amber / red)
3. *How would the **rules** have behaved in the past, and why this portfolio?* (walk-forward backtest)
4. *How far is my current portfolio and what do I trade?* (check and rebalancing)

Design principles, fixed before looking at any result:

- **Long-only, no leverage:** $w_i\ge 0$, $\sum_i w_i=1$.
- **Risk decides, forecasts do not.** Expected returns are not estimated (Section 12 explains why).
- **Parameters are frozen in YAML files** (`config/`) and changed only with a written reason in `docs/IPS.md` (the Investment Policy Statement and decision log).
- **Honesty about in-sample:** all risk numbers use the same history that built the portfolio, so they are optimistic by construction.

---

## 2. Pipeline of one request

```
answers ──mapping──► profile (σ*, equity cap, ETF cap, drawdown levels, band)
                         │
   ETF universe ──► selection (eligibility, clusters, medoids, maximin)
                         │
   returns (EUR) ──► covariance Σ̂ (Ledoit–Wolf)
                         │
        solve equity risk budget b_eq  (bisection, covariances only)
                         │
        weights w_risky  (risk budgeting / 5 other methods)
                         │
        volatility targeting: mix with a cash-like ETF  → w
                         │
        caps → limits (traffic lights) → explanation → backtest → portfolio check
```

Modules: `prm.service.mapping`, `prm.allocation.choose`, `prm.allocation.covariance`, `prm.allocation.build`, `prm.allocation.targeting`, `prm.risk.*`, `prm.backtest.*`, `prm.service.{allocate,check,backtest}`.

---

## 3. Data

**Currency.** All numbers are in EUR. The ETFs used are quoted in EUR, so their *local* returns are the investor's returns: there is no exchange-rate term (the FX-share limit therefore exists only for non-EUR views, which the API still supports).

**Returns.** From adjusted close prices $P_{i,t}$ the daily simple return is
$$r_{i,t}=\frac{P_{i,t}}{P_{i,t-1}}-1 .$$
For a portfolio with *constant daily-rebalanced* weights $w$, $r_{p,t}=w^\top r_t$. Annual figures use $\sqrt{252}$ for volatilities and 252 trading days per year.

**Why simple returns for the portfolio:** the return of a weighted sum of assets is the weighted sum of simple returns (this is *not* true for log returns). Log returns are used only to decompose currency effects (Section 10).

**Common window.** The covariance is estimated on the days where all selected ETFs have data (`common_window`), requiring at least 500 days.

**Demo data.** Synthetic series with GARCH(1,1) volatility clustering and Student-$t$ tails:
$$r_t=\sqrt{h_t}\,z_t,\qquad h_{t+1}=\omega+\alpha r_t^2+\beta h_t,\qquad z_t\sim t_\nu/\sqrt{\nu/(\nu-2)},$$
with $\alpha=0.08$, $\beta=0.90$, $\nu=5$ and $\omega=\bar h(1-\alpha-\beta)$ so that the unconditional volatility is the intended one. Drifts are set by assumption. They show that the tool works, **never** how markets behaved.

**Real data.** Unlocked by a 24-hour signed token (Section 16); the server downloads prices, cleans them (declared repair of bad prints in `prm.data.cleaning`) and uses them only to compute.

---

## 4. From answers to a profile

### 4.1 Ranks

Each answer maps to a rank $r_j\in\{0,1,2\}$ (0 prudent, 1 balanced, 2 dynamic). The profile rank is
$$r=\min_j r_j,$$
and "needs money within 3 years" contributes $r_j=0$. The minimum is deliberate: one prudent answer must be enough to make the profile prudent (asymmetric costs of regret).

### 4.2 Anchor profiles (EUR)

| Profile | Target vol $\sigma^*$ | Equity cap | ETF cap | Band | Drawdown alert / review |
|---|---|---|---|---|---|
| prudent | 5% | 30% | 40% | 5 pp | −7% / −12% |
| balanced | 7.5% | 60% | 40% | 5 pp | −12% / −20% |
| dynamic | 10% | 85% | 60% | 7 pp | −18% / −30% |

These values are **proposed** and awaiting the owner's confirmation (IPS decisions 57–58). A rule of thumb behind them: equity has annual volatility about 15% and bonds about 4–5%, so volatility $\approx 0.15\times$ (equity weight) for a bond/equity mix with low correlation.

### 4.3 Expert inputs

An expert states a tolerated 1-day VaR at 99% and/or a maximum drawdown $D<0$. They are converted to a volatility:

**From VaR.** Under a zero-mean normal model $r_{p}\sim\mathcal N(0,\sigma_d^2)$, the 99% 1-day VaR is $\text{VaR}=z_{0.99}\sigma_d$ with $z_{0.99}=\Phi^{-1}(0.99)=2.326$. Annualising $\sigma=\sigma_d\sqrt{252}$:
$$\sigma_{\text{VaR}}=\frac{\text{VaR}_{1d}\,\sqrt{252}}{z_{0.99}} .$$

**From drawdown.** A rule of thumb (not estimated): maximum drawdown $\approx 1.8\,\sigma$, so
$$\sigma_{DD}=\frac{|D|}{1.8}.$$
The factor 1.8 is a heuristic fitted to nothing; the site says so. The final target is
$$\sigma^*=\max\!\big(\sigma_{\min},\ \min(\sigma_{\text{VaR}},\sigma_{DD},\sigma_{\max},\sigma_{\text{ceil}}(r))\big),\qquad dd_{\text{alert}}=0.6\,D,$$
i.e. the most prudent stated tolerance wins, clipped to a floor and ceiling. (`vol_floor_eur` = 3% for experts in EUR.)

---

## 5. ETFs, asset classes, and how the funds are chosen

### 5.1 What an ETF is

An **ETF** (exchange-traded fund) is a fund whose shares are bought and sold on a stock exchange like a share. It does not try to beat the market: it **replicates an index** (for example MSCI World, a list of about 1,500 large companies in developed countries, weighted by size). Buying one share means owning a small slice of the whole basket, so a single purchase gives diversification at a low cost.

Terms used in this project:

| Term | Meaning | Why it matters here |
|---|---|---|
| **UCITS** | European rules for funds sold to the public: limits on concentration, borrowing and counterparties; daily liquidity | an EU investor normally cannot buy US-domiciled ETFs; UCITS is the practical universe |
| **TER** | total expense ratio: the yearly cost taken from the fund (0.20% means 0.20 euro per 100 per year) | costs reduce return every year with certainty; the maximum accepted is 0.25% |
| **Accumulating / distributing** | an accumulating ETF reinvests dividends inside the fund; a distributing one pays them out | the project uses accumulating funds, so the price already includes dividends and the return series is clean |
| **Physical / synthetic** | physical: the fund holds the securities; synthetic: it holds a swap with a bank that pays the index return | a synthetic fund adds **counterparty risk**; it is accepted only for the cash-like ETF |
| **ETF / ETC** | an ETC is a debt security backed by a commodity (physical gold), not a UCITS fund | the gold instrument is an ETC; it is traded like an ETF but its legal form differs |
| **Tracking difference** | the gap between fund return and index return (costs, sampling) | a small, persistent cost; it is why two ETFs on the same index are not identical |
| **Listing currency vs underlying currency** | the price may be in EUR while the assets are in dollars | see below |

**The currency trap.** An ETF "listed in EUR" can hold mostly dollar assets: the iShares MSCI World share class used here is quoted in EUR on a European exchange, but about 70% of the index is American. Its EUR price therefore moves with the dollar as well as with share prices. The investor sees EUR returns (so the model has no exchange-rate term in EUR), but the **dollar risk is inside the fund**. A **EUR-hedged** class removes it for its own currency, at a cost; the bond ETFs used here are EUR-hedged for exactly this reason (Section 10.4 treats the investor's base currency separately).

**How the price stays right.** Large institutions (authorised participants) can create or redeem ETF shares in exchange for the underlying basket. If the ETF trades above the value of its basket they create shares and sell them; if below, they buy shares and redeem them. This arbitrage keeps the market price close to the net asset value.

### 5.2 The four asset classes and what each one does

An **asset class** is a group of investments driven by the same economic forces. The project uses four, because each answers a different question and the main drivers of their returns are different:

| Class | Typical instrument here | Role in the portfolio | Main risk |
|---|---|---|---|
| **Equity** | world developed-market shares; emerging markets | the growth engine: the long-run reward for bearing business risk | deep falls (30–50% in crises), high volatility |
| **Bond** | global government/aggregate bonds (EUR hedged); inflation-linked bonds | lends money for interest; usually steadier than equity and a source of stability | rising interest rates lower prices; inflation erodes nominal bonds; in 2022 stocks and bonds fell together |
| **Real assets** | gold (physical ETC) | a different driver (fear, real rates, currency debasement); often low correlation with equity | no income at all; its protection in a crisis is *not* guaranteed |
| **Cash-like** | an ETF on the euro overnight rate (swap-based) | almost no volatility; used **only** to scale the total risk down to the target | small tracking difference and counterparty risk of the swap; return close to the short-term rate |

Why *classes* and not just "the best funds"? Because the investor's real decision is *how much risk comes from where*. The risk budget of the project is written per class: equity 60%, bond 28%, real assets 12% **of the total risk** (not of the money). Because equity is much more volatile than bonds, 60% of the risk comes from far less than 60% of the money, while a calm bond fund needs a large amount of money to carry its 28% (Section 7.2 shows this with numbers). Mixing classes works because their returns do not move in lockstep: $\sigma_p^2<(\sum_iw_i\sigma_i)^2$ whenever correlations are below 1 (Section 7.1).

### 5.3 The candidate list and the entry criteria

The owner wrote the criteria **before** looking at any result (`config/universe_candidates.yaml`):

- UCITS preferred; accumulating share class; listed in EUR;
- TER at most 0.25% per year; fund size at least 500 million euro (small funds can close); at least 5 years of history;
- **one ETF per risk driver** (no two funds that do the same job);
- rule written in the file: **selected by criteria, never by backtest performance.**

The implementable list (research list: check the KID, ISIN and listing before any real purchase) has one candidate per driver:

| Class | Candidate (example) | Driver | TER |
|---|---|---|---|
| Equity | iShares Core MSCI World UCITS ETF (Acc) | developed-market shares | 0.20% |
| Equity | iShares Core MSCI EM IMI UCITS ETF (Acc) | emerging-market shares | 0.18% |
| Bond | iShares Core Global Aggregate Bond UCITS ETF EUR Hedged | global bonds | 0.10% |
| Bond | iShares Global Inflation Linked Govt Bond UCITS ETF EUR Hedged | inflation-linked bonds | 0.20% |
| Real | iShares Physical Gold ETC | gold | 0.12% |
| Cash-like | Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C | euro short-term rate | 0.10% |

A second list ("research only") holds alternatives and comparison funds (other world indices, factor and sector funds, euro government and corporate bonds) used to test robustness and as the 60/40 benchmark (all-world equity + euro government bonds), **not** to build the client's portfolio.

### 5.4 How the funds are chosen in the code

For each asset class the code chooses very few funds (`prm.allocation.choose`), by **rule and without looking at performance**:

1. **Eligibility:** UCITS flag, EUR quote, minimum history (`min_history_years`), no data-quality exclusion.
2. **Similarity clusters.** Distance between ETFs $i,j$ is $d_{ij}=1-\rho_{ij}$ with $\rho$ the daily correlation on the common overlap (at least `min_overlap_days`). Average-linkage hierarchical clustering is cut at $\rho_{\max}=0.90$ (distance 0.10). Two funds with $\rho>0.90$ count as one choice.
3. **Medoid.** From each cluster keep the element minimising the sum of distances to the others.
4. **First holding of a class** by scope/representativeness (broad before regional); **later holdings by maximin diversification:** pick the candidate whose *largest* correlation with the already chosen ETFs is smallest:
$$i^\star=\arg\min_{i\notin S}\ \max_{j\in S}\ \rho_{ij}.$$
5. Maximum: 2 equity, 2 bond, 1 real, 1 cash-like. A `switch_margin` (10%) avoids replacing an incumbent for a trivial improvement (turnover control in the backtest).

Ties are broken by id, which hides an arbitrary choice; this is written in the explanation.

---

## 6. Estimating risk: the covariance matrix

Every method in this guide needs one object: a table that says **how much each fund moves and how much the funds move together**. This table is the *covariance matrix*, written $\Sigma$. This section builds it from zero, explains why it is noisy, and shows the fix the project uses.

**A small invented universe used in Sections 6–9.** To follow the calculations with a pencil, Sections 6–9 reuse one toy universe of four funds. The numbers are **invented** (they look like real markets but are not real data); they are only there so that every result in the text can be checked.

| Fund | Volatility (per year) | World | EM | Bond | Gold |
|---|---|---|---|---|---|
| World equity | 15% | 1 | 0.8 | 0.1 | 0.05 |
| EM equity | 18% | 0.8 | 1 | 0.1 | 0.1 |
| Bond | 5% | 0.1 | 0.1 | 1 | 0.2 |
| Gold | 14% | 0.05 | 0.1 | 0.2 | 1 |

(The last four columns are the **correlations**. All examples below were computed with the project code on this toy universe.)

### 6.0 The three building blocks, in plain words

**Volatility** is the typical size of a fund's moves. Take the daily returns of a fund and compute their standard deviation: that is the *daily volatility*. A fund with daily volatility $0.95\%$ typically moves about $1\%$ up or down in a day, with bigger days now and then.

**Why we multiply by $\sqrt{252}$.** A year has about 252 trading days. If the daily moves are independent, their *variances* (the squares of the volatilities) add up over days, so the yearly variance is $252$ times the daily one, and the yearly volatility is $\sqrt{252}\approx15.9$ times the daily one. Example: daily $0.95\%$ becomes $0.95\%\times15.87\approx15\%$ per year. (Real daily returns are not perfectly independent, so this is an approximation.)

**Correlation** says whether two funds move together. It is a number between $-1$ and $+1$:
- $+1$: when one rises the other rises by a proportional amount, always;
- $0$: no link;
- $-1$: they move in opposite directions.

**Covariance** puts volatilities and correlation in one number:
$$\Sigma_{ij}=\rho_{ij}\,\sigma_i\,\sigma_j .$$
Example from the toy table: World and EM have $\rho=0.8$, $\sigma=15\%$ and $18\%$, so $\Sigma_{\text{World,EM}}=0.8\times0.15\times0.18=0.0216$. On the diagonal the correlation is 1, so $\Sigma_{ii}=\sigma_i^2$: the **variance** of the fund (World: $0.15^2=0.0225$).

The matrix $\Sigma$ is simply the table of all these numbers: variances on the diagonal, covariances outside it. With $p$ funds it has $p\times p$ entries, symmetric.

### 6.1 Sample covariance and why it is not enough

We do not know $\Sigma$. We **estimate** it from past returns. With $T$ daily observations $x_t\in\mathbb R^p$ the standard estimate is the *sample covariance*
$$S=\frac1{T-1}\sum_{t=1}^T (x_t-\bar x)(x_t-\bar x)^\top ,$$
where $\bar x$ is the average return. In words: for each day, take how far each fund was from its average; multiply the deviations of two funds; average over days.

$S$ is **unbiased** (right on average) but **noisy** (wrong by a random amount in any single sample).

**How big is the noise?** A useful rule: if two funds are really uncorrelated, the sample correlation measured on $T$ days has a typical error of about $1/\sqrt T$. A simulation on random data gives $0.130$ for $T=60$ days and $0.045$ for $T=504$ days. So with two years of data, a *true* correlation of 0 will often show up as $+0.05$ or $-0.05$, and with three months of data as $\pm0.13$. The data contain relationships that are only luck.

**Why noise matters more than it seems.** Some methods turn a small input error into a large weight error. The clearest case is minimum variance (Section 8.4), which needs the *inverse* of $\Sigma$. Two funds with volatility 10% and 8%:

| Correlation used | 0.80 | 0.85 | 0.90 | 0.95 |
|---|---|---|---|---|
| Minimum-variance weight in the 10% fund | 0% | −14% | −40% | −100% |

A change of 0.05 in one input moves the weights by 14 points or more. The project is long-only, so negative weights are cut at 0 and 100%, but the lesson stays: **an optimiser works as an "error maximiser"**: it puts large weights exactly where the estimate happens to be wrong.

**A direct test.** I drew 200 artificial histories from the toy $\Sigma$ (each with $T=504$ days), estimated $\Sigma$ each time, and computed the weights. The *spread* (standard deviation) of the weight of the Bond fund was 2.2 percentage points for minimum variance and 1.2 points for risk budgeting; for EM it was 0.8 and 0.2. With only $T=126$ days the spreads roughly doubled. Methods that invert $\Sigma$ are more fragile; methods that only need volatilities and rough correlations are more stable. (This is a simulation on an invented universe, not a measurement on real ETFs.)

### 6.2 Ledoit–Wolf shrinkage

**The idea in plain words.** Suppose a basketball player makes 4 of 5 shots in his first game. Do you believe he is an 80% shooter? No: you mix his result with what you know about players in general, and you trust his own number more as he plays more games. *Shrinkage* does the same for $\Sigma$: it mixes the noisy estimate $S$ with a very simple, stable model (the "target"). Few data: lean on the simple model. Many data: lean on $S$.

The target used here is the **scaled identity**: all funds have the same variance $\mu$ and **zero correlation** with each other. It is an obviously wrong model of the world, but it has no noise at all, so mixing a little of it reduces the total error. This trade (accept a small systematic error to remove a large random error) is the **bias–variance trade-off**.

The formulas, with $\mu=\operatorname{tr}(S)/p$ the average variance (the sum of the diagonal divided by the number of funds) and $I$ the identity matrix (1 on the diagonal, 0 elsewhere):
$$\hat\Sigma=(1-\delta)\,S+\delta\,\mu I,\qquad \delta\in[0,1].$$
Example, toy universe: the diagonal is $0.0225,\ 0.0324,\ 0.0025,\ 0.0196$, so $\mu=0.01925$ (a volatility of 13.9%). With $\delta=0.10$ the World variance becomes $0.9\times0.0225+0.1\times0.01925=0.0222$ and the World–EM covariance becomes $0.9\times0.0216=0.0194$: variances move towards the average, covariances towards zero.

**How is $\delta$ chosen?** Ledoit and Wolf give a formula that uses only the data. It needs the **Frobenius norm** $\|A\|_F^2=\sum_i\sum_jA_{ij}^2$ (square every entry of the matrix and add: a "size" of a matrix; $\|S-\mu I\|_F$ is then the distance between two matrices). With centred data:
$$d^2=\|S-\mu I\|_F^2,\qquad b^2=\frac1{T^2}\sum_{t=1}^T\big\|x_tx_t^\top-S\big\|_F^2,\qquad \delta=\frac{\min(b^2,d^2)}{d^2}.$$
- $d^2$: how far $S$ is from the simple target (how spread out the entries are).
- $b^2$: how noisy $S$ is (how much it would change from one sample to another).
- $\delta$ grows when noise is large compared with the distance. It is **not tuned by us**: there is no number to adjust until the results look good, which fits the "frozen parameters" discipline of Section 14.

(The code divides by $T$ rather than $T-1$ and returns $\delta$ together with the matrix: `ledoit_wolf` in `risk/covariance.py`.) $\hat\Sigma$ is always invertible: every eigenvalue is at least $\delta\mu>0$.

**What it does in practice (honest numbers).** On the toy universe, averaged over 200 simulated histories: $\delta\approx0.012$ with $T=504$ days and $\delta\approx0.049$ with $T=126$ days. So with four funds and two years of data the shrinkage is **tiny**: it matters when the number of funds is large compared with the number of days, and here it is not. In the simulation it also did *not* reduce the spread of the weights (it shifted the average minimum-variance Bond weight from 87.6% to 81.2% at $T=126$ because of the bias). Practical conclusion: Ledoit–Wolf is a safe default with nothing to tune, mostly useful as protection for the methods that invert $\Sigma$; do not expect it to change the default method (risk budgeting) in a visible way. The actual $\delta$ can be printed from the code on any data set.

**A weak point to know.** The target $\mu I$ treats a 5%-volatility bond fund like a 15%-volatility equity fund. With a small $\delta$ the effect is small; with a large $\delta$ it would distort the variances. A target that keeps each fund's own variance (constant correlation) would be more natural here.

### 6.3 EWMA: giving recent days more weight

EWMA (*exponentially weighted moving average*, the RiskMetrics method) gives day $T-k$ a weight proportional to $\lambda^k$, with $\lambda=0.94$ for daily data. The weights fall by 6% per day, so the **half-life** is $\ln0.5/\ln0.94\approx11$ days: a day 11 days ago counts half as much as today. The estimate follows the *current* level of volatility: after a calm month the matrix is calm, after a crash it jumps. The price is more noise (it effectively uses a few dozen days). EWMA is available for expert use; the site default is Ledoit–Wolf on the full training window (504 days).

### 6.4 What to remember

| Question | Answer |
|---|---|
| What is $\Sigma$? | The table of variances (diagonal) and covariances; $\Sigma_{ij}=\rho_{ij}\sigma_i\sigma_j$. |
| Why not use $S$ directly? | It is noisy, and optimisers amplify noise. |
| What does Ledoit–Wolf do? | Mixes $S$ with a simple target; the mix is computed from the data, no parameter to tune. |
| How big is the effect here? | Small with few funds and two years of data ($\delta\approx0.01$). |

---

## 7. Portfolio risk and its decomposition

### 7.0 Why portfolio risk is not an average

If you hold 60% of a fund with volatility 15% and 40% of a fund with volatility 5%, you might expect $0.6\times15+0.4\times5=11\%$. That is only true if the two funds always move together ($\rho=1$). When they do not, **good days of one offset bad days of the other**, and the portfolio is calmer than the average. Same two funds, same weights, changing only the correlation:

| Correlation | 1 | 0.2 | −0.5 |
|---|---|---|---|
| Portfolio volatility | 11.00% | 9.60% | 8.19% |

This effect is called **diversification**. It is the main reason to hold several funds, and the matrix $\Sigma$ is what measures it.

### 7.1 Volatility

With weights $w$ (a column of numbers summing to 1) the portfolio variance is
$$\sigma_p^2=w^\top\Sigma w=\sum_i\sum_j w_iw_j\Sigma_{ij},\qquad \Sigma_{ij}=\rho_{ij}\sigma_i\sigma_j .$$
In words: take every pair of funds $(i,j)$ (including each fund with itself), multiply their weights by their covariance, and add. The pairs $(i,i)$ are the funds alone; the pairs $(i,j)$ with $i\neq j$ are the interactions and are the only place where correlation enters. Annual volatility is the daily value times $\sqrt{252}$ (an approximation, valid if daily returns are uncorrelated through time). For two funds,
$$\sigma_p^2=w_1^2\sigma_1^2+w_2^2\sigma_2^2+2w_1w_2\rho\sigma_1\sigma_2\ \le\ (w_1\sigma_1+w_2\sigma_2)^2,$$
with equality only if $\rho=1$: this inequality *is* diversification. Check with the numbers above ($w=(0.6,0.4)$, $\sigma=(15\%,5\%)$, $\rho=0.2$): $0.36\times0.0225+0.16\times0.0025+2\times0.24\times0.2\times0.0075=0.0081+0.0004+0.00072=0.00922$, and $\sqrt{0.00922}=9.60\%$.

### 7.2 Euler decomposition (contributions to risk)

**The question.** Portfolio volatility is 9.60%. *Which fund is responsible for how much of it?* "60% of the money" does not mean "60% of the risk". We want numbers $RC_i$ such that $RC_1+RC_2=9.60\%$.

**The idea in plain words.** For each fund ask: *if I add a tiny extra amount of this fund, how much does the portfolio volatility rise?* That rate is the fund's **marginal risk**. Multiply it by the amount you actually hold, and you get the fund's share of the risk. A beautiful property of volatility (it is *homogeneous of degree 1*: doubling all weights doubles the volatility, $\sigma_p(\lambda w)=\lambda\sigma_p(w)$) makes these shares add up **exactly** to the total (Euler's theorem):
$$\sigma_p=\sum_i w_i\frac{\partial\sigma_p}{\partial w_i},\qquad \frac{\partial\sigma_p}{\partial w_i}=\frac{(\Sigma w)_i}{\sigma_p}.$$
So the **risk contribution** and the **risk share** of fund $i$ are
$$RC_i=\frac{w_i(\Sigma w)_i}{\sigma_p},\qquad \sum_iRC_i=\sigma_p,\qquad s_i=\frac{RC_i}{\sigma_p}=\frac{w_i(\Sigma w)_i}{w^\top\Sigma w},\qquad\sum_i s_i=1 .$$
Here $(\Sigma w)_i$ is the $i$-th entry of the vector $\Sigma w$: it measures how much fund $i$ moves together with the whole portfolio.

**Example 1 (the 60/40 portfolio above).** $RC=(8.81\%,\ 0.79\%)$, which add to 9.60%. The risk shares are **91.8% and 8.2%**: 60% of the money carries 92% of the risk. This is why a "60/40" portfolio is, in risk terms, almost an equity portfolio.

**Example 2 (a case where money and risk differ the other way).** Weights $(1/3,2/3)$, volatilities $(10\%,5\%)$, $\rho=0$: $RC_i\propto w_i^2\sigma_i^2$: $(1/9)(0.01)=(4/9)(0.0025)=0.001111$ for both, so both funds carry 50% of the risk with one third and two thirds of the money.

The site's first screen plots $w_i$ (money) against $s_i$ (risk) for exactly this reason: they differ whenever funds differ in volatility or correlation.

### 7.3 Effective number of risk bets

$N_{\text{eff}}=1/\sum_i s_i^2$ (the inverse of the sum of squared risk shares) says **how many equally risky positions** would give the same concentration of risk. If all $n$ risk shares are equal to $1/n$, $N_{\text{eff}}=n$; if one fund carries everything, $N_{\text{eff}}=1$. Examples: the 60/40 portfolio has shares $(0.918,0.082)$ and $N_{\text{eff}}=1.18$: two funds, but about one bet. In the toy universe, **equal weight (25% each) looks like four positions but has $N_{\text{eff}}=2.95$**, because the two equity funds carry 34% and 43% of the risk and the bond only 4%. It is reported in the comparison table.

---

## 8. The six allocation methods

All six methods answer the same question: **given $\Sigma$ (and sometimes my preferences), what share of the money goes to each fund?** They return long-only weights (no negative weights) summing to 1 on the *risky* ETFs, **before** volatility targeting (Section 9).

### 8.0 The six methods side by side, on the toy universe

| Method | One-line idea | World | EM | Bond | Gold | Volatility | Risk share (W / EM / B / G) |
|---|---|---|---|---|---|---|---|
| Equal weight | the same money in each | 25.0% | 25.0% | 25.0% | 25.0% | 9.13% | 34 / 43 / 4 / 18 |
| Inverse volatility | less money to the more volatile | 16.9% | 14.1% | 50.8% | 18.2% | 6.58% | 29 / 30 / 21 / 20 |
| Risk parity | the same risk from each | 14.9% | 12.1% | 53.5% | 19.5% | 6.26% | 25 / 25 / 25 / 25 |
| Risk budgeting (default) | the risk I choose (here 48/12/28/12) | 24.7% | 5.7% | 57.3% | 12.4% | 6.14% | 48 / 12 / 28 / 12 |
| Minimum variance | the calmest possible portfolio | 7.1% | 0.0% | 87.7% | 5.2% | 4.81% | 7 / 0 / 88 / 5 |
| Hierarchical risk parity | split the weight down a tree of similar funds | 5.6% | 3.9% | 80.2% | 10.2% | 4.92% | 7 / 6 / 74 / 14 |

(Toy numbers, computed with the project functions. Note how different the answers are: *the methods do not agree because they do not answer the same question.* There is no "right" row.)

| Method | Needs correlations? | Inverts $\Sigma$? | Lets me set class budgets? |
|---|---|---|---|
| Equal weight | no | no | no |
| Inverse volatility | no | no | no |
| Risk parity | yes | no (iterative) | no |
| Risk budgeting | yes | no (iterative) | **yes** |
| Minimum variance | yes | yes (fragile) | no (only caps) |
| HRP | yes (distances) | no | no |

### 8.1 Equal weight

$w_i=1/n$. In plain words: split the money evenly. There is **nothing to estimate**, hence no estimation error, and it is hard to beat in practice for that reason. The weakness is that money is not risk: in the toy universe the bond fund holds 25% of the money and only 4% of the risk, while the two equity funds carry 77% of the risk.

### 8.2 Inverse volatility

$$w_i=\frac{1/\sigma_i}{\sum_j1/\sigma_j}.$$
In plain words: the more a fund moves, the less money it gets, in exact proportion. It equalises the quantity $w_i\sigma_i$ (the "stand-alone risk" of each position). Toy universe: the bond ($\sigma=5\%$) gets $1/0.05=20$ against $1/0.15=6.7$ for World, so after normalising 50.8% against 16.9%.

It ignores correlations. That is why the risk shares in the table are close to equal but not equal (World and EM, being correlated at 0.8, together carry 59%). It equals risk parity only when all pairwise correlations are the same constant $\rho$: then $(\Sigma w)_i=\sigma_i\big[(1-\rho)w_i\sigma_i+\rho\sum_jw_j\sigma_j\big]$, and with $w_i\sigma_i=c$ for all $i$ we get $w_i(\Sigma w)_i=\sigma_iw_i\big[(1-\rho)c+\rho nc\big]=c^2\,[(1-\rho)+\rho n]$, equal for all $i$.

### 8.3 Risk budgeting (default) and risk parity

**The idea in plain words.** Instead of deciding how much *money* each fund gets, decide how much *risk* each one may carry, then let the computer find the money that produces exactly that risk. The target risk shares $b_i$ are called the **risk budget** ($b_i>0$, $\sum_ib_i=1$). **Risk parity** is the special case where every fund gets the same budget $b_i=1/n$; the project default is a budget **per asset class** (equity 60%, bond 28%, real assets 12%).

**A two-fund example with an exact answer.** Funds A ($\sigma=10\%$) and B ($\sigma=5\%$), uncorrelated. With $\rho=0$ the risk share of a fund is proportional to $w_i^2\sigma_i^2$, so asking for budgets $(60\%,40\%)$ needs $w_i\sigma_i\propto\sqrt{b_i}$, i.e. $w_A\propto\sqrt{0.6}/0.10=7.75$ and $w_B\propto\sqrt{0.4}/0.05=12.65$. After normalising: **$w_A=38.0\%$, $w_B=62.0\%$**, and the risk shares come out at exactly 60.0% and 40.0%. With more funds and real correlations there is no closed formula, so we solve a numerical problem.

**The mathematics.** We want $s_i=b_i$, i.e. $w_i(\Sigma w)_i=b_i\,w^\top\Sigma w$. Spinu (2013) shows that this is the first-order condition of a convex problem:
$$\min_{w>0}\ f(w)=\tfrac12\,w^\top\Sigma w-\sum_ib_i\ln w_i .$$

*How to read $f$.* The first term is half the variance: it pushes all weights down. The second term, $-b_i\ln w_i$, becomes huge if a weight gets close to zero and is bigger for funds with a bigger budget: it **prevents any weight from vanishing, in proportion to its budget**. The balance between "less variance" and "keep every fund in proportion to its budget" is reached exactly when each fund carries its budget.

**Derivation.** $\nabla f=\Sigma w-b/w$ (division element by element). Setting $\nabla f=0$:
$$\Sigma w=\frac bw\ \Longleftrightarrow\ w_i(\Sigma w)_i=b_i\ \ \forall i.$$
Multiplying by $w_i$ and summing gives $w^\top\Sigma w=\sum_ib_i=1$, so the solution has variance 1 and $s_i=b_i/1=b_i$ exactly. Rescaling $w\leftarrow w/\sum_jw_j$ keeps all risk shares (they do not depend on the scale) and gives weights summing to 1.

**Convexity and uniqueness.** The Hessian (matrix of second derivatives) is $\nabla^2f=\Sigma+\operatorname{diag}(b_i/w_i^2)$; $\Sigma\succeq0$ and the diagonal is strictly positive, so $\nabla^2f\succ0$ on $w>0$. A strictly convex function has at most one stationary point; since $f\to+\infty$ as any $w_i\to0^+$ (the $-\ln$ term) and as $\|w\|\to\infty$ (the quadratic), a minimiser exists. Hence **the solution exists, is unique, and is long-only automatically.** The code uses L-BFGS-B (a standard optimiser) with the analytic gradient.

**Class budgets, with numbers.** The budget is set per *class* ($B_{\text{equity}},B_{\text{bond}},B_{\text{real}}$) and split inside the class: with $m$ ETFs in a class, the first (most representative) takes $(1-s)B_{\text{class}}$ and each other takes $sB_{\text{class}}/(m-1)$ (`secondary_share` $s$: 0.2 for equity, 0.3 for bond). With the project budgets: equity $0.60$ splits into $0.80\times0.60=48\%$ and $0.20\times0.60=12\%$; bond $0.28$ splits into $0.70\times0.28=19.6\%$ and $0.30\times0.28=8.4\%$; real $12\%$. They add up to 100%. A class with no eligible ETF is dropped and the remaining budgets are rescaled to sum to 1.

On the toy universe with budgets $(48,12,28,12)$ the solution is **World 24.7%, EM 5.7%, Bond 57.3%, Gold 12.4%**, with risk shares exactly $(48,12,28,12)$ and volatility 6.14%. Notice: EM holds 5.7% of the money and carries 12% of the risk.

### 8.4 Minimum variance

**In plain words.** Find the weights that give the **lowest possible volatility**, with no opinion about anything else. The question it answers is: *what is the calmest portfolio I can build from these funds?*
$$\min_w\ w^\top\Sigma w\quad\text{s.t.}\ \mathbf 1^\top w=1,\ \ 0\le w_i\le c .$$
(The constraints: weights sum to 1, none negative, none above the cap $c$.) Without the inequality constraints the Lagrangian $\mathcal L=w^\top\Sigma w-\lambda(\mathbf 1^\top w-1)$ gives $2\Sigma w=\lambda\mathbf 1$, so
$$w=\frac{\Sigma^{-1}\mathbf 1}{\mathbf 1^\top\Sigma^{-1}\mathbf 1}.$$
With the constraints it is solved numerically (SLSQP). On the toy universe the result is **World 7.1%, EM 0%, Bond 87.7%, Gold 5.2%** with the lowest volatility of all methods (4.81%): the bond fund is by far the calmest, so it takes almost everything.

**Why it is fragile.** The formula contains $\Sigma^{-1}$ (the inverse matrix). A relative error $\varepsilon$ in $\Sigma$ becomes an error of order $\kappa(\Sigma)\varepsilon$ in $w$, where $\kappa$ is the **condition number** (the ratio of the largest to the smallest eigenvalue: it measures how nearly singular the matrix is). Funds that are almost copies of each other make $\kappa$ large. In the simulation of Section 6.1 its weights moved about twice as much as the risk-budgeting weights. Two further honest remarks: the method uses no expected return, so it happily puts everything in the lowest-risk fund; and it does not respect class budgets (only the cap $c$ limits it).

### 8.5 Hierarchical Risk Parity (López de Prado 2016)

**The idea in plain words.** Draw a *family tree* of the funds, where funds that move together sit on the same branch, and then divide the weight by walking down the tree: first between big branches, then inside each branch. At every split, the *calmer* side gets more. It never inverts $\Sigma$, which is why it is more stable than minimum variance.

**The three steps.**
1. *Distance* between funds: $d_{ij}=\sqrt{\tfrac12(1-\rho_{ij})}$ (a proper metric): 0 for twins ($\rho=1$), about 0.71 for unrelated funds, 1 for opposites.
2. *Cluster and reorder.* Single-linkage clustering (the distance between two groups is the distance between their closest members) joins the closest funds first; then the funds are listed in the order of the tree so that similar ones are adjacent (*quasi-diagonalisation*).
3. *Recursive bisection.* Cut the list into two halves $L$ and $R$. Inside each half compute inverse-variance weights $\tilde w_L\propto 1/\operatorname{diag}(\Sigma_{LL})$ and the half's variance $V_L=\tilde w_L^\top\Sigma_{LL}\tilde w_L$ (same for $R$). Then
$$\alpha=1-\frac{V_L}{V_L+V_R},\qquad w_L\leftarrow\alpha\,w_L,\quad w_R\leftarrow(1-\alpha)\,w_R .$$
Repeat inside each half until one fund remains.

**Worked example, toy universe.** Distances: World–EM $0.316$ (very close), Bond–Gold $0.632$, and $0.67$–$0.69$ between the equity and the other funds. The tree joins World with EM first, then Bond with Gold, then the two pairs. The order is World, EM, Bond, Gold.
- First cut: $L=\{$World, EM$\}$ with $V_L=0.02373$; $R=\{$Bond, Gold$\}$ with $V_R=0.0025$. So $\alpha=1-0.02373/(0.02373+0.0025)=0.095$: the equity pair receives **9.5%** and the bond–gold pair **90.5%**.
- Inside $L$: variances $0.0225$ and $0.0324$ give $\alpha=0.59$: World $=0.59\times9.5\%=5.6\%$, EM $=3.9\%$.
- Inside $R$: variances $0.0025$ and $0.0196$ give $\alpha=0.887$: Bond $=0.887\times90.5\%=80.2\%$, Gold $=10.2\%$.

This matches the code output exactly.

**Honest limits.** HRP does not control the risk of each *class* (here it gave the bond fund 74% of the risk, far from any 28% budget), and with only 4–6 funds the tree is shallow, so its advantage over simpler methods is small. Its advantages in the original paper come mostly from simulations; I use it as a stable alternative to compare against, not as a better method.

### 8.6 Why the methods are compared only against noise

The comparison table reports each method's volatility, historical VaR/ES, drawdown, risk concentration, turnover against the chosen one, and a **noise band** (Section 13.5). The method is never chosen from this table (Section 13.6): choosing the best-looking row on the same past data would be data snooping.

Which question does each method answer?

| If you care about… | …the method that fits |
|---|---|
| no estimation at all | equal weight |
| volatilities only | inverse volatility |
| every fund carrying the same risk | risk parity |
| a risk allocation you decided in advance (IPS) | **risk budgeting (default)** |
| the lowest possible volatility | minimum variance |
| stability with many similar funds | HRP |

---

## 9. Reaching the target volatility

### 9.0 Two dials, in plain words

The methods of Section 8 give weights that sum to 1, but nothing says that the resulting portfolio has the volatility the investor asked for. Two dials fix this, always using $\Sigma$ only (never returns):
1. the **equity risk budget** $b_{\text{eq}}$: how much of the risk comes from the equity class (more equity risk, more volatility);
2. the **cash-like mix** $k$: how much of the portfolio sits in the risky funds and how much in the cash-like ETF (less $k$, less volatility). No leverage: $k\le1$.

### 9.1 Equity risk budget solved per profile (decision 58)

The planned budget is $B_{\text{equity}}=0.60$ with bond:real kept in proportion $0.28:0.12$. For a profile with target $\sigma^*$ the service looks for the **smallest** equity budget $b_{\text{eq}}\in[0.60,\,0.999]$ whose final portfolio volatility $\sigma_p(b_{\text{eq}})$ reaches $\sigma^*$, with
$$b_{\text{bond}}=0.7(1-b_{\text{eq}}),\qquad b_{\text{real}}=0.3(1-b_{\text{eq}}).$$
If $\sigma_p(0.60)\ge\sigma^*$ it stays at 0.60. Otherwise it uses **bisection**: the function $b_{\text{eq}}\mapsto\sigma_p$ is increasing in practice (more risk assigned to the most volatile class, within caps), so the interval $[lo,hi]$ is halved until the volatility matches. The status is `planned`, `solved` or `unreachable`; an unreachable target is reported and never forced (no leverage). Only covariances are used, never returns: this step cannot be tuned on performance.

**Bisection in plain words.** It is the "higher or lower" guessing game. Guess the middle of the interval; if the volatility is too low, the answer must be above the guess; if too high, below; repeat. Each guess halves the uncertainty, so a few dozen guesses give an accurate answer.

**Example, toy universe, target 7.5%.** With the planned budget 0.60 the volatility is 6.14%, too low. Volatility as a function of the equity budget: 0.60 → 6.14%, 0.70 → 6.64%, 0.80 → 7.41%, 0.90 → 8.81%, 0.95 → 10.22%. Bisection on $[0.6,\,0.999]$:

| Step | Guess $b_{\text{eq}}$ | Volatility | Decision |
|---|---|---|---|
| 1 | 0.7995 | 7.41% | too low, go up |
| 2 | 0.8992 | 8.80% | too high, go down |
| 3 | 0.8494 | 7.98% | too high, go down |
| 4 | 0.8244 | 7.67% | too high, go down |
| … | … | … | … |
| final | **0.809** | **7.50%** | stop |

The final weights are World 35.6%, EM 8.3%, Bond 46.1%, Gold 10.1%. The class risk shares are 80.9% equity, 13.4% bond and 5.7% real.

### 9.2 Mixing with the cash-like ETF

**In plain words.** The cash-like ETF has almost zero volatility. If the risky portfolio has volatility $\sigma_r$ and we want $\sigma^*<\sigma_r$, put a fraction $k$ in the risky funds and $1-k$ in the cash-like ETF. As a first approximation, $k\approx\sigma^*/\sigma_r$. Example: risky portfolio 12%, target 7.5%: $k\approx0.625$, i.e. 62.5% risky and 37.5% cash-like. If the risky portfolio is already below the target, $k$ cannot exceed 1 (no leverage) and the status says the target is not reachable.

Let $w_r$ be the risky weights (summing to 1) and $e_c$ the unit vector of the cash-like ETF. For $k\in[0,1]$:
$$w(k)=k\,w_r+(1-k)\,e_c,\qquad \sigma^2(k)=k^2\sigma_r^2+2k(1-k)\,c_{rc}+(1-k)^2\sigma_c^2,$$
with $\sigma_r^2=w_r^\top\Sigma w_r$, $c_{rc}=w_r^\top\Sigma e_c$, $\sigma_c^2=\Sigma_{cc}$ (the exact formula keeps the small volatility of the cash-like fund). The condition $\sigma(k)=\sigma^*$ is a quadratic in $k$. The code takes
$$k^\star=\max\{k\in[0,1]:\sigma(k)\le\sigma^*\}$$
on a grid of 1001 values with the exact covariance. If $\sigma(1)<\sigma^*$ then the target is **not reachable without leverage** (status `below_target`).

### 9.3 Caps

Caps (the ETF cap and the equity cap) limit the weight of a single fund and of the whole equity class. They are applied afterwards; the excess weight goes to the cash-like ETF, so risk can only decrease. Example: with a 40% cap and a bond fund weight of 46.1%, the 6.1 points above the cap move to the cash-like ETF. If volatility then falls short of the target, the status says so: the cap is a hard rule and wins over the target.

---

## 10. Limits, traffic lights, and the risk measures

### 10.1 Measures (all in-sample, on the daily EUR portfolio return $r_p$)

- **Historical VaR 99%, 1 day:** $\text{VaR}_{\text{hist}}=-q_{1\%}(r_p)$, the empirical 1% quantile.
- **Expected Shortfall:** $ES_{99}=-\mathbb E[\,r_p\mid r_p\le-\text{VaR}_{\text{hist}}]$, the mean loss on the worst 1% of days (a *coherent* measure, unlike VaR).
- **Gaussian VaR:** $\text{VaR}_{\text{gauss}}=z_{0.99}\sigma_p/\sqrt{252}$ (zero mean). Because real returns have fat tails and volatility clusters, it **understates** tail losses.
- **Drawdown:** with wealth $V_t=\prod_{s\le t}(1+r_{p,s})$,
$$DD_t=\frac{V_t}{\max_{s\le t}V_s}-1,\qquad \text{max drawdown}=\min_tDD_t,$$
and the longest time spent below a previous peak ("underwater").

### 10.2 Limits

| Limit | Test |
|---|---|
| portfolio volatility | $|\sigma_p-\sigma^*|\le 1$ point |
| equity weight | $\sum_{i\in\text{equity}}w_i\le$ equity cap |
| largest ETF | $\max_iw_i\le$ ETF cap |
| class risk gap | $\max_{c}\,|s_c-b_c|\le 10$ points |
| VaR 1d 99% | $\text{VaR}_{\text{hist}}\le z_{0.99}\sigma^*/\sqrt{252}$ |
| drawdown | max drawdown $\ge D_{\text{review}}$ |
| FX share | only for non-EUR views |

Status: **green** inside, **amber** within a margin of the bound, **red** outside. These are *monitoring checks*, not optimiser constraints (except the caps), so they can be red. On the demo data the VaR bound and drawdown are red because the synthetic history contains a crisis deeper than the review level and fat tails above the Gaussian bound. They were deliberately **not loosened**: changing a limit after seeing it fail would be data snooping.

### 10.3 Currency decomposition (non-EUR views)

With log returns $\ell_{\text{pln}}=\ell_{\text{loc}}+\ell_{\text{fx}}$ (local asset return plus currency return), the variance splits *exactly*:
$$\operatorname{Var}(\ell_{\text{pln}})=\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{loc}})+\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{fx}}),\qquad
\text{FX share}=\frac{\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{fx}})}{\operatorname{Var}(\ell_{\text{pln}})}.$$
Example: $\sigma_{fx}=5.5\%$, $\rho=0$, $\sigma_p=6.5\%$ gives $\sigma_{loc}=\sqrt{6.5^2-5.5^2}=3.5\%$ and FX share $=5.5^2/6.5^2=72\%$. A calm portfolio therefore has a large FX share even with modest currency risk. The FX limit scales as $\min(1,\,\text{cap}\cdot15\%/\sigma^*)$.

### 10.4 Choosing the currency, and the optional FX hedge (decision 60)

The questionnaire has an optional *currency* question (EUR by default) and, only when the currency is not EUR, an optional *"remove the exchange-rate risk?"* question (default: keep it).

**Currency view.** The ETFs are quoted in EUR. A return seen from another currency (PLN or USD) combines the ETF return in EUR, $r_{\text{EUR}}$, with the move of the exchange rate, $r_{fx}$:
$$1+r_{\text{base}}=(1+r_{\text{EUR}})(1+r_{fx}).$$
The allocation itself does not change; the *risk numbers* do, because they are computed on $r_{\text{base}}$.

**Hedge model.** If the user asks to remove the currency risk, the returns are replaced by
$$r=(1+r_{\text{EUR}})\,\big(1+(1-h)\,r_{fx}+h\,c\big)-1,\qquad c=-\frac{\text{annual hedge cost}}{252}.$$
Here $h\in[0,1]$ is the **hedge ratio**: the share of the exchange-rate move that is cancelled. The site uses $h=1$ for equity, bond and real-asset ETFs and $h=0$ for the cash-like ETF; the annual cost is 0.30% and the carry (the interest difference between the two currencies) is set to 0. With $h=1$ the term $r_{fx}$ disappears: the portfolio no longer moves with the exchange rate, but pays the cost $c$ every day.

**What it is and what it is not.**

- It is a **model** of an ideal hedge, not a product the investor can buy: real hedges (forwards, futures) have margins, rolling and taxes, and the repository note `docs/FX_HEDGE_INSTRUMENTS.md` says that for a retail investor they are hard to implement. The result page says this in a warning.
- It removes only the *base-currency-versus-EUR* risk. A global equity ETF quoted in EUR still contains dollar assets; hedging EUR/PLN does not remove that.
- If the user chooses EUR and asks to remove the currency risk, there is nothing to remove: the answer is ignored and the page says so.
- The parameters (cost 0.30%, ratios 100% and carry 0) are **proposed** in the decision log, not yet confirmed by the owner.

Effect on the numbers (synthetic demo data, balanced profile): in EUR the currency share of the variance is 0; in PLN without hedge it is about 0.34 (green); with the hedge it falls to about 0.0004.

---

## 11. Checking an existing portfolio

Given amounts $x_i$ (total $V=\sum x_i$), current weights $w_i=x_i/V$ and target weights $t_i$:
$$\Delta_i=(t_i-w_i)\,V\quad(>0\text{ buy},\ <0\text{ sell}),\qquad \text{turnover}=\tfrac12\sum_i|t_i-w_i| .$$
**Why $\tfrac12$:** both vectors sum to 1, so total buys equal total sells, $\sum_i(t_i-w_i)^+=\sum_i(t_i-w_i)^-=\tfrac12\sum_i|t_i-w_i|$: it is the share of the portfolio that changes hands.

**Rebalancing rule:** trade only if $\max_i|t_i-w_i|>\text{band}$.

**With new money $X$** the target amount is $t_i(V+X)$. In **buy-only** mode no sale is made:
$$s_i=\max\big(0,\ t_i(V+X)-x_i\big),\qquad\text{if }\textstyle\sum_is_i>X:\ \ s_i\leftarrow s_i\,\frac{X}{\sum_js_j}.$$
The gap closes only partly when $X$ is small; the page says how much.

The page also computes, for your actual weights, volatility, VaR, ES, drawdown, equity weight and effective risk bets, next to the model's.

---

## 12. What the system does *not* do, and why

- **No expected-return forecasts.** In mean–variance optimisation $w\propto\Sigma^{-1}\mu$: the estimation error of $\mu$ is much larger than that of $\Sigma$ (the standard error of an annual mean return is $\sigma/\sqrt T$; with $\sigma=15\%$ and $T=10$ years it is 4.7 points, as large as the premium itself) and the optimiser amplifies it (Michaud's "error maximiser"). Risk-based allocation avoids $\mu$ altogether.
- **No leverage, no shorting, no taxes, no tick-by-tick execution.**
- **No claim of optimality of return or Sharpe ratio.** Risk budgeting is a statement about how *risk* is spread.

---

## 13. The backtest

### 13.1 Walk-forward procedure

For each month-end date $d$ (module `prm.backtest.engine.walk_forward`):

1. Take only data up to $d$ (expanding window, at least 504 trading days = 2 years).
2. Repeat the **whole** allocation: ETF choice, covariance, weights of all six methods, volatility targeting, caps.
3. Record the target weights; hold them until the next date.

A young ETF enters only after 504 days of its own history; dates where the allocation is impossible are skipped and reported. The equity budget of the profile is solved **once** on all the data (a mild look-ahead, stated on the page), and the ETF universe is today's.

### 13.2 Trading simulation

Daily recursion (`prm.backtest.simulate`). Let $v_t\in\mathbb R^n_{+}$ hold the money in each ETF:
$$v_t=v_{t-1}\odot(1+r_t),\qquad R_t=\frac{\mathbf 1^\top v_t}{\mathbf 1^\top v_{t-1}}-1 .$$
On a rebalance date with target $\tau$ (weights), contribution $C$ and proportional cost rate $\kappa$ (10 bp $=0.001$): ETFs that left the portfolio, or whose weight exceeds target by more than the band, are sold down to target; the proceeds plus $C$ buy the underweight ETFs pro rata to their gap, each purchase of $b$ costing $b(1+\kappa)$ and each sale of $a$ yielding $a(1-\kappa)$. The paid cost is $\kappa(\text{bought}+\text{sold})$ and the day's time-weighted return is reduced:
$$R_t^{\text{net}}=(1+R_t)\Big(1-\frac{\text{cost}}{\text{value before trading}}\Big)-1 .$$
The curves shown are **time-weighted** (they do not depend on how much money is added each month).

### 13.3 Metrics

With $n$ days and $y=n/252$:
$$\text{annual return}=\Big(\prod_t(1+R_t^{\text{net}})\Big)^{1/y}-1,\qquad \text{vol}=\operatorname{sd}(R^{\text{net}})\sqrt{252},$$
$$\text{turnover}=\frac{\text{money sold}}{\text{average portfolio value}\cdot y},$$
plus max drawdown, years below a peak, and costs per year. All strategies are compared on the **common period** that starts when the 60/40 benchmark (60% world equity ETF, 40% government bonds) exists.

### 13.4 Charts and the "why" paragraph

Growth of 100, drawdown, and the class mix over time. The four sentences state: (1) the portfolio is chosen by the risk rules, not by this test; (2) realised volatility versus the target and the rank of the worst fall among the methods; (3) whether the return gap versus the 60/40 exceeds the noise level; (4) costs and turnover.

### 13.5 The noise level

If annual returns have volatility $\sigma$ and the sample covers $T$ years, the standard error of the estimated mean return is
$$\operatorname{SE}=\frac{\sigma}{\sqrt T}.$$
For the *difference* of two strategies with tracking error $\sigma_{\Delta}$ (volatility of their return difference), $\operatorname{SE}_\Delta=\sigma_\Delta/\sqrt T$; the comparison table flags a gap as distinguishable only if $|\text{gap}|>2\operatorname{SE}_\Delta$. The backtest sentence uses the simpler $\sigma/\sqrt T$ with the portfolio's own volatility as an upper-level guide. With $\sigma=8\%$ and $T=6$ years, $\operatorname{SE}=3.3$ points: a return gap of 0.3 points is invisible, while a difference in *risk* (volatility, drawdown) is measured with far less relative error. This is why the section talks about risk, not about return.

### 13.6 Data snooping and why the method is not picked from the table

If $N$ methods have *identical* true performance and each measured performance is an independent estimate with noise $\operatorname{SE}$, the expected best observed value is $\operatorname{SE}\cdot m_N$, where $m_N=\mathbb E[\max_{k\le N}Z_k]$ for standard normals $Z_k$. For large $N$, $m_N\approx\sqrt{2\ln N}$ (an upper approximation); the exact values are $m_2=0.56$ and $m_6=1.27$. So with six methods the winner typically beats the average by about **1.3 standard errors by luck alone**, and the six methods here are highly correlated, so the real number is lower but not zero. Choosing the method with the best past number is therefore biased upwards; the default (risk budgeting) is chosen *a priori* for its properties (convex, unique, stable, class budgets), and the table is for understanding.

### 13.7 Other known limits

One history (one 2022, one COVID-type crisis); look-ahead in the equity budget and in today's ETF universe (**survivorship**); costs modelled as constant spreads; no taxes. The same engine's stages (bootstrap, robustness, VaR backtests with Kupiec and Christoffersen tests, stress tests) are available in `pipeline/` for the research side.

---

## 14. Validation in practice: frozen parameters, in-sample and out-of-sample

This section explains the *discipline* behind the numbers: what "frozen parameters" means, why the risk numbers are called in-sample, and what is and is not tested out-of-sample.

### 14.1 The problem: a rule can look good on the past by luck

Imagine 20 trading rules that are in truth pure noise. Measured on the same history, one of them will look excellent: the best of 20 random draws is far above average (for $N$ equal methods the expected best is about $\operatorname{SE}\cdot m_N$, Section 13.6). If we then adopt that rule *because* it looked best, we have **overfitted** it: we have learned the noise of this particular history. This is called **data snooping** (or "p-hacking"): the more things we try on the same data, the less we can trust the winner.

Two defences are used together: **freeze the choices before looking** (14.2) and **test on data the rule has not seen** (14.4).

### 14.2 What "frozen parameters" means

A **parameter** is a number the method needs and that is a choice, not a measurement: the target volatility, the class risk budgets, the caps, the correlation threshold for "same exposure", the cost per trade, the noise multiplier. **Frozen** means:

1. It is decided **before** looking at the result it could influence, on structural reasons (a rule of thumb, a regulation, a need of the investor), never because it makes a chart look better.
2. It is written in a configuration file (`config/*.yaml`) with a comment saying why, and in the **IPS** (Investment Policy Statement, `docs/IPS.md`): the document that fixes horizon, target risk, maximum tolerated fall and rebalancing rules, together with a numbered **decision log**.
3. It is changed only with a written reason in the decision log. "The result looked bad" is not a reason; "the old target was unreachable in EUR for a structural reason" is.

Each parameter carries a status in the files: **DECIDED** (confirmed by the owner), **PROPOSED** (written down, awaiting confirmation) or **CALIBRATE** (an assumption to be checked, e.g. the trading cost).

| Parameter | Value | Why that value |
|---|---|---|
| Target volatility (EUR) | 5% / 7.5% / 10% | rule of thumb: volatility $\approx 0.15\times$ equity weight, for about 30% / 50% / 70% equity |
| Class risk budgets | equity 60%, bond 28%, real 12% | equity gets the smallest budget whose final volatility reaches the target; bonds and gold in proportion 35:15 |
| Equity / bond secondary share | 20% / 30% | the second ETF of a class must not carry as much risk as the core one (the global ETF already holds emerging markets) |
| Maximum ETFs per class | 2 equity, 2 bond, 1 real (+1 cash-like) | few, distinct funds |
| Similarity threshold $\rho_{\max}$ | 0.90 | above this two funds count as one exposure |
| Minimum history | 5 years to enter; 504 days to estimate | needed for a stable covariance |
| Switch margin | 10% | an ETF held is replaced only for a clear improvement (low turnover) |
| Trading cost | 10 bp per trade | assumed spread plus commission; robustness runs at 5 and 25 bp are not used to pick the best |
| Limit tolerances | 1 point on volatility; 10 points on class risk gap | monitoring bands |
| Noise multiplier | 2 standard errors | usual significance convention |
| Shrinkage | Ledoit–Wolf | data-driven intensity; no tuning |

**Two honest examples.**

- *A limit left red.* On the demo data the VaR bound and the drawdown limit are red. They were **not** loosened: moving a limit after seeing it fail is exactly data snooping.
- *A parameter that was changed, and why.* The first volatility targets were 6.5 / 9 / 12%, designed for a PLN investor, where the exchange rate alone adds about 5–6% of volatility. When the numbers were moved to EUR those targets became unreachable (a portfolio of these ETFs has volatility about $0.15\times$ equity weight), so they were replaced by 5 / 7.5 / 10%. The reason is structural, written in the decision log, and was not derived from a backtest.

### 14.3 What "in-sample" means

A number is **in-sample** when it is computed on the same data that was used to build the portfolio. Here the covariance $\hat\Sigma$ is estimated on the whole history, the weights are chosen using $\hat\Sigma$, and then volatility, VaR, ES and drawdown of those weights are measured on that same history. The portfolio has been tailored to that past, like marking an exam with the answers used to write it. The result is **optimistic by construction**: future volatility and losses will usually be larger than those measured.

Being honest means saying this on every page that shows such numbers, and never calling them forecasts.

### 14.4 What "out-of-sample" means, and the walk-forward test

A number is **out-of-sample** when it measures behaviour on data that did **not** take part in building the rule. For time series the test data must come *after* the training data. The backtest does this repeatedly (Section 13.1): at each month-end it uses only past data, rebuilds the whole allocation, holds it until the next month, and records what happened. Every return in the backtest is therefore earned by weights that could not see it.

This is better than one fixed split (train until a date, test afterwards) because it tests the procedure on many different moments (2 years of history minimum) and mimics what a real investor would have done.

### 14.5 Which numbers are which

| Where it appears | Kind | How to read it |
|---|---|---|
| Weights, risk shares, volatility, VaR, ES, drawdown, traffic lights ("Numbers, limits and the profile") | **in-sample** | description of the past, optimistic |
| Table "Compare the six methods" | **in-sample** | differences between methods, judged against noise |
| Backtest curves, realised volatility, realised drawdown, costs, turnover | **out-of-sample** with respect to the allocation | the honest test of the *rules*, with the limits below |
| Stress scenarios (research stage) | historical windows applied to today's portfolio | what the portfolio would have lost in known crises; not a forecast |
| Bootstrap (research stage) | resampling of realised blocks of returns | how much the outcome depends on the order of the days seen; creates no new regimes |

### 14.6 What is still not out-of-sample (known limits)

- The **equity risk budget** is solved once on all the data (mild look-ahead, declared on the page).
- The **ETF universe is today's**: funds that disappeared are missing (survivorship).
- **One history**: one 2022, one COVID-type crisis. There is no confidence interval from a single path.
- **Parameters are partly informed by the whole history** and by general market knowledge; they were written before the backtest results, but the author is not blind to the past.
- On the public site all prices are **synthetic**: the backtest shows that the machine works, not how markets behaved.
- The **method is not chosen from the table**, because choosing the best of six on one noisy history would be snooping on the out-of-sample test itself.

The only fully clean test is **time**: freeze the rules, then run them on data that does not exist yet (a forward or "paper" test) and compare the realised volatility with the target.

### 14.7 The research stages (`pipeline/`)

Besides the web service, the repository has numbered stages that test the method on real data. They are research tools; the website shows a distilled version.

| Stage | What it does |
|---|---|
| 01–03 | sourcing and cleaning prices (repair of bad prints), ETF selection by criteria, currency returns |
| 04–05 | risk analysis, allocation (the six methods, class budgets) |
| 06 | walk-forward backtest (Section 13) |
| 07 | **stationary block bootstrap**: resamples blocks of about one month (mean 21 days) of realised returns, 2,000 paths, to see how much the 10-year outcome depends on the sequence of days; it keeps volatility clustering but creates no new regimes |
| 08 | model of the EUR/PLN hedge (Section 10.4) |
| 09–10 | VaR and ES models and their **backtests**: the Kupiec test checks that the VaR is exceeded about 1% of days; the Christoffersen test checks that the exceedances are not clustered |
| 11 | risk factors and variance attribution |
| 12 | stress tests on historical windows (euro crisis 2011, taper tantrum 2013, China 2015, Q4 2018, COVID 2020, 2022) |
| 13–14 | extra risk metrics, limits and monitoring report |
| 15 | robustness: the walk-forward is repeated seven times with one assumption changed at a time (cost 5 or 25 bp instead of 10; switch margin 0.05 or 0.15; equity secondary share 0.10 or 0.30). If volatility and drawdown barely move, the conclusion does not depend on the assumption; the best variant is **never** selected |
| 16 | export of the snapshot used by the service |

---

## 15. Architecture

| Path | Contents |
|---|---|
| `pipeline/01…16_*.py` | numbered research stages (data, selection, FX, allocation, backtest, bootstrap, VaR/ES, factors, stress, limits, robustness) |
| `src/prm/allocation` | selection, covariance, methods, risk budgets, targeting |
| `src/prm/risk` | volatility, contributions, VaR/ES, drawdown, limits, monitor |
| `src/prm/backtest` | walk-forward, simulation, report, bootstrap, robustness |
| `src/prm/service` | HTTP API (Starlette + pydantic v2, contract version "1") and the static site (plain HTML/JS, EN/IT) |
| `config/*.yaml` | every parameter and every text: profiles, limits, questionnaire, explanations, theory, backtest texts, formula words |
| `docs/` | IPS (decisions, status tags), METHODOLOGY, WEB_DESIGN, deployment guides |
| `tests/` | about 510 tests: numerical, API, JS, browser (Playwright) |

**API** (stateless JSON, results only: never prices or returns):

- `GET /v1/health`, `/v1/questionnaire`, `/v1/info`, `/v1/universe`
- `POST /v1/allocate` — full allocation, optionally with comparison and theory
- `POST /v1/backtest` — walk-forward backtest for the same body (about 2 s, cached, stricter rate limit)
- `POST /v1/access/request`, `GET|POST /v1/access/approve`, `GET /v1/access/verify` — real-data access

**Front end.** No framework and no `innerHTML`: text is always set as text. Charts are hand-made SVG (`charts.js`); formulas are LaTeX rendered by a local KaTeX copy (MathML output, so no inline styles are needed and the Content-Security-Policy stays strict). The first screen shows the short answer; everything else sits in collapsible groups.

---

## 16. Security and real-data access

- **No database.** An access token is `prm1.<base64 e-mail>.<expiry>.<HMAC-SHA256 tag>`: the tag is computed with a secret held in Secret Manager, so a token cannot be forged without the secret, and it expires after 24 hours (it cannot be revoked earlier; rotate the secret to invalidate all).
- **Request flow.** A visitor types e-mail and justification (≥ 20 characters) → server e-mails the owner a signed link → the link opens a page with a button (so mail scanners cannot approve by fetching a URL) → approval e-mails the token. The justification text is never stored or logged. Limits: 5 requests per hour per visitor, 40 per hour for the site.
- **Real data** are built on the server only when a valid token is presented, used only for computation, and rebuilt after 24 hours.
- **HTTP hardening:** CSP `default-src 'self'` (no external scripts, no inline styles), `nosniff`, `no-referrer`, frame denial, body size limits, per-IP rate limits.
- **Secrets** (SMTP app password, token secret) live in Secret Manager. **Never paste a password in a chat or commit it.** If one was exposed, revoke and recreate it.

---

## 17. Running and deploying

```bash
pip install -e .[dev]
PYTHONPATH=src:tests pytest -q          # all tests
node --test tests/js/logic.test.mjs     # page logic
python -m prm.service.serve             # local site with demo data
```

Deployment on Google Cloud Run (region `europe-central2`) is a source build with the `Dockerfile`; the exact commands are in `docs/DEPLOY_CLOUD_RUN_it.md`. Cloud Shell: `https://shell.cloud.google.com/?project=portfolio-risk-demo`.

---

## 18. How the website works (a guided tour)

The site is one page with a few views. Nothing you type is stored: every request carries all the information it needs and the server forgets it afterwards (a *stateless* design).

### 17.1 The landing page

- **Header:** language switch **EN / IT**, a **glossary** button (every term explained), and the **notice** button (what the project is and is not).
- **Banners:** one says the project is educational; another says the numbers come from **synthetic demo data** (invented but realistic prices). The public demo never shows real market data.
- **Modules:** a short list of what the system does.
- **Real data:** a button *"Request real data"* opens a window where you write why you want it and give an email. If the owner approves, an email arrives with a **token** valid for 24 hours; pasting it into the token field unlocks live real data for that browser session. The token is checked on the server (it is signed with a secret and cannot be forged) and is never shown again.

### 17.2 The questionnaire

1. **Level.** *Beginner* (8 questions), *Intermediate* (9) or *Expert* (12). More advanced levels ask for numbers directly (for example the 1-day loss you can tolerate, VaR) instead of words.
2. **Currency and FX risk.** Optional (Section 10.4).
3. **Do you already have a portfolio?** Either *build a new one* or *I already have one*: you enter ETF amounts (up to 20 lines) and optional new money, and the site compares and suggests trades (Section 11).
4. **Questions.** Each has an **"i"** button (what the term means) and a **"why we ask"** line saying which part of the profile it changes (risk rank, caps, drawdown, currency). Answers map to a **rank** 0, 1 or 2 and the profile takes the *minimum* (Section 4): one cautious answer is enough to make the profile cautious. A need for the money within three years forces rank 0.
5. **Advanced.** You can pick the allocation method (default: risk budgeting).

### 17.3 The result page

From top to bottom:

1. **Simple answer.** The profile, the weights, and a few plain sentences: how much risk, what could go wrong, what the limits say. This card is meant to be enough on its own. The button **"Open all details"** opens every group below at once (and starts the method comparison).
2. **Backtest card.** What the *rules* would have done month by month in the past: growth of 100 for the chosen portfolio, the other five methods and the 60/40 benchmark; drawdown; class mix over time; a table of the six methods; and four sentences explaining why this portfolio (Section 13). It loads a moment after the rest because it runs the whole walk-forward simulation.
3. **Group "Numbers, limits and the profile".** Weights and risk shares side by side, volatility and VaR/ES, drawdown, the **traffic lights** of Section 10.2 (green / amber / red) and, for non-EUR views, the currency share.
4. **Group "How it was built, step by step (and the mathematics)".** The same story at three depths: *beginner* (words), *intermediate* (formulas with the numbers of your case), *expert* (derivations). The second part is a theory section where each step shows its formula and a worked example with *your* numbers.
5. **Group "Compare the six methods".** Opens by itself the first time and computes the six methods on the same data, with the mathematical difference of each, its weak point, and an honest reading of performance (what is noise, Section 13.5). If you entered a portfolio, it appears in the table too.
6. **Portfolio check** (only if you entered holdings): your weights against the target, the trades to make, turnover, and whether the rebalancing band is exceeded.
7. **Print** and **Back** (your answers are kept when you go back).

### 17.4 What happens behind the scenes (one request)

The browser sends the answers to `/v1/allocate`. The server maps them to a profile, chooses the ETFs, estimates $\hat\Sigma$, solves the equity budget, builds the weights, scales the volatility, applies the caps, computes the limits, writes the explanation in the chosen language and returns **one JSON** that the page only draws. The backtest has its own endpoint `/v1/backtest`. Limits: a rate limiter per client (protects the small server) and a short cache for the backtest so that switching language does not recompute it. Security is strict by design: the page contains no inline script, no external resource and no tracking.

### 17.5 What to do with it

Read the simple answer first; open the details only for the point you want to challenge; use the backtest to see **how the rules behave in good and bad years**, never to decide which method is "the best" (Section 13.6).

---

## 19. Explaining the project to a portfolio-allocation manager

### 18.1 The one-minute version

> "It is a risk-first allocator for a small multi-asset UCITS ETF universe. The client's answers are turned into one number, a target volatility, plus a few caps. I estimate the covariance matrix with Ledoit–Wolf shrinkage, split the risk budget between equity, bond and real assets, and solve for the long-only weights whose **risk contributions** match that budget (risk budgeting, Spinu's convex formulation). Then I scale to the target volatility with a cash-like ETF, so there is no leverage. I never forecast returns. Everything is checked against traffic-light limits and a walk-forward backtest with costs, which I use to understand behaviour, not to pick the method, because a six-way comparison on one history is mostly noise."

### 18.2 The story in six steps (with the equation to quote)

| # | Step | What you say | Key equation |
|---|---|---|---|
| 1 | Profile | Answers → ranks → the *most cautious* rank wins; the profile fixes target volatility $\sigma^*$, equity cap, ETF cap and drawdown levels. Expert inputs: $\sigma_{\text{VaR}},\sigma_{DD}$ and the minimum are used. | $\sigma_{\text{VaR}}=\text{VaR}_{1d}\sqrt{252}/2.326,\ \ \sigma_{DD}=\lvert D\rvert/1.8$ |
| 2 | Universe | Few, distinct ETFs per class: clusters at correlation 0.90, one medoid each, then maximin diversification. | $i^\star=\arg\min_{i\notin S}\max_{j\in S}\rho_{ij}$ |
| 3 | Risk model | Sample covariance is noisy; shrink it towards a scaled identity. | $\hat\Sigma=(1-\delta)S+\delta\mu I$ |
| 4 | Weights | Choose risk shares, not money shares: the weights whose risk contributions equal the budget. | $\min_{w>0}\tfrac12w^\top\Sigma w-\sum_ib_i\ln w_i$ |
| 5 | Target risk | Mix risky weights $w_r$ with the cash-like ETF until volatility reaches $\sigma^*$; if it cannot, say so. | $w(k)=k\,w_r+(1-k)e_c$, largest $k$ with $\sigma(k)\le\sigma^*$ |
| 6 | Control | Traffic lights, drawdown, VaR/ES, FX share, and a walk-forward backtest with 10 bp costs. | $RC_i=\dfrac{w_i(\Sigma w)_i}{\sigma_p}$ |

### 18.3 The ten ideas to know cold

1. **Diversification is an inequality.** $\sigma_p^2=\sum_{ij}w_iw_j\rho_{ij}\sigma_i\sigma_j\le(\sum_iw_i\sigma_i)^2$, with equality only when all $\rho=1$.
2. **Money weight is not risk weight.** Euler's theorem on the degree-1 homogeneous function $\sigma_p(w)$ gives $\sum_iRC_i=\sigma_p$. A 10% position in a volatile asset can carry 40% of the risk.
3. **Risk parity is a special case of risk budgeting** with $b_i=1/n$; inverse volatility equals it only when all correlations are equal.
4. **Why the log-barrier formulation.** The objective is strictly convex (Hessian $\Sigma+\operatorname{diag}(b_i/w_i^2)\succ0$), so the solution is unique and a standard solver finds it; at the optimum $w_i(\Sigma w)_i=b_i$.
5. **Estimation error lives in $\mu$, not $\Sigma$.** The standard error of a mean return is $\sigma/\sqrt T$ (4.7 points for $\sigma=15\%,\ T=10$ years), so mean–variance amplifies noise. This is why returns are not forecast.
6. **Shrinkage is a bias–variance trade.** $S$ is unbiased but noisy; the target $\mu I$ is biased but stable; Ledoit–Wolf picks $\delta$ from the data and guarantees a positive-definite matrix.
7. **Volatility targeting without leverage.** If even 100% risky assets are below the target, the site reports "below target" instead of borrowing.
8. **VaR is a quantile, ES a mean beyond it.** ES is coherent (sub-additive); the Gaussian VaR $z_{0.99}\sigma/\sqrt{252}$ understates tails because returns are fat-tailed and volatility clusters.
9. **Walk-forward means no look-ahead in the allocation:** at each month-end only past data are used and the whole procedure is repeated. Two mild exceptions are declared: the equity budget solved once, and today's ETF universe (survivorship).
10. **Data snooping.** With $N$ equal methods the best observed one beats the rest by about $\operatorname{SE}\cdot m_N$ by luck alone; therefore the method is fixed in advance (decision log), never picked from the table.

### 18.4 Questions a manager is likely to ask, and honest answers

**Why not mean–variance or Black–Litterman?** Because inputs for $\mu$ are the weakest link (idea 5). Black–Litterman is a natural extension if explicit views exist; the structure (a risk model plus a small tilt) allows it, but it is not in the current version.

**Why risk budgeting and not minimum variance?** Minimum variance inverts $\Sigma$; an error $\varepsilon$ in $\Sigma$ becomes about $\kappa(\Sigma)\varepsilon$ in the weights ($\kappa$ = condition number), so it is unstable and sits at the caps. Risk budgeting also keeps each class's risk where the investor decided.

**Why a fixed equity risk budget of 60%?** It is a planned parameter written before looking at results. For higher-risk profiles the code raises it, by bisection, only as far as needed to reach the target volatility, using covariances only. It is a policy choice, not an optimum, and says so.

**Is the volatility target honest?** It is on the *in-sample* covariance, i.e. optimistic. The backtest shows realised volatility against the target out of sample.

**What about correlations rising in a crisis?** A single covariance matrix does not model regimes. Mitigations in the project: shrinkage, drawdown and VaR limits, historical stress scenarios, and the fact that the bond–equity correlation is *not* assumed negative: it is estimated from the data, so a period like 2022 (when both fell) would show up in it. A regime model is a possible extension, not a claim.

**Why long-only and no leverage?** Retail UCITS context and transparency; it also makes the targeting bounded and explainable. The cost is that high targets can be unreachable, which the site reports.

**How are costs and rebalancing handled?** 10 bp proportional cost per trade, monthly decisions, a rebalancing band so that small drifts are not traded, a switch margin of 10% before replacing an ETF, and buy-only rebalancing when new cash arrives.

**Why compare with 60/40?** It is the standard simple benchmark; the comparison is judged against a noise level $\sigma/\sqrt T$, usually larger than the gap.

**How does currency enter?** Numbers are in EUR by default; PLN or USD is a view with $1+r=(1+r_{\text{EUR}})(1+r_{fx})$, the variance splits exactly into local and FX parts (Section 10.3), and the optional hedge is a model with ratio $h$ and cost $c$ (Section 10.4).

**What would you improve first?** Better data (the demo is synthetic and free real data have gaps), a regime or volatility-forecast overlay (GARCH/EWMA with a light touch), CVaR optimisation, a transaction-cost model with market impact, and out-of-sample tests on more than one history.

### 18.5 What not to claim

- Not that it "beats the market": nothing is optimised for return.
- Not that the risk numbers are forecasts: they are historical, in-sample.
- Not that the hedge is tradable as modelled.
- Not that the demo numbers are real: they are synthetic.
- Not that the backtest chose the method: the method was fixed first.

---

## 20. Glossary

| Term | Meaning |
|---|---|
| ETF / UCITS | exchange-traded fund / European regulatory framework for funds |
| Volatility | standard deviation of returns, annualised with $\sqrt{252}$ |
| Covariance, correlation | co-movement of two returns; $\rho_{ij}=\Sigma_{ij}/(\sigma_i\sigma_j)$ |
| Shrinkage | pulling a noisy estimate towards a simple target to cut estimation error |
| Risk contribution / share | $w_i(\Sigma w)_i/\sigma_p$ and its fraction of total risk |
| Risk budgeting / parity | allocating risk (not money) by prescribed shares / equal shares |
| VaR / ES | loss quantile / mean loss beyond it |
| Drawdown | fall from the previous peak |
| Walk-forward | repeating the whole procedure at each date with past data only |
| In-sample | computed on the data that also built the portfolio |
| Out-of-sample | measured on data that did not take part in building the rule (for time series: data after the training period) |
| Overfitting | adapting a rule to the noise of one history, so that it fails on new data |
| Frozen parameter | a choice fixed and written down before seeing the results it could influence |
| IPS | Investment Policy Statement: horizon, target risk, maximum fall, rebalancing rules and the decision log |
| Tracking difference | gap between an ETF's return and its index's |
| TER | yearly cost of a fund, as a percentage of its value |
| Accumulating ETF | an ETF that reinvests dividends instead of paying them out |
| Hedge ratio | share of the exchange-rate move that is cancelled by a hedge |
| Look-ahead | accidentally using future information |
| Data snooping | trying many things on the same data and trusting the best |
| Survivorship | seeing only the funds that still exist |
| Turnover | share of the portfolio sold (changes hands) |
| 60/40 | benchmark: 60% equity, 40% bonds |

**References.** Ledoit & Wolf (2004), *A well-conditioned estimator for large-dimensional covariance matrices*. Spinu (2013), *An algorithm for computing risk parity weights*. Maillard, Roncalli & Teïletche (2010), *The properties of equally weighted risk contribution portfolios*. López de Prado (2016), *Building diversification portfolios that outperform out of sample* (HRP). Michaud (1989), *The Markowitz optimization enigma*. Kupiec (1995); Christoffersen (1998) on VaR backtests.

---

# Appendices

The appendices are reference material: where each part of the code lives (A), every configuration file and parameter (B), the technical risk toolkit of the research stages (C), and the decision log (D). They let you read, once, a mention of everything in the project; ask about any item to go deeper.

## Appendix A. Code map: what every file does

The repository has two sides that share the same mathematics. The **web service** (`src/prm/service`, `static/`) answers one request at a time, in **EUR** by default, with the profiles of `config/profiles_eur.yaml`. The **research pipeline** (`pipeline/01…16`) was built first for the owner's personal case (a Polish investor measuring in **PLN**, IPS in `docs/IPS.md`, profile in `config/profiles.yaml` with 8–10% volatility). Both call the same library `src/prm`. The tables give, for each file, what it does, its main public functions, and the section of this guide that explains its mathematics.

### A.1 `src/prm/allocation` — from rules to weights

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `budgets.py` | Risk budgets by asset class. | `asset_budgets` | 8.3 |
| `build.py` | One allocation, from data to weights: choose the ETFs, budget the risk, run every method. | `AllocationError`, `Allocation`, `estimate_cov`, `raw_weights`, `allocate`, `build_meta`, `equity_budget_curve`, `solve_equity_budget`, `smallest_budget_reaching_target` | 2, 9.1 |
| `choose.py` | Rule-based choice of the ETFs inside each asset class. | `ChoiceRules`, `eligibility`, `choose_etfs` | 5.4 |
| `spec.py` | Read `config/portfolio.yaml`: class risk budgets, how many ETFs per class, the choice rules, the estimator. | `PortfolioSpec`, `load_portfolio` | App. B |
| `targeting.py` | Volatility targeting and portfolio limits. | `portfolio_vol`, `scale_to_target_vol`, `enforce_limits` | 9 |
| `weights.py` | Weight-finding methods. Each takes a covariance matrix of the RISKY ETFs and returns weights | `equal_weight`, `inverse_vol`, `risk_parity`, `risk_budget`, `min_variance`, `hrp`, `cap_weights` | 8 |

### A.2 `src/prm/backtest` — walk-forward, simulation, bootstrap, robustness

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `bootstrap.py` | Stationary block bootstrap of the realised strategy returns. | `BootstrapSettings`, `load_bootstrap`, `stationary_indices`, `path_metrics`, `run_bootstrap`, `summarise_paths`, `paired_difference`, `threshold_grid` | 14.7, App. C |
| `engine.py` | Walk-forward engine: at every month-end the whole allocation is redone with the data available up to that day. | `WalkForward`, `month_ends`, `history_years_asof`, `walk_forward` | 13.1 |
| `report.py` | Summary numbers of one simulated strategy. | `longest_underwater_years`, `summarise` | 13.3 |
| `robustness.py` | Robustness checks of the backtest: the SAME walk-forward re-run with ONE setting changed at a time. | `Variant`, `apply_variant`, `run_variant`, `spread`, `excess_over_benchmark` | 14.7 |
| `settings.py` | Read `config/backtest.yaml`. | `BacktestSettings`, `load_backtest` | App. B |
| `simulate.py` | Portfolio simulation with monthly contributions, a rebalancing band and transaction costs. | `SimResult`, `simulate`, `irr` | 13.2 |

### A.3 `src/prm/data` — prices, cache, quality, universe

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `cache.py` | Local cache of downloaded prices. | `safe_name`, `cache_path`, `write_cache`, `read_cache`, `is_fresh`, `load_or_fetch`, `load_currency` | 3 |
| `cleaning.py` | Declared repairs of single bad prices. | `repair_bad_prints` | 3 |
| `quality.py` | Data-quality checks for daily price tables. | `Issue`, `QualityReport`, `check_prices` | 3 |
| `sources.py` | Price sources. | `standardise_frame`, `PriceSource`, `YahooSource` | 3 |
| `universe.py` | Load the ETF universe from `config/universe_candidates.yaml`. | `Asset`, `load_universe` | 5.3 |

### A.4 `src/prm/fx` — exchange rates, PLN/EUR returns, hedge model

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `hedge.py` | Model of an EUR/PLN hedge for a PLN investor holding EUR-quoted ETFs. | `HedgeConfigError`, `load_hedge_config`, `fx_component`, `daily_net_carry`, `hedge_ratios`, `hedged_pln_returns`, `hedge_effect`, `hedge_site` | 10.4 |
| `nbp.py` | Exchange rates from the Polish central bank (NBP), table A. | `windows`, `parse_rates`, `NbpSource`, `cache_path`, `load_rates` | 10.3 |
| `returns.py` | Convert prices to PLN and split the PLN return into a local part and a currency part. | `align_fx`, `decompose`, `fx_variance_share`, `summarise`, `simple_from_log` | 10.3 |

### A.5 `src/prm/risk` — risk measures

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `contributions.py` | Risk contributions: how much of the portfolio risk each asset is responsible for. | `portfolio_vol`, `risk_contributions`, `fx_variance_share` | 7.2 |
| `covariance.py` | Covariance matrix estimators. | `sample_cov`, `ewma_cov`, `ledoit_wolf`, `annualise`, `to_correlation`, `common_window` | 6 |
| `extra_metrics.py` | Further risk metrics. Losses and drawdown depths are POSITIVE numbers. | `drawdown_depths`, `dar_cdar`, `ulcer_index`, `diversification_ratio`, `effective_risk_bets`, `component_es`, `stress_correlation` | App. C |
| `factors.py` | Risk-factor sensitivities of a portfolio: the 'Greeks' of a linear portfolio. | `FactorConfigError`, `load_factor_config`, `build_factors`, `ols`, `variance_attribution`, `sensitivities`, `rolling_beta` | App. C |
| `limits.py` | Risk-limit framework: a limit is a rule on a number the pipeline already computes. | `LimitsConfigError`, `Limit`, `load_limits`, `evaluate`, `drawdown_status`, `zone_status`, `worst_status` | 10.2 |
| `metrics.py` | Risk metrics of one return series (daily simple returns, in PLN). | `annual_return`, `annual_vol`, `drawdown_series`, `max_drawdown`, `hist_var_es`, `gaussian_var_es`, `summarise_returns` | 10.1 |
| `monitor.py` | Monitoring report: put the numbers of the earlier stages next to the limits. | `current_drawdown`, `class_risk_gap`, `build_checks`, `render_markdown` | 14.7 |
| `stress.py` | Historical stress scenarios: what each asset did, in PLN, during a known market episode. | `load_scenarios`, `scenario_return`, `stress_table` | App. C |
| `stress_tests.py` | Stress tests of a portfolio through its risk factors. | `StressConfigError`, `load_hypothetical`, `direct_historical`, `factor_moves`, `apply_shocks`, `reverse_stress` | App. C |
| `usd.py` | Hidden dollar exposure of ETFs quoted in EUR. | `usd_in_eur`, `usd_beta` | App. C |
| `var_backtest.py` | Backtesting of 1-day VaR / ES forecasts. | `rolling_forecasts`, `kupiec_pof`, `christoffersen_independence`, `conditional_coverage`, `traffic_light`, `es_checks`, `tick_loss`, `backtest_model` | App. C |
| `var_models.py` | 1-day VaR and Expected Shortfall with models that look at TODAY's volatility. | `ewma_sigma`, `garch11_fit`, `normal_var_es`, `student_var_es`, `fit_student_df`, `fhs_var_es`, `simulate_returns`, `mc_var_es` | App. C |

### A.6 `src/prm/selection` — criteria-based ETF ranking

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `selector.py` | Pick the best candidate of each category, using CRITERIA ONLY. | `Candidate`, `build_candidates`, `exclusion_reason`, `rank_key`, `select_per_category`, `explain_choice`, `high_correlation_pairs` | 5.4 |

### A.7 `src/prm/service` — the web service

| File | What it does | Main functions / classes | Guide |
|---|---|---|---|
| `access.py` | Real-data access by request, with no database. | `Mailer`, `SmtpMailer`, `AccessManager` | 16 |
| `allocate.py` | One request -> one allocation answer. No web code, no data download: the data frames are injected. | `fx_bound`, `EngineData`, `ServiceContext`, `questionnaire_for`, `usd_returns`, `base_returns`, `allocate_request` | 2 |
| `api.py` | HTTP layer (Starlette, the base of FastAPI): thin, everything real happens in prm.service.allocate. | `create_app` | 15, 18.4 |
| `backtest.py` | Backtest of the portfolio chosen by one request: walk-forward over the history, same rules as the allocation. | `load_text`, `run_backtest` | 13 |
| `check.py` | Check an existing portfolio (how far from the model, how to rebalance) and compare the allocation methods. | `load_check_texts`, `money`, `universe`, `validate_holdings`, `classes_of`, `stats`, `metrics_out`, `window_info`, `build_check` … | 11 |
| `demo.py` | Synthetic data for the demo site: lets the site run, and be tested, without any market data. | `make_demo_engine` | 3 |
| `errors.py` | Errors of the service layer: a code for machines, a message already in the user's language. | `ServiceError` | 15 |
| `explain.py` | The final explanation of a result: how the portfolio was built, at three levels and in two languages. | `load_explanation`, `placeholders`, `render`, `limit_basis`, `limit_note`, `outside_note`, `load_theory`, `translate_formula`, `theory_placeholders` … | 18.3 |
| `info.py` | Texts of the info buttons (config/info.yaml), in every language. | `load_info`, `info_for` | 18.2 |
| `live.py` | Real data fetched by the server itself, when a token holder asks for them. | `run_pipeline`, `StaticReal`, `LiveReal` | 16 |
| `mapping.py` | Answers -> Profile. The most prudent answer wins; an expert's numbers are translated and bounded. | `Mapped`, `band_rank`, `var_to_vol`, `map_answers` | 4 |
| `questionnaire.py` | Adaptive, bilingual questionnaire: loading, description for the UI, validation of the answers. | `Questionnaire`, `load_questionnaire`, `describe`, `validate_answers` | 4, 18.2 |
| `schemas.py` | JSON contract v1 (pydantic). The same models will generate the OpenAPI documentation of the API. | `Options`, `Holding`, `AllocateRequest`, `ProfileOut`, `WeightOut`, `RiskOut`, `LimitOut`, `LimitBasisOut`, `ExplanationStep` … | 15 |
| `serve.py` | Start the site. | `build_from_env`, `main` | 17 |
| `snapshot.py` | Data snapshot: what the API reads. Written by the owner's pipeline, read at start-up, never sent to users. | `SnapshotError`, `export_snapshot`, `load_snapshot`, `age_days` | 15 |
| `tokens.py` | Invitation tokens: the owner creates one per invited person; the file keeps only hashes (a leaked file gives no access). | `TokenStore`, `RateLimiter`, `main` | 16 |

Also in `src/prm`: `config.py` (loads and validates `profiles.yaml` and `settings.yaml`; a `Profile` is frozen, i.e. cannot be edited at run time).

### A.8 `pipeline/` — the sixteen research stages

Run in order; each reads the files written by the previous ones (all under `data/processed/`, not committed to git).

| Stage | Purpose | Reads → writes (summary) |
|---|---|---|
| `01_sourcing` | Sourcing. |  →  |
| `02_selection` | choose ONE ETF per category, by criteria only (never by performance). | config/universe_candidates.yaml, data/processed/quality_report.csv (from stage 01) → data/processed/selection.csv           every candidate with its rank and the reason data/processed/selected_as |
| `03_fx_returns` | PLN exchange rates (NBP) and returns in PLN. | data/processed/prices_selected.csv  (stage 02), quality_report.csv (quote currency per asset) → data/processed/usdpln.csv            daily return of PLN per 1 USD (USD view of the site) data/processed/fx_ra |
| `04_risk_analysis` | risk analysis of the selected ETFs, in PLN. | data/processed/returns_pln.csv, returns_local.csv, fx_rates.csv, fx_decomposition.csv (stage 03) → data/processed/risk_summary.csv      one row per asset: volatility, drawdown, VaR/ES, tails, dollar beta data/ |
| `05_allocation` | allocation methods under the SAME volatility target and the SAME limits. | data/processed/returns_pln.csv, returns_local.csv (stage 03), selection.csv (stage 02), config/universe_candid → data/processed/etf_choice.csv            which ETFs were chosen in each class, and why (rules: choose.py) data |
| `06_backtest` | walk-forward backtest with monthly contributions, a rebalancing band and costs. | data/processed/returns_pln.csv, returns_local.csv (stage 03), selection.csv (stage 02), config/universe_candid → data/processed/backtest_summary_full.csv     each strategy from its own first date data/processed/backtest_sum |
| `07_bootstrap` | stationary block bootstrap of the backtest returns. | data/processed/backtest_returns_full.csv (stage 06), config/bootstrap.yaml, config/profiles.yaml → data/processed/bootstrap_summary.csv       quantiles and threshold probabilities per strategy data/processed/b |
| `08_fx_hedge` | what would an EUR/PLN hedge do to the portfolio? | data/processed/returns_pln.csv, returns_local.csv (stage 03), selection.csv (stage 02), config/fx_hedge.yaml ( → data/processed/fx_hedge_summary.csv   one row per scenario x assumed carry data/processed/fx_hedge_assets.csv  |
| `09_market_risk` | VaR and ES of the allocated portfolio with several models. | data/processed/allocation_weights.csv (stage 05), returns_pln.csv (stage 03) → data/processed/market_risk_var.csv   one row per model x level (1-day VaR and ES, % of the portfolio)  Portfol |
| `10_var_backtest` | backtest of the VaR / ES models. | data/processed/backtest_returns_full.csv (stage 06)  or  allocation_weights.csv + returns_pln.csv (stages 03,  → data/processed/var_backtest.csv   one row per model x level  Every day the VaR is forecast with the data of th |
| `11_risk_factors` | risk-factor sensitivities of the allocated portfolio. | data/processed/allocation_weights.csv (stage 05), returns_pln.csv, returns_local.csv (stage 03), config/risk_f → data/processed/risk_factors.csv           beta, t-stat, factor volatility, 1-sigma monthly move, share of vari |
| `12_stress` | stress tests of the allocated portfolio. | data/processed/allocation_weights.csv (stage 05), returns_pln.csv, returns_local.csv (stage 03), config/risk_f → data/processed/stress_historical.csv    each episode: direct ETF return (with coverage) and replay through fac |
| `13_risk_extras` | further risk metrics of the allocated portfolio. | data/processed/allocation_weights.csv (stage 05), returns_pln.csv, returns_local.csv (stage 03), config/risk_f → data/processed/risk_extras_summary.csv   DaR, CDaR, Ulcer index, diversification ratio, effective risk bets, E |
| `14_report` | monitoring report: numbers of the earlier stages against the risk limits. | data/processed/allocation_summary.csv, allocation_weights.csv, allocation_risk_shares.csv (stage 05), backtest → data/processed/report_<profile>.md and data/processed/report_<profile>.csv  Missing inputs do not stop the rep |
| `15_robustness` | robustness of the backtest: the same walk-forward with one assumption changed at a time. | the same files as stage 06 (returns_pln.csv, returns_local.csv, selection.csv, configs) → data/processed/robustness.csv    one row per (variant, strategy)  The 7 variants are fixed in src/prm/backtest |
| `16_export_snapshot` | export the data snapshot read by the web API. | data/processed/returns_pln.csv, returns_local.csv, selection.csv (stages 02-03) → snapshot/ (pln.csv.gz, local.csv.gz, meta.csv, catalog.json, manifest.json). The folder is git-ignored and NEV |

### A.9 `src/prm/service/static/` — the web page

| File | Role |
|---|---|
| `index.html` | the single page: views (landing, form, result, glossary), no inline script or style (strict Content-Security-Policy) |
| `app.js` | the page logic: draws the questionnaire, calls the API, draws the result (simple card, backtest, collapsible groups), info dialog, access window |
| `logic.js` | pure functions without DOM (number parsing, percent/fraction conversion, validation), tested with Node |
| `charts.js` | hand-made SVG charts: line, stacked area, split bar, paired bars |
| `i18n.js` | the interface strings in English and Italian |
| `style.css` | layout and colours (light and dark mode) |
| `vendor/katex/` | local copy of KaTeX 0.19.1 that draws the formulas (no external server) |

### A.10 `tests/` — what is tested

About 530 automated tests (`PYTHONPATH=src:tests python -m pytest tests`, plus `node --test tests/js`). They use synthetic data with fixed seeds and no network. Browser tests drive a real Chromium with Playwright against the real API.

| Test file | Covers |
|---|---|
| `test_access.py` | Real-data access by request: signed links and tokens, emails, which data set a token unlocks. No network (fake mailer). |
| `test_allocation.py` | Tests for prm.allocation (weights, targeting, spec) and stage 05. No network. |
| `test_api.py` | Tests of the HTTP layer and of the flows the web page performs. Synthetic demo data, no network, no browser. |
| `test_backtest.py` | Tests for prm.backtest (simulation, walk-forward engine) and stage 06. No network. |
| `test_backtest_service.py` | The backtest section of the site: POST /v1/backtest on the synthetic demo market. No network. |
| `test_bootstrap.py` | Tests for prm.backtest.bootstrap and stage 07. No network. |
| `test_check_compare.py` |  |
| `test_choose.py` | Tests for the rule-based ETF choice (prm.allocation.choose). |
| `test_cleaning.py` | Tests for prm.data.cleaning and the bad_prints field of the universe file. |
| `test_config.py` | Tests for prm.config. |
| `test_currency_hedge.py` | Currency answers (decision 60): base_currency and fx_hedge, both optional, on the synthetic demo market. |
| `test_deploy_files.py` | The container must never carry market data, tokens or secrets. |
| `test_explanation.py` | The new questions (they set limits and explain themselves) and the final explanation at three levels. |
| `test_extra_metrics.py` | Tests for prm.risk.extra_metrics and stage 13 (synthetic data). |
| `test_factors.py` | Tests for prm.risk.factors and stage 11 (synthetic data). |
| `test_fx.py` | Tests for prm.fx (NBP rates, PLN returns) and stage 03. No network. |
| `test_hedge.py` | Tests for prm.fx.hedge (synthetic data, no network). |
| `test_info.py` | The info texts: every choice the site offers must have an honest pros / assumptions / cons entry in both languages. |
| `test_js.py` | Runs the JavaScript tests of the page logic (node --test). Skipped when Node is not installed. |
| `test_limits.py` | Tests for prm.risk.limits (and stage 14 in test_report.py). |
| `test_monitor.py` | Tests for prm.risk.monitor (stage 14 logic) with small synthetic tables. |
| `test_pipeline_01.py` | End-to-end test of stage 01 with a fake source (no network). |
| `test_quality.py` | Tests for prm.data.quality (synthetic data, no network). |
| `test_risk.py` | Tests for prm.risk (metrics, covariance, contributions, stress, dollar beta) and stage 04. No network. |
| `test_robustness.py` | Tests for prm.backtest.robustness with the synthetic world of test_backtest. |
| `test_selection.py` | Tests for prm.selection.selector and stage 02 (synthetic data, no network). |
| `test_service.py` | Tests for prm.service: questionnaire, answers -> profile, one allocation as a JSON-ready answer. Synthetic data, no network. |
| `test_site_guard.py` | Guards on the page sources: every info topic the page uses exists, texts exist in both languages, categories are titled. |
| `test_snapshot_tokens.py` | Snapshot export / load / age, invitation tokens and rate limiter. |
| `test_sources_cache.py` | Tests for prm.data.sources and prm.data.cache (no network: yfinance is faked). |
| `test_stress_tests.py` | Tests for prm.risk.stress_tests and stage 12 (synthetic data). |
| `test_ui_browser.py` | End-to-end test of the web page in a real browser (Playwright + Chromium) against the real API on demo data. |
| `test_universe.py` | Tests for prm.data.universe. |
| `test_var_backtest.py` | Tests for prm.risk.var_backtest (synthetic data, fixed seeds). |
| `test_var_models.py` | Tests for prm.risk.var_models (synthetic data, fixed seeds). |

---

## Appendix B. Configuration reference: every file in `config/`

Every number that is a *choice* lives here, with a comment saying why. Status tags in the comments: `[DECIDED]` confirmed by the owner, `[PROPOSED]` written down awaiting confirmation, `[CALIBRATE]` an assumption to check, `[ASSUMPTION]` not market data. Changing a value after seeing results requires a reason in `docs/IPS.md` (Section 14.2).

### B.1 Parameter files

#### `config/portfolio.yaml`

**Class risk budgets and choice rules** (research pipeline and service). Equity 60 / bond 28 / real 12 of the *risk*; at most 2+2+1 ETFs; second-ETF shares; selection thresholds; covariance estimator.

| Key | Value | Meaning |
|---|---|---|
| `allocation.class_budgets` | {equity: 0.60, bond: 0.28, real: 0.12} | share of the portfolio RISK (not of the money) carried by each class: equity, bond, real assets |
| `allocation.max_etfs` | {equity: 2, bond: 2, real: 1} | maximum number of ETFs per class |
| `allocation.secondary_share` | {equity: 0.20, bond: 0.30} | share of a class budget given to its second ETF (the first, most representative, keeps the rest) |
| `allocation.benchmark_60_40` | {equity: allworld_vanguard, bond: eur_govt_bond} | funds of the 60/40 benchmark of the research pipeline |
| `allocation.benchmark_60_40_long` | {equity: world_xtrackers, bond: eur_govt_bond} | older funds for a 60/40 benchmark with a longer history |
| `allocation.selection.rho_max` | 0.90 | correlation above which two ETFs count as the same exposure — correlation >= this = same exposure, only the most central ETF is kept |
| `allocation.selection.min_overlap_days` | 500 | common days needed to measure similarity — a class needs this many common days to measure similarity |
| `allocation.selection.min_history_years` | 5 | minimum years of history to be eligible — same as the stage-02 criterion |
| `allocation.selection.currency` | EUR | quote currency required — IPS decision 23 |
| `allocation.selection.switch_margin` | 0.10 | an ETF already held is replaced only if the challenger is better by more than this — stability rule (IPS decision 34): a held ETF keeps its place unless a challenger is |
| `allocation.covariance` | ledoit_wolf | covariance estimator: sample, ewma or ledoit_wolf (default) — sample / ewma / ledoit_wolf   (declared in advance, not tuned) |
| `allocation.ewma_lambda` | 0.94 | decay of the EWMA estimator (RiskMetrics value for daily data) |

#### `config/profiles_eur.yaml`

**Anchor profiles of the web service**, all numbers in EUR (prudent, balanced, dynamic).

| Key | Value | Meaning |
|---|---|---|
| `profiles.prudent.target_vol` | 0.05 | annual volatility the portfolio is scaled to (no leverage) — EUR; about 30% equity, the rest bonds and cash |
| `profiles.prudent.dd_alert` | -0.07 | drawdown that triggers a look, never a trade |
| `profiles.prudent.dd_review` | -0.12 | drawdown that triggers a formal review of the IPS |
| `profiles.prudent.max_weight_per_etf` | 0.40 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.prudent.equity_cap` | 0.30 | cap on the total equity weight |
| `profiles.prudent.rebalance_band_pp` | 0.05 | rebalance only if some weight is further than this from target (percentage points) |
| `profiles.prudent.stop_contributing_dd` | -0.12 | drawdown at which the investor would stop adding money (behavioural limit) |
| `profiles.balanced.target_vol` | 0.075 | annual volatility the portfolio is scaled to (no leverage) — EUR; about 50% equity |
| `profiles.balanced.dd_alert` | -0.12 | drawdown that triggers a look, never a trade |
| `profiles.balanced.dd_review` | -0.20 | drawdown that triggers a formal review of the IPS |
| `profiles.balanced.max_weight_per_etf` | 0.40 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.balanced.equity_cap` | 0.60 | cap on the total equity weight |
| `profiles.balanced.rebalance_band_pp` | 0.05 | rebalance only if some weight is further than this from target (percentage points) |
| `profiles.balanced.stop_contributing_dd` | -0.20 | drawdown at which the investor would stop adding money (behavioural limit) |
| `profiles.dynamic.target_vol` | 0.10 | annual volatility the portfolio is scaled to (no leverage) — EUR; about 70% equity |
| `profiles.dynamic.dd_alert` | -0.18 | drawdown that triggers a look, never a trade |
| `profiles.dynamic.dd_review` | -0.30 | drawdown that triggers a formal review of the IPS |
| `profiles.dynamic.max_weight_per_etf` | 0.60 | cap on the weight of one ETF (the cash-like ETF is exempt) — 0.50 stopped the global equity ETF at 50% and made 10% unreachable |
| `profiles.dynamic.equity_cap` | 0.85 | cap on the total equity weight |
| `profiles.dynamic.rebalance_band_pp` | 0.07 | rebalance only if some weight is further than this from target (percentage points) — wider band: fewer taxable sales |
| `profiles.dynamic.stop_contributing_dd` | -0.30 | drawdown at which the investor would stop adding money (behavioural limit) |

#### `config/profiles.yaml`

**Anchor profiles of the research pipeline**, in PLN terms (6.5 / 9 / 12% targets), plus the owner's own profile (8–10%).

| Key | Value | Meaning |
|---|---|---|
| `profiles.prudent.target_vol` | 0.065 | annual volatility the portfolio is scaled to (no leverage) — PLN terms; close to the FX floor, so mostly EUR bonds/cash, little equity |
| `profiles.prudent.dd_alert` | -0.07 | drawdown that triggers a look, never a trade |
| `profiles.prudent.dd_review` | -0.12 | drawdown that triggers a formal review of the IPS |
| `profiles.prudent.max_weight_per_etf` | 0.40 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.prudent.equity_cap` | 0.30 | cap on the total equity weight |
| `profiles.prudent.rebalance_band_pp` | 0.05 | rebalance only if some weight is further than this from target (percentage points) |
| `profiles.prudent.stop_contributing_dd` | -0.12 | drawdown at which the investor would stop adding money (behavioural limit) |
| `profiles.balanced.target_vol` | 0.09 | annual volatility the portfolio is scaled to (no leverage) |
| `profiles.balanced.dd_alert` | -0.12 | drawdown that triggers a look, never a trade |
| `profiles.balanced.dd_review` | -0.20 | drawdown that triggers a formal review of the IPS |
| `profiles.balanced.max_weight_per_etf` | 0.40 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.balanced.equity_cap` | 0.60 | cap on the total equity weight |
| `profiles.balanced.rebalance_band_pp` | 0.05 | rebalance only if some weight is further than this from target (percentage points) |
| `profiles.balanced.stop_contributing_dd` | -0.20 | drawdown at which the investor would stop adding money (behavioural limit) |
| `profiles.dynamic.target_vol` | 0.12 | annual volatility the portfolio is scaled to (no leverage) |
| `profiles.dynamic.dd_alert` | -0.18 | drawdown that triggers a look, never a trade |
| `profiles.dynamic.dd_review` | -0.30 | drawdown that triggers a formal review of the IPS |
| `profiles.dynamic.max_weight_per_etf` | 0.50 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.dynamic.equity_cap` | 0.85 | cap on the total equity weight |
| `profiles.dynamic.rebalance_band_pp` | 0.07 | rebalance only if some weight is further than this from target (percentage points) — wider band: fewer taxable sales |
| `profiles.dynamic.stop_contributing_dd` | -0.30 | drawdown at which the investor would stop adding money (behavioural limit) |
| `profiles.owner.horizon_years` | 10 | length of each resampled path |
| `profiles.owner.base_currency` | PLN |  |
| `profiles.owner.tax_residence` | PL |  |
| `profiles.owner.monthly_contribution_eur_range` | [500, 800] |  |
| `profiles.owner.target_vol` | 0.09 | annual volatility the portfolio is scaled to (no leverage) — [CALIBRATE] 8-10% in PLN (decision 24); check against stop_contributing_dd in stage 06 |
| `profiles.owner.dd_alert` | -0.15 | drawdown that triggers a look, never a trade — [DECIDED] IPS decision 37, from the bootstrap grid (crossed in ~57% of 10-year paths) |
| `profiles.owner.dd_review` | -0.20 | drawdown that triggers a formal review of the IPS — [DECIDED] IPS decision 37 (crossed in ~20% of paths) |
| `profiles.owner.max_weight_per_etf` | 0.40 | cap on the weight of one ETF (the cash-like ETF is exempt) |
| `profiles.owner.equity_cap` | 0.50 | cap on the total equity weight |
| `profiles.owner.rebalance_band_pp` | 0.05 | rebalance only if some weight is further than this from target (percentage points) |
| `profiles.owner.stop_contributing_dd` | -0.25 | drawdown at which the investor would stop adding money (behavioural limit) — [DECIDED] stated by owner; kept although P(reach in 10y) = 6.8% > 5% criterion (decision 37) |

#### `config/backtest.yaml`

**Walk-forward backtest** of the pipeline: minimum training days, window, monthly contribution, cost, methods.

| Key | Value | Meaning |
|---|---|---|
| `backtest.min_train_days` | 504 | minimum past data before an allocation or covariance estimate is allowed (2 years); younger ETFs enter later |
| `backtest.lookback_days` | null | null = expanding window; a number = rolling window — null = expanding window (all the past); a number = rolling window of N days |
| `backtest.monthly_contribution_pln` | 2800 | monthly money added in the simulation (pipeline only) — about 650 EUR, the middle of the owner's 500-800 EUR range (IPS) |
| `backtest.cost_bps` | 10 | proportional cost of every trade, in basis points (1 bp = 0.01%) — [CALIBRATE] paid on every purchase/sale: spread + commission, an assumption. |
| `backtest.methods` | [equal_weight, inverse_vol, risk_parity, risk_budget, min_variance, hrp] | the allocation methods run in the backtest |

#### `config/bootstrap.yaml`

**Block bootstrap** (stage 07): paths, block length, horizon, seed.

| Key | Value | Meaning |
|---|---|---|
| `bootstrap.n_paths` | 2000 | number of resampled histories |
| `bootstrap.mean_block_days` | 21 | average length of the resampled blocks — about one month: keeps short runs of bad days and volatility clustering |
| `bootstrap.sensitivity_blocks` | [10, 63] | other block lengths tried as a robustness check — robustness check with shorter and longer blocks (not to pick one) |
| `bootstrap.horizon_years` | 10 | length of each resampled path — the investment horizon of the IPS |
| `bootstrap.contribution_every_days` | 21 | days between contributions in the bootstrap — one contribution per month |
| `bootstrap.seed` | 42 | random seed, so the result is reproducible |
| `bootstrap.strategies` | [risk_budget, equal_weight, benchmark_60_40_long] | strategies resampled |
| `bootstrap.reference` | benchmark_60_40_long | strategy the others are compared with |

#### `config/limits.yaml`

**Risk limits of the monitoring report** (stage 14): volatility band, FX share, VaR, Basel zone, hypothetical stress, class risk gap. Limits that come from the profile are not repeated here. A limit never triggers an automatic trade: AMBER asks for a look, RED for a formal review.

| Key | Value | Meaning |
|---|---|---|
| `limits.portfolio_vol.label` | "Portfolio volatility, annual (model, PLN)" | text shown in the report |
| `limits.portfolio_vol.lower` | 0.08 | lower bound of the limit |
| `limits.portfolio_vol.upper` | 0.10 | upper bound of the limit |
| `limits.portfolio_vol.amber_margin` | 0.005 | distance from the bound inside which the status is AMBER instead of GREEN |
| `limits.portfolio_vol.status` | decided | who set it: decided (owner) or proposed — owner range 8-10% (IPS decision 24) |
| `limits.fx_share.label` | "Share of variance due to EUR/PLN" | text shown in the report |
| `limits.fx_share.upper` | 0.30 | upper bound of the limit |
| `limits.fx_share.amber_margin` | 0.03 | distance from the bound inside which the status is AMBER instead of GREEN |
| `limits.fx_share.accepted_exception` | "owner accepts a breach of this limit (IPS decision 45, 2026-11-08): FX share ab | a RED the owner knowingly accepts, shown and not hidden |
| `limits.fx_share.status` | decided | who set it: decided (owner) or proposed — IPS section 3.1 |
| `limits.var99_1d.label` | "1-day VaR 99%, reference model (FHS-EWMA)" | text shown in the report |
| `limits.var99_1d.upper` | 0.015 | upper bound of the limit |
| `limits.var99_1d.amber_margin` | 0.002 | distance from the bound inside which the status is AMBER instead of GREEN |
| `limits.var99_1d.status` | decided | who set it: decided (owner) or proposed — owner confirmed 2026-11-08; = Gaussian VaR 99% of a portfolio at the upper volatility bound: 2.33 x 10% / sqrt(252) = 1.47% |
| `limits.var_model_zone.label` | "Basel traffic light of the reference VaR model, 99%" | text shown in the report |
| `limits.var_model_zone.status` | decided | who set it: decided (owner) or proposed — green = ok, yellow = amber, red = red |
| `limits.worst_hypothetical.label` | "Worst hypothetical stress scenario (portfolio move)" | text shown in the report |
| `limits.worst_hypothetical.amber_margin` | 0.05 | distance from the bound inside which the status is AMBER instead of GREEN |
| `limits.worst_hypothetical.status` | decided | who set it: decided (owner) or proposed |
| `limits.class_risk_share.label` | "Risk share of each class vs its budget (share of the risky part), absolute gap" | text shown in the report |
| `limits.class_risk_share.upper` | 0.10 | upper bound of the limit |
| `limits.class_risk_share.amber_margin` | 0.05 | distance from the bound inside which the status is AMBER instead of GREEN |
| `limits.class_risk_share.status` | decided | who set it: decided (owner) or proposed — budgets are in config/portfolio.yaml |

#### `config/settings.yaml`

**Data stage**: start date, folders, cache age and the thresholds of the data-quality flags (flag, never silently fix).

| Key | Value | Meaning |
|---|---|---|
| `data.start_date` | "2010-01-01" | first day of prices requested — first day requested; ETFs younger than this simply start later |
| `data.raw_dir` | data/raw | folder of downloaded prices — cache of downloaded prices (not committed to git) |
| `data.processed_dir` | data/processed | folder of clean tables — clean tables produced by the stage (not committed to git) |
| `data.max_cache_age_days` | 1 | reuse a cached file younger than this — reuse a cached file younger than this; use --refresh to force |
| `quality.max_daily_move` | 0.12 | flag a daily move above this — flag daily moves above 12% (rare for broad ETFs, so worth a look) |
| `quality.max_gap_days` | 7 | flag a gap longer than this many calendar days — flag stretches longer than 7 calendar days with no data |
| `quality.max_stale_days` | 5 | flag a price repeated this many days in a row — flag the same closing price repeated for 5 or more days in a row |

#### `config/fx_hedge.yaml`

**Assumptions of the FX-hedge study** (stage 08) and of the hedge the site models (block `site`). Model: $r=(1+r_{loc})(1+(1-h)\,r_{fx}+h\,c)-1$ with $c=(\text{carry}-\text{cost})/252$. All values are assumptions, not market data.

| Key | Value | Meaning |
|---|---|---|
| `carry_annual` | [0.0, 0.02, 0.04] | assumed interest difference between the two currencies per year (hedge earns it) — assumed PLN-EUR interest differential, per year (sensitivity grid) |
| `cost_annual` | 0.003 | assumed all-in yearly cost of the hedge — assumed all-in hedge cost per year (spread, roll, financing margin) |
| `scenarios.none` | {equity: 0.0, bond: 0.0, real: 0.0} |  |
| `scenarios.bonds_full` | {equity: 0.0, bond: 1.0, real: 0.0} |  |
| `scenarios.bonds_eq_half` | {equity: 0.5, bond: 1.0, real: 0.0} |  |
| `scenarios.all_full` | {equity: 1.0, bond: 1.0, real: 1.0} |  |
| `site.ratios` | {equity: 1.0, bond: 1.0, real: 1.0} | hedge ratio by class (0 none, 1 full) |
| `site.carry_annual` | 0.0 | assumed interest difference between the two currencies per year (hedge earns it) |

Hedge scenarios of the study (ratios equity / bond / real): `none` 0/0/0; `bonds_full` 0/1/0; `bonds_eq_half` 0.5/1/0; `all_full` 1/1/1. The cash-like ETF stays unhedged. The site uses 1/1/1 with carry 0 and cost 0.30%.

#### `config/risk_factors.yaml`

**Risk factors** for the sensitivity analysis (stage 11): each is built from ETFs already in the project (proxies, not pure factors); "a − b" means long a, short b.

| Factor | Built from | Meaning |
|---|---|---|
| `market` | `world_xtrackers` | global equity beta |
| `rates` | `eur_govt_bond` | euro government bonds, a proxy for the interest-rate level (duration) |
| `credit` | `eur_corp_bonds − eur_govt_bond` | credit spread |
| `inflation` | `eur_inflation_linked − eur_govt_bond` | break-even inflation |
| `gold` | `gold` | gold (includes the USD/EUR move) |
| `fx` | `EURPLN` | PLN per EUR, from the stage-03 split |

#### `config/scenarios.yaml` and `config/stress_hypothetical.yaml`

**Historical stress windows** (stage 04/12), chosen from well-known episodes, not from our data:

| Id | From | To | Description |
|---|---|---|---|
| `taper_tantrum_2013` | 2013-05-22 | 2013-06-24 | US rates jump after the Fed hints at reducing bond purchases; bonds and emerging markets fall |
| `euro_crisis_2011` | 2011-07-22 | 2011-10-04 | Euro-area debt crisis and the US rating downgrade; equities fall sharply |
| `china_deval_2015` | 2015-08-10 | 2015-09-29 | Chinese yuan devaluation and global equity sell-off |
| `q4_2018` | 2018-09-20 | 2018-12-24 | Fed tightening fears and trade war; equities fall about 20% in three months |
| `covid_2020` | 2020-02-19 | 2020-03-23 | COVID crash: fastest bear market on record |
| `rates_shock_2022` | 2022-01-03 | 2022-10-12 | Inflation and fast rate hikes: bonds AND equities fall together (no diversification) |

**Hypothetical stress scenarios** (stage 12): sets of factor moves applied to the portfolio's factor betas. Sizes were fixed before looking at results and are not probabilities. `equity_crash_fx_flat` was added *after* the first real run, as a declared sensitivity.

| Id | Factor moves | Description |
|---|---|---|
| `equity_crash` | market -30%, rates +3%, credit -4%, gold +5%, fx +8% | global equity crash with flight to quality: government bonds rally, credit widens, gold up, PLN weakens |
| `stagflation` | market -20%, rates -15%, credit -3%, inflation +4%, gold +10%, fx +5% | inflation and fast rate hikes (2022-like): equities AND government bonds fall, gold and inflation-linked hold |
| `rates_shock` | market -8%, rates -12%, credit -3%, fx +2% | sharp rise in euro yields with a mild equity sell-off |
| `pln_appreciation` | fx -12% | the zloty strengthens 12% against the euro, everything else unchanged |
| `gold_crash` | gold -20% | gold falls 20%, everything else unchanged |
| `deflation_bust` | market -25%, rates +8%, credit -5%, fx -5% | growth scare with falling yields: equities down, bonds up, PLN strengthens (a loss for unhedged EUR assets) |
| `equity_crash_fx_flat` | market -30%, rates +3%, credit -4%, gold +5% | same as equity_crash but EUR/PLN unchanged (post-hoc sensitivity: no help from the currency) |

#### `config/universe_candidates.yaml`

**The ETF universe** (about 380 lines): entry `criteria` (UCITS preferred, accumulating, EUR listing, TER ≤ 0.25%, size ≥ 500 million EUR, history ≥ 5 years, one ETF per risk driver); the **implementable** list (six core funds, Section 5.3); the **research-only** list (alternatives, factor and sector funds, regional and euro-bond funds). Each fund has id, asset class, scope, category, risk driver, name, ISIN, TER, inception, listing, `yahoo_symbol`, and optional notes such as `bad_prints` (dates of single bad prices repaired by hand) or `use_from`. A value written `verify` is unknown and never guessed.

### B.2 Text files (everything the user reads)

| File | Content |
|---|---|
| `questionnaire.yaml` | the questions of the three levels in English and Italian, their options with rank flags, `required`, `default`, `show_if`, the "why we ask" lines and the warnings |
| `explanation.yaml` | the step-by-step explanation of a result at three depths (with placeholders filled by the numbers) |
| `theory.yaml` | the theory section: each step with words, formulas (LaTeX) and a worked example |
| `info.yaml` | the "i" buttons: what it is, pros, assumptions, cons (decisions) or what it is, how to read it, watch out (definitions) |
| `portfolio_check.yaml` | texts of the portfolio check and of the method comparison: mathematical difference, weak point, assumptions, reading of performance |
| `backtest_text.yaml` | the four "why" sentences of the backtest card and its labels |
| `formula_words.yaml` | dictionary that translates the English words inside `\text{}` of formulas into Italian |

A test forbids placeholders left unfilled, ASCII mathematics outside `$…$`, and info topics without both languages.

---

## Appendix C. The risk toolkit of the research stages

These methods live in `src/prm/risk` and the pipeline stages 04 and 09–14. The website shows a distilled part (historical VaR/ES, drawdown, risk shares); the rest is the technical market-risk module. All losses are positive numbers (VaR 0.02 = a loss of 2%). Every method states its own limits in its docstring; here is the summary.

### C.1 VaR and ES models (stage 09, `var_models.py`)

Each answers: *what loss is exceeded tomorrow with probability $1-\text{level}$?* They differ in the assumption.

| Model | Idea | Weak point |
|---|---|---|
| Historical | the empirical quantile of past portfolio returns, all days equal | reacts slowly to calm or stormy markets |
| Gaussian | $z\,\sigma$ with the full-sample volatility | ignores fat tails |
| EWMA | normal with a *current* volatility: $\sigma_t^2=\lambda\sigma_{t-1}^2+(1-\lambda)r_{t-1}^2$, $\lambda=0.94$ (RiskMetrics, daily data) | still normal |
| GARCH(1,1) | $h_{t+1}=\omega+\alpha r_t^2+\beta h_t$, fitted by Gaussian quasi-maximum likelihood with variance targeting $\omega=\bar h(1-\alpha-\beta)$ | one parameter set for the whole sample |
| Student-$t$ | like normal but with fat tails: scale so the standard deviation is $\sigma$, $\text{VaR}=\sigma\sqrt{(\nu-2)/\nu}\;t_\nu^{-1}(\text{level})$, needs $\nu>2$ | one degrees-of-freedom value for all assets |
| Filtered historical simulation (FHS) | divide each past return by that day's volatility, $z_t=r_t/\sigma_t$; keep the shape of the tails; rescale with tomorrow's volatility: $\text{VaR}=-\sigma_{T+1}\,q_{1-\text{level}}(z)$ | uses the past shape of the tails |
| Monte Carlo | simulate many days of all assets jointly with a covariance matrix (Gaussian or multivariate $t$) and read the portfolio loss distribution | depends on the assumed distribution |

**Expected Shortfall** of every model is the mean loss beyond the VaR. The reference model of the limits is FHS-EWMA.

### C.2 Backtesting the VaR (stage 10, `var_backtest.py`)

A VaR is a claim: "the loss exceeds VaR with probability $p=1-\text{level}$". With forecasts made using only the previous day's information, count the days $x$ on which the loss exceeded it, out of $T$ days.

- **Kupiec proportion-of-failures test:** $LR_{pof}=-2\ln\!\big[(1-p)^{T-x}p^{x}\big]+2\ln\!\big[(1-\tfrac xT)^{T-x}(\tfrac xT)^{x}\big]\sim\chi^2_1$. Too many exceptions: risk understated; too few: too cautious.
- **Christoffersen independence test:** a first-order Markov model of the exception series; checks that exceptions do not come in clusters (a model slow to react). Together with Kupiec it gives the **conditional coverage** test, $\chi^2_2$.
- **Basel traffic light:** from the binomial law, green while $P(X\le x)<95\%$, yellow below 99.99%, red above.
- **ES checks:** ratio realised loss / forecast ES on exception days (about 1 is right; above 1, tails understated), plus a McNeil–Frey style test.
- **Tick (pinball) loss:** one number per model, to rank models that all pass the tests.

Honest limit: at 99% over about 2,500 days only ~25 exceptions are expected, so power is low; "pass" means "not rejected", not "correct".

### C.3 Risk factors and variance attribution (stage 11, `factors.py`)

ETFs are linear instruments, so there are no "Greeks" such as gamma, vega or theta. The equivalent of delta is the sensitivity to a few factors (equity market, rates, credit, inflation, gold, currency; Appendix B). Regress the portfolio return on the factor returns:
$$r_{p,t}=\alpha+\sum_i\beta_if_{i,t}+\varepsilon_t,\qquad \operatorname{Var}(r_p)=\sum_i\beta_i\operatorname{Cov}(f_i,r_p)+\operatorname{Var}(\varepsilon).$$
Each term divided by $\operatorname{Var}(r_p)$ is the **share of risk explained** by that factor (it can be negative: the factor diversifies); the residual is what the factors do not explain. A rolling-beta check re-estimates the betas on moving windows to see whether they are stable. Limits: factors are ETF proxies (collinear), a beta describes small moves, and OLS standard errors ignore autocorrelation and fat tails.

### C.4 Stress tests (stage 12, `stress_tests.py`, `stress.py`)

All linear in the factors: loss $=\sum_i\beta_i\times$ factor move$_i$.

1. **Historical episodes** (windows in `scenarios.yaml`): *direct* (the weighted return of the ETFs that existed in the window, with the covered share of the portfolio stated, never filled with guesses) and *replayed* (realised factor moves times today's betas, since factors have longer history than new ETFs).
2. **Hypothetical scenarios** (`stress_hypothetical.yaml`): factor moves written before looking at results.
3. **Reverse stress test:** the smallest, most plausible combination of factor moves that gives a loss $L$. With the factor covariance $S_h$ over the horizon, minimise $d^\top S_h^{-1}d$ subject to $\beta^\top d=-L$:
$$d^*=-L\,\frac{S_h\beta}{\beta^\top S_h\beta},\qquad \text{distance}=\frac{L}{\sqrt{\beta^\top S_h\beta}} .$$
The distance counts how many standard deviations of the portfolio's factor-driven return the loss is; under normality the probability is $\Phi(-\text{distance})$ (optimistic, because tails are fat). $d^*$ shows which factors would typically drive the loss.

### C.5 Further risk measures (stage 13, `extra_metrics.py`)

- **DaR / CDaR:** drawdown-at-risk (the depth exceeded 5% of the time) and conditional drawdown-at-risk (the average depth in that worst 5%): the drawdown analogues of VaR and ES.
- **Ulcer index:** $\sqrt{\text{mean}(DD_t^2)}$: punishes drawdowns that are deep *and* long.
- **Diversification ratio:** $DR=\sum_iw_i\sigma_i/\sigma_p\ge1$ for long-only portfolios; 1 means no diversification.
- **Effective number of risk bets (entropy version):** $\exp\!\big(-\sum_is_i\ln s_i\big)$: $N$ equal shares give $N$, one asset carrying everything gives 1. (The website uses the inverse-Herfindahl version $1/\sum_is_i^2$, Section 7.3; both measure concentration of risk.)
- **Component ES:** the Euler split of the historical ES among the assets; it adds up exactly to the portfolio ES.
- **Stress correlation:** correlation of each asset with the equity market on the worst days of the market, corrected for the selection effect (Forbes–Rigobon, $\rho^*=\rho/\sqrt{1+\delta(1-\rho^2)}$ with $\delta$ the relative increase of market variance in the tail). It asks: does diversification weaken exactly when it is needed?

### C.6 Data handling (stage 01 and `prm.data`)

- **Sources:** one interface for any price source (today Yahoo Finance through `yfinance`); all return the same table format.
- **Cache:** each symbol is downloaded once; a run is reproducible offline from the saved files.
- **Quality checks (flag, never silently fix):** duplicates, gaps longer than 7 calendar days, the same price for 5 or more days, daily moves above 12%.
- **Bad prints:** single rows that are not real trades (volume 0, open = high = low = close, a price that returns to its old level the next day) are listed by hand per asset in the universe file and repaired with a printed message.
- **Exchange rates:** official NBP table A rates (PLN per unit of currency); the rate used on a price date is the last one published on or before it, never a future one.
- **Hidden dollar exposure** (`usd.py`): regress the ETF's local (EUR) log return on the log change of the value of 1 USD in EUR; the slope $\beta$ and $R^2$ say how much the EUR price moves with the dollar.

### C.7 The monitoring report (stage 14, `monitor.py`, `limits.py`)

Puts the numbers of the earlier stages next to the limits of `limits.yaml` and the profile. Status: GREEN inside the limit by more than the amber margin, AMBER inside but closer than the margin, RED outside; the overall status is the worst. The drawdown is compared with three levels (alert, review, stop contributing). A RED the owner knowingly accepts is shown with its text, not hidden. A limit never triggers an automatic trade: AMBER asks for a look, RED for a formal review of the IPS.

---

## Appendix D. The decision log in one table

The IPS (`docs/IPS.md`) numbers every decision. This table lists them with a shortened value and the status; open the IPS for the full reasoning. Status: `[DECIDED]` confirmed by the owner, `[PROPOSED]` awaiting confirmation, `[CALIBRATE]` an assumption to check, `[SUPERSEDED]` / `[WITHDRAWN]` replaced or dropped. The early decisions (1–7) describe the owner's personal case (a Polish investor measuring in PLN); the web service generalises it (decisions 50–60: mathematics on the page, portfolio check, reference currency, EUR numbers, access tokens, live real data, backtest section, currency and FX-hedge questions).

| # | Topic | Value (shortened) | Status |
|---|---|---|---|
| 1 | Purpose | long-term investing, no liability to fund | `[DECIDED]` |
| 2 | Horizon | 10 years | `[DECIDED]` |
| 3 | Contributions | monthly, 500-800 EUR-equivalent, paid in PLN | `[DECIDED]` |
| 4 | Tax residence / base currency | Poland / PLN | `[DECIDED]` |
| 5 | Instruments | multi-asset UCITS ETFs | `[DECIDED]` |
| 6 | Behavioural limit | would NOT keep contributing at -25% drawdown | `[DECIDED]` |
| 7 | Rebalancing style | prefers buying (contributions) over selling | `[DECIDED]` |
| 8 | Share class | accumulating (Belka tax deferred to sale) | `[PROPOSED]` |
| 9 | Max number of ETFs | 6 risk ETFs + 1 cash-like ETF for vol scaling | `[PROPOSED]` |
| 10 | Vol target (owner profile) | 8-10% annual, measured in PLN (was 6-8%; raised by decision 24) | `[CALIBRATE]` |
| 11 | IPS maintenance | updated step by step as code results are observed | `[DECIDED]` |
| 12 | Allocation methods | tiered plan in section 5 | `[PROPOSED]` |
| 13 | Drawdown at which the owner feels discomfort / stops contributing | below -25% | OPEN (to be refined) |
| 14 | Equity blocks | developed and emerging as separate ETFs | `[DECIDED]` |
| 15 | Research universe (8-12 ETFs) vs implementable universe (max 6 + 1) | see section 3 | `[PROPOSED]` |
| 16 | Bond block | global bonds | `[DECIDED]` |
| 17 | FX risk | explicit, structured component of the portfolio | `[DECIDED]` |
| 18 | Hedging policy and FX risk limit | see section 3.1 | `[PROPOSED]` / `[CALIBRATE]` |
| 19 | Project layout | numbered pipeline stages 01-07 (see README), logic in `src/prm`, thin runners in `pipeline/` | `[DECIDED]` |
| 20 | Selection workflow | stage 01 downloads all candidates; a separate stage picks the best per category by criteria; optimisation then chooses among the selected | `[DECIDED]` |
| 21 | Candidate categories | those of the reference project plus ours (about 20 categories, see `universe_candidates.yaml`) | `[DECIDED]` |
| 22 | Selection rules | criteria-only ranking inside each category (stage 02; see section 9, 2026-11-01); performance never used | `[DECIDED]` |
| 23 | Safe part of the portfolio | ETFs in EUR only; no PLN assets (Polish bonds, PLN money funds) for now. EUR/PLN risk is accepted and measured, not removed | `[DECIDED]` |
| 24 | How risk is measured | in PLN, with EUR ETFs only; because EUR/PLN alone has 5-6% volatility, the owner target is raised from 7% to 9% (range 8-10%); the other profiles … | `[DECIDED]` (owner chose option B, 2026-11-01) |
| 25 | Allocation universe (stage 05) | SUPERSEDED by 26: the 6 ETFs are no longer listed by hand | `[SUPERSEDED]` |
| 26 | Who chooses the ETFs | the code, by mathematical rules in `src/prm/allocation/choose.py`, never by performance. (1) eligible = `core` in the universe file, winner of its … | `[DECIDED]` (owner asked 2026-11-04: concentrated portfolio, |
| 27 | Proxies for short histories | WITHDRAWN by the owner on 2026-11-04: no proxies, only real data. Consequence: the common window starts 2021-07-19 and does NOT contain the COVID … | `[WITHDRAWN]` |
| 28 | Risk budgets by class | equity 50% / bond 35% / real (gold) 15% of the portfolio RISK (not of the capital). Split equally among the ETFs of a class. Owner approved the … | `[DECIDED]` (risk-share reading `[PROPOSED]`) |
| 29 | Benchmark 60/40 | fixed in `config/portfolio.yaml`: 60% allworld_vanguard + 40% eur_govt_bond, independent of the ETF choice, so the comparison does not move when … | `[DECIDED]` (owner 2026-11-04) |
| 30 | Second equity ETF: limited risk budget | the equity budget (50% of risk) is split 80% to the first ETF (global) and 20% to the second (emerging markets), i.e. 10% of total risk. Reason: … | `[DECIDED]` (owner 2026-11-04; the 20% value is `[CALIBRATE] |
| 31 | Bonds: at most 2 ETFs, core 70% / second 30% | the core bond ETF (most representative, in practice broad euro government bonds) keeps 70% of the bond risk budget, the second (the most different … | `[DECIDED]` (owner chose option A, 2026-11-04) |
| 32 | Backtest design (stage 06) | walk-forward at every month-end: choice of ETFs, covariance and weights redone with data up to that day; an ETF or class enters only after 504 … | `[PROPOSED]` (parameters `[CALIBRATE]`) |
| 33 | Bootstrap of the backtest (stage 07) | stationary block bootstrap of the daily time-weighted returns (after costs) that the walk-forward produced, same dates for every strategy … | `[DECIDED]` (owner 2026-11-04, design 2026-11-05) |
| 34 | Stability rule and long benchmark | (a) an ETF already held keeps its place unless a challenger is better by more than 0.10 in correlation units; inside a group of the same exposure … | `[DECIDED]` (owner approved 2026-11-05) |
| 35 | Core ETF of a class: broadest scope first | the first ETF of a class (core holding, keeps the larger risk budget) is the one with the broadest `scope` (broad = world / developed / … | `[DECIDED]` (flaw fix, 2026-11-05) |
| 36 | Equity risk budget by an ex-ante rule | after the bootstrap (risk_budget realised volatility 7.9%, below the 8-10% target; no leverage) the owner agreed to replace the fixed 50/35/15 by … | `[DECIDED]` (owner 2026-11-05); value `[DECIDED]` 60% equity |
| 37 | Drawdown thresholds of the owner profile | from the second bootstrap grid (risk_budget, equity risk budget 0.60): alert -15% (probability that a 10-year path reaches it 57%: still frequent, … | `[DECIDED]` (owner 2026-11-08) |
| 38 | EUR/PLN hedge study (model first) | stage 08 rebuilds the PLN returns of each ETF with a hedge ratio per class (scenarios none / bonds 100% / bonds 100% + equity 50% / all 100%) and … | `[DECIDED]` (owner 2026-11-08); first run logged below. If a |
| 39 | Technical market-risk module | planned, to be built step by step with tests: (a) VaR/ES by historical, parametric, filtered historical simulation (GARCH/EWMA) and Monte Carlo … | `[DECIDED]` (owner 2026-11-08); steps 1-4 built (`var_models |
| 40 | Reference VaR/ES model | `fhs_ewma` (filtered historical simulation, EWMA volatility, lambda 0.94, window 500) as reference model of the risk reports; `fhs_garch` as … | `[DECIDED]` (owner 2026-11-08) |
| 41 | Documentation standard | every stage built or changed updates `docs/METHODOLOGY.md` with the formulas the code implements, the assumptions and the limits (owner wish … | `[DECIDED]` (owner 2026-11-08) |
| 42 | Limit framework and monitoring report | `config/limits.yaml` + profile thresholds; status GREEN / AMBER / RED (RED = formal review of the IPS, AMBER = look, never an automatic trade). … | `[DECIDED]` the framework; the four limits first marked prop |
| 43 | Pre-declared robustness variants | stage 15 re-runs the walk-forward with ONE change at a time: cost 5 and 25 bps (base 10), switch margin 0.05 and 0.15 (base 0.10), equity … | `[DECIDED]` (owner 2026-11-08, approved the plan); stage 15  |
| 44 | `europe_rafi` excluded | the only UCITS ETF found for the Europe RAFI idea (Invesco, IE00B23D8X81, justETF 2026-11-08) is distributing (quarterly), TER 0.39%, size EUR 33 … | `[DECIDED]` as a consequence of decision 5 and the accumulat |
| 45 | FX variance share above the 30% limit: accepted | the real share is about 33% (stages 05, 11, 14). The owner accepts the breach (2026-11-08): the hedge is not practical for a retail investor … | `[DECIDED]` (owner 2026-11-08) |
| 46 | Declared repair of bad prints | raw rows inspected 2026-11-12: on 2025-10-24 (IQQ0, XMME) and 2017-06-05 (IQQ0, IS3R, IS3Q, IS3S) the row has volume 0, open = high = low = close, … | `[DECIDED]` (owner approved the check 2026-11-12) |
| 47 | Web version: adaptive bilingual questionnaire and service layer | the site (educational, invitation only, results only, never market data) reuses the engine unchanged. Questions depend on the experience level: … | `[PROPOSED]` (design confirmed in conversation 2026-12-06; n |
| 48 | Site v2: three modules and an explanation on every definition | the landing shows three modules: Portfolio allocation (open), Instrument risk metrics and Equity research (both 'coming soon', owner decision … | `[PROPOSED]` |
| 49 | Longer questionnaire, a limit set by the user, a final explanation at three levels | five new questions (past experience of losses, income stability, cash cushion, goal, currency swings) with a visible 'why we ask' under each … | `[PROPOSED]` |
| 50 | Mathematics step by step and a reason for every limit that is outside | optional view (`options.theory`, button in the result) with 12 teaching steps: words, plain-text formulas and a check with the numbers of the … | `[PROPOSED]` |
| 51 | Check of an existing portfolio and comparison of the methods | the user may enter ETFs of the universe with amounts in PLN (plus optional new money; nothing stored, ETFs outside the universe unsupported, said … | `[PROPOSED]` |
| 52 | Reference currency question, FX limit scaled to volatility, limits explained, user chooses the method, realistic demo data | a new question for all levels asks in which currency the money is spent or measured (PLN or EUR). With EUR the risk numbers use the local (EUR) … | `[PROPOSED]` |
| 53 | USD as reference currency; real-data request by email, 24-hour token | a third option of the currency question: USD. Returns for a dollar investor: r_usd = (1 + r_pln) / (1 + r_USDPLN) − 1, with r_USDPLN the daily … | `[PROPOSED]` |
| 54 | All numbers in EUR: currency and FX-tolerance questions removed | the questionnaire no longer asks the reference currency (decision 52) nor the FX tolerance: every result is computed in EUR, the currency of the … | `[DECIDED]` the removal (owner request 2026-12-08); `[OPEN]` |
| 55 | Real-data request inside the site, signed 24-hour tokens | replaces the `mailto:` link of decision 53, which fails when the visitor has no mail program. A popup collects email + justification; the server … | `[DECIDED]` owner request 2026-12-08; legal check `[OPEN]` |
| 56 | The server downloads the real data for token holders | with `PRM_REAL_LIVE=1`, a valid token makes the server run stages 01, 02, 03 and 16 itself (`prm.service.live.LiveReal`), keep the result in … | `[DECIDED]` owner request 2026-12-08 |
| 57 | EUR profile anchors and per-profile equity risk budget | `config/profiles_eur.yaml` holds the anchors of the web service in EUR: target volatility prudent 5%, balanced 7.5%, dynamic 10% (were 6.5 / 9 / … | `[PROPOSED]` owner to confirm |
| 58 | Equity risk budget solved per profile (decision 36 applied per request) | before the final allocation the service finds the SMALLEST equity risk budget (bond : real keep 35 : 15) whose final volatility reaches the … | `[DECIDED]` owner request 2026-12-08 for the fix; numbers `[ |
| 59 | Backtest section, short first answer, real formulas | The result page opens with a SHORT answer (one sentence, four key numbers, split by class, money vs risk per ETF); everything else is in … | `[DECIDED]` owner request 2026-12-10 |
| 60 | Currency answer and optional currency-risk removal on the site | Two OPTIONAL questions (all levels): `base_currency` (EUR default, PLN, USD) and `fx_hedge` (keep / remove; shown only when the currency is not … | `[PROPOSED]` owner request 2026-12-12; cost and ratios to be |

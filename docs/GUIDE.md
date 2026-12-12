# Portfolio Risk Manager — Complete Guide (with the mathematics)

*Version 0.53. Educational and methodological project, not investment advice. On the public site all prices are synthetic (demo) and the site says so on every page. Every number is computed on past data and is not a forecast.*

**How to read this guide.** Sections 1–3 explain what the system does and how data flow through it. Sections 4–12 give the mathematics of every step: definitions, derivations, and the exact choices made in the code. Section 13 explains the backtest and its statistical limits. Section 14 explains the discipline behind the numbers (frozen parameters, in-sample versus out-of-sample) and the research stages. Sections 15–17 cover architecture, security and operation. Section 18 is a tour of the website, and Section 19 explains how to present the project to a portfolio-allocation manager (one-minute pitch, the equations to know, likely questions and honest answers). Each step names the module that implements it, so the text can be checked against the code. Notation: vectors are columns, $\top$ is transpose, $\mathbf 1$ is a vector of ones, $\operatorname{diag}(\Sigma)$ is the vector of diagonal entries.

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

### 6.1 Sample covariance and why it is not enough

With $T$ daily observations $x_t\in\mathbb R^p$,
$$S=\frac1{T-1}\sum_{t=1}^T (x_t-\bar x)(x_t-\bar x)^\top .$$
$S$ is unbiased but noisy: its eigenvalues are spread too far apart (the largest too large, the smallest too small), and the inverse $S^{-1}$ amplifies this. With $p/T$ not small the error is large; even with few ETFs it matters for methods that invert $\Sigma$.

### 6.2 Ledoit–Wolf shrinkage

Shrink towards a well-conditioned target, here the scaled identity $\mu I$ with $\mu=\operatorname{tr}(S)/p$ (the average variance):
$$\hat\Sigma=(1-\delta)\,S+\delta\,\mu I,\qquad \delta\in[0,1].$$
Ledoit and Wolf choose $\delta$ to minimise the expected Frobenius loss $\mathbb E\,\|\hat\Sigma-\Sigma\|_F^2$. Writing $\|A\|_F^2=\operatorname{tr}(A^\top A)$, their consistent estimator is
$$d^2=\|S-\mu I\|_F^2,\qquad b^2=\frac1{T^2}\sum_{t=1}^T\big\|x_tx_t^\top-S\big\|_F^2,\qquad \delta=\frac{\min(b^2,d^2)}{d^2}$$
(data are centred). Interpretation: $d^2$ is how far $S$ is from the target (dispersion of eigenvalues), $b^2$ estimates the *noise variance* of $S$. The more noise relative to dispersion, the larger $\delta$. The resulting $\hat\Sigma$ is positive definite (every eigenvalue is at least $\delta\mu>0$).

An EWMA estimator (weights $\propto\lambda^{k}$) is also available for expert use; the site default is Ledoit–Wolf.

---

## 7. Portfolio risk and its decomposition

### 7.1 Volatility

$$\sigma_p^2=w^\top\Sigma w=\sum_i\sum_j w_iw_j\Sigma_{ij},\qquad \Sigma_{ij}=\rho_{ij}\sigma_i\sigma_j .$$
Annual volatility is the daily value times $\sqrt{252}$ (valid if daily returns are uncorrelated through time, an approximation). For two assets,
$$\sigma_p^2=w_1^2\sigma_1^2+w_2^2\sigma_2^2+2w_1w_2\rho\sigma_1\sigma_2\ \le\ (w_1\sigma_1+w_2\sigma_2)^2,$$
with equality only if $\rho=1$: this inequality *is* diversification.

### 7.2 Euler decomposition (contributions to risk)

$\sigma_p(w)=\sqrt{w^\top\Sigma w}$ is **homogeneous of degree 1**: $\sigma_p(\lambda w)=\lambda\sigma_p(w)$. Euler's theorem for homogeneous functions then gives
$$\sigma_p=\sum_i w_i\frac{\partial\sigma_p}{\partial w_i},\qquad \frac{\partial\sigma_p}{\partial w_i}=\frac{(\Sigma w)_i}{\sigma_p}.$$
So the **risk contribution** and **risk share** of asset $i$ are
$$RC_i=\frac{w_i(\Sigma w)_i}{\sigma_p},\qquad \sum_iRC_i=\sigma_p,\qquad s_i=\frac{RC_i}{\sigma_p}=\frac{w_i(\Sigma w)_i}{w^\top\Sigma w},\qquad\sum_i s_i=1 .$$
The site's first screen plots $w_i$ (money) against $s_i$ (risk): they differ whenever assets differ in volatility or correlation. Example: weights $(1/3,2/3)$, volatilities $(10\%,5\%)$, $\rho=0$: $RC\propto w_i^2\sigma_i^2=(1/9)(0.01)=(4/9)(0.0025)=0.001111$ for both, so both assets carry 50% of the risk with one third and two thirds of the money.

### 7.3 Effective number of risk bets

$N_{\text{eff}}=1/\sum_i s_i^2$ (inverse Herfindahl of risk shares) is reported in the comparison: it is the number of equally risky positions that would give the same concentration.

---

## 8. The six allocation methods

All return long-only weights summing to 1 on the *risky* ETFs, before volatility targeting.

### 8.1 Equal weight
$w_i=1/n$. No estimation, hence no estimation error; risk is dominated by the most volatile assets.

### 8.2 Inverse volatility
$$w_i=\frac{1/\sigma_i}{\sum_j1/\sigma_j}.$$
It equalises $w_i\sigma_i$. It equals risk parity only when all pairwise correlations are the same constant $\rho$: then $(\Sigma w)_i=\sigma_i\big[(1-\rho)w_i\sigma_i+\rho\sum_jw_j\sigma_j\big]$, and with $w_i\sigma_i=c$ for all $i$ we get $w_i(\Sigma w)_i=\sigma_iw_i\big[(1-\rho)c+\rho nc\big]=c^2\,[(1-\rho)+\rho n]$, equal for all $i$.

### 8.3 Risk budgeting (default) and risk parity

Choose target risk shares $b_i>0$, $\sum_ib_i=1$. We want $s_i=b_i$, i.e. $w_i(\Sigma w)_i=b_i\,w^\top\Sigma w$. Spinu (2013) shows this is the first-order condition of a convex problem:
$$\min_{w>0}\ f(w)=\tfrac12\,w^\top\Sigma w-\sum_ib_i\ln w_i .$$

**Derivation.** $\nabla f=\Sigma w-b/w$ (division element-wise). Setting $\nabla f=0$:
$$\Sigma w=\frac bw\ \Longleftrightarrow\ w_i(\Sigma w)_i=b_i\ \ \forall i.$$
Multiplying by $w_i$ and summing gives $w^\top\Sigma w=\sum_ib_i=1$, so the solution has variance 1 and $s_i=b_i/1=b_i$ exactly. Rescaling $w\leftarrow w/\sum_jw_j$ keeps all risk shares (they are scale invariant) and gives weights summing to 1.

**Convexity and uniqueness.** The Hessian is $\nabla^2f=\Sigma+\operatorname{diag}(b_i/w_i^2)$; $\Sigma\succeq0$ and the diagonal is strictly positive, so $\nabla^2f\succ0$ on $w>0$. A strictly convex function has at most one stationary point; since $f\to+\infty$ as any $w_i\to0^+$ (the $-\ln$ term) and as $\|w\|\to\infty$ (the quadratic), a minimiser exists. Hence **the solution exists, is unique, and is long-only automatically.** The code uses L-BFGS-B with the analytic gradient.

**Risk parity** is the case $b_i=1/n$ (equal risk contribution).

**Class budgets.** Budgets are set per *class* ($B_{\text{equity}},B_{\text{bond}},B_{\text{real}}$) and split inside the class: with $m$ ETFs in a class, the first (most representative) takes $(1-s)B_{\text{class}}$ and each other takes $sB_{\text{class}}/(m-1)$ (`secondary_share` $s$: 0.2 equity, 0.3 bond). A class with no eligible ETF is dropped and the remaining budgets are rescaled to sum to 1.

### 8.4 Minimum variance
$$\min_w\ w^\top\Sigma w\quad\text{s.t.}\ \mathbf 1^\top w=1,\ \ 0\le w_i\le c .$$
Without inequality constraints the Lagrangian $\mathcal L=w^\top\Sigma w-\lambda(\mathbf 1^\top w-1)$ gives $2\Sigma w=\lambda\mathbf 1$, so
$$w=\frac{\Sigma^{-1}\mathbf 1}{\mathbf 1^\top\Sigma^{-1}\mathbf 1}.$$
With the constraints it is solved numerically (SLSQP). It inverts $\Sigma$: a relative error $\varepsilon$ in $\Sigma$ becomes an error of order $\kappa(\Sigma)\varepsilon$ in $w$, where $\kappa$ is the condition number. This is why minimum-variance weights are unstable and tend to sit at the caps on the calmest assets.

### 8.5 Hierarchical Risk Parity (López de Prado 2016)

1. Distance $d_{ij}=\sqrt{\tfrac12(1-\rho_{ij})}$ (a proper metric).
2. Single-linkage clustering and quasi-diagonalisation (reordering assets so that similar ones are adjacent).
3. Recursive bisection: for a cluster split into halves $L,R$, compute inverse-variance weights *inside* each half, $\tilde w_L\propto 1/\operatorname{diag}(\Sigma_{LL})$, the half's variance $V_L=\tilde w_L^\top\Sigma_{LL}\tilde w_L$, and
$$\alpha=1-\frac{V_L}{V_L+V_R},\qquad w_L\leftarrow\alpha\,w_L,\quad w_R\leftarrow(1-\alpha)\,w_R .$$
The calmer half receives more. No matrix inversion is required, so HRP is more stable than minimum variance; it does not control the risk of each *class*.

### 8.6 Why the methods are compared only against noise

The comparison table reports each method's volatility, historical VaR/ES, drawdown, risk concentration, turnover against the chosen one, and a **noise band** (Section 13.5). The method is never chosen from this table (Section 13.6).

---

## 9. Reaching the target volatility

### 9.1 Equity risk budget solved per profile (decision 58)

The planned budget is $B_{\text{equity}}=0.60$ with bond:real kept in proportion $0.28:0.12$. For a profile with target $\sigma^*$ the service looks for the **smallest** equity budget $b_{\text{eq}}\in[0.60,\,0.999]$ whose final portfolio volatility $\sigma_p(b_{\text{eq}})$ reaches $\sigma^*$, with
$$b_{\text{bond}}=0.7(1-b_{\text{eq}}),\qquad b_{\text{real}}=0.3(1-b_{\text{eq}}).$$
If $\sigma_p(0.60)\ge\sigma^*$ it stays at 0.60. Otherwise it uses **bisection**: the function $b_{\text{eq}}\mapsto\sigma_p$ is increasing in practice (more risk assigned to the most volatile class, within caps), so the interval $[lo,hi]$ is halved until the volatility matches. The status is `planned`, `solved` or `unreachable`; an unreachable target is reported and never forced (no leverage). Only covariances are used, never returns: this step cannot be tuned on performance.

### 9.2 Mixing with the cash-like ETF

Let $w_r$ be the risky weights (summing to 1) and $e_c$ the unit vector of the cash-like ETF. For $k\in[0,1]$:
$$w(k)=k\,w_r+(1-k)\,e_c,\qquad \sigma^2(k)=k^2\sigma_r^2+2k(1-k)\,c_{rc}+(1-k)^2\sigma_c^2,$$
with $\sigma_r^2=w_r^\top\Sigma w_r$, $c_{rc}=w_r^\top\Sigma e_c$, $\sigma_c^2=\Sigma_{cc}$. The condition $\sigma(k)=\sigma^*$ is a quadratic in $k$. The code takes
$$k^\star=\max\{k\in[0,1]:\sigma(k)\le\sigma^*\}$$
on a grid of 1001 values with the exact covariance. If $\sigma(1)<\sigma^*$ then the target is **not reachable without leverage** (status `below_target`).

### 9.3 Caps

Caps (ETF cap, equity cap) are applied afterwards; excess weight goes to the cash-like ETF, so risk can only decrease. If volatility then falls short of the target, the status says so.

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

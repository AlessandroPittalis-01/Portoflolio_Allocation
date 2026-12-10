# Portfolio Risk Manager — Complete Guide (with the mathematics)

*Version 0.50. Educational and methodological project, not investment advice. On the public site all prices are synthetic (demo) and the site says so on every page. Every number is computed on past data and is not a forecast.*

**How to read this guide.** Sections 1–3 explain what the system does and how data flow through it. Sections 4–12 give the mathematics of every step: definitions, derivations, and the exact choices made in the code. Section 13 explains the backtest and its statistical limits. Sections 14–16 cover architecture, security and operation. Each step names the module that implements it, so the text can be checked against the code. Notation: vectors are columns, $\top$ is transpose, $\mathbf 1$ is a vector of ones, $\operatorname{diag}(\Sigma)$ is the vector of diagonal entries.

---

## 1. What the system is

A **risk-first allocator** of UCITS ETFs (exchange-traded funds that follow European rules and can be bought by EU investors). It answers four questions:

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

**Real data.** Unlocked by a 24-hour signed token (Section 15); the server downloads prices, cleans them (declared repair of bad prints in `prm.data.cleaning`) and uses them only to compute.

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

## 5. Choosing the ETFs

For each asset class (equity, bond, real assets such as gold, and one cash-like ETF) the code chooses very few funds (`prm.allocation.choose`):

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

## 14. Architecture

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

## 15. Security and real-data access

- **No database.** An access token is `prm1.<base64 e-mail>.<expiry>.<HMAC-SHA256 tag>`: the tag is computed with a secret held in Secret Manager, so a token cannot be forged without the secret, and it expires after 24 hours (it cannot be revoked earlier; rotate the secret to invalidate all).
- **Request flow.** A visitor types e-mail and justification (≥ 20 characters) → server e-mails the owner a signed link → the link opens a page with a button (so mail scanners cannot approve by fetching a URL) → approval e-mails the token. The justification text is never stored or logged. Limits: 5 requests per hour per visitor, 40 per hour for the site.
- **Real data** are built on the server only when a valid token is presented, used only for computation, and rebuilt after 24 hours.
- **HTTP hardening:** CSP `default-src 'self'` (no external scripts, no inline styles), `nosniff`, `no-referrer`, frame denial, body size limits, per-IP rate limits.
- **Secrets** (SMTP app password, token secret) live in Secret Manager. **Never paste a password in a chat or commit it.** If one was exposed, revoke and recreate it.

---

## 16. Running and deploying

```bash
pip install -e .[dev]
PYTHONPATH=src:tests pytest -q          # all tests
node --test tests/js/logic.test.mjs     # page logic
python -m prm.service.serve             # local site with demo data
```

Deployment on Google Cloud Run (region `europe-central2`) is a source build with the `Dockerfile`; the exact commands are in `docs/DEPLOY_CLOUD_RUN_it.md`. Cloud Shell: `https://shell.cloud.google.com/?project=portfolio-risk-demo`.

---

## 17. Glossary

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
| Look-ahead | accidentally using future information |
| Data snooping | trying many things on the same data and trusting the best |
| Survivorship | seeing only the funds that still exist |
| Turnover | share of the portfolio sold (changes hands) |
| 60/40 | benchmark: 60% equity, 40% bonds |

**References.** Ledoit & Wolf (2004), *A well-conditioned estimator for large-dimensional covariance matrices*. Spinu (2013), *An algorithm for computing risk parity weights*. Maillard, Roncalli & Teïletche (2010), *The properties of equally weighted risk contribution portfolios*. López de Prado (2016), *Building diversification portfolios that outperform out of sample* (HRP). Michaud (1989), *The Markowitz optimization enigma*. Kupiec (1995); Christoffersen (1998) on VaR backtests.

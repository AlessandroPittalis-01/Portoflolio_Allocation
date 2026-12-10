# Portfolio Risk Manager — la guida completa

*Versione 0.50 · scritta in italiano semplice: ogni termine tecnico viene spiegato la prima volta che compare.*

> **Importante.** Questo è un progetto **didattico e metodologico**, non una consulenza finanziaria. I numeri vengono da dati passati e non sono previsioni. Sul sito pubblico i dati sono **inventati** (demo), e il sito lo dice sempre.

---

## 1. A cosa serve, in una pagina

Il progetto costruisce un **portafoglio di ETF** (un ETF è un fondo che si compra e vende in Borsa come un'azione e che copia un indice; "UCITS" vuol dire che segue le regole europee, quindi è acquistabile da un investitore UE). Lo fa partendo dal **rischio**, non dai rendimenti attesi:

- il **rischio** qui è quanto il valore del portafoglio oscilla (volatilità) e quanto può scendere nel peggiore dei casi passati (drawdown);
- i **rendimenti futuri** non si possono prevedere in modo affidabile, quindi non guidano le scelte;
- il risultato è un portafoglio **lungo-solo** (si compra e basta, niente vendite allo scoperto) e **senza leva** (non si usano soldi presi a prestito).

Il sito risponde a quattro domande:

1. *Che portafoglio mi serve, dato il rischio che accetto?* (domande → profilo → pesi)
2. *Rispetta i limiti di rischio?* (semafori verde / giallo / rosso)
3. *Come si sarebbe comportato in passato, e perché proprio questo?* (backtest)
4. *Il mio portafoglio attuale quanto si discosta, e cosa devo comprare o vendere?* (controllo e ribilanciamento)

---

## 2. Il percorso di una richiesta

```
risposte alle domande
      │  (mapping)
      ▼
PROFILO  ──► volatilità obiettivo, tetto azioni, tetto per ETF, livelli di drawdown
      │
      ▼
SCELTA DEGLI ETF  (idoneità, gruppi di ETF simili, uno per gruppo)
      │
      ▼
STIMA DEL RISCHIO  (rendimenti → covarianza con shrinkage)
      │
      ▼
PESI  (sei metodi; di base il budget di rischio) ──► mix con ETF "monetario" per arrivare alla volatilità obiettivo
      │
      ▼
LIMITI E SEMAFORI  ──► spiegazione  ──► BACKTEST  ──► (opzionale) controllo del tuo portafoglio
```

Ogni passaggio è un modulo Python separato, con test automatici. Il sito non calcola nulla: **disegna** quello che gli manda il server.

---

## 3. I dati

- **Valuta.** Tutti i numeri sono in **euro**. Un ETF quotato in un'altra valuta ha già dentro il cambio; qui lavoriamo con rendimenti in EUR così il cambio non è un'incognita in più.
- **Demo.** Sul sito pubblico i prezzi sono **sintetici**: passeggiate casuali con le caratteristiche di un mercato vero (le oscillazioni si raggruppano, le code sono "grasse", obbligazioni e azioni quasi scorrelate). Servono a far funzionare e a testare tutto, **non** a dire come è andato il mercato.
- **Dati reali.** Si sbloccano con un **token** (una chiave valida 24 ore): chi apre il sito clicca "chiedi accesso", scrive una motivazione, io ricevo una email con un link firmato, lo approvo e arriva il token. Con un token valido il server scarica i dati veri e li usa **solo per calcolare**; non li ripubblica.
- **Limite dei dati gratuiti.** I dati di Yahoo Finance (via `yfinance`) sono comodi ma imperfetti: errori di prezzo, buchi, storie corte. Per questo esistono controlli di qualità e una pulizia dichiarata dei "prezzi sbagliati".

---

## 4. Dalle risposte al profilo

Le domande (6, 7 o 10, secondo il livello: principiante, intermedio, esperto) toccano orizzonte di investimento, reazione a una perdita, bisogno di soldi entro 3 anni, stabilità del reddito, fondo di emergenza, obiettivo.

Ogni risposta dà un **rango**: 0 prudente, 1 bilanciato, 2 dinamico. **Vince il minimo**: basta una risposta prudente per rendere prudente tutto il profilo. Se servono soldi entro 3 anni, il rango è 0.

Ogni profilo ha un pacchetto di numeri (in euro):

| Profilo | Volatilità obiettivo | Tetto azioni | Tetto per singolo ETF | Banda di ribilanciamento | Allerta / revisione drawdown |
|---|---|---|---|---|---|
| prudente | 5% | 30% | 40% | 5 punti | −7% / −12% |
| bilanciato | 7,5% | 60% | 40% | 5 punti | −12% / −20% |
| dinamico | 10% | 85% | 60% | 7 punti | −18% / −30% |

Questi valori sono **proposte** in attesa della conferma del proprietario del progetto.

**Volatilità** = quanto oscilla un investimento in un anno (la deviazione standard dei rendimenti). 10% significa: in un anno "normale" il valore si muove di circa ±10%.

Per l'**esperto**, che dà direttamente un VaR giornaliero o un drawdown massimo accettabile, il sito li converte in volatilità:

$$\sigma_{\text{VaR}} = \frac{\text{VaR}_{1d}\,\sqrt{252}}{z_{\alpha}},\qquad z_{0.99}=2.326,\qquad \sigma_{DD}=\frac{|D|}{1.8}$$

($\sqrt{252}$ trasforma una volatilità giornaliera in annua, perché un anno ha circa 252 giorni di Borsa; $z_{0.99}$ è il valore della curva normale che lascia l'1% di probabilità a sinistra; 1,8 è una **regola empirica**, non stimata.) Se le risposte portano a due valori diversi, **vince il più basso**.

---

## 5. Scelta degli ETF

Per ogni classe (azioni, obbligazioni, beni reali come l'oro, "monetario" = quasi senza rischio) si scelgono pochi ETF, non tutti:

1. **Idoneità**: ETF UCITS, quotato in EUR, storia abbastanza lunga.
2. **Gruppi di ETF simili**: se due ETF si muovono quasi allo stesso modo (correlazione $\rho > 0{,}90$), contano come uno. Si fa un clustering (si raggruppano gli elementi simili) con distanza $1-\rho$ e si tiene il **medoide**, cioè l'ETF più "centrale" del gruppo.
3. **Diversificazione massima**: il secondo ETF di una classe è quello **meno correlato** con i già scelti (criterio *maximin*).
4. **Massimo**: 2 ETF azionari, 2 obbligazionari, 1 di beni reali, più 1 monetario.

*Correlazione* = quanto due ETF si muovono insieme: +1 identici, 0 indipendenti, −1 opposti.

---

## 6. Rendimenti e matrice di covarianza

Il rendimento di un giorno è $r_t = P_t/P_{t-1} - 1$. La **matrice di covarianza** $\Sigma$ è una tabella che contiene, per ogni coppia di ETF, quanto si muovono insieme (sulla diagonale: la varianza del singolo ETF, cioè la volatilità al quadrato).

Calcolarla dai dati grezzi dà una stima **rumorosa** (soprattutto con tanti ETF e poca storia). Si usa quindi lo **shrinkage di Ledoit–Wolf**: si "tira" la stima verso una matrice semplice, in proporzione a quanto la stima è inaffidabile.

$$S = \frac{1}{T-1}\sum_t (x_t-\bar x)(x_t-\bar x)^\top,\qquad \hat\Sigma = (1-\delta)\,S + \delta\,\mu I,\qquad \mu=\frac{\operatorname{tr}(S)}{p}$$

$\delta\in[0,1]$ è l'intensità dello shrinkage (la scelta automatica di Ledoit–Wolf); la matrice risultante è sempre definita positiva, cioè "ben comportata" per i calcoli.

---

## 7. Il rischio del portafoglio e i contributi al rischio

Con pesi $w$ (la quota di soldi in ogni ETF, che sommano a 1) la **volatilità del portafoglio** è

$$\sigma_p=\sqrt{w^\top\Sigma\,w}\qquad\left(\text{annua}=\text{giornaliera}\times\sqrt{252}\right)$$

Due ETF poco correlati **riducono** il rischio rispetto alla media: per due asset

$$\sigma_p^2 = w_1^2\sigma_1^2+w_2^2\sigma_2^2+2w_1w_2\rho\,\sigma_1\sigma_2\;\le\;(w_1\sigma_1+w_2\sigma_2)^2 .$$

Questa è la **diversificazione**.

Quanto rischio porta ogni ETF? Il **contributo al rischio** (scomposizione di Eulero) è

$$RC_i=\frac{w_i\,(\Sigma w)_i}{\sigma_p},\qquad \sum_i RC_i=\sigma_p,\qquad \text{quota di rischio}_i=\frac{RC_i}{\sigma_p}$$

Lo schema "soldi contro rischio" nella prima schermata mostra proprio questo: **il peso in soldi non è il peso in rischio**. Un fondo obbligazionario calmo può avere il 40% dei soldi e il 2% del rischio.

---

## 8. I sei metodi per decidere i pesi

| Metodo | Idea | Punto debole |
|---|---|---|
| **Pesi uguali** | stessi soldi a ogni ETF | ignora il rischio: domina l'ETF più volatile |
| **Volatilità inversa** | più soldi a chi oscilla meno | ignora le correlazioni |
| **Risk parity** | stessa quota di rischio a ogni ETF | dà tanto rischio anche ad asset minori |
| **Budget di rischio** (*predefinito*) | ogni gruppo riceve una quota di rischio decisa in anticipo | il budget è una scelta umana |
| **Minima varianza** | il mix che oscilla meno | si concentra in pochi asset calmi, pesi instabili |
| **HRP** (*Hierarchical Risk Parity*) | raggruppa gli ETF in un albero e divide il rischio dall'alto | dipende dal clustering |

Le formule:

$$\text{pesi uguali: } w_i=\frac1n\qquad\qquad \text{volatilità inversa: } w_i=\frac{1/\sigma_i}{\sum_j 1/\sigma_j}$$

**Budget di rischio** (e risk parity come caso speciale con $b_i=1/n$) si ottiene risolvendo un problema **convesso** (cioè con una sola soluzione, che un computer trova in modo affidabile):

$$\min_{w>0}\ \tfrac12\,w^\top\Sigma w-\sum_i b_i\ln w_i\ \Longrightarrow\ w_i(\Sigma w)_i=b_i$$

cioè la quota di rischio di ogni ETF è esattamente $b_i$. Poi i pesi si riscalano a somma 1. Il logaritmo tiene tutti i pesi positivi (lungo-solo).

**Minima varianza** con un tetto per ETF:

$$\min_w\ w^\top\Sigma w\quad\text{con}\quad \sum_i w_i=1,\ \ 0\le w_i\le \text{tetto}$$

(senza tetto: $w=\dfrac{\Sigma^{-1}\mathbf 1}{\mathbf 1^\top\Sigma^{-1}\mathbf 1}$; invertire $\Sigma$ amplifica gli errori di stima, per questo i pesi sono instabili).

**HRP**: distanza $d_{ij}=\sqrt{\tfrac12(1-\rho_{ij})}$; si ordinano gli asset per somiglianza e si divide il capitale dall'alto verso il basso: dato un gruppo diviso in due metà $L$ e $R$,

$$\alpha=1-\frac{V_L}{V_L+V_R}\ ,\qquad w_L\leftarrow\alpha\,w_L,\quad w_R\leftarrow(1-\alpha)\,w_R .$$

> **Attenzione al confronto.** Provare sei metodi sugli stessi dati e scegliere il migliore è **data snooping** (guardare i dati finché qualcosa sembra funzionare): il primo della classifica è in parte fortuna. Per questo il metodo non si sceglie dalla tabella del backtest.

---

## 9. Il budget di rischio per classe

Prima si decide **quanto rischio** vogliamo da ogni classe, non quanti soldi: azioni 60%, obbligazioni 28%, beni reali 12% *del rischio*. Dentro una classe il primo ETF prende $(1-s)$ del budget e gli altri si dividono $s$ in parti uguali.

Poiché la volatilità obiettivo dipende dal profilo, il sito cerca, **per ogni richiesta**, la **quota di rischio azionario più piccola** che porta la volatilità finale all'obiettivo (se già 60% basta, resta 60%; altrimenti si cresce con il metodo della bisezione fino al 99,9%). Si usano solo le covarianze, mai i rendimenti: così non si può "aggiustare" sui risultati. Se l'obiettivo non è raggiungibile senza leva, il sito lo **dice** e non lo forza.

---

## 10. Arrivare alla volatilità obiettivo (volatility targeting)

Se il mix rischioso ha più volatilità dell'obiettivo, ne si tiene una frazione $k$ e il resto va in un ETF monetario $e_c$ (quasi senza rischio):

$$w(k)=k\,w_{\text{rischiosi}}+(1-k)\,e_c,\qquad k^*=\max\{k\in[0,1]:\ \sigma(k)\le\sigma^*\}$$

Il computer prova una griglia di 1001 valori di $k$. Se anche con $k=1$ la volatilità è sotto l'obiettivo, lo stato è "sotto l'obiettivo" (non si usa leva). Poi si applicano i tetti (per ETF e azioni): l'eccesso va nel monetario, quindi il rischio può solo scendere.

---

## 11. Limiti, semafori e misure di rischio

Ogni portafoglio viene confrontato con sette limiti, ciascuno **verde** (rispettato), **giallo** (vicino al limite) o **rosso** (fuori):

| Limite | Cosa controlla |
|---|---|
| volatilità del portafoglio | entro ±1 punto dall'obiettivo |
| peso azionario | sotto il tetto del profilo |
| peso massimo per ETF | sotto il tetto del profilo |
| scarto rischio/budget per classe | ogni classe porta il rischio previsto (entro 10 punti) |
| VaR a 1 giorno 99% | non peggio di quello implicito dall'obiettivo |
| drawdown massimo | non sotto il livello di revisione |
| quota FX | solo se la valuta non è l'euro |

Le misure:

- **VaR storico 99% a 1 giorno** — la perdita giornaliera superata solo nell'1% dei giorni del passato: $\text{VaR}_{\text{storico}}(99\%)=-q_{1\%}(r_p)$.
- **Expected Shortfall (ES)** — la perdita **media** nei giorni peggiori: $ES(99\%)=-\mathbb E\left[\,r_p\mid r_p\le-\text{VaR}\,\right]$.
- **Drawdown** — la discesa dall'ultimo massimo: $DD_t=\dfrac{V_t}{\max_{s\le t}V_s}-1$; il *massimo drawdown* è il suo minimo.
- **VaR gaussiano** — lo stesso calcolo assumendo una curva normale: $\text{VaR}_{\text{gauss}}=z\,\sigma_p/\sqrt{252}$. **Sottostima le code** (i giorni estremi sono più frequenti di quanto dica la curva normale).

**Perché a volte i limiti sono rossi?** I limiti sono *controlli*, non vincoli dell'ottimizzatore. Con dati demo con una crisi sintetica molto profonda, VaR e drawdown restano rossi: **non li ho allentati per farli diventare verdi** (sarebbe barare). Con i dati reali si rivedranno con calma.

---

## 12. Il controllo del tuo portafoglio

Se inserisci quanto hai in ogni ETF ($x_i$), il sito confronta i tuoi pesi $w_i=x_i/\sum_j x_j$ con quelli obiettivo $t_i$:

$$\Delta_i=(t_i-w_i)\,V,\qquad \text{turnover}=\tfrac12\sum_i|t_i-w_i|$$

($\Delta_i>0$ compra, $<0$ vendi; $V$ è il valore totale, o $V+X$ se aggiungi denaro nuovo $X$.) Il **turnover** è la quota di portafoglio che cambia di mano. Si ribilancia solo se un peso si sposta oltre la **banda** del profilo. Con denaro nuovo c'è la modalità **solo acquisti**: si compra solo ciò che manca, in proporzione, senza vendere (e senza tasse).

---

## 13. Il backtest

Il **backtest** rigioca il passato mese per mese per vedere come si sarebbe comportato il *metodo*. Non è una previsione.

**Walk-forward** (letteralmente "avanti, passo dopo passo"): ogni fine mese si rifa **tutto** (scelta degli ETF, covarianza, pesi) usando **solo i dati disponibili quel giorno**; poi si tiene il portafoglio un mese. Si ribilancia solo se serve (banda del profilo) e si pagano **10 punti base** (0,10%) a ogni acquisto o vendita. Le curve sono *time-weighted* (non dipendono da quanto versi ogni mese).

Il sito mostra:

1. **Crescita di 100 investiti** (dopo i costi) del tuo portafoglio, del classico **60/40** (60% azioni mondiali, 40% titoli di Stato: il riferimento più famoso) e dei pesi uguali.
2. **Discesa dall'ultimo massimo**: quanto in profondità sono state le cadute. Per un portafoglio guidato dal rischio è **questo** il grafico che conta, non il rendimento finale.
3. **Come è cambiata la composizione** (quote di azioni, obbligazioni, beni reali, monetario nel tempo).
4. **Perché questo portafoglio**: quattro frasi che spiegano che il portafoglio è scelto dalle regole di rischio (non perché "ha vinto"), quanto la volatilità realizzata si discosta dall'obiettivo, la posizione della discesa rispetto agli altri metodi, e se la differenza di rendimento col 60/40 è più grande del **rumore**.

Il **livello di rumore** di un rendimento medio su $T$ anni con volatilità $\sigma$ è circa

$$\frac{\sigma}{\sqrt{T}}$$

(l'errore standard di una media). Una differenza di rendimento più piccola di questo valore **non si distingue dalla fortuna**: con storie brevi e mercati volatili, quasi sempre i rendimenti non si distinguono; quello che cambia davvero è il **rischio**.

**Limiti onesti del backtest** (sono scritti anche sul sito):

- una sola storia, con un solo insieme di crisi;
- la quota di rischio azionario del profilo è risolta **una volta** su tutti i dati (leggero *look-ahead*: usare informazioni del futuro);
- gli ETF disponibili sono quelli che esistono oggi (*survivorship*: non si vedono quelli chiusi);
- sei metodi sugli stessi dati = *data snooping*;
- niente tasse, spread costante, esecuzione ideale.

---

## 14. Cosa il progetto NON fa (e perché è una scelta)

- Non prevede i rendimenti: nessun "ora conviene comprare".
- Non ottimizza il rendimento atteso (Markowitz): le stime dei rendimenti sono così rumorose che dominano il risultato.
- Non usa leva né vendite allo scoperto.
- Non dà un consiglio personalizzato: ogni numero è **in-sample** (calcolato sul passato usato anche per costruire il portafoglio), quindi tende a sembrare migliore della realtà.

---

## 15. Architettura tecnica (per chi vuole guardare dentro)

| Cartella | Contenuto |
|---|---|
| `src/prm/data`, `pipeline/` | scarico e pulizia dei dati, 16 passi numerati (01…16) |
| `src/prm/allocation` | scelta degli ETF, covarianza, i sei metodi, budget di rischio, target di volatilità |
| `src/prm/risk` | volatilità, contributi, VaR/ES, drawdown, limiti, stress test |
| `src/prm/backtest` | walk-forward, simulazione con costi, bootstrap, robustezza |
| `src/prm/service` | l'API (Starlette + pydantic) e il sito (HTML/JS semplice, EN/IT) |
| `config/*.yaml` | **tutti** i parametri e i testi (domande, profili, limiti, spiegazioni, teoria) |
| `docs/` | IPS (le decisioni), METODOLOGIA, WEB_DESIGN, guide di deploy |
| `tests/` | circa 500 test (numerici, API, browser) |

**API** (contratto versione "1", solo risultati: mai prezzi o rendimenti):

- `GET /v1/health`, `GET /v1/questionnaire`, `GET /v1/info`, `GET /v1/universe`
- `POST /v1/allocate` — l'allocazione completa
- `POST /v1/backtest` — il backtest per la stessa richiesta (≈ 2 secondi)
- `POST /v1/access/request`, `GET|POST /v1/access/approve`, `GET /v1/access/verify` — richiesta, approvazione e verifica del token

**Sicurezza**: nessun database; il token è una firma HMAC con scadenza (24 ore); la motivazione della richiesta non viene salvata né registrata; limiti di richieste per visitatore; politica CSP restrittiva (niente script esterni, niente stili inline); i segreti stanno in Secret Manager, **mai** nel repository o in chat.

**Grafici e formule**: i grafici sono SVG scritti a mano (`static/charts.js`); le formule sono LaTeX disegnato da KaTeX (copia locale, MIT) in formato MathML.

**Deploy**: Google Cloud Run (regione `europe-central2`), build da sorgente con il `Dockerfile`. I comandi esatti sono in `docs/DEPLOY_CLOUD_RUN_it.md`.

---

## 16. Provarlo e controllarlo

```bash
pip install -e .[dev]                 # installa il progetto
PYTHONPATH=src:tests pytest -q        # tutti i test
node --test tests/js/logic.test.mjs   # test del codice JS della pagina
python -m prm.service.serve           # avvia il sito in locale (dati demo)
```

---

## 17. Mini-glossario

| Termine | Significato semplice |
|---|---|
| **ETF** | fondo quotato che replica un indice |
| **UCITS** | regole europee per fondi acquistabili da investitori UE |
| **Volatilità** | quanto oscilla il valore in un anno |
| **Covarianza / correlazione** | quanto due investimenti si muovono insieme |
| **Drawdown** | discesa dall'ultimo massimo |
| **VaR** | perdita giornaliera superata solo nell'1% dei giorni |
| **ES** | perdita media nei giorni peggiori |
| **Shrinkage** | "tirare" una stima rumorosa verso una più semplice e stabile |
| **Risk parity / budget di rischio** | dividere il *rischio*, non i soldi |
| **Lungo-solo, senza leva** | si compra soltanto, niente soldi a prestito |
| **Walk-forward** | rifare tutto ogni mese con i soli dati noti quel giorno |
| **In-sample** | calcolato sugli stessi dati usati per costruire |
| **Look-ahead** | usare, senza volerlo, informazioni del futuro |
| **Data snooping** | provare tante cose sugli stessi dati e fidarsi del migliore |
| **Survivorship** | vedere solo i fondi sopravvissuti |
| **Turnover** | quota di portafoglio venduta (cambia di mano) |
| **60/40** | portafoglio di riferimento: 60% azioni, 40% obbligazioni |

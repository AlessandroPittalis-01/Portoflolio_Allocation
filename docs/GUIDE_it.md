# Portfolio Risk Manager — Guida completa (con la matematica)

*Versione 0.53. Progetto didattico e metodologico, non consulenza finanziaria. Sul sito pubblico tutti i prezzi sono sintetici (demo) e il sito lo dice in ogni pagina. Ogni numero è calcolato su dati passati e non è una previsione.*

**Come leggere questa guida.** Le sezioni 1–3 spiegano cosa fa il sistema e come passano i dati. Le sezioni 4–12 danno la matematica di ogni passo: definizioni, derivazioni e le scelte esatte fatte nel codice. **Le sezioni 6–9 (covarianza, scomposizione del rischio, i sei metodi di allocazione, volatility targeting) sono scritte per una prima lettura: ogni argomento parte dall'idea a parole, poi un esempio con i numeri su un piccolo universo inventato di quattro fondi, e solo dopo le formule.** La sezione 13 spiega il backtest e i suoi limiti statistici. La sezione 14 spiega la disciplina che sta dietro i numeri (parametri congelati, in-sample contro out-of-sample) e le fasi di ricerca. Le sezioni 15–17 riguardano architettura, sicurezza e uso. La sezione 18 è un giro guidato del sito, e la sezione 19 spiega come presentare il progetto a un responsabile di portfolio allocation (presentazione di un minuto, le equazioni da conoscere, domande probabili e risposte oneste). La sezione 20 è il glossario. Le **Appendici** sono un riferimento completo: A mappa del codice (ogni file), B configurazione (ogni parametro), C gli strumenti tecnici di rischio (modelli di VaR, backtest del VaR, fattori, stress test), D il registro delle decisioni. Ogni passo indica il modulo che lo implementa, così il testo si può controllare sul codice. Notazione: i vettori sono colonne, $\top$ è la trasposta, $\mathbf 1$ è un vettore di uni, $\operatorname{diag}(\Sigma)$ è il vettore degli elementi sulla diagonale.

*Nota sulla lingua.* Il codice, i commenti, i nomi dei file e i parametri restano in inglese, così il testo si può confrontare con il codice. Anche i pedici nelle formule (per esempio $b_{\text{eq}}$) restano in inglese per lo stesso motivo.

---

## 1. Cos'è il sistema

Un **allocatore di ETF UCITS guidato dal rischio** (gli ETF sono fondi quotati in Borsa; UCITS significa che seguono le regole europee e possono essere comprati da investitori UE; la sezione 5.1 spiega cosa sono). Risponde a quattro domande:

1. *Quale portafoglio è adatto al rischio che accetto?* (questionario → profilo → pesi)
2. *Rispetta i suoi limiti di rischio?* (semafori: verde / ambra / rosso)
3. *Come si sarebbero comportate in passato le **regole**, e perché proprio questo portafoglio?* (backtest walk-forward)
4. *Quanto è lontano il mio portafoglio attuale e cosa devo scambiare?* (controllo e ribilanciamento)

Principi di progetto, fissati prima di guardare qualsiasi risultato:

- **Solo posizioni lunghe, nessuna leva:** $w_i\ge 0$, $\sum_i w_i=1$.
- **Decide il rischio, non le previsioni.** I rendimenti attesi non vengono stimati (la sezione 12 spiega perché).
- **I parametri sono congelati in file YAML** (`config/`) e si cambiano solo con una motivazione scritta in `docs/IPS.md` (l'Investment Policy Statement e il registro delle decisioni).
- **Onestà sull'in-sample:** tutti i numeri di rischio usano la stessa storia che ha costruito il portafoglio, quindi sono ottimistici per costruzione.

---

## 2. Il percorso di una richiesta

```
risposte ──mapping──► profilo (σ*, tetto azioni, tetto ETF, livelli di drawdown, banda)
                         │
   universo ETF ──► selezione (idoneità, cluster, medoidi, maximin)
                         │
   rendimenti (EUR) ──► covarianza Σ̂ (Ledoit–Wolf)
                         │
        risolvi il budget di rischio azionario b_eq  (bisezione, solo covarianze)
                         │
        pesi w_risky  (risk budgeting / altri 5 metodi)
                         │
        volatility targeting: mix con un ETF di liquidità  → w
                         │
        tetti → limiti (semafori) → spiegazione → backtest → controllo del portafoglio
```

Moduli: `prm.service.mapping`, `prm.allocation.choose`, `prm.allocation.covariance`, `prm.allocation.build`, `prm.allocation.targeting`, `prm.risk.*`, `prm.backtest.*`, `prm.service.{allocate,check,backtest}`.

---

## 3. I dati

**Valuta.** Tutti i numeri sono in EUR. Gli ETF usati sono quotati in EUR, quindi i loro rendimenti *locali* sono i rendimenti dell'investitore: non c'è un termine di cambio (il limite sulla quota di cambio esiste quindi solo per le viste non in EUR, che l'API supporta ancora).

**Rendimenti.** Dai prezzi di chiusura aggiustati $P_{i,t}$ il rendimento semplice giornaliero è
$$r_{i,t}=\frac{P_{i,t}}{P_{i,t-1}}-1 .$$
Per un portafoglio con pesi $w$ *costanti e ribilanciati ogni giorno*, $r_{p,t}=w^\top r_t$. I valori annuali usano $\sqrt{252}$ per le volatilità e 252 giorni di Borsa all'anno.

**Perché rendimenti semplici per il portafoglio:** il rendimento di una somma pesata di attività è la somma pesata dei rendimenti semplici (questo *non* vale per i rendimenti logaritmici). I rendimenti logaritmici si usano solo per scomporre gli effetti di cambio (sezione 10).

**Finestra comune.** La covarianza si stima sui giorni in cui tutti gli ETF scelti hanno dati (`common_window`), richiedendo almeno 500 giorni.

**Dati demo.** Serie sintetiche con volatilità a grappoli GARCH(1,1) e code Student-$t$:
$$r_t=\sqrt{h_t}\,z_t,\qquad h_{t+1}=\omega+\alpha r_t^2+\beta h_t,\qquad z_t\sim t_\nu/\sqrt{\nu/(\nu-2)},$$
con $\alpha=0.08$, $\beta=0.90$, $\nu=5$ e $\omega=\bar h(1-\alpha-\beta)$ in modo che la volatilità incondizionata sia quella voluta. I rendimenti medi sono fissati per ipotesi. Mostrano che lo strumento funziona, **mai** come si sono comportati i mercati.

**Dati reali.** Sbloccati da un token firmato di 24 ore (sezione 16); il server scarica i prezzi, li pulisce (riparazione dichiarata dei prezzi sbagliati in `prm.data.cleaning`) e li usa solo per calcolare.

---

## 4. Dalle risposte al profilo

### 4.1 I ranghi

Ogni risposta corrisponde a un rango $r_j\in\{0,1,2\}$ (0 prudente, 1 equilibrato, 2 dinamico). Il rango del profilo è
$$r=\min_j r_j,$$
e "ha bisogno dei soldi entro 3 anni" contribuisce con $r_j=0$. Il minimo è voluto: una sola risposta prudente basta a rendere prudente il profilo (costi asimmetrici del rimpianto).

### 4.2 I profili di riferimento (EUR)

| Profilo | Volatilità obiettivo $\sigma^*$ | Tetto azioni | Tetto ETF | Banda | Drawdown allerta / revisione |
|---|---|---|---|---|---|
| prudente | 5% | 30% | 40% | 5 pp | −7% / −12% |
| equilibrato | 7,5% | 60% | 40% | 5 pp | −12% / −20% |
| dinamico | 10% | 85% | 60% | 7 pp | −18% / −30% |

Questi valori sono **proposti** e attendono la conferma del proprietario (decisioni IPS 57–58). Una regola pratica dietro di essi: le azioni hanno una volatilità annua di circa il 15% e le obbligazioni circa il 4–5%, quindi la volatilità è $\approx 0{,}15\times$ (peso azionario) per un mix obbligazioni/azioni con bassa correlazione.

### 4.3 I dati di un esperto

Un esperto indica un VaR a 1 giorno al 99% tollerato e/o un drawdown massimo $D<0$. Vengono convertiti in una volatilità:

**Dal VaR.** In un modello normale a media zero $r_{p}\sim\mathcal N(0,\sigma_d^2)$, il VaR a 1 giorno al 99% è $\text{VaR}=z_{0.99}\sigma_d$ con $z_{0.99}=\Phi^{-1}(0.99)=2{,}326$. Annualizzando $\sigma=\sigma_d\sqrt{252}$:
$$\sigma_{\text{VaR}}=\frac{\text{VaR}_{1d}\,\sqrt{252}}{z_{0.99}} .$$

**Dal drawdown.** Una regola pratica (non stimata): drawdown massimo $\approx 1{,}8\,\sigma$, quindi
$$\sigma_{DD}=\frac{|D|}{1.8}.$$
Il fattore 1,8 è un'euristica non adattata a nessun dato; il sito lo dice. L'obiettivo finale è
$$\sigma^*=\max\!\big(\sigma_{\min},\ \min(\sigma_{\text{VaR}},\sigma_{DD},\sigma_{\max},\sigma_{\text{ceil}}(r))\big),\qquad dd_{\text{alert}}=0.6\,D,$$
cioè vince la tolleranza dichiarata più prudente, limitata da un pavimento e da un soffitto. (`vol_floor_eur` = 3% per gli esperti in EUR.)

---

## 5. ETF, classi di investimento e come si scelgono i fondi

### 5.1 Cos'è un ETF

Un **ETF** (exchange-traded fund) è un fondo le cui quote si comprano e si vendono in Borsa come un'azione. Non cerca di battere il mercato: **replica un indice** (per esempio l'MSCI World, un elenco di circa 1.500 grandi aziende dei paesi sviluppati, pesate per dimensione). Comprare una quota significa possedere una piccola fetta dell'intero paniere, quindi un solo acquisto dà diversificazione a basso costo.

Termini usati nel progetto:

| Termine | Significato | Perché conta qui |
|---|---|---|
| **UCITS** | regole europee per i fondi venduti al pubblico: limiti su concentrazione, indebitamento e controparti; liquidità giornaliera | un investitore UE di norma non può comprare ETF domiciliati negli USA; l'universo pratico è quello UCITS |
| **TER** | total expense ratio: il costo annuo prelevato dal fondo (0,20% significa 0,20 euro ogni 100 all'anno) | i costi riducono il rendimento ogni anno con certezza; il massimo accettato è 0,25% |
| **Ad accumulazione / a distribuzione** | un ETF ad accumulazione reinveste i dividendi nel fondo; uno a distribuzione li paga | il progetto usa fondi ad accumulazione, quindi il prezzo include già i dividendi e la serie dei rendimenti è pulita |
| **Fisico / sintetico** | fisico: il fondo possiede i titoli; sintetico: possiede uno swap con una banca che paga il rendimento dell'indice | un fondo sintetico aggiunge **rischio di controparte**; è ammesso solo per l'ETF di liquidità |
| **ETF / ETC** | un ETC è un titolo di debito garantito da una materia prima (oro fisico), non un fondo UCITS | lo strumento per l'oro è un ETC; si scambia come un ETF ma la forma legale è diversa |
| **Tracking difference** | la differenza tra rendimento del fondo e rendimento dell'indice (costi, campionamento) | un costo piccolo e persistente; è il motivo per cui due ETF sullo stesso indice non sono identici |
| **Valuta di quotazione e valuta sottostante** | il prezzo può essere in EUR mentre le attività sono in dollari | vedi sotto |

**La trappola della valuta.** Un ETF "quotato in EUR" può contenere soprattutto attività in dollari: la classe di quote dell'iShares MSCI World usata qui è quotata in EUR su una Borsa europea, ma circa il 70% dell'indice è americano. Il suo prezzo in EUR si muove quindi con il dollaro oltre che con i prezzi delle azioni. L'investitore vede rendimenti in EUR (quindi il modello non ha un termine di cambio in EUR), ma il **rischio dollaro è dentro il fondo**. Una classe **coperta in EUR** lo elimina per la propria valuta, a un costo; gli ETF obbligazionari usati qui sono coperti in EUR proprio per questo (la sezione 10.4 tratta separatamente la valuta di base dell'investitore).

**Come il prezzo resta giusto.** Grandi istituzioni (i partecipanti autorizzati) possono creare o rimborsare quote di ETF in cambio del paniere sottostante. Se l'ETF vale più del suo paniere, creano quote e le vendono; se vale meno, le comprano e le rimborsano. Questo arbitraggio tiene il prezzo di mercato vicino al valore netto d'inventario.

### 5.2 Le quattro classi di investimento e cosa fa ciascuna

Una **classe di investimento** è un gruppo di investimenti mossi dalle stesse forze economiche. Il progetto ne usa quattro, perché ciascuna risponde a una domanda diversa e i fattori principali dei loro rendimenti sono diversi:

| Classe | Strumento tipico qui | Ruolo nel portafoglio | Rischio principale |
|---|---|---|---|
| **Azioni** | azioni dei paesi sviluppati nel mondo; mercati emergenti | il motore della crescita: il premio di lungo periodo per il rischio d'impresa | cali profondi (30–50% nelle crisi), alta volatilità |
| **Obbligazioni** | obbligazioni globali governative/aggregate (coperte in EUR); obbligazioni legate all'inflazione | presta denaro in cambio di interessi; di solito più stabili delle azioni e fonte di stabilità | l'aumento dei tassi abbassa i prezzi; l'inflazione erode le obbligazioni nominali; nel 2022 azioni e obbligazioni sono scese insieme |
| **Beni reali** | oro (ETC fisico) | un fattore diverso (paura, tassi reali, svalutazione delle valute); spesso bassa correlazione con le azioni | nessun reddito; la sua protezione in una crisi *non* è garantita |
| **Liquidità** | un ETF sul tasso overnight in euro (basato su swap) | quasi nessuna volatilità; usato **solo** per ridurre il rischio totale fino all'obiettivo | piccola tracking difference e rischio di controparte dello swap; rendimento vicino al tasso a breve |

Perché *classi* e non semplicemente "i fondi migliori"? Perché la vera decisione dell'investitore è *quanto rischio viene da dove*. Il budget di rischio del progetto è scritto per classe: azioni 60%, obbligazioni 28%, beni reali 12% **del rischio totale** (non dei soldi). Poiché le azioni sono molto più volatili delle obbligazioni, il 60% del rischio viene da molto meno del 60% dei soldi, mentre un fondo obbligazionario tranquillo richiede molti soldi per portare il suo 28% (la sezione 7.2 lo mostra con i numeri). Mescolare le classi funziona perché i loro rendimenti non si muovono in blocco: $\sigma_p^2<(\sum_iw_i\sigma_i)^2$ ogni volta che le correlazioni sono sotto 1 (sezione 7.1).

### 5.3 La lista dei candidati e i criteri di ingresso

Il proprietario ha scritto i criteri **prima** di guardare qualsiasi risultato (`config/universe_candidates.yaml`):

- UCITS preferito; classe ad accumulazione; quotato in EUR;
- TER al massimo 0,25% all'anno; patrimonio del fondo almeno 500 milioni di euro (i fondi piccoli possono chiudere); almeno 5 anni di storia;
- **un ETF per ogni fonte di rischio** (niente due fondi che fanno lo stesso lavoro);
- regola scritta nel file: **scelti per criteri, mai per la performance del backtest.**

La lista implementabile (lista di ricerca: controllare KID, ISIN e quotazione prima di un acquisto reale) ha un candidato per fonte:

| Classe | Candidato (esempio) | Fonte di rischio | TER |
|---|---|---|---|
| Azioni | iShares Core MSCI World UCITS ETF (Acc) | azioni dei paesi sviluppati | 0,20% |
| Azioni | iShares Core MSCI EM IMI UCITS ETF (Acc) | azioni dei mercati emergenti | 0,18% |
| Obbligazioni | iShares Core Global Aggregate Bond UCITS ETF EUR Hedged | obbligazioni globali | 0,10% |
| Obbligazioni | iShares Global Inflation Linked Govt Bond UCITS ETF EUR Hedged | obbligazioni legate all'inflazione | 0,20% |
| Beni reali | iShares Physical Gold ETC | oro | 0,12% |
| Liquidità | Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C | tasso a breve in euro | 0,10% |

Una seconda lista ("solo ricerca") contiene alternative e fondi di confronto (altri indici mondiali, fondi per fattore e per settore, obbligazioni governative e societarie in euro) usati per testare la robustezza e come benchmark 60/40 (azioni di tutto il mondo + obbligazioni governative in euro), **non** per costruire il portafoglio del cliente.

### 5.4 Come il codice sceglie i fondi

Per ogni classe di investimento il codice sceglie pochissimi fondi (`prm.allocation.choose`), con una **regola e senza guardare la performance**:

1. **Idoneità:** flag UCITS, quotazione in EUR, storia minima (`min_history_years`), nessuna esclusione per qualità dei dati.
2. **Cluster di somiglianza.** La distanza tra gli ETF $i,j$ è $d_{ij}=1-\rho_{ij}$, con $\rho$ la correlazione giornaliera sulla sovrapposizione comune (almeno `min_overlap_days`). Il clustering gerarchico a legame medio viene tagliato a $\rho_{\max}=0{,}90$ (distanza 0,10). Due fondi con $\rho>0{,}90$ contano come una sola scelta.
3. **Medoide.** Da ogni cluster si tiene l'elemento che minimizza la somma delle distanze dagli altri.
4. **Primo fondo di una classe** per ampiezza/rappresentatività (prima un fondo globale, poi quelli regionali); **i fondi successivi con la diversificazione maximin:** si sceglie il candidato la cui correlazione *più alta* con gli ETF già scelti è la più bassa:
$$i^\star=\arg\min_{i\notin S}\ \max_{j\in S}\ \rho_{ij}.$$
5. Massimo: 2 azioni, 2 obbligazioni, 1 bene reale, 1 liquidità. Un `switch_margin` (10%) evita di sostituire un fondo già in portafoglio per un miglioramento banale (controllo del turnover nel backtest).

A parità di condizioni si sceglie per identificativo, cosa che nasconde una scelta arbitraria; questo è scritto nella spiegazione.

---

## 6. Stimare il rischio: la matrice di covarianza

Ogni metodo di questa guida ha bisogno di un oggetto: una tabella che dice **quanto si muove ogni fondo e quanto i fondi si muovono insieme**. Questa tabella è la *matrice di covarianza*, scritta $\Sigma$. Questa sezione la costruisce da zero, spiega perché è rumorosa e mostra la correzione usata dal progetto.

**Un piccolo universo inventato usato nelle sezioni 6–9.** Per seguire i calcoli con carta e penna, le sezioni 6–9 riusano un universo di prova di quattro fondi. I numeri sono **inventati** (somigliano ai mercati reali ma non sono dati reali); servono solo a poter controllare ogni risultato del testo.

| Fondo | Volatilità (annua) | World | EM | Bond | Gold |
|---|---|---|---|---|---|
| Azioni mondo | 15% | 1 | 0,8 | 0,1 | 0,05 |
| Azioni emergenti | 18% | 0,8 | 1 | 0,1 | 0,1 |
| Obbligazioni | 5% | 0,1 | 0,1 | 1 | 0,2 |
| Oro | 14% | 0,05 | 0,1 | 0,2 | 1 |

(Le ultime quattro colonne sono le **correlazioni**. Tutti gli esempi sotto sono stati calcolati con il codice del progetto su questo universo di prova.)

### 6.0 I tre mattoni, a parole

La **volatilità** è la dimensione tipica dei movimenti di un fondo. Si prendono i rendimenti giornalieri di un fondo e se ne calcola la deviazione standard: è la *volatilità giornaliera*. Un fondo con volatilità giornaliera $0{,}95\%$ si muove tipicamente di circa l'$1\%$ in su o in giù in un giorno, con giorni più grandi di tanto in tanto.

**Perché si moltiplica per $\sqrt{252}$.** Un anno ha circa 252 giorni di Borsa. Se i movimenti giornalieri sono indipendenti, le loro *varianze* (i quadrati delle volatilità) si sommano sui giorni, quindi la varianza annua è $252$ volte quella giornaliera, e la volatilità annua è $\sqrt{252}\approx15{,}9$ volte quella giornaliera. Esempio: $0{,}95\%$ al giorno diventa $0{,}95\%\times15{,}87\approx15\%$ all'anno. (I rendimenti giornalieri reali non sono perfettamente indipendenti, quindi è un'approssimazione.)

La **correlazione** dice se due fondi si muovono insieme. È un numero tra $-1$ e $+1$:
- $+1$: quando uno sale, l'altro sale in modo proporzionale, sempre;
- $0$: nessun legame;
- $-1$: si muovono in direzioni opposte.

La **covarianza** mette volatilità e correlazione in un solo numero:
$$\Sigma_{ij}=\rho_{ij}\,\sigma_i\,\sigma_j .$$
Esempio dalla tabella di prova: World e EM hanno $\rho=0.8$, $\sigma=15\%$ e $18\%$, quindi $\Sigma_{\text{World,EM}}=0.8\times0.15\times0.18=0.0216$. Sulla diagonale la correlazione è 1, quindi $\Sigma_{ii}=\sigma_i^2$: la **varianza** del fondo (World: $0.15^2=0.0225$).

La matrice $\Sigma$ è semplicemente la tabella di tutti questi numeri: varianze sulla diagonale, covarianze fuori. Con $p$ fondi ha $p\times p$ elementi, ed è simmetrica.

### 6.1 La covarianza campionaria e perché non basta

Non conosciamo $\Sigma$. La **stimiamo** dai rendimenti passati. Con $T$ osservazioni giornaliere $x_t\in\mathbb R^p$ la stima standard è la *covarianza campionaria*
$$S=\frac1{T-1}\sum_{t=1}^T (x_t-\bar x)(x_t-\bar x)^\top ,$$
dove $\bar x$ è il rendimento medio. A parole: per ogni giorno si prende di quanto ogni fondo si è allontanato dalla sua media; si moltiplicano gli scarti di due fondi; si fa la media sui giorni.

$S$ è **corretta** (giusta in media) ma **rumorosa** (sbagliata di una quantità casuale in un singolo campione).

**Quanto è grande il rumore?** Una regola utile: se due fondi sono davvero incorrelati, la correlazione campionaria misurata su $T$ giorni ha un errore tipico di circa $1/\sqrt T$. Una simulazione su dati casuali dà $0{,}130$ per $T=60$ giorni e $0{,}045$ per $T=504$ giorni. Quindi con due anni di dati una correlazione *vera* di 0 apparirà spesso come $+0{,}05$ o $-0{,}05$, e con tre mesi di dati come $\pm0{,}13$. I dati contengono relazioni che sono solo fortuna.

**Perché il rumore conta più di quanto sembri.** Alcuni metodi trasformano un piccolo errore in ingresso in un grande errore sui pesi. Il caso più chiaro è il minimo varianza (sezione 8.4), che ha bisogno dell'*inversa* di $\Sigma$. Due fondi con volatilità 10% e 8%:

| Correlazione usata | 0,80 | 0,85 | 0,90 | 0,95 |
|---|---|---|---|---|
| Peso di minimo varianza nel fondo al 10% | 0% | −14% | −40% | −100% |

Una variazione di 0,05 in un ingresso sposta i pesi di 14 punti o più. Il progetto è long-only, quindi i pesi negativi vengono tagliati a 0 e 100%, ma la lezione resta: **un ottimizzatore funziona da "massimizzatore di errori"**: mette pesi grandi proprio dove la stima è sbagliata.

**Un test diretto.** Ho generato 200 storie artificiali dalla $\Sigma$ di prova (ciascuna con $T=504$ giorni), ho stimato $\Sigma$ ogni volta e ho calcolato i pesi. La *dispersione* (deviazione standard) del peso del fondo obbligazionario è stata 2,2 punti percentuali per il minimo varianza e 1,2 punti per il risk budgeting; per EM 0,8 e 0,2. Con soli $T=126$ giorni le dispersioni sono circa raddoppiate. I metodi che invertono $\Sigma$ sono più fragili; i metodi che richiedono solo volatilità e correlazioni approssimate sono più stabili. (È una simulazione su un universo inventato, non una misura su ETF reali.)

### 6.2 Lo shrinkage di Ledoit–Wolf

**L'idea a parole.** Supponi che un giocatore di basket segni 4 tiri su 5 nella sua prima partita. Credi che sia un tiratore all'80%? No: mescoli il suo risultato con ciò che sai dei giocatori in generale, e ti fidi del suo numero tanto di più quanto più partite gioca. Lo *shrinkage* (restringimento) fa lo stesso per $\Sigma$: mescola la stima rumorosa $S$ con un modello molto semplice e stabile (il "target"). Pochi dati: ci si appoggia al modello semplice. Molti dati: ci si appoggia a $S$.

Il target usato qui è l'**identità scalata**: tutti i fondi hanno la stessa varianza $\mu$ e **correlazione zero** tra loro. È un modello ovviamente sbagliato del mondo, ma non ha alcun rumore, quindi mescolarne un po' riduce l'errore totale. Questo scambio (accettare un piccolo errore sistematico per togliere un grande errore casuale) è il **compromesso bias–varianza**.

Le formule, con $\mu=\operatorname{tr}(S)/p$ la varianza media (la somma della diagonale divisa per il numero di fondi) e $I$ la matrice identità (1 sulla diagonale, 0 altrove):
$$\hat\Sigma=(1-\delta)\,S+\delta\,\mu I,\qquad \delta\in[0,1].$$
Esempio, universo di prova: la diagonale è $0.0225,\ 0.0324,\ 0.0025,\ 0.0196$, quindi $\mu=0.01925$ (una volatilità del 13,9%). Con $\delta=0.10$ la varianza di World diventa $0.9\times0.0225+0.1\times0.01925=0.0222$ e la covarianza World–EM diventa $0.9\times0.0216=0.0194$: le varianze si spostano verso la media, le covarianze verso zero.

**Come si sceglie $\delta$?** Ledoit e Wolf danno una formula che usa solo i dati. Serve la **norma di Frobenius** $\|A\|_F^2=\sum_i\sum_jA_{ij}^2$ (si elevano al quadrato tutti gli elementi della matrice e si sommano: una "dimensione" della matrice; $\|S-\mu I\|_F$ è allora la distanza tra due matrici). Con dati centrati:
$$d^2=\|S-\mu I\|_F^2,\qquad b^2=\frac1{T^2}\sum_{t=1}^T\big\|x_tx_t^\top-S\big\|_F^2,\qquad \delta=\frac{\min(b^2,d^2)}{d^2}.$$
- $d^2$: quanto $S$ è lontana dal target semplice (quanto sono sparsi gli elementi).
- $b^2$: quanto $S$ è rumorosa (quanto cambierebbe da un campione all'altro).
- $\delta$ cresce quando il rumore è grande rispetto alla distanza. **Non è regolato da noi**: non c'è un numero da ritoccare finché i risultati non sembrano buoni, e questo è coerente con la disciplina dei "parametri congelati" della sezione 14.

(Il codice divide per $T$ invece che per $T-1$ e restituisce $\delta$ insieme alla matrice: `ledoit_wolf` in `risk/covariance.py`.) $\hat\Sigma$ è sempre invertibile: ogni autovalore è almeno $\delta\mu>0$.

**Cosa fa in pratica (numeri onesti).** Sull'universo di prova, in media su 200 storie simulate: $\delta\approx0{,}012$ con $T=504$ giorni e $\delta\approx0{,}049$ con $T=126$ giorni. Quindi con quattro fondi e due anni di dati lo shrinkage è **minuscolo**: conta quando il numero di fondi è grande rispetto al numero di giorni, e qui non lo è. Nella simulazione non ha nemmeno ridotto la dispersione dei pesi (ha spostato il peso medio del fondo obbligazionario nel minimo varianza da 87,6% a 81,2% con $T=126$ a causa del bias). Conclusione pratica: Ledoit–Wolf è un'impostazione di base sicura, senza nulla da regolare, utile soprattutto come protezione per i metodi che invertono $\Sigma$; non aspettarti che cambi in modo visibile il metodo predefinito (risk budgeting). Il $\delta$ vero si può stampare dal codice su qualsiasi insieme di dati.

**Un punto debole da conoscere.** Il target $\mu I$ tratta un fondo obbligazionario con volatilità 5% come un fondo azionario con volatilità 15%. Con un $\delta$ piccolo l'effetto è piccolo; con un $\delta$ grande distorcerebbe le varianze. Un target che conservi la varianza propria di ogni fondo (correlazione costante) sarebbe più naturale qui.

### 6.3 EWMA: dare più peso ai giorni recenti

L'EWMA (*exponentially weighted moving average*, il metodo RiskMetrics) dà al giorno $T-k$ un peso proporzionale a $\lambda^k$, con $\lambda=0.94$ per dati giornalieri. I pesi scendono del 6% al giorno, quindi il **tempo di dimezzamento** è $\ln0.5/\ln0.94\approx11$ giorni: un giorno di 11 giorni fa conta la metà di oggi. La stima segue il livello *attuale* della volatilità: dopo un mese calmo la matrice è calma, dopo un crollo salta. Il prezzo è più rumore (in pratica usa qualche decina di giorni). L'EWMA è disponibile per l'uso esperto; l'impostazione predefinita del sito è Ledoit–Wolf sull'intera finestra di addestramento (504 giorni).

### 6.4 Cosa ricordare

| Domanda | Risposta |
|---|---|
| Cos'è $\Sigma$? | La tabella delle varianze (diagonale) e delle covarianze; $\Sigma_{ij}=\rho_{ij}\sigma_i\sigma_j$. |
| Perché non usare direttamente $S$? | È rumorosa, e gli ottimizzatori amplificano il rumore. |
| Cosa fa Ledoit–Wolf? | Mescola $S$ con un target semplice; il mix è calcolato dai dati, nessun parametro da regolare. |
| Quanto è grande l'effetto qui? | Piccolo con pochi fondi e due anni di dati ($\delta\approx0{,}01$). |

---

## 7. Il rischio del portafoglio e la sua scomposizione

### 7.0 Perché il rischio del portafoglio non è una media

Se tieni il 60% di un fondo con volatilità 15% e il 40% di un fondo con volatilità 5%, potresti aspettarti $0{,}6\times15+0{,}4\times5=11\%$. È vero solo se i due fondi si muovono sempre insieme ($\rho=1$). Quando non è così, **i giorni buoni di uno compensano i giorni cattivi dell'altro**, e il portafoglio è più calmo della media. Stessi due fondi, stessi pesi, cambiando solo la correlazione:

| Correlazione | 1 | 0,2 | −0,5 |
|---|---|---|---|
| Volatilità del portafoglio | 11,00% | 9,60% | 8,19% |

Questo effetto si chiama **diversificazione**. È il motivo principale per cui si tengono più fondi, e la matrice $\Sigma$ è ciò che la misura.

### 7.1 La volatilità

Con i pesi $w$ (una colonna di numeri che sommano a 1) la varianza del portafoglio è
$$\sigma_p^2=w^\top\Sigma w=\sum_i\sum_j w_iw_j\Sigma_{ij},\qquad \Sigma_{ij}=\rho_{ij}\sigma_i\sigma_j .$$
A parole: si prende ogni coppia di fondi $(i,j)$ (compreso ogni fondo con se stesso), si moltiplicano i loro pesi per la loro covarianza e si somma. Le coppie $(i,i)$ sono i fondi da soli; le coppie $(i,j)$ con $i\neq j$ sono le interazioni e sono l'unico posto in cui entra la correlazione. La volatilità annua è il valore giornaliero per $\sqrt{252}$ (un'approssimazione, valida se i rendimenti giornalieri non sono correlati nel tempo). Per due fondi,
$$\sigma_p^2=w_1^2\sigma_1^2+w_2^2\sigma_2^2+2w_1w_2\rho\sigma_1\sigma_2\ \le\ (w_1\sigma_1+w_2\sigma_2)^2,$$
con uguaglianza solo se $\rho=1$: questa disuguaglianza *è* la diversificazione. Controllo con i numeri sopra ($w=(0.6,0.4)$, $\sigma=(15\%,5\%)$, $\rho=0.2$): $0.36\times0.0225+0.16\times0.0025+2\times0.24\times0.2\times0.0075=0.0081+0.0004+0.00072=0.00922$, e $\sqrt{0.00922}=9{,}60\%$.

### 7.2 La scomposizione di Eulero (contributi al rischio)

**La domanda.** La volatilità del portafoglio è 9,60%. *Quale fondo è responsabile di quanta parte?* "Il 60% dei soldi" non significa "il 60% del rischio". Vogliamo numeri $RC_i$ tali che $RC_1+RC_2=9{,}60\%$.

**L'idea a parole.** Per ogni fondo ci si chiede: *se aggiungo una piccolissima quantità in più di questo fondo, di quanto sale la volatilità del portafoglio?* Quel tasso è il **rischio marginale** del fondo. Moltiplicandolo per la quantità che si possiede davvero, si ottiene la quota di rischio del fondo. Una bella proprietà della volatilità (è *omogenea di grado 1*: raddoppiare tutti i pesi raddoppia la volatilità, $\sigma_p(\lambda w)=\lambda\sigma_p(w)$) fa sì che queste quote si sommino **esattamente** al totale (teorema di Eulero):
$$\sigma_p=\sum_i w_i\frac{\partial\sigma_p}{\partial w_i},\qquad \frac{\partial\sigma_p}{\partial w_i}=\frac{(\Sigma w)_i}{\sigma_p}.$$
Quindi il **contributo al rischio** e la **quota di rischio** del fondo $i$ sono
$$RC_i=\frac{w_i(\Sigma w)_i}{\sigma_p},\qquad \sum_iRC_i=\sigma_p,\qquad s_i=\frac{RC_i}{\sigma_p}=\frac{w_i(\Sigma w)_i}{w^\top\Sigma w},\qquad\sum_i s_i=1 .$$
Qui $(\Sigma w)_i$ è l'$i$-esimo elemento del vettore $\Sigma w$: misura quanto il fondo $i$ si muove insieme all'intero portafoglio.

**Esempio 1 (il portafoglio 60/40 sopra).** $RC=(8{,}81\%,\ 0{,}79\%)$, che sommano a 9,60%. Le quote di rischio sono **91,8% e 8,2%**: il 60% dei soldi porta il 92% del rischio. Per questo un "60/40" è, in termini di rischio, quasi un portafoglio azionario.

**Esempio 2 (un caso in cui soldi e rischio differiscono nell'altro senso).** Pesi $(1/3,2/3)$, volatilità $(10\%,5\%)$, $\rho=0$: $RC_i\propto w_i^2\sigma_i^2$: $(1/9)(0.01)=(4/9)(0.0025)=0.001111$ per entrambi, quindi entrambi i fondi portano il 50% del rischio con un terzo e due terzi dei soldi.

La prima schermata del sito mette a confronto $w_i$ (soldi) e $s_i$ (rischio) proprio per questo: sono diversi ogni volta che i fondi differiscono per volatilità o correlazione.

### 7.3 Numero effettivo di scommesse di rischio

$N_{\text{eff}}=1/\sum_i s_i^2$ (l'inverso della somma dei quadrati delle quote di rischio) dice **quante posizioni ugualmente rischiose** darebbero la stessa concentrazione di rischio. Se tutte le $n$ quote di rischio sono uguali a $1/n$, $N_{\text{eff}}=n$; se un fondo porta tutto, $N_{\text{eff}}=1$. Esempi: il portafoglio 60/40 ha quote $(0.918,0.082)$ e $N_{\text{eff}}=1{,}18$: due fondi, ma circa una sola scommessa. Nell'universo di prova, **il peso uguale (25% ciascuno) sembra quattro posizioni ma ha $N_{\text{eff}}=2{,}95$**, perché i due fondi azionari portano il 34% e il 43% del rischio e l'obbligazione solo il 4%. È riportato nella tabella di confronto.

---

## 8. I sei metodi di allocazione

Tutti e sei i metodi rispondono alla stessa domanda: **data $\Sigma$ (e a volte le mie preferenze), che quota dei soldi va a ogni fondo?** Restituiscono pesi long-only (nessun peso negativo) che sommano a 1 sugli ETF *rischiosi*, **prima** del volatility targeting (sezione 9).

### 8.0 I sei metodi a confronto, sull'universo di prova

| Metodo | Idea in una riga | World | EM | Bond | Gold | Volatilità | Quota di rischio (W / EM / B / G) |
|---|---|---|---|---|---|---|---|
| Peso uguale | gli stessi soldi in ciascuno | 25,0% | 25,0% | 25,0% | 25,0% | 9,13% | 34 / 43 / 4 / 18 |
| Volatilità inversa | meno soldi al più volatile | 16,9% | 14,1% | 50,8% | 18,2% | 6,58% | 29 / 30 / 21 / 20 |
| Risk parity | lo stesso rischio da ciascuno | 14,9% | 12,1% | 53,5% | 19,5% | 6,26% | 25 / 25 / 25 / 25 |
| Risk budgeting (predefinito) | il rischio che scelgo io (qui 48/12/28/12) | 24,7% | 5,7% | 57,3% | 12,4% | 6,14% | 48 / 12 / 28 / 12 |
| Minimo varianza | il portafoglio più calmo possibile | 7,1% | 0,0% | 87,7% | 5,2% | 4,81% | 7 / 0 / 88 / 5 |
| Hierarchical risk parity | si divide il peso lungo un albero di fondi simili | 5,6% | 3,9% | 80,2% | 10,2% | 4,92% | 7 / 6 / 74 / 14 |

(Numeri di prova, calcolati con le funzioni del progetto. Nota quanto sono diverse le risposte: *i metodi non concordano perché non rispondono alla stessa domanda.* Non esiste una riga "giusta".)

| Metodo | Servono le correlazioni? | Inverte $\Sigma$? | Permette di fissare budget per classe? |
|---|---|---|---|
| Peso uguale | no | no | no |
| Volatilità inversa | no | no | no |
| Risk parity | sì | no (iterativo) | no |
| Risk budgeting | sì | no (iterativo) | **sì** |
| Minimo varianza | sì | sì (fragile) | no (solo tetti) |
| HRP | sì (distanze) | no | no |

### 8.1 Peso uguale

$w_i=1/n$. A parole: i soldi si dividono in parti uguali. **Non c'è niente da stimare**, quindi nessun errore di stima, ed è difficile da battere in pratica proprio per questo. La debolezza è che i soldi non sono il rischio: nell'universo di prova il fondo obbligazionario ha il 25% dei soldi e solo il 4% del rischio, mentre i due fondi azionari portano il 77% del rischio.

### 8.2 Volatilità inversa

$$w_i=\frac{1/\sigma_i}{\sum_j1/\sigma_j}.$$
A parole: più un fondo si muove, meno soldi riceve, in proporzione esatta. Rende uguale la quantità $w_i\sigma_i$ (il "rischio a sé stante" di ogni posizione). Universo di prova: l'obbligazione ($\sigma=5\%$) ottiene $1/0{,}05=20$ contro $1/0{,}15=6{,}7$ di World, quindi dopo la normalizzazione 50,8% contro 16,9%.

Ignora le correlazioni. Per questo le quote di rischio nella tabella sono vicine all'uguaglianza ma non uguali (World e EM, correlati a 0,8, portano insieme il 59%). Coincide con la risk parity solo quando tutte le correlazioni a coppie sono la stessa costante $\rho$: allora $(\Sigma w)_i=\sigma_i\big[(1-\rho)w_i\sigma_i+\rho\sum_jw_j\sigma_j\big]$, e con $w_i\sigma_i=c$ per ogni $i$ si ha $w_i(\Sigma w)_i=\sigma_iw_i\big[(1-\rho)c+\rho nc\big]=c^2\,[(1-\rho)+\rho n]$, uguale per ogni $i$.

### 8.3 Risk budgeting (predefinito) e risk parity

**L'idea a parole.** Invece di decidere quanti *soldi* riceve ogni fondo, si decide quanto *rischio* può portare ciascuno, poi si lascia che il computer trovi i soldi che producono esattamente quel rischio. Le quote di rischio obiettivo $b_i$ si chiamano **budget di rischio** ($b_i>0$, $\sum_ib_i=1$). La **risk parity** è il caso speciale in cui ogni fondo ha lo stesso budget $b_i=1/n$; il metodo predefinito del progetto usa un budget **per classe di investimento** (azioni 60%, obbligazioni 28%, beni reali 12%).

**Un esempio con due fondi e risposta esatta.** Fondi A ($\sigma=10\%$) e B ($\sigma=5\%$), incorrelati. Con $\rho=0$ la quota di rischio di un fondo è proporzionale a $w_i^2\sigma_i^2$, quindi per ottenere i budget $(60\%,40\%)$ serve $w_i\sigma_i\propto\sqrt{b_i}$, cioè $w_A\propto\sqrt{0.6}/0.10=7.75$ e $w_B\propto\sqrt{0.4}/0.05=12.65$. Dopo la normalizzazione: **$w_A=38{,}0\%$, $w_B=62{,}0\%$**, e le quote di rischio risultano esattamente 60,0% e 40,0%. Con più fondi e correlazioni reali non c'è una formula chiusa, quindi si risolve un problema numerico.

**La matematica.** Vogliamo $s_i=b_i$, cioè $w_i(\Sigma w)_i=b_i\,w^\top\Sigma w$. Spinu (2013) mostra che questa è la condizione del primo ordine di un problema convesso:
$$\min_{w>0}\ f(w)=\tfrac12\,w^\top\Sigma w-\sum_ib_i\ln w_i .$$

*Come leggere $f$.* Il primo termine è metà della varianza: spinge tutti i pesi verso il basso. Il secondo termine, $-b_i\ln w_i$, diventa enorme se un peso si avvicina a zero ed è più grande per i fondi con budget più alto: **impedisce a qualsiasi peso di sparire, in proporzione al suo budget**. L'equilibrio tra "meno varianza" e "tieni ogni fondo in proporzione al suo budget" si raggiunge esattamente quando ogni fondo porta il suo budget.

**Derivazione.** $\nabla f=\Sigma w-b/w$ (divisione elemento per elemento). Ponendo $\nabla f=0$:
$$\Sigma w=\frac bw\ \Longleftrightarrow\ w_i(\Sigma w)_i=b_i\ \ \forall i.$$
Moltiplicando per $w_i$ e sommando si ottiene $w^\top\Sigma w=\sum_ib_i=1$, quindi la soluzione ha varianza 1 e $s_i=b_i/1=b_i$ esattamente. Riscalare $w\leftarrow w/\sum_jw_j$ conserva tutte le quote di rischio (non dipendono dalla scala) e dà pesi che sommano a 1.

**Convessità e unicità.** L'Hessiana (la matrice delle derivate seconde) è $\nabla^2f=\Sigma+\operatorname{diag}(b_i/w_i^2)$; $\Sigma\succeq0$ e la diagonale è strettamente positiva, quindi $\nabla^2f\succ0$ su $w>0$. Una funzione strettamente convessa ha al più un punto stazionario; poiché $f\to+\infty$ quando un qualsiasi $w_i\to0^+$ (il termine $-\ln$) e quando $\|w\|\to\infty$ (la parte quadratica), esiste un minimo. Quindi **la soluzione esiste, è unica ed è automaticamente long-only.** Il codice usa L-BFGS-B (un ottimizzatore standard) con il gradiente analitico.

**I budget per classe, con i numeri.** Il budget è fissato per *classe* ($B_{\text{equity}},B_{\text{bond}},B_{\text{real}}$) e diviso dentro la classe: con $m$ ETF in una classe, il primo (il più rappresentativo) prende $(1-s)B_{\text{class}}$ e ciascuno degli altri prende $sB_{\text{class}}/(m-1)$ (`secondary_share` $s$: 0,2 per le azioni, 0,3 per le obbligazioni). Con i budget del progetto: il budget azionario $0.60$ si divide in $0.80\times0.60=48\%$ e $0.20\times0.60=12\%$; il budget obbligazionario $0.28$ si divide in $0.70\times0.28=19{,}6\%$ e $0.30\times0.28=8{,}4\%$; i beni reali $12\%$. Sommano al 100%. Una classe senza ETF idonei viene tolta e i budget rimanenti si riscalano in modo che sommino a 1.

Sull'universo di prova con budget $(48,12,28,12)$ la soluzione è **World 24,7%, EM 5,7%, Bond 57,3%, Gold 12,4%**, con quote di rischio esattamente $(48,12,28,12)$ e volatilità 6,14%. Nota: EM ha il 5,7% dei soldi e porta il 12% del rischio.

### 8.4 Minimo varianza

**A parole.** Si trovano i pesi che danno la **volatilità più bassa possibile**, senza alcuna opinione su altro. La domanda a cui risponde è: *qual è il portafoglio più calmo che posso costruire con questi fondi?*
$$\min_w\ w^\top\Sigma w\quad\text{s.t.}\ \mathbf 1^\top w=1,\ \ 0\le w_i\le c .$$
(I vincoli: i pesi sommano a 1, nessuno è negativo, nessuno supera il tetto $c$.) Senza i vincoli di disuguaglianza la Lagrangiana $\mathcal L=w^\top\Sigma w-\lambda(\mathbf 1^\top w-1)$ dà $2\Sigma w=\lambda\mathbf 1$, quindi
$$w=\frac{\Sigma^{-1}\mathbf 1}{\mathbf 1^\top\Sigma^{-1}\mathbf 1}.$$
Con i vincoli si risolve numericamente (SLSQP). Sull'universo di prova il risultato è **World 7,1%, EM 0%, Bond 87,7%, Gold 5,2%** con la volatilità più bassa di tutti i metodi (4,81%): l'obbligazione è di gran lunga il fondo più calmo, quindi prende quasi tutto.

**Perché è fragile.** La formula contiene $\Sigma^{-1}$ (la matrice inversa). Un errore relativo $\varepsilon$ in $\Sigma$ diventa un errore dell'ordine di $\kappa(\Sigma)\varepsilon$ in $w$, dove $\kappa$ è il **numero di condizionamento** (il rapporto tra il massimo e il minimo autovalore: misura quanto la matrice è vicina a essere singolare). Fondi quasi copie l'uno dell'altro rendono $\kappa$ grande. Nella simulazione della sezione 6.1 i suoi pesi si sono mossi circa il doppio dei pesi del risk budgeting. Altre due osservazioni oneste: il metodo non usa alcun rendimento atteso, quindi mette volentieri tutto nel fondo a rischio più basso; e non rispetta i budget per classe (solo il tetto $c$ lo limita).

### 8.5 Hierarchical Risk Parity (López de Prado 2016)

**L'idea a parole.** Si disegna un *albero genealogico* dei fondi, in cui i fondi che si muovono insieme stanno sullo stesso ramo, e si divide il peso scendendo lungo l'albero: prima tra i rami grandi, poi dentro ogni ramo. A ogni divisione, il lato *più calmo* riceve di più. Non inverte mai $\Sigma$, ed è per questo più stabile del minimo varianza.

**I tre passi.**
1. *Distanza* tra fondi: $d_{ij}=\sqrt{\tfrac12(1-\rho_{ij})}$ (una metrica vera e propria): 0 per i gemelli ($\rho=1$), circa 0,71 per fondi non legati, 1 per gli opposti.
2. *Cluster e riordino.* Il clustering a legame singolo (la distanza tra due gruppi è la distanza tra i loro membri più vicini) unisce per primi i fondi più vicini; poi i fondi vengono elencati nell'ordine dell'albero, in modo che quelli simili siano adiacenti (*quasi-diagonalizzazione*).
3. *Bisezione ricorsiva.* Si taglia l'elenco in due metà $L$ e $R$. Dentro ogni metà si calcolano pesi a varianza inversa $\tilde w_L\propto 1/\operatorname{diag}(\Sigma_{LL})$ e la varianza della metà $V_L=\tilde w_L^\top\Sigma_{LL}\tilde w_L$ (lo stesso per $R$). Poi
$$\alpha=1-\frac{V_L}{V_L+V_R},\qquad w_L\leftarrow\alpha\,w_L,\quad w_R\leftarrow(1-\alpha)\,w_R .$$
Si ripete dentro ogni metà finché rimane un solo fondo.

**Esempio svolto, universo di prova.** Distanze: World–EM $0{,}316$ (molto vicini), Bond–Gold $0{,}632$, e $0{,}67$–$0{,}69$ tra le azioni e gli altri fondi. L'albero unisce prima World con EM, poi Bond con Gold, poi le due coppie. L'ordine è World, EM, Bond, Gold.
- Primo taglio: $L=\{$World, EM$\}$ con $V_L=0.02373$; $R=\{$Bond, Gold$\}$ con $V_R=0.0025$. Quindi $\alpha=1-0.02373/(0.02373+0.0025)=0.095$: la coppia azionaria riceve il **9,5%** e la coppia obbligazioni–oro il **90,5%**.
- Dentro $L$: le varianze $0.0225$ e $0.0324$ danno $\alpha=0.59$: World $=0{,}59\times9{,}5\%=5{,}6\%$, EM $=3{,}9\%$.
- Dentro $R$: le varianze $0.0025$ e $0.0196$ danno $\alpha=0.887$: Bond $=0{,}887\times90{,}5\%=80{,}2\%$, Gold $=10{,}2\%$.

Questo coincide esattamente con l'output del codice.

**Limiti onesti.** L'HRP non controlla il rischio di ogni *classe* (qui ha dato al fondo obbligazionario il 74% del rischio, ben lontano da qualsiasi budget del 28%), e con soli 4–6 fondi l'albero è poco profondo, quindi il suo vantaggio rispetto a metodi più semplici è piccolo. I suoi vantaggi nell'articolo originale vengono soprattutto da simulazioni; lo uso come alternativa stabile con cui confrontare, non come metodo migliore.

### 8.6 Perché i metodi si confrontano solo con il rumore

La tabella di confronto riporta di ogni metodo la volatilità, il VaR/ES storico, il drawdown, la concentrazione del rischio, il turnover rispetto a quello scelto e una **banda di rumore** (sezione 13.5). Il metodo non viene mai scelto da questa tabella (sezione 13.6): scegliere la riga che sembra migliore sugli stessi dati passati sarebbe data snooping.

A quale domanda risponde ogni metodo?

| Se ti interessa… | …il metodo adatto |
|---|---|
| nessuna stima | peso uguale |
| solo le volatilità | volatilità inversa |
| che ogni fondo porti lo stesso rischio | risk parity |
| un'allocazione di rischio decisa in anticipo (IPS) | **risk budgeting (predefinito)** |
| la volatilità più bassa possibile | minimo varianza |
| stabilità con molti fondi simili | HRP |

---

## 9. Raggiungere la volatilità obiettivo

### 9.0 Due manopole, a parole

I metodi della sezione 8 danno pesi che sommano a 1, ma nulla garantisce che il portafoglio risultante abbia la volatilità richiesta dall'investitore. Due manopole lo risolvono, usando sempre solo $\Sigma$ (mai i rendimenti):
1. il **budget di rischio azionario** $b_{\text{eq}}$: quanta parte del rischio viene dalla classe azionaria (più rischio azionario, più volatilità);
2. il **mix con la liquidità** $k$: quanta parte del portafoglio sta nei fondi rischiosi e quanta nell'ETF di liquidità (meno $k$, meno volatilità). Nessuna leva: $k\le1$.

### 9.1 Il budget di rischio azionario risolto per profilo (decisione 58)

Il budget pianificato è $B_{\text{equity}}=0.60$, con obbligazioni:beni reali mantenuti in proporzione $0.28:0.12$. Per un profilo con obiettivo $\sigma^*$ il servizio cerca il **più piccolo** budget azionario $b_{\text{eq}}\in[0.60,\,0.999]$ la cui volatilità finale del portafoglio $\sigma_p(b_{\text{eq}})$ raggiunge $\sigma^*$, con
$$b_{\text{bond}}=0.7(1-b_{\text{eq}}),\qquad b_{\text{real}}=0.3(1-b_{\text{eq}}).$$
Se $\sigma_p(0.60)\ge\sigma^*$ resta a 0,60. Altrimenti usa la **bisezione**: la funzione $b_{\text{eq}}\mapsto\sigma_p$ è crescente in pratica (più rischio assegnato alla classe più volatile, entro i tetti), quindi l'intervallo $[lo,hi]$ viene dimezzato finché la volatilità coincide. Lo stato è `planned`, `solved` o `unreachable`; un obiettivo irraggiungibile viene segnalato e mai forzato (nessuna leva). Si usano solo covarianze, mai rendimenti: questo passo non può essere regolato sulla performance.

**La bisezione a parole.** È il gioco "più alto o più basso". Si prova il punto medio dell'intervallo; se la volatilità è troppo bassa, la risposta deve stare sopra; se è troppo alta, sotto; si ripete. Ogni tentativo dimezza l'incertezza, quindi poche decine di tentativi danno una risposta accurata.

**Esempio, universo di prova, obiettivo 7,5%.** Con il budget pianificato 0,60 la volatilità è 6,14%, troppo bassa. Volatilità in funzione del budget azionario: 0,60 → 6,14%, 0,70 → 6,64%, 0,80 → 7,41%, 0,90 → 8,81%, 0,95 → 10,22%. Bisezione su $[0.6,\,0.999]$:

| Passo | Tentativo $b_{\text{eq}}$ | Volatilità | Decisione |
|---|---|---|---|
| 1 | 0,7995 | 7,41% | troppo bassa, si sale |
| 2 | 0,8992 | 8,80% | troppo alta, si scende |
| 3 | 0,8494 | 7,98% | troppo alta, si scende |
| 4 | 0,8244 | 7,67% | troppo alta, si scende |
| … | … | … | … |
| finale | **0,809** | **7,50%** | stop |

I pesi finali sono World 35,6%, EM 8,3%, Bond 46,1%, Gold 10,1%. Le quote di rischio per classe sono 80,9% azioni, 13,4% obbligazioni e 5,7% beni reali.

### 9.2 Il mix con l'ETF di liquidità

**A parole.** L'ETF di liquidità ha volatilità quasi zero. Se il portafoglio rischioso ha volatilità $\sigma_r$ e vogliamo $\sigma^*<\sigma_r$, si mette una frazione $k$ nei fondi rischiosi e $1-k$ nell'ETF di liquidità. In prima approssimazione, $k\approx\sigma^*/\sigma_r$. Esempio: portafoglio rischioso al 12%, obiettivo 7,5%: $k\approx0{,}625$, cioè 62,5% rischioso e 37,5% liquidità. Se il portafoglio rischioso è già sotto l'obiettivo, $k$ non può superare 1 (nessuna leva) e lo stato dice che l'obiettivo non è raggiungibile.

Sia $w_r$ il vettore dei pesi rischiosi (che sommano a 1) e $e_c$ il vettore unitario dell'ETF di liquidità. Per $k\in[0,1]$:
$$w(k)=k\,w_r+(1-k)\,e_c,\qquad \sigma^2(k)=k^2\sigma_r^2+2k(1-k)\,c_{rc}+(1-k)^2\sigma_c^2,$$
con $\sigma_r^2=w_r^\top\Sigma w_r$, $c_{rc}=w_r^\top\Sigma e_c$, $\sigma_c^2=\Sigma_{cc}$ (la formula esatta tiene conto della piccola volatilità del fondo di liquidità). La condizione $\sigma(k)=\sigma^*$ è un'equazione di secondo grado in $k$. Il codice prende
$$k^\star=\max\{k\in[0,1]:\sigma(k)\le\sigma^*\}$$
su una griglia di 1001 valori con la covarianza esatta. Se $\sigma(1)<\sigma^*$ allora l'obiettivo **non è raggiungibile senza leva** (stato `below_target`).

### 9.3 I tetti

I tetti (il tetto per ETF e il tetto azionario) limitano il peso di un singolo fondo e dell'intera classe azionaria. Si applicano dopo; il peso in eccesso va all'ETF di liquidità, quindi il rischio può solo diminuire. Esempio: con un tetto del 40% e un fondo obbligazionario al 46,1%, i 6,1 punti sopra il tetto passano all'ETF di liquidità. Se la volatilità poi scende sotto l'obiettivo, lo stato lo dice: il tetto è una regola dura e vince sull'obiettivo.

---

## 10. Limiti, semafori e misure di rischio

### 10.1 Le misure (tutte in-sample, sul rendimento giornaliero del portafoglio in EUR $r_p$)

- **VaR storico 99%, 1 giorno:** $\text{VaR}_{\text{hist}}=-q_{1\%}(r_p)$, il quantile empirico dell'1%.
- **Expected Shortfall:** $ES_{99}=-\mathbb E[\,r_p\mid r_p\le-\text{VaR}_{\text{hist}}]$, la perdita media nell'1% dei giorni peggiori (una misura *coerente*, a differenza del VaR).
- **VaR gaussiano:** $\text{VaR}_{\text{gauss}}=z_{0.99}\sigma_p/\sqrt{252}$ (media zero). Poiché i rendimenti reali hanno code spesse e la volatilità si raggruppa, **sottostima** le perdite nelle code.
- **Drawdown:** con la ricchezza $V_t=\prod_{s\le t}(1+r_{p,s})$,
$$DD_t=\frac{V_t}{\max_{s\le t}V_s}-1,\qquad \text{max drawdown}=\min_tDD_t,$$
e il tempo più lungo trascorso sotto un massimo precedente ("sott'acqua").

### 10.2 I limiti

| Limite | Test |
|---|---|
| volatilità del portafoglio | $|\sigma_p-\sigma^*|\le 1$ punto |
| peso azionario | $\sum_{i\in\text{equity}}w_i\le$ tetto azionario |
| ETF più grande | $\max_iw_i\le$ tetto per ETF |
| scarto del rischio per classe | $\max_{c}\,|s_c-b_c|\le 10$ punti |
| VaR 1g 99% | $\text{VaR}_{\text{hist}}\le z_{0.99}\sigma^*/\sqrt{252}$ |
| drawdown | max drawdown $\ge D_{\text{review}}$ |
| quota di cambio | solo per viste non in EUR |

Stato: **verde** dentro, **ambra** entro un margine dal limite, **rosso** fuori. Sono *controlli di monitoraggio*, non vincoli dell'ottimizzatore (tranne i tetti), quindi possono essere rossi. Sui dati demo il limite del VaR e il drawdown sono rossi perché la storia sintetica contiene una crisi più profonda del livello di revisione e code spesse oltre il limite gaussiano. **Non sono stati allentati** di proposito: cambiare un limite dopo averlo visto fallire sarebbe data snooping.

### 10.3 Scomposizione della valuta (viste non in EUR)

Con i rendimenti logaritmici $\ell_{\text{pln}}=\ell_{\text{loc}}+\ell_{\text{fx}}$ (rendimento locale dell'attività più rendimento della valuta), la varianza si divide *esattamente*:
$$\operatorname{Var}(\ell_{\text{pln}})=\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{loc}})+\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{fx}}),\qquad
\text{quota FX}=\frac{\operatorname{Cov}(\ell_{\text{pln}},\ell_{\text{fx}})}{\operatorname{Var}(\ell_{\text{pln}})}.$$
Esempio: $\sigma_{fx}=5.5\%$, $\rho=0$, $\sigma_p=6.5\%$ dà $\sigma_{loc}=\sqrt{6.5^2-5.5^2}=3.5\%$ e quota FX $=5.5^2/6.5^2=72\%$. Un portafoglio tranquillo ha quindi una grande quota FX anche con un rischio di cambio modesto. Il limite FX scala come $\min(1,\,\text{cap}\cdot15\%/\sigma^*)$.

### 10.4 Scegliere la valuta, e la copertura FX facoltativa (decisione 60)

Il questionario ha una domanda facoltativa sulla *valuta* (EUR per impostazione predefinita) e, solo quando la valuta non è EUR, una domanda facoltativa *"eliminare il rischio di cambio?"* (predefinito: tenerlo).

**Vista in valuta.** Gli ETF sono quotati in EUR. Un rendimento visto da un'altra valuta (PLN o USD) combina il rendimento dell'ETF in EUR, $r_{\text{EUR}}$, con il movimento del tasso di cambio, $r_{fx}$:
$$1+r_{\text{base}}=(1+r_{\text{EUR}})(1+r_{fx}).$$
L'allocazione in sé non cambia; cambiano i *numeri di rischio*, perché sono calcolati su $r_{\text{base}}$.

**Modello di copertura.** Se l'utente chiede di eliminare il rischio di cambio, i rendimenti sono sostituiti da
$$r=(1+r_{\text{EUR}})\,\big(1+(1-h)\,r_{fx}+h\,c\big)-1,\qquad c=-\frac{\text{costo annuo della copertura}}{252}.$$
Qui $h\in[0,1]$ è il **rapporto di copertura**: la quota del movimento di cambio che viene annullata. Il sito usa $h=1$ per gli ETF azionari, obbligazionari e di beni reali, e $h=0$ per l'ETF di liquidità; il costo annuo è 0,30% e il carry (la differenza di interesse tra le due valute) è posto a 0. Con $h=1$ il termine $r_{fx}$ sparisce: il portafoglio non si muove più con il cambio, ma paga il costo $c$ ogni giorno.

**Cos'è e cosa non è.**

- È un **modello** di copertura ideale, non un prodotto che l'investitore possa comprare: le coperture reali (forward, futures) hanno margini, rinnovi e tasse, e la nota del repository `docs/FX_HEDGE_INSTRUMENTS.md` dice che per un investitore privato sono difficili da realizzare. La pagina del risultato lo dice in un avviso.
- Elimina solo il rischio *valuta di base contro EUR*. Un ETF azionario globale quotato in EUR contiene comunque attività in dollari; coprire EUR/PLN non lo elimina.
- Se l'utente sceglie EUR e chiede di eliminare il rischio di cambio, non c'è nulla da eliminare: la risposta viene ignorata e la pagina lo dice.
- I parametri (costo 0,30%, rapporti 100% e carry 0) sono **proposti** nel registro delle decisioni, non ancora confermati dal proprietario.

Effetto sui numeri (dati demo sintetici, profilo equilibrato): in EUR la quota di cambio della varianza è 0; in PLN senza copertura è circa 0,34 (verde); con la copertura scende a circa 0,0004.

---

## 11. Controllare un portafoglio esistente

Dati gli importi $x_i$ (totale $V=\sum x_i$), i pesi attuali $w_i=x_i/V$ e i pesi obiettivo $t_i$:
$$\Delta_i=(t_i-w_i)\,V\quad(>0\text{ comprare},\ <0\text{ vendere}),\qquad \text{turnover}=\tfrac12\sum_i|t_i-w_i| .$$
**Perché $\tfrac12$:** entrambi i vettori sommano a 1, quindi gli acquisti totali sono uguali alle vendite totali, $\sum_i(t_i-w_i)^+=\sum_i(t_i-w_i)^-=\tfrac12\sum_i|t_i-w_i|$: è la quota del portafoglio che cambia di mano.

**Regola di ribilanciamento:** si scambia solo se $\max_i|t_i-w_i|>\text{banda}$.

**Con nuovo denaro $X$** l'importo obiettivo è $t_i(V+X)$. Nella modalità **solo acquisti** non si vende nulla:
$$s_i=\max\big(0,\ t_i(V+X)-x_i\big),\qquad\text{se }\textstyle\sum_is_i>X:\ \ s_i\leftarrow s_i\,\frac{X}{\sum_js_j}.$$
Lo scarto si chiude solo in parte quando $X$ è piccolo; la pagina dice quanto.

La pagina calcola anche, per i tuoi pesi reali, volatilità, VaR, ES, drawdown, peso azionario e numero effettivo di scommesse di rischio, accanto a quelli del modello.

---

## 12. Cosa il sistema *non* fa, e perché

- **Nessuna previsione dei rendimenti attesi.** Nell'ottimizzazione media–varianza $w\propto\Sigma^{-1}\mu$: l'errore di stima di $\mu$ è molto più grande di quello di $\Sigma$ (l'errore standard di un rendimento medio annuo è $\sigma/\sqrt T$; con $\sigma=15\%$ e $T=10$ anni è 4,7 punti, grande quanto il premio stesso) e l'ottimizzatore lo amplifica (il "massimizzatore di errori" di Michaud). L'allocazione basata sul rischio evita del tutto $\mu$.
- **Nessuna leva, nessuna vendita allo scoperto, nessuna tassa, nessuna esecuzione tick per tick.**
- **Nessuna pretesa di ottimalità per rendimento o per indice di Sharpe.** Il risk budgeting è un'affermazione su come si distribuisce il *rischio*.

---

## 13. Il backtest

### 13.1 La procedura walk-forward

Per ogni data di fine mese $d$ (modulo `prm.backtest.engine.walk_forward`):

1. Si prendono solo i dati fino a $d$ (finestra espansiva, almeno 504 giorni di Borsa = 2 anni).
2. Si ripete **tutta** l'allocazione: scelta degli ETF, covarianza, pesi di tutti e sei i metodi, volatility targeting, tetti.
3. Si registrano i pesi obiettivo; si tengono fino alla data successiva.

Un ETF giovane entra solo dopo 504 giorni di storia propria; le date in cui l'allocazione è impossibile vengono saltate e segnalate. Il budget azionario del profilo viene risolto **una sola volta** su tutti i dati (un lieve look-ahead, dichiarato nella pagina), e l'universo di ETF è quello di oggi.

### 13.2 La simulazione degli scambi

Ricorsione giornaliera (`prm.backtest.simulate`). Sia $v_t\in\mathbb R^n_{+}$ il vettore dei soldi in ogni ETF:
$$v_t=v_{t-1}\odot(1+r_t),\qquad R_t=\frac{\mathbf 1^\top v_t}{\mathbf 1^\top v_{t-1}}-1 .$$
In una data di ribilanciamento con obiettivo $\tau$ (pesi), versamento $C$ e tasso di costo proporzionale $\kappa$ (10 bp $=0.001$): gli ETF usciti dal portafoglio, o il cui peso supera l'obiettivo di più della banda, vengono venduti fino all'obiettivo; il ricavato più $C$ compra gli ETF sottopesati in proporzione al loro scarto, con ogni acquisto di $b$ che costa $b(1+\kappa)$ e ogni vendita di $a$ che rende $a(1-\kappa)$. Il costo pagato è $\kappa(\text{comprato}+\text{venduto})$ e il rendimento del giorno ponderato nel tempo si riduce:
$$R_t^{\text{net}}=(1+R_t)\Big(1-\frac{\text{costo}}{\text{valore prima degli scambi}}\Big)-1 .$$
Le curve mostrate sono **ponderate nel tempo** (non dipendono da quanto denaro si aggiunge ogni mese).

### 13.3 Le metriche

Con $n$ giorni e $y=n/252$:
$$\text{rendimento annuo}=\Big(\prod_t(1+R_t^{\text{net}})\Big)^{1/y}-1,\qquad \text{vol}=\operatorname{sd}(R^{\text{net}})\sqrt{252},$$
$$\text{turnover}=\frac{\text{denaro venduto}}{\text{valore medio del portafoglio}\cdot y},$$
più drawdown massimo, anni sotto un massimo, e costi all'anno. Tutte le strategie sono confrontate sul **periodo comune** che inizia quando esiste il benchmark 60/40 (60% ETF azionario mondiale, 40% obbligazioni governative).

### 13.4 I grafici e il paragrafo del "perché"

Crescita di 100, drawdown, e composizione per classi nel tempo. Le quattro frasi affermano: (1) il portafoglio è scelto dalle regole di rischio, non da questo test; (2) la volatilità realizzata rispetto all'obiettivo e la posizione del calo peggiore tra i metodi; (3) se lo scarto di rendimento rispetto al 60/40 supera il livello di rumore; (4) costi e turnover.

### 13.5 Il livello di rumore

Se i rendimenti annui hanno volatilità $\sigma$ e il campione copre $T$ anni, l'errore standard del rendimento medio stimato è
$$\operatorname{SE}=\frac{\sigma}{\sqrt T}.$$
Per la *differenza* di due strategie con tracking error $\sigma_{\Delta}$ (volatilità della differenza dei loro rendimenti), $\operatorname{SE}_\Delta=\sigma_\Delta/\sqrt T$; la tabella di confronto segnala uno scarto come distinguibile solo se $|\text{scarto}|>2\operatorname{SE}_\Delta$. La frase del backtest usa il più semplice $\sigma/\sqrt T$ con la volatilità del portafoglio stesso come guida di livello superiore. Con $\sigma=8\%$ e $T=6$ anni, $\operatorname{SE}=3{,}3$ punti: uno scarto di rendimento di 0,3 punti è invisibile, mentre una differenza di *rischio* (volatilità, drawdown) si misura con un errore relativo molto più piccolo. Per questo la sezione parla di rischio e non di rendimento.

### 13.6 Il data snooping e perché il metodo non si sceglie dalla tabella

Se $N$ metodi hanno una performance vera *identica* e ogni performance misurata è una stima indipendente con rumore $\operatorname{SE}$, il miglior valore osservato atteso è $\operatorname{SE}\cdot m_N$, dove $m_N=\mathbb E[\max_{k\le N}Z_k]$ per normali standard $Z_k$. Per $N$ grande, $m_N\approx\sqrt{2\ln N}$ (un'approssimazione per eccesso); i valori esatti sono $m_2=0{,}56$ e $m_6=1{,}27$. Quindi con sei metodi il vincitore batte tipicamente la media di circa **1,3 errori standard per pura fortuna**, e qui i sei metodi sono molto correlati, quindi il numero reale è più basso ma non zero. Scegliere il metodo con il miglior numero passato è dunque distorto verso l'alto; il metodo predefinito (risk budgeting) è scelto *a priori* per le sue proprietà (convesso, unico, stabile, budget per classe), e la tabella serve a capire.

### 13.7 Altri limiti noti

Una sola storia (un solo 2022, una sola crisi di tipo COVID); look-ahead nel budget azionario e nell'universo di ETF di oggi (**sopravvivenza**); costi modellati come spread costanti; nessuna tassa. Le fasi dello stesso motore (bootstrap, robustezza, backtest del VaR con i test di Kupiec e Christoffersen, stress test) sono disponibili in `pipeline/` per il lato ricerca.

---

## 14. La validazione in pratica: parametri congelati, in-sample e out-of-sample

Questa sezione spiega la *disciplina* che sta dietro i numeri: cosa significa "parametri congelati", perché i numeri di rischio si chiamano in-sample, e cosa viene e cosa non viene testato out-of-sample.

### 14.1 Il problema: una regola può sembrare buona sul passato per pura fortuna

Immagina 20 regole di trading che in realtà sono puro rumore. Misurate sulla stessa storia, una di loro sembrerà eccellente: la migliore di 20 estrazioni casuali è molto sopra la media (per $N$ metodi uguali il migliore atteso è circa $\operatorname{SE}\cdot m_N$, sezione 13.6). Se poi adottiamo quella regola *perché* sembrava la migliore, l'abbiamo **sovradattata** (overfitting): abbiamo imparato il rumore di quella storia particolare. Si chiama **data snooping** (o "p-hacking"): più cose proviamo sugli stessi dati, meno ci si può fidare del vincitore.

Si usano insieme due difese: **congelare le scelte prima di guardare** (14.2) e **testare su dati che la regola non ha visto** (14.4).

### 14.2 Cosa significa "parametri congelati"

Un **parametro** è un numero di cui il metodo ha bisogno e che è una scelta, non una misura: la volatilità obiettivo, i budget di rischio per classe, i tetti, la soglia di correlazione per "stessa esposizione", il costo per scambio, il moltiplicatore del rumore. **Congelato** significa:

1. Viene deciso **prima** di guardare il risultato che potrebbe influenzare, per ragioni strutturali (una regola pratica, una norma, un bisogno dell'investitore), mai perché fa sembrare meglio un grafico.
2. È scritto in un file di configurazione (`config/*.yaml`) con un commento che dice perché, e nell'**IPS** (Investment Policy Statement, `docs/IPS.md`): il documento che fissa orizzonte, rischio obiettivo, calo massimo tollerato e regole di ribilanciamento, insieme a un **registro delle decisioni** numerato.
3. Si cambia solo con una motivazione scritta nel registro delle decisioni. "Il risultato sembrava brutto" non è una motivazione; "il vecchio obiettivo era irraggiungibile in EUR per una ragione strutturale" lo è.

Ogni parametro porta uno stato nei file: **DECIDED** (confermato dal proprietario), **PROPOSED** (scritto, in attesa di conferma) o **CALIBRATE** (un'ipotesi da controllare, per esempio il costo di scambio).

| Parametro | Valore | Perché quel valore |
|---|---|---|
| Volatilità obiettivo (EUR) | 5% / 7,5% / 10% | regola pratica: volatilità $\approx 0{,}15\times$ peso azionario, per circa 30% / 50% / 70% di azioni |
| Budget di rischio per classe | azioni 60%, obbligazioni 28%, reali 12% | le azioni ricevono il budget più piccolo la cui volatilità finale raggiunge l'obiettivo; obbligazioni e oro in proporzione 35:15 |
| Quota secondaria azioni / obbligazioni | 20% / 30% | il secondo ETF di una classe non deve portare tanto rischio quanto quello principale (l'ETF globale contiene già i mercati emergenti) |
| Massimo di ETF per classe | 2 azioni, 2 obbligazioni, 1 reale (+1 liquidità) | pochi fondi, distinti |
| Soglia di somiglianza $\rho_{\max}$ | 0,90 | sopra questo valore due fondi contano come una sola esposizione |
| Storia minima | 5 anni per entrare; 504 giorni per stimare | necessari per una covarianza stabile |
| Margine di sostituzione | 10% | un ETF in portafoglio viene sostituito solo per un miglioramento chiaro (basso turnover) |
| Costo di scambio | 10 bp per scambio | spread più commissione ipotizzati; le prove di robustezza a 5 e 25 bp non servono a scegliere la migliore |
| Tolleranze dei limiti | 1 punto sulla volatilità; 10 punti sullo scarto del rischio per classe | bande di monitoraggio |
| Moltiplicatore del rumore | 2 errori standard | consueta convenzione di significatività |
| Shrinkage | Ledoit–Wolf | intensità guidata dai dati; nessuna regolazione |

**Due esempi onesti.**

- *Un limite lasciato rosso.* Sui dati demo il limite del VaR e quello del drawdown sono rossi. **Non** sono stati allentati: spostare un limite dopo averlo visto fallire è esattamente data snooping.
- *Un parametro che è stato cambiato, e perché.* I primi obiettivi di volatilità erano 6,5 / 9 / 12%, pensati per un investitore in PLN, dove il solo tasso di cambio aggiunge circa il 5–6% di volatilità. Quando i numeri sono stati spostati in EUR quegli obiettivi sono diventati irraggiungibili (un portafoglio di questi ETF ha volatilità circa $0{,}15\times$ peso azionario), quindi sono stati sostituiti da 5 / 7,5 / 10%. La ragione è strutturale, scritta nel registro delle decisioni, e non è stata ricavata da un backtest.

### 14.3 Cosa significa "in-sample"

Un numero è **in-sample** quando è calcolato sugli stessi dati usati per costruire il portafoglio. Qui la covarianza $\hat\Sigma$ è stimata sull'intera storia, i pesi sono scelti usando $\hat\Sigma$, e poi volatilità, VaR, ES e drawdown di quei pesi sono misurati su quella stessa storia. Il portafoglio è stato cucito su quel passato, come correggere un esame con le risposte usate per scriverlo. Il risultato è **ottimistico per costruzione**: la volatilità e le perdite future saranno di solito più grandi di quelle misurate.

Essere onesti significa dirlo in ogni pagina che mostra questi numeri, e non chiamarli mai previsioni.

### 14.4 Cosa significa "out-of-sample", e il test walk-forward

Un numero è **out-of-sample** quando misura il comportamento su dati che **non** hanno partecipato alla costruzione della regola. Per le serie storiche i dati di test devono venire *dopo* quelli di addestramento. Il backtest lo fa ripetutamente (sezione 13.1): a ogni fine mese usa solo dati passati, ricostruisce tutta l'allocazione, la tiene fino al mese successivo e registra cosa è successo. Ogni rendimento del backtest è quindi guadagnato da pesi che non potevano vederlo.

Questo è meglio di una divisione fissa (addestrare fino a una data, testare dopo) perché mette alla prova la procedura in molti momenti diversi (minimo 2 anni di storia) e imita ciò che avrebbe fatto un vero investitore.

### 14.5 Quali numeri sono quali

| Dove compare | Tipo | Come leggerlo |
|---|---|---|
| Pesi, quote di rischio, volatilità, VaR, ES, drawdown, semafori ("Numeri, limiti e profilo") | **in-sample** | descrizione del passato, ottimistica |
| Tabella "Confronta i sei metodi" | **in-sample** | differenze tra i metodi, da giudicare rispetto al rumore |
| Curve del backtest, volatilità realizzata, drawdown realizzato, costi, turnover | **out-of-sample** rispetto all'allocazione | il test onesto delle *regole*, con i limiti qui sotto |
| Scenari di stress (fase di ricerca) | finestre storiche applicate al portafoglio di oggi | cosa avrebbe perso il portafoglio nelle crisi note; non è una previsione |
| Bootstrap (fase di ricerca) | ricampionamento di blocchi di rendimenti realizzati | quanto il risultato dipende dall'ordine dei giorni visti; non crea nuovi regimi |

### 14.6 Cosa non è ancora out-of-sample (limiti noti)

- Il **budget di rischio azionario** viene risolto una volta su tutti i dati (lieve look-ahead, dichiarato nella pagina).
- **L'universo di ETF è quello di oggi**: i fondi scomparsi mancano (sopravvivenza).
- **Una sola storia**: un solo 2022, una sola crisi di tipo COVID. Da un solo percorso non si ricava un intervallo di confidenza.
- **I parametri sono in parte informati dall'intera storia** e dalla conoscenza generale dei mercati; sono stati scritti prima dei risultati del backtest, ma l'autore non è cieco al passato.
- Sul sito pubblico tutti i prezzi sono **sintetici**: il backtest mostra che la macchina funziona, non come si sono comportati i mercati.
- Il **metodo non viene scelto dalla tabella**, perché scegliere il migliore di sei su una storia rumorosa sarebbe snooping sullo stesso test out-of-sample.

L'unico test davvero pulito è il **tempo**: congelare le regole, poi eseguirle su dati che non esistono ancora (un test in avanti o "paper") e confrontare la volatilità realizzata con l'obiettivo.

### 14.7 Le fasi di ricerca (`pipeline/`)

Oltre al servizio web, il repository ha fasi numerate che testano il metodo su dati reali. Sono strumenti di ricerca; il sito ne mostra una versione distillata.

| Fase | Cosa fa |
|---|---|
| 01–03 | reperimento e pulizia dei prezzi (riparazione dei prezzi sbagliati), scelta degli ETF per criteri, rendimenti in valuta |
| 04–05 | analisi del rischio, allocazione (i sei metodi, budget per classe) |
| 06 | backtest walk-forward (sezione 13) |
| 07 | **bootstrap stazionario a blocchi**: ricampiona blocchi di circa un mese (media 21 giorni) di rendimenti realizzati, 2.000 percorsi, per vedere quanto il risultato a 10 anni dipende dalla sequenza dei giorni; mantiene la volatilità a grappoli ma non crea nuovi regimi |
| 08 | modello della copertura EUR/PLN (sezione 10.4) |
| 09–10 | modelli di VaR ed ES e i loro **backtest**: il test di Kupiec controlla che il VaR sia superato circa l'1% dei giorni; il test di Christoffersen controlla che i superamenti non siano raggruppati |
| 11 | fattori di rischio e attribuzione della varianza |
| 12 | stress test su finestre storiche (crisi dell'euro 2011, taper tantrum 2013, Cina 2015, quarto trimestre 2018, COVID 2020, 2022) |
| 13–14 | metriche di rischio aggiuntive, limiti e rapporto di monitoraggio |
| 15 | robustezza: il walk-forward viene ripetuto sette volte cambiando un'ipotesi alla volta (costo 5 o 25 bp invece di 10; margine di sostituzione 0,05 o 0,15; quota secondaria azionaria 0,10 o 0,30). Se volatilità e drawdown si muovono poco, la conclusione non dipende dall'ipotesi; la variante migliore non viene **mai** scelta |
| 16 | esportazione dello snapshot usato dal servizio |

---

## 15. Architettura

| Percorso | Contenuto |
|---|---|
| `pipeline/01…16_*.py` | fasi di ricerca numerate (dati, selezione, FX, allocazione, backtest, bootstrap, VaR/ES, fattori, stress, limiti, robustezza) |
| `src/prm/allocation` | selezione, covarianza, metodi, budget di rischio, targeting |
| `src/prm/risk` | volatilità, contributi, VaR/ES, drawdown, limiti, monitoraggio |
| `src/prm/backtest` | walk-forward, simulazione, rapporto, bootstrap, robustezza |
| `src/prm/service` | API HTTP (Starlette + pydantic v2, versione del contratto "1") e il sito statico (HTML/JS semplice, EN/IT) |
| `config/*.yaml` | ogni parametro e ogni testo: profili, limiti, questionario, spiegazioni, teoria, testi del backtest, parole delle formule |
| `docs/` | IPS (decisioni, etichette di stato), METHODOLOGY, WEB_DESIGN, guide al deploy |
| `tests/` | circa 510 test: numerici, API, JS, browser (Playwright) |

**API** (JSON senza stato, solo risultati: mai prezzi o rendimenti):

- `GET /v1/health`, `/v1/questionnaire`, `/v1/info`, `/v1/universe`
- `POST /v1/allocate` — allocazione completa, con confronto e teoria facoltativi
- `POST /v1/backtest` — backtest walk-forward per lo stesso corpo di richiesta (circa 2 s, in cache, limite di richieste più severo)
- `POST /v1/access/request`, `GET|POST /v1/access/approve`, `GET /v1/access/verify` — accesso ai dati reali

**Front end.** Nessun framework e nessun `innerHTML`: il testo viene sempre inserito come testo. I grafici sono SVG fatti a mano (`charts.js`); le formule sono LaTeX rese da una copia locale di KaTeX (uscita MathML, quindi non servono stili inline e la Content-Security-Policy resta severa). La prima schermata mostra la risposta breve; tutto il resto sta in gruppi richiudibili.

---

## 16. Sicurezza e accesso ai dati reali

- **Nessun database.** Un token di accesso è `prm1.<e-mail in base64>.<scadenza>.<tag HMAC-SHA256>`: il tag è calcolato con un segreto conservato in Secret Manager, quindi un token non si può falsificare senza il segreto, e scade dopo 24 ore (non si può revocare prima; ruotare il segreto invalida tutti i token).
- **Flusso della richiesta.** Un visitatore scrive e-mail e motivazione (≥ 20 caratteri) → il server manda al proprietario un link firmato → il link apre una pagina con un pulsante (così i programmi di scansione della posta non possono approvare aprendo un URL) → l'approvazione invia il token per e-mail. Il testo della motivazione non viene mai salvato né registrato nei log. Limiti: 5 richieste all'ora per visitatore, 40 all'ora per il sito.
- **I dati reali** vengono costruiti sul server solo quando viene presentato un token valido, usati solo per il calcolo e ricostruiti dopo 24 ore.
- **Protezioni HTTP:** CSP `default-src 'self'` (nessuno script esterno, nessuno stile inline), `nosniff`, `no-referrer`, blocco dei frame, limiti alla dimensione del corpo, limiti di richieste per IP.
- **I segreti** (password dell'app SMTP, segreto dei token) stanno in Secret Manager. **Non incollare mai una password in una chat e non salvarla in un commit.** Se una è stata esposta, va revocata e ricreata.

---

## 17. Eseguire e pubblicare

```bash
pip install -e .[dev]
PYTHONPATH=src:tests pytest -q          # tutti i test
node --test tests/js/logic.test.mjs     # logica della pagina
python -m prm.service.serve             # sito locale con dati demo
```

Il deploy su Google Cloud Run (regione `europe-central2`) è una build dal sorgente con il `Dockerfile`; i comandi esatti sono in `docs/DEPLOY_CLOUD_RUN_it.md`. Cloud Shell: `https://shell.cloud.google.com/?project=portfolio-risk-demo`.

---

## 18. Come funziona il sito (un giro guidato)

Il sito è una sola pagina con alcune viste. Niente di ciò che scrivi viene salvato: ogni richiesta porta con sé tutte le informazioni di cui ha bisogno e il server poi le dimentica (un progetto *senza stato*, stateless).

### 18.1 La pagina iniziale

- **Intestazione:** selettore di lingua **EN / IT**, un pulsante **glossario** (ogni termine spiegato) e il pulsante **avviso** (cosa è e cosa non è il progetto).
- **Banner:** uno dice che il progetto è didattico; un altro dice che i numeri vengono da **dati demo sintetici** (prezzi inventati ma realistici). La demo pubblica non mostra mai dati di mercato reali.
- **Moduli:** un breve elenco di cosa fa il sistema.
- **Dati reali:** un pulsante *"Richiedi dati reali"* apre una finestra dove scrivi perché li vuoi e inserisci un'e-mail. Se il proprietario approva, arriva un'e-mail con un **token** valido 24 ore; incollandolo nel campo del token si sbloccano i dati reali in diretta per quella sessione del browser. Il token viene controllato sul server (è firmato con un segreto e non si può falsificare) e non viene mai più mostrato.

### 18.2 Il questionario

1. **Livello.** *Principiante* (8 domande), *Intermedio* (9) o *Esperto* (12). I livelli più avanzati chiedono direttamente dei numeri (per esempio la perdita a 1 giorno che puoi tollerare, il VaR) invece di parole.
2. **Valuta e rischio di cambio.** Facoltativo (sezione 10.4).
3. **Hai già un portafoglio?** Oppure *costruirne uno nuovo* o *ne ho già uno*: si inseriscono gli importi degli ETF (fino a 20 righe) e un eventuale nuovo denaro, e il sito confronta e suggerisce gli scambi (sezione 11).
4. **Domande.** Ognuna ha un pulsante **"i"** (cosa significa il termine) e una riga **"perché lo chiediamo"** che dice quale parte del profilo cambia (rango di rischio, tetti, drawdown, valuta). Le risposte corrispondono a un **rango** 0, 1 o 2 e il profilo prende il *minimo* (sezione 4): una sola risposta prudente basta a rendere prudente il profilo. Aver bisogno dei soldi entro tre anni impone il rango 0.
5. **Avanzate.** Si può scegliere il metodo di allocazione (predefinito: risk budgeting).

### 18.3 La pagina del risultato

Dall'alto in basso:

1. **Risposta semplice.** Il profilo, i pesi e poche frasi chiare: quanto rischio, cosa può andare storto, cosa dicono i limiti. Questa scheda deve bastare da sola. Il pulsante **"Apri tutti i dettagli"** apre in una volta tutti i gruppi qui sotto (e avvia il confronto dei metodi).
2. **Scheda del backtest.** Cosa avrebbero fatto le *regole* mese per mese nel passato: crescita di 100 per il portafoglio scelto, per gli altri cinque metodi e per il benchmark 60/40; drawdown; composizione per classi nel tempo; una tabella dei sei metodi; e quattro frasi che spiegano perché questo portafoglio (sezione 13). Si carica un momento dopo il resto perché esegue l'intera simulazione walk-forward.
3. **Gruppo "Numeri, limiti e profilo".** Pesi e quote di rischio affiancati, volatilità e VaR/ES, drawdown, i **semafori** della sezione 10.2 (verde / ambra / rosso) e, per le viste non in EUR, la quota di cambio.
4. **Gruppo "Come è stato costruito, passo per passo (e la matematica)".** La stessa storia a tre livelli di profondità: *principiante* (parole), *intermedio* (formule con i numeri del tuo caso), *esperto* (derivazioni). La seconda parte è una sezione di teoria in cui ogni passo mostra la sua formula e un esempio svolto con i *tuoi* numeri.
5. **Gruppo "Confronta i sei metodi".** Si apre da solo la prima volta e calcola i sei metodi sugli stessi dati, con la differenza matematica di ciascuno, il suo punto debole e una lettura onesta della performance (cosa è rumore, sezione 13.5). Se hai inserito un portafoglio, compare anche nella tabella.
6. **Controllo del portafoglio** (solo se hai inserito delle posizioni): i tuoi pesi rispetto all'obiettivo, gli scambi da fare, il turnover, e se la banda di ribilanciamento è superata.
7. **Stampa** e **Indietro** (le risposte vengono mantenute quando torni indietro).

### 18.4 Cosa succede dietro le quinte (una richiesta)

Il browser invia le risposte a `/v1/allocate`. Il server le trasforma in un profilo, sceglie gli ETF, stima $\hat\Sigma$, risolve il budget azionario, costruisce i pesi, scala la volatilità, applica i tetti, calcola i limiti, scrive la spiegazione nella lingua scelta e restituisce **un solo JSON** che la pagina si limita a disegnare. Il backtest ha un proprio endpoint `/v1/backtest`. Limiti: un limitatore di richieste per cliente (protegge il piccolo server) e una breve cache per il backtest, in modo che cambiare lingua non lo ricalcoli. La sicurezza è severa per progetto: la pagina non contiene script inline, risorse esterne né tracciamento.

### 18.5 Cosa farne

Leggi prima la risposta semplice; apri i dettagli solo per il punto che vuoi mettere in discussione; usa il backtest per vedere **come si comportano le regole negli anni buoni e in quelli cattivi**, mai per decidere quale metodo sia "il migliore" (sezione 13.6).

---

## 19. Spiegare il progetto a un responsabile di portfolio allocation

### 19.1 La versione di un minuto

> "È un allocatore guidato dal rischio per un piccolo universo multi-asset di ETF UCITS. Le risposte del cliente diventano un numero, una volatilità obiettivo, più alcuni tetti. Stimo la matrice di covarianza con lo shrinkage di Ledoit–Wolf, divido il budget di rischio tra azioni, obbligazioni e beni reali, e risolvo per i pesi long-only i cui **contributi al rischio** corrispondono a quel budget (risk budgeting, formulazione convessa di Spinu). Poi scalo alla volatilità obiettivo con un ETF di liquidità, quindi senza leva. Non prevedo mai i rendimenti. Tutto viene controllato con limiti a semaforo e con un backtest walk-forward con costi, che uso per capire il comportamento, non per scegliere il metodo, perché un confronto a sei su una sola storia è per lo più rumore."

### 19.2 La storia in sei passi (con l'equazione da citare)

| # | Passo | Cosa dici | Equazione chiave |
|---|---|---|---|
| 1 | Profilo | Risposte → ranghi → vince il rango *più prudente*; il profilo fissa la volatilità obiettivo $\sigma^*$, il tetto azionario, il tetto per ETF e i livelli di drawdown. Dati di un esperto: si usano $\sigma_{\text{VaR}},\sigma_{DD}$ e il minimo. | $\sigma_{\text{VaR}}=\text{VaR}_{1d}\sqrt{252}/2.326,\ \ \sigma_{DD}=\lvert D\rvert/1.8$ |
| 2 | Universo | Pochi ETF distinti per classe: cluster a correlazione 0,90, un medoide ciascuno, poi diversificazione maximin. | $i^\star=\arg\min_{i\notin S}\max_{j\in S}\rho_{ij}$ |
| 3 | Modello di rischio | La covarianza campionaria è rumorosa; la si restringe verso un'identità scalata. | $\hat\Sigma=(1-\delta)S+\delta\mu I$ |
| 4 | Pesi | Si scelgono quote di rischio, non quote di denaro: i pesi i cui contributi al rischio uguagliano il budget. | $\min_{w>0}\tfrac12w^\top\Sigma w-\sum_ib_i\ln w_i$ |
| 5 | Rischio obiettivo | Si mescolano i pesi rischiosi $w_r$ con l'ETF di liquidità finché la volatilità raggiunge $\sigma^*$; se non si può, lo si dice. | $w(k)=k\,w_r+(1-k)e_c$, il $k$ più grande con $\sigma(k)\le\sigma^*$ |
| 6 | Controllo | Semafori, drawdown, VaR/ES, quota FX, e un backtest walk-forward con costi di 10 bp. | $RC_i=\dfrac{w_i(\Sigma w)_i}{\sigma_p}$ |

### 19.3 Le dieci idee da conoscere a memoria

1. **La diversificazione è una disuguaglianza.** $\sigma_p^2=\sum_{ij}w_iw_j\rho_{ij}\sigma_i\sigma_j\le(\sum_iw_i\sigma_i)^2$, con uguaglianza solo quando tutte le $\rho=1$.
2. **Il peso in denaro non è il peso in rischio.** Il teorema di Eulero sulla funzione omogenea di grado 1 $\sigma_p(w)$ dà $\sum_iRC_i=\sigma_p$. Una posizione del 10% in un'attività volatile può portare il 40% del rischio.
3. **La risk parity è un caso speciale del risk budgeting** con $b_i=1/n$; la volatilità inversa la uguaglia solo quando tutte le correlazioni sono uguali.
4. **Perché la formulazione con barriera logaritmica.** L'obiettivo è strettamente convesso (Hessiana $\Sigma+\operatorname{diag}(b_i/w_i^2)\succ0$), quindi la soluzione è unica e un risolutore standard la trova; all'ottimo $w_i(\Sigma w)_i=b_i$.
5. **L'errore di stima sta in $\mu$, non in $\Sigma$.** L'errore standard di un rendimento medio è $\sigma/\sqrt T$ (4,7 punti per $\sigma=15\%,\ T=10$ anni), quindi la media–varianza amplifica il rumore. Per questo i rendimenti non vengono previsti.
6. **Lo shrinkage è un compromesso bias–varianza.** $S$ è corretta ma rumorosa; il target $\mu I$ è distorto ma stabile; Ledoit–Wolf sceglie $\delta$ dai dati e garantisce una matrice definita positiva.
7. **Volatility targeting senza leva.** Se anche il 100% di attività rischiose è sotto l'obiettivo, il sito segnala "sotto l'obiettivo" invece di prendere a prestito.
8. **Il VaR è un quantile, l'ES una media oltre di esso.** L'ES è coerente (sub-additivo); il VaR gaussiano $z_{0.99}\sigma/\sqrt{252}$ sottostima le code perché i rendimenti hanno code spesse e la volatilità si raggruppa.
9. **Walk-forward significa nessun look-ahead nell'allocazione:** a ogni fine mese si usano solo dati passati e tutta la procedura si ripete. Si dichiarano due lievi eccezioni: il budget azionario risolto una volta, e l'universo di ETF di oggi (sopravvivenza).
10. **Data snooping.** Con $N$ metodi uguali il migliore osservato batte gli altri di circa $\operatorname{SE}\cdot m_N$ per pura fortuna; per questo il metodo è fissato in anticipo (registro delle decisioni), mai scelto dalla tabella.

### 19.4 Domande che un responsabile probabilmente farà, e risposte oneste

**Perché non media–varianza o Black–Litterman?** Perché gli ingressi per $\mu$ sono l'anello più debole (idea 5). Black–Litterman è un'estensione naturale se esistono opinioni esplicite; la struttura (un modello di rischio più una piccola inclinazione) lo permette, ma non è nella versione attuale.

**Perché risk budgeting e non minimo varianza?** Il minimo varianza inverte $\Sigma$; un errore $\varepsilon$ in $\Sigma$ diventa circa $\kappa(\Sigma)\varepsilon$ nei pesi ($\kappa$ = numero di condizionamento), quindi è instabile e finisce sui tetti. Il risk budgeting mantiene inoltre il rischio di ogni classe dove l'ha deciso l'investitore.

**Perché un budget di rischio azionario fisso al 60%?** È un parametro pianificato, scritto prima di guardare i risultati. Per i profili a rischio più alto il codice lo alza, per bisezione, solo quanto serve a raggiungere la volatilità obiettivo, usando solo le covarianze. È una scelta di politica, non un ottimo, e lo dice.

**L'obiettivo di volatilità è onesto?** È sulla covarianza *in-sample*, cioè ottimistica. Il backtest mostra la volatilità realizzata rispetto all'obiettivo fuori dal campione.

**E le correlazioni che salgono in una crisi?** Una sola matrice di covarianza non modella i regimi. Le attenuazioni nel progetto: lo shrinkage, i limiti di drawdown e VaR, gli scenari di stress storici, e il fatto che la correlazione obbligazioni–azioni *non* è supposta negativa: è stimata dai dati, quindi un periodo come il 2022 (quando sono scese entrambe) vi comparirebbe. Un modello a regimi è un'estensione possibile, non una pretesa.

**Perché solo posizioni lunghe e nessuna leva?** Contesto UCITS per investitori privati e trasparenza; rende anche il targeting limitato e spiegabile. Il costo è che obiettivi alti possono essere irraggiungibili, cosa che il sito segnala.

**Come si gestiscono costi e ribilanciamento?** Costo proporzionale di 10 bp per scambio, decisioni mensili, una banda di ribilanciamento perché le piccole derive non vengano scambiate, un margine di sostituzione del 10% prima di cambiare un ETF, e ribilanciamento di soli acquisti quando arriva nuovo denaro.

**Perché confrontare con il 60/40?** È il benchmark semplice standard; il confronto è giudicato rispetto a un livello di rumore $\sigma/\sqrt T$, di solito più grande dello scarto.

**Come entra la valuta?** I numeri sono in EUR per impostazione predefinita; PLN o USD è una vista con $1+r=(1+r_{\text{EUR}})(1+r_{fx})$, la varianza si divide esattamente in parte locale e parte FX (sezione 10.3), e la copertura facoltativa è un modello con rapporto $h$ e costo $c$ (sezione 10.4).

**Cosa miglioreresti per primo?** Dati migliori (la demo è sintetica e i dati reali gratuiti hanno buchi), un livello di regimi o previsione della volatilità (GARCH/EWMA con mano leggera), l'ottimizzazione del CVaR, un modello dei costi di transazione con impatto sul mercato, e test out-of-sample su più di una storia.

### 19.5 Cosa non affermare

- Non che "batte il mercato": niente è ottimizzato per il rendimento.
- Non che i numeri di rischio siano previsioni: sono storici, in-sample.
- Non che la copertura sia negoziabile così come modellata.
- Non che i numeri della demo siano reali: sono sintetici.
- Non che il backtest abbia scelto il metodo: il metodo è stato fissato prima.

---

## 20. Glossario

| Termine | Significato |
|---|---|
| ETF / UCITS | fondo quotato in Borsa / quadro normativo europeo per i fondi |
| Volatilità | deviazione standard dei rendimenti, annualizzata con $\sqrt{252}$ |
| Covarianza, correlazione | movimento congiunto di due rendimenti; $\rho_{ij}=\Sigma_{ij}/(\sigma_i\sigma_j)$ |
| Shrinkage | spingere una stima rumorosa verso un target semplice per ridurre l'errore di stima |
| Contributo / quota di rischio | $w_i(\Sigma w)_i/\sigma_p$ e la sua frazione del rischio totale |
| Risk budgeting / parity | allocare il rischio (non il denaro) per quote prescritte / quote uguali |
| VaR / ES | quantile della perdita / perdita media oltre di esso |
| Drawdown | calo rispetto al massimo precedente |
| Walk-forward | ripetere l'intera procedura a ogni data usando solo dati passati |
| In-sample | calcolato sui dati che hanno anche costruito il portafoglio |
| Out-of-sample | misurato su dati che non hanno partecipato alla costruzione della regola (per le serie storiche: dati dopo il periodo di addestramento) |
| Overfitting | adattare una regola al rumore di una sola storia, in modo che fallisca su dati nuovi |
| Parametro congelato | una scelta fissata e scritta prima di vedere i risultati che potrebbe influenzare |
| IPS | Investment Policy Statement: orizzonte, rischio obiettivo, calo massimo, regole di ribilanciamento e registro delle decisioni |
| Tracking difference | differenza tra il rendimento di un ETF e quello del suo indice |
| TER | costo annuo di un fondo, in percentuale del suo valore |
| ETF ad accumulazione | un ETF che reinveste i dividendi invece di pagarli |
| Rapporto di copertura | quota del movimento di cambio che viene annullata da una copertura |
| Look-ahead | usare per errore informazioni del futuro |
| Data snooping | provare molte cose sugli stessi dati e fidarsi del migliore |
| Sopravvivenza (survivorship) | vedere solo i fondi che esistono ancora |
| Turnover | quota del portafoglio venduta (che cambia di mano) |
| 60/40 | benchmark: 60% azioni, 40% obbligazioni |

**Riferimenti.** Ledoit & Wolf (2004), *A well-conditioned estimator for large-dimensional covariance matrices*. Spinu (2013), *An algorithm for computing risk parity weights*. Maillard, Roncalli & Teïletche (2010), *The properties of equally weighted risk contribution portfolios*. López de Prado (2016), *Building diversification portfolios that outperform out of sample* (HRP). Michaud (1989), *The Markowitz optimization enigma*. Kupiec (1995); Christoffersen (1998) sui backtest del VaR.

---

# Appendici

Le appendici sono materiale di riferimento: dove si trova ogni parte del codice (A), ogni file di configurazione e ogni parametro (B), gli strumenti tecnici di rischio delle fasi di ricerca (C), e il registro delle decisioni (D). Permettono di leggere, una volta, un cenno a tutto ciò che c'è nel progetto; chiedi di qualsiasi voce per approfondirla.

## Appendice A. Mappa del codice: cosa fa ogni file

Il repository ha due lati che condividono la stessa matematica. Il **servizio web** (`src/prm/service`, `static/`) risponde a una richiesta alla volta, in **EUR** per impostazione predefinita, con i profili di `config/profiles_eur.yaml`. La **pipeline di ricerca** (`pipeline/01…16`) è nata prima per il caso personale del proprietario (un investitore polacco che misura in **PLN**, IPS in `docs/IPS.md`, profilo in `config/profiles.yaml` con volatilità 8–10%). Entrambi chiamano la stessa libreria `src/prm`. Le tabelle indicano, per ogni file, cosa fa, le sue funzioni pubbliche principali e la sezione di questa guida che ne spiega la matematica.

### A.1 `src/prm/allocation` — dalle regole ai pesi

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `budgets.py` | Budget di rischio per classe di investimento. | `asset_budgets` | 8.3 |
| `build.py` | Una allocazione, dai dati ai pesi: sceglie gli ETF, distribuisce il budget di rischio, esegue ogni metodo. | `AllocationError`, `Allocation`, `estimate_cov`, `raw_weights`, `allocate`, `build_meta`, `equity_budget_curve`, `solve_equity_budget`, `smallest_budget_reaching_target` | 2, 9.1 |
| `choose.py` | Scelta degli ETF dentro ogni classe, basata su regole. | `ChoiceRules`, `eligibility`, `choose_etfs` | 5.4 |
| `spec.py` | Legge `config/portfolio.yaml`: budget di rischio per classe, quanti ETF per classe, le regole di scelta, lo stimatore. | `PortfolioSpec`, `load_portfolio` | App. B |
| `targeting.py` | Volatility targeting e limiti del portafoglio. | `portfolio_vol`, `scale_to_target_vol`, `enforce_limits` | 9 |
| `weights.py` | Metodi per trovare i pesi. Ognuno riceve la matrice di covarianza degli ETF RISCHIOSI e restituisce i pesi. | `equal_weight`, `inverse_vol`, `risk_parity`, `risk_budget`, `min_variance`, `hrp`, `cap_weights` | 8 |

### A.2 `src/prm/backtest` — walk-forward, simulazione, bootstrap, robustezza

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `bootstrap.py` | Bootstrap stazionario a blocchi dei rendimenti realizzati della strategia. | `BootstrapSettings`, `load_bootstrap`, `stationary_indices`, `path_metrics`, `run_bootstrap`, `summarise_paths`, `paired_difference`, `threshold_grid` | 14.7, App. C |
| `engine.py` | Motore walk-forward: a ogni fine mese l'intera allocazione viene rifatta con i dati disponibili fino a quel giorno. | `WalkForward`, `month_ends`, `history_years_asof`, `walk_forward` | 13.1 |
| `report.py` | Numeri di sintesi di una strategia simulata. | `longest_underwater_years`, `summarise` | 13.3 |
| `robustness.py` | Controlli di robustezza del backtest: LO STESSO walk-forward rieseguito cambiando UN'impostazione alla volta. | `Variant`, `apply_variant`, `run_variant`, `spread`, `excess_over_benchmark` | 14.7 |
| `settings.py` | Legge `config/backtest.yaml`. | `BacktestSettings`, `load_backtest` | App. B |
| `simulate.py` | Simulazione del portafoglio con versamenti mensili, una banda di ribilanciamento e costi di transazione. | `SimResult`, `simulate`, `irr` | 13.2 |

### A.3 `src/prm/data` — prezzi, cache, qualità, universo

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `cache.py` | Cache locale dei prezzi scaricati. | `safe_name`, `cache_path`, `write_cache`, `read_cache`, `is_fresh`, `load_or_fetch`, `load_currency` | 3 |
| `cleaning.py` | Riparazioni dichiarate di singoli prezzi sbagliati. | `repair_bad_prints` | 3 |
| `quality.py` | Controlli di qualità dei dati sulle tabelle di prezzi giornalieri. | `Issue`, `QualityReport`, `check_prices` | 3 |
| `sources.py` | Fonti dei prezzi. | `standardise_frame`, `PriceSource`, `YahooSource` | 3 |
| `universe.py` | Carica l'universo di ETF da `config/universe_candidates.yaml`. | `Asset`, `load_universe` | 5.3 |

### A.4 `src/prm/fx` — tassi di cambio, rendimenti PLN/EUR, modello di copertura

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `hedge.py` | Modello di una copertura EUR/PLN per un investitore in PLN che detiene ETF quotati in EUR. | `HedgeConfigError`, `load_hedge_config`, `fx_component`, `daily_net_carry`, `hedge_ratios`, `hedged_pln_returns`, `hedge_effect`, `hedge_site` | 10.4 |
| `nbp.py` | Tassi di cambio della banca centrale polacca (NBP), tabella A. | `windows`, `parse_rates`, `NbpSource`, `cache_path`, `load_rates` | 10.3 |
| `returns.py` | Converte i prezzi in PLN e divide il rendimento in PLN in una parte locale e una parte di valuta. | `align_fx`, `decompose`, `fx_variance_share`, `summarise`, `simple_from_log` | 10.3 |

### A.5 `src/prm/risk` — misure di rischio

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `contributions.py` | Contributi al rischio: di quanto rischio del portafoglio è responsabile ogni attività. | `portfolio_vol`, `risk_contributions`, `fx_variance_share` | 7.2 |
| `covariance.py` | Stimatori della matrice di covarianza. | `sample_cov`, `ewma_cov`, `ledoit_wolf`, `annualise`, `to_correlation`, `common_window` | 6 |
| `extra_metrics.py` | Altre metriche di rischio. Perdite e profondità dei drawdown sono numeri POSITIVI. | `drawdown_depths`, `dar_cdar`, `ulcer_index`, `diversification_ratio`, `effective_risk_bets`, `component_es`, `stress_correlation` | App. C |
| `factors.py` | Sensibilità del portafoglio ai fattori di rischio: le "greche" di un portafoglio lineare. | `FactorConfigError`, `load_factor_config`, `build_factors`, `ols`, `variance_attribution`, `sensitivities`, `rolling_beta` | App. C |
| `limits.py` | Struttura dei limiti di rischio: un limite è una regola su un numero che la pipeline calcola già. | `LimitsConfigError`, `Limit`, `load_limits`, `evaluate`, `drawdown_status`, `zone_status`, `worst_status` | 10.2 |
| `metrics.py` | Metriche di rischio di una serie di rendimenti (rendimenti semplici giornalieri, in PLN). | `annual_return`, `annual_vol`, `drawdown_series`, `max_drawdown`, `hist_var_es`, `gaussian_var_es`, `summarise_returns` | 10.1 |
| `monitor.py` | Rapporto di monitoraggio: affianca i numeri delle fasi precedenti ai limiti. | `current_drawdown`, `class_risk_gap`, `build_checks`, `render_markdown` | 14.7 |
| `stress.py` | Scenari di stress storici: cosa ha fatto ogni attività, in PLN, durante un episodio di mercato noto. | `load_scenarios`, `scenario_return`, `stress_table` | App. C |
| `stress_tests.py` | Stress test di un portafoglio attraverso i suoi fattori di rischio. | `StressConfigError`, `load_hypothetical`, `direct_historical`, `factor_moves`, `apply_shocks`, `reverse_stress` | App. C |
| `usd.py` | Esposizione nascosta al dollaro degli ETF quotati in EUR. | `usd_in_eur`, `usd_beta` | App. C |
| `var_backtest.py` | Backtest delle previsioni di VaR / ES a 1 giorno. | `rolling_forecasts`, `kupiec_pof`, `christoffersen_independence`, `conditional_coverage`, `traffic_light`, `es_checks`, `tick_loss`, `backtest_model` | App. C |
| `var_models.py` | VaR ed Expected Shortfall a 1 giorno con modelli che guardano la volatilità di OGGI. | `ewma_sigma`, `garch11_fit`, `normal_var_es`, `student_var_es`, `fit_student_df`, `fhs_var_es`, `simulate_returns`, `mc_var_es` | App. C |

### A.6 `src/prm/selection` — classifica degli ETF per criteri

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `selector.py` | Sceglie il miglior candidato di ogni categoria, usando SOLO CRITERI. | `Candidate`, `build_candidates`, `exclusion_reason`, `rank_key`, `select_per_category`, `explain_choice`, `high_correlation_pairs` | 5.4 |

### A.7 `src/prm/service` — il servizio web

| File | Cosa fa | Funzioni / classi principali | Guida |
|---|---|---|---|
| `access.py` | Accesso ai dati reali su richiesta, senza database. | `Mailer`, `SmtpMailer`, `AccessManager` | 16 |
| `allocate.py` | Una richiesta → una risposta di allocazione. Nessun codice web, nessun download di dati: i data frame vengono iniettati. | `fx_bound`, `EngineData`, `ServiceContext`, `questionnaire_for`, `usd_returns`, `base_returns`, `allocate_request` | 2 |
| `api.py` | Livello HTTP (Starlette, la base di FastAPI): sottile, tutto ciò che conta avviene in prm.service.allocate. | `create_app` | 15, 18.4 |
| `backtest.py` | Backtest del portafoglio scelto da una richiesta: walk-forward sulla storia, stesse regole dell'allocazione. | `load_text`, `run_backtest` | 13 |
| `check.py` | Controlla un portafoglio esistente (quanto è lontano dal modello, come ribilanciare) e confronta i metodi di allocazione. | `load_check_texts`, `money`, `universe`, `validate_holdings`, `classes_of`, `stats`, `metrics_out`, `window_info`, `build_check` … | 11 |
| `demo.py` | Dati sintetici per il sito demo: permettono al sito di funzionare, e di essere testato, senza alcun dato di mercato. | `make_demo_engine` | 3 |
| `errors.py` | Errori del livello di servizio: un codice per le macchine, un messaggio già nella lingua dell'utente. | `ServiceError` | 15 |
| `explain.py` | La spiegazione finale di un risultato: come è stato costruito il portafoglio, a tre livelli e in due lingue. | `load_explanation`, `placeholders`, `render`, `limit_basis`, `limit_note`, `outside_note`, `load_theory`, `translate_formula`, `theory_placeholders` … | 18.3 |
| `info.py` | Testi dei pulsanti info (config/info.yaml), in ogni lingua. | `load_info`, `info_for` | 18.2 |
| `live.py` | Dati reali scaricati dal server stesso, quando li chiede chi ha un token. | `run_pipeline`, `StaticReal`, `LiveReal` | 16 |
| `mapping.py` | Risposte → Profilo. Vince la risposta più prudente; i numeri di un esperto vengono tradotti e limitati. | `Mapped`, `band_rank`, `var_to_vol`, `map_answers` | 4 |
| `questionnaire.py` | Questionario adattivo e bilingue: caricamento, descrizione per l'interfaccia, validazione delle risposte. | `Questionnaire`, `load_questionnaire`, `describe`, `validate_answers` | 4, 18.2 |
| `schemas.py` | Contratto JSON v1 (pydantic). Gli stessi modelli genereranno la documentazione OpenAPI dell'API. | `Options`, `Holding`, `AllocateRequest`, `ProfileOut`, `WeightOut`, `RiskOut`, `LimitOut`, `LimitBasisOut`, `ExplanationStep` … | 15 |
| `serve.py` | Avvia il sito. | `build_from_env`, `main` | 17 |
| `snapshot.py` | Snapshot dei dati: ciò che legge l'API. Scritto dalla pipeline del proprietario, letto all'avvio, mai inviato agli utenti. | `SnapshotError`, `export_snapshot`, `load_snapshot`, `age_days` | 15 |
| `tokens.py` | Token d'invito: il proprietario ne crea uno per ogni persona invitata; il file conserva solo gli hash (un file trapelato non dà accesso). | `TokenStore`, `RateLimiter`, `main` | 16 |

Inoltre in `src/prm`: `config.py` (carica e valida `profiles.yaml` e `settings.yaml`; un `Profile` è congelato, cioè non si può modificare durante l'esecuzione).

### A.8 `pipeline/` — le sedici fasi di ricerca

Si eseguono in ordine; ognuna legge i file scritti dalle precedenti (tutti in `data/processed/`, non salvati in git).

| Fase | Scopo | Legge → scrive (principali) |
|---|---|---|
| `01_sourcing` | Reperisce i prezzi giornalieri di ogni attività con un simbolo confermato ed esegue i controlli di qualità. | `config/universe_candidates.yaml`, `config/settings.yaml` → `prices_adj_close.csv`, `quality_report.csv` |
| `02_selection` | Sceglie UN ETF per categoria, solo per criteri (mai per performance). | universo, `quality_report.csv` → `selection.csv`, `selected_assets.csv`, `prices_selected.csv` |
| `03_fx_returns` | Tassi di cambio in PLN (NBP) e rendimenti in PLN. | `prices_selected.csv`, `quality_report.csv` → `usdpln.csv`, `fx_rates.csv`, `returns_local.csv`, `returns_pln.csv`, `fx_decomposition.csv` |
| `04_risk_analysis` | Analisi del rischio degli ETF scelti, in PLN (misura soltanto, non sceglie nulla). | `returns_pln.csv`, `returns_local.csv`, `fx_rates.csv`, `fx_decomposition.csv` → `risk_summary.csv`, `correlation.csv`, `cov_sample.csv`, `cov_ewma.csv`, `cov_ledoit_wolf.csv`, `stress_scenarios.csv` |
| `05_allocation` | Metodi di allocazione con lo STESSO obiettivo di volatilità e gli STESSI limiti. | rendimenti, `selection.csv`, `config/portfolio.yaml`, `config/profiles.yaml` → `etf_choice.csv`, `allocation_weights.csv`, `allocation_summary.csv`, `allocation_risk_shares.csv` |
| `06_backtest` | Backtest walk-forward con versamenti mensili, banda di ribilanciamento e costi. | come la fase 05, più `config/backtest.yaml` → `backtest_summary_full.csv`, `backtest_summary_common.csv`, `backtest_returns.csv`, `backtest_returns_full.csv`, `backtest_choices.csv`, `backtest_weights.csv` |
| `07_bootstrap` | Bootstrap stazionario a blocchi dei rendimenti del backtest. | `backtest_returns_full.csv`, `config/bootstrap.yaml` → `bootstrap_summary.csv`, `bootstrap_paired.csv`, `bootstrap_sensitivity.csv`, `bootstrap_threshold_grid.csv` |
| `08_fx_hedge` | Cosa farebbe al portafoglio una copertura EUR/PLN? | rendimenti, `selection.csv`, `config/fx_hedge.yaml` → `fx_hedge_summary.csv`, `fx_hedge_assets.csv` |
| `09_market_risk` | VaR ed ES del portafoglio allocato con più modelli. | `allocation_weights.csv`, `returns_pln.csv` → `market_risk_var.csv` |
| `10_var_backtest` | Backtest dei modelli di VaR / ES. | `backtest_returns_full.csv` (oppure pesi e rendimenti) → `var_backtest.csv` |
| `11_risk_factors` | Sensibilità ai fattori di rischio del portafoglio allocato. | pesi, rendimenti, `config/risk_factors.yaml` → `risk_factors.csv`, `risk_factors_rolling.csv` |
| `12_stress` | Stress test del portafoglio allocato. | pesi, rendimenti, `config/risk_factors.yaml`, `config/scenarios.yaml`, `config/stress_hypothetical.yaml` → `stress_historical.csv`, `stress_hypothetical.csv`, `stress_reverse.csv` |
| `13_risk_extras` | Altre metriche di rischio del portafoglio allocato (DaR, CDaR, Ulcer index, rapporto di diversificazione, scommesse di rischio effettive, ES per componente). | pesi, rendimenti, `config/risk_factors.yaml` → `risk_extras_summary.csv`, `risk_extras_assets.csv` |
| `14_report` | Rapporto di monitoraggio: i numeri delle fasi precedenti contro i limiti di rischio. | riepiloghi delle fasi 05, 06, 09, 10, 12, `config/limits.yaml` → `report_<profile>.md`, `report_<profile>.csv` |
| `15_robustness` | Robustezza del backtest: lo stesso walk-forward con un'ipotesi cambiata alla volta (7 varianti fissate in anticipo). | gli stessi file della fase 06 → `robustness.csv` |
| `16_export_snapshot` | Esporta lo snapshot dei dati letto dall'API web. | `returns_pln.csv`, `returns_local.csv`, `selection.csv` → cartella `snapshot/` (ignorata da git e MAI servita) |

### A.9 `src/prm/service/static/` — la pagina web

| File | Ruolo |
|---|---|
| `index.html` | la pagina unica: viste (iniziale, modulo, risultato, glossario), nessuno script o stile inline (Content-Security-Policy severa) |
| `app.js` | la logica della pagina: disegna il questionario, chiama l'API, disegna il risultato (scheda semplice, backtest, gruppi richiudibili), finestra info, finestra di accesso |
| `logic.js` | funzioni pure senza DOM (lettura dei numeri, conversione percentuale/frazione, validazione), testate con Node |
| `charts.js` | grafici SVG fatti a mano: linee, aree impilate, barre divise, barre accoppiate |
| `i18n.js` | le stringhe dell'interfaccia in inglese e italiano |
| `style.css` | impaginazione e colori (modalità chiara e scura) |
| `vendor/katex/` | copia locale di KaTeX 0.19.1 che disegna le formule (nessun server esterno) |

### A.10 `tests/` — cosa viene testato

Circa 530 test automatici (`PYTHONPATH=src:tests python -m pytest tests`, più `node --test tests/js`). Usano dati sintetici con semi fissi e nessuna rete. I test del browser guidano un vero Chromium con Playwright contro la vera API.

| File di test | Cosa copre |
|---|---|
| `test_access.py` | Accesso ai dati reali su richiesta: link firmati e token, e-mail, quale insieme di dati sblocca un token. Nessuna rete (finto invio di posta). |
| `test_allocation.py` | Test di prm.allocation (pesi, targeting, specifica) e della fase 05. Nessuna rete. |
| `test_api.py` | Test del livello HTTP e dei flussi che esegue la pagina web. Dati demo sintetici, nessuna rete, nessun browser. |
| `test_backtest.py` | Test di prm.backtest (simulazione, motore walk-forward) e della fase 06. Nessuna rete. |
| `test_backtest_service.py` | La sezione backtest del sito: POST /v1/backtest sul mercato demo sintetico. Nessuna rete. |
| `test_bootstrap.py` | Test di prm.backtest.bootstrap e della fase 07. Nessuna rete. |
| `test_check_compare.py` | Controllo del portafoglio e confronto dei metodi. |
| `test_choose.py` | Test della scelta degli ETF basata su regole (prm.allocation.choose). |
| `test_cleaning.py` | Test di prm.data.cleaning e del campo bad_prints del file dell'universo. |
| `test_config.py` | Test di prm.config. |
| `test_currency_hedge.py` | Risposte sulla valuta (decisione 60): base_currency e fx_hedge, entrambe facoltative, sul mercato demo sintetico. |
| `test_deploy_files.py` | Il container non deve mai contenere dati di mercato, token o segreti. |
| `test_explanation.py` | Le nuove domande (fissano limiti e si spiegano da sole) e la spiegazione finale a tre livelli. |
| `test_extra_metrics.py` | Test di prm.risk.extra_metrics e della fase 13 (dati sintetici). |
| `test_factors.py` | Test di prm.risk.factors e della fase 11 (dati sintetici). |
| `test_fx.py` | Test di prm.fx (tassi NBP, rendimenti PLN) e della fase 03. Nessuna rete. |
| `test_hedge.py` | Test di prm.fx.hedge (dati sintetici, nessuna rete). |
| `test_info.py` | I testi info: ogni scelta offerta dal sito deve avere una voce onesta di pro / ipotesi / contro in entrambe le lingue. |
| `test_js.py` | Esegue i test JavaScript della logica della pagina (node --test). Saltato se Node non è installato. |
| `test_limits.py` | Test di prm.risk.limits (e della fase 14 in test_report.py). |
| `test_monitor.py` | Test di prm.risk.monitor (logica della fase 14) con piccole tabelle sintetiche. |
| `test_pipeline_01.py` | Test end-to-end della fase 01 con una fonte finta (nessuna rete). |
| `test_quality.py` | Test di prm.data.quality (dati sintetici, nessuna rete). |
| `test_risk.py` | Test di prm.risk (metriche, covarianza, contributi, stress, beta del dollaro) e della fase 04. Nessuna rete. |
| `test_robustness.py` | Test di prm.backtest.robustness con il mondo sintetico di test_backtest. |
| `test_selection.py` | Test di prm.selection.selector e della fase 02 (dati sintetici, nessuna rete). |
| `test_service.py` | Test di prm.service: questionario, risposte → profilo, una allocazione come risposta pronta per il JSON. Dati sintetici, nessuna rete. |
| `test_site_guard.py` | Guardie sui sorgenti della pagina: ogni argomento info usato dalla pagina esiste, i testi esistono in entrambe le lingue, le categorie hanno un titolo. |
| `test_snapshot_tokens.py` | Esportazione / caricamento / età dello snapshot, token d'invito e limitatore di richieste. |
| `test_sources_cache.py` | Test di prm.data.sources e prm.data.cache (nessuna rete: yfinance è simulato). |
| `test_stress_tests.py` | Test di prm.risk.stress_tests e della fase 12 (dati sintetici). |
| `test_ui_browser.py` | Test end-to-end della pagina web in un vero browser (Playwright + Chromium) contro la vera API con dati demo. |
| `test_universe.py` | Test di prm.data.universe. |
| `test_var_backtest.py` | Test di prm.risk.var_backtest (dati sintetici, semi fissi). |
| `test_var_models.py` | Test di prm.risk.var_models (dati sintetici, semi fissi). |

---

## Appendice B. Riferimento della configurazione: ogni file in `config/`

Ogni numero che è una *scelta* vive qui, con un commento che dice perché. Etichette di stato nei commenti: `[DECIDED]` confermato dal proprietario, `[PROPOSED]` scritto in attesa di conferma, `[CALIBRATE]` un'ipotesi da controllare, `[ASSUMPTION]` non sono dati di mercato. Cambiare un valore dopo aver visto i risultati richiede una motivazione in `docs/IPS.md` (sezione 14.2).

### B.1 File dei parametri

#### `config/portfolio.yaml`

**Budget di rischio per classe e regole di scelta** (pipeline di ricerca e servizio). Azioni 60 / obbligazioni 28 / beni reali 12 del *rischio*; al massimo 2+2+1 ETF; quote del secondo ETF; soglie di selezione; stimatore della covarianza.

| Chiave | Valore | Significato |
|---|---|---|
| `allocation.class_budgets` | {equity: 0.60, bond: 0.28, real: 0.12} | quota del RISCHIO del portafoglio (non del denaro) portata da ogni classe: azioni, obbligazioni, beni reali |
| `allocation.max_etfs` | {equity: 2, bond: 2, real: 1} | numero massimo di ETF per classe |
| `allocation.secondary_share` | {equity: 0.20, bond: 0.30} | quota del budget di una classe data al suo secondo ETF (il primo, il più rappresentativo, tiene il resto) |
| `allocation.benchmark_60_40` | {equity: allworld_vanguard, bond: eur_govt_bond} | fondi del benchmark 60/40 della pipeline di ricerca |
| `allocation.benchmark_60_40_long` | {equity: world_xtrackers, bond: eur_govt_bond} | fondi più vecchi per un benchmark 60/40 con storia più lunga |
| `allocation.selection.rho_max` | 0.90 | correlazione oltre la quale due ETF contano come la stessa esposizione: si tiene solo l'ETF più centrale |
| `allocation.selection.min_overlap_days` | 500 | giorni in comune necessari per misurare la somiglianza |
| `allocation.selection.min_history_years` | 5 | anni minimi di storia per essere idonei (come il criterio della fase 02) |
| `allocation.selection.currency` | EUR | valuta di quotazione richiesta (decisione IPS 23) |
| `allocation.selection.switch_margin` | 0.10 | un ETF già in portafoglio è sostituito solo se lo sfidante è migliore di oltre questo margine: regola di stabilità (decisione IPS 34) |
| `allocation.covariance` | ledoit_wolf | stimatore della covarianza: sample, ewma o ledoit_wolf (predefinito); dichiarato in anticipo, non regolato |
| `allocation.ewma_lambda` | 0.94 | decadimento dello stimatore EWMA (valore RiskMetrics per dati giornalieri) |

#### `config/profiles_eur.yaml`

**Profili di riferimento del servizio web**, tutti i numeri in EUR (prudente, equilibrato, dinamico).

| Chiave | Valore | Significato |
|---|---|---|
| `profiles.prudent.target_vol` | 0.05 | volatilità annua a cui si scala il portafoglio (nessuna leva); EUR; circa 30% azioni, il resto obbligazioni e liquidità |
| `profiles.prudent.dd_alert` | -0.07 | drawdown che fa scattare un'occhiata, mai uno scambio |
| `profiles.prudent.dd_review` | -0.12 | drawdown che fa scattare una revisione formale dell'IPS |
| `profiles.prudent.max_weight_per_etf` | 0.40 | tetto al peso di un ETF (l'ETF di liquidità è esente) |
| `profiles.prudent.equity_cap` | 0.30 | tetto al peso azionario totale |
| `profiles.prudent.rebalance_band_pp` | 0.05 | si ribilancia solo se qualche peso è più lontano di così dall'obiettivo (punti percentuali) |
| `profiles.prudent.stop_contributing_dd` | -0.12 | drawdown al quale l'investitore smetterebbe di aggiungere denaro (limite comportamentale) |
| `profiles.balanced.target_vol` | 0.075 | volatilità annua a cui si scala il portafoglio (nessuna leva); EUR; circa 50% azioni |
| `profiles.balanced.dd_alert` | -0.12 | drawdown che fa scattare un'occhiata, mai uno scambio |
| `profiles.balanced.dd_review` | -0.20 | drawdown che fa scattare una revisione formale dell'IPS |
| `profiles.balanced.max_weight_per_etf` | 0.40 | tetto al peso di un ETF (l'ETF di liquidità è esente) |
| `profiles.balanced.equity_cap` | 0.60 | tetto al peso azionario totale |
| `profiles.balanced.rebalance_band_pp` | 0.05 | si ribilancia solo se qualche peso è più lontano di così dall'obiettivo (punti percentuali) |
| `profiles.balanced.stop_contributing_dd` | -0.20 | drawdown al quale l'investitore smetterebbe di aggiungere denaro (limite comportamentale) |
| `profiles.dynamic.target_vol` | 0.10 | volatilità annua a cui si scala il portafoglio (nessuna leva); EUR; circa 70% azioni |
| `profiles.dynamic.dd_alert` | -0.18 | drawdown che fa scattare un'occhiata, mai uno scambio |
| `profiles.dynamic.dd_review` | -0.30 | drawdown che fa scattare una revisione formale dell'IPS |
| `profiles.dynamic.max_weight_per_etf` | 0.60 | tetto al peso di un ETF (l'ETF di liquidità è esente); 0,50 fermava l'ETF azionario globale al 50% e rendeva irraggiungibile il 10% |
| `profiles.dynamic.equity_cap` | 0.85 | tetto al peso azionario totale |
| `profiles.dynamic.rebalance_band_pp` | 0.07 | si ribilancia solo se qualche peso è più lontano di così dall'obiettivo (punti percentuali); banda più larga: meno vendite tassabili |
| `profiles.dynamic.stop_contributing_dd` | -0.30 | drawdown al quale l'investitore smetterebbe di aggiungere denaro (limite comportamentale) |

#### `config/profiles.yaml`

**Profili di riferimento della pipeline di ricerca**, in termini di PLN (obiettivi 6,5 / 9 / 12%), più il profilo del proprietario (8–10%). Le chiavi `dd_alert`, `dd_review`, `max_weight_per_etf`, `equity_cap`, `rebalance_band_pp` e `stop_contributing_dd` hanno lo stesso significato della tabella precedente.

| Chiave | Valore | Significato |
|---|---|---|
| `profiles.prudent.target_vol` | 0.065 | volatilità annua obiettivo (nessuna leva); in termini di PLN; vicina al pavimento dovuto al cambio, quindi soprattutto obbligazioni in EUR e liquidità, poche azioni |
| `profiles.prudent.dd_alert` / `dd_review` | -0.07 / -0.12 | soglie di drawdown di allerta e di revisione |
| `profiles.prudent.max_weight_per_etf` / `equity_cap` | 0.40 / 0.30 | tetto per ETF / tetto azionario |
| `profiles.prudent.rebalance_band_pp` / `stop_contributing_dd` | 0.05 / -0.12 | banda di ribilanciamento / drawdown di stop ai versamenti |
| `profiles.balanced.target_vol` | 0.09 | volatilità annua obiettivo (nessuna leva) |
| `profiles.balanced.dd_alert` / `dd_review` | -0.12 / -0.20 | soglie di drawdown di allerta e di revisione |
| `profiles.balanced.max_weight_per_etf` / `equity_cap` | 0.40 / 0.60 | tetto per ETF / tetto azionario |
| `profiles.balanced.rebalance_band_pp` / `stop_contributing_dd` | 0.05 / -0.20 | banda di ribilanciamento / drawdown di stop ai versamenti |
| `profiles.dynamic.target_vol` | 0.12 | volatilità annua obiettivo (nessuna leva) |
| `profiles.dynamic.dd_alert` / `dd_review` | -0.18 / -0.30 | soglie di drawdown di allerta e di revisione |
| `profiles.dynamic.max_weight_per_etf` / `equity_cap` | 0.50 / 0.85 | tetto per ETF / tetto azionario |
| `profiles.dynamic.rebalance_band_pp` / `stop_contributing_dd` | 0.07 / -0.30 | banda di ribilanciamento (più larga: meno vendite tassabili) / drawdown di stop ai versamenti |
| `profiles.owner.horizon_years` | 10 | orizzonte di investimento in anni |
| `profiles.owner.base_currency` | PLN | valuta di base del proprietario |
| `profiles.owner.tax_residence` | PL | residenza fiscale |
| `profiles.owner.monthly_contribution_eur_range` | [500, 800] | intervallo del versamento mensile in EUR |
| `profiles.owner.target_vol` | 0.09 | volatilità annua obiettivo; [CALIBRATE] 8–10% in PLN (decisione 24); da controllare con stop_contributing_dd nella fase 06 |
| `profiles.owner.dd_alert` | -0.15 | drawdown di allerta; [DECIDED] decisione IPS 37, dalla griglia del bootstrap (superato in circa il 57% dei percorsi a 10 anni) |
| `profiles.owner.dd_review` | -0.20 | drawdown di revisione; [DECIDED] decisione IPS 37 (superato in circa il 20% dei percorsi) |
| `profiles.owner.max_weight_per_etf` / `equity_cap` | 0.40 / 0.50 | tetto per ETF / tetto azionario |
| `profiles.owner.rebalance_band_pp` | 0.05 | banda di ribilanciamento (punti percentuali) |
| `profiles.owner.stop_contributing_dd` | -0.25 | drawdown al quale il proprietario smetterebbe di versare; [DECIDED] dichiarato dal proprietario; mantenuto anche se P(raggiungerlo in 10 anni) = 6,8% > criterio del 5% (decisione 37) |

#### `config/backtest.yaml`

**Backtest walk-forward** della pipeline: giorni minimi di addestramento, finestra, versamento mensile, costo, metodi.

| Chiave | Valore | Significato |
|---|---|---|
| `backtest.min_train_days` | 504 | dati passati minimi prima che sia ammessa un'allocazione o una stima di covarianza (2 anni); gli ETF più giovani entrano più tardi |
| `backtest.lookback_days` | null | null = finestra espansiva (tutto il passato); un numero = finestra mobile di N giorni |
| `backtest.monthly_contribution_pln` | 2800 | denaro aggiunto ogni mese nella simulazione (solo pipeline); circa 650 EUR, al centro dell'intervallo 500–800 EUR del proprietario (IPS) |
| `backtest.cost_bps` | 10 | costo proporzionale di ogni scambio, in punti base (1 bp = 0,01%); [CALIBRATE] pagato su ogni acquisto/vendita: spread più commissione, un'ipotesi |
| `backtest.methods` | [equal_weight, inverse_vol, risk_parity, risk_budget, min_variance, hrp] | i metodi di allocazione eseguiti nel backtest |

#### `config/bootstrap.yaml`

**Bootstrap a blocchi** (fase 07): percorsi, lunghezza dei blocchi, orizzonte, seme.

| Chiave | Valore | Significato |
|---|---|---|
| `bootstrap.n_paths` | 2000 | numero di storie ricampionate |
| `bootstrap.mean_block_days` | 21 | lunghezza media dei blocchi ricampionati: circa un mese; mantiene le brevi serie di giorni brutti e la volatilità a grappoli |
| `bootstrap.sensitivity_blocks` | [10, 63] | altre lunghezze di blocco provate come controllo di robustezza (non per sceglierne una) |
| `bootstrap.horizon_years` | 10 | lunghezza di ogni percorso ricampionato: l'orizzonte di investimento dell'IPS |
| `bootstrap.contribution_every_days` | 21 | giorni tra un versamento e l'altro nel bootstrap: un versamento al mese |
| `bootstrap.seed` | 42 | seme casuale, così il risultato è riproducibile |
| `bootstrap.strategies` | [risk_budget, equal_weight, benchmark_60_40_long] | strategie ricampionate |
| `bootstrap.reference` | benchmark_60_40_long | strategia con cui si confrontano le altre |

#### `config/limits.yaml`

**Limiti di rischio del rapporto di monitoraggio** (fase 14): banda di volatilità, quota FX, VaR, zona di Basilea, stress ipotetico, scarto del rischio per classe. I limiti che vengono dal profilo non sono ripetuti qui. Un limite non fa mai scattare uno scambio automatico: AMBRA chiede un'occhiata, ROSSO una revisione formale.

| Chiave | Valore | Significato |
|---|---|---|
| `limits.portfolio_vol.label` | "Portfolio volatility, annual (model, PLN)" | testo mostrato nel rapporto |
| `limits.portfolio_vol.lower` | 0.08 | limite inferiore |
| `limits.portfolio_vol.upper` | 0.10 | limite superiore |
| `limits.portfolio_vol.amber_margin` | 0.005 | distanza dal limite entro la quale lo stato è AMBRA invece di VERDE |
| `limits.portfolio_vol.status` | decided | chi l'ha fissato: decided (proprietario) o proposed; intervallo del proprietario 8–10% (decisione IPS 24) |
| `limits.fx_share.label` | "Share of variance due to EUR/PLN" | testo mostrato nel rapporto |
| `limits.fx_share.upper` | 0.30 | limite superiore |
| `limits.fx_share.amber_margin` | 0.03 | distanza dal limite entro la quale lo stato è AMBRA invece di VERDE |
| `limits.fx_share.accepted_exception` | testo (decisione IPS 45, 2026-11-08) | un ROSSO che il proprietario accetta consapevolmente, mostrato e non nascosto |
| `limits.fx_share.status` | decided | chi l'ha fissato; sezione 3.1 dell'IPS |
| `limits.var99_1d.label` | "1-day VaR 99%, reference model (FHS-EWMA)" | testo mostrato nel rapporto |
| `limits.var99_1d.upper` | 0.015 | limite superiore |
| `limits.var99_1d.amber_margin` | 0.002 | distanza dal limite entro la quale lo stato è AMBRA invece di VERDE |
| `limits.var99_1d.status` | decided | confermato dal proprietario il 2026-11-08; = VaR gaussiano 99% di un portafoglio al limite superiore di volatilità: 2,33 × 10% / √252 = 1,47% |
| `limits.var_model_zone.label` | "Basel traffic light of the reference VaR model, 99%" | testo mostrato nel rapporto |
| `limits.var_model_zone.status` | decided | verde = ok, giallo = ambra, rosso = rosso |
| `limits.worst_hypothetical.label` | "Worst hypothetical stress scenario (portfolio move)" | testo mostrato nel rapporto |
| `limits.worst_hypothetical.amber_margin` | 0.05 | distanza dal limite entro la quale lo stato è AMBRA invece di VERDE |
| `limits.worst_hypothetical.status` | decided | chi l'ha fissato: decided (proprietario) o proposed |
| `limits.class_risk_share.label` | "Risk share of each class vs its budget (share of the risky part), absolute gap" | testo mostrato nel rapporto |
| `limits.class_risk_share.upper` | 0.10 | limite superiore |
| `limits.class_risk_share.amber_margin` | 0.05 | distanza dal limite entro la quale lo stato è AMBRA invece di VERDE |
| `limits.class_risk_share.status` | decided | i budget sono in config/portfolio.yaml |

#### `config/settings.yaml`

**Fase dei dati**: data di inizio, cartelle, età della cache e soglie dei segnali di qualità dei dati (segnalare, mai correggere in silenzio).

| Chiave | Valore | Significato |
|---|---|---|
| `data.start_date` | "2010-01-01" | primo giorno di prezzi richiesto; gli ETF più giovani iniziano semplicemente più tardi |
| `data.raw_dir` | data/raw | cartella dei prezzi scaricati (cache, non salvata in git) |
| `data.processed_dir` | data/processed | cartella delle tabelle pulite prodotte dalla fase (non salvata in git) |
| `data.max_cache_age_days` | 1 | si riusa un file in cache più giovane di così; con --refresh si forza |
| `quality.max_daily_move` | 0.12 | si segnalano movimenti giornalieri oltre il 12% (rari per ETF ampi, quindi da guardare) |
| `quality.max_gap_days` | 7 | si segnalano tratti più lunghi di 7 giorni di calendario senza dati |
| `quality.max_stale_days` | 5 | si segnala lo stesso prezzo di chiusura ripetuto per 5 o più giorni di fila |

#### `config/fx_hedge.yaml`

**Ipotesi dello studio sulla copertura FX** (fase 08) e della copertura che il sito modella (blocco `site`). Modello: $r=(1+r_{loc})(1+(1-h)\,r_{fx}+h\,c)-1$ con $c=(\text{carry}-\text{cost})/252$. Tutti i valori sono ipotesi, non dati di mercato.

| Chiave | Valore | Significato |
|---|---|---|
| `carry_annual` | [0.0, 0.02, 0.04] | differenza di interesse ipotizzata tra le due valute all'anno (la copertura la guadagna); griglia di sensibilità PLN–EUR |
| `cost_annual` | 0.003 | costo complessivo annuo ipotizzato della copertura (spread, rinnovo, margine di finanziamento) |
| `scenarios.none` | {equity: 0.0, bond: 0.0, real: 0.0} | nessuna copertura |
| `scenarios.bonds_full` | {equity: 0.0, bond: 1.0, real: 0.0} | obbligazioni coperte del tutto |
| `scenarios.bonds_eq_half` | {equity: 0.5, bond: 1.0, real: 0.0} | obbligazioni del tutto, azioni a metà |
| `scenarios.all_full` | {equity: 1.0, bond: 1.0, real: 1.0} | tutto coperto del tutto |
| `site.ratios` | {equity: 1.0, bond: 1.0, real: 1.0} | rapporto di copertura per classe (0 nessuna, 1 completa) |
| `site.carry_annual` | 0.0 | differenza di interesse ipotizzata tra le due valute all'anno (la copertura la guadagna) |

Scenari di copertura dello studio (rapporti azioni / obbligazioni / reali): `none` 0/0/0; `bonds_full` 0/1/0; `bonds_eq_half` 0,5/1/0; `all_full` 1/1/1. L'ETF di liquidità resta non coperto. Il sito usa 1/1/1 con carry 0 e costo 0,30%.

#### `config/risk_factors.yaml`

**Fattori di rischio** per l'analisi di sensibilità (fase 11): ciascuno è costruito con ETF già presenti nel progetto (proxy, non fattori puri); "a − b" significa lungo su a, corto su b.

| Fattore | Costruito da | Significato |
|---|---|---|
| `market` | `world_xtrackers` | beta azionario globale |
| `rates` | `eur_govt_bond` | obbligazioni governative in euro, un proxy del livello dei tassi (duration) |
| `credit` | `eur_corp_bonds − eur_govt_bond` | spread di credito |
| `inflation` | `eur_inflation_linked − eur_govt_bond` | inflazione implicita (break-even) |
| `gold` | `gold` | oro (include il movimento USD/EUR) |
| `fx` | `EURPLN` | PLN per EUR, dalla scomposizione della fase 03 |

#### `config/scenarios.yaml` e `config/stress_hypothetical.yaml`

**Finestre di stress storiche** (fasi 04/12), scelte da episodi ben noti, non dai nostri dati:

| Id | Dal | Al | Descrizione |
|---|---|---|---|
| `taper_tantrum_2013` | 2013-05-22 | 2013-06-24 | i tassi USA salgono dopo che la Fed accenna a ridurre gli acquisti di obbligazioni; scendono obbligazioni e mercati emergenti |
| `euro_crisis_2011` | 2011-07-22 | 2011-10-04 | crisi del debito dell'area euro e declassamento degli USA; le azioni scendono bruscamente |
| `china_deval_2015` | 2015-08-10 | 2015-09-29 | svalutazione dello yuan cinese e vendite globali sulle azioni |
| `q4_2018` | 2018-09-20 | 2018-12-24 | timori di stretta della Fed e guerra commerciale; le azioni scendono di circa il 20% in tre mesi |
| `covid_2020` | 2020-02-19 | 2020-03-23 | crollo del COVID: il mercato orso più rapido mai registrato |
| `rates_shock_2022` | 2022-01-03 | 2022-10-12 | inflazione e rialzi rapidi dei tassi: scendono insieme obbligazioni E azioni (nessuna diversificazione) |

**Scenari di stress ipotetici** (fase 12): insiemi di movimenti dei fattori applicati ai beta del portafoglio. Le dimensioni sono state fissate prima di guardare i risultati e non sono probabilità. `equity_crash_fx_flat` è stato aggiunto *dopo* la prima esecuzione reale, come sensibilità dichiarata.

| Id | Movimenti dei fattori | Descrizione |
|---|---|---|
| `equity_crash` | market -30%, rates +3%, credit -4%, gold +5%, fx +8% | crollo azionario globale con fuga verso la qualità: i titoli di Stato salgono, il credito si allarga, l'oro sale, il PLN si indebolisce |
| `stagflation` | market -20%, rates -15%, credit -3%, inflation +4%, gold +10%, fx +5% | inflazione e rialzi rapidi dei tassi (tipo 2022): scendono azioni E titoli di Stato, tengono oro e obbligazioni legate all'inflazione |
| `rates_shock` | market -8%, rates -12%, credit -3%, fx +2% | forte rialzo dei rendimenti in euro con lievi vendite sulle azioni |
| `pln_appreciation` | fx -12% | lo zloty si rafforza del 12% contro l'euro, tutto il resto invariato |
| `gold_crash` | gold -20% | l'oro scende del 20%, tutto il resto invariato |
| `deflation_bust` | market -25%, rates +8%, credit -5%, fx -5% | paura per la crescita con rendimenti in calo: azioni giù, obbligazioni su, il PLN si rafforza (una perdita per le attività in EUR non coperte) |
| `equity_crash_fx_flat` | market -30%, rates +3%, credit -4%, gold +5% | come equity_crash ma con EUR/PLN invariato (sensibilità a posteriori: nessun aiuto dalla valuta) |

#### `config/universe_candidates.yaml`

**L'universo di ETF** (circa 380 righe): la voce `criteria` (UCITS preferito, ad accumulazione, quotazione in EUR, TER ≤ 0,25%, patrimonio ≥ 500 milioni di EUR, storia ≥ 5 anni, un ETF per fonte di rischio); la lista **implementabile** (sei fondi principali, sezione 5.3); la lista **solo ricerca** (alternative, fondi per fattore e per settore, fondi regionali e obbligazionari in euro). Ogni fondo ha id, classe di investimento, ambito, categoria, fonte di rischio, nome, ISIN, TER, data di avvio, quotazione, `yahoo_symbol`, e note facoltative come `bad_prints` (date di singoli prezzi sbagliati riparati a mano) o `use_from`. Un valore scritto `verify` è sconosciuto e non viene mai indovinato.

### B.2 File di testo (tutto ciò che legge l'utente)

| File | Contenuto |
|---|---|
| `questionnaire.yaml` | le domande dei tre livelli in inglese e italiano, le loro opzioni con i segnali di rango, `required`, `default`, `show_if`, le righe "perché lo chiediamo" e gli avvisi |
| `explanation.yaml` | la spiegazione passo per passo di un risultato a tre profondità (con segnaposto riempiti dai numeri) |
| `theory.yaml` | la sezione di teoria: ogni passo con parole, formule (LaTeX) ed esempio svolto |
| `info.yaml` | i pulsanti "i": cos'è, pro, ipotesi, contro (decisioni) oppure cos'è, come leggerlo, attenzione (definizioni) |
| `portfolio_check.yaml` | testi del controllo del portafoglio e del confronto dei metodi: differenza matematica, punto debole, ipotesi, lettura della performance |
| `backtest_text.yaml` | le quattro frasi del "perché" della scheda del backtest e le sue etichette |
| `formula_words.yaml` | dizionario che traduce in italiano le parole inglesi dentro `\text{}` delle formule |

Un test vieta segnaposto lasciati vuoti, matematica in ASCII fuori da `$…$` e argomenti info senza entrambe le lingue.

---

## Appendice C. Gli strumenti di rischio delle fasi di ricerca

Questi metodi stanno in `src/prm/risk` e nelle fasi della pipeline 04 e 09–14. Il sito mostra una parte distillata (VaR/ES storico, drawdown, quote di rischio); il resto è il modulo tecnico di rischio di mercato. Tutte le perdite sono numeri positivi (VaR 0,02 = una perdita del 2%). Ogni metodo dichiara i propri limiti nella sua docstring; qui c'è il riassunto.

### C.1 Modelli di VaR ed ES (fase 09, `var_models.py`)

Ognuno risponde a: *quale perdita viene superata domani con probabilità $1-\text{livello}$?* Differiscono nell'ipotesi.

| Modello | Idea | Punto debole |
|---|---|---|
| Storico | il quantile empirico dei rendimenti passati del portafoglio, tutti i giorni uguali | reagisce lentamente a mercati calmi o agitati |
| Gaussiano | $z\,\sigma$ con la volatilità su tutto il campione | ignora le code spesse |
| EWMA | normale con una volatilità *attuale*: $\sigma_t^2=\lambda\sigma_{t-1}^2+(1-\lambda)r_{t-1}^2$, $\lambda=0.94$ (RiskMetrics, dati giornalieri) | resta normale |
| GARCH(1,1) | $h_{t+1}=\omega+\alpha r_t^2+\beta h_t$, stimato con quasi-massima verosimiglianza gaussiana con variance targeting $\omega=\bar h(1-\alpha-\beta)$ | un solo insieme di parametri per tutto il campione |
| Student-$t$ | come la normale ma con code spesse: scalata in modo che la deviazione standard sia $\sigma$, $\text{VaR}=\sigma\sqrt{(\nu-2)/\nu}\;t_\nu^{-1}(\text{livello})$, richiede $\nu>2$ | un solo valore dei gradi di libertà per tutte le attività |
| Simulazione storica filtrata (FHS) | si divide ogni rendimento passato per la volatilità di quel giorno, $z_t=r_t/\sigma_t$; si tiene la forma delle code; si riscala con la volatilità di domani: $\text{VaR}=-\sigma_{T+1}\,q_{1-\text{livello}}(z)$ | usa la forma delle code del passato |
| Monte Carlo | si simulano molti giorni di tutte le attività insieme con una matrice di covarianza (gaussiana o $t$ multivariata) e si legge la distribuzione delle perdite del portafoglio | dipende dalla distribuzione ipotizzata |

L'**Expected Shortfall** di ogni modello è la perdita media oltre il VaR. Il modello di riferimento dei limiti è FHS-EWMA.

### C.2 Il backtest del VaR (fase 10, `var_backtest.py`)

Un VaR è un'affermazione: "la perdita supera il VaR con probabilità $p=1-\text{livello}$". Con previsioni fatte usando solo le informazioni del giorno precedente, si contano i giorni $x$ in cui la perdita l'ha superato, su $T$ giorni.

- **Test di Kupiec (proporzione di fallimenti):** $LR_{pof}=-2\ln\!\big[(1-p)^{T-x}p^{x}\big]+2\ln\!\big[(1-\tfrac xT)^{T-x}(\tfrac xT)^{x}\big]\sim\chi^2_1$. Troppe eccezioni: rischio sottostimato; troppo poche: troppo prudente.
- **Test di indipendenza di Christoffersen:** un modello markoviano del primo ordine della serie delle eccezioni; controlla che le eccezioni non arrivino a grappoli (un modello lento a reagire). Insieme a Kupiec dà il test di **copertura condizionata**, $\chi^2_2$.
- **Semaforo di Basilea:** dalla legge binomiale, verde finché $P(X\le x)<95\%$, giallo sotto il 99,99%, rosso sopra.
- **Controlli dell'ES:** rapporto tra perdita realizzata e ES previsto nei giorni di eccezione (circa 1 è corretto; sopra 1, code sottostimate), più un test in stile McNeil–Frey.
- **Perdita tick (pinball):** un numero per modello, per ordinare i modelli che passano tutti i test.

Limite onesto: al 99% su circa 2.500 giorni ci si aspettano solo ~25 eccezioni, quindi la potenza è bassa; "passa" significa "non rifiutato", non "corretto".

### C.3 Fattori di rischio e attribuzione della varianza (fase 11, `factors.py`)

Gli ETF sono strumenti lineari, quindi non ci sono "greche" come gamma, vega o theta. L'equivalente del delta è la sensibilità a pochi fattori (mercato azionario, tassi, credito, inflazione, oro, valuta; Appendice B). Si regredisce il rendimento del portafoglio sui rendimenti dei fattori:
$$r_{p,t}=\alpha+\sum_i\beta_if_{i,t}+\varepsilon_t,\qquad \operatorname{Var}(r_p)=\sum_i\beta_i\operatorname{Cov}(f_i,r_p)+\operatorname{Var}(\varepsilon).$$
Ogni termine diviso per $\operatorname{Var}(r_p)$ è la **quota di rischio spiegata** da quel fattore (può essere negativa: il fattore diversifica); il residuo è ciò che i fattori non spiegano. Un controllo con beta mobili ristima i beta su finestre in movimento per vedere se sono stabili. Limiti: i fattori sono proxy fatti con ETF (collineari), un beta descrive piccoli movimenti, e gli errori standard OLS ignorano autocorrelazione e code spesse.

### C.4 Stress test (fase 12, `stress_tests.py`, `stress.py`)

Tutti lineari nei fattori: perdita $=\sum_i\beta_i\times$ movimento del fattore$_i$.

1. **Episodi storici** (finestre in `scenarios.yaml`): *diretti* (il rendimento ponderato degli ETF che esistevano nella finestra, con la quota coperta del portafoglio dichiarata, mai riempita con ipotesi) e *rigiocati* (i movimenti realizzati dei fattori per i beta di oggi, perché i fattori hanno una storia più lunga dei nuovi ETF).
2. **Scenari ipotetici** (`stress_hypothetical.yaml`): movimenti dei fattori scritti prima di guardare i risultati.
3. **Reverse stress test:** la combinazione più piccola e più plausibile di movimenti dei fattori che produce una perdita $L$. Con la covarianza dei fattori $S_h$ sull'orizzonte, si minimizza $d^\top S_h^{-1}d$ con il vincolo $\beta^\top d=-L$:
$$d^*=-L\,\frac{S_h\beta}{\beta^\top S_h\beta},\qquad \text{distanza}=\frac{L}{\sqrt{\beta^\top S_h\beta}} .$$
La distanza conta a quante deviazioni standard del rendimento del portafoglio guidato dai fattori corrisponde la perdita; con la normalità la probabilità è $\Phi(-\text{distanza})$ (ottimistica, perché le code sono spesse). $d^*$ mostra quali fattori guiderebbero tipicamente la perdita.

### C.5 Altre misure di rischio (fase 13, `extra_metrics.py`)

- **DaR / CDaR:** drawdown-at-risk (la profondità superata il 5% del tempo) e conditional drawdown-at-risk (la profondità media in quel 5% peggiore): gli analoghi di VaR ed ES per il drawdown.
- **Ulcer index:** $\sqrt{\text{media}(DD_t^2)}$: punisce i drawdown profondi *e* lunghi.
- **Rapporto di diversificazione:** $DR=\sum_iw_i\sigma_i/\sigma_p\ge1$ per portafogli long-only; 1 significa nessuna diversificazione.
- **Numero effettivo di scommesse di rischio (versione entropia):** $\exp\!\big(-\sum_is_i\ln s_i\big)$: $N$ quote uguali danno $N$, una sola attività che porta tutto dà 1. (Il sito usa la versione con l'inverso di Herfindahl $1/\sum_is_i^2$, sezione 7.3; entrambe misurano la concentrazione del rischio.)
- **ES per componente:** la scomposizione di Eulero dell'ES storico tra le attività; somma esattamente all'ES del portafoglio.
- **Correlazione di stress:** correlazione di ogni attività con il mercato azionario nei giorni peggiori del mercato, corretta per l'effetto di selezione (Forbes–Rigobon, $\rho^*=\rho/\sqrt{1+\delta(1-\rho^2)}$ con $\delta$ l'aumento relativo della varianza del mercato nella coda). Si chiede: la diversificazione si indebolisce proprio quando serve?

### C.6 Gestione dei dati (fase 01 e `prm.data`)

- **Fonti:** una sola interfaccia per qualsiasi fonte di prezzi (oggi Yahoo Finance tramite `yfinance`); tutte restituiscono lo stesso formato di tabella.
- **Cache:** ogni simbolo viene scaricato una volta; un'esecuzione è riproducibile offline dai file salvati.
- **Controlli di qualità (segnalare, mai correggere in silenzio):** duplicati, buchi più lunghi di 7 giorni di calendario, lo stesso prezzo per 5 o più giorni, movimenti giornalieri oltre il 12%.
- **Prezzi sbagliati (bad prints):** singole righe che non sono scambi reali (volume 0, apertura = massimo = minimo = chiusura, un prezzo che torna al livello precedente il giorno dopo) vengono elencate a mano per attività nel file dell'universo e riparate con un messaggio stampato.
- **Tassi di cambio:** tassi ufficiali NBP della tabella A (PLN per unità di valuta); il tasso usato in una data di prezzo è l'ultimo pubblicato in quella data o prima, mai uno futuro.
- **Esposizione nascosta al dollaro** (`usd.py`): si regredisce il rendimento logaritmico locale (EUR) dell'ETF sulla variazione logaritmica del valore di 1 USD in EUR; la pendenza $\beta$ e l'$R^2$ dicono quanto il prezzo in EUR si muove con il dollaro.

### C.7 Il rapporto di monitoraggio (fase 14, `monitor.py`, `limits.py`)

Affianca i numeri delle fasi precedenti ai limiti di `limits.yaml` e del profilo. Stato: VERDE dentro il limite di più del margine ambra, AMBRA dentro ma più vicino del margine, ROSSO fuori; lo stato complessivo è il peggiore. Il drawdown si confronta con tre livelli (allerta, revisione, stop ai versamenti). Un ROSSO che il proprietario accetta consapevolmente viene mostrato con il suo testo, non nascosto. Un limite non fa mai scattare uno scambio automatico: AMBRA chiede un'occhiata, ROSSO una revisione formale dell'IPS.

---

## Appendice D. Il registro delle decisioni in una tabella

L'IPS (`docs/IPS.md`) numera ogni decisione. Questa tabella le elenca con un valore abbreviato e lo stato; per il ragionamento completo si apre l'IPS. Stato: `[DECIDED]` confermato dal proprietario, `[PROPOSED]` in attesa di conferma, `[CALIBRATE]` un'ipotesi da controllare, `[SUPERSEDED]` / `[WITHDRAWN]` sostituita o abbandonata. Le prime decisioni (1–7) descrivono il caso personale del proprietario (un investitore polacco che misura in PLN); il servizio web lo generalizza (decisioni 50–60: matematica nella pagina, controllo del portafoglio, valuta di riferimento, numeri in EUR, token di accesso, dati reali dal vivo, sezione backtest, domande su valuta e copertura FX). I testi delle decisioni nell'IPS sono in inglese; qui i valori abbreviati sono tradotti.

| # | Argomento | Valore (abbreviato) | Stato |
|---|---|---|---|
| 1 | Scopo | investimento di lungo periodo, nessuna passività da finanziare | `[DECIDED]` |
| 2 | Orizzonte | 10 anni | `[DECIDED]` |
| 3 | Versamenti | mensili, 500–800 EUR equivalenti, pagati in PLN | `[DECIDED]` |
| 4 | Residenza fiscale / valuta di base | Polonia / PLN | `[DECIDED]` |
| 5 | Strumenti | ETF UCITS multi-asset | `[DECIDED]` |
| 6 | Limite comportamentale | NON continuerebbe a versare con un drawdown di −25% | `[DECIDED]` |
| 7 | Stile di ribilanciamento | preferisce comprare (con i versamenti) piuttosto che vendere | `[DECIDED]` |
| 8 | Classe di quote | ad accumulazione (imposta Belka differita alla vendita) | `[PROPOSED]` |
| 9 | Numero massimo di ETF | 6 ETF rischiosi + 1 ETF di liquidità per scalare la volatilità | `[PROPOSED]` |
| 10 | Obiettivo di volatilità (profilo del proprietario) | 8–10% annuo, misurato in PLN (era 6–8%; alzato dalla decisione 24) | `[CALIBRATE]` |
| 11 | Manutenzione dell'IPS | aggiornato passo per passo man mano che si osservano i risultati del codice | `[DECIDED]` |
| 12 | Metodi di allocazione | piano a livelli nella sezione 5 | `[PROPOSED]` |
| 13 | Drawdown al quale il proprietario sente disagio / smette di versare | sotto −25% | APERTA (da precisare) |
| 14 | Blocchi azionari | sviluppati ed emergenti come ETF separati | `[DECIDED]` |
| 15 | Universo di ricerca (8–12 ETF) contro universo implementabile (max 6 + 1) | vedi sezione 3 | `[PROPOSED]` |
| 16 | Blocco obbligazionario | obbligazioni globali | `[DECIDED]` |
| 17 | Rischio di cambio | componente esplicita e strutturata del portafoglio | `[DECIDED]` |
| 18 | Politica di copertura e limite del rischio di cambio | vedi sezione 3.1 | `[PROPOSED]` / `[CALIBRATE]` |
| 19 | Struttura del progetto | fasi della pipeline numerate 01–07 (vedi README), logica in `src/prm`, esecutori sottili in `pipeline/` | `[DECIDED]` |
| 20 | Flusso di selezione | la fase 01 scarica tutti i candidati; una fase separata sceglie il migliore per categoria con i criteri; poi l'ottimizzazione sceglie tra i selezionati | `[DECIDED]` |
| 21 | Categorie di candidati | quelle del progetto di riferimento più le nostre (circa 20 categorie, vedi `universe_candidates.yaml`) | `[DECIDED]` |
| 22 | Regole di selezione | classifica per soli criteri dentro ogni categoria (fase 02; vedi sezione 9, 2026-11-01); la performance non si usa mai | `[DECIDED]` |
| 23 | Parte sicura del portafoglio | solo ETF in EUR; per ora nessuna attività in PLN (obbligazioni polacche, fondi monetari in PLN). Il rischio EUR/PLN è accettato e misurato, non eliminato | `[DECIDED]` |
| 24 | Come si misura il rischio | in PLN, con soli ETF in EUR; poiché EUR/PLN da solo ha il 5–6% di volatilità, l'obiettivo del proprietario sale dal 7% al 9% (intervallo 8–10%); gli altri profili … | `[DECIDED]` (il proprietario ha scelto l'opzione B, 2026-11-01) |
| 25 | Universo di allocazione (fase 05) | SOSTITUITA dalla 26: i 6 ETF non sono più elencati a mano | `[SUPERSEDED]` |
| 26 | Chi sceglie gli ETF | il codice, con regole matematiche in `src/prm/allocation/choose.py`, mai per performance. (1) idoneo = `core` nel file dell'universo, vincitore della sua … | `[DECIDED]` (richiesta del proprietario 2026-11-04: portafoglio concentrato, …) |
| 27 | Proxy per le storie brevi | RITIRATA dal proprietario il 2026-11-04: niente proxy, solo dati reali. Conseguenza: la finestra comune inizia il 2021-07-19 e NON contiene il COVID … | `[WITHDRAWN]` |
| 28 | Budget di rischio per classe | azioni 50% / obbligazioni 35% / reali (oro) 15% del RISCHIO del portafoglio (non del capitale). Diviso in parti uguali tra gli ETF di una classe. Il proprietario ha approvato la … | `[DECIDED]` (lettura come quota di rischio `[PROPOSED]`) |
| 29 | Benchmark 60/40 | fissato in `config/portfolio.yaml`: 60% allworld_vanguard + 40% eur_govt_bond, indipendente dalla scelta degli ETF, così il confronto non si sposta quando … | `[DECIDED]` (proprietario 2026-11-04) |
| 30 | Secondo ETF azionario: budget di rischio limitato | il budget azionario (50% del rischio) è diviso 80% al primo ETF (globale) e 20% al secondo (mercati emergenti), cioè il 10% del rischio totale. Motivo: … | `[DECIDED]` (proprietario 2026-11-04; il valore 20% è `[CALIBRATE]`) |
| 31 | Obbligazioni: al massimo 2 ETF, principale 70% / secondo 30% | l'ETF obbligazionario principale (il più rappresentativo, in pratica obbligazioni governative euro ampie) tiene il 70% del budget di rischio obbligazionario, il secondo (il più diverso … | `[DECIDED]` (il proprietario ha scelto l'opzione A, 2026-11-04) |
| 32 | Progetto del backtest (fase 06) | walk-forward a ogni fine mese: scelta degli ETF, covarianza e pesi rifatti con i dati fino a quel giorno; un ETF o una classe entra solo dopo 504 … | `[PROPOSED]` (parametri `[CALIBRATE]`) |
| 33 | Bootstrap del backtest (fase 07) | bootstrap stazionario a blocchi dei rendimenti giornalieri ponderati nel tempo (dopo i costi) prodotti dal walk-forward, stesse date per ogni strategia … | `[DECIDED]` (proprietario 2026-11-04, progetto 2026-11-05) |
| 34 | Regola di stabilità e benchmark lungo | (a) un ETF già in portafoglio mantiene il posto a meno che uno sfidante sia migliore di oltre 0,10 in unità di correlazione; dentro un gruppo della stessa esposizione … | `[DECIDED]` (approvata dal proprietario 2026-11-05) |
| 35 | ETF principale di una classe: prima l'ambito più ampio | il primo ETF di una classe (posizione principale, tiene il budget di rischio più grande) è quello con l'`scope` più ampio (ampio = mondo / sviluppati / …) | `[DECIDED]` (correzione di un difetto, 2026-11-05) |
| 36 | Budget di rischio azionario con una regola ex ante | dopo il bootstrap (volatilità realizzata del risk_budget 7,9%, sotto l'obiettivo 8–10%; nessuna leva) il proprietario ha accettato di sostituire il 50/35/15 fisso con … | `[DECIDED]` (proprietario 2026-11-05); valore `[DECIDED]` 60% azioni |
| 37 | Soglie di drawdown del profilo del proprietario | dalla seconda griglia del bootstrap (risk_budget, budget di rischio azionario 0,60): allerta −15% (probabilità che un percorso a 10 anni la raggiunga 57%: ancora frequente, …) | `[DECIDED]` (proprietario 2026-11-08) |
| 38 | Studio sulla copertura EUR/PLN (prima il modello) | la fase 08 ricostruisce i rendimenti in PLN di ogni ETF con un rapporto di copertura per classe (scenari nessuna / obbligazioni 100% / obbligazioni 100% + azioni 50% / tutto 100%) e … | `[DECIDED]` (proprietario 2026-11-08); prima esecuzione registrata più sotto … |
| 39 | Modulo tecnico di rischio di mercato | pianificato, da costruire passo per passo con test: (a) VaR/ES storico, parametrico, simulazione storica filtrata (GARCH/EWMA) e Monte Carlo … | `[DECIDED]` (proprietario 2026-11-08); passi 1–4 costruiti (`var_models` …) |
| 40 | Modello di riferimento per VaR/ES | `fhs_ewma` (simulazione storica filtrata, volatilità EWMA, lambda 0,94, finestra 500) come modello di riferimento dei rapporti di rischio; `fhs_garch` come … | `[DECIDED]` (proprietario 2026-11-08) |
| 41 | Standard di documentazione | ogni fase costruita o modificata aggiorna `docs/METHODOLOGY.md` con le formule che il codice implementa, le ipotesi e i limiti (desiderio del proprietario …) | `[DECIDED]` (proprietario 2026-11-08) |
| 42 | Struttura dei limiti e rapporto di monitoraggio | `config/limits.yaml` + soglie del profilo; stato VERDE / AMBRA / ROSSO (ROSSO = revisione formale dell'IPS, AMBRA = un'occhiata, mai uno scambio automatico). … | `[DECIDED]` la struttura; i quattro limiti prima segnati come proposti … |
| 43 | Varianti di robustezza dichiarate in anticipo | la fase 15 riesegue il walk-forward cambiando UNA cosa alla volta: costo 5 e 25 bp (base 10), margine di sostituzione 0,05 e 0,15 (base 0,10), quota secondaria azionaria … | `[DECIDED]` (proprietario 2026-11-08, ha approvato il piano); fase 15 … |
| 44 | `europe_rafi` escluso | l'unico ETF UCITS trovato per l'idea Europe RAFI (Invesco, IE00B23D8X81, justETF 2026-11-08) è a distribuzione (trimestrale), TER 0,39%, patrimonio 33 milioni di EUR … | `[DECIDED]` come conseguenza della decisione 5 e del criterio di accumulazione … |
| 45 | Quota FX della varianza sopra il limite del 30%: accettata | la quota reale è circa il 33% (fasi 05, 11, 14). Il proprietario accetta il superamento (2026-11-08): la copertura non è pratica per un investitore privato … | `[DECIDED]` (proprietario 2026-11-08) |
| 46 | Riparazione dichiarata dei prezzi sbagliati | righe grezze ispezionate il 2026-11-12: il 2025-10-24 (IQQ0, XMME) e il 2017-06-05 (IQQ0, IS3R, IS3Q, IS3S) la riga ha volume 0, apertura = massimo = minimo = chiusura, … | `[DECIDED]` (il proprietario ha approvato il controllo 2026-11-12) |
| 47 | Versione web: questionario adattivo bilingue e livello di servizio | il sito (didattico, solo su invito, solo risultati, mai dati di mercato) riusa il motore senza modifiche. Le domande dipendono dal livello di esperienza: … | `[PROPOSED]` (progetto confermato in conversazione 2026-12-06; …) |
| 48 | Sito v2: tre moduli e una spiegazione su ogni definizione | la pagina iniziale mostra tre moduli: Allocazione di portafoglio (aperto), Metriche di rischio degli strumenti e Equity research (entrambi 'prossimamente', decisione del proprietario …) | `[PROPOSED]` |
| 49 | Questionario più lungo, un limite fissato dall'utente, una spiegazione finale a tre livelli | cinque nuove domande (esperienza passata di perdite, stabilità del reddito, cuscinetto di liquidità, obiettivo, oscillazioni di valuta) con un 'perché lo chiediamo' visibile sotto ciascuna … | `[PROPOSED]` |
| 50 | Matematica passo per passo e una ragione per ogni limite che è fuori | vista facoltativa (`options.theory`, pulsante nel risultato) con 12 passi didattici: parole, formule in testo semplice e un controllo con i numeri del … | `[PROPOSED]` |
| 51 | Controllo di un portafoglio esistente e confronto dei metodi | l'utente può inserire ETF dell'universo con importi in PLN (più eventuale nuovo denaro; nulla viene salvato, gli ETF fuori dall'universo non sono supportati, e viene detto) … | `[PROPOSED]` |
| 52 | Domanda sulla valuta di riferimento, limite FX scalato sulla volatilità, limiti spiegati, l'utente sceglie il metodo, dati demo realistici | una nuova domanda per tutti i livelli chiede in quale valuta si spende o si misura il denaro (PLN o EUR). Con l'EUR i numeri di rischio usano i rendimenti locali (EUR) … | `[PROPOSED]` |
| 53 | USD come valuta di riferimento; richiesta di dati reali via e-mail, token di 24 ore | una terza opzione della domanda sulla valuta: USD. Rendimenti per un investitore in dollari: r_usd = (1 + r_pln) / (1 + r_USDPLN) − 1, con r_USDPLN il rendimento giornaliero … | `[PROPOSED]` |
| 54 | Tutti i numeri in EUR: domande su valuta e tolleranza FX rimosse | il questionario non chiede più la valuta di riferimento (decisione 52) né la tolleranza FX: ogni risultato è calcolato in EUR, la valuta degli … | `[DECIDED]` la rimozione (richiesta del proprietario 2026-12-08); `[OPEN]` … |
| 55 | Richiesta di dati reali dentro il sito, token firmati di 24 ore | sostituisce il link `mailto:` della decisione 53, che fallisce quando il visitatore non ha un programma di posta. Una finestra raccoglie e-mail + motivazione; il server … | `[DECIDED]` richiesta del proprietario 2026-12-08; verifica legale `[OPEN]` |
| 56 | Il server scarica i dati reali per chi ha un token | con `PRM_REAL_LIVE=1`, un token valido fa eseguire al server le fasi 01, 02, 03 e 16 (`prm.service.live.LiveReal`), tiene il risultato in … | `[DECIDED]` richiesta del proprietario 2026-12-08 |
| 57 | Ancore dei profili in EUR e budget di rischio azionario per profilo | `config/profiles_eur.yaml` contiene le ancore del servizio web in EUR: volatilità obiettivo prudente 5%, equilibrato 7,5%, dinamico 10% (erano 6,5 / 9 / …) | `[PROPOSED]` il proprietario deve confermare |
| 58 | Budget di rischio azionario risolto per profilo (decisione 36 applicata a ogni richiesta) | prima dell'allocazione finale il servizio trova il PIÙ PICCOLO budget di rischio azionario (obbligazioni : reali restano 35 : 15) la cui volatilità finale raggiunge l'… | `[DECIDED]` richiesta del proprietario 2026-12-08 per la correzione; numeri `[…]` |
| 59 | Sezione backtest, risposta breve iniziale, formule vere | La pagina del risultato si apre con una risposta BREVE (una frase, quattro numeri chiave, divisione per classe, denaro contro rischio per ETF); tutto il resto sta in … | `[DECIDED]` richiesta del proprietario 2026-12-10 |
| 60 | Risposta sulla valuta e eliminazione facoltativa del rischio di cambio nel sito | Due domande FACOLTATIVE (tutti i livelli): `base_currency` (EUR predefinito, PLN, USD) e `fx_hedge` (tenere / eliminare; mostrata solo quando la valuta non è …) | `[PROPOSED]` richiesta del proprietario 2026-12-12; costo e rapporti da confermare … |

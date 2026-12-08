# Come provare il sito con dati reali

Il sito online di prova usa **dati inventati** (c'è scritto sulla pagina). Per usare mercati veri servono due cose: preparare i dati sul tuo computer e poi decidere dove farli girare. Un utente invece non deve fare quasi nulla.

## A. Cosa fai tu (il proprietario)

1. Apri il terminale nella cartella del progetto e installa il progetto (una volta sola):

```
pip install -e .
```

2. Scarica i prezzi veri e calcola i rendimenti. Ogni comando va eseguito da solo e deve finire senza errori prima del successivo:

```
python pipeline/01_sourcing.py
```
```
python pipeline/02_selection.py
```
```
python pipeline/03_fx_returns.py
```

   - La 01 scarica da Yahoo Finance (gratis ma con dati a volte sbagliati: la 01 fa controlli di qualità e li stampa; leggili).
   - La 02 sceglie un ETF per categoria con criteri (costo, dimensione, storia), mai con la performance.
   - La 03 scarica i cambi dalla banca centrale polacca (NBP) e calcola i rendimenti in PLN.

3. Crea lo "snapshot", cioè la cartella di dati che il sito legge. Non viene mai mostrata agli utenti:

```
python pipeline/16_export_snapshot.py
```

4. Crea un token d'invito (il sito con dati reali **non parte** senza token):

```
python -m prm.service.tokens create --file tokens.json --email persona@example.com --days 30
```

   Il comando stampa il token una volta sola: copialo e mandalo alla persona.

5. Prova tutto sul tuo computer. Su Windows (PowerShell):

```
$env:PRM_SNAPSHOT="snapshot"
```
```
$env:PRM_TOKENS="tokens.json"
```
```
python -m prm.service.serve
```

   Poi apri `http://127.0.0.1:8000`. Su Mac/Linux la forma è `PRM_SNAPSHOT=snapshot PRM_TOKENS=tokens.json python -m prm.service.serve`.

6. Controlla prima di fidarti, perché i dati gratuiti sbagliano:
   - la data in alto ("Dati fino al ...") è recente;
   - ogni ETF scelto ha un ISIN e almeno 5-7 anni di storia comune;
   - i numeri di rischio sono plausibili (azioni mondiali: volatilità 13-17%, obbligazioni governative euro: 3-6%);
   - se un ETF è quotato in USD, l'opzione "EUR" della domanda sulla valuta non è disponibile e il sito lo dice (torna a PLN).

## B. Mettere i dati reali online (passo successivo, non ancora fatto)

Non mettere mai snapshot e token nel repository né nell'immagine pubblica. Serve una **seconda istanza** Cloud Run, privata, con snapshot e token dentro Secret Manager o un bucket privato. Lo preparo insieme a te quando decidi di farlo. **Prima** vanno chiarite due cose, perché cambiano cosa è lecito mostrare:

- licenza dei dati di Yahoo Finance (i termini limitano la ridistribuzione; il sito mostra solo risultati, mai prezzi, ma va verificato);
- aspetti MiFID II / KNF: un sito che dà indicazioni su cosa comprare può essere considerato consulenza. Per questo il progetto è "didattico" e lo dice ovunque; per persone che non conosci conviene un parere legale (vedi `docs/WEB_DESIGN.md`, sezione 5).

## B2. Come un utente chiede i dati reali (e come li approvi tu)

Sul sito demo c'è il pulsante **"Richiedi i dati reali (24 ore)"** (nella scheda "Accesso"). Compare solo se all'avvio hai impostato la tua email con `PRM_CONTACT_EMAIL` (vedi sotto). Il pulsante è un link `mailto:`: apre il programma di posta dell'utente con un messaggio già indirizzato a te e con oggetto e testo precompilati. Il sito non invia nulla, non salva nulla e non contiene segreti.

Quando ricevi la richiesta decidi tu. Se sei d'accordo, sul computer dove hai lo snapshot:

1. `python -m prm.service.tokens create --file tokens.json --email indirizzo.dell.utente@esempio.it --days 1`
2. Il comando stampa il token **una sola volta**: copialo (nel file restano solo gli hash).
3. Rispondi all'utente con il link dell'istanza dei dati reali e il token. Dopo 24 ore il token scade da solo; per ritirarlo prima: `python -m prm.service.tokens revoke --file tokens.json --email indirizzo.dell.utente@esempio.it`.

Nessuno può approvarsi da solo: senza un token creato da te il servizio dei dati reali rifiuta ogni richiesta. **Attenzione:** l'istanza dei dati reali (sezione B) non è ancora online; finché non c'è, il pulsante serve solo a raccogliere le richieste.

Per mostrare il pulsante sul sito demo, nel comando di deploy aggiungi la tua email (una riga in più):

`--set-env-vars PRM_CONTACT_EMAIL=la.tua.email@esempio.it`

## B3. La valuta USD sui dati reali

Dal 2026-12-08 il sito mostra sempre e solo EUR (decisione 54): la domanda sulla valuta non c'è più. La vista USD resta nel motore come opzione API (`options.currency`) e non è raggiungibile dal sito. Quanto segue vale solo se la riattivi: la vista "USD" usa la serie USD/PLN della NBP. Lo stage 03 la scarica sempre e scrive `data/processed/usdpln.csv`; lo stage 16 la copia nello snapshot. Se rifai snapshot con questa versione del codice, la scelta USD funziona anche sui dati reali (se manca la serie, il sito torna a PLN e lo dice).

## C. Cosa fa un utente

1. Riceve da te l'indirizzo del sito e un token (per email).
2. Apre il sito, scrive il token nella casella "Token di accesso" e preme Inizia.
3. Risponde alle domande (valuta, orizzonte, reazione alle perdite...), legge i limiti e la loro spiegazione, vede il portafoglio.
4. Se ha già un portafoglio, sceglie "Sì, controlla il mio portafoglio" e inserisce gli ETF **dell'universo** con gli importi.
5. Non deve installare nulla né dare dati personali: le risposte non vengono salvate.

## D. Limiti da ricordare

- Rendimenti e statistiche sono sempre storici e in-sample; non sono previsioni.
- Tasse e costi di negoziazione non sono modellati.
- Il sito funziona solo con gli ETF dell'universo: un ETF diverso non si può inserire.

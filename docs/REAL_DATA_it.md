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

Dal 2026-12-08 (decisione 55) la richiesta avviene dentro il sito, senza aprire altri programmi:

1. L'utente preme **"Richiedi i dati reali (24 ore)"** nella scheda "Accesso": si apre un popup con la sua email e una giustificazione (almeno 20 caratteri).
2. Il sito ti manda una email (da te a te) con email e giustificazione dell'utente e un **link di approvazione**.
3. Apri il link: vedi una pagina con un solo pulsante **"Approve 24 hours"**. Se premi, l'utente riceve per email un **token valido 24 ore**. Se non premi, non succede nulla (rifiuto).
4. L'utente preme **"Ho un token"**, lo incolla e preme **"Sblocca"**: da quel momento il calcolatore usa i dati reali, finché il token non scade. "Torna ai dati demo" lo toglie prima.

Nessun database: il link e il token sono *firmati* con un segreto che conosce solo il server, quindi il server li riconosce e legge la scadenza che contengono. Limiti onesti: un token non si può revocare prima delle 24 ore (per questo è corto) e il link di approvazione si può riaprire per 3 giorni (rimanda solo un token allo stesso indirizzo). Il testo della giustificazione non viene salvato né scritto nei log: esiste solo nella tua email. Anti-abuso: massimo 5 richieste all'ora per visitatore e 40 all'ora per tutto il sito.

### Cosa serve per attivarlo (una volta)

Il server deve poter mandare email. Il modo più semplice è un account Gmail con la verifica in due passaggi e una **password per le app** (la crei tu su https://myaccount.google.com/apppasswords; non è la password del tuo account e non va mai scritta nel repository né in chat).

Variabili (nome: significato):

- `PRM_CONTACT_EMAIL`: la tua email (riceve le richieste)
- `PRM_PUBLIC_URL`: l'indirizzo del sito, per esempio `https://portfolio-risk-demo-767053527682.europe-central2.run.app`
- `PRM_SMTP_HOST` = `smtp.gmail.com`, `PRM_SMTP_PORT` = `587`, `PRM_SMTP_USER` = il tuo indirizzo Gmail, `PRM_SMTP_FROM` (facoltativa)
- segreti, da tenere in Secret Manager e non nei comandi: `PRM_SMTP_PASSWORD` (la password per le app) e `PRM_ACCESS_SECRET` (una stringa casuale lunga, per esempio il risultato di `python -c "import secrets; print(secrets.token_urlsafe(32))"`)
- `PRM_REAL_SNAPSHOT`: cartella con lo snapshot reale (vedi sotto). Senza, il token è valido ma il sito dice "i dati reali non sono ancora online".

Comandi (Cloud Shell, uno per riga; sostituisci i valori tra parentesi angolari):

`gcloud services enable secretmanager.googleapis.com`

`printf '%s' '<password-per-le-app>' | gcloud secrets create prm-smtp-password --data-file=-`

`python3 -c "import secrets; print(secrets.token_urlsafe(32))" | tr -d '\n' | gcloud secrets create prm-access-secret --data-file=-`

Poi dai al servizio il permesso di leggere i segreti (se il deploy lo segnala, il messaggio contiene l'account da autorizzare con `gcloud secrets add-iam-policy-binding ... --role roles/secretmanager.secretAccessor`).

Deploy:

```
gcloud run deploy portfolio-risk-demo \
  --source . \
  --region europe-central2 \
  --allow-unauthenticated \
  --max-instances 1 \
  --memory 512Mi \
  --set-env-vars PRM_CONTACT_EMAIL=<tua-email>,PRM_PUBLIC_URL=<indirizzo-del-sito>,PRM_SMTP_HOST=smtp.gmail.com,PRM_SMTP_PORT=587,PRM_SMTP_USER=<tuo-gmail>,PRM_BEHIND_PROXY=1 \
  --set-secrets PRM_SMTP_PASSWORD=prm-smtp-password:latest,PRM_ACCESS_SECRET=prm-access-secret:latest
```

### I dati reali: li scarica il server (decisione 56)

Non devi preparare nessuno snapshot. Con `PRM_REAL_LIVE=1`, quando un utente con un token valido preme "Sblocca" il server esegue da solo le stesse fasi che faresti a mano (01 prezzi, 02 selezione, 03 cambi e rendimenti, 16 snapshot). La prima volta richiede circa 1-3 minuti (la pagina mostra "Sto scaricando…"); poi i dati restano in memoria nell'istanza e si riscaricano dopo 24 ore (`PRM_REAL_MAX_AGE_HOURS`). Chi non ha un token continua a vedere i dati demo. I dati sono usati solo per i calcoli: il sito restituisce soltanto risultati, mai i dati.

Il download avviene dentro la richiesta di chi preme "Sblocca" (su Cloud Run il processore è pienamente disponibile solo mentre c'è una richiesta). Per questo il deploy aggiunge un tempo massimo più lungo e più memoria. Un solo download alla volta: chi arriva mentre un altro è in corso aspetta il suo risultato. Se un riscaricamento fallisce si continua a usare l'ultimo buono; se fallisce il primo, la pagina lo dice e "Sblocca" riprova.

Nel deploy (stesso comando di prima) aggiungi `PRM_REAL_LIVE=1` alle variabili e queste due opzioni:

`--memory 1Gi --timeout 600`

(la riga `--memory 512Mi` va sostituita con `--memory 1Gi`).

Limiti da conoscere: gli ETF e i cambi arrivano da Yahoo Finance e dalla NBP; se uno dei due blocca o cambia formato, il download fallisce e il sito lo dice senza mostrare dettagli (i dettagli sono nei log di Cloud Run). L'istanza è una sola (`--max-instances 1`) e si spegne quando non è usata: al risveglio i dati vanno riscaricati (altri 1-3 minuti per il primo token). L'uso dei dati Yahoo resta personale e didattico: finché il token lo usi solo tu va bene; se lo darai ad altri, riguarda i termini di Yahoo (`docs/WEB_DESIGN.md`, sezione 5).

Alternativa: se preferisci uno snapshot già pronto (sezione A) montato da un bucket privato, usa `PRM_REAL_SNAPSHOT=/real` con `--add-volume name=real,type=cloud-storage,bucket=<bucket>,readonly=true --add-volume-mount volume=real,mount-path=/real` invece di `PRM_REAL_LIVE=1`.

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

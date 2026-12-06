# Mettere online la demo su Google Cloud Run (indirizzo gratuito di Google)

**Idea (decisa con te il 2026-12-06):** la demo è aperta a tutti e usa solo dati inventati. I dati reali non stanno mai nell'immagine
pubblica: chi vuole usarli li esegue con i propri dati e un token (sezione 5).

Cloud Run (spiegato nel glossario) assegna un indirizzo gratuito del tipo `https://portfolio-risk-demo-XXXX-lm.a.run.app`, con
HTTPS già attivo. Servono un account Google e un **conto di fatturazione collegato** (anche per l'uso gratuito: Google lo
richiede). Le quote gratuite e i prezzi cambiano: controlla la pagina "Cloud Run pricing" prima di cominciare e imposta un
**avviso di budget** (passo 2), così sei avvisato se spendi oltre una soglia.

## 1. Apri Cloud Shell (un terminale di Google nel browser, già con `gcloud`)
Vai su https://shell.cloud.google.com e accedi. Poi scarica il progetto:
```
git clone https://github.com/AlessandroPittalis-01/Portoflolio_Allocation.git
```
```
cd Portoflolio_Allocation
```

## 2. Progetto Google e avviso di budget
Nella console Google Cloud crea un progetto (ad esempio `portfolio-risk-demo`) e un **Budget con avviso** a 1-5 euro (menu
Fatturazione > Budget e avvisi). L'avviso manda una email: non blocca da solo la spesa.
```
gcloud config set project ID_DEL_TUO_PROGETTO
```
```
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
```
(Abilita i tre servizi che servono: far girare il container, costruirlo, conservarlo.)

## 3. Deploy
```
gcloud run deploy portfolio-risk-demo --source . --region europe-central2 --allow-unauthenticated --max-instances 1 --memory 512Mi
```
- `--source .` costruisce il container dal `Dockerfile` del repository (non contiene dati di mercato né token);
- `--allow-unauthenticated` rende il sito pubblico (voluto per la demo);
- `--max-instances 1` limita i costi: al massimo un'istanza accesa;
- `europe-central2` è Varsavia, vicino a te.
Al termine il comando stampa l'indirizzo **Service URL**: è il tuo sito.

Per mostrare un indirizzo email nella sezione "Accesso" aggiungi alla riga di deploy `--set-env-vars PRM_CONTACT_EMAIL=tua@email`.

## 4. Controlli dopo il deploy
- Apri l'indirizzo: devi vedere la barra viola "DATI DIMOSTRATIVI" e la barra didattica.
- Prova il questionario nei tre livelli e in italiano e inglese.
- La prima visita dopo una pausa può essere lenta (avvio a freddo).
- Per aggiornare dopo una modifica: stesso comando `gcloud run deploy ...`.
- Per spegnere tutto: `gcloud run services delete portfolio-risk-demo --region europe-central2`.

## 5. Dati reali con token (NON in questa demo)
- Il server con dati reali **si rifiuta di partire senza token** (decisione di sicurezza).
- Crea i token: `python -m prm.service.tokens create --file tokens.json --email persona@example.com --days 30`.
- Avvia in locale: `PRM_SNAPSHOT=snapshot PRM_TOKENS=tokens.json python -m prm.service.serve`.
- Una seconda istanza online con dati reali richiede di tenere snapshot e token fuori dal repository (Secret Manager o un
  bucket privato): è un passo successivo, da fare solo dopo la verifica legale (licenza dei dati di Yahoo, MiFID II/KNF) in
  `docs/WEB_DESIGN.md` sezione 5.

## Limiti da conoscere
- Non ho potuto provare il build del container nel mio ambiente (la rete era limitata): ho provato il server da una copia isolata
  del codice, senza cartelle di test e documenti, con le stesse variabili del container. Se il primo deploy dà errore,
  incollami l'output e correggo.
- Una demo aperta può essere usata da chiunque: il rate limit (30 richieste al minuto per visitatore) e `--max-instances 1` limitano l'abuso, non lo eliminano.

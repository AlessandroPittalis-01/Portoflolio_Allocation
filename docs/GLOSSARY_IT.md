# Glossario informatico (spiegazioni semplici)

| Termine | Cosa significa, in parole semplici |
|---|---|
| **API** | Il "banco di servizio" del programma: la pagina web non fa i calcoli, manda una richiesta all'API e riceve una risposta. |
| **JSON** | Il formato testuale dei messaggi tra pagina e API: coppie nome-valore, ad esempio `{"horizon_years": 12}`. |
| **Endpoint** | Un indirizzo preciso dell'API per un compito, ad esempio `/v1/allocate` calcola il portafoglio. |
| **Contratto (schema)** | L'elenco esatto dei campi che richiesta e risposta devono avere. Se la richiesta non lo rispetta, viene rifiutata. |
| **pydantic** | La libreria Python che controlla il contratto: tipi, intervalli, campi sconosciuti. |
| **Starlette / FastAPI** | Librerie per costruire l'API. FastAPI è costruita sopra Starlette; qui usiamo Starlette perché era l'unica installabile nel mio ambiente. |
| **Token** | Una "chiave" lunga e casuale che dai a una persona invitata. Il server conserva solo la sua impronta (hash), quindi un file rubato non dà accesso. |
| **Hash** | Impronta a senso unico: dal token si ottiene l'impronta, ma dall'impronta non si risale al token. |
| **Rate limit** | Un massimo di richieste al minuto per persona, per evitare abusi. |
| **Snapshot** | Una fotografia dei dati di mercato, salvata in un file e letta dal server. Non viene mai inviata agli utenti. |
| **Dati stantii (stale)** | Dati troppo vecchi: oltre i giorni consentiti, il calcolatore si ferma. |
| **Container / Docker** | Una "scatola" che contiene programma e librerie, uguale ovunque venga avviata. |
| **Deploy** | Mettere il programma online su un servizio di hosting. |
| **Google Cloud Run** | Servizio Google che avvia il container solo quando arriva una visita: si ferma quando nessuno lo usa. |
| **Avvio a freddo (cold start)** | La prima visita dopo una pausa è più lenta, perché il container deve ripartire. |
| **Proxy / X-Forwarded-For** | Su Cloud Run le visite passano da un intermediario di Google. L'intestazione X-Forwarded-For dice l'indirizzo vero del visitatore, così il rate limit conta ogni persona. |
| **CSP e intestazioni di sicurezza** | Regole che il browser rispetta: ad esempio non eseguire script esterni, per ridurre attacchi alla pagina. |
| **Test end-to-end (browser)** | Un test che apre un browser vero e usa il sito come una persona, cliccando e compilando. |
| **In-sample** | Calcolato sugli stessi dati passati usati per costruire il portafoglio: non è un test né una previsione. |

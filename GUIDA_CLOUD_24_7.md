# Guida Cloud Gratis (Controllo Automatico Ogni 10 Minuti a PC Spento)

Il progetto è già configurato per girare **gratis al 100% su GitHub Actions** (senza carte di credito, a PC spento e senza consumare batteria sul telefono):
- **Frequenza automatica:** ogni 10 minuti (`*/10 * * * *`) controlla in parallelo tutti i **13 siti** (Square Enix IT/EU/FR/DE via GraphQL + 9 rivenditori PS5).
- **Zero spam:** se è tutto esaurito non ti invia nulla; appena rileva disponibilità su almeno uno store, ti manda subito l'allarme su Telegram con prezzo, scorte e **pulsante diretto d'acquisto**.
- **Massima sicurezza:** il repository Git locale è già inizializzato e `.gitignore` blocca `config.json`, così il tuo `bot_token` privato non viene mai caricato nel codice!

---

## 🚀 Attivazione in 2 minuti (3 passi)

### Passo 1 — Crea un repository vuoto su GitHub
1. Vai su **[github.com/new](https://github.com/new)** (accedi o registrati gratis se non hai un account).
2. Inserisci un nome (es. `collector-revelation-monitor`), scegli **Public** (minuti illimitati gratis!) o **Private** (2.000 minuti/mese gratis: ne usiamo solo ~300/mese), **NON** spuntare *"Add a README"* e clicca **Create repository**.
3. Copia l'URL del repository (es. `https://github.com/TuoUtente/collector-revelation-monitor.git`).

### Passo 2 — Carica il progetto con 1 click
- Fai doppio click su **`carica_su_github.bat`** nella cartella del progetto, incolla l'URL copiato e premi Invio *(oppure manda qui in chat l'URL del repository!).*

### Passo 3 — Inserisci i 2 Secrets su GitHub e fai il primo test
1. Nella pagina del tuo repository su GitHub clicca in alto su **Settings** -> nel menu a sinistra **Secrets and variables** -> **Actions**.
2. Clicca **New repository secret** e crea questi **2 segreti**:
   - Nome: `TELEGRAM_BOT_TOKEN` — Valore: il token presente nel tuo `config.json`
   - Nome: `TELEGRAM_CHAT_ID` — Valore: `795579441`
3. Clicca in alto sulla scheda **Actions**:
   - Seleziona a sinistra **Monitor Collector FF VII Revelation PS5 (Ogni Ora)**.
   - Clicca a destra **Run workflow**, metti la spunta su *"Invia un messaggio di riepilogo su Telegram"* e premi il tasto verde **Run workflow**.
   - Dopo ~20 secondi ti arriverà sul telefono il messaggio **"☁️ Verifica Cloud GitHub Actions Completata!"**: da quel momento farà tutto da solo ogni ora!

*(Nota: GitHub sospende i cron automatici solo se un repository non riceve alcuna modifica per 60 giorni consecutivi, avvisandoti via email con un link per riattivarlo con un click).*

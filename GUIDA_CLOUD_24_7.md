# Guida Cloud 24/7 Continuo Gratis (Render.com + cron-job.org)

Questa configurazione ti permette di passare dai controlli saltuari di GitHub Actions a un **Radar 24/7 continuo gratuito** che controlla i **6 Square Enix Store europei ogni ~25 secondi** (~3.500 controlli al giorno!), con:
- **⚡ Bottone Aggiungi al Carrello 1-Click** (`cart.php?action=add&sku=...`)
- **🔔 Raffica allarme 3x** su Telegram appena torna disponibile
- **📡 Segnale anticipatore Pre-Restock** (avvisa se torna Collector Xbox/Switch 2 o Deluxe PS5)
- **🩺 Autodiagnosi anti-cecità** (avvisa se Cloudflare blocca uno store Square Enix per 3 cicli di fila)
- **🤖 Comandi interattivi Telegram 24/7** (`📊 Stato`, `🔍 Controlla Ora`, `🩺 Salute Radar`, `🌐 Lista Siti`) anche a PC spento!
- **🛡️ Filtro anti-bagarini** (`max_price_eur: 450.0`)

---

## 🚀 Attivazione in 3 minuti (100% Gratis, Zero Carte di Credito)

### Passo 1 — Avvia il Radar su Render.com (1 Click Blueprint)
1. Apri questo link diretto di deploy sul tuo repository GitHub:
   👉 **[https://render.com/deploy?repo=https://github.com/MarcoArnesano00/FinalFantasy7RevelationCollectorTracker](https://render.com/deploy?repo=https://github.com/MarcoArnesano00/FinalFantasy7RevelationCollectorTracker)**
2. Accedi gratis su Render usando **Sign in with GitHub**.
3. Render caricherà automaticamente tutto da `render.yaml` (regione **Frankfurt**, piano **Free**, Python 3.12, `python monitor.py --cloud`, `/health`).
4. Inserisci nei 2 campi che ti chiede:
   - `TELEGRAM_BOT_TOKEN`: il token presente nel tuo `config.json`
   - `TELEGRAM_CHAT_ID`: `795579441`
5. Premi **Apply / Create Blueprint** e attendi ~2 minuti: appena il servizio va **Live**, riceverai sul telefono il messaggio **"🟢 Radar Sniper Avviato (Cloud 24/7)!"** e Render ti mostrerà il tuo link pubblico (es. `https://ff7-revelation-collector-radar.onrender.com`).

### Passo 2 — Tieni il Radar sempre sveglio 24/7 (Gratis con cron-job.org)
Il piano gratuito di Render mette in pausa un servizio solo se non riceve visite per 15 minuti. Per impedirglielo per sempre:
1. Vai gratis su **[https://cron-job.org](https://cron-job.org)** e crea un account (zero carta di credito).
2. Clicca **CREATE CRONJOB**:
   - **Title:** `Keep Alive FF7 Radar`
   - **URL:** `https://<IL-TUO-INDIRIZZO>.onrender.com/health`
   - **Execution schedule:** `Every 5 minutes`
3. Clicca **CREATE**. Fatto! Il tuo radar resterà attivo **24 ore su 24, 7 giorni su 7** controllando Square Enix ogni ~25 secondi!

### Passo 3 — Suoneria dedicata sul telefono (consigliatissimo!)
Su Telegram (Android o iPhone):
1. Apri la chat di **`@collectorrevelationbot`** -> tocca il nome in alto -> **Notifiche** -> **Personalizza**.
2. Imposta una **suoneria lunga/forte** e (se il telefono lo consente) attiva l'eccezione per il **Non Disturbare**.
3. Aprendo dal browser del telefono `https://<IL-TUO-INDIRIZZO>.onrender.com` hai anche la **Dashboard Web in tempo reale** con tutti i 14 siti!

# Monitor Disponibilità - Final Fantasy VII Revelation (Collector's Edition)

Tool in Python per monitorare in tempo reale lo **Square Enix Store (IT)** e ricevere un avviso istantaneo non appena la **Collector's Edition** di *Final Fantasy VII Revelation* torna disponibile o preordinabile.

## Funzionalità incluse
1. **Controllo Intelligente Multi-Livello (Square Enix Store / BigCommerce)**:
   - Analizza specificamente il riquadro **Collector's Edition** (ignorando la Standard/Deluxe Edition se sono disponibili mentre la Collector è esaurita).
   - Controlla lo stato dei pulsanti (`Preordina`, `Aggiungi al carrello` vs `Lista d'attesa`, `Esaurito`, `Non disponibile`), i metadati `Schema.org` (`InStock` / `PreOrder` vs `OutOfStock`) e i dati interni `BCData` di BigCommerce.
   - Se la pagina principale ha link a sottopagine dedicate alla Collector's Edition (es. PS5 / PC), le ispeziona automaticamente.
   - Usa `curl_cffi` (impersonificazione TLS di Chrome) + *jitter* casuale tra i controlli per evitare blocchi o rate-limit.
2. **Avviso Desktop Istantaneo (Windows)**:
   - **Apertura automatica del browser** direttamente sulla pagina d'acquisto.
   - **Allarme sonoro** multi-tono per attirare subito l'attenzione.
   - **Popup sempre in primo piano** + **Notifica Toast di Windows**.
3. **Notifica Push tramite Bot Telegram**:
   - Invia un messaggio immediato su smartphone/PC con stato, prezzo e link diretto per il checkout.
   - Include una procedura guidata (`configura_telegram.bat`) che rileva da sola il tuo `chat_id`.

---

## Utilizzo Rapido (Doppio Click)

- **`test_notifiche.bat`**: Esegue una simulazione immediata per verificare che l'apertura automatica del browser, l'allarme sonoro, il popup Windows e Telegram funzionino sul tuo PC.
- **`configura_telegram.bat`**: Procedura guidata passo-passo per collegare il tuo Bot Telegram in 30 secondi.
- **`avvia_monitor.bat`**: Avvia il monitoraggio in una finestra del terminale con log colorato in tempo reale.
- **`avvia_in_background.vbs`**: Avvia il monitoraggio **invisibile in background** (senza finestre aperte nella barra delle applicazioni). Tutte le attività vengono salvate in `monitor.log`.
- **`ferma_background.bat`**: Ferma il processo di monitoraggio avviato in background.

---

## Configurazione (`config.json`)

Puoi personalizzare i parametri aprendo `config.json`:

```json
{
  "url": "https://it.store.square-enix-games.com/final-fantasy-vii-revelation",
  "target_keywords": [
    "collector's edition",
    "collector edition",
    "collector"
  ],
  "check_interval_seconds": 25,
  "jitter_seconds": 8,
  "alert_cooldown_seconds": 300,
  "desktop_alert": {
    "enabled": true,
    "open_browser_automatically": true,
    "sound_alarm": true,
    "alarm_duration_seconds": 6,
    "popup_window": true,
    "windows_toast": true
  },
  "telegram": {
    "enabled": false,
    "bot_token": "INSERISCI_QUI_IL_TUO_BOT_TOKEN",
    "chat_id": "INSERISCI_QUI_IL_TUO_CHAT_ID"
  }
}
```

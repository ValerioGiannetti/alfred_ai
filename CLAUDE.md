# Regole di lavoro su Alfred

Alfred è il maggiordomo di famiglia di Valerio. È fatto di tre parti:
- `alfred-backend/`: Python, FastAPI e LangGraph;
- `Alfred-android/`: Kotlin e Compose;
- `Alfred-desktop/`: Flutter per Windows.

Rispondi in **italiano**.

## Prima di modificare
- **Prima di qualsiasi modifica, controlla e fammi sapere, così approvo oppure no.**
  - Prima indaga (codice, log, test).
  - Poi spiega cosa hai trovato e la correzione che proponi.
  - Aspetta il «sì» prima di toccare codice, fare commit o aprire PR.

## Come si consegna
- **Tutto passa da git**, su `https://github.com/ValerioGiannetti/alfred_ai`:
  1. crea un branch da `main`;
  2. fai il commit e il push;
  3. apri la PR;
  4. controlla che la CI sia verde (Backend, Android, Desktop).
- **Il merge lo fa Valerio**, mai l'assistente.
- **Ogni modifica ha la sua spiegazione:** un file `.md` in `docs/` (o in `alfred-backend/docs/`) che spiega il
  codice scritto.
- **Aggiorna sempre `docs/PERCORSO_CODICE_BACKEND.md`** quando cambia il backend. È la guida passo passo: cosa si
  crea all'avvio, chi chiama chi, i cicli in background, gli endpoint.
- **I test del backend** devono passare: `cd alfred-backend && python -m pytest -q`.

## Sicurezza e privacy (non si cambiano)
- **Il repo è PUBBLICO.**
  - Non mettere nel repo chiavi, token, `.env`, `google-services.json`, la chiave di deploy o il keystore.
  - I segreti stanno solo nei Secrets di GitHub Actions o nel `.env` del server.
  - Se un segreto compare in chat, non ripeterlo e consiglia di cambiarlo.
- **I documenti personali non vanno mai ai modelli:** `documents.py` non si importa nei moduli che parlano con
  gli LLM.
- **Le azioni che escono da Alfred chiedono conferma.** Questo vale per email, agenda, prenotazioni,
  cancellazioni, riavvii, chiamate e messaggi.
  - Quelle irreversibili non si possono autorizzare in modo permanente.
- **Dati sensibili:**
  - **Dati di salute:** vanno ai modelli solo con l'interruttore acceso.
  - **Allegati sensibili:** si leggono solo su richiesta esplicita.
  - **Rubrica:** un contatto per volta, mai la rubrica intera.
  - **Foto del corpo:** restano sul server dell'utente.
  - **Analisi della pulizia del telefono:** resta sul telefono.
- **I calcoli di meccanica, elettrica e biochimica** servono solo alla pre-progettazione.

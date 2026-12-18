# Piani di business: sezione dedicata, PDF e Drive

## Il problema

Quando chiedevi «vorrei fare un business…», l'esperto Business rispondeva in chat con tabelle lunghe in markdown.
Sul telefono erano difficili da leggere, e poi si perdevano nella conversazione.

## La soluzione in breve

1. **Il piano si salva**, con un tool apposta: `salva_piano_business`.
2. **I numeri non li ricopia il modello.** Le tabelle (ipotesi, metriche chiave, mese per mese, scenari) le
   ricostruisce il codice dalle ipotesi del calcolo `conti_startup` fatto nello stesso turno. Così nel piano salvato
   non ci sono cifre inventate o trascritte male.
3. **Nell'app c'è la sezione «Business»** (menu › Sapere e progetti). Da lì:
   - vedi l'elenco dei piani, con cassa necessaria, mese di rientro e pareggio;
   - apri il piano completo (le tabelle scorrono in orizzontale);
   - apri o condividi il **PDF**;
   - fai **«Salva su Drive»**, che mette il PDF in `Alfred › Business`;
   - **elimini** il piano, dopo una conferma.
4. **In chat arriva una card** «📄 Piano salvato» con i pulsanti **Apri** e **PDF**.
5. **Stesso progetto, nuova versione.** Se rifai i conti con altre ipotesi, il nuovo salvataggio diventa la v2, la
   v3 e così via. Le versioni vecchie restano.

## Il percorso del codice

### Backend

| File | Cosa fa |
|---|---|
| `alfred_agents/business.py` · `conti_startup` | oltre a restituire il report, salva le ipotesi nel turno: `Turn.business_calc = asdict(Assumptions)` |
| `alfred_agents/tools.py` · `Turn` | due campi nuovi: `business_calc` (l'ultimo calcolo del turno) e `business_plan` (il piano appena salvato, per la card) |
| `alfred_agents/business_plans.py` | tabella `business_plans` (utente, progetto, versione, titolo, data, sintesi, ipotesi in JSON, id su Drive); `BusinessPlans` (add/get/list/delete/set_drive/app_item); `tables_md` costruisce le tabelle dalle ipotesi; tool `salva_piano_business(titolo, sintesi, progetto)` |
| `alfred_agents/business_pdf.py` | PDF con reportlab: copertina con le tre cifre chiave, poi sintesi e tabelle. Riusa font, stili e conversione markdown di `study_pdf.py` |
| `alfred_agents/service.py` | `on_business` per i messaggi `business.request/get/update`; `business_to_drive` (cartelle `Alfred` → `Business`, carica il PDF, segna `drive_id`); in `_deliver`, se `turn.business_plan` c'è, invia `business.card` e la lista aggiornata |
| `alfred_agents/protocol.py` | `BUSINESS_REQUEST/GET/UPDATE` (app → server), `BUSINESS_LIST/ITEM/CARD` (server → app) |
| `rest_new.py` | crea `svc.business_plans` all'avvio e il endpoint `GET /files/business/{id}.pdf`. Il PDF si genera al volo e solo per il proprietario; sul server non restano file |
| `skills/business/SKILL.md` | passo 8: a fine analisi chiama `salva_piano_business` senza ricopiare le tabelle; in chat basta una frase |

**Come funziona il tool.** `salva_piano_business` controlla `Turn.business_calc`:

- **se manca**, risponde all'esperto «prima calcola con `conti_startup`». Senza un calcolo vero, il piano non si salva;
- **se c'è**, salva la sintesi scritta dal modello insieme alle ipotesi del calcolo. Poi mette la scheda del piano in
  `Turn.business_plan`, da cui `_deliver` prende la card per l'app.

La versione si conta per progetto. Il progetto è il titolo, oppure il
campo `progetto` se il modello lo indica, ridotto a minuscole e trattini («Consulenza AI per PMI» → `consulenza-ai-per-pmi`).

**La data.** È quella del fuso di casa (`ALFRED_TZ`, predefinito `Europe/Rome`), non quella del server.

### Android

| File | Cosa fa |
|---|---|
| `net/Protocol.kt` | `BusinessPlan`, `BusinessList`, `BusinessRef` e le costanti `business.*` |
| `data/AlfredRepository.kt` | `businessPlans`, `openBusiness`, `requestBusinessPlans`, `openBusiness(id)`, `businessOp(id, op)`; la `business.card` diventa un messaggio di chat con il campo `business` |
| `ui/screens/BusinessScreen.kt` | elenco, `BusinessSheet` (dettaglio con `MarkdownText`), `BusinessBubble` (card in chat), `rememberBusinessPdfAction` (scarica, apre, condivide) |
| `ui/components/Model3D.kt` · `ModelFiles.downloadBusinessPdf` | scarica `/files/business/{id}.pdf` con il token; tiene una sola copia nella cache |
| `ui/AlfredRoot.kt` | voce di menu «Business» |
| `ui/screens/ChatScreen.kt` | bolla del piano e foglio del dettaglio aperto dalla chat |

## Privacy e sicurezza

- **I piani sono per utente.** Tutte le query filtrano su `user_id`, e anche il PDF controlla il proprietario.
- **Drive usa il permesso già concesso** (`drive.file`), che vale solo per i file creati da Alfred. Salvare su Drive
  è un'azione che chiedi tu col pulsante, e il file resta nel tuo Drive.
- **Nessuna nuova chiave e nessun segreto.**
- Il PDF e la sezione riportano: «Numeri calcolati dal codice… Non è consulenza finanziaria».

## Test

`tests/test_business_plans.py` verifica:

- le versioni per progetto e la separazione fra utenti;
- le tabelle generate dal calcolo;
- che il tool rifiuti di salvare senza `conti_startup` e salvi con le stesse ipotesi;
- il PDF valido e il nome del file;
- i messaggi dell'app, cioè elenco, dettaglio, Drive con cartelle e upload finti, eliminazione ed errori;
- Drive senza Google collegato;
- che l'esperto Business abbia il tool.

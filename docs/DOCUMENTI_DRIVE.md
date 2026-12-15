# Documenti su Google Drive: Biblioteca personale e analisi dei contratti

L'utente dà ad Alfred i suoi documenti mettendoli su **Google Drive**, non sul server. Le cartelle sono due, dentro
una cartella **Alfred**:

| Cartella | A cosa serve | Quando la legge Alfred |
|---|---|---|
| **Alfred › Biblioteca** | manuali, libri, appunti, normative: materiale da **consultare** | ogni 3 ore legge da solo i file nuovi o cambiati; con «aggiorna la biblioteca» li legge subito |
| **Alfred › Da analizzare** | contratti, preventivi, lettere, regolamenti da **analizzare** | **solo su richiesta**: «analizza il contratto della palestra» |

Le cartelle **non si creano da sole**. Si possono creare a mano su Drive, oppure chiedendo ad Alfred «crea le
cartelle su Drive»: compare la card di conferma.
- Per crearle basta il permesso dei backup, che hai già.
- Per **leggere** i file che ci metti serve anche la lettura di Drive (`drive.readonly`). Se manca, Alfred crea le
  cartelle e ti avvisa di ricollegare Google.
- In **Impostazioni → Account Google** vedi lo stato: «Google Drive: backup ✓ · lettura documenti ✓/✗». I file si caricano dove si preferisce: app Drive del telefono, sito, PC.

## Privacy

- **Permesso `drive.readonly` (sola lettura).** Il codice cerca solo la cartella «Alfred» e legge solo dentro
  «Biblioteca» e «Da analizzare», sottocartelle comprese fino a 2 livelli.
  - Non fa ricerche nel resto del Drive e non modifica o cancella file.
  - L'unica scrittura è la creazione delle cartelle, con conferma.
- **Personale.** Ognuno usa la cartella del proprio Drive. Nell'indice ogni pezzo porta l'`user_id` e la ricerca
  filtra sempre per utente.
- **Sono file dati ai modelli apposta.** La sezione **Documenti** dell'app (carta d'identità, passaporto…,
  `documents.py`) è un'altra cosa e resta fuori dai modelli: `drive_docs.py` non la importa, e un test lo
  controlla.
- **«Da analizzare» si legge solo su richiesta:** non viene indicizzata e non finisce nella ricerca.

## Cosa serve sul tuo lato (una volta)

1. **Google Cloud Console** → progetto di Alfred → *Schermata di consenso OAuth* → *Accesso ai dati*: aggiungi lo
   scope `https://www.googleapis.com/auth/drive.readonly`. La *Google Drive API* è già attiva per i backup.
2. **App:** Impostazioni → Account Google → **ricollega** e accetta la lettura di Google Drive. Appena ricollegato,
   Alfred legge subito la Biblioteca.

## Come funziona

### Biblioteca (ricerca)

```
DriveDocs._loop (ogni DRIVE_DOCS_INTERVAL_H ore, predefinito 3)
  └─ tick() → per ogni utente con il permesso drive.readonly → sync_user(uid)
       1. folders(uid): trova Alfred / Biblioteca / Da analizzare   (drive.find_folder)
       2. drive.files(Biblioteca): elenco dei file, anche nelle sottocartelle
       3. per ogni file nuovo o con modifiedTime cambiato:
            read() → drive.download (Documenti/Fogli/Presentazioni Google esportati in testo)
                   → attachments.extract_text con limiti alti (30 MB, 400 pagine, 600.000 caratteri)
            _index() → pezzi da ~1200 caratteri (experts/corpus.chunks)
                     → embedding denso + BM25 (lo stesso della memoria)
                     → Qdrant, collection user_library
       4. file spariti da Drive → tolti dall'indice
       5. stato di ogni file nella tabella drive_docs (ok / errore e motivo)
```

- **La ricerca: `cerca_nei_miei_documenti(domanda)`.** Usa la ricerca ibrida (densa + BM25, fuse con RRF),
  filtrata per utente, con al massimo 2 pezzi per file. Restituisce i passi con `[n]`, il nome del file e il link
  Drive.
- **Chi la usa.** La hanno **tutti** gli esperti e Alfred.
- **Le domande tipiche:** «nel manuale della caldaia cosa dice sulla pressione?», «nei miei appunti di Flutter…».

### Analisi (su richiesta)

```
«analizza il contratto della palestra»
  → router: pratiche (parole chiave: contratto, clausole, da analizzare, analizza il documento…)
  → Pratiche: analizza_documento(nome="contratto palestra", focus=…)
       1. find(): cerca il file prima in «Da analizzare», poi nella Biblioteca
          (tutte le parole del nome, senza accenti né maiuscole). Più file → l'esperto chiede quale.
       2. read(): testo completo
       3. fino a 45.000 caratteri (~30 pagine) → il testo intero all'esperto
          oltre → sezioni da ~24.000 caratteri, 3 alla volta; per ognuna il modello scrive appunti
          (parti, durata, rinnovo, disdetta, costi, penali, obblighi, clausole da guardare, pagine)
  → Pratiche scrive l'analisi secondo il suo SKILL.md:
       in breve · durata e rinnovo · soldi · obblighi · da guardare con attenzione · cosa chiedere
       · scadenze, proposte in agenda o tra le scadenze, con conferma
       · «non è un parere legale», e quando serve un professionista
```

- **PDF scansionati:** non hanno testo. L'esperto lo dice e suggerisce di aprirli su Drive con «Apri con →
  Documenti Google», che riconosce il testo.
- **Immagini e moduli di Google:** non si leggono, e il motivo compare in `biblioteca_drive`.

## Tool

| Tool | Chi lo ha | Cosa fa |
|---|---|---|
| `cerca_nei_miei_documenti` | tutti | ricerca nella Biblioteca dell'utente |
| `biblioteca_drive` | Alfred, Pratiche | cartelle presenti, file letti, file non leggibili e perché |
| `aggiorna_biblioteca` | Alfred, Pratiche | rilegge subito la Biblioteca |
| `crea_cartelle_drive` | Alfred, Pratiche | propone di creare le cartelle mancanti (card `drive.folders`) |
| `documenti_da_analizzare` | Pratiche | elenco dei file in «Da analizzare» |
| `analizza_documento` | Pratiche | lettura completa di un documento per l'analisi |

Pratiche ha anche `propose_calendar_event`, per mettere in agenda le scadenze trovate.

## File

- **`alfred_google/oauth.py`:** `DRIVE_READ_SCOPE` in `SCOPES`; `status()` dice anche `drive`.
- **`alfred_google/drive.py`:** `find_folder`, `create_folder`, `files` (con le sottocartelle), `download`
  (esporta i tipi di Google).
- **`alfred_agents/attachments.py`:** `extract_text` accetta limiti più alti (`max_chars`, `max_pages`,
  `max_bytes`); i default restano quelli degli allegati email.
- **`alfred_agents/drive_docs.py`:** classe `DriveDocs` (indice, ricerca, analisi, ciclo) e i tool.
- **`rest_new.py`:** crea `DriveDocs`, che usa la Qdrant e l'embedding della memoria e `brain.worker` per gli
  appunti delle sezioni. Lo avvia e lo collega ai tool.
- **`service.py · on_google_connected`:** subito dopo il collegamento a Google legge la Biblioteca.
- **`tools.py`:** distribuisce i tool (tabella sopra).
- **`routing_cues.py`, `data/router_seed.jsonl`:** le richieste di analisi vanno a Pratiche.
- **`skills/pratiche/SKILL.md`:** la procedura di analisi.
- **`skills/alfred/SKILL.md`:** quando usare la Biblioteca.
- **`.env.example`:** `DRIVE_DOCS_INTERVAL_H`.

**Test** (`tests/test_drive_docs.py`):
- la Biblioteca indicizza, cerca, non rilegge i file non cambiati, aggiorna quelli cambiati e toglie quelli spariti;
- un altro utente non vede niente;
- un file illeggibile viene registrato con il motivo;
- analisi di un documento corto (testo intero) e di uno lungo (per sezioni), e nome ambiguo;
- senza permesso l'esperto lo dice;
- le cartelle si creano solo dopo la conferma;
- `documents.py` non viene importato.

## Aggiornamento: cartelle anche senza permesso di lettura

**Prima.** `crea_cartelle_drive` chiedeva il permesso di lettura anche solo per creare le cartelle. Senza quel
permesso rispondeva «ricollega Google» e non creava niente: su Drive restava solo «Alfred backup».

**Ora.**
- **`_ready(read=False)`.** Per creare basta `drive.file`; se manca la lettura, la risposta e la conferma lo dicono.
- **`oauth.status`.** Dice anche `driveBackup` (permesso dei backup) oltre a `drive` (lettura); l'app li mostra in
  Account Google.
- **Test:** `test_cartelle_anche_senza_permesso_di_lettura`.

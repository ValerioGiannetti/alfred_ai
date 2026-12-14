# Affidabilità: backup, DevOps che si ripara da solo, registro, collaudo

Più Alfred agisce da solo, più deve essere solido. Questa parte aggiunge quattro cose:
- **A. Backup**: ogni notte, cifrati, con una copia su Google Drive e la prova di ripristino la domenica.
- **B. Riparazioni automatiche**: DevOps riavvia da solo i container caduti e libera il disco.
- **C. Registro**: ogni riparazione finisce nel registro dell'autonomia, con un riepilogo la domenica.
- **D. Collaudo**: due prove nuove.

## A. Backup — `alfred-backend/alfred_agents/backup.py`

### Cosa salva
| Nell'archivio | Da dove | Note |
|---|---|---|
| `db/` | tutti i database SQLite del volume dati | copiati a caldo con l'API di backup di SQLite (coerenti anche mentre Alfred lavora); dentro ci sono anche scansioni del corpo e documenti |
| `qdrant/` | uno snapshot per ogni collection della memoria | creato con l'API di Qdrant, scaricato e poi tolto da Qdrant |
| `progetti/` | `PROJECTS_DIR` | senza `.cestino` e senza file temporanei |
| `data/` | i file piccoli del volume dati | esempi imparati dal router, modello del router, container ignorati… |
| `manifest.json` | — | elenco dei file con dimensione e impronta SHA-256 |

Restano fuori le cose che si riscaricano: cache di cibi e ricette, modelli di embedding, corpus degli esperti, APK
dell'app, cestino, backup precedenti.

### Cifratura
- AES-256-GCM a blocchi da 1 MB, con chiave ricavata con scrypt dalla frase `BACKUP_KEY` del `.env`.
- Ogni blocco porta il suo numero e un segno "ultimo": un file troncato, modificato o aperto con la chiave
  sbagliata dà errore, non dati sbagliati.
- **Senza `BACKUP_KEY` i backup restano solo sul server, in chiaro, e non vanno su Drive.** DevOps lo segnala.

### Quando e quanti
- Ogni notte a `BACKUP_TIME` (03:30, ora di casa). Se all'avvio l'ultimo ha più di 30 ore, uno di recupero dopo
  10 minuti.
- Si tengono gli ultimi 7 giorni (uno al giorno) più l'ultimo di ognuna delle 4 settimane precedenti, sia sul
  server (`/data/backup`) sia su Drive.
- Prima di cominciare controlla lo spazio libero (la dimensione dell'ultimo backup più un margine).

### Copia su Google Drive
- Cartella **"Alfred backup"** nel Drive dell'amministratore (`BACKUP_GOOGLE_USER`, altrimenti il primo di
  `DEVOPS_ADMINS`).
- Nuovo permesso `drive.file` (`alfred_google/oauth.py`): Alfred vede **solo** i file che ha creato lui, mai il
  resto del Drive. Client in `alfred_google/drive.py`: caricamento a blocchi in streaming, 3 tentativi.

### Prova di ripristino (la domenica)
Decifra l'ultimo backup in una cartella temporanea, lo apre, confronta dimensioni e impronte con il manifest e
controlla ogni database con `PRAGMA integrity_check`.

### Avvisi
I problemi diventano problemi di DevOps, con una push agli amministratori una volta per problema:
- backup fallito, o l'ultimo riuscito più vecchio di 36 ore;
- copia su Drive non riuscita (anche: «ricollega Google»);
- prova di ripristino fallita;
- chiave mancante.

### Strumenti di DevOps
- `backup_status`: ultimo backup, quanti sul server e su Drive, esito della prova.
- `backup_now`: un backup subito, con la prova se richiesta.

Nel briefing del mattino c'è una riga sullo stato dei backup.

### Ripristino — `scripts/backup_restore.py`
1. Aprire il backup in una cartella, con il controllo delle impronte:
   `docker compose exec alfred python scripts/backup_restore.py /data/backup/<file> /data/ripristino`.
   Il file può arrivare anche da Drive. Se il `.env` è perso, si usa `--chiave-da-tastiera`.
2. Con Alfred fermo, copiare `db/`, `progetti/` e `data/` al loro posto (i comandi sono all'inizio dello script).
3. Ricaricare la memoria: `--qdrant /data/ripristino` carica gli snapshot in Qdrant.

## B. DevOps si ripara da solo — `alfred_agents/devops.py`
A ogni controllo (ogni 5 minuti), **prima** degli allarmi, `self_heal()`:

**Container caduti** (`DEVOPS_AUTO_RESTART=true`, è la scelta predefinita).
- Si riavviano i container fermi per errore (codice d'uscita diverso da 0) o «non in salute». Anche quelli uccisi
  per memoria esaurita (`OOMKilled`).
- **Non** si toccano:
  - quelli fermati apposta: uscita 0, `docker stop` (143, o 137 senza memoria esaurita);
  - quelli nell'elenco degli ignorati («non controllare più practiko»);
  - quelli che Docker sta già riavviando;
  - Alfred stesso.
- Al massimo `DEVOPS_MAX_RESTARTS_PER_HOUR` (2) riavvii all'ora per container. Poi resta l'allarme normale e
  DevOps, se interpellato, guarda i log invece di riprovare.
- Avviso a cose fatte: «🔧 Server: riparato da solo — Ho riavviato alfred_qdrant (era: Exited (1)…)».

**Disco oltre l'85%** (al massimo ogni 6 ore): svuota il cestino scaduto della pulizia del server e i backup
locali in eccesso, poi avvisa con lo spazio liberato. Per il resto resta la pulizia con conferma (`cleanup_scan`).

**Certificati HTTPS**: c'era già l'avviso sotto i 10 giorni.

Il proxy Docker resta com'era: legge i container e può solo riavviarli (`ALLOW_RESTARTS=1`), nient'altro.

## C. Registro
- Ogni riparazione automatica va nel **registro dell'autonomia** (`autonomy_log`, origine `devops`) di ogni
  amministratore. Compare nell'app in Impostazioni → Autonomia → Registro, insieme alle altre azioni fatte da sole.
- La **domenica** il briefing del mattino aggiunge il riepilogo della settimana: quante azioni Alfred ha fatto da
  solo, per tipo («riavvii di container: 2, eventi creati: 3»), quante non riuscite e i backup riusciti su 7.

## D. Collaudo — `scripts/collaudo.py`
Due prove nuove, oltre a quelle che c'erano:
- `domini`: una frase per ognuno dei 19 esperti. Il risultato dice quanti ne indovina il router da solo e quanti
  con le reti di sicurezza (`routing_cues`).
- `backup`: un backup vero in una cartella temporanea (database e memoria, senza progetti), cifrato con
  `BACKUP_KEY`, la prova di ripristino e il controllo del permesso Drive dell'amministratore.

```
docker compose exec alfred python scripts/collaudo.py --rapido
docker compose exec alfred python scripts/collaudo.py --solo backup
```

## Da fare una volta sola
1. **Chiave dei backup** nel `.env` del server. Una frase lunga, ad esempio da un generatore di password:
   ```
   openssl rand -base64 32
   ```
   `BACKUP_KEY=<quella frase>`. **Salvala anche nel tuo gestore di password**: se il server si rompe, il `.env`
   va perso con lui e senza la chiave i backup su Drive non si aprono.
2. **Google Cloud Console** (lo stesso progetto del login Google di Alfred):
   - API e servizi → Libreria → **Google Drive API** → Abilita;
   - Schermata di consenso OAuth → Ambiti → aggiungi `.../auth/drive.file`.
3. **Nell'app**: Impostazioni → Google → scollega e ricollega, accettando anche Drive. Finché non lo fai, i backup
   si fanno sul server e DevOps ti ricorda di ricollegare Google.
4. Riavvio automatico: è già acceso. Per spegnerlo: `DEVOPS_AUTO_RESTART=false`.
5. Dopo il deploy: `docker compose exec alfred python scripts/collaudo.py --solo backup`.

## Test
`tests/test_backup.py`:
- **Cifratura**: andata e ritorno; chiave sbagliata, file troncato e file modificato danno errore.
- **Quanti si tengono**: 7 giornalieri e 4 settimanali.
- **Backup completo**: database, memoria e progetti senza cestino né cache; copia identica su Drive; prova di
  ripristino riuscita.
- **Problemi**:
  - un backup rovinato viene scoperto dalla prova;
  - senza chiave il backup resta sul server;
  - senza permesso Drive arriva l'avviso «ricollega Google»;
  - un backup vecchio viene segnalato;
  - con Qdrant irraggiungibile il backup fallisce e lo segnala, senza file a metà.
- **Ripristino**: lo script apre il backup.
- **DevOps**:
  - riavvia solo i container caduti, non quelli fermati apposta o ignorati, e li scrive nel registro;
  - al massimo 2 riavvii all'ora;
  - con l'interruttore spento non riavvia niente;
  - i problemi dei backup diventano problemi del server.

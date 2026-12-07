# Alfred per PC

Il client desktop di Alfred, in Flutter. Si collega allo stesso server dell'app Android, con lo stesso
protocollo WebSocket, e mostra le stesse cose: quello che fai sul PC lo ritrovi sul telefono e viceversa.

| Sezione | Cosa fa sul PC |
|---|---|
| Chat | Risposte in Markdown, 👍/👎 con il motivo, proposte di Alfred con "Sì, fallo", card di ricette, resoconti e ricerche. Invio manda, Maiusc+Invio va a capo |
| Nutrizionista, Personal Trainer | Programma della settimana giorno per giorno, "Come si fa?" (ricetta o spiegazione dell'esercizio), conferma o rifiuto delle proposte, peso/BMI/fabbisogno |
| Resoconti | I resoconti mensili, e "prepara adesso" |
| Spesa e dispensa | Lista condivisa per reparto, "dal programma", "spesa fatta"; dispensa con scadenze |
| Ricette | Ricettario di famiglia: salva, togli, ingredienti in lista |
| Concierge | Ristoranti, hotel, eventi; prenotazione sempre con conferma esplicita |
| Viaggi | Programma giorno per giorno, link, lista delle cose da preparare |
| Documenti | Scadenze dei documenti (non passano mai dai modelli) |
| Studio | Percorsi, argomenti, ripasso con le schede |
| Officina | Progetti con disegni a tutta finestra (rotellina per ingrandire), componenti, passi, codice; **"Scarica tutto in una cartella del PC"** |
| Ricerche | Rapporti con le fonti, deep web, "Salva sul PC" (.md) e "Salva sul server" |
| Impostazioni | Server e token, notifiche di Windows, account Google |

Eventi in calendario ed email proposti da Alfred compaiono in un riquadro in basso a destra: non succede niente
finché non premi **Conferma**. Con la finestra in secondo piano arrivano le notifiche di Windows.

Restano sul telefono: voce, fotocamera (foto dei piatti, codici a barre, coach), Health Connect, diario dei
pasti e promemoria dei programmi.

---

## 1. Cosa serve (una volta)

1. **Flutter** (canale stable): https://docs.flutter.dev/get-started/install/windows/desktop
2. **Visual Studio 2022** (non VS Code) con il carico di lavoro **"Sviluppo di applicazioni desktop con C++"**:
   serve a Flutter per compilare l'eseguibile Windows.
3. Controlla che sia tutto a posto:
   ```powershell
   flutter doctor
   ```
   Le righe "Flutter" e "Visual Studio" devono essere verdi.
4. Per l'installer: **Inno Setup 6.3 o successivo**: https://jrsoftware.org/isdl.php

### Senza installare niente sul PC: compilazione su GitHub

Nel progetto c'è `.github/workflows/windows.yml`: GitHub compila Alfred su una sua macchina Windows (che ha già
tutto) e ti dà l'installer da scaricare.

1. Crea un repository su GitHub (anche privato) e carica il contenuto di questa cartella.
2. Scheda **Actions** → "Alfred desktop per Windows" → **Run workflow** (parte da solo a ogni push su `main`).
3. Dopo circa 10 minuti, nella pagina dell'esecuzione, scarica l'artefatto **Alfred-Setup** (zip con
   `Alfred-Setup-1.0.0.exe`) oppure **Alfred-portable** (la cartella pronta, senza installer).

Sui repository privati GitHub offre ogni mese un pacchetto di minuti gratuiti; una compilazione Windows ne
consuma una ventina (i minuti Windows contano doppio).

## 2. Provarlo subito

```powershell
cd alfred-desktop
flutter create --platforms=windows --project-name alfred_desktop --org com.alfred .
flutter pub get
flutter run -d windows
```

`flutter create .` serve solo la prima volta: genera la cartella `windows/` (il "guscio" C++ dell'app) e non
tocca `lib/` né `pubspec.yaml`. Con `flutter run`, se cambi il codice premi `r` nel terminale e l'app si
aggiorna senza riavviarla.

Per macOS o Linux: `--platforms=macos` o `--platforms=linux`, poi `flutter run -d macos` / `-d linux`.

## 3. Collegarlo ad Alfred

Al primo avvio si apre **Impostazioni**:

- **Indirizzo**: `wss://alfred-ai-be.duckdns.org/ws/agent` (già scritto)
- **Token**: lo stesso del telefono (Impostazioni → Server nell'app), oppure uno nuovo dal server:
  ```bash
  docker exec alfred_backend python -m alfred_agents.auth new famiglia1 valerio
  ```
  e la riga che stampa va aggiunta a `ALFRED_USERS` nel `.env` (poi `docker compose up -d`). Con un token
  dedicato puoi revocare il PC senza toccare il telefono.

"Salva e collegati": il puntino in alto a sinistra diventa verde. Il PC si presenta al server con un suo
`deviceId` (`desktop-…`), quindi conta come un dispositivo in più dell'utente, come un secondo telefono.

## 4. Installer per Windows

```powershell
.\build.ps1 -Installer
```

Fa tutto: genera `windows/` se manca, mette l'icona di Alfred, compila in release e crea
`installer\Output\Alfred-Setup-1.0.0.exe`. L'installer:
- si installa anche senza diritti di amministratore;
- crea il collegamento nel menu Start (serve anche alle notifiche di Windows) e, se vuoi, sul desktop;
- può avviare Alfred all'accensione del PC (opzione da spuntare).

Senza installer: `.\build.ps1` e copi tutta la cartella `build\windows\x64\runner\Release\` dove vuoi
(l'eseguibile è `alfred_desktop.exe`, le DLL accanto servono).

Per una nuova versione: aumenta `version:` in `pubspec.yaml` e `AppVersion` in `installer\alfred.iss`.

## 5. Com'è fatto il codice

```
lib/
  main.dart                 avvio: finestra, notifiche, tema, stato
  core/util.dart            id UUID, lettura tollerante del JSON, date in italiano
  core/settings.dart        indirizzo, token, preferenze (shared_preferences)
  net/protocol.dart         tipi dei messaggi (gli stessi di Protocol.kt e protocol.py) ed Envelope
  net/socket.dart           WebSocket: riconnessione 1 s → 30 s, coda dei messaggi offline, ping
  state/alfred_state.dart   lo stato di tutta l'app (come AlfredRepository.kt): riceve i messaggi del
                            server, aggiorna i dati, espone le azioni alle schermate
  ui/shell.dart             barra laterale a sezioni, notifiche, riquadro dei consensi
  ui/screens/*.dart         una schermata per sezione
  ui/widgets/markdown.dart  Markdown essenziale (titoli, elenchi, codice con "Copia", tabelle, link)
  ui/widgets/cards.dart     ricetta, esercizio, resoconto, disegni, consenso
```

Lo stato è un `ChangeNotifier`: le schermate lo ascoltano con `ListenableBuilder` e si ridisegnano quando
arriva qualcosa dal server. I dati restano JSON (`Map<String, dynamic>`) letti con piccoli helper
(`j.s('title')`, `j.i('id')`, `j.objs('items')`), così un campo nuovo del server non rompe niente.

Per aggiungere un messaggio del server: costante in `protocol.dart`, un `case` in `_handle` di
`alfred_state.dart`, e la schermata che lo mostra.

## 6. Note

- Il codice è stato controllato con l'analizzatore Dart sui sorgenti di Flutter stable (dicembre 2026): nessun
  errore. Con Flutter 3.47+ `flutter analyze` segnala come *deprecato* `package:flutter/material.dart`
  (Material sta passando al pacchetto `material_ui`): è solo un avviso, l'app si compila e funziona.
- Le notifiche di Windows compaiono solo con la finestra in secondo piano, e si spengono da Impostazioni.
- I file scaricati (disegni SVG, codice, rapporti, progetti interi) vanno dove scegli tu con la finestra
  "Salva con nome" di Windows.

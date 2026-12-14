# Aggiornamento automatico dell'app Android

Dopo il merge di una pull request, l'app Android si aggiorna da sola. Il desktop no: si aggiorna a mano come
prima (scelta voluta).

## Il percorso di una versione

```
merge su main
  └─ workflow Android (job build): versione = numero della build + 100, APK firmato con la chiave FISSA,
     version.json con versionCode, versionName, sha256, size, note (titolo della pull request)
       └─ job publish (solo su main, solo con la chiave fissa): scp sul server + deploy/publish_apk.sh
            └─ nel volume dei dati del container: /data/app/android/alfred.apk e poi version.json
                 └─ Alfred (app_updates.py) se ne accorge entro un minuto e lo annuncia:
                      • app.update sul WebSocket alle app aperte
                      • push di soli dati ai telefoni (sveglia l'app anche chiusa, senza notifica)
                           └─ l'app (AppUpdater.kt) scarica, controlla l'impronta e installa
```

Le pull request compilano e basta: niente pubblicazione.

## Server — `alfred-backend`
- `alfred_agents/app_updates.py`
  - `AppUpdates.latest()`: legge `version.json` e controlla che `alfred.apk` abbia la dimensione giusta (un APK a
    metà non viene mai annunciato).
  - `watch()`: ogni minuto; una versione nuova si annuncia **una volta sola**, anche dopo un riavvio del server
    (il numero annunciato è nel file `.annunciata`).
- `AlfredService.announce_app_update`: `app.update` alle app collegate e push di soli dati
  (`type=app.update`) a tutti i telefoni registrati.
- `rest_new.py`: `GET /app/android/latest.json` e `GET /app/android/alfred.apk`, **solo con il token della
  famiglia** (senza: 401). La cartella si può cambiare con `APP_UPDATES_DIR` (predefinita:
  `<cartella del database>/app/android`, cioè `/data/app/android` nel container).
- `deploy/publish_apk.sh`: il CI lo copia sul server con `scp` insieme all'APK e lo esegue **come file** (con la
  stessa chiave del deploy del backend). All'inizio veniva passato con `bash -s < script`: il primo
  `docker compose exec` leggeva il resto dello script dall'ingresso e il job risultava verde senza aver
  pubblicato niente; ora ogni `exec` legge da `/dev/null` e alla fine lo script **verifica** dentro il container
  che manifest e APK siano quelli giusti (altrimenti il job diventa rosso). Lo script controlla
  impronta e dimensione, copia nel container con `docker compose cp` (prima l'APK con un nome temporaneo, poi il
  manifest per ultimo) e riprova per due minuti se il backend si sta riavviando nello stesso momento.

Non serve cambiare il `docker-compose.yml` del server: i file vanno nel volume dei dati che c'è già.

## CI — `.github/workflows/android.yml`
- Passo **Versione**: `versionCode = numero della build + 100` (sempre più alto del precedente), `versionName =
  1.0.<versionCode>`; `build.gradle.kts` li legge da `ALFRED_VERSION_CODE` / `ALFRED_VERSION_NAME` (in locale
  restano 1 e 1.0.0).
- Passo **Chiave di firma**: se ci sono i secrets, l'APK è firmato con la chiave fissa (`signingConfigs.fissa`
  in `build.gradle.kts`). Senza, si usa la chiave di debug e non si pubblica nulla (avviso nel riepilogo).
- Job **publish**: solo `push` su `main` e solo con la chiave fissa.
- L'APK resta anche negli Artifacts (`alfred-rilascio`) per 14 giorni.

## App — `Alfred-android`
- `data/AppUpdater.kt`
  - **Quando controlla**: all'apertura (al massimo ogni 30 minuti), all'annuncio del server (WebSocket o push) e
    dal pulsante «Cerca aggiornamenti».
  - **Download**: in un file `.part`, poi controllo di dimensione e SHA-256 contro il manifest; se non torna si
    butta e si riprova la volta dopo.
  - **Quando installa**: se l'app è aperta aspetta che tu esca (non si chiude mentre la usi); dalle
    Impostazioni puoi installare subito con «Installa ora».
  - **Come installa**: `PackageInstaller`; da Android 12 con `USER_ACTION_NOT_REQUIRED` (permesso
    `UPDATE_PACKAGES_WITHOUT_USER_ACTION`) → **nessun tocco**, dal secondo aggiornamento in poi (il primo lo deve
    confermare Android, perché l'app installata è arrivata dal browser o dal file manager).
  - **Permesso**: serve «Installa app sconosciute» per Alfred. Se manca: notifica e pulsante «Concedi permesso».
  - Al riavvio nella versione nuova: notifica «Alfred aggiornato» e pulizia dell'APK scaricato.
- `UpdateReceiver`: esito dell'installazione. Se Android chiede conferma la mostra subito (app aperta) o con una
  notifica; se la firma non corrisponde lo dice chiaramente.
- **Impostazioni → Aggiornamenti**: versione installata, stato, «Aggiorna automaticamente» (acceso di default;
  spento = ti avvisa soltanto), «Cerca aggiornamenti», «Installa ora».
- Messaggi nel Logcat con il tag `AlfredUpdate`.

## Da fare una volta sola

### 1. Creare la chiave di firma (sul tuo PC)
Serve Java (`keytool` c'è con Android Studio, in `jbr\bin`). In PowerShell:
```
keytool -genkeypair -v -keystore alfred.jks -alias alfred -keyalg RSA -keysize 4096 -validity 10000
```
Scegli una password (te la chiede due volte, poi chiede nome e città: puoi mettere quello che vuoi).
**Conserva `alfred.jks` e la password in un posto sicuro**: senza, nessun aggiornamento futuro si potrà installare
sopra l'app (andrebbe disinstallata). Non metterla nel repo e non incollarla in chat.

Poi trasformala in testo per GitHub:
```
[Convert]::ToBase64String([IO.File]::ReadAllBytes("alfred.jks")) | Set-Clipboard
```

### 2. Secrets su GitHub
Repo → Settings → Secrets and variables → Actions → New repository secret:
| Nome | Valore |
|---|---|
| `ANDROID_KEYSTORE_B64` | il testo copiato al passo 1 |
| `ANDROID_KEYSTORE_PASSWORD` | la password della chiave |
| `ANDROID_KEY_ALIAS` | `alfred` (facoltativo: è il predefinito) |

I secrets del deploy (`DEPLOY_HOST`, `DEPLOY_SSH_KEY`, …) ci sono già e vengono riusati.

### 3. Primo passaggio sul telefono
La versione installata adesso è firmata con una chiave di debug diversa: Android non accetta l'aggiornamento
sopra. **Una volta sola**: disinstalla Alfred, scarica il primo APK firmato (Actions → Android → artefatto
`alfred-rilascio`) e installalo. Rifai l'accesso (indirizzo del server e token); i dati sono sul server.
Quando l'app lo chiede, consenti «Installa app sconosciute» per Alfred.

Da lì in poi: merge → qualche minuto → l'app si aggiorna da sola.

## Verifica
- GitHub: nel riepilogo del workflow Android «App Android 1.0.N pubblicata».
- Server: `docker compose logs --since 10m alfred | grep -i "versione dell'app"` →
  `Nuova versione dell'app Android: 1.0.N`.
- Telefono: Impostazioni → Aggiornamenti; oppure `adb logcat -s AlfredUpdate`.

## Test
`alfred-backend/tests/test_app_updates.py`: manifest valido, APK incompleto o manifest rotto non annunciati;
annuncio una volta sola anche dopo un riavvio; APK e manifest solo con il token (401 senza, 404 se non c'è niente).

## Modelli vocali dal server, aggiornamenti in Wi-Fi e ascolto dopo un aggiornamento

### Modelli vocali fuori dall'APK — `alfred_agents/voice_models.py`, `voice/VoskModelHolder.kt`
- **Il problema.** All'inizio gli APK di GitHub uscivano senza i modelli Vosk («Modelli vocali mancanti»). Messi
  dentro l'APK, però, lo portavano a 313 MB, da riscaricare a ogni aggiornamento.
- **Sul server.** All'avvio, se mancano, il server scarica una volta i tre modelli da alphacephei.com in
  `DATA_DIR/voice_models/` (circa 100 MB in tutto):
  - `model-it`: comandi in italiano;
  - `model-en`: la parola «Alfred»;
  - `model-spk`: riconoscimento della tua voce.

  Ne calcola l'impronta SHA-256 e scarta gli zip che non contengono il modello.
- **Gli endpoint**, solo con il token della famiglia: `GET /voice/models` dà l'elenco con versione, dimensione e
  impronta; `GET /voice/models/<nome>.zip` scarica un modello.
- **Sul telefono.** Al primo avvio della voce, o quando cambia la versione di un modello, l'app li scarica
  mostrando «Scarico i modelli vocali: N%». Controlla l'impronta, li estrae in `files/vosk/` e da lì in poi li usa
  dal telefono, anche senza rete.
- **Compilazione in locale.** Se l'APK li ha negli assets (con `scripts/download_vosk_model.sh`), si usano quelli.
- **Il controllo della build.** Il workflow Android ora fa il contrario di prima: la build diventa rossa se l'APK
  **contiene** i modelli, così resta leggero.

Il primo download dei modelli (circa 100 MB) parte con qualsiasi rete quando accendi l'ascolto: senza modelli la
voce non funziona.

### APK leggero: solo arm64 e librerie compresse — `app/build.gradle.kts`
Anche senza modelli l'APK pesava 210 MB, per le librerie native di ML Kit, MediaPipe e Vosk:
- **4 tipi di processore.** Erano incluse per tutti e quattro. Ora `abiFilters` tiene solo `arm64-v8a`, cioè
  tutti i telefoni degli ultimi anni. Restano esclusi gli emulatori x86 e i vecchi telefoni ARM a 32 bit; per un
  emulatore serve un'immagine arm64, oppure si toglie il filtro in locale.
- **Non compresse.** Erano salvate nell'APK senza compressione. Con `useLegacyPackaging = true` sono compresse: il
  download è molto più piccolo e Android le estrae all'installazione, con qualche MB in più sul telefono e un
  paio di secondi in più per installare.

### Aggiornamenti automatici solo in Wi-Fi — `data/AppUpdater.kt`
- **Con i dati mobili** una versione nuova non si scarica da sola: lo stato diventa «la scarico appena sei in
  Wi-Fi».
- **Appena arriva una rete non a consumo** riparte da sola (`NetworkCallback`).
- **A mano.** «Installa ora» o «Cerca aggiornamenti» scaricano anche con i dati.

### Ascolto dopo un aggiornamento
- **Perché si spegne.** Android chiude l'app per aggiornarla e, da Android 14, non lascia ripartire il microfono
  in background.
- **La notifica.** Appena installata la versione nuova, `BootReceiver` (`MY_PACKAGE_REPLACED`) mostra «Alfred
  aggiornato alla 1.0.N — tocca per riaprirlo e riattivare l'ascolto». Il tocco apre l'app e l'ascolto riparte.
- **L'avviso.** Se «Sempre in ascolto» è acceso ma la voce è spenta o in errore, l'app mostra «L'ascolto di
  «Alfred» è spento» con **Riattiva**.
- **Identificativo fisso.** Lo script dei modelli ora scrive un identificativo fisso, così nelle compilazioni
  locali un aggiornamento non ricopia i modelli.

### Test
`alfred-backend/tests/test_voice_models.py`: download una volta sola; zip sbagliato scartato; elenco e download
solo con il token, nomi non validi rifiutati.

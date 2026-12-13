# Ologramma e scansione del corpo: cosa non andava e cosa è cambiato

## Verifica fatta prima di cambiare
- La pagina dell'ologramma (`assets/model3d/holo3d.html`, three.js) è stata provata con un modello vero dell'Officina
  (costruito con lo stesso codice del server, due pezzi): si carica e si vede, con HUD e modalità costruzione.
  Il problema non era nella pagina ma nel modo in cui l'app scarica e apre il modello.
- La scansione del corpo con la ripresa a 360° si fermava sul server, prima ancora di arrivare all'avatar.

## Scansione del corpo (server)

### Causa: il modello della sagoma non era leggibile
`Dockerfile` scaricava U²-Net con `ADD https://… /opt/models/u2net_human_seg.onnx`. Docker dà ai file scaricati da
URL permessi `600` di root; Alfred gira come utente 10001, quindi vede il file ma non può leggerlo. Il codice
controllava solo che esistesse, sceglieva U²-Net e l'apertura falliva: ogni scansione finiva con «Scansione non
riuscita, riprova».

### Correzioni
- `Dockerfile` e `gpu_worker/Dockerfile`: `ADD --chmod=644 …` (e `# syntax=docker/dockerfile:1` in testa, per avere
  sempre un BuildKit che lo supporta). Correggere i permessi a mano dentro il container non basta: si perde al
  deploy successivo.
- `alfred_agents/body/capture.py` → `default_segmenter()`:
  - file presente ma non leggibile → errore chiaro nel log e GrabCut;
  - U²-Net che fallisce durante la scansione (`_with_fallback`) → GrabCut per quella e le prossime scansioni, invece
    di far fallire tutto. GrabCut vuole uno sfondo semplice, ma la scansione arriva in fondo.
- Messaggi WebSocket fino a 8 MB (`--ws-max-size 8388608` nel `Dockerfile`, `ws_max_size` in `rest_new.py`):
  30 fotogrammi JPEG stanno di solito intorno ai 2 MB, ma con scene molto dettagliate potevano superare i 4 MB e la
  connessione cadeva senza nessun messaggio.

Test: `tests/test_body.py::test_segmentazione_ripiega_su_grabcut_se_u2net_non_si_apre`.

Verifica sul server dopo il deploy:
```
docker compose exec alfred ls -l /opt/models          # deve essere -rw-r--r--
docker compose logs --since 1h alfred | grep -iE "segmentazione|U²-Net|scansione"
```

## Ologramma (app Android)

### 1. File troncato in cache — `ModelFiles.fetch` (`ui/components/Model3D.kt`)
Il modello si scaricava direttamente nel file di cache. Se la rete cadeva a metà restava un `.glb` troncato, e
siccome "esiste e non è vuoto" veniva riaperto rotto a ogni apertura, per sempre (fino a una nuova versione).
Ora si scarica in `nome.part`, si controlla la lunghezza (`Content-Length`) e si rinomina solo a download completo.
Errori HTTP ed eccezioni finiscono nel Logcat con il tag `AlfredHolo`.

### 2. Rotellina infinita — `ModelViewer` e avatar del corpo (`ui/body/BodyScanScreen.kt`)
Se il download falliva (server irraggiungibile, 401, 404) il visore restava sulla rotellina senza dire niente.
Ora compare «Non riesco a scaricare il modello 3D dal server» con **Riprova**; per l'avatar del corpo anche
«Questa scansione non ha un avatar 3D» quando non c'è.

### 3. Ripiego che restava per sempre — `Model3DView` / `HoloSupport`
Se una volta il motore 3D non partiva in tempo, l'app passava all'ologramma semplice e ci restava per tutte le
aperture fino alla chiusura dell'app. Ora il ripiego vale solo per quell'apertura, c'è un pulsante **Riprova 3D**
e il tempo concesso passa da 12 a 20 secondi (la prima compilazione degli shader sui telefoni lenti).

### 4. «Guarda l'ologramma» che non compariva dalla chat — `ChatScreen.kt`
Il pulsante compariva solo se l'elenco dei progetti era già stato aggiornato dopo la costruzione. Ora compare
sempre a costruzione finita: se l'elenco non è ancora arrivato lo richiede e apre l'ologramma appena c'è.

## Se l'ologramma non si vede ancora
Con il telefono collegato al PC: `adb logcat -s AlfredHolo`. Le righe dicono se il download non riesce (e con che
codice HTTP), se il file era incompleto o quale errore JavaScript ferma il motore 3D.

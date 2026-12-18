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

## Correzione: ologramma vuoto, piramide nera e vista tecnica tagliata (dicembre 2026)

### Cosa si vedeva

- **Ologramma 3D:** l'HUD in HTML (titolo, masse) c'era, ma il modello e gli anelli 3D no, in tutte le modalità.
- **Piramide:** tutta nera.
- **Vista tecnica:** disegno tagliato in alto, senza la base e la scritta in fondo.

### La causa

`viewerWebView` chiamava `loadUrl` appena creata la `WebView`, dentro la `factory` di `AndroidView`, prima che
Android le desse una misura. La pagina partiva a 0×0 o su una striscia. Su quel telefono l'evento `resize` non
correggeva tutto:
- la tela WebGL e l'inquadratura restavano sulla prima misura, quindi il modello finiva fuori campo o in una
  striscia nascosta sotto il titolo;
- `holo2d.html` centrava il disegno in pochi pixel in cima.

La causa è stata riprodotta in un browser senza schermo con un modello di 38×62×9 mm: con la misura giusta fin
dall'inizio tutto funziona; con la misura che arriva dopo l'inquadratura resta sbagliata.

### La correzione

**Android, `Model3D.kt`:**
- `viewerWebView` carica la pagina solo al primo layout con una misura vera (`addOnLayoutChangeListener`);
- a ogni cambio di misura, e a fine caricamento, `pushViewSize` passa alla pagina la misura in pixel CSS
  (`window.__alfredSize(w, h)`);
- `domStorageEnabled`, per la taratura della piramide.

**`PyramidDialog`:**
- schermo intero vero: `decorFitsSystemWindows = false`, barre di sistema nascoste (riappaiono con uno
  scorrimento), anche sotto la fotocamera nel bordo (`LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES`). Così il centro
  delle quattro viste coincide con il centro fisico dello schermo;
- luminosità al massimo finché è aperta;
- una riga di aiuto in basso.

**`holo3d.html`:**
- `viewSize()`: la misura passata dall'app, altrimenti quella della finestra;
- `syncSize()`, a ogni fotogramma: se la tela non ha la misura giusta la ridimensiona, aggiorna le proporzioni e
  **reinquadra** il modello. Senza misura non disegna;
- `frame()` non inquadra mai con proporzioni non valide;
- al caricamento scrive nel Logcat (tag `AlfredHolo`) la misura della pagina, del modello e la posizione della
  telecamera;
- **unità:** millimetri o metri si decidono dalla dimensione più grande (`inMm()`), non dall'altezza. Un bracciale
  alto 9 mm mostrava «H 900 CM», ora «H 9.0 mm»;
- **taratura della piramide:** un dito sposta il centro, due dita ingrandiscono (da 0,5 a 1,8 volte), doppio tocco
  azzera. Si ricorda sul telefono (`localStorage`, chiave `alfred.pyramid`), perché dipende dalla piramide e dallo
  schermo, non dal modello. Il tocco lungo esce, come prima.

**`holo2d.html`:** `window.__alfredSize` dà al corpo della pagina la misura vera. Pannello, angoli e base la
seguono anche se l'evento `resize` non arriva.

### Verifica

Prove in Chrome senza schermo con un GLB di prova in millimetri: misura giusta, misura che arriva dopo, misura
passata dall'app, piramide, taratura salvata e riletta, vista tecnica. Nel progetto Android non ci sono test
automatici: la compilazione la verifica la CI. Se sul telefono servisse ancora, il Logcat mostra
`[holo] caricato: pagina …` e `[holo] nuova misura …`.

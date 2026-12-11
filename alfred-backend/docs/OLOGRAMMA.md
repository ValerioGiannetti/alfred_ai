# Il mio corpo in 3D e gli ologrammi

## 1. Scansione del corpo (Personal Trainer)

App → Programmi → Allenamento → icona della figura (oppure Peso e BMI → «Scansione del corpo»).

| Cosa si inserisce | Perché |
|---|---|
| Foto di fronte e di lato (facoltative) | il modello di visione stima sviluppo muscolare per zona, postura, priorità; la sua stima del grasso serve solo da controllo |
| Sesso, età, altezza, peso | fabbisogno (Mifflin-St Jeor) e FFMI |
| Vita, collo (+ fianchi per le donne) col metro | grasso % con la formula della Marina USA (la più affidabile senza strumenti) |
| Grasso % della bilancia impedenziometrica (facoltativo) | si media con la formula (60/40) |
| Anni di allenamento, attività, obiettivo | quanto muscolo è realistico al mese, calorie, ritmo |

Il server risponde con: grasso %, massa grassa e magra, BMI, fabbisogno; per l'obiettivo grasso finale, kg di grasso da
perdere, peso obiettivo, calorie, proteine, ritmo settimanale e settimane stimate (oppure muscolo al mese per la massa);
il confronto con la scansione precedente; due avatar 3D (oggi e obiettivo) e una tavola PNG.

**Limiti di sicurezza (non aggirabili dal modello):** minorenni e sottopeso → solo mantenimento; deficit massimo
~0,75 % del peso a settimana; calorie mai sotto 1500 (uomo) / 1200 (donna); se la foto contraddice le misure compare un
avviso. Sono stime da allenatore, non una diagnosi.

**Privacy:** le foto si ridimensionano e perdono i metadati EXIF (posizione GPS, telefono), restano solo nel database
del tuo server (`body_scan_files`), si scaricano solo con il tuo token (`GET /files/body/{id}/{file}`, un altro utente
riceve 404), si cancellano dall'app una per una o tutte. Al modello va solo la foto, mai nome o altri dati.
Il Personal Trainer e il Nutrizionista leggono i numeri con il tool `body_scans` (senza foto).

### Scansione 3D di te (l'ologramma sei tu)

Nella nuova scansione, riquadro «Scansione 3D di te» → **Avvia la ripresa**. Telefono fermo all'altezza della vita
a 2–3 m, inquadrato intero, sfondo semplice, abiti aderenti, braccia leggermente aperte. La voce conta 10 secondi,
poi dice di girare: un giro completo, lento, in ~20 s (30 fotogrammi). La ripresa sostituisce le due foto (il primo
fotogramma e uno di lato vanno al modello di visione).

Sul server (`alfred_agents/body/capture.py`, solo CPU):

1. sagoma della persona in ogni fotogramma con U²-Net «human seg» (scaricato nell'immagine Docker, ~2 s a
   fotogramma) — senza il modello, GrabCut;
2. chiusura del giro (il fotogramma più simile al primo, con stima tra due fotogrammi) e verso di rotazione;
3. *visual hull* su una griglia di voxel da 1,2 cm, marching cubes, lisciatura;
4. colore di ogni punto dal fotogramma che lo vede più di fronte;
5. l'obiettivo: lo stesso corpo con i rapporti di circonferenza del piano, fascia per fascia.

File: `avatar_reale.glb`, `avatar_reale_obiettivo.glb`. Tempo: 30–90 s. Limiti onesti: le concavità si perdono
(per questo la posa ad A), il viso è riconoscibile ma non nitido, le circonferenze della sagoma sovrastimano di
qualche cm (valgono le misure col metro). Per la qualità alta c'è il **worker GPU** (`gpu_worker/README.md`):
se `BODY_GPU_URL` è impostato e risponde, la ricostruzione va lì, altrimenti resta sulla CPU.

## 2. Ologramma nell'app

Nel visore di ogni modello dell'Officina e nella scansione del corpo:

- **icona cubo** → ologramma con **HUD stile Jarvis** (`holo3d.html`, three.js incluso nell'app): il modello
  compare dal basso con un bordo incandescente, bordi luminosi, righe e banda di scansione, anelli tratteggiati che
  ruotano alla base, anello che sale e scende, particelle, piccoli glitch; pannelli con i dati che si scrivono da soli
  (per il corpo: oggi a sinistra, obiettivo a destra; per i progetti: materiale, ingombro, massa, pezzi);
- **Oggi / Obiettivo** (solo corpo) → passa da un avatar all'altro senza ricaricare;
- **icona triangolo** → modalità piramide (sotto).

### Ologrammi dei progetti dell'Officina

- **In diretta in chat:** quando l'Officina costruisce un modello compare la card «Costruzione in corso» (cubo a
  fil di ferro che si compone strato per strato); a modello pronto, «Guarda l'ologramma» apre il visore già in
  modalità Costruzione. Se lo script fallisce la card lo dice e l'Officina corregge (evento `cad.progress`:
  `building` → `done`/`failed`).
- **Costruzione:** i pezzi arrivano uno alla volta nell'ordine di montaggio (dal basso), ognuno "stampato" strato
  per strato con una testina luminosa; in basso «Fase 2/5 · coperchio · 63 %», poi «Costruzione completata».
- **Esploso:** i pezzi si separano in verticale nell'ordine di montaggio.
- **Tocco su un pezzo:** si illumina e in basso compaiono nome, misure, massa e orientamento di stampa.
- **Evoluzione (v2 → v3):** a ogni nuova versione il server tiene il modello precedente
  (`versione_precedente.glb`); il chip «v2 → v3» passa dall'uno all'altro con dissolvenza e glitch.

## 3. Ologramma «fisico» in casa: la piramide (Pepper's ghost)

Lo schermo mostra quattro viste del modello su fondo nero; una piramide tronca trasparente appoggiata a punta in giù le
riflette e il modello sembra galleggiare dentro. Costa pochi euro.

**Materiale:** foglio di PET/acetato trasparente da 0,5 mm (cartoleria), oppure le custodie dei CD. Nastro trasparente.

**Le quattro facce** sono trapezi uguali (misure per un telefono; per un tablet raddoppiale):

| | Telefono | Tablet 10" |
|---|---|---|
| base minore (in basso, sullo schermo) | 1 cm | 2 cm |
| base maggiore (in alto) | 6 cm | 12 cm |
| altezza del trapezio | 3,5 cm | 7 cm |

Con queste misure le facce stanno a circa 45° dallo schermo. Taglia i quattro trapezi, uniscili lungo i lati obliqui
con il nastro, appoggia la piramide con la **base piccola al centro dello schermo**.

**Uso:** luminosità al massimo, stanza buia, guarda la piramide di lato all'altezza dello schermo. Se le immagini non
cadono al centro delle facce, cambia la distanza dal centro con `&gap=` (default 0,12 = 12 % del lato corto) o la
velocità con `&speed=` (gradi al secondo) nella pagina `pyramid.html`. Tocco lungo per uscire.

## 4. Altre strade (più avanti)

| Dispositivo | Come si collega ad Alfred |
|---|---|
| Ventola olografica LED (40–100 cm, 100–400 €) | vuole un video MP4 su fondo nero: si può registrare lo schermo del visore in modalità ologramma; un'esportazione video automatica dal server è un passo possibile |
| Looking Glass (schermo light field) | apre i GLB direttamente: basta condividere `modello.glb` o `avatar_oggi.glb` |
| Visore AR/VR (Quest, Vision Pro) | il GLB si apre con i visualizzatori 3D di sistema o in WebXR |

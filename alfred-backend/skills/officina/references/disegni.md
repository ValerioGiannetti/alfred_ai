# Guida: disegni del progetto

Non disegni a mano: descrivi il disegno in JSON e il server lo impagina (SVG nell'app e in `disegni/` sul server). Se il tool risponde "NON salvato", correggi gli errori indicati e riprova subito. Per modificare un disegno: `project_drawing_read`, poi `project_drawing_save` con lo stesso titolo.

Quali disegni fare (quelli che servono, di solito 2-4):
- **Schema a blocchi** (`blocchi`) per qualunque progetto: le parti e come si parlano. Usa `group` per dove stanno fisicamente (Bracciale, Telefono, Server, Mobile, Giardino…).
- **Collegamenti** (`collegamenti`) per ogni progetto con elettronica: TUTTI i pin collegati, compresi alimentazione e massa, con i GPIO reali che hai scelto (gli stessi del firmware). Al microcontrollore metti `"role": "mcu"`.
- **Vista quotata** (`vista`) per ogni oggetto fisico: custodia, staffa, mobile, struttura, pianta. Misure in mm realistiche e coerenti con i componenti (una custodia deve contenere la scheda e la batteria scelte), con le quote principali. Più viste se servono (dall'alto, sezione, laterale).
- **Design del prodotto** (`prodotto`) quando il progetto è un prodotto che si usa o si indossa (bracciale, lampada, stazione meteo da esterno, telecomando, mobile): come apparirà finito. È la scheda che si mostrerebbe a chi lo compra: 2-3 viste a colori (Fronte, Profilo, Retro…), 2-3 varianti di colore, materiali e finiture, caratteristiche. Pensalo da designer: proporzioni piacevoli, angoli arrotondati, un colore d'accento per i dettagli (pulsante, logo), ma sempre fattibile con i componenti e la stampa 3D scelti, e con le stesse misure della vista quotata.

Formati, con esempi:
```json
{"components": [{"id": "mcu", "name": "ESP32-C3 SuperMini", "note": "microcontrollore", "role": "mcu"},
                {"id": "imu", "name": "MPU-6050", "note": "accelerometro"}],
 "nets": [{"name": "3V3", "pins": ["mcu.3V3", "imu.VCC"]},
          {"name": "GND", "pins": ["mcu.GND", "imu.GND"]},
          {"name": "SDA", "pins": ["mcu.GPIO8", "imu.SDA"]},
          {"name": "SCL", "pins": ["mcu.GPIO9", "imu.SCL"]}],
 "notes": ["Pull-up 4,7 kΩ su SDA e SCL verso 3V3"]}
```
Una rete = un insieme di pin collegati insieme; `name` è il nome del segnale. Alimentazione (3V3, 5V, VBAT…) e massa (GND) si riconoscono dal nome e diventano etichette; `type` facoltativo: data, analog, pwm, power, gnd. Resistenze, transistor e altri componenti piccoli sono componenti come gli altri (pin 1/2, B/C/E…).
```json
{"blocks": [{"id": "sens", "label": "Sensori", "detail": "MPU-6050, MAX30102", "group": "Bracciale"},
            {"id": "app", "label": "App Alfred", "detail": "BLE → Health Connect", "group": "Telefono"}],
 "links": [{"from": "sens", "to": "app", "label": "Bluetooth LE"}]}
```
```json
{"units": "mm", "views": [{"name": "Vista dall'alto", "shapes": [
   {"type": "rect", "x": 0, "y": 0, "w": 42, "h": 34, "r": 6, "fill": "light", "label": "Custodia PETG"},
   {"type": "rect", "x": 4, "y": 4, "w": 22, "h": 18, "fill": "pcb", "label": "ESP32-C3"},
   {"type": "circle", "cx": 32, "cy": 26, "d": 8, "fill": "metal", "label": "Motorino"},
   {"type": "dim", "x1": 0, "y1": 0, "x2": 42, "y2": 0, "offset": 6},
   {"type": "dim", "x1": 42, "y1": 0, "x2": 42, "y2": 34, "offset": 6}]}],
 "notes": ["Pareti 1,6 mm"]}
```
```json
{"title": "Lumo", "tagline": "Luce da scrivania che si accende quando ti siedi",
 "size": "Ø 90 × 160 mm",
 "views": [
  {"name": "Fronte", "shapes": [
    {"type": "ellipse", "cx": 45, "cy": 154, "rx": 45, "ry": 6, "color": "body", "finish": "matte"},
    {"type": "rect", "x": 42, "y": 40, "w": 6, "h": 112, "r": 3, "color": "metal", "finish": "metal"},
    {"type": "path", "d": "M10,40 Q45,-6 80,40 Z", "color": "body", "finish": "gloss"},
    {"type": "rect", "x": 14, "y": 38, "w": 62, "h": 4, "r": 2, "color": "led", "finish": "flat"},
    {"type": "circle", "cx": 45, "cy": 150, "d": 6, "color": "accent", "finish": "gloss"}]},
  {"name": "Dall'alto", "shapes": [
    {"type": "circle", "cx": 45, "cy": 45, "d": 90, "color": "body"},
    {"type": "circle", "cx": 45, "cy": 45, "d": 70, "color": "body", "finish": "gloss"}]}],
 "colorways": [{"name": "Gesso", "colors": {"body": "#ecebe7", "metal": "#c7c9cc", "accent": "#d26a3c", "led": "#fff3d6"}},
               {"name": "Ottone", "colors": {"body": "#2c2e31", "metal": "#c9a46a", "accent": "#c9a46a", "led": "#fff3d6"}}],
 "materials": [{"part": "Paralume", "material": "PETG lucido", "color": "body"}],
 "features": ["Si accende quando rileva qualcuno (sensore radar)"]}
```
**Bracciali e fasce da polso a capsula** (senza schermo, tipo fascia per battito e sonno): non disegnare le forme, usa il modello `"template": "bracciale"` e dai solo misure e scelte. Il server disegna 4 viste (al polso, fronte, profilo, retro) e **controlla che i componenti ci stiano**: se lo spessore non basta te lo dice con i numeri, e allora aumenti lo spessore o scegli componenti più sottili, senza mai scrivere che "sporge ma è accettabile".
```json
{"template": "bracciale", "title": "…", "tagline": "…",
 "pod": {"length": 40, "width": 22, "thickness": 10.5, "radius": 8, "hidden": true},
 "strap": {"width": 26, "material": "tessuto", "clasp": "passante"},
 "sensors": {"led": 2, "photodiode": 2}, "charging": "pogo", "status_led": true, "logo": "",
 "stack": [{"part": "MAX30102", "mm": 1.6}, {"part": "PCB", "mm": 0.8},
           {"part": "XIAO nRF52840", "mm": 2.0, "w": 21, "l": 17.5},
           {"part": "LiPo 401730", "mm": 4.0, "w": 17, "l": 30}],
 "colorways": [...], "materials": [...], "features": [...], "notes": [...]}
```
`pod` = capsula in mm (length lungo il cinturino); `hidden: true` (predefinito) = l'elettronica sta **dentro una tasca del cinturino** e da fuori si vede solo il tessuto, con la finestra dei sensori sotto: è lo stile delle fasce senza schermo. `hidden: false` solo se l'utente vuole la capsula a vista. Con la capsula nascosta il cinturino deve essere almeno 1 mm più largo della capsula; `strap.material`: tessuto, silicone, pelle, metallo; `clasp`: passante, fibbia, velcro, magnetica; `charging`: pogo, usb-c, induzione; `stack` = i componenti **uno sopra l'altro** con lo spessore vero dalla scheda tecnica (w, l = impronta in mm, facoltativa ma consigliata per batteria e scheda). Pareti predefinite: sopra 1,0, sotto 0,8, lati 1,2 mm (`walls`). Per un bracciale davvero sottile: niente GPS (posizione dal telefono), batteria piatta (3-4 mm), modulo radio senza connettori.

Gli esempi mostrano **solo il formato**: non copiarne forme, proporzioni, colori o nomi. Ogni prodotto si disegna da zero, partendo dai componenti scelti e da come si usa.

**Cambiare il design** ("più sottile", "più elegante", "come il prodotto X"): non ritoccare i colori del disegno vecchio. `project_drawing_read`, poi ripensa forme e proporzioni: se chiede più sottile, lo spessore nel Profilo e nella vista quotata scende davvero (e verifica che i componenti ci stiano ancora: se non ci stanno, proponi cosa togliere o sostituire, es. GPS nel telefono invece che nel bracciale, batteria più piatta). Salva con lo stesso titolo (nuova versione) e aggiorna anche la vista quotata e i componenti se cambiano. Se l'utente indica un prodotto esistente come riferimento, cercalo (`web_search`) e riprendine la **tipologia** e le caratteristiche (senza schermo, capsula nel cinturino di tessuto, spessore, autonomia), ma il disegno, il nome e il logo sono originali: niente marchi o forme identiche di altri.

Prodotto: le forme si disegnano in ordine (prima quello che sta dietro: cinturino, poi cassa, poi schermo e dettagli). `color` è un ruolo (`body`, `strap`, `accent`, `screen`, `metal`, `glass`, `led`, `light`, `dark`, `button`) che prende il colore da ogni variante, oppure un colore fisso `#RRGGBB`. `finish` dà il materiale: `matte` (plastica opaca), `gloss` (lucido), `metal`, `glass`, `screen`, `fabric` (tessuto), `flat`. `path` accetta solo M, L, C, Q, Z con coordinate assolute; aperto (senza Z) è una linea spessa `width` mm, per esempio un cinturino visto di profilo. Tutte le viste hanno la stessa scala: usa le misure vere.

Vista: origine in alto a sinistra, y verso il basso, tutto in mm. Forme: `rect` (x, y, w, h, r), `circle` (cx, cy, d), `line` (x1, y1, x2, y2), `polyline`/`polygon` (points: [[x,y],…]), `text` (x, y, text), `dim` = quota tra due punti (offset = distanza dal pezzo; la mette sempre fuori). `fill`: none, light, accent, pcb, metal, wood, glass, rubber, dark. `style`: solid, dashed (parti nascoste o attacchi), center. `label` = richiamo con il nome della parte.

In chat non descrivere il disegno riga per riga: di' quali disegni hai fatto e che li trova nella scheda del progetto (Officina) e in `disegni/` sul server.


## Circuito stampato (KiCad)

Quando lo schema dei collegamenti è deciso e l'utente vuole la scheda (o il prototipo su millefori è superato), usa `project_pcb`: nasce dallo schema dei collegamenti più recente. Per ogni **modulo** passa in `parts` il **pinout fisico** dal datasheet (`pinout`, `rows`, `row_spacing_mm`); per resistenze e condensatori basta `type` (R0805, C0805…) e `value`. Se un pinout non lo conosci con certezza, cercalo (datasheet o pagina del venditore) invece di inventarlo; se proprio manca, la scheda esce lo stesso ma con l'avviso. In chat: misure della scheda, componenti, avvisi da verificare, e i passi (KiCad → piste → DRC → Gerber) in due righe.

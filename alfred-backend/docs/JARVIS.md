# Alfred come Jarvis

Obiettivo: un Alfred che **inventa, progetta e costruisce** con l'utente, oltre a organizzargli la vita. Le scelte
fatte (8 dicembre 2026): prima il **laboratorio 3D**; voce su un **altoparlante in casa**; azioni su **Home
Assistant** e **stampante 3D**, sempre con conferma; carattere **stile Jarvis**.

| Fase | Cosa | Stato |
|---|---|---|
| 1 | Laboratorio 3D: modelli CAD veri, controlli, visore 3D nell'app | **fatto** |
| 1 | Carattere Jarvis per tutta la squadra (`skills/_carattere.md`) | **fatto** |
| 1b | Laboratorio di scoperta: missioni evolutive LLM + verificatore (stile AlphaEvolve) | **fatto** |
| 1c | Ingegneri elettrico, informatico e biochimico (oltre al meccanico) | **fatto** |
| 1e | Autonomia: autorizzazioni permanenti con registro e Annulla, regole «quando… allora…», revisione notturna degli errori — vedi `docs/AUTONOMIA.md` | **fatto** |
| 1d | Il mio corpo in 3D (scansione del Personal Trainer) e ologrammi (visore e piramide) — vedi `docs/OLOGRAMMA.md` | **fatto** |
| 2 | Stampante 3D: dallo STL alla stampa, con avanzamento e avvisi | da fare |
| 3 | Home Assistant: luci, prese, sensori, scene; avvisi dagli eventi | da fare |
| 4 | Altoparlante di casa: parola di attivazione, voce naturale, interrompibile | da fare |
| 5 | Missioni lunghe e organizzatore proattivo | da fare |

---

## 1. Laboratorio 3D

L'Officina scrive uno **script parametrico build123d** (Python su OpenCascade, lo stesso motore di FreeCAD) e il
server lo esegue. Per ogni modello escono:

| File (`progetti/<utente>/<id>-<progetto>/cad/<nome>/`) | A cosa serve |
|---|---|
| `tavola.png` | isometrica + fronte, lato, sopra, sotto, ingombro e massa per pezzo |
| `<pezzo>.stl` | uno per pezzo, per lo slicer (Bambu Studio, PrusaSlicer, Cura, OrcaSlicer) |
| `assieme.step` | tutto l'assieme, per FreeCAD, Fusion, Onshape, SolidWorks |
| `modello.glb` | il visore 3D dell'app (ruota, ingrandisci) |
| `modello.py` | lo script: si modifica cambiando i parametri in cima |

**Controlli automatici** a ogni versione: geometria valida, pezzi in un solo solido, **interferenze** tra i pezzi
montati, massa dal materiale, **stampabilità FDM** (orientamento migliore tra le sei facce, percentuale di sbalzi
oltre 45°, se entra in un piano 256 × 256 × 256 mm). L'Officina legge il resoconto e corregge prima di dire che è
pronto; per pezzi che portano carico usa anche gli strumenti dell'ingegnere (`beam_calc`, `mech_formula`, `calc`).

**Nell'app** (Android): scheda del progetto → *Modelli 3D* → tocca per il visore 3D; dal menu *Condividi* mandi
STL e STEP allo slicer o al PC. **Sul PC** (client desktop): *Apri in 3D* usa il visore di Windows, *Salva* scarica
STL, STEP o lo script.

**Esempi di richieste**
- "Fammi il guscio stampabile per la capsula del bracciale, con i componenti del progetto."
- "Fai la staffa per il motore NEMA 17, fori M3, e verifica che regga 2 kg a sbalzo."
- "Abbassa il guscio di un millimetro e allarga la finestra del sensore."

**Sicurezza**: lo script viene da un modello, quindi gira isolato (niente import, niente file, niente rete,
processo separato con limiti di tempo, CPU e memoria; un modello alla volta). I file si scaricano solo con il
token dell'utente e solo per i suoi progetti (`GET /files/cad/{id}/{file}`).

**Server**: l'immagine Docker ora include OpenCascade (circa 400 MB in più). Un modello medio si costruisce in
2-10 secondi e usa fino a qualche centinaio di MB di RAM mentre lavora.

---

## 1b. Laboratorio di scoperta

Lo schema delle scoperte fatte dall'AI negli ultimi anni (AlphaEvolve e simili): un **generatore** (il modello)
propone soluzioni sotto forma di programmi, un **verificatore indipendente** (codice di Alfred) le giudica, una
**ricerca evolutiva** tiene le migliori e le fa evolvere per centinaia di tentativi.

| Pezzo | Dove |
|---|---|
| Sandbox dei candidati (solo math/numpy & co., niente file, rete, processi; limiti di CPU e memoria; file a dimensione zero) | `alfred_agents/discovery/sandbox.py` |
| Ciclo evolutivo: isole, selezione (torneo, caso, migliore), 5 strategie di mutazione, ispirazioni, errori recenti, migrazione, arresto per obiettivo/tempo/stagnazione | `alfred_agents/discovery/engine.py` |
| Missioni in background, rapporto, grafico dei progressi, file, notifica | `alfred_agents/discovery/runner.py` |
| Problemi con verificatore | `alfred_agents/discovery/problems/` |

**Problemi disponibili**
- `staffa` (meccanica): forma 2D di una staffa a sbalzo di minima massa; elementi finiti piani (Q4) per tensione
  e freccia, spessori minimi stampabili, collegamento carico-incastro. Riferimento calcolato a ogni missione:
  **ottimizzazione topologica classica SIMP** (con i valori predefiniti: 45% di materiale). Il risultato esce
  anche come STL stampabile.
- `filtro` (elettrica): passa-basso LC tra 50 Ω con valori E24 e il minor numero di componenti (Chebyshev,
  ellittici con trappole); riferimento: 5 componenti.
- `rete` (informatica): rete di ordinamento con il minimo di comparatori, verificata su tutti i 2^n ingressi;
  riferimento: gli ottimi noti (n = 10 → 29).
- `cerchi` (taratura): 26 cerchi nel quadrato, massima somma dei raggi (record di AlphaEvolve ≈ 2,635).

**Come si usa**: all'Officina, "trova la staffa più leggera che regge 400 N a 100 mm" o "avvia una missione sul
filtro stanotte". I file finiscono in `progetti/<utente>/scoperte/<id>-<problema>/` (rapporto, programma
migliore, grafico, immagini, STL) e, se indichi il progetto, anche come nota nel progetto.

**Costi e modello**: ogni tentativo è una chiamata al modello (qualche migliaio di token): 200 tentativi ≈ 1-2
milioni di token. `DISCOVERY_MODEL` sceglie il modello Groq (consigliato `openai/gpt-oss-120b`),
`DISCOVERY_LOCAL_ADAPTER` usa un adattatore sul vLLM di casa (gratis, più lento). Il generatore migliora con il
modello: con un modello addestrato con il rinforzo, le soluzioni verificate diventano a loro volta dati di
addestramento.

**Onestà sui risultati**: i verificatori sono severi ma restano modelli (2D, materiale ideale, componenti ideali):
un risultato migliore del riferimento è un'ottima base, da confermare con una verifica indipendente prima di
costruirlo.

---

## 2. Prossime fasi (bozza)

**Stampante 3D.** Collegamento a OctoPrint o Moonraker/Klipper (API locali, chiave nel `.env`), o Bambu Lab in
LAN. Alfred affetta lo STL con PrusaSlicer/OrcaSlicer da riga di comando con un profilo salvato, carica il G-code,
**chiede conferma** e avvia; segue l'avanzamento e avvisa a fine stampa o se qualcosa va storto. Serve sapere: modello
della stampante e come è collegata.

**Home Assistant.** Un token di lunga durata e l'indirizzo di Home Assistant (raggiungibile dal server via
Tailscale). Lettura di sensori e stati; azioni (luci, prese, clima, scene) **con conferma**, tranne quelle che
l'utente segna come sicure. Gli eventi (porta aperta di notte, consumo anomalo, stampa finita) diventano avvisi.

**Altoparlante di casa.** Un ESP32-S3 con microfono e altoparlante (tipo ESP32-S3-BOX) o un Raspberry Pi: parola di
attivazione in locale ("Alfred"), audio al server, trascrizione, risposta, voce sintetica naturale; la risposta si
interrompe parlandoci sopra. Il carattere Jarvis a voce è già nelle regole: una o due frasi.

**Missioni e organizzatore.** "Stanotte progetta tre varianti e confrontale": un piano a passi che gira in background
per ore, con rapporto al mattino. Obiettivi → progetti → attività pianificate nel calendario, revisione settimanale.

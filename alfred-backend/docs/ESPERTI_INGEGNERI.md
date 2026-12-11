# Esperti ingegneri di Alfred: meccanico, elettrico, informatico, biochimico

> Come si costruisce un esperto vero: conoscenza da fonti aggiornate ogni settimana, metodo, ragionamento
> verificato e strumenti di calcolo. La guida usa la meccanica come esempio; le altre tre discipline funzionano
> allo stesso modo (sezione 10, con i loro strumenti e comandi). Il percorso hardware (GPU in casa, vLLM, Tailscale) è in
> [`PIANO_MODELLI_IN_CASA.md`](PIANO_MODELLI_IN_CASA.md); il fine-tuning di base in [`GUIDA_MODELLI.md`](GUIDA_MODELLI.md).

## Indice

1. [Il quadro](#1-il-quadro)
2. [Cosa c'è nel codice](#2-cosa-cè-nel-codice)
3. [Accenderlo sul server](#3-accenderlo-sul-server)
4. [Come lavora l'esperto in Alfred](#4-come-lavora-lesperto-in-alfred)
5. [Il corpus e l'aggiornamento continuo](#5-il-corpus-e-laggiornamento-continuo)
6. [Addestrare il modello ingegnere](#6-addestrare-il-modello-ingegnere)
7. [Il ciclo: settimana per settimana, trimestre per trimestre](#7-il-ciclo-settimana-per-settimana-trimestre-per-trimestre)
8. [Tempi e costi](#8-tempi-e-costi)
9. [Limiti, detti onestamente](#9-limiti-detti-onestamente)
10. [Le quattro discipline e come aggiungerne altre](#10-le-quattro-discipline-e-come-aggiungerne-altre)
11. [Problemi comuni](#11-problemi-comuni)

---

## 1. Il quadro

Un esperto è fatto di quattro strati; ognuno ha la sua tecnica.

| Strato | Cosa dà | Come | Quando si aggiorna |
|---|---|---|---|
| **Strumenti** | numeri giusti | `beam_calc`, `mech_formula`, `calc` (unità + sympy)… | quando aggiungi formule |
| **Biblioteca** | conoscenza citabile, sempre aggiornata | ricerca ibrida su Qdrant dei testi del corpus | **ogni settimana**, da sola |
| **Conoscenza nel modello** | lessico, intuizione, metodi | pre-addestramento continuato (CPT) a pesi pieni | ogni 2-3 mesi, quando c'è abbastanza testo nuovo |
| **Metodo e ragionamento** | impostare e risolvere i problemi | SFT su esempi svolti + rinforzo con risposte verificate (GRPO) | a ogni nuovo modello base |

```
 ogni settimana (servizio "corpus", sul VPS)            ogni 2-3 mesi (GPU a noleggio + casa)
 ┌──────────────────────────────────────┐              ┌────────────────────────────────────────┐
 │ Wikipedia · arXiv · OpenStax · tuoi  │              │ prepare_cpt → train_cpt (4 GPU 80 GB)   │
 │ PDF  →  pulizia, doppioni, licenze   │──corpus.db──▶│   = "base di famiglia" alfred-base-AAAA-MM │
 │      →  biblioteca Qdrant            │              │ make_sft → LoRA SFT  (3090 di casa)     │
 │      →  stato.json ("riaddestrare?") │              │ train_grpo → LoRA rinforzo             │
 └──────────────────────────────────────┘              │ bench_mech → SUPERATO? → produzione     │
              │ subito                                  └────────────────────────────────────────┘
              ▼
   l'esperto cerca e cita le fonti nuove (library_search) già dal giorno dopo
```

La biblioteca rende l'esperto aggiornato **subito**; il modello si riaddestra **ogni tanto**, quando il testo
nuovo accumulato vale il costo.

---

## 2. Cosa c'è nel codice

| File | Cosa fa |
|---|---|
| `alfred_agents/experts/mech.py` | formule verificate: travi isostatiche (reazioni, M, V, freccia), sezioni, torsione, Eulero, recipienti, termica, von Mises, bulloni, molle, materiali con la norma di provenienza |
| `alfred_agents/experts/compute.py` | calcolatore isolato: unità (pint) e simbolico (sympy); codice controllato (AST) ed eseguito in un processo separato con limiti di tempo, CPU e memoria |
| `alfred_agents/experts/tools.py` | gli strumenti dell'esperto: `beam_calc`, `section_properties`, `material_properties`, `mech_formula`, `calc`, `library_search`, `library_status` |
| `skills/meccanica/SKILL.md` | il carattere e il metodo dell'ingegnere: niente numeri a memoria, fonti citate, verifiche, sicurezza |
| `alfred_agents/experts/domains.py` | le discipline e le loro fonti (categorie Wikipedia, categorie arXiv, libri OpenStax) |
| `alfred_agents/experts/sources.py` | le fonti: Wikipedia (per revisione), arXiv OAI-PMH (per data, testo completo solo con licenza aperta), OpenStax (per commit), cartella `miei` |
| `alfred_agents/experts/corpus.py` | archivio SQLite: pulizia, filtri di qualità, doppioni (hash) e quasi-doppioni (SimHash), token, "già usato in addestramento" |
| `alfred_agents/experts/library.py` | la biblioteca su Qdrant (collection `expert_library`) |
| `alfred_agents/experts/update.py`, `scripts/corpus_update.py` | il lavoro settimanale e lo stato |
| `alfred_agents/experts/problems.py` | 15 famiglie di problemi generati a caso con risposta calcolata dal codice; frasi riservate al banco di prova |
| `alfred_agents/experts/verify.py` | lettura e verifica della "Risposta: numero unità" (anche con conversione di unità) |
| `training/make_sft.py` | esempi svolti, con chiamate agli strumenti vere |
| `training/prepare_cpt.py` | testo per il CPT con ripasso (testo generale e conversazioni) |
| `training/train_cpt.py`, `training/fsdp.yaml` | CPT a pesi pieni su più GPU |
| `training/train_grpo.py` | rinforzo con premio verificabile (TRL GRPO) |
| `training/bench_mech.py` | banco di prova su vLLM, con e senza strumenti, e verdetto |
| `tests/test_experts.py` | 24 test: formule contro i manuali, recinto del calcolatore, verifica, fonti con rete finta, biblioteca |

---

## 3. Accenderlo sul server

```bash
cd ~/alfred
mkdir -p corpus/meccanica/miei && sudo chown -R 10001:10001 corpus
docker compose up -d --build              # ricostruisce l'immagine (pint, sympy) e avvia il servizio "corpus"
```

**Primo riempimento** (una volta; può durare qualche ora perché arXiv chiede 3 secondi tra le richieste):
```bash
docker compose run --rm corpus python scripts/corpus_update.py --domain meccanica \
    --arxiv-since 2021-01-01 --limit arxiv=3000 --limit wikipedia=3000
```
Poi il servizio `corpus` lavora da solo una volta a settimana. Stato in qualunque momento:
```bash
docker compose run --rm corpus python scripts/corpus_update.py --status
```
o chiedendo ad Alfred: *"quanto sai di meccanica? quando ti aggiorni?"*.

**I tuoi testi**: copia PDF, Markdown, `.txt` o `.tex` in `corpus/meccanica/miei/` (manuali, dispense, norme
che possiedi). Entrano al giro successivo, solo nella tua biblioteca e nel tuo modello privato. Un file
modificato viene riletto; uno uguale no.

Variabili utili nel `.env`: `CORPUS_CONTACT` (email nello User-Agent, buona educazione verso Wikipedia e arXiv),
`CORPUS_EVERY_DAYS` (7), `RETRAIN_MIN_TOKENS` (5 milioni), `RETRAIN_MIN_DAYS` (60), `ARXIV_SINCE`.

---

## 4. Come lavora l'esperto in Alfred

Il router manda all'esperto **meccanica** le richieste di calcolo e verifica ("quanto si inflette questa
trave?", "che diametro per un albero da 5 kW?", "regge la mensola con 50 kg?"). Dopo aver aggiunto l'esperto,
riaddestra il router locale perché impari la nuova etichetta:
```bash
docker exec alfred_backend python scripts/train_router.py            # addestra, misura e salva
docker exec alfred_backend python scripts/train_router.py --report   # dopo qualche giorno: come va in shadow
```

Cosa fa l'esperto, per regola (la skill):
1. dati e incognite con le unità, ipotesi e schema statico scritti;
2. **ogni numero da uno strumento**: per una trave `beam_calc` (con sezione e materiale dà anche σ e
   sfruttamento), per il resto `mech_formula` o `calc`;
3. **ogni nozione non da manuale di base con la fonte**: `library_search` → cita [n];
4. verifica dell'ordine di grandezza (es. freccia tra L/250 e L/500);
5. risultato con unità e margini; per strutture, sollevamento e pressione dice che è un predimensionamento e
   quali norme servono (Eurocodici, NTC 2018, PED…).

Con l'**Officina**: l'Officina tiene componenti, disegni e passi; l'ingegnere fa i calcoli. Una richiesta come
"progetta la staffa e verifica che regga" va a tutti e due.

---

## 5. Il corpus e l'aggiornamento continuo

### Fonti e licenze
| Fonte | Cosa si prende | Licenza | Come si accorge delle novità |
|---|---|---|---|
| Wikipedia it/en | voci delle categorie (e sottocategorie, 2 livelli), senza bibliografia e note | CC BY-SA | revisione (`lastrevid`): si riscarica solo una voce cambiata |
| arXiv | articoli delle categorie scelte con parole chiave della disciplina | riassunto CC0; **testo completo solo** CC BY / BY-SA / CC0 | data (`from` dell'ultimo giro) |
| OpenStax | moduli dei libri universitari (University Physics) | CC BY 4.0 | commit del repository |
| `miei` | i tuoi file | privato | data di modifica e dimensione |

Gli articoli arXiv con la licenza standard di arXiv entrano **solo con il riassunto**: il testo completo non ha
una licenza che ne permetta il riuso.

### Pulizia
- intestazioni e piè di pagina ripetuti dei PDF tolti, parole spezzate a fine riga ricomposte;
- scartati: testi corti, con troppi simboli (tabelle rotte), parole troppo lunghe (estrazione sbagliata),
  lingue diverse da italiano e inglese;
- doppioni esatti (hash del testo normalizzato) e quasi-doppioni (SimHash a 64 bit, distanza ≤ 6): la stessa
  dispensa in due PDF entra una volta sola.

### "È ora di riaddestrare?"
Ogni testo ricorda in quale addestramento è stato usato (`trained_run`). Lo stato confronta i **token nuovi**
(mai usati) con `RETRAIN_MIN_TOKENS` e i **giorni** dall'ultimo addestramento con `RETRAIN_MIN_DAYS`: servono
entrambi. Un testo aggiornato (nuova revisione di Wikipedia, tuo file modificato) torna "nuovo".

---

## 6. Addestrare il modello ingegnere

Tutto si fa con il repository clonato sulla macchina di addestramento:
```bash
git clone <il tuo repo alfred-backend> && cd alfred-backend
pip install -r training/requirements.txt
```

### 6.1 Preparare i dati (sul VPS o in casa: niente GPU)
```bash
# copia del corpus (sul VPS è in ./corpus)
rsync -a valerio@alfred-vps:~/alfred/corpus/ corpus/

# esempi svolti (6.000 di addestramento, 400 di test con frasi mai viste)
python training/make_sft.py --n 6000 --out training/data/meccanica

# conversazioni vere dell'esperto votate 👍 (quando ce ne saranno) e di Alfred in generale
docker exec alfred_backend python scripts/export_sft.py --experts meccanica
docker exec alfred_backend python scripts/export_sft.py          # per il ripasso di chat

# testo del CPT: corpus + 5% testo generale + 5% conversazioni; segna i documenti come usati
python training/prepare_cpt.py --domain meccanica --corpus corpus --out training/data/meccanica/cpt \
    --replay-general 0.05 --replay-chat 0.05 \
    --chat training/data/meccanica/sft_train.jsonl sft/alfred/train.jsonl \
    --tokenizer Qwen/Qwen3.5-9B --mark-run base-2027-03
```
`--mark-run` va usato **solo** quando l'addestramento parte davvero (azzera il conteggio dei token nuovi).

### 6.2 Pre-addestramento continuato (a noleggio)
Macchina: **4 GPU da 80 GB** (H100 o A100) per il 9B a pesi pieni (servono ~150 GB tra pesi, gradienti e
ottimizzatore). Su RunPod "Secure Cloud" se nel corpus ci sono i tuoi documenti.
```bash
accelerate launch --config_file training/fsdp.yaml training/train_cpt.py \
    --model Qwen/Qwen3.5-9B --data training/data/meccanica/cpt --out out/alfred-base-2027-03
```
Alla fine stampa la perdita prima/dopo per tipo di testo:
```
dominio   perdita 2.310 → 1.954  (impara)
generale  perdita 2.580 → 2.601  (ok)
chat      perdita 1.120 → 1.138  (ok)
```
Se "generale" o "chat" salgono di più di ~0,05 → più ripasso (`--replay-general 0.1`) o learning rate più basso.

Scarica `out/alfred-base-2027-03/` (~18 GB) nel server di casa (`~/alfred-gpu/models/`) e **spegni la macchina**.

### 6.3 Metodo: SFT con LoRA (la 3090 di casa basta)
Lo script `train_lora.py` della guida, puntato al nuovo base e agli esempi della meccanica, con una sola
modifica: gli schemi dei tool nel chat template, così il modello impara a chiamarli.
```python
def render(batch):
    return {"text": [tok.apply_chat_template(m, tools=t, tokenize=False)
                     for m, t in zip(batch["messages"], batch["tools"])]}
```
```bash
python train_lora.py meccanica --base ~/alfred-gpu/models/alfred-base-2027-03 \
    --data training/data/meccanica/sft_train.jsonl --out lora/meccanica-sft
```

### 6.4 Ragionamento: rinforzo (GRPO)
```bash
# GPU da 48-80 GB a noleggio, con vLLM per generare in fretta
python training/train_grpo.py --model out/alfred-base-2027-03 --sft-adapter lora/meccanica-sft \
    --out lora/meccanica-2027-03 --steps 600 --vllm
# oppure sulla 3090, in 4 bit, più lento
python training/train_grpo.py --model ~/alfred-gpu/models/alfred-base-2027-03 --unsloth \
    --out lora/meccanica-2027-03 --steps 400
```
Ogni passo: 8 risposte per problema, premio 1 se giusta (entro 1,5%), 0,1 se almeno leggibile. Nei log la
"reward" media deve salire; se resta ferma vicino a 0, il modello non chiude con "Risposta:" → più SFT prima.

### 6.5 Banco di prova
Servi in casa il nuovo base con gli adattatori (sezione 6.6), poi dal VPS o da casa:
```bash
python training/bench_mech.py --url http://100.101.102.103:8000/v1 --key $VLLM_API_KEY \
    --models base,meccanica --n 300 --tools --out bench-2027-03.json
python training/bench_mech.py --url ... --models base,meccanica --n 300 --out bench-2027-03-puro.json
```
**Superato** se il candidato batte il riferimento di almeno 5 punti **con gli strumenti** e non perde più di 10
punti in nessuna famiglia. Il riferimento giusto è il modello **base con gli stessi strumenti**: un esperto
addestrato che non batte il base con calcolatore e biblioteca non vale il costo.

### 6.6 In produzione: il modello ingegnere diventa la "base di famiglia"
Sulla 3090 entra un solo modello da 9B. Il modello dopo il CPT ha imparato la meccanica **e** (grazie al
ripasso) sa ancora fare tutto il resto: diventa la base per **tutti** gli esperti.
```yaml
command: >
  /models/alfred-base-2027-03
  --served-model-name base
  --enable-lora --max-loras 4 --max-lora-rank 32
  --lora-modules meccanica=/lora/meccanica-2027-03 cuoco=/lora/cuoco-2027-03b ...
  --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3
```
- Gli adattatori addestrati sul base precedente **vanno riaddestrati** sul nuovo (LoRA, poche ore sulla 3090:
  i dati ci sono già). Rifai il banco di prova di ognuno.
- `--max-lora-rank 32`: il rinforzo usa rango 32.
- Nel `.env` di Alfred: `EXPERT_MODELS=meccanica:meccanica,...`.

---

## 7. Il ciclo: settimana per settimana, trimestre per trimestre

**Ogni settimana (da solo)**: fonti nuove → corpus → biblioteca. L'esperto le cita già.

**Quando lo stato dice "riaddestrare: true"** (di solito ogni 2-3 mesi):
1. `prepare_cpt.py --mark-run base-AAAA-MM` (tutto il corpus, non solo il nuovo: il CPT riparte dal Qwen
   originale ogni volta, così gli errori non si accumulano);
2. `train_cpt.py` a noleggio;
3. `make_sft.py` (con un seme nuovo) + le conversazioni 👍 del periodo → SFT;
4. `train_grpo.py`;
5. `bench_mech.py`: il nuovo deve battere **anche il modello in produzione**, non solo il base;
6. riaddestra gli adattatori degli altri esperti sul nuovo base, banco di prova, poi cambio in produzione;
7. tieni il base e gli adattatori precedenti finché il nuovo non ha passato due settimane senza problemi.

---

## 8. Tempi e costi

Stime, non misure: il calcolo di un addestramento vale circa **6 × parametri × token**.

| Fase | Quantità tipica | Calcolo | Macchina | Tempo indicativo |
|---|---|---|---|---|
| CPT 9B | 30 M token | 1,6·10¹⁸ operazioni | 4× H100 80 GB | meno di 1 ora (più download e caricamento) |
| CPT 9B | 300 M token | 1,6·10¹⁹ | 4× H100 80 GB | qualche ora |
| SFT LoRA | 6.000 esempi | — | RTX 3090 | 1-3 ore |
| GRPO LoRA | 600 passi × 8 risposte | — | 1× A100/H100 80 GB (vLLM) | 4-10 ore |
| Banco di prova | 300 problemi × 2 modelli | — | RTX 3090 (vLLM) | 10-30 minuti |

Il costo vero è il noleggio delle GPU per CPT e rinforzo: qualche decina di ore-GPU a giro. Il resto gira in
casa.

Quanto testo aspettarsi: i 322 moduli di OpenStax University Physics, di cui 290 tenuti, fanno circa **1,1
milioni di token** (misurati); Wikipedia con due livelli di sottocategorie qualche milione; arXiv dal 2021 con
le parole chiave e il testo completo solo per le licenze aperte da qualche milione a qualche decina di milioni;
i tuoi manuali 100-300 mila token ciascuno.

---

## 9. Limiti, detti onestamente

- **Il corpus aperto è piccolo** per gli standard del CPT (gli studi usano miliardi di token). Con decine di
  milioni il modello migliora il lessico e la familiarità con la disciplina, non diventa un altro modello. Per
  questo la biblioteca e gli strumenti contano quanto il CPT, e i tuoi manuali valgono molto.
- **Il rinforzo con risposte esatte insegna anche "schemi di soluzione"**: per questo i problemi chiedono ogni
  volta grandezze diverse (dirette e inverse), con frasi diverse, e il banco usa frasi mai viste.
- **Un 9B resta un 9B**: per ragionamenti lunghi (telai iperstatici, fatica, dinamica dei rotori) il modello
  deve appoggiarsi a `calc` e alle fonti; se il banco mostra un tetto, il passo dopo è un base più grande
  (sezione 10 del piano hardware).
- **Sicurezza**: l'esperto fa predimensionamenti e lo dice. Strutture, sollevamento e recipienti in pressione
  richiedono la verifica e la firma di un ingegnere abilitato.

---

## 10. Le quattro discipline e come aggiungerne altre

| Disciplina (`--domain`) | Esperto | Strumenti | Problemi verificabili (SFT, GRPO, banco) | Fonti del corpus |
|---|---|---|---|---|
| `meccanica` | Ingegnere meccanico | travi, sezioni, materiali, formule, calcolatore | 15 famiglie (travi, alberi, molle, bulloni, recipienti…) | Wikipedia, arXiv (physics, cs.CE), OpenStax fisica |
| `elettrica` | Elettrotecnico | **risolutore di circuiti** (analisi nodale DC e AC, op-amp ideali), formule (LED, partitori E24, cavi e sezioni, batterie, regolatori, buck, RC, LC, trifase, MOSFET, serie E) | 9 famiglie (LED, partitori, RC, autonomia, cavi, trifase, regolatori, LC, buck) | Wikipedia, arXiv (eess), OpenStax fisica (elettromagnetismo) |
| `informatica` | Informatico | **esecuzione di Python con test** in sandbox, misura della complessità, SQL su database di prova | 10 famiglie di esercizi di codice, verificati dai test (RLE, intervalli, parentesi, numeri romani, isole, LIS, parser, LRU, anagrammi, n-esimo primo) | Wikipedia, arXiv (cs.DS, cs.SE, cs.DC, cs.DB…), OpenStax Python e data science |
| `biochimica` | Biochimico | soluzioni e diluizioni, masse molari, tamponi (pKa, Tris con la temperatura), Beer-Lambert, Michaelis-Menten e **stima di Km e Vmax dai dati**, **sequenze** (Tm, primer, traduzione, ORF, restrizione) e proteine (Biopython) | 9 famiglie (pesate, diluizioni, pH, Beer-Lambert, cinetica, masse molari, DNA nM, crescita, centrifuga) | Wikipedia, arXiv (q-bio), OpenStax biologia, chimica, microbiologia |

Per gli esercizi di codice il premio non è un numero: il codice della risposta gira nella sandbox con i test
nascosti (1 = tutti superati, 0,1 × frazione superata altrimenti).

**Comandi per disciplina** (uguali a quelli della meccanica, con `--domain`):
```bash
python training/make_sft.py --domain elettrica --n 6000            # → training/data/elettrica/
python training/train_grpo.py --domain informatica --model … --out lora/informatica-AAAA-MM
python training/bench_mech.py --domain biochimica --url … --models base,biochimica --tools
docker compose run --rm alfred python scripts/corpus_update.py --domain elettrica   # primo riempimento
```
Il corpus si aggiorna da solo per **tutte** le discipline nel giro settimanale; il CPT si fa una volta sola su
tutte insieme (un solo base di famiglia), poi un adattatore LoRA per disciplina:
`EXPERT_MODELS=meccanica:meccanica,elettrica:elettrica,informatica:informatica,biochimica:biochimica`.

**Aggiungere un'altra disciplina** (chimica, civile, aerospaziale…):
1. fonti in `alfred_agents/experts/domains.py` (categorie Wikipedia, arXiv, libri OpenStax);
2. skill in `skills/<nome>/SKILL.md` (metodo, sicurezza, strumenti);
3. strumenti deterministici in `alfred_agents/experts/tools_<nome>.py` e collegamento in `tools.py`;
4. problemi verificabili in `problems_<nome>.py` e una voce in `catalog.py`;
5. esempi per il router (`skills/alfred/SKILL.md`, `router_seed.jsonl`) e `train_router.py`.

**Sicurezza per disciplina**: elettrica (lavori sulla rete solo da elettricisti abilitati, CEI 64-8, DM 37/08);
informatica (codice sicuro, niente strumenti offensivi); biochimica (biosicurezza: niente potenziamento di
patogeni, tossine o aggiramento dei controlli).

---

## 11. Problemi comuni

| Sintomo | Causa | Cosa fare |
|---|---|---|
| `library_search` risponde "non disponibile" | Qdrant spento o memoria disattivata | `docker compose ps`; la biblioteca usa la stessa Qdrant della memoria |
| Lo stato resta "mai aggiornato" | il servizio `corpus` non gira o la cartella non è scrivibile | `docker compose logs corpus`; `sudo chown -R 10001:10001 corpus` |
| arXiv: errori 503 | arXiv rallenta le richieste | normale: lo script aspetta e riprova; per il primo riempimento lancialo di notte |
| OpenStax: 403 sul commit | limite dell'API di GitHub senza token | riprova dopo un'ora; succede solo se lanci molti giri di fila |
| Un tuo PDF entra vuoto | PDF scansionato (immagini) | serve l'OCR prima (es. `ocrmypdf file.pdf file-ocr.pdf`) |
| `train_cpt.py`: "AutoModelForCausalLM non adatto" | Qwen3.5 è multimodale | è previsto: lo script usa la classe multimodale e congela la parte visiva |
| CPT: "ATTENZIONE: dimentica" | troppo poco ripasso o learning rate alto | `--replay-general 0.1 --replay-chat 0.1`, `--lr 5e-6` |
| GRPO: reward ferma a 0 | il modello non scrive "Risposta:" | più SFT prima del rinforzo; controlla `formato_ok` nel banco |
| Il banco con strumenti è più basso di quello puro | il modello sbaglia le chiamate | più esempi "con strumenti" nello SFT (`--tools 0.8`) |

---

## 11. Gli ingegneri su RunPod Serverless, e quanto costano

Un solo endpoint vLLM serve la base (Qwen3.5-9B) e tutti gli adattatori LoRA; si spegne quando non serve.

1. RunPod → Serverless → template **vLLM**: modello base, `ENABLE_LORA=true`, gli adattatori (da un network volume
   o da Hugging Face privato), GPU da 48 GB (A6000/A40; L40S se vuoi più velocità), **FlashBoot** attivo,
   worker minimi 0, idle timeout 60–120 s (resta acceso per tutta una conversazione).
2. Nel `.env` di Alfred (il template espone un'API compatibile OpenAI):
   ```
   LOCAL_LLM_URL=https://api.runpod.ai/v2/<ID_ENDPOINT>/openai/v1
   LOCAL_LLM_KEY=<chiave API RunPod>
   LOCAL_LLM_TIMEOUT=120            # la prima domanda dopo una pausa aspetta il caricamento del modello
   EXPERT_MODELS=meccanica:meccanica,elettrica:elettrica,informatica:informatica,biochimica:biochimica
   LOCAL_LLM_GPU_HOURLY=1.22        # prezzo orario della GPU scelta, per il contatore
   LOCAL_LLM_IDLE_S=90              # lo stesso idle timeout dell'endpoint
   ```
3. Se l'endpoint sbaglia o non risponde in tempo, risponde lo stesso esperto su Groq.

**Contatore dei consumi** (`alfred_agents/usage.py`): ogni chiamata ai modelli viene registrata per giorno, utente,
agente, fornitore e modello. Groq: token × listino (`USAGE_PRICES` se cambia); endpoint nostro: secondi di GPU ×
prezzo orario, più l'attesa fatturata dopo ogni raffica di chiamate. Si vede in app (Impostazioni → Consumi AI),
con `GET /usage?days=30` o chiedendo ad Alfred «quanto sto spendendo?». La visione delle foto (cibo, corpo) usa un
client a parte e non è ancora contata.

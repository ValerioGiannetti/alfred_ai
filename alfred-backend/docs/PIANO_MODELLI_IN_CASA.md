# Alfred con modelli propri su un server di casa: tutte le fasi

> Piano di lavoro dal punto in cui siamo oggi (dicembre 2026) fino ad avere gli esperti di Alfred che girano su
> modelli tuoi, addestrati sui tuoi dati, su una GPU in casa. Il codice di ogni passaggio è spiegato in
> [`GUIDA_MODELLI.md`](GUIDA_MODELLI.md); i prezzi e le alternative hardware sono nel documento
> [Piano GPU](https://claude.ai/artifact/MHg5t2jSVtopHcfPJ7ZZSA). Qui c'è **l'ordine in cui fare le cose** e
> **come capire quando passare alla fase successiva**.

## Indice

- [Il quadro in una pagina](#il-quadro-in-una-pagina)
- [Fase 0 · Dove siamo](#fase-0--dove-siamo)
- [Fase 1 · Raccogliere i dati](#fase-1--raccogliere-i-dati)
- [Fase 2 · Prova a noleggio, prima di comprare](#fase-2--prova-a-noleggio-prima-di-comprare)
- [Fase 3 · Comprare e montare il server](#fase-3--comprare-e-montare-il-server)
- [Fase 4 · Installare il sistema](#fase-4--installare-il-sistema)
- [Fase 5 · Collegare casa e server di Alfred](#fase-5--collegare-casa-e-server-di-alfred)
- [Fase 6 · Il modello base in casa](#fase-6--il-modello-base-in-casa)
- [Fase 7 · Il primo modello tuo: il cuoco](#fase-7--il-primo-modello-tuo-il-cuoco)
- [Fase 8 · Gli altri esperti, uno alla volta](#fase-8--gli-altri-esperti-uno-alla-volta)
- [Fase 9 · Il ciclo mensile e la manutenzione](#fase-9--il-ciclo-mensile-e-la-manutenzione)
- [Fase 10 · Più avanti: specializzazioni e modelli più grandi](#fase-10--più-avanti-specializzazioni-e-modelli-più-grandi)
- [Calendario indicativo](#calendario-indicativo)
- [Costi](#costi)
- [Problemi comuni](#problemi-comuni)
- [Checklist finale](#checklist-finale)

---

## Il quadro in una pagina

```
            OGGI                                         ARRIVO
 ┌──────────────────────────┐              ┌──────────────────────────────────────────┐
 │ VPS Hetzner (senza GPU)  │              │ VPS Hetzner (senza GPU)                  │
 │  Alfred backend          │              │  Alfred backend · router locale (CPU)    │
 │  router locale (shadow)  │              │        │ Tailscale (VPN)                 │
 │  tracce + 👍/👎           │              │        ▼                                 │
 │        │                 │              │ Server di casa (RTX 3090 24 GB)          │
 │        ▼                 │              │  vLLM: Qwen3.5-9B + adattatori LoRA      │
 │  Groq (tutti gli esperti)│              │   cuoco · istruzione · officina · …      │
 └──────────────────────────┘              │        │ se casa non risponde            │
                                           │        ▼                                 │
                                           │  Groq (riserva automatica)               │
                                           └──────────────────────────────────────────┘
```

Le idee che reggono tutto il piano:

1. **Un solo modello base, tanti adattatori.** Sulla GPU c'è un solo modello (Qwen3.5-9B); ogni esperto è un
   adattatore LoRA di poche centinaia di MB che vLLM monta per richiesta. Una scheda da 24 GB basta per tutti.
2. **Il backend resta dov'è.** Il server di casa fa solo da "motore": niente porte aperte su internet, lo
   raggiunge il VPS attraverso una VPN.
3. **Groq resta la rete di sicurezza.** Se il server di casa è spento o lento, il codice torna da solo su Groq
   (`_run_with_fallback` in `brain.py`). Spegnere il server di casa non rompe mai Alfred.
4. **Un esperto passa al modello tuo solo se vince il banco di prova** (`eval_experts.py`): almeno il 50% di
   vittorie + pareggi contro le risposte di riferimento e almeno il 90% di chiamate ai tool corrette.
5. **I dati valgono più dell'hardware.** Senza 👍/👎 e correzioni non c'è niente da addestrare: la fase 1 è la più
   lunga ed è quella che decide la qualità.

---

## Fase 0 · Dove siamo

Già fatto e in produzione:

| Pezzo | Stato | Dove |
|---|---|---|
| Router locale (sceglie l'esperto in millisecondi, su CPU) | in `shadow`: registra, non decide | `router_model.py`, `ROUTER_LOCAL` |
| Tracce di ogni risposta (prompt, contesto, tool, risposta) | attive | `traces.py`, `TRACES=on` |
| 👍/👎 e "cosa non andava" dall'app | attivi | `on_feedback`, `ChatScreen` |
| Correzioni rilevate ("no, intendevo…") | attive | `mark_correction` |
| Export dei dataset anonimizzati | pronto | `scripts/export_sft.py` |
| Banco di prova con giudice | pronto | `scripts/eval_experts.py` |
| Esperti su modello locale con riserva Groq | pronto, spento | `EXPERT_MODELS`, `LOCAL_LLM_*` |

Manca solo: **dati sufficienti**, **la GPU**, **gli adattatori addestrati**.

---

## Fase 1 · Raccogliere i dati

**Durata:** 2–3 mesi (dicembre → febbraio). **Costo:** zero. **Si fa dal telefono, usando Alfred.**

### Cosa fare ogni giorno
- Usa Alfred normalmente, con tutti gli esperti, anche a voce.
- **Vota le risposte**: 👍 quando una risposta è proprio come la vorresti, 👎 con il motivo quando no. Bastano
  5–10 voti al giorno; contano soprattutto i 👎 con il motivo e le correzioni.
- Quando Alfred sbaglia, correggilo nella frase successiva ("no, intendevo…"): la correzione viene legata alla
  risposta sbagliata.

### Cosa fare ogni 2–4 settimane (10 minuti sul server)
```bash
# quante tracce per esperto, e di che qualità
docker exec alfred_backend python scripts/export_sft.py --stats

# router: riaddestramento con le decisioni registrate in shadow
docker exec alfred_backend python scripts/train_router.py --report
```
Quando `train_router.py` scrive **"Pronto per ROUTER_LOCAL=on"** e il report è buono, metti `ROUTER_LOCAL=on` nel
`.env` e riavvia: il primo modello tuo (il router) è già in produzione.

### Quando passare alla fase successiva
| Esperto | Risposte "ok"/"good" per iniziare | Ideale |
|---|---|---|
| cuoco (primo) | 300–500 | 1.000+ |
| istruzione | 500 | 1.500+ |
| officina | 300 (risposte lunghe, con tool) | 800+ |
| nutrizionista, personal trainer | 500 | 1.500+ |
| alfred (carattere, chat generale) | 1.000 | 3.000+ |

Si parte con **il cuoco**: ha molte conversazioni brevi, regole chiare e pochi rischi.

---

## Fase 2 · Prova a noleggio, prima di comprare

> Prima di questa fase, se vuoi fare pratica con dati senza niente di personale: [quattro esercizi su RunPod](ADDESTRAMENTO_RUNPOD.md).

**Durata:** un fine settimana. **Costo:** 5–15 $ su RunPod. **Perché:** prima di spendere ~1.400 € verifichi che
la catena completa funzioni con i tuoi dati e che il cuoco addestrato sia davvero all'altezza.

1. Esporta il dataset del cuoco (già anonimizzato):
   ```bash
   docker exec alfred_backend python scripts/export_sft.py --experts cuoco
   docker cp alfred_backend:/data/sft ./sft          # dal volume del container al disco del VPS
   # poi copia ./sft/cuoco sulla macchina a noleggio (scp o l'upload di RunPod)
   ```
2. Su RunPod noleggia una **RTX 3090** (la stessa che comprerai: tempi e memoria saranno realistici) o una
   **A100 80 GB** se vuoi andare più veloce. "Community cloud" va bene perché i dati sono anonimizzati; per i
   dati più delicati usa "Secure cloud".
3. Addestra con `train_lora.py` ([guida, sezione 12](GUIDA_MODELLI.md#12-addestrare-un-adattatore)).
4. Sulla stessa macchina avvia vLLM con l'adattatore (comando della [fase 6](#fase-6--il-modello-base-in-casa),
   con una `--api-key` tua) e lancia il banco di prova **dal VPS**, dove ci sono già i dati di test e la chiave
   Groq del giudice, puntando all'indirizzo del pod:
   ```bash
   docker exec -e LOCAL_LLM_KEY=<chiave-del-pod> alfred_backend python scripts/eval_experts.py \
       --expert cuoco --model cuoco --url https://<id-pod>-8000.proxy.runpod.net/v1 --out /data/cuoco-prova.json
   ```
5. Scarica l'adattatore (`lora/cuoco/`) e il report, poi spegni il pod.

**Esito:**
- SUPERATO o quasi → la strada funziona: compra il server (fase 3).
- Molto lontano → non è un problema di hardware: servono più dati o dati migliori. Torna alla fase 1 per un
  altro mese e riprova; il costo della prova è di pochi dollari.

---

## Fase 3 · Comprare e montare il server

**Configurazione consigliata: B, con RTX 3090 usata** (dettagli e fonti dei prezzi nel
[Piano GPU](https://claude.ai/artifact/MHg5t2jSVtopHcfPJ7ZZSA)).

| Pezzo | Scelta | Prezzo indicativo (dic. 2026) |
|---|---|---|
| GPU | RTX 3090 24 GB, usata | 700–850 € |
| CPU + scheda madre | Ryzen 5 5600 + B550, usati | ~200 € |
| RAM | 32 GB DDR4 (64 GB se trovi un buon prezzo) | ~130 € |
| SSD | NVMe 1 TB (modelli, adattatori, dataset) | |
| Alimentatore | **850 W 80+ Gold**, marca seria | ~320 € insieme a SSD e case |
| Case | con buon flusso d'aria (la 3090 scalda) | |
| Gruppo di continuità | 600–900 VA | ~100 € |
| **Totale** | | **≈ 1.350–1.500 €** + UPS |

GPU e RAM stanno rincarando per la domanda dell'IA: ricontrolla i prezzi il giorno dell'acquisto.

### Comprare la 3090 usata senza sorprese
- Solo con **prova di funzionamento sotto carico** (di persona, o con video del venditore con un benchmark).
- Controlla con `nvidia-smi` o HWiNFO la **temperatura della memoria** (memory junction): sotto carico sotto i
  100 °C è normale per una 3090; oltre i 105 °C servono pad termici nuovi.
- Evita schede da mining con ventole rumorose o connettori anneriti; preferisci modelli a 2 connettori 8 pin
  (meno esigenti del modello a 3).
- Appena arriva: un'ora di stress test (vedi fase 4) prima di scadere il diritto di reso.

### Dove metterlo
- Stanza ventilata, non chiusa in un mobile. Sotto addestramento scalda come una stufetta da 400 W.
- Cavo di rete, non Wi-Fi.
- Collegato all'UPS.

---

## Fase 4 · Installare il sistema

**Durata:** una sera.

### 1. Ubuntu Server 24.04 LTS
- Installazione minimale, con **OpenSSH**. Utente normale (es. `valerio`), accesso con chiave SSH.
- Nel BIOS: XMP/DOCP attivo per la RAM, "Restore on AC power loss" = **On** (si riaccende da solo dopo un
  blackout).

### 2. Driver NVIDIA
```bash
sudo apt update && sudo apt upgrade -y
sudo ubuntu-drivers install            # sceglie il driver consigliato per la 3090
sudo reboot
nvidia-smi                             # deve mostrare la RTX 3090 e 24 GB
```

### 3. Docker + NVIDIA Container Toolkit
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER          # poi esci e rientra

# toolkit che dà la GPU ai container (istruzioni ufficiali NVIDIA)
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt update && sudo apt install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker

docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi   # la GPU si vede nel container
```

### 4. Stress test e limite di potenza
```bash
# 30–60 minuti di carico pieno: temperature stabili, nessun errore (gpu-burn, github.com/wilicc/gpu-burn)
git clone https://github.com/wilicc/gpu-burn && cd gpu-burn
docker build -t gpu_burn .
docker run --rm --gpus all gpu_burn ./gpu_burn 3600
# in un altro terminale
watch -n 2 nvidia-smi

# facoltativo ma consigliato: 280 W invece di 350 W, perdi pochi punti di velocità e scaldi molto meno
sudo nvidia-smi -pm 1
sudo nvidia-smi -pl 280
```
Per rendere permanente il limite, un servizio systemd che lancia `nvidia-smi -pl 280` all'avvio.

### 5. Cartelle
```bash
mkdir -p ~/alfred-gpu/{lora,sft,out,hf-cache}
```
- `hf-cache`: i modelli scaricati da Hugging Face (il 9B occupa ~18 GB);
- `sft`: i dataset copiati dal VPS;
- `lora`: gli adattatori, con la data nel nome (`cuoco-2027-03`);
- `out`: i file temporanei dell'addestramento.

---

## Fase 5 · Collegare casa e server di Alfred

Il VPS deve raggiungere vLLM sul server di casa **senza aprire porte sul router**. La strada più semplice è
**Tailscale** (WireGuard gestito, gratuito per uso personale).

### 1. Tailscale sui due server
```bash
# su entrambi: server di casa e VPS Hetzner
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh
tailscale ip -4            # annota l'IP del server di casa, es. 100.101.102.103
```
Dai un nome alla macchina nella console di Tailscale (es. `alfred-gpu`).

### 2. Solo il VPS può parlare con vLLM
Nella console di Tailscale, sezione **Access controls**, consenti al VPS solo la porta 8000 del server di casa:
```json
{
  "tagOwners": {"tag:alfred": ["autogroup:admin"], "tag:gpu": ["autogroup:admin"]},
  "acls": [
    {"action": "accept", "src": ["tag:alfred"], "dst": ["tag:gpu:8000"]},
    {"action": "accept", "src": ["autogroup:admin"], "dst": ["*:*"]}
  ]
}
```
(assegna `tag:alfred` al VPS e `tag:gpu` al server di casa). In più, vLLM chiede una chiave (`--api-key`).

### 3. Verifica dal VPS
```bash
# dal VPS, dopo la fase 6
curl -s http://100.101.102.103:8000/v1/models -H "Authorization: Bearer <VLLM_API_KEY>"
# e dal container di Alfred (usa la rete dell'host per arrivare a Tailscale)
docker exec alfred_backend python -c "import urllib.request as u; print(u.urlopen(u.Request('http://100.101.102.103:8000/v1/models', headers={'Authorization':'Bearer <VLLM_API_KEY>'})).read()[:200])"
```

### 4. `.env` di Alfred (sul VPS)
```bash
LOCAL_LLM_URL=http://100.101.102.103:8000/v1
LOCAL_LLM_KEY=<VLLM_API_KEY>          # una stringa lunga e casuale: openssl rand -hex 24
LOCAL_LLM_TIMEOUT=45
LOCAL_LLM_THINKING=off
EXPERT_MODELS=                         # ancora vuoto: nessun esperto usa la GPU finché non supera la prova
```

---

## Fase 6 · Il modello base in casa

Prima dell'addestramento accendi il modello base così com'è: verifichi che vLLM, i tool e la VPN funzionino, e
misuri da dove parti.

### `~/alfred-gpu/docker-compose.yml`
```yaml
services:
  vllm:
    image: vllm/vllm-openai:latest        # quando funziona, fissa la versione (es. v0.17.x) e aggiorna di proposito
    restart: unless-stopped
    ipc: host
    deploy:
      resources:
        reservations:
          devices: [{driver: nvidia, count: all, capabilities: [gpu]}]
    environment:
      HF_HOME: /hf
    volumes:
      - ./hf-cache:/hf
      - ./lora:/lora:ro
    ports:
      - "100.101.102.103:8000:8000"       # solo sull'IP di Tailscale, mai su 0.0.0.0
    command: >
      Qwen/Qwen3.5-9B
      --served-model-name base
      --api-key ${VLLM_API_KEY}
      --max-model-len 16384
      --gpu-memory-utilization 0.90
      --enable-auto-tool-choice
      --tool-call-parser qwen3_coder
      --reasoning-parser qwen3
      --enable-lora --max-loras 4 --max-lora-rank 16
```
```bash
cd ~/alfred-gpu
echo "VLLM_API_KEY=$(openssl rand -hex 24)" > .env      # la stessa chiave va in LOCAL_LLM_KEY sul VPS
docker compose up -d && docker compose logs -f vllm      # il primo avvio scarica ~18 GB
```

Cosa significano i parametri importanti:
- `--enable-auto-tool-choice --tool-call-parser qwen3_coder`: **indispensabili**. Gli esperti di Alfred usano i
  tool (ricette, dispensa, progetti…): senza questi due flag vLLM rifiuta le richieste o i tool non partono. È
  il parser indicato dalla ricetta ufficiale di vLLM per Qwen3.5.
- `--reasoning-parser qwen3`: separa l'eventuale ragionamento dalla risposta; con `LOCAL_LLM_THINKING=off`
  Alfred chiede risposte dirette, come quelle su cui addestri.
- `--max-model-len 16384`: prompt + contesto della giornata + tool stanno ampiamente dentro; più alto ruba
  memoria alla cache.
- `--enable-lora --max-lora-rank 16`: pronto per gli adattatori; il rango deve essere ≥ quello usato in
  addestramento.
- Su 24 GB: il 9B in bf16 occupa ~18 GB, il resto è cache. Se non parte per memoria, abbassa
  `--max-model-len` a 8192.

### Misurare il punto di partenza
I banchi di prova si lanciano **sul VPS**, dentro il container di Alfred: lì ci sono i dati di test, la chiave
del giudice (Groq) e `LOCAL_LLM_KEY`.
```bash
# il modello base, SENZA addestramento, sul banco di prova del cuoco
docker exec alfred_backend python scripts/eval_experts.py --expert cuoco --model base \
    --url http://100.101.102.103:8000/v1 --out /data/base-cuoco.json
```
Ti aspetti che **non** superi la prova: è il termine di paragone. Annota vittorie e accuratezza dei tool.

Prova veloce dei tool:
```bash
curl -s http://100.101.102.103:8000/v1/chat/completions -H "Authorization: Bearer $VLLM_API_KEY" \
  -H "Content-Type: application/json" -d '{
    "model": "base", "messages": [{"role": "user", "content": "Che tempo fa a Roma?"}],
    "tools": [{"type": "function", "function": {"name": "meteo", "parameters": {"type": "object",
              "properties": {"citta": {"type": "string"}}, "required": ["citta"]}}}],
    "chat_template_kwargs": {"enable_thinking": false}}' | python3 -m json.tool | grep -A3 tool_calls
```
Deve comparire una `tool_calls` con `"citta": "Roma"`.

---

## Fase 7 · Il primo modello tuo: il cuoco

### 1. Ambiente di addestramento (una volta)
L'addestramento usa la stessa GPU di vLLM: **non possono girare insieme** su 24 GB. Durante l'addestramento
Alfred usa Groq da solo, senza che tu faccia niente.
```bash
cd ~/alfred-gpu
python3 -m venv train && source train/bin/activate
pip install --upgrade pip
pip install unsloth                     # porta con sé torch, transformers, trl, peft, datasets
```
Controlla sul catalogo Unsloth il nome esatto del modello (`unsloth/Qwen3.5-9B`) e, una volta, quali moduli ha
il modello, per i `target_modules` (la domanda sui `q_proj` di qualche giorno fa):
```python
from unsloth import FastLanguageModel
m, _ = FastLanguageModel.from_pretrained("unsloth/Qwen3.5-9B", load_in_16bit=True, max_seq_length=2048)
print(sorted({n.split(".")[-1] for n, _ in m.named_modules() if n.endswith("proj")}))
```

### 2. Dati dal VPS
```bash
# sul VPS
docker exec alfred_backend python scripts/export_sft.py --experts cuoco
docker cp alfred_backend:/data/sft ~/sft-export
# dal server di casa (Tailscale SSH)
scp -r valerio@alfred-vps:~/sft-export/cuoco ~/alfred-gpu/sft/
```

### 3. Addestramento
```bash
docker compose stop vllm                # libera la GPU
source train/bin/activate
python train_lora.py cuoco              # lo script della guida, sezione 12
```
Sulla 3090, per il 9B in bf16, parti con impostazioni prudenti nella `SFTConfig` e in `from_pretrained`:
`max_seq_length=4096`, `per_device_train_batch_size=1`, `gradient_accumulation_steps=8`. Se va in "out of
memory", abbassa `max_seq_length`; se anche così non entra, addestra su RunPod (A100) e porta a casa solo
l'adattatore: per servirlo la 3090 basta.

Durante l'addestramento guarda `eval_loss`: deve scendere. Se risale mentre `loss` scende, il modello impara a
memoria → meno epoche o più dati. Tempi indicativi: 500–1.000 esempi, 2 epoche, 1–3 ore.

```bash
mv lora/cuoco lora/cuoco-2027-03        # ogni versione con la data: puoi sempre tornare indietro
```

### 4. Servirlo e misurarlo
Aggiungi al `command` del compose:
```
      --lora-modules cuoco=/lora/cuoco-2027-03
```
```bash
docker compose up -d
# sul VPS
docker exec alfred_backend python scripts/eval_experts.py --expert cuoco --model cuoco \
    --url http://100.101.102.103:8000/v1 --out /data/cuoco-2027-03.json
```
Confronta con `base-cuoco.json`: l'adattatore deve migliorare nettamente il modello base **e** superare la
soglia (≥ 50% vittorie + pareggi, ≥ 90% tool corretti).

### 5. Accenderlo in Alfred
- **SUPERATO** → nel `.env` del VPS: `EXPERT_MODELS=cuoco:cuoco`, poi `docker compose up -d` del backend.
- **NON superato** → leggi le sconfitte nel report (il giudice spiega perché), sistema i dati (più esempi, meno
  risposte mediocri, `--min good`) e riprova il mese dopo.

### 6. Le prime due settimane
- Nelle tracce il campo `model` diventa `local:cuoco`: le risposte del cuoco locale si votano come le altre.
- Confronta `quality()` del cuoco prima e dopo (quota di 👍, 👎 e correzioni).
- Nei log cerca `fallback`: se il server di casa non risponde entro `LOCAL_LLM_TIMEOUT`, Alfred ha usato Groq.
  Qualche caso è normale (riavvii, addestramenti); tanti casi = rete o GPU da controllare.
- Se il cuoco locale peggiora: togli `cuoco` da `EXPERT_MODELS` e riavvia. Torna su Groq in un minuto.

---

## Fase 8 · Gli altri esperti, uno alla volta

Stesso procedimento della fase 7, un esperto al mese, nell'ordine:

| Ordine | Esperto | Perché in questa posizione | Attenzione |
|---|---|---|---|
| 1 | cuoco | conversazioni brevi, tool semplici | — |
| 2 | istruzione | molto materiale, risposte verificabili | le fonti (`web_search`) devono restare: il modello impara a chiamare il tool, non a ricordare i fatti |
| 3 | officina | risposte lunghe con molti tool (progetti, disegni, file) | nel banco di prova conta soprattutto l'accuratezza dei tool; i disegni li valida il server |
| 4 | nutrizionista, personal trainer | dati personali: ottimo motivo per tenerli in casa | il formatter dei piani resta su Groq; l'adattatore impara solo a ragionare e scrivere |
| 5 | alfred (carattere, chat) | è il più usato e il più vario: serve più dati di tutti | addestralo per ultimo; prima osserva come vanno gli altri |

Con più adattatori il compose diventa:
```
      --lora-modules cuoco=/lora/cuoco-2027-03 istruzione=/lora/istruzione-2027-04
                     officina=/lora/officina-2027-05 carattere=/lora/alfred-2027-07
```
e `EXPERT_MODELS=cuoco:cuoco,istruzione:istruzione,officina:officina,alfred:carattere`.
Con `--max-loras 4` vLLM tiene attivi fino a 4 adattatori nello stesso momento; gli altri li carica quando
servono. Se ne usi più di 4 spesso, alza il valore (costa un po' di memoria).

---

## Fase 9 · Il ciclo mensile e la manutenzione

### Ogni mese (un sabato mattina, ~2 ore di cui 1–3 di addestramento non presidiato)
```bash
# 1. VPS: stato dei dati
docker exec alfred_backend python scripts/export_sft.py --stats
# 2. VPS: router, se ci sono molte decisioni nuove
docker exec alfred_backend python scripts/train_router.py --report
# 3. VPS: dataset dell'esperto del mese (e di quelli da aggiornare)
docker exec alfred_backend python scripts/export_sft.py --experts cuoco
docker cp alfred_backend:/data/sft ~/sft-export
# 4. casa: copia, addestra, servi
scp -r valerio@alfred-vps:~/sft-export/cuoco ~/alfred-gpu/sft/
docker compose stop vllm && python train_lora.py cuoco && mv lora/cuoco lora/cuoco-2027-04
#    aggiorna --lora-modules nel compose, poi docker compose up -d
# 5. VPS: misura
docker exec alfred_backend python scripts/eval_experts.py --expert cuoco --model cuoco \
    --url http://100.101.102.103:8000/v1 --out /data/cuoco-2027-04.json
# 6. superato e migliore del mese prima → resta; altrimenti torna alla versione precedente
```
Un adattatore nuovo sostituisce il vecchio **solo se batte anche il vecchio**, non solo la soglia.

### Backup (settimanale)
- `~/alfred-gpu/lora/` (gli adattatori: piccoli e preziosi) e i report `*.json`;
- sul VPS: il database di Alfred (tracce e voti sono il tuo patrimonio di dati).
I modelli base non servono nel backup: si riscaricano.

### Manutenzione
| Ogni | Cosa |
|---|---|
| settimana | `nvidia-smi`: temperature e memoria; `docker compose logs --tail 100 vllm` |
| mese | `sudo apt upgrade`, riavvio; controlla che vLLM riparta da solo |
| 3 mesi | aggiorna vLLM a una versione nuova **in prova**: prima rifai il banco di prova, poi lascia |
| 6 mesi | polvere: filtri e ventole; controlla la batteria dell'UPS |
| 12 mesi | valuta un modello base più nuovo: richiede di riaddestrare **tutti** gli adattatori |

Facoltativo: un avviso se il server di casa non risponde. Il modo più semplice è un `scheduled task` di Alfred
che ogni ora prova `GET /v1/models` e ti manda una notifica se fallisce due volte di fila.

---

## Fase 10 · Più avanti: specializzazioni e modelli più grandi

Solo quando le fasi 7–9 girano da qualche mese.

- **Esperti ingegneri** (meccanica, biochimica…): corpus aggiornato ogni settimana, biblioteca, pre-addestramento
  continuato, SFT, rinforzo e banco di prova sono in [`ESPERTI_INGEGNERI.md`](ESPERTI_INGEGNERI.md). Il modello
  dopo il pre-addestramento diventa la "base di famiglia" per tutti gli adattatori.
- **Esperti nuovi, stessa GPU** (chimica, fisica, giardinaggio…): sono altri adattatori sullo stesso base.
  Servono dati di qualità della materia: le tue conversazioni più dataset pubblici della disciplina, con licenza
  che ne permetta l'uso. Ricorda che l'adattatore insegna *come ragionare e rispondere*; i fatti precisi devono
  continuare ad arrivare da fonti (`web_search`, `deep_research`, banche dati).
- **Modello base più grande** (es. Qwen3.5 da 27B): sulla 3090 entra solo quantizzato e lascia poca cache; serve
  una seconda 3090 (`--tensor-parallel-size 2`, alimentatore da 1.200 W) o una scheda da 32 GB. Vale la pena solo
  se il banco di prova mostra che il 9B è il limite, non i dati.
- **Spostare in casa anche il backend**: possibile, ma il VPS è più affidabile (rete, corrente) e costa poco.
  La divisione attuale "cervello sul VPS, muscoli in casa" è quella consigliata.

---

## Calendario indicativo

| Quando | Fase | Risultato |
|---|---|---|
| dicembre 2026 – febbraio 2027 | 1 · dati | ROUTER_LOCAL=on; 300–500 risposte buone del cuoco |
| fine febbraio | 2 · prova a noleggio | prima versione del cuoco, decisione d'acquisto |
| marzo | 3–6 · server di casa | hardware montato, Ubuntu, Tailscale, vLLM con il base |
| marzo–aprile | 7 · cuoco | primo esperto su modello tuo in produzione |
| aprile–agosto | 8 · altri esperti | uno al mese: istruzione, officina, nutrizionista/trainer, alfred |
| da settembre | 9 · ciclo mensile | adattatori aggiornati ogni mese con i nuovi dati |

I tempi li decidono i dati, non il calendario: se a febbraio il cuoco ha 150 risposte buone, si aspetta.

---

## Costi

| Voce | Una tantum | Al mese |
|---|---|---|
| Fase 2, prova su RunPod | 5–15 $ | — |
| Server di casa, configurazione B | 1.350–1.500 € | — |
| Gruppo di continuità | ~100 € | — |
| Corrente (media ~70 W, picchi 300–350 W in addestramento) | — | 16–25 € |
| Groq (resta per router di riserva, formatter, esperti non ancora tuoi) | — | in calo man mano che gli esperti passano in casa |
| Tailscale (uso personale) | — | 0 € |

Come dice il Piano GPU: per i soldi Groq resta sempre più economico. Il server di casa si giustifica con la
**privacy** (salute, documenti, famiglia restano in casa tua), con l'**indipendenza** da un fornitore e con
**quello che impari** costruendolo.

---

## Problemi comuni

| Sintomo | Causa probabile | Cosa fare |
|---|---|---|
| vLLM: `"auto" tool choice requires --enable-auto-tool-choice` | mancano i flag dei tool | aggiungi `--enable-auto-tool-choice --tool-call-parser qwen3_coder` |
| Il modello risponde con il JSON del tool nel testo invece di chiamarlo | parser sbagliato o template diverso | controlla il parser; in alcune versioni `qwen3_xml` funziona meglio di `qwen3_coder`: prova e rifai il banco di prova |
| `CUDA out of memory` all'avvio di vLLM | contesto troppo lungo | `--max-model-len 8192` o `--gpu-memory-utilization 0.85` |
| `CUDA out of memory` in addestramento | vLLM ancora acceso, o sequenze lunghe | `docker compose stop vllm`; `max_seq_length` 2048–4096, batch 1 |
| vLLM: errore sul rango dell'adattatore | `r` dell'addestramento > `--max-lora-rank` | alza `--max-lora-rank` a 32 o addestra con `r=16` |
| Risposte lente (> 10 s) | il modello "pensa" | `LOCAL_LLM_THINKING=off` nel `.env` di Alfred |
| Nei log di Alfred molti `fallback` | server spento, VPN giù, timeout | `tailscale status` sui due lati; `docker compose ps`; alza `LOCAL_LLM_TIMEOUT` solo se la GPU è lenta |
| Il container di Alfred non raggiunge `100.x.y.z` | il traffico dei container non passa da Tailscale | prova prima dall'host (`curl`); se l'host arriva e il container no, controlla `ip route get 100.101.102.103` sull'host e il firewall (ufw) verso `tailscale0` |
| L'adattatore è peggiore del modello base | dati pochi o rumorosi, troppe epoche | `--min good`, 1 epoca, `learning_rate=1e-4`; rileggi le sconfitte nel report |
| Dopo un blackout il server non riparte | BIOS | "Restore on AC power loss" = On; `restart: unless-stopped` nel compose |

---

## Checklist finale

- [ ] Fase 1: `ROUTER_LOCAL=on`, almeno 300–500 risposte buone del cuoco (`export_sft.py --stats`)
- [ ] Fase 2: prova su RunPod fatta, report del cuoco letto, decisione d'acquisto presa
- [ ] Fase 3: server montato, 3090 provata sotto carico, UPS collegato
- [ ] Fase 4: Ubuntu 24.04, `nvidia-smi` funziona anche nei container, limite di potenza impostato
- [ ] Fase 5: Tailscale su VPS e casa, ACL solo porta 8000, chiave vLLM nel `.env` di Alfred
- [ ] Fase 6: vLLM con Qwen3.5-9B, tool che funzionano, banco di prova del modello base salvato
- [ ] Fase 7: `cuoco-AAAA-MM` addestrato, superato, `EXPERT_MODELS=cuoco:cuoco`, due settimane di osservazione
- [ ] Fase 8: un esperto al mese, ognuno con il suo report
- [ ] Fase 9: ciclo mensile in agenda, backup settimanale degli adattatori e del database

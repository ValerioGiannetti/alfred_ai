# Imparare ad addestrare modelli su RunPod: quattro esercizi

Questa è una palestra: quattro esercizi, dal più semplice ed economico al più impegnativo, per imparare a
addestrare un modello linguistico su una GPU a noleggio. Si usano i dati e gli script di Alfred, quindi alla fine
non hai solo fatto pratica: hai anche un esperto di meccanica misurato con il banco di prova.

È complementare al [piano dei modelli in casa](PIANO_MODELLI_IN_CASA.md), che resta la strada per la produzione.
Qui si impara; là si mette in servizio.

| # | Esercizio | Cosa impari | GPU | Costo indicativo |
|---|---|---|---|---|
| 1 | Primo fine-tuning (QLoRA, modello piccolo) | formato dei dati, chat template, addestramento, prova | 24 GB | meno di 1 $ |
| 2 | Un esperto di Alfred (LoRA 16 bit, 9B) | tool nei dati, loss di test, banco di prova con vLLM | 48 GB | 3–5 $ |
| 3 | Rinforzo con premi verificati (GRPO) | come un modello migliora provando, premi, reward | 80 GB | 7–15 $ |
| 4 | Più GPU insieme (CPT con FSDP) | dividere un modello su più schede | 2 × 80 GB | 15–30 $ |

I costi sono stime fatte sulle ore di GPU, con i prezzi di dicembre 2026. Controlla sempre il prezzo nella
console prima di avviare.

---

## 0. Prima di cominciare (una volta)

### L'account
1. Crea l'account su runpod.io e ricarica una cifra piccola, per esempio 25 $.
2. **Non attivare la ricarica automatica.** Il credito prepagato è già il tuo limite di spesa: quando finisce, le
   macchine si fermano.
3. Aggiungi la tua **chiave SSH pubblica** (Settings › SSH Public Keys). Serve per collegarti dal PC e per copiare i
   file con `scp`.

### Secure Cloud o Community Cloud
- **Esercizi 1–4 con i dati generati dal codice** (problemi di meccanica, testi pubblici): va bene **Community
  Cloud**, che costa meno. Non c'è niente di personale.
- **Le tue conversazioni** (`export_sft.py`): sempre **Secure Cloud**. Prima di caricarle, aprine a caso 20 righe
  e controlla che non ci sia niente di riconoscibile.
- **Sulla macchina non vanno mai `.env`, chiavi di Alfred o token.** I modelli usati qui sono pubblici, quindi non
  serve nemmeno il token di Hugging Face.

### Il volume di rete (consigliato)
Un **Network Volume** da 100 GB nella stessa regione delle GPU conserva il modello scaricato, l'ambiente Python e
i risultati tra un esercizio e l'altro. Così non riscarichi 18 GB ogni volta. Costa qualche dollaro al mese:
cancellalo quando hai finito tutto.

### Avviare una macchina (Pod)
1. **Pods › Deploy**: scegli la GPU indicata nell'esercizio.
2. **Template**: «Runpod PyTorch» (PyTorch, CUDA e Jupyter già installati).
3. **Volume**: collega il Network Volume, montato su `/workspace`.
4. Dopo l'avvio: **Connect › SSH** e copi il comando nel terminale del PC.

### Preparare l'ambiente (la prima volta, sul volume)
```bash
cd /workspace
git clone https://github.com/ValerioGiannetti/alfred_ai.git
cd alfred_ai/alfred-backend
python -m venv /workspace/venv && source /workspace/venv/bin/activate
pip install --upgrade pip
pip install -r training/requirements.txt unsloth
echo 'export HF_HOME=/workspace/hf' >> ~/.bashrc && export HF_HOME=/workspace/hf   # modelli sul volume
nvidia-smi                                                                       # la GPU c'è?
```
Le volte successive bastano `source /workspace/venv/bin/activate` e `cd /workspace/alfred_ai/alfred-backend`, poi
`git pull` per avere gli script aggiornati.

### Le tre regole per non sprecare soldi
1. **Quando hai finito, Stop, e poi Terminate.** Una macchina ferma non paga la GPU, ma paga il disco. Il volume di
   rete invece resta finché non lo cancelli.
2. **Lavori lunghi dentro `tmux`.** Se cade la connessione SSH, l'addestramento continua: `tmux new -s train`, e
   poi `tmux attach -t train` per riprenderlo.
3. **Prima una prova minuscola**, con pochi esempi e pochi passi, per vedere che tutto parte. Poi il lavoro vero.

---

## Esercizio 1 · Il primo fine-tuning

**GPU:** una da 24 GB (RTX A5000, RTX 4090 o RTX 3090). **Durata:** 20–40 minuti. **Costo:** meno di 1 $.

**L'obiettivo:** insegnare a un modello piccolo (4B) a risolvere problemi di meccanica nello stile degli esperti
di Alfred, cioè usando gli strumenti e chiudendo con «Risposta: …». Si usa **QLoRA**: il modello resta compresso a
4 bit e si addestra solo un piccolo «adattatore».

### 1. I dati
```bash
python training/make_sft.py --domain meccanica --n 1500 --test 200 --out training/data/meccanica
head -c 1500 training/data/meccanica/sft_train.jsonl          # guarda com'è fatto un esempio
```
Ogni riga ha `messages` (system, utente, chiamate agli strumenti con i loro risultati veri, risposta finale) e
`tools` (gli schemi degli strumenti). Gli esempi di test usano frasi che il modello non vede durante
l'addestramento: misurano se ha capito o se ha imparato a memoria.

### 2. Lo script: `/workspace/es1.py`
```python
import sys
from datasets import load_dataset
from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
from trl import SFTTrainer, SFTConfig

BASE = "unsloth/Qwen3-4B-Instruct-2507"          # verifica il nome sul catalogo Unsloth
DATA = "training/data/meccanica"

# modello compresso a 4 bit (QLoRA): il 4B occupa ~3 GB
model, tok = FastLanguageModel.from_pretrained(BASE, max_seq_length=4096, load_in_4bit=True)
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth")

ds = load_dataset("json", data_files={"train": f"{DATA}/sft_train.jsonl", "test": f"{DATA}/sft_test.jsonl"})
def render(batch):   # il chat template trasforma messaggi + schemi dei tool nel testo che il modello legge
    return {"text": [tok.apply_chat_template(m, tools=t, tokenize=False)
                     for m, t in zip(batch["messages"], batch["tools"])]}
ds = ds.map(render, batched=True, remove_columns=ds["train"].column_names)
print(ds["train"][0]["text"][:2000])              # GUARDALO: è esattamente quello che il modello impara

trainer = SFTTrainer(model=model, tokenizer=tok, train_dataset=ds["train"], eval_dataset=ds["test"],
    args=SFTConfig(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=4,
                   num_train_epochs=1, learning_rate=2e-4, warmup_ratio=0.05, lr_scheduler_type="cosine",
                   logging_steps=10, eval_strategy="steps", eval_steps=50, save_strategy="no",
                   bf16=True, output_dir="/workspace/out/es1", seed=7,
                   max_steps=int(sys.argv[1]) if len(sys.argv) > 1 else -1))
# impara solo dalle risposte dell'assistente, non a ripetere domande e risultati dei tool
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n",
                                  response_part="<|im_start|>assistant\n")
trainer.train()
model.save_pretrained("/workspace/lora/es1-meccanica")
tok.save_pretrained("/workspace/lora/es1-meccanica")
```
```bash
python /workspace/es1.py 5        # prova minuscola: 5 passi, deve partire senza errori
python /workspace/es1.py          # il lavoro vero
```

### 3. Cosa osservare
- **`loss`** (sui dati di addestramento) e **`eval_loss`** (sui dati di test) devono scendere insieme.
- Se `eval_loss` risale mentre `loss` continua a scendere, il modello sta **imparando a memoria**
  (overfitting): servono meno passi, più dati o un `r` più basso.
- Durante l'addestramento, in un secondo terminale, `nvidia-smi` mostra quanta memoria usa davvero.

### 4. Provarlo con il banco di prova
```bash
pip install vllm
vllm serve unsloth/Qwen3-4B-Instruct-2507 --served-model-name base --max-model-len 8192 \
    --enable-lora --lora-modules meccanica=/workspace/lora/es1-meccanica --max-lora-rank 16 \
    --enable-auto-tool-choice --tool-call-parser hermes &
# quando nel log compare "Application startup complete":
python training/bench_mech.py --url http://localhost:8000/v1 --models base,meccanica --n 200 --tools \
    --out /workspace/out/es1-bench.json
```
Il banco confronta il modello di partenza (`base`) con quello addestrato (`meccanica`) su problemi mai visti,
controllando le risposte con il codice.

**Esercizi in più (costano centesimi):**
- rifallo con `r=8` e `r=32`;
- prova `learning_rate=5e-5`;
- usa 300 esempi invece di 1500.

Ogni volta confronta `eval_loss` e il punteggio del banco: è così che si sviluppa l'intuito.

---

## Esercizio 2 · Un esperto di Alfred sul modello vero (9B)

**GPU:** una da 48 GB (L40S, RTX 6000 Ada o A6000). **Durata:** 2–4 ore. **Costo:** 3–5 $.

È lo stesso procedimento dell'esercizio 1, ma sul modello che Alfred userà in casa (Qwen3.5-9B), con **LoRA a 16
bit** (più fedele del 4 bit) e più dati.

```bash
python training/make_sft.py --domain meccanica --n 6000 --out training/data/meccanica
cp /workspace/es1.py /workspace/es2.py
```
In `es2.py` cambia tre righe:
- `BASE = "unsloth/Qwen3.5-9B"`;
- in `from_pretrained`: `max_seq_length=8192, load_in_4bit=False, load_in_16bit=True`;
- i percorsi di uscita: `/workspace/lora/meccanica-sft` e `/workspace/out/es2`.

Per servirlo, usa gli stessi parametri di vLLM del [piano in casa (fase 6)](PIANO_MODELLI_IN_CASA.md#fase-6--il-modello-base-in-casa):
`--tool-call-parser qwen3_coder --reasoning-parser qwen3`.

**Cosa imparare qui:**
- **Lunghezza delle sequenze.** Gli esempi con tool sono lunghi. Guarda quanti superano `max_seq_length`, perché
  quelli troppo lunghi vengono tagliati.
- **Il riferimento giusto.** Lancia il banco **due volte**, con `--tools` e senza. Conta il confronto con gli
  strumenti: un esperto addestrato che non batte il modello di partenza con calcolatore e biblioteca non vale
  il costo.
- **Regola per la produzione** (`bench_mech.py`): servono almeno +5 punti, e nessuna famiglia di problemi può
  perdere più di 10 punti.

Alla fine porta a casa **solo l'adattatore** (poche centinaia di MB):
```bash
# dal PC
scp -r -P <porta> root@<ip-del-pod>:/workspace/lora/meccanica-sft ./lora/
```

---

## Esercizio 3 · Rinforzo con premi verificati (GRPO)

**GPU:** una da 80 GB (A100 o H100). **Durata:** 4–8 ore. **Costo:** 7–15 $.

Qui il modello non copia esempi: **prova** a risolvere problemi nuovi, 8 risposte per problema, e il codice
premia solo quelle giuste. Premio 1 se il risultato è entro l'1,5%, 0,1 se almeno c'è una «Risposta:» leggibile.

```bash
pip install vllm                                  # genera le 8 risposte molto più in fretta
python training/train_grpo.py --model Qwen/Qwen3.5-9B --sft-adapter /workspace/lora/meccanica-sft \
    --out /workspace/lora/meccanica-grpo --steps 50 --vllm        # prova breve
python training/train_grpo.py --model Qwen/Qwen3.5-9B --sft-adapter /workspace/lora/meccanica-sft \
    --out /workspace/lora/meccanica-grpo --steps 600 --vllm
```

**Cosa osservare:**
- **La `reward` media deve salire** nel corso dei passi.
- Se resta vicino a 0, il modello non chiude con «Risposta:». Serve più SFT prima, cioè l'esercizio 2.
- Se sale e poi crolla, il learning rate è troppo alto.

Alla fine rilancia il banco **senza strumenti**, che misura il ragionamento puro: è lì che il rinforzo dovrebbe
dare il salto più grande.

---

## Esercizio 4 · Più GPU insieme: pre-addestramento continuato (CPT)

**GPU:** 2 × A100 80 GB. **Durata:** dipende dal corpus. **Costo:** 15–30 $ per un giro piccolo.

È facoltativo: si fa solo per capire come si divide un modello su più schede. Il CPT a pesi pieni del 9B non entra
su una sola GPU. **FSDP** divide parametri, gradienti e ottimizzatore fra le schede.

```bash
# i testi: il corpus della biblioteca (copiato dal server) più un ripasso generale scaricato sulla macchina
python training/prepare_cpt.py --domain meccanica --corpus /workspace/corpus --out training/data/meccanica/cpt \
    --replay-general 0.05 --tokenizer Qwen/Qwen3.5-9B
sed -i 's/num_processes: 4/num_processes: 2/' training/fsdp.yaml      # tante quante le GPU
accelerate launch --config_file training/fsdp.yaml training/train_cpt.py \
    --model Qwen/Qwen3.5-9B --data training/data/meccanica/cpt --out /workspace/out/alfred-base-prova
```

**Cosa osservare:**
- **Le perdite di validazione separate per tipo.** Il dominio deve scendere, mentre «generale» e «chat» non devono
  salire più di ~0,05. Se salgono, il modello ha dimenticato il resto.
- **Il carico delle schede**: `nvidia-smi` deve mostrarle lavorare entrambe.

---

## Glossario minimo

| Termine | Significato |
|---|---|
| **SFT** | addestramento supervisionato: il modello impara da esempi di domanda e risposta giusta |
| **LoRA** | invece di cambiare tutti i pesi, si addestrano piccole matrici aggiunte (l'adattatore); il modello di partenza resta intatto |
| **QLoRA** | LoRA con il modello di partenza compresso a 4 bit: molta meno memoria, poca qualità persa |
| **`r` (rango)** | quanto è grande l'adattatore: più alto = più capacità, ma anche più rischio di imparare a memoria |
| **loss / eval_loss** | errore sui dati di addestramento / di test; devono scendere insieme |
| **GRPO** | rinforzo: il modello prova più risposte e viene premiato in base al risultato |
| **CPT** | pre-addestramento continuato: il modello legge molto testo di una disciplina |
| **FSDP** | tecnica per dividere un modello grande su più GPU |
| **vLLM** | il server che fa girare il modello (e gli adattatori) con un'API come quella di OpenAI |

---

## Le tue conversazioni: cosa esce dal server (modifica a `export_sft.py`)

Quando vorrai addestrare sulle conversazioni vere (fase 2 del piano in casa), l'esportazione ora protegge di più
per default:

| Esperto | Prima | Ora |
|---|---|---|
| `pratiche` (documenti) | escluso, ma si poteva includere con `--exclude` | **escluso sempre** |
| `comunicazioni`, `briefing` (testo delle email) | esportati | **esclusi per default** |
| `nutritionist`, `personal_trainer` (dati di salute) | esportati | **esclusi per default** |

- **Chiederli per nome li fa entrare**, per esempio `--experts nutritionist`. In quel caso lo script stampa un
  avviso: «contiene dati di salute: addestra in casa o su RunPod Secure Cloud».
- **`--exclude` scritto a mano** sostituisce la lista predefinita (`--exclude ""` = escludi solo pratiche).

Il codice è in `scripts/export_sft.py · resolve_exclude`, e i test in `tests/test_sft.py ·
test_export_esclude_email_e_salute_per_default`.

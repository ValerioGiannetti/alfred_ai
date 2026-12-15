# Corpus degli esperti: memoria sotto controllo

## Il problema (15 dicembre)

Il container `alfred_corpus` aggiorna ogni settimana la biblioteca degli ingegneri (`scripts/corpus_update.py
--loop`). Durante il giro arrivava a **2,6 GB di RAM** su un server da 3,7 GB, con questi effetti:
- RAM disponibile ridotta a 188 MB e swap pieno;
- Qdrant e Alfred spinti nello swap, con centinaia di GB letti da disco e risposte lentissime.

Le cause erano tre:
1. **Il modello di embedding.** `paraphrase-multilingual-mpnet-base-v2` (FastEmbed/ONNX) pesa circa 1,1 GB da
   solo.
2. **Blocchi grandi.** FastEmbed elaborava fino a 256 testi alla volta (la biblioteca gliene passa 64 per volta). Il
   motore ONNX tiene la memoria del blocco più grande che ha visto e non la restituisce.
3. **Lo stesso processo per tutta la settimana.** Il giro girava dentro il processo che poi dormiva sette giorni, e
   Python/ONNX restituiscono al sistema poca memoria.

Il container non aveva nessun tetto di memoria.

## La correzione

| Cosa | Dove | Effetto |
|---|---|---|
| Ogni giro in un **processo figlio** a priorità bassa (`nice 10`) | `corpus_update.py · run_child` | alla fine del giro il sistema riprende tutta la memoria; tra un giro e l'altro il servizio resta di poche decine di MB |
| Vettori calcolati **8 testi alla volta**, con **2 thread** | `memory.py · FastEmbedder(batch_size, threads)`; `CORPUS_EMBED_BATCH`, `CORPUS_EMBED_THREADS` | picco di memoria molto più basso; il giro è un po' più lento, ma è settimanale |
| Giro **solo di notte** (2–6) | `CORPUS_HOURS`, `corpus_update.py · due` | non occupa la CPU mentre usi Alfred |
| **Un tentativo per notte** | `.ultimo_tentativo` nella cartella del corpus | se un giro fallisce, per esempio perché fermato per memoria, riprova la notte dopo e non in continuazione |
| **Tetto** al container: 1,5 GB (swap compreso) e CPU bassa | `docker-compose.yml`: `mem_limit`, `memswap_limit`, `cpus`, `cpu_shares` | nel caso peggiore il sistema ferma **solo** il giro del corpus, mai Alfred o Qdrant |

La memoria di Alfred, la biblioteca su Drive e le altre parti che usano `FastEmbedder` non cambiano: senza
argomenti valgono i valori di prima.

**Con un server da 8 GB** conviene:
- `CORPUS_EMBED_BATCH=32` per un giro più veloce;
- `mem_limit: 3g` e `memswap_limit: 3g`.

## Il ciclo, passo passo

```
corpus_update.py --loop
  ogni 10 minuti:
    due(ora, ultimo giro riuscito, ultimo tentativo)?
      = passati CORPUS_EVERY_DAYS (7) dall'ultimo riuscito
        e siamo tra le CORPUS_HOURS (2-6)
        e nessun tentativo nelle ultime 20 ore
    sì → scrive .ultimo_tentativo
       → run_child: python corpus_update.py (stessi argomenti, senza --loop), con nice 10
            → once(): scarica le fonti nuove, indicizza in Qdrant con FastEmbedder(batch 8, 2 thread)
       → codice 0: scrive .ultimo_giro
         altrimenti (es. -9 = fermato dal sistema per memoria): lo scrive nel log, riprova la notte dopo
```

## Sul server (da fare tu, una volta)

Il `docker-compose.yml` del server (`/opt/alfred_ai`) non viene sovrascritto dal deploy. Al servizio `corpus`
aggiungi:

```yaml
    environment:
      # …quelle che ci sono già…
      CORPUS_HOURS: "2-6"
      CORPUS_EMBED_BATCH: "8"
      CORPUS_EMBED_THREADS: "2"
    mem_limit: 1500m
    memswap_limit: 1500m
    cpus: 1.0
    cpu_shares: 256
```

Poi, **dopo** il deploy della versione nuova:

```bash
cd /opt/alfred_ai
docker compose up -d corpus
docker compose logs --tail 20 corpus       # deve dire «un giro ogni 7 giorni, solo tra le ore 2-6»
```

La mattina dopo il primo giro, verifica che si sia concluso e quanta memoria ha usato:

```bash
docker compose logs --since 12h corpus | grep -i "giro"
docker stats --no-stream alfred_corpus     # tra un giro e l'altro: poche decine di MB
```

## Test

`tests/test_corpus_loop.py`:
- la fascia oraria funziona, anche quando attraversa la mezzanotte, e un valore sbagliato non blocca il servizio;
- il giro parte solo quando serve;
- dopo un giro fallito riprova la notte dopo e non subito.
